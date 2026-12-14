// datetime-local ↔ UTC conversion for the entry editor's schedule fields (localDatetime.ts). Run
// with `npm test` — plain `node --test`, which strips the .ts types itself. Plain JS so
// `astro check` leaves it alone. Each test file runs in its own process, so pinning TZ here
// only affects this file.

process.env.TZ = "America/Chicago";

import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { formatTimestamp, parseUtc, fromDatetimeLocalValue, hasPassed, toDatetimeLocalValue } from "./localDatetime.ts";

describe("toDatetimeLocalValue", () => {
  test("shows a UTC timestamp as the viewer's wall-clock time", () => {
    // 15:30 UTC on Oct 3 is 10:30 CDT (UTC-5).
    assert.equal(toDatetimeLocalValue("2026-10-03T15:30:00+00:00"), "2026-10-03T10:30");
  });

  test("handles the Z suffix and crossing midnight", () => {
    assert.equal(toDatetimeLocalValue("2026-10-03T02:00:00Z"), "2026-10-02T21:00");
  });

  test("is empty for null, empty and invalid input", () => {
    assert.equal(toDatetimeLocalValue(null), "");
    assert.equal(toDatetimeLocalValue(""), "");
    assert.equal(toDatetimeLocalValue("not a date"), "");
  });
});

describe("fromDatetimeLocalValue", () => {
  test("reads the picker value as the viewer's local time and returns UTC", () => {
    assert.equal(fromDatetimeLocalValue("2026-10-03T10:30"), "2026-10-03T15:30:00.000Z");
  });

  test("uses standard time offsets outside DST", () => {
    // CST is UTC-6.
    assert.equal(fromDatetimeLocalValue("2026-12-01T09:00"), "2026-12-01T15:00:00.000Z");
  });

  test("is empty when the picker is cleared, so the schedule is cleared", () => {
    assert.equal(fromDatetimeLocalValue(""), "");
    assert.equal(fromDatetimeLocalValue(null), "");
  });

  test("round-trips through the picker without drifting", () => {
    const iso = "2026-10-03T15:30:00.000Z";
    assert.equal(fromDatetimeLocalValue(toDatetimeLocalValue(iso)), iso);
  });
});

describe("hasPassed", () => {
  const now = new Date("2026-10-03T15:30:00Z");

  test("is true for a timestamp at or before now", () => {
    assert.equal(hasPassed("2026-10-03T15:29:00Z", now), true);
    assert.equal(hasPassed("2026-10-03T15:30:00Z", now), true);
  });

  test("is false for a later timestamp", () => {
    assert.equal(hasPassed("2026-10-03T15:31:00Z", now), false);
  });

  test("is false for unset and invalid input", () => {
    assert.equal(hasPassed("", now), false);
    assert.equal(hasPassed(null, now), false);
    assert.equal(hasPassed("not a date", now), false);
  });
});

test("a timestamp in a given zone, for the server's UTC fallback", () => {
  const iso = "2026-10-12T18:45:17Z";
  assert.match(formatTimestamp(iso, "datetime", "UTC"), /6:45/);
  assert.match(formatTimestamp(iso, "datetime", "America/New_York"), /2:45/);
  assert.match(formatTimestamp(iso, "short-date", "UTC"), /Oct\s+12/);
  assert.equal(formatTimestamp("not a date"), "");
});

test("a zone-less server timestamp is UTC, not local", () => {
  assert.equal(parseUtc("2026-10-12T18:45:17.247863").toISOString(), "2026-10-12T18:45:17.247Z");
  assert.equal(parseUtc("2026-10-12T18:45:17+02:00").toISOString(), "2026-10-12T16:45:17.000Z");
  assert.equal(parseUtc(""), null);
});

describe("a server time without a zone", () => {
  // The API writes UTC without a zone; a browser reading it as local time shifts it by the viewer's offset.
  test("is UTC for the picker and for the passed-already check", () => {
    assert.equal(toDatetimeLocalValue("2026-10-03T15:30:00.247863"), "2026-10-03T10:30");
    assert.equal(hasPassed("2026-10-03T15:30:00", new Date("2026-10-03T15:30:01Z")), true);
    assert.equal(hasPassed("2026-10-03T15:30:00", new Date("2026-10-03T15:29:59Z")), false);
  });
});
