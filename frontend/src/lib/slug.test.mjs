// Slugs from names (lib/slug.ts), and the other builders that fold accents the same way. Run with `npm test`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { uploadSlug } from "./linkedItems.ts";
import { slugFor } from "./packageFile.ts";
import { slugify } from "./slug.ts";

test("slugify makes the page's slugs", () => {
  assert.equal(slugify("  Bird photo (RAW)! "), "bird-photo-raw");
  assert.equal(slugify("a_b  c--d"), "a-b-c-d");
});

test("an accented letter keeps its base letter everywhere a name becomes a slug", () => {
  assert.equal(slugify("Café à Noël"), "cafe-a-noel");
  assert.equal(slugFor("Café à Noël"), "cafe-a-noel");
  assert.equal(uploadSlug("Café à Noël.jpg", ""), "cafe-a-noel");
});
