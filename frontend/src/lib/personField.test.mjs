// The Person field: the typeahead's matches, the person already chosen who has left, and where the type is registered.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { findPerson, matchPeople, sameId } from "./person.ts";
import { fieldKind } from "./entryQuery.ts";
import { coerceDataJsonValue } from "./schemaFields.ts";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
const ADA = "3f2b8a52-6c1d-4d0e-9a57-0e1c2d3e4f50";
const BO = "7a1e5c90-2b44-4f6a-8d13-9c0b7e6a5d21";
const JOSE = "9d8c7b6a-5f4e-4d3c-8b2a-1f0e9d8c7b6a";
const people = [
  { id: ADA, name: "Ada Lovelace" },
  { id: BO, name: "Bo Adams" },
  { id: JOSE, name: "José Ramírez" },
  { id: "c0ffee00-0000-4000-8000-000000000001", name: "Mary-Ann O'Neil" },
];
const names = (typed, limit) => matchPeople(people, typed, limit).map((p) => p.name);

test("an at sign alone, or nothing, offers the first members in the list's order", () => {
  assert.deepEqual(names("@"), ["Ada Lovelace", "Bo Adams", "José Ramírez", "Mary-Ann O'Neil"]);
  assert.deepEqual(names(""), names("@"));
  assert.deepEqual(names("@", 2), ["Ada Lovelace", "Bo Adams"]);
});

test("what is typed narrows the members, with or without the at sign, in any case", () => {
  assert.deepEqual(names("@ad"), ["Ada Lovelace", "Bo Adams"]);
  assert.deepEqual(names("AD"), ["Ada Lovelace", "Bo Adams"]);
  assert.deepEqual(names("  @bo "), ["Bo Adams"]);
  assert.deepEqual(names("zzz"), []);
});

test("a name that starts with it comes before a later word, and that before a name that merely holds it", () => {
  const list = [
    { id: "1", name: "Dana Ford" },
    { id: "2", name: "Adam Smith" },
    { id: "3", name: "Brad Jones" },
    { id: "4", name: "Ad Ray" },
  ];
  // "ad": starts the name (Adam, Ad), then a later word... none, then holds it (Dana? no: "dana" has no "ad"; Brad does)
  assert.deepEqual(matchPeople(list, "ad").map((p) => p.name), ["Adam Smith", "Ad Ray", "Brad Jones"]);
  assert.deepEqual(matchPeople(list, "ford").map((p) => p.name), ["Dana Ford"]);
  assert.deepEqual(matchPeople(list, "smith").map((p) => p.name), ["Adam Smith"]);
});

test("accents and punctuation do not get in the way", () => {
  assert.deepEqual(names("jose"), ["José Ramírez"]);
  assert.deepEqual(names("ramirez"), ["José Ramírez"]);
  assert.deepEqual(names("ann"), ["Mary-Ann O'Neil"]);
  assert.deepEqual(names("o'neil"), ["Mary-Ann O'Neil"]);
});

test("a person who is chosen is found by id however it is written; one who has left is a former member", () => {
  assert.deepEqual(findPerson(people, BO.toUpperCase()), { id: BO, name: "Bo Adams", former: false });
  assert.deepEqual(findPerson(people, ADA.replace(/-/g, "")), { id: ADA, name: "Ada Lovelace", former: false });
  const gone = "11111111-2222-4333-8444-555555555555";
  assert.deepEqual(findPerson(people, gone), { id: gone, name: "A former member", former: true });
  // With no list at all (it could not be read) the entry still holds the person.
  assert.deepEqual(findPerson([], gone), { id: gone, name: "A former member", former: true });
  assert.equal(findPerson(people, null), null);
  assert.equal(findPerson(people, ""), null);
  assert.equal(findPerson(people, undefined), null);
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

test("Person is a type the builder offers and the form draws", () => {
  assert.match(read("../components/SchemaEditor.astro"), /value: "person", label: "Person"/);
  assert.match(read("../components/SchemaFormField.astro"), /case 'person':\s*return <PersonField/);
});

test("the typeahead posts the chosen id in a hidden box and its visible box has no name; Enter does not save the entry", () => {
  const part = read("../components/schema-fields/PersonField.astro");
  assert.match(part, /<input type="hidden" id=\{inputId\} name=\{inputName\} value=\{chosen\?\.id \?\? ""\} data-person-value \/>/);
  assert.doesNotMatch(part, /data-person-find[^>]*\bname=/);
  assert.match(part, /role="combobox"/);
  assert.match(part, /event\.key === "Enter"[\s\S]{0,80}event\.preventDefault\(\)/);
});

test("the people list comes from the platform route that names members and nothing else", () => {
  assert.match(read("./api/people.ts"), /\/api\/platform\/people/);
});
