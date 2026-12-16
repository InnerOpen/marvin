// Watching what a guided step started: redraw when its cards or its run move on, never from under an answer being typed.

import { fetchApi } from "../api/client";
import { listApprovals } from "../api/workflowApprovals";
import { getRunState } from "../api/workflowRuns";
import { stoppedWatchingNote, unreachableNote } from "../pollNotes";
import { runKey, runLine } from "../runState";
import { approvalsOf, RUN_PARAM, workingChanged } from "../wizard";

// A card being answered (a box changed, a note being typed) is never drawn away under the person: the page waits to redraw.
const editing = (): boolean => {
  if (document.querySelector("form.approval[data-changed]")) return true;
  const focused = document.activeElement;
  return !!focused?.closest("form.approval") && focused.matches("textarea, input:not([type=hidden])");
};

/** Show (or clear, with null) a short note inside `host` about the polling itself, so a poller that cannot work does not look idle. */
function pollNote(host: HTMLElement, text: string | null) {
  let note = host.querySelector<HTMLElement>("[data-poll-note]");
  if (!text) return note?.remove();
  if (!note) {
    note = document.createElement("span");
    note.dataset.pollNote = "";
    note.setAttribute("role", "status");
    note.className = "muted";
    host.append(note);
  }
  note.textContent = ` ${text}`;
}

export function mountStepWatch() {
  // A run step with something going on (just started, or a card waiting): reload when the set of cards for it changes, for ten minutes at most.
  const run = document.querySelector<HTMLElement>(".run[data-watch], .gallery[data-watch]");
  if (run) {
    const slugs = (run.dataset.workflow ?? "").split(",").filter(Boolean);
    const entries = (run.dataset.entries ?? "").split(",").filter(Boolean);
    const asked = (run.dataset.asked ?? "").split(",").filter(Boolean);
    const shown = Number(run.dataset.pending ?? "0");
    const working: Record<string, string> = JSON.parse(run.dataset.working || "{}");
    const started = Date.now();
    const WATCH_MS = 10 * 60 * 1000;
    let failures = 0; // polls that failed in a row
    const tick = async () => {
      if (Date.now() - started > WATCH_MS) return pollNote(run, stoppedWatchingNote(WATCH_MS / 60000));
      try {
        // Asked for one workflow at a time, so the server narrows the list before its cap: this step's cards are found however many
        // others wait. Counted by the rule the page drew them with, so the two can never disagree (and reload for ever).
        const lists = await Promise.all(slugs.map((slug) => listApprovals(undefined, "pending", { automation: slug })));
        const mine = slugs.flatMap((slug, i) => approvalsOf(lists[i], slug, entries, asked));
        if (mine.length !== shown && !editing()) return location.reload();
        // A gallery's cards being made: drawn again when one moves on (made, kept, put back to draft), so its sound shows without a refresh.
        const ids = Object.keys(working);
        if (ids.length) {
          const found = await fetchApi<{ entries?: { id: string; dataJson?: Record<string, unknown> | null }[] }>("/api/platform/entries/query", { method: "POST", body: JSON.stringify({ spec: { entries: ids }, limit: ids.length }) });
          if (workingChanged(working, found.entries ?? []) && !editing()) return location.reload();
        }
        failures = 0;
        pollNote(run, null);
      } catch (e) {
        // A failed poll is tried again, but a streak of them is said out loud.
        console.error("Could not check this step's cards:", e);
        failures += 1;
        pollNote(run, unreachableNote(failures));
      }
      window.setTimeout(tick, 5000);
    };
    window.setTimeout(tick, 5000);
  }
}

export function mountRunFollow() {
  // A run this step started: say where it stands as it goes, and draw the page again when what it shows would change (a question
  // to answer, the end). Stops when the run is over, or after half an hour.
  const live = document.querySelector<HTMLElement>(".run-state[data-run]:not([data-over])");
  if (live) {
    const RUN_POLL_MS = 4000;
    const RUN_WATCH_MS = 30 * 60 * 1000;
    const words = live.querySelector<HTMLElement>("[data-run-text]");
    const began = Date.now();
    let failures = 0; // polls that failed in a row
    const follow = async () => {
      if (Date.now() - began > RUN_WATCH_MS) return pollNote(live, stoppedWatchingNote(RUN_WATCH_MS / 60000));
      try {
        const now = await getRunState(live.dataset.run ?? "");
        if ((!now || runKey(now) !== live.dataset.key) && !editing()) {
          // Drawn again with the run in the address, so one found by its entry (a reload, another tab) still shows how it ended.
          const next = new URL(location.href);
          next.searchParams.set(RUN_PARAM, live.dataset.run ?? "");
          return location.replace(next);
        }
        if (words) words.textContent = runLine(now).text;
        failures = 0;
        pollNote(live, null);
      } catch (e) {
        // A failed poll is tried again, but a streak of them is said out loud.
        console.error("Could not read the state of the run:", e);
        failures += 1;
        pollNote(live, unreachableNote(failures));
      }
      window.setTimeout(follow, RUN_POLL_MS);
    };
    window.setTimeout(follow, RUN_POLL_MS);
  }
}
