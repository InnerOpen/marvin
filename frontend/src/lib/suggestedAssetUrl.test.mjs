// Approve / Reject on a suggested asset. The browser's call goes through the catch-all proxy (pages/api/[...path].ts), which forwards the
// path as it is: it has to be the backend's own, under /api/platform.

import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { test } from "node:test";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

test("the entry editor calls the route the backend has", () => {
  const page = read("../pages/workspace/entries/[id].astro");
  const backend = read("../../../src/marvin/routes/platform/entries_controller.py");

  assert.match(page, /fetch\(`\/api\/platform\/entries\/\$\{entryId\}\/suggested-assets\/\$\{assetId\}\/\$\{kind\}`, \{ method: 'POST' \}\)/);
  for (const kind of ["approve", "reject"]) assert.ok(backend.includes(`/{item_id}/suggested-assets/{asset_id}/${kind}"`), kind);
  assert.equal(existsSync(new URL("../pages/api/platform/entries", import.meta.url)), false, "no route of its own shadows the proxy");
});

// The proxy forwards every /api call it isn't shadowed for. A route of its own under these only copies it (and drifts).
test("nothing shadows the proxy for the backend's own paths", () => {
  for (const area of ["admin", "platform", "assets", "entries", "resources"]) {
    assert.equal(existsSync(new URL(`../pages/api/${area}`, import.meta.url)), false, area);
  }
});
