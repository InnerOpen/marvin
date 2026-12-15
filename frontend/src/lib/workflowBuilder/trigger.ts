// biome-ignore-all lint/complexity/useOptionalChain: moved as written from the page's script, which Biome does not lint.
// biome-ignore-all lint/suspicious/useIterableCallbackReturn: moved as written from the page's script, which Biome does not lint.
// The builder's trigger: its type and schedule, and the inputs a manual run asks for.

import { escapeHtml as esc } from "../html";
import { inputRequired } from "../workflowJson";
import { prettyEvent } from "../workflowList";
import { revalidate } from "./builder";
import { refreshCondSummaries } from "./conditions";
import { $, OPTIONS, TRIGGER_TYPE_LABELS } from "./context";

export function webhookName(ref: string | undefined): string {
  if (!ref || ref === "any") return "any incoming webhook";
  const w = (OPTIONS.incomingWebhooks || []).find((x: any) => x.slug === ref || x.id === ref);
  return w ? w.name : ref;
}

export function automationName(ref: string | undefined): string {
  if (!ref || ref === "any") return "any workflow";
  const a = (OPTIONS.automations || []).find((x: any) => x.slug === ref || x.id === ref);
  return a ? a.name : ref;
}

export function fillTriggers() {
  const typeSel = $("wf-trigger-type") as HTMLSelectElement;
  typeSel.innerHTML = (OPTIONS.triggerTypes || ["event"])
    .map((t: string) => `<option value="${esc(t)}">${esc(TRIGGER_TYPE_LABELS[t] || t)}</option>`)
    .join("");
  const evSel = $("wf-trigger") as HTMLSelectElement;
  const groups = OPTIONS.triggerGroups as Record<string, string[]> | undefined;
  if (groups && Object.keys(groups).length) {
    // Grouped by family (Entries/Assets/Forms/…) — 26 events read better as optgroups.
    evSel.innerHTML = Object.entries(groups)
      .map(([label, evs]) => `<optgroup label="${esc(label)}">${
        evs.map((t) => `<option value="${esc(t)}">${esc(prettyEvent(t))}</option>`).join("")
      }</optgroup>`).join("");
  } else {
    evSel.innerHTML = (OPTIONS.triggers || [])
      .map((t: string) => `<option value="${esc(t)}">${esc(prettyEvent(t))}</option>`).join("");
  }
  const chSel = $("wf-chained-target") as HTMLSelectElement;
  chSel.innerHTML = `<option value="any">Any workflow</option>` +
    (OPTIONS.automations || []).map((a: any) => `<option value="${esc(a.slug)}">${esc(a.name)}</option>`).join("");
  const whSel = $("wf-webhook-target") as HTMLSelectElement;
  whSel.innerHTML = `<option value="any">Any incoming webhook</option>` +
    (OPTIONS.incomingWebhooks || []).map((w: any) =>
      `<option value="${esc(w.slug)}">${esc(w.name)}${w.hasToken ? "" : " (no token yet)"}</option>`).join("");
}

export function syncTriggerType() {
  const t = ($("wf-trigger-type") as HTMLSelectElement).value;
  const isChain = t === "chained" || t === "on_error";
  $("wf-event-field").toggleAttribute("hidden", t !== "event");
  $("wf-manual-hint").toggleAttribute("hidden", t !== "manual");
  $("wf-inputs-field").toggleAttribute("hidden", t !== "manual");
  syncScheduleKind();
  $("wf-mcp-hint").toggleAttribute("hidden", t !== "mcp");
  $("wf-schedule-field").toggleAttribute("hidden", t !== "schedule");
  $("wf-chained-field").toggleAttribute("hidden", !isChain);
  $("wf-webhook-field").toggleAttribute("hidden", t !== "incoming_webhook");
  if (isChain) {
    $("wf-chained-hint").textContent = t === "on_error"
      ? "Runs when the selected workflow fails."
      : "Runs after the selected workflow completes.";
  }
  populateFieldDatalist(t);
  document.querySelectorAll<HTMLElement>(".cond-row").forEach((r) => r.querySelector(".c-field-pick")?.dispatchEvent(new Event("focus")));
  refreshCondSummaries();
  revalidate();
}

export function syncScheduleKind() {
  const cron = ($("wf-sched-kind") as HTMLSelectElement).value === "cron";
  $("wf-cron-fields").toggleAttribute("hidden", !cron);
  $("wf-interval-fields").toggleAttribute("hidden", cron);
}

/** The Run form: one field per input. Resolves to the values by name, or null when cancelled. */
export function askRunInputs(name: string, asks: any[]): Promise<Record<string, unknown> | null> {
  return new Promise((done) => {
    const dialog = document.createElement("dialog");
    dialog.className = "run-inputs";
    const field = (spec: any) => {
      const label = esc(spec.label || spec.name);
      const req = spec.required === false ? "" : "required";
      if (spec.type === "choice") {
        const opts = (spec.options ?? []).map((o: string) => `<option ${String(spec.default ?? "") === o ? "selected" : ""}>${esc(o)}</option>`).join("");
        return `<label class="tf"><span>${label}</span><select class="input" name="${esc(spec.name)}" ${req}>${req ? "" : "<option value=''>—</option>"}${opts}</select></label>`;
      }
      if (spec.type === "textarea") {
        const text = spec.description ? ` <span class="muted">(${esc(spec.description)})</span>` : "";
        return `<label class="tf"><span>${label}${text}</span><textarea class="input" name="${esc(spec.name)}" rows="7" ${req}>${esc(spec.default ?? "")}</textarea></label>`;
      }
      const type = spec.type === "number" ? "number" : "text";
      const hint = spec.type === "entry" ? "the entry's slug (from its URL) or id" : spec.type === "asset" ? "the asset's slug, id or link" : spec.description ?? "";
      return `<label class="tf"><span>${label}${hint ? ` <span class="muted">(${esc(hint)})</span>` : ""}</span>
        <input class="input" type="${type}" name="${esc(spec.name)}" value="${esc(spec.default ?? "")}" ${req} ${type === "number" ? 'step="any"' : ""} /></label>`;
    };
    dialog.innerHTML = `<form method="dialog"><h3>Run “${esc(name)}”</h3>${asks.map(field).join("")}
      <div class="run-inputs-actions"><button type="button" class="button secondary" value="cancel">Cancel</button><button class="button" value="run">Run</button></div></form>`;
    const form = dialog.querySelector("form")!;
    form.querySelector("[value=cancel]")!.addEventListener("click", () => dialog.close("cancel"));
    dialog.addEventListener("close", () => {
      const values = Object.fromEntries([...new FormData(form).entries()].filter(([, v]) => String(v).trim() !== ""));
      dialog.remove();
      done(dialog.returnValue === "run" ? values : null);
    });
    document.body.appendChild(dialog);
    dialog.showModal();
  });
}

// ── Run inputs (a manual trigger's `inputs`: what the Run form asks for) ───
const INPUT_TYPES: [string, string][] = [["text", "Text"], ["textarea", "Long text (several lines)"], ["choice", "One of a list"], ["number", "Number"], ["entry", "An entry (the run works on it)"], ["asset", "An asset (a file in the library)"]];

const INPUT_FORM_KEYS = ["name", "label", "type", "options", "required", "default"];

const DEFAULT_HINT: Record<string, string> = {
  text: "Default text (optional): used when the run is started without one",
  number: "Default number (optional)",
  entry: "Default entry (optional): its slug, e.g. the-last-onion",
  textarea: "Default text (optional): it can run over several lines",
  asset: "Default asset (optional): its slug, id or link",
  choice: "Default (optional): one of the options above",
};

export function inputRow(spec: any = {}) {
  const row = document.createElement("div");
  row.className = "row input-row";
  const type = spec.type ?? "text";
  row.innerHTML = `
    <div class="input-grid">
      <input class="input mono i-name" value="${esc(spec.name ?? "")}" placeholder="name, e.g. style" spellcheck="false" />
      <input class="input i-label" value="${esc(spec.label ?? "")}" placeholder="Label, e.g. Remix it as" />
      <select class="input i-type">${INPUT_TYPES.map(([v, l]) => `<option value="${v}" ${type === v ? "selected" : ""}>${l}</option>`).join("")}</select>
      <label class="check small"><input type="checkbox" class="i-required" data-set="${spec.required !== undefined ? "1" : ""}" ${spec.required === false ? "" : "checked"} /> required</label>
      <button type="button" class="icon-btn" title="Remove input">✕</button>
    </div>
    <input class="input i-options" value="${esc((spec.options ?? []).join(", "))}" placeholder="Options, comma-separated: a haiku, a fairy tale" ${type === "choice" ? "" : "hidden"} />
    <textarea class="input i-default" rows="${type === "textarea" ? 3 : 1}" spellcheck="false" placeholder="${esc(DEFAULT_HINT[type] ?? DEFAULT_HINT.text)}">${esc(spec.default ?? "")}</textarea>`;
  (row as any).originalDefault = spec.default;
  // What the form has no field for (default, description) rides along unchanged instead of being dropped on save.
  (row as any).extra = Object.fromEntries(Object.entries(spec).filter(([key]) => !INPUT_FORM_KEYS.includes(key)));
  const required = row.querySelector(".i-required") as HTMLInputElement;
  required.addEventListener("change", () => { required.dataset.set = "1"; }); // a person's choice, ticked or not, is written down
  const typeSel = row.querySelector(".i-type") as HTMLSelectElement;
  typeSel.addEventListener("change", () => {
    (row.querySelector(".i-options") as HTMLElement).toggleAttribute("hidden", typeSel.value !== "choice");
    const dflt = row.querySelector(".i-default") as HTMLTextAreaElement;
    dflt.placeholder = DEFAULT_HINT[typeSel.value] ?? DEFAULT_HINT.text;
    dflt.rows = typeSel.value === "textarea" ? 3 : 1;
  });
  row.querySelector(".icon-btn")!.addEventListener("click", () => { row.remove(); revalidate(); });
  return row;
}

export function readInputs(): any[] {
  return [...document.querySelectorAll("#wf-inputs .input-row")].map((r) => {
    const val = (sel: string) => (r.querySelector(sel) as HTMLInputElement).value.trim();
    const name = val(".i-name").toLowerCase().replace(/[^a-z0-9_]+/g, "_").replace(/^_+|_+$/g, "");
    if (!name) return null;
    const type = val(".i-type");
    const spec: any = { name, type, ...(r as any).extra };
    if (val(".i-label")) spec.label = val(".i-label");
    if (type === "choice") spec.options = val(".i-options").split(",").map((o) => o.trim()).filter(Boolean);
    // The default as typed; the definition's own value (a number, say) is kept when the text was not changed.
    // Only a long text keeps its lines; any other type's default is one line.
    const typed = type === "textarea" ? val(".i-default") : val(".i-default").replace(/\s*\n\s*/g, " ");
    const original = (r as any).originalDefault;
    if (typed) spec.default = original !== undefined && String(original) === typed ? original : typed;
    const required = r.querySelector(".i-required") as HTMLInputElement;
    const flag = inputRequired(!!required.dataset.set, required.checked);
    if (flag === undefined) delete spec.required;
    else spec.required = flag;
    return spec;
  }).filter(Boolean);
}

let dl: HTMLElement;

// Condition-field datalist — repopulated per trigger so the picker offers the fields the
// trigger's context actually exposes (entry.* for entry triggers, event.payload.* for webhooks).
export function mountFieldDatalist() {
  dl = document.createElement("datalist"); dl.id = "wf-fields";
  document.body.appendChild(dl);
}

export function populateFieldDatalist(triggerType: string) {
  const fields = (OPTIONS.conditionFields || {})[triggerType]
    || (OPTIONS.conditionFields || {}).event || [];
  dl.innerHTML = "";
  for (const f of fields) {
    const o = document.createElement("option");
    o.value = f.field;
    o.label = f.description ? `${f.label}: ${f.description}` : f.label;
    dl.appendChild(o);
  }
}
