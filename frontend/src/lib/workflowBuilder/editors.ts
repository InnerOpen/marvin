// biome-ignore-all lint/suspicious/useIterableCallbackReturn: moved as written from the page's script, which Biome does not lint.
// Small editors used inside steps: key and value rows, an AI step's answer fields, and JSON boxes.

import { ANSWER_KINDS, type AnswerField } from "../customStep";
import { escapeHtml as esc } from "../html";
import { revalidate } from "./builder";

// ── Key/value list editor (entry metadata to set, target metadata filter) ─
function kvRow(key = "", value: unknown = "") {
  const row = document.createElement("div");
  row.className = "kv-row";
  // Non-string values (numbers, booleans, objects) show as JSON; if the text is left untouched the
  // original value is written back unchanged, so a round trip never retypes it as a string.
  const text = typeof value === "string" ? value : JSON.stringify(value);
  if (typeof value !== "string") row.dataset.orig = text;
  // The value is a text box that grows with what it holds: a single-line input would drop the line breaks of a
  // multi-line value (an entry body written with paragraphs) on the next save.
  row.innerHTML = `
    <input class="input kv-key" placeholder="key" value="${esc(key)}" />
    <textarea class="input kv-value" placeholder="value" rows="1" spellcheck="false">${esc(text)}</textarea>
    <button type="button" class="icon-btn" title="Remove">✕</button>`;
  const box = row.querySelector(".kv-value") as HTMLTextAreaElement;
  const fit = () => { box.rows = Math.min(Math.max(box.value.split("\n").length, 1), 12); };
  box.addEventListener("input", fit);
  fit();
  row.querySelector(".icon-btn")!.addEventListener("click", () => { row.remove(); revalidate(); });
  return row;
}

export function kvEditor(entries: Record<string, unknown> | undefined, addLabel = "+ Add key"): HTMLElement {
  const wrap = document.createElement("div");
  wrap.className = "kv-editor";
  const rows = document.createElement("div");
  rows.className = "kv-rows";
  Object.entries(entries || {}).forEach(([k, v]) => rows.appendChild(kvRow(k, v)));
  const add = document.createElement("button");
  add.type = "button"; add.className = "linkish"; add.textContent = addLabel;
  add.addEventListener("click", () => rows.appendChild(kvRow()));
  wrap.append(rows, add);
  return wrap;
}

// A custom AI step's answer fields: name, kind, what it's for — one row each (customStep.ts builds the schema).
export function answerFieldsEditor(fields: AnswerField[]): HTMLElement {
  const wrap = document.createElement("div");
  wrap.className = "af-editor";
  const rows = document.createElement("div");
  const row = (f: AnswerField = { name: "", kind: "text", description: "" }) => {
    const r = document.createElement("div");
    r.className = "af-row";
    r.innerHTML = `<input class="input af-name" placeholder="name, e.g. caption" value="${esc(f.name)}" />
      <select class="input af-kind">${ANSWER_KINDS.map((k) => `<option ${k === f.kind ? "selected" : ""}>${k}</option>`).join("")}</select>
      <input class="input af-desc" placeholder="what it's for (optional)" value="${esc(f.description)}" />
      <button type="button" class="linkish af-remove" title="Remove">✕</button>`;
    r.querySelector(".af-remove")!.addEventListener("click", () => r.remove());
    return r;
  };
  fields.forEach((f) => rows.appendChild(row(f)));
  const add = document.createElement("button");
  add.type = "button"; add.className = "linkish"; add.textContent = "+ Add answer field";
  add.addEventListener("click", () => rows.appendChild(row()));
  wrap.append(rows, add);
  return wrap;
}

export function readAnswerFields(editor: Element | null): AnswerField[] {
  return [...(editor?.querySelectorAll(".af-row") ?? [])].map((r) => ({
    name: (r.querySelector(".af-name") as HTMLInputElement).value,
    kind: (r.querySelector(".af-kind") as HTMLSelectElement).value as AnswerField["kind"],
    description: (r.querySelector(".af-desc") as HTMLInputElement).value,
  }));
}

export function readKv(editor: Element | null): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  editor?.querySelectorAll(".kv-row").forEach((r) => {
    const key = (r.querySelector(".kv-key") as HTMLInputElement).value.trim();
    if (!key) return;
    const text = (r.querySelector(".kv-value") as HTMLTextAreaElement).value;
    const orig = (r as HTMLElement).dataset.orig;
    out[key] = orig !== undefined && orig === text ? JSON.parse(orig) : text;
  });
  return out;
}

// Parse a JSON-object textarea; the error carries a label so save() can say which step is wrong.
export function parseJsonObject(text: string | undefined, label: string): any {
  const raw = (text || "").trim();
  if (!raw) throw new Error(`${label}: enter a JSON query, or choose another target.`);
  let parsed: any;
  try { parsed = JSON.parse(raw); } catch (e: any) { throw new Error(`${label}: ${e.message}`); }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new Error(`${label}: must be a JSON object such as {"entry_type": "post"}.`);
  }
  return parsed;
}
