// biome-ignore-all lint/complexity/useOptionalChain: moved as written from the page's script, which Biome does not lint.
// The list of workflows: what each card says and what its buttons do.

import { deleteAutomation, startAutomation, updateAutomation } from "../api/automations";
import { type FieldGroup, describeConditions, fieldGroups } from "../conditions";
import { escapeHtml as esc } from "../html";
import { mountOrganizedList } from "../organizedListView";
import { workflowDocument } from "../workflowJson";
import { prettyEvent, triggerSummary, workflowAdapter, workflowCardHtml } from "../workflowList";
import { openBuilder } from "./builder";
import { entryTypeChoices } from "./conditions";
import { $, INTEGRATIONS, KIND_LABELS, OPTIONS, PACKAGE_NAMES, read, workflows } from "./context";
import { showDryRun } from "./dryRun";
import { toggleHistory } from "./history";
import { askRunInputs, automationName, webhookName } from "./trigger";

// ── List rendering ─────────────────────────────────────────────────────────
export const OP_SYMBOL: Record<string, string> = {
  eq: "=", neq: "≠", contains: "contains", in: "in", starts_with: "starts", exists: "exists",
  changed: "changed", changed_from: "changed from", changed_to: "changed to",
};

function stepChip(a: any, groups: FieldGroup[] = []): string {
  const base = KIND_LABELS[a.kind] || a.kind;
  const when = a.when ? describeConditions(a.when, groups, { entryTypes: entryTypeChoices }) : "";
  const webhookName = a.webhook_id
    ? ((OPTIONS.webhooks || []).find((w: any) => w.id === a.webhook_id)?.name ?? "webhook")
    : (a.url ? "raw url" : "");
  const detail = a.op || a.task || (a.event ? prettyEvent(a.event) : "") || webhookName;
  const text = detail ? `${base} · ${detail}` : base;
  const only = when ? ` <span class="chip-when" title="${esc(`Only when ${when}`)}">· only when ${esc(when)}</span>` : "";
  return `<span class="chip step k-${esc(a.kind)}${when ? " conditional" : ""}">${esc(text)}${only}</span>`;
}

function lane(label: string, chips: string[]): string {
  if (!chips.length) return "";
  return `<div class="lane"><span class="lane-label">${label}</span><div class="chips">${chips.join("")}</div></div>`;
}

function summarize(wf: any): string {
  const d = wf.definition || {};
  // The card reads conditions as the editor does: in words, the trigger's own field names (lib/conditions.ts).
  const ttype = d.trigger?.type || "event";
  const catalog = (OPTIONS.conditionFields || {})[ttype] || (OPTIONS.conditionFields || {}).event || [];
  const inputs = ttype === "manual" ? d.trigger?.inputs ?? [] : [];
  // The steps' results the conditions read (steps.<id>.output.<key>), so a card names the step rather than the path.
  const read = JSON.stringify([d.conditions, (d.actions || []).map((a: any) => a?.when)]);
  const ids = (d.actions || []).filter((a: any) => a?.id).map((a: any) => ({
    id: a.id,
    label: KIND_LABELS[a.kind] || a.kind,
    keys: [...read.matchAll(new RegExp(`steps\\.${a.id.replace(/[^\w-]/g, "")}\\.output\\.([\\w.]+)`, "g"))].map((m) => m[1]),
  }));
  const groups = fieldGroups(catalog, { inputs, steps: ids });
  const ctx = { entryTypes: entryTypeChoices, inputs };
  const conds = (d.conditions || []).map((c: any) => `<span class="chip cond">${esc(describeConditions(c, groups, ctx))}</span>`);
  const steps = (d.actions || []).map((a: any) => stepChip(a, groups));
  const trigText = triggerSummary(wf, NAMES);
  const trigChip = `<span class="chip trigger">${esc(trigText)}</span>`;
  const onChips = d.target ? [`<span class="chip target">${esc(targetSummary(d.target))}</span>`] : [];
  return `<div class="flow">
    ${lane("When", [trigChip])}
    ${onChips.length ? lane("On", onChips) : ""}
    ${lane("If", conds)}
    ${lane("Then", steps)}
  </div>`;
}

function targetSummary(t: any): string {
  const q = t?.query || {};
  const parts: string[] = [];
  if (q.entry_type) parts.push(q.entry_type);
  if (q.asset_type) parts.push(String(q.asset_type));
  if (q.mime_type) parts.push(q.mime_type);
  if (q.resource_type) parts.push(q.resource_type);
  if (q.status) parts.push(q.status);
  if (q.trashed) parts.push("in the Trash");
  if (t?.entity === "asset") parts.push(q.versions === "all" ? "with versions" : q.versions === true ? "versions only" : "originals");
  if (q.unattached === true) parts.push("unattached");
  else if (q.unattached === false) parts.push("attached");
  if (Array.isArray(q.tags) && q.tags.length) parts.push(`tagged ${q.tags.join(", ")}`);
  if (q.collection) parts.push(`in ${q.collection}`);
  if (q.text) parts.push(`titled “${q.text}”`);
  if (q.has_images === true) parts.push("with images");
  else if (q.has_assets === true) parts.push("with assets");
  if (q.has_images === false) parts.push("without images");
  if (q.has_assets === false) parts.push("without assets");
  if (q.has_resources === true) parts.push("with resources");
  else if (q.has_resources === false) parts.push("without resources");
  if (q.metadata && typeof q.metadata === "object") {
    parts.push(...Object.entries(q.metadata).map(([k, v]) => `${k} = ${typeof v === "string" ? v : JSON.stringify(v)}`));
  }
  const plural: Record<string, string> = { entry: "entries", asset: "assets", resource: "resources" };
  const entity = t?.entity || "entry";
  return parts.length ? `${entity} ${parts.join(", ")}` : `${plural[entity] ?? `${entity}s`} (all)`;
}

const NAMES = { webhookName, automationName };

const linkedWorkflow = new URLSearchParams(location.search).get("workflow");

function attachCardHandlers(host: HTMLElement) {
  host.querySelectorAll(".wf-card").forEach((card) => {
    const id = (card as HTMLElement).dataset.id!;
    const wf = workflows.find((w) => w.id === id);
    card.querySelector(".js-run")!.addEventListener("click", async (e) => {
      const btn = e.currentTarget as HTMLButtonElement;
      const asks = wf.definition?.trigger?.type === "manual" ? wf.definition.trigger.inputs ?? [] : [];
      const inputs = asks.length ? await askRunInputs(wf.name, asks) : undefined;
      if (asks.length && !inputs) return;  // cancelled
      btn.disabled = true; const orig = btn.textContent; btn.textContent = "Starting…";
      try {
        // Started, not awaited: a run over many entries outlasts a request. The activity toast says when it's done.
        await startAutomation(id, inputs);
        btn.textContent = "Started ✓";
        btn.title = "Running in the background. The activity toast and Runs show how it goes.";
        setTimeout(() => { btn.disabled = false; btn.textContent = orig; }, 4000);
      } catch (err: any) {
        alert(err?.message || "Run failed.");
        btn.disabled = false; btn.textContent = orig;
      }
    });
    card.querySelector(".js-dryrun")!.addEventListener("click", async (e) => {
      const btn = e.currentTarget as HTMLButtonElement;
      btn.disabled = true; const orig = btn.textContent; btn.textContent = "Resolving…";
      try { await showDryRun(card, wf); }
      finally { btn.disabled = false; btn.textContent = orig; }
    });
    card.querySelector(".js-history")!.addEventListener("click", () => toggleHistory(card, id));
    card.querySelector(".js-edit")!.addEventListener("click", () => openBuilder(wf));
    card.querySelector(".js-copy")!.addEventListener("click", async (e) => {
      const btn = e.currentTarget as HTMLButtonElement;
      const text = JSON.stringify(workflowDocument(wf), null, 2);
      try {
        await navigator.clipboard.writeText(text);
        btn.textContent = "Copied";
        setTimeout(() => { btn.textContent = "Copy JSON"; }, 1500);
      } catch {
        prompt("Copy this workflow's JSON:", text);  // no clipboard access (e.g. plain http)
      }
    });
    card.querySelector(".js-toggle")!.addEventListener("click", async () => {
      try { await updateAutomation(id, { enabled: !wf.enabled }); location.reload(); }
      catch (e: any) { alert(e?.message || "Failed to toggle."); }
    });
    card.querySelector(".js-delete")!.addEventListener("click", async () => {
      if (!confirm(`Delete workflow “${wf.name}”?`)) return;
      try { await deleteAutomation(id); location.reload(); }
      catch (e: any) { alert(e?.message || "Failed to delete."); }
    });
  });
}

/** Set the list up over the page's workflows; returns how to draw it again. */
export function mountList() {
  const list = mountOrganizedList<any>({
    host: $("wf-list"),
    emptyFiltered: $("wf-empty"),
    emptyAll: $("wf-none"),
    search: document.getElementById("wf-search") as HTMLInputElement | null,
    selects: {
      from: document.getElementById("wf-f-from") as HTMLSelectElement | null,
      status: document.getElementById("wf-f-status") as HTMLSelectElement | null,
      starts: document.getElementById("wf-f-starts") as HTMLSelectElement | null,
    },
    items: () => workflows,
    adapter: workflowAdapter(NAMES, PACKAGE_NAMES),
    integrations: INTEGRATIONS,
    noun: "workflow",
    storageKey: "marvin.automation.workflows.filters",
    linkedId: linkedWorkflow,
    renderItem: (wf, { linked }) => workflowCardHtml(wf, { summary: triggerSummary(wf, NAMES), details: summarize(wf), linked }),
    removedDelete: { kind: "workflows", canDelete: read("wf-can-manage") === true },
    afterRender: attachCardHandlers,
  });
  const renderList = () => list.refresh();

  return renderList;
}
