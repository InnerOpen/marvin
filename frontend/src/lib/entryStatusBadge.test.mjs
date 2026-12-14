// Every status the API has shows with words of its own in the List and Cards views. Run with `npm test`.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { statusBadge } from "./entryStatusBadge.ts";

const BACKEND = readFileSync(new URL("../../../src/marvin/schemas/platform/entries.py", import.meta.url), "utf8");
const statuses = [...BACKEND.match(/^ENTRY_STATUSES = \{([^}]*)\}/m)[1].matchAll(/"(\w+)"/g)].map((m) => m[1]);

test("no status is shown as its machine name", () => {
  for (const status of statuses) {
    assert.notEqual(statusBadge(status).cls, "s-default", status);
    assert.doesNotMatch(statusBadge(status).label, /_/, status);
  }
});
