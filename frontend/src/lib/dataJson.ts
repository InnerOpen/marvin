// The raw JSON box of an entry's schema fields (New Entry and the entry editor): putting its values into the form's `dataJson.<key>` controls.

const PREFIX = "dataJson.";

interface Control {
  name: string;
  type: string;
  value: string;
  checked?: boolean;
  dispatchEvent?: (event: Event) => boolean;
}

/** The text a control holds for a JSON value. An asset or resource list's input (hidden) takes ids joined by commas; any other list or
 *  object is a `json` field's, and goes in as JSON text. */
function controlText(value: unknown, type: string): string {
  if (value === null || value === undefined) return "";
  if (Array.isArray(value) && type === "hidden") return value.join(",");
  return typeof value === "object" ? JSON.stringify(value, null, 2) : String(value);
}

/** Set every control the JSON names, leaving the others; how many were set. */
export function applyDataJson(form: { querySelectorAll: (selector: string) => Iterable<unknown> }, data: Record<string, unknown>): number {
  let set = 0;
  for (const control of form.querySelectorAll(`[name^="${PREFIX}"]`) as Iterable<Control>) {
    const key = control.name.slice(PREFIX.length);
    if (!Object.hasOwn(data, key)) continue;
    if (control.type === "checkbox") control.checked = !!data[key];
    else control.value = controlText(data[key], control.type);
    // A hidden input is a picker's: it draws what it holds only when told the value changed.
    if (control.type === "hidden") control.dispatchEvent?.(new Event("change", { bubbles: true }));
    set += 1;
  }
  return set;
}
