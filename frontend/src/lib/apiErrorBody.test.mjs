// What a failed API answer says (lib/api/errorBody.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { readErrorBody } from "./api/errorBody.ts";

const answer = (body, type) => new Response(body, { status: 500, headers: { "content-type": type } });

test("JSON is parsed, anything else is text", async () => {
  assert.deepEqual(await readErrorBody(answer('{"detail":"no"}', "application/json")), { detail: "no" });
  assert.equal(await readErrorBody(answer("<h1>Bad gateway</h1>", "text/html")), "<h1>Bad gateway</h1>");
});

test("a JSON answer that was cut off keeps what arrived", async () => {
  assert.equal(await readErrorBody(answer('{"detail":"the datab', "application/json")), '{"detail":"the datab');
});
