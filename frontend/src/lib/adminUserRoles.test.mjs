// Admin → Create User posts its form fields as they are, so the role select has to name the platform role the API
// reads: the legacy `admin` flag grants nothing. Run with `npm test`.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, test } from "node:test";

const page = readFileSync(new URL("../pages/admin/users/new.astro", import.meta.url), "utf8");

describe("Admin → Create User role", () => {
  test("posts platform_role, with the two roles the backend has", () => {
    assert.match(page, /<select id="platform_role" name="platform_role">/);
    assert.deepEqual(
      [...page.matchAll(/\{ value: "([A-Z_]+)", label:/g)].map((m) => m[1]),
      ["NONE", "SUPER_ADMIN"],
    );
    assert.doesNotMatch(page, /data\.admin\b/);
  });
});
