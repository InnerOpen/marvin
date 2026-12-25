/**
 * A `timeline` view, laid out: the entries a package's view definition names (services/blueprints/views.py), as positions in time.
 *
 * The spine (a story's beats) runs end to end; each item lasts as long as the renderer will cut it: an item with timed pieces in its lanes
 * (lines) lasts `lead + Σ piece seconds + gap × (pieces − 1) + tail`, an item with none lasts `hold`. A piece with no recording yet is
 * *estimated* from its text at a reading pace, so the timeline is useful before anything is recorded and firms up as takes land. Pure:
 * nothing here fetches; the page hands in rows and gets back what to draw.
 *
 * The layout is in the modules below, by concern; import from here.
 */

export * from "./timelineTypes.ts";
export * from "./timelineRead.ts";
export * from "./timelineLayout.ts";
export * from "./timelineCutIn.ts";
export * from "./timelineBeds.ts";
export * from "./timelineParts.ts";
export * from "./timelineStrip.ts";
export * from "./timelinePlay.ts";
export * from "./timelineClock.ts";
