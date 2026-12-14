"""
System scheduled-task seeder.

Seeds platform-wide (group_id=NULL) default scheduled tasks that ship with Marvin,
mirroring the system email-template seeder (marvin.services.email.system_templates).
Idempotent — keyed on task slug — so it is safe to run on every application startup.
"""

from dataclasses import dataclass, field

from marvin.core.root_logger import get_logger

logger = get_logger(__name__)

# "daily" expressed as an interval: every 24 h from when the task was created, not at a fixed
# hour. A cron schedule (`0 3 * * *`) would pin the hour now that cron runs (services/cron.py);
# these system tasks don't care when in the day they run, so they keep the interval.
_DAILY_SECONDS = 24 * 60 * 60
_WEEKLY_SECONDS = 7 * _DAILY_SECONDS
_HOURLY_SECONDS = 60 * 60
# Scheduled publish/expiry granularity: an entry goes live (or expires) within this of its time.
_PUBLISHING_INTERVAL_SECONDS = 5 * 60


@dataclass(frozen=True)
class SystemTaskDefinition:
    """Declarative definition of a default system scheduled task."""

    slug: str
    name: str
    task_type: str
    description: str
    schedule_type: str
    schedule_config: dict
    task_config: dict = field(default_factory=dict)
    # False ships a Run-Now-only task: listed in Admin → Scheduled Tasks, runs when an admin asks (or enables it).
    enabled: bool = True


SYSTEM_SCHEDULED_TASKS: list[SystemTaskDefinition] = [
    SystemTaskDefinition(
        slug="check_workspace_storage",
        name="Check Workspace Storage",
        task_type="check_workspace_storage",
        description=(
            "Check the buckets workspaces keep their own files in (list, put, get, delete, public URL). Two failures in a "
            "row mark a bucket failing (its workspace's uploads stop) and tell the workspace; it recovers on its own. "
            "Admin-only; runs hourly."
        ),
        schedule_type="interval",
        schedule_config={"interval_seconds": _HOURLY_SECONDS},
    ),
    SystemTaskDefinition(
        slug="purge_deleted_workspace_storage",
        name="Purge Deleted Workspace Storage",
        task_type="purge_deleted_workspace_storage",
        description=(
            "Delete the stored files of workspaces deleted more than 30 days ago (platform storage and the workspace's own bucket), "
            "unless an admin chose to keep them in Admin → Storage. Admin-only; runs daily."
        ),
        schedule_type="interval",
        schedule_config={"interval_seconds": _DAILY_SECONDS},
    ),
    SystemTaskDefinition(
        slug="prune_workflow_runs",
        name="Prune Workflow Runs",
        task_type="prune_workflow_runs",
        description=(
            "Delete finished workflow runs and their steps older than the retention window (WORKFLOW_RUN_RETENTION_DAYS); "
            "a run still running or waiting is kept. Admin-only; runs daily."
        ),
        schedule_type="interval",
        schedule_config={"interval_seconds": _DAILY_SECONDS},
    ),
    SystemTaskDefinition(
        slug="prune_event_logs",
        name="Prune Event Logs",
        task_type="prune_event_logs",
        description=("Delete audit-trail events older than the retention window (EVENT_LOG_RETENTION_DAYS). Admin-only; runs daily."),
        schedule_type="interval",
        schedule_config={"interval_seconds": _DAILY_SECONDS},
    ),
    SystemTaskDefinition(
        slug="prune_ai_executions",
        name="Prune AI Executions",
        task_type="prune_ai_executions",
        description=(
            "Delete AI execution records older than the retention window (per-workspace "
            "logging_config.retention_days, else AI_EXECUTION_RETENTION_DAYS). Admin-only; runs daily."
        ),
        schedule_type="interval",
        schedule_config={"interval_seconds": _DAILY_SECONDS},
    ),
    SystemTaskDefinition(
        slug="prune_scheduled_task_executions",
        name="Prune Scheduled Task Executions",
        task_type="prune_scheduled_task_executions",
        description=(
            "Delete scheduled-task execution records older than the retention window. Admin-only; runs daily. "
            "Without this the table grows without limit — a task on a two-minute interval writes ~720 rows a day."
        ),
        schedule_type="interval",
        schedule_config={"interval_seconds": _DAILY_SECONDS},
        task_config={"retention_days": 30},
    ),
    SystemTaskDefinition(
        slug="prune_social_inbox_items",
        name="Prune Social Inbox Items",
        task_type="prune_social_inbox_items",
        description=(
            "Delete Social inbox items (the comments, replies and mentions the social engagement task kept) written more than "
            "30 days ago; an item with a live reply is kept 180 days (the reply on it stops a comment being answered twice). "
            "Admin-only; runs daily."
        ),
        schedule_type="interval",
        schedule_config={"interval_seconds": _DAILY_SECONDS},
        task_config={"retention_days": 30},
    ),
    SystemTaskDefinition(
        slug="prune_automation_results",
        name="Prune Automation Results",
        task_type="prune_automation_results",
        description=(
            "Delete Automation results (the record of work handed to other systems) that succeeded, or failed and were dismissed, "
            "more than 30 days ago; one still in flight, or failed and not dismissed, is kept 180 days so it keeps asking for a look. "
            "Admin-only; runs daily."
        ),
        schedule_type="interval",
        schedule_config={"interval_seconds": _DAILY_SECONDS},
        task_config={"retention_days": 30},
    ),
    SystemTaskDefinition(
        slug="reconcile_social_engagement",
        name="Reconcile Social Engagement",
        task_type="reconcile_social_engagement",
        description=(
            "Make each workspace's Social plumbing match its connected networks: the engagement task created and enabled while an "
            "integration reads comments, disabled when none does. Admin-only; runs hourly."
        ),
        schedule_type="interval",
        schedule_config={"interval_seconds": _HOURLY_SECONDS},
    ),
    SystemTaskDefinition(
        slug="resync_smart_collections",
        name="Resync Smart Collections",
        task_type="resync_smart_collections",
        description=(
            "Reconcile smart-collection membership from rules across all workspaces (safety net for the live reaction). Admin-only; runs daily."
        ),
        schedule_type="interval",
        schedule_config={"interval_seconds": _DAILY_SECONDS},
    ),
    SystemTaskDefinition(
        slug="cleanup_temp_files",
        name="Cleanup Temporary Files",
        task_type="cleanup_temp_files",
        description="Remove files older than 24 hours from the temporary upload directory (imports, uploads in flight). Admin-only; runs daily.",
        schedule_type="interval",
        schedule_config={"interval_seconds": _DAILY_SECONDS},
        task_config={"age_hours": 24},
    ),
    SystemTaskDefinition(
        slug="prune_revoked_tokens",
        name="Prune Revoked Tokens",
        task_type="prune_revoked_tokens",
        description=(
            "Delete API tokens and site clients revoked more than 30 days ago (they can never sign in again), "
            "expired password-reset links, and month-old rate-limit counters. Admin-only; runs daily."
        ),
        schedule_type="interval",
        schedule_config={"interval_seconds": _DAILY_SECONDS},
        task_config={"age_days": 30},
    ),
    SystemTaskDefinition(
        slug="purge_oauth_records",
        name="Purge OAuth Records",
        task_type="purge_oauth_records",
        description=(
            "Delete the remote MCP server's expired sign-ins and tokens, connections revoked or unusable for 90 days, "
            "and registered clients unused for 7 days with no connection. Admin-only; runs daily."
        ),
        schedule_type="interval",
        schedule_config={"interval_seconds": _DAILY_SECONDS},
        task_config={"grant_days": 90, "client_days": 7},
    ),
    SystemTaskDefinition(
        slug="create_workspace_bundles",
        name="Workspace Backup Bundles",
        task_type="create_workspace_bundles",
        description=(
            "Write each workspace's backup bundle into the backups directory (2 kept per workspace); the backup targets "
            "copy them off-site under bundles/<workspace>/ as per-workspace restore points. Admin-only; runs daily."
        ),
        schedule_type="interval",
        schedule_config={"interval_seconds": _DAILY_SECONDS},
        task_config={"keep": 2},
    ),
    SystemTaskDefinition(
        slug="refresh_ai_price_feed",
        name="Refresh AI Price Feed",
        task_type="refresh_ai_price_feed",
        description=(
            "Fetch the AI price list (LiteLLM's format; URL in Admin → AI Pricing, empty = off): the last source a model's "
            "price comes from, after an admin's own price and the provider's table. Admin-only; runs daily."
        ),
        schedule_type="interval",
        schedule_config={"interval_seconds": _DAILY_SECONDS},
    ),
    SystemTaskDefinition(
        slug="optimize_database",
        name="Optimize Database",
        task_type="optimize_database",
        description=(
            "VACUUM + ANALYZE the database. Off by default — Postgres autovacuum already does this routinely; "
            "use Run Now after a large delete. Weekly if enabled."
        ),
        schedule_type="interval",
        schedule_config={"interval_seconds": _WEEKLY_SECONDS},
        enabled=False,
    ),
    SystemTaskDefinition(
        slug="publish_scheduled_entries",
        name="Publish Scheduled Entries",
        task_type="publish_scheduled_entries",
        description=(
            "Publish entries whose Scheduled Publish time (publish_at) has arrived, across all workspaces; "
            "publishing clears the schedule. Runs every 5 minutes."
        ),
        schedule_type="interval",
        schedule_config={"interval_seconds": _PUBLISHING_INTERVAL_SECONDS},
    ),
    SystemTaskDefinition(
        slug="unpublish_expired_entries",
        name="Unpublish Expired Entries",
        task_type="unpublish_expired_entries",
        description="Archive published entries whose Expiration Date (expire_at) has passed, across all workspaces. Runs every 5 minutes.",
        schedule_type="interval",
        schedule_config={"interval_seconds": _PUBLISHING_INTERVAL_SECONDS},
    ),
]


def seed_system_scheduled_tasks(session) -> int:
    """
    Create system-wide (group_id=NULL) default scheduled tasks if they don't exist.

    Idempotent — skips any task whose slug is already present. Returns the number of
    tasks created.
    """
    from marvin.repos.repository_factory import AllRepositories

    repos = AllRepositories(session, group_id=None)

    created = 0
    for defn in SYSTEM_SCHEDULED_TASKS:
        if repos.scheduled_tasks.get_by_slug(defn.slug):
            continue

        repos.scheduled_tasks.create(
            {
                "name": defn.name,
                "slug": defn.slug,
                "description": defn.description,
                "enabled": defn.enabled,
                "schedule_type": defn.schedule_type,
                "schedule_config": defn.schedule_config,
                "task_type": defn.task_type,
                "task_config": defn.task_config,
            }
        )
        created += 1
        logger.info(f"Seeded system scheduled task: {defn.slug}")

    if created:
        logger.info(f"Scheduled task seeder: created {created} system task(s)")
    else:
        logger.debug("Scheduled task seeder: system tasks already present")

    return created
