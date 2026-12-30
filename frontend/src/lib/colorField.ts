/** The color field's text: a color is saved as `#rrggbb` (six hex digits, lower case from the form). */

const SIX = /^#?([0-9a-f]{6})$/i;
const THREE = /^#?([0-9a-f])([0-9a-f])([0-9a-f])$/i;

/** What a person typed or pasted as `#rrggbb`: with or without the #, in either case, and the short `#abc` form widened (`#aabbcc`). Null when it is not a color. */
export function colorOf(text: string | null | undefined): string | null {
  const t = (text ?? "").trim();
  const six = SIX.exec(t);
  if (six) return `#${six[1].toLowerCase()}`;
  const three = THREE.exec(t);
  if (three) return `#${three[1]}${three[1]}${three[2]}${three[2]}${three[3]}${three[3]}`.toLowerCase();
  return null;
}

/** Whether the box holds something the server accepts as it is: empty (not set) or exactly `#rrggbb`. */
export function isSavable(text: string): boolean {
  return text === "" || /^#[0-9a-fA-F]{6}$/.test(text);
}

/** The text the box shows after the person leaves it: a color is tidied to `#rrggbb`; empty stays empty; anything else is left for them to fix. */
export function tidied(text: string): string {
  const t = text.trim();
  return t === "" ? "" : (colorOf(t) ?? t);
}
