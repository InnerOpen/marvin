// AI Settings must not offer to save defaults it made up because loading failed. The page's front matter can't be
// run here, so this reads its source. Run with `npm test`.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const page = readFileSync(new URL("../pages/workspace/settings/ai-workflow.astro", import.meta.url), "utf8");

test("the form is rendered only once the stored settings have loaded", () => {
  assert.match(page, /\{settings && \(\s*<form id="ai-settings-form"/);
});

test("a failing secrets list doesn't take the settings down with it", () => {
  assert.match(page, /sdk\.secrets\.list\(\)\)\s*\.then\([^\n]*\)\s*\.catch\(/);
});
