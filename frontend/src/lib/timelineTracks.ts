// A timeline view's tracks: one for the story or one a chapter, how wide each is drawn, its rows and its ruler's ticks.

import {
  type Group,
  type Item,
  type Layout,
  type Piece,
  type TimelineSpec,
  minInnerWidth,
  percent,
  stackRows,
} from "./timeline";
import { dayLabelPx } from "./timelineDates";

export interface Track {
  id: string | null;
  title: string;
  start: number;
  seconds: number;
  items: Item[];
  groups: Group[];
}

export function timelineTracks({ spec, laid, shape, dates, dateSpan, viewerLocale, url }: { spec: TimelineSpec | null; laid: Layout | null; shape: number | null; dates: Layout["dates"] | null; dateSpan: { origin: number; end: number } | null; viewerLocale: string | undefined; url: URL }) {
  // Placed by date, items that overlap stack on rows of the strip (the fewest that fit), and so do a lane's pieces on its rows.
  // A cut-in lies over the film: on a row of its own under the pictures it covers (the next, if it comes in before one has gone, over it).
  const stripRows = (track: { items: Item[] }) => (dates ? stackRows(track.items.map((i) => ({ start: i.onScreen.start, seconds: i.onScreen.seconds })), 0) : track.items.some((i) => i.cutIn) ? track.items.map((i) => (i.cutIn ? 1 : 0)) : []);
  // One track for the whole story, or (`?stack=chapters`) one track per chapter, each with its own ruler and lanes, stacked down the page.
  const stackable = !!spec?.spine.group && (laid?.groups.length ?? 0) > 1;
  const stacked = stackable && url.searchParams.get("stack") === "chapters";
  const tracks: Track[] = !laid
    ? []
    : stacked
      ? laid.groups.map((g) => ({ id: g.id, title: g.title, start: g.start, seconds: g.seconds, items: g.items, groups: [g] }))
      : [{ id: null, title: "", start: 0, seconds: laid.total, items: laid.items, groups: laid.groups }];
  const pctIn = (track: Track, seconds: number) => percent(seconds - track.start, track.seconds);
  const rowsOfStrip = new Map(tracks.map((t) => [t, stripRows(t)] as const));
  const stripStyle = (track: Track) => {
    const rows = Math.max(0, ...(rowsOfStrip.get(track) ?? [])) + 1;
    const own = [shape ? `--tl-shape:${shape}` : "", rows > 1 ? `--tl-rows:${rows}` : ""].filter(Boolean).join(";");
    return own || undefined;
  };
  const stripRowOf = (track: Track, item: Item) => rowsOfStrip.get(track)?.[track.items.indexOf(item)] ?? 0;
  // Where an item's picture is up as the strip draws it: its turn in the run of pictures; a cut-in's, the time it lies over them (cut to the track).
  const upIn = (track: Track, item: Item): { start: number; seconds: number } => {
    const c = item.cutIn;
    if (!c) return item.onScreen;
    const from = Math.max(c.start, track.start);
    return { start: from, seconds: Math.max(0, Math.min(c.start + c.seconds, track.start + track.seconds) - from) };
  };
  // Stacked tracks share one scale: the longest chapter fills the page and a shorter one is proportionally shorter, so rows compare honestly.
  const longest = Math.max(1e-9, ...tracks.map((t) => t.seconds));
  const share = (track: Track) => (stacked ? track.seconds / longest : 1);
  // How many numbered ticks the ruler aims for: about ten to a page, and the strip is wider than the page when its shortest beat needs room (a long story of short
  // beats is several pages wide), so count the pages it really takes (taking a page as 1400 px), not just its share of the longest track.
  const PAGE_PX = 1400;
  // Placed by date, a `start` lane's piece is drawn as long as it lasts (an 8-hour shift is a third of its day), so the strip is never narrower
  // than its shortest one needs to be a card you can read and click, as for an item: a week of short shifts is wider than the page.
  const datedPieces = dates ? Object.values(dates.lanes).flat() : [];
  // The cards are where the pictures are up (a picture lead brings one in before its words); an overlay that comes in on a word is drawn as narrow
  // as it is, so it never widens the strip. Nor does a cut-in: its own turn is empty (a short one handed over to the next would make a very wide strip).
  const sized = (items: Item[]) => [...items.filter((i) => !i.overlay).map((i) => ({ seconds: i.onScreen.seconds })), ...datedPieces.map((p) => ({ seconds: p.seconds }))];
  // In a plan a short piece is drawn at least wide enough to read its name (a one-minute cue in a day-long agenda would be a sliver), and pieces
  // closer than that stack on rows. What that width spans in the view's unit is counted at the narrowest the strip is drawn, so two never overlap;
  // a piece across its whole item (a post on its day) is as wide as its card already.
  const PLAN_PIECE_PX = 120;
  const planRows = (pieces: Piece[], track: Track) => {
    const least = (PLAN_PIECE_PX * track.seconds) / Math.max(1, minInnerWidth(sized(track.items), track.seconds));
    // given last to first, so pieces that start together stack in their own order (the moderator above the panel, the first post on top)
    const rows = stackRows(pieces.map((p) => ({ start: p.start, seconds: p.spans ? p.seconds : Math.max(p.seconds, least) })).reverse());
    return rows.reverse();
  };
  const tickWant = (track: Track) => Math.max(3, Math.round(10 * Math.max(share(track), minInnerWidth(sized(track.items), track.seconds) / PAGE_PX)));
  // As many dates on the ruler ("Mon 16 Nov") as fit in the strip at its narrowest (on a phone), more as it is zoomed.
  const dateWant = (track: Track) => Math.max(3, Math.floor(minInnerWidth(sized(track.items), track.seconds) / dayLabelPx(dateSpan!, viewerLocale)));
  const stackHref = (on: boolean) => {
    const u = new URL(url);
    if (on) u.searchParams.set("stack", "chapters");
    else u.searchParams.delete("stack");
    return `${u.pathname}${u.search}`;
  };

  return { stripRows, stackable, stacked, tracks, pctIn, rowsOfStrip, stripStyle, stripRowOf, upIn, longest, share, PAGE_PX, datedPieces, sized, PLAN_PIECE_PX, planRows, tickWant, dateWant, stackHref };
}
