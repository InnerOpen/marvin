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

/** An environment variable's or secret's slug from its name: "Site URL" is "SITE_URL". */
export const envSlug = (name: string): string => foldAccents(name).toUpperCase().replace(/[^A-Z0-9]+/g, "_").replace(/^_|_$/g, "");

type Field = Pick<HTMLInputElement, "value" | "addEventListener">;

/** The slug box follows the name box until something is typed in the slug itself. */
export function followName(name: Field | null, slug: Field | null, toSlug: (name: string) => string = slugify): void {
  if (!name || !slug) return;
  let typed = false;
  slug.addEventListener("input", () => {
    typed = true;
  });
  name.addEventListener("input", () => {
    if (!typed) slug.value = toSlug(name.value);
  });
}
