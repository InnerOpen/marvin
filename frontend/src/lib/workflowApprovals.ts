// Workflow approvals (Automation → Approvals, the dashboard, an entry's banner, a guided setup's cards): the list's
// address, an entry's pending ones, how a settled one reads, what its media is and what its boxes send. Free of the
// DOM and of runtime imports so it runs under `node --test`. The other approval card, an agent asking first, is
// askApprovals.ts; deciding several at once is approvalBatch.ts.

import type { WorkflowApproval } from "./api/workflowApprovals";

// ── The list ──────────────────────────────────────────────────────────────────────────────────

/**
 * The address of the approvals list, narrowed to what a page is about (a workflow by slug, some entries, the run that asked). The server
 * applies these before its cap of 100, so a page finds its own cards however many others wait. Pure, for `node --test`.
 */

export interface ApprovalFilters {
  automation?: string;
  entryIds?: string[];
  executionId?: string;
}

/** The server takes at most this many `entry_id`s in one request. */
export const MAX_ENTRY_FILTER = 50;

export function approvalsPath(state: "pending" | "decided" = "pending", only: ApprovalFilters = {}): string {
  const params = new URLSearchParams();
  if (state === "decided") params.set("state", state);
  if (only.automation) params.set("automation", only.automation);
  for (const id of (only.entryIds ?? []).slice(0, MAX_ENTRY_FILTER)) params.append("entry_id", id);
  if (only.executionId) params.set("execution_id", only.executionId);
  const query = params.toString();
  return `/api/automations/approvals${query ? `?${query}` : ""}`;
}

// ── An entry's own ────────────────────────────────────────────────────────────────────────────

// The workflow approvals still waiting on one entry, for the banner on the entry's page. The approvals list names the entry each one
// belongs to (`entryId`), so nothing more is asked of the server: the page filters the list it already has the right to read.

export function pendingFor(approvals: readonly WorkflowApproval[], entryId: string | null | undefined): WorkflowApproval[] {
  if (!entryId) return [];
  return approvals.filter((a) => a.entryId === entryId && a.status === "pending");
}

// ── A settled one ─────────────────────────────────────────────────────────────────────────────

/**
 * The Approvals page's "Recently decided" list: how one settled approval reads. Free of the DOM and of runtime imports
 * so it runs under `node --test` (approvalHistory.test.mjs).
 */

const STATUS_WORDS: Record<string, string> = { approved: "Approved", denied: "Denied", expired: "Expired", stale: "Stale: the entry changed" };

/** "Approved: Dusk" for an approval that picked a choice, "Denied", "Expired"…; the raw status when it is one we don't know. */
export function decisionLabel(status: string, choice?: string | null): string {
  const word = STATUS_WORDS[status] ?? status;
  return choice && status === "approved" ? `${word}: ${choice}` : word;
}

/** Who and how: "Jared" for a person, "no one" for an approval that expired or went stale on its own. */
export function deciderLabel(decidedByName?: string | null): string {
  return decidedByName?.trim() || "no one";
}

/** The first line of a question, for a one-line row: the full text stays on the row's title. */
export function firstLine(message: string): string {
  return (message ?? "").split("\n")[0].trim();
}

// ── What it shows ─────────────────────────────────────────────────────────────────────────────

// An approval can show what the question is about: a picture, a sound (a recorded take) or a video (a generated moving shot).
// All arrive as the asset's URL (the step's `image`), so the page tells them apart by the file's extension, ignoring any query
// string. A .webm stays audio: that is what a recorded take is.

const AUDIO_EXTENSIONS = ["mp3", "wav", "ogg", "m4a", "aac", "flac", "webm"];
const VIDEO_EXTENSIONS = ["mp4", "m4v", "mov"];

function extensionIn(url: string | null | undefined, extensions: string[]): boolean {
  if (!url) return false;
  const path = url.split(/[?#]/)[0].toLowerCase();
  return extensions.some((ext) => path.endsWith(`.${ext}`));
}

export function isAudioUrl(url: string | null | undefined): boolean {
  return extensionIn(url, AUDIO_EXTENSIONS);
}

export function isVideoUrl(url: string | null | undefined): boolean {
  return extensionIn(url, VIDEO_EXTENSIONS);
}

/** How an approval card shows its media: a player for a sound or a video, else the picture. */
export function mediaKind(url: string | null | undefined): "audio" | "video" | "image" {
  return isVideoUrl(url) ? "video" : isAudioUrl(url) ? "audio" : "image";
}

// ── Its boxes ─────────────────────────────────────────────────────────────────────────────────

/**
 * An approval's boxes (`fields`: the prompt a paid step will send, shown so it can be changed before approving). What a
 * card sends when it is decided: only the boxes a person changed, so one left alone is sent as it was asked, byte for
 * byte. Shared by Automation → Approvals and a guided setup's cards; free of the DOM so it runs under `node --test`
 * (approvalFields.test.mjs).
 */

export interface ApprovalField {
  name: string;
  label: string;
  /** `text` (one line) or `textarea`. */
  type?: string;
  /** The text as asked: what the steps after it use unless it is changed. */
  value: string;
  maxLength?: number;
  required?: boolean;
  /** It starts from what a Redo with changes left, not from the workflow's own text. */
  carried?: boolean;
}

/** Line ends as one `\n` (a form posts `\r\n`). */
const normal = (text: string): string => text.replace(/\r\n?/g, "\n");

/** Whether `text` is the box's text as asked. A text box drops one leading line break, and a form posts `\r\n`: neither is a change. */
export function unchanged(field: ApprovalField, text: string): boolean {
  const asked = normal(field.value ?? "");
  const now = normal(text);
  return now === asked || `\n${now}` === asked;
}

/** The boxes to send: {name: text} for each one changed (`given`: what the boxes hold now). Unknown names are left out. */
export function changedFields(
  fields: readonly ApprovalField[] | null | undefined,
  given: Record<string, string>,
): Record<string, string> {
  const out: Record<string, string> = {};
  for (const field of fields ?? []) {
    const text = given[field.name];
    if (typeof text === "string" && !unchanged(field, text)) out[field.name] = normal(text);
  }
  return out;
}

/** The form field a box is posted as on a guided setup's card. */
export const fieldInputName = (name: string): string => `field.${name}`;

/** What a posted card's boxes hold, by name (`field.<name>` in the form), all of them: the server keeps a box whose text is
 *  the one it asked with as it was (a page posting a form doesn't hold the text it was drawn with). */
export function fieldsFromForm(form: Iterable<[string, unknown]>): Record<string, string> {
  const given: Record<string, string> = {};
  for (const [key, value] of form) {
    if (key.startsWith("field.") && key.length > 6 && typeof value === "string") given[key.slice(6)] = normal(value);
  }
  return given;
}

/** A choice's button text: the `redo` choice says it carries the change once a box is changed. */
export function choiceLabel(label: string, redo: string | null | undefined, changed: boolean): string {
  return changed && redo && label === redo ? `${label} with changes` : label;
}

/** How tall a box starts: its text's lines (a long line wraps at about 90 characters), between 3 and 14. */
export function boxRows(text: string): number {
  const lines = normal(text ?? "")
    .split("\n")
    .reduce((n, line) => n + Math.max(1, Math.ceil(line.length / 90)), 0);
  return Math.min(14, Math.max(3, lines));
}
