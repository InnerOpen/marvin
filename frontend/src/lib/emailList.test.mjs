import assert from "node:assert/strict";
import { test } from "node:test";
import { parseEmails } from "./emailList.ts";

test("a pasted list becomes one address each, in order, without repeats or blanks", () => {
  assert.deepEqual(parseEmails("a@x.test\nB@x.test, c@x.test;  a@x.test\r\n\n"), ["a@x.test", "b@x.test", "c@x.test"]);
  assert.deepEqual(parseEmails("   "), []);
  assert.deepEqual(parseEmails(""), []);
  assert.deepEqual(parseEmails("Name <n@x.test>"), ["name", "<n@x.test>"]); // not parsed any further: the server says what is not an address
});
