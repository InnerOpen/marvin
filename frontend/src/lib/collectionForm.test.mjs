// Collection form helpers (collectionForm.ts). Run with `npm test` — plain `node --test`.

import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { IS_PUBLIC_FIELD, isPublicFromForm, newCollectionPayload } from "./collectionForm.ts";

describe("isPublicFromForm", () => {
  test("checked visibility toggle sends is_public true", () => {
    const form = new FormData();
    form.set(IS_PUBLIC_FIELD, "true");
    assert.equal(isPublicFromForm(form), true);
  });

  test("unchecked visibility toggle (field absent) sends is_public false", () => {
    assert.equal(isPublicFromForm(new FormData()), false);
  });
});

describe("newCollectionPayload", () => {
  const form = (fields) => {
    const data = new FormData();
    for (const [key, value] of Object.entries(fields)) data.set(key, value);
    return data;
  };

  test("sends the metadata and rules under the keys the API reads", () => {
    const payload = newCollectionPayload(
      form({ name: "A", sort_order: "2", is_smart: "true", smartRules: '{"match": "all"}', metadata: '{"a": 1}', description: "" }),
    );
    assert.deepEqual(payload, { name: "A", sort_order: 2, is_smart: true, smartRules: { match: "all" }, metadataJson: { a: 1 }, is_public: false });
  });

  for (const [field, label] of [["smartRules", /Smart rules/], ["metadata", /Metadata/]]) {
    test(`refuses invalid ${field} rather than creating the collection without it`, () => {
      assert.throws(() => newCollectionPayload(form({ name: "A", [field]: "{oops" })), label);
    });
  }
});
