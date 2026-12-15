// biome-ignore-all lint/suspicious/useIterableCallbackReturn: moved as written from the page's script, which Biome does not lint.
// Steps that ask: an AI operation, an agent, and a person's approval.

import {
  AGENT_DEFAULT_STEPS,
  AGENT_MAX_PLAYBOOKS,
  AGENT_MAX_STEPS,
  agentSummary,
  offeredAgents,
  offeredPlaybooks,
  readAgentStep,
} from "../../agentStep";
import { SEE_LABELS, fieldsFromSchema, schemaFromFields } from "../../customStep";
import { escapeHtml as esc } from "../../html";
import { approvalPolicy } from "../../workflowJson";
import { OPTIONS, } from "../context";
import { answerFieldsEditor, kvEditor, parseJsonObject, readAnswerFields, readKv } from "../editors";
import type { StepRead } from "./types";

export function fieldsOperation(wrap: HTMLElement, a: any) {
  const ops = (OPTIONS.operations || []);
  if (!ops.length) {
    // Empty when AI is off OR the `automation` invocation source is disabled for this workspace.
    wrap.innerHTML = `<p class="muted small">AI operations aren't available here. AI is off, or the
      <strong>Workflows</strong> invocation source is turned off. Turn it on in
      <a href="/workspace/settings/ai-workflow">AI Settings</a>.</p>`;
    return;
  }
  const optList = ops.map((o: any) => `<option value="${esc(o.op)}" ${a.op === o.op ? "selected" : ""}>${esc(o.name)}</option>`).join("");
  const isCustom = a.op === "custom";
  // A write-back map (an asset's alt_text, a custom step's answer fields) is edited as rows; `true` stays a checkbox.
  const wbMap = a.write_back && typeof a.write_back === "object" ? a.write_back : null;
  const answerFields = fieldsFromSchema(a.output_schema);
  const see = new Set<string>(a.see ?? ["item"]);
  wrap.innerHTML = `
    <select class="input a-op">${optList}</select>
    <input class="input a-entity-slug" placeholder="Target entry by slug, e.g. $event.payload.entry_slug" value="${esc(a.entity_slug ?? "")}" />
    <span class="hint small">Which entry to run on. Leave blank to use the triggering entry; for a webhook, point at one by slug (e.g. <code>$event.payload.entry_slug</code>).</span>
    <div class="a-custom" ${isCustom ? "" : "hidden"}>
      <label class="tf"><span>Instructions for the AI <span class="muted">(templates such as \${entry.title} are filled in when it runs)</span></span>
        <textarea class="input a-prompt" rows="5" placeholder="e.g. Write one open question readers of \${entry.title} could discuss.">${esc(a.prompt ?? "")}</textarea></label>
      <div class="tf"><span>Answer fields <span class="muted">(what the AI must return; later steps read them as \${steps.&lt;step id&gt;.output.&lt;name&gt;}; give this step an id)</span></span>
        <div class="a-answer-fields"></div>
        <textarea class="input mono a-schema" rows="6" spellcheck="false" ${answerFields ? "hidden" : ""}>${answerFields ? "" : esc(JSON.stringify(a.output_schema ?? {}, null, 2))}</textarea>
      </div>
      <div class="tf"><span>Let the AI see</span>
        ${Object.entries(SEE_LABELS).map(([k, label]) => `<label class="check small"><input type="checkbox" class="a-see" value="${k}" ${see.has(k) ? "checked" : ""}/> ${esc(label)}</label>`).join("")}
      </div>
    </div>
    <label class="check small a-writeback-wrap" ${isCustom || wbMap ? "hidden" : ""}><input type="checkbox" class="a-writeback" ${a.write_back === true ? "checked" : ""}/> Write the result back to the entry</label>
    <div class="tf a-wbmap-wrap" ${isCustom || wbMap ? "" : "hidden"}><span>Write back <span class="muted">(answer field → on an entry summary, tags or metadata.&lt;key&gt;; on an asset alt_text, description, name, tags; follows the approval mode)</span></span></div>`;
  wrap.querySelector(".a-wbmap-wrap")!.appendChild(kvEditor(wbMap ?? undefined, "+ Add a field to write"));
  if (answerFields) wrap.querySelector(".a-answer-fields")!.appendChild(answerFieldsEditor(answerFields));
  const opSel = wrap.querySelector(".a-op") as HTMLSelectElement;
  opSel.addEventListener("change", () => {
    const custom = opSel.value === "custom";
    wrap.querySelector(".a-custom")!.toggleAttribute("hidden", !custom);
    wrap.querySelector(".a-writeback-wrap")!.toggleAttribute("hidden", custom || !!wbMap);
    wrap.querySelector(".a-wbmap-wrap")!.toggleAttribute("hidden", !(custom || wbMap));
    if (custom && !wrap.querySelector(".a-answer-fields .af-row") && (wrap.querySelector(".a-schema") as HTMLElement).hidden) {
      wrap.querySelector(".a-answer-fields")!.replaceChildren(answerFieldsEditor([{ name: "", kind: "text", description: "" }]));
    }
  });
}

export function readOperation({ r, i, step, field, setOrDrop }: StepRead) {
  const op = field(".a-op")?.value;
  if (!op) return null;
  step.op = op;
  setOrDrop("entity_slug", field(".a-entity-slug")?.value.trim());
  const custom = op === "custom";
  const wbMapWrap = r.querySelector(".a-wbmap-wrap") as HTMLElement | null;
  if (wbMapWrap && !wbMapWrap.hidden) {
    const map = readKv(wbMapWrap);
    step.write_back = Object.keys(map).length ? map : false;
  } else {
    step.write_back = (field(".a-writeback") as HTMLInputElement | null)?.checked || false;
  }
  if (custom) {
    step.prompt = field(".a-prompt")?.value ?? "";
    const schemaBox = field(".a-schema") as HTMLTextAreaElement | null;
    try {
      step.output_schema = schemaBox && !schemaBox.hidden
        ? parseJsonObject(schemaBox.value, "answer schema")
        : schemaFromFields(readAnswerFields(r.querySelector(".a-answer-fields")));
    } catch (e: any) {
      throw new Error(`Step ${i + 1}: ${e.message}`);
    }
    const seen = [...r.querySelectorAll<HTMLInputElement>(".a-see:checked")].map((c) => c.value);
    setOrDrop("see", seen.length && !(seen.length === 1 && seen[0] === "item") ? seen : null);
  } else {
    delete step.prompt; delete step.output_schema; delete step.see;
  }
  return step;
}

export function fieldsAgent(wrap: HTMLElement, a: any) {
  const agents = offeredAgents(OPTIONS.agents, a.agent);
  const playbooks = offeredPlaybooks(OPTIONS.playbooks);
  const chosen = new Set<string>(Array.isArray(a.playbooks) ? a.playbooks : []);
  if (!agents.length) {
    wrap.innerHTML = `<p class="muted small">No agents to run yet. <a href="/workspace/settings/ai-agents">Add one</a> first.</p>`;
    return;
  }
  const agentOpts = [...(a.agent && !agents.some((x) => x.slug === a.agent) ? [`<option value="${esc(a.agent)}" selected>${esc(a.agent)} (not found)</option>`] : []),
    ...agents.map((x) => `<option value="${esc(x.slug)}" ${a.agent === x.slug ? "selected" : ""}>${esc(x.name)}${x.enabled === false ? " (switched off)" : ""}</option>`)].join("");
  const pbRows = playbooks.length
    ? playbooks.map((p) => `<label class="check small" title="${esc(p.description ?? "")}"><input type="checkbox" class="a-ag-pb" value="${esc(p.name)}" ${chosen.has(p.name) ? "checked" : ""} /> ${esc(p.name)}</label>`).join("")
    : `<span class="muted small">No published Playbooks yet.</span>`;
  const steps = Number(a.max_steps ?? AGENT_DEFAULT_STEPS);
  wrap.innerHTML = `
    <label class="tf"><span>Agent</span>
      <select class="input a-ag-agent">${agentOpts}</select></label>
    <span class="hint small a-ag-about"></span>
    <label class="tf"><span>Job <span class="muted">(what to do; templates allowed, e.g. Draft a post for \${entry.title}. Tell it to write the text itself and save it with create_draft, not compose_entry)</span></span>
      <textarea class="input a-ag-message" rows="4" placeholder="e.g. Draft a Bluesky post and a Mastodon post for \${entry.title} (\${entry.url}). Write the text yourself and save each with create_draft.">${esc(a.message ?? "")}</textarea></label>
    <div class="tf"><span>Playbooks <span class="muted">(optional: up to ${AGENT_MAX_PLAYBOOKS} loaded in full for this run, on top of the agent's own)</span></span>
      <div class="a-ag-pbs">${pbRows}</div></div>
    <label class="tf"><span>Most tool calls <span class="muted">(1–${AGENT_MAX_STEPS}; default ${AGENT_DEFAULT_STEPS})</span></span>
      <input class="input a-ag-steps" type="number" min="1" max="${AGENT_MAX_STEPS}" value="${Number.isFinite(steps) ? steps : AGENT_DEFAULT_STEPS}" /></label>
    <label class="check small"><input type="checkbox" class="a-ag-entry" ${a.on_entry === false ? "" : "checked"} /> Tell it which entry this run is about</label>
    <label class="check small" title="Before it answers, Marvin checks for failed tools and drafts that can't be published yet, and the agent goes through the Done when list of the Playbooks it follows."><input type="checkbox" class="a-ag-check" ${a.check_work === true ? "checked" : ""} /> Check its work before finishing</label>
    <span class="hint small">The agent works alone with its own permissions and Playbooks: only the tools set to Allow for it (Settings → AI → Agents) are offered, never Ask first ones. What it writes lands as drafts. Later steps read <code>\${steps.&lt;step id&gt;.output.answer}</code>, <code>.entries</code>, <code>.playbooks</code> and <code>.stopped</code>. Put a Wait for approval step after it to gate anything that goes public.</span>`;
  const pick = wrap.querySelector(".a-ag-agent") as HTMLSelectElement;
  const about = wrap.querySelector(".a-ag-about") as HTMLElement;
  const syncAgent = () => { about.textContent = agentSummary(agents.find((x) => x.slug === pick.value)); };
  pick.addEventListener("change", syncAgent);
  syncAgent();
  // At most three Playbooks: the rest of the boxes lock once three are ticked.
  const boxes = [...wrap.querySelectorAll(".a-ag-pb")] as HTMLInputElement[];
  const lock = () => { const full = boxes.filter((b) => b.checked).length >= AGENT_MAX_PLAYBOOKS; boxes.forEach((b) => { b.disabled = full && !b.checked; }); };
  boxes.forEach((b) => b.addEventListener("change", lock));
  lock();
}

export function readAgent({ r, step, field }: StepRead) {
  return readAgentStep(
    {
      agent: field(".a-ag-agent")?.value ?? "",
      message: field(".a-ag-message")?.value ?? "",
      playbooks: [...r.querySelectorAll(".a-ag-pb:checked")].map((b) => (b as HTMLInputElement).value),
      maxSteps: field(".a-ag-steps")?.value ?? AGENT_DEFAULT_STEPS,
      onEntry: (field(".a-ag-entry") as HTMLInputElement | null)?.checked !== false,
      checkWork: (field(".a-ag-check") as HTMLInputElement | null)?.checked ?? undefined,
    },
    step,
  );
}

export function fieldsApproval(wrap: HTMLElement, a: any) {
  wrap.innerHTML = `
    <label class="tf"><span>Ask <span class="muted">(what the approvers decide; templates allowed, e.g. Publish “\${entry.title}”?)</span></span>
      <input class="input a-message" value="${esc(a.message ?? "")}" placeholder="e.g. Feature \${entry.title} on the home page?" /></label>
    <label class="tf"><span>Who may decide</span>
      <select class="input a-approvers" data-set="${a.approvers != null ? "1" : ""}">${[["editor", "Editors and above"], ["admin", "Admins and above"]].map(([v, l]) => `<option value="${v}" ${(a.approvers ?? "editor") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
    <label class="tf"><span>Expires after (hours) <span class="muted">(then the run goes on as expired)</span></span>
      <input class="input a-expires" type="number" min="1" max="720" value="${a.expires_in_hours ?? ""}" placeholder="the workspace default" /></label>
    <label class="tf"><span>Choices <span class="muted">(optional: 2–8 to pick one of, comma-separated, or a template to a list, e.g. \${steps.ideas.output.titles})</span></span>
      <input class="input a-choices" value="${esc(Array.isArray(a.choices) ? a.choices.join(", ") : (a.choices ?? ""))}" placeholder="e.g. Dawn, Dusk, Night" /></label>
    <label class="tf"><span>Picture <span class="muted">(optional: shown with the question; a template to a picture URL, e.g. \${steps.cover.output.images.0.asset.url} or \${entry.image})</span></span>
      <input class="input a-image" value="${esc(a.image ?? "")}" placeholder="e.g. \${steps.cover.output.images.0.asset.url}" /></label>
    <span class="hint small">The run waits here; they're told (push, and Automation → Approvals). It goes on from the next step once one decides, with <code>\${steps.&lt;step id&gt;.output.decision}</code>: approved, denied, expired or stale (the entry changed after it was asked). Use “Only run this step when…” on the steps after it. With choices, approving picks one: <code>.choice</code> (the label) and <code>.choice_index</code> (from 0). Boxes the approver may change before approving (the prompt a paid step sends) are the step's <code>fields</code> in its JSON: <code>.fields.&lt;name&gt;</code> is the text approved. Give this step an id.</span>`;
}

export function readApproval({ step, field, setOrDrop }: StepRead) {
  const message = field(".a-message")?.value.trim();
  if (!message) return null;
  step.message = message;
  // Unset stays unset (editors, the workspace's expiry): see approvalPolicy.
  delete step.approvers;
  delete step.expires_in_hours;
  Object.assign(step, approvalPolicy(!!field(".a-approvers")?.dataset.set, field(".a-approvers")?.value ?? "", field(".a-expires")?.value ?? ""));
  // One template (to a list) stays as typed; anything else is labels, comma-separated.
  const choices = field(".a-choices")?.value.trim() ?? "";
  setOrDrop("choices", !choices ? null : /^\$\{[^}]+\}$/.test(choices) ? choices : choices.split(",").map((c) => c.trim()).filter(Boolean));
  setOrDrop("image", field(".a-image")?.value.trim() || null);
  return step;
}
