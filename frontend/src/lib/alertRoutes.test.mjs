// The alert pages' required-input check (lib/alertRoutes.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { missingMessage } from "./alertRoutes.ts";

const targets = new Map([["s:post", { integrationName: "Slack", inputs: [{ key: "channel", label: "Channel", required: true }] }]]);

test("names each required input left empty, and says nothing when all are filled", () => {
  assert.equal(missingMessage([{ integrationId: "s", action: "post", args: {} }], targets), "Fill in: Slack: Channel");
  assert.equal(missingMessage([{ integrationId: "s", action: "post", args: { channel: "#ops" } }], targets), "");
});
