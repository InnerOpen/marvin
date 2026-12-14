// A metric number next to its unit (metricText.ts). Run with `npm test`. The same cases are in
// tests/test_workflow_metrics.py: the server's text and this one must agree.

import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { METRIC_UNITS, amountText, numberText } from "./metricText.ts";

describe("amountText", () => {
  test("cents and dollars read as US dollars", () => {
    assert.equal(amountText(11261, "cents"), "$112.61");
    assert.equal(amountText(3541303, "cents"), "$35,413.03");
    assert.equal(amountText(0, "cents"), "$0.00");
    assert.equal(amountText(112.61, "dollars"), "$112.61");
  });

  test("percent and ratio read as a percentage", () => {
    assert.equal(amountText(12.5, "percent"), "12.5%");
    assert.equal(amountText(0.125, "ratio"), "12.5%");
  });

  test("seconds, minutes and hours read as a duration", () => {
    assert.equal(amountText(3725, "seconds"), "1h 2m");
    assert.equal(amountText(45, "seconds"), "45s");
    assert.equal(amountText(90, "minutes"), "1h 30m");
    assert.equal(amountText(26, "hours"), "1d 2h");
    assert.equal(amountText(0.5, "seconds"), "0.5s");
    assert.equal(amountText(0, "seconds"), "0s");
    assert.equal(amountText(-90, "seconds"), "-1m 30s");
  });

  test("bytes read as a size", () => {
    assert.equal(amountText(1536000, "bytes"), "1.5 MB");
    assert.equal(amountText(512, "bytes"), "512 B");
  });

  test("count reads as a whole number with separators", () => {
    assert.equal(amountText(35413, "count"), "35,413");
    assert.equal(amountText(2.5, "count"), "2.5");
  });

  test("another unit follows the number, and no unit is the bare number", () => {
    assert.equal(amountText(12, "kg"), "12 kg");
    assert.equal(amountText(0.25, "%"), "0.25 %");
    assert.equal(amountText(12, ""), "12");
    assert.equal(amountText(12, undefined), "12");
    assert.equal(numberText(0.1 + 0.2), "0.3");
  });

  test("the list the builder suggests is the list that is formatted", () => {
    assert.deepEqual(
      [...METRIC_UNITS],
      ["cents", "dollars", "percent", "ratio", "seconds", "minutes", "hours", "bytes", "count"],
    );
  });
});
