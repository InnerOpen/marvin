// Steps that tell or ask the outside: events, fetches and requests, email, alerts, webhooks, tasks and hand-off results.

import { escapeHtml as esc } from "../../html";
import { prettyEvent } from "../../workflowList";
import { setJsonMode } from "../builder";
import { OPTIONS, } from "../context";
import { idempotencyHtml } from "./integration";
import type { StepRead } from "./types";

export function fieldsEmitEvent(wrap: HTMLElement, a: any) {
  // What a step may emit (the event catalog's `emittable`): entry lifecycle events, and site build/deploy
  // events — e.g. a host's "deploy failed" notification turned into Marvin's own event.
  const emittable = [...(OPTIONS.emittable || [])];
  if (a.event && !emittable.includes(a.event)) emittable.unshift(a.event);
  const evs = emittable.map((t: string) => `<option value="${esc(t)}" ${a.event === t ? "selected" : ""}>${esc(prettyEvent(t))}</option>`).join("");
  wrap.innerHTML = `<select class="input a-event">${evs}</select>
    <div class="a-site-wrap" ${String(a.event ?? emittable[0]).startsWith("site_") ? "" : "hidden"}>
      <input class="input a-site-message" placeholder="Message, e.g. \${event.payload.text}" value="${esc(a.message ?? "")}" />
      <input class="input a-site-error" placeholder="Failure reason (failed events), e.g. \${event.payload.data.reason}" value="${esc(a.error ?? "")}" />
      <input class="input a-site-url" placeholder="Site URL (optional)" value="${esc(a.site_url ?? "")}" />
    </div>
    <div class="a-custom-wrap" ${String(a.event ?? emittable[0]).startsWith("custom.") ? "" : "hidden"}>
      <textarea class="input mono a-custom-payload" rows="4" spellcheck="false" placeholder='{"milestone": "Shipped", "badge": "First \${entry.title}"}'>${esc(a.payload && Object.keys(a.payload).length ? JSON.stringify(a.payload, null, 2) : "")}</textarea>
      <input class="input a-custom-message" placeholder="Message (optional), e.g. \${entry.title} shipped" value="${esc(a.message ?? "")}" />
      <input class="input a-custom-entity" placeholder="Entry it is about (default: the run's entry), e.g. \${event.entry_id}" value="${esc(a.entity_id ?? "")}" />
      <span class="hint small">Payload: the event's fields (Settings → Automation → Custom events), values may be templates. Workflows that start on it read <code>\${event.payload.&lt;field&gt;}</code>.</span>
    </div>
    <span class="hint small">Entry events re-emit so other workflows can react; site events show as activity toasts (failures stay until dismissed); your own custom events carry the fields you registered.</span>`;
  wrap.querySelector(".a-event")!.addEventListener("change", (ev) => {
    const picked = (ev.target as HTMLSelectElement).value;
    wrap.querySelector(".a-site-wrap")!.toggleAttribute("hidden", !picked.startsWith("site_"));
    wrap.querySelector(".a-custom-wrap")!.toggleAttribute("hidden", !picked.startsWith("custom."));
  });
}

export function readEmitEvent({ i, step, field }: StepRead) {
  step.event = field(".a-event")!.value;
  const siteEvent = step.event.startsWith("site_");
  const customEvent = step.event.startsWith("custom.");
  for (const key of ["message", "error", "site_url", "payload"]) delete step[key];
  if (customEvent) delete step.entity_id; // read from the box below; an entry event keeps what the JSON view gave it
  const extras = siteEvent
    ? [["message", ".a-site-message"], ["error", ".a-site-error"], ["site_url", ".a-site-url"]]
    : customEvent
      ? [["message", ".a-custom-message"], ["entity_id", ".a-custom-entity"]]
      : [];
  for (const [key, cls] of extras) {
    const value = field(cls)?.value.trim();
    if (value) step[key] = value;
  }
  const rawPayload = customEvent ? field(".a-custom-payload")?.value.trim() : "";
  if (rawPayload) {
    try {
      step.payload = JSON.parse(rawPayload);
    } catch (e: any) {
      throw new Error(`Step ${i + 1}: the payload must be a JSON object (${e.message})`);
    }
    if (typeof step.payload !== "object" || step.payload === null || Array.isArray(step.payload)) {
      throw new Error(`Step ${i + 1}: the payload must be a JSON object`);
    }
  }
  return step;
}

export function fieldsFetch(wrap: HTMLElement, a: any) {
  wrap.innerHTML = `
    <label class="tf"><span>Read this address <span class="muted">(templates allowed, e.g. \${resource.url})</span></span>
      <input class="input a-f-url" value="${esc(a.url ?? "")}" placeholder="https://… or \${resource.url}" /></label>
    <label class="tf"><span>Read</span>
      <select class="input a-f-method">${[["GET", "The page (status, title, text)"], ["HEAD", "Only whether it answers"]].map(([v, l]) => `<option value="${v}" ${(a.method ?? "GET") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
    <label class="tf"><span>Look for <span class="muted">(words on the page, any case, comma-separated, e.g. sold out; later steps read <code>.found</code>)</span></span>
      <input class="input a-f-find" value="${esc([a.find ?? []].flat().join(", "))}" placeholder="sold out, discontinued" /></label>
    <label class="tf"><span>Or check the links in <span class="muted">(a text, e.g. \${entry.data.body}; fill this or the address, not both)</span></span>
      <input class="input a-f-links" value="${esc(a.links ?? "")}" placeholder="\${entry.data.body}" /></label>
    <span class="hint small">Public addresses only. A missing page is output, not a failed step: later steps read <code>\${steps.&lt;step id&gt;.output.ok}</code>, <code>.status</code> and <code>.text</code>; for links, <code>.broken_count</code> and <code>.text</code> (the broken ones). A dry run doesn't fetch. Give this step an id.</span>`;
}

export function readFetch({ step, field, setOrDrop }: StepRead) {
  const links = field(".a-f-links")?.value.trim() ?? "";
  const url = field(".a-f-url")?.value.trim() ?? "";
  if (!links && !url) return null;
  setOrDrop("links", links || null);
  setOrDrop("url", links ? null : url);
  setOrDrop("method", !links && field(".a-f-method")?.value === "HEAD" ? "HEAD" : null);
  const find = (field(".a-f-find")?.value ?? "").split(",").map((w) => w.trim()).filter(Boolean);
  setOrDrop("find", !links && find.length ? find : null);
  return step;
}

export function fieldsRequest(wrap: HTMLElement, a: any) {
  const asJson = (v: unknown) => (v == null || (typeof v === "object" && !Object.keys(v as object).length) ? "" : JSON.stringify(v, null, 2));
  const bodyText = typeof a.body === "string" ? a.body : asJson(a.body);
  wrap.innerHTML = `
    <label class="tf"><span>Address <span class="muted">(templates allowed)</span></span>
      <input class="input a-rq-url" value="${esc(a.url ?? "")}" placeholder="https://api.example.com/v1/items" /></label>
    <label class="tf"><span>Method</span>
      <select class="input a-rq-method">${["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"].map((m) => `<option ${(a.method ?? "GET") === m ? "selected" : ""}>${m}</option>`).join("")}</select></label>
    <label class="tf"><span>Query <span class="muted">(JSON, added to the address, e.g. {"q": "\${entry.title}"})</span></span>
      <textarea class="input mono a-rq-query" rows="2" spellcheck="false">${esc(asJson(a.query))}</textarea></label>
    <label class="tf"><span>Headers <span class="muted">(JSON; a key goes in a workspace secret: {"X-Api-Key": "{{MY_KEY}}"})</span></span>
      <textarea class="input mono a-rq-headers" rows="2" spellcheck="false">${esc(asJson(a.headers))}</textarea></label>
    <label class="tf"><span>Body <span class="muted">(not for GET or HEAD; templates allowed)</span></span>
      <textarea class="input mono a-rq-body" rows="4" spellcheck="false" placeholder='{"fields": {"Title": "\${entry.title}"}}'>${esc(bodyText)}</textarea></label>
    <label class="tf"><span>Send the body as</span>
      <select class="input a-rq-body-type">${[["json", "JSON"], ["form", "A form's fields"], ["text", "Text, as it is"]].map(([v, l]) => `<option value="${v}" ${(a.body_type ?? "json") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
    <label class="tf"><span>Sign in with secret <span class="muted">(a workspace secret's name, sent as Authorization)</span></span>
      <input class="input a-rq-secret" value="${esc(a.secret_ref ?? "")}" placeholder="AIRTABLE_TOKEN" /></label>
    <label class="tf"><span>As <span class="muted">(Bearer, Token, or Basic for a user:password secret)</span></span>
      <input class="input a-rq-scheme" value="${esc(a.auth_scheme ?? "")}" placeholder="Bearer" /></label>
    <label class="tf"><span>Retries <span class="muted">(after a network blip, a 429 or a 5xx)</span></span>
      <input class="input a-rq-retries" type="number" min="0" max="3" value="${esc(a.retries ?? 0)}" /></label>
    <label class="check"><input type="checkbox" class="a-rq-keep-going" ${a.fail_on_error === false ? "checked" : ""} /> <span>Carry on when the answer isn't a success <span class="muted">(later steps read <code>.ok</code>)</span></span></label>
    <span class="hint small">Needs an admin's role. Public addresses only. Later steps read <code>\${steps.&lt;step id&gt;.output.json.&lt;field&gt;}</code>, <code>.status</code> and <code>.ok</code>. A dry run shows the request without sending it. Give this step an id.</span>`;
}

export function readRequest({ i, step, field, setOrDrop }: StepRead) {
  const url = field(".a-rq-url")?.value.trim() ?? "";
  if (!url) return null;
  const method = field(".a-rq-method")?.value || "GET";
  const jsonOrNull = (sel: string, label: string) => {
    const raw = field(sel)?.value.trim() ?? "";
    if (!raw) return null;
    try { return JSON.parse(raw); } catch (e: any) { throw new Error(`Step ${i + 1} ${label}: ${e.message}`); }
  };
  step.url = url;
  setOrDrop("method", method === "GET" ? null : method);
  setOrDrop("query", jsonOrNull(".a-rq-query", "query"));
  setOrDrop("headers", jsonOrNull(".a-rq-headers", "headers"));
  const bodyType = field(".a-rq-body-type")?.value || "json";
  setOrDrop("body_type", bodyType === "json" ? null : bodyType);
  const rawBody = field(".a-rq-body")?.value ?? "";
  if (method === "GET" || method === "HEAD" || !rawBody.trim()) delete step.body;
  else step.body = bodyType === "text" ? rawBody : jsonOrNull(".a-rq-body", "body");
  setOrDrop("secret_ref", field(".a-rq-secret")?.value.trim().replace(/^\{\{\s*|\s*\}\}$/g, ""));
  setOrDrop("auth_scheme", field(".a-rq-scheme")?.value.trim());
  const retries = Math.max(0, Math.min(3, Number(field(".a-rq-retries")?.value) || 0));
  setOrDrop("retries", retries || null);
  if ((field(".a-rq-keep-going") as HTMLInputElement | null)?.checked) step.fail_on_error = false; else delete step.fail_on_error;
  return step;
}

export function fieldsEmail(wrap: HTMLElement, a: any) {
  wrap.innerHTML = `
    <label class="tf"><span>To <span class="muted">(a member of this workspace: their id or email, e.g. \${member.id} or \${member.email}; anyone else fails the step)</span></span>
      <input class="input a-e-to" value="${esc(a.to ?? "")}" placeholder="\${member.id}" /></label>
    <label class="tf"><span>Subject <span class="muted">(templates allowed)</span></span>
      <input class="input a-e-subject" value="${esc(a.subject ?? "")}" placeholder="Welcome to the team" /></label>
    <label class="tf"><span>Message <span class="muted">(markdown; templates allowed; it goes in the workspace's email layout)</span></span>
      <textarea class="input a-e-body" rows="6" spellcheck="false" placeholder="Hi \${member.name},&#10;&#10;You joined as **\${member.role}**.">${esc(a.body ?? "")}</textarea></label>
    <label class="tf"><span>Title in the email <span class="muted">(default: the subject)</span></span>
      <input class="input a-e-heading" value="${esc(a.heading ?? "")}" /></label>
    <label class="tf"><span>Button text <span class="muted">(optional)</span></span>
      <input class="input a-e-button-text" value="${esc(a.button_text ?? "")}" placeholder="Open the workspace" /></label>
    <label class="tf"><span>Button link <span class="muted">(https://…; \${site.url} is the site, \${site.app_url} the admin app)</span></span>
      <input class="input a-e-button-link" value="${esc(a.button_link ?? "")}" placeholder="\${site.app_url}" /></label>
    <label class="tf"><span>Send each person this once, ever <span class="muted">(optional; a name for what it is, e.g. welcome:\${member.id}; left empty it is once per event)</span></span>
      <input class="input a-e-once" value="${esc(a.once_per ?? "")}" placeholder="welcome:\${member.id}" /></label>
    <span class="hint small">Needs an SMTP profile (Settings → Email). The same event handled twice sends nothing more; a dry run shows the email and sends nothing. Give a role its own link with “Only run this step when…” on <code>member.role</code>. Later steps read <code>\${steps.&lt;step id&gt;.output.sent}</code>.</span>`;
}

export function readEmail({ i, step, field, setOrDrop }: StepRead) {
  const to = field(".a-e-to")?.value.trim() ?? "";
  const subject = field(".a-e-subject")?.value.trim() ?? "";
  const body = field(".a-e-body")?.value.trim() ?? "";
  if (!to) throw new Error(`Step ${i + 1}: say who to email (a member's id or email, e.g. \${member.id}).`);
  if (!subject) throw new Error(`Step ${i + 1}: the email needs a subject.`);
  if (!body) throw new Error(`Step ${i + 1}: the email needs a message.`);
  step.to = to;
  step.subject = subject;
  step.body = body;
  setOrDrop("heading", field(".a-e-heading")?.value.trim());
  const buttonText = field(".a-e-button-text")?.value.trim() ?? "";
  const buttonLink = field(".a-e-button-link")?.value.trim() ?? "";
  if (Boolean(buttonText) !== Boolean(buttonLink)) throw new Error(`Step ${i + 1}: a button needs both its text and its link.`);
  setOrDrop("button_text", buttonText);
  setOrDrop("button_link", buttonLink);
  setOrDrop("once_per", field(".a-e-once")?.value.trim());
  return step;
}

export function fieldsAlert(wrap: HTMLElement, a: any) {
  wrap.innerHTML = `
    <label class="tf"><span>Title <span class="muted">(templates and Variables allowed, e.g. New order for \${entry.title})</span></span>
      <input class="input a-al-title" maxlength="200" value="${esc(a.title ?? "")}" placeholder="e.g. \${entry.title} needs a look" /></label>
    <label class="tf"><span>Level <span class="muted">(a warning or an error stays in the bell until dismissed)</span></span>
      <select class="input a-al-level">${[["info", "Info"], ["warning", "Warning"], ["error", "Error"]].map(([v, l]) => `<option value="${v}" ${(a.level ?? "info") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
    <label class="tf"><span>Message <span class="muted">(optional)</span></span>
      <textarea class="input a-al-message" rows="3" maxlength="1500" placeholder="e.g. Stock is down to \${entry.data.stock}. Restock from {{SUPPLIER_URL}}.">${esc(a.message ?? "")}</textarea></label>
    <label class="tf"><span>Details <span class="muted">(optional: the longer part, shown when the alert is expanded; text, or a template to a list or an object, e.g. \${steps.check.output.rows})</span></span>
      <textarea class="input a-al-details" rows="4" maxlength="10000" placeholder="e.g. Ordered this week: \${steps.orders.output.count}">${esc(typeof a.details === "string" ? a.details : a.details == null ? "" : JSON.stringify(a.details))}</textarea></label>
    <label class="tf"><span>Link <span class="muted">(optional: a page in the admin, e.g. /automation/approvals, or a web address; default this workflow's runs)</span></span>
      <input class="input a-al-link" value="${esc(a.link ?? "")}" placeholder="/automation/workflows" /></label>
    <div class="a-idem">
      <label class="tf"><span>Send once <span class="muted">(optional: a key, e.g. low-stock-\${entry.id}; the same key again within the window sends nothing)</span></span>
        <input class="input a-idem-key" placeholder="leave blank to send every time" value="${esc(a.idempotency_key ?? "")}" /></label>
      <label class="tf"><span>For how many hours <span class="muted">(1–720, default 24)</span></span>
        <input class="input a-idem-hours" type="number" min="1" max="720" placeholder="24" value="${esc(a.idempotency_window_hours ?? "")}" /></label>
    </div>
    <span class="hint small">The bell shows the title and message, with the details under <strong>More</strong>. <a href="/automation/notifications">Notifications</a> also sends it where “Sent by a workflow” alerts go: email to the owners and admins, push, and any connected channel that takes it.</span>`;
}

export function readAlert({ step, field, setOrDrop, readOnce }: StepRead) {
  const title = field(".a-al-title")?.value.trim();
  if (!title) return null;
  step.title = title;
  setOrDrop("level", field(".a-al-level")?.value === "info" ? null : field(".a-al-level")?.value);
  setOrDrop("message", field(".a-al-message")?.value.trim() || null);
  // A list or an object set in JSON shows as JSON here, and goes back as it was.
  const details = field(".a-al-details")?.value.trim() || null;
  let parsed: unknown = details;
  if (details && /^[[{]/.test(details)) {
    try { parsed = JSON.parse(details); } catch { parsed = details; }
  }
  setOrDrop("details", parsed);
  readOnce();
  setOrDrop("link", field(".a-al-link")?.value.trim() || null);
  return step;
}

export function fieldsWebhook(wrap: HTMLElement, a: any) {
  if (a.url && !a.webhook_id) {
    // The raw-url form (url/method/body/secret_ref/auth_scheme) has no form editor. Show it
    // read-only; readDefinition() keeps the original object rather than rebuilding it.
    const method = String(a.method || "POST").toUpperCase();
    const auth = a.secret_ref ? ` · secret {{${a.secret_ref}}}${a.auth_scheme ? ` via ${a.auth_scheme}` : ""}` : "";
    const bodyKeys = Object.keys(a.body || {});
    const body = bodyKeys.length ? ` · body {${bodyKeys.join(", ")}}` : "";
    wrap.innerHTML = `<div class="step-ro"><code>Raw URL · ${esc(method)} ${esc(a.url)}${esc(auth)}${esc(body)}</code>
      <span class="hint small">This step has settings the guided builder can't edit. It's saved as-is.
        <button type="button" class="linkish a-edit-json">Edit as JSON</button></span></div>`;
    wrap.querySelector(".a-edit-json")!.addEventListener("click", () => setJsonMode(true));
    return;
  }
  const whs = OPTIONS.webhooks || [];
  if (!whs.length) {
    wrap.innerHTML = `<p class="muted small">No webhooks configured yet. <a href="/automation/webhooks">Add one</a> first.</p>`;
    return;
  }
  const opts = whs.map((w: any) => `<option value="${esc(w.id)}" ${a.webhook_id === w.id ? "selected" : ""}>${esc(w.name)} · ${esc(w.method)}</option>`).join("");
  wrap.innerHTML = `<select class="input a-webhook">${opts}</select><span class="hint small">Fires one of your configured webhooks (its URL, method, headers, and payload).</span>${idempotencyHtml(a)}`;
}

export function readWebhook({ step, field }: StepRead) {
  const sel = field(".a-webhook");
  if (sel) { step.webhook_id = sel.value; return step; }
  return step.url || step.webhook_id ? step : null;  // read-only raw-url step, or nothing to pick
}

export function fieldsHandler(wrap: HTMLElement, a: any) {
  wrap.innerHTML = `<input class="input a-task" list="wf-handlers" placeholder="request_site_rebuild" value="${esc(a.task ?? "")}" /><span class="hint small">An internal task to run (e.g. request_site_rebuild, ai_reindex_embeddings).</span>`;
}

export function readHandler({ step, field }: StepRead) {
  const task = field(".a-task")!.value.trim();
  if (!task) return null;
  step.task = task;
  return step;
}

export function fieldsAutomationResult(wrap: HTMLElement, a: any) {
  wrap.innerHTML = `
    <label class="tf"><span>Status <span class="muted">(what the other side reports, in its own words: success, error, waiting… the connection turns them into Marvin's: in flight, succeeded, failed)</span></span>
      <input class="input a-ar-status" value="${esc(a.status ?? "")}" placeholder="\${event.payload.status}" spellcheck="false" /></label>
    <label class="tf"><span>Connection <span class="muted">(optional: its slug; narrows the match and tells Marvin whose words the status is in)</span></span>
      <input class="input a-ar-integration" list="wf-integrations" value="${esc(a.integration ?? "")}" placeholder="connection slug" /></label>
    <label class="tf"><span>Run id <span class="muted">(optional: the other side's id for the run; the hand-off it started is found by it first)</span></span>
      <input class="input a-ar-remote" value="${esc(a.remote_id ?? "")}" placeholder="\${event.payload.execution_id}" spellcheck="false" /></label>
    <label class="tf"><span>Entry <span class="muted">(optional: an entry id; empty = the entry this workflow is about. Without a run id, the newest hand-off still in flight for it is settled)</span></span>
      <input class="input a-ar-entry" value="${esc(a.entry_id ?? "")}" placeholder="\${event.payload.marvin.entry_id}" spellcheck="false" /></label>
    <label class="tf"><span>Target <span class="muted">(optional: what was asked of the other side; used when the report starts a new result)</span></span>
      <input class="input a-ar-target" value="${esc(a.target ?? "")}" placeholder="\${event.payload.workflow}" /></label>
    <label class="tf"><span>Message <span class="muted">(optional)</span></span>
      <input class="input a-ar-message" value="${esc(a.message ?? "")}" placeholder="\${event.payload.message}" /></label>
    <label class="tf"><span>Finished at <span class="muted">(optional: when the other side finished, as a date and time; empty = now)</span></span>
      <input class="input a-ar-finished" value="${esc(a.finished_at ?? "")}" placeholder="\${event.payload.finished_at}" spellcheck="false" /></label>
    <span class="hint small">Settles the hand-off Marvin recorded when it sent the work: by the run id, else the newest one still in flight for that entry (and connection). A report that matches nothing is kept as a new result, never dropped. Results appear under Settings → Automation → Results. Later steps read <code>\${steps.&lt;step id&gt;.output.status}</code>, <code>matched</code> (remote_id, entry or none) and <code>created</code>.</span>`;
}

export function readAutomationResult({ i, step, field, setOrDrop }: StepRead) {
  const status = field(".a-ar-status")?.value.trim() ?? "";
  if (!status) throw new Error(`Step ${i + 1}: give the status the other side reported (a template like \${event.payload.status} works).`);
  step.status = status;
  setOrDrop("integration", field(".a-ar-integration")?.value.trim());
  setOrDrop("remote_id", field(".a-ar-remote")?.value.trim());
  setOrDrop("entry_id", field(".a-ar-entry")?.value.trim());
  setOrDrop("target", field(".a-ar-target")?.value.trim());
  setOrDrop("message", field(".a-ar-message")?.value.trim());
  setOrDrop("finished_at", field(".a-ar-finished")?.value.trim());
  return step;
}
