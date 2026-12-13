// What New Resource posts (resourceForm.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { newResourcePayload } from "./resourceForm.ts";

test("sends the metadata under a key the API reads", () => {
  const form = new FormData();
  for (const [key, value] of Object.entries({ name: "Cotton", slug: "cotton", resource_type: "supplier", url: "", metadata_: '{"a": 1}' }))
    form.set(key, value);
  assert.deepEqual(newResourcePayload(form), {
    name: "Cotton",
    slug: "cotton",
    resource_type: "supplier",
    metadataJson: { a: 1 },
  });
});

test("refuses invalid metadata rather than creating the resource without it", () => {
  const form = new FormData();
  form.set("name", "A");
  form.set("metadata_", "{oops");
  assert.throws(() => newResourcePayload(form), /Metadata/);
});
