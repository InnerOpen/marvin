// Slugs from names, the one way. Accented letters keep their base letter ("Café" is "cafe", as the API's own
// slugs do), where a plain ASCII filter would drop them ("caf").

/** `text` with its accents taken off; everything else as it was. */
export const foldAccents = (text: string): string => text.normalize("NFKD").replace(/\p{M}/gu, "");

/** A URL slug from a name: lowercase words joined by dashes, punctuation dropped. */
export function slugify(name: string): string {
  return foldAccents(name)
    .toLowerCase()
    .trim()
    .replace(/[^\w\s-]/g, "")
    .replace(/[\s_-]+/g, "-")
    .replace(/^-+|-+$/g, "");
}
