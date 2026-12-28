import assert from "node:assert/strict";
import { test } from "node:test";
import { buttonShows } from "./wizard.ts";

const button = (when) => ({ entryType: "voice", label: "Record this voice", key: "voice", when });
const imported = { dataJson: { engine: "elevenlabs" }, metadataJson: { elevenlabs: { voice_id: "abc", category: "premade" } } };
const recorded = { dataJson: { engine: "local", clone_status: "ready" }, metadataJson: {} };
const byHand = { dataJson: { engine: "elevenlabs" }, metadataJson: null };
const unset = [{ field: "metadata.elevenlabs.voice_id", op: "unset" }];

test("a button with no condition shows on every entry", () => {
  for (const entry of [imported, recorded, byHand, {}]) {
    assert.equal(buttonShows(button(undefined), entry), true);
    assert.equal(buttonShows(button([]), entry), true);
  }
});

test("unset on an imported id hides the button on imported voices only", () => {
  assert.equal(buttonShows(button(unset), imported), false);
  assert.equal(buttonShows(button(unset), recorded), true);
  assert.equal(buttonShows(button(unset), byHand), true);
});

test("set is the opposite, and empty text or an empty list counts as unset", () => {
  const set = [{ field: "metadata.elevenlabs.voice_id", op: "set" }];
  assert.equal(buttonShows(button(set), imported), true);
  assert.equal(buttonShows(button(set), recorded), false);
  assert.equal(buttonShows(button(set), { metadataJson: { elevenlabs: { voice_id: "" } } }), false);
  assert.equal(buttonShows(button([{ field: "tags", op: "set" }]), { dataJson: { tags: [] } }), false);
  assert.equal(buttonShows(button([{ field: "x", op: "set" }]), { dataJson: { x: 0 } }), true);
});

test("eq and neq compare the value as text, and a missing field is empty text", () => {
  assert.equal(buttonShows(button([{ field: "engine", op: "eq", value: "local" }]), recorded), true);
  assert.equal(buttonShows(button([{ field: "engine", op: "eq", value: "local" }]), imported), false);
  assert.equal(buttonShows(button([{ field: "engine", op: "neq", value: "local" }]), imported), true);
  assert.equal(buttonShows(button([{ field: "missing", op: "neq", value: "x" }]), recorded), true);
  assert.equal(buttonShows(button([{ field: "n", op: "eq", value: "3" }]), { dataJson: { n: 3 } }), true);
});

test("every condition has to hold", () => {
  const both = [...unset, { field: "engine", op: "eq", value: "local" }];
  assert.equal(buttonShows(button(both), recorded), true);
  assert.equal(buttonShows(button(both), byHand), false);
});

test("a path through something that is not an object reads as nothing", () => {
  assert.equal(buttonShows(button(unset), { metadataJson: { elevenlabs: "oops" } }), true);
  assert.equal(buttonShows(button(unset), { metadataJson: { elevenlabs: ["x"] } }), true);
});
