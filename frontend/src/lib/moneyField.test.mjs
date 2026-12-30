// The Money field: one currency per field, a number box that takes that currency's decimals, and the builder's currency list.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { currencyCode, currencyLabel, moneyPlaceholder, moneyStep, symbolBefore } from "./moneyFormat.ts";

const table = JSON.parse(readFileSync(new URL("./currencyData.json", import.meta.url), "utf8")).currencies;
const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

test("the box steps by the currency's smallest unit", () => {
  assert.equal(moneyStep(2), "0.01");
  assert.equal(moneyStep(0), "1");
  assert.equal(moneyStep(3), "0.001");
  assert.equal(moneyPlaceholder(2), "0.00");
  assert.equal(moneyPlaceholder(0), "0");
  assert.equal(moneyPlaceholder(3), "0.000");
});

test("a currency code is tidied and a field without one is in dollars", () => {
  assert.equal(currencyCode("eur"), "EUR");
  assert.equal(currencyCode("  jpy "), "JPY");
  assert.equal(currencyCode(undefined), "USD");
  assert.equal(currencyCode(""), "USD");
  assert.equal(currencyCode(5), "USD");
});

test("a symbol is drawn before the box only when it is not just the code", () => {
  const find = (code) => table.find((c) => c.code === code);
  assert.equal(symbolBefore(find("USD")), "$");
  assert.equal(symbolBefore(find("EUR")), "€");
  assert.equal(symbolBefore(find("CHF")), "");
  assert.equal(symbolBefore(undefined), "");
  assert.equal(currencyLabel(find("JPY")), "JPY — Japanese Yen");
});

test("the table holds each currency once with its decimals", () => {
  const by = Object.fromEntries(table.map((c) => [c.code, c.digits]));
  assert.equal(by.USD, 2);
  assert.equal(by.JPY, 0);
  assert.equal(by.KWD, 3);
  assert.equal(Object.keys(by).length, table.length);
  assert.ok(table.length > 100);
});

test("Money is a type the builder offers, the form draws and the entry filter treats as a number", () => {
  assert.match(read("../components/SchemaEditor.astro"), /value: "money", label: "Money"/);
  assert.match(read("../components/SchemaFormField.astro"), /case 'money':\s*return <MoneyField/);
  assert.match(read("./entryQuery.ts"), /type === "money"/);
  assert.match(read("./schemaFields.ts"), /fieldType === "money"/);
  assert.match(read("./wizard.ts"), /SIMPLE_FIELD_TYPES = \[[^\]]*"money"/);
});

test("the Money box steps by the currency, shows its symbol and code, and the builder saves the currency", () => {
  const field = read("../components/schema-fields/MoneyField.astro");
  assert.match(field, /step=\{moneyStep\(digits\)\}/);
  assert.match(field, /money-symbol/);
  assert.match(field, /money-code/);
  assert.match(field, /name=\{inputName\}/);
  const editor = read("../components/SchemaEditor.astro");
  assert.match(editor, /field\.type === 'money'\) \{\s*field\.currency = /);
});

test("a number field's unit is drawn after the box and saved by the builder", () => {
  assert.match(read("../components/schema-fields/NumberField.astro"), /\{field\.unit && <span class="unit-label">\{field\.unit\}<\/span>\}/);
  const editor = read("../components/SchemaEditor.astro");
  assert.match(editor, /field\.unit = unit/);
  assert.match(editor, /delete field\.unit/);
});

test("every control in a field's editor is saved when it changes, not only the ones on a list", () => {
  // The builder once listened to a fixed list of boxes, so the Stars of a rating, the longest item of a list of text and a unit or currency
  // changed on their own were never saved. One listener on the field's editor reads them all.
  assert.match(read("../components/SchemaEditor.astro"), /div\.addEventListener\('input', \(\) => updateField\(index, div\)\);/);
});
