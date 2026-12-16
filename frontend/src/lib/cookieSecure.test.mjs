// Whether the session cookie gets `Secure` depends on how the BROWSER reached the frontend, never on the API URL.
// Run with `npm test`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { cookieSecure } from "./cookieSecure.ts";

const req = (url, headers = {}) => new Request(url, { headers });

test("an https request is secure", () => {
  assert.equal(cookieSecure(req("https://marvin.example.com/api/auth/login")), true);
});

test("a plain http request is not (a Secure cookie over http is dropped: homelab NodePort)", () => {
  assert.equal(cookieSecure(req("http://192.168.40.50:30272/api/auth/login")), false);
});

test("x-forwarded-proto https from the TLS-terminating proxy makes an http-looking request secure", () => {
  assert.equal(cookieSecure(req("http://marvin:4322/api/auth/login", { "x-forwarded-proto": "https" })), true);
  assert.equal(cookieSecure(req("http://marvin:4322/x", { "x-forwarded-proto": "https, http" })), true);
});

test("x-forwarded-proto http does not downgrade an https request", () => {
  assert.equal(cookieSecure(req("https://marvin.example.com/x", { "x-forwarded-proto": "http" })), true);
  assert.equal(cookieSecure(req("http://marvin:4322/x", { "x-forwarded-proto": "http" })), false);
});

test("MARVIN_COOKIE_SECURE overrides in both directions", () => {
  for (const on of ["true", "1", "yes", "on", " TRUE "]) {
    assert.equal(cookieSecure(req("http://host/x"), on), true, on);
  }
  for (const off of ["false", "0", "no", "off"]) {
    assert.equal(cookieSecure(req("https://host/x", { "x-forwarded-proto": "https" }), off), false, off);
  }
});

test("an unset or blank override falls back to the request", () => {
  assert.equal(cookieSecure(req("https://host/x"), undefined), true);
  assert.equal(cookieSecure(req("https://host/x"), "  "), true);
  assert.equal(cookieSecure(req("http://host/x"), ""), false);
});

test("the API URL scheme is irrelevant: the helper does not take it", () => {
  assert.equal(cookieSecure(req("https://ui.example.com/x")), true); // internal http://backend API URL changes nothing
  assert.equal(cookieSecure(req("http://ui.example.com/x")), false); // https public API URL changes nothing
});
