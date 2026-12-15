// What the two Backups pages ask the server (lib/backupPage.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { failureText, requestJson } from "./backupPage.ts";

const answering = async (response, run) => {
  const real = globalThis.fetch;
  globalThis.fetch = async () => response;
  try {
    return await run();
  } finally {
    globalThis.fetch = real;
  }
};

test("a refusal says the server's detail, and a crash in plain text says the status", async () => {
  await answering(Response.json({ detail: "Owners only." }, { status: 403 }), () => assert.rejects(requestJson("/u"), /Owners only\./));
  await answering(new Response("Internal Server Error", { status: 500 }), () => assert.rejects(requestJson("/u"), /Server error: 500/));
  assert.equal(failureText(new Error("boom")), "✗ boom");
  assert.equal(failureText("x", "Import failed"), "✗ Import failed");
});
