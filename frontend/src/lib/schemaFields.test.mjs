import assert from "node:assert/strict";
import test from "node:test";
import { coerceDataJsonValue, readDataJson, withStoredData } from "./schemaFields.ts";

test("a list field's comma-joined ids become an array, and an empty one an empty array", () => {
  assert.deepEqual(coerceDataJsonValue("asset-list", "a,b"), ["a", "b"]);
  assert.deepEqual(coerceDataJsonValue("resource-list", " a , b "), ["a", "b"]);
  assert.deepEqual(coerceDataJsonValue("asset-list", ""), []);
});

test("a single asset or resource field stays a string, blank is null", () => {
  assert.equal(coerceDataJsonValue("asset", "a"), "a");
  assert.equal(coerceDataJsonValue("resource", ""), null);
});

test("a json field's text saves as the value it spells, text that does not parse stays as typed, blank is null", () => {
  assert.deepEqual(coerceDataJsonValue("json", '[\r\n  {"sound": "rain", "at": 0.5}\r\n]'), [{ sound: "rain", at: 0.5 }]);
  assert.deepEqual(coerceDataJsonValue("json", '{"a": 1}'), { a: 1 });
  assert.equal(coerceDataJsonValue("json", "{not json"), "{not json");
  assert.equal(coerceDataJsonValue("json", ""), null);
});

test("numbers and booleans coerce as before", () => {
  assert.equal(coerceDataJsonValue("number", "3"), 3);
  assert.equal(coerceDataJsonValue("number", "x"), null);
  assert.equal(coerceDataJsonValue("boolean", "true"), true);
  assert.equal(coerceDataJsonValue(undefined, "false"), false);
  assert.equal(coerceDataJsonValue("text", "hi"), "hi");
});

test("only dataJson.* form fields are read, each coerced to its type", () => {
  const form = new Map([["title", "T"], ["dataJson.order", "3"], ["dataJson.body", ""]]);
  assert.deepEqual(readDataJson(form, { order: "number" }), { order: 3, body: null });
});

test("saving from the plain content box keeps the entry's other data", () => {
  assert.deepEqual(withStoredData({ body: "old", sourceId: "abc", lines: [1] }, { body: "new" }), { body: "new", sourceId: "abc", lines: [1] });
  assert.deepEqual(withStoredData({ body: "old" }, { body: null }), { body: null });
  assert.deepEqual(withStoredData({ sourceId: "abc" }, { body: null }), { sourceId: "abc" });
  assert.deepEqual(withStoredData({ body: { blocks: [] } }, { body: "[object Object]" }), { body: { blocks: [] } });
  assert.deepEqual(withStoredData(null, { body: "new" }), { body: "new" });
});
