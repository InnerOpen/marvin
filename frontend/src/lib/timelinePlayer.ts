// biome-ignore-all lint/suspicious/useIterableCallbackReturn: moved as written from the page's script, which Biome does not lint.
// What makes a timeline view move in the browser. The page draws it; this plays it and wires its controls.

import { iconSvg } from "./icons";
import { type Jump, type Overlay, gainAt, jumpTo, placeIn, unitOf } from "./timeline";
import { mountTimelineControls } from "./timelineControls";
import type { DateUnit } from "./timelineDates";
import { mountTimelinePicking } from "./timelinePicking";
import { mountRunControls } from "./timelineRunControls";
import { dateWords, timeWords } from "./timelineUnits";

// The player: walks the cues (each a stretch of time, with a take to play or silence to wait), moves the playhead and lights the item and
// piece under it. Nothing is stitched: a story plays from its takes as they are, and improves as takes land.
interface Cue { item: string; piece: string | null; lane: string | null; start: number; seconds: number; audio: string | null }

export function mountTimelinePlayer() {
  const root = document.querySelector<HTMLElement>(".tl");
  const cuesEl = root?.querySelector<HTMLScriptElement>("script[data-cues]");
  if (root && cuesEl) {
    const cues: Cue[] = JSON.parse(cuesEl.textContent || "[]");
    const overlays: Overlay[] = JSON.parse(root.querySelector<HTMLScriptElement>("script[data-overlays]")?.textContent || "[]");
    // Sounds and beds play over the lines: each starts when the playhead reaches it (joining mid-way after a seek), stops at its end or on pause.
    const live = new Map<number, HTMLAudioElement>();
    // Mute by lane, like a mixer: a muted lane's sounds still run (so unmuting mid-way lands in the right place) at level 0.
    const muteKey = `tl-mute:${location.pathname}`;
    const muted = new Set<string>();
    try {
      JSON.parse(localStorage.getItem(muteKey) || "[]").forEach((id: string) => muted.add(id));
    } catch {
      /* nothing remembered */
    }
    const levelOf = (o: Overlay) => (muted.has(o.lane) ? 0 : Math.max(0, Math.min(1, o.volume)));
    const applyMutes = () => {
      root.querySelectorAll<HTMLButtonElement>("[data-mute]").forEach((b) => {
        const on = muted.has(b.dataset.mute || "");
        b.setAttribute("aria-pressed", on ? "true" : "false");
        b.innerHTML = iconSvg(on ? "volume-x" : "volume-2");
        b.closest(".tl-lane")?.classList.toggle("is-muted", on);
      });
      for (const [i, el] of live) el.volume = levelOf(overlays[i]);
      const cue = cues[cueIndex];
      audio.muted = !!cue?.lane && muted.has(cue.lane);
    };
    root.querySelectorAll<HTMLButtonElement>("[data-mute]").forEach((b) =>
      b.addEventListener("click", () => {
        const id = b.dataset.mute || "";
        if (muted.has(id)) muted.delete(id);
        else muted.add(id);
        try {
          localStorage.setItem(muteKey, JSON.stringify([...muted]));
        } catch {
          /* fine */
        }
        applyMutes();
      }),
    );
    const syncOverlays = (t: number, on: boolean) => {
      overlays.forEach((o, i) => {
        const end = o.seconds > 0 ? o.start + o.seconds : Infinity;
        const due = on && t >= o.start && t < end;
        const a = live.get(i);
        if (due && a) a.volume = levelOf(o) * gainAt(o, t); // its fades and its dip under speech, as the render does them
        if (due && !a) {
          const el = new Audio(o.audio);
          el.volume = levelOf(o) * gainAt(o, t);
          el.loop = o.loop;
          const offset = t - (o.origin ?? o.start); // a bed cut into level steps keeps its place in the file across them
          el.addEventListener("loadedmetadata", () => {
            if (!el.duration || !Number.isFinite(el.duration)) return;
            if (o.loop) el.currentTime = offset % el.duration;
            else if (offset < el.duration) el.currentTime = offset;
            else el.pause();
          });
          el.addEventListener("ended", () => live.delete(i));
          el.play().catch(() => live.delete(i));
          live.set(i, el);
        } else if (!due && a) {
          a.pause();
          live.delete(i);
        }
      });
    };
    const total = Number(root.dataset.total || "0");
    // the clock reads and writes the view's unit; placed by date, a date ("Mon 16 Nov")
    const origin = root.dataset.origin === undefined ? null : Number(root.dataset.origin);
    const viewUnit = unitOf({ unit: root.dataset.unit });
    const timeText = origin === null ? timeWords(viewUnit) : dateWords(viewUnit as DateUnit, origin, root.dataset.locale);
    const foldsTo = timeText.unit === "seconds" ? "Play and the clock" : "the clock";
    const playBtn = root.querySelector<HTMLButtonElement>("[data-play]");
    // Each track (the whole story, or one chapter when stacked) has its own box, strip and playhead; the playhead shows in the track holding `at`.
    const tracks = [...root.querySelectorAll<HTMLElement>("[data-track]")].map((el, i, all) => ({
      start: Number(el.dataset.start || "0"),
      seconds: Number(el.dataset.seconds || "0"),
      last: i === all.length - 1,
      inner: el.querySelector<HTMLElement>(".tl-inner"),
      scroll: el.querySelector<HTMLElement>("[data-scroll]"),
      head: el.querySelector<HTMLElement>("[data-playhead]"),
    }));
    const trackAt = (t: number) => tracks.find((k) => t >= k.start && (t < k.start + k.seconds || (k.last && t <= k.start + k.seconds)));
    const audio = new Audio();
    const { stepZoom } = mountTimelineControls(root, { total, origin, viewUnit, timeText, foldsTo, tracks });

    let at = 0; // seconds into the timeline
    let playing = false;
    let frame = 0;
    let cueIndex = -1;
    let cueStartedAt = 0; // wall clock, for silent stretches

    const cueAt = (t: number) => cues.findIndex((c) => t >= c.start && t < c.start + c.seconds);
    // What lights is what the playhead is over, by where each thing is drawn: a card while its picture is up (a picture lead or a nudge moves that from
    // its sound), and every line or sound heard at that moment, nudged or laid over another, not only the one the walk plays in turn.
    const lights = Array.from(root.querySelectorAll<HTMLElement>("[data-item][data-start][data-end]"), (el) => ({ el, from: Number(el.dataset.start), to: Number(el.dataset.end) }));
    const heard = Array.from(root.querySelectorAll<HTMLElement>(".tl-piece[data-from][data-to]"), (el) => ({ el, from: Number(el.dataset.from), to: Number(el.dataset.to) }));
    const light = (t: number) => {
      for (const { el, from, to } of lights) el.classList.toggle("is-now", t >= from && t < to);
      for (const { el, from, to } of heard) el.classList.toggle("is-now", t >= from && t < to);
      root.querySelectorAll<HTMLElement>(".tl-bed").forEach((el) => el.classList.toggle("is-now", playing && t >= Number(el.dataset.start) && t < Number(el.dataset.end)));
    };
    // Where each item starts and what it is called (a beat's number): for the clock's "how far into this beat" and for jumping between them.
    const itemMarks = Array.from(root.querySelectorAll<HTMLElement>("[data-item][data-start]"), (item) => ({ start: Number(item.dataset.start), sound: Number(item.dataset.soundStart ?? item.dataset.start), name: item.dataset.name || "" }));
    const itemStarts = itemMarks.map((m) => m.start);
    const soundStarts = itemMarks.map((m) => m.sound); // a sound's "at" counts from where its beat's sound starts, not its picture
    const noun = root.dataset.noun || "item";
    const clockInput = root.querySelector<HTMLInputElement>("[data-clock]");
    const clockBeat = root.querySelector<HTMLElement>("[data-clock-beat]");
    const showClock = (t: number) => {
      if (clockInput && document.activeElement !== clockInput) clockInput.value = timeText.clock(t); // not while it is being typed in
      if (!clockBeat) return;
      const here = placeIn(soundStarts, t);
      clockBeat.textContent = here ? `${noun} ${itemMarks[here.index].name} +${timeText.offset(here.offset)}` : "";
    };
    const show = (t: number) => {
      at = Math.max(0, Math.min(total, t));
      showClock(at);
      const here = trackAt(at);
      for (const k of tracks) {
        if (!k.head) continue;
        k.head.hidden = k !== here;
        if (k === here) k.head.style.left = `${k.seconds > 0 ? ((at - k.start) / k.seconds) * 100 : 0}%`;
      }
      light(at);
      syncOverlays(at, playing);
      if (here?.scroll && here.head && playing) {
        const { scroll, head } = here;
        const px = head.offsetLeft;
        if (px < scroll.scrollLeft + 40 || px > scroll.scrollLeft + scroll.clientWidth - 40) scroll.scrollLeft = Math.max(0, px - scroll.clientWidth / 3);
      }
    };

    const stop = () => {
      playing = false;
      cancelAnimationFrame(frame);
      audio.pause();
      syncOverlays(at, false);
      cueIndex = -1;
      if (playBtn) {
        playBtn.innerHTML = `${iconSvg("play")} Play`;
        playBtn.setAttribute("aria-pressed", "false");
      }
    };
    const startCue = (i: number) => {
      cueIndex = i;
      const cue = cues[i];
      if (!cue) return finish();
      cueStartedAt = performance.now() - Math.max(0, at - cue.start) * 1000;
      if (cue.audio) {
        audio.muted = !!cue.lane && muted.has(cue.lane);
        audio.src = cue.audio;
        audio.currentTime = Math.max(0, at - cue.start);
        audio.play().catch(() => {
          // A take that will not play (gone, blocked) passes as silence of its length instead of stopping the story.
          cue.audio = null;
        });
      }
    };
    const finish = () => {
      stop();
      show(total);
    };
    const tick = () => {
      if (!playing) return;
      const cue = cues[cueIndex];
      if (!cue) return finish();
      const elapsed = cue.audio && !audio.paused && !audio.ended ? audio.currentTime : (performance.now() - cueStartedAt) / 1000;
      if (elapsed >= cue.seconds || (cue.audio && audio.ended)) {
        if (cueIndex + 1 >= cues.length) return finish();
        at = cue.start + cue.seconds;
        startCue(cueIndex + 1);
      } else {
        show(cue.start + Math.min(elapsed, cue.seconds));
      }
      frame = requestAnimationFrame(tick);
    };
    const play = () => {
      if (!cues.length) return;
      if (at >= total) at = 0;
      playing = true;
      if (playBtn) {
        playBtn.innerHTML = `${iconSvg("pause")} Pause`;
        playBtn.setAttribute("aria-pressed", "true");
      }
      const i = cueAt(at);
      startCue(i < 0 ? 0 : i);
      frame = requestAnimationFrame(tick);
    };
    const toggle = () => (playing ? stop() : play());
    const tell = mountRunControls(root);

    playBtn?.addEventListener("click", toggle);
    root.querySelectorAll<HTMLButtonElement>("[data-seek]").forEach((b) =>
      b.addEventListener("click", () => {
        const was = playing;
        stop();
        show(Number(b.dataset.seek || "0"));
        if (was) play();
      }),
    );
    mountTimelinePicking(root, tell);

    // |< << >> >|: the start, the previous beat, the next beat, the end. Playing carries on from where it lands (but not past the end).
    const jump = (action: Jump) => {
      const was = playing;
      stop();
      show(jumpTo(itemStarts, total, at, action));
      if (was && action !== "end") play();
    };
    root.querySelectorAll<HTMLButtonElement>("[data-jump]").forEach((b) => b.addEventListener("click", () => jump(b.dataset.jump as Jump)));
    // Go to a time (typed, or a nudge), carrying on playing if it was.
    const goTo = (t: number) => {
      const was = playing;
      stop();
      show(t);
      if (was && at < total) play();
    };
    clockInput?.addEventListener("focus", () => clockInput.select());
    clockInput?.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        clockInput.value = timeText.clock(at);
        clockInput.blur();
      } else if (e.key === "Enter") {
        e.preventDefault();
        const t = timeText.parse(clockInput.value);
        clockInput.classList.toggle("bad", t === null);
        if (t === null) return;
        clockInput.blur();
        goTo(Math.min(t, total));
      }
    });
    clockInput?.addEventListener("input", () => clockInput.classList.remove("bad"));
    clockInput?.addEventListener("blur", () => {
      clockInput.classList.remove("bad");
      showClock(at);
    });
    // The playhead can be dragged: its grip follows the pointer along the strip (the strip scrolls when the grip nears an edge), playback pauses while it is held and carries on from where it is let go.
    root.querySelectorAll<HTMLElement>("[data-grip]").forEach((grip) => {
      const head = grip.closest<HTMLElement>("[data-playhead]");
      const track = tracks.find((k) => k.head === head);
      if (!head || !track) return;
      let held: { was: boolean } | null = null;
      grip.addEventListener("pointerdown", (e) => {
        e.preventDefault();
        grip.setPointerCapture(e.pointerId);
        held = { was: playing };
        stop();
        head.classList.add("is-dragging");
      });
      grip.addEventListener("pointermove", (e) => {
        if (!held) return;
        const box = (head.offsetParent as HTMLElement | null)?.getBoundingClientRect();
        if (!box || box.width <= 0) return;
        if (track.scroll) {
          const edge = track.scroll.getBoundingClientRect();
          if (e.clientX < edge.left + 40) track.scroll.scrollLeft -= 24;
          else if (e.clientX > edge.right - 40) track.scroll.scrollLeft += 24;
        }
        const fraction = Math.max(0, Math.min(1, (e.clientX - box.left) / box.width));
        show(track.start + fraction * track.seconds);
      });
      const let_go = () => {
        if (!held) return;
        const { was } = held;
        held = null;
        head.classList.remove("is-dragging");
        if (was && at < total) play();
      };
      grip.addEventListener("pointerup", let_go);
      grip.addEventListener("pointercancel", let_go);
    });
    applyMutes();
    document.addEventListener("keydown", (e) => {
      const target = e.target as HTMLElement | null;
      if (target?.closest("input, textarea, select, [contenteditable]")) return;
      if (e.key === "+" || e.key === "=") return stepZoom(1);
      if (e.key === "-") return stepZoom(-1);
      // Home, End and the arrows move through the story from the page itself or from a button just pressed (Play keeps the focus); a scrolling box or a slider keeps its own arrows.
      if ((!target || target === document.body || target.closest("button, a")) && !e.metaKey && !e.ctrlKey && !e.altKey) {
        const key: Record<string, Jump> = { Home: "start", End: "end", ArrowLeft: "back", ArrowRight: "next" };
        if (key[e.key]) {
          e.preventDefault();
          return jump(key[e.key]);
        }
      }
      if ((e.key === "," || e.key === "." || e.key === "<" || e.key === ">") && !e.metaKey && !e.ctrlKey && !e.altKey && !target?.closest("a, select")) {
        e.preventDefault(); // , and . move the playhead a step of the view's unit (a tenth of a second), a bigger one with Shift, to place something exactly
        return goTo(at + (e.key === "," || e.key === "<" ? -1 : 1) * timeText.nudge[e.shiftKey ? 1 : 0]);
      }
      if (e.code !== "Space" || target?.closest("button, a")) return;
      e.preventDefault();
      toggle();
    });
    audio.addEventListener("error", () => {
      const cue = cues[cueIndex];
      if (cue) cue.audio = null;
    });
  }
}
