// A refused entry type save is shown in place with the API's own reason; the two pages wire it in after their own checks.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { saveMessage } from "./saveForm.ts";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
const apiError = (detail) => JSON.stringify({ error: `Marvin API error: 400 Bad Request at /api/platform/entry-types/abc\n${JSON.stringify({ detail })}` });

test("the API's own reason is what is shown", () => {
  assert.equal(
    saveMessage(500, apiError("Invalid field settings: Field '2nd_fabric': key: String should match pattern '^[a-zA-Z_][a-zA-Z0-9_]*$'")),
    "Invalid field settings: Field '2nd_fabric': key: String should match pattern '^[a-zA-Z_][a-zA-Z0-9_]*$'",
  );
});

test("a list of validation errors is read out one after the other", () => {
  assert.equal(saveMessage(422, apiError([{ loc: ["body", "name"], msg: "Field required" }, { loc: ["body", "slug"], msg: "too short" }])), "Field required; too short");
});

test("a message from the page's own route is shown as it is", () => {
  assert.equal(saveMessage(400, JSON.stringify({ error: "Structured contract is not valid JSON" })), "Structured contract is not valid JSON");
  assert.equal(saveMessage(400, JSON.stringify({ detail: "Not allowed" })), "Not allowed");
});

test("when nothing readable came back, the person is told nothing was saved", () => {
  assert.match(saveMessage(502, "<html>Bad gateway</html>"), /did not go through \(502\).*Nothing was saved/);
  assert.match(saveMessage(500, JSON.stringify({ error: "" })), /did not go through \(500\)/);
});

test("an error line that is not followed by the API's JSON is shown whole", () => {
  assert.equal(saveMessage(500, JSON.stringify({ error: "Marvin API error: 500 at /x\nnot json" })), "Marvin API error: 500 at /x\nnot json");
});

test("both pages save in place, after their own checks, and have a banner for the reason", () => {
  for (const [page, selector] of [["../pages/workspace/entry-types/new.astro", 'form[action="/api/entry-types/create"]'], ["../pages/workspace/entry-types/[id].astro", 'form[action*="/update"]']]) {
    const source = read(page);
    assert.match(source, /<div class="alert alert-error" role="alert" data-save-error hidden><\/div>/, page);
    assert.match(source, /import \{ saveInPlace \} from '@\/lib\/saveForm'/, page);
    assert.ok(source.includes(selector), page);
    assert.match(source, /if \(event\.defaultPrevented\) return;\s*event\.preventDefault\(\);[\s\S]{0,120}void saveInPlace\(/, page);
  }
});
