/**
 * Email Templates API - manage workspace email templates
 */

import { fetchApi } from "./client";

/** As the API answers: camelCase. */
export interface EmailTemplateSummary {
  id: string;
  templateType: string;
  groupId: string | null;
  name: string;
  description?: string;
  enabled: boolean;
  createdAt: string;
  updateAt: string;
}

export interface EmailTemplateRead extends EmailTemplateSummary {
  subject: string;
  bodyMarkdown?: string | null;
  customHtml?: string | null;
  availableVariables?: Record<string, string>;
}

export interface EmailTemplateCreate {
  template_type: string;
  group_id?: string;
  name: string;
  description?: string;
  subject: string;
  body_markdown?: string | null;
  custom_html?: string | null;
  available_variables?: Record<string, string>;
  enabled?: boolean;
}

export interface EmailTemplateUpdate {
  name?: string;
  description?: string;
  subject?: string;
  body_markdown?: string | null;
  custom_html?: string | null;
  available_variables?: Record<string, string>;
  enabled?: boolean;
}

/**
 * List all email templates for the workspace
 */
export async function listEmailTemplates(workspaceId: string, authToken?: string): Promise<EmailTemplateSummary[]> {
  return fetchApi<EmailTemplateSummary[]>(
    `/api/platform/workspaces/${workspaceId}/email-templates`,
    { method: "GET" },
    authToken,
  );
}
