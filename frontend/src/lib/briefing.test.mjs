import assert from "node:assert/strict";
import { test } from "node:test";
import { briefingHeadline } from "./briefing.ts";

test("says how many decisions are waiting, in words up to nine", () => {
  assert.equal(briefingHeadline(1, 0), "One thing is waiting for you.");
  assert.equal(briefingHeadline(3, 5), "Three things are waiting for you.");
  assert.equal(briefingHeadline(12, 0), "12 things are waiting for you.");
});

test("tells no decisions apart from nothing at all", () => {
  assert.equal(briefingHeadline(0, 4), "Nothing needs a decision.");
  assert.equal(briefingHeadline(0, 0), "Nothing is waiting for you.");
});
