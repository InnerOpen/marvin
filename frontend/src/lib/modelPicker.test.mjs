// The agent form keeps a model it can't list (modelPicker.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { keepCurrentOption } from "./modelPicker.ts";

const options = [
  { value: "", label: "Workspace default" },
  { value: "m-1", label: "m-1 (Prov)" },
];

test("a stored model that isn't listed stays selectable", () => {
  assert.deepEqual(keepCurrentOption(options, "gone").at(-1), { value: "gone", label: "gone (not available)" });
});

test("a listed model, or none, leaves the options alone", () => {
  for (const current of ["m-1", "", null, undefined]) assert.deepEqual(keepCurrentOption(options, current), options);
});
