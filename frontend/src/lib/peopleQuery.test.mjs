import assert from "node:assert/strict";
import { test } from "node:test";
import { peopleQueryString, readPeopleSort, readPeopleStatus } from "./peopleQuery.ts";

test("the order and status come from the address, with newest first and no filter when they are missing or wrong", () => {
  assert.equal(readPeopleSort("name"), "name");
  assert.equal(readPeopleSort("bogus"), "newest");
  assert.equal(readPeopleSort(null), "newest");
  assert.equal(readPeopleSort("toString"), "newest"); // not an inherited property
  assert.equal(readPeopleStatus("locked"), "locked");
  assert.equal(readPeopleStatus("bogus"), "");
  assert.equal(readPeopleStatus(undefined), "");
});

test("the endpoint's query string carries only what is set, and trims the search", () => {
  const base = { q: "", sort: "newest", status: "", limit: 50, offset: 0 };
  assert.equal(peopleQueryString(base), "?limit=50");
  assert.equal(
    peopleQueryString({ ...base, q: "  ann lee ", sort: "name", status: "never", offset: 100 }),
    "?q=ann+lee&sort=name&status=never&limit=50&offset=100",
  );
});
