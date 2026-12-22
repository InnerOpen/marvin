import assert from "node:assert/strict";
import { test } from "node:test";
import { hostedCookieName, hostedPath, isHostedSlug, reasonFrom, secondsUntil, signInProblem } from "./hostedSite.ts";

test("only a plain slug is taken from the address", () => {
  for (const ok of ["pattern-studio", "a", "Site_2"]) assert.equal(isHostedSlug(ok), true, ok);
  for (const bad of ["", "-x", "a b", "a/b", "../x", "a;b", "a\r\nSet-Cookie: x", "x".repeat(200), null, undefined, 3])
    assert.equal(isHostedSlug(bad), false, String(bad));
});

test("a site's cookie and pages are named from its slug", () => {
  assert.equal(hostedCookieName("pattern-studio"), "marvin_site_pattern-studio");
  assert.equal(hostedPath("pattern-studio"), "/site/pattern-studio/sign-in");
  assert.equal(hostedPath("pattern-studio", "account"), "/site/pattern-studio/account");
});

test("a cookie lives as long as its session, between a second and 30 days", () => {
  const now = Date.parse("2026-12-22T12:00:00Z");
  assert.equal(secondsUntil("2026-12-22T13:00:00Z", now), 3600);
  assert.equal(secondsUntil("2026-12-22T11:00:00Z", now), 1);
  assert.equal(secondsUntil("2027-12-22T12:00:00Z", now), 60 * 60 * 24 * 30);
  assert.equal(secondsUntil(null, now), 1);
  assert.equal(secondsUntil("not a date", now), 1);
});

test("a refused sign-in is told plainly, and a lock says for how long", () => {
  assert.equal(signInProblem(401, null), "That email and password don't match.");
  assert.equal(signInProblem(429, "600"), "Too many attempts. Try again in 10 minutes.");
  assert.equal(signInProblem(429, "30"), "Too many attempts. Try again in 1 minute.");
  assert.equal(signInProblem(429, null), "Too many attempts. Try again in 1 minute.");
  assert.equal(signInProblem(404, null), "Sign-in is not available here.");
  assert.equal(signInProblem(500, null), "Something went wrong. Please try again.");
});

test("the API's reason is shown only when it is plain text", () => {
  assert.equal(reasonFrom({ detail: "That link has expired." }, "x"), "That link has expired.");
  assert.equal(reasonFrom({ detail: [{ msg: "short" }] }, "fallback"), "fallback");
  assert.equal(reasonFrom({ detail: "  " }, "fallback"), "fallback");
  assert.equal(reasonFrom(null, "fallback"), "fallback");
});
