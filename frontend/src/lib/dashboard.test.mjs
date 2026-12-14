// The home page's "how long ago". Run with `npm test`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { relTime } from "./dashboard.ts";

test("minutes, hours and days, then nothing from a week on", () => {
  const now = Date.parse("2026-10-10T12:00:00Z");
  assert.equal(relTime("2026-10-10T11:59:30Z", now), "just now");
  assert.equal(relTime("2026-10-10T11:55:00", now), "5m ago"); // the API writes UTC without a zone
  assert.equal(relTime("2026-10-10T09:00:00Z", now), "3h ago");
  assert.equal(relTime("2026-10-04T12:00:00Z", now), "6d ago");
  assert.equal(relTime("2026-10-03T12:00:00Z", now), null);
  assert.equal(relTime(null, now), null);
});
