// biome-ignore-all lint/suspicious/useIterableCallbackReturn: moved as written from the page's script, which Biome does not lint.
// Running an action by hand: collect its inputs, fire it, and show what came back (sound and pictures played, and kept as assets).

import { type IntegrationProviderInfo, runIntegrationAction } from "../api/integrations";
import { escapeHtml as esc } from "../html";
import { optionPicker } from "../integrationOptionPicker";
import { optionsHint } from "../integrationOptions";
import { assetSlug, mediaFile, mediaIn, type ResultMedia, withoutMediaBytes } from "../integrationResultMedia";
import { createSdkClient } from "../sdk";
import { apiErrorText } from "../text";
import { fieldHtml } from "./panel";
import { showError, toast } from "./ui";

export function mountActionRuns(bySlug: Map<string, IntegrationProviderInfo>) {
  // ---- action test-fire (collects inputs first when the action declares any) ----
  const actionOverlay = document.getElementById("action-overlay") as HTMLElement;
  const actionFieldsEl = document.getElementById("action-fields") as HTMLElement;
  const actionErrEl = document.getElementById("action-error") as HTMLElement;
  let pendingAction: { id: string; key: string } | null = null;

  function closeActionPanel() {
    actionOverlay.hidden = true;
    pendingAction = null;
  }

  async function fireAction(id: string, key: string, args: Record<string, unknown>) {
    return runIntegrationAction(id, key, args);
  }

  // An action's return value is the point of running it by hand (list_locations → the location
  // ids to paste into the config), so show it rather than a bare "Done".
  const resultOverlay = document.getElementById("result-overlay") as HTMLElement;
  const resultBody = document.getElementById("result-body") as HTMLElement;
  function showResult(title: string, result: unknown) {
    const empty = result == null || (typeof result === "object" && Object.keys(result as object).length === 0);
    if (empty) return false;
    (document.getElementById("result-title") as HTMLElement).textContent = title;
    showMedia(title, mediaIn(result));
    resultBody.textContent = JSON.stringify(withoutMediaBytes(result), null, 2);
    resultOverlay.hidden = false;
    return true;
  }

  // Sound and pictures come back as base64: play or show them, and let a keeper be saved as an asset
  // (the same upload the Assets page makes), instead of leaving the take in JSON to be pasted somewhere.
  const resultMedia = document.getElementById("result-media") as HTMLElement;
  function showMedia(title: string, items: ResultMedia[]) {
    resultMedia.replaceChildren(...items.map((item, i) => mediaCard(title, item, items.length > 1 ? i + 1 : 0)));
    resultMedia.hidden = items.length === 0;
  }
  function mediaCard(title: string, item: ResultMedia, number: number) {
    const card = document.createElement("div");
    card.className = "result-media-item";
    const src = `data:${item.mime};base64,${item.base64}`;
    const player = document.createElement(item.kind === "audio" ? "audio" : "img") as HTMLAudioElement | HTMLImageElement;
    player.src = src;
    if (player instanceof HTMLAudioElement) player.controls = true;
    else player.alt = title;
    const save = document.createElement("button");
    save.type = "button";
    save.className = "button secondary";
    save.textContent = "Save as asset";
    save.dataset.testid = "save-result-as-asset";
    save.addEventListener("click", () => saveMedia(save, title, item, number));
    card.append(player, save);
    return card;
  }
  async function saveMedia(button: HTMLButtonElement, title: string, item: ResultMedia, number: number) {
    const name = number ? `${title} (${number})` : title;
    const slug = assetSlug(name, crypto.randomUUID().slice(0, 8));
    button.disabled = true;
    try {
      const asset = await createSdkClient().assets.upload(mediaFile(item, slug), {
        slug,
        name,
        description: `Saved from running “${title}” by hand.`,
        metadata: item.details,
      });
      button.textContent = "Saved";
      toast(`Saved as “${asset.name}”.`, true);
    } catch (e) {
      button.disabled = false;
      toast(`Couldn't save it: ${e instanceof Error ? e.message : "upload failed"}`, false);
    }
  }
  const closeResult = () => {
    resultOverlay.hidden = true;
    resultMedia.querySelectorAll("audio").forEach((a) => a.pause());
  };
  document.getElementById("result-close")?.addEventListener("click", closeResult);
  document.getElementById("result-done")?.addEventListener("click", closeResult);
  resultOverlay?.addEventListener("click", (e) => { if (e.target === resultOverlay) closeResult(); });
  document.getElementById("result-copy")?.addEventListener("click", async () => {
    await navigator.clipboard.writeText(resultBody.textContent || "");
    toast("Copied.", true);
  });

  document.querySelectorAll<HTMLButtonElement>(".js-action").forEach((b) =>
    b.addEventListener("click", async () => {
      const provider = bySlug.get(b.dataset.provider || "");
      const action = provider?.actions?.find((a) => a.key === b.dataset.action);
      const schema = (action?.inputSchema || {}) as any;
      const props = (schema.properties || {}) as Record<string, any>;

      // No inputs → fire straight away. Otherwise open the panel to collect them.
      if (Object.keys(props).length === 0) {
        b.disabled = true;
        try {
          const res = await fireAction(b.dataset.id!, b.dataset.action!, {});
          if (!res.ok) toast("Action returned a failure.", false);
          else if (!showResult(action?.label || "Result", res.result)) toast("Done.", true);
        } catch (err) {
          toast(apiErrorText(err), false);
        } finally {
          b.disabled = false;
        }
        return;
      }

      const required: string[] = schema.required || [];
      (document.getElementById("action-title") as HTMLElement).textContent = action!.label;
      (document.getElementById("action-sub") as HTMLElement).textContent = action!.description || "";
      actionErrEl.hidden = true;
      // An input with an `x-marvin-options` hint becomes a searchable picker fed through the connection
      // (free text stays possible); the rest are plain text fields.
      actionFieldsEl.innerHTML = Object.entries(props)
        .map(([key, prop]) =>
          optionsHint(prop)
            ? `<div class="field"><span>${esc(prop.title || key)}${required.includes(key) ? ' <em class="req">Required</em>' : ""}</span><div class="opt-slot" data-input="${esc(key)}"></div></div>`
            : fieldHtml({
                kind: "config",
                key,
                label: prop.title || key,
                required: required.includes(key),
                type: prop.format === "uri" ? "url" : "text",
              }),
        )
        .join("");
      actionFieldsEl.querySelectorAll<HTMLElement>(".opt-slot").forEach((slot) => {
        const key = slot.dataset.input!;
        slot.replaceWith(
          optionPicker({
            integrationId: b.dataset.id!,
            actionKey: b.dataset.action!,
            input: key,
            required: required.includes(key),
            dataset: { kind: "config", key },
          }),
        );
      });
      pendingAction = { id: b.dataset.id!, key: b.dataset.action! };
      actionOverlay.hidden = false;
    }),
  );

  document.getElementById("action-close")?.addEventListener("click", closeActionPanel);
  document.getElementById("action-cancel")?.addEventListener("click", closeActionPanel);
  actionOverlay?.addEventListener("click", (e) => {
    if (e.target === actionOverlay) closeActionPanel();
  });

  document.getElementById("action-run")?.addEventListener("click", async () => {
    if (!pendingAction) return;
    actionErrEl.hidden = true;
    const args: Record<string, unknown> = {};
    let missing = false;
    actionFieldsEl.querySelectorAll<HTMLInputElement>("input[data-key]").forEach((inp) => {
      const v = inp.value.trim();
      if (v) args[inp.dataset.key!] = v;
      else if (inp.required) missing = true;
    });
    if (missing) {
      showError(actionErrEl, "Please fill in the required fields.");
      return;
    }
    const runBtn = document.getElementById("action-run") as HTMLButtonElement;
    runBtn.disabled = true;
    try {
      const res = await fireAction(pendingAction.id, pendingAction.key, args);
      closeActionPanel();
      if (!res.ok) toast("Action returned a failure.", false);
      else if (!showResult((document.getElementById("action-title") as HTMLElement).textContent || "Result", res.result)) toast("Sent ✓", true);
    } catch (err) {
      showError(actionErrEl, apiErrorText(err));
    } finally {
      runBtn.disabled = false;
    }
  });
}
