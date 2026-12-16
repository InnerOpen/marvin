"""Restores a workspace's AI setup."""

from typing import Any

from marvin.repos.seed.bundle_columns import import_columns


class AIRestore:
    """AI settings, tones, characters, providers, MCP servers and agents."""

    def _import_ai_settings(self, ai_data: dict[str, Any]) -> bool:
        """Upsert the workspace AI policy row. Existing settings are left alone unless overwrite."""
        from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel

        # camelCase bundle key -> model attribute
        field_map = {
            "enabled": "enabled",
            "credentialMode": "credential_mode",
            "provider": "provider",
            "model": "model",
            "secretRef": "secret_ref",
            "approvalMode": "approval_mode",
            "invocationSources": "invocation_sources",
            "operationOverrides": "operation_overrides",
            "budgetConfig": "budget_config",
            "loggingConfig": "logging_config",
            "moderationConfig": "moderation_config",
            "mediaPresets": "media_presets",
            "externalMcpEnabled": "external_mcp_enabled",
            "assistantName": "assistant_name",
            "assistantIcon": "assistant_icon",
            "personaPrompt": "persona_prompt",
            "bubbleLines": "bubble_lines",
            "bubbleLinesSource": "bubble_lines_source",
            "defaultRegister": "default_register",
            "moodEnabled": "mood_enabled",
            "mood": "mood",
        }

        row = self.repos.session.query(WorkspaceAISettingsModel).filter_by(group_id=self.repos.group_id).first()
        if row and not self._overwrite:
            self.logger.debug("AI settings already exist; skipping (use overwrite to replace)")
            return False

        try:
            if row is None:
                row = WorkspaceAISettingsModel(session=self.repos.session, group_id=self.repos.group_id)
                self.repos.session.add(row)
            refused = self._refused_ai_settings(row, ai_data)
            for json_key, attr in field_map.items():
                if json_key in ai_data and json_key not in refused and hasattr(row, attr):
                    setattr(row, attr, ai_data[json_key])
            if "assistantCharacter" in ai_data:
                row.assistant_character = self._restore_character(ai_data["assistantCharacter"])
            self._import_tones(row, ai_data)
            if "agentToolPolicies" in ai_data:  # built-in agents' matrices, re-validated like a save
                from marvin.services.ai.agents import clean_builtin_policies

                row.agent_tool_policies = clean_builtin_policies(ai_data["agentToolPolicies"])
            if "systemPlaybooksOff" in ai_data:  # names are kept even when not installed here: a plugin may be installed later
                off = ai_data["systemPlaybooksOff"]
                row.system_playbooks_off = sorted({str(n) for n in off if isinstance(n, str) and n}) or None if isinstance(off, list) else None
            self.repos.session.commit()
            self.logger.info("Imported AI settings")
            return True
        except Exception as e:
            self.repos.session.rollback()
            self.logger.error(f"Failed to import AI settings: {e}")
            self._record("ai_settings", None, e)
            return False

    def _refused_ai_settings(self, row, ai_data: dict[str, Any]) -> set[str]:
        """The bundle's settings a save would have refused (the platform bars workspace credentials, an unknown approval
        mode, a provider not installed here). Each is left out and recorded; the rest of the settings still come back."""
        from marvin.services.ai.settings_policy import SettingRefused, check_approval_mode, check_credential_mode, check_provider

        checks = {"credentialMode": check_credential_mode, "approvalMode": check_approval_mode}
        if ai_data.get("provider") and ai_data["provider"] != row.provider:  # a stored one that has since gone stays, as in a save
            checks["provider"] = check_provider
        refused: set[str] = set()
        for key, check in checks.items():
            if key not in ai_data:
                continue
            try:
                check(ai_data[key])
            except SettingRefused as e:
                refused.add(key)
                self.logger.error(f"AI setting {key} not restored: {e}")
                self._record("ai_settings", key, e)
        if "credentialMode" in refused:
            refused.add("secretRef")  # the reference only means something in workspace mode
        return refused

    def _restore_character(self, character: dict | None) -> dict | None:
        """Point a character of the workspace's own files at the restored assets; a file that did not come back is
        dropped. A library pack reference is kept as it is."""
        if not (character or {}).get("files"):
            return character
        from marvin.db.models.platform import Assets

        urls: dict[str, str] = {}
        files = []
        for file in character["files"]:
            row = self.repos.session.query(Assets.id).filter(Assets.group_id == self.repos.group_id, Assets.slug == file.get("assetSlug")).first()
            if row is None:
                continue
            urls[file.get("url")] = url = self.repos.assets.get_one(row.id).public_url
            files.append({**{k: v for k, v in file.items() if k != "assetSlug"}, "assetId": str(row.id), "url": url})
        states = {state: urls[url] for state, url in (character.get("states") or {}).items() if url in urls}
        return {**character, "states": states, "files": files} if files else None

    def _import_tones(self, row, ai_data: dict[str, Any]) -> None:
        """Custom tones + hidden list, re-validated like a save. A bundle that fails validation keeps the
        workspace on the built-ins (agents pointing at its tones fall back at run time) rather than failing
        the whole import."""
        from marvin.services.ai import tones as t

        if "tones" not in ai_data and "hiddenTones" not in ai_data:
            return
        try:
            custom = t.validate_tones(ai_data.get("tones") or [])
            hidden = t.validate_hidden(ai_data.get("hiddenTones") or [], t.BUILTIN_TONES + tuple(custom))
        except t.ToneError as e:
            self.logger.warning(f"Skipped the bundle's custom tones: {e}")
            custom, hidden = [], []
        row.tones = [x.to_json() for x in custom] or None
        row.hidden_tones = hidden or None

    def _import_ai_providers(self, rows: list[dict[str, Any]]) -> int:
        if not self.repos.group_id or not rows:
            return 0
        from marvin.db.models.groups.ai_providers import AIModelModel, AIProviderModel

        count = 0
        for d in rows:
            slug = d.get("slug")
            if not slug:
                continue
            try:
                provider, skipped = self._upsert(
                    AIProviderModel,
                    "slug",
                    slug,
                    {
                        "name": d.get("name", slug),
                        "provider_type": d.get("providerType"),
                        "secret_ref": d.get("secretRef"),
                        "base_url": d.get("baseUrl"),
                        "enabled": d.get("enabled", True),
                        "is_default": d.get("isDefault", False),
                        "metadata_json": d.get("metadataJson"),
                    },
                )
                if skipped:
                    continue
                count += 1
                for m in d.get("models", []):
                    mid = m.get("modelId")
                    if not mid:
                        continue
                    existing_m = (
                        self.repos.session.query(AIModelModel).filter(AIModelModel.provider_id == provider.id, AIModelModel.model_id == mid).first()
                    )
                    mvals = {
                        "name": m.get("name", mid),
                        "is_default": m.get("isDefault", False),
                        "context_window": m.get("contextWindow"),
                        "max_output_tokens": m.get("maxOutputTokens"),
                        "supports_vision": m.get("supportsVision", False),
                        "supports_tools": m.get("supportsTools", False),
                        "enabled": m.get("enabled", True),
                    }
                    if existing_m:
                        if self._overwrite:
                            for k, v in mvals.items():
                                setattr(existing_m, k, v)
                    else:
                        self.repos.session.add(
                            AIModelModel(session=self.repos.session, group_id=self.repos.group_id, provider_id=provider.id, model_id=mid, **mvals)
                        )
                    self.repos.session.commit()
            except Exception as e:
                self.repos.session.rollback()
                self.logger.error(f"Failed to import AI provider {slug}: {e}")
                self._record("ai_providers", slug, e)
        return count

    def _import_mcp_servers(self, rows: list[dict[str, Any]]) -> int:
        from marvin.db.models.groups.mcp_servers import WorkspaceMcpServerModel

        seed_user = self._get_seed_user_id()
        return self._import_simple(
            WorkspaceMcpServerModel,
            "slug",
            rows,
            lambda d: (
                d.get("slug"),
                {
                    "name": d.get("name", d.get("slug")),
                    "transport": d.get("transport"),
                    "url": d.get("url"),
                    "secret_ref": d.get("secretRef"),
                    "enabled": d.get("enabled", True),
                    "allowed_tools": d.get("allowedTools"),
                    "created_by": seed_user,
                },
            ),
        )

    def _import_agents(self, rows: list[dict[str, Any]]) -> int:
        """Upsert workspace agents by slug (system slugs are skipped — they are code)."""
        from marvin.db.models.groups.agents import WorkspaceAgentModel
        from marvin.schemas.group.agent import RESERVED_AGENT_SLUGS

        def build(d):
            slug = (d.get("slug") or "").strip().lower()
            if not slug or slug in RESERVED_AGENT_SLUGS or not d.get("name"):
                return None, None
            values = {
                "name": d.get("name"),
                "description": d.get("description"),
                "kind": d.get("kind") or "persona",
                "system_prompt": d.get("systemPrompt"),
                "model_override": d.get("modelOverride"),
                "tool_allowlist": d.get("toolAllowlist"),
                "default_register": d.get("defaultRegister"),
                "min_role": int(d.get("minRole") or 1),
                "sources": d.get("sources"),
                "enabled": bool(d.get("enabled", True)),
                "allow_writes": bool(d.get("allowWrites", False)),
                "tool_policy": d.get("toolPolicy"),
                "icon": d.get("icon"),
                "suggestions": d.get("suggestions"),
                "handoff_hint": d.get("handoffHint"),
                "persona_prompt": d.get("personaPrompt"),
                "bubble_lines": d.get("bubbleLines"),
                "bubble_lines_source": d.get("bubbleLinesSource"),
                "mood": d.get("mood"),
                **import_columns(d, "agents"),
            }
            if "character" in d:
                values["character"] = self._restore_character(d["character"])
            self._check_agent_permissions(slug, values)
            return slug, values

        return self._import_simple(WorkspaceAgentModel, "slug", rows, build)

    def _check_agent_permissions(self, slug: str, values: dict) -> None:
        """What an agent may do is checked as a save checks it. An invalid one is switched off with no writes, open to
        the most trusted role only."""
        from pydantic import ValidationError

        from marvin.schemas.group.agent import AgentCreate

        permissions = {key: values[key] for key in ("tool_policy", "min_role", "allow_writes")}  # not sources: old names linger
        try:
            AgentCreate.model_validate({"slug": slug, "name": slug, **permissions})
        except ValidationError as e:
            self._reject(f"agent {slug!r}", e)
            highest = AgentCreate.model_fields["min_role"].metadata[1].le
            values.update(enabled=False, allow_writes=False, min_role=highest, tool_policy=None)
