// Failures that used to vanish must leave a trace. These sites can't be run under `npm test` (Astro frontmatter, browser scripts), so this
// reads their source: none may swallow an error with an empty handler, and each must log or surface it. Run with `npm test`.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const read = (path) => readFileSync(new URL(`../${path}`, import.meta.url), "utf8");
const silent = /\.catch\(\(\)\s*=>\s*(?:\{\s*\}|null|\[\]|\(\{[^)]*\}\)|\[\]\s+as\s+\w+\[\]|true|false)\)/;

test("best-effort panels and the layout no longer swallow failures silently", () => {
  for (const path of [
    "components/AssetTranscript.astro",
    "layouts/AppLayout.astro",
    "lib/refFieldsApi.ts",
    "lib/relatedApi.ts",
    "lib/entryEditor/cues.ts",
    "lib/integrationsPage/data.ts",
  ]) {
    const src = read(path);
    const hit = src.split("\n").filter((l) => silent.test(l) && !/\.\.\.|mailto/.test(l));
    // AppLayout keeps a few deliberately quiet, unrelated best-effort reads (badge, social, audience, ask, workspace prefetch).
    const unexpected = path === "layouts/AppLayout.astro" ? hit.filter((l) => !/badgeRead|socialInbox|audienceInbox|askRead|readCurrentWorkspace|getTheme/.test(l)) : hit;
    assert.deepEqual(unexpected, [], `${path} still swallows a failure`);
  }
});

test("the asset picker's read failure goes to the step's `failed`, not an empty chooser", () => {
  assert.doesNotMatch(read("lib/wizardPage/stepData.ts"), /getAssets\([^)]*\)\.catch/);
});

test("logout reads the upload queue through the throwing reader", () => {
  const src = read("lib/pwaClient.ts");
  assert.match(src, /readWaitingUploads\(\)/);
  assert.doesNotMatch(src, /\bwaitingUploads\(\)/);
});

test("'Later' on the update banner stores the pair it already holds, with no second request", () => {
  const src = read("components/UpdateBanner.astro");
  const later = src.slice(src.indexOf('act === "later"'), src.indexOf('act === "later"') + 600);
  assert.match(later, /setItem\(DISMISS_KEY, liveKey\)/);
  assert.doesNotMatch(later, /fetch\(/);
});

test("a rejected integrations catalog is not cached for good", () => {
  assert.match(read("lib/workflowBuilder/steps/integration.ts"), /integrationCatalog = null;/);
});

test("getContentAccess logs a failed read and fails closed on a refusal", () => {
  const src = read("lib/api/workspaces.ts");
  assert.match(src, /logFailure\(/);
  assert.match(src, /NO_CONTENT_ACCESS : FULL_CONTENT_ACCESS/);
});
