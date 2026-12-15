// A workflow's run history.

import { agentRunView, costText } from "../agentStep";
import { cancelAutomationExecution, getAutomationExecution, listAutomationExecutions } from "../api/automations";
import { escapeHtml as esc } from "../html";

// ── Run history ─────────────────────────────────────────────────────────────
export function runRow(r: any): string {
  const when = r.startedAt ? new Date(r.startedAt).toLocaleString() : "";
  const dur = r.durationMs != null ? ` · ${r.durationMs}ms` : "";
  const targets = (r.targetsMatched > 1 || r.capped) ? ` · ${r.targetsRun}/${r.targetsMatched}${r.capped ? "+" : ""} targets` : "";
  const steps = ` · ${r.stepsOk}✓${r.stepsFailed ? ` ${r.stepsFailed}✗` : ""}`;
  // A failure the integration's error policy took in hand (review, retry, …), and a retry run.
  const handled = r.handled ? ` <span class="run-tag handled" title="An integration's error policy handled the failure">handled</span>` : "";
  const retry = r.retryOfId ? ` <span class="run-tag">retry</span>` : "";
  // A run parked at a Wait step can be stopped here; one parked for an approval is decided on Automation → Approvals.
  const cancel = r.status === "waiting" ? ` <button type="button" class="linkish danger js-cancel-run" data-exec="${esc(r.id)}">Cancel</button>` : "";
  return `<div class="run-row" data-exec="${esc(r.id)}">
      <span class="run-status status-${esc(r.status)}">${esc(r.status)}</span>${handled}${retry}
      <span class="run-when">${esc(when)}</span>
      <span class="run-meta muted">${esc(r.triggerType)}${esc(targets)}${esc(steps)}${esc(dur)}</span>${cancel}
    </div>
    <div class="run-detail" hidden></div>`;
}

// ✓ ran, – skipped (its `when` was false), ✗ failed.
export function stepMark(status: string): string {
  return status === "success" ? "✓" : status === "skipped" ? "–" : status === "waiting" ? "⏸" : "✗";
}

function execActionRow(a: any): string {
  const ent = a.targetEntityId ? ` <span class="muted">→ ${esc(String(a.targetEntityId).slice(0, 8))}</span>` : "";
  const err = a.error ? ` <span class="run-err">${esc(a.error)}</span>` : "";
  const dur = a.durationMs != null ? ` <span class="muted">${a.durationMs}ms</span>` : "";
  const handling = a.handling?.summary ? `<div class="act-handling">↳ ${esc(a.handling.summary)}</div>` : "";
  const until = a.status === "waiting" && a.outputSnapshot?.waiting_until
    ? ` <span class="muted">until ${esc(new Date(a.outputSnapshot.waiting_until).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }))}</span>`
    : "";
  return `<div class="act-row">
    <span class="status-${esc(a.status)}">${stepMark(a.status)}</span>
    <span>${esc(a.kind)}${a.label ? ` · ${esc(a.label)}` : ""}</span>${ent}${until}${err}${dur}
  </div>${handling}${a.kind === "agent" ? agentRunHtml(a.outputSnapshot) : ""}`;
}

// What an agent step did: its answer, the drafts it left (links), the Playbooks it used, cost, and the AI run behind it.
function agentRunHtml(output: any): string {
  const v = agentRunView(output);
  if (!v) return "";
  if (v.skipped) return `<div class="act-agent hint small">Skipped: ${esc(v.skipped)}</div>`;
  const drafts = v.entries.length
    ? `<div>Drafts: ${v.entries.map((e) => `<a href="${esc(e.href)}">${esc(e.title)}</a>${e.status ? ` <span class="muted">(${esc(e.status)})</span>` : ""}`).join(", ")}</div>`
    : `<div class="muted">No drafts.</div>`;
  const used = v.playbooks.length ? `<div>Playbooks: ${v.playbooks.map(esc).join(", ")}</div>` : "";
  const cost = costText(v.tokens, v.costUsd);
  const ran = v.executionId ? ` <a href="/workspace/settings/ai-executions#exec-${esc(v.executionId)}">AI execution</a>` : "";
  return `<div class="act-agent hint small">
    ${v.answer ? `<div class="act-agent-answer">${esc(v.answer)}</div>` : ""}${drafts}${used}
    <div class="muted">${esc(v.stopped.text)}${cost ? ` · ${esc(cost)}` : ""}${ran}</div>
  </div>`;
}

// The original run and each retry of it, this one marked; then what its retry chains are doing.
function retryChain(ex: any): string {
  const runs: any[] = ex.retryChain ?? [];
  const chain = runs.length > 1
    ? `<div class="run-chain hint small">retries: ${runs
        .map((r, i) => {
          const label = i === 0 ? "original" : `retry ${i}`;
          const text = `${label} <span class="status-${esc(r.status)}">${esc(r.status)}</span>`;
          return r.id === ex.id ? `<strong>${text}</strong>` : text;
        })
        .join(" → ")}</div>`
    : "";
  const pending = (ex.retries ?? []).map((t: any) => {
    const next = t.nextAttemptAt ? ` · next ${esc(new Date(t.nextAttemptAt).toLocaleString())}` : "";
    const status = t.status === "parked" ? "waiting for the connection to recover" : t.status;
    return `<div class="run-chain hint small">${esc(t.integrationSlug)}.${esc(t.action)} <code>${esc(t.code)}</code>: ${esc(status)} · ${t.attempt} of ${t.maxAttempts} retries${next}</div>`;
  });
  return chain + pending.join("");
}

export async function toggleHistory(card: Element, id: string) {
  const panel = card.querySelector(".wf-history") as HTMLElement;
  if (!panel.hasAttribute("hidden")) { panel.setAttribute("hidden", ""); return; }
  panel.removeAttribute("hidden");
  panel.innerHTML = `<span class="hint">Loading runs…</span>`;
  try {
    const runs: any[] = await listAutomationExecutions(id, 15);
    panel.innerHTML = runs.length ? runs.map(runRow).join("") : `<span class="hint">No runs recorded yet.</span>`;
    panel.querySelectorAll<HTMLButtonElement>(".js-cancel-run").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();  // not a click on the row (which opens its steps)
        btn.disabled = true;
        try {
          await cancelAutomationExecution(id, btn.dataset.exec!);
          panel.setAttribute("hidden", "");
          await toggleHistory(card, id);  // the list, fresh
        } catch (err: any) {
          btn.disabled = false;
          btn.insertAdjacentHTML("afterend", ` <span class="hint error">${esc(err?.message ?? err)}</span>`);
        }
      });
    });
    panel.querySelectorAll(".run-row").forEach((rr) => {
      rr.addEventListener("click", async () => {
        const execId = (rr as HTMLElement).dataset.exec!;
        const detail = rr.nextElementSibling as HTMLElement;
        if (!detail.hasAttribute("hidden")) { detail.setAttribute("hidden", ""); return; }
        detail.removeAttribute("hidden");
        detail.innerHTML = `<span class="hint">Loading…</span>`;
        try {
          const ex: any = await getAutomationExecution(id, execId);
          const acts = ex.actions ?? [];
          // The chain id lets you trace the whole cascade this run belongs to in the event log.
          const chain = ex.correlationId
            ? `<div class="run-chain hint small">chain <code>${esc(ex.correlationId)}</code></div>` : "";
          detail.innerHTML =
            chain + retryChain(ex) + (acts.length ? acts.map(execActionRow).join("") : `<span class="hint">No step records.</span>`);
        } catch (e: any) { detail.innerHTML = `<span class="hint error">${esc(e?.message ?? e)}</span>`; }
      });
    });
  } catch (e: any) { panel.innerHTML = `<span class="hint error">${esc(e?.message ?? e)}</span>`; }
}
