/**
 * Whether the session cookie carries the `Secure` flag. Browsers only store `Secure` cookies over HTTPS, so a
 * plain-HTTP deploy (a homelab NodePort) must not set it or login never sticks; an HTTPS deploy must set it.
 *
 * The answer is how the BROWSER reached the frontend: the request's own scheme, or `X-Forwarded-Proto: https` from a
 * TLS-terminating proxy (server.mjs trusts the same header). The API URL says nothing about that: in the split chart
 * the internal one is always http://, and the public one may be empty. `MARVIN_COOKIE_SECURE` ("true"/"false"/"1"/"0")
 * is the explicit override.
 */
export function cookieSecure(request: Request, override?: string | null): boolean {
  const explicit = override?.trim();
  if (explicit) return /^(1|true|yes|on)$/i.test(explicit);
  // Only https is meaningful: a forwarded http never downgrades a request that arrived over https.
  const forwarded = request.headers.get("x-forwarded-proto")?.split(",")[0]?.trim().toLowerCase();
  return forwarded === "https" || new URL(request.url).protocol === "https:";
}
