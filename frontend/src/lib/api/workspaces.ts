/**
 * Workspace management API client (migrated to SDK)
 */

import type {
  Workspace,
  WorkspaceCreate,
  WorkspaceUpdate,
  WorkspaceWithMembership,
} from "@inneropen/marvin-sdk/platform";
import type { RequestScope } from "../requestCache";
import { isExpectedMiss, logFailure } from "../loudFailure";
import { createSdkClient } from "../sdk";
import { readCurrentWorkspace, readProfile, readWorkspaces } from "./self";
import { canAuthorContent, canEditContent, canEditEntry, canManageWorkspace } from "../workspaceRole";

/**
 * Get the workspace the user is working in; null when they are in none (no home, no membership).
 * `scope`: the page's `Astro.locals`, so the request reads it once (lib/api/self.ts) — the same for the helpers below.
 */
export async function getCurrentWorkspace(authToken: string, scope?: RequestScope): Promise<Workspace | null> {
  return (await readCurrentWorkspace(authToken, scope)) ?? null;
}

/**
 * List all workspaces accessible to the current user
 * For SUPER_ADMIN: Returns all workspaces
 * For regular users: Returns only workspaces they're members of
 */
export async function listWorkspaces(authToken: string, scope?: RequestScope): Promise<WorkspaceWithMembership[]> {
  return readWorkspaces(authToken, scope);
}

/**
 * Whether the caller may manage the active workspace's configuration (OWNER/ADMIN, super admin,
 * legacy admin) — the same gate the backend applies to API clients, webhooks and the like.
 */
export async function canManageCurrentWorkspace(authToken: string, scope?: RequestScope): Promise<boolean> {
  const [memberships, user] = await Promise.all([readWorkspaces(authToken, scope), readProfile(authToken, scope)]);
  return canManageWorkspace(memberships, user);
}

/** What the caller may do with content in the active workspace (see lib/workspaceRole). */
export interface ContentAccess {
  /** OWNER/ADMIN: entry types, forms and settings. */
  canManage: boolean;
  /** EDITOR and above: change any content. */
  canEdit: boolean;
  /** AUTHOR and above: create entries, upload assets, add tags. */
  canAuthor: boolean;
  /** Whether the caller may change this entry (an AUTHOR: their own, until approved or published). */
  canEditEntry: (entry: { createdBy?: string | null; status?: string | null }) => boolean;
}

/** Nothing allowed: what a page assumes when the API refused to say who the caller is (a 401 or 403). */
export const NO_CONTENT_ACCESS: ContentAccess = {
  canManage: false,
  canEdit: false,
  canAuthor: false,
  canEditEntry: () => false,
};

/** Everything allowed: what a page assumes when the role can't be read (the network, a 5xx), leaving the API to decide. */
export const FULL_CONTENT_ACCESS: ContentAccess = {
  canManage: true,
  canEdit: true,
  canAuthor: true,
  canEditEntry: () => true,
};

/**
 * The caller's content access in the active workspace. When it can't be read: NO_CONTENT_ACCESS if the API refused (401/403),
 * else FULL_CONTENT_ACCESS (the API still decides), and the failure is logged either way.
 * Without a token (in the browser) it reads with the session cookie.
 */
export async function getContentAccess(authToken?: string, scope?: RequestScope): Promise<ContentAccess> {
  try {
    const [memberships, user] = await Promise.all([readWorkspaces(authToken, scope), readProfile(authToken, scope)]);
    return {
      canManage: canManageWorkspace(memberships, user),
      canEdit: canEditContent(memberships, user),
      canAuthor: canAuthorContent(memberships, user),
      canEditEntry: (entry) => canEditEntry(memberships, user, entry),
    };
  } catch (e) {
    logFailure("read the caller's role in this workspace", e);
    return isExpectedMiss(e, [401, 403]) ? NO_CONTENT_ACCESS : FULL_CONTENT_ACCESS;
  }
}

/**
 * Activate a workspace (make it the current active workspace)
 * Accepts workspace ID or slug
 */
export async function activateWorkspace(workspaceIdOrSlug: string, authToken: string): Promise<Workspace> {
  const sdk = createSdkClient(authToken);
  return sdk.workspaces.setActive(workspaceIdOrSlug);
}

/**
 * Create a new workspace (requires SUPER_ADMIN)
 */
export async function createWorkspace(data: WorkspaceCreate, authToken: string): Promise<Workspace> {
  const sdk = createSdkClient(authToken);
  return sdk.workspaces.create(data);
}

export type { WorkspaceCreate, WorkspaceUpdate };
