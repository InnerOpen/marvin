// The one wording of "how long ago" and of sizes (lib/format.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { agoWithin, daysAgo, formatBytes, timeAgo, timeFromNow } from "./format.ts";

const NOW = Date.parse("2026-10-10T12:00:00Z");
const before = (seconds) => new Date(NOW - seconds * 1000).toISOString();

test("a time gone by is counted in its largest whole unit; a future one is clock skew", () => {
  assert.deepEqual(
    [30, 5 * 60, 3 * 3600 + 59 * 60, 6 * 86400, -600].map((s) => agoWithin(before(s), NOW)),
    ["just now", "5 min ago", "3 h ago", "6 d ago", "just now"],
  );
  assert.equal(agoWithin("2026-10-10T11:55:00", NOW), "5 min ago"); // the API writes UTC without a zone
  assert.equal(agoWithin(before(7 * 86400), NOW, 7), null);
  assert.equal(agoWithin(null, NOW), null);
});

test("from a month on it is the date; no time is empty", () => {
  assert.equal(timeAgo(before(30 * 86400), NOW), "30 d ago");
  assert.equal(timeAgo("2026-08-01T12:00:00Z", NOW), "2026-08-01");
  assert.equal(timeAgo("not a date", NOW), "");
  assert.equal(timeAgo(undefined, NOW), "");
});

test("a time that may be ahead says which way", () => {
  assert.equal(timeFromNow(before(-12 * 60), NOW), "in 12 min");
  assert.equal(timeFromNow(before(3 * 3600), NOW), "3 h ago");
  assert.equal(timeFromNow(before(-20), NOW), "just now");
  assert.equal(timeFromNow(null, NOW), null);
});

test("by the day, with one and several worded apart", () => {
  assert.deepEqual(
    [0, 1, 3, 7, 15, 30, 70, 400, 800].map((d) => daysAgo(before(d * 86400), NOW)),
    ["Today", "Yesterday", "3 days ago", "1 week ago", "2 weeks ago", "1 month ago", "2 months ago", "1 year ago", "2 years ago"],
  );
  assert.equal(daysAgo(before(30 * 86400), NOW, 30), null);
  assert.equal(daysAgo("", NOW), null);
});

test("sizes go up in 1024 steps, with two places from a gigabyte", () => {
  assert.deepEqual(
    [0, 812, 1536, 5 * 1024 ** 2, 1.25 * 1024 ** 3, null].map(formatBytes),
    ["0 B", "812 B", "1.5 KB", "5.0 MB", "1.25 GB", "—"],
  );
});
