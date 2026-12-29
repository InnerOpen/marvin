// A button that cannot act yet is drawn on the panel colour, and a primary button's text is white: the disabled rule has to set the text
// colour too, or the label is white on white in light mode (the Import Bundle button on Backups, before a file is chosen).

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const CSS = readFileSync(new URL("./global.css", import.meta.url), "utf8");

test("a disabled button sets its own text colour", () => {
  const rule = CSS.match(/\.button\.is-disabled,\s*\.button\.is-disabled:hover,\s*\.button:disabled,\s*\.button:disabled:hover\s*\{([^}]*)\}/);
  assert.ok(rule, "the disabled button rule is there");
  assert.match(rule[1], /background:\s*var\(--panel\)/);
  assert.match(rule[1], /(^|[;\s])color:\s*var\(--ink\)/, "and sets the text colour, since the primary button's text is white");
});
