/** The palette field's colors: what adding one does. (Removing one is textList's removeItem.) */
import { colorOf } from "./colorField.ts";

export { removeItem } from "./textList.ts";

export interface Limits {
  /** The most colors; null for no limit. */
  max: number | null;
  /** Refuse a color that is already there (capitals do not make it different). */
  unique: boolean;
}

export interface Added {
  items: string[];
  /** Why the color was not added, when it was not; the palette is then as it was. */
  problem: string | null;
}

/** The palette with `typed` added as `#rrggbb` (a pasted `1F6FEB` or `#abc` is tidied). An empty box is ignored; something that is not a color, a repeat
 *  or a color past the limit is refused with the reason. */
export function addColor(items: string[], typed: string, limits: Limits): Added {
  const text = typed.trim();
  if (text === "") return { items, problem: null };
  const color = colorOf(text);
  if (color === null) return { items, problem: `"${text.slice(0, 20)}" is not a color. Use #rrggbb, for example #1f6feb.` };
  if (limits.unique && items.some((existing) => existing.toLowerCase() === color)) return { items, problem: `${color} is already in the palette` };
  if (limits.max !== null && items.length >= limits.max) return { items, problem: `At most ${limits.max} color${limits.max === 1 ? "" : "s"}` };
  return { items: [...items, color], problem: null };
}
