// What plays and what is in place: progress, the cues the player walks, overlaid sounds and their gain.

import { DUCK_ATTACK, DUCK_RELEASE } from "./timelineBeds.ts";
import type { LaneSpec, Layout, Piece, TimelineSpec } from "./timelineTypes.ts";

export interface Progress {
  label: string;
  done: number;
  total: number;
}

/** What is in place: items with a picture (when the spine has one), each lane's pieces with a recording (when the lane has audio). */
export function progress(spec: TimelineSpec, laid: Layout, noun = { item: "beat", items: "beats" }): Progress[] {
  const out: Progress[] = [];
  if (spec.spine.picture) {
    const beats = laid.items.filter((i) => !i.card); // a title or end card is not a beat
    out.push({ label: `${beats.length === 1 ? noun.item : noun.items} with a picture`, done: beats.filter((i) => i.picture).length, total: beats.length });
  }
  for (const lane of (spec.lanes ?? []).filter((l) => l.audio)) {
    // A bed lane counts its blocks with a take; the others their pieces. A lane with nothing in it says nothing.
    const sounds: { audio: string | null }[] = lane.bed ? (laid.beds[lane.id] ?? []) : laid.items.flatMap((i) => i.lanes[lane.id] ?? []);
    if (sounds.length === 0) continue;
    out.push({ label: lane.bed ? `${lane.title.toLowerCase()} with a take` : `${lane.title.toLowerCase()} recorded`, done: sounds.filter((p) => p.audio).length, total: sounds.length });
  }
  return out;
}

export const progressLine = (steps: Progress[]): string => steps.map((p) => `${p.done} of ${p.total} ${p.label}`).join(" · ");

/** What the player walks: each item, then each timed piece in it, in order, with where it starts and what (if anything) plays. */
export interface Cue {
  item: string;
  piece: string | null;
  /** The lane the piece is in (so its lane's mute applies); null for a silence. */
  lane: string | null;
  start: number;
  seconds: number;
  audio: string | null;
}

/** What plays *over* the cues: each placed sound at its offset and each bed under its stretch, with its level; `seconds` 0 means "to the end
 * of the file" (a sound with no declared length). */
export interface Overlay {
  id: string;
  lane: string;
  start: number;
  seconds: number;
  audio: string;
  volume: number;
  loop: boolean;
  /** Where the file's own start falls on the timeline, when that is earlier than `start` (a bed cut into steps keeps playing through them). */
  origin?: number;
  /** The bed's whole block and its fades: rising from nothing over `in` at `from`, falling to nothing over `out` before `to`. */
  fade?: { from: number; to: number; in: number; out: number };
  /** Going down to `depth` of its level under each speech window (start, end), easing as the render does. */
  duck?: { depth: number; windows: [number, number][] };
}

/** When someone is heard speaking: the spans of the timed lanes' pieces that have a take, joined when closer than one ramp down and up (so the
 * music does not pump in a short pause). Pieces with no take are silent in Play, so nothing ducks for them. */
export function speechWindows(laid: Layout, lanes: LaneSpec[]): [number, number][] {
  const timed = lanes.filter((l) => l.in && (l.seconds || l.estimate_from)).map((l) => l.id);
  const spans = laid.items
    .flatMap((i) => timed.flatMap((id) => i.lanes[id] ?? []))
    .concat(laid.items.flatMap((i) => (i.clip?.sound ? [i.clip.sound] : []))) // a clip's sound is a voice: the music ducks under it, as the render does
    .filter((p) => p.audio && p.seconds > 0)
    .map((p): [number, number] => [p.start, p.start + p.seconds])
    .sort((a, b) => a[0] - b[0]);
  const joined: [number, number][] = [];
  for (const [begin, end] of spans) {
    const last = joined[joined.length - 1];
    if (last && begin - last[1] < DUCK_ATTACK + DUCK_RELEASE) last[1] = Math.max(last[1], end);
    else joined.push([begin, end]);
  }
  return joined;
}

const clip01 = (x: number): number => Math.max(0, Math.min(1, x));

/** The share of its level an overlay plays at, at time `t`: 1, less its fade at either end of its block and its dip under speech. */
export function gainAt(o: Overlay, t: number): number {
  let gain = 1;
  if (o.fade) {
    if (o.fade.in > 0) gain = Math.min(gain, clip01((t - o.fade.from) / o.fade.in));
    if (o.fade.out > 0) gain = Math.min(gain, clip01((o.fade.to - t) / o.fade.out));
  }
  if (o.duck) {
    let down = 0;
    for (const [begin, end] of o.duck.windows) down += Math.min(clip01((t - (begin - DUCK_ATTACK)) / DUCK_ATTACK), clip01((end + DUCK_RELEASE - t) / DUCK_RELEASE));
    gain *= 1 - (1 - o.duck.depth) * Math.min(1, down);
  }
  return gain;
}

export function overlays(laid: Layout, lanes: LaneSpec[]): Overlay[] {
  const out: Overlay[] = [];
  // A piece laid over one that is still playing (a nudge, dual dialogue) plays over it, as a placed sound does: the cues walk one at a time.
  for (const { p, lane } of walk(laid, lanes).layered) {
    if (p.audio) out.push({ id: p.id, lane, start: p.start, seconds: p.seconds, audio: p.audio, volume: p.volume ?? 1, loop: false });
  }
  // A clip's sound plays over everything from where its picture comes in, from its trim's start in the file (in its lane, so its mute applies).
  for (const i of laid.items) {
    const c = i.clip;
    if (c?.sound?.audio) out.push({ id: c.sound.id, lane: c.lane ?? "clip", start: c.start, seconds: c.seconds, audio: c.sound.audio, volume: c.sound.volume ?? 1, loop: false, origin: c.start - c.from });
  }
  let windows: [number, number][] | undefined; // the speech windows, found once and only when a bed ducks
  for (const lane of lanes.filter((l) => l.placed)) {
    for (const p of laid.items.flatMap((i) => i.lanes[lane.id] ?? [])) {
      if (p.audio) out.push({ id: p.id, lane: lane.id, start: p.start, seconds: p.seconds, audio: p.audio, volume: p.volume ?? 1, loop: false });
    }
  }
  for (const lane of lanes.filter((l) => l.bed)) {
    for (const b of laid.beds[lane.id] ?? []) {
      if (!b.audio) continue;
      const shape: Partial<Overlay> = {
        ...(b.fadeIn > 0 || b.fadeOut > 0 ? { fade: { from: b.start, to: b.start + b.seconds, in: b.fadeIn, out: b.fadeOut } } : {}),
        ...(b.duck !== null ? { duck: { depth: b.duck, windows: windows ??= speechWindows(laid, lanes) } } : {}),
      };
      if (b.steps.length === 0) out.push({ id: b.id, lane: lane.id, start: b.start, seconds: b.seconds, audio: b.audio, volume: b.volume, loop: b.loop, ...shape });
      else for (const step of b.steps) if (step.volume > 0) out.push({ id: b.id, lane: lane.id, start: step.start, seconds: step.seconds, audio: b.audio, volume: step.volume, loop: b.loop, origin: b.start, ...shape });
    }
  }
  return out.sort((a, b) => a.start - b.start);
}

export function cues(laid: Layout, lanes: LaneSpec[]): Cue[] {
  return walk(laid, lanes).cues;
}

/** The player's walk: each item's timed pieces one at a time with the silences between, and the pieces that start before the one playing has ended
 * (`layered`: a nudge or dual dialogue laid them over it), which `overlays` plays over the walk instead. */
function walk(laid: Layout, lanes: LaneSpec[]): { cues: Cue[]; layered: { p: Piece; lane: string }[] } {
  const timedLanes = lanes.filter((l) => l.in && (l.seconds || l.estimate_from)).map((l) => l.id);
  const out: Cue[] = [];
  const layered: { p: Piece; lane: string }[] = [];
  let heard = 0; // where the last piece played in turn ends
  for (const item of laid.items) {
    const timed = timedLanes
      .flatMap((id) => (item.lanes[id] ?? []).map((p) => ({ p, lane: id })))
      .filter(({ p }) => p.seconds > 0)
      .sort((a, b) => a.p.start - b.p.start);
    if (timed.length === 0) {
      out.push({ item: item.id, piece: null, lane: null, start: item.start, seconds: item.seconds, audio: null });
      continue;
    }
    let at = item.start;
    for (const { p, lane } of timed) {
      if (p.start < Math.max(at, heard) - 1e-6) {
        layered.push({ p, lane });
        continue;
      }
      if (p.start > at) out.push({ item: item.id, piece: null, lane: null, start: at, seconds: p.start - at, audio: null });
      out.push({ item: item.id, piece: p.id, lane, start: p.start, seconds: p.seconds, audio: p.audio });
      at = heard = p.start + p.seconds;
    }
    const end = item.start + item.seconds;
    if (end > at) out.push({ item: item.id, piece: null, lane: null, start: at, seconds: end - at, audio: null });
  }
  return { cues: out, layered };
}

/**
 * The picture's shape as width over height, from the trailing `WxH` of a value such as `short-9x16`, `square-1x1` or `wide-16x9`; null for anything
 * else, which leaves the strip as it was. The strip draws each beat's picture in this shape, as the render will cut it.
 */
export function aspectOf(value: unknown): number | null {
  const m = typeof value === "string" ? /(?:^|[^0-9])(\d{1,2})x(\d{1,2})\s*$/i.exec(value.trim()) : null;
  const ratio = m ? Number(m[1]) / Number(m[2]) : NaN;
  return Number.isFinite(ratio) && ratio > 0 ? ratio : null;
}

/** Whether an item shows the Keep and Redo buttons: its status is one of the ones the view says are waiting to be looked at. */
export function canReview(status: string, review: { ready: string[] } | undefined | null): boolean {
  return !!review && !!status && review.ready.includes(status);
}
