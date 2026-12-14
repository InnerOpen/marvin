// The words a recorder is opened with (lib/recorderButtons.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { scriptToRead } from "./recorderButtons.ts";

const form = { querySelector: (selector) => (selector === '[name="dataJson.words"]' ? { value: "Hello" } : null) };
const fields = JSON.stringify([{ label: "Words", field: "words" }, { label: "Direction", field: "tone" }]);

test("a sound take reads the form's text as it stands; a video take and a field without one do not", () => {
  assert.deepEqual(scriptToRead("audio", fields, form), { script: [{ label: "Words", text: "Hello" }, { label: "Direction", text: "" }] });
  assert.deepEqual(scriptToRead("video", fields, form), {});
  assert.deepEqual(scriptToRead("audio", undefined, form), {});
});
