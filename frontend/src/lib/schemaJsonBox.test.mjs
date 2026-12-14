// The schema editor's JSON box is a textarea that is typed into and written from the form. Once typed in, only `.value` changes what it
// shows (`textContent` sets the default, which the browser no longer displays), and "Apply JSON to Form" reads `.value`: a box left on
// what was pasted would undo every later edit of the form.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const EDITOR = readFileSync(new URL("../components/SchemaEditor.astro", import.meta.url), "utf8");

test("the form writes the JSON box through its value", () => {
  const writes = [...EDITOR.matchAll(/(?:preview|getElementById\('schema-preview-json'\))\.(\w+) = JSON\.stringify\(schema/g)].map((m) => m[1]);

  assert.deepEqual(writes, ["value", "value"]);
});
