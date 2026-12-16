// A failed read must be loud. Best-effort panels may still fall back to "nothing here", but only quietly for the answers
// that really mean "not for you / not there" (403, 404, ...); anything else (a 500, a network error, a code bug inside the
// same try) is logged so it can be found. No imports: this runs in the browser, in Astro frontmatter and under `npm test`.

/** The HTTP status carried by an SDK or fetchApi error, if it has one. */
export function statusOf(e: unknown): number | null {
  const err = e as { statusCode?: unknown; status?: unknown } | null | undefined;
  const status = err?.statusCode ?? err?.status;
  return typeof status === "number" ? status : null;
}

/** Statuses that mean "not yours / not there" rather than "broken". */
export const EXPECTED_MISSES: readonly number[] = [403, 404];

/** Whether the error is one of the answers a best-effort read expects (by default a 403 or 404). */
export function isExpectedMiss(e: unknown, expected: readonly number[] = EXPECTED_MISSES): boolean {
  const status = statusOf(e);
  return status !== null && expected.includes(status);
}

/** Log a failure with what was being read. Always logs; use `logUnlessExpected` for an optional read. */
export function logFailure(what: string, e: unknown): void {
  console.error(`Could not ${what}:`, e);
}

/** Log a failure unless it is one of the expected "not yours / not there" answers. */
export function logUnlessExpected(what: string, e: unknown, expected: readonly number[] = EXPECTED_MISSES): void {
  if (!isExpectedMiss(e, expected)) logFailure(what, e);
}

/**
 * A `.catch` handler for a best-effort read: logs what failed (unless it is an expected 403/404) and gives the fallback, so a
 * failure leaves a trace but a missing optional piece does not take the page down.
 */
export function orFallback<T>(what: string, fallback: T, expected: readonly number[] = EXPECTED_MISSES): (e: unknown) => T {
  return (e) => {
    logUnlessExpected(what, e, expected);
    return fallback;
  };
}
