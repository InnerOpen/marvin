// The duration field: what a person types becomes seconds, seconds read back the standard way, and the field is wired in.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { formatDuration, parseDuration } from "./duration.ts";
import { fieldKind } from "./entryQuery.ts";
import { coerceDataJsonValue } from "./schemaFields.ts";
import { SIMPLE_FIELD_TYPES } from "./wizard.ts";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

test("plain numbers are seconds", () => {
  assert.equal(parseDuration("90"), 90);
  assert.equal(parseDuration(" 1.5 "), 1.5);
  assert.equal(parseDuration("0"), 0);
});

test("minutes:seconds and hours:minutes:seconds, with a fraction of a second", () => {
  assert.equal(parseDuration("1:30"), 90);
  assert.equal(parseDuration("0:45"), 45);
  assert.equal(parseDuration("1:02:03"), 3723);
  assert.equal(parseDuration("1:02:03.5"), 3723.5);
  assert.equal(parseDuration("90:00"), 5400); // the first part may be any size
  assert.equal(parseDuration("0:00.25"), 0.25);
});

test("units, in any order, with or without spaces and in either case", () => {
  assert.equal(parseDuration("90s"), 90);
  assert.equal(parseDuration("2m"), 120);
  assert.equal(parseDuration("1h 5m 3s"), 3903);
  assert.equal(parseDuration("1H5M3S"), 3903);
  assert.equal(parseDuration("1.5 hours"), 5400);
  assert.equal(parseDuration("2 min 30 sec"), 150);
  assert.equal(parseDuration("30s 2m"), 150);
  assert.equal(parseDuration("1 hour, 5 minutes"), 3900);
});

test("anything that is not a length of time is null", () => {
  for (const bad of ["", "   ", "abc", "-5", "1:75", "1:2:3:4", "1:", ":30", "1:30:75", "1h 5", "5 parsecs", "1h 2h", "1m 1m", "--", "1,5", "1:30s", null, undefined]) {
    assert.equal(parseDuration(bad), null, String(bad));
  }
});

test("seconds read back as m:ss under an hour and h:mm:ss from an hour, keeping a fraction", () => {
  assert.equal(formatDuration(0), "0:00");
  assert.equal(formatDuration(45), "0:45");
  assert.equal(formatDuration(90), "1:30");
  assert.equal(formatDuration(3599), "59:59");
  assert.equal(formatDuration(3600), "1:00:00");
  assert.equal(formatDuration(3723.5), "1:02:03.5");
  assert.equal(formatDuration(0.25), "0:00.25");
  assert.equal(formatDuration(1.0004), "0:01"); // rounded to the millisecond
  assert.equal(formatDuration(-1), "");
  assert.equal(formatDuration(Number.NaN), "");
});

test("what is shown parses back to the same seconds", () => {
  for (const seconds of [0, 1, 59.999, 60, 90.5, 3599, 3600, 3723.25, 86399, 100000]) {
    assert.equal(parseDuration(formatDuration(seconds)), Math.round(seconds * 1000) / 1000, String(seconds));
  }
});

test("the posted number is saved as a number, and nothing posted is not set", () => {
  assert.equal(coerceDataJsonValue("duration", "90"), 90);
  assert.equal(coerceDataJsonValue("duration", "3723.5"), 3723.5);
  assert.equal(coerceDataJsonValue("duration", ""), null);
});

test("the form, the builder, the query builder and the guided steps know the type", () => {
  assert.match(read("../components/SchemaFormField.astro"), /case 'duration':\s+return <DurationField /);
  assert.match(read("../components/SchemaEditor.astro"), /\{ value: "duration", label: "Duration", description: "A length of time \(1:30, 1h 5m\); saved as seconds" \}/);
  assert.equal(fieldKind("duration"), "number");
  assert.ok(SIMPLE_FIELD_TYPES.includes("duration"));
});

test("the visible box has no name, so only the number is posted", () => {
  const field = read("../components/schema-fields/DurationField.astro");
  const text = field.match(/<input\s+type="text"[\s\S]*?\/>/)?.[0] ?? "";
  assert.ok(text, "the text box is there");
  assert.doesNotMatch(text, /\bname=/);
  assert.match(field, /<input type="hidden" id=\{inputId\} name=\{inputName\}/);
});
