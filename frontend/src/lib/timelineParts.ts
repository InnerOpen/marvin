// What is laid on an item: marks, covers, pieces, cues on words, the clip and the overlay, and the groups items sit in.

import type { StoredCue } from "./cueHomes.ts";
import { kindOf, mixSeconds } from "./cueKinds.ts";
import { wavePeaks } from "./timelineBeds.ts";
import { type Rows, byOrder, level } from "./timelineLayout.ts";
import {
  MAX_NUDGE,
  RECORDING,
  assetOf,
  assetUrl,
  field,
  num,
  type pieceSeconds,
  positive,
  str,
  within,
  wordAt,
  wordTimings,
} from "./timelineRead.ts";
import type {
  ClipSpec,
  Cover,
  CoverSpec,
  CueMark,
  Item,
  ItemClip,
  LaneSpec,
  MarksSpec,
  Piece,
  Row,
  SpineSpec,
  TimelineSpec,
} from "./timelineTypes.ts";
import { chipsOf } from "./wordCues.ts";

/** One item's choice in a marks lane, drawn across the item's width. */
export interface Mark {
  /** The value chosen (a select's value), or "" for an item's own exact setting (`custom`). */
  value: string;
  label: string;
  icon: string;
  /** The entry type it was set on: the spine's, the `via`'s or the view's own; "" for a custom one. */
  from: string;
  /** True for what the lane's `other` field says: the item has its own exact setting, which wins over the choice. */
  custom: boolean;
  start: number;
  seconds: number;
  item: string;
  /** The entry the choice came from (its slug: the scene's or the story's, "" for the item's own), so two scenes that both choose it stay two blocks. */
  source: string;
  /** How many consecutive items this block covers (1 unless merged). */
  count: number;
}

/** The file name of a published address, without its query: only for an asset with no title, since a published name is often just an id. */
const fileName = (url: string): string => decodeURIComponent(url.split("?")[0].split("/").pop() ?? url);

/** The cover blocks of a cover lane: for each item the video its own field, else its `via` entry's, else the view's entry's names. */
export function coversOf(spec: CoverSpec, view: TimelineSpec, items: Item[], rows: Rows, laneId: string): Cover[] {
  const via = new Map((rows.via?.[laneId] ?? []).map((r) => [r.slug, r] as const));
  const spine = new Map(rows.spine.map((r) => [r.id, r] as const));
  const out: Cover[] = [];
  for (const item of items) {
    if (item.card) continue; // a card has no overlay of its own: the render gives it none
    const row = spine.get(item.id);
    const named = row && spec.via ? via.get(str(field(row, spec.via))) : undefined;
    if (row && spec.card) {
      const said = str(field(row, spec.card.title)).trim() || str(field(row, spec.card.text)).trim();
      if (said) {
        // The card comes in after its delay and takes the place of any overlay file for this item (the render hands it on as the item's overlay).
        const set = spec.card.delay ? Number(field(row, spec.card.delay)) : NaN;
        const delay = Math.min(Math.max(Number.isFinite(set) && set > 0 ? set : (spec.card.default_delay ?? 0), 0), Math.max(item.seconds - 0.1, 0));
        out.push({ url: "", name: `${spec.card.name ?? "Card"}: ${said}`, from: view.spine.entry_type, blend: "normal", opacity: 1, start: item.start + delay, seconds: item.seconds - delay, items: [item.id], card: true });
        continue;
      }
    }
    // A clip with no still plays on a plain card, and no overlay file falls on a plain card (the render's pull: only an info card does).
    if (row && view.spine.clip && filled(field(row, view.spine.clip.field)) && !filled(field(row, view.spine.picture))) continue;
    const tiers: [Row | undefined, string][] = [
      [row, view.spine.entry_type],
      [named, spec.entry_type ?? ""],
      [rows.entry, view.entry_type],
    ];
    let found: Cover | null = null;
    for (const [owner, from] of tiers) {
      if (!owner) continue;
      const blend = str(field(owner, spec.blend));
      if (blend === "none") break;
      const asset = assetOf(owner, spec.field, "video/") ?? assetOf(owner, spec.field, "image/"); // a video, or a picture or GIF
      if (!asset) continue;
      const url = asset.publicUrl;
      found = { url, name: asset.name ?? fileName(url), from, blend: blend || "normal", opacity: level(field(owner, spec.opacity)) ?? 1, start: item.start, seconds: item.seconds, items: [item.id] };
      break;
    }
    if (!found) continue;
    const last = out[out.length - 1];
    if (last && last.url === found.url && last.blend === found.blend && last.opacity === found.opacity && last.from === found.from && last.start + last.seconds >= item.start - 1e-6) {
      last.seconds = item.start + item.seconds - last.start;
      last.items.push(item.id);
    } else out.push(found);
  }
  return out;
}

/** Whether a lane entry is set aside by the lane's `off` field (a checked box; "true" and "yes" read the same, as a form may store them). */
export const isOff = (row: Row, lane: LaneSpec): boolean => {
  const v = lane.off ? field(row, lane.off) : null;
  return v === true || v === "true" || v === "yes";
};

const filled = (value: unknown): boolean => value !== null && value !== undefined && value !== "" && !(typeof value === "object" && Object.keys(value as object).length === 0);

/** A value as words: its label when the lane names one, else the value with its dashes and underscores spaced and its first letter a capital. */
const wordsOf = (value: string, labels: Record<string, string> | undefined): string => labels?.[value] ?? (value.replace(/[-_]+/g, " ").trim().replace(/^./, (c) => c.toUpperCase()) || value);

/** The marks of a marks lane: for each item its own choice, else its own `other` setting (shown as custom), else the choice its `via` entry's or the view's
 * entry names. What an item chose by name beats numbers it also holds; its own numbers beat what its scene or the story chose. */
export function marksOf(spec: MarksSpec, view: TimelineSpec, items: Item[], rows: Rows, laneId: string): Mark[] {
  const via = new Map((rows.via?.[laneId] ?? []).map((r) => [r.slug, r] as const));
  const spine = new Map(rows.spine.map((r) => [r.id, r] as const));
  const out: Mark[] = [];
  for (const item of items) {
    if (item.card) continue; // a card is a title, not a shot: it has no camera
    const row = spine.get(item.id);
    const own = { start: item.start, seconds: item.seconds, item: item.id };
    const named = row && spec.via ? via.get(str(field(row, spec.via))) : undefined;
    const choice = (owner: Row | undefined, from: string, inherited: boolean): Mark | null => {
      const value = owner ? str(field(owner, spec.field)).trim() : "";
      return value ? { value, label: wordsOf(value, spec.labels), icon: spec.icons?.[value] ?? "", from, custom: false, source: inherited && owner ? owner.slug : "", count: 1, ...own } : null;
    };
    const written: Mark | null = row && spec.other && filled(field(row, spec.other.field)) ? { value: "", label: spec.other.label, icon: "", from: "", custom: true, source: "", count: 1, ...own } : null;
    const found = written ?? choice(row, view.spine.entry_type, false) ?? choice(named, spec.entry_type ?? "", true) ?? choice(rows.entry, view.entry_type, true);
    if (!found) continue;
    const last = out[out.length - 1];
    const runs = !found.custom && spec.merge?.includes(found.value);
    if (runs && last && !last.custom && last.value === found.value && last.from === found.from && last.source === found.source && last.start + last.seconds >= found.start - 1e-6) {
      last.seconds = found.start + found.seconds - last.start; // the same choice, from the same place, on the next item: one block
      last.count += 1;
    } else out.push(found);
  }
  return out;
}

export function pieceOf(row: Row, lane: LaneSpec, seconds: number, estimated: boolean, start: number, at: number | null, rec?: Row): Piece {
  return {
    id: row.id,
    slug: row.slug,
    title: row.title,
    text: str(field(row, lane.text)),
    who: str(field(row, lane.who)),
    status: str(field(row, lane.status)),
    start,
    seconds,
    estimated,
    unmeasured: estimated && !!assetUrl(row, lane.audio, "audio/"),
    audio: assetUrl(row, lane.audio, "audio/"),
    wave: (rec ? wavePeaks(field(rec, RECORDING.waveform)) : null) ?? wavePeaks(field(row, lane.waveform)),
    volume: level(field(row, lane.volume)),
    at,
    nudge: within(num(field(row, lane.nudge)), -MAX_NUDGE, MAX_NUDGE) ?? 0,
    natural: start,
    together: lane.simultaneous ? field(row, lane.simultaneous) === true : false,
    words: wordTimings(row, lane),
    ...(lane.per ? { per: str(field(row, lane.per)).trim() } : {}),
  };
}

/** A lane entry laid as a piece, its facts read from its Recording first when the lane names one (`layout`). */
export type PieceAt = (r: Row, lane: LaneSpec, start: number, at: number | null) => { piece: Piece; length: ReturnType<typeof pieceSeconds> };

/**
 * An item's cues on words (`spine.word_cues`), as the render places them (marvin_pull `_cues`, `word_place`): each on a piece laid so far, at the
 * end of the word before it. A cue's sound joins the sounds lane at that time (its own level replacing the sound's, as a placed cue's does) and
 * counts toward the item's length when it has a take; one with none is drawn as needing one. A cue on a piece that is not laid is left out, as the
 * render leaves out a cue on a line with no take. A look, a change to the mix or emphasis rides on the mark and lengthens nothing. `held` are
 * the cues whose line this item holds, wherever their row is stored (lib/cueHomes.ts `cuesByHolder`, as the render applies them from Studio
 * v221): one stored on another beat is marked with it. Returns how far into the item its last cue sound runs; a sound that rings over the next
 * beats (RING, Studio v224) is left out of that, as the render leaves it out of the beat's length.
 */
export function wordCuesOf(item: Item, held: readonly StoredCue[], rowBySlug: ReadonlyMap<string, Row>, spec: TimelineSpec, said: Map<string, Piece>, sounds: LaneSpec | undefined, bySlug: (lane: LaneSpec) => Map<string, Row>, clock: number, pieceAt: PieceAt): number {
  const wc = spec.spine.word_cues;
  if (!wc) return 0;
  const known = sounds ? bySlug(sounds) : new Map<string, Row>();
  const marks: CueMark[] = [];
  let reach = 0;
  for (const { cue, stored } of held) {
    const piece = said.get(cue.line);
    const store = rowBySlug.get(stored);
    if (!piece || !store) continue;
    const after = wordAt(piece, cue.word, true);
    const next = wordAt(piece, cue.word, false);
    const chips = chipsOf(piece.text, piece.words);
    const target = cue.sound ? known.get(cue.sound) : undefined;
    const at = piece.start + after.at;
    const heard = !!target && !!assetUrl(target, sounds?.audio, "audio/");
    marks.push({
      piece: piece.id,
      word: cue.word,
      text: cue.word > 0 ? (chips[Math.min(cue.word, chips.length) - 1] ?? "") : "",
      at,
      picAt: piece.start + next.at,
      estimated: after.estimated || piece.estimated,
      sound: cue.sound ? { slug: cue.sound, title: target?.title ?? cue.sound, heard } : null,
      camera: cue.camera ?? null,
      pic: cue.pic ?? null,
      nudge: cue.nudge ?? 0,
      ...(cue.look ? { look: cue.look } : {}),
      ...(cue.mix ? { mix: cue.mix } : {}),
      ...(cue.mix && kindOf("mix", cue.mix.kind) ? { mixSpan: { start: Math.max(at + (cue.nudge ?? 0), 0) + 0, seconds: mixSeconds(cue.mix) } } : {}),
      ...(cue.emphasis ? { emphasis: cue.emphasis } : {}),
      ...(stored !== item.slug ? { stored: { id: store.id, slug: store.slug, title: str(field(store, spec.spine.order)) || store.title } } : {}),
    });
    if (!sounds || !target) continue;
    const nudge = cue.nudge ?? 0; // this much later (or earlier) than its word: the render plays the cue's sound there
    const natural = at;
    // Before its beat when nudged that far, over the beat before; never before the film starts (Studio manifest.plan: max(word + nudge, 0)).
    const offset = Math.max(at + nudge - clock, -clock) + 0;
    const { piece: sound, length } = pieceAt(target, sounds, clock + offset, Number(offset.toFixed(3)));
    sound.nudge = nudge;
    sound.natural = natural;
    sound.slot = { item: store.id, field: wc.field, index: cue.position ?? 0, ref: cue.line }; // a drag writes to the beat that stores it
    if (cue.volume !== undefined) sound.volume = cue.volume;
    sound.cue = { line: piece.title, word: cue.word, text: marks[marks.length - 1].text };
    item.lanes[sounds.id] = [...(item.lanes[sounds.id] ?? []), sound];
    if (cue.ring) sound.ringsFrom = 0; // its beat's end, set once that is known: it rings on over the next beats instead of lengthening this one
    else if (heard && length) reach = Math.max(reach, offset + length.seconds);
  }
  if (marks.length) item.cues = marks;
  return reach;
}

/** How long a clip whose length is not known yet is drawn (marked as a guess), as long as the render holds a beat whose clip cannot be read. */
export const CLIP_GUESS_SECONDS = 4;
/** An `end` this little past the file's length is its end (rounded timings), as the render reads it (clip.py TRIM_SLACK). */
const CLIP_TRIM_SLACK = 0.05;
export const CLIP_CORNERS = ["top-left", "top-right", "bottom-left", "bottom-right"] as const;
export const CLIP_SHAPES = ["circle", "rounded", "square"] as const;

/** A form's on/off as the render reads it: empty is `fallback`; "false", "no", "off" and "0" are off. */
const flag = (v: unknown, fallback: boolean): boolean =>
  v === null || v === undefined || v === "" ? fallback : typeof v === "string" ? !["false", "no", "off", "0"].includes(v.trim().toLowerCase()) : !!v;

/**
 * An item's clip (`spine.clip`), as the render plays it (ScreenplayStudio clip.py `load`): its length is its part of the file, from `start` to
 * `end` (else the file's end). The file's length is the measured one on the item (`seconds`), else the one the browser's recorder saved on the asset
 * (`recording.duration_seconds`), else one an automation saved (`duration_seconds`); with none, an `end` gives the part's length, and without that it
 * is drawn as a marked guess. Its sound is heard when `audio` is on (the default), its level is above 0 and the file has a sound. Placed (`start`,
 * `shown`) once the pictures are cut. Null when the item has no clip. `rec`, the item's Recording of that very file (`recordingOf`), is read
 * first for the file's length, whether it has a sound, its poster and its text; each the Recording lacks is the item's own.
 */
export function clipOf(row: Row, spec: ClipSpec | undefined, rec?: Row): ItemClip | null {
  if (!spec || !str(field(row, spec.field)).trim()) return null;
  const asset = assetOf(row, spec.field, "video/");
  const recording = asset?.metadataJson?.recording;
  const fromRec = <T>(key: string, ok: (v: unknown) => v is T): T | undefined => {
    const v = rec ? field(rec, key) : undefined;
    return ok(v) ? v : undefined;
  };
  const described = (rec ? positive(field(rec, RECORDING.seconds)) : null) ?? positive(field(row, spec.seconds));
  const recorded = recording && typeof recording === "object" ? positive((recording as Record<string, unknown>).duration_seconds) : null;
  const saved = positive(asset?.metadataJson?.duration_seconds);
  const total = described ?? recorded ?? saved;
  const from = Math.max(0, num(field(row, spec.start)) ?? 0);
  const end = num(field(row, spec.end));
  let seconds: number;
  let measured: ItemClip["measured"] = described !== null ? "described" : total !== null ? "recorded" : end !== null ? "trimmed" : "estimated";
  let problem: string | null = null;
  if (end !== null && end <= from) {
    problem = `its end (${end} s) must come after its start (${from} s)`;
    seconds = 0;
  } else if (total !== null) {
    if (from >= total) problem = `its start (${from} s) is past the end of the ${total.toFixed(2)} s clip`;
    else if (end !== null && end > total + CLIP_TRIM_SLACK) problem = `its end (${end} s) is past the end of the ${total.toFixed(2)} s clip`;
    seconds = problem ? 0 : (end !== null ? Math.min(end, total) : total) - from;
  } else if (end !== null) seconds = end - from;
  else {
    seconds = CLIP_GUESS_SECONDS;
    measured = "estimated";
  }
  const choice = <T extends string>(key: string | undefined, options: readonly T[], fallback: T): T => {
    const v = str(field(row, key)).trim().toLowerCase() as T;
    return options.includes(v) ? v : fallback;
  };
  const volume = level(field(row, spec.volume)) ?? 1;
  const hasAudio = fromRec(RECORDING.has_audio, (v): v is boolean => typeof v === "boolean") ?? field(row, spec.has_audio);
  const heard = !!asset && flag(field(row, spec.audio), true) && volume > 0 && seconds > 0 && hasAudio !== false;
  const name = asset?.name ?? (asset ? fileName(asset.publicUrl) : "Clip");
  const text = (fromRec(RECORDING.text, (v): v is string => typeof v === "string" && v.trim() !== "") ?? str(field(row, spec.text))).trim();
  const sound: Piece | null = heard
    ? { id: `clip:${row.id}`, slug: row.slug, title: name, text: text || name, who: "Clip", status: "", start: 0, seconds, estimated: measured === "estimated", unmeasured: false, audio: asset!.publicUrl, wave: null, volume, at: null, nudge: 0, natural: 0, together: false, words: null }
    : null;
  return {
    url: asset?.publicUrl ?? null,
    name,
    seconds,
    measured,
    start: 0,
    shown: 0,
    from,
    corner: choice(spec.corner, CLIP_CORNERS, "bottom-right"),
    shape: choice(spec.shape, CLIP_SHAPES, "circle"),
    look: str(field(row, spec.look)).trim().toLowerCase() || "pip",
    poster: (rec ? assetUrl(rec, RECORDING.poster, "image/") : null) ?? assetUrl(row, spec.poster, "image/"),
    text,
    sound,
    lane: spec.lane ?? null,
    problem,
  };
}

/** An item that comes in at a word of a piece already laid (`spine.starts_during`), as the render places it (marvin_pull: _starts_during): at the
 * start of the word after `word` words. Undefined for any other item, and for one whose piece is not laid before it (left out, or not there): that
 * one is an ordinary item. A piece with no take is placed by its text, where the render would play the item as one of its own. */
export function overlayOf(row: Row, spine: SpineSpec, said: Map<string, Piece>): Item["overlay"] {
  const during = field(row, spine.starts_during);
  if (!during || typeof during !== "object") return undefined;
  const piece = said.get(str((during as Record<string, unknown>).line));
  if (!piece) return undefined;
  const word = Math.max(0, Math.floor(num((during as Record<string, unknown>).word) ?? 0));
  const place = wordAt(piece, word, false);
  const said_ = piece.words?.map((w) => w.text) ?? piece.text.split(/\s+/).filter(Boolean);
  return { piece: piece.slug, title: piece.title, word, text: said_[word] ?? "", at: piece.start + place.at, estimated: place.estimated || piece.estimated };
}

export function groupRows(spine: SpineSpec, rows: Rows): { id: string | null; slug: string | null; title: string; rows: Row[] }[] {
  const sorted = [...rows.spine].sort(byOrder(spine.order));
  if (!spine.group) return [{ id: null, slug: null, title: "", rows: sorted }];
  const groups = [...(rows.groups ?? [])].sort(byOrder(spine.group.order)).map((g) => ({ id: g.id as string | null, slug: g.slug as string | null, title: g.title, rows: [] as Row[] }));
  const known = new Map(groups.map((g) => [g.slug, g]));
  const stray: Row[] = [];
  for (const row of sorted) (known.get(str(field(row, spine.group.field))) ?? { rows: stray }).rows.push(row);
  const out = groups.filter((g) => g.rows.length);
  if (stray.length) out.push({ id: null, slug: null, title: "", rows: stray });
  return out;
}
