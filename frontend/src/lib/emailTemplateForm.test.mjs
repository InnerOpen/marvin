// What the system email template editor reads and saves (emailTemplateForm.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { bodyFields, bodyPayload } from "./emailTemplateForm.ts";

describe("bodyFields", () => {
  test("reads the camelCase answer of the API, opening the box in use", () => {
    assert.deepEqual(bodyFields({ bodyMarkdown: "# Hi", customHtml: null }), { mode: "markdown", markdown: "# Hi", html: "" });
    assert.deepEqual(bodyFields({ bodyMarkdown: null, customHtml: "<p>x</p>" }), { mode: "html", markdown: "", html: "<p>x</p>" });
  });
});

describe("bodyPayload", () => {
  test("Markdown clears the custom HTML, which would otherwise still be sent out", () => {
    assert.deepEqual(bodyPayload("markdown", "# Hi", "<p>old</p>"), { body_markdown: "# Hi", custom_html: null });
  });

  test("custom HTML overrides the Markdown body, so that is left as it is", () => {
    assert.deepEqual(bodyPayload("html", "", "<p>x</p>"), { custom_html: "<p>x</p>" });
  });
});
