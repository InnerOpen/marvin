// Cut-ins: an item whose picture is laid over the film for its own seconds instead of taking a turn of its own (`spine.cut_in`). Must match the
// render (ScreenplayStudio render: manifest `plan`, its cut-ins, after voice-lab's demo/compose.py): the item lasts as long as its words and sounds,
// the picture before it runs on underneath, one that is still up at the end holds the film, and two that follow closely hand over.

import { field, positive, str } from "./timelineRead.ts";
import type { CutIn, CutInSpec, Row, SpineSpec } from "./timelineTypes.ts";

/** A cut-in that starts within this many seconds after another ends hands over to it: the first goes where the second is fully in, with no fade out. */
export const CUT_IN_JOIN = 0.6;
/** Seconds a cut-in cross-fades each way when it asks for a fade and no length. */
export const CUT_IN_FADE = 0.4;

/** `spine.cut_in` as an object: a bare field key is the flag alone. Null when the view names none. */
export const cutInSpec = (spine: SpineSpec): CutInSpec | null => {
  const named = spine.cut_in;
  if (typeof named === "string") return named ? { field: named } : null;
  return typeof named?.field === "string" && named.field ? named : null;
};

/** Whether an item is flagged as a cut-in: a checked box (`true`; "true" and "yes" read the same, as a form may store them). */
export const flagged = (row: Row, spec: CutInSpec): boolean => {
  const v = field(row, spec.field);
  return v === true || v === "true" || v === "yes";
};

/** The seconds a cut-in's picture cross-fades each way, before it is held to half its time: 0 for a cut (empty or any `transition` but fade or
 * dissolve, as the render reads it), else its `transition_seconds`, else CUT_IN_FADE. */
export function fadeOf(row: Row, spec: CutInSpec): number {
  const kind = str(field(row, spec.transition)).trim().toLowerCase();
  return kind === "fade" || kind === "dissolve" ? (positive(field(row, spec.transition_seconds)) ?? CUT_IN_FADE) : 0;
}

/** What an item that is a cut-in asks for, worked out as it is laid; its place on the film waits for the pictures to be cut. */
export interface CutInAsk {
  /** Its place among the items. */
  index: number;
  /** How long its picture is up: its own `hold`, else its clip's length; null for neither. */
  seconds: number | null;
  /** Where its own words and sounds end on the film (null when it has none): with no seconds, it is up until then from where its picture comes in. */
  soundEnd: number | null;
  /** What a silent one with no seconds is up for: the view's default hold. */
  fallback: number;
  /** The seconds it cross-fades each way, as asked (`fadeOf`). */
  fade: number;
}

/**
 * Where each cut-in is up, once the pictures are cut (`pictures`, as `picturesOf` has them for every item, a cut-in's too): from where its picture
 * comes in (a picture lead or a word moves that), for its own seconds, or until its sound ends, or for the default hold. A cross-fade is never more
 * than half the time. A cut-in followed by another that comes in before it has been gone 0.6 s (`CUT_IN_JOIN`) hands over: it stays until the next
 * is fully in (a cut-in cuts in at once) and does not fade out. By item index.
 */
export function laidCutIns(asks: readonly CutInAsk[], pictures: readonly { start: number }[]): Map<number, CutIn> {
  const asked = asks
    .map((a) => {
      const start = pictures[a.index].start;
      const seconds = a.seconds ?? (a.soundEnd !== null && a.soundEnd > start ? a.soundEnd - start : a.fallback);
      return { index: a.index, start, seconds, fade: a.fade > 0 ? Math.min(a.fade, seconds / 2) : 0 };
    })
    .sort((a, b) => a.start - b.start || a.index - b.index);
  return new Map(
    asked.map((c, n) => {
      const next = asked[n + 1];
      const joined = !!next && next.start <= c.start + c.seconds + CUT_IN_JOIN;
      return [c.index, { start: c.start, seconds: joined ? next.start + next.fade - c.start : c.seconds, fade: c.fade, joined }] as const;
    }),
  );
}

/** Where the last cut-in goes: the film is held until then. */
export const cutInsEnd = (laid: ReadonlyMap<number, CutIn>): number => Math.max(0, ...[...laid.values()].map((c) => c.start + c.seconds));

/**
 * The pictures with the cut-ins taken out of the run: a cut-in has no turn of its own, so the nearest picture before it that is not one takes in its
 * words and runs on underneath, and the cut-in's own is empty, where its words end. With no cut-ins, the pictures as they are.
 */
export function foldCutIns(pictures: { start: number; seconds: number }[], cutIns: ReadonlyMap<number, CutIn>): { start: number; seconds: number }[] {
  if (!cutIns.size) return pictures;
  const folded = pictures.map((p) => ({ ...p }));
  let host = -1;
  pictures.forEach((p, k) => {
    if (!cutIns.has(k) || host < 0) {
      host = k;
      return;
    }
    folded[host].seconds += p.seconds;
    folded[k] = { start: p.start + p.seconds, seconds: 0 };
  });
  return folded;
}
