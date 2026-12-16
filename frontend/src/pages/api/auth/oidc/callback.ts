/**
 * OIDC callback endpoint - the backend redirects here after the provider signs the person in, carrying a single-use code (never
 * the session token: URLs end up in history, proxy logs and Referer headers). Trade the code for the token server to server,
 * validate it, set the session cookie, and redirect to the app.
 */

import type { APIRoute } from "astro";
import { getCookieName, getCookieSecure, getServerApiBaseUrl } from "@/lib/api/config";
import { createSdkClient } from "@/lib/sdk";
import { cookieMaxAge } from "@/lib/session";

/** The session token the code stands for, or null when the backend refuses it (unknown, used already, or older than a minute). */
async function exchangeCode(code: string): Promise<string | null> {
  const response = await fetch(`${getServerApiBaseUrl()}/api/auth/oauth/exchange`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code }),
  });
  if (!response.ok) return null;
  const body = (await response.json()) as { access_token?: string };
  return body.access_token || null;
}

export const GET: APIRoute = async ({ request, url, cookies, redirect }) => {
  const code = url.searchParams.get("code");

  if (!code) {
    return redirect("/login?error=oidc", 303);
  }

  let token: string | null;
  try {
    token = await exchangeCode(code);
    if (!token) return redirect("/login?error=oidc", 303);
    const sdk = createSdkClient(token);
    await sdk.user.getProfile();
  } catch {
    return redirect("/login?error=oidc", 303);
  }

  cookies.set(getCookieName(), token, {
    path: "/",
    httpOnly: true,
    secure: getCookieSecure(request), // from how the browser reached us: HTTPS secure; HTTP (homelab NodePort) must not, or the cookie is dropped
    sameSite: "lax",
    maxAge: cookieMaxAge(token), // as long as the token itself (lib/session.ts)
  });

  return redirect("/", 303);
};
