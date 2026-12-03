import { Hono, type MiddlewareHandler } from "hono";
import { deleteCookie, getCookie, setCookie } from "hono/cookie";
import { z } from "zod";
import { ApiError, type AppEnv, type Ctx, type Env, clientIp, nowIso, parseBody } from "./http";
import {
  decryptSecret, encryptSecret, generateTotpSecret, hashPassword, provisioningUri,
  safeStrEqual, sha256Hex, signJwt, totpStep, verifyJwt, verifyPassword, type JwtClaims,
} from "./lib";

const ACCESS_TTL = 15 * 60;
const REFRESH_TTL = 7 * 24 * 60 * 60;
const PREAUTH_TTL = 5 * 60;
const TOTP_ISSUER = "AdminCMS";
const MAX_FAILED_ATTEMPTS = 5;
const LOCKOUT_SECONDS = 15 * 60;
const BACKUP_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";

type TokenType = "access" | "refresh" | "preauth";
type BackupCode = { hash: string; used: boolean };
type Creds = {
  email: string;
  password_hash: string;
  totp_secret: string;
  pending_totp_secret: string;
  backup_codes: BackupCode[];
  token_version: number;
  last_refresh_jti: string | null;
};

// ---------- tokens ----------
function jwtSecret(env: Env): string {
  if (!env.JWT_SECRET) throw new Error("JWT_SECRET is not configured");
  return env.JWT_SECRET;
}

async function issueToken(env: Env, type: TokenType, ttl: number, claims: JwtClaims) {
  const now = Math.floor(Date.now() / 1000);
  const jti = crypto.randomUUID().replace(/-/g, "");
  const token = await signJwt(
    { iss: env.JWT_ISSUER, aud: env.JWT_AUDIENCE, ...claims, iat: now, exp: now + ttl, jti, type },
    jwtSecret(env),
  );
  return { token, jti };
}

async function verifyToken(env: Env, token: string, type: TokenType): Promise<JwtClaims> {
  const claims = await verifyJwt(token, jwtSecret(env), env.JWT_ISSUER, env.JWT_AUDIENCE);
  if (!claims) throw new ApiError(401, "Invalid token");
  if (claims.type !== type) throw new ApiError(401, `Invalid token type. Expected ${type}`);
  return claims;
}

/** Guards admin routes: valid access cookie → c.var.email. */
export const requireAdmin: MiddlewareHandler<AppEnv> = async (c, next) => {
  const token = getCookie(c, "access_token");
  if (!token) throw new ApiError(401, "Not authenticated");
  const claims = await verifyToken(c.env, token, "access");
  if (!claims.sub) throw new ApiError(401, "Invalid token");
  c.set("email", claims.sub);
  await next();
};

function setAuthCookies(c: Ctx, access: string, refresh: string) {
  const opts = {
    httpOnly: true,
    secure: c.env.AUTH_COOKIE_SECURE !== "false",
    sameSite: (c.env.AUTH_COOKIE_SAMESITE || "Strict") as "Strict" | "Lax" | "None",
    path: "/",
  };
  setCookie(c, "access_token", access, { ...opts, maxAge: ACCESS_TTL });
  setCookie(c, "refresh_token", refresh, { ...opts, maxAge: REFRESH_TTL });
}

// ---------- credentials (singleton row id=1) ----------
const parseCodes = (s: string | null): BackupCode[] => {
  try {
    return JSON.parse(s || "[]");
  } catch {
    return []; // legacy Python-repr value: re-init replaces it
  }
};

async function getCreds(env: Env): Promise<Creds | null> {
  const r = await env.DB.prepare("SELECT * FROM admin_credentials WHERE id = 1").first<Record<string, any>>();
  if (!r) return null;
  const key = env.TOTP_ENCRYPTION_KEY;
  return {
    email: r.email,
    password_hash: r.password_hash,
    totp_secret: await decryptSecret(r.totp_secret, r.totp_secret_enc, key),
    pending_totp_secret: await decryptSecret(r.pending_totp_secret ?? "", r.pending_totp_secret_enc, key),
    backup_codes: parseCodes(r.backup_codes),
    token_version: r.token_version ?? 0,
    last_refresh_jti: r.last_refresh_jti,
  };
}

async function requireCreds(env: Env): Promise<Creds> {
  const creds = await getCreds(env);
  if (!creds) throw new ApiError(404, "Admin credentials not initialized");
  return creds;
}

const generateBackupCodes = (n = 10) =>
  Array.from({ length: n }, () =>
    Array.from(crypto.getRandomValues(new Uint8Array(8)), (b) => BACKUP_CODE_ALPHABET[b % 32]).join(""),
  );

const hashCodes = async (codes: string[]) =>
  JSON.stringify(await Promise.all(codes.map(async (c) => ({ hash: await sha256Hex(c), used: false }))));

const updateCreds = (env: Env, set: string, ...args: unknown[]) =>
  env.DB.prepare(`UPDATE admin_credentials SET ${set} WHERE id = 1`).bind(...args).run();

async function consumeBackupCode(env: Env, creds: Creds, code: string): Promise<boolean> {
  const hash = await sha256Hex(code);
  const entry = creds.backup_codes.find((e) => e.hash === hash && !e.used);
  if (!entry) return false;
  entry.used = true;
  // Compare-and-swap on the old value so two concurrent uses can't both succeed.
  const res = await env.DB.prepare(
    "UPDATE admin_credentials SET backup_codes = ?, updated_at = ? WHERE id = 1 AND backup_codes = ?",
  ).bind(JSON.stringify(creds.backup_codes), nowIso(),
    JSON.stringify(creds.backup_codes.map((e) => (e === entry ? { ...e, used: false } : e)))).run();
  return res.meta.changes === 1;
}

/** Each TOTP step is accepted once, so an observed code cannot be replayed. */
async function claimTotpStep(env: Env, step: number): Promise<boolean> {
  const res = await env.DB.prepare(
    "UPDATE admin_credentials SET totp_last_step = ?1 WHERE id = 1 AND totp_last_step < ?1",
  ).bind(step).run();
  return res.meta.changes === 1;
}

// ---------- per-IP lockout ----------
async function checkLockout(env: Env, ip: string) {
  const r = await env.DB.prepare("SELECT locked_until FROM login_attempts WHERE ip = ?").bind(ip).first<{ locked_until: number | null }>();
  const remaining = (r?.locked_until ?? 0) - Math.floor(Date.now() / 1000);
  if (remaining > 0) {
    throw new ApiError(429, "Too many failed login attempts. Try again later.", { "Retry-After": String(remaining) });
  }
}

async function recordFailure(env: Env, ip: string) {
  const now = Math.floor(Date.now() / 1000);
  await env.DB.prepare(
    `INSERT INTO login_attempts (ip, fail_count, updated_at) VALUES (?1, 1, ?2)
     ON CONFLICT (ip) DO UPDATE SET fail_count = fail_count + 1, updated_at = ?2,
       locked_until = CASE WHEN fail_count + 1 >= ?3 THEN ?2 + ?4 ELSE locked_until END`,
  ).bind(ip, now, MAX_FAILED_ATTEMPTS, LOCKOUT_SECONDS).run();
}

const clearFailures = (env: Env, ip: string) =>
  env.DB.prepare("DELETE FROM login_attempts WHERE ip = ?").bind(ip).run();

// Verified when the account is unknown so response timing stays uniform.
let dummyHash: Promise<string> | undefined;
const burnPasswordCheck = async (pw: string) =>
  verifyPassword(await (dummyHash ??= hashPassword("dummy-password-for-timing-equality")), pw);

async function verifyMfa(env: Env, creds: Creds, code: string, ip: string) {
  let mfaOk: boolean;
  if (/^\d+$/.test(code)) {
    const step = await totpStep(creds.totp_secret, code);
    if (step !== null && !(await claimTotpStep(env, step))) {
      await recordFailure(env, ip); // still counts: a replay is what the guard stops
      throw new ApiError(401, "This code was already used. Wait for the next code in your authenticator app.");
    }
    mfaOk = step !== null;
  } else {
    mfaOk = await consumeBackupCode(env, creds, code); // single-use recovery code
  }
  if (!mfaOk) {
    await recordFailure(env, ip);
    throw new ApiError(401, "Invalid TOTP or backup code");
  }
  await clearFailures(env, ip);
}

/** Password + TOTP in one step (OAuth login page). Same lockout as /login. Returns the admin email. */
export async function verifyAdminLogin(env: Env, ip: string, email: string, password: string, code: string) {
  await checkLockout(env, ip);
  const creds = await getCreds(env);
  if (!creds || creds.email !== email.toLowerCase().trim()) {
    await burnPasswordCheck(password);
    throw new ApiError(401, "Invalid email or password");
  }
  if (!(await verifyPassword(creds.password_hash, password))) {
    await recordFailure(env, ip);
    throw new ApiError(401, "Invalid email or password");
  }
  if (!creds.totp_secret) throw new ApiError(500, "TOTP is not configured");
  if (!/^[0-9A-Z]{6,8}$/.test(code)) {
    await recordFailure(env, ip);
    throw new ApiError(401, "Invalid TOTP or backup code");
  }
  await verifyMfa(env, creds, code, ip);
  return creds.email;
}

/** Short-lived access cookie value so MCP tools can call the admin routes in-process. */
export const mintAccessToken = async (env: Env, email: string) =>
  (await issueToken(env, "access", 60, { sub: email })).token;

// ---------- routes (mounted at /admin) ----------
export const authRoutes = new Hono<AppEnv>();

authRoutes.post("/auth/init", async (c) => {
  const env = c.env;
  if (!env.BOOTSTRAP_SECRET) {
    throw new ApiError(500, "BOOTSTRAP_SECRET environment variable must be configured before init");
  }
  if (!safeStrEqual(c.req.header("x-bootstrap-secret") ?? "", env.BOOTSTRAP_SECRET)) {
    throw new ApiError(401, "Invalid bootstrap secret");
  }
  if (await getCreds(env)) throw new ApiError(409, "Admin credentials already initialized");
  if (!env.ADMIN_EMAIL || !env.ADMIN_PASSWORD) {
    throw new ApiError(500, "ADMIN_EMAIL and ADMIN_PASSWORD environment variables must be set");
  }

  const email = env.ADMIN_EMAIL.toLowerCase().trim();
  const totpSecret = generateTotpSecret();
  const [secretStored, secretEnc] = await encryptSecret(totpSecret, env.TOTP_ENCRYPTION_KEY);
  const codes = generateBackupCodes();
  const now = nowIso();
  await env.DB.prepare(
    `INSERT INTO admin_credentials (id, email, password_hash, totp_secret, totp_secret_enc,
       pending_totp_secret, pending_totp_secret_enc, backup_codes, token_version, created_at, updated_at)
     VALUES (1, ?, ?, ?, ?, '', 0, ?, 0, ?, ?)`,
  ).bind(email, await hashPassword(env.ADMIN_PASSWORD), secretStored, secretEnc, await hashCodes(codes), now, now).run();

  return c.json({
    message: "Admin credentials initialized successfully",
    email,
    totp_secret: totpSecret,
    otpauth_uri: provisioningUri(email, totpSecret, TOTP_ISSUER),
    backup_codes: codes,
  });
});

/** Sets the session cookies. Shared by the TOTP step and the local MFA-off path. */
async function startSession(c: Ctx, creds: Creds) {
  const access = await issueToken(c.env, "access", ACCESS_TTL, { sub: creds.email });
  const refresh = await issueToken(c.env, "refresh", REFRESH_TTL, { sub: creds.email, ver: creds.token_version });
  // Track this session's refresh token so its first refresh isn't flagged as reuse
  await updateCreds(c.env, "last_refresh_jti = ?, updated_at = ?", refresh.jti, nowIso());
  setAuthCookies(c, access.token, refresh.token);
  return c.json({ message: "Login successful", email: creds.email });
}

const LoginSchema = z.object({ email: z.email(), password: z.string().min(8) });

authRoutes.post("/login", async (c) => {
  const body = await parseBody(c, LoginSchema);
  const ip = clientIp(c);
  await checkLockout(c.env, ip);

  const creds = await getCreds(c.env);
  if (!creds || creds.email !== body.email.toLowerCase().trim()) {
    await burnPasswordCheck(body.password);
    throw new ApiError(401, "Invalid email or password");
  }
  if (!(await verifyPassword(creds.password_hash, body.password))) {
    await recordFailure(c.env, ip);
    throw new ApiError(401, "Invalid email or password");
  }

  // Local dev opt-out: no TOTP prompt when DISABLE_MFA=true (never set this in production).
  if (c.env.DISABLE_MFA === "true") return startSession(c, creds);

  const { token } = await issueToken(c.env, "preauth", PREAUTH_TTL, { sub: creds.email });
  return c.json({ message: "Please verify with TOTP code", email: creds.email, preauth_token: token });
});

const PreauthSchema = z.object({ preauth_token: z.string(), totp_code: z.string().regex(/^[0-9A-Z]{6,8}$/) });

authRoutes.post("/login/totp", async (c) => {
  const body = await parseBody(c, PreauthSchema);
  const ip = clientIp(c);
  await checkLockout(c.env, ip);

  let preauth: JwtClaims;
  try {
    preauth = await verifyToken(c.env, body.preauth_token, "preauth");
  } catch {
    throw new ApiError(401, "Login session expired, please login again");
  }

  const creds = await getCreds(c.env);
  if (!creds || creds.email !== preauth.sub) throw new ApiError(401, "Invalid credentials");
  // Fail closed: TOTP is always required for this admin
  if (!creds.totp_secret) {
    throw new ApiError(500, "TOTP is not configured. Contact support to re-initialize.");
  }

  await verifyMfa(c.env, creds, body.totp_code, ip);

  return startSession(c, creds);
});

authRoutes.post("/refresh", async (c) => {
  const token = getCookie(c, "refresh_token");
  if (!token) throw new ApiError(401, "Tokens required");
  const claims = await verifyToken(c.env, token, "refresh");
  if (!claims.sub) throw new ApiError(401, "Invalid refresh token");

  const creds = await getCreds(c.env);
  if (!creds || creds.email !== claims.sub) throw new ApiError(401, "Invalid refresh token");
  // Revoked (logout) after this token was issued
  if (claims.ver !== creds.token_version) throw new ApiError(401, "Refresh token revoked");
  // Reuse detection: a token other than the latest issued one is a replayed, rotated token
  if (creds.last_refresh_jti && creds.last_refresh_jti !== claims.jti) {
    await updateCreds(c.env, "token_version = token_version + 1");
    throw new ApiError(401, "Refresh token reuse detected; all sessions revoked");
  }

  const access = await issueToken(c.env, "access", ACCESS_TTL, { sub: claims.sub });
  const refresh = await issueToken(c.env, "refresh", REFRESH_TTL, { sub: claims.sub, ver: creds.token_version });
  await updateCreds(c.env, "last_refresh_jti = ?, updated_at = ?", refresh.jti, nowIso());

  setAuthCookies(c, access.token, refresh.token);
  return c.json({ message: "Token refreshed" });
});

authRoutes.post("/logout", async (c) => {
  const token = getCookie(c, "refresh_token");
  if (token) {
    const claims = await verifyJwt(token, jwtSecret(c.env), c.env.JWT_ISSUER, c.env.JWT_AUDIENCE);
    if (claims?.type === "refresh" && claims.sub) await updateCreds(c.env, "token_version = token_version + 1");
  }
  deleteCookie(c, "access_token", { path: "/" });
  deleteCookie(c, "refresh_token", { path: "/" });
  return c.json({ message: "Logged out successfully" });
});

authRoutes.get("/auth", requireAdmin, async (c) => {
  const creds = await requireCreds(c.env);
  return c.json({ email: creds.email, valid: true });
});

const TotpSchema = z.object({ totp_code: z.string().regex(/^\d{6}$/) });

authRoutes.post("/auth/totp/rotate", requireAdmin, async (c) => {
  const body = await parseBody(c, TotpSchema);
  const creds = await requireCreds(c.env);
  if (!creds.totp_secret || (await totpStep(creds.totp_secret, body.totp_code)) === null) {
    throw new ApiError(401, "Invalid TOTP code");
  }
  const secret = generateTotpSecret();
  const [stored, isEnc] = await encryptSecret(secret, c.env.TOTP_ENCRYPTION_KEY);
  await updateCreds(c.env, "pending_totp_secret = ?, pending_totp_secret_enc = ?, updated_at = ?", stored, isEnc, nowIso());
  return c.json({ totp_secret: secret, otpauth_uri: provisioningUri(creds.email, secret, TOTP_ISSUER) });
});

authRoutes.post("/auth/totp/confirm", requireAdmin, async (c) => {
  const body = await parseBody(c, TotpSchema);
  const creds = await requireCreds(c.env);
  const pending = creds.pending_totp_secret;
  if (!pending) throw new ApiError(400, "No pending TOTP secret. Start rotation first.");
  if ((await totpStep(pending, body.totp_code)) === null) {
    throw new ApiError(401, "Invalid TOTP code for the new device");
  }
  const [stored, isEnc] = await encryptSecret(pending, c.env.TOTP_ENCRYPTION_KEY);
  await updateCreds(c.env,
    "totp_secret = ?, totp_secret_enc = ?, pending_totp_secret = '', pending_totp_secret_enc = 0, totp_last_step = 0, updated_at = ?",
    stored, isEnc, nowIso());
  return c.json({ message: "TOTP secret updated successfully" });
});

authRoutes.post("/backup-codes", requireAdmin, async (c) => {
  await requireCreds(c.env);
  const codes = generateBackupCodes();
  await updateCreds(c.env, "backup_codes = ?, updated_at = ?", await hashCodes(codes), nowIso());
  return c.json({ backup_codes: codes });
});
