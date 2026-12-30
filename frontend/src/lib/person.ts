/** The person field's typeahead: which members match what was typed, and who is already chosen (even when they are no longer a member). */

export interface PersonOption {
  id: string;
  name: string;
}

/** What the person field shows for the member who is chosen. */
export interface Chosen {
  id: string;
  name: string;
  /** True for someone who is not among the workspace's members now (they left, or the list could not be read). */
  former: boolean;
}

export const FORMER_MEMBER = "A former member";
export const MATCH_LIMIT = 8;

/** The same user id however it was written (capitals, with or without hyphens). */
export function sameId(a: string | null | undefined, b: string | null | undefined): boolean {
  const fold = (id: string | null | undefined) => (id ?? "").toLowerCase().replace(/-/g, "");
  return fold(a) !== "" && fold(a) === fold(b);
}

/** Letters without accents or capitals, so "jose" finds "José". */
function plain(text: string): string {
  return text.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase();
}

/** The members whose name fits what was typed, best first: a name that starts with it, then a word that does, then one that holds it. A leading
 *  "@" is the mention mark and is ignored, so "@" alone offers the first few members. At most `limit`; ties keep the list's own (A to Z) order. */
export function matchPeople(people: PersonOption[], typed: string, limit: number = MATCH_LIMIT): PersonOption[] {
  const query = plain(typed.replace(/^\s*@/, "").trim());
  const ranked: Array<{ person: PersonOption; rank: number; order: number }> = [];
  people.forEach((person, order) => {
    const name = plain(person.name);
    let rank = -1;
    if (query === "" || name.startsWith(query)) rank = 0;
    else if (name.split(/[\s\-.']+/).some((word) => word.startsWith(query))) rank = 1;
    else if (name.includes(query)) rank = 2;
    if (rank >= 0) ranked.push({ person, rank, order });
  });
  ranked.sort((a, b) => a.rank - b.rank || a.order - b.order);
  return ranked.slice(0, limit).map((entry) => entry.person);
}

/** Who the entry holds: the member of that id, "A former member" for an id that is not in the list, null for nobody. */
export function findPerson(people: PersonOption[], current: string | null | undefined): Chosen | null {
  const have = people.find((person) => sameId(person.id, current));
  if (have) return { id: have.id, name: have.name, former: false };
  const kept = typeof current === "string" ? current.trim() : "";
  return kept === "" ? null : { id: kept, name: FORMER_MEMBER, former: true };
}
