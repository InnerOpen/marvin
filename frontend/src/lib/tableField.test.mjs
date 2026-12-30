// The Table field: how a row's boxes become a saved row, moving and removing rows, and where the type is registered.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { canAdd, cellFrom, cellText, moveRow, removeRow, rowFrom, rowsFrom } from "./tableField.ts";
import { coerceDataJsonValue } from "./schemaFields.ts";
import { fieldKind } from "./entryQuery.ts";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
const columns = [
  { key: "date", label: "Date", type: "date" },
  { key: "note", label: "Note", type: "text" },
  { key: "mm", label: "Change (mm)", type: "number" },
  { key: "done", label: "Done", type: "boolean" },
];

test("a cell is its box's text trimmed, a number as a number, and an empty box is left out", () => {
  assert.equal(cellFrom({ type: "text" }, "  cut for a vest "), "cut for a vest");
  assert.equal(cellFrom({ type: "text" }, "   "), undefined);
  assert.equal(cellFrom({ type: "number" }, "-450"), -450);
  assert.equal(cellFrom({ type: "number" }, "12.5"), 12.5);
  assert.equal(cellFrom({ type: "money" }, "18.50"), 18.5);
  assert.equal(cellFrom({ type: "number" }, ""), undefined);
  assert.equal(cellFrom({ type: "number" }, "1e999"), undefined);
  assert.equal(cellFrom({ type: "number" }, "abc"), undefined);
  assert.equal(cellFrom({ type: "date" }, "2026-12-30"), "2026-12-30");
  assert.equal(cellFrom({ type: "boolean" }, true), true);
  assert.equal(cellFrom({ type: "boolean" }, false), false);
});

test("a row keeps the cells that hold something; a row with nothing is not saved", () => {
  assert.deepEqual(rowFrom(columns, { date: "2026-12-30", note: "bought", mm: "5000", done: false }), { date: "2026-12-30", note: "bought", mm: 5000, done: false });
  assert.deepEqual(rowFrom(columns, { date: "", note: "", mm: "", done: false }), null);
  assert.deepEqual(rowFrom(columns, {}), null);
  assert.deepEqual(rowFrom(columns, { date: "", note: "only a note", mm: "", done: false }), { note: "only a note", done: false });
  assert.deepEqual(rowFrom(columns, { done: true }), { done: true });
});

test("rows come out in order without the empty ones", () => {
  const all = [{ note: "a" }, { note: "", mm: "" }, { note: "b", mm: "2" }];
  assert.deepEqual(rowsFrom(columns, all), [{ note: "a", done: false }, { note: "b", mm: 2, done: false }]);
});

test("a saved cell shows as text", () => {
  assert.equal(cellText(5), "5");
  assert.equal(cellText("x"), "x");
  assert.equal(cellText(undefined), "");
  assert.equal(cellText(null), "");
});

test("moving a row swaps it with its neighbour and stops at the ends", () => {
  assert.deepEqual(moveRow(["a", "b", "c"], 1, -1), ["b", "a", "c"]);
  assert.deepEqual(moveRow(["a", "b", "c"], 1, 1), ["a", "c", "b"]);
  const list = ["a", "b"];
  assert.equal(moveRow(list, 0, -1), list);
  assert.equal(moveRow(list, 1, 1), list);
  assert.equal(moveRow(list, 5, 1), list);
});

test("removing a row takes that one out; adding stops at the limit", () => {
  assert.deepEqual(removeRow(["a", "b", "c"], 1), ["a", "c"]);
  const list = ["a"];
  assert.equal(removeRow(list, 3), list);
  assert.equal(canAdd(199, 200), true);
  assert.equal(canAdd(200, 200), false);
});

test("a form posts the rows as JSON text and no rows save as not set; the entry filter does not compare tables", () => {
  assert.deepEqual(coerceDataJsonValue("table", '[{"note":"a"},{"mm":2}]'), [{ note: "a" }, { mm: 2 }]);
  assert.equal(coerceDataJsonValue("table", "[]"), null);
  assert.equal(coerceDataJsonValue("table", ""), null);
  assert.equal(coerceDataJsonValue("table", "not json"), null);
  assert.deepEqual(coerceDataJsonValue("table", '[{"a":1},"stray",5,null,[1]]'), [{ a: 1 }]);
  assert.equal(fieldKind("table"), null);
});

test("Table is a type the builder offers and the form draws", () => {
  assert.match(read("../components/SchemaEditor.astro"), /value: "table", label: "Table"/);
  assert.match(read("../components/SchemaFormField.astro"), /case 'table':\s*return <TableField/);
});

test("the builder reads a table's columns and row limits back, and changes it makes by click are read again", () => {
  const editor = read("../components/SchemaEditor.astro");
  assert.match(editor, /if \(field\.type === 'table'\) \{\s*field\.columns = readColumns\(fieldEl\);/);
  assert.match(editor, /\['minRows', '\.field-minrows'\], \['maxRows', '\.field-maxrows'\]/);
  // Adding, moving and removing a column are clicks, which the field editor's input listener does not hear.
  assert.match(editor, /showNote\(\);\s*updateField\(index, div\);/);
  assert.match(editor, /wireColumns\(div, index\);/);
});

test("the column kinds the builder offers are the ones the form draws", () => {
  const editor = read("../components/SchemaEditor.astro");
  const part = read("../lib/tableField.ts");
  for (const kind of ["text", "number", "money", "boolean", "select", "date", "color", "url"]) {
    assert.ok(editor.includes(`['${kind}',`), kind);
    assert.ok(part.includes(`value: "${kind}"`), kind);
  }
});

test("the grid posts the rows in a hidden box and its cells have no name; Enter does not save the entry", () => {
  const part = read("../components/schema-fields/TableField.astro");
  assert.match(part, /<input type="hidden" id=\{inputId\} name=\{inputName\}/);
  assert.doesNotMatch(part, /control\.name\s*=/);
  assert.match(part, /event\.key !== "Enter"[\s\S]{0,300}event\.preventDefault\(\)/);
});
