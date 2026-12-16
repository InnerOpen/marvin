// What a progress poller says when it cannot do its job. A poll that fails (an expired session, the backend down) or that runs out of
// time must not leave the last line ("starting…") standing as if all were well. Pure: the pollers (timelineRunControls.ts,
// wizardPage/watch.ts) show the words.

/** Consecutive failed polls before the person is told (one blip is retried quietly; a streak is not). */
export const POLL_FAILURES_BEFORE_NOTE = 3;

/** The note for a poller whose last `consecutive` polls all failed, or null while that is still within what a blip can explain. */
export function unreachableNote(consecutive: number): string | null {
  return consecutive >= POLL_FAILURES_BEFORE_NOTE ? "Can't reach the server to check on this, so this may be out of date. Still trying." : null;
}

/** The note for a poller that has stopped asking because its time ran out; `minutes` is how long it watched. */
export function stoppedWatchingNote(minutes: number): string {
  return `Stopped checking after ${minutes} minutes. Reload the page to see where this stands.`;
}
