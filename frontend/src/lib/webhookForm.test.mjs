// What the webhook edit page saves for its event subscriptions. Run with `npm test`.

import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { subscriptionPatch } from "./webhookForm.ts";

describe("subscriptionPatch", () => {
  test("an untouched checklist, or one that could not load, leaves the subscriptions alone", () => {
    assert.deepEqual(subscriptionPatch(["a", "b"], ["b", "a"]), {});
    assert.deepEqual(subscriptionPatch([], []), {});
  });

  test("a changed checklist is the new selection, and clearing it clears", () => {
    assert.deepEqual(subscriptionPatch(["a"], ["a", "b"]), { subscribed_events: ["a", "b"] });
    assert.deepEqual(subscriptionPatch(["a"], []), { subscribed_events: null });
  });
});
