// The Location field: what its three boxes make, a pasted pair, and where the type is registered.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { pairOf, placeFrom, placeText, roundDegrees } from "./place.ts";
import { coerceDataJsonValue } from "./schemaFields.ts";
import { fieldKind } from "./entryQuery.ts";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
const typed = (lat, lng, name = "") => ({ lat, lng, name });

test("empty boxes are not set, with nothing to fix", () => {
  assert.deepEqual(placeFrom(typed("", "")), { place: null, problem: null });
  assert.deepEqual(placeFrom(typed("  ", " ")), { place: null, problem: null });
});

test("a latitude and a longitude make a place, with the name when there is one", () => {
  assert.deepEqual(placeFrom(typed("40.7128", "-74.006")), { place: { lat: 40.7128, lng: -74.006 }, problem: null });
  assert.deepEqual(placeFrom(typed("0", "0", "  Null   Island ")), { place: { lat: 0, lng: 0, name: "Null Island" }, problem: null });
  assert.deepEqual(placeFrom(typed("-90", "180")).place, { lat: -90, lng: 180 });
});

test("one coordinate alone, or a name alone, is something to fix", () => {
  assert.match(placeFrom(typed("40", "")).problem, /both a latitude and a longitude/);
  assert.match(placeFrom(typed("", "40")).problem, /both a latitude and a longitude/);
  assert.match(placeFrom(typed("", "", "Studio")).problem, /A name needs coordinates/);
  assert.equal(placeFrom(typed("40", "")).place, null);
});

test("a number out of range or not a number is something to fix", () => {
  assert.match(placeFrom(typed("91", "0")).problem, /Latitude is from -90 to 90/);
  assert.match(placeFrom(typed("0", "-180.5")).problem, /Longitude is from -180 to 180/);
  assert.match(placeFrom(typed("north", "0")).problem, /Latitude is a number of degrees/);
});

test("a pasted pair fills both boxes; other text does not", () => {
  assert.deepEqual(pairOf("40.7128, -74.006"), { lat: "40.7128", lng: "-74.006" });
  assert.deepEqual(pairOf(" 51.5;-0.12 "), { lat: "51.5", lng: "-0.12" });
  assert.deepEqual(pairOf("40 -74"), { lat: "40", lng: "-74" });
  assert.equal(pairOf("40.7128"), null);
  assert.equal(pairOf("here, there"), null);
  assert.equal(pairOf("1, 2, 3"), null);
});

test("the device's position is kept to six decimals", () => {
  assert.equal(roundDegrees(40.712812345678), 40.712812);
  assert.equal(roundDegrees(-74), -74);
  assert.equal(placeText({ lat: 40.7128, lng: -74.006 }), "40.7128, -74.006");
});

test("a form posts the place as JSON text and no coordinates save as not set", () => {
  assert.deepEqual(coerceDataJsonValue("location", '{"lat":1,"lng":2,"name":"A"}'), { lat: 1, lng: 2, name: "A" });
  assert.equal(coerceDataJsonValue("location", ""), null);
  assert.equal(coerceDataJsonValue("location", "not json"), null);
  assert.equal(coerceDataJsonValue("location", "[1,2]"), null);
});

test("a location is not something the entry filter can compare", () => {
  assert.equal(fieldKind("location"), null);
});

test("Location is a type the builder offers and the form draws, and its visible boxes have no name", () => {
  assert.match(read("../components/SchemaEditor.astro"), /value: "location", label: "Location \(map coordinates\)"/);
  assert.match(read("../components/SchemaFormField.astro"), /case 'location':\s*return <LocationField/);
  const part = read("../components/schema-fields/LocationField.astro");
  assert.match(part, /<input type="hidden" id=\{inputId\} name=\{inputName\}/);
  assert.doesNotMatch(part, /data-loc-(lat|lng|name)[^>]*\bname=/);
  assert.match(part, /navigator\.geolocation\.getCurrentPosition/);
});
