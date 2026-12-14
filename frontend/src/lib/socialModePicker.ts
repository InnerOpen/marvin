// A network's auto-reply mode as a row of `.sp-opt` buttons (its page under Social, and Settings → Social). DOM.

import { setAutoReply } from "./api/socialInbox";
import { errorMessage } from "./socialInbox";

export type AutoReplyMode = "off" | "rehearsal" | "on";

/** Picking a mode saves it; the buttons wait meanwhile, and a refusal is shown in `error` with the old mode left marked. */
export function wireModePicker(container: HTMLElement, slug: string, error: HTMLElement, onSaved?: (mode: AutoReplyMode) => void): void {
  const buttons = [...container.querySelectorAll<HTMLButtonElement>(".sp-opt")];
  const wait = (waiting: boolean) => {
    for (const b of buttons) b.disabled = waiting;
  };
  for (const button of buttons) {
    button.addEventListener("click", async () => {
      const mode = button.dataset.mode as AutoReplyMode;
      error.hidden = true;
      wait(true);
      try {
        await setAutoReply(slug, mode);
        for (const b of buttons) {
          const on = b.dataset.mode === mode;
          b.classList.toggle("on", on);
          b.setAttribute("aria-checked", on ? "true" : "false");
        }
        onSaved?.(mode);
      } catch (e) {
        error.hidden = false;
        error.textContent = errorMessage(e);
      } finally {
        wait(false);
      }
    });
  }
}
