// The log tables' "▶": each button shows and hides the detail row it names (`data-target`). DOM.

/** `onOpen` is called each time a row is opened, to load what it shows. */
export function bindExpandRows(onOpen?: (button: HTMLButtonElement, row: HTMLElement) => void): void {
  for (const button of document.querySelectorAll<HTMLButtonElement>(".expand-btn")) {
    button.setAttribute("aria-expanded", "false");
    button.addEventListener("click", () => {
      const row = document.getElementById(button.dataset.target ?? "");
      if (!row) return;
      setRowOpen(button, row, row.hidden);
      if (!row.hidden) onOpen?.(button, row);
    });
  }
}

export function setRowOpen(button: HTMLButtonElement, row: HTMLElement, open: boolean): void {
  row.hidden = !open;
  button.textContent = open ? "▼" : "▶";
  button.setAttribute("aria-expanded", String(open));
}
