// The entry editor's "Add collection / asset / resource" pickers (pages/workspace/entries/[id].astro). Whether an item is attached is its
// own fact (`data-added`), apart from whether the search shows it: with one flag for both, a search could offer an attached item again.

export function pickerShows(text: string | null | undefined, query: string, isAdded: boolean): boolean {
  return !isAdded && (text ?? "").toLowerCase().includes(query.trim().toLowerCase());
}
