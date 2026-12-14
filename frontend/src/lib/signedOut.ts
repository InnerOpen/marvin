// Whether a failed "who am I" read means signed out. Only an answer about the session does: an API that is down or
// erroring is not the visitor's sign-in, and sending them to /login would hide the outage.

export function isSignedOut(error: unknown): boolean {
  const e = error as { statusCode?: unknown; status?: unknown } | null;
  const status = e?.statusCode ?? e?.status;
  return status === 401 || status === 403;
}
