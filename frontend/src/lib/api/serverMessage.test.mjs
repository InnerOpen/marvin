// A refusal reads in the server's words. The SDK's errors for 403 and 404 carry no body ("Authentication failed",
// "Resource not found"), so these calls go through fetchApi; moving one to the SDK fails here. Run with `npm test`.

import "../testHooks.mjs";

import assert from "node:assert/strict";
import { test } from "node:test";

const email = await import("./admin/emailTemplates.ts");
const automations = await import("./automations.ts");
const collections = await import("./collections.ts");
const events = await import("./eventConnections.ts");
const integrations = await import("./integrations.ts");
const platform = await import("./platform.ts");

const calls = {
  "event connections summary": () => events.getEventConnectionsSummary("t"),
  "event connections": () => events.getEventConnections("entry_published", "t"),
  "smart rules preview": () => collections.previewSmartRules("entry", {}, 10, "t"),
  "resolve alert": () => integrations.resolveAttention("i", "a", "t"),
  "error overrides": () => integrations.setErrorOverrides("i", {}, "t"),
  "input options": () => integrations.listInputOptions("i", "post", "channel", "t"),
  "dry run on a sample": () => automations.dryRunAutomation("w", { kind: "entry", id: "e" }, "t"),
  "dry run samples": () => automations.listDryRunSamples("w"),
  "email templates": () => email.listSystemEmailTemplates("t"),
  "email template": () => email.getSystemEmailTemplate("e", "t"),
  "create email template": () => email.createSystemEmailTemplate({}, "t"),
  "update email template": () => email.updateSystemEmailTemplate("e", {}, "t"),
  "delete email template": () => email.deleteSystemEmailTemplate("e", "t"),
  "test email": () => email.sendSystemTemplateTestEmail("e", "a@example.com", "t"),
  "filtered assets": () => platform.getAssets("t", { sort: "newest" }),
};

for (const [name, call] of Object.entries(calls)) {
  test(`${name}: a 403 and a 404 say what the server said`, async () => {
    const real = globalThis.fetch;
    try {
      for (const [status, detail] of [[403, "Only workspace owners can do this."], [404, "That one was deleted."]]) {
        globalThis.fetch = async () => Response.json({ detail }, { status });
        await assert.rejects(call, { message: detail });
      }
    } finally {
      globalThis.fetch = real;
    }
  });
}
