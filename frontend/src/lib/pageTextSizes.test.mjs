// Body text on these pages used to take the browser's 16px next to 14px neighbours (found by measuring every page's computed sizes).
// Each page now sets its body text to 14px, like the pages beside it; empty-state notes on the Workers page are 13px.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const source = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
const escape = (text) => text.replace(/[.*+?^${}()|[\]\\:>]/g, "\\$&");
// The declarations of the first rule whose selector is exactly `selector` (any indentation, one or many lines).
const rule = (file, selector) => {
  const found = file.match(new RegExp(`^\\s*${escape(selector)}\\s*\\{([^}]*)\\}`, "m"));
  assert.ok(found, `${selector} has a rule`);
  return found[1];
};
const px = (size) => new RegExp(`font-size:\\s*${size}px`);

test("the Entry Types tables' cells are 14px", () => {
  assert.match(rule(source("../pages/workspace/entry-types.astro"), ".types td"), px(14));
});

test("the Command line & MCP page's text is 14px", () => {
  assert.match(rule(source("../pages/user/cli-and-mcp.astro"), ".page-container"), px(14));
});

test("the Workers page's alerts and setup summaries are 14px and its empty notes 13px", () => {
  const page = source("../pages/workspace/settings/workers.astro");
  assert.match(rule(page, ".alert"), px(14));
  assert.match(rule(page, ".how summary"), px(14));
  assert.match(rule(page, ".empty"), px(13));
});

test("the Profile page's notification settings are 14px", () => {
  const part = source("../components/PushSettings.astro");
  for (const selector of [".push-state", ".push-categories", ".push-devices :global(.push-device-row)"]) {
    assert.match(rule(part, selector), px(14), selector);
  }
});

test("Integration health's empty states are 14px", () => {
  assert.match(rule(source("../pages/workspace/settings/integration-health.astro"), ".empty"), px(14));
});

test("the Notifications page's intro is 14px", () => {
  assert.match(rule(source("../pages/automation/notifications.astro"), ".toolbar p"), px(14));
});

test("the Storage page's choices are 14px", () => {
  assert.match(rule(source("../pages/workspace/settings/storage.astro"), ".radio-content"), px(14));
});
