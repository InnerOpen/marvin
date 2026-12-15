/**
 * Collections API client - SDK wrapper
 * Migrated to use @inneropen/marvin-sdk
 */

import type {
  PlatformCollection,
  PlatformCollectionCreate,
  PlatformCollectionUpdate,
  PlatformEntry,
} from "@inneropen/marvin-sdk/platform";
import { type RequestScope, readOnce } from "../requestCache";
import { createSdkClient } from "../sdk";
import { fetchApi, fetchApiPage } from "./client";

// Re-export SDK types with legacy names for backward compatibility
export type CollectionRead = PlatformCollection;
export type CollectionCreate = PlatformCollectionCreate;
export type CollectionUpdate = PlatformCollectionUpdate;
export type EntryRead = PlatformEntry;

/**
 * List all collections in the current workspace; `scope` (the page's `Astro.locals`) reads them once per request.
 */
export async function listCollections(authToken: string, scope?: RequestScope): Promise<CollectionRead[]> {
  return readOnce(scope, "/api/platform/collections", authToken, () => createSdkClient(authToken).collections.list());
}

/**
 * Get a single collection by ID
 */
export async function getCollection(id: string, authToken: string): Promise<CollectionRead> {
  const sdk = createSdkClient(authToken);
  return sdk.collections.get(id);
}

/**
 * Create a new collection
 */
export async function createCollection(data: CollectionCreate, authToken: string): Promise<CollectionRead> {
  const sdk = createSdkClient(authToken);
  return sdk.collections.create(data);
}

/**
 * Update an existing collection
 */
export async function updateCollection(id: string, data: CollectionUpdate, authToken: string): Promise<CollectionRead> {
  const sdk = createSdkClient(authToken);
  return sdk.collections.update(id, data);
}

/**
 * Delete a collection
 */
export async function deleteCollection(id: string, authToken: string): Promise<void> {
  const sdk = createSdkClient(authToken);
  return sdk.collections.delete(id);
}

/**
 * Bulk-reorder collections (sets each one's sortOrder). Works for system collections too.
 */
export async function reorderCollections(
  order: Array<{ id: string; sortOrder: number }>,
  authToken: string,
): Promise<{ updated: number }> {
  const sdk = createSdkClient(authToken);
  return sdk.collections.reorder(order);
}

/**
 * Get entries in a collection
 */
export async function getCollectionEntries(collectionId: string, authToken: string): Promise<EntryRead[]> {
  const sdk = createSdkClient(authToken);
  return sdk.collections.getEntries(collectionId);
}

/** One page of a collection's entries in the collection's own order (`limit`/`offset`), and how many there are in all. */
export async function getCollectionEntriesPage(
  collectionId: string,
  authToken: string,
  page: { limit: number; offset: number },
): Promise<{ items: EntryRead[]; total: number }> {
  return fetchApiPage<EntryRead>(`/api/platform/collections/${collectionId}/entries?limit=${page.limit}&offset=${page.offset}`, authToken);
}

/** One page of a collection's members (entries, assets or resources), and how many there are in all. */
export async function getCollectionMembersPage(
  collectionId: string,
  authToken: string,
  page: { limit: number; offset: number },
): Promise<{ items: CollectionMember[]; total: number }> {
  return fetchApiPage<CollectionMember>(`/api/platform/collections/${collectionId}/members?limit=${page.limit}&offset=${page.offset}`, authToken);
}

export interface CollectionMember {
  id: string;
  label: string;
  slug: string;
  type: "entry" | "asset" | "resource";
}

export interface SmartRulesPreview {
  total: number;
  items: CollectionMember[];
  ignoredKeys: string[];
  note: string | null;
}

/**
 * Evaluate unsaved smart-collection rules — what the collection would contain if saved now.
 * Same matching code as materialization, so the count is the real membership. Saves nothing.
 * Plain fetchApi: the SDK's error drops the server's message on 403 and 404.
 */
export async function previewSmartRules(
  targetType: CollectionMember["type"],
  smartRules: Record<string, unknown>,
  limit = 10,
  authToken?: string,
): Promise<SmartRulesPreview> {
  return fetchApi<SmartRulesPreview>(
    "/api/platform/collections/preview",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ targetType, smartRules, limit }),
    },
    authToken,
  );
}
