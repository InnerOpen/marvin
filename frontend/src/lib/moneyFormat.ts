// What a `money` field's box needs to know about one currency, apart from the table of currencies itself (money.ts holds that). A value is a
// plain number in the field's currency; `digits` is how many decimals that currency's smallest unit has (2 for the dollar, 0 for the yen).

export interface Currency {
  code: string;
  name: string;
  symbol: string;
  digits: number;
}

export const DEFAULT_CURRENCY = "USD";

/** The field's currency code, tidied: the API keeps what was saved ("eur"), and a field that names none is in dollars. */
export function currencyCode(value: unknown): string {
  const code = typeof value === "string" ? value.trim().toUpperCase() : "";
  return code || DEFAULT_CURRENCY;
}

/** The `step` of the number box: 1 for a currency with no decimals, 0.01 for two, 0.001 for three, so the browser refuses a finer amount itself. */
export function moneyStep(digits: number): string {
  return digits <= 0 ? "1" : `0.${"0".repeat(digits - 1)}1`;
}

/** What the empty box shows: 0, 0.00 or 0.000. */
export function moneyPlaceholder(digits: number): string {
  return digits <= 0 ? "0" : `0.${"0".repeat(digits)}`;
}

/** A symbol worth drawing before the box: the currency's own short one, not the code again (the code is always drawn after the box). */
export function symbolBefore(currency: Currency | undefined): string {
  return currency && currency.symbol !== currency.code ? currency.symbol : "";
}

/** The builder's list text: "USD — US Dollar". */
export function currencyLabel(currency: Currency): string {
  return `${currency.code} — ${currency.name}`;
}
