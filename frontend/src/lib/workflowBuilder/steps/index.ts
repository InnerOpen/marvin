// Each kind of step: the fields its row shows, and the step those fields say. Both are looked up here by the row's kind.

import { ORIGINAL_ACTION } from "../context";
import { fieldsAgent, fieldsApproval, fieldsOperation, readAgent, readApproval, readOperation } from "./ai";
import {
  fieldsCollect,
  fieldsEntry,
  fieldsMetric,
  fieldsSchemaCheck,
  fieldsSnapshot,
  readCollect,
  readEntry,
  readMetric,
  readSchemaCheck,
  readSnapshot,
} from "./entry";
import { fieldsParallel, fieldsRepeat, fieldsWait, readParallel, readRepeat, readWait } from "./flow";
import { fieldsIntegration, readIntegration } from "./integration";
import { fieldsMedia, readMedia } from "./media";
import {
  fieldsAlert,
  fieldsAutomationResult,
  fieldsEmail,
  fieldsEmitEvent,
  fieldsFetch,
  fieldsHandler,
  fieldsRequest,
  fieldsWebhook,
  readAlert,
  readAutomationResult,
  readEmail,
  readEmitEvent,
  readFetch,
  readHandler,
  readRequest,
  readWebhook,
} from "./outbound";
import type { StepRead } from "./types";

const STEP_KINDS: Record<string, { fields: (wrap: HTMLElement, a: any) => void; read: (row: StepRead) => any }> = {
  operation: { fields: fieldsOperation, read: readOperation },
  entry: { fields: fieldsEntry, read: readEntry },
  emit_event: { fields: fieldsEmitEvent, read: readEmitEvent },
  integration: { fields: fieldsIntegration, read: readIntegration },
  media: { fields: fieldsMedia, read: readMedia },
  collect: { fields: fieldsCollect, read: readCollect },
  fetch: { fields: fieldsFetch, read: readFetch },
  request: { fields: fieldsRequest, read: readRequest },
  schema_check: { fields: fieldsSchemaCheck, read: readSchemaCheck },
  email: { fields: fieldsEmail, read: readEmail },
  metric: { fields: fieldsMetric, read: readMetric },
  automation_result: { fields: fieldsAutomationResult, read: readAutomationResult },
  snapshot: { fields: fieldsSnapshot, read: readSnapshot },
  wait: { fields: fieldsWait, read: readWait },
  repeat: { fields: fieldsRepeat, read: readRepeat },
  parallel: { fields: fieldsParallel, read: readParallel },
  agent: { fields: fieldsAgent, read: readAgent },
  approval: { fields: fieldsApproval, read: readApproval },
  alert: { fields: fieldsAlert, read: readAlert },
  handler: { fields: fieldsHandler, read: readHandler },
  webhook: { fields: fieldsWebhook, read: readWebhook },
};

export function buildKindFields(kind: string, a: any): HTMLElement {
  const wrap = document.createElement("div");
  STEP_KINDS[kind]?.fields(wrap, a);
  return wrap;
}

// ── Build / read the definition ───────────────────────────────────────────
/** One step row as the step it describes (null: not filled in enough to be one). */
export function readStep(r: Element, i: number): any {
  const kind = (r.querySelector(".a-kind") as HTMLSelectElement).value;
  // Overlay the form's fields onto the action the row was opened with, so nothing the form can't
  // edit is lost. A changed kind starts fresh — the old fields belong to a different shape.
  const orig = ORIGINAL_ACTION.get(r);
  const step: any = orig?.kind === kind ? { ...orig } : { kind };
  const field = (sel: string) => r.querySelector(sel) as HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement | null;
  const setOrDrop = (key: string, value: unknown) => { if (value) step[key] = value; else delete step[key]; };
  // Once per key within the window (webhook, integration and alert steps).
  const readOnce = () => {
    const idemKey = field(".a-idem-key");
    if (!idemKey) return;
    setOrDrop("idempotency_key", idemKey.value.trim());
    const hours = Number(field(".a-idem-hours")?.value);
    setOrDrop("idempotency_window_hours", step.idempotency_key && Number.isFinite(hours) && hours >= 1 ? Math.min(Math.round(hours), 720) : null);
  };
  setOrDrop("id", field(".a-id")?.value.trim().replace(/\s+/g, "_"));
  if (kind === "integration" || kind === "webhook") {
    // Both step kinds can call once: the same key within the window makes the call a single time.
    readOnce();
  }
  return STEP_KINDS[kind]?.read({ r, i, step, field, setOrDrop, readOnce }) ?? null;
}
