// What GET /api/platform/stats/dashboard answers (routes/platform/stats_controller.py DashboardData, every field
// camelCase), and the short "how long ago" both halves of the home page use. Pure, so `npm test` can load it.


export interface DashboardData {
  recentActivity: { eventType: string; message: string; entityType?: string | null; entityId?: string | null; occurredAt?: string | null }[];
  attention: {
    inbox: number;
    drafts: number;
    needsReview: number;
    aiSuggestions: number;
    failures: number;
    approvals: number;
    parkedRuns: number;
    oldestDraftDays?: number | null;
    oldestInboxDays?: number | null;
    audienceNew: number;
    audienceProblems: number;
    resultsFailed: number;
    resultsNoReply: number;
    automation: number;
    automationPage?: string | null;
  };
  approvals: {
    id: string;
    automationId?: string | null;
    automationName?: string | null;
    message: string;
    choices?: string[] | null;
    entryTitle?: string | null;
    createdAt?: string | null;
    imageUrl?: string | null;
  }[];
  upcoming: { kind: string; at: string; title: string; entityId?: string | null; automationId?: string | null; executionId?: string | null }[];
  health: {
    backupState?: string | null;
    integrationsTotal: number;
    integrationsFailing: number;
    webhookFailures24h: number;
    workflowFailures7d: number;
    emailReady: boolean;
    pushReady: boolean;
  };
  runsByDay: { day: string; ok: number; failed: number }[];
  publishing: {
    weeks: { week: string; byType: Record<string, number> }[];
    types: { slug: string; name: string; color?: string | null; icon?: string | null }[];
    total: number;
  };
  recentForYou: { id: string; title: string; status: string; typeSlug?: string | null; touchedAt?: string | null }[];
  byType: { slug: string; name: string; color?: string | null; icon?: string | null; inbox: number; draft: number; needsReview: number; approved: number; published: number }[];
}
