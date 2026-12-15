// What the guided setup's loader and its step components both use.

import type { WorkflowRunState } from "../api/workflowRuns";

/** A list cell is one compact control: a long-text field is a two-line box here, whatever editor it has on its own page. */
export const cellField = (c: any) => (c.type === "markdown" ? { ...c, type: "textarea", rows: 2 } : c);
// A column heading is the field's label without its explanation in brackets (the full label stays as the hover text).
export const shortLabel = (label: string) => label.replace(/\s*\(.*\)\s*$/, "") || label;
export const askedBy = (run: WorkflowRunState | null): string[] => (run?.waitingOn ?? []).map((w) => w.approvalId);
export const LONG_LIST = 8; // a pick list longer than this puts "make a new one" above it, so it is not lost at the bottom
