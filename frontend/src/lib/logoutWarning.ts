// What logging out says about uploads still waiting for a connection. They live in a marvin-* cache that logout empties, so the person is
// asked first; when the queue itself cannot be read the answer is not "none", it is "unknown", and they are told so. Pure; pwaClient.ts asks.

/** The question to confirm before logging out, or null when nothing is waiting. `waiting` is the count, or null when the queue could not be read. */
export function logoutWarning(waiting: number | null): string | null {
  if (waiting === null) {
    return "Couldn't check whether any uploads are still waiting to be sent. If there are, logging out will discard them. Log out anyway?";
  }
  if (waiting === 0) return null;
  return `${waiting} upload${waiting === 1 ? " hasn't" : "s haven't"} been sent yet and will be discarded. Log out anyway?`;
}
