// The color field: what a person types becomes #rrggbb, an empty box is "not set", and the field is wired into the form, the builder,
// the query builder and the guided steps.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { colorOf, isSavable, tidied } from "./colorField.ts";
import { fieldKind } from "./entryQuery.ts";
import { SIMPLE_FIELD_TYPES } from "./wizard.ts";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

test("what is typed or pasted becomes #rrggbb in lower case, with or without the #, and the short form is widened", () => {
  assert.equal(colorOf("#1F6FEB"), "#1f6feb");
  assert.equal(colorOf("1f6feb"), "#1f6feb");
  assert.equal(colorOf("  #AbC  "), "#aabbcc");
  assert.equal(colorOf("fff"), "#ffffff");
});

test("anything else is not a color", () => {
  for (const text of ["", "navy", "#12345", "#1234567", "#12345g", "rgb(1,2,3)", "# 1f6feb", null, undefined]) assert.equal(colorOf(text), null, String(text));
});

test("the box is savable when it is empty or exactly #rrggbb", () => {
  assert.equal(isSavable(""), true);
  assert.equal(isSavable("#1f6feb"), true);
  assert.equal(isSavable("#1F6FEB"), true);
  for (const text of ["navy", "#fff", "1f6feb", "#1f6feb "]) assert.equal(isSavable(text), false, text);
});

test("leaving the box tidies a color, keeps an empty box empty and leaves anything else for the person to fix", () => {
  assert.equal(tidied(" ABCDEF "), "#abcdef");
  assert.equal(tidied(""), "");
  assert.equal(tidied("   "), "");
  assert.equal(tidied("navy"), "navy");
});

test("the form, the builder, the query builder and the guided steps know the type", () => {
  assert.match(read("../components/SchemaFormField.astro"), /case 'color':\s+return <ColorField /);
  assert.match(read("../components/SchemaEditor.astro"), /\{ value: "color", label: "Color", description: "A color picker; saved as #rrggbb" \}/);
  assert.equal(fieldKind("color"), "text");
  assert.ok(SIMPLE_FIELD_TYPES.includes("color"));
});

test("the field keeps its text box as the value: the swatch has no name, so an empty box saves as not set instead of black", () => {
  const field = read("../components/schema-fields/ColorField.astro");
  const swatch = field.match(/<input\s+type="color"[\s\S]*?\/>/)?.[0] ?? "";
  assert.ok(swatch, "the swatch input is there");
  assert.doesNotMatch(swatch, /\bname=/);
  assert.match(field, /name=\{inputName\}/);
  assert.match(field, /pattern="#\[0-9a-fA-F\]\{6\}"/);
  assert.match(field, /data-color-clear/);
  assert.match(field, />Clear<\/button>/); // the link says Clear (not a spelling of color), and each one is named for its field
  assert.match(field, /aria-label=\{`Clear \$\{field\.label\}`\}/);
});
