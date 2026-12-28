// The one invitation form (Members -> Invite Members): a refused create (an admin inviting an owner is a 403) says so above the form, which keeps what was chosen;
// the two older addresses still land on it.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const PAGE = readFileSync(new URL("../pages/workspace/members/new.astro", import.meta.url), "utf8");

test("a failed create is shown, not only logged", () => {
  assert.match(PAGE, /saveError = describeSaveError\(e\);/);
  assert.match(PAGE, /<SaveErrorBanner error=\{saveError\} title="Not created" \/>/);
});

test("the form comes back with the role and uses that were chosen", () => {
  assert.match(PAGE, /selected=\{chosen\.role === value\}/);
  assert.match(PAGE, /value=\{chosen\.uses\}/);
});

test("the form can email the link, and says when the email did not go", () => {
  assert.match(PAGE, /sendInviteEmail\(/);
  assert.match(PAGE, /The email to \{made\.email\} was not sent/);
});

test("the old invitation addresses redirect to the Members pages", () => {
  const list = readFileSync(new URL("../pages/workspace/invites.astro", import.meta.url), "utf8");
  const form = readFileSync(new URL("../pages/workspace/invites/new.astro", import.meta.url), "utf8");
  assert.match(list, /Astro\.redirect\("\/workspace\/members"\)/);
  assert.match(form, /Astro\.redirect\("\/workspace\/members\/new"\)/);
});
