// The Palette field (a list of colors): what adding a color does, and where the type is registered.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { addColor, removeItem } from "./colorList.ts";
import { coerceDataJsonValue } from "./schemaFields.ts";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
const open = { max: null, unique: true };

test("a typed color is added as #rrggbb, in lower case, widened from #abc and with the # supplied", () => {
  assert.deepEqual(addColor([], "#1F6FEB", open), { items: ["#1f6feb"], problem: null });
  assert.deepEqual(addColor([], "1f6feb", open).items, ["#1f6feb"]);
  assert.deepEqual(addColor([], "#abc", open).items, ["#aabbcc"]);
  assert.deepEqual(addColor(["#000000"], " #ffffff ", open).items, ["#000000", "#ffffff"]);
});

test("an empty box adds nothing and says nothing", () => {
  assert.deepEqual(addColor(["#000000"], "   ", open), { items: ["#000000"], problem: null });
});

test("something that is not a color is refused with the reason, and the palette is as it was", () => {
  const result = addColor(["#000000"], "blue", open);
  assert.deepEqual(result.items, ["#000000"]);
  assert.match(result.problem, /"blue" is not a color/);
  assert.match(addColor([], "#12345", open).problem, /not a color/);
});

test("a repeat is refused (in any case) unless repeats are allowed", () => {
  assert.match(addColor(["#1f6feb"], "#1F6FEB", open).problem, /already in the palette/);
  assert.deepEqual(addColor(["#1f6feb"], "#1F6FEB", { max: null, unique: false }).items, ["#1f6feb", "#1f6feb"]);
});

test("a color past the limit is refused", () => {
  assert.match(addColor(["#000000", "#111111"], "#222222", { max: 2, unique: true }).problem, /At most 2 colors/);
  assert.match(addColor(["#000000"], "#222222", { max: 1, unique: true }).problem, /At most 1 color$/);
  assert.deepEqual(addColor(["#000000"], "#222222", { max: 2, unique: true }).items, ["#000000", "#222222"]);
});

test("removing a color takes that one out", () => {
  assert.deepEqual(removeItem(["#000000", "#111111", "#222222"], 1), ["#000000", "#222222"]);
});

test("a form posts the palette as JSON text and an empty one saves as not set", () => {
  assert.deepEqual(coerceDataJsonValue("color-list", '["#000000","#ffffff"]'), ["#000000", "#ffffff"]);
  assert.equal(coerceDataJsonValue("color-list", "[]"), null);
  assert.equal(coerceDataJsonValue("color-list", ""), null);
  assert.equal(coerceDataJsonValue("color-list", "not json"), null);
});

test("Palette is a type the builder offers and the form draws", () => {
  const editor = read("../components/SchemaEditor.astro");
  assert.match(editor, /value: "color-list", label: "Palette"/);
  assert.match(editor, /field\.type === 'color-list'\) \{\s*\/\/ Each limit/);
  assert.match(read("../components/SchemaFormField.astro"), /case 'color-list':\s*return <ColorListField/);
});

test("the Palette box posts the list in a hidden box and its visible boxes have no name", () => {
  const part = read("../components/schema-fields/ColorListField.astro");
  assert.match(part, /<input type="hidden" id=\{inputId\} name=\{inputName\}/);
  assert.doesNotMatch(part, /<input[^>]*type="color"[^>]*name=/);
  assert.match(part, /event\.key === "Enter" \|\| event\.key === ","/);
});
