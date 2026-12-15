// biome-ignore-all lint/suspicious/useIterableCallbackReturn: moved as written from the page's script, which Biome does not lint.
// biome-ignore-all lint/suspicious/noDocumentCookie: moved as written from the page's script, which Biome does not lint.
// A timeline's controls that do not move the playhead: folding them away, zoom, picture size, and today on a view placed by date.

import { iconSvg } from "./icons";
import type { unitOf } from "./timeline";
import { type DateUnit, nowMark, wallAt, wallNow } from "./timelineDates";
import type { timeWords } from "./timelineUnits";

export interface Strip {
  total: number;
  /** Where a view placed by date starts; null for one that counts from zero. */
  origin: number | null;
  viewUnit: ReturnType<typeof unitOf>;
  timeText: ReturnType<typeof timeWords>;
  /** What the folded controls keep, in words. */
  foldsTo: string;
  tracks: { start: number; seconds: number; last: boolean; inner: HTMLElement | null; scroll: HTMLElement | null; head: HTMLElement | null }[];
}

export function mountTimelineControls(root: HTMLElement, { total, origin, viewUnit, timeText, foldsTo, tracks }: Strip) {
  const zoomButtons = [...root.querySelectorAll<HTMLButtonElement>("[data-zoom]")];
  const zoomKey = `tl-zoom:${location.pathname}`;
  // On a phone the controls are one bar fixed to the screen: it folds down to Play and the clock (and a button to open it again), so the
  // timeline has the room. Remembered, for the next visit.
  const foldKey = "tl-controls-folded";
  const bar = root.querySelector<HTMLElement>(".tl-actions");
  const foldButton = root.querySelector<HTMLButtonElement>("[data-fold]");
  const setFolded = (on: boolean) => {
    bar?.classList.toggle("is-folded", on);
    root.classList.toggle("controls-folded", on);
    if (!foldButton) return;
    foldButton.setAttribute("aria-expanded", on ? "false" : "true");
    foldButton.innerHTML = iconSvg(on ? "chevron-up" : "chevron-down");
    foldButton.setAttribute("aria-label", on ? "Show all the controls" : `Fold the controls down to ${foldsTo}`);
    foldButton.title = on ? "Show all the controls" : `Fold the controls down to ${foldsTo}, to see more of the timeline`;
  };
  foldButton?.addEventListener("click", () => {
    const on = !bar?.classList.contains("is-folded");
    setFolded(on);
    try {
      localStorage.setItem(foldKey, on ? "1" : "0");
    } catch {
      /* a private window forgets it, nothing more */
    }
  });
  try {
    setFolded(localStorage.getItem(foldKey) === "1");
  } catch {
    /* same */
  }
  let zoom = 1;
  // Zoom: the strip is `zoom` pages wide (never under the floor the shortest beat needs); what sits under the middle of the box stays there.
  const setZoom = (level: number) => {
    zoom = level;
    for (const { inner, scroll } of tracks) {
      if (!inner || !scroll) continue;
      const box = scroll.clientWidth;
      const middle = (scroll.scrollLeft + box / 2) / Math.max(1, inner.offsetWidth);
      inner.style.width = `${Number(inner.dataset.share || "1") * level * 100}%`;
      inner.dataset.zoom = String(level);
      scroll.scrollLeft = Math.max(0, middle * inner.offsetWidth - box / 2);
    }
    zoomButtons.forEach((b) => b.setAttribute("aria-pressed", Number(b.dataset.zoom) === level ? "true" : "false"));
    try {
      localStorage.setItem(zoomKey, String(level));
    } catch {
      /* a private window forgets the zoom, nothing more */
    }
  };
  const levels = zoomButtons.map((b) => Number(b.dataset.zoom)).filter(Boolean);
  zoomButtons.forEach((b) => b.addEventListener("click", () => setZoom(Number(b.dataset.zoom))));
  const stepZoom = (dir: 1 | -1) => {
    const i = levels.indexOf(zoom);
    const next = levels[Math.min(levels.length - 1, Math.max(0, i + dir))];
    if (next && next !== zoom) setZoom(next);
  };
  try {
    const kept = Number(localStorage.getItem(zoomKey));
    if (levels.includes(kept) && kept !== 1) setZoom(kept);
  } catch {
    /* same */
  }
  // Picture size: the strip's cards take this height (the frame follows, in the story's shape) and the strip never gets narrower than the shape needs.
  const sizeButtons = [...root.querySelectorAll<HTMLButtonElement>("[data-size]")];
  const sizeKey = `tl-size:${location.pathname}`;
  const heights: Record<string, number> = JSON.parse(root.dataset.sizes || "{}");
  const shapeNow = Number(root.dataset.shape) || null;
  const setSize = (key: string) => {
    const h = heights[key];
    if (!h) return;
    root.style.setProperty("--tl-h", `${h}px`);
    const floor = Math.max(72, shapeNow ? Math.round(h * shapeNow) : 0);
    for (const { inner } of tracks) {
      const shortest = Number(inner?.dataset.shortest);
      const total = Number(inner?.dataset.total);
      if (inner && Number.isFinite(shortest) && shortest > 0 && total > 0) inner.style.minWidth = `${Math.ceil((floor / shortest) * total)}px`;
    }
    sizeButtons.forEach((b) => b.setAttribute("aria-pressed", b.dataset.size === key ? "true" : "false"));
    try {
      localStorage.setItem(sizeKey, key);
    } catch {
      /* a private window forgets the size, nothing more */
    }
  };
  sizeButtons.forEach((b) => b.addEventListener("click", () => setSize(b.dataset.size || "s")));
  try {
    const kept = localStorage.getItem(sizeKey);
    if (kept && kept !== "s") setSize(kept);
  } catch {
    /* same */
  }
  // Placed by date: the server reads a moment with a zone in the viewer's zone, kept in a cookie (and the page is read once more when it
  // was read in another); today (or now) is drawn from the viewer's own clock, and the page opens on it, else on the first thing drawn.
  if (origin !== null) {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    document.cookie = `marvin.tz=${encodeURIComponent(zone)}; path=/; max-age=31536000; samesite=lax`;
    const RELOADED = "tl-zone-reloaded";
    try {
      if (root.dataset.zoned !== undefined && root.dataset.zone !== zone && !sessionStorage.getItem(RELOADED)) {
        sessionStorage.setItem(RELOADED, "1");
        location.reload();
      }
    } catch {
      /* without storage the page stays as read, in the zone it names */
    }
    const unit = viewUnit as DateUnit;
    const today = nowMark({ origin, end: wallAt(total, origin, unit) }, unit, wallNow());
    const drawn = [...root.querySelectorAll<HTMLElement>("[data-item][data-start], .tl-piece[data-from]")].map((el) => Number(el.dataset.start ?? el.dataset.from));
    const target = today?.start ?? (drawn.length ? Math.min(...drawn) : 0);
    for (const { inner, scroll, seconds, start } of tracks) {
      const mark = inner?.querySelector<HTMLElement>("[data-today]");
      if (mark && today && seconds > 0) {
        mark.hidden = false;
        mark.style.left = `${((today.start - start) / seconds) * 100}%`;
        mark.style.width = today.seconds > 0 ? `${(today.seconds / seconds) * 100}%` : "";
        mark.classList.toggle("is-day", today.seconds > 0);
        mark.title = today.seconds > 0 ? `Today: ${timeText.position(today.start)}` : `Now: ${timeText.position(today.start)}`;
      }
      if (inner && scroll && seconds > 0) scroll.scrollLeft = Math.max(0, ((target - start) / seconds) * inner.offsetWidth - scroll.clientWidth / 3);
    }
  }

  return { stepZoom };
}
