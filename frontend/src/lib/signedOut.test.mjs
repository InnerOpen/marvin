// What requireAuth takes as "signed out" (lib/signedOut.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { isSignedOut } from "./signedOut.ts";

test("a refused session is signed out; an outage is not", () => {
  assert.equal(isSignedOut({ statusCode: 401 }), true);
  assert.equal(isSignedOut({ status: 403 }), true);
  assert.equal(isSignedOut({ statusCode: 500 }), false);
  assert.equal(isSignedOut(new TypeError("fetch failed")), false);
});
