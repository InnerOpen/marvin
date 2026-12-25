// What runs under the items: bed blocks, their levels, fades and waveforms, the mix changes over them, and the bands and cards.

import { effectChip, effectWords } from "./cueKinds.ts";
import { type Rows, level } from "./timelineLayout.ts";
import { assetUrl, field, num, str } from "./timelineRead.ts";
import type {
  Band,
  Bed,
  BedSource,
  BedSpec,
  BedStep,
  CardSpec,
  Item,
  LaneSpec,
  MixStretch,
  Row,
  SpineSpec,
} from "./timelineTypes.ts";

/** The changes to the mix the cues of these items make, in the order laid. */
export function mixStretches(items: readonly Item[]): MixStretch[] {
  return items.flatMap((item) =>
    (item.cues ?? []).flatMap((c) =>
      c.mix && c.mixSpan ? [{ item: item.id, kind: c.mix.kind, ...c.mixSpan, chip: effectChip("mix", c.mix) ?? c.mix.kind, words: effectWords("mix", c.mix) }] : [],
    ),
  );
}
/** A bed's level as the render plays it: the level set where the sound is named (a beat's, else its scene's or the story's) *replaces* the
 * sound's own, which replaces the lane's default. Not a product: a scene at 0.5 over a sound at 0.8 plays at 0.5. */
function bedLevel(lane: LaneSpec, sound: Row, named: number | null): number {
  return named ?? level(field(sound, lane.volume)) ?? lane.bed?.default_volume ?? 1;
}

/** How far the music goes down under a spoken line, set by the story: the same amounts as the render (about -9 dB and -18 dB), which this
 * must keep in step with (ScreenplayStudio render/storyrender/build.py: DUCK_DEPTH, DUCK_ATTACK, DUCK_RELEASE). */
export const DUCK_DEPTH = { light: 0.35, strong: 0.12 } as const;
export const DUCK_ATTACK = 0.2;
export const DUCK_RELEASE = 0.5;
const duckDepth = (value: unknown): number | null => (value === "light" || value === "strong" ? DUCK_DEPTH[value] : null);

/** How a bed block fades as the render plays it, each setting replacing the one before it. In: the sound's own `fade_in`, else the lane's
 * default; replaced by the film's start fade when the block starts the film; replaced by the entry's (story's) setting for the lane; replaced
 * by the first spine item's (the beat's) own. Out the same, with the end of the film and the last item. Neither is longer than half the block. */
function bedFades(spec: BedSpec, sound: Row, start: number, seconds: number, total: number, entry: Row | undefined, first?: Row, last?: Row): { fadeIn: number; fadeOut: number } {
  const set = (row: Row | undefined, key: string | undefined): number | null => {
    const v = row && key ? num(field(row, key)) : null;
    return v !== null && v > 0 ? v : null;
  };
  const sounds = (key: string | undefined, fallback: number | undefined) => Math.max(0, num(field(sound, key)) ?? fallback ?? 0);
  const atStart = start <= 1e-6;
  const atEnd = start + seconds >= total - 1e-6;
  const fadeIn = set(first, spec.item_fade_in) ?? set(entry, spec.entry_fade_in) ?? (atStart ? set(entry, spec.start_fade) : null) ?? sounds(spec.fade_in, spec.default_fade_in);
  const fadeOut = set(last, spec.item_fade_out) ?? set(entry, spec.entry_fade_out) ?? (atEnd ? set(entry, spec.end_fade) : null) ?? sounds(spec.fade_out, spec.default_fade_out);
  const half = seconds / 2;
  return { fadeIn: Math.min(fadeIn, half), fadeOut: Math.min(fadeOut, half) };
}

/** Peaks as many as a block can show: the most a waveform keeps (more is only a heavier page). */
export const WAVE_POINTS = 240;

/**
 * A recording's waveform from what a record holds: an array of peaks (0 to 1; larger numbers are taken relative to the largest), or the audiowaveform
 * JSON format ({bits, data: [min, max, min, max, …]}, as a tool like BBC's audiowaveform writes), either also as JSON text. Peaks are the loudest
 * of each stretch, cut down to at most `points` by taking the loudest of each group. Null when it is none of these, so a bad value draws nothing.
 */
export function wavePeaks(value: unknown, points: number = WAVE_POINTS): number[] | null {
  let v = value;
  if (typeof v === "string") {
    try {
      v = JSON.parse(v);
    } catch {
      return null;
    }
  }
  let peaks: number[];
  if (Array.isArray(v)) {
    if (!v.every((n) => typeof n === "number" && Number.isFinite(n))) return null;
    const top = Math.max(1, ...v.map((n) => Math.abs(n as number)));
    peaks = v.map((n) => Math.abs(n as number) / top);
  } else if (v && typeof v === "object" && Array.isArray((v as { data?: unknown }).data)) {
    const { data, bits } = v as { data: unknown[]; bits?: number };
    if (data.length < 2 || !data.every((n) => typeof n === "number" && Number.isFinite(n))) return null;
    const full = 2 ** ((Number.isInteger(bits) && (bits as number) > 1 ? (bits as number) : 8) - 1);
    peaks = [];
    for (let i = 0; i + 1 < data.length; i += 2) peaks.push(Math.min(1, Math.max(Math.abs(data[i] as number), Math.abs(data[i + 1] as number)) / full));
  } else {
    return null;
  }
  if (peaks.length < 2) return null;
  if (peaks.length <= points) return peaks.map((p) => Math.round(p * 1000) / 1000);
  const out: number[] = [];
  for (let i = 0; i < points; i++) {
    const from = Math.floor((i * peaks.length) / points);
    const to = Math.max(from + 1, Math.floor(((i + 1) * peaks.length) / points));
    out.push(Math.round(Math.max(...peaks.slice(from, to)) * 1000) / 1000);
  }
  return out;
}

/** The outline of a waveform as an SVG polygon's points in a 100-high box: the peaks above the middle line and the same below, so it is one shape. */
export function wavePolygon(peaks: number[]): string {
  const x = (i: number) => (i + 0.5).toFixed(2);
  const half = (p: number) => Math.max(0.6, p * 48); // a quiet stretch is still a line
  const top = peaks.map((p, i) => `${x(i)},${(50 - half(p)).toFixed(1)}`);
  const bottom = peaks.map((p, i) => `${x(i)},${(50 + half(p)).toFixed(1)}`).reverse();
  return [...top, ...bottom].join(" ");
}

/** The blocks of a bed lane: which sound runs under each item, merged across consecutive items that share one, at what level. */
export function bedsOf(lane: LaneSpec, items: Item[], rows: Rows, total: number, sounds: Map<string, Row>): Bed[] {
  const spec = lane.bed!;
  const via = new Map((rows.via?.[lane.id] ?? []).map((r) => [r.slug, r] as const));
  const spine = new Map(rows.spine.map((r) => [r.id, r] as const));
  const make = (sound: Row, start: number, seconds: number, at: number | null, muffled: boolean, ids: string[]): Bed => ({
    id: sound.id,
    slug: sound.slug,
    title: sound.title,
    start,
    seconds,
    audio: assetUrl(sound, lane.audio, "audio/"),
    volume: bedLevel(lane, sound, at),
    loop: lane.loop ? field(sound, lane.loop) !== false : true,
    muffled,
    items: ids,
    steps: [],
    ...bedFades(spec, sound, start, seconds, total, rows.entry),  // a block's fades are worked out again when it is final (its first and last items)
    duck: rows.entry && !spec.via && spec.on !== "spine" ? duckDepth(field(rows.entry, spec.duck)) : null,
  });
  if (!spec.via && spec.on !== "spine") {
    const sound = rows.entry ? sounds.get(str(field(rows.entry, spec.field))) : undefined;
    if (!sound || total <= 0) return [];
    const whole = make(sound, 0, total, level(field(rows.entry!, spec.volume)), false, items.map((i) => i.id));
    whole.steps = stepsOf(spec, items, rows, whole.volume);
    return [whole];
  }
  // The story's own bed under the whole film, which plays together with the beds of items and scenes (the render layers them).
  const storySound = spec.entry_field && rows.entry ? sounds.get(str(field(rows.entry, spec.entry_field))) : undefined;
  const everywhere = storySound && total > 0 ? [make(storySound, 0, total, level(field(rows.entry!, spec.entry_volume)), false, items.map((i) => i.id))] : [];
  if (everywhere[0]) {
    everywhere[0].steps = storyBedSteps(spec, items, spine, via, everywhere[0].volume);
    everywhere[0].whole = true;
  }
  // The render's two layers: the scene's bed under every beat of the scene, and a beat's own sound as a second bed over it for that beat.
  const out: Bed[] = [];
  const over: Bed[] = [];
  const lay = (list: Bed[], item: Item, sound: Row, at: number | null, muffled: boolean) => {
    const last = list[list.length - 1];
    if (last && last.slug === sound.slug && last.volume === bedLevel(lane, sound, at) && last.muffled === muffled && last.start + last.seconds >= item.start - 1e-6) {
      last.seconds = item.start + item.seconds - last.start;
      last.items.push(item.id);
    } else {
      list.push(make(sound, item.start, item.seconds, at, muffled, [item.id]));
    }
  };
  const namedOf = (row: Row) => (spec.via ? via.get(str(field(row, spec.via))) : row);
  const sceneSound = (row: Row) => str(field(namedOf(row) ?? ({} as Row), spec.field));
  // The beat's own sound when it names one other than its scene's (naming the scene's own is the scene's bed, never the same sound twice).
  const ownSound = (row: Row) => {
    const own = spec.item_field ? str(field(row, spec.item_field)) : "";
    return own && own !== sceneSound(row) ? own : "";
  };
  for (const item of items) {
    const row = spine.get(item.id);
    if (!row) continue;
    const named = namedOf(row);
    const own = ownSound(row);
    const muffled = !!(named && spec.muffled && field(named, spec.muffled) === true);
    const scene = named ? sounds.get(sceneSound(row)) : undefined;
    // The beat's level is the scene bed's for that beat only when the beat has no sound of its own; else the scene's bed runs on at the scene's.
    if (scene) lay(out, item, scene, (own ? null : level(field(row, spec.item_volume))) ?? level(field(named!, spec.volume)), muffled);
    const mine = own ? sounds.get(own) : undefined;
    const at = level(field(row, spec.item_volume));
    const heard = HEARD.get(str(field(row, spec.item_heard)).trim().toLowerCase()) ?? muffled;
    if (mine && bedLevel(lane, mine, at) > 0) lay(over, item, mine, at, heard); // a beat's bed at level 0 is not played
  }
  for (const b of over) b.over = true;
  const ends = (b: Bed, under: boolean) => [b.items[0], b.items[b.items.length - 1]].map((id) => spine.get(id)).map((r) => (under && r && ownSound(r) ? undefined : r));
  for (const b of [...out, ...over]) {
    const sound = sounds.get(b.slug);
    // A beat's own fades are its own bed's: the scene's bed fades by the scene's sound and the story where the beat lays a sound over it.
    const [first, last] = ends(b, !b.over);
    if (sound) Object.assign(b, bedFades(spec, sound, b.start, b.seconds, total, rows.entry, first, last));
  }
  return [...everywhere, ...out, ...over];
}

/** How a beat's own bed is heard, from its `item_heard` field, as the render reads it (ScreenplayStudio marvin_pull.py: HEARD); empty follows its scene's. */
const HEARD = new Map([["muffled", true], ["clear", false]]);

/** The bands of one band spec: runs of consecutive items whose row holds the same non-empty value. */
export function bandsOf(spec: NonNullable<SpineSpec["bands"]>[number], items: Item[], rows: Rows, key: string): Band[] {
  const spine = new Map(rows.spine.map((r) => [r.id, r] as const));
  const named = new Map((rows.bands?.[key] ?? []).map((r) => [r.slug, r] as const));
  const out: Band[] = [];
  let before: string | null = null; // the item just before, so a stretch only continues across neighbours
  for (const item of items) {
    if (item.card) {
      before = item.id; // a card is no beat: it ends a stretch
      continue;
    }
    const value = str(field(spine.get(item.id) ?? ({} as Row), spec.field)).trim();
    const last = out[out.length - 1];
    if (item.cutIn) {
      // Laid over the picture before it, which a stretch goes on under: it is in the stretch when it shares its value (a draft of the scene shows it),
      // and otherwise leaves it as it was.
      if (value && last && last.slug === value && last.items[last.items.length - 1] === before) {
        last.items.push(item.id);
        before = item.id;
      }
      continue;
    }
    if (value && last && last.slug === value && last.items[last.items.length - 1] === before) {
      last.seconds = item.start + item.seconds - last.start;
      last.items.push(item.id);
    } else if (value) {
      const entry = named.get(value);
      out.push({ id: entry?.id ?? null, slug: value, title: entry?.title || value, start: item.start, seconds: item.seconds, items: [item.id] });
    }
    before = item.id;
  }
  return out;
}

/** A card the entry asks for: its title (a card with no title does not exist) and how long it lasts. */
export function cardOf(spec: CardSpec | undefined, entry: Row | undefined, kind: "intro" | "outro"): { title: string; seconds: number; label: string } | null {
  if (!spec || !entry) return null;
  const title = str(field(entry, spec.title)).trim();
  if (!title) return null;
  const set = num(field(entry, spec.seconds));
  return { title, seconds: set !== null && set > 0 ? set : (spec.default_seconds ?? 2.5), label: spec.label ?? (kind === "intro" ? "Title card" : "End card") };
}

/**
 * The story's own bed turned down, or heard from inside, where the story is: for each item its level is the item's own (a beat's), else the entry
 * the item names' (a scene's), else the story's (`base`); it is muffled when that entry says so. Consecutive items alike are one step, and each step
 * says who set its level. Nothing (no steps) when no item or scene changes either, so a bed nobody adjusts is drawn as before.
 */
function storyBedSteps(spec: BedSpec, items: Item[], spine: Map<string, Row>, via: Map<string, Row>, base: number): BedStep[] {
  if (!spec.entry_item_volume && !spec.entry_via_volume && !spec.entry_via_muffled) return [];
  const runs: BedStep[] = [];
  for (const item of items) {
    const row = spine.get(item.id);
    const named = row && spec.via ? via.get(str(field(row, spec.via))) : undefined;
    const own = row && spec.entry_item_volume ? level(field(row, spec.entry_item_volume)) : null;
    const scene = named && spec.entry_via_volume ? level(field(named, spec.entry_via_volume)) : null;
    const volume = own ?? scene ?? base;
    const source: BedSource = own !== null ? "beat" : scene !== null ? "scene" : "story";
    const by = own !== null ? row?.title || item.title : scene !== null && named ? named.title : undefined;
    const muffled = !!(named && spec.entry_via_muffled && field(named, spec.entry_via_muffled) === true);
    const last = runs[runs.length - 1];
    if (last && Math.abs(last.volume - volume) < 1e-9 && last.source === source && last.muffled === muffled && last.by === by) last.seconds = item.start + item.seconds - last.start;
    else runs.push({ start: item.start, seconds: item.seconds, volume, source, by, muffled });
  }
  const changed = runs.some((r) => r.source !== "story" || r.muffled);
  return changed ? runs : [];
}

/** A story-wide bed's level over time when spine items set one of their own: runs at one level each, or none when no item changes it. */
function stepsOf(spec: BedSpec, items: Item[], rows: Rows, base: number): BedStep[] {
  if (!spec.item_volume) return [];
  const spine = new Map(rows.spine.map((r) => [r.id, r] as const));
  const runs: BedStep[] = [];
  const ends: { first: Row | undefined; last: Row | undefined }[] = []; // the first and last item of each run, whose own ramp seconds say how its edges ease
  for (const item of items) {
    const row = spine.get(item.id);
    const volume = (row ? level(field(row, spec.item_volume)) : null) ?? base;
    const last = runs[runs.length - 1];
    if (last && Math.abs(last.volume - volume) < 1e-9) {
      last.seconds = item.start + item.seconds - last.start;
      ends[ends.length - 1].last = row;
    } else {
      runs.push({ start: item.start, seconds: item.seconds, volume });
      ends.push({ first: row, last: row });
    }
  }
  const set = (row: Row | undefined, key: string | undefined) => {
    const v = row && key ? Number(field(row, key)) : NaN;
    return Number.isFinite(v) && v > 0 ? v : null;
  };
  for (let i = 1; i < runs.length; i++) {
    const wanted = set(ends[i].first, spec.item_ramp_in) ?? set(ends[i - 1].last, spec.item_ramp_out) ?? spec.ramp ?? 0;
    const ramp = wanted > 0 ? Math.max(0.05, Math.min(wanted, runs[i - 1].seconds, runs[i].seconds)) : 0; // as the render: never longer than the shorter run beside it
    if (ramp > 0) runs[i].ramp = ramp;
  }
  return runs.length > 1 || (runs.length === 1 && Math.abs(runs[0].volume - base) > 1e-9) ? runs : [];
}
