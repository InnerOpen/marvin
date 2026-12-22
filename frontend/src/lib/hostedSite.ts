/**
 * The sign-in pages Marvin hosts for a workspace's visitors (/site/{slug}/...): the parts that need no server or browser. A visitor's session
 * lives in its own HttpOnly cookie, one per site, kept apart from a Marvin login; the person's token never reaches the page's script.
 * No imports: node's test runner loads this file as it is.
 */

/** A workspace slug as it may appear in an address and a cookie name: letters, digits, dash and underscore. */
export function isHostedSlug(value: unknown): value is string {
  return typeof value === "string" && /^[A-Za-z0-9][A-Za-z0-9_-]{0,100}$/.test(value);
}

/** The cookie holding a visitor's session on one site. */
export function hostedCookieName(slug: string): string {
  return `marvin_site_${slug}`;
}

/** A page of the hosted sign-in for `slug` ("sign-in", "account", ...). */
export function hostedPath(slug: string, page = "sign-in"): string {
  return `/site/${encodeURIComponent(slug)}/${page}`;
}

/** Seconds until `iso` (the session's end), at least 1 and at most 30 days: how long its cookie lives. */
export function secondsUntil(iso: string | null | undefined, now: number = Date.now()): number {
  const end = iso ? Date.parse(iso) : Number.NaN;
  const seconds = Number.isFinite(end) ? Math.floor((end - now) / 1000) : 0;
  return Math.min(Math.max(seconds, 1), 60 * 60 * 24 * 30);
}

/** What to tell a visitor whose sign-in the API refused. */
export function signInProblem(status: number, retryAfter: string | null): string {
  if (status === 429) {
    const minutes = Math.max(1, Math.ceil(Number(retryAfter || 60) / 60));
    return `Too many attempts. Try again in ${minutes} minute${minutes === 1 ? "" : "s"}.`;
  }
  if (status === 401) return "That email and password don't match.";
  if (status === 404) return "Sign-in is not available here.";
  return "Something went wrong. Please try again.";
}

/** The API's own reason (`detail`, when it is plain text: a password too short, a link that is no longer good), else `fallback`. */
export function reasonFrom(body: unknown, fallback: string): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  return typeof detail === "string" && detail.trim() ? detail : fallback;
}

/** What a site's own pages send the visitor here with: where to come back to (`redirect`) and the site's own `state`. Only the shape is
 * checked here; the API says whether the address is the site's own, and nothing is ever sent anywhere it did not approve. */
export function readHandoff(params: URLSearchParams): { redirect: string; state: string | null } | null {
  const redirect = params.get("redirect")?.trim() ?? "";
  if (!redirect || redirect.length > 1000) return null;
  const state = params.get("state");
  return { redirect, state: state && state.length <= 500 ? state : null };
}
