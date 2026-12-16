// biome-ignore-all lint/complexity/useOptionalChain: moved as written from the page's script, which Biome does not lint.
// biome-ignore-all lint/suspicious/useIterableCallbackReturn: moved as written from the page's script, which Biome does not lint.
// Condition rows, the workflow's own and a step's `when`.

import { fetchApi } from "../api/client";
import {
  type Choice,
  type EarlierStep,
  type FieldGroup,
  conditionValueText,
  conditionValueToSave,
  describeConditions,
  fieldGroups,
  needsValue,
  valueChoices,
} from "../conditions";
import { escapeHtml as esc } from "../html";
import { revalidate } from "./builder";
import { $, COND_OP_LABELS, KIND_LABELS, OPTIONS } from "./context";
import { stepOutputs } from "./stepOutputs";
import { readInputs } from "./trigger";

// ── Condition rows ────────────────────────────────────────────────────────
// A row is a labelled field picker (the trigger's fields, the run's inputs, earlier steps' results — lib/conditions.ts), the
// comparison, and a value box that offers choices where Marvin knows them (entry types, statuses, an approval's decision) and
// disappears when the comparison needs none. The hidden .c-field / .c-value hold what is saved, so reading a row is unchanged;
// "Type a path…" keeps any other field possible. Under the rows the conditions read back as a sentence.
const CUSTOM_FIELD = "__custom";

export let entryTypeChoices: Choice[] = [];

export function loadEntryTypeChoices() {
  fetchApi<any>("/api/platform/entry-types")
    .then((types) => {
      entryTypeChoices = (Array.isArray(types) ? types : types?.items ?? []).map((t: any) => ({ value: t.slug, label: t.name }));
      document.querySelectorAll<HTMLElement>(".cond-row").forEach((r) => syncCondValue(r));
      refreshCondSummaries();
    })
    .catch((e) => console.error("Could not load the entry types for the condition picker:", e));  // the entry type stays a typed value
}

function triggerTypeNow(): string {
  return ($("wf-trigger-type") as HTMLSelectElement | null)?.value || "event";
}

/** The steps before this one (and, for a step inside a repeat or a branch, before the step holding it) with a result to read. */
function earlierSteps(row: Element | null): EarlierStep[] {
  const out: EarlierStep[] = [];
  let step = row?.closest(".action-row") ?? null;
  while (step) {
    let prev = step.previousElementSibling;
    const found: EarlierStep[] = [];
    while (prev) {
      if (prev.classList.contains("action-row")) {
        const kind = (prev.querySelector(":scope > .action-head .a-kind") as HTMLSelectElement | null)?.value ?? "";
        const id = (prev.querySelector(":scope > .action-head .a-id") as HTMLInputElement | null)?.value.trim() ?? "";
        const keys = id && kind ? stepOutputs(kind, prev as HTMLElement) : [];
        if (keys.length) found.unshift({ id, label: KIND_LABELS[kind] || kind, keys });
      }
      prev = prev.previousElementSibling;
    }
    out.unshift(...found);
    step = step.parentElement?.closest(".action-row") ?? null;
  }
  return out;
}

function condGroups(row: Element | null): FieldGroup[] {
  const ttype = triggerTypeNow();
  const catalog = (OPTIONS.conditionFields || {})[ttype] || (OPTIONS.conditionFields || {}).event || [];
  const inStep = !!row?.closest(".a-when");
  return fieldGroups(catalog, { inputs: ttype === "manual" ? readInputs() : [], steps: inStep ? earlierSteps(row) : [] });
}

const condCtx = () => ({ entryTypes: entryTypeChoices, inputs: triggerTypeNow() === "manual" ? readInputs() : [] });

function fieldSelectHtml(groups: FieldGroup[], current: string): string {
  const known = groups.some((g) => g.options.some((o) => o.field === current));
  const groupsHtml = groups
    .map((g) => `<optgroup label="${esc(g.label)}">${g.options
      .map((o) => `<option value="${esc(o.field)}" ${o.field === current ? "selected" : ""} title="${esc(o.hint ?? o.field)}">${esc(o.label)}</option>`)
      .join("")}</optgroup>`)
    .join("");
  return `<option value="" ${current ? "" : "selected"} disabled>Choose what to check…</option>${groupsHtml}
    <option value="${CUSTOM_FIELD}" ${current && !known ? "selected" : ""}>Type a path…</option>`;
}

/** The value box for the row's field and comparison: choices, a text box, or nothing. */
function syncCondValue(row: HTMLElement) {
  const field = (row.querySelector(".c-field") as HTMLInputElement).value.trim();
  const op = (row.querySelector(".c-op") as HTMLSelectElement).value;
  const valueInput = row.querySelector(".c-value") as HTMLInputElement;
  const pick = row.querySelector(".c-value-pick") as HTMLSelectElement;
  const wrap = row.querySelector(".c-value-wrap") as HTMLElement;
  wrap.hidden = !needsValue(op);
  const choices = op === "in" ? null : valueChoices(field, condCtx());
  if (choices) {
    const current = valueInput.value;
    const listed = choices.some((c) => c.value === current);
    pick.innerHTML = `<option value="" disabled ${current ? "" : "selected"}>Choose…</option>${choices
      .map((c) => `<option value="${esc(c.value)}" ${c.value === current ? "selected" : ""}>${esc(c.label)}</option>`)
      .join("")}${current && !listed ? `<option value="${esc(current)}" selected>${esc(current)}</option>` : ""}`;
  }
  pick.hidden = !choices;
  valueInput.hidden = !!choices;
  valueInput.placeholder = op === "in" ? "one, two, three" : "value";
}

/** Read the conditions back as a sentence under their rows: the workflow's "Only if", or a step's summary line. */
function refreshCondSummary(container: Element | null) {
  if (!container) return;
  const rows = [...container.querySelectorAll(":scope .cond-row")];
  const list = rows.map((r) => ({
    field: (r.querySelector(".c-field") as HTMLInputElement).value.trim(),
    op: (r.querySelector(".c-op") as HTMLSelectElement).value,
    value: (r.querySelector(".c-value") as HTMLInputElement).value,
  })).filter((c) => c.field);
  const sentence = describeConditions(list, condGroups(rows[0] ?? container), condCtx());
  if (container.id === "wf-conditions") {
    const out = $("wf-cond-summary");
    out.textContent = sentence ? `Runs only if ${sentence}.` : "";
    out.hidden = !sentence;
    return;
  }
  const details = container.closest(".a-when");
  const summary = details?.querySelector(":scope > summary");
  if (summary) summary.innerHTML = sentence ? `Only runs when <strong>${esc(sentence)}</strong>` : "Only run this step when…";
}

export function refreshCondSummaries() {
  refreshCondSummary(document.getElementById("wf-conditions"));
  document.querySelectorAll(".a-when-rows").forEach((r) => refreshCondSummary(r));
}

/** What a condition row saves as its value: the original, when the box still shows it, else the typed text. */
export function readConditionValue(row: Element): unknown {
  const text = (row.querySelector(".c-value") as HTMLInputElement).value;
  const orig = (row as HTMLElement).dataset.orig;
  return conditionValueToSave(text, orig === undefined ? undefined : JSON.parse(orig));
}

export function conditionRow(c: any = {}) {
  const row = document.createElement("div");
  row.className = "row cond-row";
  const field = String(c.field ?? "");
  // A value that isn't text (a number, true/false, a list) shows as text; untouched, it is saved as it was (readConditionValue).
  if (typeof c.value !== "string" && c.value !== undefined) row.dataset.orig = JSON.stringify(c.value);
  const ops = (OPTIONS.conditionOps || []).map((o: string) => `<option value="${esc(o)}" ${c.op === o ? "selected" : ""}>${esc(COND_OP_LABELS[o] || o)}</option>`).join("");
  row.innerHTML = `
    <span class="c-field-wrap">
      <select class="input c-field-pick" aria-label="What to check"></select>
      <input class="input c-field-path" placeholder="a path, e.g. event.payload.type" value="${esc(field)}" hidden />
      <input type="hidden" class="c-field" value="${esc(field)}" />
    </span>
    <select class="input c-op" aria-label="How to compare">${ops}</select>
    <span class="c-value-wrap">
      <select class="input c-value-pick" aria-label="Value" hidden></select>
      <input class="input c-value" placeholder="value" value="${esc(conditionValueText(c.value))}" aria-label="Value" />
    </span>
    <button type="button" class="icon-btn" title="Remove">✕</button>`;
  const pick = row.querySelector(".c-field-pick") as HTMLSelectElement;
  const path = row.querySelector(".c-field-path") as HTMLInputElement;
  const hidden = row.querySelector(".c-field") as HTMLInputElement;
  const fill = () => {
    pick.innerHTML = fieldSelectHtml(condGroups(row.isConnected ? row : null), hidden.value);
    path.hidden = pick.value !== CUSTOM_FIELD;
  };
  fill();
  // The step list changes while the form is open: offer the steps before this one as they are now.
  pick.addEventListener("focus", fill);
  pick.addEventListener("change", () => {
    const chosen = pick.value;
    if (chosen === CUSTOM_FIELD) {
      path.hidden = false;
      path.focus();
    } else if (chosen.endsWith(".")) {  // a start such as a type's field: the person types the rest
      path.hidden = false;
      path.value = chosen;
      hidden.value = chosen;
      pick.value = CUSTOM_FIELD;
      path.focus();
    } else {
      path.hidden = true;
      path.value = chosen;
      hidden.value = chosen;
    }
    syncCondValue(row);
    refreshCondSummary(row.parentElement);
  });
  path.addEventListener("input", () => { hidden.value = path.value.trim(); syncCondValue(row); refreshCondSummary(row.parentElement); });
  row.querySelector(".c-op")!.addEventListener("change", () => { syncCondValue(row); refreshCondSummary(row.parentElement); });
  row.querySelector(".c-value-pick")!.addEventListener("change", (e) => {
    (row.querySelector(".c-value") as HTMLInputElement).value = (e.target as HTMLSelectElement).value;
    refreshCondSummary(row.parentElement);
  });
  row.querySelector(".c-value")!.addEventListener("input", () => refreshCondSummary(row.parentElement));
  row.querySelector(".icon-btn")!.addEventListener("click", () => { const parent = row.parentElement; row.remove(); refreshCondSummary(parent); revalidate(); });
  syncCondValue(row);
  queueMicrotask(() => { fill(); syncCondValue(row); });  // once it is in the form, with the steps before it to offer
  return row;
}

// The workspace's entry types, for "Create an entry" — loaded once, on first use, into a datalist.
let entryTypesLoaded = false;

export async function loadEntryTypes() {
  if (entryTypesLoaded) return;
  entryTypesLoaded = true;
  try {
    const types: any[] = await fetchApi("/api/platform/entry-types");
    const dl = document.createElement("datalist");
    dl.id = "wf-entry-types";
    dl.innerHTML = (Array.isArray(types) ? types : (types as any)?.items ?? [])
      .map((t: any) => `<option value="${esc(t.slug)}">${esc(t.name)}</option>`).join("");
    document.body.appendChild(dl);
  } catch { entryTypesLoaded = false; } // free text still works
}

// ── A step's `when`: condition rows like the workflow's own, or JSON for a grouped one ({any}, {not}…) ──
function isLeaf(c: any): boolean {
  return !!c && typeof c === "object" && typeof c.field === "string" && !("all" in c || "any" in c || "not" in c);
}

export function whenEditor(when: any): HTMLElement {
  const wrap = document.createElement("div");
  const list = when == null ? [] : Array.isArray(when) ? when : [when];
  if (!list.every(isLeaf)) {
    wrap.innerHTML = `<textarea class="input mono a-when-json" rows="4" spellcheck="false">${esc(JSON.stringify(when, null, 2))}</textarea>`;
    return wrap;
  }
  const rows = document.createElement("div");
  rows.className = "rows a-when-rows";
  list.forEach((c) => rows.appendChild(conditionRow(c)));
  const add = document.createElement("button");
  add.type = "button"; add.className = "linkish"; add.textContent = "+ Add condition";
  add.addEventListener("click", () => rows.appendChild(conditionRow()));
  wrap.append(rows, add);
  queueMicrotask(() => refreshCondSummary(rows));  // once the row is in the step: its summary reads the rows back
  return wrap;
}

export function withWhen(step: any, row: Element | undefined): any {
  const json = row?.querySelector(":scope > .a-when .a-when-json") as HTMLTextAreaElement | null;
  if (json) {
    const text = json.value.trim();
    if (!text) delete step.when;
    else {
      try { step.when = JSON.parse(text); } catch (e: any) { throw new Error(`A step's “Only run when”: ${e.message}`); }
    }
    return step;
  }
  const conds = [...(row?.querySelectorAll(":scope > .a-when .a-when-rows .cond-row") ?? [])].map((r) => {
    const field = (r.querySelector(".c-field") as HTMLInputElement).value.trim();
    return field ? { field, op: (r.querySelector(".c-op") as HTMLSelectElement).value, value: readConditionValue(r) } : null;
  }).filter(Boolean);
  if (conds.length) step.when = conds.length === 1 ? conds[0] : conds;
  else delete step.when;
  return step;
}
