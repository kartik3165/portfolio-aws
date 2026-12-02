// /authorize for the MCP OAuth flow (claude.ai connectors, Claude Code, other MCP clients).
// The library validates the client/redirect/PKCE; this page shows who is asking and
// signs the admin in with email + password + TOTP (same checks and lockout as /admin/login).
import { AuthorizationError, CimdFetchError, type ConsentDescription, type OAuthHelpers } from "@cloudflare/workers-oauth-provider";
import { Hono } from "hono";
import { requireAdmin, verifyAdminLogin } from "./auth";
import { ApiError, type AppEnv, clientIp } from "./http";

export const SCOPE = "admin";

const esc = (v: string) => v.replace(/[&<>"']/g, (ch) => `&#${ch.charCodeAt(0)};`);

const CHECK = '<svg viewBox="0 0 20 20" aria-hidden="true"><path fill="currentColor" d="M16.7 5.3a1 1 0 0 1 0 1.4l-8 8a1 1 0 0 1-1.4 0l-4-4a1 1 0 1 1 1.4-1.4L8 12.6l7.3-7.3a1 1 0 0 1 1.4 0Z"/></svg>';
const CROSS = '<svg viewBox="0 0 20 20" aria-hidden="true"><path fill="currentColor" d="M5.3 5.3a1 1 0 0 1 1.4 0L10 8.6l3.3-3.3a1 1 0 1 1 1.4 1.4L11.4 10l3.3 3.3a1 1 0 0 1-1.4 1.4L10 11.4l-3.3 3.3a1 1 0 0 1-1.4-1.4L8.6 10 5.3 6.7a1 1 0 0 1 0-1.4Z"/></svg>';
const LOCK = '<svg viewBox="0 0 20 20" aria-hidden="true"><path fill="currentColor" fill-rule="evenodd" d="M10 2a4 4 0 0 0-4 4v2H5a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-6a2 2 0 0 0-2-2h-1V6a4 4 0 0 0-4-4Zm2 6V6a2 2 0 1 0-4 0v2h4Z" clip-rule="evenodd"/></svg>';

const CAN = [
  "Create and edit blog and project drafts",
  "Edit published blogs and projects",
  "Update skills, experience, research, achievements and bio",
  "Delete drafts and comments, upload images",
];
const CANNOT = ["Publish anything", "Delete published content", "Change your login or security settings"];

function page(d: ConsentDescription, handle: string, query: string, error = "", email = "") {
  const name = esc(d.clientName);
  const initial = esc((d.clientName.trim()[0] ?? "?").toUpperCase());
  const publisher = d.clientDomain
    ? `<span class="ok">${CHECK}</span><span>Verified publisher <strong>${esc(d.clientDomain)}</strong></span>`
    : `<span class="warn-i">!</span><span>Unverified app name (self-registered)</span>`;
  const li = (items: string[], icon: string, cls: string) =>
    items.map((t) => `<li><span class="${cls}">${icon}</span>${esc(t)}</li>`).join("");
  return `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>Authorize ${name} · Portfolio Admin</title>
<style>
  :root{--bg:#f9fafb;--card:#fff;--text:#111827;--muted:#6b7280;--line:#e5e7eb;--input:#d1d5db;--brand:#4f46e5;--brand-h:#4338ca;--ring:rgba(79,70,229,.25);--ok:#059669;--no:#dc2626;--soft:#f3f4f6;--err-bg:#fef2f2;--err-line:#fecaca;--err:#b91c1c;--warn-bg:#fffbeb;--warn-line:#fde68a;--warn:#92400e}
  @media (prefers-color-scheme:dark){:root{--bg:#0b0f19;--card:#111827;--text:#f3f4f6;--muted:#9ca3af;--line:#1f2937;--input:#374151;--brand:#6366f1;--brand-h:#818cf8;--ring:rgba(99,102,241,.35);--ok:#34d399;--no:#f87171;--soft:#1f2937;--err-bg:#2a1215;--err-line:#7f1d1d;--err:#fca5a5;--warn-bg:#271c0a;--warn-line:#78350f;--warn:#fcd34d}}
  *{box-sizing:border-box}
  body{margin:0;min-height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:2rem 1rem;background:var(--bg);color:var(--text);font:15px/1.5 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
  .brand{display:flex;align-items:center;gap:.5rem;color:var(--muted);font-size:.85rem;font-weight:600;letter-spacing:.02em;margin-bottom:1rem}
  .brand svg{width:1rem;height:1rem}
  .card{width:100%;max-width:27rem;background:var(--card);border:1px solid var(--line);border-radius:1rem;box-shadow:0 1px 2px rgba(0,0,0,.04),0 8px 24px rgba(0,0,0,.06);padding:1.75rem}
  .head{display:flex;align-items:center;gap:.9rem;margin-bottom:1.25rem}
  .avatar{flex:none;width:3rem;height:3rem;border-radius:.8rem;display:grid;place-items:center;background:var(--brand);color:#fff;font-weight:700;font-size:1.3rem}
  h1{margin:0;font-size:1.2rem;line-height:1.35;font-weight:700}
  .sub{margin:.15rem 0 0;color:var(--muted);font-size:.85rem}
  .facts{margin:0 0 1.25rem;padding:.75rem .9rem;border-radius:.6rem;background:var(--soft);font-size:.85rem;display:grid;gap:.4rem}
  .facts div{display:flex;gap:.5rem;align-items:center}
  .facts svg,.perm svg{width:1rem;height:1rem;flex:none}
  .ok{color:var(--ok);display:inline-flex}.no{color:var(--no);display:inline-flex}
  .warn-i{flex:none;width:1rem;height:1rem;border-radius:50%;background:var(--warn);color:var(--card);display:inline-grid;place-items:center;font-size:.7rem;font-weight:800}
  .note{margin:0 0 1rem;padding:.7rem .9rem;border-radius:.6rem;font-size:.85rem;border:1px solid}
  .note.warn{background:var(--warn-bg);border-color:var(--warn-line);color:var(--warn)}
  .note.err{background:var(--err-bg);border-color:var(--err-line);color:var(--err)}
  .perm{display:grid;grid-template-columns:1fr;gap:.75rem;margin-bottom:1.25rem}
  .perm h2{margin:0 0 .35rem;font-size:.72rem;text-transform:uppercase;letter-spacing:.06em;color:var(--muted)}
  .perm ul{margin:0;padding:0;list-style:none;display:grid;gap:.3rem;font-size:.88rem}
  .perm li{display:flex;gap:.5rem;align-items:flex-start}.perm li span{margin-top:.15rem}
  hr{border:0;border-top:1px solid var(--line);margin:0 0 1.1rem}
  label{display:block;font-size:.85rem;font-weight:600;margin:0 0 .3rem}
  .field{margin-bottom:.9rem}
  input{width:100%;padding:.6rem .75rem;font:inherit;color:var(--text);background:var(--card);border:1px solid var(--input);border-radius:.5rem;transition:border-color .15s,box-shadow .15s}
  input:focus{outline:0;border-color:var(--brand);box-shadow:0 0 0 3px var(--ring)}
  #code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;letter-spacing:.3em;font-size:1.05rem}
  .actions{display:flex;flex-direction:column;gap:.5rem;margin-top:1.2rem}
  button{font:inherit;font-weight:600;border-radius:.5rem;padding:.65rem 1rem;cursor:pointer;transition:background .15s,opacity .15s}
  .primary{background:var(--brand);color:#fff;border:1px solid transparent}.primary:hover{background:var(--brand-h)}
  .secondary{background:transparent;color:var(--muted);border:1px solid var(--line)}.secondary:hover{color:var(--text);background:var(--soft)}
  button:focus-visible{outline:0;box-shadow:0 0 0 3px var(--ring)}
  button[aria-disabled=true]{opacity:.6;cursor:progress}
  .foot{max-width:27rem;margin-top:1rem;color:var(--muted);font-size:.78rem;text-align:center}
</style></head><body>
<div class="brand">${LOCK}<span>Portfolio Admin</span></div>
<main class="card">
  <div class="head">
    <div class="avatar" aria-hidden="true">${initial}</div>
    <div><h1>${name} wants access to your portfolio</h1><p class="sub">Sign in as admin to approve.</p></div>
  </div>
  <div class="facts">
    <div>${publisher}</div>
    <div><span class="ok">${LOCK}</span><span>Access goes to <strong>${esc(d.redirectHost)}</strong></span></div>
  </div>
  ${d.redirectIsLoopback ? '<p class="note warn"><strong>This sends access to an app on your computer.</strong> Continue only if you just started connecting from it, e.g. Claude Code.</p>' : ""}
  <div class="perm">
    <div><h2>It can</h2><ul>${li(CAN, CHECK, "ok")}</ul></div>
    <div><h2>It cannot</h2><ul>${li(CANNOT, CROSS, "no")}</ul></div>
  </div>
  <hr>
  ${error ? `<p class="note err" role="alert">${esc(error)}</p>` : ""}
  <form method="post" id="f">
    <input type="hidden" name="handle" value="${esc(handle)}">
    <input type="hidden" name="query" value="${esc(query)}">
    <div class="field"><label for="email">Admin email</label>
      <input id="email" name="email" type="email" autocomplete="username" value="${esc(email)}" required ${email ? "" : "autofocus"}></div>
    <div class="field"><label for="password">Password</label>
      <input id="password" name="password" type="password" autocomplete="current-password" required ${email ? "autofocus" : ""}></div>
    <div class="field"><label for="code">Authenticator or backup code</label>
      <input id="code" name="code" inputmode="numeric" autocomplete="one-time-code" maxlength="8" placeholder="123456" required></div>
    <div class="actions">
      <button type="submit" class="primary" name="decision" value="approve">Allow access</button>
      <button type="submit" class="secondary" name="decision" value="deny" formnovalidate>Deny</button>
    </div>
  </form>
</main>
<p class="foot">Only approve if you started this connection. You can revoke access anytime in Admin → Settings.</p>
<script>
  // Submit once: a double click would spend the one-time code twice. (Not \`disabled\`:
  // that would drop the clicked button's decision value from the form.)
  var sent = false;
  document.getElementById("f").addEventListener("submit", function (e) {
    if (sent) return e.preventDefault();
    sent = true;
    this.querySelectorAll("button").forEach(function (b) { b.setAttribute("aria-disabled", "true"); });
  });
</script>
</body></html>`;
}

export const oauthRoutes = new Hono<AppEnv>();

async function render(oauth: OAuthHelpers, origin: string, query: string, error?: string, email?: string) {
  const req = await oauth.parseAuthRequest(new Request(`${origin}/authorize?${query}`));
  const details = await oauth.describeConsent(req); // first: a failed lookup leaves nothing in KV
  const consent = await oauth.beginConsent(req);
  consent.headers.set("Content-Type", "text/html; charset=utf-8");
  return new Response(page(details, consent.handle, query, error, email), { status: error ? 401 : 200, headers: consent.headers });
}

oauthRoutes.get("/authorize", (c) => {
  const url = new URL(c.req.url);
  return render(c.env.OAUTH_PROVIDER, url.origin, url.search.slice(1));
});

oauthRoutes.post("/authorize", async (c) => {
  const oauth = c.env.OAUTH_PROVIDER;
  const form = await c.req.formData();
  const field = (k: string) => String(form.get(k) ?? "");
  const handle = field("handle");

  if (field("decision") !== "approve") {
    const denied = await oauth.denyConsent(c.req.raw, handle);
    return new Response(null, { status: 302, headers: denied.headers });
  }

  let email: string;
  try {
    email = await verifyAdminLogin(c.env, clientIp(c), field("email"), field("password"), field("code").trim().toUpperCase());
  } catch (e) {
    if (!(e instanceof ApiError)) throw e;
    // Old handle is left to expire; a fresh page gets a fresh one.
    return render(oauth, new URL(c.req.url).origin, field("query"), String(e.detail), field("email"));
  }

  const approved = await oauth.approveConsent(c.req.raw, handle, { scope: [SCOPE] });
  const client = await oauth.lookupClient(approved.request.clientId);
  const { redirectTo } = await oauth.completeAuthorization({
    request: approved.request, // from storage, not from the form
    userId: email,
    metadata: { clientName: client?.clientName ?? approved.request.clientId }, // for the settings list
    scope: approved.request.scope,
    props: { email },
  });
  approved.headers.set("Location", redirectTo);
  return new Response(null, { status: 302, headers: approved.headers });
});

// ---------- connected apps (admin settings): list + revoke ----------
oauthRoutes.get("/admin/mcp/grants", requireAdmin, async (c) => {
  const { items } = await c.env.OAUTH_PROVIDER.listUserGrants(c.var.email, { limit: 1000 });
  return c.json(items.map((g) => ({
    id: g.id,
    client: g.metadata?.clientName ?? g.clientId,
    created_at: g.createdAt,
    expires_at: g.expiresAt ?? null,
  })));
});

// Revoking a grant also kills its access and refresh tokens.
oauthRoutes.delete("/admin/mcp/grants/:id", requireAdmin, async (c) => {
  await c.env.OAUTH_PROVIDER.revokeGrant(c.req.param("id"), c.var.email);
  return c.json({ message: "Access revoked" });
});

oauthRoutes.onError((err) => {
  if (err instanceof AuthorizationError && err.redirectTo) return Response.redirect(err.redirectTo, 302);
  if (err instanceof AuthorizationError || err instanceof CimdFetchError) {
    const msg = err instanceof AuthorizationError ? err.description : "This app could not be verified.";
    return new Response(`${esc(msg ?? "Invalid request")}\n\nStart connecting again from your app.`, {
      status: 400,
      headers: { "Content-Type": "text/plain; charset=utf-8" },
    });
  }
  throw err;
});
