// Which connections the email template page may remove on save (emailSubscriptions.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { editableSubscriptions } from "./emailSubscriptions.ts";

const subscriptions = [
  { id: "1", eventType: "entry_published" },
  { id: "2", eventType: "removed_custom_event" },
];

test("only a connection with a box on the page can be removed by unticking it", () => {
  assert.deepEqual(editableSubscriptions(subscriptions, ["entry_published", "entry_created"]), { entry_published: "1" });
});

test("with no events to show, a save removes nothing", () => {
  assert.deepEqual(editableSubscriptions(subscriptions, []), {});
});
