/**
 * Helpers for coercing CMS form values to their declared entry-type schema types.
 *
 * `FormData` values are always strings, so a `number` schema field (e.g. an entry's "order")
 * would otherwise be saved as a string — which the content validator rejects — or as `null`
 * for a blank input, so the value silently never persists. Coerce each value to its declared
 * type before building `data_json`.
 */

type SchemaField = { key: string; type: string };

/** Build a `fieldKey → declared type` map from an entry type's `schema_json`. */
export function fieldTypeMap(schemaJson: unknown): Record<string, string> {
  const fields = (schemaJson as { fields?: SchemaField[] } | null)?.fields ?? [];
  return Object.fromEntries(fields.map((f) => [f.key, f.type]));
}

/** Coerce a raw form value (always a string) to its declared schema field type. */
export function coerceDataJsonValue(fieldType: string | undefined, value: string): unknown {
  if (fieldType === "boolean") return value === "true";
  // The asset-list / resource-list pickers post their ids joined by commas; the schema says the value is a list.
  if (fieldType === "asset-list" || fieldType === "resource-list") return value.split(",").map((s) => s.trim()).filter(Boolean);
  // A table posts its rows as JSON text (a list of objects, one for each row that holds something); no rows saves as not set.
  if (fieldType === "table") {
    try {
      const parsed = JSON.parse(value);
      const rows = Array.isArray(parsed) ? parsed.filter((row): row is Record<string, unknown> => !!row && typeof row === "object" && !Array.isArray(row)) : [];
      return rows.length ? rows : null;
    } catch {
      return null;
    }
  }
  // A location posts its place as JSON text ({"lat", "lng", "name"}); no coordinates saves as not set.
  if (fieldType === "location") {
    try {
      const parsed = JSON.parse(value);
      return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : null;
    } catch {
      return null;
    }
  }
  // A text list or a palette posts its items as JSON text (an item may hold a comma); no items saves as not set.
  if (fieldType === "text-list" || fieldType === "color-list") {
    try {
      const parsed = JSON.parse(value);
      const items = Array.isArray(parsed) ? parsed.filter((item): item is string => typeof item === "string" && item.trim() !== "") : [];
      return items.length ? items : null;
    } catch {
      return null;
    }
  }
  if (value === "") return null;
  if (fieldType === "number" || fieldType === "duration" || fieldType === "rating" || fieldType === "money") {
    const parsed = Number(value);
    return Number.isNaN(parsed) ? null : parsed;
  }
  // A json field posts its JSON as text; saved as text, readers expecting the list (a timeline's placed cues) see nothing. Text that
  // does not parse is kept as it was typed rather than wiped.
  if (fieldType === "json") {
    try {
      return JSON.parse(value);
    } catch {
      return value;
    }
  }
  // Back-compat: a checkbox with no declared type still posts 'true'/'false'.
  if (value === "true" || value === "false") return value === "true";
  return value;
}

/** The `dataJson.<key>` fields a form posted, each coerced to its declared type. */
export function readDataJson(formData: { entries(): Iterable<[string, unknown]> }, fieldTypes: Record<string, string>): Record<string, unknown> {
  const data: Record<string, unknown> = {};
  for (const [key, value] of formData.entries()) {
    if (!key.startsWith("dataJson.")) continue;
    const fieldKey = key.slice("dataJson.".length);
    data[fieldKey] = coerceDataJsonValue(fieldTypes[fieldKey], value as string);
  }
  return data;
}

/**
 * What a save from the plain content box writes. A type with no schema fields has that one box for `body`, so every
 * other key the entry already holds (from the API, an import, a workflow) is kept. A stored `body` that is not text
 * is not what the box showed, so it is kept too.
 */
export function withStoredData(stored: Record<string, unknown> | null | undefined, posted: Record<string, unknown>): Record<string, unknown> {
  const data: Record<string, unknown> = { ...(stored ?? {}) };
  for (const [key, value] of Object.entries(posted)) {
    if (key === "body") {
      if (value === null && !("body" in data)) continue;
      if (data.body != null && typeof data.body !== "string") continue;
    }
    data[key] = value;
  }
  return data;
}
