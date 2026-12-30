/** The person field's choices: the workspace's members, and the person already chosen even when they are no longer one. */

export interface PersonOption {
  id: string;
  name: string;
}

export interface Choice {
  value: string;
  label: string;
}

/** The same user id however it was written (capitals, with or without hyphens). */
export function sameId(a: string | null | undefined, b: string | null | undefined): boolean {
  const fold = (id: string | null | undefined) => (id ?? "").toLowerCase().replace(/-/g, "");
  return fold(a) !== "" && fold(a) === fold(b);
}

/** The members as choices, and which value is selected. A person already in the entry who is not in the list (they left the workspace, or the list
 *  could not be read) is kept as a choice of their own, so opening and saving the entry does not wipe them. */
export function choices(people: PersonOption[], current: string | null | undefined): { options: Choice[]; selected: string } {
  const options = people.map((person) => ({ value: person.id, label: person.name }));
  const have = options.find((option) => sameId(option.value, current));
  if (have) return { options, selected: have.value };
  const kept = typeof current === "string" ? current.trim() : "";
  if (kept === "") return { options, selected: "" };
  return { options: [...options, { value: kept, label: "A former member" }], selected: kept };
}
