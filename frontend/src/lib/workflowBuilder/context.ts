// biome-ignore-all lint/style/useConst: moved as written from the page's script, which Biome does not lint.
// biome-ignore-all lint/suspicious/noTemplateCurlyInString: moved as written from the page's script, which Biome does not lint.
// What the workflow builder's modules share: the data the page embedded, the labels, and which kinds of step there are.

import WORKFLOW_LABELS from "../workflowLabels.json";
import RENDER_TEMPLATES_JSON from "../renderTemplates.json";
import type { RenderTemplate } from "../mediaStep";

export const read = (id: string) => JSON.parse(document.getElementById(id)!.textContent || "null");

export const OPTIONS = read("wf-options-data") || { triggers: [], conditionOps: [], actionKinds: [], operations: [] };

export let workflows: any[] = read("wf-list-data") || [];

export const INTEGRATIONS: Record<string, { name: string; slug?: string; icon?: string; hasLogo?: boolean }> = read("wf-integration-names") || {};

export const PACKAGE_NAMES: Record<string, string> = read("wf-package-names") || {};

export const $ = (id: string) => document.getElementById(id)!;

// ── Option-driven controls ────────────────────────────────────────────────
export const TRIGGER_TYPE_LABELS: Record<string, string> = WORKFLOW_LABELS.triggerTypes;

export const KIND_LABELS: Record<string, string> = WORKFLOW_LABELS.stepKinds;

export const ENTRY_OP_LABELS: Record<string, string> = WORKFLOW_LABELS.entryOps;

export const COLLECTION_OPS = new Set(["add_to_collection", "remove_from_collection"]);

// Trash / restore also act on an asset or a resource (entity_type); every other op is entries only.
export const ITEM_OPS = new Set(["trash", "restore"]);

export const METADATA_OPS = new Set(["set_metadata", "create"]);

export const DATA_OPS = new Set(["set_data", "create"]);

export const CREATE_OPS = new Set(["create"]); // makes a new entry: no target, its type/title/status instead

export const REVIEW_OPS = new Set(["request_review"]);

export const ATTACH_OPS = new Set(["attach_asset"]);

export const TARGET_MODE_HINTS: Record<string, string> = {
  default: "Acts on the triggering item (or each item a Run-on target matches).",
  slug: "Point at one entry by slug: a literal or a template such as <code>$event.payload.entry_slug</code>.",
  id: "Point at one entry by id: <code>${person.id}</code> for each item of a Repeat, or <code>${steps.&lt;id&gt;.output.entry_id}</code> for one this run created.",
  query: "Find exactly one entry at run time. Same keys as Run-on: <code>entry_type</code>, <code>status</code>, <code>text</code>, <code>collection</code>, <code>metadata</code>. Values may be <code>${event…}</code> / <code>${steps.&lt;id&gt;.output…}</code> templates.",
};

// The action object each step row was opened with. Saving overlays the form's fields onto it, so
// anything the form can't edit (id, input, config, body, a raw-url webhook…) survives a round trip.
export const ORIGINAL_ACTION = new WeakMap<Element, any>();

export const COND_OP_LABELS: Record<string, string> = WORKFLOW_LABELS.conditionOps;

// Most-useful-first (backend returns kinds alphabetically). New steps default to the first
// available — an AI operation when AI is on, otherwise the first non-AI kind.
const KIND_ORDER = ["operation", "agent", "entry", "media", "collect", "repeat", "parallel", "fetch", "request", "schema_check", "email", "alert", "metric", "snapshot", "automation_result", "approval", "wait", "handler", "webhook", "integration", "emit_event"];

// A repeat's or a parallel branch's inner steps: a run can't park mid-loop or mid-branch, so no wait, approval, repeat or
// parallel inside (backend: NOT_INSIDE, NOT_IN_A_BRANCH); an agent step would run its AI loop once per item or branch.
export const NOT_IN_REPEAT = new Set(["wait", "approval", "repeat", "parallel", "agent"]);

export const MAX_BRANCHES = 5;

export const MAX_BRANCH_STEPS = 5;

export const orderedKinds = (): string[] => {
  const avail = OPTIONS.actionKinds || [];
  return KIND_ORDER.filter((k) => avail.includes(k)).concat(avail.filter((k: string) => !KIND_ORDER.includes(k)));
};

export const defaultKind = (): string =>
  (OPTIONS.operations || []).length ? "operation" : (orderedKinds().find((k) => k !== "operation") || orderedKinds()[0] || "operation");

export const RENDER_TEMPLATES = RENDER_TEMPLATES_JSON as Record<string, RenderTemplate>;
