// Three places send a person to Settings › Email to make a workspace version of a system template. The page reads what they send.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

test("the email settings page acts on the parameter its links carry", () => {
  const links = ["../pages/workspace/settings/email/[id].astro", "../../../src/marvin/services/events/connections.py"].flatMap((path) =>
    [...read(path).matchAll(/\/workspace\/settings\/email\?(\w+)=/g)].map((m) => m[1]),
  );
  const page = read("../pages/workspace/settings/email.astro");

  assert.equal(links.length, 3);
  for (const param of new Set(links)) assert.ok(page.includes(`searchParams.get('${param}')`), param);
});
