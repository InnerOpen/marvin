// logoutWarning.ts: logout asks before discarding queued uploads, and also when it cannot tell whether there are any. Run with `npm test`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { logoutWarning } from "./logoutWarning.ts";

test("nothing waiting: no question", () => {
  assert.equal(logoutWarning(0), null);
});

test("uploads waiting: the count, singular and plural", () => {
  assert.equal(logoutWarning(1), "1 upload hasn't been sent yet and will be discarded. Log out anyway?");
  assert.match(logoutWarning(3), /^3 uploads haven't been sent yet/);
});

test("a queue that cannot be read is not 'none': logout asks", () => {
  assert.match(logoutWarning(null), /Couldn't check/);
});
