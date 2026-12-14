// The list pages' shared pieces (lib/rowList.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { appendNew, badgeHtml } from "./rowList.ts";

test("the next page adds only what is not listed yet", () => {
  assert.deepEqual(appendNew([{ id: "a" }, { id: "b" }], [{ id: "b" }, { id: "c" }]).map((i) => i.id), ["a", "b", "c"]);
});

test("a badge escapes its words", () => {
  assert.equal(badgeHtml({ label: "<New>", tone: "ok", title: 'a "b"' }), '<span class="si-badge ok" title="a &quot;b&quot;">&lt;New&gt;</span>');
});
