// biome-ignore-all lint/suspicious/noAssignInExpressions: moved as written from the page's script, which Biome does not lint.
// The buttons under a card's "Content": add what the provider declares, or update what was applied.

import { applyBlueprints, updateBlueprint } from "../api/blueprints";
import { updateConfirmText } from "../playbookBlueprint";
import { reload, toast } from "./ui";

export function mountBlueprintButtons() {
  // A newer version of an applied workflow: replace its steps. One changed in this workspace (or of unknown
  // history) asks first, in a panel, since Update would discard those changes; the server refuses without it too.
  const updateOverlay = document.getElementById("update-overlay") as HTMLElement;
  const updateSub = document.getElementById("update-sub") as HTMLElement;
  let confirmUpdate: (() => void) | null = null;
  const closeUpdate = () => {
    updateOverlay.hidden = true;
    confirmUpdate = null;
  };
  document.getElementById("update-close")?.addEventListener("click", closeUpdate);
  document.getElementById("update-cancel")?.addEventListener("click", closeUpdate);
  updateOverlay?.addEventListener("click", (e) => { if (e.target === updateOverlay) closeUpdate(); });
  document.getElementById("update-go")?.addEventListener("click", () => {
    const go = confirmUpdate;
    closeUpdate();
    go?.();
  });

  document.querySelectorAll<HTMLButtonElement>("button.js-update-blueprint").forEach((button) => {
    const run = async (replaceEdits: boolean) => {
      button.disabled = true;
      button.textContent = "Updating…";
      try {
        const result = await updateBlueprint(button.dataset.slug!, button.dataset.source, replaceEdits, undefined, button.dataset.integration);
        toast(result.updated ? `Updated ${result.name || result.slug}.` : `Not updated: ${result.detail}`, !!result.updated);
        if (result.updated) {
          setTimeout(reload, 900);
          return;
        }
      } catch (e) {
        toast(e instanceof Error ? e.message : String(e), false);
      }
      button.disabled = false;
      button.textContent = "Update";
    };
    button.addEventListener("click", () => {
      if (!button.dataset.replaces) return void run(false);
      updateSub.textContent = updateConfirmText(button.dataset.kind ?? "workflow", button.dataset.name ?? "");
      confirmUpdate = () => void run(true);
      updateOverlay.hidden = false;
    });
  });

  // "What this needs to work" — apply the provider's declared content. The SDK only ever declares;
  // creating it is an explicit act here, and it never overwrites anything already in the workspace.
  document.querySelectorAll<HTMLButtonElement>("button.js-apply-needs").forEach((button) => {
    button.addEventListener("click", async () => {
      const source = button.dataset.source!;
      const slugs: string[] = JSON.parse(button.dataset.slugs || "[]");
      if (slugs.length === 0) return;

      // Parameter values come from the rows' inputs (prefilled with each blueprint's defaults).
      const scope = button.closest(".needs") ?? document;
      const params: Record<string, Record<string, string>> = {};
      for (const slug of slugs) {
        scope.querySelectorAll<HTMLInputElement | HTMLSelectElement>(`[data-bp="${CSS.escape(slug)}"]`).forEach((inp) => {
          (params[slug] ??= {})[inp.dataset.param!] = inp.value.trim();
        });
      }

      const original = button.textContent;
      button.disabled = true;
      button.textContent = "Adding…";
      try {
        const results = await applyBlueprints(slugs, Object.keys(params).length ? params : undefined, source);
        const created = results.filter((r) => r.created).length;
        const skipped = results.filter((r) => !r.created);
        toast(
          created === results.length
            ? `Added ${created} ${created === 1 ? "item" : "items"}.`
            : `Added ${created} of ${results.length}. ${skipped.map((r) => `${r.slug}: ${r.detail}`).join("; ")}`,
          created > 0,
        );
        if (created > 0) setTimeout(reload, 900);
        else {
          button.disabled = false;
          button.textContent = original;
        }
      } catch (e) {
        toast(e instanceof Error ? e.message : String(e), false);
        button.disabled = false;
        button.textContent = original;
      }
    });
  });
}
