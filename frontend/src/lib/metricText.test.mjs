// A metric number next to its unit (metricText.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { amountText, numberText } from "./metricText.ts";

describe("amountText", () => {
  test("cents read as dollars and cents", () => {
    assert.equal(amountText(11261, "cents"), "$112.61");
    assert.equal(amountText(3541303, "cents"), "$35,413.03");
    assert.equal(amountText(0, "cents"), "$0.00");
  });

  test("another unit follows the number", () => {
    assert.equal(amountText(12, "kg"), "12 kg");
    assert.equal(amountText(0.25, "%"), "0.25 %");
  });

  test("no unit is the bare number, trimmed of float noise", () => {
    assert.equal(amountText(12, ""), "12");
    assert.equal(amountText(12, undefined), "12");
    assert.equal(numberText(0.1 + 0.2), "0.3");
  });
});
