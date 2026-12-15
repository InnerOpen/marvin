// The file boxes a guided step holds (its gallery's upload form, add form and card actions), as the page and the gallery both need them.

import { galleryAccept, type Step } from "../wizard";

export function fileBoxes(step: Step | null, galleryFields: { key?: string; accept?: string | null }[]) {
  const uploadAccept = step?.kind === "gallery" && step.upload ? galleryAccept(step, galleryFields) : null;
  const addAccept = step?.kind === "gallery" && step.add?.file ? galleryAccept({ upload: step.add.file } as any, galleryFields) : null;
  // One box for each card action that takes a file, shared by every card (a story has dozens of cards and the list is long): the card's
  // button opens it under that card.
  const cardFiles = (step?.kind === "gallery" ? ((step.card_actions ?? []) as { label: string; file?: { accept?: string; assets?: boolean } }[]) : []).flatMap((a, n) =>
    a.file ? [{ n, label: a.label, accept: a.file.accept ?? "audio/*", choose: !!a.file.assets }] : [],
  );
  return { uploadAccept, addAccept, cardFiles };
}
