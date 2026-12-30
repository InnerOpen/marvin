// The emoji field: wired into the form, the builder, the query builder and the guided steps; it reuses the collection form's emoji picker
// without changing how that form posts its icon.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { fieldKind } from "./entryQuery.ts";
import { SIMPLE_FIELD_TYPES } from "./wizard.ts";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

test("the form, the builder, the query builder and the guided steps know the type", () => {
  assert.match(read("../components/SchemaFormField.astro"), /case 'emoji':\s+return <EmojiField /);
  assert.match(read("../components/SchemaEditor.astro"), /\{ value: "emoji", label: "Emoji", description: "One emoji, picked from a grid or pasted" \}/);
  assert.equal(fieldKind("emoji"), "text");
  assert.ok(SIMPLE_FIELD_TYPES.includes("emoji"));
});

test("the field posts under the entry field's name and lets a person type or paste, with room for a joined emoji", () => {
  const field = read("../components/schema-fields/EmojiField.astro");
  assert.match(field, /const inputName = name \?\? `dataJson\.\$\{field\.key\}`/);
  assert.match(field, /<EmojiPicker inputId=\{inputId\} name=\{inputName\} value=\{text\} editable maxlength=\{24\} disabled=\{field\.readOnly\} \/>/);
});

test("the collection form's picker is unchanged: it posts `icon`, four characters, picked from the grid only", () => {
  const picker = read("../components/EmojiPicker.astro");
  assert.match(picker, /name = "icon", editable = false, maxlength = 4, disabled = false/);
  assert.match(picker, /readonly=\{!editable \|\| disabled\}/);
  const collections = read("../pages/workspace/collections/[id]/edit.astro");
  assert.match(collections, /<EmojiPicker inputId="icon" value=\{collection\.icon \|\| ""\} \/>/);
});
