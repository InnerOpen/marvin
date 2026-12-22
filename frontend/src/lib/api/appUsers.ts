// The Site users screens: what a workspace's website sign-in looks like to its Admins. Counts, dates and display names, never contents.
// Calls /api/groups/app-users/* (Admin or Owner of the workspace). Written against the API directly: the SDK has no client for it yet.

import { type PeopleQuery, peopleQueryString } from "../peopleQuery";
import { fetchApi } from "./client";

const BASE = "/api/groups/app-users";

export interface AppRecordTypeLine {
  slug: string;
  name: string;
  route: string;
  sourcePackage: string | null;
  records: number;
  recordBytes: number;
  files: number;
  fileBytes: number;
  people: number;
  adminCanSee: string[];
  acceptsFiles: boolean;
  limits: Record<string, number>;
}

export interface AppOverview {
  signinEnabled: boolean;
  registrationMode: string;
  siteUrl: string | null;
  hostedSignInUrl: string;
  platformEnabled: boolean;
  personMonthUsd: number | null;
  aiThisMonth: { runs: number; costUsd: number; capUsd: number | null; peopleOverCap: number };
  clientsWithSignin: string[];
  people: {
    accounts: number;
    active: number;
    disabled: number;
    locked: number;
    signedUpLast7Days: number;
    lastSignUpAt: string | null;
    lastSignInAt: string | null;
    lastMemberSignInAt: string | null;
    openSignIns: number;
    pendingInvites: number;
    membersUsingSite: number;
  };
  storage: {
    records: number;
    recordBytes: number;
    files: number;
    fileBytes: number;
    filesLocation: string;
    inMarvinBackups: { accountsAndRecords: boolean; privateFiles: boolean };
    note: string;
  };
  recordTypes: AppRecordTypeLine[];
  membersWithRole: number;
}

export interface AppPerson {
  id: string;
  email: string;
  fullName: string | null;
  status: "active" | "disabled";
  emailVerifiedAt: string | null;
  createdAt: string | null;
  lastSignInAt: string | null;
  lockedUntil: string | null;
  openSignIns: number;
  records: number;
  files: number;
  bytes: number;
  aiRunsThisMonth: number;
  aiCostThisMonthUsd: number;
}

export interface AppMemberOnSite {
  userId: string;
  email: string | null;
  role: string | null;
  lastUsedAt: string | null;
  firstSeenAt: string | null;
  openSignIns: number;
}

export interface AppPendingInvite {
  id: string;
  email: string;
  createdAt: string | null;
  expiresAt: string;
  invitedBy: string | null;
}

export interface AppLockedEmail {
  email: string;
  lockedUntil: string;
  hasAccount: boolean;
}

export interface AppFormerMember {
  userId: string;
  email: string | null;
  records: number;
  files: { count: number; bytes: number };
}

export interface AppRecordLabel {
  id: string;
  label: string | null;
  createdAt: string | null;
  updatedAt: string | null;
  bytes: number;
  files: number;
  fileBytes: number;
}

export interface AppPersonRecords {
  slug: string;
  name: string;
  count: number;
  bytes: number;
  adminCanSee: string[];
  items: AppRecordLabel[];
}

/** Just the switches: the workspace's and Marvin's own (Admin > Site settings): one row, for the sidebar and the settings tabs (the overview does real counting). Admin or Owner only; anyone else gets a 403. */
export const getSettings = (token?: string) =>
  fetchApi<{ signinEnabled: boolean; platformEnabled: boolean; siteUrl: string | null }>(`${BASE}/settings`, {}, token);
/** The few numbers for the workspace Dashboard's Site users panel: cheap, unlike the overview. Admin or Owner only. */
export interface AppSummary {
  platformEnabled: boolean;
  signinEnabled: boolean;
  accounts: number;
  active: number;
  signedUpLast7Days: number;
  lastSignInAt: string | null;
  pendingInvites: number;
  locked: number;
  aiRunsThisMonth: number;
  aiCostThisMonthUsd: number;
}
export const getSummary = (token?: string) => fetchApi<AppSummary>(`${BASE}/summary`, {}, token);
export const getOverview = (token?: string) => fetchApi<AppOverview>(`${BASE}/overview`, {}, token);
/** One page of the site's accounts; `total` counts every match, not just this page. */
export const getPeople = (query: PeopleQuery, token?: string) =>
  fetchApi<{ items: AppPerson[]; total: number }>(`${BASE}/people${peopleQueryString(query)}`, {}, token);
export const getMembersOnSite = (token?: string) => fetchApi<AppMemberOnSite[]>(`${BASE}/members-on-site`, {}, token);
export const getPendingInvites = (token?: string) => fetchApi<AppPendingInvite[]>(`${BASE}/invites`, {}, token);
export const getLockedEmails = (token?: string) => fetchApi<AppLockedEmail[]>(`${BASE}/locked`, {}, token);
export const getFormerMembers = (token?: string) => fetchApi<AppFormerMember[]>(`${BASE}/former-members`, {}, token);
export const getPersonRecords = (accountId: string, token?: string) =>
  fetchApi<AppPersonRecords[]>(`${BASE}/accounts/${accountId}/records`, {}, token);

/** A change from the browser (the cookie goes along through the same-origin proxy). Throws an ApiRequestError the page shows with apiErrorText. */
export const appUsersAction = (method: "POST" | "PUT" | "PATCH" | "DELETE", path: string, body?: unknown) =>
  fetchApi<{ message?: string; error?: boolean; link?: string | null }>(`${BASE}${path}`, {
    method,
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });

export interface AppBulkInviteResult {
  email: string;
  status: "sent" | "not_sent" | "member" | "exists" | "invalid";
  link: string | null;
}
/** Invite several people (at most 50): one answer for each address. */
export const inviteMany = (emails: string[]) =>
  fetchApi<{ results: AppBulkInviteResult[]; sent: number; problems: number }>(`${BASE}/invites/bulk`, {
    method: "POST",
    body: JSON.stringify({ emails }),
  });
