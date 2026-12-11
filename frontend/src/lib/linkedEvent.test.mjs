// withLinkedEvent (linkedEvent.ts): a link to an event older than the page's latest events still opens it. Run with `npm test`.

import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { withLinkedEvent } from "./linkedEvent.ts";

const OLD = "cbd283a0-2df3-417d-b1a7-7408ada30108";
const latest = [
  { eventId: "11111111-1111-4111-8111-111111111111", occurredAt: "2026-12-11T10:00:00Z" },
  { event_id: "22222222-2222-4222-8222-222222222222", occurred_at: "2026-12-11T09:00:00Z" },
];
const old = { eventId: OLD, occurredAt: "2026-10-01T09:00:00Z" };
const never = () => assert.fail("should not fetch");

describe("withLinkedEvent", () => {
  test("no link: the events as they are, nothing fetched", async () => {
    assert.deepEqual(await withLinkedEvent(latest, null, never), { events: latest, added: false, missing: false });
  });

  test("an event already listed is not fetched again, whichever way its id is written", async () => {
    const out = await withLinkedEvent(latest, "22222222-2222-4222-8222-222222222222".toUpperCase(), never);
    assert.deepEqual(out, { events: latest, added: false, missing: false });
  });

  test("an older event is fetched and added after the newer ones", async () => {
    const asked = [];
    const out = await withLinkedEvent(latest, OLD, async (id) => {
      asked.push(id);
      return old;
    });
    assert.deepEqual(asked, [OLD]);
    assert.equal(out.added, true);
    assert.equal(out.missing, false);
    assert.deepEqual(out.events, [...latest, old]);
  });

  test("an event this log can't show (404, or not an id) is marked missing and the list is left alone", async () => {
    const refused = await withLinkedEvent(latest, OLD, async () => {
      throw new Error("404");
    });
    assert.deepEqual(refused, { events: latest, added: false, missing: true });
    assert.deepEqual(await withLinkedEvent(latest, "not-an-id", never), { events: latest, added: false, missing: true });
    assert.deepEqual(await withLinkedEvent(latest, OLD, async () => null), { events: latest, added: false, missing: true });
  });
});
