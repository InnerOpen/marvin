// The entry editor's "Add collection / asset / resource" pickers (attachmentPicker.ts): what each offers as you attach, remove and search.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { pickerShows } from "./attachmentPicker.ts";

test("an item that is not attached is offered when it matches the search, and again once the box is cleared", () => {
  assert.equal(pickerShows("Spring drop spring-drop +", "", false), true);
  assert.equal(pickerShows("Spring drop spring-drop +", "SPRING", false), true);
  assert.equal(pickerShows("Spring drop spring-drop +", "zzz", false), false);
  assert.equal(pickerShows("Spring drop spring-drop +", "  ", false), true);
});

test("an attached item is never offered, whatever is typed", () => {
  assert.equal(pickerShows("Spring drop", "", true), false);
  assert.equal(pickerShows("Spring drop", "spring", true), false);
});

test("the editor filters all three pickers through it, and offers an item again when its card is removed", () => {
  const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
  // The script and the three sidebar sections it acts on.
  const sections = ["Collections", "Assets", "Resources"].map((name) => read(`../components/entryEditor/Entry${name}.astro`));
  const page = [read("./entryEditor/attachmentsClient.ts"), ...sections].join("\n");

  assert.doesNotMatch(page, /style\.display === 'none' && !query/);
  assert.equal(page.match(/markAdded\('\w+_attachments', id, true\)/g)?.length, 3);
  assert.match(page, /card\.remove\(\);\n\s*if \(id\) markAdded\(prefix, id, false\)/);
  assert.equal(page.match(/data-added=\{attached\w+Ids\.has/g)?.length, 3);
});
