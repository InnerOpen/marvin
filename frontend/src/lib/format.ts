// How long ago, and how big: the one place each is worded. Pure, so it runs under `npm test`.

import { parseUtc } from "./localDatetime.ts";

type Instant = number | string | Date;

/** "5 min", "3 h", "2 d": a span of whole seconds in its largest whole unit. */
function span(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  return hours < 24 ? `${hours} h` : `${Math.floor(hours / 24)} d`;
}

/** Whole seconds from `iso` to `now` (negative: still ahead); null for no time. The API writes UTC without a zone. */
function secondsSince(iso: string | null | undefined, now: Instant): number | null {
  const at = parseUtc(iso);
  return at ? Math.floor((new Date(now).getTime() - at.getTime()) / 1000) : null;
}

/**
 * "just now", "5 min ago", "3 h ago", "2 d ago" for a time gone by (one in the future is clock skew: "just now").
 * Null for no time, and from `maxDays` on, for the caller to word.
 */
export function agoWithin(iso: string | null | undefined, now: Instant = Date.now(), maxDays = Number.POSITIVE_INFINITY): string | null {
  const seconds = secondsSince(iso, now);
  if (seconds === null || seconds >= maxDays * 86_400) return null;
  return seconds < 60 ? "just now" : `${span(seconds)} ago`;
}

/** As {@link agoWithin}, with the date from a month on. "" for no time. */
export function timeAgo(iso: string | null | undefined, now: Instant = Date.now()): string {
  return agoWithin(iso, now, 31) ?? parseUtc(iso)?.toISOString().slice(0, 10) ?? "";
}

/** For a time that may be ahead as well: "in 12 min", "3 h ago", "just now". Null for no time. */
export function timeFromNow(iso: string | null | undefined, now: Instant = Date.now()): string | null {
  const seconds = secondsSince(iso, now);
  if (seconds === null) return null;
  if (Math.abs(seconds) < 60) return "just now";
  return seconds < 0 ? `in ${span(-seconds)}` : `${span(seconds)} ago`;
}

/** By the day: "Today", "Yesterday", "3 days ago", "1 week ago", "2 months ago". Null for no time, and from `maxDays` on. */
export function daysAgo(iso: string | null | undefined, now: Instant = Date.now(), maxDays = Number.POSITIVE_INFINITY): string | null {
  const seconds = secondsSince(iso, now);
  if (seconds === null) return null;
  const days = Math.max(0, Math.floor(seconds / 86_400));
  if (days >= maxDays) return null;
  if (days === 0) return "Today";
  if (days === 1) return "Yesterday";
  const [count, unit] = days < 7 ? [days, "day"] : days < 30 ? [days / 7, "week"] : days < 365 ? [days / 30, "month"] : [days / 365, "year"];
  const whole = Math.floor(count);
  return `${whole} ${unit}${whole === 1 ? "" : "s"} ago`;
}

const SIZE_UNITS = ["KB", "MB", "GB", "TB"];

/** A size in 1024 steps: "812 B", "1.5 KB", "3.2 MB", "1.25 GB"; "—" when it isn't known. */
export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined) return "—";
  if (bytes < 1024) return `${bytes} B`;
  let size = bytes / 1024;
  let step = 0;
  while (size >= 1024 && step < SIZE_UNITS.length - 1) {
    size /= 1024;
    step += 1;
  }
  return `${size.toFixed(step < 2 ? 1 : 2)} ${SIZE_UNITS[step]}`;
}
