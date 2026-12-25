// What a timeline view says of the things on it: the words of items, clips, cues, ghosts, ringing sounds and bed levels.

import { effectWords, emphasisWords } from "./cueKinds";
import {
  type Bed,
  CLIP_GUESS_SECONDS,
  type CueMark,
  type Ghost,
  type Item,
  type ItemClip,
  type LaneSpec,
  type Piece,
  ringSpan,
} from "./timeline";
import type { Track } from "./timelineTracks";
import type { timeWords } from "./timelineUnits";
import { cameraWords } from "./wordCues";

export function timelineLabels({ timeText }: { timeText: Omit<ReturnType<typeof timeWords>, never> & { until: (at: number) => string } }) {
  const itemTitle = (item: Item) => {
    const c = item.cutIn;
    const o = item.overlay;
    const at = o && `Comes in during ${o.title} at word ${o.word + 1}${o.text ? ` (“${o.text}”)` : ""}${o.estimated ? ", placed by the text: no word timings yet" : ""}`;
    if (c) {
      // It has no turn of its own in the run of pictures: what it says is where it lies over the film, and how it comes and goes.
      const fade = c.fade > 0 ? `${c.fade.toFixed(1)} s` : "";
      const goes = c.joined ? "hands over to the next cut-in: it goes where that one is fully in" : fade ? `cross-fades out over ${fade}` : "cuts out";
      return [
        `${item.title}${item.text ? `: ${item.text}` : ""}`,
        `Cut-in: laid over the film ${timeText.position(c.start)} → ${timeText.until(c.start + c.seconds)} (${timeText.length(c.seconds)}${item.estimated ? ", estimated" : ""})`,
        `${fade ? `Cross-fades in over ${fade}` : "Cuts in"}; ${goes}`,
        `It adds no time of its own${item.seconds > 0 ? ` (its words and sounds take ${timeText.length(item.seconds)})` : ""}; the picture before it runs on underneath`,
        at,
        item.clip && clipTitle(item.clip),
      ]
        .filter(Boolean)
        .join("\n");
    }
    const shown = item.onScreen;
    const said = [`${item.title}${item.text ? `: ${item.text}` : ""}`, `${timeText.position(shown.start)} → ${timeText.until(shown.start + shown.seconds)} (${timeText.length(shown.seconds)}${item.estimated ? ", estimated" : ""})`];
    if (at) said.push(`${at}, over the picture before; it adds no time of its own`);
    else if (Math.abs(shown.start - item.start) > 0.005) said.push(`The picture comes ${Math.abs(item.start - shown.start).toFixed(2)} s ${shown.start < item.start ? "before" : "after"} its sound starts (${timeText.position(item.start)})`);
    if (item.clip) said.push(clipTitle(item.clip));
    return said.join("\n");
  };
  // A beat's clip (a video of the author in a corner of its picture), as its tile says it: its length, and where that length came from.
  const clipLength = (c: ItemClip) => (c.problem ? "refused" : c.measured === "estimated" ? `~${c.seconds.toFixed(1)} s?` : `${c.seconds.toFixed(1)} s`);
  const MEASURED: Record<ItemClip["measured"], string> = {
    described: "measured",
    recorded: "as the recorder saved it",
    trimmed: "from its start and end (the file's own length is not known yet)",
    estimated: `its length is not known yet: drawn as a ${CLIP_GUESS_SECONDS} s guess; the render plays it to its end`,
  };
  const clipTitle = (c: ItemClip) =>
    [
      `Clip: ${c.name}${c.url ? "" : " (its file is not attached: the render plays the beat without it)"}`,
      `${timeText.position(c.start)} → ${timeText.position(c.start + c.seconds)} (${c.seconds.toFixed(1)} s, ${MEASURED[c.measured]})${c.from > 0 ? `, from ${c.from} s into the file` : ""}`,
      c.shown < c.seconds - 0.005 && `Its picture is cut after ${c.shown.toFixed(1)} s by the next picture; its sound plays on`,
      `In the ${c.corner.replace("-", " ")} corner, ${c.shape}${c.look !== "pip" ? ` (${c.look}: plays in a corner for now)` : ""} · ${c.sound ? `its sound plays${c.sound.volume !== null && c.sound.volume < 1 ? ` at ${Math.round(c.sound.volume * 100)}%` : ""}` : "no sound"}`,
      c.text && `“${c.text}”`,
      c.problem && `The render refuses this clip: ${c.problem}`,
    ]
      .filter(Boolean)
      .join("\n");
  const firstWords = (text: string, n = 8) => {
    const words = text.trim().split(/\s+/).filter(Boolean);
    return words.slice(0, n).join(" ") + (words.length > n ? "…" : "");
  };
  // A cue on a word, as its marker on the line reads: what plays or moves there, and where.
  const cueTitle = (c: CueMark) =>
    [
      `${c.text ? `After “${c.text}”` : "Before the first word"} (word ${c.word})${c.estimated ? ", placed by the text: no word timings" : ""} · ${timeText.position(c.at)}`,
      c.sound && `Sound: ${c.sound.title}${c.sound.heard ? "" : " (no take yet: nothing plays)"}`,
      c.camera && `Camera: ${cameraWords(c.camera as Parameters<typeof cameraWords>[0])}`,
      c.look && `Look: ${effectWords("look", c.look)}`,
      c.mix && `Mix: ${effectWords("mix", c.mix)}${c.mixSpan ? `, ${timeText.position(c.mixSpan.start)} → ${timeText.position(c.mixSpan.start + c.mixSpan.seconds)} (the voice is untouched)` : ""}`,
      c.emphasis && `${emphasisWords(c.emphasis)}: the word after it stands out in the captions`,
      c.nudge && (c.sound || c.camera || c.look || c.mix || c.emphasis) && `What it plays and changes is nudged ${nudgeWords(c.nudge)} from the word`,
      c.pic && `Picture: ${c.pic}, from ${timeText.position(c.picAt)}`,
      c.stored && `Stored on beat ${c.stored.title}: its line was moved here, so it plays here. Open beat ${c.stored.title} to move it.`,
    ]
      .filter(Boolean)
      .join("\n");
  // A nudged line's outline where it would have played, and the bracket over two lines that play at once (drawing only: nothing here moves a line).
  const shortSeconds = (seconds: number) => `${seconds.toFixed(seconds < 0.1 ? 2 : 1)} s`;
  const overlapWords = (seconds: number) => `overlaps the line before by ${shortSeconds(seconds)}`;
  const ghostWords = (g: Ghost) => `natural start ${g.start.toFixed(2)} s; nudged ${nudgeWords(g.nudge)}`;
  // A sound an item's list places can be dragged: a placed one (a beat's `sounds`) gets a new `at`, one a cue on a word plays gets a `nudge` on that cue.
  const soundDrag = (lane: LaneSpec, p: Piece) => {
    const placed = p.slot!.field === lane.placed!.field;
    return { kind: placed ? "at" : "nudge", ...p.slot!, refKey: placed ? lane.placed!.ref : "line", key: placed ? lane.placed!.at : "nudge", start: p.start, clock: p.start - (p.at ?? 0), at: p.at ?? 0, natural: p.natural, nudge: p.nudge };
  };
  // A sound set to ring over the next beats: where its own beat ends on its bar, and how far past that it runs (it is drawn at its full length).
  const ringIn = (p: Piece, track: Track) => ringSpan(p, track.start + track.seconds);
  const ringWords = (p: Piece, track: Track) => {
    if (p.ringsFrom === undefined) return "";
    const r = ringIn(p, track);
    return `\nRings over the next beats: it plays in full and does not make its beat longer${r ? ` (it runs ${r.beyond.toFixed(1)} s past its beat's end)` : ""}`;
  };
  const nudgeWords = (nudge: number) => `${nudge > 0 ? "+" : "−"}${Math.abs(nudge).toFixed(3).replace(/0$/, "")} s`;
  // Who set a stretch of the story's bed, in words: "set by the story", "set by the scene On deck", "set by the beat 1005".
  const stepSetBy = (st: { source?: string; by?: string }) => (st.source ? ` · set by ${st.source === "story" ? "the story" : `the ${st.source}${st.by ? ` ${st.by}` : ""}`}` : "");
  // One line for a block whose stretches say who set them: "20% story · 10% scene · 5% beat · muffled in places".
  const setBySummary = (b: Bed) => {
    const seen: string[] = [];
    for (const st of b.steps) {
      const part = `${Math.round(st.volume * 100)}% ${st.source}`;
      if (st.source && !seen.includes(part)) seen.push(part);
    }
    return `${seen.join(" · ")}${b.steps.some((st) => st.muffled) ? " · muffled in places" : ""}`;
  };
  // A cue's flag is as wide as its glyphs: its chips (a look, a change to the mix, emphasis) start just right of it.
  const cueGlyphs = (c: CueMark) => [c.sound && "♪", c.camera && "✣", c.pic && "▣"].filter(Boolean).join("") || "•";
  const chipOffset = (c: CueMark) => 5 + 3.5 * [...cueGlyphs(c)].length;
  // A cue stored on another beat than the one that holds its line now (the line was moved): it plays here, as the render applies it.
  const orphanWords = (c: CueMark) => (c.stored ? `This cue is stored on beat ${c.stored.title}, but its line is now in this beat, so it plays here. Open beat ${c.stored.title} to move it.` : "");

  return { itemTitle, clipLength, MEASURED, clipTitle, firstWords, cueTitle, shortSeconds, overlapWords, ghostWords, soundDrag, ringIn, ringWords, nudgeWords, stepSetBy, setBySummary, cueGlyphs, chipOffset, orphanWords };
}
