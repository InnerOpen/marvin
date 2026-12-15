// biome-ignore-all lint/suspicious/useIterableCallbackReturn: moved as written from the page's script, which Biome does not lint.
// A dry run: the plan a workflow would follow, with nothing executed.

import { dryRunAutomation, listDryRunSamples } from "../api/automations";
import { escapeHtml as esc } from "../html";
import { prettyEvent } from "../workflowList";
import { stepMark } from "./history";
import { OP_SYMBOL } from "./list";

// ── Dry run (preview the plan, execute nothing) ──────────────────────────────
function planStepRow(s: any): string {
  const label = s.label ? ` · ${esc(s.label)}` : "";
  const tgt = s.resolved?.entity_id ? ` <span class="muted">→ ${esc(String(s.resolved.entity_id).slice(0, 8))}</span>` : "";
  const err = s.error ? ` <span class="run-err">${esc(s.error)}</span>` : "";
  // Show the resolved preview minus the noise keys already shown as label/kind/target.
  const preview = { ...(s.resolved ?? {}) };
  ["dry_run", "kind", "entity_id"].forEach((k) => delete preview[k]);
  const body = Object.keys(preview).length ? `<pre class="plan-json">${esc(JSON.stringify(preview, null, 2))}</pre>` : "";
  return `<div class="act-row">
    <span class="status-${esc(s.status)}">${stepMark(s.status)}</span>
    <span>${esc(s.kind)}${label}</span>${tgt}${err}
  </div>${body}`;
}

// An event-triggered workflow is dry-run against a sample event (the latest matching one by
// default), so its entry/event values resolve and its trigger + conditions are checked.
const EVENT_TRIGGERS = ["event", "incoming_webhook", "chained", "on_error"];

const isEventTriggered = (wf: any) => EVENT_TRIGGERS.includes(wf?.definition?.trigger?.type || "event");

const sampleKey = (s: any) => `${s.kind}:${s.id}`;

function fmtVal(v: unknown): string {
  if (v === null || v === undefined) return "empty";
  const text = typeof v === "string" ? `“${v}”` : JSON.stringify(v);
  return text.length > 120 ? `${text.slice(0, 117)}…` : text;
}

function sampleOption(s: any): string {
  const when = s.occurred_at ? ` · ${new Date(s.occurred_at).toLocaleString()}` : "";
  const built = s.synthesized ? " (built from entry)" : "";
  const fails = s.conditions_pass === false ? " (conditions fail)" : "";
  return `<option value="${esc(sampleKey(s))}">${esc(s.label)}${esc(when)}${built}${fails}</option>`;
}

function conditionCheck(n: any): string {
  const mark = `<span class="status-${n.pass ? "success" : "failed"}">${n.pass ? "✓" : "✗"}</span>`;
  if (n.group) {
    const title = n.group === "all" ? "all of" : n.group === "any" ? "any of" : "not";
    return `<div class="cond-check">${mark}<span>${title}</span></div>
      <div class="cond-group">${(n.children || []).map(conditionCheck).join("")}</div>`;
  }
  if (n.invalid) return `<div class="cond-check">${mark}<span class="run-err">not a condition</span></div>`;
  const expected = n.op === "exists" ? "" : ` ${esc(fmtVal(n.expected))}`;
  return `<div class="cond-check">${mark}
    <code>${esc(n.field)} ${esc(OP_SYMBOL[n.op] || n.op)}${expected}</code>
    <span class="muted">got ${esc(fmtVal(n.actual))}</span>
  </div>`;
}

function gatesBlock(res: any, eventType: string | null, wf: any): string {
  if (res.sample === null) {
    return `<div class="dry-gates"><span class="hint">No recent ${esc(prettyEvent(eventType || "event"))} to test with. Entry and event values resolve empty below.</span></div>`;
  }
  const trig = res.trigger_matched
    ? `<div class="cond-check"><span class="status-success">✓</span><span>Trigger fires on ${esc(prettyEvent(res.sample.event_type))}</span></div>`
    : `<div class="cond-check"><span class="status-failed">✗</span><span>Trigger doesn't fire on ${esc(prettyEvent(res.sample.event_type))}</span></div>`;
  // With a target, conditions filter the target rows — the steps below show which rows matched.
  const conds = wf.definition?.target && wf.definition?.conditions?.length
    ? `<span class="hint">Conditions filter the target rows; the steps below are the rows that pass.</span>`
    : (res.conditions || []).map(conditionCheck).join("");
  const verdict = res.would_fire
    ? `<div class="dry-verdict status-success">Would fire</div>`
    : `<div class="dry-verdict status-failed">Would not fire</div>`;
  return `<div class="dry-gates">${trig}${conds}${verdict}</div>`;
}

function planBlock(res: any): string {
  const plan: any[] = res.plan ?? [];
  const head = `<div class="hint">Dry run: nothing executed. ${res.ran} target(s), ${plan.length} step(s)${res.ok ? "" : " · would fail"}.</div>`;
  const warnings = (res.warnings || []).map((w: string) => `<div class="hint run-err">${esc(w)}</div>`).join("");
  return head + warnings + (plan.length ? plan.map(planStepRow).join("") : `<span class="hint">No steps would run (target/conditions matched nothing).</span>`);
}

// The sample each workflow was last tested with, so pressing Dry run again tests the same entry or event instead of the default one.
const dryRunPicks = new Map<string, any>();

export async function showDryRun(card: Element, wf: any, sample?: any) {
  const panel = card.querySelector(".wf-history") as HTMLElement;
  panel.removeAttribute("hidden");
  if (!isEventTriggered(wf)) {
    panel.innerHTML = `<span class="hint">Resolving plan…</span>`;
    try { panel.innerHTML = planBlock(await dryRunAutomation(wf.id)); }
    catch (e: any) { panel.innerHTML = `<span class="hint error">${esc(e?.message ?? e)}</span>`; }
    return;
  }
  const body = panel.querySelector(".dry-body") as HTMLElement | null;
  (body ?? panel).innerHTML = `<span class="hint">Resolving plan…</span>`;
  try {
    // A button press tests the remembered pick (or the default); the list of candidates reloads, a re-pick only re-runs the dry run.
    let res: any;
    try {
      res = await dryRunAutomation(wf.id, sample ?? dryRunPicks.get(wf.id));
    } catch (e) {
      if (sample || !dryRunPicks.has(wf.id)) throw e;
      dryRunPicks.delete(wf.id); // the remembered entry or event is gone: fall back to the default
      res = await dryRunAutomation(wf.id);
    }
    if (sample) dryRunPicks.set(wf.id, sample);
    const listed: any = sample ? null : await listDryRunSamples(wf.id);
    if (listed) {
      const samples: any[] = listed.samples ?? [];
      if (res.sample && !samples.some((s) => sampleKey(s) === sampleKey(res.sample))) samples.unshift(res.sample);
      const picker = samples.length
        ? `<label class="dry-sample"><span>Testing with:</span>
            <select class="input dry-sample-pick">${samples.map(sampleOption).join("")}</select></label>`
        : "";
      panel.innerHTML = `${picker}<div class="dry-body"></div>`;
      const pick = panel.querySelector(".dry-sample-pick") as HTMLSelectElement | null;
      if (pick && res.sample) pick.value = sampleKey(res.sample);
      pick?.addEventListener("change", () => {
        const chosen = samples.find((s) => sampleKey(s) === pick.value);
        if (chosen) showDryRun(card, wf, chosen);
      });
      panel.dataset.eventType = listed.event_type ?? "";
    }
    (panel.querySelector(".dry-body") as HTMLElement).innerHTML = gatesBlock(res, panel.dataset.eventType || null, wf) + planBlock(res);
  } catch (e: any) {
    (panel.querySelector(".dry-body") ?? panel).innerHTML = `<span class="hint error">${esc(e?.message ?? e)}</span>`;
  }
}
