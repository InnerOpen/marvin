// How a metric's number reads next to its unit (the same rules as services/metrics.amount_text on the server; the test
// uses the same examples). Units Marvin knows are shown formatted; any other unit text simply follows the number.

export const METRIC_UNITS = ["cents", "dollars", "percent", "ratio", "seconds", "minutes", "hours", "bytes", "count"] as const;

const DURATION_SECONDS: Record<string, number> = { seconds: 1, minutes: 60, hours: 3600 };
const SIZE_STEPS = ["B", "KB", "MB", "GB", "TB", "PB"];

export function numberText(value: number): string {
  return String(Number(value.toPrecision(10)));
}

const grouped = (n: number, decimals?: number): string =>
  n.toLocaleString("en-US", decimals === undefined ? {} : { minimumFractionDigits: decimals, maximumFractionDigits: decimals });

/** 3725 → "1h 2m": the two largest parts that are not zero; under a second, the plain number of seconds. */
export function durationText(seconds: number): string {
  const sign = seconds < 0 ? "-" : "";
  const size = Math.abs(seconds);
  if (size < 1) return `${sign}${numberText(size)}s`;
  const total = Math.round(size);
  const parts: [number, string][] = [
    [Math.floor(total / 86400), "d"],
    [Math.floor((total % 86400) / 3600), "h"],
    [Math.floor((total % 3600) / 60), "m"],
    [total % 60, "s"],
  ];
  return (
    sign +
    parts
      .filter(([n]) => n)
      .slice(0, 2)
      .map(([n, u]) => `${n}${u}`)
      .join(" ")
  );
}

/** 1536000 → "1.5 MB" (1024 steps); under 1 KB, whole bytes. */
export function sizeText(value: number): string {
  const sign = value < 0 ? "-" : "";
  let size = Math.abs(value);
  let step = 0;
  while (size >= 1024 && step < SIZE_STEPS.length - 1) {
    size /= 1024;
    step += 1;
  }
  const shown = step === 0 ? numberText(size) : numberText(Math.floor(size * 10 + 0.5) / 10);
  return `${sign}${shown} ${SIZE_STEPS[step]}`;
}

export function amountText(value: number, unit: string | null | undefined = ""): string {
  const u = unit ?? "";
  if (u === "cents") return `$${grouped(value / 100, 2)}`;
  if (u === "dollars") return `$${grouped(value, 2)}`;
  if (u === "percent") return `${numberText(value)}%`;
  if (u === "ratio") return `${numberText(value * 100)}%`;
  if (u in DURATION_SECONDS) return durationText(value * DURATION_SECONDS[u]);
  if (u === "bytes") return sizeText(value);
  if (u === "count") return Number.isInteger(value) ? grouped(value) : numberText(value);
  return `${numberText(value)} ${u}`.trim();
}
