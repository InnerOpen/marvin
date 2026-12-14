// The one HTML escaper, for every script and module that builds markup as a string.

const ENTITIES: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

/** A value as text that is safe in HTML, inside either kind of quoted attribute too; null and undefined are "". */
export const escapeHtml = (value: unknown): string => String(value ?? "").replace(/[&<>"']/g, (c) => ENTITIES[c]);
