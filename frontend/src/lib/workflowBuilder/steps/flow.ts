// Steps that shape the run: wait, repeat and parallel.

import { escapeHtml as esc } from "../../html";
import { revalidate } from "../builder";
import { MAX_BRANCHES } from "../context";
import { actionRow, branchBlock, readSteps } from "../rows";
import type { StepRead } from "./types";

export function fieldsWait(wrap: HTMLElement, a: any) {
  const untilMode = Boolean(a.until);
  wrap.innerHTML = `
    <label class="tf"><span>Wait</span>
      <select class="input a-w-mode"><option value="for" ${untilMode ? "" : "selected"}>For a while</option><option value="until" ${untilMode ? "selected" : ""}>Until a date</option></select></label>
    <label class="tf a-w-for-wrap"><span>How long <span class="muted">(30m, 12h, 3d, 2w)</span></span>
      <input class="input a-w-for" value="${esc(a.for ?? "")}" placeholder="3d" /></label>
    <div class="a-w-until-wrap">
      <label class="tf"><span>Until <span class="muted">(a date, or a date and time, e.g. \${entry.data.event_date})</span></span>
        <input class="input a-w-until" value="${esc(a.until ?? "")}" placeholder="\${entry.data.event_date}" /></label>
      <label class="tf"><span>Moved by <span class="muted">(optional: -7d is a week before, +1d a day after)</span></span>
        <input class="input a-w-offset" value="${esc(a.offset ?? "")}" placeholder="-7d" /></label>
      <label class="tf"><span>At <span class="muted">(for a date: the time of day, default 09:00)</span></span>
        <input class="input a-w-at" value="${esc(a.at ?? "")}" placeholder="09:00" /></label>
    </div>
    <span class="hint small">The run is kept and goes on then, in the workspace's time zone (Settings → Site), re-reading the entry as it is by then. A time already past goes on at once (<code>.late</code>). If the entry goes to the Trash or the workflow is switched off meanwhile, it stops. A year at most.</span>`;
  const modeSel = wrap.querySelector(".a-w-mode") as HTMLSelectElement;
  const syncWait = () => {
    (wrap.querySelector(".a-w-for-wrap") as HTMLElement).hidden = modeSel.value !== "for";
    (wrap.querySelector(".a-w-until-wrap") as HTMLElement).hidden = modeSel.value !== "until";
  };
  modeSel.addEventListener("change", syncWait);
  syncWait();
}

export function readWait({ step, field, setOrDrop }: StepRead) {
  const untilMode = field(".a-w-mode")?.value === "until";
  for (const key of ["for", "until", "offset", "at"]) delete step[key];
  if (untilMode) {
    const until = field(".a-w-until")?.value.trim();
    if (!until) return null;
    step.until = until;
    setOrDrop("offset", field(".a-w-offset")?.value.trim());
    setOrDrop("at", field(".a-w-at")?.value.trim());
  } else {
    const span = field(".a-w-for")?.value.trim();
    if (!span) return null;
    step.for = span;
  }
  return step;
}

export function fieldsRepeat(wrap: HTMLElement, a: any) {
  const each = typeof a.for_each === "string" ? a.for_each : a.for_each ? JSON.stringify(a.for_each) : "";
  wrap.innerHTML = `
    <label class="tf"><span>For each <span class="muted">(a list, usually a Gather items step's rows, e.g. \${steps.people.output.rows}; or comma-separated text)</span></span>
      <input class="input a-r-each" value="${esc(each)}" placeholder="\${steps.people.output.rows}" spellcheck="false" /></label>
    <div class="inline">
      <label class="tf"><span>Call each one <span class="muted">(then \${person.title}…)</span></span>
        <input class="input a-r-as" value="${esc(a.as ?? "")}" placeholder="item" spellcheck="false" /></label>
      <label class="tf"><span>At most</span>
        <input class="input a-r-limit" type="number" min="1" max="25" value="${esc(String(a.limit ?? 25))}" /></label>
      <label class="tf"><span>If one fails</span>
        <select class="input a-r-onerr">${[["stop", "Stop"], ["continue", "Note it and go on"]].map(([v, l]) => `<option value="${v}" ${(a.on_item_error ?? "stop") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
    </div>
    <div class="a-r-steps rows"></div>
    <button type="button" class="linkish a-r-add">+ Add a step to repeat</button>
    <span class="hint small">These steps run once for each item, in order (up to 5). Each item is <code>\${<i>name</i>.…}</code> and its place <code>\${each.number}</code> of <code>\${each.count}</code>; a step reads an earlier one here for the same item as <code>\${steps.&lt;id&gt;.output…}</code>. No wait, approval or repeat inside. Put an approval before this step.</span>`;
  const box = wrap.querySelector(".a-r-steps") as HTMLElement;
  for (const step of (Array.isArray(a.steps) && a.steps.length ? a.steps : [{}])) box.appendChild(actionRow(step, true));
  const add = wrap.querySelector(".a-r-add") as HTMLButtonElement;
  const syncAdd = () => { add.hidden = box.querySelectorAll(":scope > .action-row").length >= 5; };
  add.addEventListener("click", () => { box.appendChild(actionRow({}, true)); syncAdd(); revalidate(); });
  box.addEventListener("click", () => setTimeout(syncAdd));  // a removed inner step frees a place
  syncAdd();
}

export function readRepeat({ r, i, step, field, setOrDrop }: StepRead) {
  const each = field(".a-r-each")?.value.trim() ?? "";
  if (!each) return null;
  // A list typed as JSON stays a list; anything else (a template, comma-separated text) is kept as written.
  if (each.startsWith("[")) {
    try { step.for_each = JSON.parse(each); } catch (e: any) { throw new Error(`Step ${i + 1} “For each”: ${e.message}`); }
  } else step.for_each = each;
  const name = field(".a-r-as")?.value.trim() ?? "";
  setOrDrop("as", name && name !== "item" ? name : null);
  const limit = parseInt(field(".a-r-limit")?.value ?? "", 10);
  setOrDrop("limit", Number.isFinite(limit) && limit !== 25 ? Math.min(25, Math.max(1, limit)) : null);
  setOrDrop("on_item_error", field(".a-r-onerr")?.value === "continue" ? "continue" : null);
  step.steps = readSteps(r.querySelector(".a-r-steps")!);
  if (!step.steps.length) throw new Error(`Step ${i + 1}: add a step to repeat.`);
  return step;
}

export function fieldsParallel(wrap: HTMLElement, a: any) {
  wrap.innerHTML = `
    <div class="inline">
      <label class="tf"><span>Done when</span>
        <select class="input a-p-join">${[["all", "Every branch succeeds"], ["any", "Any branch succeeds (the first wins, the rest are skipped)"]].map(([v, l]) => `<option value="${v}" ${(a.join ?? "all") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <label class="tf"><span>If a branch fails</span>
        <select class="input a-p-onerr">${[["fail", "Fail the step"], ["continue", "Carry on and report"]].map(([v, l]) => `<option value="${v}" ${(a.on_branch_failure ?? "fail") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
    </div>
    <div class="a-p-branches rows"></div>
    <button type="button" class="linkish a-p-add">+ Add a branch</button>
    <span class="hint small">Branches run one after another, in the order written, each on its own: a branch reads what ran before this step but not another branch. Read a result later as <code>\${steps.&lt;id&gt;.output.branches.&lt;name&gt;.output…}</code>. A check that should block must fail its step (e.g. Check against a schema with “Fail the step if it doesn't fit”). “Carry on and report” never fails the step: use “Only run this step when…” on <code>steps.&lt;id&gt;.output.failed</code>. No wait, approval or repeat inside a branch. Put it before or after.</span>`;
  const box = wrap.querySelector(".a-p-branches") as HTMLElement;
  const add = wrap.querySelector(".a-p-add") as HTMLButtonElement;
  const syncBranches = () => { add.hidden = box.querySelectorAll(":scope > .a-p-branch").length >= MAX_BRANCHES; };
  const given = Array.isArray(a.branches) && a.branches.length ? a.branches : [{ name: "first" }, { name: "second" }];
  for (const branch of given) box.appendChild(branchBlock(branch, syncBranches));
  add.addEventListener("click", () => { box.appendChild(branchBlock({ name: `branch_${box.children.length + 1}` }, syncBranches)); syncBranches(); revalidate(); });
  syncBranches();
}

export function readParallel({ r, i, step, field, setOrDrop }: StepRead) {
  setOrDrop("join", field(".a-p-join")?.value === "any" ? "any" : null);
  setOrDrop("on_branch_failure", field(".a-p-onerr")?.value === "continue" ? "continue" : null);
  step.branches = [...r.querySelectorAll(".a-p-branch")].map((b, n) => {
    const name = (b.querySelector(".a-p-name") as HTMLInputElement).value.trim();
    if (!/^[a-z][a-z0-9_]{0,30}$/.test(name)) throw new Error(`Step ${i + 1}, branch ${n + 1}: give it a name in lower case (letters, digits and _), e.g. images.`);
    const steps = readSteps(b.querySelector(".a-p-steps")!);
    if (!steps.length) throw new Error(`Step ${i + 1}, branch “${name}”: add a step to it.`);
    return { name, steps };
  });
  const names = step.branches.map((b: any) => b.name);
  if (new Set(names).size !== names.length) throw new Error(`Step ${i + 1}: each branch needs its own name.`);
  if (step.branches.length < 2) throw new Error(`Step ${i + 1}: a parallel step needs at least two branches.`);
  return step;
}
