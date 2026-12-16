// biome-ignore-all lint/style/useTemplate: moved as written from the page's script, which Biome does not lint.
// biome-ignore-all lint/suspicious/noTemplateCurlyInString: moved as written from the page's script, which Biome does not lint.
// A step that runs a connected integration's action.

import { fetchApi } from "../../api/client";
import { type ProviderInfo, listIntegrations, listProviders } from "../../api/integrations";
import { type CaptionResult, captionRequest, captionResultsHtml } from "../../captionCheck";
import { escapeHtml as esc } from "../../html";
import { installLogoFallback, markHtml } from "../../integrationLogo";
import { optionPicker } from "../../integrationOptionPicker";
import { getArg, hintedInputs, optionsHint, setArg } from "../../integrationOptions";
import { revalidate } from "../builder";
import { parseJsonObject } from "../editors";
import type { StepRead } from "./types";

// ── Integration steps: the workspace's connections and their providers, loaded once on first use.
// They only enrich the step (logo, suggestions, option pickers); without them it stays free text.
type IntegrationCatalog = { bySlug: Map<string, any>; providers: Map<string, ProviderInfo> };

let integrationCatalog: Promise<IntegrationCatalog> | null = null;

function loadIntegrationCatalog(): Promise<IntegrationCatalog> {
  integrationCatalog ??= Promise.all([listIntegrations(), listProviders()])
    .then(([integrations, providers]) => {
      const list = document.getElementById("wf-integrations");
      if (list) {
        list.innerHTML = integrations
          .map((i: any) => `<option value="${esc(i.slug)}" label="${esc(i.name)}"></option>`)
          .join("");
      }
      return {
        bySlug: new Map(integrations.map((i: any) => [i.slug, i])),
        providers: new Map(providers.map((p) => [p.slug, p])),
      };
    })
    .catch((e) => {
      // Not cached: one transient failure must not switch the logos, suggestions and option pickers off until reload.
      console.error("Could not load the integrations catalog:", e);
      integrationCatalog = null;
      return { bySlug: new Map(), providers: new Map() };
    });
  return integrationCatalog;
}

// Idempotency (webhook and integration steps; the alert step has its own wording): the same key within the window makes the call once.
export function idempotencyHtml(a: any): string {
  return `<div class="a-idem">
    <label class="tf"><span>Make this call once <span class="muted">(a key, e.g. handoff-\${entry.id}: the same key again within the window calls nothing and reuses the first answer)</span></span>
      <input class="input a-idem-key" placeholder="leave blank to call every time" value="${esc(a.idempotency_key ?? "")}" /></label>
    <label class="tf"><span>For how many hours <span class="muted">(1–720, default 24)</span></span>
      <input class="input a-idem-hours" type="number" min="1" max="720" placeholder="24" value="${esc(a.idempotency_window_hours ?? "")}" /></label>
  </div>`;
}

let integrationRowSeq = 0;

function integrationFields(wrap: HTMLElement, a: any) {
  const listId = `wf-int-actions-${++integrationRowSeq}`;
  wrap.innerHTML = `
    <div class="a-int-head">
      <span class="a-int-mark"></span>
      <input class="input a-integration" list="wf-integrations" placeholder="${a.capability ? `blank: every connected integration that can ${esc(a.capability)}` : "integration slug, e.g. square"}" value="${esc(a.integration ?? "")}" />
    </div>
    <input class="input a-int-action" list="${listId}" placeholder="${a.capability ? `capability: ${esc(a.capability)} (or pick an action)` : "action, e.g. create_listing"}" value="${esc(a.action ?? "")}" />
    <datalist id="${listId}"></datalist>
    <div class="a-int-pickers"></div>
    <textarea class="input mono a-int-args" rows="4" spellcheck="false" placeholder='{"slug": "\${event.entry.slug}"}'>${esc(a.args && Object.keys(a.args).length ? JSON.stringify(a.args, null, 2) : "")}</textarea>
    <span class="hint small">Runs one action of a workspace integration. To use its result in a later step, give this step an <b>id</b> (next to its kind), then read <code>\${steps.&lt;id&gt;.output…}</code>.</span>
    <label class="tf"><span>Picture to edit <span class="muted">(actions that edit a picture, e.g. OpenAI Images edit: \${asset.id}, \${entry.image}, role:hero, or an earlier step's \${steps.&lt;id&gt;.output.asset.id}; the result is kept as a version of it)</span></span>
      <input class="input a-int-source" placeholder="leave blank for actions that make a new picture" value="${esc(a.source ?? "")}" /></label>
    <label class="tf"><span>Attach as <span class="muted">(actions that make images: link each picture to the entry in this role, e.g. cover-variant)</span></span>
      <input class="input a-int-attach" placeholder="leave blank to only keep them in Assets" value="${esc(a.attach_as ?? "")}" /></label>
    <label class="tf"><span>Tag them <span class="muted">(actions that make images; comma-separated)</span></span>
      <input class="input a-int-tags" placeholder="e.g. generated, cover-ideas" value="${esc((a.tags ?? []).join(", "))}" /></label>
    ${a.capability ? `<span class="hint small">A <b>${esc(a.capability)}</b> step: ${/^social\.(?!post$)/.test(a.capability) ? "name the integration (a comment or post belongs to one network; on a new-comment trigger, ${event.integration})" + (/^social\.(reply|message|repost|delete_comment)$/.test(a.capability) ? "; a person must approve first: put an Approval step before it" : "") : "leave the integration blank to run it on every connected integration that offers it, one after another" + (a.capability === "social.post" ? " (a person must approve first: put an Approval step before it)" : "")}.</span>
    <label class="tf"><span>Per network <span class="muted">(JSON: arguments for one network over the ones above, keyed by integration slug or network name, e.g. {"bluesky": {"text": "\${entry.title|truncate:280}"}})</span></span>
      <textarea class="input mono a-int-pernet" rows="2" spellcheck="false" placeholder='{"bluesky": {"text": "…"}}'>${esc(a.per_network && Object.keys(a.per_network).length ? JSON.stringify(a.per_network, null, 2) : "")}</textarea></label>
    <label class="tf"><span>If a network fails</span>
      <select class="input a-int-failerr"><option value="">fail the step (after trying the rest)</option><option value="no"${a.fail_on_error === false ? " selected" : ""}>carry on and report it (failed_count)</option></select></label>` : ""}
    ${idempotencyHtml(a)}
    ${a.capability === "social.post" ? `<div class="a-caption tf"><span>Caption check <span class="muted">(each network's limit, what shows before "… more", and what loses readers)</span></span><div class="a-caption-out"><p class="hint small">Write the <code>text</code> argument to see it.</p></div></div>` : ""}`;
  const slugInput = wrap.querySelector(".a-integration") as HTMLInputElement;
  const actionInput = wrap.querySelector(".a-int-action") as HTMLInputElement;
  const argsInput = wrap.querySelector(".a-int-args") as HTMLTextAreaElement;
  const pickers = wrap.querySelector(".a-int-pickers") as HTMLElement;

  const sync = async () => {
    const { bySlug, providers } = await loadIntegrationCatalog();
    const integration = bySlug.get(slugInput.value.trim());
    const provider = integration ? providers.get(integration.provider) : undefined;
    (wrap.querySelector(".a-int-mark") as HTMLElement).innerHTML = markHtml(provider);
    installLogoFallback();
    (wrap.querySelector(`#${listId}`) as HTMLElement).innerHTML = (provider?.actions ?? [])
      .map((act) => `<option value="${esc(act.key)}" label="${esc(act.label)}"></option>`)
      .join("");
    // Inputs whose valid values come from the service (`x-marvin-options`) get a picker that writes
    // into the arguments JSON; everything else stays in the JSON.
    pickers.replaceChildren();
    const action = provider?.actions?.find((act) => act.key === actionInput.value.trim());
    for (const key of integration && action ? hintedInputs(action.inputSchema) : []) {
      const prop = (action!.inputSchema!.properties as Record<string, any>)[key];
      const source = provider!.actions.find((act) => act.key === optionsHint(prop)!.action);
      const field = document.createElement("div");
      field.className = "tf";
      field.innerHTML = `<span>${esc(prop.title || key)} <span class="muted">(from ${esc(source?.label ?? "the integration")})</span></span>`;
      const warn = document.createElement("small");
      warn.className = "hint small";
      const current = getArg(argsInput.value, key);
      field.appendChild(
        optionPicker({
          integrationId: integration.id,
          actionKey: action!.key,
          input: key,
          value: typeof current === "object" ? undefined : current,
          onChange: (value) => {
            const next = setArg(argsInput.value, key, value);
            warn.textContent = next === null ? "Fix the arguments JSON below to use this picker." : "";
            if (next !== null) {
              argsInput.value = next;
              revalidate();
            }
          },
        }),
      );
      field.appendChild(warn);
      pickers.appendChild(field);
    }
  };
  slugInput.addEventListener("change", () => void sync());
  actionInput.addEventListener("change", () => void sync());
  void sync();
  const captionOut = wrap.querySelector(".a-caption-out") as HTMLElement | null;
  if (captionOut) {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const recheck = () => {
      clearTimeout(timer);
      timer = setTimeout(async () => {
        const request = captionRequest(argsInput.value, slugInput.value);
        if (!request) return;
        try {
          const { results } = await fetchApi<{ results: CaptionResult[] }>("/api/groups/social-inbox/caption-check", {
            method: "POST",
            body: JSON.stringify(request),
          });
          captionOut.innerHTML = captionResultsHtml(results, request.text);
        } catch {
          captionOut.innerHTML = `<p class="hint small">Couldn't check the caption just now.</p>`;
        }
      }, 600);
    };
    argsInput.addEventListener("input", recheck);
    slugInput.addEventListener("change", recheck);
    recheck();
  }
}

export function fieldsIntegration(wrap: HTMLElement, a: any) {
  integrationFields(wrap, a);
}

export function readIntegration({ i, step, field, setOrDrop }: StepRead) {
  const integration = field(".a-integration")!.value.trim();
  const key = field(".a-int-action")!.value.trim();
  // A capability step may leave the integration blank: it runs on every connected integration that offers it.
  if (!(key || step.capability) || (!integration && !(step.capability && !key))) return null;
  setOrDrop("integration", integration);
  if (key) step.action = key; // else it names a capability (notify), kept from the JSON
  if (step.capability && !key) {
    const rawPerNet = field(".a-int-pernet")?.value.trim();
    setOrDrop("per_network", rawPerNet ? parseJsonObject(rawPerNet, `Step ${i + 1} per network`) : null);
    if (field(".a-int-failerr")?.value === "no") step.fail_on_error = false; else delete step.fail_on_error;
  }
  setOrDrop("attach_as", field(".a-int-attach")?.value.trim());
  setOrDrop("source", field(".a-int-source")?.value.trim());
  const intTags = (field(".a-int-tags")?.value ?? "").split(",").map((t) => t.trim()).filter(Boolean);
  setOrDrop("tags", intTags.length ? intTags : null);
  const rawArgs = field(".a-int-args")!.value.trim();
  setOrDrop("args", rawArgs ? parseJsonObject(rawArgs, `Step ${i + 1} arguments`) : null);
  return step;
}
