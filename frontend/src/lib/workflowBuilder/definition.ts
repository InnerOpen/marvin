// biome-ignore-all lint/suspicious/useIterableCallbackReturn: moved as written from the page's script, which Biome does not lint.
// The builder's fields to and from a workflow definition, and its Run-on selector.

import { previewAutomation } from "../api/automations";
import { escapeHtml as esc } from "../html";
import { setJsonMode } from "./builder";
import { conditionRow, readConditionValue, refreshCondSummaries } from "./conditions";
import { $, ENTRY_OP_LABELS, KIND_LABELS } from "./context";
import { kvEditor, readKv } from "./editors";
import { actionRow, readSteps } from "./rows";
import { fillTriggers, inputRow, readInputs, syncTriggerType } from "./trigger";

let originalTarget: any = null;  // same idea for the top-level `target` selector

// …and for top-level keys the builder has no fields for (`on_failure`), so a guided save keeps them.
const BUILDER_KEYS = new Set(["trigger", "target", "conditions", "actions"]);

let originalExtras: Record<string, unknown> = {};

// The schedule a workflow was opened with: a kind the form doesn't edit (once) is saved back unchanged.
let ORIGINAL_SCHEDULE: any = null;

export function readDefinition() {
  const conditions = [...$("wf-conditions").querySelectorAll(".cond-row")].map((r) => {
    const field = (r.querySelector(".c-field") as HTMLInputElement).value.trim();
    const op = (r.querySelector(".c-op") as HTMLSelectElement).value;
    return field ? { field, op, value: readConditionValue(r) } : null;
  }).filter(Boolean);

  const actions = readSteps($("wf-actions"));

  const ttype = ($("wf-trigger-type") as HTMLSelectElement).value;
  let trigger: any;
  if (ttype === "event") {
    trigger = { type: "event", event: ($("wf-trigger") as HTMLSelectElement).value };
  } else if (ttype === "schedule" && ($("wf-sched-kind") as HTMLSelectElement).value === "cron") {
    const tz = ($("wf-cron-tz") as HTMLInputElement).value.trim();
    const cronExpr = ($("wf-cron-expr") as HTMLInputElement).value.trim();
    trigger = { type: "schedule", schedule_type: "cron", schedule_config: { cron_expression: cronExpr, ...(tz ? { timezone: tz } : {}) } };
  } else if (ttype === "schedule" && ORIGINAL_SCHEDULE && !["interval", "cron"].includes(ORIGINAL_SCHEDULE.schedule_type)) {
    trigger = ORIGINAL_SCHEDULE;  // a kind the form doesn't edit (once, at a time): kept as it was
  } else if (ttype === "schedule") {
    const n = Math.max(1, parseInt(($("wf-sched-n") as HTMLInputElement).value || "1", 10));
    const unit = parseInt(($("wf-sched-unit") as HTMLSelectElement).value, 10);
    trigger = { type: "schedule", schedule_type: "interval", schedule_config: { interval_seconds: n * unit } };
  } else if (ttype === "manual") {
    const inputs = readInputs();
    trigger = { type: "manual", ...(inputs.length ? { inputs } : {}) };
  } else if (ttype === "chained" || ttype === "on_error") {
    const target = ($("wf-chained-target") as HTMLSelectElement).value;
    trigger = { type: ttype, ...(target && target !== "any" ? { automation: target } : {}) };
  } else if (ttype === "incoming_webhook") {
    const wh = ($("wf-webhook-target") as HTMLSelectElement).value;
    trigger = { type: ttype, ...(wh && wh !== "any" ? { webhook: wh } : {}) };
  } else {
    trigger = { type: ttype };
  }
  return { ...originalExtras, trigger, ...readTarget(), conditions, actions };
}

// The optional "Run on" selector (FROM clause). Returns {} or { target: {...} }.
function readTarget() {
  if (!($("wf-target-on") as HTMLInputElement).checked) return {};
  const entity = targetEntity();
  // Overlay onto the loaded query (same entity only) so keys this form doesn't know survive; `query`
  // is the legacy alias for `text` and is folded into it.
  const query: any = { ...((originalTarget?.entity ?? "entry") === entity ? originalTarget?.query ?? {} : {}) };
  delete query.query;
  const setOrDrop = (key: string, value: unknown) => {
    if (value || value === false) query[key] = value; else delete query[key];
  };
  setOrDrop("text", ($("wf-t-text") as HTMLInputElement).value.trim());
  setOrDrop("collection", ($("wf-t-collection") as HTMLInputElement).value.trim());
  if (entity !== "entry") {
    const tags = ($("wf-t-tags") as HTMLInputElement).value.split(",").map((s) => s.trim()).filter(Boolean);
    setOrDrop("tags", tags.length ? tags : null);
    const unattached = ($("wf-t-unattached") as HTMLSelectElement).value;
    setOrDrop("unattached", unattached ? unattached === "true" : null);
    setOrDrop("trashed", ($("wf-t-trashed") as HTMLInputElement).checked);
    if (entity === "asset") {
      const versions = ($("wf-t-versions") as HTMLSelectElement).value;
      setOrDrop("versions", versions === "true" ? true : versions || null); // unset: originals only (the target default)
      setOrDrop("asset_type", ($("wf-t-asset-type") as HTMLSelectElement).value);
      setOrDrop("mime_type", ($("wf-t-mime") as HTMLInputElement).value.trim());
    } else {
      setOrDrop("resource_type", ($("wf-t-resource-type") as HTMLInputElement).value.trim());
    }
    return { target: { entity, query } };
  }
  setOrDrop("entry_type", ($("wf-t-type") as HTMLInputElement).value.trim());
  setOrDrop("status", ($("wf-t-status") as HTMLSelectElement).value);
  // Unchecked means "don't filter": left out, not stored as false.
  // "" = any (dropped), "yes" = has some (true), "no" = has none (false).
  const yesNo = (id: string) => ({ yes: true, no: false } as Record<string, boolean>)[($(id) as HTMLSelectElement).value] ?? null;
  setOrDrop("has_images", yesNo("wf-t-images"));
  setOrDrop("has_assets", yesNo("wf-t-assets"));
  setOrDrop("has_resources", yesNo("wf-t-resources"));
  const metadata = readKv($("wf-t-meta"));
  setOrDrop("metadata", Object.keys(metadata).length ? metadata : null);
  const data = readKv($("wf-t-data"));
  setOrDrop("data", Object.keys(data).length ? data : null);
  return { target: { entity: "entry", query } };
}

function targetEntity(): string {
  return ($("wf-t-entity") as HTMLSelectElement).value || "entry";
}

export function syncTargetBody() {
  const on = ($("wf-target-on") as HTMLInputElement).checked;
  $("wf-target-body").toggleAttribute("hidden", !on);
  // Show only the filters of the chosen entity (data-for lists the entities a filter applies to).
  const entity = targetEntity();
  $("wf-target-body").querySelectorAll<HTMLElement>("[data-for]").forEach((el) => {
    el.toggleAttribute("hidden", !(el.dataset.for ?? "").split(" ").includes(entity));
  });
  $("wf-t-text-label").textContent = entity === "entry" ? "Title contains" : "Name contains";
}

// Dry-run the target selector: show which entries it would act on, without running anything.
export async function runPreview() {
  const status = $("wf-preview-status");
  const result = $("wf-preview-result");
  status.textContent = "Resolving…"; status.className = "hint";
  result.setAttribute("hidden", "");
  try {
    const res: any = await previewAutomation(readDefinition());
    if (res.error) { status.textContent = `Query error: ${res.error}`; status.className = "hint error"; return; }
    const total = res.total ?? 0;
    const matches = res.matches ?? [];
    const plural: Record<string, string> = { entry: "entries", asset: "assets", resource: "resources" };
    const entity = targetEntity();
    const noun = (n: number) => `${n} ${n === 1 ? entity : plural[entity] ?? `${entity}s`}`;
    status.textContent = "";
    const cappedNote = res.capped ? ` <span class="muted">(capped: only the first are shown/run)</span>` : "";
    const chips = matches.length
      ? matches.map((m: any) => `<span class="chip">${esc(m.title || m.name || m.slug || m.id)}</span>`).join("")
      : `<span class="muted">Nothing passes the conditions.</span>`;
    result.innerHTML =
      `<div class="preview-head">Query matches <strong>${noun(total)}</strong>${cappedNote}. `
      + `After conditions, it would run on <strong>${noun(matches.length)}</strong>:</div>`
      + `<div class="preview-chips">${chips}</div>`;
    result.removeAttribute("hidden");
  } catch (e: any) {
    status.textContent = `Error: ${e?.message ?? e}`; status.className = "hint error";
  }
}

// Put a definition into the guided builder's fields.
export function loadDefinition(def: any) {
  fillTriggers();
  const trig = def.trigger ?? {};
  ($("wf-trigger-type") as HTMLSelectElement).value = trig.type || "event";
  if (trig.event) ($("wf-trigger") as HTMLSelectElement).value = trig.event;
  ORIGINAL_SCHEDULE = trig.type === "schedule" ? trig : null;
  const isCron = trig.type === "schedule" && trig.schedule_type === "cron";
  ($("wf-sched-kind") as HTMLSelectElement).value = isCron ? "cron" : "interval";
  ($("wf-cron-expr") as HTMLInputElement).value = isCron ? trig.schedule_config?.cron_expression ?? "" : "";
  ($("wf-cron-tz") as HTMLInputElement).value = isCron ? trig.schedule_config?.timezone ?? "" : "";
  $("wf-inputs").replaceChildren(...(trig.type === "manual" ? trig.inputs ?? [] : []).map((spec: any) => inputRow(spec)));
  if (trig.type === "schedule") {
    const secs = trig.schedule_config?.interval_seconds || 86400;
    const unit = secs % 86400 === 0 ? 86400 : secs % 3600 === 0 ? 3600 : 60;
    ($("wf-sched-n") as HTMLInputElement).value = String(Math.max(1, Math.round(secs / unit)));
    ($("wf-sched-unit") as HTMLSelectElement).value = String(unit);
  }
  if (trig.type === "chained" || trig.type === "on_error") {
    ($("wf-chained-target") as HTMLSelectElement).value = trig.automation || "any";
  }
  if (trig.type === "incoming_webhook") {
    ($("wf-webhook-target") as HTMLSelectElement).value = trig.webhook || "any";
  }
  syncTriggerType();

  // Restore the "Run on" target selector.
  const tgt = def.target;
  const tq = tgt?.query ?? {};
  originalTarget = tgt ?? null;
  ($("wf-target-on") as HTMLInputElement).checked = !!tgt;
  ($("wf-t-entity") as HTMLSelectElement).value = tgt?.entity ?? "entry";
  ($("wf-t-asset-type") as HTMLSelectElement).value = typeof tq.asset_type === "string" ? tq.asset_type : "";
  ($("wf-t-mime") as HTMLInputElement).value = tq.mime_type ?? "";
  ($("wf-t-resource-type") as HTMLInputElement).value = tq.resource_type ?? "";
  ($("wf-t-tags") as HTMLInputElement).value = Array.isArray(tq.tags) ? tq.tags.join(", ") : tq.tags ?? "";
  ($("wf-t-unattached") as HTMLSelectElement).value = typeof tq.unattached === "boolean" ? String(tq.unattached) : "";
  ($("wf-t-versions") as HTMLSelectElement).value = tq.versions === true || tq.versions === "true" ? "true" : tq.versions === "all" ? "all" : "";
  ($("wf-t-trashed") as HTMLInputElement).checked = !!tq.trashed;
  ($("wf-t-type") as HTMLInputElement).value = tq.entry_type ?? "";
  ($("wf-t-status") as HTMLSelectElement).value = tq.status ?? "";
  ($("wf-t-text") as HTMLInputElement).value = tq.text ?? tq.query ?? "";
  ($("wf-t-collection") as HTMLInputElement).value = tq.collection ?? "";
  const yesNoValue = (v: unknown) => (v === true || v === "true" ? "yes" : v === false || v === "false" ? "no" : "");
  ($("wf-t-images") as HTMLSelectElement).value = yesNoValue(tq.has_images);
  ($("wf-t-assets") as HTMLSelectElement).value = yesNoValue(tq.has_assets);
  ($("wf-t-resources") as HTMLSelectElement).value = yesNoValue(tq.has_resources);
  const metaWrap = $("wf-t-meta"); metaWrap.innerHTML = "";
  metaWrap.appendChild(kvEditor(tq.metadata));
  const dataWrap = $("wf-t-data"); dataWrap.innerHTML = "";
  dataWrap.appendChild(kvEditor(tq.data));
  syncTargetBody();
  ($("wf-preview-result") as HTMLElement).setAttribute("hidden", "");

  const condWrap = $("wf-conditions"); condWrap.innerHTML = "";
  (def.conditions ?? []).forEach((c: any) => condWrap.appendChild(conditionRow(c)));
  queueMicrotask(refreshCondSummaries);
  const actWrap = $("wf-actions"); actWrap.innerHTML = "";
  (def.actions?.length ? def.actions : [{}]).forEach((a: any) => actWrap.appendChild(actionRow(a)));
  originalExtras = Object.fromEntries(Object.entries(def).filter(([key]) => !BUILDER_KEYS.has(key)));
  showOnFailureNote(def.on_failure);
}

// The builder has no fields for `on_failure` steps; say they're there (they're kept on save).
function showOnFailureNote(steps: any) {
  const note = $("wf-on-failure-note");
  const list: any[] = Array.isArray(steps) ? steps : [];
  note.toggleAttribute("hidden", !list.length);
  if (!list.length) return;
  const names = list.map((a: any) => ENTRY_OP_LABELS[a.op] ?? a.op ?? KIND_LABELS[a.kind] ?? a.kind).join(", ");
  note.innerHTML = `If a step fails: ${esc(names)} <span class="muted">(on-failure steps, kept as they are)</span>
    <button type="button" class="linkish wf-on-failure-json">Edit as JSON</button>`;
  note.querySelector(".wf-on-failure-json")!.addEventListener("click", () => setJsonMode(true));
}
