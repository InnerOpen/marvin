/** The Site Configuration page's metadata save: the raw JSON box plus the sections that own their own keys. */

import { parseJsonObject } from "./jsonField.ts";

export interface SiteMetadataSections {
  seo: Record<string, unknown>;
  privacy: unknown;
  embeds: unknown;
}

export interface SiteMetadataPatch {
  siteSocialJson: unknown;
  siteMetadataJson: Record<string, unknown> | null;
}

export function siteMetadataPatch(rawMeta: string | null, { seo, privacy, embeds }: SiteMetadataSections): SiteMetadataPatch {
  const metadata: Record<string, any> = parseJsonObject(rawMeta, "Custom Metadata (JSON)") ?? {};

  // social is persisted separately for backward compatibility.
  const social = metadata.social || null;
  delete metadata.social;

  // Fold the structured sections back in; an empty one is dropped.
  if (Object.keys(seo).length > 0) metadata.seo = seo;
  else delete metadata.seo;
  if (privacy) metadata.privacy = privacy;
  else delete metadata.privacy;
  metadata.embeds = embeds;

  return { siteSocialJson: social, siteMetadataJson: Object.keys(metadata).length > 0 ? metadata : null };
}
