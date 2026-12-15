"""Exports a workspace's AI setup."""

from typing import Any

from marvin.repos.seed.bundle_columns import export_columns


class AIExport:
    """AI settings, characters, providers, MCP servers and agents."""

    def _export_ai_settings(self) -> dict[str, Any] | None:
        """Export the workspace AI policy row (config only — references secrets by slug, no key material)."""
        from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel

        row = self.repos.session.query(WorkspaceAISettingsModel).filter_by(group_id=self.repos.group_id).first()
        if not row:
            return None

        return {
            "enabled": row.enabled,
            "credentialMode": row.credential_mode,
            "provider": row.provider,
            "model": row.model,
            "secretRef": row.secret_ref,
            "approvalMode": row.approval_mode,
            "invocationSources": row.invocation_sources,
            "operationOverrides": row.operation_overrides,
            "budgetConfig": row.budget_config,
            "loggingConfig": row.logging_config,
            "moderationConfig": row.moderation_config,
            "mediaPresets": row.media_presets,
            "externalMcpEnabled": row.external_mcp_enabled,
            "assistantName": row.assistant_name,
            "assistantIcon": row.assistant_icon,
            "assistantCharacter": self._portable_character(row.assistant_character),
            "moodEnabled": row.mood_enabled,
            "personaPrompt": row.persona_prompt,
            "bubbleLines": row.bubble_lines,
            "bubbleLinesSource": row.bubble_lines_source,
            "defaultRegister": row.default_register,
            "mood": row.mood,
            "tones": row.tones,
            "hiddenTones": row.hidden_tones,
            "agentToolPolicies": row.agent_tool_policies,
            "systemPlaybooksOff": row.system_playbooks_off,  # only the switches: the system Playbooks themselves live in the packages
        }

    def _export_ai_providers(self) -> list[dict[str, Any]]:
        """AI provider connections with their model catalog nested. Credential via secret_ref."""
        from marvin.db.models.groups.ai_providers import AIModelModel, AIProviderModel

        out = []
        for r in self._group_rows(AIProviderModel):
            models = self.repos.session.query(AIModelModel).filter(AIModelModel.provider_id == r.id).order_by(AIModelModel.model_id).all()
            out.append(
                {
                    "name": r.name,
                    "slug": r.slug,
                    "providerType": r.provider_type,
                    "secretRef": r.secret_ref,
                    "baseUrl": r.base_url,
                    "enabled": r.enabled,
                    "isDefault": r.is_default,
                    "metadataJson": r.metadata_json,
                    "models": [
                        {
                            "name": m.name,
                            "modelId": m.model_id,
                            "isDefault": m.is_default,
                            "contextWindow": m.context_window,
                            "maxOutputTokens": m.max_output_tokens,
                            "supportsVision": m.supports_vision,
                            "supportsTools": m.supports_tools,
                            "enabled": m.enabled,
                        }
                        for m in models
                    ],
                }
            )
        return out

    def _export_mcp_servers(self) -> list[dict[str, Any]]:
        """External MCP server connections. Credential via secret_ref."""
        from marvin.db.models.groups.mcp_servers import WorkspaceMcpServerModel

        return [
            {
                "name": r.name,
                "slug": r.slug,
                "transport": r.transport,
                "url": r.url,
                "secretRef": r.secret_ref,
                "enabled": r.enabled,
                "allowedTools": r.allowed_tools,
            }
            for r in self._group_rows(WorkspaceMcpServerModel)
        ]

    def _export_agents(self) -> list[dict[str, Any]]:
        """Workspace-defined AI agents (the system agents are code, not data)."""
        from marvin.db.models.groups.agents import WorkspaceAgentModel

        return [
            {
                "slug": r.slug,
                "name": r.name,
                "description": r.description,
                "kind": r.kind,
                "systemPrompt": r.system_prompt,
                "modelOverride": r.model_override,
                "toolAllowlist": r.tool_allowlist,
                "defaultRegister": r.default_register,
                "minRole": r.min_role,
                "sources": r.sources,
                "enabled": r.enabled,
                "allowWrites": r.allow_writes,
                "toolPolicy": r.tool_policy,
                "icon": r.icon,
                "suggestions": r.suggestions,
                "handoffHint": r.handoff_hint,
                "personaPrompt": r.persona_prompt,
                "bubbleLines": r.bubble_lines,
                "bubbleLinesSource": r.bubble_lines_source,
                "mood": r.mood,
                "character": self._portable_character(r.character),
                **export_columns(r, "agents"),
            }
            for r in self._group_rows(WorkspaceAgentModel)
        ]

    def _portable_character(self, character: dict | None) -> dict | None:
        """A character of the workspace's own files names each by asset id, which a restore changes: add the slug."""
        if not (character or {}).get("files"):
            return character  # none, or a library pack
        from marvin.db.models.platform import Assets

        rows = self.repos.session.query(Assets.id, Assets.slug).filter(Assets.group_id == self.repos.group_id).all()
        slugs = {str(row.id): row.slug for row in rows}
        return {**character, "files": [{**f, "assetSlug": slugs.get(str(f.get("assetId")))} for f in character["files"]]}
