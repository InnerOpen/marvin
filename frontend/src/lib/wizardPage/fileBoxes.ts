// biome-ignore-all lint/suspicious/useIterableCallbackReturn: moved as written from the page's script, which Biome does not lint.
// The file boxes of a guided step: the add form's, a card's own file, and the length of a sound as it is sent.

import { fileButtonNote, fileButtonOff } from "../wizard";

/** A sound's length in seconds: what its recorder counted, else by decoding the file; null when it cannot be told. */
async function soundSeconds(file: File): Promise<number | null> {
  const facts = (window as unknown as { AudioRecorder?: { metadataOf?: (f: File) => { recording?: { duration_seconds?: number } } | null } }).AudioRecorder?.metadataOf?.(file);
  const counted = facts?.recording?.duration_seconds;
  if (typeof counted === "number" && counted > 0) return counted;
  try {
    const Audio = window.AudioContext || (window as any).webkitAudioContext;
    const context = new Audio();
    const seconds = (await context.decodeAudioData(await file.arrayBuffer())).duration;
    void context.close?.();
    return seconds;
  } catch {
    return null; // the length stays unknown: the entry is still made
  }
}

export function mountAddFileBox() {
  // The add form's file box (the asset control: choose, upload or record). A button that needs the file stays off until the box holds one,
  // and a button that must have none goes off once it does: neither can post an error, and the line under them says what is missing.
  document.querySelectorAll<HTMLFormElement>("form[data-file-box]").forEach((form) => {
    const held = form.querySelector<HTMLInputElement>("[data-linked-value]");
    if (!held) return;
    // The form's own buttons and the paid ones under it (outside the form, tied to it by `form=`).
    const buttons = [...form.elements].filter((el): el is HTMLButtonElement => el instanceof HTMLButtonElement && el.name === "do");
    const note = form.querySelector<HTMLElement>("[data-file-note]");
    const refresh = () => {
      const has = !!held.value;
      for (const b of buttons) b.disabled = fileButtonOff(b.dataset.needsFile, has);
      const why = fileButtonNote(buttons.map((b) => ({ label: b.textContent?.trim() ?? "", needs: b.dataset.needsFile })), has, form.dataset.fileBox ?? "file", form.dataset.ways ?? "Upload");
      if (note) {
        note.textContent = why;
        note.hidden = !why;
      }
    };
    // A sound's length is not stored anywhere when it is uploaded or recorded: it is measured here as the box's dialog sends the file up,
    // and posted with the form, so the new entry knows how long it is. It belongs to that upload only: another choice clears it.
    const seconds = form.querySelector<HTMLInputElement>('input[name="upload_seconds"]');
    let measured = ""; // the asset the length is of
    let measuring: Promise<void> | null = null;
    form.addEventListener("linked-field:uploaded", (e) => {
      const { id, file } = (e as CustomEvent<{ id: string; file: File }>).detail;
      if (!seconds) return;
      measured = id;
      seconds.value = "";
      const mine = soundSeconds(file).then((length) => {
        if (measured === id && length) seconds.value = String(length);
      });
      measuring = mine;
      void mine.finally(() => {
        if (measuring === mine) measuring = null;
      });
    });
    held.addEventListener("change", () => {
      if (seconds && held.value !== measured) {
        measured = "";
        seconds.value = "";
      }
      refresh();
    });
    // Saved while a long sound is still being measured: wait for the length, then go on with the button that was pressed.
    form.addEventListener("submit", async (e) => {
      if (!measuring) return;
      e.preventDefault();
      await measuring;
      form.requestSubmit(e.submitter);
    });
    refresh();
  });
}

export function mountCardFiles() {
  // A card's file button ("Use my own sound") opens the step's one file box under that card, emptied of what the last card left in it.
  // Choosing an asset there, or finishing an upload, is the answer: the form posts at once for that card.
  const filePanels = [...document.querySelectorAll<HTMLFormElement>("form[data-card-file-panel]")];
  const fileButtons = [...document.querySelectorAll<HTMLButtonElement>("button[data-card-file]")];
  const closePanel = (panel: HTMLFormElement) => {
    panel.hidden = true;
    panel.querySelector<HTMLInputElement>('input[name="card_id"]')!.value = "";
    panel.querySelector<HTMLDetailsElement>("[data-linked-picker]")?.removeAttribute("open");
  };
  for (const panel of filePanels) {
    panel.addEventListener("change", (e) => {
      const held = e.target as HTMLInputElement;
      if (held.matches("[data-linked-value]") && held.value && panel.querySelector<HTMLInputElement>('input[name="card_id"]')!.value) panel.submit();
    });
  }
  for (const button of fileButtons) {
    button.addEventListener("click", () => {
      const panel = filePanels.find((p) => p.dataset.cardFilePanel === button.dataset.cardFile);
      const card = button.closest<HTMLElement>(".gwrap");
      if (!panel || !card) return;
      const wasOpen = button.getAttribute("aria-expanded") === "true";
      filePanels.forEach(closePanel);
      fileButtons.forEach((b) => b.setAttribute("aria-expanded", "false"));
      if (wasOpen) return; // pressed again: put away
      // Emptied the way the entry editor's sidebar drops an attachment from the field, so the field redraws its list and buttons itself.
      const field = panel.querySelector<HTMLElement>("[data-linked-field]");
      const held = panel.querySelector<HTMLInputElement>("[data-linked-value]");
      for (const id of (held?.value ?? "").split(",").filter(Boolean)) field?.dispatchEvent(new CustomEvent("linked-field:drop", { detail: { id } }));
      const search = panel.querySelector<HTMLInputElement>("[data-linked-search]");
      if (search?.value) {
        search.value = "";
        search.dispatchEvent(new Event("input"));
      }
      panel.querySelector<HTMLInputElement>('input[name="card_id"]')!.value = button.dataset.cardId ?? "";
      panel.querySelector<HTMLInputElement>('input[name="card_title"]')!.value = button.dataset.cardTitle ?? "";
      panel.querySelector<HTMLElement>("[data-card-file-title]")!.textContent = `“${button.dataset.cardTitle ?? ""}”`;
      card.after(panel);
      panel.hidden = false;
      button.setAttribute("aria-expanded", "true");
      panel.scrollIntoView({ block: "nearest" });
    });
  }
}

export function mountMeasuredUploads() {
  // A sound's length is not stored anywhere when it is uploaded or recorded: measure it here, as it is posted, so the new entry knows how long it is.
  document.querySelectorAll<HTMLFormElement>("form[data-measure]").forEach((form) => {
    form.addEventListener("submit", async (e) => {
      const input = form.querySelector<HTMLInputElement>('input[type="file"]');
      const file = input?.files?.[0];
      const out = form.querySelector<HTMLInputElement>('input[name="upload_seconds"]');
      if (!file || !out || out.value) return;
      // A recording brings the length its recorder counted; a file from disk is measured by decoding it.
      if (input?.dataset.seconds) {
        out.value = input.dataset.seconds;
        return;
      }
      e.preventDefault();
      out.value = String((await soundSeconds(file)) ?? "");
      form.submit();
    });
  });
}
