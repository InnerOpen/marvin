"""Restores what runs on its own, and the packages that installed it."""

from datetime import datetime
from typing import Any

from marvin.repos.seed.bundle_columns import import_columns


class AutomationRestore:
    """Workflows, scheduled tasks, forms and installed packages."""

    def _import_automations(self, rows: list[dict[str, Any]]) -> int:
        from marvin.db.models.groups.automations import WorkspaceAutomationModel
        from marvin.services.automation.validation import structural_issues

        seed_user = self._get_seed_user_id()

        def build(d):
            values = {
                "name": d.get("name", d.get("slug")),
                "enabled": d.get("enabled", True),
                "definition": d.get("definition"),
                "created_by": seed_user,
                **import_columns(d, "automations"),
            }
            if issues := structural_issues(values["definition"]):
                self._reject(f"workflow {d.get('slug')!r}", issues)
                values["enabled"] = False
            return d.get("slug"), values

        return self._import_simple(WorkspaceAutomationModel, "slug", rows, build)

    def _import_scheduled_tasks(self, rows: list[dict[str, Any]]) -> int:
        from marvin.db.models.platform.scheduled_tasks import ScheduledTaskModel

        def build(d):
            values = {
                "name": d.get("name", d.get("slug")),
                "description": d.get("description"),
                "enabled": d.get("enabled", True),
                "schedule_type": d.get("scheduleType"),
                "schedule_config": d.get("scheduleConfig") or {},
                "task_type": d.get("taskType"),
                "task_config": d.get("taskConfig") or {},
                "retry_policy": d.get("retryPolicy"),
                **import_columns(d, "scheduled_tasks"),
            }
            # The scheduler only picks up a task with a next run, and a row added here gets none by itself.
            values["next_run_at"] = self._first_run(values["schedule_type"], values["schedule_config"])
            return d.get("slug"), values

        return self._import_simple(ScheduledTaskModel, "slug", rows, build)

    def _first_run(self, schedule_type: str | None, schedule_config: dict) -> datetime | None:
        """When a restored task runs next. A one-off whose time has passed gets no run: it is not replayed."""
        from marvin.repos.platform.scheduled_tasks import ScheduledTasksRepository

        try:
            return ScheduledTasksRepository.upcoming_run(schedule_type, schedule_config)
        except (TypeError, ValueError) as e:
            self.logger.warning(f"Scheduled task has an unreadable schedule, restored without a next run: {e}")
            return None

    def _import_forms(self, rows: list[dict[str, Any]]) -> int:
        from marvin.db.models.platform.forms import Forms

        return self._import_simple(
            Forms,
            "slug",
            rows,
            lambda d: (
                d.get("slug"),
                {
                    "name": d.get("name", d.get("slug")),
                    "description": d.get("description"),
                    "schema_json": d.get("schemaJson") or {},
                    "settings_json": d.get("settingsJson"),
                    "metadata_json": d.get("metadataJson"),
                    "status": d.get("status", "draft"),
                },
            ),
        )

    def _import_packages(self, rows: list[dict[str, Any]]) -> int:
        """Installed packages by slug. Their manifests are where the workspace's wizards and views are defined."""
        if not self.repos.group_id or not rows:
            return 0
        from marvin.db.models.groups.packages import WorkspacePackageModel

        seed_user = self._get_seed_user_id()
        count = 0
        for d in rows:
            try:
                slug = d["slug"]
                row = self.repos.session.query(WorkspacePackageModel).filter_by(group_id=self.repos.group_id, slug=slug).first()
                if row is not None and not self._overwrite:
                    continue
                if row is None:
                    row = WorkspacePackageModel(group_id=self.repos.group_id, slug=slug, created_by=seed_user)
                    self.repos.session.add(row)
                row.name = d.get("name", slug)
                row.description = d.get("description") or ""
                row.version = d.get("version") or "1"
                row.manifest = d.get("manifest") or {}
                row.sidebar = d.get("sidebar") or "collections"
                self.repos.session.commit()
                count += 1
            except Exception as e:
                self.repos.session.rollback()
                self.logger.error(f"Failed to import package {d.get('slug')}: {e}")
                self._record("packages", d.get("slug"), e)
        return count
