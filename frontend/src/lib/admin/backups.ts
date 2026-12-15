/**
 * Rows of Admin → Backups' bundle table (Settings → Backups has the same without the workspace) as the browser rebuilds them after a
 * create or a filter. Pure, so it is tested with node --test (backups.test.mjs); the page turns each cell
 * into DOM with textContent — a filename or workspace slug is text from the server, never markup.
 */

/** One workspace bundle, as GET /api/admin/backups lists it (and POST …/workspaces/{id} returns it). */
export type BackupFile = { filename: string; size: number; created_at: string; workspace_slug?: string | null };

/** A table cell: plain text, or the Download link. */
export type BackupCell = { className: string; text: string; link?: { href: string; download: string } };

/** The table's column headings; a workspace's own list (Settings → Backups) has no Workspace column. */
export const BACKUP_COLUMNS = ["Workspace", "Filename", "Size", "Created", ""] as const;
export const backupColumns = (workspace: boolean): readonly string[] => (workspace ? BACKUP_COLUMNS : BACKUP_COLUMNS.slice(1));

export const backupDownloadHref = (filename: string) => `/api/admin/backups/${encodeURIComponent(filename)}`;

export const workspaceDownloadHref = (filename: string) => `/api/platform/workspace/backups/${encodeURIComponent(filename)}`;

/** One bundle's cells, in the columns' order; `size` and `date` format the numbers for people. */
export function backupCells(
  b: BackupFile,
  size: (bytes: number) => string,
  date: (iso: string) => string,
  { workspace = true, href = backupDownloadHref }: { workspace?: boolean; href?: (filename: string) => string } = {},
): BackupCell[] {
  return [
    ...(workspace ? [{ className: "slug-cell", text: b.workspace_slug ?? "" }] : []),
    { className: "filename-cell", text: b.filename },
    { className: "num-cell", text: size(b.size) },
    { className: "num-cell", text: date(b.created_at) },
    { className: "action-cell", text: "Download", link: { href: href(b.filename), download: b.filename } },
  ];
}

/** What an import brought in, in words: "3 entries, 2 assets". */
export function importSummary(imported: Record<string, number> | null | undefined): string {
  const parts = Object.entries(imported ?? {}).filter(([, n]) => n > 0).map(([what, n]) => `${n} ${what}`);
  return parts.join(", ") || "nothing new";
}
