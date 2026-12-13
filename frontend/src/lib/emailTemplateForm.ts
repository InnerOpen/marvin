/** The body of an email template as the editor holds it: Markdown in the standard layout, or custom HTML. */

export type BodyMode = "markdown" | "html";

/** What a stored template (as the API answers it) puts in the two boxes, and which one is in use. */
export function bodyFields(template: Record<string, any>): { mode: BodyMode; markdown: string; html: string } {
  return {
    mode: template.customHtml ? "html" : "markdown",
    markdown: template.bodyMarkdown || "",
    html: template.customHtml || "",
  };
}

/**
 * The body keys a save sends. Custom HTML overrides the Markdown body, so saving Markdown clears the HTML; saving
 * HTML leaves the Markdown stored.
 */
export function bodyPayload(mode: BodyMode, markdown: string, html: string): { body_markdown?: string | null; custom_html: string | null } {
  return mode === "html" ? { custom_html: html || null } : { body_markdown: markdown || null, custom_html: null };
}
