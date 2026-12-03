import type { OAuthHelpers } from "@cloudflare/workers-oauth-provider";
import type { Context } from "hono";
import type { ContentfulStatusCode } from "hono/utils/http-status";
import { z } from "zod";

export type Env = {
  DB: D1Database;
  BUCKET: R2Bucket;
  SITE_URL: string;
  ALLOWED_ORIGINS?: string;
  R2_PUBLIC_BASE_URL: string;
  JWT_SECRET: string;
  JWT_ISSUER: string;
  JWT_AUDIENCE: string;
  AUTH_COOKIE_SECURE: string;
  AUTH_COOKIE_SAMESITE: string;
  ADMIN_EMAIL?: string;
  ADMIN_PASSWORD?: string;
  BOOTSTRAP_SECRET?: string;
  TOTP_ENCRYPTION_KEY?: string;
  /** Local dev only: "true" skips the TOTP step after a correct password. */
  DISABLE_MFA?: string;
  OAUTH_KV: KVNamespace;
  OAUTH_PROVIDER: OAuthHelpers; // injected by OAuthProvider
};

export type AppEnv = { Bindings: Env; Variables: { email: string } };
export type Ctx = Context<AppEnv>;

/** Rendered as {"detail": ...} like FastAPI's HTTPException, so the frontend is unchanged. */
export class ApiError extends Error {
  constructor(
    public status: ContentfulStatusCode,
    public detail: unknown,
    public headers?: Record<string, string>,
  ) {
    super(typeof detail === "string" ? detail : "error");
  }
}

export async function parseBody<T extends z.ZodType>(c: Ctx, schema: T): Promise<z.infer<T>> {
  let raw: unknown;
  try {
    raw = await c.req.json();
  } catch {
    throw new ApiError(422, "Invalid JSON body");
  }
  const r = schema.safeParse(raw);
  if (!r.success) {
    throw new ApiError(422, r.error.issues.map((i) => ({ loc: ["body", ...i.path], msg: i.message })));
  }
  return r.data;
}

export const clientIp = (c: Ctx) => c.req.header("cf-connecting-ip") ?? "unknown";

export const nowIso = () => new Date().toISOString();

export function allowedOrigins(env: Env): Set<string> {
  const site = (env.SITE_URL || "https://example.com").replace(/\/+$/, "");
  const host = site.replace(/^https?:\/\//, "");
  const origins = new Set([
    site,
    `https://www.${host}`,
    `https://admin.${host}`,
    `https://www.admin.${host}`,
    "https://portfolio-frontend-admin.pages.dev",
  ]);
  for (const o of (env.ALLOWED_ORIGINS ?? "").split(",")) {
    const t = o.trim().replace(/\/+$/, "");
    if (t) origins.add(t);
  }
  return origins;
}
