// What an Ask answer may load by itself (answerSanitize.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { ANSWER_FORBID_ATTR, isLocalResource, stripRemoteResources } from "./answerSanitize.ts";

const ORIGIN = "https://app.example.test";

/** A stand-in for a DOM element: just the attributes. */
const el = (tagName, attrs) => {
  const a = new Map(Object.entries(attrs));
  return {
    tagName,
    getAttribute: (n) => (a.has(n) ? a.get(n) : null),
    removeAttribute: (n) => void a.delete(n),
    attrs: a,
  };
};

describe("isLocalResource", () => {
  test("the app's own paths and origin load", () => {
    for (const ok of ["/api/assets/1/file", "pic.png", "./pic.png", `${ORIGIN}/a.png`, "data:image/png;base64,AAAA"])
      assert.equal(isLocalResource(ok, ORIGIN), true, ok);
  });

  test("another origin does not, however it is written", () => {
    for (const bad of [
      "https://evil.example/?d=secret",
      "http://app.example.test/a.png", // other scheme = other origin
      "//evil.example/a.png",
      "/\\evil.example/a.png",
      "\t//evil.example/a.png",
      "https://app.example.test.evil.example/a.png",
      "https://app.example.test@evil.example/a.png",
      "data:image/svg+xml,<svg/>",
      "data:text/html,x",
      "javascript:alert(1)",
      "blob:https://evil.example/x",
    ])
      assert.equal(isLocalResource(bad, ORIGIN), false, bad);
  });

  test("an unusable origin allows nothing", () => {
    assert.equal(isLocalResource("/a.png", ""), false);
  });
});

describe("stripRemoteResources", () => {
  test("a remote image loses its src; a local one keeps it", () => {
    const remote = el("IMG", { src: "https://evil.example/?d=secret", alt: "x" });
    stripRemoteResources(remote, ORIGIN);
    assert.equal(remote.attrs.has("src"), false);
    assert.equal(remote.attrs.get("alt"), "x");

    const local = el("IMG", { src: "/api/assets/1/file" });
    stripRemoteResources(local, ORIGIN);
    assert.equal(local.attrs.get("src"), "/api/assets/1/file");
  });

  test("svg image/use hrefs are checked, anchors are links and stay", () => {
    const svgImage = el("image", { href: "https://evil.example/x", "xlink:href": "https://evil.example/y" });
    stripRemoteResources(svgImage, ORIGIN);
    assert.equal(svgImage.attrs.size, 0);

    const link = el("A", { href: "https://example.org/page" });
    stripRemoteResources(link, ORIGIN);
    assert.equal(link.attrs.get("href"), "https://example.org/page");
  });

  test("an element with nothing to load is untouched", () => {
    const p = el("P", { class: "x" });
    stripRemoteResources(p, ORIGIN);
    assert.equal(p.attrs.size, 1);
  });
});

test("attributes that can load a url and that no answer needs are forbidden outright", () => {
  for (const name of ["style", "srcset", "poster", "background"]) assert.ok(ANSWER_FORBID_ATTR.includes(name), name);
});
