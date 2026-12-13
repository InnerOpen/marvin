/**
 * What a hand-typed JSON object box holds: null when it is empty. Anything else that isn't a JSON object
 * throws, naming the box, so a typo stops the save instead of being sent as "clear this".
 */
export function parseJsonObject(text: string | null | undefined, label: string): Record<string, unknown> | null {
  if (!text?.trim()) return null;
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch (error) {
    throw new Error(`${label} isn't valid JSON: ${error instanceof Error ? error.message : error}`);
  }
  if (value === null) return null;
  if (typeof value !== "object" || Array.isArray(value)) throw new Error(`${label} must be a JSON object, like {"key": "value"}.`);
  return value as Record<string, unknown>;
}
