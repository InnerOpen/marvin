// The sentence at the top of the dashboard: what needs the person, said once, from the same counts the lists below show.
const WORDS = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine"];

/** `approvals` are decisions only this person can make; `other` is everything else the dashboard flags. */
export function briefingHeadline(approvals: number, other: number): string {
  if (approvals === 1) return "One thing is waiting for you.";
  if (approvals > 1) return `${WORDS[approvals] ?? approvals} things are waiting for you.`;
  return other > 0 ? "Nothing needs a decision." : "Nothing is waiting for you.";
}
