/** Password sign-in, server side: what POST /api/auth/login does, and what registering does for the new account. */

import type { AstroCookies } from "astro";
import { getCookieName, getCookieSecure, getServerApiBaseUrl } from "@/lib/api/config";
import { cookieMaxAge } from "@/lib/session";

export interface SignInContext {
  request: Request;
  cookies: AstroCookies;
  clientAddress: string;
}

/** Sign in against the backend and set the session cookie. Returns where to redirect: `returnPath` (already made safe)
 * on success, else the sign-in page with why. */
export async function signIn(
  context: SignInContext,
  username: string,
  password: string,
  returnPath: string,
): Promise<string> {
  const back = returnPath !== "/" ? `&return=${encodeURIComponent(returnPath)}` : "";
  try {
    // Call backend /api/auth/token endpoint
    const response = await fetch(`${getServerApiBaseUrl()}/api/auth/token`, {
      method: "POST",
      // Who is signing in, for the backend's per-IP throttling: Cloudflare's CF-Connecting-IP when the request came
      // through it (a caller can't set it), else the socket's address. Without these every sign-in would look like it
      // came from this server, and one IP's failures would throttle everyone.
      headers: {
        "Content-Type": "application/x-www-form-urlencoded",
        ...clientIpHeaders(context),
      },
      body: new URLSearchParams({ username, password }),
    });

    if (response.status === 429) {
      // Too many failures for this account or IP: say for how long (the backend's Retry-After, in seconds).
      const minutes = Math.max(1, Math.ceil(Number(response.headers.get("retry-after") || 60) / 60));
      return `/login?error=throttled&minutes=${minutes}${back}`;
    }

    if (!response.ok) {
      console.error("[auth/login] Backend auth failed:", response.status);
      return `/login?error=invalid${back}`;
    }

    const accessToken = (await response.json()).access_token;
    if (!accessToken) {
      console.error("[auth/login] No access token in response");
      return `/login?error=invalid${back}`;
    }

    // Set the access token cookie (matching backend format)
    context.cookies.set(getCookieName(), accessToken, {
      path: "/",
      httpOnly: true,
      secure: getCookieSecure(context.request), // from how the browser reached us: HTTPS secure; HTTP (homelab NodePort) must not, or the cookie is dropped
      sameSite: "lax",
      maxAge: cookieMaxAge(accessToken), // as long as the token itself: a dead token in a live cookie fails every page
    });
    return returnPath;
  } catch (error) {
    console.error("[auth/login] Error:", error);
    return `/login?error=server${back}`;
  }
}

/** The signing-in client's address for the backend: Cloudflare's header passed on as is, and X-Forwarded-For. */
export function clientIpHeaders(context: SignInContext): Record<string, string> {
  const headers: Record<string, string> = {};
  const cf = context.request.headers.get("cf-connecting-ip");
  if (cf) headers["CF-Connecting-IP"] = cf;
  let socket: string | undefined;
  try {
    socket = context.clientAddress;
  } catch {
    // Astro throws when the adapter can't tell the address: then only Cloudflare's header (if any) goes.
  }
  const forwarded = cf || socket;
  if (forwarded) headers["X-Forwarded-For"] = forwarded;
  return headers;
}
