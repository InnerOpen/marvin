import assert from "node:assert/strict";
import { describe, test } from "node:test";
import {
  formatDuration,
  formatEncryption,
  formatInterval,
  formatRetention,
  formatSchedule,
  stateBadge,
} from "./backupHealth.ts";

describe("stateBadge", () => {
  test("states and statuses get a label and a tone", () => {
    assert.deepEqual(stateBadge("ok"), { label: "OK", tone: "ok" });
    assert.deepEqual(stateBadge("overdue"), { label: "Overdue", tone: "err" });
    assert.deepEqual(stateBadge("partial"), { label: "Partial", tone: "warn" });
    assert.deepEqual(stateBadge("missed"), { label: "Missed", tone: "err" });
    assert.deepEqual(stateBadge("unknown"), { label: "No schedule", tone: "muted" });
  });
  test("an unknown value is shown as is", () => {
    assert.deepEqual(stateBadge("weird"), { label: "weird", tone: "muted" });
  });
});

describe("formatting", () => {
  test("durations", () => {
    assert.equal(formatDuration(8.73), "8.7 s");
    assert.equal(formatDuration(245), "4 min 05 s");
    assert.equal(formatDuration(119.6), "2 min 00 s");
    assert.equal(formatDuration(59.96), "1 min 00 s");
    assert.equal(formatDuration(3720), "1 h 02 min");
    assert.equal(formatDuration(null), "—");
  });
  test("intervals", () => {
    assert.equal(formatInterval(3600), "every hour");
    assert.equal(formatInterval(86400), "every 24 h");
    assert.equal(formatInterval(900), "every 15 min");
    assert.equal(formatInterval(null), "—");
  });
  test("retention leaves out what is off", () => {
    assert.equal(formatRetention({ keepHourly: 48, keepDaily: 30, keepWeekly: 8 }), "48 hourly · 30 daily · 8 weekly");
    assert.equal(formatRetention({ keepHourly: 0, keepDaily: 30, keepWeekly: 8 }), "30 daily · 8 weekly");
    assert.equal(formatRetention({ keepHourly: null, keepDaily: null, keepWeekly: null }), "—");
  });
  test("schedule names its zone", () => {
    assert.equal(formatSchedule("0 * * * *", "America/New_York"), "0 * * * * (America/New_York)");
    assert.equal(formatSchedule("30 2 * * *", null), "30 2 * * * (UTC)");
    assert.equal(formatSchedule(null, null), "—");
  });
});

describe("formatEncryption", () => {
  test("says how the last run stored the backups", () => {
    assert.equal(formatEncryption({ encryption: "age, 2 recipient(s)" }), "age, 2 recipient(s)");
    assert.equal(formatEncryption({ encryption: "none" }), "None (stored unencrypted)");
  });
  test("a run that did not say shows a dash", () => {
    assert.equal(formatEncryption({}), "—");
    assert.equal(formatEncryption(undefined), "—");
    assert.equal(formatEncryption(null), "—");
  });
});
