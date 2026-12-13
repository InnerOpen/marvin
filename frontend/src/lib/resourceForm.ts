import { parseJsonObject } from "./jsonField.ts";

/** What New Resource posts, from the submitted form. Throws on metadata that doesn't parse. */
export function newResourcePayload(formData: FormData): Record<string, unknown> {
  const data: Record<string, unknown> = {};
  formData.forEach((value, key) => {
    if (value === "") return;
    if (key === "metadata_") data.metadataJson = parseJsonObject(value as string, "Metadata (JSON)");
    else data[key] = value;
  });
  return data;
}
