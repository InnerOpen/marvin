// A guided setup takes the same files its drop zone and pickers do: one rule for what suits an `accept` (assetAccept.ts matchesAccept).
// The real step runs, against a fake API.

import assert from "node:assert/strict";
import { test } from "node:test";

import "./testHooks.mjs";

const { runStep } = await import("./wizardActions.ts");

const json = (body) => new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
const TYPE = { id: "t1", slug: "take", name: "Take", schemaJson: { fields: [{ key: "file", label: "File", type: "asset" }] } };

/** The API, holding one asset; `asked` keeps what was written. */
function api(asset) {
  const asked = [];
  globalThis.fetch = async (input, init = {}) => {
    const url = String(input?.url ?? input);
    const method = (input?.method ?? init.method ?? "GET").toUpperCase();
    if (url.includes("/entry-types")) return json([TYPE]);
    if (url.includes("/entries/query")) return json({ entries: [], total: 0 });
    if (method !== "GET") {
      asked.push(url);
      return json({ id: "new", slug: "new", title: "New" });
    }
    return json(url.includes("/assets/") ? asset : []);
  };
  return asked;
}

const upload = (accept) => ({ id: "s", kind: "gallery", entry_type: "take", upload: { field: "file", accept } });
const add = (accept) => ({ id: "s", kind: "gallery", entry_type: "take", add: { file: { field: "file", accept } } });
const posted = (fields) => {
  const data = new FormData();
  for (const [key, value] of Object.entries(fields)) data.append(key, value);
  return data;
};
const run = (step, fields) => runStep({ steps: [step] }, step, posted(fields), {}, "token");
const file = (name, type) => new File(["x"], name, { type });

test("an upload of the wrong kind is refused, whatever kind the step takes", async () => {
  for (const [accept, given] of [["video/*", file("face.png", "image/png")], ["application/pdf", file("face.png", "image/png")]]) {
    const asked = api({});
    await assert.rejects(run(upload(accept), { action: "upload", file: given }), /cannot go here/, accept);
    assert.deepEqual(asked, [], accept);
  }
});

test("a .webm sound the browser calls video is a sound", async () => {
  const asset = { id: "a1", name: "Line 3", mimeType: "video/webm", publicUrl: "https://cdn.example/line-3.webm?v=2" };
  const asked = api(asset);

  await run(add("audio/*"), { action: "add", add_title: "Line 3", asset_id: "a1" });

  assert.equal(asked.length, 1);
});
