// biome-ignore-all lint/suspicious/useIterableCallbackReturn: moved as written from the page's script, which Biome does not lint.
// Picking several items on a timeline, to draft them together or put them in a band.

import type { RefOption } from "./refFields";
import { type Written, assignWords, bandChoices } from "./timelineBands";
import { reloadInPlace, saveField } from "./timelineDrag";

export function mountTimelinePicking(root: HTMLElement, tell: (text: string) => void) {
  // Pick items to draft together, in any order: the checkbox on a card, ctrl or cmd-click on it, shift-click for the run between. The bar's run button
  // is the same one a single card has, sent the picked keys (in timeline order) as a comma list.
  const pickBar = root.querySelector<HTMLElement>("[data-pickbar]");
  if (pickBar) {
    const pickText = pickBar.querySelector<HTMLElement>("[data-pick-text]")!;
    const pickRun = pickBar.querySelector<HTMLButtonElement>("[data-pick-run]"); // none when only a band's `assign` brought the bar
    const base = JSON.parse(pickRun?.dataset.run || "{}") as { workflow: string; inputs: Record<string, unknown> };
    const itemInput = pickBar.dataset.itemInput ?? "";
    const noun = pickBar.dataset.noun ?? "item";
    const cards = () => Array.from(root.querySelectorAll<HTMLElement>(".tl-item[data-key]"));
    let anchor: HTMLElement | null = null;
    const pickedCards = () => cards().filter((c) => c.classList.contains("picked"));
    const assigners = Array.from(pickBar.querySelectorAll<HTMLElement>("[data-assign]")).map((box) => wireAssign(box));
    const refresh = () => {
      const picked = pickedCards();
      picked.length ? root.classList.add("has-picks") : root.classList.remove("has-picks");
      cards().forEach((c) => c.querySelector(".tl-pick")?.setAttribute("aria-pressed", String(c.classList.contains("picked"))));
      pickBar.hidden = picked.length === 0;
      const keys = picked.map((c) => c.dataset.key ?? "");
      pickText.textContent = `${picked.length} ${noun}${picked.length === 1 ? "" : "s"} selected: ${keys.join(", ")}`;
      if (pickRun) {
        pickRun.dataset.run = JSON.stringify({ workflow: base.workflow, inputs: { ...base.inputs, [itemInput]: keys.join(",") } });
        pickRun.dataset.runLabel = `${pickRun.dataset.runLabel?.split(" of ")[0] ?? "Draft"} of ${noun}s ${keys.join(", ")}`;
      }
      for (const a of assigners) a.picked(picked.length > 0);
    };
    // "Add to <band>…": offer the bands every picked item may hold (as its entry form would), then write the one chosen (or none, to clear)
    // into the band's field on each picked item the person may edit, and draw the story again where it was, saying what changed.
    function wireAssign(box: HTMLElement) {
      const band = JSON.parse(box.dataset.assign || "{}") as { field: string; title: string; options: RefOption[]; match: Record<string, string>; ctx: Record<string, Record<string, string>> };
      const locked = new Set<string>(JSON.parse(pickBar!.dataset.locked || "[]"));
      const opener = box.querySelector<HTMLButtonElement>("[data-assign-open]")!;
      const panel = box.querySelector<HTMLElement>(".tl-assign-pick")!;
      const select = panel.querySelector<HTMLSelectElement>("[data-assign-to]")!;
      const none = panel.querySelector<HTMLElement>("[data-assign-none]")!;
      const apply = panel.querySelector<HTMLButtonElement>("[data-assign-apply]")!;
      const close = (focus: boolean) => {
        panel.hidden = true;
        opener.setAttribute("aria-expanded", "false");
        if (focus) opener.focus();
      };
      // Opening offers the first band; while open, a change of picks keeps the one chosen if it is still offered.
      const fill = (keep: boolean) => {
        const was = select.value;
        const choices = bandChoices(band.options, band.match, pickedCards().map((c) => band.ctx[c.dataset.item ?? ""] ?? {}));
        select.replaceChildren(...choices.map((o) => new Option(o.title, o.slug)), new Option(`None (out of any ${band.title.toLowerCase()})`, ""));
        if (keep && [...select.options].some((o) => o.value === was)) select.value = was;
        none.hidden = choices.length > 0;
      };
      opener.addEventListener("click", () => {
        if (!panel.hidden) return close(true);
        fill(false);
        panel.hidden = false;
        opener.setAttribute("aria-expanded", "true");
        select.focus();
      });
      panel.querySelector("[data-assign-cancel]")?.addEventListener("click", () => close(true));
      // Escape closes the chooser and leaves the picks; the page's own Escape (below) clears them.
      panel.addEventListener("keydown", (e) => {
        if (e.key !== "Escape") return;
        e.stopPropagation();
        close(true);
      });
      apply.addEventListener("click", async () => {
        const picked = pickedCards();
        const slug = select.value;
        apply.disabled = true;
        tell(`${band.title}: saving ${picked.length} ${noun}${picked.length === 1 ? "" : "s"}…`);
        const done: Written[] = await Promise.all(
          picked.map(async (card) => {
            const key = card.dataset.key ?? "";
            if (locked.has(card.dataset.item ?? "")) return { key, problem: "you may not edit it" };
            try {
              await saveField(card.dataset.item ?? "", band.field, slug);
              return { key };
            } catch (e) {
              return { key, problem: e instanceof Error ? e.message : "it was not saved" };
            }
          }),
        );
        const text = assignWords(band.title, slug ? (select.selectedOptions[0]?.text ?? slug) : null, noun, done);
        if (done.some((w) => !w.problem)) return reloadInPlace(root!, text);
        tell(text);
        apply.disabled = false;
      });
      // The chooser follows the picks: it closes when none are left, and offers what fits the ones there are now.
      return {
        picked: (any: boolean) => {
          if (!any) close(false);
          else if (!panel.hidden) fill(true);
        },
      };
    }
    const choose = (card: HTMLElement, shift: boolean) => {
      if (shift && anchor && anchor !== card) {
        const all = cards();
        const [a, b] = [all.indexOf(anchor), all.indexOf(card)].sort((x, y) => x - y);
        all.slice(a, b + 1).forEach((c) => c.classList.add("picked"));
      } else {
        card.classList.toggle("picked");
        anchor = card;
      }
      refresh();
    };
    root.addEventListener(
      "click",
      (event) => {
        const target = event.target as HTMLElement;
        const card = target.closest<HTMLElement>(".tl-item[data-key]");
        if (!card) return;
        if (target.closest(".tl-pick")) {
          event.preventDefault();
          event.stopPropagation();
          choose(card, (event as MouseEvent).shiftKey);
        } else if (target.closest(".tl-seek") && ((event as MouseEvent).ctrlKey || (event as MouseEvent).metaKey || (event as MouseEvent).shiftKey)) {
          event.preventDefault();
          event.stopPropagation(); // a modified click picks; it does not move the playhead
          choose(card, (event as MouseEvent).shiftKey);
        }
      },
      true,
    );
    const clear = () => {
      cards().forEach((c) => c.classList.remove("picked"));
      anchor = null;
      refresh();
    };
    pickBar.querySelector("[data-pick-clear]")?.addEventListener("click", clear);
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !pickBar.hidden) clear();
    });
    refresh();
  }
}
