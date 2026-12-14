/** What the entry type pages save: the form proxies' payload and the renderer boxes. */

import { parseJsonObject } from "./jsonField.ts";

/**
 * What New / Edit Entry Type posts to the API, from the submitted form. Throws on a JSON box that doesn't parse,
 * so nothing is saved without it. On the edit page an emptied box clears the stored value (null); a box the form
 * doesn't have, or an empty one on a new type, is left out.
 */
export function entryTypePayload(formData: FormData, mode: "create" | "update"): Record<string, any> {
  const text = (field: string) => ((formData.get(field) as string | null) ?? "").trim();
  const blank = (field: string) => (mode === "update" && formData.has(field) ? null : undefined);
  const value = (field: string) => (text(field) ? (formData.get(field) as string) : blank(field));
  const json = (field: string, label: string) => (text(field) ? parseJsonObject(text(field), label) : undefined);
  return {
    // A built-in type's Name box is disabled, so it isn't submitted; a null name is refused by the database.
    name: (formData.get("name") as string | null) ?? undefined,
    icon: value("icon"),
    color: (formData.get("color") as string) || undefined,
    description: value("description"),
    sortOrder: parseInt(formData.get("sort_order") as string, 10) || 0,
    isRendered: formData.get("is_rendered") === "on",
    schemaJson: json("schema_json", "Schema (JSON)"),
    renderingJson: json("rendering_json", "Rendering (JSON)") ?? blank("rendering_json"),
    capabilitiesJson: json("capabilities_json", "Capabilities (JSON)"),
    recipeJson: json("recipe_json", "Structured contract") ?? blank("recipe_json"),
    pageUrlPattern: text("page_url_pattern") || blank("page_url_pattern"),
  };
}

/**
 * The type's `renderingJson` with the three renderer boxes applied, as the hidden field holds it: settings without
 * a box (`config`) are kept. Empty when nothing is left.
 */
export function renderingFromBoxes(
  stored: Record<string, unknown>,
  boxes: { renderer: string; package: string; version: string },
): string {
  const out: Record<string, unknown> = { ...stored };
  for (const [key, typed] of Object.entries(boxes)) {
    if (typed) out[key] = typed;
    else delete out[key];
  }
  return Object.keys(out).length ? JSON.stringify(out) : "";
}
