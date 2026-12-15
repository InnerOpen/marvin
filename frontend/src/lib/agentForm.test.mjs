// What the New and Edit agent forms send (lib/agentForm.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { agentFields } from "./agentForm.ts";

const form = (values) => {
  const fd = new FormData();
  for (const [key, value] of Object.entries(values)) fd.append(key, value);
  return fd;
};

test("the Edit form's save: trimmed, blanks as null, switches as booleans, its Playbooks", () => {
  const sent = agentFields(
    form({
      icon: " 🔧 ",
      name: " Workshop ",
      description: "",
      systemPrompt: "Be brief.",
      suggestions: "one\n\n two \n",
      modelOverride: "",
      kind: "model",
      minRole: "3",
      allowWrites: "on",
      playbooksMode: "chosen",
      playbookNames: "Bench-Note, voice\nvoice",
      playbookAlways: "voice",
    }),
  );
  assert.deepEqual(
    [sent.icon, sent.name, sent.description, sent.suggestions, sent.modelOverride, sent.kind, sent.minRole, sent.allowWrites, sent.enabled, sent.checkWork],
    ["🔧", "Workshop", null, ["one", "two"], null, "model", 3, true, false, false],
  );
  assert.deepEqual(sent.playbooks, { names: ["bench-note", "voice"], always: ["voice"] });
});

test("all published with none always is no choice; the New form sends no Playbooks at all", () => {
  assert.equal(agentFields(form({ playbooksMode: "all", playbookNames: "x", playbookAlways: "" })).playbooks, null);
  assert.equal("playbooks" in agentFields(form({ name: "A" })), false);
  assert.equal(agentFields(form({})).kind, "persona");
});
