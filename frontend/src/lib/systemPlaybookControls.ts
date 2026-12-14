// A system Playbook's switch and "Make a copy" (Settings → AI → Playbooks, and the Playbook's own page). DOM.

import { copySystemPlaybook, switchSystemPlaybook } from "./api/playbooks";
import { copyError, editorPath } from "./playbooks";

/** Each switch and copy button carries the Playbook in `data-name`; `say` shows a refusal. */
export function wireSystemPlaybooks(switches: Iterable<HTMLInputElement>, copies: Iterable<HTMLButtonElement>, say: (text: string) => void): void {
  for (const box of switches) {
    box.addEventListener("change", async () => {
      box.disabled = true;
      try {
        await switchSystemPlaybook(box.dataset.name!, box.checked);
        location.reload();
      } catch (e) {
        box.checked = !box.checked;
        box.disabled = false;
        say(copyError(e));
      }
    });
  }
  for (const copy of copies) {
    copy.addEventListener("click", async () => {
      const name = copy.dataset.name!;
      const chosen = window.prompt(`Name for your copy of ${name}`, copy.dataset.suggested ?? "");
      if (chosen === null) return;
      copy.disabled = true;
      try {
        const made = await copySystemPlaybook(name, chosen.trim() || undefined);
        location.assign(`${editorPath(made.id)}?imported=1`);
      } catch (e) {
        say(copyError(e));
        copy.disabled = false;
      }
    });
  }
}
