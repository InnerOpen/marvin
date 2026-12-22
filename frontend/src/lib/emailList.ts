/**
 * The addresses in a pasted list (the invite several box): split on new lines, commas, semicolons and spaces, trimmed and lower-cased,
 * repeats dropped, in the order given. Whether each is a real address is for the server to say, one answer each.
 * No imports: node's test runner loads this file as it is.
 */
export function parseEmails(text: string): string[] {
  const seen = new Set<string>();
  for (const part of text.split(/[\s,;]+/)) {
    const email = part.trim().toLowerCase();
    if (email) seen.add(email);
  }
  return [...seen];
}
