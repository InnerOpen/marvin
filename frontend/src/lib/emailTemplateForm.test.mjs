// What the system email template editor reads and saves (emailTemplateForm.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { bodyFields, bodyPayload, bodyTabView, initialBodyMode } from "./emailTemplateForm.ts";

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

describe("initialBodyMode", () => {
  test("a template with custom HTML opens on the Custom HTML tab, whichever way the API spells the key", () => {
    assert.equal(initialBodyMode({ customHtml: "<p>x</p>", bodyMarkdown: null }), "html");
    assert.equal(initialBodyMode({ custom_html: "<p>x</p>", body_markdown: null }), "html");
  });

  test("a Markdown template, or one with only blank HTML, opens on the Markdown tab", () => {
    assert.equal(initialBodyMode({ bodyMarkdown: "# Hi", customHtml: null }), "markdown");
    assert.equal(initialBodyMode({ body_markdown: "# Hi", custom_html: "  \n" }), "markdown");
    assert.equal(initialBodyMode({}), "markdown");
  });
});

describe("bodyTabView", () => {
  test("shows the box that is saved: Custom HTML open means the Markdown box is hidden, and the reverse", () => {
    assert.deepEqual(bodyTabView("html"), { markdownDisplay: "none", htmlDisplay: "block" });
    assert.deepEqual(bodyTabView("markdown"), { markdownDisplay: "block", htmlDisplay: "none" });
  });
});
