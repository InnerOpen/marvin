// Drawing the strip: quiet stretches, ghosts, overlaps, stacked rows, card sizes, percentages and ruler ticks.

import { MIN_ITEM_PX } from "./timelineRead.ts";
import type { Item, LaneSpec, Piece } from "./timelineTypes.ts";

/** A stretch of an item where its lane is quiet: what the renderer adds around the pieces, or the whole item when nothing is timed. */
export interface Quiet {
  id: string;
  kind: "lead" | "gap" | "tail" | "hold";
  start: number;
  seconds: number;
}

const QUIET_WORDS: Record<Quiet["kind"], string> = {
  lead: "lead-in: quiet before the first line",
  gap: "gap: the pause between two lines",
  tail: "tail: room after the last line, before the next beat",
  hold: "hold: nothing is timed, so the beat holds",
};
export const quietWords = (kind: Quiet["kind"]): string => QUIET_WORDS[kind];

/** The silences the renderer adds in a lane that sits inside the spine items (lines): lead before the first piece, gap between pieces, tail after the last, or the item's whole hold when no piece is timed. Placed and bed lanes have none. */
export function quiets(allItems: Item[], lane: LaneSpec): Quiet[] {
  if (!lane.in || lane.placed || lane.bed) return [];
  const items = allItems.filter((i) => !i.card); // a title or end card has no lines to leave room around
  const out: Quiet[] = [];
  const add = (id: string, kind: Quiet["kind"], start: number, seconds: number) => {
    if (seconds > 0.005) out.push({ id, kind, start, seconds });
  };
  for (const item of items) {
    const timed = (item.lanes[lane.id] ?? []).filter((p) => p.seconds > 0).sort((a, b) => a.start - b.start);
    if (!timed.length) {
      add(`${item.id}:hold`, "hold", item.start, item.seconds);
      continue;
    }
    add(`${item.id}:lead`, "lead", item.start, timed[0].start - item.start);
    // From where the pieces so far end: a nudge can lay one over another, or make an earlier one end last, and that is no quiet.
    let end = timed[0].start + timed[0].seconds;
    timed.slice(1).forEach((p, i) => {
      add(`${item.id}:gap${i}`, "gap", end, p.start - end);
      end = Math.max(end, p.start + p.seconds);
    });
    add(`${item.id}:tail`, "tail", end, item.start + item.seconds - end);
  }
  return out;
}

/** The outline of a nudged piece where it would play without its nudge, and the arrow from there to where it plays now. */
export interface Ghost {
  piece: string;
  /** Where it would start with no nudge of its own, and its length. */
  start: number;
  seconds: number;
  nudge: number;
  /** Where it starts now (the arrow's end) and the row it is drawn on. */
  to: number;
  toRow: number;
  /** The row the outline goes on: the first row its slot is clear on, else row 0 (`free` false: it is drawn behind what is there). */
  row: number;
  free: boolean;
}

const EPS = 1e-6;
const clash = (a: { start: number; seconds: number }, start: number, seconds: number) => a.start < start + seconds - EPS && start < a.start + a.seconds - EPS;

/**
 * How a sound that rings over the next beats (`ringsFrom` set) is drawn: at its full length from where it starts, cut only where the track ends
 * (the film, or its chapter when chapters are stacked); `beyond` is how long it runs on past the end of its own beat and `mark` where that end is,
 * in seconds into the bar. Null for any other piece, and for one that ends inside its beat anyway (it rings over nothing).
 */
export function ringSpan(p: Pick<Piece, "start" | "seconds" | "ringsFrom">, trackEnd: number): { drawn: number; beyond: number; mark: number } | null {
  if (p.ringsFrom === undefined || !(p.seconds > 0)) return null;
  const beyond = p.start + p.seconds - p.ringsFrom;
  if (beyond <= EPS) return null;
  return { drawn: Math.max(0, Math.min(p.seconds, trackEnd - p.start)), beyond, mark: p.ringsFrom - p.start };
}

/**
 * Where each nudged piece of a lane would have played (its natural start, for its length) so the drawing can show where it moved from. Pure
 * drawing: the rows are the lane's own (`stackRows`), and nothing here changes them. A piece with no nudge, no length, or one spoken together with
 * the piece before (dual dialogue: no slot of its own) has none.
 */
export function nudgeGhosts(pieces: readonly Piece[], rows: readonly number[]): Ghost[] {
  const height = Math.max(-1, ...rows) + 1;
  const out: Ghost[] = [];
  pieces.forEach((p, i) => {
    if (!p.nudge || p.together || p.seconds <= 0) return;
    const taken = (r: number) => pieces.some((q, j) => rows[j] === r && q.seconds > 0 && clash(q, p.natural, p.seconds)); // its own block counts: the outline never sits on it
    const row = [...Array(height).keys()].find((r) => !taken(r));
    out.push({ piece: p.id, start: p.natural, seconds: p.seconds, nudge: p.nudge, to: p.start, toRow: rows[i] ?? 0, row: row ?? 0, free: row !== undefined });
  });
  return out;
}

/** A stretch where two pieces of a lane play at once: from the later one's start to where the first of the two ends. */
export interface Overlap {
  start: number;
  seconds: number;
  /** The piece that started first and the one laid over it. */
  earlier: string;
  later: string;
  /** The rows the two are drawn on, the higher (smaller) first. */
  rows: [number, number];
}

/** Every pair of pieces of a lane that play at once (a nudge laid one over another, or two spoken together); pieces that only touch do not count.
 * In time order of where each overlap starts. */
export function overlapsIn(pieces: readonly Piece[], rows: readonly number[]): Overlap[] {
  const timed = [...pieces.keys()].filter((i) => pieces[i].seconds > 0).sort((a, b) => pieces[a].start - pieces[b].start || a - b);
  const out: Overlap[] = [];
  timed.forEach((b, n) => {
    for (const a of timed.slice(0, n)) {
      const [p, q] = [pieces[a], pieces[b]];
      const end = Math.min(p.start + p.seconds, q.start + q.seconds);
      if (end - q.start <= EPS) continue;
      const [r1, r2] = [rows[a] ?? 0, rows[b] ?? 0];
      out.push({ start: q.start, seconds: end - q.start, earlier: p.id, later: q.id, rows: [Math.min(r1, r2), Math.max(r1, r2)] });
    }
  });
  return out.sort((x, y) => x.start - y.start);
}

/**
 * The row each piece of a lane goes on, so overlapping pieces (two sound effects at the same moment) stack instead of sitting on top of each
 * other: in time order, each takes the first row that is free by its start. `minSeconds` stops a very short piece from sharing a row with a
 * neighbour whose label it would hide. The rows come back in the order the pieces were given.
 */
export function stackRows(pieces: { start: number; seconds: number }[], minSeconds = 0.8): number[] {
  const rows: number[] = [];
  const free: number[] = []; // for each row, when it is free again
  [...pieces.keys()]
    .sort((a, b) => pieces[a].start - pieces[b].start || b - a)
    .forEach((i) => {
      const p = pieces[i];
      let r = free.findIndex((end) => end <= p.start + 1e-6);
      if (r < 0) r = free.length;
      free[r] = p.start + Math.max(p.seconds, minSeconds);
      rows[i] = r;
    });
  return rows;
}

/** The rows of a bed lane's blocks, layered like a mixer when a beat lays its own bed over its scene's: the most specific on top, the beats'
 * own beds (`over`) on the top rows, the scenes' beds below them, the story's bed under the whole film (`whole`) at the bottom, each layer
 * stacked in itself as `stackRows` does. A lane with no beat bed is laid out exactly as before: `stackRows(beds, 0)`. */
export function stackBeds(beds: { start: number; seconds: number; over?: boolean; whole?: boolean }[]): number[] {
  if (!beds.some((b) => b.over)) return stackRows(beds, 0);
  const all = [...beds.keys()];
  const layers = [all.filter((i) => beds[i].over), all.filter((i) => !beds[i].over && !beds[i].whole), all.filter((i) => beds[i].whole)];
  const rows: number[] = [];
  let top = 0;
  for (const layer of layers) {
    const inLayer = stackRows(layer.map((i) => beds[i]), 0);
    for (const [n, i] of layer.entries()) rows[i] = top + inLayer[n];
    top += layer.length ? Math.max(...inLayer) + 1 : 0;
  }
  return rows;
}

/** The narrowest the strip may be (px) so the shortest item still gets its minimum card; wider than this it fills whatever room there is. */
export function minInnerWidth(items: { seconds: number }[], total: number, minPx: number = MIN_ITEM_PX): number {
  const shortest = Math.min(...items.map((i) => i.seconds).filter((s) => s > 0), Infinity);
  return shortest === Infinity || total <= 0 ? 0 : Math.ceil((minPx / shortest) * total);
}

/** The heights (px) a person can give the strip's pictures: the picture takes the height and, when the story names its shape, the width that shape needs. */
export const PICTURE_SIZES: Record<string, number> = { s: 120, m: 180, l: 260 };

/** The narrowest a beat's card may be at a picture height: the room one frame in the story's shape needs (a tall Short is narrow, a wide video is wide), never under the usual minimum. */
export const cardMinPx = (height: number, shape: number | null): number => Math.max(MIN_ITEM_PX, shape ? Math.round(height * shape) : 0);

/** A position or length in seconds as a CSS percentage of the whole timeline (the strip is laid out in percent, so it fills its container). */
export const percent = (seconds: number, total: number): string => `${total > 0 ? Number(((seconds / total) * 100).toFixed(4)) : 0}%`;

/** The ruler's steps in seconds (lib/timelineUnits.ts has the other units'). */
export const TICK_STEPS: readonly number[] = [0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300];

/** Ruler ticks: a step of `steps` chosen so there are about `want` of them, from the first to just past the end. */
export function ticks(total: number, want = 10, steps: readonly number[] = TICK_STEPS): number[] {
  if (total <= 0) return [0];
  const step = steps.find((s) => total / s <= want) ?? steps[steps.length - 1];
  const out: number[] = [];
  for (let t = 0; t <= total + 1e-9; t += step) out.push(Number(t.toFixed(3)));
  return out;
}

export const ZOOM_LEVELS = [1, 2, 4, 8] as const;

/** Ruler ticks for every zoom level at once: each tick says at which levels it shows (a finer step at a higher zoom), so the page can
 * render them all and switch with CSS. Level 1 is the strip fitted to the page; level n is n pages wide. */
export function tickLevels(total: number, want = 10, steps: readonly number[] = TICK_STEPS): { t: number; levels: number[] }[] {
  const byLevel = new Map<number, Set<number>>();
  for (const level of ZOOM_LEVELS) for (const t of ticks(total, want * level, steps)) byLevel.set(t, (byLevel.get(t) ?? new Set()).add(level));
  return [...byLevel.entries()].sort((a, b) => a[0] - b[0]).map(([t, levels]) => ({ t, levels: [...levels].sort((a, b) => a - b) }));
}

/** Unlabelled marks between the ruler's numbered ticks (whole seconds when there is room), for every zoom level at once, as `tickLevels` does: each says at
 * which levels it shows. A mark that is a numbered tick at a level is left out of that level. The step is the smallest that divides the numbered step evenly
 * and keeps the marks under about six per numbered tick, so a 60 s story shows a mark every second and a long film every few. */
export function minorTickLevels(total: number, want = 10, steps: readonly number[] = TICK_STEPS): { t: number; levels: number[] }[] {
  const byT = new Map<number, number[]>();
  if (total <= 0) return [];
  for (const level of ZOOM_LEVELS) {
    const target = want * level;
    const major = steps.find((s) => total / s <= target) ?? steps[steps.length - 1];
    const minor = steps.find((m) => m < major && Math.abs(major / m - Math.round(major / m)) < 1e-9 && total / m <= target * 6);
    if (minor === undefined) continue;
    const isMajor = new Set(ticks(total, target, steps));
    for (let t = 0; t <= total + 1e-9; t += minor) {
      const at = Number(t.toFixed(3));
      if (!isMajor.has(at)) byT.set(at, [...(byT.get(at) ?? []), level]);
    }
  }
  return [...byT.entries()].sort((a, b) => a[0] - b[0]).map(([t, levels]) => ({ t, levels }));
}
