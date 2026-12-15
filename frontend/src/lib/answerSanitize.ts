/**
 * What an Ask answer may load by itself. The answer is model output, and the model reads workspace
 * content that others can write, so it is untrusted: an image or stylesheet url in it is a request the
 * browser makes the moment the answer is shown, with whatever the url carries. Pages have no CSP, so
 * the answer renderer (`renderMarkdown` in marvin/capabilities.ts) strips every resource that would
 * load from another origin. Links (`<a href>`) stay: they need a click.
 */

/** Attributes that can pull in a resource and that no answer needs (give DOMPurify as `FORBID_ATTR`). */
export const ANSWER_FORBID_ATTR = ["style", "srcset", "poster", "background", "ping"];

/** The attributes checked against `isLocalResource`; `href` only on elements other than `<a>` (svg `image`/`use`). */
const RESOURCE_ATTRS = ["src", "href", "xlink:href"];

/** A resource the page may load on its own: the app's own origin (relative or absolute) or an inline raster image. */
export function isLocalResource(value: string, origin: string): boolean {
  let base: URL;
  try {
    base = new URL(origin);
  } catch {
    return false;
  }
  if (/^\s*data:image\/(png|jpe?g|gif|webp);/i.test(value)) return true;
  try {
    return new URL(value, base).origin === base.origin;
  } catch {
    return false;
  }
}

/** The part of a DOM element `stripRemoteResources` uses. */
export interface ResourceElement {
  tagName: string;
  getAttribute(name: string): string | null;
  removeAttribute(name: string): void;
}

/** Drop the attributes of `el` that would load something from outside the app (a DOMPurify `afterSanitizeAttributes` hook body). */
export function stripRemoteResources(el: ResourceElement, origin: string): void {
  const isAnchor = el.tagName.toLowerCase() === "a";
  for (const name of RESOURCE_ATTRS) {
    if (isAnchor && name !== "src") continue;
    const value = el.getAttribute(name);
    if (value !== null && !isLocalResource(value, origin)) el.removeAttribute(name);
  }
}
