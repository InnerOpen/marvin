// What an agent form sends (Settings → AI → Agents): the New form and each Edit form read the same way. Pure.

export interface AgentPlaybookChoice {
  names: string[] | null;
  always: string[];
}

/** Names typed one per line or comma-separated, lowercased, each once. */
const names = (value: FormDataEntryValue | null) => [...new Set(String(value ?? "").split(/[\n,]/).map((s) => s.trim().toLowerCase()).filter(Boolean))];

function playbooks(fd: FormData): AgentPlaybookChoice | null {
  const chosen = fd.get("playbooksMode") === "chosen" ? names(fd.get("playbookNames")) : null;
  const always = names(fd.get("playbookAlways"));
  return chosen === null && !always.length ? null : { names: chosen, always };
}

/** The form's own fields; the lines, mood and tool policy are read from their widgets by the page. */
export function agentFields(fd: FormData) {
  const str = (k: string) => String(fd.get(k) ?? "").trim();
  const suggestions = str("suggestions").split("\n").map((s) => s.trim()).filter(Boolean).slice(0, 8);
  return {
    icon: str("icon") || null,
    name: str("name"),
    description: str("description") || null,
    handoffHint: str("handoffHint") || null,
    systemPrompt: str("systemPrompt") || null,
    personaPrompt: str("personaPrompt") || null,
    suggestions: suggestions.length ? suggestions : null,
    modelOverride: str("modelOverride") || null,
    kind: (str("kind") || "persona") as "persona" | "model",
    defaultRegister: str("defaultRegister") || null,
    minRole: Number(str("minRole") || 1),
    allowWrites: fd.get("allowWrites") === "on",
    enabled: fd.get("enabled") === "on",
    checkWork: fd.get("checkWork") === "on",
    // Only the Edit form has the Playbooks fields; the New form leaves them out (all published, none always).
    ...(fd.has("playbooksMode") ? { playbooks: playbooks(fd) } : {}),
  };
}
