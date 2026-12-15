/**
 * Automations (Flavor B workflows) — SDK wrapper (platform.automations).
 * Pass authToken in SSR (from Astro.cookies); omit it in the browser to use the HttpOnly cookie.
 */

import type {
  Automation,
  AutomationCreate,
  AutomationDefinition,
  AutomationOptions,
  AutomationPreviewResult,
  AutomationUpdate,
  AutomationValidateResult,
} from "@inneropen/marvin-sdk/platform";
import { createSdkClient } from "../sdk";
import { fetchApi } from "./client";

export type { Automation, AutomationCreate, AutomationOptions, AutomationUpdate };

/** Advisory coherence check for a definition (warnings, non-blocking). */
export async function validateAutomation(
  definition: AutomationDefinition,
  authToken?: string,
): Promise<AutomationValidateResult> {
  return createSdkClient(authToken).automations.validate(definition);
}

/** Dry-run a target selector — which entities it would act on, without running anything. */
export async function previewAutomation(
  definition: AutomationDefinition,
  payload: Record<string, unknown> = {},
  authToken?: string,
): Promise<AutomationPreviewResult> {
  return createSdkClient(authToken).automations.preview(definition, payload);
}

export async function createAutomation(data: AutomationCreate, authToken?: string): Promise<Automation> {
  return createSdkClient(authToken).automations.create(data);
}

export async function updateAutomation(id: string, data: AutomationUpdate, authToken?: string): Promise<Automation> {
  return createSdkClient(authToken).automations.update(id, data);
}

export async function deleteAutomation(id: string, authToken?: string): Promise<void> {
  return createSdkClient(authToken).automations.delete(id);
}

/** Start an automation now and don't wait for it (the Run button): a run over many entries outlasts a request.
 *  Progress shows in the activity toasts and the workflow's Runs. */
export async function startAutomation(
  id: string,
  inputs?: Record<string, unknown>,
): Promise<{ status: string; ok: boolean }> {
  return fetchApi(`/api/automations/${encodeURIComponent(id)}/run?background=true`, {
    method: "POST",
    ...(inputs ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify({ inputs }) } : {}),
  });
}

/** A sample event a dry run can test against: a logged event, or one built for an entry. */
export interface DryRunSample {
  kind: "event" | "entry";
  id: string;
  label: string;
  event_type: string;
  occurred_at: string | null;
  synthesized: boolean;
  conditions_pass: boolean | null;
}

/**
 * Dry-run an automation: resolve target + inputs, execute nothing, return the plan. An
 * event-triggered workflow runs against `sample` (or, without one, the latest matching event) and
 * the result also carries `sample`, `trigger_matched`, `conditions` and `would_fire`.
 * With a sample it is a plain fetchApi call, like the samples below: the SDK's error drops the server's message on 403 and 404.
 */
export async function dryRunAutomation(id: string, sample?: Pick<DryRunSample, "kind" | "id">, authToken?: string) {
  if (!sample) return createSdkClient(authToken).automations.dryRun(id);
  const param = sample.kind === "entry" ? "entry_id" : "event_id";
  const query = new URLSearchParams({ dry_run: "true", [param]: sample.id });
  return fetchApi<Record<string, unknown>>(`/api/automations/${encodeURIComponent(id)}/run?${query}`, {
    method: "POST",
  });
}

/** Recent events (then entries) an event-triggered workflow's dry run can test against. */
export async function listDryRunSamples(id: string, limit = 10) {
  return fetchApi<{ event_type: string | null; samples: DryRunSample[] }>(
    `/api/automations/${encodeURIComponent(id)}/samples?limit=${limit}`,
  );
}

/** Recent runs of an automation (history list). */
export async function listAutomationExecutions(id: string, limit = 25, authToken?: string) {
  return createSdkClient(authToken).automations.executions(id, limit);
}

/** One run + its per-step records. */
export async function getAutomationExecution(id: string, executionId: string, authToken?: string) {
  return createSdkClient(authToken).automations.execution(id, executionId);
}

/** Stop a run parked at a Wait step: it won't go on when its time comes. Hand-rolled until the SDK ships it. */
export async function cancelAutomationExecution(id: string, executionId: string) {
  return fetchApi(`/api/automations/${encodeURIComponent(id)}/executions/${encodeURIComponent(executionId)}/cancel`, {
    method: "POST",
  });
}
