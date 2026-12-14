// The page wiring the inbox-style lists share (Audience submissions and subscribers, Automation results, the social
// inbox, replies and rules): a status badge, filters that go to the URL, "Show more" and closing the dialog.
// What each list shows stays in its own lib/*.ts.

import { escapeHtml } from "./html.ts";

export const byId = (id: string): any => document.getElementById(id);

export function badgeHtml(badge: { label: string; tone: string; title?: string }): string {
  return `<span class="si-badge ${escapeHtml(badge.tone)}"${badge.title ? ` title="${escapeHtml(badge.title)}"` : ""}>${escapeHtml(badge.label)}</span>`;
}

/** `items` with the next page added; one already there (the list moved between requests) is not repeated. */
export function appendNew<T extends { id: string }>(items: T[], more: T[]): T[] {
  return [...items, ...more.filter((m) => !items.some((i) => i.id === m.id))];
}

/** A filter change goes to the URL, so a view can be bookmarked; a select or a date applies as soon as it changes. */
export function wireFilters(form: HTMLFormElement | null, hrefOf: (fields: Record<string, string>) => string): void {
  if (!form) return;
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    location.href = hrefOf(Object.fromEntries(new FormData(form).entries()) as Record<string, string>);
  });
  for (const field of form.querySelectorAll("select, input[type=date]")) field.addEventListener("change", () => form.requestSubmit());
}

/** "Show more": the button waits while `load` fetches and draws the next page, and `onError` words a failure. */
export function wireShowMore(button: HTMLButtonElement, load: () => Promise<void>, onError: (error: unknown) => void): void {
  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      await load();
    } catch (error) {
      onError(error);
    } finally {
      button.disabled = false;
    }
  });
}

/** A click on the backdrop or on a `[data-close]` control closes the dialog. */
export function wireDialogClose(dialog: HTMLDialogElement, onClose?: () => void): void {
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog || (event.target as HTMLElement).closest("[data-close]")) dialog.close();
  });
  if (onClose) dialog.addEventListener("close", onClose);
}

/** A sidebar item's attention badge; `text` empty removes it. It sits before the item's fold chevron, if it has one. */
export function setNavBadge(item: Element | null, text: string, label: string): void {
  if (!item) return;
  let badge = item.querySelector(".nav-count");
  if (!text) {
    badge?.remove();
    return;
  }
  if (!badge) {
    badge = document.createElement("span");
    badge.className = "nav-count attention";
    item.querySelector(".nav-chevron")?.before(badge);
    if (!badge.parentElement) item.append(badge);
  }
  badge.textContent = text;
  badge.setAttribute("aria-label", label);
}
