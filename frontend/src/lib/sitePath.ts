// The one check for "is this a path on this site", for every place that follows or renders a link it was handed (the login
// `return`, the entry editor's Back, a wizard's way back, an empty step's link). Pure, so `npm test` covers it (sitePath.test.mjs).

// Browsers treat `\` as `/`, and the URL parser silently drops tab, CR and LF, so `/<TAB>/evil` is `//evil`: no control
// characters (C0, DEL, C1) and no backslash anywhere.
// biome-ignore lint/suspicious/noControlCharactersInRegex: matching control characters is the point
const UNSAFE = /[\\\u0000-\u001f\u007f-\u009f]/;

/** True for a path on this site: one leading `/`, then not another `/` (`//host`) and nothing the browser would read as one. */
export function isSitePath(value: unknown): value is string {
  if (typeof value !== "string" || !value.startsWith("/") || value.startsWith("//") || UNSAFE.test(value)) return false;
  try {
    return new URL(value, "http://site.invalid").origin === "http://site.invalid";
  } catch {
    return false;
  }
}
