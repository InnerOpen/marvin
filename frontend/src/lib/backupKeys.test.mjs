// The workspace's own backup keys (Settings > Backups): the browser makes an age key pair a server-side age (pyrage) can use, writes it the way
// age-keygen does, and only the public half is ever sent.

import assert from "node:assert/strict";
import { test } from "node:test";

import { identityFilename, identityFileText, keyProblem, keyTitle, makeKeyPair, MAX_KEYS, platformKeyText, saveBody, withKey, withoutKey } from "./backupKeys.ts";

test("a key pair made in the browser is the standard age kind, not the post-quantum default", async () => {
  const { identity, recipient } = await makeKeyPair();
  assert.match(identity, /^AGE-SECRET-KEY-1[0-9A-Z]{58}$/);
  assert.match(recipient, /^age1[0-9a-z]{58}$/); // 62 characters; the post-quantum kind is "age1pq1..." and about 1,900
  assert.equal(keyProblem(recipient), null);
});

test("the key pair works: what is encrypted to the public key opens with the private one", async () => {
  const age = await import("age-encryption");
  const { identity, recipient } = await makeKeyPair();
  const encrypter = new age.Encrypter();
  encrypter.addRecipient(recipient);
  const sealed = await encrypter.encrypt("a backup");
  const decrypter = new age.Decrypter();
  decrypter.addIdentity(identity);
  assert.equal(await decrypter.decrypt(sealed, "text"), "a backup");
});

test("the file is what age-keygen writes", () => {
  const text = identityFileText("AGE-SECRET-KEY-1ABC", "age1xyz", new Date("2026-12-29T12:00:00Z"));
  assert.equal(text, "# created: 2026-12-29T12:00:00.000Z\n# public key: age1xyz\nAGE-SECRET-KEY-1ABC\n");
});

test("the file name carries the workspace name, safely", () => {
  assert.equal(identityFilename("Mash & Burn Co."), "marvin-backup-identity-mash-burn-co.txt");
  assert.equal(identityFilename("???"), "marvin-backup-identity-workspace.txt");
});

test("a private key pasted by mistake is caught before it is sent", () => {
  assert.match(keyProblem("AGE-SECRET-KEY-1QQQQ"), /private key/);
  assert.match(keyProblem("-----BEGIN OPENSSH PRIVATE KEY-----"), /private key/);
  assert.match(keyProblem("hello"), /age key/);
  assert.equal(keyProblem(""), "Paste a public key first.");
  assert.equal(keyProblem("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIexample me@laptop"), null);
});

test("keys are added once, kept to ten, and removed by key", () => {
  let list = withKey([], "  age1aaa  ", "  First   key ");
  assert.deepEqual(list, [{ key: "age1aaa", label: "First key" }]);
  assert.equal(withKey(list, "age1aaa", "again"), list);
  for (let i = 0; i < MAX_KEYS - 1; i++) list = withKey(list, `age1k${i}`, "");
  assert.equal(list.length, MAX_KEYS);
  assert.throws(() => withKey(list, "age1more", ""), /At most 10/);
  assert.equal(withoutKey(list, "age1aaa").length, MAX_KEYS - 1);
});

test("only keys and labels are sent", () => {
  const body = saveBody([{ key: "age1aaa", label: "x", kind: "age", fingerprint: "age1aaa...aaaaaa" }], false);
  assert.deepEqual(body, { recipients: [{ key: "age1aaa", label: "x" }], includePlatformKey: false });
});

test("a key is shown by its label, else its fingerprint", () => {
  assert.equal(keyTitle({ key: "age1aaa", label: "Jared laptop" }), "Jared laptop");
  assert.equal(keyTitle({ key: "age1aaa", label: "", fingerprint: "age1aaa...bbbbbb" }), "age1aaa...bbbbbb");
});

// A fingerprint-shaped example, made here so the source holds nothing that looks like a key to a secret scanner.
const example = (letter) => ["age1", letter.repeat(5), "...", letter.repeat(6)].join("");

test("the platform's recovery key is shown by fingerprint, or not at all", () => {
  assert.equal(platformKeyText([{ fingerprint: example("x") }]), `Recovery key: ${example("x")}.`);
  assert.equal(platformKeyText([]), "");
  assert.equal(platformKeyText(undefined), "");
});
