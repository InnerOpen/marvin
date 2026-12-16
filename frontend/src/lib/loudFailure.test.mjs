// loudFailure.ts: best-effort reads stay quiet for 403/404 and log everything else. Run with `npm test`.

import assert from "node:assert/strict";
import { afterEach, beforeEach, describe, test } from "node:test";

import { isExpectedMiss, logFailure, logUnlessExpected, orFallback, statusOf } from "./loudFailure.ts";

let logged;
const realError = console.error;
beforeEach(() => {
  logged = [];
  console.error = (...args) => logged.push(args);
});
afterEach(() => {
  console.error = realError;
});

describe("statusOf", () => {
  test("reads status and statusCode", () => {
    assert.equal(statusOf({ status: 500 }), 500);
    assert.equal(statusOf({ statusCode: 404 }), 404);
  });
  test("is null for anything else", () => {
    assert.equal(statusOf(new TypeError("x")), null);
    assert.equal(statusOf(null), null);
    assert.equal(statusOf({ status: "500" }), null);
  });
});

describe("logUnlessExpected", () => {
  test("stays quiet for a 403 and a 404", () => {
    logUnlessExpected("read the thing", { status: 403 });
    logUnlessExpected("read the thing", { statusCode: 404 });
    assert.equal(logged.length, 0);
  });
  test("logs a 500, a network error and a code bug", () => {
    logUnlessExpected("read the thing", { status: 500 });
    logUnlessExpected("read the thing", new TypeError("fetch failed"));
    logUnlessExpected("read the thing", new Error("bug"));
    assert.equal(logged.length, 3);
    assert.match(logged[0][0], /read the thing/);
  });
  test("a caller can widen or narrow what is expected", () => {
    assert.equal(isExpectedMiss({ status: 401 }, [401]), true);
    logUnlessExpected("read the thing", { status: 403 }, [404]);
    assert.equal(logged.length, 1);
  });
});

test("logFailure always logs", () => {
  logFailure("read the thing", { status: 404 });
  assert.equal(logged.length, 1);
});

describe("orFallback", () => {
  test("gives the fallback and logs a real failure", async () => {
    const got = await Promise.reject({ status: 500 }).catch(orFallback("list the things", []));
    assert.deepEqual(got, []);
    assert.equal(logged.length, 1);
    assert.match(logged[0][0], /list the things/);
  });
  test("gives the fallback quietly for a 403", async () => {
    const got = await Promise.reject({ status: 403 }).catch(orFallback("list the things", null));
    assert.equal(got, null);
    assert.equal(logged.length, 0);
  });
  test("an empty expected list logs even a 403", async () => {
    await Promise.reject({ status: 403 }).catch(orFallback("list the things", null, []));
    assert.equal(logged.length, 1);
  });
});
