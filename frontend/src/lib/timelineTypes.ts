// A `timeline` view's definition, the rows it is laid out from, and what the layout hands the page to draw.

import type { Effect } from "./cueKinds.ts";
import type { Mark } from "./timelineParts.ts";
import type { TimeUnit } from "./timelineRead.ts";
import type { SidebarSpec } from "./viewLinks.ts";
import type { PickerSpec } from "./viewPicker.ts";

export interface SecondsSpec {
  hold?: string;
  lead?: string;
  gap?: string;
  tail?: string;
  /** A field on each item: how many seconds before its first word its picture comes in (a silent item's, before it starts), over the end of the
   * item before, while the sound stays where it is. Empty: the picture comes where the item's sound starts; 0: at its first word. */
  picture_lead?: string;
  defaults?: Partial<Record<"hold" | "lead" | "gap" | "tail", number>>;
  /** Fields on the view's entry (a story's `line_lead`...) that set these for every item that does not set its own: the item's field wins, then
   * the entry's, then `defaults`. As the render reads them (ScreenplayStudio marvin_pull: timing_of). */
  entry?: Partial<Record<"hold" | "lead" | "gap" | "tail" | "picture_lead", string>>;
}

export interface SpineSpec {
  entry_type: string;
  of: string;
  order?: string;
  group?: { entry_type: string; field: string; order?: string };
  picture?: string;
  text?: string;
  status?: string;
  title?: string;
  seconds?: SecondsSpec;
  /** A title card before the beats and an end card after them, from fields on the view's entry (a story's `intro_title`...). A card exists when
   * its `title` field has text, lasts the `seconds` field (else `default_seconds`) and is laid out as a real item, so every beat after it starts
   * when the render starts it. These must match what the render does (ScreenplayStudio render: pull `cards_of`). */
  cards?: { intro?: CardSpec; outro?: CardSpec };
  /** A pause where a scene ends: after an item whose next item holds a different value in `field` (both non-empty) the render adds the entry's
   * `seconds` field (when above 0) of quiet. Must match the render (ScreenplayStudio render: pull `scene_breaks`). */
  scene_break?: { field: string; seconds: string };
  /** Extra bands over the strip, each wrapping the consecutive items that share a value in `field` (the beats of one scene), titled by the
   * entry of `entry_type` that value names. They do not reorder anything. `run` puts a button on each strip that runs `run` (below) for
   * every item holding that value; `assign` lets the selected items be put in one (lib/timelineBands). */
  bands?: { id?: string; entry_type: string; field: string; title?: string; run?: boolean; assign?: boolean }[];
  /** A button on each item that runs a workflow for just that item (a quick draft of one beat): `entry` is the workflow input that gets the
   * entry's slug, `item` the input that gets this item's `field` value, `inputs` fixed values. */
  run?: { workflow: string; entry: string; item: string; field: string; label?: string; inputs?: Record<string, string | number | boolean> };
  /** Keep and Redo buttons on the items whose status is one of `ready`: they write `keep` or `redo` into the item's status field. */
  review?: { ready: string[]; keep: string; redo: string };
  /** A field on each item holding `{line, word}`: the item is an overlay whose picture comes in at that word of a piece laid before it (a line of
   * the beat before), at the start of the word after `word` words, and adds no time of its own; its own hold keeps it up that long from the word.
   * Must match the render (ScreenplayStudio render: manifest `starts_during`). */
  starts_during?: string;
  /**
   * A boolean field on each item (or `{field, transition?, transition_seconds?}`, below): the item's picture is a cut-in, laid over the film for the
   * item's own `hold` seconds (else until its sound ends; a silent one, the default hold) instead of taking a turn of its own. The item lasts only
   * as long as its words and sounds (and the scene's pause), the picture before it runs on underneath and shows again when the cut-in goes, and
   * the film waits for one that outlasts its last word, as for a sound that rings. With nothing before it in its group (the first item of the
   * film, of a chapter, or after the title card) there is nothing to cut over and it is an ordinary item. Only in seconds. Must match the render
   * (ScreenplayStudio render: manifest `plan`, cut-ins).
   */
  cut_in?: string | CutInSpec;
  /** A JSON list on each item of cues on words (`[{line, word, sound?, volume?, ring?, camera?, look?, mix?, emphasis?, pic?, nudge?}]`, lib/wordCues.ts): each sits at a word of a piece
   * of the `in` lane `lane`; a cue's sound (an entry of the placed lane `sounds`) plays in that lane at the end of the word before it, as the render
   * plays it (marvin_pull `_cue_sounds`), and lengthens the item as a placed sound does (unless it rings over the next beats: RING). The entry page edits the field as rows. */
  word_cues?: { field: string; lane: string; sounds?: string };
  /** A video of the author on each item, played picture-in-picture over its picture with its own sound (ScreenplayStudio v223 render: clip.py). */
  clip?: ClipSpec;
  /** A date or datetime field on each item: the item is placed at that date (lib/timelineDates.ts), not after the one before. Only in minutes,
   * hours or days; an item without one is listed apart, not drawn. */
  start?: string;
}

/**
 * The fields of an item's clip: a video (`field`, an asset) laid in a corner of its picture from the moment the picture comes in, with its own sound
 * mixed in like a spoken line. The item lasts at least as long as the clip plays, from where its sound starts, as the render lays it (manifest `plan`:
 * `max(hold, speech, sounds, clip) + pause`); a beat with a clip has no default hold. Every key but `field` is optional; the ones a later job
 * fills in (`seconds`, `has_audio`, `poster`, `text`...) are read when they are there. Must match the render (ScreenplayStudio render: clip.py).
 */
export interface ClipSpec {
  field: string;
  /** The `in` lane its sound is drawn in (the lines): on a row of its own under them, lit by the playhead, played by Play. */
  lane?: string;
  look?: string;
  corner?: string;
  size?: string;
  shape?: string;
  /** Its own sound plays (default on). */
  audio?: string;
  /** Its sound's level, 0 to 1 (default 1). */
  volume?: string;
  /** Seconds into the file it starts and ends (a trim; empty for the whole file). */
  start?: string;
  end?: string;
  /** The file's whole length in seconds, as measured. Without it, the length the browser's recorder saved on the asset; without that, an estimate. */
  seconds?: string;
  /** False when the file has no sound at all (nothing is heard, whatever `audio` says). */
  has_audio?: string;
  /** A frame of it (an image asset), drawn as its tile; else a camera. */
  poster?: string;
  /** What is said in it, written under its tile. */
  text?: string;
  /** Its word timings, its picture's width and height: not drawn yet. */
  words?: string;
  width?: string;
  height?: string;
  /** A field on each item naming its Recording (an entry with the file's facts: RECORDING): when that Recording is of the very file `field`
   * holds, its length, sound, poster and text are read from it first, each falling back to the item's own field when it lacks one. */
  recording?: string;
}

/** `spine.cut_in` as an object: the item's flag, and the fields that say how its picture comes in and goes. `transition` holds `cut`, `fade` or
 * `dissolve` (the last two cross-fade, as the render does it; empty or any other is a cut) and `transition_seconds` how long each way (else
 * CUT_IN_FADE, never more than half the cut-in). The view's entry's own transition is not used. A bare field key is `{field}`: every cut-in cuts. */
export interface CutInSpec {
  field: string;
  transition?: string;
  transition_seconds?: string;
}

/** A cut-in as laid (`Item.cutIn`): where on the film its picture comes in, how long it is up (less than it asked when it hands over to the next
 * cut-in: `joined`, it goes where that one is fully in, with no fade out), and the seconds it cross-fades each way (0 for a cut). */
export interface CutIn {
  start: number;
  seconds: number;
  fade: number;
  joined: boolean;
}

export interface CardSpec {
  title: string;
  seconds?: string;
  default_seconds?: number;
  /** What the card is called on the timeline. */
  label?: string;
}

export interface BedSpec {
  /** The field naming the lane entry's slug: on the view's entry (default), on each spine item (`on: "spine"`), or on the entry a spine
   * item's `via` field names (`via` + `entry_type`: a beat's scene names its ambience). */
  field: string;
  on?: "entry" | "spine";
  via?: string;
  entry_type?: string;
  /** The level (0 to 1) on the entry that names the bed, and an override on the spine item. On a bed that runs under the whole story (no
   * `via`) the override *replaces* the level while that item plays (a beat's music_volume, 0 = silence) and shows as steps in the block. */
  volume?: string;
  item_volume?: string;
  muffled?: string;
  /** The level when neither the item, the entry that names the bed nor the sound itself sets one: what the render falls back to (0.12 for
   * music, 0.5 for ambience). Without it, 1. */
  default_volume?: number;
  /** The sound's own fade fields (seconds), what the render uses when they are empty (`default_fade_*`: ambience crossfades over 0.6, music
   * fades out over 2), and the field on the view's entry that sets how long every bed fades out at the end of the film (it wins there). */
  fade_in?: string;
  fade_out?: string;
  default_fade_in?: number;
  default_fade_out?: number;
  /** Fields on the view's entry for how every bed fades in at the start / out at the end of the film (they replace the sound's own there). */
  start_fade?: string;
  end_fade?: string;
  /** The cascade for a lane's own fades: the sound's, then the entry's (the story's), then the spine item's (a beat's), each replacing the one
   * before: `entry_fade_in` / `_out` are fields on the view's entry, `item_fade_in` / `_out` on each spine item. */
  entry_fade_in?: string;
  entry_fade_out?: string;
  item_fade_in?: string;
  item_fade_out?: string;
  /** How a story-wide bed's level eases from one step to the next (a beat's music_volume): `ramp` seconds by default (0: a hard edge), else the later
   * step's first item's `item_ramp_in`, else the earlier step's last item's `item_ramp_out`, centred on the cut and never longer than the shorter step. */
  ramp?: number;
  item_ramp_in?: string;
  item_ramp_out?: string;
  /** A bed that layers, as the render plays ambience: `item_field` on each spine item names its own sound, a second bed laid over the `via`
   * entry's (a beat's cheer over its scene's tavern, which runs on unbroken under it), and `entry_field` on the view's entry names a sound under
   * the whole film (the story's), which plays together with those, its level in `entry_volume`. `item_heard` on the spine item says how its own
   * bed is heard (`muffled` or `clear`); empty follows the `via` entry's muffling. */
  item_field?: string;
  item_heard?: string;
  entry_field?: string;
  entry_volume?: string;
  /** Where the story's bed is turned down or muffled (`entry_field` above): a field on each spine item (a beat's level for the story's bed), and fields
   * on the entry the item's `via` names (a scene's level, and whether it is heard from inside). The item's wins over the entry's over the story's:
   * each stretch is a step in the block that says who set it. */
  entry_item_volume?: string;
  entry_via_volume?: string;
  entry_via_muffled?: string;
  /** A field on the view's entry holding `none`, `light` or `strong`: how far the bed goes down under each spoken line (Play follows it). */
  duck?: string;
}

/** A video laid over each spine item's picture. The item's own field wins, then the entry `via` names (a beat's scene), then the view's entry
 * itself (the story); a blend of `none` at any of them switches the overlay off from there up. */
export interface CoverSpec {
  /** The asset field (its attached asset carries the field key as its role). */
  field: string;
  blend?: string;
  opacity?: string;
  via?: string;
  entry_type?: string;
  /** A card the item itself writes (an info card: a title and a sentence laid over its picture). It is drawn in this lane as its own block, after `delay`
   * seconds into the item (the item's field, else `default_delay`), and, as the render does, it takes the place of any overlay file for that item. */
  card?: { title: string; text?: string; delay?: string; default_delay?: number; name?: string };
}

/** One choice per spine item, written in its block: something about the shot that is not sound or picture (the camera's move). `other` wins (what an item
 * shows when a different field of its own is filled in: an exact camera move, written on purpose, so it beats a choice the item also holds), then
 * the item's own field, then the entry `via` names (a beat's scene), then the view's entry itself (the story). */
export interface MarksSpec {
  field: string;
  via?: string;
  entry_type?: string;
  /** How a value reads (else the value itself, spaced and capitalised) and the symbol drawn before it. */
  labels?: Record<string, string>;
  icons?: Record<string, string>;
  other?: { field: string; label: string };
  /** Values whose effect carries on across a cut (a ship's rocking runs on the film's clock), so consecutive items with the same one set by the same
   * scene or story are drawn as one block instead of one chip each. A value that starts afresh at every item (a push in) is not listed. */
  merge?: string[];
}

export interface LaneSpec {
  id: string;
  title: string;
  entry_type: string;
  /** The field on a lane entry that holds the view's entry's slug; required for `in` lanes, optional otherwise. */
  of?: string;
  in?: string;
  /** `volume`: the key inside each cue holding its own level (0 to 1), which replaces the sound's own for that cue. */
  placed?: { field: string; ref: string; at: string; volume?: string };
  bed?: BedSpec;
  cover?: CoverSpec;
  marks?: MarksSpec;
  order?: string;
  /** A boolean field on a lane entry that leaves it out when it is on: not timed, not drawn, not played (a line tried out and set aside, not deleted). */
  off?: string;
  text?: string;
  who?: string;
  audio?: string;
  /** The field holding the recording's peaks, to draw its waveform in the block: an array of peaks (0 to 1) or audiowaveform JSON ({bits, data: [min, max, …]}). */
  waveform?: string;
  seconds?: string;
  /** The lane entry's own level (0 to 1) and whether it repeats. */
  volume?: string;
  loop?: string;
  estimate_from?: string;
  status?: string;
  /** On an `in` lane: a field holding seconds the piece starts later (+) or earlier (-) than it falls (two voices overlap), the pieces after it
   * following it, and a boolean field that starts it with the piece before (dual dialogue). As the render lays lines (manifest `plan`). */
  nudge?: string;
  simultaneous?: string;
  /** The key in the recording's asset metadata holding its word timings ([{text, start, end}], seconds), to place a word in it. */
  words?: string;
  /** A guided setup (of the same package) a piece of this lane opens on, with the piece chosen, instead of its own page: a line opens its takes. */
  open?: { wizard: string };
  /** A field on each lane entry naming its Recording (RECORDING): when that Recording is of the very file `audio` holds, its length and waveform
   * are read from it first, each falling back to the entry's own field. Word timings stay the asset's (what the render places cues by). */
  recording?: string;
  /** In a view placed by date: a date or datetime field on each lane entry that places it by its own date, for `seconds` of the unit (one when
   * empty), belonging to no item (a task with its own start). */
  start?: string;
  /** A field on each lane entry its pieces are drawn by, one row per value (a person, a room): a reference names an entry, whose title the row
   * takes; any other value is the row's title. `per_order` is a field on the entry a reference names that sorts the rows (else by title). */
  per?: string;
  per_order?: string;
}

export interface ActionSpec {
  label: string;
  wizard?: string;
  workflow?: string;
  /** With `workflow`: the button runs it at once instead of opening its page. `entry` names the workflow input that gets this entry's slug;
   * `inputs` are fixed values for the others (a render's quality). The page then follows the job the workflow makes. */
  run?: { entry: string; inputs?: Record<string, string | number | boolean> };
}

export interface TimelineSpec {
  kind: "timeline";
  title: string;
  description?: string;
  /** What every length and offset of the view counts (`seconds`, `hold`, a lane's `seconds`, a placed `at`): seconds when absent. A view in
   * another unit has no sound (the validator refuses its keys), so nothing in it plays. */
  unit?: TimeUnit;
  entry_type: string;
  /** The entry's field holding the picture's shape, by its trailing WxH (a story's `format`: short-9x16, square-1x1, wide-16x9). */
  aspect?: string;
  spine: SpineSpec;
  lanes?: LaneSpec[];
  actions?: ActionSpec[];
  /** A link to the view in the sidebar (lib/viewLinks.ts). */
  sidebar?: SidebarSpec;
  /** The page without an entry draws the entries to open as cards (lib/viewPicker.ts); without it, a plain list. */
  picker?: PickerSpec;
  /** In a view placed by date: date fields on the view's entry that widen what it shows (an empty week still shows). */
  range?: { from?: string; to?: string };
}

/** An entry as the entries query returns it: the fields in dataJson, the attached assets with the field key as their role. */
export interface Row {
  id: string;
  slug: string;
  title: string;
  dataJson?: Record<string, unknown> | null;
  assets?: { id?: string | null; role?: string | null; name?: string | null; publicUrl?: string | null; mimeType?: string | null; metadataJson?: Record<string, unknown> | null }[];
}

/** A word of a recording, as the voice service times it (seconds into the take). */
export interface Word {
  text: string;
  start: number;
  end: number;
}

export interface Piece {
  id: string;
  slug: string;
  title: string;
  text: string;
  who: string;
  status: string;
  /** Seconds from the start of the whole timeline. */
  start: number;
  seconds: number;
  /** True when `seconds` came from the text, not a recording. */
  estimated: boolean;
  /** True when there is a take but its length was never stored (an upload), so `seconds` is still the text's estimate. */
  unmeasured: boolean;
  /** In a unit other than seconds: it has no length of its own and is drawn across its whole item (a post on its day). */
  spans?: boolean;
  audio: string | null;
  /** The recording's peaks (0 to 1, a few hundred at most) for its waveform, when the entry holds them. */
  wave: number[] | null;
  /** The entry's own level, 0 to 1, when it declares one. */
  volume: number | null;
  /** For a placed piece: its offset inside the item, as declared. */
  at: number | null;
  /** For a timed piece: its own nudge (seconds later, or earlier when below 0, than it falls; 0 for none) and whether it starts with the piece
   * before (dual dialogue). */
  nudge: number;
  together: boolean;
  /** Where a timed piece would start without its own nudge (the start for any other piece). */
  natural: number;
  /** The take's word timings, when the lane names them and the take has them (delivery tags such as `[sighs]` left out). */
  words: Word[] | null;
  /** For a sound played by a cue on a word: the line (its title) and the word it plays after. */
  cue?: { line: string; word: number; text: string };
  /** For a piece an item's JSON list places (a beat's `sounds`, or a sound of its `cues`): that item, the list field, the entry's position in it and
   * the slug it names, so the page can move it and write back just that entry. */
  slot?: { item: string; field: string; index: number; ref: string };
  /** For a sound set to ring over the next beats (`ring: true` on its row: lib/cueFields.ts RING): where its own beat ends. It plays in full from where it is placed
   * and does not make its beat longer (Studio v224), so past this it runs on over the beats after. */
  ringsFrom?: number;
  /** In a lane drawn `per` a field: the value of that field on its entry (its row; empty for the last row). */
  per?: string;
}

/** A cue on a word, where it falls: on the piece (its id), at the end of the word before it (`at`, where its sound and camera move start) and the
 * start of the word after it (`picAt`, where a picture comes in); `estimated` when those come from the text, not the take's timings. */
export interface CueMark {
  piece: string;
  word: number;
  /** The word the cue comes after ("" before the first). */
  text: string;
  at: number;
  picAt: number;
  estimated: boolean;
  sound: { slug: string; title: string; heard: boolean } | null;
  camera: { kind: string; amount?: number; x?: number; y?: number } | null;
  pic: string | null;
  /** Seconds its sound, camera move, look, mix and emphasis come after (or before) the word; 0 for none. */
  nudge: number;
  /** How the picture looks from it (a flash, a tint): drawn on its flag, it changes no timing. Missing for none. */
  look?: Effect;
  /** A change to what is heard under the voice (dead air, a duck), and the stretch of the film it lasts, from its word plus its nudge (before its
   * item when nudged that far, never before the film starts, as a cue's sound): drawn over the bed lanes, it changes no timing. Missing for none; a kind the render does
   * not know has no stretch. */
  mix?: Effect;
  mixSpan?: { start: number; seconds: number };
  /** The word after it stands out in the captions. Missing for none. */
  emphasis?: true | Record<string, unknown>;
  /** Set when its row is stored on another beat than the one that holds its line now (the line was moved): that beat, its number as `title`. */
  stored?: { id: string; slug: string; title: string };
}

/** A change to the mix over a stretch of the film (lib/cueKinds.ts `MIX`), to draw over the lanes it changes (the beds: ambience, music). */
export interface MixStretch {
  item: string;
  kind: string;
  start: number;
  seconds: number;
  /** "dead air 1.5 s", for the block. */
  chip: string;
  /** "Dead air 1.5 s", for its tooltip. */
  words: string;
}

/** A sound running under a stretch of the timeline: a scene's ambience across its beats, a story's music under everything. */
export interface Bed {
  id: string;
  slug: string;
  title: string;
  start: number;
  seconds: number;
  audio: string | null;
  /** The effective level: the sound's own × the level where it is named (× the spine item's override). */
  volume: number;
  loop: boolean;
  muffled: boolean;
  /** The spine items it runs under. */
  items: string[];
  /** When items set a level of their own: the whole block as runs at one level each (an item's level replaces the block's). Else empty. */
  steps: BedStep[];
  /** Seconds the block rises from silence at its start and falls to it at its end, as the render fades it (0 for none). */
  fadeIn: number;
  fadeOut: number;
  /** How far the bed goes down under speech, as a share of its level (0.12: down to an eighth), or null for none. */
  duck: number | null;
  /** A spine item's own bed, laid over the bed of the entry it names (a beat's over its scene's). Missing on every other bed. */
  over?: true;
  /** The bed under the whole film that the view's entry names (the story's own), laid under the scenes'. Missing on every other bed. */
  whole?: true;
}

export interface BedStep {
  start: number;
  seconds: number;
  volume: number;
  /** For the story's bed: who set this stretch's level (the story itself, a scene or a beat), the title of that scene or beat, and whether it is heard from inside. */
  source?: BedSource;
  by?: string;
  muffled?: boolean;
  /** Seconds the level eases into this step, centred on its start (0 or missing for the first step or a hard edge). */
  ramp?: number;
}

export type BedSource = "story" | "scene" | "beat";

/** A video over a stretch of pictures, merged across consecutive items that get the same one. */
export interface Cover {
  /** The video's address, which tells two overlays apart. */
  url: string;
  /** Its title in the library (its file name when it has none), for the label. */
  name: string;
  /** The entry type it was set on: the spine's, the `via`'s or the view's own. */
  from: string;
  blend: string;
  /** 0 to 1; 1 when none is set. */
  opacity: number;
  start: number;
  seconds: number;
  items: string[];
  /** True for a card the item writes itself (it has no file, so no address). */
  card?: boolean;
}

export interface Item {
  id: string;
  slug: string;
  /** Seconds of quiet added after this item where its scene ends (already part of `seconds`). */
  pause?: number;
  /** Set on a title or end card: not a beat, so it has no entry, no lanes and is not counted as one. */
  card?: "intro" | "outro";
  /** The value the item's run button hands the workflow (a beat's number as written: "04a"), when the spine declares one. */
  key: string;
  title: string;
  number: number | null;
  text: string;
  picture: string | null;
  status: string;
  /** Where the item's sound starts and how long it lasts: the items' sounds run end to end (its pieces are timed from here). */
  start: number;
  seconds: number;
  /** Where its picture is up: the same as its sound unless a picture lead, a nudge or an overlay moved a cut (the render cuts the pictures from
   * the sound, so the film is as long either way). The strip, the beds, overlays, marks, bands and chapters go by this, as the render does. */
  onScreen: { start: number; seconds: number };
  /** True when any timed piece in it is estimated (so its length may change). */
  estimated: boolean;
  lanes: Record<string, Piece[]>;
  /** Its cues on words (`spine.word_cues`) whose piece is laid, in the order written. */
  cues?: CueMark[];
  /** The silences its timed pieces were laid with (missing on a card), to lay them again while one is dragged. */
  timing?: { lead: number; gap: number; tail: number };
  /** Set on an item whose picture comes in at a word of a piece laid before it (`spine.starts_during`): that piece, the word, and where on the
   * film the picture comes in (`onScreen.start` unless the least picture length moved it); `estimated` when the place came from the text. */
  overlay?: { piece: string; title: string; word: number; text: string; at: number; estimated: boolean };
  /** Its clip (`spine.clip`): a video of the author in a corner of its picture, with its own sound. */
  clip?: ItemClip;
  /** Set on an item whose picture is a cut-in (`spine.cut_in`): laid over the film, over the picture that runs on underneath (the item before's, whose
   * `onScreen` took in this item's words). It has no turn of its own in the run of pictures: its `onScreen` is empty, where its words end. */
  cutIn?: CutIn;
}

/** An item's clip, as the render plays it (ScreenplayStudio clip.py): from where its picture comes in, for `seconds`. */
export interface ItemClip {
  /** The video's address, and its title in the library (its file name when it has none). Null when the item names a file that is not attached. */
  url: string | null;
  name: string;
  /** Seconds it plays: its part of the file (`start` to `end`, else the file's end). */
  seconds: number;
  /** Where that length came from: measured (`described`), saved by the recorder (`recorded`), its trim's two ends (`trimmed`) or a guess (`estimated`). */
  measured: "described" | "recorded" | "trimmed" | "estimated";
  /** Where on the film it starts (its picture's start) and how long it is in the picture (it is cut with its picture; its sound plays on). */
  start: number;
  shown: number;
  /** Seconds into the file it starts. */
  from: number;
  corner: string;
  shape: string;
  look: string;
  poster: string | null;
  text: string;
  /** Its sound, drawn in the lane `spine.clip.lane` names and played by Play; null when nothing is heard (its sound off, at 0, or none in the file). */
  sound: Piece | null;
  lane: string | null;
  /** Why the render refuses it (a trim past the file's end), when it does. */
  problem: string | null;
}

export interface Group {
  /** Set on the group a title or end card sits in. */
  card?: "intro" | "outro";
  id: string | null;
  slug: string | null;
  title: string;
  start: number;
  seconds: number;
  items: Item[];
}

/** A stretch of consecutive items that share a value (the beats of one scene), drawn as a band over them. */
export interface Band {
  /** The entry the value names (to open it), when it was found. */
  id: string | null;
  slug: string;
  title: string;
  start: number;
  seconds: number;
  items: string[];
}

export interface Layout {
  total: number;
  groups: Group[];
  items: Item[];
  /** Per band (its `id`, else its `field`), its stretches in time order. */
  bands: Record<string, Band[]>;
  /** Per bed lane, its blocks in time order. */
  beds: Record<string, Bed[]>;
  /** Per cover lane, its blocks in time order. */
  covers: Record<string, Cover[]>;
  /** Per marks lane, one mark for each item that has a choice, in time order. */
  marks: Record<string, Mark[]>;
  /** Set on a view placed by date (`spine.start`). */
  dates?: DatedLayout;
  /** Per lane drawn `per` a field, its rows in order. */
  per?: Record<string, PerRows>;
}

/** What a view placed by date adds: where it starts, and what has no date to be placed by. */
export interface DatedLayout {
  /** The wall time (lib/timelineDates.ts) place 0 stands for. */
  origin: number;
  /** True when some value was a moment with a zone, so the places depend on the zone it was read in. */
  zoned: boolean;
  /** The items and lane entries with no date, in the order they would be drawn (`lane` null for an item). */
  undated: { id: string; slug: string; title: string; lane: string | null }[];
  /** Per lane with `start`, its pieces in time order (they belong to no item). */
  lanes: Record<string, Piece[]>;
}

/** The most rows a lane drawn `per` a field shows; the page says how many more there are. */
export const MAX_PER_ROWS = 24;

export interface PerRow {
  /** The value its pieces hold ("" for the row of those with none). */
  key: string;
  title: string;
  /** The entry a reference names, to open it from the row's label. */
  id: string | null;
}

export interface PerRows {
  rows: PerRow[];
  /** How many rows there are past MAX_PER_ROWS, not drawn. */
  hidden: number;
}
