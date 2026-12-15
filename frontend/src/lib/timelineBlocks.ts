// What of a timeline view falls in one track (bands, beds, covers, marks, mix changes) and the shapes drawn inside a bed's block.

import { type Bed, type Item, type LaneSpec, type Layout, type TimelineSpec, mixStretches } from "./timeline";
import { bandItemKeys, bandRunWords } from "./timelineBands";
import type { BandAssign } from "./timelineData";

export function timelineBlocks({ spec, laid, itemRun, assigns }: { spec: TimelineSpec | null; laid: Layout | null; itemRun: { workflow: string; base: Record<string, unknown>; item: string; label: string } | null; assigns: BandAssign[] }) {
  // A bed's block clipped to a track (a scene's ambience may run on past a chapter's end).
  const clip = (b: { start: number; seconds: number }, track: { start: number; seconds: number }) => {
    const from = Math.max(b.start, track.start);
    const to = Math.min(b.start + b.seconds, track.start + track.seconds);
    return { from, seconds: Math.max(0, to - from) };
  };
  // A band's stretches that fall in a track (a scene may run on past a chapter's end).
  const bandsOver = (key: string, track: { start: number; seconds: number }) =>
    (laid?.bands[key] ?? []).filter((b) => b.start < track.start + track.seconds && b.start + b.seconds > track.start);
  // A band with `run`: its strip's button runs the item action, as "Draft selected" would, for every item holding the band's value (all its
  // stretches, in every track); none when the item action cannot run here or none of them has a value to send.
  type BandSpec = NonNullable<TimelineSpec["spine"]["bands"]>[number];
  const bandRun = (band: BandSpec, b: { slug: string; title: string }) => {
    if (!band.run || !itemRun || !laid || !spec) return null;
    const keys = bandItemKeys(laid.items, laid.bands[band.id ?? band.field] ?? [], b.slug);
    if (!keys.length) return null;
    return {
      run: JSON.stringify({ workflow: itemRun.workflow, inputs: { ...itemRun.base, [itemRun.item]: keys.join(",") } }),
      label: `${itemRun.label} of ${(band.title ?? band.entry_type.replace(/-/g, " ")).toLowerCase()} ${b.title}`,
      words: bandRunWords(itemRun.label, spec.spine.entry_type.replace(/-/g, " "), keys.length, b.title),
    };
  };
  // What an item is picked by (shown in the pick bar, and sent by "Draft selected"): its `spine.run` value; with only a band's `assign`, its
  // number or title. Undefined: it cannot be picked (a title card).
  const pickKey = (item: Item): string | undefined => {
    if (item.card) return undefined;
    if (itemRun) return item.key || undefined;
    return assigns.length ? (item.number !== null ? String(item.number) : item.title) : undefined;
  };
  const coversIn = (lane: LaneSpec, track: { start: number; seconds: number }) =>
    (laid?.covers[lane.id] ?? []).filter((c) => c.start < track.start + track.seconds && c.start + c.seconds > track.start);
  const marksIn = (lane: LaneSpec, track: { start: number; seconds: number }) =>
    (laid?.marks[lane.id] ?? []).filter((m) => m.start < track.start + track.seconds && m.start + m.seconds > track.start);
  // A bed's level steps as bars inside its block, as a share of the loudest of them (a block of 40 s with a silent beat in the middle).
  const stepBars = (b: Bed, track: { start: number; seconds: number }) => {
    const from = clip(b, track);
    const top = Math.max(b.volume, ...b.steps.map((st) => st.volume), 0.01);
    const bars = b.steps
      .map((st) => ({ ...st, ...clip(st, track) }))
      .filter((st) => st.seconds > 0 && from.seconds > 0)
      .map((st) => ({ left: ((st.from - from.from) / from.seconds) * 100, width: (st.seconds / from.seconds) * 100, height: (st.volume / top) * 100, volume: st.volume, start: st.start, end: st.start + st.seconds, source: st.source, by: st.by, muffled: st.muffled, ramp: st.ramp ?? 0, rampPct: ((st.ramp ?? 0) / from.seconds) * 100, slope: null as null | { left: number; width: number; from: number; to: number } }));
    // A bed that holds one level the whole way (a scene's ambience) has no steps, but its level is drawn all the same, as one bar on a scale of 0 to 100%.
    if (!b.steps.length && from.seconds > 0 && b.volume > 0) {
      bars.push({ left: 0, width: 100, height: Math.max(b.volume * 100, 8), volume: b.volume, start: b.start, end: b.start + b.seconds, source: undefined, by: undefined, muffled: b.muffled, ramp: 0, rampPct: 0, slope: null });
    }
    // Where the level eases from one step to the next (centred on the cut), the two bars stop short of the cut and a slope joins them.
    for (let i = 1; i < bars.length; i++) {
      const [prev, cur] = [bars[i - 1], bars[i]];
      if (cur.rampPct <= 0) continue;
      const half = Math.min(cur.rampPct / 2, prev.width, cur.width);
      prev.width -= half;
      cur.left += half;
      cur.width -= half;
      cur.slope = { left: cur.left - 2 * half, width: 2 * half, from: Math.max(prev.height, prev.volume === 0 ? 0 : 8), to: Math.max(cur.height, cur.volume === 0 ? 0 : 8) };
    }
    return bars;
  };
  // A bed's fades as ramps at the ends of its block, as a share of the block drawn (a block clipped to a chapter has no ramp where it was cut).
  const fadeRamps = (b: Bed, track: { start: number; seconds: number }) => {
    const from = clip(b, track);
    if (from.seconds <= 0) return { inPct: 0, outPct: 0 };
    const cutAtStart = from.from > b.start + 1e-6;
    const cutAtEnd = from.from + from.seconds < b.start + b.seconds - 1e-6;
    return { inPct: cutAtStart ? 0 : Math.min(100, (b.fadeIn / from.seconds) * 100), outPct: cutAtEnd ? 0 : Math.min(100, (b.fadeOut / from.seconds) * 100) };
  };
  // Dead air or a duck as a stretch over a bed lane (ambience, music): what the film does to them there. It moves nothing.
  const mixesIn = (track: { start: number; seconds: number; items: Item[] }) => mixStretches(track.items).filter((m) => clip(m, track).seconds > 0);
  const bedsIn = (lane: LaneSpec, track: { start: number; seconds: number }) =>
    (laid?.beds[lane.id] ?? []).filter((b) => b.start < track.start + track.seconds && b.start + b.seconds > track.start);

  return { clip, bandsOver, bandRun, pickKey, coversIn, marksIn, stepBars, fadeRamps, mixesIn, bedsIn };
}
