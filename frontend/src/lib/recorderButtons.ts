// What an upload surface with "Record audio… / Record video…" buttons shares (FileDrop.astro and the linked
// field's upload dialog): finding the page's recorder, showing the buttons it can serve, and the words to read.

/** What components/AudioRecorder.astro and VideoRecorder.astro put on the window. */
export type RecorderApi = {
  open: (options?: { suggestedName?: string; script?: { label: string; text: string }[] }) => Promise<File | null>;
  metadataOf: (file: File) => Record<string, unknown> | null;
};
type Recorders = { AudioRecorder?: RecorderApi; VideoRecorder?: RecorderApi };

/** The page's recorder for a button's kind (`audio`, `video`), looked up when needed: its script may run after the caller's. */
export function recorderFor(kind: string | undefined): RecorderApi | undefined {
  const all = window as unknown as Recorders;
  return kind === "video" ? all.VideoRecorder : all.AudioRecorder;
}

/** Show each button whose recorder is on the page, once the page is ready. `kindOf` reads a button's kind. */
export function revealRecordButtons(buttons: HTMLButtonElement[], kindOf: (button: HTMLButtonElement) => string | undefined): void {
  const reveal = () => {
    for (const b of buttons) b.hidden = !recorderFor(kindOf(b));
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", reveal);
  else setTimeout(reveal);
}

/**
 * What to open the recorder with to read from: the form's text now (the person may have changed the words or the
 * direction for this take), for the fields a `data-script` attribute names. A sound take only; the camera's
 * dialog has no place for it.
 */
export function scriptToRead(
  kind: string | undefined,
  fieldsJson: string | undefined,
  form: Pick<ParentNode, "querySelector"> | null,
): { script?: { label: string; text: string }[] } {
  const fields = JSON.parse(fieldsJson || "[]") as { label: string; field: string }[];
  if (kind === "video" || !fields.length) return {};
  return {
    script: fields.map(({ label, field }) => ({
      label,
      text: form?.querySelector<HTMLInputElement | HTMLTextAreaElement>(`[name="dataJson.${field}"]`)?.value ?? "",
    })),
  };
}
