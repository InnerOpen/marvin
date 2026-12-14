// "Apply JSON to Form" (dataJson.ts), on New Entry and the entry editor: what each control of the schema form gets from the raw JSON.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { applyDataJson } from "./dataJson.ts";

const control = (key, type = "text") => ({ name: `dataJson.${key}`, type, value: "before", checked: false });
const formOf = (...controls) => ({ querySelectorAll: () => controls });

test("a JSON field gets its list or object as JSON text", () => {
  const cues = control("cues", "textarea");
  const meta = control("meta", "textarea");

  applyDataJson(formOf(cues, meta), { cues: [{ at: 1, sound: "bell" }], meta: { a: 1 } });

  assert.deepEqual(JSON.parse(cues.value), [{ at: 1, sound: "bell" }]);
  assert.deepEqual(JSON.parse(meta.value), { a: 1 });
});

test("an asset or resource list goes into its picker's input as ids", () => {
  const stills = control("stills", "hidden");

  applyDataJson(formOf(stills), { stills: ["a1", "b2"] });

  assert.equal(stills.value, "a1,b2");
});

test("a picker is told its value changed, so it can draw what was put in", () => {
  const heard = [];
  const stills = { ...control("stills", "hidden"), dispatchEvent: (event) => heard.push(event.type) };
  const title = { ...control("title"), dispatchEvent: (event) => heard.push(`title ${event.type}`) };
  const field = readFileSync(new URL("../components/schema-fields/LinkedItemsField.astro", import.meta.url), "utf8");

  applyDataJson(formOf(stills, title), { stills: ["a1"], title: "Hi" });

  assert.deepEqual(heard, ["change"]);
  assert.match(field, /input\.addEventListener\("change", redraw\)/);
});

test("text, numbers, switches and empties, and only the keys the JSON names", () => {
  const [title, order, live, note, kept] = [control("title"), control("order", "number"), control("live", "checkbox"), control("note"), control("kept")];

  const set = applyDataJson(formOf(title, order, live, note, kept), { title: "Hi", order: 0, live: true, note: null, other: 1 });

  assert.deepEqual([title.value, order.value, live.checked, note.value, kept.value, set], ["Hi", "0", true, "", "before", 4]);
});

test("New Entry draws a type's fields with the schema form the editor uses, not a second renderer of its own", () => {
  const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
  const page = read("../pages/workspace/entries/new.astro");

  assert.doesNotMatch(page, /switch \(field\.type\)/);
  assert.doesNotMatch(page, /define:vars/);
  for (const source of [page, read("../pages/workspace/entries/[id].astro")]) assert.match(source, /applyDataJson\(form, /);
});
