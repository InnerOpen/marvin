// biome-ignore-all lint/suspicious/noTemplateCurlyInString: moved as written from the page's script, which Biome does not lint.
// biome-ignore-all lint/suspicious/noUselessEscapeInString: moved as written from the page's script, which Biome does not lint.
// biome-ignore-all lint/suspicious/useIterableCallbackReturn: moved as written from the page's script, which Biome does not lint.
// A step that makes or reads an image.

import { escapeHtml as esc } from "../../html";
import {
  ASPECTS,
  GRADE_PRESETS,
  MEDIA_FIELDS,
  MEDIA_OPS,
  OP_FIELDS,
  SOURCE_LABELS,
  type SourceMode,
  WATERMARK_POSITIONS,
  filledRows,
  mediaFields,
  sourceChoice,
  sourceFromChoice,
  templateRows,
} from "../../mediaStep";
import { RENDER_TEMPLATES, } from "../context";
import { kvEditor, readKv } from "../editors";
import type { StepRead } from "./types";

// "Process an image": the op picks which fields show; the picture comes from the run's asset, an earlier step's
// image, the entry's image in a role, or a named asset (lib/mediaStep.ts).
function mediaStepFields(wrap: HTMLElement, a: any) {
  const src = sourceChoice(a.source);
  const opt = (v: string, label: string, cur: unknown) => `<option value="${esc(v)}" ${String(cur ?? "") === v ? "selected" : ""}>${esc(label)}</option>`;
  const num = (k: string, label: string, hint = "") =>
    `<label class="tf a-m-field" data-field="${k}"><span>${label}${hint ? ` <span class="muted">${hint}</span>` : ""}</span><input class="input a-m-${k}" type="number" value="${esc(a[k] ?? "")}" /></label>`;
  wrap.innerHTML = `
    <select class="input a-media-op">${MEDIA_OPS.map((o) => opt(o.op, o.label, a.op ?? "resize")).join("")}</select>
    <div class="a-m-render">
      <label class="tf"><span>Template</span>
        <select class="input a-m-template">${Object.entries(RENDER_TEMPLATES).map(([slug, t]) => opt(slug, t.label, a.template ?? (a.html ? "" : "card"))).join("")}${opt("", "My own HTML…", a.html ? "" : "x")}</select></label>
      <span class="hint small a-m-template-about"></span>
      <label class="tf a-m-html-wrap"><span>HTML and CSS <span class="muted">(use {{ fields.name }} for text and {{ images.name }} as an image URL; no scripts or outside links, they're blocked)</span></span>
        <textarea class="input mono a-m-html" rows="8" spellcheck="false" placeholder="<div style=&quot;font: 60px sans-serif&quot;>{{ fields.title }}</div>">${esc(a.html ?? "")}</textarea></label>
      <div class="tf"><span>Text <span class="muted">(templates allowed, e.g. \${entry.title})</span></span><div class="a-m-fields-wrap"></div></div>
      <div class="tf"><span>Pictures <span class="muted">(\${entry.image} for the entry's main picture, role:hero, an asset id or slug, or \${steps.&lt;id&gt;.output.asset.id})</span></span><div class="a-m-images-wrap"></div></div>
    </div>
    <div class="tf a-m-source-wrap"><span>Which picture</span>
      <select class="input a-media-source">${(Object.entries(SOURCE_LABELS) as [SourceMode, string][]).map(([m, l]) => opt(m, l, src.mode)).join("")}</select>
      <input class="input a-media-source-value" value="${esc(src.value)}" /></div>
    ${num("width", "Width (px)", "(at most; never scales up)")}
    ${num("height", "Height (px)", "(at most)")}
    <label class="tf a-m-field" data-field="fit"><span>Fit</span><select class="input a-m-fit">${opt("inside", "Keep the whole picture inside the box", a.fit ?? "inside")}${opt("cover", "Fill the box exactly (trims the edges)", a.fit)}</select></label>
    <label class="tf a-m-field" data-field="aspect"><span>Shape</span><input class="input a-m-aspect" list="wf-media-aspects" placeholder="1:1, 4:5, 16:9…" value="${esc(a.aspect ?? "")}" /></label>
    <datalist id="wf-media-aspects">${ASPECTS.map((x) => `<option value="${x}"></option>`).join("")}</datalist>
    <label class="tf a-m-field" data-field="focus"><span>Centre on</span><select class="input a-m-focus">${opt("center", "The middle", a.focus ?? "center")}${opt("subject", "The subject (asks the AI model; the middle without one)", a.focus)}</select></label>
    <label class="tf a-m-field" data-field="preset"><span>Preset</span><input class="input a-m-preset" list="wf-media-presets" placeholder="warm" value="${esc(a.preset ?? "")}" /></label>
    <datalist id="wf-media-presets">${GRADE_PRESETS.map((x) => `<option value="${x}"></option>`).join("")}</datalist>
    <label class="tf a-m-field" data-field="format"><span>Format</span><select class="input a-m-format">${opt("", "Keep the picture's format (a printable template: PDF)", a.format ?? "")}${["jpeg", "png", "webp"].map((f) => opt(f, f.toUpperCase(), a.format)).join("")}${opt("pdf", "PDF (a render, printed)", a.format)}</select></label>
    ${num("quality", "Quality", "1–100, default 90 (JPEG and WebP)")}
    ${num("colors", "How many colours", "1–16, default 5")}
    <label class="tf a-m-field" data-field="ocr"><span>Scanned pages and photos</span><select class="input a-m-ocr">${opt("auto", "Read them with the AI model (one call per page)", a.ocr ?? "auto")}${opt("never", "Skip them: the PDF's own text only (free)", a.ocr)}</select></label>
    ${num("page", "From page", "default 1")}
    ${num("count", "How many pages", "1–10, default 1")}
    <label class="tf a-m-field" data-field="find"><span>Look for <span class="muted">(comma-separated: face, plate, text; blank for all)</span></span><input class="input a-m-find" value="${esc((a.find ?? []).join(", "))}" /></label>
    <label class="tf a-m-field" data-field="text"><span>Watermark text <span class="muted">(templates allowed, e.g. © \${site.url})</span></span><input class="input a-m-text" value="${esc(a.text ?? "")}" placeholder="© Your name" /></label>
    <label class="tf a-m-field" data-field="logo"><span>Logo <span class="muted">(optional: an asset id or slug; a transparent PNG works best)</span></span><input class="input a-m-logo" value="${esc(a.logo ?? "")}" /></label>
    <label class="tf a-m-field" data-field="position"><span>Where</span><select class="input a-m-position">${WATERMARK_POSITIONS.map(([v, l]) => opt(v, l, a.position ?? "bottom-right")).join("")}</select></label>
    ${num("opacity", "Opacity (%)", "1–100, default 60")}
    ${num("size", "Size (% of the picture's width)", "default 25")}
    <label class="tf a-m-field" data-field="files"><span>Files <span class="muted">(a gather step's rows, where entries bring their attached files, or assets: \${steps.&lt;id&gt;.output.rows})</span></span><input class="input a-m-files" value="${esc(typeof a.files === "string" ? a.files : "")}" /></label>
    <label class="tf a-m-field" data-field="name"><span>Archive name <span class="muted">(templates allowed)</span></span><input class="input a-m-name" value="${esc(a.name ?? "")}" /></label>
    <label class="tf a-m-field" data-field="boxes"><span>What to blur <span class="muted">(blank: the AI model finds it; or an earlier step's \${steps.&lt;id&gt;.output.regions})</span></span><input class="input a-m-boxes" value="${esc(typeof a.boxes === "string" ? a.boxes : a.boxes ? JSON.stringify(a.boxes) : "")}" /></label>
    <label class="tf a-m-attach-wrap"><span>Attach as <span class="muted">(link the new picture to the entry in this role, e.g. square; needs a run about an entry)</span></span>
      <input class="input a-m-attach" value="${esc(a.attach_as ?? "")}" /></label>
    <label class="tf a-m-attach-wrap"><span>On entry <span class="muted">(optional: an entry id or slug, e.g. \${steps.draft.output.entry_id} for one this run created; blank: the run's entry)</span></span>
      <input class="input a-m-attach-to" value="${esc(a.attach_to ?? "")}" /></label>
    <label class="tf a-m-tags-wrap"><span>Tag it <span class="muted">(comma-separated, e.g. web-sizes; find them in the library and smart collections)</span></span>
      <input class="input a-m-tags" value="${esc((a.tags ?? []).join(", "))}" /></label>
    <span class="hint small a-m-hint"></span>`;
  const tplSel = wrap.querySelector(".a-m-template") as HTMLSelectElement;
  // A template's own text and pictures as rows (what it takes, blank until filled); "My own HTML" keeps the step's.
  const fillRenderRows = () => {
    const t = RENDER_TEMPLATES[tplSel.value];
    const fieldNames = t ? Object.keys(t.fields) : [];
    const imageNames = t ? Object.keys(t.images) : [];
    const fieldsWrap = wrap.querySelector(".a-m-fields-wrap")!;
    const imagesWrap = wrap.querySelector(".a-m-images-wrap")!;
    const keep = (w: Element, from: Record<string, unknown> | undefined) => (w.querySelector(".kv-row") ? readKv(w) : from);
    fieldsWrap.replaceChildren(kvEditor(templateRows(fieldNames, keep(fieldsWrap, a.fields)), "+ Add text"));
    imagesWrap.replaceChildren(kvEditor(templateRows(imageNames, keep(imagesWrap, a.images)), "+ Add picture"));
    const star = (specs: Record<string, { required?: boolean }>) => Object.entries(specs).map(([k, v]) => (v.required ? `${k}*` : k)).join(", ");
    (wrap.querySelector(".a-m-template-about") as HTMLElement).textContent = t
      ? `${t.description} ${t.width}×${t.height} unless you set a size. Text: ${star(t.fields) || "none"}. Pictures: ${star(t.images) || "none"}. (* needed)`
      : "Your own page, screenshotted at the size you set (1080×1080 by default).";
    (wrap.querySelector(".a-m-html-wrap") as HTMLElement).hidden = !!t;
  };
  tplSel.addEventListener("change", fillRenderRows);
  fillRenderRows();
  const opSel = wrap.querySelector(".a-media-op") as HTMLSelectElement;
  const srcSel = wrap.querySelector(".a-media-source") as HTMLSelectElement;
  const srcVal = wrap.querySelector(".a-media-source-value") as HTMLInputElement;
  const sync = () => {
    const op = opSel.value;
    const makes = MEDIA_OPS.find((o) => o.op === op)?.makesImage;
    wrap.querySelectorAll<HTMLElement>(".a-m-field").forEach((el) => { el.hidden = !OP_FIELDS[op].includes(el.dataset.field!); });
    wrap.querySelectorAll<HTMLElement>(".a-m-attach-wrap").forEach((el) => (el.hidden = !makes));
    (wrap.querySelector(".a-m-tags-wrap") as HTMLElement).hidden = !makes;
    (wrap.querySelector(".a-m-hint") as HTMLElement).innerHTML = makes
      ? "Saves a new asset (the original is never changed) and reuses it when the same picture gets the same treatment again. Later steps read <code>\${steps.&lt;step id&gt;.output.asset.id}</code>; give this step an id."
      : "Reads the picture and writes nothing. Later steps (and “Only run this step when…”) read <code>\${steps.&lt;step id&gt;.output…}</code>, e.g. <code>steps.check.output.sharpness</code> is less than 60.";
    srcVal.hidden = srcSel.value === "current";
    (wrap.querySelector(".a-m-render") as HTMLElement).hidden = op !== "render";
    (wrap.querySelector(".a-m-source-wrap") as HTMLElement).hidden = op === "render" || op === "zip";
    srcVal.placeholder = srcSel.value === "step" ? "the earlier step's id, e.g. square" : srcSel.value === "role" ? "the role, e.g. hero" : "the asset's id or slug";
  };
  opSel.addEventListener("change", sync);
  srcSel.addEventListener("change", sync);
  sync();
}

export function fieldsMedia(wrap: HTMLElement, a: any) {
  mediaStepFields(wrap, a);
}

export function readMedia({ r, i, step, field, setOrDrop }: StepRead) {
  const op = field(".a-media-op")?.value || "resize";
  const values = Object.fromEntries(MEDIA_FIELDS.map((k) => [k, field(`.a-m-${k}`)?.value]));
  try {
    for (const k of MEDIA_FIELDS) delete step[k];
    Object.assign(step, { op }, mediaFields(op, values));
    if (op === "render") {
      delete step.source;
      setOrDrop("fields", filledRows(readKv(r.querySelector(".a-m-fields-wrap"))));
      setOrDrop("images", filledRows(readKv(r.querySelector(".a-m-images-wrap"))));
    } else if (op === "zip") {
      delete step.source; delete step.fields; delete step.images;
    } else {
      delete step.fields; delete step.images;
      setOrDrop("source", sourceFromChoice((field(".a-media-source")?.value || "current") as SourceMode, field(".a-media-source-value")?.value ?? ""));
    }
  } catch (e: any) {
    throw new Error(`Step ${i + 1}: ${e.message}`);
  }
  const makes = MEDIA_OPS.find((o) => o.op === op)?.makesImage;
  setOrDrop("attach_as", makes ? field(".a-m-attach")?.value.trim() : null);
  setOrDrop("attach_to", step.attach_as ? field(".a-m-attach-to")?.value.trim() : null);
  const tags = (field(".a-m-tags")?.value ?? "").split(",").map((t) => t.trim()).filter(Boolean);
  setOrDrop("tags", makes && tags.length ? tags : null);
  return step;
}
