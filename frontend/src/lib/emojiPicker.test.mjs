// The emoji picker's list: the whole set in the keyboard's groups, each with a name to search, nothing the field would refuse, and the
// panel loads it only when it is first opened.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
const data = JSON.parse(read("./emojiData.json"));
const all = data.groups.flatMap((g) => g.emoji);

test("the list holds the whole set in nine groups, each emoji with a name to search", () => {
  assert.deepEqual(
    data.groups.map((g) => g.name),
    ["Smileys & Emotion", "People & Body", "Animals & Nature", "Food & Drink", "Travel & Places", "Activities", "Objects", "Symbols", "Flags"],
  );
  assert.ok(all.length > 1500, `${all.length} emoji`);
  for (const [glyph, name] of all) {
    assert.ok(glyph && name, JSON.stringify([glyph, name]));
  }
});

test("there are no repeats, no skin-tone variants and no skin-tone modifier characters on their own", () => {
  const glyphs = all.map(([glyph]) => glyph);
  assert.equal(new Set(glyphs).size, glyphs.length);
  assert.ok(!all.some(([, name]) => /skin tone/i.test(name)));
  assert.ok(!glyphs.some((glyph) => /[\u{1F3FB}-\u{1F3FF}]/u.test(glyph)));
});

test("common emoji are findable by the words a person would type", () => {
  const find = (word) => all.filter(([, name]) => name.toLowerCase().includes(word)).map(([glyph]) => glyph);
  assert.ok(find("heart").includes("❤️"));
  assert.ok(find("thread").includes("\u{1F9F5}"));
  assert.ok(find("flag: united kingdom").includes("\u{1F1EC}\u{1F1E7}"));
  assert.ok(find("star").includes("⭐"));
});

test("the panel loads the list on first open, searches the names, and keeps the form's Enter key from submitting", () => {
  const picker = read("../components/EmojiPicker.astro");
  assert.match(picker, /import\("@\/lib\/emojiData\.json"\)/);
  assert.match(picker, /const open = \(\) => \{[\s\S]*?void ready\(\)/);
  assert.match(picker, /words\.every\(\(w\) => lower\.includes\(w\)\)/);
  assert.match(picker, /if \(e\.key === "Enter"\) e\.preventDefault\(\)/);
  assert.match(picker, /<style is:global>/); // the options are made by script, which scoped styles do not reach
});

test("the generator names what it keeps and the file it makes carries Unicode's notice", () => {
  assert.match(data.notice, /© Unicode, Inc\./);
  assert.match(read("../../../scripts/generate_emoji_data.py"), /MAX_EMOJI_VERSION = \(15, 1\)/);
});
