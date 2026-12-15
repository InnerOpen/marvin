// biome-ignore-all lint/style/useTemplate: moved as written from the page's script, which Biome does not lint.
// Step rows: one step's header and fields, a parallel step's branches, and reading a list of rows back.

import { escapeHtml as esc } from "../html";
import { revalidate } from "./builder";
import { whenEditor, withWhen } from "./conditions";
import {
  KIND_LABELS,
  MAX_BRANCH_STEPS,
  NOT_IN_REPEAT,
  OPTIONS,
  ORIGINAL_ACTION,
  defaultKind,
  orderedKinds,
} from "./context";
import { stepOutputs } from "./stepOutputs";
import { buildKindFields, readStep } from "./steps/index";

// ── Action rows (kind-dependent fields) ───────────────────────────────────
export function actionRow(a: any = {}, inner = false) {
  const row = document.createElement("div");
  row.className = "row action-row";
  ORIGINAL_ACTION.set(row, a);
  const selectedKind = a.kind || defaultKind();
  const aiOpsAvailable = (OPTIONS.operations || []).length > 0;
  const kinds = orderedKinds()
    .filter((k: string) => !inner || !NOT_IN_REPEAT.has(k) || k === selectedKind)
    .map((k: string) => {
      // Mark the AI-operation kind unavailable when AI/the automation source is off — unless this
      // step already is an operation (so an existing step still renders + can be fixed).
      const off = k === "operation" && !aiOpsAvailable && selectedKind !== "operation";
      const label = KIND_LABELS[k] || k;
      return `<option value="${esc(k)}" ${selectedKind === k ? "selected" : ""} ${off ? "disabled" : ""}>${esc(label)}${off ? " (needs AI)" : ""}</option>`;
    })
    .join("");
  row.innerHTML = `
    <div class="action-head">
      <span class="a-num" aria-hidden="true"></span>
      <select class="input a-kind">${kinds}</select>
      <label class="a-id-wrap small" title="A short name later steps use to read this step's result: \${steps.<id>.output…}">id
        <input class="input a-id" value="${esc(a.id ?? "")}" placeholder="e.g. story" spellcheck="false" autocomplete="off" /></label>
      <button type="button" class="icon-btn" title="Remove step">✕</button>
    </div>
    <div class="a-fields"></div>
    <div class="a-key hint small" hidden></div>
    <details class="a-when" ${a.when ? "open" : ""}>
      <summary class="small">Only run this step when…</summary>
      <div class="a-when-body"></div>
      <span class="hint small">Same as the workflow's conditions, and it can read earlier steps' answers, e.g. <code>steps.check.output.is_spam</code>. When it isn't met the step is skipped (not failed) and the run goes on. Two steps with opposite conditions make an if/else.</span>
    </details>`;
  row.querySelector(".a-when-body")!.appendChild(whenEditor(a.when));
  const kindSel = row.querySelector(".a-kind") as HTMLSelectElement;
  const fields = row.querySelector(".a-fields") as HTMLElement;
  const renderKey = () => stepKey(row, kindSel.value);
  const render = () => { fields.innerHTML = ""; fields.appendChild(kindFields(kindSel.value, a)); renderKey(); };
  kindSel.addEventListener("change", () => render());
  // The key follows what's typed: the id, an AI step's answer fields, a media or entry op.
  row.addEventListener("input", (e) => { if (!(e.target as HTMLElement).closest(".a-when")) renderKey(); });
  row.addEventListener("change", (e) => { if (!(e.target as HTMLElement).closest(".a-when")) renderKey(); });
  row.querySelector(".a-key")!.addEventListener("click", (e) => {
    const chip = (e.target as HTMLElement).closest(".ref-chip") as HTMLElement | null;
    if (!chip) return;
    navigator.clipboard?.writeText(chip.dataset.ref ?? "").then(() => {
      chip.classList.add("copied");
      setTimeout(() => chip.classList.remove("copied"), 1200);
    }, () => {});
  });
  row.querySelector(".icon-btn")!.addEventListener("click", () => { row.remove(); revalidate(); });
  render();
  return row;
}

/** One branch of a parallel step: its name and its steps (ordinary rows, up to MAX_BRANCH_STEPS). */
export function branchBlock(branch: any, onChange: () => void): HTMLElement {
  const el = document.createElement("div");
  el.className = "a-p-branch";
  el.innerHTML = `
    <div class="a-p-head">
      <label class="tf"><span>Branch name <span class="muted">(lower case, e.g. images)</span></span>
        <input class="input a-p-name" value="${esc(branch.name ?? "")}" placeholder="e.g. images" spellcheck="false" autocomplete="off" /></label>
      <button type="button" class="icon-btn a-p-remove" title="Remove branch">✕</button>
    </div>
    <div class="a-p-steps rows"></div>
    <button type="button" class="linkish a-p-add-step">+ Add a step to this branch</button>`;
  const box = el.querySelector(".a-p-steps") as HTMLElement;
  for (const step of (Array.isArray(branch.steps) && branch.steps.length ? branch.steps : [{}])) box.appendChild(actionRow(step, true));
  const add = el.querySelector(".a-p-add-step") as HTMLButtonElement;
  const syncAdd = () => { add.hidden = box.querySelectorAll(":scope > .action-row").length >= MAX_BRANCH_STEPS; };
  add.addEventListener("click", () => { box.appendChild(actionRow({}, true)); syncAdd(); revalidate(); });
  box.addEventListener("click", () => setTimeout(syncAdd));  // a removed step frees a place
  el.querySelector(".a-p-remove")!.addEventListener("click", () => { el.remove(); onChange(); revalidate(); });
  syncAdd();
  return el;
}

function stepKey(row: HTMLElement, kind: string) {
  // The row's own box and id — a repeat row holds inner steps with theirs.
  const box = row.querySelector(":scope > .a-key") as HTMLElement;
  const keys = stepOutputs(kind, row);
  box.hidden = keys.length === 0;
  if (!keys.length) return;
  const id = (row.querySelector(":scope > .action-head .a-id") as HTMLInputElement).value.trim();
  if (!id) {
    box.innerHTML = `To use this step's result later (${keys.map((k) => `<code>${esc(k)}</code>`).join(", ")}), give it an <b>id</b> above.`;
    return;
  }
  const chips = keys
    .map((k) => { const ref = "${steps." + id + ".output." + k + "}"; return `<button type="button" class="ref-chip" data-ref="${esc(ref)}" title="Copy">${esc(ref)}</button>`; })
    .join(" ");
  box.innerHTML = `Use its result: ${chips} <span class="muted">Click to copy. A later step's “Only run this step when…” offers it under <b>Earlier steps</b>.</span>`;
}

/** A step's form, with any single-line box whose saved value holds a line break made a text box: an input would drop the
 * breaks on the next save (a multi-line approval question or message set in JSON). */
function kindFields(kind: string, a: any): HTMLElement {
  return keepLineBreaks(buildKindFields(kind, a));
}

function keepLineBreaks(root: HTMLElement): HTMLElement {
  root.querySelectorAll<HTMLInputElement>('input.input:not([type]), input.input[type="text"]').forEach((input) => {
    const raw = input.getAttribute("value") ?? "";
    if (!raw.includes("\n")) return;
    const box = document.createElement("textarea");
    box.className = input.className;
    box.placeholder = input.placeholder;
    box.rows = Math.min(raw.split("\n").length, 12);
    box.value = raw;
    input.replaceWith(box);
  });
  return root;
}

/** The steps in a list of rows — its own rows only, not a repeat's inner ones. */
export function readSteps(box: Element): any[] {
  const rows = [...box.querySelectorAll(":scope > .action-row")];
  return rows.map((r, i) => readStep(r, i)).map((step, i) => (step ? withWhen(step, rows[i]) : step)).filter(Boolean);
}
