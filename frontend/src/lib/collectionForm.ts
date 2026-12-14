/**
 * Form helpers shared by the create and edit collection forms.
 */

import { parseJsonObject } from "./jsonField.ts";

/** Form field emitted by CollectionVisibilityField. */
export const IS_PUBLIC_FIELD = "is_public";

/**
 * Read the "Visible to sites" checkbox. An unchecked checkbox is absent from FormData, so absence
 * must mean private — falling back to the API default (public) would make the toggle a no-op.
 */
export function isPublicFromForm(formData: FormData): boolean {
  return formData.get(IS_PUBLIC_FIELD) === "true";
}

/** The boxes on New Collection that hold JSON: form field -> the key the API reads, and the box's name. */
const JSON_BOXES: Record<string, [string, string]> = {
  smartRules: ["smartRules", "Smart rules"],
  metadata: ["metadataJson", "Metadata (JSON)"],
};

/** What New Collection posts, from the submitted form. Throws on a JSON box that doesn't parse. */
export function newCollectionPayload(formData: FormData): Record<string, unknown> {
  const data: Record<string, unknown> = {};
  formData.forEach((value, key) => {
    if (value === "" || key === IS_PUBLIC_FIELD) return;
    if (key === "is_smart") data[key] = value === "true";
    else if (key in JSON_BOXES) {
      const [apiKey, label] = JSON_BOXES[key];
      data[apiKey] = parseJsonObject(value as string, label);
    } else if (key === "sort_order") data[key] = parseInt(value as string, 10);
    else data[key] = value;
  });
  data[IS_PUBLIC_FIELD] = isPublicFromForm(formData);
  return data;
}
