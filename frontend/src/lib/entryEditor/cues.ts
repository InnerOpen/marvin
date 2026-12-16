// The lists of cues and of cues on words that an entry's JSON fields are edited as, when a timeline view declares their shape.

import { fetchApi } from "../api/client";
import { logFailure, orFallback } from "../loudFailure";
import type { EntryRead } from "../api/entries";
import type { EntryTypeRead } from "../api/entryTypes";
import { listViewsOfSpine } from "../api/views";
import { type CueSpec, cueSpecsFor, wordCueSpecsFor } from "../cueFields";
import { strayHomes } from "../cueHomes";
import { wordTimings } from "../timeline";
import { chipsOf } from "../wordCues";
import type { CueOption } from "@/components/schema-fields/CueListField.astro";
import type { WordCueData } from "@/components/schema-fields/WordCueField.astro";

export async function loadCueData(entry: EntryRead | null, entryType: EntryTypeRead | null, authToken: string | undefined) {
  // A JSON field that places other entries in time (a beat's sound effects) is edited as a list of cues when a package's timeline view
  // declares its shape for this type; the options are the entries of the referenced type, with a take to hear when they have one.
  const cues: Record<string, { spec: CueSpec; options: CueOption[] }> = {};
  const wordCues: Record<string, WordCueData> = {};
  if (entry && entryType && authToken) {
    try {
      const defs = await listViewsOfSpine(authToken, entryType.slug);
      for (const spec of cueSpecsFor(defs, entryType.slug)) {
        const found = await fetchApi<{ entries?: { slug: string; title: string; dataJson?: Record<string, unknown>; assets?: { role?: string | null; publicUrl?: string | null; mimeType?: string | null }[] }[] }>(
          "/api/platform/entries/query",
          { method: "POST", body: JSON.stringify({ spec: { entry_type: spec.entryType, ...(spec.filter ? { fields: spec.filter } : {}) }, limit: 500 }) },
          authToken,
        ).catch(orFallback(`list the ${spec.title} that ${spec.field} can pick from`, null, []));
        // A failed read is not an empty library: leave this field as the JSON box (which keeps what is stored) instead of saying "none yet".
        if (!found) continue;
        const options: CueOption[] = (found.entries ?? [])
          .map((r) => ({
            slug: r.slug,
            name: r.title,
            audioUrl: spec.audio ? (r.assets ?? []).find((a) => a.role === spec.audio && (a.mimeType ?? "").startsWith("audio/") && a.publicUrl)?.publicUrl ?? null : null,
            seconds: spec.seconds && typeof r.dataJson?.[spec.seconds] === "number" ? (r.dataJson![spec.seconds] as number) : null,
          }))
          .sort((a, b) => a.name.localeCompare(b.name));
        cues[spec.field] = { spec, options };
      }
      // A JSON field of cues on words (a beat's `cues`) is edited as rows: this entry's lines with their words (and the take's timing of each), the
      // sounds a cue may play (as the sounds list offers them), and the overlay items of the same story a cue may bring in.
      for (const ws of wordCueSpecsFor(defs, entryType.slug)) {
        type Found = { id: string; slug: string; title: string; dataJson?: Record<string, unknown> | null; assets?: { role?: string | null; mimeType?: string | null; publicUrl?: string | null; metadataJson?: Record<string, unknown> | null }[] };
        // null when the read failed (logged), so a failure is never taken for "no lines" or "no beats".
        const query = (spec: Record<string, unknown>) =>
          fetchApi<{ entries?: Found[] }>("/api/platform/entries/query", { method: "POST", body: JSON.stringify({ spec, limit: 500 }) }, authToken).then(
            (r) => r.entries ?? [],
            orFallback(`read the ${String(spec.entry_type ?? "entries")} that ${ws.field} refers to`, null as Found[] | null, []),
          );
        const of = String((entry.dataJson as Record<string, unknown> | null)?.[ws.of] ?? "");
        const lane = { id: "lines", title: "", entry_type: ws.lines.entryType, audio: ws.lines.audio, words: ws.lines.words };
        const order = (r: Found) => Number(r.dataJson?.[ws.lines.order ?? ""] ?? Number.POSITIVE_INFINITY);
        const lineRows = await query({ entry_type: ws.lines.entryType, fields: { [ws.lines.in]: entry.slug } });
        const storyBeats = of ? await query({ entry_type: entryType.slug, fields: { [ws.of]: of } }) : [];
        if (!lineRows || !storyBeats) continue; // the JSON box stays: no "this has no lines yet" for a read that failed
        const lines = lineRows
          .filter((r) => !(ws.lines.off && r.dataJson?.[ws.lines.off] === true))
          .sort((a, b) => order(a) - order(b) || a.slug.localeCompare(b.slug))
          .map((r) => {
            const timed = wordTimings(r, lane);
            return { slug: r.slug, title: String(r.dataJson?.[ws.lines.text ?? ""] ?? "") || r.title, who: String(r.dataJson?.[ws.lines.who ?? ""] ?? ""), chips: chipsOf(String(r.dataJson?.[ws.lines.text ?? ""] ?? r.title), timed), timings: timed?.map((w) => ({ start: w.start, end: w.end })) ?? null };
          });
        const sounds = ws.sounds ? (cues[ws.sounds.field]?.options ?? []) : [];
        // A row whose line was moved to another beat stays here until moved: where each such line is now, and the rows other beats store for this one's lines.
        const strays = await strayHomes({ ...ws, beatType: entryType.slug }, { id: String(entry.id), slug: entry.slug, title: entry.title, dataJson: (entry.dataJson ?? {}) as Record<string, unknown> }, lines, storyBeats, sounds, (spec) =>
          fetchApi<{ entries?: Found[] }>("/api/platform/entries/query", { method: "POST", body: JSON.stringify({ spec, limit: 500 }) }, authToken).then((r) => r.entries ?? [], orFallback(`read the lines that moved off ${entry.slug}`, null, [])),
        );
        const pictures = ws.startsDuring && of
          ? storyBeats
              .filter((r) => r.dataJson?.[ws.startsDuring!] && typeof r.dataJson[ws.startsDuring!] === "object")
              .map((r) => {
                const at = r.dataJson![ws.startsDuring!] as { line?: unknown; word?: unknown };
                return { id: r.id, slug: r.slug, title: `${r.dataJson?.[ws.order ?? ""] ?? ""} ${r.title}`.trim(), startsDuring: typeof at.line === "string" ? { line: at.line, word: Number(at.word) || 0 } : null };
              })
          : [];
        wordCues[ws.field] = { lines, sounds, pictures, startsDuring: ws.startsDuring, ...strays };
      }
    } catch (e) {
      // The JSON box stays, but say why: this also hides a bug in the code above.
      logFailure(`load the cue lists for ${entryType.slug}`, e);
    }
  }

  return { cues, wordCues };
}
