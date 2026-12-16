// pollNotes.ts: a poller that cannot reach the server, or ran out of time, says so. Run with `npm test`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { POLL_FAILURES_BEFORE_NOTE, stoppedWatchingNote, unreachableNote } from "./pollNotes.ts";

test("a blip or two is retried quietly", () => {
  for (let n = 0; n < POLL_FAILURES_BEFORE_NOTE; n++) assert.equal(unreachableNote(n), null);
});

test("a streak of failed polls is said out loud", () => {
  assert.match(unreachableNote(POLL_FAILURES_BEFORE_NOTE), /Can't reach the server/);
  assert.match(unreachableNote(50), /Can't reach the server/);
});

test("running out of time says how long it watched and what to do", () => {
  assert.equal(stoppedWatchingNote(30), "Stopped checking after 30 minutes. Reload the page to see where this stands.");
});
