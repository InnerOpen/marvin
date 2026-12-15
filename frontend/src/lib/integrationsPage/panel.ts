// biome-ignore-all lint/suspicious/useIterableCallbackReturn: moved as written from the page's script, which Biome does not lint.
// The configure / edit panel: the fields a provider asks for, and saving the connection.

import { createIntegration, type IntegrationProviderInfo, updateIntegration } from "../api/integrations";
import { escapeHtml as esc } from "../html";
import { apiErrorText } from "../text";
import { reload, showError } from "./ui";

// ---- open / build the add panel ----

export function fieldHtml(o: {
  kind: "credential" | "config";
  key: string;
  label: string;
  required: boolean;
  help?: string;
  type?: string;
  placeholder?: string;
  value?: string;
}): string {
  return `
    <label class="field">
      <span>${esc(o.label)}${o.required ? ' <em class="req">Required</em>' : ""}</span>
      <input type="${o.type ?? "text"}" data-kind="${o.kind}" data-key="${esc(o.key)}" value="${esc(o.value ?? "")}"
             ${o.required ? "required" : ""} placeholder="${esc(o.placeholder ?? "")}" autocomplete="off" />
      ${o.help ? `<small>${esc(o.help)}</small>` : ""}
    </label>`;
}

export function mountProviderPanel(bySlug: Map<string, IntegrationProviderInfo>) {
  const overlay = document.getElementById("add-overlay") as HTMLElement;
  const form = document.getElementById("add-form") as HTMLFormElement;
  const fieldsEl = document.getElementById("add-fields") as HTMLElement;
  const errEl = document.getElementById("add-error") as HTMLElement;

  type Existing = { id: string; name: string; config: Record<string, unknown>; hasCredential: boolean; credentialSecret: string | null };
  // Set while the panel edits a connected integration; null while it creates one.
  let editing: Existing | null = null;

  function openPanel(slug: string, existing: Existing | null = null) {
    const p = bySlug.get(slug);
    if (!p) return;
    editing = existing;
    (document.getElementById("add-title") as HTMLElement).textContent = existing ? `Edit ${existing.name}` : "Configure integration";
    (document.getElementById("add-submit") as HTMLButtonElement).textContent = existing ? "Save changes" : "Add integration";
    (document.getElementById("add-provider") as HTMLInputElement).value = slug;
    (document.getElementById("add-provider-desc") as HTMLElement).textContent = p.description;
    (document.getElementById("add-name") as HTMLInputElement).value = existing?.name ?? "";
    errEl.hidden = true;
    // Editing: the credential is optional — blank keeps what's stored, a value or {{SECRET}} replaces it.
    const keepNote = existing?.credentialSecret
      ? `Using workspace secret {{${existing.credentialSecret}}}. Leave blank to keep it.`
      : existing?.hasCredential
        ? "A credential is stored. Leave blank to keep it."
        : "";

    const props = (p.configSchema?.properties ?? {}) as Record<string, any>;
    const required = (p.configSchema?.required ?? []) as string[];
    const configKeys = Object.keys(props);
    // Only show section headers when the form has both kinds — otherwise they're noise.
    const grouped = p.credentials.length > 0 && configKeys.length > 0;

    const parts: string[] = [];
    if (p.credentials.length) {
      if (grouped) parts.push('<div class="field-group"><p class="group-label">Credentials</p>');
      for (const c of p.credentials) {
        parts.push(
          fieldHtml({
            kind: "credential",
            key: c.key,
            label: c.label,
            required: c.required && !existing?.hasCredential,
            help: `${keepNote ? `${keepNote} ` : ""}${c.help ? `${c.help} ` : ""}Paste the value, or {{SECRET_NAME}} to use a workspace secret.`,
            type: "password",
            placeholder: existing?.hasCredential ? "Leave blank to keep the current one" : "Value, or {{SECRET_NAME}}",
          }),
        );
      }
      if (grouped) parts.push("</div>");
    }
    if (configKeys.length) {
      if (grouped) parts.push('<div class="field-group"><p class="group-label">Settings</p>');
      for (const key of configKeys) {
        const prop = props[key];
        const isUri = prop.format === "uri" || prop.format === "url";
        parts.push(
          fieldHtml({
            kind: "config",
            key,
            label: prop.title || key,
            required: required.includes(key),
            help: prop.description,
            type: isUri ? "url" : "text",
            placeholder: isUri ? "https://…" : "",
            value: existing?.config?.[key] != null ? String(existing.config[key]) : "",
          }),
        );
      }
      if (grouped) parts.push("</div>");
    }
    fieldsEl.innerHTML = parts.join("");
    overlay.hidden = false;
  }

  function closePanel() {
    overlay.hidden = true;
  }

  document.querySelectorAll<HTMLButtonElement>(".js-configure").forEach((b) =>
    b.addEventListener("click", () => openPanel(b.dataset.slug!)),
  );
  document.querySelectorAll<HTMLButtonElement>(".js-edit").forEach((b) =>
    b.addEventListener("click", () => openPanel(b.dataset.provider!, JSON.parse(b.dataset.integration || "null"))),
  );
  document.getElementById("add-close")?.addEventListener("click", closePanel);
  document.getElementById("add-cancel")?.addEventListener("click", closePanel);
  overlay?.addEventListener("click", (e) => {
    if (e.target === overlay) closePanel();
  });

  // ---- submit create ----
  form?.addEventListener("submit", async (e) => {
    e.preventDefault();
    errEl.hidden = true;
    const provider = (document.getElementById("add-provider") as HTMLInputElement).value;
    const name = (document.getElementById("add-name") as HTMLInputElement).value.trim();

    const config: Record<string, unknown> = {};
    let credential: string | undefined;
    fieldsEl.querySelectorAll<HTMLInputElement>("input[data-kind]").forEach((inp) => {
      const v = inp.value.trim();
      if (!v) return;
      if (inp.dataset.kind === "config") config[inp.dataset.key!] = v;
      // Phase A stores a single credential; the first non-empty credential field wins.
      else if (inp.dataset.kind === "credential" && credential === undefined) credential = v;
    });

    const submit = document.getElementById("add-submit") as HTMLButtonElement;
    submit.disabled = true;
    try {
      if (editing) {
        // Config is sent whole (a cleared field is dropped); the credential only when one was typed.
        await updateIntegration(editing.id, { name, config, ...(credential ? { credential } : {}) } as any);
      } else {
        await createIntegration({ provider, name, config, credential });
      }
      reload();
    } catch (err) {
      showError(errEl, apiErrorText(err));
      submit.disabled = false;
    }
  });
}
