// The schedule part of the scheduled-task forms. Run with `npm test`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { runAtInputValue, scheduleFromForm } from "./scheduledTaskForm.ts";

const form = (fields) => new Map(Object.entries(fields));

test("each schedule type sends its own settings", () => {
  assert.deepEqual(scheduleFromForm(form({ schedule_type: "interval", interval_seconds: "3600" })), { schedule_type: "interval", schedule_config: { interval_seconds: 3600 } });
  assert.deepEqual(scheduleFromForm(form({ schedule_type: "cron", cron_expression: "0 * * * *", timezone: "" })), { schedule_type: "cron", schedule_config: { cron_expression: "0 * * * *" } });
  assert.deepEqual(scheduleFromForm(form({ schedule_type: "once", run_at: "2026-10-03T15:30" })), { schedule_type: "once", schedule_config: { run_at: "2026-10-03T15:30Z" } });
  assert.deepEqual(scheduleFromForm(form({ schedule_type: "once", run_at: "" })).schedule_config, { run_at: "" });
});

test("a run_at with a zone still shows in the UTC box", () => {
  assert.equal(runAtInputValue("2026-10-03T15:30:00Z"), "2026-10-03T15:30");
  assert.equal(runAtInputValue("2026-10-03T17:30:00+02:00"), "2026-10-03T15:30");
  assert.equal(runAtInputValue("2026-10-03T15:30"), "2026-10-03T15:30");
  assert.equal(runAtInputValue(undefined), "");
});
