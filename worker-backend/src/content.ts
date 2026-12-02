import { Hono } from "hono";
import { z } from "zod";
import { requireAdmin } from "./auth";
import { ApiError, type AppEnv, type Env, nowIso, parseBody } from "./http";
import { uuid7 } from "./lib";

export const publicRoutes = new Hono<AppEnv>(); // mounted at /public
export const adminRoutes = new Hono<AppEnv>(); // mounted at /admin; every route uses requireAdmin

type Row = Record<string, any>;

// ---------- helpers ----------
const parseJson = (s: unknown, fallback: any) => {
  try {
    return typeof s === "string" && s ? JSON.parse(s) : fallback;
  } catch {
    return fallback;
  }
};
const pick = (o: Row, keys: string[]) => Object.fromEntries(keys.filter((k) => k in o).map((k) => [k, o[k]]));
const omit = (o: Row, ...keys: string[]) => Object.fromEntries(Object.entries(o).filter(([k]) => !keys.includes(k)));
const defined = (o: Row) => Object.fromEntries(Object.entries(o).filter(([, v]) => v != null));

/** Every field optional and nullable (null = leave unchanged), like the Pydantic *Update models. */
const loose = <S extends z.ZodRawShape>(shape: S) =>
  z.object(
    Object.fromEntries(Object.entries(shape).map(([k, v]) => [k, (v as z.ZodType).nullish()])),
  ) as unknown as z.ZodObject<{ [K in keyof S]: z.ZodOptional<z.ZodNullable<S[K]>> }>;

const all = async (env: Env, sql: string, ...args: unknown[]) =>
  (await env.DB.prepare(sql).bind(...args).all<Row>()).results;
const first = (env: Env, sql: string, ...args: unknown[]) => env.DB.prepare(sql).bind(...args).first<Row>();
const run = (env: Env, sql: string, ...args: unknown[]) => env.DB.prepare(sql).bind(...args).run();

/** UPDATE with column names from a zod-parsed (whitelisted) object. */
const updateRow = (env: Env, table: string, id: string, cols: Row) => {
  const keys = Object.keys(cols);
  return run(env, `UPDATE ${table} SET ${keys.map((k) => `${k} = ?`).join(", ")} WHERE id = ?`, ...keys.map((k) => cols[k]), id);
};

async function slugGuard<T>(p: Promise<T>): Promise<T> {
  try {
    return await p;
  } catch (e) {
    if (String(e).includes("UNIQUE constraint failed")) throw new ApiError(400, "Slug already exists");
    throw e;
  }
}

const str = z.string();
const strs = z.array(z.string());

// ---------- blogs ----------
const toBlog = (r: Row) => ({
  id: r.id,
  slug: r.slug,
  title: r.title,
  excerpt: r.excerpt,
  author: r.author,
  date: r.date,
  readtime: r.readtime,
  image: r.image ?? "",
  gallery: parseJson(r.gallery, []),
  tags: parseJson(r.tags, []),
  content: r.content,
  is_draft: !!r.is_draft,
  created_at: r.created_at,
  updated_at: r.updated_at,
});

const listBlogs = async (env: Env, drafts: boolean) =>
  (await all(env, `SELECT * FROM blogs ${drafts ? "" : "WHERE IFNULL(is_draft, 0) = 0"} ORDER BY created_at DESC`)).map(toBlog);

const getBlog = async (env: Env, idOrSlug: string, publishedOnly: boolean) => {
  const r = await first(env,
    `SELECT * FROM blogs WHERE (id = ?1 OR slug = ?1) ${publishedOnly ? "AND IFNULL(is_draft, 0) = 0" : ""}`, idOrSlug);
  return r ? toBlog(r) : null;
};

const blogShape = {
  slug: str.max(200),
  title: str.max(255),
  excerpt: str.max(1000),
  author: str.max(200),
  date: str.max(50),
  readtime: str.max(50),
  image: str.max(1000),
  is_draft: z.boolean(),
  gallery: strs,
  tags: strs,
  content: str.max(200_000),
};
export const BlogCreate = z.object({ ...blogShape, is_draft: z.boolean().default(false), gallery: strs.default([]), tags: strs.default([]) });
export const BlogUpdate = loose(blogShape);

const blogCols = (b: Row): Row => ({
  ...b,
  ...(b.gallery !== undefined && { gallery: JSON.stringify(b.gallery) }),
  ...(b.tags !== undefined && { tags: JSON.stringify(b.tags) }),
  ...(b.is_draft !== undefined && { is_draft: b.is_draft ? 1 : 0 }),
});

publicRoutes.get("/blog", async (c) => c.json((await listBlogs(c.env, false)).map((b) => omit(b, "is_draft"))));

publicRoutes.get("/blog/:slug", async (c) => {
  const blog = await getBlog(c.env, c.req.param("slug"), true);
  if (!blog) throw new ApiError(404, "Blog not found");
  return c.json(omit(blog, "is_draft"));
});

adminRoutes.get("/blog", requireAdmin, async (c) => c.json(await listBlogs(c.env, true)));

adminRoutes.get("/blog/:id", requireAdmin, async (c) => {
  const blog = await getBlog(c.env, c.req.param("id"), false); // id or slug, drafts included
  if (!blog) throw new ApiError(404, "Blog not found");
  return c.json(blog);
});

adminRoutes.post("/blog", requireAdmin, async (c) => {
  const b = await parseBody(c, BlogCreate);
  const id = uuid7();
  const now = nowIso();
  const cols = blogCols(b);
  await slugGuard(run(c.env,
    `INSERT INTO blogs (id, slug, title, excerpt, author, date, readtime, image, gallery, tags, content, is_draft, created_at, updated_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
    id, cols.slug, cols.title, cols.excerpt, cols.author, cols.date, cols.readtime, cols.image,
    cols.gallery, cols.tags, cols.content, cols.is_draft, now, now));
  return c.json(await getBlog(c.env, id, false));
});

adminRoutes.put("/blog/:id", requireAdmin, async (c) => {
  const updates = defined(await parseBody(c, BlogUpdate));
  const current = await getBlog(c.env, c.req.param("id"), false); // accepts id or slug
  if (!current) throw new ApiError(404, "Blog not found");
  await slugGuard(updateRow(c.env, "blogs", current.id, { ...blogCols(updates), updated_at: nowIso() }));
  return c.json(await getBlog(c.env, current.id, false));
});

adminRoutes.delete("/blog/:id", requireAdmin, async (c) => {
  const id = c.req.param("id");
  const [, res] = await c.env.DB.batch([
    c.env.DB.prepare("DELETE FROM comments WHERE blog_id = ?").bind(id),
    c.env.DB.prepare("DELETE FROM blogs WHERE id = ?").bind(id),
  ]);
  if (!res.meta.changes) throw new ApiError(404, "Blog not found");
  return c.json({ message: `Blog deleted successfully of id ${id}` });
});

// ---------- comments ----------
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const toComment = (r: Row) => ({ id: r.id, name: r.name, body: r.body, date: r.date, timestamp: r.created_at });
const CommentCreate = z.object({ name: str.min(1).max(80), body: str.min(1).max(4000) });

publicRoutes.get("/comment/:blogId", async (c) =>
  c.json((await all(c.env, "SELECT * FROM comments WHERE blog_id = ? ORDER BY created_at", c.req.param("blogId"))).map(toComment)));

publicRoutes.post("/comment/:blogId", async (c) => {
  const body = await parseBody(c, CommentCreate);
  // Only published blogs accept comments; store under the canonical id
  const blog = await getBlog(c.env, c.req.param("blogId"), true);
  if (!blog) throw new ApiError(404, "Blog not found");
  const now = new Date();
  const row = {
    id: uuid7(),
    blog_id: blog.id,
    name: body.name,
    body: body.body,
    date: `${String(now.getUTCDate()).padStart(2, "0")} ${MONTHS[now.getUTCMonth()]} ${now.getUTCFullYear()}`,
    created_at: now.toISOString(),
  };
  await run(c.env, "INSERT INTO comments (id, blog_id, name, body, date, created_at) VALUES (?, ?, ?, ?, ?, ?)",
    row.id, row.blog_id, row.name, row.body, row.date, row.created_at);
  return c.json(toComment(row));
});

adminRoutes.delete("/comment/:blogId/:commentId", requireAdmin, async (c) => {
  const res = await run(c.env, "DELETE FROM comments WHERE id = ? AND blog_id = ?", c.req.param("commentId"), c.req.param("blogId"));
  if (!res.meta.changes) throw new ApiError(404, "Comment not found");
  return c.json({ message: "Comment deleted successfully" });
});

// ---------- projects (document in `data`, slug/is_draft as columns) ----------
const PROJECT_DEFAULTS: Row = {
  name: "Untitled", subtitle: "", shortDesc: "", fullDesc: "", stats: [], problem: "", solution: "",
  outcome: "", architectureMermaid: null, challenges: [], learnings: [], future: [], tech: [],
  coverImage: "", color: "", github: "", live: "", document: "", features: [], screenshots: [],
};
const PROJECT_KEYS = Object.keys(PROJECT_DEFAULTS);

function toProject(r: Row) {
  const tags = parseJson(r.tags, []);
  // Rows written before the data column existed only have the flat columns
  const legacy = defined({
    name: r.title,
    shortDesc: r.excerpt,
    fullDesc: r.content,
    coverImage: r.image,
    screenshots: parseJson(r.gallery, undefined),
    tech: typeof tags[0] === "string" ? tags.map((name: string) => ({ name, purpose: "" })) : tags,
  });
  const doc = { ...PROJECT_DEFAULTS, ...legacy, ...pick(parseJson(r.data, {}), PROJECT_KEYS) };
  return { id: r.id, slug: r.slug, ...doc, is_draft: !!r.is_draft, created_at: r.created_at, updated_at: r.updated_at };
}

const toSummary = (p: Row) => pick(p, ["id", "slug", "name", "shortDesc", "coverImage", "color", "tech", "is_draft"]);

const listProjects = async (env: Env, drafts: boolean) =>
  (await all(env, `SELECT * FROM projects ${drafts ? "" : "WHERE IFNULL(is_draft, 0) = 0"} ORDER BY created_at DESC`))
    .map(toProject).map(toSummary);

const getProject = async (env: Env, idOrSlug: string, publishedOnly: boolean) => {
  const r = await first(env,
    `SELECT * FROM projects WHERE (id = ?1 OR slug = ?1) ${publishedOnly ? "AND IFNULL(is_draft, 0) = 0" : ""}`, idOrSlug);
  return r ? toProject(r) : null;
};

const projectShape = {
  slug: str, name: str, subtitle: str, shortDesc: str, fullDesc: str,
  stats: z.array(z.object({ label: str, value: str })),
  problem: str, solution: str, outcome: str,
  architectureMermaid: str.nullable(),
  challenges: strs, learnings: strs, future: strs,
  tech: z.array(z.object({ name: str, purpose: str.nullish() })),
  coverImage: str, color: str, github: str, live: str, document: str, features: strs, screenshots: strs,
  is_draft: z.boolean(),
};
export const ProjectCreate = z.object({ ...projectShape, architectureMermaid: str.nullish(), is_draft: z.boolean().default(false) });
export const ProjectUpdate = loose(projectShape);

publicRoutes.get("/projects", async (c) => c.json((await listProjects(c.env, false)).map((p) => omit(p, "is_draft"))));

publicRoutes.get("/projects/:slug", async (c) => {
  const p = await getProject(c.env, c.req.param("slug"), true);
  if (!p) throw new ApiError(404, "Project not found");
  return c.json(omit(p, "is_draft"));
});

adminRoutes.get("/projects", requireAdmin, async (c) => c.json(await listProjects(c.env, true)));

adminRoutes.get("/projects/:id", requireAdmin, async (c) => {
  const p = await getProject(c.env, c.req.param("id"), false); // id or slug, drafts included
  if (!p) throw new ApiError(404, "Project not found");
  return c.json(p);
});

adminRoutes.post("/projects", requireAdmin, async (c) => {
  const p = await parseBody(c, ProjectCreate);
  const id = uuid7();
  const now = nowIso();
  // ponytail: only title is mirrored to the legacy columns (NOT NULL); data is the source of truth
  await slugGuard(run(c.env,
    "INSERT INTO projects (id, slug, title, data, is_draft, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
    id, p.slug, p.name, JSON.stringify(pick(p, PROJECT_KEYS)), p.is_draft ? 1 : 0, now, now));
  return c.json(await getProject(c.env, id, false));
});

adminRoutes.put("/projects/:id", requireAdmin, async (c) => {
  const updates = defined(await parseBody(c, ProjectUpdate));
  const row = await first(c.env, "SELECT * FROM projects WHERE id = ?", c.req.param("id"));
  if (!row) throw new ApiError(404, "Project not found");
  const current = toProject(row);
  const doc = { ...pick(current, PROJECT_KEYS), ...pick(updates, PROJECT_KEYS) };
  await slugGuard(updateRow(c.env, "projects", row.id, {
    ...(updates.slug !== undefined && { slug: updates.slug }),
    ...(updates.is_draft !== undefined && { is_draft: updates.is_draft ? 1 : 0 }),
    title: doc.name,
    data: JSON.stringify(doc),
    updated_at: nowIso(),
  }));
  return c.json(await getProject(c.env, row.id, false));
});

adminRoutes.delete("/projects/:id", requireAdmin, async (c) => {
  await run(c.env, "DELETE FROM projects WHERE id = ?", c.req.param("id"));
  return c.json({ message: "Project deleted successfully" });
});

// ---------- skills (singleton row) ----------
const getSkills = async (env: Env): Promise<string[]> =>
  parseJson((await first(env, "SELECT data FROM skills WHERE id = 1"))?.data, []);

const saveSkills = (env: Env, skills: string[], email: string) =>
  run(env,
    `INSERT INTO skills (id, data, updated_by, updated_at) VALUES (1, ?, ?, ?)
     ON CONFLICT (id) DO UPDATE SET data = excluded.data, updated_by = excluded.updated_by, updated_at = excluded.updated_at`,
    JSON.stringify(skills), email, nowIso());

const SkillBody = z.object({ skill: str });

publicRoutes.get("/skill", async (c) => c.json({ skills: await getSkills(c.env) }));

adminRoutes.post("/skill/add", requireAdmin, async (c) => {
  const { skill } = await parseBody(c, SkillBody);
  const skills = await getSkills(c.env);
  if (!skills.includes(skill)) skills.push(skill);
  await saveSkills(c.env, skills, c.var.email);
  return c.json({ skills });
});

adminRoutes.post("/skill/remove", requireAdmin, async (c) => {
  const { skill } = await parseBody(c, SkillBody);
  const skills = (await getSkills(c.env)).filter((s) => s !== skill);
  await saveSkills(c.env, skills, c.var.email);
  return c.json({ skills });
});

// ---------- profile collections: JSON document per row ----------
function profileCollection(table: string, path: string, listKey: string, label: string, shape: z.ZodRawShape) {
  const Create = z.object(shape);
  const Update = loose(shape);
  const keys = Object.keys(shape);
  const view = (id: string, data: Row) => ({ id, ...pick(data, keys) });

  publicRoutes.get(`/${path}`, async (c) => {
    const rows = await all(c.env, `SELECT id, data FROM ${table} ORDER BY created_at DESC`);
    return c.json({ [listKey]: rows.map((r) => view(r.id, parseJson(r.data, {}))) });
  });

  adminRoutes.post(`/${path}`, requireAdmin, async (c) => {
    const data = await parseBody(c, Create);
    const id = uuid7();
    const now = nowIso();
    await run(c.env, `INSERT INTO ${table} (id, data, updated_by, updated_at, created_at) VALUES (?, ?, ?, ?, ?)`,
      id, JSON.stringify(data), c.var.email, now, now);
    return c.json(view(id, data));
  });

  adminRoutes.put(`/${path}/:id`, requireAdmin, async (c) => {
    const updates = defined(await parseBody(c, Update));
    const row = await first(c.env, `SELECT data FROM ${table} WHERE id = ?`, c.req.param("id"));
    if (!row) throw new ApiError(404, `${label} not found`);
    const merged = { ...parseJson(row.data, {}), ...updates };
    await updateRow(c.env, table, c.req.param("id"), { data: JSON.stringify(merged), updated_by: c.var.email, updated_at: nowIso() });
    return c.json(view(c.req.param("id"), merged));
  });

  adminRoutes.delete(`/${path}/:id`, requireAdmin, async (c) => {
    const res = await run(c.env, `DELETE FROM ${table} WHERE id = ?`, c.req.param("id"));
    if (!res.meta.changes) throw new ApiError(404, `${label} not found`);
    return c.json({ message: `${label} deleted successfully` });
  });
}

/** path -> fields; path is also the list key in the GET response. */
export const PROFILE_SHAPES = {
  experience: { role: str, company: str, period: str, location: str, description: strs },
  research_papers: { title: str, publication: str, description: str, tags: strs, link: str },
  achievements: { title: str, description: str },
};
profileCollection("experiences", "experience", "experience", "Experience", PROFILE_SHAPES.experience);
profileCollection("research_papers", "research_papers", "research_papers", "Research Paper", PROFILE_SHAPES.research_papers);
profileCollection("achievements", "achievements", "achievements", "Achievement", PROFILE_SHAPES.achievements);

// ---------- bio (singleton row) ----------
const getBio = async (env: Env): Promise<Row> => parseJson((await first(env, "SELECT data FROM bio WHERE id = 1"))?.data, {});

export const BioUpdate = z.object({
  summary: str, highlights: strs, about_intro: str, story: str,
  hero_image: str.nullish().default(null), about_image: str.nullish().default(null),
});

publicRoutes.get("/bio", async (c) => c.json({ data: { bio: await getBio(c.env) } }));

adminRoutes.put("/bio", requireAdmin, async (c) => {
  const data = await parseBody(c, BioUpdate);
  await run(c.env,
    `INSERT INTO bio (id, data, updated_by, updated_at) VALUES (1, ?, ?, ?)
     ON CONFLICT (id) DO UPDATE SET data = excluded.data, updated_by = excluded.updated_by, updated_at = excluded.updated_at`,
    JSON.stringify(data), c.var.email, nowIso());
  return c.json({ status: "success", data: { message: "Bio updated successfully" } });
});

// ---------- home ----------
const INTERNAL = ["created_at", "updated_at", "updated_by"];

publicRoutes.get("/home", async (c) => {
  const [bio, skills, projects, blogs] = await Promise.all([
    getBio(c.env), getSkills(c.env), listProjects(c.env, false), listBlogs(c.env, false),
  ]);
  return c.json({
    data: {
      bio: omit(bio, ...INTERNAL),
      skills,
      projects,
      blogs: blogs.map((b) => omit(b, ...INTERNAL)),
    },
  });
});

// ---------- uploads (R2 binding) ----------
const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
// SVG/HTML excluded to prevent stored XSS via the public bucket
const ALLOWED_EXTENSIONS: Record<string, string> = {
  jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png", gif: "image/gif", webp: "image/webp",
  avif: "image/avif", ico: "image/x-icon", pdf: "application/pdf", mp4: "video/mp4", webm: "video/webm",
};
// Leading bytes (latin-1) confirming content matches the claimed extension
const MAGIC: Record<string, string[]> = {
  jpg: ["\xff\xd8\xff"], jpeg: ["\xff\xd8\xff"], png: ["\x89PNG\r\n\x1a\n"], gif: ["GIF87a", "GIF89a"],
  ico: ["\x00\x00\x01\x00"], pdf: ["%PDF"], webm: ["\x1a\x45\xdf\xa3"],
};

export function matchesMagic(head: Uint8Array, ext: string): boolean {
  const s = (a: number, b: number) => String.fromCharCode(...head.slice(a, b));
  if (ext === "webp") return head.length >= 12 && s(0, 4) === "RIFF" && s(8, 12) === "WEBP";
  if (ext === "avif") return head.length >= 12 && s(4, 8) === "ftyp" && s(8, 20).includes("avif");
  if (ext === "mp4") return head.length >= 12 && s(4, 8) === "ftyp";
  return (MAGIC[ext] ?? []).some((p) => s(0, p.length) === p);
}

adminRoutes.post("/upload/upload-file", requireAdmin, async (c) => {
  const form = await c.req.formData().catch(() => null);
  const file = form?.get("file") as unknown as File | string | null | undefined;
  const folder = form?.get("folder");
  if (!file || typeof file === "string" || typeof folder !== "string") throw new ApiError(422, "file and folder are required");

  const ext = file.name.includes(".") ? file.name.split(".").pop()!.toLowerCase() : "";
  if (!ext) throw new ApiError(400, "File must have an extension");
  if (!(ext in ALLOWED_EXTENSIONS)) throw new ApiError(400, "File type not allowed");
  if (!/^[\w-]{1,50}$/.test(folder)) throw new ApiError(400, "Invalid folder name");
  if (file.size > MAX_UPLOAD_BYTES) throw new ApiError(413, "File too large (max 10 MB)");
  if (!matchesMagic(new Uint8Array(await file.slice(0, 32).arrayBuffer()), ext)) {
    throw new ApiError(400, "File content does not match its extension");
  }

  const key = `${folder}/${uuid7()}.${ext}`;
  await c.env.BUCKET.put(key, await file.arrayBuffer(), { httpMetadata: { contentType: ALLOWED_EXTENSIONS[ext] } });
  return c.json({ public_url: `${c.env.R2_PUBLIC_BASE_URL.replace(/\/+$/, "")}/${key}`, key });
});
