// A guided setup when the entries query fails: the step says so. It never goes on as if the list were empty, which dropped what was typed.
// The real modules run, against a fake API; the hooks do the two things the Vite build does and plain `node` does not: resolve an
// extensionless import, and give `import.meta.env`.

import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";

registerHooks({
  resolve(specifier, context, nextResolve) {
    const local = specifier.startsWith("./") || specifier.startsWith("../") || specifier.startsWith("@/");
    if (!local || /\.(ts|mjs|js|json)$/.test(specifier) || !context.parentURL?.includes("/src/")) return nextResolve(specifier, context);
    const target = specifier.startsWith("@/") ? new URL(`../${specifier.slice(2)}`, import.meta.url).href : specifier;
    return nextResolve(`${target}.ts`, context);
  },
  load(url, context, nextLoad) {
    const loaded = nextLoad(url, context);
    if (!url.includes("/src/") || !url.endsWith(".ts")) return loaded;
    return { ...loaded, source: String(loaded.source).replaceAll("import.meta.env", "({})") };
  },
});

const { findEntries, findAssets, approvalCards } = await import("./wizardApi.ts");
const { runStep } = await import("./wizardActions.ts");

const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const TYPE = { id: "t1", slug: "beat", name: "Beat", schemaJson: { fields: [{ key: "line", label: "Line", type: "text" }] } };
let writes = [];

/** The API, with the entries query answering `query` and everything it is asked to write kept in `writes`. */
function api(query) {
  writes = [];
  globalThis.fetch = async (input, init = {}) => {
    const url = String(input?.url ?? input);
    const method = (input?.method ?? init.method ?? "GET").toUpperCase();
    if (url.includes("/entry-types")) return json([TYPE]);
    if (url.includes("/entries/query")) return query(JSON.parse(init.body ?? "{}"));
    if (method !== "GET") writes.push({ method, url, body: init.body ? JSON.parse(init.body) : null });
    return json({ id: "new", slug: "new", title: "New" });
  };
}
const down = () => json({ detail: "The database is unavailable" }, 503);
const form = (fields) => {
  const data = new FormData();
  for (const [key, value] of Object.entries(fields)) data.append(key, value);
  return data;
};

test("an entries query that fails is an error, not an empty list", async () => {
  api(down);
  await assert.rejects(findEntries({ entry_type: "beat" }, "token"), /unavailable/);
});

test("saving a list step's edits says they were not saved when the list cannot be read", async () => {
  api(down);
  // A list of a parent's entries, and one without a parent: each saves its own way.
  for (const step of [
    { id: "lines", kind: "list", entry_type: "beat", parent_field: "story", parent: "story", columns: ["line"] },
    { id: "lines", kind: "list", entry_type: "beat", columns: ["line"] },
  ]) {
    const id = "0d9c2f6e-1111-4222-8333-944455566677";
    const posted = form({ [`row.${id}.__was`]: '{"line":"old"}', [`row.${id}.dataJson.line`]: "typed", [`row.${id}.line`]: "typed", "new.title": "Another" });

    await assert.rejects(runStep({ steps: [step] }, step, posted, { story: "s" }, "token"), /unavailable/);
    assert.deepEqual(writes, []);
  }
});

test("a gallery numbers a new entry from the list's total, not the rows one read returns", async () => {
  api(() => json({ entries: [{ id: "a", slug: "a", title: "A" }], total: 250 }));
  const step = { id: "takes", kind: "gallery", entry_type: "beat", name: { from: "story", noun: "take" }, add: {} };

  await runStep({ steps: [step] }, step, form({ action: "add" }), {}, "token");

  assert.equal(writes[0].body.title, "Untitled · take 251");
});

test("assets and approvals that cannot be read are errors too", async () => {
  globalThis.fetch = async () => down();
  await assert.rejects(findAssets({ ids: "a" }, "token"), /unavailable/);
  await assert.rejects(approvalCards("make", "token"), /unavailable/);
});

test("a filter the API refuses matches nothing, and someone who may not see approvals has none", async () => {
  globalThis.fetch = async () => json({ detail: "Unknown filter" }, 422);
  assert.deepEqual(await findAssets({ unused: "maybe" }, "token"), []);
  globalThis.fetch = async () => json({ detail: "Not allowed" }, 403);
  assert.deepEqual(await approvalCards("make", "token"), { pending: [], decided: [] });
});
