// What the current step of a guided setup draws, read through the API. Nothing here decides what to do about a failure: it is handed back
// with whatever was read before it, and the page says so.

import type { Ctx, Check, OptionChoice, Step, WizardDefinition } from "../wizard";
import { type MarvinAsset, getAssets } from "../api/platform";
import { type SelectionCondition, type WorkflowRunState, getRunState, latestRunAbout } from "../api/workflowRuns";
import { lastPage, readPage } from "../pagination";
import type { RefOption } from "../refFields";
import { refOptionsFor } from "../refFieldsApi";
import { leftOutLine, previewCards, previewLine, previewProblem } from "../runList";
import { shownRun } from "../runState";
import { type ApprovalCard, SIMPLE_FIELD_TYPES, addFormFields, approvalsOf, assetSpec, cardPicture, checkSpec, choicesOnly, chooseSpec, entryTypeOf, fieldRole, generateAsRun, hasValue, inputKeys, listOf, listSpec, naturalByTitle, ownSort, passes, picksAssets, pictureFieldOf, prefillOf, referenceMarks, referencingSpec, runInputs, searchOf, shownLines, suppliedData, workingOf } from "../wizard";
import { MAX_DECIDED_SHOWN, type Row, type ScopedListPage, type WorkflowState, approvalCards, askedKeys, findAssets, findEntries, optionsOf, runSelection, scopedListPage, typeBySlug, workflowState } from "../wizardApi";
import { lackingOf } from "../wizardEmpty";
import { type Paid, type Sent, paidOf, paidSent } from "../wizardPaid";
import { isScopedList } from "../wizardScopedList";
import { LONG_LIST, askedBy } from "./shared";

export interface StepRequest {
  def: WizardDefinition | null;
  step: Step | null;
  ctx: Ctx;
  slug: string;
  entries: Record<string, Row>;
  lists: Record<string, Row[]>;
  authToken: string | undefined;
  locals: App.Locals;
  url: URL;
  runId: string | null;
  /** A read before this one already failed, or there is nobody to read for: hand back the blank step. */
  skip: boolean;
  selectionStep: Step | undefined;
  selectionRows: Row[];
}

export async function loadStepData({ def, step, ctx, slug, entries, lists, authToken, locals, url, runId, skip, selectionStep, selectionRows }: StepRequest) {
  let pickerAssets: MarvinAsset[] = []; // the workspace's assets, when a gallery lets the person choose one instead of uploading
  let galleryFields: { key?: string; accept?: string | null }[] = []; // the gallery entry type's fields: what its file field takes is what an upload takes
  const fieldsOf = (type: Awaited<ReturnType<typeof typeBySlug>>, keys: string[]) =>
    (((type?.schemaJson as { fields?: any[] } | null)?.fields ?? []) as any[]).filter((f) => keys.includes(f.key));
  const simple = (fields: any[]) => fields.filter((f) => SIMPLE_FIELD_TYPES.includes(f.type));
  let choices: Row[] = [];
  let choiceTotal = 0; // how many entries the choose step has in all (the list is cut at a few hundred)
  const search = searchOf(url.searchParams); // what was typed in the choose step's search box: the server looks it up in every entry
  let listRows: Row[] = [];
  let entry: Row | null = null;
  let typeName = "";
  let missingType = false;
  let formFields: any[] = [];
  let leftOut: any[] = [];
  let checks: { label: string; ok: boolean; count: number; step?: Step | null }[] = [];
  let columns: any[] = [];
  let flow: WorkflowState = { found: true, enabled: true, canRun: true };
  let runNow: WorkflowRunState | null = null; // where the run in the address stands, when it is this step's workflow's
  /** The run in the address, if it is a run of this workflow (or of one of a gallery's `approve` workflows): an id carried over from another
   *  step says nothing here. */
  const runOf = async (workflow: string | string[]): Promise<WorkflowRunState | null> => {
    const found = runId && authToken ? await getRunState(runId, authToken).catch(() => null) : null;
    return found && [workflow].flat().includes(found.automationSlug) ? found : null;
  };
  /** The latest run of a workflow about the first entry a step hands it: a reload, another tab or a return to the step still sees a run that
   *  is going (shownRun). Not for "again": Preview and Make share one workflow. */
  let latestRun: WorkflowRunState | null = null;
  const latestAbout = async (workflow: string, keys: string[]): Promise<WorkflowRunState | null> => {
    const entry = keys.map((k) => entries[k]).find(Boolean);
    return entry && authToken ? await latestRunAbout(workflow, entry.id, authToken).catch(() => null) : null;
  };
  let pendingCards: ApprovalCard[] = [];
  let decidedCards: ApprovalCard[] = [];
  let watchIds: string[] = [];
  let lacking: ReturnType<typeof lackingOf> | null = null; // a run step's `requires` not met: what is missing, and where to fill it
  let picked: Awaited<ReturnType<typeof runSelection>> = null; // a run step's list: what its workflow will act on, from the workflow itself
  let leftSays: string | null = null; // and why some are not in it, in the package's words
  // A run step whose workflow starts by previewing a template: what it would make, as cards, and what stops it (a row with a problem).
  let previewed: { line: string | null; problem: string | null; cards: ReturnType<typeof previewCards> } | null = null;
  // A run (a run step, or a gallery's generate) that says `paid`: it sends to an outside service that charges, and what it sends, as it is now.
  let runPaid: Paid | null = null;
  let runSent: Sent = { lines: [], missing: [] };
  const sentBy = async (paid: Paid | null): Promise<Sent> => {
    if (!paid?.entry || !def || !authToken) return { lines: [], missing: [] };
    const type = await typeBySlug(entryTypeOf(def, paid.entry) ?? "", authToken, locals);
    return paidSent(paid, entries[paid.entry]?.dataJson, (type?.schemaJson as { fields?: any[] } | null)?.fields ?? []);
  };
  let options: OptionChoice[] = []; // an option step's choices: its own, or an entry type's templates
  let jobSays: { text: string; failed: boolean } | null = null; // what the worker job the run started said
  let report: { label: string; text: string; title: string; href: string } | null = null; // the field the run writes, to read here
  let cards: Row[] = [];
  // A list without a parent: its page of cards, the fields they edit and its check field (the type's own, when it has it).
  let scoped: ScopedListPage | null = null;
  let checkField: string | undefined;
  // A multi-select step: this page of its cards, how many there are in all, the page, and what is picked (on this page and on others).
  let pageRows: Row[] = [];
  let pageTotal = 0;
  let pageAt = { page: 1, per: 50, offset: 0 };
  let picked0: string[] = [];
  let offPage = 0;
  let selectionRole: string | undefined; // the role the picks' pictures are attached under, as their own step shows them
  let pictureCards = false; // a single pick draws picture cards, not a list of radio buttons
  let pictureRole: string | undefined; // the role the picture field's file is attached under (a field's `role` may differ from its key)
  let currentPicture: string | null = null; // an upload step's picture as it is now
  let createFirst = false; // the choose step's make-a-new-one form comes before the list
  let uploadHeld = false; // the upload step's field already holds something (a value, or a file attached under its role)
  let addFields: any[] = [];
  let refMarks = new Map<string, string>(); // gallery card slug → its highlight by reference
  let genStep: Step | null = null; // a gallery's generate action, as the run step it is
  let addValues: Record<string, string> = {}; // the add form's starting values (`add.prefill`)
  const approveNames: Record<string, string> = {}; // a gallery's `approve` workflows, by slug, with their names
  let workingCards: Row[] = []; // a gallery's cards being made (their status is one of the step's `working`): watched until they move on
  let showTitle = ""; // a step's `show` card: the chosen entry's title, address and the fields it reads out
  let showHref = "";
  let showLines: { key: string; label: string; value: string }[] = [];
  // A shown text field that holds another entry's slug (`ref`) is a pick list. In a wizard the list is narrowed by the entries chosen so
  // far that the referenced type has a field for (a cast member's actor comes from the chosen world's troupe, not every actor).
  let refs: Record<string, RefOption[]> = {};
  // (A multi-select's list is no one entry: it narrows nothing.)
  const refsFor = (fields: any[]) => refOptionsFor({ fields }, authToken, Object.fromEntries(Object.entries(choicesOnly(ctx)).filter(([k]) => !(k in lists))));


  let failed: { error: unknown } | null = null;
  if (!skip) try {
  if (selectionStep && selectionRows.length) {
    const type = picksAssets(selectionStep) ? null : await typeBySlug(selectionStep.entry_type, authToken, locals);
    selectionRole = picksAssets(selectionStep) ? "picture" : fieldRole(type, selectionStep.picture ?? pictureFieldOf(type));
  }
  if (step.show && entries[step.show.entry]) {
    const shown = entries[step.show.entry];
    const shownType = await typeBySlug(entryTypeOf(def, step.show.entry) ?? "", authToken, locals);
    showTitle = shown.title;
    showHref = `/workspace/entries/${shown.id}`;
    showLines = shownLines(shown.dataJson, shownType?.schemaJson as any, step.show.fields, step.show.empty);
  }
  if (step.kind === "choose" && step.multiple === true) {
    // A page at a time (`page`, `per`): entries are paged by the query (by title), assets read once and cut here.
    pageAt = readPage(url.searchParams);
    picked0 = listOf(ctx[step.as]);
    if (picksAssets(step)) {
      typeName = "file";
      pictureRole = "picture";
      const all = await findAssets(assetSpec(step, ctx), authToken);
      pageTotal = all.length;
      pageAt = readPage(new URLSearchParams({ page: String(Math.min(pageAt.page, lastPage(pageTotal, pageAt.per))), per: String(pageAt.per) }));
      pageRows = all.slice(pageAt.offset, pageAt.offset + pageAt.per);
    } else {
      const type = await typeBySlug(step.entry_type, authToken, locals);
      missingType = !type;
      typeName = type?.name ?? step.entry_type;
      pictureRole = fieldRole(type, step.picture ?? pictureFieldOf(type));
      const spec = { sort: { by: "title" }, ...chooseSpec(step, ctx) }; // by title unless the step names its own order
      let found = await findEntries(spec, authToken, pageAt.per, pageAt.offset);
      if (!found.entries.length && found.total > 0) {
        // Past the end (the list got shorter): the last page.
        pageAt = readPage(new URLSearchParams({ page: String(lastPage(found.total, pageAt.per)), per: String(pageAt.per) }));
        found = await findEntries(spec, authToken, pageAt.per, pageAt.offset);
      }
      pageTotal = found.total;
      pageRows = step.sort === "natural" ? naturalByTitle(found.entries) : found.entries;
    }
    const here = new Set(pageRows.map((r) => r.slug));
    offPage = picked0.filter((p) => !here.has(p)).length;
  } else if (isScopedList(step)) {
    scoped = await scopedListPage(step, ctx, url.searchParams, authToken, locals);
    missingType = !scoped;
    const type = scoped?.type ?? null;
    const own = (type?.schemaJson as { fields?: any[] } | null)?.fields ?? [];
    // Exactly the step's columns (and its check), in its order, of the kinds a card can draw: never a field the type requires besides.
    columns = (step.columns as string[]).flatMap((k) => own.filter((f) => f.key === k && SIMPLE_FIELD_TYPES.includes(f.type)));
    checkField = step.check?.field && own.some((f) => f.key === step.check.field && f.type === "boolean") ? step.check.field : undefined;
    pictureRole = fieldRole(type, step.picture ?? pictureFieldOf(type));
    refs = await refsFor(columns.filter((c) => c.type !== "boolean"));
  } else if (step.kind === "choose" || step.kind === "list") {
    const type = await typeBySlug(step.entry_type, authToken, locals);
    missingType = !type;
    typeName = type?.name ?? step.entry_type;
    if (step.kind === "choose") {
      const found = await findEntries(chooseSpec(step, ctx, search), authToken);
      choices = found.entries;
      choiceTotal = found.total;
      if (step.sort === "natural") choices = naturalByTitle(choices);
      // A pick is cards with pictures when the step names its picture field, or when the type has a picture field and the entries have
      // pictures in it (a character with its master): never radio buttons for things that have a face.
      const picture = step.picture ?? pictureFieldOf(type);
      pictureRole = fieldRole(type, picture);
      pictureCards = !!step.picture || step.cards === true || (!!picture && choices.some((c) => !!cardPicture(c.assets, pictureRole)));
      createFirst = !!step.create && (!!step.create.upload || choices.length > LONG_LIST || !!search); // a search narrows a long list: the form stays where it was
      formFields = simple(fieldsOf(type, askedKeys(type, step.create?.fields, Object.keys(suppliedData(step, ctx)))));
      refs = await refsFor(formFields);
    } else {
      const rows = (await findEntries(listSpec(step, ctx), authToken)).entries;
      listRows = ownSort(step).sort ? rows : naturalByTitle(rows); // its own order (script order), else as people count: Beat 01, Beat 02, Beat 10
      columns = simple(fieldsOf(type, askedKeys(type, step.columns, Object.keys(suppliedData(step, ctx))))).filter((f) => f.type !== "boolean");
      refs = await refsFor(columns);
    }
  } else if (step.kind === "form" || step.kind === "upload") {
    entry = entries[step.entry] ?? null;
    if (step.kind === "upload" && entry) {
      const role = fieldRole(await typeBySlug(entryTypeOf(def, step.entry), authToken, locals), step.field);
      const attached = (entry.assets ?? []) as { role?: string }[];
      currentPicture = step.mode === "asset" ? cardPicture(entry.assets, role) : null;
      uploadHeld = hasValue(entry.dataJson?.[step.field]) || attached.some((a) => a.role === role);
    }
    if (step.kind === "form") {
      const type = await typeBySlug(entryTypeOf(def, step.entry), authToken, locals);
      const all = fieldsOf(type, step.fields);
      // A file field (one asset, or a list of them) is the entry's own asset control: choose one, upload, or record. It posts as a hidden `dataJson.<key>` like the rest.
      const shown = (f: any) => SIMPLE_FIELD_TYPES.includes(f.type) || f.type === "asset" || f.type === "asset-list";
      formFields = all.filter(shown);
      leftOut = all.filter((f) => !shown(f));
      refs = await refsFor(formFields);
      if (formFields.some((f) => f.type === "asset" || f.type === "asset-list")) {
        pickerAssets = authToken ? await getAssets(authToken, { sort: "newest" }) : []; // a failure is the step's `failed`, not an empty chooser
      }
    }
  } else if (step.kind === "gallery") {
    const type = await typeBySlug(step.entry_type, authToken, locals);
    missingType = !type;
    typeName = type?.name ?? step.entry_type;
    galleryFields = (type as any)?.schemaJson?.fields ?? [];
    cards = (await findEntries(listSpec(step, ctx), authToken)).entries;
    if (step.sort === "natural") cards = naturalByTitle(cards);
    // A highlight by reference (an actor cast in this story): one query for the entries that point at the cards, not one per card.
    const referencing = referencingSpec(step, ctx);
    if (referencing && cards.length) refMarks = referenceMarks(step, (await findEntries(referencing, authToken)).entries);
    pictureRole = fieldRole(type, step.picture);
    addFields = simple(addFormFields(galleryFields as { key: string; group?: unknown }[], step.add?.fields, askedKeys(type, step.add?.fields, Object.keys(suppliedData(step, ctx)))));
    refs = await refsFor(addFields);
    addValues = prefillOf(step.add, entries);
    if (step.add?.file?.assets || (step.card_actions ?? []).some((a: any) => a.file?.assets)) {
      pickerAssets = authToken ? await getAssets(authToken, { sort: "newest" }) : []; // a failure is the step's `failed`, not an empty chooser
    }
    workingCards = cards.filter((c) => workingOf(step, c.dataJson));
    if (step.approve) {
      // A run the page follows: one whose approval was answered here (the address carries it), so it says how it goes on.
      if (!step.generate) runNow = await runOf(step.approve as string[]);
      // Its run makes the card: the entry its last step changed is the card itself (a sound has a kind and a status queued, as a worker
      // job does), never a job to wait on.
      if (runNow?.job) runNow = { ...runNow, state: "done", job: null, error: null };
      // The approvals of these workflows about the entries listed here (its takes, and what was chosen), so they are answered on this page.
      const about = [...cards.map((c) => c.id), ...Object.values(entries).map((e) => e.id)];
      watchIds = about;
      // Each workflow asked at once (up to six): a sound made by its button or by its event, music the same, is one wait, not six.
      const flows = step.approve as string[];
      const found = await Promise.all(flows.map((w) => Promise.all([approvalCards(w, authToken), workflowState(w, authToken)])));
      flows.forEach((w, i) => {
        const [all, state] = found[i];
        approveNames[w] = state.name ?? w;
        pendingCards = [...pendingCards, ...approvalsOf(all.pending, w, about)];
        decidedCards = [...decidedCards, ...approvalsOf(all.decided, w, about)].slice(0, MAX_DECIDED_SHOWN);
      });
    }
    if (step.generate) {
      genStep = generateAsRun(step, undefined).run;
      runPaid = paidOf(step.generate.paid);
      runSent = await sentBy(runPaid);
      flow = await workflowState(genStep.workflow, authToken);
      const about = inputKeys(genStep).map((k) => entries[k]).filter((e): e is Row => !!e).map((e) => e.id);
      watchIds = about;
      latestRun = await latestAbout(genStep.workflow, inputKeys(genStep));
      runNow = shownRun(await runOf(genStep.workflow), latestRun);
      const all = await approvalCards(genStep.workflow, authToken);
      pendingCards = approvalsOf(all.pending, genStep.workflow, about, askedBy(runNow));
      decidedCards = approvalsOf(all.decided, genStep.workflow, about).slice(0, MAX_DECIDED_SHOWN);
    }
  } else if (step.kind === "run") {
    flow = await workflowState(step.workflow, authToken);
    // The approvals this run raises are about the entries the step hands it (each of a list's): those are the cards shown here.
    const about = inputKeys(step).flatMap((k) => (entries[k] ? [entries[k]] : (lists[k] ?? []))).map((e) => e.id);
    watchIds = about;
    if (step.requires) {
      const needed = entries[step.requires.entry];
      if (!needed || !hasValue(needed.dataJson?.[step.requires.field])) {
        const label = fieldsOf(await typeBySlug(entryTypeOf(def, step.requires.entry) ?? "", authToken, locals), [step.requires.field])[0]?.label;
        lacking = lackingOf(def, ctx, step, slug, { label, entry: needed });
      }
    }
    latestRun = await latestAbout(step.workflow, inputKeys(step));
    runNow = shownRun(await runOf(step.workflow), latestRun);
    runPaid = paidOf(step.paid);
    runSent = await sentBy(runPaid);
    const reasons = (step.left_out ?? []) as { label: string; where: SelectionCondition[] }[];
    picked = await runSelection(step.workflow, runInputs(step, ctx), reasons.map((r) => r.where), authToken);
    leftSays = picked ? leftOutLine(reasons, picked.selection.leftOut) : null;
    const shown = picked?.selection.preview ?? null;
    if (shown) {
      // The values are said as the type's own fields say them (a choice by its label, a switch by its name).
      const made = await typeBySlug(shown.entryType, authToken, locals);
      previewed = { line: previewLine(shown), problem: previewProblem(shown), cards: previewCards(shown, (made?.schemaJson as { fields?: any[] } | null)?.fields ?? []) };
    }
    const job = runNow?.job?.finished ? (await findEntries({ entries: [runNow.job.entryId] }, authToken, 1)).entries[0] : null;
    const log = String(job?.dataJson?.log ?? "").trim();
    // A run whose step names a report shows the report: the job's own words only when it failed (they say why).
    if (log && (runNow?.job?.status === "failed" || !step.report)) jobSays = { text: log, failed: runNow?.job?.status === "failed" };
    const holder = step.report ? entries[step.report.entry] : null;
    const text = holder ? String(holder.dataJson?.[step.report.field] ?? "").trim() : "";
    if (holder && text) {
      const label = step.report.label ?? fieldsOf(await typeBySlug(entryTypeOf(def, step.report.entry), authToken, locals), [step.report.field])[0]?.label ?? step.report.field;
      report = { label, text, title: holder.title, href: `/workspace/entries/${holder.id}` };
    }
    const cards = await approvalCards(step.workflow, authToken);
    pendingCards = approvalsOf(cards.pending, step.workflow, about, askedBy(runNow));
    decidedCards = approvalsOf(cards.decided, step.workflow, about).slice(0, MAX_DECIDED_SHOWN);
  } else if (step.kind === "option") {
    options = await optionsOf(step, authToken, locals);
    if (step.templates) {
      const type = await typeBySlug(step.templates, authToken, locals);
      missingType = !type;
      typeName = type?.name ?? step.templates;
    }
  } else if (step.kind === "review") {
    checks = await Promise.all(
      (step.checks as (Check & { step?: string })[]).map(async (c) => {
        const count = (await findEntries(checkSpec(c, ctx), authToken, 1)).total;
        return { label: c.label, ok: passes(c.op, count, c.value), count, step: c.step ? def.steps.find((s) => s.id === c.step) : null };
      }),
    );
  }
  } catch (e) {
    failed = { error: e };
  }

  return { pickerAssets, galleryFields, choices, listRows, entry, typeName, missingType, formFields, leftOut, checks, columns, flow, runNow, pendingCards, decidedCards, watchIds, lacking, picked, leftSays, previewed, runPaid, runSent, options, jobSays, report, cards, scoped, checkField, pageRows, pageTotal, pageAt, picked0, offPage, selectionRole, pictureCards, pictureRole, currentPicture, createFirst, uploadHeld, addFields, refMarks, genStep, addValues, approveNames, workingCards, showTitle, showHref, showLines, refs, search, choiceTotal, failed };
}
