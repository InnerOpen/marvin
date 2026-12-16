// The builder itself: open and close, the guided and JSON views, the advisory check, and Save.

import { createAutomation, updateAutomation, validateAutomation } from "../api/automations";
import { escapeHtml as esc } from "../html";
import { describeSaveError } from "../saveError";
import { definitionDifferences, freeSlug, parseWorkflowJson } from "../workflowJson";
import { $, workflows } from "./context";
import { loadDefinition, readDefinition } from "./definition";

export const builder = $("wf-builder");

export const guided = $("wf-guided");

const jsonEditor = $("wf-json-editor");

const statusEl = $("wf-status");

let editingId: string | null = null; // null = creating

let fromRecipe: string | null = null; // the Library recipe a new workflow was started from: recorded when it's saved

export let jsonMode = false;

let pastedSlug: string | null = null; // a slug from pasted workflow JSON; only a new workflow can use it

// A blocking problem (bad JSON, a refused save), listed under the builder.
function showError(message: string, issues: string[] = []) {
  const el = $("wf-error");
  el.innerHTML = `${esc(message)}${issues.length ? `<ul>${issues.map((i) => `<li>${esc(i)}</li>`).join("")}</ul>` : ""}`;
  el.removeAttribute("hidden");
  statusEl.textContent = "";
}

export function clearError() { $("wf-error").setAttribute("hidden", ""); }

// ── Live coherence check (advisory) ───────────────────────────────────────
let revalidateTimer: any;

export function revalidate() {
  clearTimeout(revalidateTimer);
  revalidateTimer = setTimeout(runRevalidate, 350);
}

async function runRevalidate() {
  const banner = $("wf-warnings");
  if (jsonMode) { banner.setAttribute("hidden", ""); return; }  // JSON mode: don't fight the editor
  let def: any;
  try { def = readDefinition(); } catch { banner.setAttribute("hidden", ""); return; }
  try {
    const res = await validateAutomation(def);
    const issues = res?.issues ?? [];
    if (!issues.length) { banner.setAttribute("hidden", ""); banner.innerHTML = ""; return; }
    banner.innerHTML = `<strong>Heads up:</strong><ul>${
      issues.map((i: any) => `<li>${esc(i.message)}</li>`).join("")
    }</ul><span class="warn-note">These are warnings. You can still save.</span>`;
    banner.removeAttribute("hidden");
  } catch (e) {
    // Never block the builder on the validator, but a check that did not run is not "no warnings".
    console.error("Could not check the workflow for warnings:", e);
    banner.innerHTML = `<span class="warn-note">Could not check for warnings just now. You can still save.</span>`;
    banner.removeAttribute("hidden");
  }
}

// ── Open / close the builder ──────────────────────────────────────────────
export function openBuilder(wf: any = null) {
  editingId = wf?.id ?? null;
  pastedSlug = null;
  fromRecipe = null;
  $("wf-recipe-note").setAttribute("hidden", "");
  $("wf-builder-title").textContent = wf ? `Edit: ${wf.name}` : "New workflow";
  ($("wf-name") as HTMLInputElement).value = wf?.name ?? "";
  ($("wf-enabled") as HTMLInputElement).checked = wf?.enabled ?? false;
  const def = wf?.definition ?? {};
  loadDefinition(def);
  ($("wf-json") as HTMLTextAreaElement).value = JSON.stringify(def, null, 2);
  showJsonNote("");
  // A workflow the guided builder can't show in full (a repeat step, say) opens as JSON, so Save drops nothing.
  // (A new workflow is empty: there's nothing to drop, and the builder's defaults aren't a difference.)
  let rebuilt: any = null;
  try { rebuilt = readDefinition(); } catch { /* opens as JSON */ }
  const unshown = !wf ? [] : rebuilt ? definitionDifferences(def, rebuilt) : ["(it couldn't be read)"];
  if (unshown.length) showJsonNote(`Opened as JSON: the guided builder can't show ${unshown.slice(0, 4).join(", ")}${unshown.length > 4 ? "…" : ""}.`);
  showMode(unshown.length > 0);
  statusEl.textContent = "";
  clearError();
  builder.removeAttribute("hidden");
  builder.scrollIntoView({ behavior: "smooth", block: "start" });
}

export function closeBuilder() { builder.setAttribute("hidden", ""); editingId = null; }

// Switch views, carrying the workflow across. Neither direction drops anything silently: guided → JSON
// stays put if a step's JSON field can't be read, and JSON → guided stays in JSON (or asks first) when
// the JSON is broken or holds something the builder can't show.
export function setJsonMode(on: boolean) {
  clearError();
  if (on) {
    let def: any;
    try { def = readDefinition(); } catch (e: any) { showError(e.message); return; }
    ($("wf-json") as HTMLTextAreaElement).value = JSON.stringify(def, null, 2);
    showJsonNote("");
  } else {
    const def = absorbJson();
    if (!def) return;
    loadDefinition(def);
    let rebuilt: any;
    try { rebuilt = readDefinition(); } catch (e: any) { showError(e.message); return; }
    const lost = definitionDifferences(def, rebuilt);
    if (lost.length) {
      const list = lost.slice(0, 8).join(", ") + (lost.length > 8 ? `, and ${lost.length - 8} more` : "");
      const drop = confirm(
        `The guided builder can't show everything in this JSON. Switching would change or drop: ${list}.\n\n` +
          "Switch anyway? (Cancel keeps the JSON as it is.)",
      );
      if (!drop) {
        showError("Stayed in JSON. The guided builder can't show these parts of it:", lost);
        return;
      }
    }
  }
  showMode(on);
}

function showMode(on: boolean) {
  jsonMode = on;
  guided.toggleAttribute("hidden", on);
  jsonEditor.toggleAttribute("hidden", !on);
  $("wf-json-toggle").textContent = on ? "Use guided builder" : "Edit as JSON";
}

function showJsonNote(text: string) {
  const note = $("wf-json-note");
  note.textContent = text;
  note.toggleAttribute("hidden", !text);
}

// Read the JSON view. A whole workflow document ({name, slug?, definition}) moves its name into the Name
// field and leaves only the definition in the box; `enabled` is never taken from it. Returns the
// definition, or null after showing why the JSON can't be used.
export function absorbJson(): any {
  const box = $("wf-json") as HTMLTextAreaElement;
  const parsed = parseWorkflowJson(box.value);
  if ("error" in parsed) { showError(parsed.error); return null; }  // (`in`: narrows without strictNullChecks)
  const filled: string[] = [];
  if (parsed.name) {
    ($("wf-name") as HTMLInputElement).value = parsed.name;
    filled.push(`the name “${parsed.name}”`);
  }
  // A pasted name or slug is a new workflow identity: forget the slug of anything pasted before. A slug this
  // workspace already uses (a duplicate pasted where it came from) gets the next free number, said here.
  if (parsed.name || parsed.slug) {
    pastedSlug = !editingId && parsed.slug ? freeSlug(parsed.slug, workflows.map((w) => w.slug)) : null;
  }
  if (pastedSlug && parsed.slug) {
    filled.push(pastedSlug === parsed.slug ? `the slug “${parsed.slug}”` : `the slug “${pastedSlug}” (“${parsed.slug}” is taken here)`);
  }
  const ignored = parsed.ignored.filter((key) => key !== "enabled");
  if (parsed.slug && editingId) ignored.push("slug (a saved workflow keeps its slug)");
  box.value = JSON.stringify(parsed.definition, null, 2);
  if (filled.length || parsed.ignored.length) {
    showJsonNote([
      filled.length ? `Took ${filled.join(" and ")} from the JSON.` : "",
      parsed.ignored.includes("enabled") ? "Ignored “enabled”. Tick Enabled below to turn the workflow on." : "",
      ignored.length ? `Ignored: ${ignored.join(", ")}.` : "",
    ].filter(Boolean).join(" "));
  }
  return parsed.definition;
}

// ── Save ──────────────────────────────────────────────────────────────────
export async function save() {
  clearError();
  let definition: any;
  if (jsonMode) {
    definition = absorbJson();  // first, so a pasted document's name counts
    if (!definition) return;
  } else {
    try { definition = readDefinition(); } catch (e: any) { showError(e.message); return; }
  }
  const name = ($("wf-name") as HTMLInputElement).value.trim();
  if (!name) { showError("Name is required."); return; }
  if (!definition.actions?.length) { showError("Add at least one step."); return; }

  const enabled = ($("wf-enabled") as HTMLInputElement).checked;
  statusEl.textContent = "Saving…";
  try {
    if (editingId) await updateAutomation(editingId, { name, enabled, definition });
    else {
      // Made from a Library recipe: the server records which one (and its version), so the Library shows it in use.
      const made = { name, enabled, definition, ...(pastedSlug ? { slug: pastedSlug } : {}), ...(fromRecipe ? { sourceRecipe: fromRecipe } : {}) };
      await createAutomation(made as Parameters<typeof createAutomation>[0]);
    }
    location.reload();
  } catch (e: any) {
    const { message, issues } = describeSaveError(e);
    showError(message, issues);
  }
}

/** A Library recipe handed over by its dialog (`recipe:use`), opened as a new, unsaved workflow. */
export function openFromRecipe(event: Event) {
  const { recipe, name, definition, issues } = (event as CustomEvent).detail;
  openBuilder();
  fromRecipe = recipe?.id ?? null;
  ($("wf-name") as HTMLInputElement).value = name;
  loadDefinition(definition);
  ($("wf-json") as HTMLTextAreaElement).value = JSON.stringify(definition, null, 2);
  let rebuilt: any = null;
  try { rebuilt = readDefinition(); } catch { /* opens as JSON below */ }
  if (!rebuilt || definitionDifferences(definition, rebuilt).length) showMode(true);
  showRecipeNote(recipe, issues ?? []);
  revalidate();
}

function showRecipeNote(recipe: { title: string }, issues: { message: string }[]) {
  const note = $("wf-recipe-note");
  note.className = `banner ${issues.length ? "warn" : "info"}`;
  note.innerHTML = `From the recipe <strong>${esc(recipe.title)}</strong>. Read the trigger and each step, change what you like,
    then Save. It saves switched off, and a dry run shows what it would act on before you enable it.${
      issues.length ? `<ul>${issues.map((i) => `<li>${esc(i.message)}</li>`).join("")}</ul>` : ""
    }`;
  note.removeAttribute("hidden");
}
