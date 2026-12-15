// What a step of each kind gives later steps.

import { ORIGINAL_ACTION, } from "./context";

// ── The step key: what later steps write to read this step's result ──────────
/** The output keys a step of this kind (and op) gives later steps — `${steps.<id>.output.<key>}`. */
export function stepOutputs(kind: string, row: HTMLElement): string[] {
  const op = (row.querySelector(".a-op") as HTMLSelectElement | null)?.value;
  switch (kind) {
    case "operation": // a custom step's answer fields, as named in the form
      return [...row.querySelectorAll(".af-name")].map((i) => (i as HTMLInputElement).value.trim()).filter(Boolean);
    case "entry":
      return op === "create" ? ["entry_id", "slug"] : [];
    case "collect":
      return ["text", "count", "rows", "total"];
    case "fetch":
      return (row.querySelector(".a-f-links") as HTMLInputElement | null)?.value.trim()
        ? ["broken_count", "text", "checked"]
        : ["ok", "status", "title", "text", "found"];
    case "request":
      return ["ok", "status", "json", "text", "headers"];
    case "schema_check":
      return ["valid", "errors", "error_count", "text"];
    case "email":
      return ["sent", "to", "name", "role", "subject"];
    case "alert":
      return ["sent", "title", "channels"];
    case "metric":
      return (row.querySelector(".a-mt-op") as HTMLSelectElement | null)?.value === "read"
        ? ["text", "count", "rows", "total"]
        : ["value", "previous_value", "added", "changed", "created", "window"];
    case "snapshot":
      return (row.querySelector(".a-sn-op") as HTMLSelectElement | null)?.value === "restore"
        ? ["restored", "changed", "content", "collections", "assets"]
        : ["snapshot_id", "created", "label"];
    case "automation_result":
      return ["result_id", "status", "matched", "created"];
    case "media": {
      const mediaOp = (row.querySelector(".a-media-op") as HTMLSelectElement | null)?.value;
      if (mediaOp === "inspect") return ["width", "height", "sharpness", "orientation"];
      if (mediaOp === "palette") return ["colors"];
      if (mediaOp === "extract_text") return ["text", "page_count", "pages"];
      if (mediaOp === "find_sensitive") return ["count", "regions"];
      if (mediaOp === "pages") return ["asset.id", "assets", "page_count"];
      if (mediaOp === "redact") return ["count", "asset.id"];
      if (mediaOp === "zip") return ["asset.id", "asset.url", "files"];
      return ["asset.id", "asset.url"];
    }
    case "agent":
      return ["answer", "entries", "playbooks", "stopped"];
    case "approval": {
      const picks = (row.querySelector(".a-choices") as HTMLInputElement | null)?.value.trim() ? ["decision", "choice", "choice_index"] : ["decision"];
      // Its boxes (set in the step's JSON): the text approved, and which were changed.
      const boxes = ((ORIGINAL_ACTION.get(row)?.fields ?? []) as { name?: string }[]).map((f) => f?.name).filter(Boolean).map((n) => `fields.${n}`);
      return boxes.length ? [...picks, ...boxes, "edited"] : picks;
    }
    case "wait":
      return ["waited_until", "late"];
    case "repeat":
      return ["count", "done", "failed", "results"];
    case "parallel":
      return ["satisfied", "failed", "text", "branches"];
    case "webhook":
      return ["status_code", "body"];
    default:
      return [];
  }
}
