/**
 * Entries API client - SDK wrapper
 * Migrated to use @inneropen/marvin-sdk
 */

import type {
  PlatformCollection,
  PlatformEntry,
  PlatformEntryCreate,
  PlatformEntryUpdate,
} from "@inneropen/marvin-sdk/platform";
import { createSdkClient } from "../sdk";

export type EntryRead = PlatformEntry;
export type EntryCreate = PlatformEntryCreate;
export type EntryUpdate = PlatformEntryUpdate;
export type CollectionRead = PlatformCollection;

/**
 * Get a single entry by ID
 */
export async function getEntry(id: string, authToken: string): Promise<EntryRead> {
  const sdk = createSdkClient(authToken);
  return sdk.entries.get(id);
}

/**
 * Create a new entry
 */
export async function createEntry(data: EntryCreate, authToken: string): Promise<EntryRead> {
  const sdk = createSdkClient(authToken);
  return sdk.entries.create(data);
}

/**
 * Update an existing entry
 */
export async function updateEntry(id: string, data: EntryUpdate, authToken: string): Promise<EntryRead> {
  const sdk = createSdkClient(authToken);
  return sdk.entries.update(id, data);
}

