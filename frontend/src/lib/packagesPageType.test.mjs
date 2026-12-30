// The Packages page's type matches the Integrations page beside it: 15px headings and package names, 14px intro, 13px descriptions and hints.
// Unsized text (the descriptions, the slug, the drop-zone title) used to take the body's 16px.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const PAGE = readFileSync(new URL("../pages/workspace/settings/integrations/packages.astro", import.meta.url), "utf8");
const rule = (selector) => {
  const found = PAGE.match(new RegExp(`^ {2}${selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")} \\{([^}]*)\\}`, "m"));
  assert.ok(found, `${selector} has a rule`);
  return found[1];
};

test("section headings and package names are 15px", () => {
  assert.match(rule(".card h3"), /font-size:\s*15px/);
  assert.match(rule(".package-head strong"), /font-size:\s*15px/);
});

test("descriptions, slugs and the empty note are 13px, not the body's 16px", () => {
  assert.match(rule(".muted"), /font-size:\s*13px/);
  assert.match(rule(".empty"), /font-size:\s*13px/);
});

test("the drop zone's title is 14px", () => {
  assert.match(rule(".drop-title"), /font-size:\s*14px/);
});
