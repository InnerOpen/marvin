// The small shared text shapes (lib/text.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { apiErrorText, byCategory, isUuid, sentenceWords } from "./text.ts";

test("an API error reads as its detail, then its message, then a plain line", () => {
  assert.equal(apiErrorText({ body: { detail: "It's running right now." }, message: "API Error: 409" }), "It's running right now.");
  // The SDK keeps the body as text, under either name, and its own message repeats the whole of it.
  assert.equal(apiErrorText({ responseBody: '{"detail":"Already there."}', message: "Marvin API error: 409 at /x" }), "Already there.");
  assert.equal(apiErrorText({ body: '{"detail":"Down."}', message: "Down. (502)" }), "Down.");
  assert.equal(apiErrorText(new Error("boom")), "boom");
  assert.equal(apiErrorText("plain"), "plain");
  assert.equal(apiErrorText(new Error("  ")), "Something went wrong.");
  assert.equal(apiErrorText(null), "Something went wrong.");
});

test("slugs as headings, ids, and grouping by category", () => {
  assert.equal(sentenceWords("story-kit"), "Story kit");
  assert.equal(isUuid("0F8FAD5B-D9CB-469F-A165-70867728950E"), true);
  assert.equal(isUuid("story-kit"), false);
  assert.deepEqual(byCategory([{ category: "b" }, { category: "a" }, { category: "b" }]).map(([c, rows]) => [c, rows.length]), [["b", 2], ["a", 1]]);
});
