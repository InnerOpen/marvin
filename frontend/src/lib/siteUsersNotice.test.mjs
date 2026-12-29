// The Site users page's status notes (the sign-out warning and where the files are backed up): a box with a status icon, the page's text colour
// and no colored stripe down its side, and links in its text that look like links (global.css leaves them as plain text).

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const PAGE = readFileSync(new URL("../pages/workspace/site-users.astro", import.meta.url), "utf8");

test("the backup note says its state with a status icon, ok when the files are backed up and warn when they are not", () => {
  assert.match(PAGE, /<p class="notice" data-status-icon=\{storage\.inMarvinBackups\.privateFiles \? "ok" : "warn"\} role="status">/);
  assert.match(PAGE, /<p class="notice" data-status-icon="warn" role="status" id="off-warning" hidden>/);
});

test("the notes have no colored stripe and set the text colour", () => {
  const rule = PAGE.match(/\.notice \{([^}]*)\}/);
  assert.ok(rule, "the notice rule is there");
  assert.doesNotMatch(rule[1], /border-left/);
  assert.match(rule[1], /color:\s*var\(--ink\)/);
  assert.doesNotMatch(PAGE, /\.warn \{/);
});

test("a link in the page's text is coloured and underlined", () => {
  assert.match(PAGE, /section a:not\(\.button\) \{ color: var\(--accent\); text-decoration: underline; \}/);
});

test("the tables and lists use the page's 14px text, not the body's 16px, and route chips are not cut in the middle of a word", () => {
  for (const name of ["../pages/workspace/site-users.astro", "../pages/workspace/site-users/people.astro"]) {
    const page = readFileSync(new URL(name, import.meta.url), "utf8");
    assert.match(page, /\.table, \.table td, dl \{ font-size: 14px; \}/, name);
  }
  assert.match(PAGE, /\.table code \{ word-break: normal; white-space: nowrap; \}/);
});
