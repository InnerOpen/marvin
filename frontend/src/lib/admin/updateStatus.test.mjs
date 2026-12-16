// Admin overview update line (updateStatus.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { updateStatus } from "./updateStatus.ts";

describe("updateStatus", () => {
  test("the same version is up to date, with or without a leading v", () => {
    assert.deepEqual(updateStatus("1.4.0", "v1.4.0"), { kind: "current", label: "Up to date" });
    assert.deepEqual(updateStatus("v1.4.0", "1.4.0"), { kind: "current", label: "Up to date" });
  });

  test("a different release is an available update", () => {
    assert.deepEqual(updateStatus("1.4.0", "v1.5.0"), { kind: "available", label: "Update available: v1.5.0" });
  });

  test("an unknown latest version is never 'Up to date'", () => {
    const s = updateStatus("1.4.0", "unknown");
    assert.equal(s.kind, "unknown");
    assert.equal(s.label, "Could not check for updates");
  });

  test("the reason is shown when the API gives one", () => {
    assert.equal(updateStatus("1.4.0", "no releases").label, "Could not check for updates: no releases");
    assert.equal(updateStatus("1.4.0", "error fetching version").label, "Could not check for updates: error fetching version");
  });

  test("an empty or missing latest version is unknown too", () => {
    assert.equal(updateStatus("1.4.0", "").kind, "unknown");
    assert.equal(updateStatus("1.4.0", null).kind, "unknown");
    assert.equal(updateStatus("1.4.0", undefined).kind, "unknown");
  });
});
