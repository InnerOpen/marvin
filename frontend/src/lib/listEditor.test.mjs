// What the entry type's two list editors share (lib/listEditor.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { keepOption, saveList, showMessage } from "./listEditor.ts";

const answer = async (response, run) => {
  const real = globalThis.fetch;
  const sent = [];
  globalThis.fetch = async (url, init) => {
    sent.push({ url, ...init });
    if (response instanceof Error) throw response;
    return response;
  };
  try {
    return { result: await run(), sent };
  } finally {
    globalThis.fetch = real;
  }
};

test("the whole list is sent under its name, and the stored list comes back", async () => {
  const { result, sent } = await answer(Response.json({ presets: [{ slug: "a" }] }), () => saveList("/u", "presets", [{ slug: "A" }], "picture presets"));
  assert.deepEqual(result, { items: [{ slug: "a" }] });
  assert.equal(sent[0].method, "PUT");
  assert.equal(sent[0].body, '{"presets":[{"slug":"A"}]}');
});

test("a refusal shows the server's words, else names the list and the status", async () => {
  const save = () => saveList("/u", "templates", [], "templates");
  assert.deepEqual((await answer(Response.json({ error: "Invalid templates: x" }, { status: 400 }), save)).result, { error: "Invalid templates: x" });
  assert.deepEqual((await answer(new Response("nope", { status: 502 }), save)).result, { error: "The templates could not be saved (502)." });
  assert.deepEqual((await answer(new Error("offline"), save)).result, { error: "The templates could not be saved: no answer from the server." });
});

test("a message shows with its tone and hides when empty", () => {
  const toggled = [];
  const target = { hidden: true, textContent: "", classList: { toggle: (name, on) => toggled.push([name, on]) } };
  showMessage(target, "Saved.", true);
  assert.deepEqual([target.textContent, target.hidden, toggled.at(-1)], ["Saved.", false, ["is-ok", true]]);
  showMessage(target, "");
  assert.equal(target.hidden, true);
});

test("a stored value the select lacks is added once", () => {
  globalThis.Option = class {
    constructor(label, value) {
      this.label = label;
      this.value = value;
    }
  };
  const options = [{ value: "a" }];
  const select = { options, add: (o) => options.push(o) };
  for (const value of ["b", "b", "a", ""]) keepOption(select, value);
  assert.deepEqual(options.map((o) => o.value), ["a", "b"]);
});
