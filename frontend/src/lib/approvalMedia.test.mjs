// What an approval's media URL is (workflowApprovals.ts). Run with `npm test`.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, test } from "node:test";

import { isAudioUrl, isVideoUrl, mediaKind } from "./workflowApprovals.ts";

describe("isAudioUrl", () => {
  test("a recorded take is audio, whatever the case or query string", () => {
    assert.equal(isAudioUrl("https://assets.example.com/ws/cook-line.mp3"), true);
    assert.equal(isAudioUrl("https://assets.example.com/ws/Line.WAV?sig=abc#t=2"), true);
    assert.equal(isAudioUrl("/assets/ws/take.m4a"), true);
  });

  test("a picture, a missing URL or an extension in the middle is not", () => {
    assert.equal(isAudioUrl("https://assets.example.com/ws/still.png"), false);
    assert.equal(isAudioUrl("https://assets.example.com/ws/notes.mp3.txt"), false);
    assert.equal(isAudioUrl(null), false);
    assert.equal(isAudioUrl(""), false);
  });
});

describe("isVideoUrl and mediaKind", () => {
  test("a generated moving shot is video, whatever the case or query string", () => {
    assert.equal(isVideoUrl("https://assets.example.com/ws/slow-push-in.mp4"), true);
    assert.equal(isVideoUrl("/assets/ws/Shot.MOV?sig=abc"), true);
    assert.equal(mediaKind("/assets/ws/shot.m4v#t=1"), "video");
  });

  test("a recorded take (webm too) stays audio, and anything else is a picture", () => {
    assert.equal(mediaKind("/assets/ws/take.webm"), "audio");
    assert.equal(mediaKind("/assets/ws/line.mp3"), "audio");
    assert.equal(mediaKind("/assets/ws/still.png"), "image");
    assert.equal(mediaKind(null), "image");
    assert.equal(isVideoUrl("/assets/ws/notes.mp4.txt"), false);
  });
});

// The guided setup draws an approval card in three places; each must show the media by its kind, so none draws its own player.
test("every approval card of a guided setup shows its media the same way", () => {
  const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
  const page = read("../components/WizardStepGallery.astro") + read("../components/WizardStepRun.astro");

  assert.equal(page.match(/<WizardApprovalMedia url=\{c\.imageUrl\} \/>/g)?.length, page.match(/data-approval-card=\{c\.id\}/g).length);
  assert.doesNotMatch(page, /<(img|audio|video)[^>]*c\.imageUrl/);
  assert.match(read("../components/WizardApprovalMedia.astro"), /mediaKind\(url\)/);
});
