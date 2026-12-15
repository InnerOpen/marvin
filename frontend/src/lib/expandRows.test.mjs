// The log tables' expand buttons (lib/expandRows.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { bindExpandRows } from "./expandRows.ts";

test("a button opens and closes its row, and says which it is", () => {
  const button = Object.assign(new EventTarget(), {
    dataset: { target: "d-0" },
    textContent: "▶",
    attrs: {},
    setAttribute(name, value) {
      this.attrs[name] = value;
    },
  });
  const row = { hidden: true };
  globalThis.document = { querySelectorAll: () => [button], getElementById: (id) => (id === "d-0" ? row : null) };
  const opened = [];
  try {
    bindExpandRows((_, r) => opened.push(r));
    assert.equal(button.attrs["aria-expanded"], "false");
    button.dispatchEvent(new Event("click"));
    assert.deepEqual([row.hidden, button.textContent, button.attrs["aria-expanded"]], [false, "▼", "true"]);
    button.dispatchEvent(new Event("click"));
    assert.deepEqual([row.hidden, button.textContent, opened.length], [true, "▶", 1]);
  } finally {
    delete globalThis.document;
  }
});
