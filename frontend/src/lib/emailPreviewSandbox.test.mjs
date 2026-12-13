// An email template's HTML is whatever someone saved: the editor's Preview must show it, never run it. An iframe
// with an empty `sandbox` runs no script and has no access to the app's origin; `srcdoc` fills it without the
// page having to reach into it.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const PAGE = readFileSync(new URL("../pages/workspace/settings/email/[id].astro", import.meta.url), "utf8");

test("the preview iframe is fully sandboxed", () => {
  const tag = PAGE.match(/<iframe[^>]*id="body-preview-iframe"[^>]*>/)?.[0] ?? "";

  assert.match(tag, /\ssandbox=""/);
});

test("the preview is handed over as srcdoc, never written into the frame's document", () => {
  assert.match(PAGE, /iframe\.srcdoc\s*=\s*html/);
  assert.doesNotMatch(PAGE, /contentDocument|contentWindow|\.write\(/);
});
