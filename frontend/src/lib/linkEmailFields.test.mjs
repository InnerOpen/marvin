// The Link (url) and Email fields: drawn by the same single-line component as text and dates, with the right input type, a link that
// opens only what is safe, and wired into the form, the builder, the query builder and the guided steps.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { fieldKind } from "./entryQuery.ts";
import { SIMPLE_FIELD_TYPES } from "./wizard.ts";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
const TEXT_FIELD = read("../components/schema-fields/TextField.astro");

test("the form, the builder, the query builder and the guided steps know both types", () => {
  assert.match(read("../components/SchemaFormField.astro"), /case 'date':\s+case 'datetime':\s+case 'url':\s+case 'email':\s+return <TextField /);
  const editor = read("../components/SchemaEditor.astro");
  assert.match(editor, /\{ value: "url", label: "Link", description: "A web address \(https:\/\/…\) or a path on the site \(\/about\)" \}/);
  assert.match(editor, /\{ value: "email", label: "Email", description: "An email address" \}/);
  for (const type of ["url", "email"]) {
    assert.equal(fieldKind(type), "text", type);
    assert.ok(SIMPLE_FIELD_TYPES.includes(type), type);
  }
});

test("an email is the browser's email input; a link is plain text with a url keyboard, since the url input refuses a path on the site", () => {
  assert.match(TEXT_FIELD, /field\.type === "email" \? "email" : "text"/);
  assert.match(TEXT_FIELD, /inputmode=\{field\.type === "url" \? "url" : undefined\}/);
  assert.match(TEXT_FIELD, /LINK_PATTERN = "https\?:\/\/\\\\S\+\|\/\(\?!\/\)\\\\S\*"/);
});

test("the link beside a saved value opens only a web address, a path on the site or a mailto: never javascript:", () => {
  const href = TEXT_FIELD.match(/const openHref =([\s\S]*?);\n/)?.[1] ?? "";
  assert.ok(href, "openHref is there");
  assert.match(href, /https\?:\\\/\\\//);
  assert.match(href, /mailto:\$\{current\}/);
  assert.doesNotMatch(href, /javascript/);
  assert.match(TEXT_FIELD, /rel="noopener noreferrer"/);
});

test("the pattern the form checks a link with matches what the server accepts", () => {
  const pattern = new RegExp("^(?:https?://\\S+|/(?!/)\\S*)$", "i");
  for (const ok of ["https://example.com", "http://a.b/c?d#e", "/", "/about", "/a/b?c"]) assert.ok(pattern.test(ok), ok);
  for (const bad of ["example.com", "//evil.example", "javascript:alert(1)", "ftp://x.y", "/a b", "about", ""]) assert.ok(!pattern.test(bad), bad);
});
