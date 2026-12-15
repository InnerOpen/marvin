// Picking on a guided step: the count and Select all of a multi-select, and the search over a long pick list.

import { MAX_PICKS, pickedLine } from "../wizard";

export function mountMultiPicks() {
  // A multi-select step: the count says how many are picked as boxes are ticked (with those picked on other pages, `data-off`). Select all
  // and Clear work here without a round trip; without a script they post and the server does the same. Clear drops the picks on other
  // pages too (`clear_all`), when the form is next posted.
  document.querySelectorAll<HTMLFormElement>("form[data-multi]").forEach((form) => {
    const boxes = [...form.querySelectorAll<HTMLInputElement>('input[type="checkbox"][name="pick"]')];
    const line = form.querySelector<HTMLElement>("[data-picked]");
    const flag = form.querySelector<HTMLInputElement>("[data-clear-flag]");
    let off = Number(form.dataset.off ?? "0");
    const update = () => {
      const count = off + boxes.filter((b) => b.checked).length;
      if (line) {
        line.textContent = pickedLine(count);
        line.classList.toggle("over", count > MAX_PICKS);
      }
    };
    form.querySelector<HTMLButtonElement>("[data-select-page]")?.addEventListener("click", (e) => {
      e.preventDefault();
      for (const b of boxes) if (!b.closest<HTMLElement>("[data-pick-item]")?.hidden) b.checked = true; // a search narrows "all"
      update();
    });
    form.querySelector<HTMLButtonElement>("[data-clear]")?.addEventListener("click", (e) => {
      e.preventDefault();
      for (const b of boxes) b.checked = false;
      off = 0;
      if (flag) flag.value = "1";
      update();
    });
    form.addEventListener("change", update);
    update();
  });
}

export function mountPickSearch() {
  // A pick list longer than a few: type to narrow it by name (and by the line under it), as you type.
  const search = document.querySelector<HTMLInputElement>("[data-pick-search]");
  if (search) {
    const items = Array.from(document.querySelectorAll<HTMLElement>("[data-pick-item]"));
    const none = document.createElement("p");
    none.className = "muted";
    none.textContent = "Nothing matches. Clear the search, or add a new one above.";
    none.hidden = true;
    items[0]?.parentElement?.after(none);
    search.addEventListener("input", () => {
      const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
      let shown = 0;
      for (const el of items) {
        const hit = words.every((w) => (el.textContent ?? "").toLowerCase().includes(w));
        el.hidden = !hit;
        if (hit) shown += 1;
      }
      none.hidden = shown > 0;
    });
  }
}
