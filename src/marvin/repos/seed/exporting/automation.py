"""Exports what runs on its own, and the packages that installed it."""

from typing import Any

from marvin.repos.seed.bundle_columns import export_columns


class AutomationExport:
    """Workflows, scheduled tasks, forms and installed packages."""

    def _export_automations(self) -> list[dict[str, Any]]:
        """Automation definitions (self-contained JSON referencing other objects by slug)."""
        from marvin.db.models.groups.automations import WorkspaceAutomationModel

        return [
            {"name": r.name, "slug": r.slug, "enabled": r.enabled, "definition": r.definition, **export_columns(r, "automations")}
            for r in self._group_rows(WorkspaceAutomationModel)
        ]

    def _export_scheduled_tasks(self) -> list[dict[str, Any]]:
        """Scheduled task definitions. Runtime state (last/next run, counters) is not exported."""
        from marvin.db.models.platform.scheduled_tasks import ScheduledTaskModel

        return [
            {
                "name": r.name,
                "slug": r.slug,
                "description": r.description,
                "enabled": r.enabled,
                "scheduleType": r.schedule_type,
                "scheduleConfig": r.schedule_config,
                "taskType": r.task_type,
                "taskConfig": r.task_config,
                "retryPolicy": r.retry_policy,
                **export_columns(r, "scheduled_tasks"),
            }
            for r in self._group_rows(ScheduledTaskModel)
        ]

    def _export_forms(self) -> list[dict[str, Any]]:
        """Form definitions. Submissions are not exported."""
        from marvin.db.models.platform.forms import Forms

        return [
            {
                "slug": r.slug,
                "name": r.name,
                "description": r.description,
                "schemaJson": r.schema_json,
                "settingsJson": r.settings_json,
                "metadataJson": r.metadata_json,
                "status": getattr(r.status, "value", r.status),
            }
            for r in self._group_rows(Forms)
        ]

    def _export_packages(self) -> list[dict[str, Any]]:
        """Installed packages: their manifests are where the workspace's wizards and views are defined."""
        from marvin.db.models.groups.packages import WorkspacePackageModel

        return [
            {
                "slug": r.slug,
                "name": r.name,
                "description": r.description,
                "version": r.version,
                "manifest": r.manifest,
                "sidebar": r.sidebar,
            }
            for r in self._group_rows(WorkspacePackageModel)
        ]
