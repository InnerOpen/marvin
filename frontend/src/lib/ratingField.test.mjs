// The rating field: stars as a hidden whole number, wired into the form, the builder, the query builder and the guided steps.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { fieldKind } from "./entryQuery.ts";
import { coerceDataJsonValue } from "./schemaFields.ts";
import { SIMPLE_FIELD_TYPES } from "./wizard.ts";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
const FIELD = read("../components/schema-fields/RatingField.astro");

test("the posted number is saved as a number, and nothing posted is not rated", () => {
  assert.equal(coerceDataJsonValue("rating", "4"), 4);
  assert.equal(coerceDataJsonValue("rating", ""), null);
});

test("the form, the builder, the query builder and the guided steps know the type", () => {
  assert.match(read("../components/SchemaFormField.astro"), /case 'rating':\s+return <RatingField /);
  const editor = read("../components/SchemaEditor.astro");
  assert.match(editor, /\{ value: "rating", label: "Rating", description: "Stars, 1 to 5 by default" \}/);
  assert.match(editor, /field\.max = stars/); // the number of stars is written when it is not the usual five
  assert.equal(fieldKind("rating"), "number");
  assert.ok(SIMPLE_FIELD_TYPES.includes("rating"));
});

test("the stars are buttons that post nothing themselves: only the hidden number is posted", () => {
  const stars = FIELD.match(/<button[\s\S]*?class:list=\{\["rating-star"[\s\S]*?<\/button>/)?.[0] ?? "";
  assert.ok(stars, "the star button is there");
  assert.doesNotMatch(stars, /\bname=/);
  assert.match(stars, /type="button"/);
  assert.match(FIELD, /<input type="hidden" id=\{inputId\} name=\{inputName\}/);
});

test("the number of stars is held between 2 and 10, and the rating shown is a whole number within it", () => {
  assert.match(FIELD, /Math\.min\(10, Math\.max\(2, Math\.trunc\(field\.max \?\? 5\)\)\)/);
  assert.match(FIELD, /Number\.isInteger\(given\) && given >= 1 && given <= stars/);
});

test("a read-only rating cannot be changed but still posts its value", () => {
  assert.match(FIELD, /disabled=\{field\.readOnly\}/);
  assert.match(FIELD, /\{!field\.readOnly && <button type="button" class="rating-clear"/);
});
