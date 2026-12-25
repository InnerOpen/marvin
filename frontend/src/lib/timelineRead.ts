// Reading a row's values as a view names them, and how long pieces and items last and where the lines in an item fall.

import { RING } from "./cueFields.ts";
import type { LaneSpec, Row, SecondsSpec, TimelineSpec, Word } from "./timelineTypes.ts";

export const rings = (row: Record<string, unknown>) => row[RING] === true;

/** Where a placed sound dragged by `seconds` lands: its `at` in the item moved and snapped to NUDGE_SNAP (thousandths when `free`). It may be
 * negative, starting before its item over the one before, as the render plays it, but never before the film starts: `earliest` is minus the
 * item's start (0 for the first item, and by default). */
export function atAfterDrag(at: number, seconds: number, free = false, earliest = 0): number {
  const step = free ? 0.001 : NUDGE_SNAP;
  return Math.max(Math.min(earliest, 0), Math.round(Math.round((at + seconds) / step) * step * 1000) / 1000) + 0; // + 0: never -0
}

/**
 * An item's record with one key of one entry of a JSON list field set (or removed, with `undefined`), everything else as it was: what a page sends
 * back, because saving an entry replaces all its fields. Null when the list no longer holds an object at `index` naming `ref` in `refKey` (the
 * item was changed since the page was drawn), so nothing is written to the wrong entry.
 */
export function withListEntry(data: Record<string, unknown>, field: string, index: number, refKey: string, ref: string, key: string, value: number | undefined): Record<string, unknown> | null {
  const raw = data[field];
  let list: unknown = raw;
  if (typeof raw === "string") {
    try {
      list = JSON.parse(raw);
    } catch {
      return null;
    }
  }
  if (!Array.isArray(list)) return null;
  const entry = list[index];
  if (!entry || typeof entry !== "object" || Array.isArray(entry) || (entry as Record<string, unknown>)[refKey] !== ref) return null;
  const { [key]: _, ...rest } = entry as Record<string, unknown>;
  const changed = value === undefined ? rest : { ...rest, [key]: value };
  return { ...data, [field]: list.map((e, i) => (i === index ? changed : e)) };
}

export const DEFAULT_SECONDS = { hold: 4, lead: 0.3, gap: 0.25, tail: 0.35 };
/** The defaults of a view in another unit: one unit for an item with nothing timed in it, and none of the render's pauses around speech. */
export const PLAIN_DEFAULTS = { hold: 1, lead: 0, gap: 0, tail: 0 };

export const TIME_UNITS = ["seconds", "minutes", "hours", "days"] as const;
export type TimeUnit = (typeof TIME_UNITS)[number];
/** The unit a view counts in; seconds when it names none (or one this page does not know). */
export const unitOf = (spec: { unit?: unknown } | null | undefined): TimeUnit => TIME_UNITS.find((u) => u === spec?.unit) ?? "seconds";
export const WORDS_PER_MINUTE = 150;
export const MIN_ESTIMATE_SECONDS = 1;
/** The narrowest card: a 0.3 s item is still something to click. */
export const MIN_ITEM_PX = 72;

export const num = (v: unknown): number | null => {
  const n = typeof v === "string" && v.trim() !== "" ? Number(v) : v;
  return typeof n === "number" && Number.isFinite(n) ? n : null;
};
export const str = (v: unknown): string => (v === null || v === undefined ? "" : String(v));
export const field = (row: Row, key: string | undefined): unknown => (key ? row.dataJson?.[key] : undefined);

/** How long reading `text` aloud takes, at a steady pace; never under a second, so an unrecorded line still has a width. */
export function estimateSeconds(text: string): number {
  const words = text.trim().split(/\s+/).filter(Boolean).length;
  return Math.max(MIN_ESTIMATE_SECONDS, (words / WORDS_PER_MINUTE) * 60);
}

/** The picture an item shows: the asset attached in the picture field's role (a linked asset field syncs its role to its key). */
export function assetUrl(row: Row, key: string | undefined, kind: "image/" | "audio/" | "video/"): string | null {
  return assetOf(row, key, kind)?.publicUrl ?? null;
}

/** The asset a field names, with the title it was given in the library: the attachment whose id the field holds, as the render fetches it, else
 * the one attached in the field's role. An entry attaches an asset once, so one that two fields name (a beat's clip that is also its overlay)
 * carries the role of only one of them: found by its id, it is drawn for both. */
export function assetOf(row: Row, key: string | undefined, kind: "image/" | "audio/" | "video/"): { publicUrl: string; name: string | null; metadataJson?: Record<string, unknown> | null } | null {
  if (!key) return null;
  const usable = (a: NonNullable<Row["assets"]>[number]) => !!a.publicUrl && (a.mimeType ?? "").startsWith(kind);
  const named = field(row, key);
  const id = typeof named === "string" ? named.trim() : "";
  const hit = (id && (row.assets ?? []).find((a) => a.id === id && usable(a))) || (row.assets ?? []).find((a) => a.role === key && usable(a));
  return hit?.publicUrl ? { publicUrl: hit.publicUrl, name: hit.name?.trim() || null, metadataJson: hit.metadataJson ?? null } : null;
}

/**
 * A Recording's fields (the Media package's `recording` type: one entry per audio or video file, holding what the file says about itself). A
 * view that names a `recording` field (`clip.recording`, a lane's `recording`) reads these facts from the entry that field names, before the
 * item's own fields. Core needs no such type: without one nothing is found and the item's own fields are read, as before.
 */
export const RECORDING = { asset: "asset", seconds: "duration_seconds", has_audio: "has_audio", poster: "poster", text: "text", waveform: "waveform" } as const;

/** The slugs (or ids) of the Recordings a view's items and pieces name, once each: none when the view names no `recording` field. */
export function recordingRefs(spec: TimelineSpec, rows: { spine: Row[]; lanes: Record<string, Row[]> }): string[] {
  const named = (list: Row[], key: string | undefined) => (key ? list.map((r) => str(field(r, key)).trim()) : []);
  const refs = [...named(rows.spine, spec.spine.clip?.recording), ...(spec.lanes ?? []).flatMap((lane) => named(rows.lanes[lane.id] ?? [], lane.recording))];
  return [...new Set(refs.filter(Boolean))];
}

type Recordings = ReadonlyMap<string, Row[]>;
export const recordingIndex = (rows: Row[] | undefined): Recordings => {
  const index = new Map<string, Row[]>();
  for (const r of rows ?? []) for (const key of new Set([r.slug, r.id])) index.set(key, [...(index.get(key) ?? []), r]);
  return index;
};

/** The Recording an entry names in `ref`, only when it is of the very file the entry's `file` field holds now: a pointer left from an earlier
 * file, or one to another file's Recording, is ignored (as the Media mirror trusts one). Undefined when the view names no `recording`. */
export function recordingOf(row: Row, ref: string | undefined, file: string | undefined, recordings: Recordings): Row | undefined {
  const named = str(field(row, ref)).trim();
  const held = str(field(row, file)).trim();
  if (!named || !held) return undefined;
  return recordings.get(named)?.find((r) => str(field(r, RECORDING.asset)).trim() === held);
}

export const positive = (v: unknown): number | null => {
  const n = num(v);
  return n !== null && n > 0 ? n : null;
};

/** A lane piece's seconds: the recording's duration when it has one (its Recording's, else the entry's own), else an estimate from its text,
 * else nothing (a sound with no file). */
export function pieceSeconds(row: Row, lane: LaneSpec, rec?: Row): { seconds: number; estimated: boolean } | null {
  const recorded = (rec ? positive(field(rec, RECORDING.seconds)) : null) ?? num(field(row, lane.seconds));
  if (recorded !== null && recorded > 0) return { seconds: recorded, estimated: false };
  const text = str(field(row, lane.estimate_from));
  if (lane.estimate_from && text.trim()) return { seconds: estimateSeconds(text), estimated: true };
  return null;
}

/** The most a silence set on the view's entry may be, and a picture lead, as the render holds them (ScreenplayStudio marvin_pull: timing_of). */
export const MAX_ENTRY_SILENCE = 30;
export const MAX_PICTURE_LEAD = 5;
/** The most a nudge moves a piece, either way (marvin_pull: nudge). */
export const MAX_NUDGE = 10;
/** The least a picture stays up when the next one is brought forward by a picture lead (ScreenplayStudio render: manifest MIN_PICTURE). */
export const MIN_PICTURE = 0.5;

export const within = (v: number | null, low: number, high: number): number | null => (v === null ? null : Math.min(Math.max(v, low), high));

/** The seconds an item's own fields set, each falling back to what the view's entry (a story) sets for every item, then the view's default, then
 * the renderer's. */
export function secondsOf(row: Row, spec: SecondsSpec | undefined, entry?: Row): typeof DEFAULT_SECONDS {
  const out = { ...DEFAULT_SECONDS, ...(spec?.defaults ?? {}) };
  for (const key of ["hold", "lead", "gap", "tail"] as const) {
    const shared = entry ? within(num(field(entry, spec?.entry?.[key])), 0, MAX_ENTRY_SILENCE) : null;
    if (shared !== null) out[key] = shared;
    const own = num(field(row, spec?.[key]));
    if (own !== null && own >= 0) out[key] = own;
  }
  return out;
}

/** How many seconds before its first word an item's picture comes in: its own field, else the view's entry's, held to 0 to 5; null when neither
 * is set (the picture comes where the item's sound starts). 0 is a value: at the first word. */
export function pictureLeadOf(row: Row, spec: SecondsSpec | undefined, entry?: Row): number | null {
  const own = num(field(row, spec?.picture_lead));
  const shared = entry ? num(field(entry, spec?.entry?.picture_lead)) : null;
  return within(own ?? shared, 0, MAX_PICTURE_LEAD);
}

/**
 * The renderer's rule: timed pieces one after another with silences around them; nothing timed, and the item holds (its own hold, else the view's
 * default). An item that sets its own hold lasts at least that long even with timed pieces: the picture stays up after the last line, so a beat
 * that would be too quick for a viewer to take in can be given the time. The view's default hold is only for an item with nothing in it.
 * `spoken`, when given, is how long the pieces take with their silences (`placeLines`, once a nudge has moved one) instead of end to end.
 */
export function itemSeconds(row: Row, timed: { seconds: number }[], spec: SecondsSpec | undefined, entry?: Row, spoken?: number): number {
  const s = secondsOf(row, spec, entry);
  if (timed.length === 0) return s.hold;
  const laid = speechSeconds(timed, s, spoken);
  const own = num(field(row, spec?.hold));
  return own !== null && own > laid ? own : laid;
}

/** How long timed pieces take with the silences around them (`spoken` when `placeLines` has laid them), whatever the item's hold: what a cut-in lasts. */
export const speechSeconds = (timed: { seconds: number }[], s: { lead: number; gap: number; tail: number }, spoken?: number): number =>
  spoken ?? s.lead + timed.reduce((sum, p) => sum + p.seconds, 0) + s.gap * (timed.length - 1) + s.tail;

/** A timed piece as `placeLines` lays it: its length, its nudge and whether it starts with the piece before. */
export interface LineTiming {
  seconds: number;
  nudge: number;
  together: boolean;
}

/**
 * Where an item's timed pieces start on the film, as the render lays a beat's lines (ScreenplayStudio render: manifest `plan`): one after another
 * from the lead with a gap between; a nudged piece starts that much later or earlier (never before the film starts) and the pieces after it follow
 * where it now ends; a piece `together` with the one before starts when that one starts (then its own nudge applies) and the next follows the later
 * of the two. `spoken` is how long the item's sound lasts: until its latest piece ends, then the tail; null when nothing moved a piece, so the
 * caller keeps the plain sum (the same number, without a rounding difference). `clock` is where the item's sound starts.
 */
export function placeLines(lines: LineTiming[], s: { lead: number; gap: number; tail: number }, clock: number): { starts: number[]; naturals: number[]; spoken: number | null } {
  let cursor = clock + s.lead;
  let lastEnd = clock;
  let moved = false;
  const starts: number[] = [];
  const naturals: number[] = []; // where each would start without its own nudge (the lines before it as they are): what a drag measures from
  lines.forEach((line, i) => {
    const together = line.together && i > 0;
    if (line.nudge || line.together) moved = true;
    if (together) cursor = starts[i - 1];
    naturals.push(cursor);
    if (line.nudge) cursor = Math.max(cursor + line.nudge, 0);
    starts.push(cursor);
    if (together) {
      cursor = Math.max(starts[i - 1] + lines[i - 1].seconds, cursor + line.seconds) + s.gap;
      lastEnd = Math.max(lastEnd, cursor - s.gap);
      return;
    }
    lastEnd = Math.max(lastEnd, cursor + line.seconds);
    cursor += line.seconds;
    cursor += s.gap;
  });
  return { starts, naturals, spoken: moved && lines.length ? Math.max(cursor - s.gap, lastEnd) - clock + s.tail : null };
}

/** How fine a dragged piece's nudge snaps (seconds); shift drags it free, to the thousandth. */
export const NUDGE_SNAP = 0.05;

/**
 * The nudge a piece dragged to start at `start` gets: its offset from where it would start without one (`natural`), snapped to NUDGE_SNAP (or to
 * the thousandth when `free`), held to the render's -10..10 and never earlier than the film's start (the render would start it at 0 anyway).
 * 0 means no nudge: the piece is back where it falls.
 */
export function nudgeAfterDrag(natural: number, start: number, free = false): number {
  const raw = start - natural;
  const step = free ? 0.001 : NUDGE_SNAP;
  const snapped = Math.round(raw / step) * step;
  const held = Math.min(Math.max(snapped, -natural, -MAX_NUDGE), MAX_NUDGE);
  const out = Math.round(held * 1000) / 1000;
  return Math.abs(out) < 1e-9 ? 0 : out;
}

/** Where an item's timed pieces start when one of them (`index`) gets `nudge` instead of its own: the drawing while a piece is dragged, the pieces
 * after it following it as they will once it is saved. */
export function relaid(lines: LineTiming[], s: { lead: number; gap: number; tail: number }, clock: number, index: number, nudge: number): number[] {
  return placeLines(
    lines.map((line, i) => (i === index ? { ...line, nudge } : line)),
    s,
    clock,
  ).starts;
}

/** A piece's word timings from its take's asset metadata, as the render reads them (marvin_pull: spoken_words): a delivery tag such as `[sighs]`
 * is not a word. Null when the lane names none or the take has none. */
export function wordTimings(row: Row, lane: LaneSpec): Word[] | null {
  if (!lane.words || !lane.audio) return null;
  const take = (row.assets ?? []).find((a) => a.role === lane.audio && (a.mimeType ?? "").startsWith("audio/"));
  const raw = take?.metadataJson?.[lane.words];
  if (!Array.isArray(raw)) return null;
  const words = raw
    .filter((w): w is Record<string, unknown> => !!w && typeof w === "object" && (w as Record<string, unknown>).text != null)
    .map((w) => ({ text: String(w.text), start: num(w.start) ?? 0, end: num(w.end) ?? 0 }))
    .filter((w) => !(w.text.startsWith("[") && w.text.endsWith("]")));
  return words.length ? words : null;
}

/**
 * Where a place among a piece's words falls, in seconds into the piece, as the render places a cue (marvin_pull: word_place): `word` is how many
 * words are spoken before it. `after` is the end of the word before it (a sound plays when "strikes" is said); else the start of the word after it
 * (a picture comes in on the next word). From the take's word timings when there are any, else from where the word stands in the text as a share of
 * the piece's length (`estimated`). Before the first word is the piece's start, past the last its end; never past the piece's end.
 */
export function wordAt(piece: { text: string; seconds: number; words: Word[] | null }, word: number, after: boolean): { at: number; estimated: boolean } {
  const n = Math.max(0, Math.floor(word));
  const held = (at: number) => Math.min(Math.max(at, 0), piece.seconds);
  const words = piece.words ?? [];
  if (words.length) {
    if (after) return { at: held(n ? words[Math.min(n, words.length) - 1].end : 0), estimated: false };
    return { at: held(n < words.length ? words[n].start : words[words.length - 1].end), estimated: false };
  }
  const spans = [...piece.text.matchAll(/\S+/g)].map((m) => [m.index ?? 0, (m.index ?? 0) + m[0].length]);
  if (!spans.length) return { at: 0, estimated: true };
  const chars = after ? (n ? spans[Math.min(n, spans.length) - 1][1] : 0) : n < spans.length ? spans[n][0] : piece.text.length;
  const share = Math.round((chars / Math.max(piece.text.length, 1)) * 10000) / 10000;
  return { at: held(share * piece.seconds), estimated: true };
}

/** A shot as `picturesOf` cuts it: where its sound starts and how long it lasts, where its first word starts without a nudge of its own (null with none), its picture lead and,
 * for an overlay, where on the film its picture comes in. */
export interface PictureCut {
  start: number;
  seconds: number;
  firstWord: number | null;
  lead: number | null;
  anchor: number | null;
}

/**
 * Where each picture is up, cut from the sound as the render cuts it (ScreenplayStudio render: manifest `_pictures`). With no lead a picture starts
 * where its sound starts, or at its first word when that comes earlier (a nudge moves the voice, never the picture); with one, that long before its first word (a silent item's, before
 * its own start); an overlay's at its word. A picture brought forward never comes before the one before it plus MIN_PICTURE, never before 0, and
 * never later than its sound starts unless its lead asks for that. When nothing moved, the pictures are the sound's windows exactly.
 */
export function picturesOf(shots: PictureCut[], total: number): { start: number; seconds: number }[] {
  const starts: number[] = [];
  shots.forEach((shot, k) => {
    const here = shot.start;
    const first = shot.firstWord ?? here;
    const wanted = shot.anchor ?? (shot.lead !== null ? first - shot.lead : Math.min(here, first));
    if (k === 0) starts.push(0);
    else if (wanted === here) starts.push(here);
    else {
      const before = starts[k - 1];
      starts.push(Math.max(before, Math.min(Math.max(wanted, before + MIN_PICTURE), Math.max(wanted, here), total)));
    }
  });
  if (starts.every((at, k) => at === shots[k].start)) return shots.map((s) => ({ start: s.start, seconds: s.seconds }));
  return starts.map((at, k) => ({ start: at, seconds: (k + 1 < starts.length ? starts[k + 1] : total) - at }));
}
