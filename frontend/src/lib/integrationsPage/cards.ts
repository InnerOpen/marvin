// biome-ignore-all lint/suspicious/useIterableCallbackReturn: moved as written from the page's script, which Biome does not lint.
// The buttons on a connection's card: on and off, check, resolve, its error policy, and delete.

import { checkIntegration, deleteIntegration, resolveAttention, setErrorOverrides, updateIntegration } from "../api/integrations";
import { overridesFrom } from "../integrationPolicy";
import { apiErrorText } from "../text";
import { reload, toast } from "./ui";

export function mountConnectionCards() {
  function isNotFound(e: unknown): boolean {
    // The SDK raises _MarvinNotFoundError (status 404) when the row no longer exists.
    const anyE = e as { status?: number; name?: string; message?: string };
    return anyE?.status === 404 || anyE?.name === "_MarvinNotFoundError" || /not found/i.test(anyE?.message ?? "");
  }

  // ---- connected-card actions ----
  document.querySelectorAll<HTMLInputElement>(".js-toggle").forEach((t) =>
    t.addEventListener("change", async () => {
      try {
        await updateIntegration(t.dataset.id!, { enabled: t.checked });
      } catch (err) {
        alert(apiErrorText(err));
        t.checked = !t.checked;
      }
    }),
  );

  document.querySelectorAll<HTMLButtonElement>(".js-check").forEach((b) =>
    b.addEventListener("click", async () => {
      b.disabled = true;
      try {
        await checkIntegration(b.dataset.id!);
        reload();
      } catch (err) {
        alert(apiErrorText(err));
        b.disabled = false;
      }
    }),
  );

  // ---- integration error handling: resolve an alert, adjust the policy ----
  document.querySelectorAll<HTMLButtonElement>(".js-resolve").forEach((b) =>
    b.addEventListener("click", async () => {
      b.disabled = true;
      try {
        await resolveAttention(b.dataset.id!);
        reload();
      } catch (err) {
        toast(apiErrorText(err), false);
        b.disabled = false;
      }
    }),
  );

  function policyState(details: HTMLElement) {
    return [...details.querySelectorAll<HTMLTableRowElement>("tr[data-code]")].map((tr) => {
      const flag = (name: string) => (tr.querySelector(`.js-policy[data-flag="${name}"]`) as HTMLInputElement).checked;
      return {
        tr,
        code: tr.dataset.code!,
        defaults: { review: tr.dataset.defaultReview === "true", notify: tr.dataset.defaultNotify === "true" },
        review: flag("review"),
        notify: flag("notify"),
      };
    });
  }

  // The last saved state of each box, to put it back if a save fails.
  const remember = (boxes: NodeListOf<HTMLInputElement>) => boxes.forEach((b) => (b.dataset.saved = String(b.checked)));
  remember(document.querySelectorAll<HTMLInputElement>("details.policy .js-policy"));

  async function savePolicy(details: HTMLElement) {
    const rows = policyState(details);
    const boxes = details.querySelectorAll<HTMLInputElement>(".js-policy");
    try {
      await setErrorOverrides(details.dataset.id!, overridesFrom(rows));
    } catch (err) {
      boxes.forEach((b) => (b.checked = b.dataset.saved === "true"));
      toast(apiErrorText(err), false);
      return;
    }
    remember(boxes);
    let adjusted = false;
    for (const row of rows) {
      const changed = row.review !== row.defaults.review || row.notify !== row.defaults.notify;
      (row.tr.querySelector(".js-policy-reset") as HTMLButtonElement).hidden = !changed;
      adjusted ||= changed;
    }
    details.querySelector(".js-policy-adjusted")?.toggleAttribute("hidden", !adjusted);
    toast("Error handling saved");
  }

  document.querySelectorAll<HTMLElement>("details.policy").forEach((details) => {
    details.querySelectorAll<HTMLInputElement>(".js-policy").forEach((box) => box.addEventListener("change", () => savePolicy(details)));
    details.querySelectorAll<HTMLButtonElement>(".js-policy-reset").forEach((b) =>
      b.addEventListener("click", () => {
        const tr = b.closest("tr") as HTMLTableRowElement;
        for (const name of ["review", "notify"]) {
          const box = tr.querySelector(`.js-policy[data-flag="${name}"]`) as HTMLInputElement;
          box.checked = tr.dataset[name === "review" ? "defaultReview" : "defaultNotify"] === "true";
        }
        savePolicy(details);
      }),
    );
  });

  document.querySelectorAll<HTMLButtonElement>(".js-delete").forEach((b) =>
    b.addEventListener("click", async () => {
      if (b.disabled) return; // guard against a double-click firing two DELETEs
      if (!confirm(`Delete integration "${b.dataset.name}"? Its stored credential is removed too.`)) return;
      b.disabled = true;
      try {
        await deleteIntegration(b.dataset.id!);
        reload();
      } catch (err) {
        // A 404 means the row is already gone — that's the outcome we wanted, so treat it as success
        // (e.g. a duplicate request, or it was deleted elsewhere) rather than surfacing a scary popup.
        if (isNotFound(err)) {
          reload();
          return;
        }
        b.disabled = false;
        alert(apiErrorText(err));
      }
    }),
  );
}
