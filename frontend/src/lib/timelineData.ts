// What a timeline view draws, read through the API: the view, the entry it is of (or the entries to pick from), the rows laid out, and
// what may be run or assigned from it.

import { type ViewRead, getView } from "./api/views";
import { getWizard, listWizards } from "./api/wizards";
import { getContentAccess } from "./api/workspaces";
import { type RefOption, refMatchOf } from "./refFields";
import { refOptionsFor } from "./refFieldsApi";
import { type Layout, type Row as LaidRow, type TimelineSpec, aspectOf, layout, recordingRefs } from "./timeline";
import { type DateKind, knownZone, localeOf } from "./timelineDates";
import type { PickerCard } from "./viewPicker";
import { pickerCards } from "./viewPickerApi";
import { type Step, buttonHref } from "./wizard";
import { type Row, describeFailure, entryOfType, findEntries, typeBySlug, workflowState } from "./wizardApi";
import { parseWordCues } from "./wordCues";

/** A band row with `assign`: what "Add to <title>…" offers the selected items and what it writes (lib/timelineBands). */
export interface BandAssign {
  field: string;
  title: string;
  /** The band entries, as the entry form's pick list has them (by title, each with the fields its `ref_match` compares). */
  options: RefOption[];
  match: Record<string, string>;
  /** Per item id, its own fields that `match` compares (a beat's story). */
  ctx: Record<string, Record<string, string>>;
  /** Where to make a band when there is none to offer; null for someone who may not. */
  make: string | null;
}

export interface TimelineRequest {
  slug: string;
  entryRef: string;
  authToken: string | undefined;
  locals: App.Locals;
  cookies: { get: (name: string) => { value: string } | undefined };
  request: Request;
}

export async function loadTimelineView({ slug, entryRef, authToken, locals, cookies, request }: TimelineRequest) {
  let view: ViewRead | null = null;
  let problem: string | null = authToken ? null : "Sign in to see this.";
  if (authToken) {
    try {
      view = await getView(slug, authToken);
    } catch (e) {
      problem = describeFailure(e);
    }
  }
  const spec: TimelineSpec | null = view?.definition ?? null;

  // The entry the view is of, checked to be of the declared type; without one, the entries of that type to pick from.
  const MAX_ROWS = 500;
  let entry: Row | null = null;
  let candidates: Row[] = [];
  let cards: PickerCard[] | null = null; // the candidates as the view's `picker` draws them; null: the plain list
  const pickHref = (entrySlug: string) => `/workspace/views/${encodeURIComponent(slug)}?entry=${encodeURIComponent(entrySlug)}`;
  let laid: Layout | null = null;
  let shape: number | null = null; // the picture's width over height (the entry's format), so a Short is drawn tall and a wide video wide
  let itemRun: { workflow: string; base: Record<string, unknown>; item: string; label: string } | null = null;
  const actions: { label: string; href: string; run?: { workflow: string; inputs: Record<string, unknown> } }[] = [];
  const assigns: BandAssign[] = [];
  let locked: string[] = []; // the items the person may not edit: never written, and named as not changed
  const laneOpens: Record<string, (pieceSlug: string) => string> = {}; // lane id -> where a piece of it opens (a guided setup), when the lane says so
  // A view placed by date reads a moment with a zone in the viewer's own zone, which the page's script keeps in this cookie (UTC until it has).
  const TZ_COOKIE = "marvin.tz";
  const viewerZone = cookies.get(TZ_COOKIE)?.value;
  const timeZone = knownZone(viewerZone) ? viewerZone : "UTC";
  // …and writes its dates in the viewer's language, as the browser asks for it.
  const viewerLocale = spec?.spine.start ? localeOf(request.headers.get("accept-language")) : undefined;
  /** An entry type's fields, as its schema lists them: none when the type is not there or the list is refused (a date is then read by what it
   * holds, and a row is titled by the value it names). */
  const fieldsOf = async (slug: string) => (((await typeBySlug(slug, authToken!, locals).catch(() => null))?.schemaJson ?? {}) as { fields?: { key?: string; type?: string; ref?: unknown }[] }).fields ?? [];
  // A query that fails says so (`problem`): the view is never drawn as if it had nothing in it.
  if (spec && authToken) try {
    entry = await entryOfType(spec.entry_type, entryRef, authToken);
    shape = spec.aspect && entry ? aspectOf((entry.dataJson as Record<string, unknown> | undefined)?.[spec.aspect]) : null;
    if (!entry) {
      candidates = (await findEntries({ entry_type: spec.entry_type }, authToken, 50)).entries;
      // With `picker`, the entries are cards (a story's cover, its beats' stills, its render to play); without it, the plain list.
      if (spec.picker) cards = await pickerCards(spec, candidates as LaidRow[], pickHref, authToken, locals).catch(() => null);
    } else {
      const whose = entry.slug;
      // A lane may open a guided setup with the piece chosen (a line opens its takes) instead of the entry's own page.
      for (const lane of spec.lanes ?? []) {
        if (!lane.open) continue;
        const found = (await listWizards(authToken, lane.entry_type).catch(() => [])).find((w) => w.slug === lane.open!.wizard && w.button);
        if (found) laneOpens[lane.id] = (pieceSlug) => buttonHref(found.slug, found.button!, { slug: pieceSlug, dataJson: lane.of ? { [lane.of]: whose } : {} });
      }
      const none = { entries: [] as Row[], total: 0 };
      const [spine, ...laneRows] = await Promise.all([
        findEntries({ entry_type: spec.spine.entry_type, fields: { [spec.spine.of]: whose } }, authToken, MAX_ROWS),
        ...(spec.lanes ?? []).map((lane) => (lane.of ? findEntries({ entry_type: lane.entry_type, fields: { [lane.of]: whose } }, authToken, MAX_ROWS) : none)),
      ]);
      const rows = spine.entries;
      const slugsIn = (list: Row[], key: string | undefined) => [...new Set(list.map((r) => String(r.dataJson?.[key ?? ""] ?? "")).filter(Boolean))];
      const bySlugs = async (type: string, slugs: string[]) => (slugs.length ? (await findEntries({ entry_type: type, entries: slugs }, authToken, slugs.length)).entries : []);
      const group = spec.spine.group;
      const groups = group ? await bySlugs(group.entry_type, slugsIn(rows, group.field)) : [];
      // A placed or bed lane's entries come by the slugs the spine (or the entry, or the entries a spine field names) points at: a library
      // sound shared by several stories has no `story` of its own, so a scope by `of` alone would miss it.
      const lanes: Record<string, LaidRow[]> = {};
      const via: Record<string, LaidRow[]> = {};
      for (const [i, lane] of (spec.lanes ?? []).entries()) {
        const have = laneRows[i].entries as LaidRow[];
        let wanted: string[] = [];
        if (lane.placed) {
          const { field, ref } = lane.placed;
          wanted = [...new Set(rows.flatMap((r) => (Array.isArray(r.dataJson?.[field]) ? (r.dataJson![field] as unknown[]) : [])).map((x) => String((x as Record<string, unknown>)?.[ref] ?? "")))];
          // …and the sounds the items' cues on words play, when this is the lane they play in
          const wc = spec.spine.word_cues;
          if (wc?.sounds === lane.id) wanted = [...new Set([...wanted, ...rows.flatMap((r) => parseWordCues(r.dataJson?.[wc.field]).map((c) => c.sound ?? ""))])];
        } else if (lane.cover) {
          // An overlay comes from the item, else the entry its `via` field names (a scene), else the view's own entry: nothing more to fetch.
          if (lane.cover.via && lane.cover.entry_type) via[lane.id] = (await bySlugs(lane.cover.entry_type, slugsIn(rows, lane.cover.via))) as LaidRow[];
        } else if (lane.marks) {
          // A choice comes from the item, else the entry its `via` field names (a scene), else the view's own entry: only the `via` entries to fetch.
          if (lane.marks.via && lane.marks.entry_type) via[lane.id] = (await bySlugs(lane.marks.entry_type, slugsIn(rows, lane.marks.via))) as LaidRow[];
        } else if (lane.bed?.via && lane.bed.entry_type) {
          via[lane.id] = (await bySlugs(lane.bed.entry_type, slugsIn(rows, lane.bed.via))) as LaidRow[];
          // the scenes' sounds, a beat's own, and the story's: every layer the lane draws
          wanted = [...new Set([...slugsIn(via[lane.id], lane.bed.field), ...slugsIn(rows, lane.bed.item_field), ...slugsIn([entry], lane.bed.entry_field)])];
        } else if (lane.bed) {
          wanted = lane.bed.on === "spine" ? slugsIn(rows, lane.bed.field) : slugsIn([entry], lane.bed.field);
        }
        const known = new Set(have.map((r) => r.slug));
        const missing = wanted.filter((x) => x && !known.has(x));
        lanes[lane.id] = [...have, ...((await bySlugs(lane.entry_type, missing)) as LaidRow[])];
      }
      // The entries each band's field names (the scenes), to title the bands over the beats that share them.
      const bandRows: Record<string, LaidRow[]> = {};
      for (const band of spec.spine.bands ?? []) bandRows[band.id ?? band.field] = (await bySlugs(band.entry_type, slugsIn(rows, band.field))) as LaidRow[];
      // The Recordings the items and pieces name, when the view reads one (`clip.recording`, a lane's `recording`): by slug, in one query (one per
      // 500). Without the type, or the query refused, there are none and the entries' own fields are read; layout trusts only a Recording of the
      // very file the entry holds.
      const refs = recordingRefs(spec, { spine: rows as LaidRow[], lanes });
      const recordings = (await Promise.all(Array.from({ length: Math.ceil(refs.length / MAX_ROWS) }, (_, i) => findEntries({ entries: refs.slice(i * MAX_ROWS, (i + 1) * MAX_ROWS) }, authToken, MAX_ROWS)))).flatMap((found) => found.entries as LaidRow[]);
      // Placed by date: which fields hold a plain date and which a datetime, as the types say (a date is read by its day alone, in any zone).
      const kinds: Record<string, Record<string, DateKind>> = {};
      if (spec.spine.start) {
        const types = [...new Set([spec.entry_type, spec.spine.entry_type, ...(spec.lanes ?? []).filter((l) => l.start).map((l) => l.entry_type)])];
        for (const type of types) kinds[type] = Object.fromEntries((await fieldsOf(type)).filter((f) => f.key && (f.type === "date" || f.type === "datetime")).map((f) => [f.key!, f.type as DateKind]));
      }
      // A lane drawn per a reference (a task's assignee): the entries it names, to title and sort its rows.
      const named: Record<string, LaidRow[]> = {};
      for (const lane of (spec.lanes ?? []).filter((l) => l.per)) {
        const ref = (await fieldsOf(lane.entry_type)).find((f) => f.key === lane.per)?.ref;
        if (typeof ref === "string" && ref) named[lane.id] = (await bySlugs(ref, slugsIn(lanes[lane.id] ?? [], lane.per))) as LaidRow[];
      }
      laid = layout(spec, { entry: entry as LaidRow, spine: rows as LaidRow[], groups: groups as LaidRow[], lanes, via, bands: bandRows, recordings, ...(spec.spine.start ? { kinds, timeZone } : {}), ...(Object.keys(named).length ? { per: named } : {}) });

      // A button on each item (a beat's draft) runs a workflow for just that item; off or missing, there is no button.
      const perItem = spec.spine.run;
      if (perItem) {
        const state = await workflowState(perItem.workflow, authToken);
        if (state.id && state.canRun) itemRun = { workflow: state.id, base: { ...(perItem.inputs ?? {}), [perItem.entry]: entry.slug }, item: perItem.item, label: perItem.label ?? "Draft" };
      }
      // A band with `assign` lets the selected items be put in one, for someone who may edit them. Each item is offered what the entry form
      // offers it: the field's own `ref` list, narrowed by its `ref_match` (lib/refFieldsApi), read for just that one field.
      const assigning = (spec.spine.bands ?? []).filter((b) => b.assign);
      const access = assigning.length ? await getContentAccess(authToken, locals) : null;
      locked = access ? rows.filter((r) => !access.canEditEntry(r as Row & { createdBy?: string | null; status?: string | null })).map((r) => r.id) : [];
      // Nothing here they may change: no control at all.
      if (access && locked.length < rows.length) {
        const fields = await fieldsOf(spec.spine.entry_type);
        for (const band of assigning) {
          const field = { ...(fields.find((f) => f.key === band.field) ?? {}), key: band.field, type: "text", ref: band.entry_type };
          const match = refMatchOf(field);
          const type = await typeBySlug(band.entry_type, authToken, locals).catch(() => null);
          assigns.push({
            field: band.field,
            title: band.title ?? type?.name ?? band.entry_type.replace(/-/g, " "),
            options: (await refOptionsFor({ fields: [field] }, authToken))[band.field] ?? [],
            match,
            ctx: Object.fromEntries(rows.map((r) => [r.id, Object.fromEntries(Object.values(match).map((k) => [k, String(r.dataJson?.[k] ?? "")]))])),
            make: type && access.canAuthor ? `/workspace/entries/new?type=${encodeURIComponent(type.id)}` : null,
          });
        }
      }
      // A button starts a wizard with this entry already chosen (the choose step of its type sets the key), or opens a workflow's page.
      for (const action of spec.actions ?? []) {
        if (action.wizard) {
          const wizard = await getWizard(action.wizard, authToken).catch(() => null);
          const choose = wizard?.definition.steps.find((s: Step) => s.kind === "choose" && s.entry_type === spec.entry_type);
          // The entry itself, and the earlier choices it records (a story's world: the choose step scopes by `world: ${world}`), so the wizard
          // resumes past them instead of starting over. The wizard checks every key against what exists, so a stale one is simply dropped.
          const params = new URLSearchParams(choose?.as ? { [choose.as]: whose } : {});
          for (const [field, ref] of Object.entries((choose?.scope ?? {}) as Record<string, string>)) {
            const earlier = /^\$\{(\w+)\}$/.exec(ref)?.[1];
            const value = entry.dataJson?.[field];
            if (earlier && typeof value === "string" && value) params.set(earlier, value);
          }
          // …and opens on the step after the one that picks the entry (the wizard's own blockers still win if something earlier is missing).
          const after = wizard?.definition.steps[(wizard?.definition.steps.indexOf(choose as Step) ?? -1) + 1];
          if (choose && after) params.set("step", after.id);
          const query = params.toString();
          const href = `/workspace/setups/${encodeURIComponent(action.wizard)}${query ? `?${query}` : ""}`;
          actions.push({ label: action.label, href });
        } else if (action.workflow) {
          const state = await workflowState(action.workflow, authToken);
          const href = state.id ? `/automation/workflows?workflow=${encodeURIComponent(state.id)}` : "/automation/workflows";
          // A `run` action starts the workflow here, with this entry's slug in the input it names; one that is off or missing opens its page instead.
          const run = action.run && state.id && state.canRun ? { workflow: state.id, inputs: { ...(action.run.inputs ?? {}), [action.run.entry]: entry.slug } } : undefined;
          actions.push({ label: action.label, href, run });
        }
      }
    }
  } catch (e) {
    problem = describeFailure(e);
  }

  return { view, problem, spec, entry, candidates, cards, pickHref, laid, shape, itemRun, actions, assigns, locked, laneOpens, viewerZone, timeZone, viewerLocale };
}
