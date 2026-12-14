// The AI executions filter (lib/aiExecutionStatus.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { matchesStatusFilter } from "./aiExecutionStatus.ts";

test("Running shows every execution the row colours as running", () => {
  for (const status of ["running", "pending", "awaiting_approval"]) assert.equal(matchesStatusFilter(status, "running"), true, status);
  assert.equal(matchesStatusFilter("completed", "running"), false);
  assert.equal(matchesStatusFilter("completed", "completed"), true);
  assert.equal(matchesStatusFilter("failed", "all"), true);
});
