// The layout itself: rows in, items and lanes placed in time out, one after another or by date.

import { type StoredCue, cuesByHolder } from "./cueHomes.ts";
import { bandsOf, bedsOf, cardOf } from "./timelineBeds.ts";
import { type CutInAsk, cutInSpec, cutInsEnd, fadeOf, flagged, foldCutIns, laidCutIns } from "./timelineCutIn.ts";
import {
  type DateKind,
  type DateUnit,
  type Moment,
  dateRange,
  momentOf,
  placeOf,
  rangeEnd,
  wallAt,
  wallEnd,
} from "./timelineDates.ts";
import {
  type Mark,
  type PieceAt,
  clipOf,
  coversOf,
  groupRows,
  isOff,
  marksOf,
  overlayOf,
  pieceOf,
  wordCuesOf,
} from "./timelineParts.ts";
import {
  DEFAULT_SECONDS,
  PLAIN_DEFAULTS,
  type PictureCut,
  assetUrl,
  field,
  itemSeconds,
  num,
  pictureLeadOf,
  picturesOf,
  pieceSeconds,
  placeLines,
  positive,
  recordingIndex,
  recordingOf,
  rings,
  secondsOf,
  speechSeconds,
  str,
  unitOf,
} from "./timelineRead.ts";
import {
  type Band,
  type Bed,
  type Cover,
  type DatedLayout,
  type Group,
  type Item,
  type LaneSpec,
  type Layout,
  MAX_PER_ROWS,
  type PerRows,
  type Piece,
  type Row,
  type TimelineSpec,
} from "./timelineTypes.ts";

/** A number as a person writes beats: 4, "04" or "04a" (a beat inserted after 04), as its digits and its letters. Null for anything else. */
const sequence = (v: unknown): [number, string] | null => {
  const m = /^\s*0*(\d+)\s*([a-z]*)\s*$/i.exec(typeof v === "number" ? String(v) : typeof v === "string" ? v : "");
  return m ? [Number(m[1]), m[2].toLowerCase()] : null;
};

export const byOrder = (key: string | undefined) => (a: Row, b: Row) => {
  const [p, q] = [sequence(field(a, key)), sequence(field(b, key))];
  if (p && q && (p[0] !== q[0] || p[1] !== q[1])) return p[0] !== q[0] ? p[0] - q[0] : p[1].length - q[1].length || p[1].localeCompare(q[1]); // 04, 04a ... 04z, 04aa, 05: as the render orders them (letters by length, then alphabet)
  const [x, y] = [num(field(a, key)), num(field(b, key))];
  if (x !== null && y !== null && x !== y) return x - y;
  if (x === null && y !== null) return 1;
  if (x !== null && y === null) return -1;
  return a.slug.localeCompare(b.slug); // the renderer's own fallback: slugs are numbered (story-line-007)
};

export interface Rows {
  /** The view's entry itself (a bed lane may name its sound on it). */
  entry?: Row;
  spine: Row[];
  groups?: Row[];
  /** Per lane id, its entries: the children of an `in` lane, the referenced entries of a `placed` or `bed` lane. */
  lanes: Record<string, Row[]>;
  /** Per bed lane with `via`, the entries the spine items name (the scenes). */
  via?: Record<string, Row[]>;
  /** Per band, the entries its field names (the scenes), to title the band. */
  bands?: Record<string, Row[]>;
  /** The Recordings the items and pieces name (`clip.recording`, a lane's `recording`): `recordingRefs`, fetched by slug. */
  recordings?: Row[];
  /** Per lane drawn `per` a reference field, the entries its pieces name (a lane's people), to title and sort its rows. */
  per?: Record<string, Row[]>;
  /** In a view placed by date: per entry type, which of its fields hold a `date` and which a `datetime` (the entry type's field types), and the
   * zone a moment with a zone is read in (the viewer's; UTC when not known). */
  kinds?: Record<string, Record<string, DateKind>>;
  timeZone?: string;
}

export const level = (v: unknown): number | null => {
  const n = num(v);
  return n === null ? null : Math.max(0, Math.min(1, n));
};

/**
 * Lay the view out. Spine rows are sorted by the spine's order field and gathered under their group (chapters in their own order; items
 * whose group is unknown come last, under no title). Each `in` lane's rows are the pieces of the item their `in` field names, timed one after
 * another from the item's lead; each `placed` lane's pieces sit where the item's JSON list puts them. Unknown references are ignored. In a unit
 * other than seconds the defaults are PLAIN_DEFAULTS and an `in` piece with no length of its own spans its item (a post on its day). A view placed
 * by date (`spine.start`) puts each item at its own date instead of after the one before (`datedPlan`); its `start` lanes' pieces at theirs. An item
 * flagged as a cut-in (`spine.cut_in`, in seconds only) lasts only as long as its words and sounds; its picture is laid over the film for its own
 * seconds (`Item.cutIn`) and the picture before it takes in its words (`foldCutIns`).
 */
export function layout(declared: TimelineSpec, rows: Rows): Layout {
  const realTime = unitOf(declared) === "seconds";
  const spec = realTime ? declared : withPlainDefaults(declared);
  const lanes = spec.lanes ?? [];
  const inLanes = lanes.filter((l) => l.in);
  const placedLanes = lanes.filter((l) => l.placed);
  const bedLanes = lanes.filter((l) => l.bed);
  const laneOf = (id: string | undefined) => (id ? placedLanes.find((l) => l.id === id) : undefined);
  const laneRows = (lane: LaneSpec) => [...(rows.lanes[lane.id] ?? [])].filter((r) => !isOff(r, lane)).sort(byOrder(lane.order));
  const bySlug = (lane: LaneSpec) => new Map(laneRows(lane).map((r) => [r.slug, r] as const));
  const recordings = recordingIndex(rows.recordings);
  const plan = realTime ? null : datedPlan(spec, rows, laneRows);
  // A lane entry's piece, its facts read from its Recording first when the lane names one
  const pieceAt: PieceAt = (r, lane, start, at) => {
    const rec = recordingOf(r, lane.recording, lane.audio, recordings);
    const length = pieceSeconds(r, lane, rec);
    return { piece: pieceOf(r, lane, length?.seconds ?? 0, length?.estimated ?? false, start, at, rec), length };
  };

  const items: Item[] = [];
  let clock = 0;
  const groups = plan ? [{ id: null, slug: null, title: "", rows: plan.spine }] : groupRows(spec.spine, rows);
  const out: Group[] = [];
  const said = new Map<string, Piece>(); // every timed piece laid so far, by slug: an overlay comes in at a word of one of them
  const cuts: PictureCut[] = []; // each item's sound and what moves its picture, to cut the pictures from once everything is laid
  const cutSpec = realTime ? cutInSpec(spec.spine) : null; // a cut-in is a picture over the film, which a view in another unit has none of
  const asks: CutInAsk[] = []; // what each cut-in asks for, to place once the pictures are cut
  // A title or end card is an item of its own, so everything laid out after it starts when the render starts it.
  // `atLeast`: the end card is held that long when a sound still rings (the film's last shot waits for it).
  const addCard = (kind: "intro" | "outro", atLeast = 0): boolean => {
    const card = cardOf(spec.spine.cards?.[kind], rows.entry, kind);
    if (!card) return false;
    const seconds = Math.max(card.seconds, atLeast);
    const item: Item = { id: `card:${kind}`, slug: kind, key: "", title: card.label, number: null, text: card.title, picture: null, status: "", start: clock, seconds, onScreen: { start: clock, seconds }, estimated: false, lanes: {}, card: kind };
    items.push(item);
    cuts.push({ start: clock, seconds, firstWord: null, lead: null, anchor: null });
    out.push({ card: kind, id: null, slug: null, title: card.label, start: clock, seconds, items: [item] });
    clock += seconds;
    return true;
  };
  let ringEnd = 0; // where the last sound that rings over the next beats ends on the film: the film's last shot is held until then
  addCard("intro");
  // The pause where a scene ends: after an item whose next item is in another scene. The rows come in the order the render plays them.
  const flat = groups.flatMap((g) => g.rows);
  const nextOf = new Map(flat.map((r, i) => [r.id, flat[i + 1]] as const));
  // Cues on words play in the beat that holds their line now, wherever their row is stored (a line moved to another beat leaves its cue behind).
  const wordCueLane = spec.spine.word_cues ? inLanes.find((l) => l.id === spec.spine.word_cues!.lane) : undefined;
  const beatOfLine = new Map(wordCueLane ? laneRows(wordCueLane).map((r) => [r.slug, str(field(r, wordCueLane.in))] as const) : []);
  const cuesHeld = spec.spine.word_cues ? cuesByHolder(flat.map((r) => ({ slug: r.slug, cues: field(r, spec.spine.word_cues!.field) })), beatOfLine) : new Map<string, StoredCue[]>();
  const rowBySlug = new Map(flat.map((r) => [r.slug, r] as const));
  const pauseSeconds = spec.spine.scene_break && rows.entry ? num(field(rows.entry, spec.spine.scene_break.seconds)) : null;
  const pauseAfter = (row: Row): number => {
    const next = nextOf.get(row.id);
    const field_ = spec.spine.scene_break?.field;
    if (!next || !field_ || pauseSeconds === null || pauseSeconds <= 0) return 0;
    const [here, there] = [str(field(row, field_)).trim(), str(field(next, field_)).trim()];
    return here && there && here !== there ? pauseSeconds : 0;
  };
  for (const g of groups) {
    const made: Item[] = [];
    for (const row of g.rows) {
      const when = plan?.at.get(row.id);
      if (plan && when) clock = placeOf(when.wall, plan.origin, plan.unit);
      const s = secondsOf(row, spec.spine.seconds, rows.entry);
      const item: Item = {
        id: row.id,
        slug: row.slug,
        key: str(field(row, spec.spine.run?.field)),
        title: str(field(row, spec.spine.title)) || row.title,
        number: num(field(row, spec.spine.order)),
        text: str(field(row, spec.spine.text)),
        picture: assetUrl(row, spec.spine.picture, "image/"),
        status: str(field(row, spec.spine.status)),
        start: clock,
        seconds: 0,
        onScreen: { start: clock, seconds: 0 },
        estimated: false,
        lanes: {},
      };
      // Timed pieces run across the `in` lanes in declared order, one after another from the lead (a nudge or dual dialogue moves them).
      const timed: Piece[] = [];
      for (const lane of inLanes) {
        const pieces: Piece[] = [];
        for (const r of laneRows(lane).filter((r) => str(field(r, lane.in)) === row.slug)) {
          const { piece, length } = pieceAt(r, lane, clock + s.lead, null);
          if (length) timed.push(piece);
          pieces.push(piece);
        }
        item.lanes[lane.id] = pieces;
      }
      const placedLines = placeLines(timed, s, clock);
      item.timing = { lead: s.lead, gap: s.gap, tail: s.tail };
      timed.forEach((p, i) => {
        p.start = placedLines.starts[i];
        p.natural = placedLines.naturals[i];
        said.set(p.slug, p);
      });
      let end = clock + s.lead; // a piece with no length sits where the piece before it ends
      for (const lane of inLanes) {
        for (const p of item.lanes[lane.id]) {
          if (timed.includes(p)) end = p.start + p.seconds;
          else p.start = p.natural = end;
        }
      }
      const overlay = overlayOf(row, spec.spine, said);
      const ownHold = num(field(row, spec.spine.seconds?.hold));
      // With nothing before it in its group (the first of the film, of a chapter, after the title card) there is nothing to cut over: an ordinary item.
      const cutting = !!cutSpec && made.length > 0 && flagged(row, cutSpec);
      // An overlay adds no time of its own; its hold keeps it up that long from its word, so only what runs past the item before counts.
      const spoken = timed.length ? itemSeconds(row, timed, spec.spine.seconds, rows.entry, placedLines.spoken ?? undefined) : 0;
      // A clip plays to its end, counted from where the item's sound starts; an item with one has no default hold, only its own (the render's pull).
      const clip = clipOf(row, spec.spine.clip, recordingOf(row, spec.spine.clip?.recording, spec.spine.clip?.field, recordings));
      const held = clip && !timed.length ? (ownHold !== null && ownHold > 0 ? ownHold : 0) : null;
      // A cut-in lasts as long as its words (its hold and its clip are how long its picture is up, which adds no time).
      item.seconds = cutting ? (timed.length ? speechSeconds(timed, s, placedLines.spoken ?? undefined) : 0) : overlay ? Math.max(ownHold !== null && ownHold > 0 ? Math.max(0, overlay.at + ownHold - clock) : 0, spoken) : (held ?? itemSeconds(row, timed, spec.spine.seconds, rows.entry, placedLines.spoken ?? undefined));
      if (clip) {
        if (!cutting) item.seconds = Math.max(item.seconds, clip.seconds);
        item.clip = clip;
      }
      if (overlay) item.overlay = overlay;
      item.pause = pauseAfter(row);
      item.seconds += item.pause;
      item.estimated = timed.some((p) => p.estimated) || clip?.measured === "estimated";
      let reach = 0; // how far into the item its last placed sound runs: the render lets a beat last until that sound has finished (one that rings over the next beats aside)
      for (const lane of placedLanes) {
        const known = bySlug(lane);
        const placed = field(row, lane.placed!.field);
        const pieces: Piece[] = [];
        for (const [index, ref] of (Array.isArray(placed) ? placed : []).entries()) {
          if (typeof ref !== "object" || ref === null) continue;
          const target = known.get(str((ref as Record<string, unknown>)[lane.placed!.ref]));
          if (!target) continue;
          // before its item when negative, reaching back over the one before, as the render plays it; never before the film starts
          const at = Math.max(-clock, num((ref as Record<string, unknown>)[lane.placed!.at]) ?? 0) + 0; // + 0: never -0
          const { piece, length } = pieceAt(target, lane, clock + at, at);
          const own = lane.placed!.volume ? level((ref as Record<string, unknown>)[lane.placed!.volume]) : null;
          if (own !== null) piece.volume = own; // the cue's own loudness replaces the sound's, as in the render
          piece.slot = { item: row.id, field: lane.placed!.field, index, ref: piece.slug };
          pieces.push(piece);
          if (rings(ref as Record<string, unknown>)) {
            piece.ringsFrom = 0; // set to its beat's end once that is known; it plays in full but never makes its beat longer
            continue;
          }
          // A sound with no take yet has a width to show it needs filling in (its text, as a line has), but nothing plays, so it never lengthens its item.
          const plays = !!length && (!length.estimated || !!assetUrl(target, lane.audio, "audio/"));
          reach = Math.max(reach, at + (plays ? length!.seconds : 0));
        }
        item.lanes[lane.id] = pieces;
      }
      reach = Math.max(reach, wordCuesOf(item, cuesHeld.get(row.slug) ?? [], rowBySlug, spec, said, laneOf(spec.spine.word_cues?.sounds), bySlug, clock, pieceAt));
      if (reach > item.seconds - item.pause) item.seconds = reach + item.pause; // the render: max(hold, speech, the end of the last sound) and then the pause
      for (const lane of placedLanes) {
        for (const p of item.lanes[lane.id] ?? []) {
          if (p.ringsFrom === undefined) continue;
          p.ringsFrom = clock + item.seconds;
          if (p.audio && p.seconds > 0) ringEnd = Math.max(ringEnd, p.start + p.seconds); // one with no take plays nothing, so holds nothing
        }
      }
      if (plan && when?.zoned) item.seconds = placeOf(wallEnd(when, item.seconds, plan.unit, plan.timeZone), plan.origin, plan.unit) - clock; // real hours, ending where the clock says
      if (!realTime) spanItem(item, inLanes);
      if (cutting) asks.push({ index: items.length, seconds: positive(ownHold) ?? positive(clip?.seconds) ?? null, soundEnd: item.seconds > item.pause ? clock + item.seconds - item.pause : null, fallback: positive(s.hold) ?? DEFAULT_SECONDS.hold, fade: fadeOf(row, cutSpec!) });
      cuts.push({ start: clock, seconds: item.seconds, firstWord: timed[0] ? timed[0].natural : null, lead: pictureLeadOf(row, spec.spine.seconds, rows.entry), anchor: overlay?.at ?? null });
      clock += item.seconds;
      made.push(item);
      items.push(item);
    }
    out.push({ id: g.id, slug: g.slug, title: g.title, start: 0, seconds: 0, items: made });
  }
  // A cut-in picture still up when the last word is done holds the film as a sound that rings does: where it goes is found from the pictures as cut so far.
  if (asks.length) ringEnd = Math.max(ringEnd, cutInsEnd(laidCutIns(asks, picturesOf(cuts, clock))));
  // The render holds the film's last shot until every sound still ringing has ended (Studio v225): the end card when there is one, else the last
  // beat, whichever beat the sound came from. Its own ring mark then has nothing left to cross.
  if (!addCard("outro", ringEnd - clock) && ringEnd > clock && items.length && !items[items.length - 1].card) {
    const last = items[items.length - 1];
    last.seconds += ringEnd - clock;
    cuts[cuts.length - 1].seconds = last.seconds;
    clock = ringEnd;
    for (const lane of placedLanes) for (const p of last.lanes[lane.id] ?? []) if (p.ringsFrom !== undefined) p.ringsFrom = clock;
  }
  // The pictures are cut from the sound (a picture lead brings one in before its words); the chapters, beds, overlays, marks and bands follow them.
  // Placed by date, each is up for its own stretch: there is no cut to make between items that may be days apart or on top of each other.
  // A cut-in has no turn of its own: the picture before it takes in its words and runs on underneath, and the cut-in is laid over it (`foldCutIns`).
  const pictures = plan ? cuts.map(({ start, seconds }) => ({ start, seconds })) : picturesOf(cuts, clock);
  const cutIns = laidCutIns(asks, pictures);
  foldCutIns(pictures, cutIns).forEach((cut, k) => {
    items[k].onScreen = cut;
    const cutIn = cutIns.get(k);
    if (cutIn) items[k].cutIn = cutIn;
    const clip = items[k].clip;
    if (clip) {
      // It plays from where its picture comes in (the render's `planned.start`), cut with its picture; its sound runs to its end.
      const up = cutIn ?? cut;
      clip.start = up.start;
      clip.shown = Math.min(clip.seconds, up.seconds);
      if (clip.sound) clip.sound.start = clip.sound.natural = up.start;
    }
  });
  for (const g of out) {
    const [first, last] = [g.items[0], g.items[g.items.length - 1]];
    g.start = first?.onScreen.start ?? 0;
    g.seconds = last ? last.onScreen.start + last.onScreen.seconds - g.start : 0;
  }
  const placed = items.map((i) => ({ ...i, start: i.onScreen.start, seconds: i.onScreen.seconds }));
  // What lies over the film changes nothing under it: a cut-in's own ambience, camera and looks are the render's to ignore (the bands only keep its key).
  const shown = cutIns.size ? placed.filter((i) => !i.cutIn) : placed;
  const beds: Record<string, Bed[]> = {};
  for (const lane of bedLanes) beds[lane.id] = bedsOf(lane, shown, rows, clock, bySlug(lane));
  const covers: Record<string, Cover[]> = {};
  for (const lane of lanes.filter((l) => l.cover)) covers[lane.id] = coversOf(lane.cover!, spec, shown, rows, lane.id);
  const marks: Record<string, Mark[]> = {};
  for (const lane of lanes.filter((l) => l.marks)) marks[lane.id] = marksOf(lane.marks!, spec, shown, rows, lane.id);
  const bands: Record<string, Band[]> = {};
  for (const band of spec.spine.bands ?? []) bands[band.id ?? band.field] = bandsOf(band, placed, rows, band.id ?? band.field);
  const laid: Layout = { total: clock, groups: out, items, bands, beds, covers, marks };
  if (plan) placeByDate(laid, plan, lanes, laneRows);
  const perLanes = lanes.filter((l) => l.per);
  if (perLanes.length) laid.per = Object.fromEntries(perLanes.map((l) => [l.id, perRows(l, [...items.flatMap((i) => i.lanes[l.id] ?? []), ...(laid.dates?.lanes[l.id] ?? [])], rows.per?.[l.id] ?? [])]));
  return laid;
}

/** A view placed by date, before it is laid out: each dated item's date, the items in date order, what has no date, and where place 0 is. */
interface DatedPlan {
  unit: DateUnit;
  timeZone: string;
  origin: number;
  /** The wall times the entry's `range` starts and ends at, when it sets them. */
  from: number | null;
  until: number | null;
  /** By row id, the date of every spine item and `start` lane entry that has one. */
  at: Map<string, Moment>;
  spine: Row[];
  undated: DatedLayout["undated"];
}

/** Read the dates of a view placed by date (null for any other view): the items in date order (then their order field), and the origin, from
 * the earliest of them and of the entry's `range.from` (lib/timelineDates.ts dateRange). */
function datedPlan(spec: TimelineSpec, rows: Rows, laneRows: (lane: LaneSpec) => Row[]): DatedPlan | null {
  if (!spec.spine.start) return null;
  const unit = unitOf(spec) as DateUnit;
  const timeZone = rows.timeZone ?? "UTC";
  const read = (row: Row | undefined, type: string, key: string | undefined) => (row && key ? momentOf(field(row, key), rows.kinds?.[type]?.[key], timeZone) : null);
  const at = new Map<string, Moment>();
  const undated: DatedLayout["undated"] = [];
  const note = (row: Row, moment: Moment | null, lane: string | null) => (moment ? at.set(row.id, moment) : undated.push({ id: row.id, slug: row.slug, title: row.title, lane }));
  const ordered = [...rows.spine].sort(byOrder(spec.spine.order));
  for (const row of ordered) note(row, read(row, spec.spine.entry_type, spec.spine.start), null);
  for (const lane of (spec.lanes ?? []).filter((l) => l.start)) for (const row of laneRows(lane)) note(row, read(row, lane.entry_type, lane.start), lane.id);
  const from = read(rows.entry, spec.entry_type, spec.range?.from);
  const to = read(rows.entry, spec.entry_type, spec.range?.to);
  const starts = [...at.values()].map((m) => ({ start: m.wall, end: m.wall }));
  const widen = { from: from?.wall ?? null, to: to && rangeEnd(to) };
  const origin = dateRange(starts, unit, widen)?.origin ?? 0;
  const spine = ordered.filter((r) => at.has(r.id)).sort((a, b) => at.get(a.id)!.wall - at.get(b.id)!.wall); // a stable sort: the order field breaks a tie
  return { unit, timeZone, origin, from: widen.from, until: widen.to, at, spine, undated };
}

/** The rest of a view placed by date, once its items are laid: each `start` lane's pieces at their own dates (for `seconds` of the unit, else
 * one), and the range, from the first start to the last end of all that, widened by the entry's own `range` and rounded out. */
function placeByDate(laid: Layout, plan: DatedPlan, lanes: LaneSpec[], laneRows: (lane: LaneSpec) => Row[]): void {
  const { unit, origin, at } = plan;
  const own: Record<string, Piece[]> = {};
  for (const lane of lanes.filter((l) => l.start)) {
    own[lane.id] = laneRows(lane)
      .filter((r) => at.has(r.id))
      .map((r) => {
        const when = at.get(r.id)!;
        const start = placeOf(when.wall, origin, unit);
        const seconds = placeOf(wallEnd(when, positive(field(r, lane.seconds)) ?? PLAIN_DEFAULTS.hold, unit, plan.timeZone), origin, unit) - start;
        return pieceOf(r, lane, seconds, false, start, null);
      })
      .sort((a, b) => a.start - b.start);
  }
  const spans = [...laid.items, ...Object.values(own).flat()].map((x) => ({ start: wallAt(x.start, origin, unit), end: wallAt(x.start + x.seconds, origin, unit) }));
  const range = dateRange(spans, unit, { from: plan.from, to: plan.until }); // the same starts as the plan's, so the same origin
  laid.total = range ? placeOf(range.end, origin, unit) : 0;
  laid.dates = { origin, zoned: [...at.values()].some((m) => m.zoned), undated: plan.undated, lanes: own };
}

/**
 * The rows of a lane drawn `per` a field: one for each value its pieces hold, titled by the entry a reference names (`named`, by slug), else by
 * the value; sorted by the named entry's `per_order` field, then by title, with the row of the pieces that hold none last ("No assignee").
 * At most MAX_PER_ROWS; the rest are counted.
 */
export function perRows(lane: LaneSpec, pieces: readonly Piece[], named: readonly Row[]): PerRows {
  const bySlug = new Map(named.map((r) => [r.slug, r] as const));
  const keys = [...new Set(pieces.map((p) => p.per ?? ""))];
  const rowsOf = keys
    .filter((k) => k !== "")
    .map((key) => {
      const ref = bySlug.get(key);
      return { key, title: ref?.title || key, id: ref?.id ?? null, order: ref ? field(ref, lane.per_order) : undefined };
    })
    .sort((a, b) => {
      const [x, y] = [num(a.order), num(b.order)];
      if (x !== null && y !== null && x !== y) return x - y;
      if ((x === null) !== (y === null)) return x === null ? 1 : -1;
      return a.title.localeCompare(b.title, undefined, { numeric: true, sensitivity: "base" });
    })
    .map(({ key, title, id }) => ({ key, title, id }));
  if (keys.includes("")) rowsOf.push({ key: "", title: `No ${(lane.per ?? "").replace(/[-_]+/g, " ")}`, id: null });
  return { rows: rowsOf.slice(0, MAX_PER_ROWS), hidden: Math.max(0, rowsOf.length - MAX_PER_ROWS) };
}

/** The view with PLAIN_DEFAULTS under its own: a plan's items hold one unit and its lanes have no speech pauses unless it says so. */
function withPlainDefaults(spec: TimelineSpec): TimelineSpec {
  const seconds = spec.spine.seconds;
  return { ...spec, spine: { ...spec.spine, seconds: { ...seconds, defaults: { ...PLAIN_DEFAULTS, ...seconds?.defaults } } } };
}

/** In a unit other than seconds, an `in` piece with no length of its own belongs to the whole item (a post on its day, a speaker for the whole
 * session): it spans it, instead of a sliver at its start. */
function spanItem(item: Item, inLanes: LaneSpec[]): void {
  for (const lane of inLanes) {
    for (const p of item.lanes[lane.id] ?? []) {
      if (p.seconds > 0) continue;
      p.start = p.natural = item.start;
      p.seconds = item.seconds;
      p.spans = true;
    }
  }
}
