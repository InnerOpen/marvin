// The Person field: the members it offers, the person already chosen who has left, and where the type is registered.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { choices, sameId } from "./person.ts";
import { fieldKind } from "./entryQuery.ts";
import { coerceDataJsonValue } from "./schemaFields.ts";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
const ADA = "3f2b8a52-6c1d-4d0e-9a57-0e1c2d3e4f50";
const BO = "7a1e5c90-2b44-4f6a-8d13-9c0b7e6a5d21";
const people = [{ id: ADA, name: "Ada" }, { id: BO, name: "Bo" }];

test("the members are the choices and nobody is selected when no one is chosen", () => {
  assert.deepEqual(choices(people, null), { options: [{ value: ADA, label: "Ada" }, { value: BO, label: "Bo" }], selected: "" });
  assert.equal(choices(people, "").selected, "");
  assert.equal(choices(people, undefined).selected, "");
});

test("a member who is chosen is the selected choice, however their id is written", () => {
  assert.equal(choices(people, BO).selected, BO);
  assert.equal(choices(people, BO.toUpperCase()).selected, BO);
  assert.equal(choices(people, BO.replace(/-/g, "")).selected, BO);
  assert.equal(choices(people, BO).options.length, 2);
});

test("a person who has left stays as a choice of their own, so saving does not wipe them", () => {
  const gone = "11111111-2222-4333-8444-555555555555";
  const result = choices(people, gone);
  assert.equal(result.selected, gone);
  assert.deepEqual(result.options[2], { value: gone, label: "A former member" });
  // And with no list at all (it could not be read) the form still holds the person.
  assert.deepEqual(choices([], gone), { options: [{ value: gone, label: "A former member" }], selected: gone });
});

test("two spellings of one id are the same id; empty is never the same as anything", () => {
  assert.equal(sameId(ADA, ADA.toUpperCase()), true);
  assert.equal(sameId(ADA, BO), false);
  assert.equal(sameId("", ""), false);
  assert.equal(sameId(null, ADA), false);
});

test("a form posts the id, and nobody saves as not set; the entry filter does not compare people", () => {
  assert.equal(coerceDataJsonValue("person", ADA), ADA);
  assert.equal(coerceDataJsonValue("person", ""), null);
  assert.equal(fieldKind("person"), null);
});

test("Person is a type the builder offers and the form draws; a read-only person still posts", () => {
  assert.match(read("../components/SchemaEditor.astro"), /value: "person", label: "Person"/);
  assert.match(read("../components/SchemaFormField.astro"), /case 'person':\s*return <PersonField/);
  const part = read("../components/schema-fields/PersonField.astro");
  assert.match(part, /\{field\.readOnly && <input type="hidden" name=\{inputName\} value=\{selected\} \/>\}/);
  assert.match(part, /name=\{field\.readOnly \? undefined : inputName\}/);
});

test("the people list comes from the platform route that names members and nothing else", () => {
  assert.match(read("./api/people.ts"), /\/api\/platform\/people/);
});
