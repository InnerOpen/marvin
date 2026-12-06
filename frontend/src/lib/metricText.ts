// How a metric's number reads next to its unit (the same rule as services/metrics.amount_text on the server).
// `cents` is money, shown as dollars and cents; any other unit follows the number; no unit is the bare number.

const MONEY_UNITS: Record<string, number> = { cents: 100 };

export function numberText(value: number): string {
  return String(Number(value.toPrecision(10)));
}

export function amountText(value: number, unit: string | null | undefined = ""): string {
  const divisor = MONEY_UNITS[unit ?? ""];
  if (divisor) {
    return (value / divisor).toLocaleString("en-US", { style: "currency", currency: "USD" });
  }
  return `${numberText(value)} ${unit ?? ""}`.trim();
}
