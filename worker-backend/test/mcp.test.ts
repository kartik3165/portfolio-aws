import { expect, test } from "vitest";
import { handleRpc } from "../src/mcp";

// Fake in-process admin API: records calls, returns canned data.
function fakeApi(items: Record<string, any> = {}) {
  const calls: [string, string, any][] = [];
  const api = async (method: string, path: string, body?: unknown) => {
    calls.push([method, path, body]);
    return items[`${method} ${path}`] ?? { ok: true };
  };
  return { api, calls };
}

const call = (api: any, name: string, args: unknown) =>
  handleRpc({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name, arguments: args } }, api) as Promise<any>;

const blog = { slug: "s", title: "t", excerpt: "e", author: "a", date: "d", readtime: "r", image: "", content: "c" };

test("tools/list exposes no way to set is_draft", async () => {
  const res: any = await handleRpc({ jsonrpc: "2.0", id: 1, method: "tools/list" }, fakeApi().api);
  const tools = res.result.tools as any[];
  expect(tools.map((t) => t.name)).toContain("create_blog_draft");
  for (const t of tools) expect(Object.keys(t.inputSchema.properties ?? {})).not.toContain("is_draft");
});

test("create forces draft even if is_draft:false is sent", async () => {
  const { api, calls } = fakeApi();
  await call(api, "create_blog_draft", { ...blog, is_draft: false });
  expect(calls[0][2].is_draft).toBe(true);
});

test("update cannot publish", async () => {
  const { api, calls } = fakeApi();
  await call(api, "update_project", { id: "p1", name: "x", is_draft: false });
  expect(calls[0]).toEqual(["PUT", "/admin/projects/p1", { name: "x" }]);
});

test("delete refuses published, allows drafts", async () => {
  const pub = fakeApi({ "GET /admin/blog/b1": { id: "b1", is_draft: false } });
  const res = await call(pub.api, "delete_blog_draft", { id: "b1" });
  expect(res.result.isError).toBe(true);
  expect(pub.calls.some(([m]) => m === "DELETE")).toBe(false);

  const draft = fakeApi({ "GET /admin/blog/my-slug": { id: "b2", is_draft: true } });
  await call(draft.api, "delete_blog_draft", { id: "my-slug" });
  expect(draft.calls.at(-1)).toEqual(["DELETE", "/admin/blog/b2", undefined]);
});

test("invalid args and unknown tools are reported", async () => {
  const { api } = fakeApi();
  expect((await call(api, "create_blog_draft", {})).result.isError).toBe(true);
  expect((await call(api, "nope", {})).error.code).toBe(-32602);
});
