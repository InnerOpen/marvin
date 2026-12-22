/**
 * Marvin's own server calling the API for the sign-in pages it hosts (/site/{slug}/...): the same routes a site's server uses, on the
 * hosted prefix, which asks for no API client. The visitor's address goes along (see clientIpHeaders) so the API counts wrong passwords
 * per visitor and one visitor's typos cannot lock a whole site. The session token stays in an HttpOnly cookie, per site.
 */

import type { AstroCookies } from "astro";
import { getCookieSecure, getServerApiBaseUrl } from "@/lib/api/config";
import { hostedCookieName, secondsUntil } from "@/lib/hostedSite";
import { clientIpHeaders, type SignInContext } from "@/lib/signIn";

export type HostedContext = SignInContext;

export interface HostedMe {
  kind: "account" | "user";
  email: string;
  fullName: string | null;
  role: string | null;
  expiresAt: string;
}

const TIMEOUT_MS = 10_000;

/** One call to the hosted routes. The path starts with `/` (`/me`, `/sign-in`); a session is sent as the API expects it. */
export function hostedCall(
  context: HostedContext,
  slug: string,
  method: string,
  path: string,
  options: { json?: unknown; session?: string | null } = {},
): Promise<Response> {
  const headers: Record<string, string> = { ...clientIpHeaders(context) };
  if (options.json !== undefined) headers["Content-Type"] = "application/json";
  if (options.session) headers["X-App-Session"] = options.session;
  return fetch(`${getServerApiBaseUrl()}/api/app-users-hosted/${encodeURIComponent(slug)}${path}`, {
    method,
    headers,
    body: options.json !== undefined ? JSON.stringify(options.json) : undefined,
    signal: AbortSignal.timeout(TIMEOUT_MS),
  });
}

export function readSession(cookies: AstroCookies, slug: string): string | null {
  return cookies.get(hostedCookieName(slug))?.value || null;
}

/** Keep a visitor's session for as long as the API says it lasts. The cookie is only ever sent back to this site's own pages. */
export function storeSession(context: HostedContext, slug: string, token: string, expiresAt: string): void {
  context.cookies.set(hostedCookieName(slug), token, {
    path: `/site/${encodeURIComponent(slug)}`,
    httpOnly: true,
    secure: getCookieSecure(context.request),
    sameSite: "lax",
    maxAge: secondsUntil(expiresAt),
  });
}

export function dropSession(cookies: AstroCookies, slug: string): void {
  cookies.delete(hostedCookieName(slug), { path: `/site/${encodeURIComponent(slug)}` });
}

/** The site's name for its pages' heading, and its own address when it has given one, or null when there is no sign-in here (off, or no
 * such site: the API says the same for both). */
export async function siteInfo(
  context: HostedContext,
  slug: string,
): Promise<{ name: string; siteUrl: string | null } | null> {
  try {
    const response = await hostedCall(context, slug, "GET", "/about");
    return response.ok ? ((await response.json()) as { name: string; siteUrl: string | null }) : null;
  } catch (error) {
    console.error("[site sign-in] Could not reach the API:", error);
    return null;
  }
}

export async function siteName(context: HostedContext, slug: string): Promise<string | null> {
  return (await siteInfo(context, slug))?.name ?? null;
}

/** Where to send a signed-in visitor so the site's own server can take their sign-in over (the API approves the address and makes the
 * one-time code), or null: no approval (not the site's own address, or the site has none), so the visitor stays here. */
export async function handoffLocation(
  context: HostedContext,
  slug: string,
  session: string,
  want: { redirect: string; state: string | null },
): Promise<string | null> {
  try {
    const response = await hostedCall(context, slug, "POST", "/handoff", {
      session,
      json: { redirectUri: want.redirect, state: want.state },
    });
    return response.ok ? ((await response.json()) as { location: string }).location : null;
  } catch (error) {
    console.error("[site sign-in] Could not reach the API:", error);
    return null;
  }
}

/** Who is signed in on this site: the person, or null (no session, or one that has ended, which is then forgotten). */
export async function currentPerson(context: HostedContext, slug: string): Promise<HostedMe | null> {
  const session = readSession(context.cookies, slug);
  if (!session) return null;
  try {
    const response = await hostedCall(context, slug, "GET", "/me", { session });
    if (response.ok) return (await response.json()) as HostedMe;
    if (response.status === 401 || response.status === 404) dropSession(context.cookies, slug);
  } catch (error) {
    console.error("[site sign-in] Could not reach the API:", error);
  }
  return null;
}
