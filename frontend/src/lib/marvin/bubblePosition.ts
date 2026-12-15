// The assistant bubble's place on screen: where the panel opens, dragging, tucking into an edge (with its peeks), and stepping aside
// while a touch screen scrolls. The pure arithmetic is in ./position; this wires it to the bubble's elements.

import { type CharacterEvent, dragDirection } from "./character";
import {
  type BubbleSpot,
  clampSpot,
  DEFAULT_SPOT,
  hiddenAfterScroll,
  type Inset,
  PEEK_OUT_MS,
  parseSpot,
  parseTuck,
  peekEveryMs,
  SCROLL_IDLE_MS,
  spotFromRect,
  type Tuck,
  tuckAt,
  tuckEdge,
  tuckedPosition,
} from "./position";

export interface BubbleParts {
  root: HTMLElement;
  toggle: HTMLElement;
  panel: HTMLElement;
  reducedMotion: boolean;
  /** Tells the animated character what happens to it. */
  cue: (event: CharacterEvent) => void;
  /** Where each character image's drawing sits in its frame, as the AI settings have it now. */
  insets: () => Record<string, Inset>;
  openPanel: () => void;
  closePanel: () => void;
}

export function mountBubblePosition({ root, toggle, panel, reducedMotion, cue, insets, openPanel, closePanel }: BubbleParts) {
  // Open the panel on the side of the button with the most room (he may be dragged anywhere).
  const PANEL_GAP = 12; // between the button (icon or character) and the panel
  function placePanel() {
    const r = toggle.getBoundingClientRect();
    const below = r.top < window.innerHeight / 2;
    const leftSide = r.left < window.innerWidth / 2;
    const offset = `${toggle.offsetHeight + PANEL_GAP}px`;
    panel.style.top = below ? offset : 'auto';
    panel.style.bottom = below ? 'auto' : offset;
    panel.style.left = leftSide ? '0' : 'auto';
    panel.style.right = leftSide ? 'auto' : '0';
  }

  // ── Drag the bubble around (pointer events; click vs drag disambiguated) ──
  // It rests at a viewport-relative spot (see @/lib/marvin/position): bottom-left by default,
  // otherwise wherever it was dropped, anchored to the nearest edges and kept on screen.
  const POS_KEY = 'marvin.pos';
  let dragging = false, moved = false, sx = 0, sy = 0, ox = 0, oy = 0;
  let lastX = 0; // where the character last turned to face, for its running direction

  const viewport = () => ({ width: document.documentElement.clientWidth, height: window.innerHeight });
  const bubbleBox = () => ({ width: toggle.offsetWidth, height: toggle.offsetHeight });

  function applySpot(s: BubbleSpot) {
    // env() keeps it clear of a notch or home indicator where the page extends under one.
    root.style.left = s.x === 'left' ? `max(${s.dx}px, env(safe-area-inset-left, 0px))` : 'auto';
    root.style.right = s.x === 'right' ? `max(${s.dx}px, env(safe-area-inset-right, 0px))` : 'auto';
    root.style.top = s.y === 'top' ? `max(${s.dy}px, env(safe-area-inset-top, 0px))` : 'auto';
    root.style.bottom = s.y === 'bottom' ? `max(${s.dy}px, env(safe-area-inset-bottom, 0px))` : 'auto';
  }

  function readSpot(): BubbleSpot {
    let raw: unknown = null;
    try { raw = JSON.parse(localStorage.getItem(POS_KEY) || 'null'); } catch { /* bad or blocked storage */ }
    return parseSpot(raw, bubbleBox(), viewport());
  }
  function saveSpot(s: BubbleSpot) {
    try { localStorage.setItem(POS_KEY, JSON.stringify(s)); } catch { /* private window: lasts this page */ }
  }

  // ── Tucked into an edge (@/lib/marvin/position): dragged mostly off a side and let go, only a sliver stays on
  // screen. A tap, or a drag, brings it back out; a reply that arrives meanwhile makes the sliver pulse.
  const TUCK_KEY = 'marvin.tuck';
  let tuck: Tuck | null = null;
  function readTuck(): Tuck | null {
    try { return parseTuck(JSON.parse(localStorage.getItem(TUCK_KEY) || 'null'), bubbleBox(), viewport()); } catch { return null; }
  }
  function applyTuck(t: Tuck, peeking = false) {
    const playing = toggle.querySelector<HTMLImageElement>('img.marvin-character')?.getAttribute('src');
    const { left, top } = tuckedPosition(t, bubbleBox(), viewport(), peeking, playing ? insets()[playing] : null);
    root.classList.toggle('peeking', peeking);
    Object.assign(root.style, { left: `${left}px`, top: `${top}px`, right: 'auto', bottom: 'auto' });
    root.classList.add('tucked');
    root.dataset.edge = t.edge;
  }
  function tuckInto(t: Tuck) {
    if (panel.classList.contains('open')) closePanel();
    tuck = t;
    applyTuck(t);
    try { localStorage.setItem(TUCK_KEY, JSON.stringify(t)); } catch { /* lasts this page */ }
    schedulePeek();
  }

  // Now and then the tucked bubble comes out (all of it, for a couple of seconds, playing the peek for its edge) and
  // slides back. Not while the page scrolls or is in the background, never with reduced motion.
  let peekTimer: number | undefined;
  let lastScrollAt = 0;
  document.addEventListener('scroll', () => { lastScrollAt = Date.now(); }, { capture: true, passive: true });
  function schedulePeek() {
    window.clearTimeout(peekTimer);
    if (!tuck || reducedMotion) return;
    peekTimer = window.setTimeout(peek, peekEveryMs(window.__MARVIN_RUNTIME__?.bubblePeekSeconds));
  }
  function peek() {
    if (!tuck) return;
    if (document.hidden || dragging || Date.now() - lastScrollAt < PEEK_OUT_MS) { schedulePeek(); return; }
    // The edge's own peek first, so the bubble comes out sized for that animation (reclamp re-places it if the
    // image is still on its way), then out it slides.
    cue(`peek_${tuck.edge}` as CharacterEvent);
    requestAnimationFrame(() => { if (tuck) applyTuck(tuck, true); });
    peekTimer = window.setTimeout(() => {
      if (tuck) applyTuck(tuck);
      schedulePeek();
    }, PEEK_OUT_MS);
  }
  /** Back out to where it last rested. */
  function untuck() {
    if (!tuck) return;
    window.clearTimeout(peekTimer);
    spot = clampSpot(tuck.restore, bubbleBox(), viewport());
    tuck = null;
    root.classList.remove('tucked', 'tuck-pulse', 'peeking');
    delete root.dataset.edge;
    applySpot(spot);
    try { localStorage.removeItem(TUCK_KEY); } catch { /* nothing stored */ }
  }

  let spot = readSpot();
  applySpot(spot);
  tuck = readTuck();
  if (tuck) {
    // Straight into its edge on load: no slide from where it rested (it would flash across the screen).
    root.classList.add('no-slide');
    applyTuck(tuck);
    schedulePeek();
    requestAnimationFrame(() => requestAnimationFrame(() => root.classList.remove('no-slide')));
  }
  // The character swaps in after load and the window can change size or rotate: re-clamp the
  // remembered spot to what fits now (without overwriting it, so it springs back on a bigger screen).
  function reclamp() {
    if (dragging) return;
    // A peek's animation can differ in size from idle: placed again, it stays out.
    if (tuck) { applyTuck(tuck, root.classList.contains('peeking')); return; }
    applySpot(clampSpot(spot, bubbleBox(), viewport()));
    if (panel.classList.contains('open')) placePanel();
  }
  window.addEventListener('resize', reclamp);
  new ResizeObserver(reclamp).observe(toggle);

  // Pressing the tab of a tucked bubble pulls it out right under the finger, mid-gesture: keep dragging it, or let
  // go and it stays there (that press isn't also a tap that opens it).
  let pulledOut = false;
  function pullOutUnder(x: number, y: number) {
    const box = bubbleBox();
    window.clearTimeout(peekTimer);
    tuck = null;
    root.classList.remove('tucked', 'tuck-pulse', 'peeking');
    delete root.dataset.edge;
    try { localStorage.removeItem(TUCK_KEY); } catch { /* nothing stored */ }
    spot = spotFromRect(x - box.width / 2, y - box.height / 2, box, viewport());
    applySpot(spot);
    saveSpot(spot);
    pulledOut = true;
  }

  toggle.addEventListener('pointerdown', (e) => {
    dragging = true; moved = false;
    if (tuck) pullOutUnder(e.clientX, e.clientY);
    const r = toggle.getBoundingClientRect();
    ox = r.left; oy = r.top; sx = e.clientX; sy = e.clientY; lastX = e.clientX;
    toggle.setPointerCapture(e.pointerId);
  });
  toggle.addEventListener('pointermove', (e) => {
    if (!dragging) return;
    const dx = e.clientX - sx, dy = e.clientY - sy;
    if (!moved && Math.abs(dx) + Math.abs(dy) > 4) moved = true;
    if (!moved) return;
    if (tuck) { // pulled out of its edge: it comes back under the finger
      tuck = null;
      window.clearTimeout(peekTimer);
      root.classList.remove('tucked', 'tuck-pulse', 'peeking');
      try { localStorage.removeItem(TUCK_KEY); } catch { /* nothing stored */ }
    }
    applySpot(spotFromRect(ox + dx, oy + dy, bubbleBox(), viewport()));
    // The bubble stays on screen while dragged; where the finger has taken it (past an edge or not) decides a tuck.
    root.classList.toggle('will-tuck', tuckEdge(ox + dx, oy + dy, bubbleBox(), viewport()) !== null);
    if (panel.classList.contains('open')) placePanel();
    const facing = dragDirection(e.clientX - lastX);
    if (facing) { cue(facing); lastX = e.clientX; }
  });
  toggle.addEventListener('pointerup', (e) => {
    if (!dragging) return;
    dragging = false;
    toggle.releasePointerCapture(e.pointerId);
    root.classList.remove('will-tuck');
    if (moved) {
      cue('drop'); // let go: stop walking, whether it rests here or tucks into an edge
      const left = ox + e.clientX - sx, top = oy + e.clientY - sy;
      const edge = tuckEdge(left, top, bubbleBox(), viewport());
      if (edge) {
        tuckInto(tuckAt(edge, left, top, bubbleBox(), viewport(), spot)); // comes back to where it rested before
        return;
      }
      const r = toggle.getBoundingClientRect();
      spot = spotFromRect(r.left, r.top, bubbleBox(), viewport());
      applySpot(spot);
      saveSpot(spot);
    }
  });
  // Double-click puts him back in his default corner.
  toggle.addEventListener('dblclick', () => {
    untuck();
    spot = clampSpot(DEFAULT_SPOT, bubbleBox(), viewport());
    applySpot(spot);
    try { localStorage.removeItem(POS_KEY); } catch { /* nothing stored */ }
    if (panel.classList.contains('open')) placePanel();
  });

  toggle.addEventListener('click', () => {
    if (moved) { moved = false; pulledOut = false; return; } // it was a drag, not a click
    if (pulledOut) { pulledOut = false; return; } // that press pulled it out of its edge; the next tap opens it
    if (tuck) { untuck(); return; } // keyboard: Enter on a tucked bubble brings it back
    panel.classList.contains('open') ? closePanel() : openPanel();
  });

  // ── Out of the way while scrolling, on touch screens (@/lib/marvin/position): a real scroll down moves the bubble
  // aside; a scroll back up, or a moment without scrolling, brings it back. Not while it's open, dragged or tucked.
  if (window.matchMedia('(pointer: coarse)').matches) {
    const lastTop = new WeakMap<object, number>();
    let away = false;
    let idle: number | undefined;
    const setAway = (on: boolean) => { away = on; root.classList.toggle('scroll-away', on); };
    document.addEventListener('scroll', (e) => {
      const target = e.target === document ? document.scrollingElement : (e.target as Element | null);
      if (!target || root.contains(target) || dragging || tuck || panel.classList.contains('open')) return;
      const top = (target as Element).scrollTop;
      const delta = top - (lastTop.get(target) ?? top);
      lastTop.set(target, top);
      setAway(hiddenAfterScroll(delta, away));
      window.clearTimeout(idle);
      if (away) idle = window.setTimeout(() => setAway(false), SCROLL_IDLE_MS);
    }, { capture: true, passive: true });
  }

  return { placePanel, untuck, isTucked: () => tuck !== null };
}
