// The Backups page's "Lock backups with your own key" card: the private key made in the browser is never put in a request and does not stay on
// the page after the dialog closes, and the page shows the card only to admins.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const CARD = readFileSync(new URL("../components/BackupKeysCard.astro", import.meta.url), "utf8");
const PAGE = readFileSync(new URL("../pages/workspace/settings/backups.astro", import.meta.url), "utf8");

test("the only request body is the list of public keys", () => {
  assert.equal([...CARD.matchAll(/body:\s*([^,\n]+)/g)].length, 1);
  assert.match(CARD, /body: JSON\.stringify\(saveBody\(keys, includePlatform\)\)/);
  assert.doesNotMatch(CARD, /fetch\([^)]*made\.identity|JSON\.stringify\([^)]*identity/);
});

test("the private key is cleared when the dialog closes, and the dialog also closes on Escape", () => {
  assert.match(CARD, /privateBox\.value = "";/);
  assert.match(CARD, /dialog\.addEventListener\("cancel", closeDialog\)/);
});

test("Use this key stays off until the private key is confirmed saved", () => {
  assert.match(CARD, /id="make-key-use" class="button" disabled/);
  assert.match(CARD, /useButton\.disabled = !savedBox\.checked/);
});

test("the page shows the card to admins and lets only owners edit it", () => {
  assert.match(PAGE, /\{!adminOnly && <BackupKeysCard state=\{backupKeys\} canEdit=\{canImport\} workspaceName=\{workspaceName\} \/>\}/);
});

test("the public key is shown with a Copy button in the new-key dialog, and each listed key can be copied", () => {
  assert.match(CARD, /id="make-key-public" type="text" readonly/);
  assert.match(CARD, /id="make-key-copy-public"/);
  assert.match(CARD, /publicBox\.value = made\.recipient;/);
  assert.match(CARD, /copy\.textContent = "Copy public key";/);
  assert.match(CARD, /copyText\(copy, k\.key\)/); // the stored public key, never the private one
});

test("the private key is only ever copied from its own box", () => {
  assert.equal([...CARD.matchAll(/copyText\([^)]*privateBox/g)].length, 1);
  assert.doesNotMatch(CARD, /copyText\([^)]*made\.identity/);
});
