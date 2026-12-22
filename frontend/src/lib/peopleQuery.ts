/**
 * The People list's search, order and status filter: the `q`, `sort` and `status` address parameters the page reads and hands to
 * the people endpoint (which takes the same words). Anything else in the address falls back to the default, so a stale link still loads.
 * No imports: node's test runner loads this file as it is.
 */

export const PEOPLE_SORTS = {
  newest: "Newest first",
  oldest: "Oldest first",
  name: "Name A–Z",
  signin: "Last signed in",
} as const;
export type PeopleSort = keyof typeof PEOPLE_SORTS;
export const DEFAULT_PEOPLE_SORT: PeopleSort = "newest";

export const PEOPLE_STATUSES = {
  active: "Active",
  disabled: "Disabled",
  locked: "Locked now",
  never: "Never signed in",
} as const;
export type PeopleStatus = keyof typeof PEOPLE_STATUSES;

export function readPeopleSort(value: string | null | undefined): PeopleSort {
  return value && Object.hasOwn(PEOPLE_SORTS, value) ? (value as PeopleSort) : DEFAULT_PEOPLE_SORT;
}

export function readPeopleStatus(value: string | null | undefined): PeopleStatus | "" {
  return value && Object.hasOwn(PEOPLE_STATUSES, value) ? (value as PeopleStatus) : "";
}

export interface PeopleQuery {
  q: string;
  sort: PeopleSort;
  status: PeopleStatus | "";
  limit: number;
  offset: number;
}

/** The endpoint's query string: only what is set, so the default list is the bare address. */
export function peopleQueryString({ q, sort, status, limit, offset }: PeopleQuery): string {
  const p = new URLSearchParams();
  if (q.trim()) p.set("q", q.trim());
  if (sort !== DEFAULT_PEOPLE_SORT) p.set("sort", sort);
  if (status) p.set("status", status);
  p.set("limit", String(limit));
  if (offset > 0) p.set("offset", String(offset));
  return `?${p}`;
}
