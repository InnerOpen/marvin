import assert from "node:assert/strict";
import { test } from "node:test";
import { badgeFor, loadTracker, loadFailureNote } from "./loadFailures.ts";

const quiet = () => {
  const lines = [];
  return { lines, log: (...a) => lines.push(a) };
};

test("a read that works returns its value and records nothing", async () => {
  const { lines, log } = quiet();
  const t = loadTracker("[Test]", log);
  assert.equal(await t.attempt("Counts", async () => 7, 0), 7);
  assert.deepEqual(t.failed, []);
  assert.equal(lines.length, 0);
});

test("a failed read logs with its label, returns the fallback and is recorded", async () => {
  const { lines, log } = quiet();
  const t = loadTracker("[Test]", log);
  const boom = new Error("500");
  assert.deepEqual(await t.attempt("Counts", async () => Promise.reject(boom), {}), {});
  assert.deepEqual(t.failed, ["Counts"]);
  assert.equal(lines.length, 1);
  assert.match(String(lines[0][0]), /\[Test\].*Counts/);
  assert.equal(lines[0][1], boom);
});

test("a 403 is an answer, not a failure, when the caller says so", async () => {
  const { lines, log } = quiet();
  const t = loadTracker("[Test]", log);
  const forbidden = Object.assign(new Error("no"), { status: 403 });
  assert.deepEqual(await t.attempt("Metrics", async () => Promise.reject(forbidden), [], { forbiddenOk: true }), []);
  assert.deepEqual(t.failed, []);
  assert.equal(lines.length, 0);
  // Without the option a 403 is still a failure.
  await t.attempt("Other", async () => Promise.reject(forbidden), []);
  assert.deepEqual(t.failed, ["Other"]);
});

test("a synchronous throw inside the loader is caught too", async () => {
  const { log } = quiet();
  const t = loadTracker("[Test]", log);
  await t.attempt("Sync", () => {
    throw new Error("x");
  }, null);
  assert.deepEqual(t.failed, ["Sync"]);
});

test("the note names every failed read once, and is null when none failed", () => {
  assert.equal(loadFailureNote([]), null);
  assert.equal(loadFailureNote(["Counts", "Counts", "Metrics"]), "Could not load: Counts, Metrics.");
});

test("a badge reads ? with the reason when its read failed, never the count", () => {
  assert.deepEqual(badgeFor("3", false, "Open alerts"), { text: "3", title: "Open alerts" });
  assert.deepEqual(badgeFor("", true, "Open alerts"), { text: "?", title: "Could not read: Open alerts" });
});
