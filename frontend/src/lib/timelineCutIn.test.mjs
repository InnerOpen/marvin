// A cut-in: a beat whose picture (a screen, a screenshot) is laid over the film for its own seconds instead of taking a turn of its own
// (`spine.cut_in`; ScreenplayStudio render: manifest `plan`, its cut-ins). The beat lasts only as long as its words, the picture before it runs on
// underneath and comes back, and the film waits for a cut-in that outlasts its last word, as for a sound that rings. The numbers are worked out by
// hand from design `tasks/studio-overlay-presenter-design.md` (1.2 to 1.6) and voice-lab's `demo/compose.py` (a cut-in handed over to the next).
import assert from "node:assert/strict";
import { test } from "node:test";
import { layout } from "./timeline.ts";

const close = (actual, expected, what = "") => assert.ok(Math.abs(actual - expected) < 1e-9, `${what} ${actual} is not ${expected}`);
const win = (item) => [item.onScreen.start, item.onScreen.seconds];
const cut = (item) => item.cutIn && [item.cutIn.start, item.cutIn.seconds, item.cutIn.fade, item.cutIn.joined];
/** Equal, numbers to a billionth of a second (a sum of lengths is not always the digits it was written with). */
const same = (actual, expected, what = "") => {
  if (Array.isArray(expected)) {
    assert.ok(Array.isArray(actual) && actual.length === expected.length, `${what} ${JSON.stringify(actual)} is not ${JSON.stringify(expected)}`);
    for (const [i, e] of expected.entries()) same(actual[i], e, `${what}[${i}]`);
  } else if (typeof expected === "number") close(actual, expected, what);
  else assert.equal(actual, expected, what);
};

const linesLane = { id: "lines", title: "Lines", entry_type: "speech-line", of: "story", in: "beat", order: "number", text: "text", audio: "audio", seconds: "duration_seconds", estimate_from: "text" };
const soundsLane = { id: "sounds", title: "Sounds", entry_type: "sound", placed: { field: "sounds", ref: "sound", at: "at" }, audio: "audio", seconds: "duration_seconds" };
const AUDIO = { role: "audio", publicUrl: "https://cdn/x.mp3", mimeType: "audio/mpeg" };
const FIELDS = { field: "cut_in", transition: "transition", transition_seconds: "transition_seconds" };
/** The view of a package like Studio's, with no silences around the lines unless a test asks for them, so the numbers are the lines'. */
const view = ({ cut_in = FIELDS, silences = { lead: 0, gap: 0, tail: 0 }, spine = {}, lanes = [linesLane, soundsLane] } = {}) => ({
  kind: "timeline",
  title: "Timeline",
  entry_type: "story",
  spine: {
    entry_type: "beat",
    of: "story",
    order: "number",
    group: { entry_type: "chapter", field: "chapter", order: "number" },
    picture: "still",
    starts_during: "starts_during",
    ...(cut_in === null ? {} : { cut_in }),
    seconds: { hold: "hold_seconds", lead: "lead_seconds", gap: "gap_seconds", tail: "tail_seconds", picture_lead: "picture_lead", defaults: { hold: 4, ...silences } },
    bands: [{ entry_type: "scene", field: "scene" }],
    ...spine,
  },
  lanes,
});
const row = (slug, data, extra = {}) => ({ id: `id-${slug}`, slug, title: slug, dataJson: data, ...extra });
const beat = (n, data = {}) => row(`b${n}`, { story: "s", number: n, ...data });
/** A cut-in beat: its flag, and the rest as the beat has it. */
const screen = (n, data = {}) => beat(n, { cut_in: true, ...data });
let seq = 0;
const line = (n, seconds, data = {}) => {
  seq += 1;
  return row(data.slug ?? `l${seq}`, { story: "s", beat: `b${n}`, number: seq, duration_seconds: seconds, text: "words", ...data }, { assets: [AUDIO] });
};
const sound = (slug, seconds) => row(slug, { duration_seconds: seconds }, { assets: [AUDIO] });
const lay = (beats, lines, { entry = row("s", {}), spec = view(), ...more } = {}) => layout(spec, { entry, spine: beats, lanes: { lines, sounds: [sound("rumble", 9), sound("click", 1)] }, ...more });
const off = (beats) => beats.map((b) => ({ ...b, dataJson: { ...b.dataJson, cut_in: false } }));

test("cut-in: in the middle, the beat lasts as long as its words, its picture is laid over the film and the one before runs on underneath", () => {
  const beats = [beat(1), screen(2, { hold_seconds: 10 }), beat(3)];
  const lines = [line(1, 5), line(2, 3), line(3, 12)];
  const laid = lay(beats, lines);
  const [a, b, c] = laid.items;
  close(b.seconds, 3, "its words only: no hold");
  close(b.start, 5);
  same(cut(b), [5, 10, 0, false], "up from where its sound starts, for its own seconds");
  same(win(b), [8, 0], "it has no turn of its own in the pictures: empty, where its words end");
  same(win(a), [0, 8], "the picture before it takes in its words: it runs on underneath");
  same(win(c), [8, 12]);
  close(c.start, 8);
  close(c.lanes.lines[0].start, 8, "the sound after it is where its words end");
  close(laid.total, 20, "5 + 3 + 12: the 10 s window ends inside the film, so nothing waits");
  const serial = lay(off(beats), lines);
  close(serial.total, 5 + 10 + 12, "flag off: the screen is a beat and holds 10 s");
  assert.equal(serial.items[1].cutIn, undefined);
  same(win(serial.items[1]), [5, 10]);
});

test("cut-in: a silent screen takes no time at all: the film is shorter by its hold", () => {
  const beats = [beat(1), screen(2, { hold_seconds: 10 }), beat(3)];
  const lines = [line(1, 5), line(3, 12)];
  const laid = lay(beats, lines);
  const [a, b, c] = laid.items;
  close(b.seconds, 0);
  same(cut(b), [5, 10, 0, false]);
  same(win(a), [0, 5]);
  same(win(c), [5, 12]);
  close(laid.total, 17);
  close(lay(off(beats), lines).total - laid.total, 10, "shorter by the hold of the serial screen it replaces");
});

test("cut-in: its length is its words, the end of its last sound and the scene's pause: the hold and a clip add nothing", () => {
  const sounds = [{ sound: "rumble", at: 1 }];
  const beats = [beat(1), screen(2, { hold_seconds: 10, sounds }), beat(3)];
  const laid = lay(beats, [line(1, 5), line(2, 3), line(3, 12)]);
  close(laid.items[1].seconds, 10, "the rumble placed at 1 s ends at 10: max(words, sounds), as the render has it");
  const gap = lay([beat(1, { scene: "a" }), screen(2, { scene: "a", hold_seconds: 9 }), beat(3, { scene: "b" })], [line(1, 5), line(2, 3), line(3, 12)], { entry: row("s", { pause: 2 }), spec: view({ spine: { scene_break: { field: "scene", seconds: "pause" } } }) });
  close(gap.items[1].seconds, 3 + 2, "its words and the quiet where its scene ends (the render's `after`)");
  close(gap.total, 5 + 3 + 2 + 12);
  same(cut(gap.items[1]), [5, 9, 0, false]);
});

test("cut-in: several in a row run on over the same picture before them", () => {
  const beats = [beat(1), screen(2, { hold_seconds: 1 }), screen(3, { hold_seconds: 1 }), beat(4)];
  const laid = lay(beats, [line(1, 5), line(2, 2), line(3, 3), line(4, 6)]);
  same(win(laid.items[0]), [0, 10], "the picture before the first of them takes in the words of all");
  same(laid.items.slice(1, 3).map(win), [[7, 0], [10, 0]]);
  same(win(laid.items[3]), [10, 6]);
  close(laid.total, 16);
});

test("cut-in: two less than 0.6 s apart hand over: the first goes where the second is fully in, with no fade out", () => {
  // the first is up for 1 s from 5; the second starts 0.5 s after that ends (the first's words take 1.5 s)
  const beats = [beat(1), screen(2, { hold_seconds: 1 }), screen(3, { hold_seconds: 3 }), beat(4)];
  const handed = lay(beats, [line(1, 5), line(2, 1.5), line(3, 2), line(4, 10)]);
  same(cut(handed.items[1]), [5, 1.5, 0, true], "it stays up until the next one cuts in");
  same(cut(handed.items[2]), [6.5, 3, 0, false]);
  // 0.7 s apart: each is up for its own seconds, and the film shows what is under them between
  const apart = lay(beats, [line(1, 5), line(2, 1.7), line(3, 2), line(4, 10)]);
  same(cut(apart.items[1]), [5, 1, 0, false]);
  same(cut(apart.items[2]), [6.7, 3, 0, false]);
  // the second starts while the first is still up: the first is cut short where it comes in
  const over = lay([beat(1), screen(2, { hold_seconds: 4 }), screen(3, { hold_seconds: 3 }), beat(4)], [line(1, 5), line(2, 1.5), line(3, 2), line(4, 10)]);
  same(cut(over.items[1]), [5, 1.5, 0, true]);
  // the last of a chain is never handed over
  const three = lay([beat(1), screen(2, { hold_seconds: 1 }), screen(3, { hold_seconds: 1 }), screen(4, { hold_seconds: 1 }), beat(5)], [line(1, 5), line(2, 1.5), line(3, 1.5), line(4, 1.5), line(5, 8)]);
  same(three.items.slice(1, 4).map((i) => cut(i).slice(3)), [[true], [true], [false]]);
});

test("cut-in: a cut-in handed over to a cross-fade stays until that one is fully in; the one handing over fades in but not out", () => {
  const fade = { transition: "fade" };
  const beats = [beat(1), screen(2, { hold_seconds: 1, ...fade }), screen(3, { hold_seconds: 3, ...fade }), beat(4)];
  const laid = lay(beats, [line(1, 5), line(2, 1.5), line(3, 2), line(4, 10)]);
  same(cut(laid.items[1]), [5, 1.5 + 0.4, 0.4, true], "goes at 6.5 + 0.4: where the second has faded in");
  same(cut(laid.items[2]), [6.5, 3, 0.4, false]);
  const toCut = lay([beat(1), screen(2, { hold_seconds: 1, ...fade }), screen(3, { hold_seconds: 3 }), beat(4)], [line(1, 5), line(2, 1.5), line(3, 2), line(4, 10)]);
  same(cut(toCut.items[1]), [5, 1.5, 0.4, true], "the next one cuts in: it goes at once");
});

test("cut-in: a cut-in at the end holds the film until its picture goes, as a ringing sound does", () => {
  const beats = [beat(1), screen(2, { hold_seconds: 10 })];
  const laid = lay(beats, [line(1, 5), line(2, 2)]);
  same(cut(laid.items[1]), [5, 10, 0, false]);
  close(laid.total, 15, "5 + 10: the film ends where the picture does, not where the words do (7)");
  close(laid.items[1].seconds, 10, "the last shot waits: its sound is padded to the end of the film");
  same(win(laid.items[0]), [0, 15], "the picture before it runs on to the end");
  // the end card is held that long, as for a ringing sound
  const card = lay(beats, [line(1, 5), line(2, 2)], { entry: row("s", { outro_title: "The end", outro_seconds: 3 }), spec: view({ spine: { cards: { outro: { title: "outro_title", seconds: "outro_seconds" } } } }) });
  const outro = card.items[card.items.length - 1];
  assert.equal(outro.card, "outro");
  close(outro.seconds, 15 - 7, "the card waits for what is still up: 8 s, not its 3");
  close(card.total, 15);
  // a cut-in that is gone before the last word waits for nothing
  const short = lay([beat(1), screen(2, { hold_seconds: 2 })], [line(1, 5), line(2, 7)]);
  close(short.total, 12);
  same(cut(short.items[1]), [5, 2, 0, false]);
  // and a cut-in in the middle that outlasts the film's end at the last beat: the last beat waits
  const mid = lay([beat(1), screen(2, { hold_seconds: 20 }), beat(3)], [line(1, 5), line(2, 1), line(3, 4)]);
  close(mid.total, 25, "5 + 20: still up when the last word ends (10)");
  close(mid.items[2].seconds, 4 + 15);
});

test("cut-in: with nothing before it in its group, it is an ordinary beat: the first of the film, the first after the title card, the first of a chapter", () => {
  const opens = lay([screen(1, { hold_seconds: 6 }), beat(2)], [line(1, 2), line(2, 3)]);
  assert.equal(opens.items[0].cutIn, undefined, "nothing to cut over");
  close(opens.items[0].seconds, 6, "it holds, as a beat does");
  same(win(opens.items[0]), [0, 6]);
  close(opens.total, 9);
  assert.equal(opens.items[1].cutIn, undefined);
  // after the title card
  const carded = lay([screen(1, { hold_seconds: 6 }), beat(2)], [line(1, 2), line(2, 3)], {
    entry: row("s", { intro_title: "Once", intro_seconds: 2 }),
    spec: view({ spine: { cards: { intro: { title: "intro_title", seconds: "intro_seconds" } } } }),
  });
  assert.equal(carded.items[0].card, "intro");
  assert.equal(carded.items[1].cutIn, undefined);
  close(carded.items[1].seconds, 6);
  close(carded.total, 2 + 6 + 3);
  // the first of a chapter: the one before it is in another chapter
  const chapters = lay([beat(1, { chapter: "c1" }), screen(2, { chapter: "c2", hold_seconds: 6 }), screen(3, { chapter: "c2", hold_seconds: 1 })], [line(1, 2), line(2, 1), line(3, 1)], {
    groups: [row("c1", { number: 1 }), row("c2", { number: 2 })],
  });
  assert.equal(chapters.items[1].cutIn, undefined, "first of its chapter");
  close(chapters.items[1].seconds, 6);
  assert.ok(chapters.items[2].cutIn, "the second of the chapter has one to cut over");
  same(win(chapters.items[1]), [2, 7], "its own picture holds for 6 s, with the cut-in's words after it");
  same(chapters.groups.map((g) => [g.start, g.seconds]), [[0, 2], [2, 7]]);
});

test("cut-in: with no hold it is up while its words are (and its sounds); a silent one with no hold, the view's default hold", () => {
  const words = lay([beat(1), screen(2), beat(3)], [line(1, 5), line(2, 3), line(3, 12)]);
  same(cut(words.items[1]), [5, 3, 0, false]);
  const silent = lay([beat(1), screen(2), beat(3)], [line(1, 5), line(3, 12)]);
  same(cut(silent.items[1]), [5, 4, 0, false], "4 s, as a beat with nothing in it holds");
  close(silent.items[1].seconds, 0);
  const own = lay([beat(1), screen(2), beat(3)], [line(1, 5), line(3, 12)], { entry: row("s", { hold: 2.5 }) });
  same(cut(own.items[1]), [5, 4, 0, false], "a story field the view does not name is not read");
  const entryHold = lay([beat(1), screen(2), beat(3)], [line(1, 5), line(3, 12)], { entry: row("s", { hold: 2.5 }), spec: view({ spine: { seconds: { hold: "hold_seconds", defaults: { hold: 4, lead: 0, gap: 0, tail: 0 }, entry: { hold: "hold" } } } }) });
  same(cut(entryHold.items[1]), [5, 2.5, 0, false], "the story's own hold when the view names it");
  const zero = lay([beat(1), screen(2, { hold_seconds: 0 }), beat(3)], [line(1, 5), line(3, 12)]);
  same(cut(zero.items[1]), [5, 4, 0, false], "0 is not a hold the render keeps: the default");
  const sounded = lay([beat(1), screen(2, { sounds: [{ sound: "rumble", at: 0 }] }), beat(3)], [line(1, 5), line(3, 12)]);
  same(cut(sounded.items[1]), [5, 9, 0, false], "up while its own sound plays");
  const silences = lay([beat(1), screen(2), beat(3)], [line(1, 5), line(2, 3), line(3, 12)], { spec: view({ silences: { lead: 0.3, gap: 0.25, tail: 0.35 } }) });
  same(cut(silences.items[1]), [5.65, 3.65, 0, false], "the lead before the words and the tail after them are the beat's, and it is up for all of it");
});

test("cut-in: its picture comes in where its sound starts; a picture lead brings it earlier and a word of the beat before puts it on that word", () => {
  const led = lay([beat(1), screen(2, { hold_seconds: 4, picture_lead: 0.8 }), beat(3)], [line(1, 5), line(2, 3), line(3, 12)]);
  same(cut(led.items[1]), [5 - 0.8 + 0, 4, 0, false].map((x, i) => (i === 0 ? 5 - 0.8 + 0.8 - 0.8 + 0 : x)).map((x, i) => (i === 0 ? 4.2 : x)), "0.8 s before its first word, which is at its start");
  close(led.total, 20, "the sound does not move");
  same(win(led.items[0]), [0, 8], "the picture before it still runs to where its words end");
  const during = lay([beat(1), screen(2, { hold_seconds: 4, starts_during: { line: "l-a", word: 2 } }), beat(3)], [line(1, 5, { slug: "l-a", text: "one two three four" }), line(2, 3), line(3, 12)]);
  close(during.items[1].cutIn.start, 2.222, "at the start of the third word of the line before: 8 of its 18 letters, a share of its 5 s (no word timings)");
  close(during.items[1].cutIn.seconds, 4);
  assert.ok(during.items[1].overlay, "it still says where it comes in");
  close(during.items[1].seconds, 3, "and adds no time");
});

test("cut-in: the cross-fade is the beat's transition_seconds (else 0.4 s) each way, never more than half the picture's time; a cut is 0", () => {
  const fadeOf = (data, spec) => lay([beat(1), screen(2, { hold_seconds: 6, ...data }), beat(3)], [line(1, 5), line(3, 12)], spec && { spec }).items[1].cutIn.fade;
  close(fadeOf({}), 0, "no transition: a cut");
  close(fadeOf({ transition: "cut" }), 0);
  close(fadeOf({ transition: "fade" }), 0.4, "the render's default");
  close(fadeOf({ transition: "dissolve" }), 0.4, "a dissolve is a cross-fade too");
  close(fadeOf({ transition: " Fade " }), 0.4, "as the render reads it");
  close(fadeOf({ transition: "fade", transition_seconds: 1.2 }), 1.2);
  close(fadeOf({ transition: "fade", transition_seconds: "0.7" }), 0.7, "a number stored as text");
  close(fadeOf({ transition: "fade", transition_seconds: 0 }), 0.4, "0 is not set");
  close(fadeOf({ transition: "fade", transition_seconds: 9 }), 3, "not more than half of 6 s");
  close(fadeOf({ transition: "fade", hold_seconds: 0.5 }), 0.25, "or of 0.5 s");
  close(fadeOf({ transition: "wipe" }), 0, "a kind the render does not know is a cut");
  close(fadeOf({ transition_seconds: 1 }), 0, "a length alone is not a transition");
  close(fadeOf({ transition: "fade" }, view({ cut_in: "cut_in" })), 0, "the field alone names no transition: every cut-in is a cut");
  close(fadeOf({ transition: "fade" }, view({ cut_in: { field: "cut_in" } })), 0);
  // the story's own transition is not used (it is how the film gets into a beat, not how a screen comes over it)
  const story = lay([beat(1), screen(2, { hold_seconds: 6 }), beat(3)], [line(1, 5), line(3, 12)], { entry: row("s", { transition: "fade" }) });
  close(story.items[1].cutIn.fade, 0);
});

test("cut-in: the flag is read as the render reads a checkbox: true, 'true' or 'yes'; anything else is an ordinary beat", () => {
  const laid = (flag) => lay([beat(1), beat(2, { cut_in: flag, hold_seconds: 10 }), beat(3)], [line(1, 5), line(3, 12)]).items[1].cutIn !== undefined;
  assert.deepEqual([true, "true", "yes"].map(laid), [true, true, true]);
  assert.deepEqual([false, "false", "", "no", 0, 1, null, undefined, "on"].map(laid), [false, false, false, false, false, false, false, false, false]);
});

test("cut-in: its clip is up as long as its picture and starts with it", () => {
  const clip = { field: "clip", seconds: "clip_seconds" };
  const spec = view({ spine: { clip } });
  const video = { id: "v", role: "clip", publicUrl: "https://cdn/v.mp4", mimeType: "video/mp4" };
  const withClip = (data) => lay([beat(1), row("b2", { story: "s", number: 2, cut_in: true, clip: "v", clip_seconds: 7, ...data }, { assets: [video] }), beat(3)], [line(1, 5), line(3, 12)], { spec });
  const own = withClip({});
  same(cut(own.items[1]), [5, 7, 0, false], "no hold: as long as the clip");
  close(own.items[1].seconds, 0, "and it adds no time, as a clip on a beat does");
  close(own.items[1].clip.start, 5);
  close(own.items[1].clip.shown, 7);
  const held = withClip({ hold_seconds: 3 });
  same(cut(held.items[1]), [5, 3, 0, false], "a hold is how long the picture is up");
  close(held.items[1].clip.shown, 3, "cut with its picture");
});

test("cut-in: the band the picture before it is in takes it in, and a cut-in of another scene does not break it", () => {
  const scenes = [row("hall", {}), row("street", {})];
  const rows = { bands: { scene: scenes } };
  const beats = [beat(1, { scene: "hall" }), screen(2, { scene: "street", hold_seconds: 4 }), beat(3, { scene: "hall" }), screen(4, { scene: "hall", hold_seconds: 4 }), beat(5, { scene: "hall" })];
  const laid = lay(beats, [line(1, 3), line(2, 2), line(3, 3), line(4, 2), line(5, 3)], rows);
  const hall = laid.bands.scene;
  assert.equal(hall.length, 1, "the hall goes on across a cut-in of another scene (what is shown is the hall)");
  assert.deepEqual([hall[0].slug, hall[0].start, hall[0].seconds], ["hall", 0, 13]);
  assert.deepEqual(hall[0].items, ["id-b1", "id-b3", "id-b4", "id-b5"], "a cut-in of the same scene is in its band (a draft of the scene shows it); one of another is not");
});

test("cut-in: a scene's ambience runs on under it: what lies over the film changes nothing under it", () => {
  const ambience = { id: "ambience", title: "Ambience", entry_type: "sound", bed: { field: "ambience", via: "scene", entry_type: "scene" }, audio: "audio", seconds: "duration_seconds", loop: "loop" };
  const scenes = [row("hall", { ambience: "rain" }), row("street", { ambience: "click" })];
  const beats = [beat(1, { scene: "hall" }), screen(2, { scene: "street", hold_seconds: 4 }), beat(3, { scene: "hall" })];
  const bedsOf = (spine) =>
    layout(view({ lanes: [linesLane, ambience] }), { entry: row("s", {}), spine, lanes: { lines: [line(1, 5), line(2, 2), line(3, 6)], ambience: [sound("rain", 30), sound("click", 30)] }, via: { ambience: scenes } }).beds.ambience.map((b) => [b.slug, b.start, b.seconds]);
  same(bedsOf(beats), [["rain", 0, 13]], "one block of rain across the cut-in of the street");
  same(bedsOf(off(beats)), [["rain", 0, 5], ["click", 5, 4], ["rain", 9, 6]], "as a beat of its own it has its scene's, and holds 4 s");
});

test("cut-in: lanes follow the sound, as they do: lines sit where the sound puts them", () => {
  const laid = lay([beat(1), screen(2, { hold_seconds: 4 }), beat(3)], [line(1, 5), line(2, 3), line(3, 12)]);
  assert.deepEqual(laid.items.flatMap((i) => i.lanes.lines.map((p) => p.start)), [0, 5, 8]);
  assert.equal(laid.groups.length, 1);
  assert.deepEqual([laid.groups[0].start, laid.groups[0].seconds], [0, 20]);
});

test("cut-in: the frozen film, as the render's own clock has it (design 1.6): 44.35 s with the two screens cut in, 51.745 s as beats", () => {
  // timing.json of the frozen film: speech to 41.932 s, two screens (10 s and 8 s) that come in at 33.745 and 36.350
  const beats = [beat(1, { hold_seconds: 6 }), beat(2), screen(3, { hold_seconds: 10, transition: "fade" }), screen(4, { hold_seconds: 8, transition: "fade" })];
  const lines = [line(2, 27.745), line(3, 2.605), line(4, 5.582)];
  const laid = lay(beats, lines);
  close(laid.items[2].start, 33.745);
  close(laid.items[3].start, 36.35);
  same(cut(laid.items[2]).map((x, i) => (i < 2 ? Math.round(x * 1000) / 1000 : x)), [33.745, 3.005, 0.4, true], "33.745 to 36.750: handed over to the second");
  same(cut(laid.items[3]).map((x, i) => (i < 2 ? Math.round(x * 1000) / 1000 : x)), [36.35, 8, 0.4, false], "36.350 to 44.350");
  close(laid.total, 44.35, "the film waits for the last screen");
  close(lay(off(beats), lines).total, 51.745, "as beats: 41.932 and the holds that outlast the words");
});
