// The admin list routes page at 50 and these screens have no pager, so each asks for every row. Run with `npm test`.

import assert from "node:assert/strict";
import { globSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../", import.meta.url));

test("no admin page reads one page of workspaces or users as if it were all of them", () => {
  const pages = globSync("pages/**/*.astro", { cwd: root });
  assert.ok(pages.length > 50);
  for (const page of pages) {
    const source = readFileSync(`${root}${page}`, "utf8");
    assert.doesNotMatch(source, /\/api\/admin\/groups["'`]\s*,\s*\{\s*\}/, `${page} lists workspaces without perPage`);
    assert.doesNotMatch(source, /adminUsers\.list\(\)/, `${page} lists users without a page size`);
  }
});
