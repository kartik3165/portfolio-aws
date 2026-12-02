#!/usr/bin/env node
// One-off: copy production DynamoDB content into D1, replacing what D1 holds.
// Reads with the AWS CLI (it paginates scans), writes one SQL file, runs it with wrangler.
// Admin credentials are NOT copied (argon2/Fernet don't run in Workers): re-run /admin/auth/init after.
//
// Usage: node scripts/migrate-dynamo.mjs --local|--remote [--dry-run] [--region ap-south-1]
import { execFileSync } from "node:child_process";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const args = process.argv.slice(2);
const target = args.includes("--remote") ? "--remote" : args.includes("--local") ? "--local" : null;
const dryRun = args.includes("--dry-run");
const ri = args.indexOf("--region");
const region = ri >= 0 ? args[ri + 1] : "ap-south-1";
if (!target) {
  console.error("Pass --local or --remote");
  process.exit(1);
}

// ---------- DynamoDB ----------
function unmarshall(v) {
  const [t, x] = Object.entries(v)[0];
  switch (t) {
    case "S": return x;
    case "N": return Number(x);
    case "BOOL": return x;
    case "NULL": return null;
    case "L": return x.map(unmarshall);
    case "M": return Object.fromEntries(Object.entries(x).map(([k, y]) => [k, unmarshall(y)]));
    case "SS": return x;
    case "NS": return x.map(Number);
    default: throw new Error(`Unsupported DynamoDB type ${t}`);
  }
}

function scan(table) {
  const out = execFileSync("aws", ["dynamodb", "scan", "--region", region, "--table-name", table, "--output", "json"], {
    encoding: "utf8",
    maxBuffer: 256 * 1024 * 1024,
  });
  return JSON.parse(out).Items.map((it) => unmarshall({ M: it }));
}

// ---------- SQL ----------
const lit = (v) =>
  v === null || v === undefined ? "NULL"
  : typeof v === "number" ? String(v)
  : typeof v === "boolean" ? (v ? "1" : "0")
  : `'${String(v).replace(/'/g, "''")}'`;
const insert = (table, row) =>
  `INSERT INTO ${table} (${Object.keys(row).join(", ")}) VALUES (${Object.values(row).map(lit).join(", ")});`;
const pick = (o, keys) => Object.fromEntries(keys.filter((k) => o[k] !== undefined).map((k) => [k, o[k]]));
// Items without timestamps: recover creation time from their UUIDv7 id (first 48 bits = ms).
const uuid7Time = (id) => {
  const ms = parseInt(id.replace(/-/g, "").slice(0, 12), 16);
  return Number.isFinite(ms) && ms > 0 ? new Date(ms).toISOString() : new Date().toISOString();
};

// Must match PROJECT_DEFAULTS keys in src/content.ts. Unlisted Dynamo fields
// (passkey, architecture, architectureImage) are dropped on purpose.
const PROJECT_KEYS = ["name", "subtitle", "shortDesc", "fullDesc", "stats", "problem", "solution", "outcome",
  "architectureMermaid", "challenges", "learnings", "future", "tech", "coverImage", "color", "github", "live",
  "document", "features", "screenshots"];
const PROFILE = {
  "EXP#": ["experiences", ["role", "company", "period", "location", "description"]],
  "PAPER#": ["research_papers", ["title", "publication", "description", "tags", "link"]],
  "ACH#": ["achievements", ["title", "description"]],
};

const sql = [
  // Children first (comments reference blogs). Admin + counters reset too.
  ...["comments", "blogs", "projects", "skills", "bio", "experiences", "research_papers", "achievements",
    "admin_credentials", "login_attempts", "rate_limits"].map((t) => `DELETE FROM ${t};`),
];
const counts = {};
const add = (table, row) => {
  sql.push(insert(table, row));
  counts[table] = (counts[table] ?? 0) + 1;
};

const blogs = scan("BlogsTable").filter((b) => b.id && b.slug);
for (const b of blogs) {
  add("blogs", {
    id: b.id, slug: b.slug, title: b.title ?? "", excerpt: b.excerpt ?? "", author: b.author ?? "",
    date: b.date ?? "", readtime: b.readtime ?? "", image: b.image ?? null,
    gallery: JSON.stringify(b.gallery ?? []), tags: JSON.stringify(b.tags ?? []), content: b.content ?? "",
    is_draft: !!b.is_draft, created_at: b.created_at ?? uuid7Time(b.id), updated_at: b.updated_at ?? b.created_at ?? uuid7Time(b.id),
  });
}

for (const p of scan("ProjectsTable").filter((p) => p.id && p.slug)) {
  const data = pick(p, PROJECT_KEYS);
  add("projects", {
    id: p.id, slug: p.slug, title: p.name ?? p.title ?? "", data: JSON.stringify(data), is_draft: !!p.is_draft,
    created_at: p.created_at ?? uuid7Time(p.id), updated_at: p.updated_at ?? p.created_at ?? uuid7Time(p.id),
  });
}

const blogIds = new Set(blogs.map((b) => b.id));
for (const c of scan("BlogCommentsTable")) {
  const blogId = c.blog_id ?? String(c.PK ?? "").replace(/^BLOG#/, "");
  if (!blogIds.has(blogId)) {
    console.warn(`  skip orphaned comment ${c.id} (blog ${blogId})`);
    continue;
  }
  const created = c.timestamp ?? c.created_at ?? uuid7Time(c.id);
  add("comments", { id: c.id, blog_id: blogId, name: c.name ?? "", body: c.body ?? "", date: c.date ?? "", created_at: created });
}

const skills = scan("SkillsTable").flatMap((s) => s.skills ?? []);
if (skills.length) {
  add("skills", { id: 1, data: JSON.stringify([...new Set(skills)]), updated_by: "migration", updated_at: new Date().toISOString() });
}

for (const item of scan("ProfileTable")) {
  if (item.PK === "METADATA#BIO") {
    const bio = { hero_image: null, about_image: null, ...pick(item, ["summary", "highlights", "about_intro", "story", "hero_image", "about_image"]) };
    add("bio", { id: 1, data: JSON.stringify(bio), updated_by: "migration", updated_at: item.updated_at ?? new Date().toISOString() });
    continue;
  }
  const prefix = Object.keys(PROFILE).find((p) => String(item.SK ?? "").startsWith(p));
  if (!prefix) continue; // ADMIN#CREDENTIALS and anything unknown
  const [table, keys] = PROFILE[prefix];
  const id = item.id ?? item.SK.slice(prefix.length);
  const created = item.created_at ?? uuid7Time(id);
  add(table, { id, data: JSON.stringify(pick(item, keys)), updated_by: "migration", updated_at: item.updated_at ?? created, created_at: created });
}

const file = join(mkdtempSync(join(tmpdir(), "d1-migrate-")), "migrate.sql");
writeFileSync(file, sql.join("\n") + "\n");
console.log("Rows:", counts);
console.log("SQL written to", file);

if (dryRun) process.exit(0);
execFileSync("npx", ["wrangler", "d1", "execute", "DB", target, "--file", file, "--yes"], { stdio: "inherit" });
console.log(`Done. Next: POST /admin/auth/init with x-bootstrap-secret to create the admin.`);
