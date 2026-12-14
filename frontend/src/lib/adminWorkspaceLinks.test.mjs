// Admin → Manage workspace is about the workspace in its address. The workspace pages (/workspace/…) are about the signed-in admin's own
// active workspace, so a link from one to the other would have them act on the wrong one.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

test("a workspace's admin page does not link to another workspace's members or invites", () => {
  const page = readFileSync(new URL("../pages/admin/groups/[id].astro", import.meta.url), "utf8");

  assert.doesNotMatch(page, /href=\{?[`"']\/workspace\/(members|invites)/);
});
