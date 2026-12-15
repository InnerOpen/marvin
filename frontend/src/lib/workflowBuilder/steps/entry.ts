// biome-ignore-all lint/suspicious/noTemplateCurlyInString: moved as written from the page's script, which Biome does not lint.
// biome-ignore-all lint/suspicious/noUselessEscapeInString: moved as written from the page's script, which Biome does not lint.
// Steps that change or read what the workspace holds: entries, snapshots, queries, checks and metrics.

import { escapeHtml as esc } from "../../html";
import { loadEntryTypes } from "../conditions";
import {
  ATTACH_OPS,
  COLLECTION_OPS,
  CREATE_OPS,
  DATA_OPS,
  ENTRY_OP_LABELS,
  ITEM_OPS,
  METADATA_OPS,
  REVIEW_OPS,
  TARGET_MODE_HINTS,
} from "../context";
import { kvEditor, parseJsonObject, readKv } from "../editors";
import type { StepRead } from "./types";

export function fieldsEntry(wrap: HTMLElement, a: any) {
  const opList = Object.entries(ENTRY_OP_LABELS)
    .map(([op, label]) => `<option value="${esc(op)}" ${a.op === op ? "selected" : ""}>${esc(label)}</option>`).join("");
  const targetMode = a.entity_query ? "query" : a.entity_slug ? "slug" : a.entity_id ? "id" : "default";
  const modeOpt = (v: string, label: string) => `<option value="${v}" ${targetMode === v ? "selected" : ""}>${label}</option>`;
  wrap.innerHTML = `
    <select class="input a-op">${opList}</select>
    <label class="a-entity-type-wrap tf" ${ITEM_OPS.has(a.op) ? "" : "hidden"}><span>Acts on <span class="muted">(name an entry, asset or resource by slug, or leave it to the current item)</span></span>
      <select class="input a-entity-type">
        ${[["", "The current item (Run-on match or trigger)"], ["entry", "Entry"], ["asset", "Asset"], ["resource", "Resource"]]
          .map(([v, label]) => `<option value="${v}" ${(a.entity_type ?? "") === v ? "selected" : ""}>${label}</option>`).join("")}
      </select></label>
    <div class="a-create-wrap" ${CREATE_OPS.has(a.op) ? "" : "hidden"}>
      <label class="tf"><span>Entry type <span class="muted">(its slug)</span></span>
        <input class="input a-entry-type" list="wf-entry-types" placeholder="e.g. article" value="${esc(a.entry_type ?? "")}" /></label>
      <label class="tf"><span>Title <span class="muted">(templates allowed, e.g. Follow-up: \${entry.title})</span></span>
        <input class="input a-title" value="${esc(a.title ?? "")}" /></label>
      <label class="tf"><span>Status</span>
        <select class="input a-status">${["draft", "inbox"].map((v) => `<option ${(a.status ?? "draft") === v ? "selected" : ""}>${v}</option>`).join("")}</select></label>
      <span class="hint small">Later steps read the new entry as <code>\${steps.&lt;step id&gt;.output.entry_id}</code>; to publish it, add a Publish step with that as its target. The same event handled twice makes it once.</span>
    </div>
    <div class="a-meta-wrap tf" ${METADATA_OPS.has(a.op) ? "" : "hidden"}><span>Metadata to set <span class="muted">(merged into the entry's metadata)</span></span></div>
    <div class="a-data-wrap tf" ${DATA_OPS.has(a.op) ? "" : "hidden"}><span>Fields to set <span class="muted">(field keys of the entry type and their new values, validated; checkbox and number values may be typed as text)</span></span></div>
    <label class="a-collection-wrap tf" ${COLLECTION_OPS.has(a.op) ? "" : "hidden"}><span>Collection</span>
      <input class="input a-collection" placeholder="slug or name, e.g. featured" value="${esc(a.collection_slug ?? "")}" /></label>
    <label class="a-reason-wrap tf" ${REVIEW_OPS.has(a.op) ? "" : "hidden"}><span>Reason <span class="muted">(optional; shown with the entry in the review queue)</span></span>
      <input class="input a-reason" placeholder="e.g. Refused: \${error.message}" value="${esc(a.reason ?? "")}" /></label>
    <label class="a-asset-wrap tf" ${ATTACH_OPS.has(a.op) ? "" : "hidden"}><span>Picture <span class="muted">(the asset's id or slug; a template to a step's picture works)</span></span>
      <input class="input a-asset" placeholder="e.g. \${steps.cover.output.images.0.asset.id}" value="${esc(a.asset ?? "")}" /></label>
    <label class="a-role-wrap tf" ${ATTACH_OPS.has(a.op) ? "" : "hidden"}><span>Role <span class="muted">(optional: hero, cover…)</span></span>
      <input class="input a-role" placeholder="e.g. cover-variant" value="${esc(a.role ?? "")}" /></label>
    <div class="a-target-wrap tf" ${CREATE_OPS.has(a.op) ? "hidden" : ""}><span>Target entry</span>
      <select class="input a-target-mode">
        ${modeOpt("default", "Triggering entry (default)")}
        ${modeOpt("slug", "By slug")}
        ${modeOpt("id", "By id")}
        ${modeOpt("query", "By query (find exactly one)")}
      </select>
      <input class="input a-entity-id" placeholder="e.g. \${person.id}" value="${esc(a.entity_id ?? "")}" ${targetMode === "id" ? "" : "hidden"} spellcheck="false" />
      <input class="input a-entity-slug" placeholder="e.g. $event.payload.entry_slug" value="${esc(a.entity_slug ?? "")}" ${targetMode === "slug" ? "" : "hidden"} />
      <textarea class="input mono a-entity-query" rows="4" spellcheck="false" ${targetMode === "query" ? "" : "hidden"}>${esc(a.entity_query ? JSON.stringify(a.entity_query, null, 2) : "")}</textarea>
      <label class="check small a-if-none-wrap" ${targetMode === "query" ? "" : "hidden"}><input type="checkbox" class="a-if-none-skip" ${a.if_none === "skip" ? "checked" : ""}/> If no entry matches, skip this step instead of failing the run</label>
      <span class="hint small a-target-hint">${TARGET_MODE_HINTS[targetMode]}</span>
    </div>`;
  wrap.querySelector(".a-meta-wrap")!.appendChild(kvEditor(a.metadata, "+ Add field"));
  wrap.querySelector(".a-data-wrap")!.appendChild(kvEditor(a.data, "+ Add field"));
  // Show only the fields the chosen op / target mode actually uses.
  const opSel = wrap.querySelector(".a-op") as HTMLSelectElement;
  opSel.addEventListener("change", () => {
    wrap.querySelector(".a-collection-wrap")!.toggleAttribute("hidden", !COLLECTION_OPS.has(opSel.value));
    wrap.querySelector(".a-entity-type-wrap")!.toggleAttribute("hidden", !ITEM_OPS.has(opSel.value));
    wrap.querySelector(".a-reason-wrap")!.toggleAttribute("hidden", !REVIEW_OPS.has(opSel.value));
    wrap.querySelector(".a-asset-wrap")!.toggleAttribute("hidden", !ATTACH_OPS.has(opSel.value));
    wrap.querySelector(".a-role-wrap")!.toggleAttribute("hidden", !ATTACH_OPS.has(opSel.value));
    wrap.querySelector(".a-meta-wrap")!.toggleAttribute("hidden", !METADATA_OPS.has(opSel.value));
    wrap.querySelector(".a-data-wrap")!.toggleAttribute("hidden", !DATA_OPS.has(opSel.value));
    wrap.querySelector(".a-create-wrap")!.toggleAttribute("hidden", !CREATE_OPS.has(opSel.value));
    wrap.querySelector(".a-target-wrap")!.toggleAttribute("hidden", CREATE_OPS.has(opSel.value));
    if (CREATE_OPS.has(opSel.value)) loadEntryTypes();
  });
  if (CREATE_OPS.has(a.op)) loadEntryTypes();
  const modeSel = wrap.querySelector(".a-target-mode") as HTMLSelectElement;
  modeSel.addEventListener("change", () => {
    wrap.querySelector(".a-entity-slug")!.toggleAttribute("hidden", modeSel.value !== "slug");
    wrap.querySelector(".a-entity-id")!.toggleAttribute("hidden", modeSel.value !== "id");
    wrap.querySelector(".a-entity-query")!.toggleAttribute("hidden", modeSel.value !== "query");
    wrap.querySelector(".a-if-none-wrap")!.toggleAttribute("hidden", modeSel.value !== "query");
    wrap.querySelector(".a-target-hint")!.innerHTML = TARGET_MODE_HINTS[modeSel.value];
  });
}

export function readEntry({ r, i, step, field, setOrDrop }: StepRead) {
  const op = field(".a-op")?.value;
  if (!op) return null;
  step.op = op;
  const mode = field(".a-target-mode")?.value || "default";
  setOrDrop("entity_slug", mode === "slug" ? field(".a-entity-slug")?.value.trim() : null);
  setOrDrop("entity_id", mode === "id" ? field(".a-entity-id")?.value.trim() : null);
  setOrDrop("entity_query", mode === "query" ? parseJsonObject(field(".a-entity-query")?.value, `Step ${i + 1} target query`) : null);
  setOrDrop("if_none", mode === "query" && (field(".a-if-none-skip") as HTMLInputElement | null)?.checked ? "skip" : null);
  // Blank = the current item: the engine takes the kind from the Run-on target or the triggering event.
  setOrDrop("entity_type", ITEM_OPS.has(op) ? field(".a-entity-type")?.value || null : null);
  setOrDrop("collection_slug", COLLECTION_OPS.has(op) ? field(".a-collection")?.value.trim() : null);
  setOrDrop("reason", REVIEW_OPS.has(op) ? field(".a-reason")?.value.trim() : null);
  setOrDrop("asset", ATTACH_OPS.has(op) ? field(".a-asset")?.value.trim() : null);
  setOrDrop("role", ATTACH_OPS.has(op) ? field(".a-role")?.value.trim() : null);
  const metadata = readKv(r.querySelector(".a-meta-wrap"));
  setOrDrop("metadata", METADATA_OPS.has(op) && Object.keys(metadata).length ? metadata : null);
  const data = readKv(r.querySelector(".a-data-wrap"));
  setOrDrop("data", DATA_OPS.has(op) && Object.keys(data).length ? data : null);
  const creates = CREATE_OPS.has(op);
  setOrDrop("entry_type", creates ? field(".a-entry-type")?.value.trim() : null);
  setOrDrop("title", creates ? field(".a-title")?.value.trim() : null);
  setOrDrop("status", creates ? field(".a-status")?.value : null);
  if (creates) { delete step.entity_slug; delete step.entity_id; delete step.entity_query; delete step.if_none; }
  return step;
}

export function fieldsSnapshot(wrap: HTMLElement, a: any) {
  const restoring = a.op === "restore";
  const parts: string[] = Array.isArray(a.parts) && a.parts.length ? a.parts : ["content", "collections", "assets"];
  wrap.innerHTML = `
    <label class="tf"><span>What to do</span>
      <select class="input a-sn-op"><option value="capture" ${restoring ? "" : "selected"}>Save a version of the entry</option><option value="restore" ${restoring ? "selected" : ""}>Put a saved version back</option></select></label>
    <label class="tf"><span>Name <span class="muted a-sn-label-note">(optional: what this version is, e.g. “before the rewrite”)</span></span>
      <input class="input a-sn-label" value="${esc(a.label ?? "")}" placeholder="before the rewrite" maxlength="100" /></label>
    <div class="a-sn-restore">
      <label class="tf"><span>Which version <span class="muted">(an earlier step's \${steps.save.output.snapshot_id}; empty = the entry's latest, or the latest with that name)</span></span>
        <input class="input a-sn-snapshot" value="${esc(a.snapshot ?? "")}" placeholder="\${steps.save.output.snapshot_id}" spellcheck="false" /></label>
      <div class="a-sn-parts">${[["content", "Title, summary, description, fields and metadata"], ["collections", "Collections"], ["assets", "Attached pictures and files"], ["status", "Status (publishing or unpublishing, only if you tick it)"]]
        .map(([v, l]) => `<label class="check"><input type="checkbox" class="a-sn-part" value="${v}" ${parts.includes(v) ? "checked" : ""} /> ${l}</label>`).join("")}</div>
    </div>
    <span class="hint small">Saving an unchanged entry reuses its latest version; an entry keeps its latest 20. Restoring runs like an edit: the usual events go out, and a dry run shows what would change without writing. Tags and linked resources aren't saved. Give the saving step an id to read <code>\${steps.&lt;step id&gt;.output.snapshot_id}</code> later.</span>`;
  const snOp = wrap.querySelector(".a-sn-op") as HTMLSelectElement;
  const syncSnapshot = () => {
    (wrap.querySelector(".a-sn-restore") as HTMLElement).hidden = snOp.value !== "restore";
  };
  snOp.addEventListener("change", syncSnapshot);
  syncSnapshot();
}

export function readSnapshot({ r, i, step, field, setOrDrop }: StepRead) {
  for (const key of ["op", "label", "snapshot", "parts"]) delete step[key];
  setOrDrop("label", field(".a-sn-label")?.value.trim());
  if (field(".a-sn-op")?.value === "restore") {
    step.op = "restore";
    setOrDrop("snapshot", field(".a-sn-snapshot")?.value.trim());
    const ticked = Array.from(r.querySelectorAll<HTMLInputElement>(".a-sn-part:checked")).map((box) => box.value);
    if (!ticked.length) throw new Error(`Step ${i + 1}: tick what to put back (content, collections, pictures, status).`);
    const standard = ticked.length === 3 && ["content", "collections", "assets"].every((p) => ticked.includes(p));
    setOrDrop("parts", standard ? null : ticked);
  }
  return step;
}

export function fieldsCollect(wrap: HTMLElement, a: any) {
  const ent = a.entity ?? "entry";
  wrap.innerHTML = `
    <label class="tf"><span>Gather</span>
      <select class="input a-c-entity">${[["entry", "Entries"], ["asset", "Assets"], ["resource", "Resources"]].map(([v, l]) => `<option value="${v}" ${ent === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
    <label class="tf"><span>Matching <span class="muted">(a query like a target's; dates may be relative, e.g. {"status": "published", "published_after": "-7d"})</span></span>
      <textarea class="input mono a-c-query" rows="4" spellcheck="false" placeholder='{"entry_type": "article", "status": "published", "published_after": "-7d"}'>${esc(a.query && Object.keys(a.query).length ? JSON.stringify(a.query, null, 2) : "")}</textarea></label>
    <label class="tf"><span>Also include <span class="muted">(extra fields per item, comma-separated, e.g. data.body)</span></span>
      <input class="input a-c-fields" value="${esc((a.fields ?? []).join(", "))}" /></label>
    <label class="tf"><span>At most</span><input class="input a-c-limit" type="number" min="1" max="250" value="${esc(a.limit ?? 25)}" /></label>
    <span class="hint small">Later steps read <code>\${steps.&lt;step id&gt;.output.text}</code> (a ready list for an AI prompt), <code>.rows</code> (each item; a render's pictures can take it whole) and <code>.count</code>. Give this step an id.</span>`;
}

export function readCollect({ i, step, field, setOrDrop }: StepRead) {
  step.entity = field(".a-c-entity")?.value || "entry";
  const rawQuery = field(".a-c-query")?.value.trim() ?? "";
  step.query = rawQuery ? parseJsonObject(rawQuery, `Step ${i + 1} query`) : {};
  const extra = (field(".a-c-fields")?.value ?? "").split(",").map((f) => f.trim()).filter(Boolean);
  setOrDrop("fields", extra.length ? extra : null);
  const limit = Number(field(".a-c-limit")?.value);
  const atMost = Number.isInteger(limit) && limit >= 1 ? Math.min(limit, 250) : 25;
  // The default isn't written unless the step already said it, so a collect without a limit still opens guided.
  if (atMost !== 25 || "limit" in step) step.limit = atMost;
  return step;
}

export function fieldsSchemaCheck(wrap: HTMLElement, a: any) {
  const docText = typeof a.document === "string" ? a.document : a.document == null ? "" : JSON.stringify(a.document);
  const schemaText = typeof a.schema === "string" ? a.schema : a.schema == null ? "" : JSON.stringify(a.schema, null, 2);
  wrap.innerHTML = `
    <label class="tf"><span>Check this document <span class="muted">(usually an earlier step's JSON, e.g. \${steps.page.output.json}, or any template)</span></span>
      <input class="input a-sc-document" value="${esc(docText)}" placeholder="\${steps.page.output.json}" /></label>
    <label class="tf"><span>Against this JSON Schema</span>
      <textarea class="input mono a-sc-schema" rows="7" spellcheck="false" placeholder='{"type": "object", "required": ["name", "url"], "properties": {"name": {"type": "string"}}}'>${esc(schemaText)}</textarea></label>
    <label class="tf"><span>Or take the schema from a resource <span class="muted">(its id or slug; the schema sits in its metadata under <code>schema</code>)</span></span>
      <input class="input a-sc-resource" value="${esc(a.schema_resource ?? "")}" /></label>
    <label class="tf"><span>Report at most <span class="muted">(problems; up to 50)</span></span>
      <input class="input a-sc-max" type="number" min="1" max="50" value="${esc(a.max_errors ?? 20)}" /></label>
    <label class="check"><input type="checkbox" class="a-sc-fail" ${a.fail_on_invalid ? "checked" : ""} /> Stop the run when the document doesn't fit</label>
    <span class="hint small">A document that doesn't fit is output, not a failed step: later steps read <code>\${steps.&lt;step id&gt;.output.valid}</code>, <code>.errors</code> (path and message) and <code>.text</code>. A malformed schema is refused as you write it. Give this step an id.</span>`;
}

export function readSchemaCheck({ i, step, field, setOrDrop }: StepRead) {
  const target = field(".a-sc-document")?.value.trim() ?? "";
  if (!target) throw new Error(`Step ${i + 1}: say what to check (e.g. \${steps.page.output.json}).`);
  step.document = /^[{[]/.test(target) ? (() => { try { return JSON.parse(target); } catch { return target; } })() : target;
  const schemaText = field(".a-sc-schema")?.value.trim() ?? "";
  const resource = field(".a-sc-resource")?.value.trim() ?? "";
  if (!schemaText && !resource) throw new Error(`Step ${i + 1}: give the JSON Schema, or the resource that holds it.`);
  setOrDrop("schema_resource", schemaText ? null : resource);
  setOrDrop("schema", !schemaText ? null : schemaText.startsWith("${") ? schemaText : parseJsonObject(schemaText, `Step ${i + 1} schema`));
  const max = Number(field(".a-sc-max")?.value);
  setOrDrop("max_errors", Number.isInteger(max) && max >= 1 && max !== 20 ? Math.min(max, 50) : null);
  setOrDrop("fail_on_invalid", (field(".a-sc-fail") as HTMLInputElement | null)?.checked ? true : null);
  return step;
}

export function fieldsMetric(wrap: HTMLElement, a: any) {
  const opNow = a.op === "read" || a.op === "add" ? a.op : "record";
  const windowSpec = String(a.window ?? "day");
  const windowKind = ["day", "week", "month"].includes(windowSpec) ? windowSpec : "explicit";
  wrap.innerHTML = `
    <label class="tf"><span>What to do</span>
      <select class="input a-mt-op"><option value="record" ${opNow === "record" ? "selected" : ""}>Record an observation</option><option value="add" ${opNow === "add" ? "selected" : ""}>Add to the count</option><option value="read" ${opNow === "read" ? "selected" : ""}>Read observations back</option></select></label>
    <label class="tf"><span>Metric <span class="muted">(a name: lowercase letters, digits, - and _)</span></span>
      <input class="input a-mt-metric" value="${esc(a.metric ?? "")}" placeholder="clicks" spellcheck="false" /></label>
    <div class="a-mt-record">
      <label class="tf"><span class="a-mt-value-label">Value</span>
        <input class="input a-mt-value" value="${esc(a.value ?? "")}" placeholder="\${input.clicks}" /></label>
      <label class="tf"><span>Window</span>
        <select class="input a-mt-window">${[["day", "The day of the run"], ["week", "The week of the run (Monday to Sunday)"], ["month", "The month of the run"], ["explicit", "A window I name…"]].map(([v, l]) => `<option value="${v}" ${windowKind === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <label class="tf a-mt-explicit-wrap"><span>The window <span class="muted">(2026-10-18, 2026-W42 or 2026-10; may be a template)</span></span>
        <input class="input a-mt-explicit" value="${esc(windowKind === "explicit" ? windowSpec : "")}" placeholder="2026-W42" spellcheck="false" /></label>
      <label class="tf a-mt-at-wrap"><span>Count the date as <span class="muted">(optional: a date to take the window from instead of the run's time, e.g. \${entry.published_at})</span></span>
        <input class="input a-mt-at" value="${esc(a.at ?? "")}" placeholder="\${entry.published_at}" /></label>
    </div>
    <div class="inline">
      <label class="tf"><span>Variant <span class="muted">(optional: a, b…)</span></span>
        <input class="input a-mt-variant" value="${esc(a.variant ?? "")}" placeholder="a" /></label>
      <label class="tf"><span>Subject <span class="muted">(optional: an entry slug, a campaign)</span></span>
        <input class="input a-mt-subject" value="${esc(a.subject ?? "")}" placeholder="\${entry.slug}" /></label>
      <label class="tf a-mt-unit-wrap"><span>Unit <span class="muted">(optional: cents, dollars, percent, seconds, bytes… are shown formatted; any other text follows the number)</span></span>
        <input class="input a-mt-unit" list="metric-units" value="${esc(a.unit ?? "")}" placeholder="cents" maxlength="16" spellcheck="false" /></label>
    </div>
    <div class="a-mt-read inline">
      <label class="tf"><span>From window</span>
        <input class="input a-mt-from" value="${esc(a.window_from ?? "")}" placeholder="2026-W40" spellcheck="false" /></label>
      <label class="tf"><span>To window</span>
        <input class="input a-mt-to" value="${esc(a.window_to ?? "")}" placeholder="2026-W44" spellcheck="false" /></label>
      <label class="tf"><span>At most</span>
        <input class="input a-mt-limit" type="number" min="1" max="250" value="${esc(String(a.limit ?? 50))}" /></label>
    </div>
    <span class="hint small a-mt-hint-record">Record is for a total you already have (clicks so far, followers today): recording again <strong>replaces</strong> the number, so a rerun doesn't double-count.</span>
    <span class="hint small a-mt-hint-add">Add is for counting things as they happen (one per signup): it raises the window's number by the value, <strong>once for each event</strong>. The same event handled twice adds once, a different event adds again. A run with no event behind it (a manual run) adds every time.</span>
    <span class="hint small">These are observations, not conclusions: nothing here compares variants or says what caused a number. One number is kept per metric, variant, subject and window. A dry run writes nothing. The <strong>Metrics</strong> page (Settings → Automation) lists them. Give this step an id to read <code>\${steps.&lt;step id&gt;.output.text}</code> from a read.</span>`;
  const opSel = wrap.querySelector(".a-mt-op") as HTMLSelectElement;
  const winSel = wrap.querySelector(".a-mt-window") as HTMLSelectElement;
  const syncMetric = () => {
    const read = opSel.value === "read";
    const adding = opSel.value === "add";
    (wrap.querySelector(".a-mt-value-label") as HTMLElement).innerHTML = adding
      ? `How much to add <span class="muted">(optional; 1 if left empty; a number, negative to count down, or a template)</span>`
      : `Value <span class="muted">(a number, or a template, e.g. \${input.clicks})</span>`;
    (wrap.querySelector(".a-mt-value") as HTMLInputElement).placeholder = adding ? "1" : "\${input.clicks}";
    (wrap.querySelector(".a-mt-hint-record") as HTMLElement).hidden = adding || read;
    (wrap.querySelector(".a-mt-hint-add") as HTMLElement).hidden = !adding;
    (wrap.querySelector(".a-mt-record") as HTMLElement).hidden = read;
    (wrap.querySelector(".a-mt-read") as HTMLElement).hidden = !read;
    (wrap.querySelector(".a-mt-unit-wrap") as HTMLElement).hidden = read;
    (wrap.querySelector(".a-mt-explicit-wrap") as HTMLElement).hidden = winSel.value !== "explicit";
    (wrap.querySelector(".a-mt-at-wrap") as HTMLElement).hidden = winSel.value === "explicit";
  };
  opSel.addEventListener("change", syncMetric);
  winSel.addEventListener("change", syncMetric);
  syncMetric();
}

export function readMetric({ i, step, field, setOrDrop }: StepRead) {
  const opChosen = field(".a-mt-op")?.value;
  const reading = opChosen === "read";
  const metric = field(".a-mt-metric")?.value.trim() ?? "";
  if (!metric) throw new Error(`Step ${i + 1}: name the metric (e.g. clicks).`);
  step.metric = metric;
  setOrDrop("variant", field(".a-mt-variant")?.value.trim());
  setOrDrop("subject", field(".a-mt-subject")?.value.trim());
  setOrDrop("unit", field(".a-mt-unit")?.value.trim());
  // `record` is the default, but a workflow that says it outright (the Square ones do) must open in the builder without losing it.
  const hadExplicitRecord = step.op === "record";
  for (const key of ["op", "value", "window", "at", "window_from", "window_to", "limit"]) delete step[key];
  if (reading) {
    step.op = "read";
    delete step.unit; // a read has no number of its own to name a unit for
    setOrDrop("window_from", field(".a-mt-from")?.value.trim());
    setOrDrop("window_to", field(".a-mt-to")?.value.trim());
    const limit = Number(field(".a-mt-limit")?.value);
    setOrDrop("limit", Number.isInteger(limit) && limit >= 1 && limit !== 50 ? Math.min(limit, 250) : null);
    return step;
  }
  const adding = opChosen === "add";
  if (adding) step.op = "add";
  else if (hadExplicitRecord) step.op = "record";
  const value = field(".a-mt-value")?.value.trim() ?? "";
  if (!value && !adding) throw new Error(`Step ${i + 1}: give the value to record (a number or a template).`);
  if (value) step.value = !Number.isNaN(Number(value)) ? Number(value) : value;
  const windowKind = field(".a-mt-window")?.value || "day";
  if (windowKind === "explicit") {
    const named = field(".a-mt-explicit")?.value.trim() ?? "";
    if (!named) throw new Error(`Step ${i + 1}: name the window (2026-10-18, 2026-W42 or 2026-10).`);
    step.window = named;
  } else {
    setOrDrop("window", windowKind === "day" ? null : windowKind);
    setOrDrop("at", field(".a-mt-at")?.value.trim());
  }
  return step;
}
