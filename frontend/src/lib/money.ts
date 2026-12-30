// The currencies a `money` field can name, from the same table the server checks a value against (currencyData.json, made by
// scripts/generate_currency_data.py). The pure helpers are in moneyFormat.ts.
import data from "./currencyData.json";
import { currencyCode, symbolBefore, type Currency } from "./moneyFormat";

export { currencyCode, currencyLabel, moneyPlaceholder, moneyStep, DEFAULT_CURRENCY, type Currency } from "./moneyFormat";

export const CURRENCIES = (data as unknown as { currencies: Currency[] }).currencies;
const BY_CODE = new Map(CURRENCIES.map((currency) => [currency.code, currency]));

/** The table's entry for a field's currency, or undefined for a code it does not hold. */
export function currencyOf(value: unknown): Currency | undefined {
  return BY_CODE.get(currencyCode(value));
}

/** How many decimals the box takes: the currency's own, and 2 for a code this table does not know. */
export function moneyDigits(value: unknown): number {
  return currencyOf(value)?.digits ?? 2;
}

/** The symbol to draw before the box for a field's currency, or "" when it has none worth drawing. */
export function shownSymbol(value: unknown): string {
  return symbolBefore(currencyOf(value));
}
