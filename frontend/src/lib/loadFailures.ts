// A read that fails must not render as an empty list, a zero or an "all clear". A page that loads several optional
// things at once keeps working when one fails: `attempt` logs the failure, returns the fallback and remembers the label,
// so the page can say which parts could not be read instead of showing the fallback as if it were the answer.

import { isForbidden } from "./workspaceRole.ts";

export interface LoadTracker {
  /** The labels of the reads that failed, in the order they failed. */
  failed: string[];
  /**
   * Run `load`; on failure log it (`console.error` with the scope and label), record the label and return `fallback`.
   * `forbiddenOk`: a 403 means "this caller may not see it", a normal answer, so it returns the fallback without
   * logging or recording a failure.
   */
  attempt<T, F>(label: string, load: () => Promise<T>, fallback: F, options?: { forbiddenOk?: boolean }): Promise<T | F>;
}

export function loadTracker(scope: string, log: (...args: unknown[]) => void = console.error): LoadTracker {
  const failed: string[] = [];
  return {
    failed,
    async attempt(label, load, fallback, options) {
      try {
        return await load();
      } catch (e) {
        if (options?.forbiddenOk && isForbidden(e)) return fallback;
        log(`${scope} Failed to load ${label}:`, e);
        failed.push(label);
        return fallback;
      }
    },
  };
}

/** One line naming what could not be read, or null when everything loaded. */
export function loadFailureNote(failed: string[]): string | null {
  const names = [...new Set(failed)];
  return names.length ? `Could not load: ${names.join(", ")}.` : null;
}

/**
 * A tab or menu badge for a count: the count's text, or "?" when the read behind it failed, so a source that is down
 * does not read as "nothing needs a look". `what` says what the badge counts.
 */
export function badgeFor(text: string, readFailed: boolean, what: string): { text: string; title: string } {
  return readFailed ? { text: "?", title: `Could not read: ${what}` } : { text, title: what };
}
