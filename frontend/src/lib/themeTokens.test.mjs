// A var() naming a property nothing defines silently drops the whole declaration (no focus ring, a hover with no
// background), and one with a fallback stays at the fallback in both themes. Run with `npm test`.

import assert from "node:assert/strict";
import { globSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../", import.meta.url));
const sources = globSync("**/*.{astro,css,ts}", { cwd: root }).map((file) => [file, readFileSync(`${root}${file}`, "utf8")]);

/** Set from outside the stylesheets: the workspace theme (lib/api/theme.ts) sets these on the page when it has one. */
const WORKSPACE_THEME = /^--theme-/;

const defined = new Set();
for (const [, source] of sources) {
  for (const [, name] of source.matchAll(/(--[\w-]+)\s*:/g)) defined.add(name);
  for (const [, name] of source.matchAll(/setProperty\(\s*["'`](--[\w-]+)/g)) defined.add(name);
}

test("every CSS variable that is used is defined somewhere", () => {
  const missing = new Map();
  for (const [file, source] of sources) {
    for (const [, name] of source.matchAll(/var\(\s*(--[\w-]+)/g)) {
      if (!defined.has(name) && !WORKSPACE_THEME.test(name)) missing.set(name, (missing.get(name) ?? new Set()).add(file));
    }
  }
  assert.deepEqual(Object.fromEntries([...missing].map(([name, files]) => [name, [...files]])), {});
});
