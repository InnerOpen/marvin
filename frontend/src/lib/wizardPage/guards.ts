// What a guided step's forms ask before they post, and how one that starts something is pressed only once.

import { paidWarning } from "../wizardPaid";

export function mountConfirms() {
  // A form that moves something to the Trash asks first.
  // A paid button of the add form asks before it sends without something it needs (a line's direction): the boxes are read as they are now.
  document.querySelectorAll<HTMLButtonElement>("button[data-paid-needs]").forEach((button) => {
    button.addEventListener("click", (e) => {
      const needs = JSON.parse(button.dataset.paidNeeds ?? "[]") as { key: string; label: string }[];
      const held = (key: string) => String((button.form?.elements.namedItem(`dataJson.${key}`) as HTMLInputElement | null)?.value ?? "").trim();
      const warning = paidWarning(needs.filter((n) => !held(n.key)).map((n) => n.label));
      if (warning && !window.confirm(`${warning}\n\nSend it anyway?`)) e.preventDefault();
    });
  });

  document.querySelectorAll<HTMLFormElement>("form[data-confirm]").forEach((form) => {
    form.addEventListener("submit", (e) => {
      if (!window.confirm(form.dataset.confirm ?? "Are you sure?")) e.preventDefault();
    });
  });
}

export function mountPressOnce() {
  // A button that starts something is pressed once: a second click while the page posts would start a second run (a second job, a second
  // sound). Checked after the page's own submit handlers (a confirm said no, a length still being measured): only a post that goes is held.
  document.querySelectorAll<HTMLFormElement>("form[data-once], form.gact, form.approval, #add-form").forEach((form) => {
    form.addEventListener("submit", (e) => {
      if (e.defaultPrevented) return;
      // After the post has taken the pressed button's name and value: a button disabled first would not be sent.
      window.setTimeout(() => {
        for (const el of Array.from(form.elements)) if (el instanceof HTMLButtonElement && el.type === "submit") el.disabled = true;
      });
    });
  });
}

export function mountLocalTimes() {
  // When a run started, in the reader's own clock (the server only knows UTC).
  for (const el of Array.from(document.querySelectorAll<HTMLTimeElement>("time[data-local]"))) {
    const at = new Date(el.dateTime);
    if (!Number.isNaN(at.getTime())) el.textContent = at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }
}
