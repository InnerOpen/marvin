// Every status an entry can have (but the Trash, which isn't chosen) is offered wherever a status is picked, under one name.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { describeCondition, valueChoices } from "./conditions.ts";
import { STATUSES } from "./entryQuery.ts";
import { ENTRY_STATUSES } from "./smartRules.ts";

const BACKEND = readFileSync(new URL("../../../src/marvin/schemas/platform/entries.py", import.meta.url), "utf8");
const statuses = [...BACKEND.match(/^ENTRY_STATUSES = \{([^}]*)\}/m)[1].matchAll(/"(\w+)"/g)].map((m) => m[1]).filter((s) => s !== "trashed");

test("a condition on an entry's status offers every status", () => {
  for (const field of ["entry.status", "event.after.status", "event.before.status"]) {
    assert.deepEqual(valueChoices(field).map((c) => c.value).sort(), [...statuses].sort(), field);
  }
});

test("smart rules offer every status, and every one has a name", () => {
  assert.deepEqual([...ENTRY_STATUSES].sort(), [...statuses].sort());
  for (const status of statuses) assert.ok(STATUSES[status], status);
});

test("a condition reads an approved status back by its name", () => {
  const read = describeCondition({ field: "entry.status", op: "eq", value: "approved" }, []);
  assert.match(read, /Approved/);
  assert.doesNotMatch(read, /"/);
});
