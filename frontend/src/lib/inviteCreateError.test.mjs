// Create Invite Token: a refused create (an admin inviting an owner is a 403) says so above the form, which keeps what was chosen.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const PAGE = readFileSync(new URL("../pages/workspace/invites/new.astro", import.meta.url), "utf8");

test("a failed create is shown, not only logged", () => {
  assert.match(PAGE, /saveError = describeSaveError\(e\);/);
  assert.match(PAGE, /<SaveErrorBanner error=\{saveError\} title="Not created" \/>/);
});

test("the form comes back with the role and uses that were chosen", () => {
  assert.match(PAGE, /selected=\{chosen\.role === value\}/);
  assert.match(PAGE, /value=\{chosen\.uses\}/);
});
