import assert from "node:assert/strict";
import { test } from "node:test";
import { DEFAULT_ENTRY_SORT, querySort, readCollectionSort, readEntrySort } from "./entrySort.ts";

test("the address parameter is read with a default", () => {
  assert.equal(readEntrySort("title"), "title");
  assert.equal(readEntrySort("sparkle"), DEFAULT_ENTRY_SORT);
  assert.equal(readEntrySort(null), "newest");
  assert.equal(readCollectionSort(null), "position");
  assert.equal(readCollectionSort("title"), "title");
  assert.deepEqual(querySort("position"), { by: "position", direction: "asc" });
});

test("each order is the query's sort", () => {
  assert.deepEqual(querySort("updated"), { by: "updated_at", direction: "desc" });
  assert.deepEqual(querySort("newest"), { by: "created_at", direction: "desc" });
});
