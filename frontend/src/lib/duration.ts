/** A length of time, as a person writes it and as it is saved: a number of seconds. */

const UNITS: Record<string, number> = {
  h: 3600, hr: 3600, hrs: 3600, hour: 3600, hours: 3600,
  m: 60, min: 60, mins: 60, minute: 60, minutes: 60,
  s: 1, sec: 1, secs: 1, second: 1, seconds: 1,
};

const PLAIN = /^\d+(\.\d+)?$/;
const CLOCK_PART = /^\d+$/;
const CLOCK_SECONDS = /^\d+(\.\d+)?$/;

/**
 * Seconds for what was typed, or null when it is not a length of time. Accepted: `90` or `90.5` (seconds), `1:30` (minutes and seconds),
 * `1:02:03` and `1:02:03.5` (hours, minutes, seconds), and units: `90s`, `2m`, `1h 5m 3s`, `1.5 hours`, `2 min 30 sec`.
 * Minutes and seconds after the first part must be under 60 (`1:75` is not a time); the first part may be any size (`90:00` is 90 minutes).
 */
export function parseDuration(text: string | null | undefined): number | null {
  const t = (text ?? "").trim().toLowerCase();
  if (t === "") return null;
  if (PLAIN.test(t)) return Number(t);
  if (t.includes(":")) {
    const parts = t.split(":");
    if (parts.length < 2 || parts.length > 3) return null;
    const last = parts[parts.length - 1];
    const head = parts.slice(0, -1);
    if (!head.every((p) => CLOCK_PART.test(p)) || !CLOCK_SECONDS.test(last)) return null;
    const numbers = [...head.map(Number), Number(last)];
    if (numbers.slice(1).some((n) => n >= 60)) return null;
    return numbers.reduce((total, n) => total * 60 + n, 0);
  }
  // Units: every number is followed by its unit, each unit appears once, in any order.
  const pieces = [...t.matchAll(/(\d+(?:\.\d+)?)\s*([a-z]+)/g)];
  if (pieces.length === 0 || pieces.map((m) => m[0]).join("").replace(/\s+/g, "") !== t.replace(/\s+/g, "").replace(/,/g, "")) return null;
  const seen = new Set<number>();
  let total = 0;
  for (const [, amount, unit] of pieces) {
    const size = UNITS[unit];
    if (!size || seen.has(size)) return null;
    seen.add(size);
    total += Number(amount) * size;
  }
  return total;
}

/** The text for a number of seconds: `m:ss` under an hour, `h:mm:ss` from an hour, with any fraction of a second kept (to the millisecond). */
export function formatDuration(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return "";
  const totalMs = Math.round(seconds * 1000);
  const whole = Math.floor(totalMs / 1000);
  const ms = totalMs - whole * 1000;
  const h = Math.floor(whole / 3600);
  const m = Math.floor((whole % 3600) / 60);
  const s = whole % 60;
  const fraction = ms === 0 ? "" : `.${String(ms).padStart(3, "0").replace(/0+$/, "")}`;
  const ss = String(s).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${ss}${fraction}` : `${m}:${ss}${fraction}`;
}

export const DURATION_HINT = "A length of time such as 1:30, 1:02:03 or 90s";
