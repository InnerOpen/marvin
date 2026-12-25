// `spine.cut_in` is inert until a view names it: with the key absent, `layout` gives what it gave before cut-ins existed, to the last digit, on
// thousands of random stories (and with the key present but no beat flagged, or the field present in the rows and not named by the view).
//
// `layoutBefore` below is the seconds half of `layout` as it stood at develop fd8d9976 (lib/timelineLayout.ts, types stripped; the dated plan and
// the plain defaults, which only a view in another unit reaches, are left out: `timelinePinned` and `timelineDated` hold those). It is the copy to
// compare with and is kept here only; the helpers it calls are the library's own.
import assert from "node:assert/strict";
import { test } from "node:test";
import { cuesByHolder } from "./cueHomes.ts";
import {
  assetUrl,
  bandsOf,
  bedsOf,
  byOrder,
  cardOf,
  clipOf,
  coversOf,
  field,
  groupRows,
  isOff,
  itemSeconds,
  layout,
  level,
  marksOf,
  num,
  overlayOf,
  pictureLeadOf,
  picturesOf,
  pieceOf,
  pieceSeconds,
  placeLines,
  recordingIndex,
  recordingOf,
  rings,
  secondsOf,
  str,
  perRows,
  wordCuesOf,
} from "./timeline.ts";

function layoutBefore(declared, rows) {
  const spec = declared;
  const lanes = spec.lanes ?? [];
  const inLanes = lanes.filter((l) => l.in);
  const placedLanes = lanes.filter((l) => l.placed);
  const bedLanes = lanes.filter((l) => l.bed);
  const laneOf = (id) => (id ? placedLanes.find((l) => l.id === id) : undefined);
  const laneRows = (lane) => [...(rows.lanes[lane.id] ?? [])].filter((r) => !isOff(r, lane)).sort(byOrder(lane.order));
  const bySlug = (lane) => new Map(laneRows(lane).map((r) => [r.slug, r]));
  const recordings = recordingIndex(rows.recordings);
  // A lane entry's piece, its facts read from its Recording first when the lane names one
  const pieceAt = (r, lane, start, at) => {
    const rec = recordingOf(r, lane.recording, lane.audio, recordings);
    const length = pieceSeconds(r, lane, rec);
    return { piece: pieceOf(r, lane, length?.seconds ?? 0, length?.estimated ?? false, start, at, rec), length };
  };

  const items = [];
  let clock = 0;
  const groups = groupRows(spec.spine, rows);
  const out = [];
  const said = new Map(); // every timed piece laid so far, by slug: an overlay comes in at a word of one of them
  const cuts = []; // each item's sound and what moves its picture, to cut the pictures from once everything is laid
  // A title or end card is an item of its own, so everything laid out after it starts when the render starts it.
  // `atLeast`: the end card is held that long when a sound still rings (the film's last shot waits for it).
  const addCard = (kind, atLeast = 0) => {
    const card = cardOf(spec.spine.cards?.[kind], rows.entry, kind);
    if (!card) return false;
    const seconds = Math.max(card.seconds, atLeast);
    const item = {
      id: `card:${kind}`,
      slug: kind,
      key: "",
      title: card.label,
      number: null,
      text: card.title,
      picture: null,
      status: "",
      start: clock,
      seconds,
      onScreen: { start: clock, seconds },
      estimated: false,
      lanes: {},
      card: kind,
    };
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
  const nextOf = new Map(flat.map((r, i) => [r.id, flat[i + 1]]));
  // Cues on words play in the beat that holds their line now, wherever their row is stored (a line moved to another beat leaves its cue behind).
  const wordCueLane = spec.spine.word_cues ? inLanes.find((l) => l.id === spec.spine.word_cues.lane) : undefined;
  const beatOfLine = new Map(
    wordCueLane ? laneRows(wordCueLane).map((r) => [r.slug, str(field(r, wordCueLane.in))]) : [],
  );
  const cuesHeld = spec.spine.word_cues
    ? cuesByHolder(
        flat.map((r) => ({ slug: r.slug, cues: field(r, spec.spine.word_cues.field) })),
        beatOfLine,
      )
    : new Map();
  const rowBySlug = new Map(flat.map((r) => [r.slug, r]));
  const pauseSeconds =
    spec.spine.scene_break && rows.entry ? num(field(rows.entry, spec.spine.scene_break.seconds)) : null;
  const pauseAfter = (row) => {
    const next = nextOf.get(row.id);
    const field_ = spec.spine.scene_break?.field;
    if (!next || !field_ || pauseSeconds === null || pauseSeconds <= 0) return 0;
    const [here, there] = [str(field(row, field_)).trim(), str(field(next, field_)).trim()];
    return here && there && here !== there ? pauseSeconds : 0;
  };
  for (const g of groups) {
    const made = [];
    for (const row of g.rows) {
      const s = secondsOf(row, spec.spine.seconds, rows.entry);
      const item = {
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
      const timed = [];
      for (const lane of inLanes) {
        const pieces = [];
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
      // An overlay adds no time of its own; its hold keeps it up that long from its word, so only what runs past the item before counts.
      const spoken = timed.length
        ? itemSeconds(row, timed, spec.spine.seconds, rows.entry, placedLines.spoken ?? undefined)
        : 0;
      // A clip plays to its end, counted from where the item's sound starts; an item with one has no default hold, only its own (the render's pull).
      const clip = clipOf(
        row,
        spec.spine.clip,
        recordingOf(row, spec.spine.clip?.recording, spec.spine.clip?.field, recordings),
      );
      const held = clip && !timed.length ? (ownHold !== null && ownHold > 0 ? ownHold : 0) : null;
      item.seconds = overlay
        ? Math.max(ownHold !== null && ownHold > 0 ? Math.max(0, overlay.at + ownHold - clock) : 0, spoken)
        : (held ?? itemSeconds(row, timed, spec.spine.seconds, rows.entry, placedLines.spoken ?? undefined));
      if (clip) {
        item.seconds = Math.max(item.seconds, clip.seconds);
        item.clip = clip;
      }
      if (overlay) item.overlay = overlay;
      item.pause = pauseAfter(row);
      item.seconds += item.pause;
      item.estimated = timed.some((p) => p.estimated) || clip?.measured === "estimated";
      let reach = 0; // how far into the item its last placed sound runs: the render lets a beat last until that sound has finished (one that rings over the next beats aside)
      for (const lane of placedLanes) {
        const known = bySlug(lane);
        const placed = field(row, lane.placed.field);
        const pieces = [];
        for (const [index, ref] of (Array.isArray(placed) ? placed : []).entries()) {
          if (typeof ref !== "object" || ref === null) continue;
          const target = known.get(str(ref[lane.placed.ref]));
          if (!target) continue;
          // before its item when negative, reaching back over the one before, as the render plays it; never before the film starts
          const at = Math.max(-clock, num(ref[lane.placed.at]) ?? 0) + 0; // + 0: never -0
          const { piece, length } = pieceAt(target, lane, clock + at, at);
          const own = lane.placed.volume ? level(ref[lane.placed.volume]) : null;
          if (own !== null) piece.volume = own; // the cue's own loudness replaces the sound's, as in the render
          piece.slot = { item: row.id, field: lane.placed.field, index, ref: piece.slug };
          pieces.push(piece);
          if (rings(ref)) {
            piece.ringsFrom = 0; // set to its beat's end once that is known; it plays in full but never makes its beat longer
            continue;
          }
          // A sound with no take yet has a width to show it needs filling in (its text, as a line has), but nothing plays, so it never lengthens its item.
          const plays = !!length && (!length.estimated || !!assetUrl(target, lane.audio, "audio/"));
          reach = Math.max(reach, at + (plays ? length.seconds : 0));
        }
        item.lanes[lane.id] = pieces;
      }
      reach = Math.max(
        reach,
        wordCuesOf(
          item,
          cuesHeld.get(row.slug) ?? [],
          rowBySlug,
          spec,
          said,
          laneOf(spec.spine.word_cues?.sounds),
          bySlug,
          clock,
          pieceAt,
        ),
      );
      if (reach > item.seconds - item.pause) item.seconds = reach + item.pause; // the render: max(hold, speech, the end of the last sound) and then the pause
      for (const lane of placedLanes) {
        for (const p of item.lanes[lane.id] ?? []) {
          if (p.ringsFrom === undefined) continue;
          p.ringsFrom = clock + item.seconds;
          if (p.audio && p.seconds > 0) ringEnd = Math.max(ringEnd, p.start + p.seconds); // one with no take plays nothing, so holds nothing
        }
      }
      cuts.push({
        start: clock,
        seconds: item.seconds,
        firstWord: timed[0] ? timed[0].natural : null,
        lead: pictureLeadOf(row, spec.spine.seconds, rows.entry),
        anchor: overlay?.at ?? null,
      });
      clock += item.seconds;
      made.push(item);
      items.push(item);
    }
    out.push({ id: g.id, slug: g.slug, title: g.title, start: 0, seconds: 0, items: made });
  }
  // The render holds the film's last shot until every sound still ringing has ended (Studio v225): the end card when there is one, else the last
  // beat, whichever beat the sound came from. Its own ring mark then has nothing left to cross.
  if (!addCard("outro", ringEnd - clock) && ringEnd > clock && items.length && !items[items.length - 1].card) {
    const last = items[items.length - 1];
    last.seconds += ringEnd - clock;
    cuts[cuts.length - 1].seconds = last.seconds;
    clock = ringEnd;
    for (const lane of placedLanes)
      for (const p of last.lanes[lane.id] ?? []) if (p.ringsFrom !== undefined) p.ringsFrom = clock;
  }
  // The pictures are cut from the sound (a picture lead brings one in before its words); the chapters, beds, overlays, marks and bands follow them.
  // Placed by date, each is up for its own stretch: there is no cut to make between items that may be days apart or on top of each other.
  picturesOf(cuts, clock).forEach((cut, k) => {
    items[k].onScreen = cut;
    const clip = items[k].clip;
    if (clip) {
      // It plays from where its picture comes in (the render's `planned.start`), cut with its picture; its sound runs to its end.
      clip.start = cut.start;
      clip.shown = Math.min(clip.seconds, cut.seconds);
      if (clip.sound) clip.sound.start = clip.sound.natural = cut.start;
    }
  });
  for (const g of out) {
    const [first, last] = [g.items[0], g.items[g.items.length - 1]];
    g.start = first?.onScreen.start ?? 0;
    g.seconds = last ? last.onScreen.start + last.onScreen.seconds - g.start : 0;
  }
  const shown = items.map((i) => ({ ...i, start: i.onScreen.start, seconds: i.onScreen.seconds }));
  const beds = {};
  for (const lane of bedLanes) beds[lane.id] = bedsOf(lane, shown, rows, clock, bySlug(lane));
  const covers = {};
  for (const lane of lanes.filter((l) => l.cover)) covers[lane.id] = coversOf(lane.cover, spec, shown, rows, lane.id);
  const marks = {};
  for (const lane of lanes.filter((l) => l.marks)) marks[lane.id] = marksOf(lane.marks, spec, shown, rows, lane.id);
  const bands = {};
  for (const band of spec.spine.bands ?? [])
    bands[band.id ?? band.field] = bandsOf(band, shown, rows, band.id ?? band.field);
  const laid = { total: clock, groups: out, items, bands, beds, covers, marks };
  const perLanes = lanes.filter((l) => l.per);
  if (perLanes.length)
    laid.per = Object.fromEntries(
      perLanes.map((l) => [
        l.id,
        perRows(
          l,
          [...items.flatMap((i) => i.lanes[l.id] ?? []), ...(laid.dates?.lanes[l.id] ?? [])],
          rows.per?.[l.id] ?? [],
        ),
      ]),
    );
  return laid;
}

// ---------------------------------------------------------------------------------------------------------------------------------------------
// Random stories, as a package like Studio's makes them: every feature the layout reads, switched on and off by chance. Seeded, so a failure
// names the story that failed.

function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const row = (slug, data, assets) => ({
  id: `id-${slug}`,
  slug,
  title: slug,
  dataJson: data,
  ...(assets ? { assets } : {}),
});
const take = (words) => ({
  role: "audio",
  publicUrl: "https://cdn/x.mp3",
  mimeType: "audio/mpeg",
  ...(words ? { metadataJson: { words } } : {}),
});

const baseSpine = {
  entry_type: "beat",
  of: "story",
  order: "number",
  picture: "still",
  text: "picture",
  status: "status",
  seconds: {
    hold: "hold_seconds",
    lead: "lead_seconds",
    gap: "gap_seconds",
    tail: "tail_seconds",
    picture_lead: "picture_lead",
    defaults: { hold: 4, lead: 0.3, gap: 0.25, tail: 0.35 },
    entry: { lead: "line_lead", gap: "line_gap", tail: "line_tail", hold: "line_hold", picture_lead: "picture_lead" },
  },
};
const lanes = [
  {
    id: "lines",
    title: "Lines",
    entry_type: "speech-line",
    of: "story",
    in: "beat",
    order: "number",
    text: "text",
    who: "speaker",
    audio: "audio",
    seconds: "duration_seconds",
    estimate_from: "text",
    nudge: "nudge",
    simultaneous: "simultaneous",
    words: "words",
    off: "off",
  },
  {
    id: "sounds",
    title: "Sounds",
    entry_type: "sound",
    placed: { field: "sounds", ref: "sound", at: "at", volume: "volume" },
    audio: "audio",
    seconds: "duration_seconds",
    volume: "volume",
  },
  {
    id: "music",
    title: "Music",
    entry_type: "sound",
    bed: { field: "music", item_volume: "music_volume", default_volume: 0.12 },
    audio: "audio",
    seconds: "duration_seconds",
    loop: "loop",
    volume: "volume",
  },
  {
    id: "ambience",
    title: "Ambience",
    entry_type: "sound",
    bed: {
      field: "ambience",
      via: "scene",
      entry_type: "scene",
      item_field: "own_ambience",
      item_heard: "heard",
      volume: "level",
    },
    audio: "audio",
    seconds: "duration_seconds",
    loop: "loop",
    volume: "volume",
  },
  { id: "camera", title: "Camera", entry_type: "beat", marks: { field: "camera", via: "scene", entry_type: "scene" } },
  { id: "cover", title: "Cover", entry_type: "beat", cover: { field: "overlay", via: "scene", entry_type: "scene" } },
];

/** One random story: its view and its rows. `extra` is added to every beat (fields a view that does not name them must ignore). */
function story(seed, extra = () => ({}), spineExtra = {}) {
  const r = rng(seed);
  const chance = (p) => r() < p;
  const pick = (xs) => xs[Math.floor(r() * xs.length)];
  const between = (a, b) => Math.round((a + r() * (b - a)) * 100) / 100;
  const on = {
    groups: chance(0.6),
    cards: chance(0.5),
    breaks: chance(0.5),
    bands: chance(0.6),
    cues: chance(0.6),
    clips: chance(0.5),
    during: chance(0.5),
    look: chance(0.5),
  };
  const spine = {
    ...baseSpine,
    ...spineExtra,
    ...(on.groups ? { group: { entry_type: "chapter", field: "chapter", order: "number" } } : {}),
    ...(on.cards
      ? {
          cards: {
            intro: { title: "intro_title", default_seconds: 2 },
            outro: { title: "outro_title", seconds: "outro_seconds" },
          },
        }
      : {}),
    ...(on.breaks ? { scene_break: { field: "scene", seconds: "scene_pause" } } : {}),
    ...(on.bands ? { bands: [{ entry_type: "scene", field: "scene", run: true }] } : {}),
    ...(on.cues ? { word_cues: { field: "cues", lane: "lines", sounds: "sounds" } } : {}),
    ...(on.clips
      ? {
          clip: {
            field: "clip",
            lane: "lines",
            seconds: "clip_seconds",
            start: "clip_start",
            end: "clip_end",
            corner: "clip_corner",
          },
        }
      : {}),
    ...(on.during ? { starts_during: "starts_during" } : {}),
  };
  const spec = { kind: "timeline", title: "Timeline", entry_type: "story", spine, lanes };
  const library = ["rain", "click", "bang", "tavern", "theme"].map((s) =>
    row(
      s,
      { duration_seconds: between(0.5, 14), loop: chance(0.5), volume: chance(0.3) ? between(0.2, 1) : undefined },
      chance(0.9) ? [take()] : [],
    ),
  );
  const scenes = ["hall", "street", "cellar"].map((s) =>
    row(s, {
      ambience: pick(["rain", "tavern", "", "missing"]),
      level: chance(0.4) ? between(0, 1) : undefined,
      camera: chance(0.4) ? "push-in" : "",
      overlay: "",
    }),
  );
  const entry = row("s", {
    ...(chance(0.3) ? { line_lead: between(0, 1), line_gap: between(0, 1), line_tail: between(0, 1) } : {}),
    ...(chance(0.2) ? { line_hold: between(0.5, 6) } : {}),
    ...(chance(0.3) ? { picture_lead: between(0, 2) } : {}),
    ...(on.cards
      ? { intro_title: chance(0.8) ? "Once" : "", outro_title: chance(0.8) ? "End" : "", outro_seconds: between(1, 5) }
      : {}),
    ...(on.breaks ? { scene_pause: between(0, 2) } : {}),
    music: chance(0.5) ? "theme" : "",
  });
  const chapters = ["c1", "c2", "c3"].map((c, i) => row(c, { number: i + 1 }));
  const beats = [];
  const linesOut = [];
  const said = []; // every line laid so far: an overlay and a cue sit on one of them
  const count = Math.floor(r() * 9); // none to eight
  for (let n = 1; n <= count; n++) {
    const slug = `b${n}`;
    const data = { story: "s", number: chance(0.1) ? `${n}a` : n };
    if (on.groups) data.chapter = pick(["c1", "c1", "c2", "c2", "c3", "nope", ""]);
    if (chance(0.7)) data.scene = pick(["hall", "street", "cellar", "unknown"]);
    if (chance(0.35)) data.hold_seconds = pick([0, between(0.3, 9)]);
    if (chance(0.15)) data.lead_seconds = between(0, 1);
    if (chance(0.15)) data.gap_seconds = between(0, 1);
    if (chance(0.15)) data.tail_seconds = between(0, 1);
    if (chance(0.3)) data.picture_lead = pick([0, between(0, 3)]);
    if (chance(0.2)) data.music_volume = pick([0, between(0, 1)]);
    if (chance(0.2)) data.own_ambience = pick(["rain", "tavern", "click"]);
    if (chance(0.1)) data.heard = pick(["muffled", "clear"]);
    if (chance(0.2)) data.camera = "pan";
    if (chance(0.3)) data.status = pick(["made", "approved", "idea"]);
    if (chance(0.4)) data.picture = "A scene.";
    if (chance(0.3))
      data.sounds = Array.from({ length: 1 + Math.floor(r() * 2) }, () => ({
        sound: pick(["rain", "click", "bang", "ghost"]),
        at: pick([0, between(-2, 6)]),
        ...(chance(0.3) ? { ring: true } : {}),
        ...(chance(0.2) ? { volume: between(0, 1) } : {}),
      }));
    const mine = [];
    for (let k = Math.floor(r() * 4); k > 0; k--) {
      const lineSlug = `l${linesOut.length + 1}`;
      const words = chance(0.5)
        ? Array.from({ length: 4 }, (_, w) => ({ text: `w${w}`, start: w * 0.4, end: w * 0.4 + 0.3 }))
        : null;
      const seconds = between(0.4, 5);
      const line = row(
        lineSlug,
        {
          story: "s",
          beat: slug,
          number: linesOut.length + 1,
          text: "one two three four",
          ...(chance(0.85) ? { duration_seconds: seconds } : {}),
          ...(chance(0.1) ? { nudge: between(-1.5, 1.5) } : {}),
          ...(chance(0.08) ? { simultaneous: true } : {}),
          ...(chance(0.05) ? { off: true } : {}),
        },
        chance(0.9) ? [take(words)] : [],
      );
      mine.push(line);
      linesOut.push(line);
    }
    if (on.during && said.length && chance(0.3)) data.starts_during = { line: pick(said), word: Math.floor(r() * 4) };
    if (on.cues && said.length && chance(0.3))
      data.cues = [
        {
          line: pick(said),
          word: Math.floor(r() * 4),
          ...(chance(0.6) ? { sound: pick(["bang", "click"]), ...(chance(0.3) ? { ring: true } : {}) } : {}),
          ...(chance(0.3) ? { camera: { kind: "punch" } } : {}),
          ...(chance(0.2) ? { mix: { kind: "dead-air", seconds: 1 } } : {}),
          ...(chance(0.2) ? { nudge: between(-0.5, 0.5) } : {}),
        },
      ];
    if (on.clips && chance(0.25))
      Object.assign(data, {
        clip: "clip-asset",
        ...(chance(0.5) ? { clip_seconds: between(1, 9) } : {}),
        ...(chance(0.2) ? { clip_start: between(0, 1) } : {}),
        ...(chance(0.2) ? { clip_end: between(1, 4) } : {}),
        clip_corner: "top-left",
      });
    for (const l of mine) said.push(l.slug);
    const assets = [];
    if (chance(0.4))
      assets.push({ id: "still-asset", role: "still", publicUrl: "https://cdn/s.png", mimeType: "image/png" });
    if (data.clip)
      assets.push({
        id: "clip-asset",
        role: "clip",
        publicUrl: "https://cdn/c.mp4",
        mimeType: "video/mp4",
        name: "c.mp4",
      });
    beats.push(row(slug, { ...data, ...extra(r, slug) }, assets));
  }
  return {
    spec,
    rows: {
      entry,
      spine: beats,
      groups: chapters,
      lanes: { lines: linesOut, sounds: library, music: library, ambience: library, camera: [], cover: [] },
      via: { ambience: scenes },
      bands: { scene: scenes },
    },
  };
}

const STORIES = 2000;

test(`inert: ${STORIES} random stories lay out as they did before cut-ins, with the key absent`, () => {
  // what the stories reach, so the proof is about something: each of these is a thing the layout does that a cut-in could disturb
  const reached = { items: 0, cards: 0, overlays: 0, clips: 0, pictureMoved: 0, ringing: 0, cues: 0, pauses: 0, beds: 0, marks: 0, chapters: 0, bands: 0, nudged: 0 };
  for (let seed = 1; seed <= STORIES; seed++) {
    const { spec, rows } = story(seed);
    const [before, after] = [layoutBefore(spec, rows), layout(spec, rows)];
    assert.deepStrictEqual(after, before, `story ${seed}`);
    const beats = after.items.filter((i) => !i.card);
    reached.items += after.items.length;
    reached.cards += after.items.length - beats.length;
    reached.overlays += beats.filter((i) => i.overlay).length;
    reached.clips += beats.filter((i) => i.clip).length;
    reached.pictureMoved += beats.filter((i) => Math.abs(i.onScreen.start - i.start) > 1e-9).length;
    reached.ringing += beats.flatMap((i) => i.lanes.sounds ?? []).filter((p) => p.ringsFrom !== undefined).length;
    reached.cues += beats.reduce((n, i) => n + (i.cues?.length ?? 0), 0);
    reached.pauses += beats.filter((i) => i.pause).length;
    reached.beds += Object.values(after.beds).flat().length;
    reached.marks += Object.values(after.marks).flat().length;
    reached.chapters += after.groups.filter((g) => g.id).length;
    reached.bands += Object.values(after.bands).flat().length;
    reached.nudged += beats.flatMap((i) => i.lanes.lines ?? []).filter((p) => p.nudge || p.together).length;
  }
  for (const [what, n] of Object.entries(reached)) assert.ok(n >= 100, `the random stories reach ${what} only ${n} times`);
});

test("inert: a beat that carries cut_in and transition fields, in a view that does not name them, is laid as before", () => {
  const flagged = () => ({ cut_in: true, transition: "fade", transition_seconds: 0.5 });
  for (let seed = 1; seed <= STORIES; seed++) {
    const { spec, rows } = story(seed, flagged);
    const plain = story(seed);
    assert.deepStrictEqual(layout(spec, rows), layoutBefore(spec, rows), `story ${seed}`);
    // and it is the very layout the unflagged story gets (the fields are only data)
    assert.deepStrictEqual(layout(spec, rows).total, layout(plain.spec, plain.rows).total, `story ${seed} total`);
  }
});

test("inert: a view that names spine.cut_in lays out as before while no beat is flagged (the migration: nothing imported earlier changes)", () => {
  const unflagged = [
    () => ({}),
    () => ({ cut_in: false }),
    () => ({ cut_in: "" }),
    () => ({ cut_in: null }),
    () => ({ cut_in: "false", transition: "fade" }),
    () => ({ cut_in: 0 }),
  ];
  for (const named of [
    "cut_in",
    { field: "cut_in" },
    { field: "cut_in", transition: "transition", transition_seconds: "transition_seconds" },
  ]) {
    for (let seed = 1; seed <= STORIES / 2; seed++) {
      const { spec, rows } = story(seed, unflagged[seed % unflagged.length], { cut_in: named });
      assert.deepStrictEqual(
        layout(spec, rows),
        layoutBefore({ ...spec, spine: { ...spec.spine, cut_in: undefined } }, rows),
        `story ${seed} (${JSON.stringify(named)})`,
      );
    }
  }
});

test("inert: a view in another unit ignores spine.cut_in, flagged beats and all", () => {
  for (let seed = 1; seed <= 200; seed++) {
    const r = rng(seed);
    const beats = Array.from({ length: 1 + Math.floor(r() * 6) }, (_, i) =>
      row(`b${i + 1}`, { story: "s", number: i + 1, hold_seconds: 1 + Math.floor(r() * 5), cut_in: r() < 0.5 }),
    );
    const view = (cut_in) => ({
      kind: "timeline",
      title: "Plan",
      entry_type: "story",
      unit: "minutes",
      spine: {
        entry_type: "beat",
        of: "story",
        order: "number",
        seconds: { hold: "hold_seconds" },
        ...(cut_in ? { cut_in } : {}),
      },
    });
    const [named, plain] = [
      layout(view("cut_in"), { entry: row("s", {}), spine: beats, lanes: {} }),
      layout(view(null), { entry: row("s", {}), spine: beats, lanes: {} }),
    ];
    assert.deepStrictEqual(named, plain, `plan ${seed}`);
    assert.ok(named.items.every((i) => !i.cutIn));
  }
});

test("cut-ins at random: nothing breaks, the pictures still make one run, and every cut-in is over the film while it is up", () => {
  const flags = (r) => ({ cut_in: r() < 0.4, ...(r() < 0.5 ? { transition: r() < 0.7 ? "fade" : "dissolve" } : {}), ...(r() < 0.3 ? { transition_seconds: Math.round(r() * 200) / 100 } : {}) });
  let cutIns = 0;
  let joined = 0;
  let waited = 0;
  for (let seed = 1; seed <= STORIES; seed++) {
    const { spec, rows } = story(seed, flags, { cut_in: { field: "cut_in", transition: "transition", transition_seconds: "transition_seconds" } });
    const laid = layout(spec, rows);
    const found = laid.items.filter((i) => i.cutIn);
    const run = laid.items.filter((i) => !i.cutIn);
    const label = `story ${seed}`;
    for (const i of laid.items) {
      for (const n of [i.start, i.seconds, i.onScreen.start, i.onScreen.seconds, i.cutIn?.start ?? 0, i.cutIn?.seconds ?? 0, i.cutIn?.fade ?? 0]) assert.ok(Number.isFinite(n), `${label}: a number is ${n}`);
      assert.ok(i.onScreen.seconds >= -1e-9, `${label}: ${i.slug} has a picture of ${i.onScreen.seconds} s`);
    }
    // the pictures that are not cut-ins make one run, from 0 to the end of the film
    run.forEach((i, k) => {
      const next = run[k + 1];
      assert.ok(Math.abs(i.onScreen.start + i.onScreen.seconds - (next ? next.onScreen.start : laid.total)) < 1e-6, `${label}: ${i.slug} runs to ${i.onScreen.start + i.onScreen.seconds}, not to the next picture`);
    });
    if (run.length) assert.ok(Math.abs(run[0].onScreen.start) < 1e-9, `${label}: the first picture starts at 0`);
    for (const g of laid.groups) assert.ok(!g.items[0]?.cutIn, `${label}: a group opens on a cut-in`);
    for (const c of found) {
      assert.equal(c.onScreen.seconds, 0, `${label}: a cut-in has no turn of its own`);
      assert.ok(c.cutIn.start >= -1e-9 && c.cutIn.seconds >= 0 && (c.cutIn.joined || c.cutIn.fade * 2 <= c.cutIn.seconds + 1e-9), `${label}: ${JSON.stringify(c.cutIn)}`);
      assert.ok(c.cutIn.start + c.cutIn.seconds <= laid.total + 1e-6, `${label}: a cut-in is still up after the film ends`);
      assert.ok(c.start + c.seconds <= laid.total + 1e-6, `${label}: its words end after the film`);
    }
    const last = found.map((c) => c.cutIn).filter((c) => !c.joined).reduce((end, c) => Math.max(end, c.start + c.seconds), 0);
    assert.ok(laid.total >= last - 1e-6, `${label}: the film ends before a cut-in does`);
    cutIns += found.length;
    joined += found.filter((c) => c.cutIn.joined).length;
    waited += found.filter((c) => Math.abs(c.cutIn.start + c.cutIn.seconds - laid.total) < 1e-6).length;
  }
  for (const [what, n] of Object.entries({ cutIns, joined, waited })) assert.ok(n >= 100, `the random stories reach ${what} only ${n} times`);
});
