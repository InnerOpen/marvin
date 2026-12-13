// Data in a script block must not be able to close it. Run with `npm test`.

import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, test } from "node:test";

import { jsonScript } from "./jsonScript.ts";

const SRC = new URL("..", import.meta.url).pathname;

function astroFiles() {
  return readdirSync(SRC, { recursive: true })
    .filter((path) => path.endsWith(".astro"))
    .map((path) => ({ path, text: readFileSync(join(SRC, path), "utf8") }));
}

describe("jsonScript", () => {
  test("keeps a closing script tag in a value from closing the block, and parses back to the same data", () => {
    const value = { text: "</script><img src=x onerror=alert(1)>" };

    const written = jsonScript(value);

    assert.ok(!written.includes("<"));
    assert.deepEqual(JSON.parse(written), value);
  });

  test("no page writes unescaped data into a script block", () => {
    // A boolean cannot hold a `<`.
    const unescaped = astroFiles().flatMap(({ path, text }) =>
      [...text.matchAll(/set:html=\{JSON\.stringify\((?!canManage\))[^\n]*/g)]
        .filter(([line]) => !line.includes("\\\\u003c"))
        .map(([line]) => `${path}: ${line}`),
    );

    assert.deepEqual(unescaped, []);
  });

  test("no page replaces `<` with itself", () => {
    // In a JavaScript string "<" (one backslash) is `<`, so such a replace changes nothing.
    const noOps = astroFiles().filter(({ text }) => /replace\(\/<\/g,\s*(["'])\\u003c\1\)/.test(text));

    assert.deepEqual(noOps.map(({ path }) => path), []);
  });
});
