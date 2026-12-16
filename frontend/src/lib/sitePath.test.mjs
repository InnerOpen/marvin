// The one check for "is this a path on this site" (sitePath.ts), used by every redirect target. Run with `npm test`.

import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { isSitePath } from "./sitePath.ts";

describe("isSitePath", () => {
  test("accepts a path on this site, with a query and a fragment", () => {
    for (const value of ["/", "/login", "/workspace/settings?tab=persona", "/a/b?x=1&y=%2Fz#top", "/path with space", "/a%09b"]) {
      assert.equal(isSitePath(value), true, value);
    }
  });

  test("rejects anything that is not a single-slash path", () => {
    for (const value of ["", "evil", "https://evil.example", "http://evil.example/", "javascript:alert(1)", "data:text/html,x", "mailto:a@b", "?x=1", "#x"]) {
      assert.equal(isSitePath(value), false, JSON.stringify(value));
    }
    for (const value of [null, undefined, 0, {}, ["/"]]) assert.equal(isSitePath(value), false, String(value));
  });

  test("rejects the protocol-relative forms", () => {
    for (const value of ["//evil", "//evil.example/x", "///evil", "/\\evil", "/\\/evil", "/\\\\evil"]) {
      assert.equal(isSitePath(value), false, JSON.stringify(value));
    }
  });

  test("rejects a backslash anywhere (browsers read it as a slash)", () => {
    for (const value of ["/a\\b", "/a/\\evil", "/a?next=\\evil"]) assert.equal(isSitePath(value), false, JSON.stringify(value));
  });

  test("rejects control characters, which the URL parser strips or reads as a separator", () => {
    for (const value of ["/\t/evil", "/\n/evil", "/\r/evil", "/\t\\evil", "/a\tb", "/\u0000", "/\u001f/evil", "/\u007f/evil", "/\u0085/evil"]) {
      assert.equal(isSitePath(value), false, JSON.stringify(value));
    }
  });

  test("a %09 in the address is caught once the query value is decoded (the login link)", () => {
    const decoded = new URLSearchParams("return=/%09/evil").get("return");
    assert.equal(decoded, "/\t/evil");
    assert.equal(isSitePath(decoded), false);
    for (const raw of ["return=/%0a/evil", "return=/%0d/evil", "return=/%5cevil", "return=//evil", "return=/%00"]) {
      assert.equal(isSitePath(new URLSearchParams(raw).get("return")), false, raw);
    }
    // Still encoded, it is just a path on this site.
    assert.equal(isSitePath("/%2f/evil"), true);
  });

  test("whatever it accepts stays on this origin", () => {
    for (const value of ["/", "/a/b?c=d#e", "/a%2F%2Fb", "/%09/evil", "/x?next=//evil"]) {
      assert.equal(isSitePath(value), true, value);
      assert.equal(new URL(value, "https://marvin.example").origin, "https://marvin.example", value);
    }
  });
});
