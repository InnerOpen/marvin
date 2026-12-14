// The schedule part of the scheduled-task forms (Admin and workspace, New and Edit; components/ScheduleFields.astro).

import { parseUtc } from "./localDatetime.ts";

/** `schedule_type` and `schedule_config` as the API takes them, from the submitted form. */
export function scheduleFromForm(form: { get(name: string): unknown }): { schedule_type: string; schedule_config: Record<string, unknown> } {
  const type = String(form.get("schedule_type") ?? "");
  if (type === "interval") return { schedule_type: type, schedule_config: { interval_seconds: Number.parseInt(String(form.get("interval_seconds")), 10) } };
  if (type === "cron") {
    const timezone = form.get("timezone");
    return { schedule_type: type, schedule_config: { cron_expression: form.get("cron_expression"), ...(timezone ? { timezone } : {}) } };
  }
  // The box is labelled UTC, so say so: the API reads a time without a zone as its own server's.
  const runAt = String(form.get("run_at") ?? "");
  return { schedule_type: type, schedule_config: { run_at: runAt ? `${runAt}Z` : "" } };
}

/**
 * A one-time task's stored `run_at` as the "Run At (UTC)" box's value. One set through the API may carry `Z` or an
 * offset, which a datetime-local box refuses: it showed empty, and saving then cleared the task's next run.
 */
export function runAtInputValue(stored: string | null | undefined): string {
  return parseUtc(stored)?.toISOString().slice(0, 16) ?? "";
}
