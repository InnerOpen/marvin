// What the two Backups pages do in the browser: the bundle table, the key box and the import. DOM.
// Cells are built with textContent, never innerHTML: filenames and slugs come from the server.

import { type BackupFile, backupCells, backupColumns, importReport } from "./admin/backups.ts";
import { formatBytes } from "./format.ts";

/** A JSON call that throws the server's `detail` when it is refused. */
export async function requestJson<T = any>(url: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(url, { credentials: "include", ...init });
  const json = await res.json().catch(() => null); // a crash answers in plain text
  if (!res.ok) throw new Error(json?.detail || `Server error: ${res.status}`);
  return json;
}

export const failureText = (error: unknown, fallback = "Failed") => `✗ ${error instanceof Error ? error.message : fallback}`;

const whenText = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

export interface BackupTableOptions {
  workspace: boolean;
  href: (filename: string) => string;
}

export function backupRow(b: BackupFile, o: BackupTableOptions): HTMLTableRowElement {
  const tr = document.createElement("tr");
  for (const cell of backupCells(b, formatBytes, whenText, o)) {
    const td = document.createElement("td");
    td.className = cell.className;
    if (cell.link) {
      const a = document.createElement("a");
      a.href = cell.link.href;
      a.download = cell.link.download;
      a.className = "dl-link";
      a.textContent = cell.text;
      td.append(a);
    } else {
      td.textContent = cell.text;
    }
    tr.append(td);
  }
  return tr;
}

/** The table's body; the table itself is put into `holder` when the page rendered none (no backups yet). */
export function backupBody(holder: Element, o: BackupTableOptions): HTMLTableSectionElement {
  const existing = document.getElementById("backup-tbody") as HTMLTableSectionElement | null;
  if (existing) return existing;
  const table = document.createElement("table");
  table.id = "backup-table";
  table.className = "backup-table";
  const headRow = table.createTHead().insertRow();
  for (const label of backupColumns(o.workspace)) {
    const th = document.createElement("th");
    th.textContent = label;
    headRow.append(th);
  }
  const tbody = table.createTBody();
  tbody.id = "backup-tbody";
  holder.appendChild(table);
  return tbody;
}

function downloadText(text: string, filename: string): void {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
  a.download = filename;
  a.click();
  URL.revokeObjectURL(a.href);
}

/** A key box's Copy and Download buttons (`${prefix}-value`, `-copy`, `-download`). */
export function wireKeyBox(prefix: string, filename: () => string, status: HTMLElement | null): void {
  const input = document.getElementById(`${prefix}-value`) as HTMLInputElement | null;
  document.getElementById(`${prefix}-copy`)?.addEventListener("click", async () => {
    if (!input?.value) return;
    try {
      await navigator.clipboard.writeText(input.value);
      if (status) status.textContent = "✓ Copied to clipboard";
    } catch {
      input.select();
      if (status) status.textContent = "Press Ctrl+C to copy";
    }
  });
  document.getElementById(`${prefix}-download`)?.addEventListener("click", () => {
    if (input?.value) downloadText(input.value, filename());
  });
}

/**
 * The import fields (components/BundleImportFields.astro) and the Import button. `urlFor` says where the bundle goes,
 * or null while there is nowhere yet; call `sync` when that changes.
 */
export function wireBundleImport(urlFor: () => string | null): { sync: () => void } {
  const zone = document.getElementById("importDropZone");
  const button = document.getElementById("import-btn") as HTMLButtonElement | null;
  const status = document.getElementById("import-status");
  if (!zone || !button || !status) return { sync: () => {} };
  const byId = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
  const input = byId<HTMLInputElement>("import-file");
  const clear = byId<HTMLButtonElement>("importClearFile");
  let file: File | null = null;

  const sync = () => {
    button.disabled = !file || urlFor() === null;
  };

  function pick(next: File | null) {
    file = next;
    byId("importPlaceholder").style.display = next ? "none" : "";
    byId("importFileInfo").style.display = next ? "flex" : "none";
    zone!.classList.toggle("has-file", !!next);
    if (next) {
      byId("importFileName").textContent = next.name;
      byId("importFileSize").textContent = formatBytes(next.size);
      status!.textContent = "";
    } else {
      input.value = "";
    }
    sync();
  }

  zone.addEventListener("click", (e) => {
    if (e.target === clear || clear.contains(e.target as Node)) return;
    if (!zone.classList.contains("has-file")) input.click();
  });
  // A file dropped beside the zone must not navigate away to it.
  document.addEventListener("dragover", (e) => e.preventDefault());
  document.addEventListener("drop", (e) => e.preventDefault());
  zone.addEventListener("dragover", (e) => {
    e.preventDefault();
    zone.classList.add("dragover");
  });
  zone.addEventListener("dragleave", (e) => {
    if (!zone.contains(e.relatedTarget as Node)) zone.classList.remove("dragover");
  });
  zone.addEventListener("drop", (e) => {
    e.preventDefault();
    zone.classList.remove("dragover");
    const dropped = e.dataTransfer?.files[0];
    if (dropped) {
      input.files = e.dataTransfer!.files;
      pick(dropped);
    }
  });
  input.addEventListener("change", () => {
    if (input.files?.[0]) pick(input.files[0]);
  });
  clear.addEventListener("click", (e) => {
    e.stopPropagation();
    pick(null);
  });

  button.addEventListener("click", async () => {
    const url = urlFor();
    if (!file || url === null) return;
    button.disabled = true;
    button.textContent = "Importing…";
    status.textContent = "";
    try {
      const body = new FormData();
      body.append("file", file);
      const key = byId<HTMLInputElement>("import-key").value.trim();
      if (key) body.append("backup_key", key);
      const overwrite = byId<HTMLInputElement>("import-overwrite").checked;
      const json = await requestJson(`${url}${overwrite ? "?overwrite=true" : ""}`, { method: "POST", body });
      const report = importReport(json);
      status.textContent = report.text;
      if (report.ok) pick(null); // after a partial restore the bundle stays picked: fix the cause and import it again
    } catch (error) {
      status.textContent = failureText(error, "Import failed");
    } finally {
      button.textContent = "Import Bundle";
      sync();
    }
  });
  return { sync };
}
