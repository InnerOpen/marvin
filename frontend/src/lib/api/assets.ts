/**
 * Assets API client.
 *
 * Assets are otherwise managed through the SDK directly (createSdkClient().assets).
 */

import { fetchApi } from "./client";
import type { PlatformAsset } from "@inneropen/marvin-sdk/platform";

export type AssetRead = PlatformAsset;

export interface TypeCount {
  type: string;
  count: number;
}

/** Each asset type in the library and how many assets it has (most first) — the sidebar's fold. Hand-rolled until the SDK ships it. */
export async function listAssetTypes(authToken?: string): Promise<TypeCount[]> {
  return fetchApi<TypeCount[]>("/api/platform/assets/types", {}, authToken);
}
