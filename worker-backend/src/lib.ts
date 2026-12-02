// Crypto + id helpers. WebCrypto only, so this runs in Workers and Node (tests).
const enc = new TextEncoder();

export const b64 = (buf: ArrayBuffer | Uint8Array) =>
  btoa(String.fromCharCode(...new Uint8Array(buf)));
export const unb64 = (s: string) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
const b64url = (buf: ArrayBuffer | Uint8Array) =>
  b64(buf).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const unb64url = (s: string) => unb64(s.replace(/-/g, "+").replace(/_/g, "/"));

export function timingSafeEqual(a: Uint8Array, b: Uint8Array): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}
export const safeStrEqual = (a: string, b: string) => timingSafeEqual(enc.encode(a), enc.encode(b));

export async function sha256Hex(s: string): Promise<string> {
  const d = await crypto.subtle.digest("SHA-256", enc.encode(s));
  return [...new Uint8Array(d)].map((x) => x.toString(16).padStart(2, "0")).join("");
}

/** RFC 9562 UUIDv7: time-ordered, like Python's uuid6.uuid7 used before. */
export function uuid7(): string {
  const b = crypto.getRandomValues(new Uint8Array(16));
  const ts = Date.now();
  for (let i = 0; i < 6; i++) b[i] = Math.floor(ts / 2 ** (8 * (5 - i))) & 0xff;
  b[6] = (b[6] & 0x0f) | 0x70;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

// --- Passwords: PBKDF2-SHA256. Iteration count is stored per hash, so changing it needs /admin/auth/init again ---
// ponytail: 25k keeps login inside Workers CPU limits; TOTP + per-IP lockout cover brute force
const PBKDF2_ITER = 25_000;

async function pbkdf2(password: string, salt: Uint8Array, iter: number): Promise<Uint8Array> {
  const key = await crypto.subtle.importKey("raw", enc.encode(password), "PBKDF2", false, ["deriveBits"]);
  const bits = await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations: iter }, key, 256);
  return new Uint8Array(bits);
}

export async function hashPassword(password: string): Promise<string> {
  const salt = crypto.getRandomValues(new Uint8Array(16));
  return `pbkdf2$${PBKDF2_ITER}$${b64(salt)}$${b64(await pbkdf2(password, salt, PBKDF2_ITER))}`;
}

export async function verifyPassword(stored: string, password: string): Promise<boolean> {
  const [scheme, iter, salt, hash] = stored.split("$");
  if (scheme !== "pbkdf2" || !hash) return false;
  return timingSafeEqual(await pbkdf2(password, unb64(salt), Number(iter)), unb64(hash));
}

// --- TOTP (RFC 6238, SHA-1, 6 digits, 30s) ---
const B32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";

export function base32Encode(bytes: Uint8Array): string {
  let bits = 0, val = 0, out = "";
  for (const byte of bytes) {
    val = (val << 8) | byte;
    bits += 8;
    while (bits >= 5) { out += B32[(val >>> (bits - 5)) & 31]; bits -= 5; }
  }
  if (bits > 0) out += B32[(val << (5 - bits)) & 31];
  return out;
}

function base32Decode(s: string): Uint8Array {
  let bits = 0, val = 0;
  const out: number[] = [];
  for (const ch of s.replace(/=+$/, "").toUpperCase()) {
    const i = B32.indexOf(ch);
    if (i < 0) throw new Error("bad base32");
    val = (val << 5) | i;
    bits += 5;
    if (bits >= 8) { out.push((val >>> (bits - 8)) & 0xff); bits -= 8; }
  }
  return new Uint8Array(out);
}

export const generateTotpSecret = () => base32Encode(crypto.getRandomValues(new Uint8Array(20)));

export async function hotp(secret: string, counter: number): Promise<string> {
  const msg = new Uint8Array(8);
  new DataView(msg.buffer).setBigUint64(0, BigInt(counter));
  const key = await crypto.subtle.importKey("raw", base32Decode(secret), { name: "HMAC", hash: "SHA-1" }, false, ["sign"]);
  const h = new Uint8Array(await crypto.subtle.sign("HMAC", key, msg));
  const o = h[19] & 0xf;
  const code = (((h[o] & 0x7f) << 24) | (h[o + 1] << 16) | (h[o + 2] << 8) | h[o + 3]) % 1_000_000;
  return code.toString().padStart(6, "0");
}

/** Time-step a valid code belongs to (±window steps), or null. */
export async function totpStep(secret: string, code: string, window = 1, now = Date.now()): Promise<number | null> {
  if (!secret || !/^\d{6}$/.test(code)) return null;
  const step = Math.floor(now / 30_000);
  for (let s = step - window; s <= step + window; s++) {
    if (safeStrEqual(await hotp(secret, s), code)) return s;
  }
  return null;
}

export const provisioningUri = (email: string, secret: string, issuer: string) =>
  `otpauth://totp/${encodeURIComponent(issuer)}:${encodeURIComponent(email)}?secret=${secret}&issuer=${encodeURIComponent(issuer)}`;

// --- TOTP secret at rest: AES-256-GCM, "iv.ciphertext" base64 ---
const aesKey = (keyB64: string) => crypto.subtle.importKey("raw", unb64(keyB64), "AES-GCM", false, ["encrypt", "decrypt"]);

export async function encryptSecret(value: string, keyB64?: string): Promise<[string, number]> {
  if (!keyB64) return [value, 0];
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, await aesKey(keyB64), enc.encode(value));
  return [`${b64(iv)}.${b64(ct)}`, 1];
}

export async function decryptSecret(value: string, encrypted: unknown, keyB64?: string): Promise<string> {
  if (!value || !encrypted || !keyB64) return value;
  const [iv, ct] = value.split(".");
  const pt = await crypto.subtle.decrypt({ name: "AES-GCM", iv: unb64(iv) }, await aesKey(keyB64), unb64(ct));
  return new TextDecoder().decode(pt);
}

// --- JWT HS256 ---
export type JwtClaims = Record<string, unknown> & { sub?: string; exp?: number; iat?: number; jti?: string; type?: string };

const hmacKey = (secret: string) =>
  crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign", "verify"]);

export async function signJwt(claims: JwtClaims, secret: string): Promise<string> {
  const head = b64url(enc.encode(JSON.stringify({ alg: "HS256", typ: "JWT" })));
  const body = b64url(enc.encode(JSON.stringify(claims)));
  const sig = await crypto.subtle.sign("HMAC", await hmacKey(secret), enc.encode(`${head}.${body}`));
  return `${head}.${body}.${b64url(sig)}`;
}

/** Returns claims if signature, alg, exp, iss and aud are valid; else null. */
export async function verifyJwt(token: string, secret: string, iss: string, aud: string): Promise<JwtClaims | null> {
  try {
    const [head, body, sig] = token.split(".");
    if (!sig || JSON.parse(new TextDecoder().decode(unb64url(head))).alg !== "HS256") return null;
    const ok = await crypto.subtle.verify("HMAC", await hmacKey(secret), unb64url(sig), enc.encode(`${head}.${body}`));
    if (!ok) return null;
    const c = JSON.parse(new TextDecoder().decode(unb64url(body))) as JwtClaims;
    const now = Math.floor(Date.now() / 1000);
    if (typeof c.exp !== "number" || c.exp <= now || typeof c.iat !== "number") return null;
    if (c.iss !== iss || c.aud !== aud) return null;
    return c;
  } catch {
    return null;
  }
}
