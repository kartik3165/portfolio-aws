import { OAuthProvider } from "@cloudflare/workers-oauth-provider";
import { Hono } from "hono";
import { cors } from "hono/cors";
import { authRoutes } from "./auth";
import { adminRoutes, publicRoutes } from "./content";
import { ApiError, type AppEnv, type Env, allowedOrigins, clientIp } from "./http";
import { mcpApp } from "./mcp";
import { SCOPE, oauthRoutes } from "./oauth";

const app = new Hono<AppEnv>();

const SECURITY_HEADERS: Record<string, string> = {
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "SAMEORIGIN",
  "Referrer-Policy": "strict-origin-when-cross-origin",
  "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
};

app.use("*", async (c, next) => {
  await next();
  for (const [k, v] of Object.entries(SECURITY_HEADERS)) if (!c.res.headers.has(k)) c.res.headers.set(k, v);
});

app.use("*", (c, next) =>
  cors({
    origin: (origin) => (allowedOrigins(c.env).has(origin) ? origin : null),
    credentials: true,
    allowMethods: ["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allowHeaders: ["Authorization", "Content-Type", "x-bootstrap-secret"],
  })(c, next),
);

// CSRF guard: auth cookies are SameSite=None in prod, so a foreign site can make the
// browser send them on "simple" requests that skip preflight. Browsers always send
// Origin on those, so reject unsafe /admin requests from origins not allowed.
// No Origin (curl, server tools) means no ambient browser cookies: let through.
const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);
app.use("/admin/*", async (c, next) => {
  const origin = c.req.header("origin");
  if (UNSAFE.has(c.req.method) && origin && !allowedOrigins(c.env).has(origin)) {
    return c.json({ detail: "Origin not allowed" }, 403);
  }
  await next();
});

// Per-IP fixed-window limits on sensitive POSTs only (most specific prefix first).
const RATE_RULES: [prefix: string, limit: number, windowSec: number][] = [
  ["/admin/login/totp", 10, 60],
  ["/admin/login", 10, 60],
  ["/admin/auth/init", 5, 300],
  ["/authorize", 10, 60],
  ["/public/comment/", 30, 600],
];

app.use("*", async (c, next) => {
  const rule = c.req.method === "POST" && RATE_RULES.find(([p]) => c.req.path.startsWith(p));
  if (!rule) return next();
  const [prefix, limit, win] = rule;
  const now = Math.floor(Date.now() / 1000);
  const start = now - (now % win);
  let count: number;
  try {
    const row = await c.env.DB.prepare(
      `INSERT INTO rate_limits (pk, sk, requests, expires_at) VALUES (?, ?, 1, ?)
       ON CONFLICT (pk, sk) DO UPDATE SET requests = requests + 1 RETURNING requests`,
    ).bind(`RATE#${clientIp(c)}`, `${prefix}#${start}`, start + win).first<{ requests: number }>();
    count = row!.requests;
    c.executionCtx.waitUntil(c.env.DB.prepare("DELETE FROM rate_limits WHERE expires_at < ?").bind(now).run());
  } catch (e) {
    console.error("Rate limit check failed", e); // fail open so limiting never takes the API down
    return next();
  }
  if (count > limit) {
    return c.json({ detail: "Too many requests. Please try again later." }, 429, {
      "Retry-After": String(Math.max(1, start + win - now)),
    });
  }
  await next();
});

app.route("/admin", authRoutes);
app.route("/admin", adminRoutes);
app.route("/public", publicRoutes);
app.route("/", oauthRoutes);

app.notFound((c) => c.json({ detail: "Not Found" }, 404));

app.onError((err, c) => {
  if (err instanceof ApiError) return c.json({ detail: err.detail }, err.status, err.headers);
  console.error(err);
  return c.json({ detail: "Internal Server Error" }, 500);
});

// OAuth 2.1 for the MCP endpoint: /mcp needs a bearer token; discovery, /oauth/token and
// /oauth/register are served by the library; everything else (incl. /authorize) goes to app.
// The resource URL is the origin the request came in on (workers.dev, custom domain or
// localhost), so no URL config; one provider per origin.
const providers = new Map<string, OAuthProvider<Env>>();
const providerFor = (origin: string) => {
  let p = providers.get(origin);
  if (!p) {
    p = new OAuthProvider<Env>({
      apiRoute: "/mcp",
      apiHandler: mcpApp as unknown as ExportedHandler<Env> & { fetch: NonNullable<ExportedHandler<Env>["fetch"]> },
      defaultHandler: app as unknown as ExportedHandler<Env>,
      authorizeEndpoint: "/authorize",
      tokenEndpoint: "/oauth/token",
      clientRegistrationEndpoint: "/oauth/register",
      clientIdMetadataDocumentEnabled: true,
      scopesSupported: [SCOPE, "offline_access"],
      resourceMetadata: { resource: `${origin}/mcp`, resource_name: "Portfolio admin" },
    });
    providers.set(origin, p);
  }
  return p;
};

export { app };
export default {
  fetch: (req: Request, env: Env, ctx: ExecutionContext) => providerFor(new URL(req.url).origin).fetch(req, env, ctx),
} satisfies ExportedHandler<Env>;
