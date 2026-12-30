/** The text list field's items: what adding or removing one does. */

export interface Limits {
  /** The most items; null for no limit. */
  max: number | null;
  /** Refuse an item that is already there (capitals do not make it different). */
  unique: boolean;
}

export interface Added {
  items: string[];
  /** Why the item was not added, when it was not; the list is then as it was. */
  problem: string | null;
}

/** The list with `typed` added: one line, trimmed. An empty one is ignored, a repeat or one past the limit is refused with the reason. */
export function addItem(items: string[], typed: string, limits: Limits): Added {
  const item = typed.replace(/\s+/g, " ").trim();
  if (item === "") return { items, problem: null };
  if (limits.unique && items.some((existing) => existing.toLowerCase() === item.toLowerCase())) return { items, problem: `"${item}" is already in the list` };
  if (limits.max !== null && items.length >= limits.max) return { items, problem: `At most ${limits.max} item${limits.max === 1 ? "" : "s"}` };
  return { items: [...items, item], problem: null };
}

/** The list without the item at `index` (an index outside it changes nothing). */
export function removeItem(items: string[], index: number): string[] {
  return index >= 0 && index < items.length ? items.filter((_, i) => i !== index) : items;
}
