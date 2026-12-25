import assert from "node:assert/strict";
import { test } from "node:test";
import { referenceFilter, ownSort, approvalsOf, buttonHref, cardActionShown, fileButtonNote, fileButtonOff, fileWays, naturalByTitle, highlightOf, referenceMarks, referencingSpec, measuredSeconds, prefillOf, numberedTitle, shownLines, blocker, cardAudio, cardPicture, cardVideo, fieldRole, galleryAccept, titleFor, generateAsRun, inputKeys, isDone, keysAfter, missingForNewRow, runInputs, sameValue, withoutLater, chooseSpec, searchOf, currentStep, hasValue, holds, listSpec, nextStep, opensMore, passes, previousStep, readCtx, shownSteps, stepHref, substitute, suppliedData, withoutEmpty, subtitleOf, LIST_SEP, MAX_PICKS, assetSpec, entryTypeOf, joinList, listKeys, listOf, listStepOf, mergePicks, pickedLine, picksAssets, picksProblem, pictureFieldOf, skipTo, templateOptions, withoutFrom, addFormFields, workingOf, workingChanged, WORKING_LINE } from "./wizard.ts";

const def = {
  title: "Narrate",
  steps: [
    { id: "world", kind: "choose", title: "World", as: "world", entry_type: "world" },
    { id: "series", kind: "choose", title: "Series", as: "series", entry_type: "series", optional: true, scope: { world: "${world}" } },
    { id: "story", kind: "choose", title: "Story", as: "story", entry_type: "story", scope: { world: "${world}", series: "${series}" }, create: { data: { world: "${world}", series: "${series}", status: "draft" } } },
    { id: "how", kind: "option", title: "Start", as: "input", options: [] },
    { id: "script", kind: "upload", title: "Script", entry: "story", when: { ctx: "input", op: "eq", value: "script" } },
    { id: "cast", kind: "list", title: "Cast", entry_type: "cast-member", parent_field: "story", parent: "story" },
  ],
};

test("the context is the address's choices, never the step", () => {
  const ctx = readCtx(new URLSearchParams("step=story&world=w1&Bad=x&series=&story=%20s1%20"));
  assert.deepEqual(ctx, { world: "w1", story: "s1" });
});

test("a step that works on an entry waits until it is chosen, and a when hides a branch", () => {
  assert.deepEqual(shownSteps(def, {}).map((s) => s.id), ["world", "series", "story", "how"]);
  const ctx = { world: "w", story: "s", input: "script" };
  assert.deepEqual(shownSteps(def, ctx).map((s) => s.id), ["world", "series", "story", "how", "script", "cast"]);
  assert.deepEqual(shownSteps(def, { ...ctx, input: "beats" }).map((s) => s.id), ["world", "series", "story", "how", "cast"]);
});

test("next, previous and current follow what is shown", () => {
  const ctx = { world: "w", story: "s" };
  assert.equal(nextStep(def, ctx, "how")?.id, "cast");
  assert.equal(previousStep(def, ctx, "cast")?.id, "how");
  assert.equal(nextStep(def, ctx, "cast"), null);
  assert.equal(previousStep(def, ctx, "world"), null);
  assert.equal(currentStep(def, ctx, "nowhere")?.id, "world");
  assert.equal(currentStep(def, ctx, "series")?.id, "series");
});

test("when ops", () => {
  assert.equal(holds(undefined, {}), true);
  assert.equal(holds({ ctx: "a", op: "set" }, { a: "x" }), true);
  assert.equal(holds({ ctx: "a", op: "unset" }, { a: "x" }), false);
  assert.equal(holds({ ctx: "a", op: "eq", value: "x" }, { a: "x" }), true);
  assert.equal(holds({ ctx: "a", op: "neq", value: "x" }, {}), true);
});

test("substitute fills choices in and an unmade choice comes out empty", () => {
  assert.deepEqual(substitute({ a: ["${w}", "x"], b: "n-${missing}" }, { w: "world-1" }), { a: ["world-1", "x"], b: "n-" });
  assert.deepEqual(withoutEmpty({ a: "", b: "x", c: null }), { b: "x" });
});

test("a choose narrows by what was chosen before and a skipped choice narrows nothing", () => {
  const story = def.steps[2];
  assert.deepEqual(chooseSpec(story, { world: "w", series: "se" }), { entry_type: "story", fields: { world: "w", series: "se" } });
  assert.deepEqual(chooseSpec(story, { world: "w" }), { entry_type: "story", fields: { world: "w" } });
});

test("a choose's search goes to the entries query, which looks through every entry and not only the few hundred listed", () => {
  const story = def.steps[2];
  assert.deepEqual(chooseSpec(story, { world: "w" }, "old voice"), { entry_type: "story", fields: { world: "w" }, query: "old voice" });
  assert.deepEqual(chooseSpec(story, { world: "w" }, ""), { entry_type: "story", fields: { world: "w" } }); // nothing typed: the whole list
});

test("the search typed on a pick list is read from the address, spaces folded and cut at 100 characters", () => {
  assert.equal(searchOf(new URLSearchParams("q=%20%20warm%20%20%20voice%20")), "warm voice");
  assert.equal(searchOf(new URLSearchParams("step=pick")), "");
  assert.equal(searchOf(new URLSearchParams({ q: "x".repeat(150) })).length, 100);
});

test("a step supplies the parent's slug and its own create data, so a form need not ask for them", () => {
  const troupe = { id: "troupe", kind: "gallery", title: "Troupe", entry_type: "actor", parent: "world", parent_field: "world", add: { fields: ["build"] } };
  assert.deepEqual(suppliedData(troupe, { world: "w" }), { world: "w" });
  assert.deepEqual(suppliedData(troupe, {}), {}, "no world chosen yet: nothing is supplied");
  assert.deepEqual(suppliedData(def.steps[2], { world: "w" }), { world: "w", status: "draft" }, "a choose's create data, skipped choices left out");
  const cast = { ...def.steps[5], create_data: { presence: "${presence}" } };
  assert.deepEqual(suppliedData(cast, { story: "s", presence: "on" }), { presence: "on", story: "s" });
});

test("a list asks for the children of the parent", () => {
  assert.deepEqual(listSpec(def.steps[5], { story: "s" }), { entry_type: "cast-member", fields: { story: "s" } });
});

test("review comparisons", () => {
  assert.equal(passes("gte", 1, 1), true);
  assert.equal(passes("gt", 1, 1), false);
  assert.equal(passes("eq", 0, 0), true);
  assert.equal(passes("lt", 0, 1), true);
  assert.equal(passes("lte", 2, 1), false);
});

test("a step's address keeps the choices", () => {
  assert.equal(stepHref("narrate", { world: "w" }, "story", { story: "s 1" }), "/workspace/setups/narrate?step=story&world=w&story=s+1");
});

test("an upload only warns where there is something to replace", () => {
  assert.equal(hasValue(""), false);
  assert.equal(hasValue("  \n"), false);
  assert.equal(hasValue(null), false);
  assert.equal(hasValue([]), false);
  assert.equal(hasValue("INT. BOAT - DAY"), true);
  assert.equal(hasValue(["a"]), true);
  assert.equal(hasValue("0f1e"), true);
});

test("a step waits for the answers before it, so a list is never shown with nothing chosen to narrow it", () => {
  assert.equal(blocker(def, {}, "world"), null);
  assert.equal(blocker(def, {}, "series")?.id, "world");
  assert.equal(blocker(def, { world: "w" }, "series"), null); // series is optional: it never blocks
  assert.equal(blocker(def, { world: "w" }, "cast")?.id, "story");
  assert.equal(blocker(def, { world: "w", story: "s" }, "cast")?.id, "how");
  assert.equal(currentStep(def, {}, "story")?.id, "world");
  assert.equal(currentStep(def, { world: "w" }, "story")?.id, "story");
});

test("a run step hands the workflow the choices, and the notice is not a choice", () => {
  const step = { id: "cut", kind: "run", title: "Cut", workflow: "screenplay-import-beats", inputs: { story: "${story}", mode: "refresh", sheet: "${nope}" } };
  assert.deepEqual(runInputs(step, { story: "s1" }), { story: "s1", mode: "refresh" });
  assert.deepEqual(readCtx(new URLSearchParams("step=cut&story=s1&notice=Started")), { story: "s1" });
});

test("a new row left empty is no row, but one begun or asked for needs its name and required columns", () => {
  const required = [{ key: "cast_id", label: "Cast id" }];
  assert.deepEqual(missingForNewRow("", { cast_id: null, role: null }, required, false), []);
  assert.deepEqual(missingForNewRow("", { cast_id: null }, required, true).map((m) => m.label), ["Name", "Cast id"]);
  assert.deepEqual(missingForNewRow("Old cook", { cast_id: null }, required, false).map((m) => m.key), ["cast_id"]);
  assert.deepEqual(missingForNewRow("", { cast_id: "old-cook" }, required, false).map((m) => m.key), ["title"]);
  assert.deepEqual(missingForNewRow("Old cook", { cast_id: "old-cook" }, required, true), []);
  assert.deepEqual(missingForNewRow("", { presence: false }, required, false), []);
});

test("a run step's approvals are the ones its workflow raised about the entries it was given", () => {
  const step = { id: "cut", kind: "run", title: "Cut", workflow: "cut-it", inputs: { story: "${story}", mode: "add", world: "${world}" } };
  assert.deepEqual(inputKeys(step), ["story", "world"]);
  const cards = [
    { id: "a", automationSlug: "cut-it", entryId: "s1", message: "m", status: "pending" },
    { id: "b", automationSlug: "cut-it", entryId: "other", message: "m", status: "pending" },
    { id: "c", automationSlug: "else", entryId: "s1", message: "m", status: "pending" },
    { id: "d", automationSlug: "cut-it", entryId: null, message: "m", status: "pending" },
  ];
  assert.deepEqual(approvalsOf(cards, "cut-it", ["s1"]).map((c) => c.id), ["a", "d"]);
  assert.deepEqual(approvalsOf(cards, "cut-it", []).map((c) => c.id), ["d"]); // no entry given: only the cards about no entry, never all
});

test("a changed choice drops what later steps chose", () => {
  assert.deepEqual(keysAfter(def, "world"), ["series", "story", "input"]);
  assert.deepEqual(withoutLater(def, { world: "w2", series: "se", story: "s", input: "script" }, "world"), { world: "w2" });
  assert.deepEqual(withoutLater(def, { world: "w", story: "s", input: "script" }, "story"), { world: "w", story: "s" });
});

test("nothing, an empty string and null read the same; anything else compares by value", () => {
  assert.equal(sameValue("", null), true);
  assert.equal(sameValue(undefined, ""), true);
  assert.equal(sameValue("a", "a"), true);
  assert.equal(sameValue("a", ""), false);
  assert.equal(sameValue(0, null), false);
});

test("a step shows done when the data says so: a choice or option that is set", () => {
  assert.equal(isDone(def.steps[0], { world: "w" }), true);
  assert.equal(isDone(def.steps[0], {}), false);
  assert.equal(isDone(def.steps[3], { input: "script" }), true);
  assert.equal(isDone(def.steps[5], { story: "s" }), false); // a list has no mark of its own
});

test("a card's picture (and sound) is the asset in that field's role, and generate is a run step with the prompt as a choice", () => {
  const assets = [
    { role: "age_view", publicUrl: "https://x/young.png", mimeType: "image/png" },
    { role: "general_view", publicUrl: "https://x/now.png", mimeType: "image/png" },
    { role: "voice_sample", publicUrl: "https://x/v.mp3", mimeType: "audio/mpeg" },
  ];
  assert.equal(cardPicture(assets, "general_view"), "https://x/now.png");
  assert.equal(cardPicture(assets, "voice_sample"), null);
  assert.equal(cardPicture(undefined, "general_view"), null);
  assert.equal(cardAudio(assets, "voice_sample"), "https://x/v.mp3");
  assert.equal(cardAudio(assets, "general_view"), null); // a picture is not a sound
  assert.equal(cardAudio(assets, undefined), null);
  assert.equal(cardAudio(undefined, "voice_sample"), null);
  assert.equal(galleryAccept({ upload: { field: "sample", accept: "audio/*" } }), "audio/*");
  const fields = [{ key: "sample", accept: "audio/*" }, { key: "photo" }];
  assert.equal(galleryAccept({ upload: { field: "sample" } }, fields), "audio/*"); // the field says it, so the step need not
  assert.equal(galleryAccept({ upload: { field: "sample", accept: "video/*" } }, fields), "video/*"); // the step may say otherwise
  assert.equal(galleryAccept({ upload: { field: "photo" } }, fields), "image/*"); // a field that says nothing: a picture, as before
  assert.equal(galleryAccept({ upload: { field: "nope" } }, fields), "image/*");
  assert.equal(galleryAccept({ upload: { field: "general_view" } }), "image/*"); // a picture unless it says otherwise
  const step = { id: "troupe", kind: "gallery", title: "T", entry_type: "actor", generate: { workflow: "make-actor", inputs: { world: "${world}", brief: "${brief}" }, button: "Make one", prompt: { name: "brief", label: "Who" } } };
  const { run, extra } = generateAsRun(step, "a tall sailor");
  assert.equal(run.kind, "run");
  assert.equal(run.workflow, "make-actor");
  assert.deepEqual(extra, { brief: "a tall sailor" });
  assert.deepEqual(listSpec({ id: "g", kind: "gallery", title: "G", entry_type: "actor" }, {}), { entry_type: "actor" });
});

test("a field's file is attached under its role when its type names one, else under its key", () => {
  const type = { schemaJson: { fields: [{ key: "image", type: "asset", role: "featured" }, { key: "general_view", type: "asset" }] } };
  assert.equal(fieldRole(type, "image"), "featured");
  assert.equal(fieldRole(type, "general_view"), "general_view");
  assert.equal(fieldRole(type, "missing"), "missing");
  assert.equal(fieldRole(null, "image"), "image");
  assert.equal(fieldRole(type, undefined), undefined);
  const assets = [{ role: "featured", publicUrl: "https://x/art.jpg", mimeType: "image/jpeg" }];
  assert.equal(cardPicture(assets, fieldRole(type, "image")), "https://x/art.jpg");
});

test("a new entry is named for what was typed, else for the file", () => {
  assert.equal(titleFor("  Weightless Hour ", "IMG_1.jpg"), "Weightless Hour");
  assert.equal(titleFor("", "weightless-hour_2.JPG"), "weightless hour 2");
  assert.equal(titleFor("", ""), "");
});

test("a setup's button opens it on the entry, carrying what the entry's fields hold, on the step it names", () => {
  const button = { entryType: "speech-line", label: "Takes", key: "line", step: "takes", also: { story: "story", world: "missing" } };
  const entry = { slug: "granny-advice-line-01-1", dataJson: { story: "granny-advice", text: "People say" } };
  const url = new URL(buttonHref("takes-of-a-line", button, entry), "http://x");
  assert.equal(url.pathname, "/workspace/setups/takes-of-a-line");
  assert.deepEqual(Object.fromEntries(url.searchParams), { step: "takes", line: "granny-advice-line-01-1", story: "granny-advice" });
  // no step: the setup opens on its first unanswered step; an empty field carries nothing
  const bare = new URL(buttonHref("x", { entryType: "a", label: "L", key: "k" }, { slug: "s", dataJson: null }), "http://x");
  assert.deepEqual(Object.fromEntries(bare.searchParams), { k: "s" });
});

test("a gallery names what it makes after its parent, the noun and the next number", () => {
  assert.equal(numberedTitle("01 Granny: People say…", "take", 0), "01 Granny: People say… · take 1");
  assert.equal(numberedTitle("  ", "take", 2), "Untitled · take 3");
});

test("a show card reads out the wanted fields that have a value, with the type's own labels", () => {
  const schema = { fields: [{ key: "text", label: "Text" }, { key: "direction", label: "Direction" }, { key: "speaker" }] };
  const data = { text: " People say. ", direction: "", speaker: "granny", status: "draft", n: 3 };
  assert.deepEqual(shownLines(data, schema, ["speaker", "text", "direction", "n", "missing"]), [
    { key: "speaker", label: "speaker", value: "granny" },
    { key: "text", label: "Text", value: "People say." },
    { key: "n", label: "n", value: "3" },
  ]);
  assert.deepEqual(shownLines(null, null, ["text"]), []);
});

test("a highlight marks the card whose field has the wanted value", () => {
  const step = { highlight: { field: "status", value: "in_use", label: "In use" } };
  assert.equal(highlightOf(step, { status: "in_use" }), "In use");
  assert.equal(highlightOf(step, { status: "recorded" }), null);
  assert.equal(highlightOf({}, { status: "in_use" }), null);
});

test("a highlight by reference marks the cards another type points at, and only when its scope is chosen", () => {
  const step = { highlight: { referenced_by: { entry_type: "cast-member", field: "actor", scope: { story: "${story}" } }, label: "Cast as", label_field: "role" } };
  assert.deepEqual(referencingSpec(step, { story: "tin-soldier" }), { entry_type: "cast-member", fields: { story: "tin-soldier" } });
  assert.equal(referencingSpec(step, {}), null); // no story chosen: nobody is marked, not everyone cast anywhere
  assert.equal(referencingSpec({ highlight: { field: "status", value: "x", label: "X" } }, {}), null);
  const marks = referenceMarks(step, [
    { dataJson: { actor: "ada", role: "Granny" } },
    { dataJson: { actor: "ada", role: "Old Granny" } },
    { dataJson: { actor: "ada", role: "Granny" } },
    { dataJson: { actor: "bo", role: "" } },
    { dataJson: { actor: "", role: "Wolf" } },
  ]);
  assert.equal(marks.get("ada"), "Cast as Granny, Old Granny");
  assert.equal(marks.get("bo"), "Cast as");
  assert.equal(marks.size, 2);
  assert.equal(highlightOf(step, { status: "in_use" }), null); // the field-value highlight never fires for one by reference
});

test("measured seconds are a real positive length, rounded to the millisecond", () => {
  assert.equal(measuredSeconds("2.6944"), 2.694);
  for (const bad of ["", "0", "-1", "abc", "Infinity", "99999", undefined, null]) assert.equal(measuredSeconds(bad), null);
});

test("an add form starts from the chosen entries' own values", () => {
  const entries = { line: { dataJson: { text: "People say.", direction: "tired", speed: 0.9, model: "", empty: null } } };
  const add = { prefill: { spoken: "line.text", direction: "line.direction", speed: "line.speed", model: "line.model", gone: "nobody.text" } };
  assert.deepEqual(prefillOf(add, entries), { spoken: "People say.", direction: "tired", speed: "0.9" });
  assert.deepEqual(prefillOf(undefined, entries), {});
  // the first of several that has a value
  const fallback = { prefill: { spoken: "line.delivery_text|line.text" } };
  assert.deepEqual(prefillOf(fallback, { line: { dataJson: { delivery_text: "[sighs] People say.", text: "People say." } } }), { spoken: "[sighs] People say." });
  assert.deepEqual(prefillOf(fallback, { line: { dataJson: { delivery_text: " ", text: "People say." } } }), { spoken: "People say." });
});

test("a long list of numbered entries runs from the lowest to the highest", () => {
  const rows = ["10 Cook: Soup", "2 Cook: Salt", "02 Granny: Hi", "1 Cook: Hello", "b", "A"].map((title) => ({ title }));
  assert.deepEqual(naturalByTitle(rows).map((r) => r.title), ["1 Cook: Hello", "2 Cook: Salt", "02 Granny: Hi", "10 Cook: Soup", "A", "b"]);
  assert.deepEqual(naturalByTitle([{ title: null }, { title: "a" }]).map((r) => r.title ?? ""), ["", "a"]);
});

test("a card action shows on the cards its when allows", () => {
  const use = { label: "Use this one", set: { status: "in_use" }, when: { field: "status", op: "neq", value: "in_use" } };
  assert.equal(cardActionShown(use, { status: "recorded" }), true);
  assert.equal(cardActionShown(use, { status: "in_use" }), false);
  assert.equal(cardActionShown(use, {}), true);
  const retry = { label: "Try again", set: { status: "queued" }, when: { field: "status", op: "eq", value: "draft" } };
  assert.equal(cardActionShown(retry, { status: "draft" }), true);
  assert.equal(cardActionShown(retry, { status: "recorded" }), false);
  assert.equal(cardActionShown({ label: "x", set: { a: 1 } }, null), true);
});

test("an optional option never blocks the steps after it, and a plain one still does", () => {
  const pick = (optional) => ({ steps: [{ id: "how", kind: "option", title: "How", as: "input", options: [{ value: "a", label: "A" }, { value: "b", label: "B" }], ...(optional ? { optional: true } : {}) }, { id: "next", kind: "list", title: "Next", entry_type: "beat" }] });
  assert.equal(blocker(pick(true), {}, "next"), null);
  assert.equal(blocker(pick(false), {}, "next")?.id, "how");
  assert.equal(blocker(pick(false), { input: "a" }, "next"), null);
});

test("a step's subtitle is one field or up to three joined, with empty ones left out and each cut at the limit", () => {
  const line = { text: "There was a channel through the Devil's Shoals. Wide enough for a ship.", status: "draft", empty: "" };
  assert.equal(subtitleOf("status", line), "draft");
  assert.equal(subtitleOf(["text", "status"], line, 200), "There was a channel through the Devil's Shoals. Wide enough for a ship. · draft");
  assert.equal(subtitleOf(["empty", "status"], line), "draft"); // nothing in it, so nothing shown
  assert.equal(subtitleOf(["text"], line, 20), "There was a channel…"); // cut, not mid-word with a stray mark
  assert.equal(subtitleOf(["a", "b", "c", "text"], { a: "1", b: "2", c: "3", text: "4" }), "1 · 2 · 3"); // three at most
  for (const none of [undefined, null, "", [], 5]) assert.equal(subtitleOf(none, line), "");
  assert.equal(subtitleOf("status", null), "");
});

test("a file box says how it can be filled: the assets only where the step offers them, a recording only for a sound", () => {
  assert.equal(fileWays(true, true), "Choose, upload or record");
  assert.equal(fileWays(false, true), "Upload or record");
  assert.equal(fileWays(true, false), "Choose or upload");
  assert.equal(fileWays(false, false), "Upload");
});

test("a save button that needs the file is off until there is one, and one that must have none goes off once there is", () => {
  assert.equal(fileButtonOff("required", false), true);
  assert.equal(fileButtonOff("required", true), false);
  assert.equal(fileButtonOff("none", false), false);
  assert.equal(fileButtonOff("none", true), true);
  assert.equal(fileButtonOff(undefined, false), false);
  assert.equal(fileButtonOff(undefined, true), false);
});

test("the add form says why a save button is off", () => {
  const buttons = [{ label: "Use my own sound", needs: "required" }, { label: "Have it made", needs: "none" }, { label: "Save for later" }];
  assert.equal(fileButtonNote(buttons, false, "sound", "Choose, upload or record"), "Choose, upload or record a sound to use “Use my own sound”.");
  assert.equal(fileButtonNote(buttons, true, "sound", "Choose, upload or record"), "A sound is chosen. Remove it to use “Have it made”.");
  assert.equal(fileButtonNote([{ label: "Add" }], false, "sound", "Upload"), "");
});

// --- a multi-select step: the picks as one value in the address ---------------------------------------------------------------------

const many = {
  title: "Add artwork from pictures",
  steps: [
    { id: "world", kind: "choose", title: "World", as: "world", entry_type: "world" },
    { id: "pictures", kind: "choose", title: "Pictures", as: "pictures", multiple: true, assets: { asset_type: "image", unused: true, collection: "${world}", nope: "x" } },
    { id: "troupe", kind: "choose", title: "Troupe", as: "shortlist", multiple: true, optional: true, entry_type: "actor", scope: { world: "${world}" } },
    { id: "make", kind: "run", title: "Make", workflow: "make", inputs: { pictures: "${pictures}", world: "${world}" } },
  ],
};

test("a list of picks is one comma-separated value: in order, each once, only slugs and ids", () => {
  assert.equal(LIST_SEP, ",");
  assert.deepEqual(listOf(" nell, granny ,,nell,the-young-man"), ["nell", "granny", "the-young-man"]);
  assert.deepEqual(listOf("6f1c2e1a-0b5d-4f7e-9c3a-2d4e5f6a7b8c,a b,<x>,-lead"), ["6f1c2e1a-0b5d-4f7e-9c3a-2d4e5f6a7b8c"]);
  assert.deepEqual(listOf(""), []);
  assert.deepEqual(listOf(undefined), []);
  assert.equal(joinList(["b", "a", "b", ""]), "b,a");
  assert.equal(joinList([]), "");
});

test("the address carries a list whole, up to the cap; a single value is still cut at 200 characters", () => {
  const ids = Array.from({ length: 30 }, (_, i) => `picture-${String(i).padStart(2, "0")}-${"x".repeat(60)}`); // 30 × 71 characters
  const params = new URLSearchParams({ step: "make", world: "w".repeat(300), pictures: ids.join(","), page: "2", per: "25" });
  const ctx = readCtx(params, listKeys(many));
  assert.deepEqual(listOf(ctx.pictures), ids, "a list is longer than 200 characters and comes through whole");
  assert.equal(ctx.world.length, 200, "a single value is cut as before");
  assert.equal("page" in ctx || "per" in ctx, false, "the page of cards is the page's own, never a choice");
  // Without the definition's list keys (any caller of old), the value is read as a single value: cut, never split.
  assert.equal(readCtx(params).pictures.length, 200);
  const over = Array.from({ length: MAX_PICKS + 5 }, (_, i) => `p${i}`);
  assert.equal(listOf(readCtx(new URLSearchParams({ pictures: over.join(",") }), listKeys(many)).pictures).length, MAX_PICKS);
  assert.equal(readCtx(new URLSearchParams({ pictures: ",,<>" }), listKeys(many)).pictures, undefined, "nothing usable is no choice");
});

test("past the cap the picks are refused with a message, never cut in silence", () => {
  assert.equal(MAX_PICKS, 100);
  assert.equal(picksProblem(100), "");
  assert.match(picksProblem(103), /103 are selected; at most 100 .* Untick 3/);
  assert.equal(pickedLine(0), "Nothing selected yet");
  assert.equal(pickedLine(1), "1 selected");
  assert.equal(pickedLine(42), "42 selected");
  assert.match(pickedLine(101), /at most 100.*Untick 1/);
});

test("a page move keeps what was picked on other pages, and of this page exactly what is ticked", () => {
  // Page 1 shows a, b, c: tick a and c.
  let picks = mergePicks([], ["a", "b", "c"], ["a", "c"]);
  assert.deepEqual(picks, ["a", "c"]);
  // Page 2 shows d, e: tick e. Page 1's picks stay.
  picks = mergePicks(picks, ["d", "e"], ["e"]);
  assert.deepEqual(picks, ["a", "c", "e"]);
  // Back on page 1: untick a, tick b. c keeps its place; e (another page) is untouched; b comes after.
  picks = mergePicks(picks, ["a", "b", "c"], ["b", "c"]);
  assert.deepEqual(picks, ["c", "e", "b"]);
  // A page posted with nothing ticked drops only its own.
  assert.deepEqual(mergePicks(picks, ["d", "e"], []), ["c", "b"]);
  // A tick of something the page did not show is not taken.
  assert.deepEqual(mergePicks([], ["a"], ["a", "zz"]), ["a"]);
});

test("the picks survive going on and coming back: the address of every step carries them", () => {
  const ctx = { world: "w", pictures: "p1,p2,p3" };
  const later = stepHref("art", ctx, "make");
  const back = new URL(later, "http://x").searchParams;
  assert.deepEqual(readCtx(back, listKeys(many)), ctx);
  const there = new URL(stepHref("art", readCtx(back, listKeys(many)), "pictures"), "http://x").searchParams;
  assert.equal(readCtx(there, listKeys(many)).pictures, "p1,p2,p3");
  // A run's inputs get the list as the comma-separated text an entry query's `entries` reads.
  assert.deepEqual(runInputs(many.steps[3], ctx), { pictures: "p1,p2,p3", world: "w" });
  // A changed world drops the picks made after it, as a single choice would.
  assert.deepEqual(withoutLater(many, { ...ctx, shortlist: "a,b" }, "world"), { world: "w" });
  assert.equal(isDone(many.steps[1], ctx), true);
  assert.equal(isDone(many.steps[2], ctx), false);
  assert.equal(blocker(many, { world: "w" }, "make")?.id, "pictures", "a multi-select that is not optional must be answered first");
});

test("a list key is no entry; a multi-select may pick assets with the library's filters", () => {
  assert.deepEqual([...listKeys(many)], ["pictures", "shortlist"]);
  assert.equal(entryTypeOf(many, "shortlist"), undefined);
  assert.equal(entryTypeOf(many, "world"), "world");
  assert.equal(listStepOf(many, "shortlist")?.id, "troupe");
  assert.equal(listStepOf(many, "world"), undefined);
  assert.equal(picksAssets(many.steps[1]), true);
  assert.equal(picksAssets(many.steps[2]), false);
  assert.deepEqual(assetSpec(many.steps[1], { world: "grace" }), { asset_type: "image", unused: "true", collection: "grace" });
  assert.deepEqual(assetSpec(many.steps[1], {}), { asset_type: "image", unused: "true" }, "a filter whose choice is not made narrows nothing");
});

test("a step without multiple is today's single pick: one value, an entry of its type", () => {
  const ctx = readCtx(new URLSearchParams("world=w1&story=s1,s2"), listKeys(def));
  assert.deepEqual(ctx, { world: "w1", story: "s1,s2" }, "a single choice's value is never split");
  assert.deepEqual([...listKeys(def)], []);
  assert.equal(entryTypeOf(def, "story"), "story");
  assert.deepEqual(chooseSpec(def.steps[2], { world: "w", series: "" }), { entry_type: "story", fields: { world: "w" } });
});

test("an optional choice is skipped by a link: nothing chosen there, later picks dropped, the next step worked out without it", () => {
  const steps = {
    title: "T",
    steps: [
      { id: "world", kind: "choose", title: "World", as: "world", entry_type: "world" },
      { id: "how", kind: "option", title: "How", as: "how", optional: true, options: [{ value: "up", label: "Upload" }, { value: "no", label: "No" }] },
      { id: "file", kind: "upload", title: "File", entry: "world", when: { ctx: "how", op: "eq", value: "up" } },
      { id: "cast", kind: "choose", title: "Cast", as: "cast", entry_type: "actor", optional: true, multiple: true },
      { id: "end", kind: "review", title: "End", checks: [] },
    ],
  };
  const ctx = { world: "w", how: "up", cast: "a,b" };
  const fromHow = skipTo(steps, ctx, steps.steps[1]);
  assert.deepEqual(fromHow, { ctx: { world: "w" }, step: steps.steps[3] }, "the upload that followed the answer is hidden without it");
  assert.deepEqual(skipTo(steps, ctx, steps.steps[3]), { ctx: { world: "w", how: "up" }, step: steps.steps[4] });
  assert.equal(skipTo(steps, ctx, steps.steps[0]), null, "a choice that is not optional is not skipped");
  assert.equal(skipTo(steps, ctx, steps.steps[2]), null, "other kinds skip to the next step as they are");
});

test("a pick with no picture named shows the type's first single picture field, never a sound or a list", () => {
  assert.equal(pictureFieldOf({ schemaJson: { fields: [{ key: "name", type: "text" }, { key: "sheets", type: "asset-list" }, { key: "voice", type: "asset", accept: "audio/*" }, { key: "master", type: "asset", accept: "image/*" }] } }), "master");
  assert.equal(pictureFieldOf({ schemaJson: { fields: [{ key: "image", type: "asset" }] } }), "image");
  assert.equal(pictureFieldOf({ schemaJson: { fields: [{ key: "sheets", type: "asset-list" }] } }), undefined);
  assert.equal(pictureFieldOf(null), undefined);
});

test("going again keeps the choices before the step and forgets it and what came after", () => {
  const ctx = { world: "w", series: "se", story: "s", input: "script" };
  assert.deepEqual(withoutFrom(def, ctx, "story"), { world: "w", series: "se" }); // `how` sets `input`, after the story: gone too
});

test("an option step's templates are the entry type's own, by name, with what each is for", () => {
  const type = { templatesJson: [{ slug: "ornament", name: "Ornament", description: " A 3 inch ceramic ornament. " }, { slug: "vase" }, { name: "No slug" }, "junk"] };
  assert.deepEqual(templateOptions(type), [
    { value: "ornament", label: "Ornament", description: "A 3 inch ceramic ornament." },
    { value: "vase", label: "vase", description: "" }, // a template with no name is offered by its slug
  ]);
  assert.deepEqual(templateOptions({ templatesJson: null }), []); // a type with no template yet
  assert.deepEqual(templateOptions(null), []); // a type the workspace does not have
});

test("a question a later step waits on is not the end while it has no answer", () => {
  const one = { ctx: "how", op: "eq", value: "one" };
  const several = { ctx: "how", op: "eq", value: "several" };
  // One front door, two ways through: every step after the question belongs to one answer or the other.
  const merged = {
    title: "Add artwork",
    steps: [
      { id: "how", kind: "option", title: "One work or several?", as: "how", options: [{ value: "one", label: "One" }, { value: "several", label: "Several" }] },
      { id: "work", kind: "choose", title: "Work", as: "work", entry_type: "artwork", when: one },
      { id: "about", kind: "form", title: "About", entry: "work", fields: ["medium"], when: one },
      { id: "ready", kind: "review", title: "Check", checks: [], when: one },
      { id: "pictures", kind: "choose", title: "Pictures", as: "pictures", multiple: true, assets: {}, when: several },
      { id: "next", kind: "review", title: "What next", checks: [], when: several },
    ],
  };
  const [how, work, , ready, pictures, next] = merged.steps;
  assert.equal(nextStep(merged, {}, "how"), null, "no step shows after the question until it is answered");
  assert.equal(opensMore(merged, {}, how), true, "but it is not the end: both branches wait on it");
  assert.equal(opensMore(merged, { how: "one" }, how), false, "answered, the step after it is simply there");
  assert.equal(nextStep(merged, { how: "one" }, "how"), work);
  assert.equal(opensMore(merged, { how: "one" }, work), true, "the form waits on the work as its entry");
  assert.equal(nextStep(merged, { how: "one", work: "w" }, "ready"), null, "a branch ends at its own review: the steps after are the other branch's");
  assert.equal(opensMore(merged, { how: "one", work: "w" }, ready), false, "a step that sets nothing opens nothing");
  assert.deepEqual(shownSteps(merged, { how: "several" }).map((s) => s.id), ["how", "pictures", "next"]);
  assert.equal(opensMore(merged, { how: "several" }, pictures), false, "a pick nothing later waits on opens nothing");
  assert.equal(opensMore(merged, { how: "several", pictures: "a,b" }, next), false);
});

test("an add form keeps the type's order and groups unless the step lists its fields in another order", () => {
  const type = [
    { key: "speaker" },
    { key: "text" },
    { key: "status" },
    { key: "order", group: "In the beat" },
    { key: "direction", group: "How it is said" },
    { key: "caption", group: "How it is said", required: true },
  ];
  const keys = (fs) => fs.map((f) => `${f.key}${f.group ? `@${f.group}` : ""}`);
  // Listed in the type's order: drawn as the type draws it, groups and all.
  assert.deepEqual(keys(addFormFields(type, ["speaker", "order", "direction"], ["speaker", "order", "direction"])), ["speaker", "order@In the beat", "direction@How it is said"]);
  // Another order: the step's, its fields out of their groups; a required field it did not list follows in the type's order and group.
  assert.deepEqual(keys(addFormFields(type, ["speaker", "text", "direction", "order"], ["speaker", "text", "direction", "order", "caption"])), [
    "speaker",
    "text",
    "direction",
    "order",
    "caption@How it is said",
  ]);
  // A field the type does not have is passed over; a field already supplied (not asked) is not drawn.
  assert.deepEqual(keys(addFormFields(type, ["direction", "nope", "text"], ["direction", "text"])), ["direction", "text"]);
  assert.deepEqual(keys(addFormFields(type, undefined, ["caption"])), ["caption@How it is said"]);
});

test("only_with and only_without ask the entries query for what another type points at, or does not", () => {
  const step = { kind: "choose", entry_type: "beat", scope: { story: "${story}" }, only_with: { entry_type: "speech-line", field: "beat" } };
  assert.deepEqual(chooseSpec(step, { story: "tin" }), {
    entry_type: "beat",
    fields: { story: "tin" },
    referenced_by: { entry_type: "speech-line", field: "beat", fields: {} },
  });
  const gallery = { kind: "gallery", entry_type: "actor", parent_field: "world", parent: "world", only_without: { entry_type: "cast-member", field: "actor", scope: { story: "${story}" } } };
  assert.deepEqual(listSpec(gallery, { world: "w", story: "tin" }), {
    entry_type: "actor",
    fields: { world: "w" },
    not_referenced_by: { entry_type: "cast-member", field: "actor", fields: { story: "tin" } },
  });
  // A choice that was skipped narrows nothing, as in scope; a step without them asks for nothing more.
  assert.deepEqual(referenceFilter(gallery, { world: "w" }), { not_referenced_by: { entry_type: "cast-member", field: "actor", fields: {} } });
  assert.deepEqual(referenceFilter({ kind: "list" }, {}), {});
});

test("a gallery's where keeps only the cards that meet it, on top of its parent; a list's where is not read here", () => {
  const beds = { kind: "gallery", entry_type: "sound", parent_field: "story", parent: "story", where: [{ field: "kind", op: "eq", value: "ambience" }, { field: "story", op: "eq", value: "${story}" }] };
  assert.deepEqual(listSpec(beds, { story: "tin" }), {
    entry_type: "sound",
    fields: { story: "tin" },
    where: [{ field: "kind", op: "eq", value: "ambience" }, { field: "story", op: "eq", value: "tin" }],
  });
  assert.deepEqual(listSpec({ ...beds, where: [] }, { story: "tin" }), { entry_type: "sound", fields: { story: "tin" } });
  assert.deepEqual(listSpec({ ...beds, kind: "list" }, { story: "tin" }), { entry_type: "sound", fields: { story: "tin" } });
});

test("a step's own order is asked of the entries query; natural or none leaves the order to the page", () => {
  const scenes = { kind: "list", entry_type: "scene", parent_field: "story", parent: "story", sort: { by: "created_at" } };
  assert.deepEqual(listSpec(scenes, { story: "tin" }), { entry_type: "scene", fields: { story: "tin" }, sort: { by: "created_at", direction: "asc" } });
  const beats = { kind: "choose", entry_type: "beat", scope: { story: "${story}" }, sort: { by: "number", direction: "desc" } };
  assert.deepEqual(chooseSpec(beats, { story: "tin" }), { entry_type: "beat", fields: { story: "tin" }, sort: { by: "number", direction: "desc" } });
  const lines = { kind: "choose", entry_type: "speech-line", scope: { story: "${story}" }, sort: { by: "beat", then: "order" } };
  assert.deepEqual(chooseSpec(lines, { story: "tin" }).sort, { by: "beat", direction: "asc", then: "order" });
  assert.deepEqual(ownSort({ ...beats, sort: "natural" }), {});
  assert.deepEqual(ownSort({ ...beats, sort: undefined }), {});
  assert.deepEqual(ownSort({ ...beats, sort: { by: "" } }), {});
});

test("a gallery card is being made while its status is one the step names, and says the step's words", () => {
  const step = { id: "found", kind: "gallery", title: "Sounds", approve: ["take-sound"], working: { queued: "Starting…", redo: "Making it again in two minutes…" } };
  assert.equal(workingOf(step, { status: "redo" }), "Making it again in two minutes…");
  assert.equal(workingOf(step, { status: "recorded" }), null);
  assert.equal(workingOf(step, {}), null);
});

test("a gallery that shows approvals and names no working statuses watches queued, as it did", () => {
  assert.equal(workingOf({ id: "t", kind: "gallery", title: "Takes", approve: ["make-take"] }, { status: "queued" }), WORKING_LINE);
  assert.equal(workingOf({ id: "t", kind: "gallery", title: "Takes" }, { status: "queued" }), null);
  assert.equal(workingOf({ id: "t", kind: "gallery", title: "T", working: { constructor: "x" } }, { status: "toString" }), null);
});

test("the page is drawn again when a card it drew as being made has moved on or is gone", () => {
  const drawn = { a: "queued", b: "redo" };
  assert.equal(workingChanged(drawn, [{ id: "a", dataJson: { status: "queued" } }, { id: "b", dataJson: { status: "redo" } }]), false);
  assert.equal(workingChanged(drawn, [{ id: "a", dataJson: { status: "recorded" } }, { id: "b", dataJson: { status: "redo" } }]), true);
  assert.equal(workingChanged(drawn, [{ id: "a", dataJson: { status: "queued" } }]), true);
});

test("test_cardVideo_plays_the_clip_in_the_picture_field_and_not_a_sound_in_a_webm", () => {
  const assets = [
    { role: "shot", publicUrl: "https://x/s.mp4", mimeType: "video/mp4" },
    { role: "take", publicUrl: "https://x/t.webm", mimeType: "video/webm", metadataJson: { recording: { kind: "audio" } } },
  ];
  assert.equal(cardVideo(assets, "shot"), "https://x/s.mp4");
  assert.equal(cardVideo(assets, "take"), null);
  assert.equal(cardVideo(assets, undefined), null);
});
