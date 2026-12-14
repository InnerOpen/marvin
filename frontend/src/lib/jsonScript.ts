/**
 * JSON for a `<script type="application/json">` block filled with `set:html`.
 *
 * `set:html` writes the text as it is, so a `</script>` inside a value would end the block and what follows would be
 * read as page markup. Every `<` is written as its unicode escape, which `JSON.parse` turns back.
 */
export function jsonScript(value: unknown): string {
  return JSON.stringify(value).replace(/</g, "\\u003c");
}
