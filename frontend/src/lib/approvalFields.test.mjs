// What an approval card sends for its boxes (workflowApprovals.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { boxRows, changedBoxes, choiceLabel, fieldsFromForm } from "./workflowApprovals.ts";

describe("changedBoxes", () => {
  const box = (name, value, defaultValue) => ({ dataset: { approvalField: name }, value, defaultValue });
  test("sends only the boxes changed", () => {
    const card = { querySelectorAll: () => [box("prompt", "A cleaver.", "A knife."), box("tone", "dry", "dry")] };
    assert.deepEqual(changedBoxes(card), { prompt: "A cleaver." });
  });
  test("no card sends none", () => {
    assert.deepEqual(changedBoxes(null), {});
  });
});

describe("fieldsFromForm", () => {
  test("reads each box from its field.<name> input, line ends as \\n, and nothing else", () => {
    const form = new Map([
      ["field.prompt", "A cleaver.\r\nSlow."],
      ["note", "ok"],
      ["field.", "x"],
    ]);
    assert.deepEqual(fieldsFromForm(form), { prompt: "A cleaver.\nSlow." });
  });
});

describe("choiceLabel", () => {
  test("the redo choice says it carries the change, only once a box is changed", () => {
    assert.equal(choiceLabel("Redo", "Redo", true), "Redo with changes");
    assert.equal(choiceLabel("Redo", "Redo", false), "Redo");
    assert.equal(choiceLabel("Keep", "Redo", true), "Keep");
    assert.equal(choiceLabel("Redo", null, true), "Redo");
  });
});

describe("boxRows", () => {
  test("between 3 and 14 lines, long lines counted as they wrap", () => {
    assert.equal(boxRows("short"), 3);
    assert.equal(boxRows("x".repeat(900)), 10);
    assert.equal(boxRows("line\n".repeat(40)), 14);
  });
});
