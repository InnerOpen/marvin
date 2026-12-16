// biome-ignore-all lint/suspicious/useIterableCallbackReturn: moved as written from the page's script, which Biome does not lint.
// A timeline's buttons that change things: run a workflow and follow it, and Keep / Redo on a card. Returns how to say something there.

import { fetchApi } from "./api/client";
import { getRunState, startRun } from "./api/workflowRuns";
import { stoppedWatchingNote, unreachableNote } from "./pollNotes";
import { wireLineDrags } from "./timelineDrag";
import { type JobRow, followed } from "./timelineRun";

export function mountRunControls(root: HTMLElement) {
  // A button that runs a workflow here (a render preview): start it, then follow that run (by the id starting it gave) past any approval
  // to the job it makes, until it is done or has failed.
  const runStatus = root.querySelector<HTMLElement>("[data-run-status]");
  const runText = runStatus?.querySelector<HTMLElement>("[data-run-text]");
  runStatus?.querySelector("[data-run-close]")?.addEventListener("click", () => (runStatus.hidden = true));
  const tell = (text: string) => {
    if (!runStatus || !runText) return;
    runStatus.hidden = false;
    runText.textContent = text;
  };
  wireLineDrags(root, JSON.parse(root.querySelector<HTMLScriptElement>("script[data-lines]")?.textContent || "{}"), tell);
  const POLL_MS = 4000;
  const GIVE_UP_MS = 30 * 60 * 1000;
  root.querySelectorAll<HTMLButtonElement>("[data-run]").forEach((button) =>
    button.addEventListener("click", async () => {
      const run = JSON.parse(button.dataset.run || "{}") as { workflow: string; inputs: Record<string, unknown> };
      const label = button.dataset.runLabel || "Run";
      const since = Date.now();
      const say = (text: string, link: { href: string; text: string } | null = null) => {
        if (!runStatus || !runText) return;
        runStatus.hidden = false;
        runText.replaceChildren(document.createTextNode(text));
        if (link) {
          const a = document.createElement("a");
          a.href = link.href;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          a.textContent = ` ${link.text} ↗`;
          runText.append(a);
        }
      };
      button.disabled = true;
      say(`${label}: starting…`);
      let runId: string | null;
      try {
        runId = await startRun(run.workflow, run.inputs);
      } catch (e) {
        say(`${label} could not start: ${e instanceof Error ? e.message : "the workflow did not run"}`);
        button.disabled = false;
        return;
      }
      if (!runId) say(`${label}: started. Look under Workers for how it goes.`);
      let finished = false;
      let failures = 0; // polls that failed in a row
      while (runId && Date.now() - since < GIVE_UP_MS) {
        await new Promise((r) => setTimeout(r, POLL_MS));
        let now: Awaited<ReturnType<typeof getRunState>>;
        try {
          now = await getRunState(runId);
          failures = 0;
        } catch (e) {
          // A failed poll is tried again, but a streak of them is said out loud rather than leaving the last line standing.
          console.error("Could not read the state of the run:", e);
          failures += 1;
          const note = unreachableNote(failures);
          if (note) say(`${label}: ${note}`);
          continue;
        }
        // Once the run is over, the job's own record has what the run's state leaves out: the video it made, or its log's last line.
        const over = now && (now.state === "done" || now.state === "failed") && now.job;
        let jobUnread = false;
        const job = over
          ? await fetchApi<JobRow>(`/api/platform/entries/${encodeURIComponent(now!.job!.entryId)}`).catch((e) => {
              console.error("Could not read the job record of the run:", e);
              jobUnread = true;
              return null;
            })
          : null;
        const state = followed(now, label, job, jobUnread);
        say(state.text, state.url ? { href: state.url, text: "Open the video" } : state.ask ? { href: "/automation/approvals", text: "Answer it" } : null);
        if (state.finished) {
          finished = true;
          break;
        }
      }
      if (runId && !finished) say(`${label}: ${stoppedWatchingNote(GIVE_UP_MS / 60000)}`);
      button.disabled = false;
    }),
  );

  // Keep / Redo on a card: write the view's keep or redo status into the entry's status field, then show it. The entry is read first and sent back
  // whole, because saving an entry replaces its fields.
  root.querySelectorAll<HTMLButtonElement>("[data-review]").forEach((button) =>
    button.addEventListener("click", async () => {
      const { id, field, value } = JSON.parse(button.dataset.review || "{}") as { id: string; field: string; value: string };
      const group = button.closest<HTMLElement>(".tl-review");
      const card = button.closest<HTMLElement>(".tl-item");
      group?.querySelectorAll("button").forEach((b) => ((b as HTMLButtonElement).disabled = true));
      try {
        const entry = await fetchApi<{ title: string; slug: string; dataJson?: Record<string, unknown> }>(`/api/platform/entries/${encodeURIComponent(id)}`);
        await fetchApi(`/api/platform/entries/${encodeURIComponent(id)}`, {
          method: "PATCH",
          body: JSON.stringify({ title: entry.title, slug: entry.slug, dataJson: { ...(entry.dataJson ?? {}), [field]: value } }),
        });
        const dot = card?.querySelector<HTMLElement>(".tl-dot");
        if (dot) {
          dot.dataset.status = value;
          dot.title = value;
        }
        group?.remove();
        if (runStatus && runText) {
          runStatus.hidden = false;
          runText.textContent = `${entry.title}: ${value}`;
        }
      } catch (e) {
        group?.querySelectorAll("button").forEach((b) => ((b as HTMLButtonElement).disabled = false));
        if (runStatus && runText) {
          runStatus.hidden = false;
          runText.textContent = `Could not save: ${e instanceof Error ? e.message : "the entry did not change"}`;
        }
      }
    }),
  );

  return tell;
}
