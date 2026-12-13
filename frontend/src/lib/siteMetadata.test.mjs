// What the Site Configuration page saves for custom metadata. Run with `npm test`.

import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { siteMetadataPatch } from "./siteMetadata.ts";

const sections = { seo: {}, privacy: null, embeds: { mode: "direct" } };

describe("siteMetadataPatch", () => {
  test("keeps custom keys, splits social out and lets the sections own theirs", () => {
    const raw = JSON.stringify({ custom: 1, social: { x: "a" }, seo: { old: true }, privacy: { old: true } });
    assert.deepEqual(siteMetadataPatch(raw, { ...sections, seo: { title: "t" } }), {
      siteSocialJson: { x: "a" },
      siteMetadataJson: { custom: 1, seo: { title: "t" }, embeds: { mode: "direct" } },
    });
  });

  test("an emptied box clears the custom keys and social links", () => {
    assert.deepEqual(siteMetadataPatch("", sections), { siteSocialJson: null, siteMetadataJson: { embeds: { mode: "direct" } } });
  });

  for (const raw of ['{"custom": 1 "social": {}}', "[1, 2]", '"text"', "3"]) {
    test(`refuses ${raw} rather than saving it as nothing`, () => {
      assert.throws(() => siteMetadataPatch(raw, sections), /Custom Metadata/);
    });
  }
});
