// The text list field: adding and removing items, how the form's posted value becomes the saved list, and the wiring.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { coerceDataJsonValue } from "./schemaFields.ts";
import { addItem, removeItem } from "./textList.ts";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
const OPEN = { max: null, unique: true };

test("an item is tidied to one trimmed line and added at the end", () => {
  assert.deepEqual(addItem(["a"], "  navy   blue \n", OPEN), { items: ["a", "navy blue"], problem: null });
  assert.deepEqual(addItem([], "x, y", OPEN).items, ["x, y"]); // a comma is part of an item added by hand
});

test("an empty item is ignored, not an error", () => {
  assert.deepEqual(addItem(["a"], "   ", OPEN), { items: ["a"], problem: null });
});

test("a repeat is refused whatever its capitals, unless repeats are allowed", () => {
  const refused = addItem(["Navy"], "navy", OPEN);
  assert.deepEqual(refused.items, ["Navy"]);
  assert.match(refused.problem, /already in the list/);
  assert.deepEqual(addItem(["Navy"], "navy", { max: null, unique: false }).items, ["Navy", "navy"]);
});

test("an item past the most is refused with the limit", () => {
  const full = addItem(["a", "b"], "c", { max: 2, unique: true });
  assert.deepEqual(full.items, ["a", "b"]);
  assert.equal(full.problem, "At most 2 items");
  assert.equal(addItem(["a"], "b", { max: 1, unique: true }).problem, "At most 1 item");
  assert.deepEqual(addItem(["a"], "b", { max: 2, unique: true }).items, ["a", "b"]);
});

test("removing takes out one item and ignores an index that is not there", () => {
  assert.deepEqual(removeItem(["a", "b", "c"], 1), ["a", "c"]);
  assert.deepEqual(removeItem(["a"], 5), ["a"]);
  assert.deepEqual(removeItem([], -1), []);
});

test("the posted JSON becomes the saved list; no items, nothing usable or bad JSON saves as not set", () => {
  assert.deepEqual(coerceDataJsonValue("text-list", '["navy","lining, silk"]'), ["navy", "lining, silk"]);
  assert.equal(coerceDataJsonValue("text-list", "[]"), null);
  assert.equal(coerceDataJsonValue("text-list", ""), null);
  assert.equal(coerceDataJsonValue("text-list", "not json"), null);
  assert.equal(coerceDataJsonValue("text-list", '{"a":1}'), null);
  assert.deepEqual(coerceDataJsonValue("text-list", '["a",1,"",null," ","b"]'), ["a", "b"]);
});

test("the form, the builder and the component are wired", () => {
  assert.match(read("../components/SchemaFormField.astro"), /case 'text-list':\s+return <TextListField /);
  const editor = read("../components/SchemaEditor.astro");
  assert.match(editor, /\{ value: "text-list", label: "List of text", description: "Several short texts: tags, keywords, ingredients" \}/);
  assert.match(editor, /\['maxLength', '\.field-maxlen'\]/);
  const field = read("../components/schema-fields/TextListField.astro");
  assert.match(field, /name=\{inputName\} value=\{JSON\.stringify\(items\)\}/);
  assert.match(field, /event\.preventDefault\(\); \/\/ Enter must not save the entry/);
  assert.match(field, /<style is:global>/); // the chips are made by script
});
