// The shared HTML escaper. Run with `npm test`.

import assert from "node:assert/strict";
import { globSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { escapeHtml } from "./html.ts";

test("escapes markup and both kinds of quote, and reads nothing as empty", () => {
  assert.equal(escapeHtml(`<a href="x" title='y'>&</a>`), "&lt;a href=&quot;x&quot; title=&#39;y&#39;&gt;&amp;&lt;/a&gt;");
  assert.equal(escapeHtml(null), "");
  assert.equal(escapeHtml(undefined), "");
  assert.equal(escapeHtml(0), "0");
});

// Inline scripts (define:vars) cannot import, so the two that build markup keep their own.
const INLINE = ["pages/automation/events/[type].astro", "pages/workspace/settings/email/smtp.astro"];

test("nothing else writes its own escaper", () => {
  const root = fileURLToPath(new URL("../", import.meta.url));
  const own = globSync("**/*.{astro,ts}", { cwd: root }).filter((file) => file !== "lib/html.ts" && /["']&amp;["']/.test(readFileSync(`${root}${file}`, "utf8")));
  assert.deepEqual(own.sort(), INLINE);
});
