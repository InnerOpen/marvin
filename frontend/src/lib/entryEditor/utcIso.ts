import { parseUtc } from "../localDatetime";

// API timestamps as UTC ISO ("…Z") for the date fields; the page script shows them in the
// viewer's zone. Empty when unset or unparseable.
export function toUtcIso(value: string | Date | null | undefined): string {
  return parseUtc(value ? String(value) : null)?.toISOString() ?? "";
}
