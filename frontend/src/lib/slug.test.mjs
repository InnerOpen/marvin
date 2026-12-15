// Slugs from names (lib/slug.ts), and the other builders that fold accents the same way. Run with `npm test`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { uploadSlug } from "./linkedItems.ts";
import { slugFor } from "./packageFile.ts";
import { envSlug, followName, slugify } from "./slug.ts";

test("slugify makes the page's slugs", () => {
  assert.equal(slugify("  Bird photo (RAW)! "), "bird-photo-raw");
  assert.equal(slugify("a_b  c--d"), "a-b-c-d");
});

test("an accented letter keeps its base letter everywhere a name becomes a slug", () => {
  assert.equal(slugify("Café à Noël"), "cafe-a-noel");
  assert.equal(slugFor("Café à Noël"), "cafe-a-noel");
  assert.equal(uploadSlug("Café à Noël.jpg", ""), "cafe-a-noel");
});

test("an environment slug is upper case with underscores", () => {
  assert.equal(envSlug(" Site URL (prod) "), "SITE_URL_PROD");
  assert.equal(envSlug("Clé d'API"), "CLE_D_API");
});

test("the slug follows the name until the slug is typed in", () => {
  const box = () => Object.assign(new EventTarget(), { value: "" });
  const name = box();
  const slug = box();
  followName(name, slug);
  const type = (field, value) => {
    field.value = value;
    field.dispatchEvent(new Event("input"));
  };
  type(name, "My Kit");
  assert.equal(slug.value, "my-kit");
  type(slug, "mine");
  type(name, "Other");
  assert.equal(slug.value, "mine");
});
