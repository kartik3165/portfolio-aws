// MCP server (Streamable HTTP, stateless JSON responses) for the admin.
// Reached only through OAuthProvider, which has already checked the bearer token
// and puts the admin's email in ctx.props. Tools call the existing admin routes
// in-process, so validation and side effects stay in one place (content.ts).
// Publishing is not possible here: creates are forced to drafts and updates
// cannot touch is_draft.
import { Hono } from "hono";
import { z } from "zod";
import { mintAccessToken } from "./auth";
import { BioUpdate, BlogCreate, BlogUpdate, PROFILE_SHAPES, ProjectCreate, ProjectUpdate, adminRoutes, publicRoutes } from "./content";
import { ApiError, type AppEnv, type Ctx, type Env } from "./http";

// The admin + public routes, without the browser middleware (CORS/CSRF) of index.ts.
const inner = new Hono<AppEnv>().route("/admin", adminRoutes).route("/public", publicRoutes);
inner.onError((err, c) => {
  if (err instanceof ApiError) return c.json({ detail: err.detail }, err.status);
  console.error(err);
  return c.json({ detail: "Internal Server Error" }, 500);
});

class ToolError extends Error {}

type Api = (method: string, path: string, body?: unknown) => Promise<any>;

const makeApi = (env: Env, ctx: Ctx["executionCtx"], email: string): Api => async (method, path, body) => {
  const headers = new Headers({ Cookie: `access_token=${await mintAccessToken(env, email)}` });
  let payload: BodyInit | undefined;
  if (body instanceof FormData) payload = body;
  else if (body !== undefined) {
    payload = JSON.stringify(body);
    headers.set("Content-Type", "application/json");
  }
  const res = await inner.fetch(new Request(`https://internal${path}`, { method, headers, body: payload }), env, ctx);
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new ToolError(JSON.stringify((data as any)?.detail ?? `HTTP ${res.status}`));
  return data;
};

const enc = encodeURIComponent;
const str = z.string();
const Id = z.object({ id: str.describe("Item id") });
const IdOrSlug = z.object({ id: str.describe("Item id or slug") });
const withoutDraft = <T extends z.ZodRawShape>(o: z.ZodObject<T>) => o.omit({ is_draft: true } as any);

async function deleteDraft(api: Api, kind: "blog" | "projects", id: string) {
  const item = await api("GET", `/admin/${kind}/${enc(id)}`);
  if (item.is_draft !== true) throw new ToolError("Only drafts can be deleted from MCP; this item is published.");
  return api("DELETE", `/admin/${kind}/${enc(item.id)}`);
}

type Tool = { description: string; input: z.ZodObject<any>; call: (api: Api, a: any) => Promise<unknown> };

const TOOLS: Record<string, Tool> = {
  // ---- blogs ----
  list_blogs: {
    description: "List all blogs (drafts and published) without their content.",
    input: z.object({}),
    call: async (api) =>
      (await api("GET", "/admin/blog")).map(({ id, slug, title, date, tags, is_draft }: any) => ({ id, slug, title, date, tags, is_draft })),
  },
  get_blog: { description: "Get one blog (draft or published) with full markdown content.", input: IdOrSlug, call: (api, a) => api("GET", `/admin/blog/${enc(a.id)}`) },
  create_blog_draft: {
    description: "Create a blog as a DRAFT (never published). content is markdown. Publishing is done by the admin in the UI.",
    input: withoutDraft(BlogCreate),
    call: (api, a) => api("POST", "/admin/blog", { ...a, is_draft: true }),
  },
  update_blog: {
    description: "Update fields of a blog by id or slug. Omitted fields stay unchanged. Cannot change draft/published status. Edits to a published blog are live immediately.",
    input: IdOrSlug.extend(withoutDraft(BlogUpdate).shape),
    call: (api, { id, ...rest }) => api("PUT", `/admin/blog/${enc(id)}`, rest),
  },
  delete_blog_draft: { description: "Delete a DRAFT blog (and its comments). Refuses published blogs.", input: IdOrSlug, call: (api, a) => deleteDraft(api, "blog", a.id) },

  // ---- projects ----
  list_projects: { description: "List all projects (drafts and published) as summaries.", input: z.object({}), call: (api) => api("GET", "/admin/projects") },
  get_project: { description: "Get one project (draft or published) with all fields.", input: IdOrSlug, call: (api, a) => api("GET", `/admin/projects/${enc(a.id)}`) },
  create_project_draft: {
    description: "Create a project as a DRAFT (never published). All fields are required; use \"\" or [] when unknown. architectureMermaid is optional mermaid source.",
    input: withoutDraft(ProjectCreate),
    call: (api, a) => api("POST", "/admin/projects", { ...a, is_draft: true }),
  },
  update_project: {
    description: "Update fields of a project by id (not slug). Omitted fields stay unchanged. Cannot change draft/published status. Edits to a published project are live immediately.",
    input: Id.extend(withoutDraft(ProjectUpdate).shape),
    call: (api, { id, ...rest }) => api("PUT", `/admin/projects/${enc(id)}`, rest),
  },
  delete_project_draft: { description: "Delete a DRAFT project. Refuses published projects.", input: IdOrSlug, call: (api, a) => deleteDraft(api, "projects", a.id) },

  // ---- comments ----
  list_comments: { description: "List comments on a blog.", input: z.object({ blog_id: str }), call: (api, a) => api("GET", `/public/comment/${enc(a.blog_id)}`) },
  delete_comment: {
    description: "Delete a comment from a blog.",
    input: z.object({ blog_id: str, comment_id: str }),
    call: (api, a) => api("DELETE", `/admin/comment/${enc(a.blog_id)}/${enc(a.comment_id)}`),
  },

  // ---- skills (live immediately) ----
  list_skills: { description: "List skills.", input: z.object({}), call: (api) => api("GET", "/public/skill") },
  add_skill: { description: "Add a skill (live immediately).", input: z.object({ skill: str }), call: (api, a) => api("POST", "/admin/skill/add", a) },
  remove_skill: { description: "Remove a skill (live immediately).", input: z.object({ skill: str }), call: (api, a) => api("POST", "/admin/skill/remove", a) },

  // ---- bio (live immediately) ----
  get_bio: { description: "Get the bio.", input: z.object({}), call: (api) => api("GET", "/public/bio") },
  update_bio: {
    description: "REPLACE the whole bio (live immediately). Call get_bio first and send every field.",
    input: BioUpdate,
    call: (api, a) => api("PUT", "/admin/bio", a),
  },

  // ---- uploads ----
  upload_file: {
    description: "Upload an image/PDF/video to storage and get its public URL (for blog image/gallery, project coverImage/screenshots). Allowed: jpg, jpeg, png, gif, webp, avif, ico, pdf, mp4, webm; max 10 MB.",
    input: z.object({
      filename: str.describe("Name with extension, e.g. cover.png"),
      folder: str.regex(/^[\w-]{1,50}$/).describe("Folder, e.g. blogs or projects"),
      content_base64: str.describe("File bytes, base64"),
    }),
    call: (api, a) => {
      let bytes: Uint8Array;
      try {
        bytes = Uint8Array.from(atob(a.content_base64), (ch) => ch.charCodeAt(0));
      } catch {
        throw new ToolError("content_base64 is not valid base64");
      }
      const form = new FormData();
      form.set("file", new File([bytes], a.filename));
      form.set("folder", a.folder);
      return api("POST", "/admin/upload/upload-file", form);
    },
  },
};

// ---- profile collections: list / create / update (live immediately; no delete from MCP) ----
for (const [path, shape] of Object.entries(PROFILE_SHAPES)) {
  const Create = z.object(shape);
  TOOLS[`list_${path}`] = { description: `List ${path} items.`, input: z.object({}), call: (api) => api("GET", `/public/${path}`) };
  TOOLS[`create_${path}`] = { description: `Add a ${path} item (live immediately).`, input: Create, call: (api, a) => api("POST", `/admin/${path}`, a) };
  TOOLS[`update_${path}`] = {
    description: `Update fields of a ${path} item by id (live immediately). Omitted fields stay unchanged.`,
    input: Id.extend(Create.partial().shape),
    call: (api, { id, ...rest }) => api("PUT", `/admin/${path}/${enc(id)}`, rest),
  };
}

const TOOL_LIST = Object.entries(TOOLS).map(([name, t]) => ({
  name,
  description: t.description,
  inputSchema: z.toJSONSchema(t.input, { io: "input" }),
}));

// ---- JSON-RPC ----
const PROTOCOL_VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26"];
type Rpc = { jsonrpc: "2.0"; id?: string | number | null; method?: string; params?: any };

const ok = (id: Rpc["id"], result: unknown) => ({ jsonrpc: "2.0", id, result });
const fail = (id: Rpc["id"], code: number, message: string) => ({ jsonrpc: "2.0", id, error: { code, message } });

async function callTool(api: Api, name: string, args: unknown) {
  const tool = TOOLS[name];
  if (!tool) return null;
  const text = (v: unknown, isError = false) => ({ content: [{ type: "text", text: typeof v === "string" ? v : JSON.stringify(v, null, 2) }], isError });
  const parsed = tool.input.safeParse(args ?? {});
  if (!parsed.success) return text(parsed.error.issues.map((i) => `${i.path.join(".")}: ${i.message}`).join("\n"), true);
  try {
    return text(await tool.call(api, parsed.data));
  } catch (e) {
    if (e instanceof ToolError) return text(e.message, true);
    throw e;
  }
}

export async function handleRpc(msg: Rpc, api: Api) {
  const { id, method, params } = msg;
  switch (method) {
    case "initialize":
      return ok(id, {
        protocolVersion: PROTOCOL_VERSIONS.includes(params?.protocolVersion) ? params.protocolVersion : PROTOCOL_VERSIONS[0],
        capabilities: { tools: {} },
        serverInfo: { name: "portfolio-admin", version: "1.0.0" },
        instructions: "Portfolio admin. Blogs and projects are created as drafts; the admin publishes them in the admin UI.",
      });
    case "ping":
      return ok(id, {});
    case "tools/list":
      return ok(id, { tools: TOOL_LIST });
    case "tools/call": {
      const result = await callTool(api, params?.name, params?.arguments);
      return result ? ok(id, result) : fail(id, -32602, `Unknown tool: ${params?.name}`);
    }
    default:
      return fail(id, -32601, `Method not found: ${method}`);
  }
}

export const mcpApp = new Hono<AppEnv>();

mcpApp.post("/mcp", async (c) => {
  const email = (c.executionCtx as { props?: { email?: string } }).props?.email;
  if (!email) return c.json({ detail: "Unauthorized" }, 401); // OAuthProvider normally answers this first
  const msg = (await c.req.json().catch(() => null)) as Rpc | null;
  if (!msg || typeof msg !== "object" || Array.isArray(msg) || msg.jsonrpc !== "2.0") {
    return c.json(fail(null, -32700, "Parse error"), 400);
  }
  if (msg.id === undefined) return c.body(null, 202); // notification
  return c.json(await handleRpc(msg, makeApi(c.env, c.executionCtx, email)));
});

// No server-initiated stream and no sessions.
mcpApp.all("/mcp", (c) => c.body(null, 405, { Allow: "POST" }));
