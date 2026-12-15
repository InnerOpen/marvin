// Admin → Backups table rows (backups.ts). Run with `npm test`.
import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { BACKUP_COLUMNS, backupCells, backupColumns, backupDownloadHref, importReport, importSummary, workspaceDownloadHref } from "./backups.ts";

const size = (n) => `${n} B`;
const date = (iso) => `on ${iso}`;

describe("backupCells", () => {
  test("one cell per column, in order, with the classes the page styles", () => {
    const cells = backupCells(
      { filename: "acme-2026.zip", size: 12, created_at: "2026-10-07", workspace_slug: "acme" },
      size,
      date,
    );
    assert.equal(cells.length, BACKUP_COLUMNS.length);
    assert.deepEqual(
      cells.map((c) => [c.className, c.text]),
      [
        ["slug-cell", "acme"],
        ["filename-cell", "acme-2026.zip"],
        ["num-cell", "12 B"],
        ["num-cell", "on 2026-10-07"],
        ["action-cell", "Download"],
      ],
    );
    assert.deepEqual(cells[4].link, { href: "/api/admin/backups/acme-2026.zip", download: "acme-2026.zip" });
  });

  test("server strings stay text: markup in a filename or slug is carried as is, for textContent", () => {
    const evil = '<img src=x onerror="alert(1)">.zip';
    const cells = backupCells({ filename: evil, size: 1, created_at: "x", workspace_slug: "<b>ws</b>" }, size, date);
    assert.equal(cells[0].text, "<b>ws</b>");
    assert.equal(cells[1].text, evil);
    assert.equal(cells[4].link.download, evil);
    assert.equal(cells[4].link.href, `/api/admin/backups/${encodeURIComponent(evil)}`);
    assert.ok(!cells[4].link.href.includes("<") && !cells[4].link.href.includes('"'));
  });

  test("a bundle without a workspace slug gets an empty cell", () => {
    assert.equal(backupCells({ filename: "f.zip", size: 0, created_at: "x" }, size, date)[0].text, "");
    assert.equal(
      backupCells({ filename: "f.zip", size: 0, created_at: "x", workspace_slug: null }, size, date)[0].text,
      "",
    );
  });

  test("the download path encodes the filename", () => {
    assert.equal(backupDownloadHref("a b/c?.zip"), "/api/admin/backups/a%20b%2Fc%3F.zip");
  });
});

test("a workspace's own list has no Workspace column, and downloads from its own route", () => {
  const cells = backupCells({ filename: "a b.zip", size: 1, created_at: "x", workspace_slug: "acme" }, size, date, { workspace: false, href: workspaceDownloadHref });
  assert.equal(cells.length, backupColumns(false).length);
  assert.equal(cells[0].className, "filename-cell");
  assert.equal(cells.at(-1).link.href, "/api/platform/workspace/backups/a%20b.zip");
});

test("an import says what it brought in", () => {
  assert.equal(importSummary({ entries: 3, tags: 0, assets: 2 }), "3 entries, 2 assets");
  assert.equal(importSummary({ entries: 0 }), "nothing new");
  assert.equal(importSummary(undefined), "nothing new");
});

test("the failure count is not read as something imported", () => {
  assert.equal(importSummary({ entries: 3, errors: 2 }), "3 entries");
});

describe("importReport", () => {
  test("a clean import gets a tick", () => {
    assert.deepEqual(importReport({ imported: { entries: 3, errors: 0 }, failed: [] }), { ok: true, text: "✓ 3 entries" });
  });

  test("a failure is named, not buried under a tick", () => {
    const { ok, text } = importReport({
      imported: { secrets: 0, tags: 1, errors: 1 },
      failed: [{ kind: "secrets", item: "API_KEY", problem: "read-only" }],
    });
    assert.equal(ok, false);
    assert.match(text, /^⚠ Imported with 1 failure \(1 tags\): secrets API_KEY/);
    assert.doesNotMatch(text, /✓/);
  });

  test("a long list is cut short; an older server's bare count still warns", () => {
    const failed = Array.from({ length: 7 }, (_, i) => ({ kind: "agents", item: `a${i}` }));
    assert.match(importReport({ imported: { errors: 7 }, failed }).text, /a4, and 2 more\./);
    const bare = importReport({ imported: { entries: 2, errors: 3 } });
    assert.equal(bare.ok, false);
    assert.match(bare.text, /3 failures \(2 entries\)\./);
  });

  test("no body at all is nothing new, not a failure", () => {
    assert.deepEqual(importReport(undefined), { ok: true, text: "✓ nothing new" });
  });
});
