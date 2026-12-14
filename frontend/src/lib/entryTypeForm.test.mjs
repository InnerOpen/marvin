// What the entry type pages save (entryTypeForm.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { entryTypePayload, renderingFromBoxes } from "./entryTypeForm.ts";

const form = (fields) => {
  const data = new FormData();
  for (const [key, value] of Object.entries({ name: "Art", ...fields })) data.set(key, value);
  return data;
};

describe("entryTypePayload", () => {
  test("an emptied box on the edit page clears what is stored", () => {
    const payload = entryTypePayload(form({ icon: "", description: "", rendering_json: "", recipe_json: " " }), "update");
    assert.deepEqual(
      [payload.icon, payload.description, payload.renderingJson, payload.recipeJson],
      [null, null, null, null],
    );
  });

  test("a box the form doesn't have, and an empty one on a new type, are left out", () => {
    for (const payload of [entryTypePayload(form({}), "update"), entryTypePayload(form({ description: "", recipe_json: "" }), "create")]) {
      assert.deepEqual([payload.description, payload.renderingJson, payload.recipeJson], [undefined, undefined, undefined]);
    }
  });

  test("a built-in type's disabled Name box sends no name, not a null one", () => {
    const data = form({ description: "new" });
    data.delete("name");
    assert.equal(entryTypePayload(data, "update").name, undefined);
  });

  for (const [field, label] of [
    ["recipe_json", /Structured contract/],
    ["schema_json", /Schema/],
    ["rendering_json", /Rendering/],
    ["capabilities_json", /Capabilities/],
  ]) {
    test(`refuses invalid ${field} instead of saving without it`, () => {
      assert.throws(() => entryTypePayload(form({ [field]: '{"a": ' }), "update"), label);
    });
  }
});

describe("renderingFromBoxes", () => {
  const boxes = { renderer: "page", package: "", version: "" };

  test("keeps the settings the form has no box for", () => {
    const stored = { renderer: "form", package: "p", config: { wide: true } };
    assert.deepEqual(JSON.parse(renderingFromBoxes(stored, boxes)), { renderer: "page", config: { wide: true } });
  });

  test("is empty once the boxes are cleared and nothing else is stored", () => {
    assert.equal(renderingFromBoxes({ renderer: "form" }, { renderer: "", package: "", version: "" }), "");
  });
});
