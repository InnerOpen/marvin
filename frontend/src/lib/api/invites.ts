/**
 * Workspace Invites API - manage invitation tokens (migrated to SDK)
 */

import type { EmailInvitationRequest, InviteTokenCreate, InviteTokenSummary } from "@inneropen/marvin-sdk/platform";
import { createSdkClient } from "../sdk";

/**
 * List all invite tokens for the current workspace
 */
export async function listInviteTokens(authToken?: string): Promise<InviteTokenSummary[]> {
  const sdk = createSdkClient(authToken!);
  return sdk.invites.list();
}

/**
 * Create a new invite token
 */
export async function createInviteToken(data: InviteTokenCreate, authToken?: string): Promise<InviteTokenSummary> {
  const sdk = createSdkClient(authToken!);
  return sdk.invites.create(data);
}

/**
 * Email an invitation link to an address; says whether it went and, if not, why
 */
export async function sendInviteEmail(data: EmailInvitationRequest, authToken?: string): Promise<{ success: boolean; error?: string }> {
  const sdk = createSdkClient(authToken!);
  return (await sdk.invites.sendEmail(data)) as { success: boolean; error?: string };
}

// Type re-exports for backward compatibility
export type { EmailInvitationRequest, InviteTokenCreate, InviteTokenSummary };
