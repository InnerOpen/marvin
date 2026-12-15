// Small text shapes that more than one screen needs. Pure, so any module can import them under `npm test`.

import { parsedErrorBody } from "./api/errorBody.ts";

/** A slug or a select's value as a heading: "story-kit" reads "Story kit". */
export function sentenceWords(value: string): string {
  const words = value.replace(/[-_]+/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
/** Whether a string is an id rather than a slug or a name. */
export const isUuid = (value: string): boolean => UUID.test(value);

/** Rows grouped by category, keeping the order the API sends them (categories in display order). */
export function byCategory<T extends { category: string }>(rows: T[]): [string, T[]][] {
  const groups = new Map<string, T[]>();
  for (const row of rows) {
    const list = groups.get(row.category);
    if (list) list.push(row);
    else groups.set(row.category, [row]);
  }
  return [...groups];
}

/** A failed API call in words: the server's `detail` where the error carries it (fetchApi and SDK errors), else the message. */
export function apiErrorText(error: unknown): string {
  const detail = (parsedErrorBody(error) as { detail?: unknown } | null | undefined)?.detail;
  if (typeof detail === "string" && detail) return detail;
  const message = typeof error === "string" ? error : (error as { message?: unknown } | null)?.message;
  return typeof message === "string" && message.trim() ? message : "Something went wrong.";
}

/** One line of the text: whitespace collapsed, cut at a word with an ellipsis once past `max` characters. */
export function excerpt(text: string, max = 140): string {
  const flat = (text ?? "").replace(/\s+/g, " ").trim();
  if (flat.length <= max) return flat;
  const cut = flat.slice(0, max);
  const endsAtWord = /[\s,.;:!?-]/.test(flat[max] ?? " "); // the limit fell between words: keep every word before it
  const atWord = cut.lastIndexOf(" ");
  const kept = endsAtWord || atWord <= max * 0.6 ? cut : cut.slice(0, atWord);
  return `${kept.replace(/[\s,.;:!?-]+$/, "")}…`;
}
