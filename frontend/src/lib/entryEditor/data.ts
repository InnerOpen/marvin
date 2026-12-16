// What the entry editor reads before it draws.

import { fetchApi } from "../api/client";
import { listCollections } from "../api/collections";
import { type CollectionRead, type EntryRead, getEntry } from "../api/entries";
import { type EntryTypeRead, listEntryTypes } from "../api/entryTypes";
import { getAssets } from "../api/platform";
import { listResources } from "../api/resources";
import { type TagRead, listTags } from "../api/tags";
import { type WorkflowApproval, listApprovals } from "../api/workflowApprovals";
import type { AudioTimeline } from "../audioTimeline";
import { logUnlessExpected } from "../loudFailure";
import { askPageAllowed, bubbleAllowed } from "../marvin/gate";
import { createSdkClient } from "../sdk";
import { pendingFor } from "../workflowApprovals";

export async function loadEntryRecords(id: string | undefined, authToken: string | undefined, locals: App.Locals) {
  let entry: EntryRead | null = null;
  let entryTypes: EntryTypeRead[] = [];
  let collections: CollectionRead[] = [];
  let allTags: TagRead[] = [];
  let allAssets: any[] = [];
  let allResources: any[] = [];
  let error: string | null = null;

  if (!id) {
    error = "Entry ID is required";
  } else if (!authToken) {
    error = "Authentication required";
  } else {
    try {
      [entry, entryTypes, collections, allTags, allAssets, allResources] = await Promise.all([
        getEntry(id, authToken),
        listEntryTypes(authToken, locals),
        listCollections(authToken, locals),
        listTags(authToken),
        getAssets(authToken, { sort: "newest" }), // the picker and the sidebar list: a fresh upload at the top, not lost in the alphabet
        listResources(authToken),
      ]);
    } catch (e) {
      error = e instanceof Error ? e.message : String(e);
      console.error("[Entry] Failed to load:", error);
    }
  }

  return { entry, entryTypes, collections, allTags, allAssets, allResources, error };
}

/** Where each line of a finished audio job's timeline is recorded, by slug. */
export async function loadTimelineLinks(audioTimeline: AudioTimeline | null, authToken: string | undefined, pathname: string) {
  const timelineLinks: Record<string, string> = {};
  if (audioTimeline && authToken) {
    const slugs = [...new Set(audioTimeline.rows.map((r) => r.id).filter((x): x is string => !!x))];
    try {
      const found = await fetchApi<{ entries: Array<{ id: string; slug: string }> }>(
        "/api/platform/entries/query",
        { method: "POST", body: JSON.stringify({ spec: { entries: slugs }, limit: Math.max(slugs.length, 1) }) },
        authToken,
      );
      for (const e of found.entries) timelineLinks[e.slug] = `/workspace/entries/${e.id}?return=${encodeURIComponent(pathname)}`;
    } catch {
      /* the timeline still plays without its links */
    }
  }
  return timelineLinks;
}

export async function loadWaitingApprovals(entry: EntryRead | null, inTrash: boolean, authToken: string | undefined) {
  // A workflow paused at an Approval step on this entry (a take waiting for the spend to be approved, say): the sidebar counts it, so the
  // entry says so too. Editors and above can read the list; anyone else just gets no banner.
  let waitingApprovals: WorkflowApproval[] = [];
  if (authToken && entry?.id && !inTrash) {
    try {
      waitingApprovals = pendingFor(await listApprovals(authToken), entry.id);
    } catch (e) {
      logUnlessExpected("list the approvals waiting on this entry", e); // a 403 (not allowed) is quiet; anything else is logged
      /* not allowed to see approvals, or the list is unavailable: no banner */
    }
  }
  return waitingApprovals;
}

/** Whether the page offers the Ask button, and under what name (fail closed). */
export async function loadAiGate(entry: EntryRead | null, authToken: string | undefined) {
  let aiEditorEnabled = false;
  let aiBubbleOn = false;
  let aiAskOn = false;
  let aiAssistantName = "Marvin"; // the workspace may have renamed the assistant (Settings → AI); the bubble uses the same rule
  if (entry && authToken) {
    try {
      const aiSdk = createSdkClient(authToken);
      const aiSettings: any = await aiSdk.ai.settings.get();
      const sources = aiSettings?.invocationSources ?? aiSettings?.invocation_sources;
      aiEditorEnabled = aiSettings?.enabled !== false && sources?.editor !== false;
      const gate = { enabled: aiSettings?.enabled, invocationSources: sources };
      aiBubbleOn = bubbleAllowed(gate);
      aiAskOn = askPageAllowed(gate);
      aiAssistantName = (aiSettings?.assistantName ?? aiSettings?.assistant_name ?? "").trim() || "Marvin";
    } catch (e) {
      logUnlessExpected("read the AI settings for the entry editor", e); // fails closed either way
      aiEditorEnabled = false;
    }
  }

  return { aiEditorEnabled, aiBubbleOn, aiAskOn, aiAssistantName };
}
