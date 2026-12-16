// What Settings → Integrations reads before it draws: the providers and connections, what each connection installed, the content a
// provider declares, and the workspace's own types and collections for the pickers.

import type { Blueprint } from "../api/blueprints";
import { listBlueprints } from "../api/blueprints";
import { fetchApi } from "../api/client";
import type { IntegrationWithHealth, ProviderInfo } from "../api/integrations";
import { getIntegrationFootprint, listIntegrations, listProviders } from "../api/integrations";
import { getWorkflowLibrary } from "../api/workflowLibrary";
import type { IntegrationFootprint } from "../integrationFootprint";
import type { Recipe } from "../workflowLibrary";
import { orFallback } from "../loudFailure";
import { isForbidden } from "../workspaceRole";

export async function loadIntegrationsPage(authToken: string | undefined) {
  // Library recipes that need a provider, listed on its card. Optional: started now, read below.
  const libraryRequest = getWorkflowLibrary(authToken).catch(orFallback("read the workflow library recipes", null));

  let providers: ProviderInfo[] = [];
  let integrations: IntegrationWithHealth[] = [];
  let blueprints: Blueprint[] = [];
  let error: string | null = null;
  let adminOnly = false;

  try {
    [providers, integrations, blueprints] = await Promise.all([
      listProviders(authToken),
      listIntegrations(authToken),
      // A provider declares the workspace content its actions depend on; it can never create it.
      // The workspace applies it from here, deliberately — nothing is installed behind your back.
      listBlueprints({}, authToken),
    ]);
  } catch (e) {
    console.error("[integrations] load error:", e);
    if (isForbidden(e)) adminOnly = true;
    else error = e instanceof Error ? e.message : String(e);
  }

  // What each connection installed ("What it installed"). Optional: a card without it just leaves the section out.
  const footprints = new Map<string, IntegrationFootprint>();
  await Promise.all(
    integrations.map(async (it) => {
      try {
        footprints.set(it.id, await getIntegrationFootprint(it.id, authToken));
      } catch (e) {
        console.error(`[integrations] could not load what ${it.slug} installed:`, e);
      }
    }),
  );

  // The workspace's own entry types and collections, for blueprint parameters that pick one. Optional:
  // without them the parameters fall back to plain text inputs.
  const items = (r: any): any[] => (Array.isArray(r) ? r : r?.items ?? []);
  let entryTypeOptions: { slug: string; name: string }[] = [];
  let collectionOptions: { slug: string; name: string }[] = [];
  try {
    const [types, collections] = await Promise.all([
      fetchApi<any>("/api/platform/entry-types", {}, authToken),
      fetchApi<any>("/api/platform/collections", {}, authToken),
    ]);
    const unique = (rows: any[]) => [...new Map(rows.map((r) => [r.slug, { slug: r.slug, name: r.name || r.slug }])).values()];
    entryTypeOptions = unique(items(types)).sort((a, b) => a.name.localeCompare(b.name));
    collectionOptions = unique(items(collections).filter((c: any) => !c.isSystem && !c.is_system)).sort((a, b) => a.name.localeCompare(b.name));
  } catch (e) {
    console.error("[integrations] could not load entry types / collections for parameter pickers:", e);
  }

  const recipesByProvider = new Map<string, Recipe[]>();
  for (const r of (await libraryRequest)?.recipes ?? []) {
    if (r.shape !== "workflow") continue;
    for (const provider of r.providers) recipesByProvider.set(provider, [...(recipesByProvider.get(provider) ?? []), r]);
  }

  const needsByProvider = new Map<string, Blueprint[]>();
  for (const b of blueprints) {
    if (b.source === "core") continue;
    needsByProvider.set(b.source, [...(needsByProvider.get(b.source) ?? []), b]);
  }

  return { providers, integrations, blueprints, footprints, entryTypeOptions, collectionOptions, recipesByProvider, needsByProvider, error, adminOnly };
}
