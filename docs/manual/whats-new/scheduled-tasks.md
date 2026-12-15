# Scheduled tasks

Run a handler on an interval or once, from a workspace or platform-wide, with an execution log, manual runs and a new handler that polls an integration.

## What it does

A scheduled task is a row with a schedule and a handler:

| Field | Meaning |
|---|---|
| `name`, `slug`, `description`, `enabled` | slug is generated from the name; `enabled` defaults to `true` on the API, but a task applied from a blueprint is created disabled (`847631de`) |
| `schedule_type` | `interval`, `once` or `cron` |
| `schedule_config` | `interval`: `{"interval_seconds": 120}` · `once`: `{"run_at": "2026-10-01T09:00:00Z"}` · `cron`: `{"cron_expression": "0 9 * * 1", "timezone": "America/New_York"}` — five numeric fields (minute, hour, day of month, month, day of week with 0 = Sunday; `*`, lists, ranges, steps) or `@hourly`/`@daily`/`@weekly`/`@monthly`/`@yearly`, read in the IANA `timezone` (default UTC), so 09:00 stays 09:00 local across daylight-saving changes. Day and month names (`MON`, `JAN`) aren't understood. A cron schedule that can't run — a bad expression, an unknown timezone, a missing `cron_expression` — is refused on save (422) with the reason. |
| `task_type` | a registered handler name (table below) |
| `task_config` | handler-specific JSON; the handler's `config_schema` (from `task-types?detailed=true`) describes it, but it is not validated on save |
| `retry_policy` | stored and exported with the workspace; not consulted by the runner (not verified beyond that) |
| `last_run_at`, `last_status`, `last_duration_ms`, `failure_count`, `next_run_at` | runtime state |

**Runner.** Every `SCHEDULER_INTERVAL_SECONDS` the scheduler leader runs `check_scheduled_tasks` — in a worker thread, so a handler that takes a while (a workspace bundle, a reindex) never holds the API's event loop; ticks don't overlap — which selects enabled tasks with `next_run_at <= now` and emits `scheduled_task_triggered`. The listener runs the handler, writes an execution row, updates state, recomputes `next_run_at` (a `once` task has it cleared) and emits `scheduled_task_completed` or `scheduled_task_failed`. A failure increments `failure_count` and still reschedules, so the task retries on its normal cadence. A task can fire up to one interval late.

**Execution log.** A handler returns a one-line summary, or `None` for "nothing happened". Since `c34e516f` a routine run that returns `None` writes no row, so a frequent poller does not bury real runs under "nothing happened" rows; `last_run_at` and `last_status` still update. Such a run also emits no `scheduled_task_completed`, so the event log, notifications and webhooks on that event see only runs with output. Failures always emit `scheduled_task_failed`. Both events are about the task (`entity_type: scheduled_task`). A run you trigger by hand arrives with a different `integration_id` and is always logged, as `Nothing to do.` when the handler had nothing to say. The `prune_scheduled_task_executions` system task keeps the table bounded (`ce6b4c5f`).

**Handlers** (`task_type` → purpose, `task_config`):

| `task_type` | Purpose | Config (defaults) |
|---|---|---|
| `publish_scheduled_entries` | publish entries whose `publish_at` has arrived (all workspaces for a system task); skips archived and trashed entries and clears `publish_at`; an entry the publish gate refuses (incomplete, or its expiration date has passed) is skipped with the reason in the run summary, keeps `publish_at`, and is marked as waiting (see **Scheduled Publish waiting** below); in a workspace with **Scheduled publish only for approved entries** on, only `approved` entries are published and the rest wait for approval | `dry_run` (false) |
| `unpublish_expired_entries` | archive published entries whose `expire_at` has passed (all workspaces for a system task) and clear `expire_at` | `dry_run` (false) |
| `request_site_rebuild` | queue a static-site rebuild; the scheduler sends one `webhook_triggered` per workspace once requests go quiet ([Operations → Site rebuilds](../operations.md#site-rebuilds)) | `reason` (`scheduled`) |
| `ai_reindex_embeddings` | rebuild the search index: published entries, resources and assets, in batches, skipping unchanged items (all workspaces for a system task) | `{}` |
| `run_automation` | run a workspace automation (the schedule trigger for Workflows) | `automation_id` (required) |
| `media_enrich` | run the entry type's recipe media derivations on one entry | `entry_id` (required) |
| `run_integration_action` | call one provider action on one integration | see below |
| `social_engagement` | read new comments on every connected social network (the Social inbox, and `social_comment_received` for workflows) and answer under published `social-auto-reply` rules on the networks whose auto-reply is on; **made and enabled by Marvin** while a network reads comments, not set up by hand ([Social](social.md#what-marvin-makes)) | `max_replies` (20), `max_age_days` (7, at most 90), `limit` (50). An old `rehearsal` key is mapped onto the networks once and removed |
| `prune_expired_invitations` | delete invitations older than N days | `age_days` (30) |
| `remove_orphaned_assets` | report assets linked to no entry, or with `auto_delete` move them to the Trash (restorable; emptying it deletes their files — an unlinked asset may still be a site logo) | `age_days` (30), `auto_delete` (false) |
| `prune_expired_sessions` | no-op (JWTs are stateless) | none |
| `cleanup_temp_files` (admin) | delete old temporary uploads | `age_hours` (24), `dry_run` (false) |
| `prune_event_logs` (admin) | delete audit events past retention | `retention_days` (`EVENT_LOG_RETENTION_DAYS`) |
| `prune_ai_executions` (admin) | delete AI executions past retention | `retention_days` (per-workspace `logging_config.retention_days`, else `AI_EXECUTION_RETENTION_DAYS`) |
| `prune_scheduled_task_executions` (admin) | delete execution rows past retention | `retention_days` (30; `<= 0` disables) |
| `prune_social_inbox_items` (admin) | delete Social inbox items written more than the retention ago; an item with a live reply is kept 180 days ([Social → Replies](social.md#replies)) | `retention_days` (30; `<= 0` disables) |
| `prune_automation_results` (admin) | delete [Automation results](automation-results.md#retention) that succeeded (or failed and were dismissed) more than the retention ago; one in flight, or failed and not dismissed, is kept 180 days | `retention_days` (30; `<= 0` disables) |
| `reconcile_social_engagement` (admin) | create and enable (or disable) each workspace's `social_engagement` task to match its connected networks ([Social](social.md#what-marvin-makes)) | none |
| `resync_smart_collections` (admin) | reconcile smart-collection membership from rules | none |
| `prune_revoked_tokens` (admin) | delete API tokens and site clients revoked more than N days ago (a revoked token can never sign in again); returns `None` when there is nothing to delete | `age_days` (30; `0` deletes every revoked token) |
| `purge_oauth_records` (admin) | delete the remote MCP server's expired sign-in requests and tokens, connections revoked (or with no token left) more than `grant_days` ago, and clients with no connection unused for `client_days`; a connection with a live refresh token is never touched; returns `None` when there is nothing to delete | `grant_days` (90), `client_days` (7) |
| `run_backup_target` (admin) | start one backup target's run, as a Job from its CronJob or a child process; the run records itself in Backup health ([Off-site backup → From Admin → Scheduled Tasks](../offsite-backup.md#from-admin-scheduled-tasks)). An enabled task with a cron schedule owns the target's schedule | `target` (required) |
| `create_workspace_bundles` (admin) | write every workspace's backup bundle (Admin → Backups' zip) into `DATA_DIR/backups` as `<slug>-backup-<date>-scheduled-<token>.zip`, keeping the newest `keep` scheduled ones per workspace (one made by hand is never removed); the backup targets copy them off-site under `bundles/` ([Off-site backup](../offsite-backup.md)). One workspace failing still bundles the rest, then fails the run | `keep` (2) |
| `refresh_ai_price_feed` (admin) | fetch the AI price feed (Admin → AI Pricing); off when its URL is empty; a failed fetch keeps the last prices and fails the run | none |
| `optimize_database` (admin) | `VACUUM (ANALYZE)` on Postgres (`VACUUM` + `ANALYZE` on SQLite) on its own autocommit connection — neither may run in a transaction; the summary gives the database size before and after. Plain VACUUM, not FULL: no table locks, but I/O heavy | none |

Admin-only handlers run as system tasks (`group_id = NULL`) and are hidden from the workspace task-type list; creating one through the workspace routes is refused with 403 unless the caller is a platform super admin (rc.197). A workspace handler can also back a system task when it sets `can_run_platform_wide` (the two publishing handlers do). Automations may only call `request_site_rebuild`, `publish_scheduled_entries`, `unpublish_expired_entries`, `ai_reindex_embeddings`, `resync_smart_collections` and `media_enrich` (`AUTOMATION_ALLOWED_HANDLERS`); `run_integration_action` and `social_engagement` are deliberately excluded because they send.

**System tasks** seeded at every startup (idempotent by slug, so existing deployments pick up new ones): daily `prune_event_logs`, `prune_ai_executions`, `prune_scheduled_task_executions` (`retention_days: 30`), `prune_social_inbox_items` (`retention_days: 30`), `prune_automation_results` (`retention_days: 30`), hourly `reconcile_social_engagement`, `resync_smart_collections`, `cleanup_temp_files` (`age_hours: 24`), `prune_revoked_tokens` (`age_days: 30`), `purge_oauth_records`, `create_workspace_bundles` (`keep: 2`) and `refresh_ai_price_feed`; `optimize_database`, seeded **disabled** — Postgres autovacuum already does this, so it is for **Run Now** after a large delete (weekly if someone enables it); every 5 minutes `publish_scheduled_entries` and `unpublish_expired_entries`, so an entry's Scheduled Publish and Expiration Date work without any setup (before rc.170 they did nothing unless a workspace had created its own task). Both return `None` when nothing is due, so they write no execution row on idle runs. A workspace that also has its own publish task is harmless: publishing clears `publish_at`, so whichever runs second finds nothing.

**Maintenance buttons → system tasks.** **Admin → Maintenance** used to have its own Cleanup Tasks buttons (Clean Expired Tokens, Clean Old Events, Optimize Database, Clear Cache) with no history or settings; Clean Old Events did nothing at all. They are gone, with their endpoints (`POST /api/admin/maintenance/clean/temp`, `/cleanup-tokens`, `/cleanup-events`, `/optimize-db`, `/clear-cache`): each is a system task above, run from **Admin → Scheduled Tasks → Run Now** (or `marvin admin scheduled-tasks run <slug>`), so a manual run is logged like any other. Maintenance keeps the storage overview and links there. Clear Cache only emptied the temp directory: Run Now on `cleanup_temp_files` with `age_hours` 0 does the same.

**Database & cleanup.** **Admin → Database & cleanup** (`/admin/maintenance`, `GET /api/admin/maintenance/database`)
shows the database's size and its twelve largest tables — size with indexes, estimated rows, share of the whole —
each beside the system task that trims it, that task's retention and its last and next run. A table nothing trims is
either content (kept on purpose) or a log that only grows; the page flags the logs. Admin → Scheduled Tasks lists the
system tasks first, then each workspace's under its name.

**Console logging.** The once-a-minute scheduler heartbeat (`🏓 Ping!`, "Running/Finished minutely callbacks", "Found N scheduled task(s) due", "Executing scheduled task") logs at DEBUG, and a run's "completed" line and the `run_integration_action` summary log at INFO only when the run is worth an execution row (the rule above), otherwise at DEBUG. At the default `LOG_LEVEL=info` the console shows real events; `LOG_LEVEL=debug` shows every tick as before.

**Scheduled Publish.** In the entry editor, Scheduled Publish and Expiration Date are entered in the viewer's local time and stored as UTC; the help under each reads "Will publish …" / "Will expire …" in local time, and clearing a field clears the date. **Published** is read-only ("Not published" when unset): it is stamped on first publish and cleared on unpublish, and only the API can set it. Publishing by any route (editor, API, automation, this task) clears `publish_at`, so an entry unpublished later is not put back live by an old schedule. The task never publishes an archived entry, and it keeps a `published_at` already set through the API (a backdated import).

**Same events as a manual change.** Scheduled publish and expiry change an entry's status the way the editor does. A scheduled publish fires `entry_updated` then `entry_published`; an expiry fires `entry_updated`, `entry_unpublished` and `entry_archived`, and clears `published_at` as a manual archive does. Each event carries the entry, so smart collections, workflows with entry conditions, automatic site rebuilds and the search index react exactly as they would to a person publishing or archiving. In a platform-wide run each event belongs to its entry's own workspace.

**Scheduled Publish waiting.** When `publish_scheduled_entries` holds a due entry back, it records why on the entry (`scheduledPublishBlocked` on the entry read: `waitingFor` `requirements` or `approval`, `reason`, `issues`, `at`). The entry editor shows it under Scheduled Publish: "Scheduled publish is waiting — it can't publish yet:" with each unmet requirement (a required field, a placeholder link like `[title](#)`, an expiration date that has passed), or "Scheduled publish is waiting for approval". The task also emits `entry_scheduled_publish_blocked` (in the event catalog and the workflow trigger list, with `waiting_for`, `reason`, `issues` and `publish_at`), which shows as a **Scheduled publish waiting** activity toast that links to the entry and stays until dismissed. It fires once per distinct reason, not on every 5-minute run: again only when the reason changes or after someone edits the entry. The record is cleared when the entry publishes, is archived, or its Scheduled Publish is changed or cleared; a dry run records nothing.

**Scheduled publish only for approved entries.** A workspace setting under **Settings → General → Site Configuration** (`scheduled_publish_requires_approval` in the workspace preferences, off by default). Off, any due entry that isn't archived is published, as before. On, the task publishes only due entries whose status is **Approved**; the others keep their schedule and wait, marked "waiting for approval" as above, and go out on the first run after they are approved. The platform-wide system task reads each entry's own workspace setting.

**Save errors in the editor.** When a save is refused (the publish gate, a duplicate slug, an invalid field, metadata that isn't valid JSON), the entry editor re-renders with what you submitted and a banner at the top saying why, listing each unmet requirement. Nothing you typed is lost. **New Entry** does the same.

**Expiration Date.** Expiry works the same way: when `unpublish_expired_entries` archives an entry it clears `expire_at`, so re-publishing the entry keeps it live instead of having it archived again on the next run. Only expiry clears it; a manual archive or unpublish keeps a future Expiration Date for when the entry goes live again. Publishing an entry whose Expiration Date has already passed is refused (HTTP 422, listed with any missing required fields: "The expiration date (Oct 1, 2026 14:05 UTC) has passed — clear it or set a later date."), by any route: the editor, the API, an automation step (the step fails with that reason) or a scheduled publish (skipped, reason in the run summary). The editor flags a past Expiration Date under the field before you save. Setting a past date on an entry that is already published is allowed: that is how you take it down on the next run.

### `run_integration_action`

Calls `provider.run_action(action, args, ctx)` for one workspace integration, feeding entries in and persisting returned records as entries. An action that needs a person's approval is skipped, and `{{SECRET_NAME}}` in `args` resolves as it does in [Run action](integrations.md). `task_config`:

```json
{
  "integration": "<integration slug>",
  "action": "<action key>",
  "args": {},
  "inputs": {
    "rules": {"entry_type": "rule", "status": "published", "as": "records"},
    "seen_ids": {"entry_type": "action-log", "as": "field", "field": "external_id"}
  },
  "outputs": {
    "records_entry_type": "action-log",
    "slug_prefix": "log-",
    "slug_field": "external_id",
    "title_template": "Handled {external_id}",
    "status": "draft"
  }
}
```

- `integration` (the integration's slug in this workspace), `action` (the provider action key): required; the task is skipped with a message if the integration is missing, disabled, or its provider is not installed.
- `inputs`: each key becomes an argument. `as: "records"` passes each entry's `data_json` plus `slug` and `title`; `as: "field"` passes a list of one field's values (`field`, default `comment_id`). Entries are loaded oldest-first so "first rule wins" is stable.
- `outputs`: each record in the result's `records` becomes an entry of `records_entry_type` with slug `slug_prefix + record[slug_field]` (`slug_field` also defaults to `comment_id`); an existing slug is skipped (that is the dedupe). `title_template` is formatted from the record plus `slug` (default `{slug}`); `status` defaults to `draft`.
- A `secret_update` in the result rotates the integration's credential in the secret backend (`secret_ref`, else `INTEGRATION_<SLUG>`) and is never logged.
- The run is logged only when something happened: records created, a rotation, `sent` or `matched` counts, a failed skip reason, or a dry run that `would_send`.

## Where

- Workspace: **Settings → Automation → Scheduler** (`/workspace/scheduled-tasks`), with `/new`, `/{id}` (edit, **Run Now**) and `/log` (**Activity Log**).
- Platform-wide (system tasks): **Admin → Operations → Scheduled Tasks** (`/admin/scheduled-tasks`) with the same sub-pages.

!!! note "`task_config` is not editable in the UI"
    The create form sends `task_config: {}` and the edit form has no field for it. Set it with `PATCH /api/scheduled-tasks/{id_or_slug}` (or the admin route), or apply a blueprint or seed script.

## How to use

1. `GET /api/scheduled-tasks/task-types?detailed=true` to see handlers and their `config_schema`.
2. Create the task in the UI or with `POST /api/scheduled-tasks` (`interval_seconds` or `run_at`). Keep it disabled while you fill in `task_config` by PATCH.
3. **Run Now**, or `POST /api/scheduled-tasks/{id_or_slug}/execute`, to run it now (202; the run is always logged), then check `.../history`.
4. Enable it. Watch `GET /api/scheduled-tasks/log` for the workspace-wide log.

## API

Workspace routes take an id or a slug and need workspace ADMIN or OWNER, reads included, except the task-type list (rc.197); admin routes (`/api/admin/scheduled-tasks`) take an id. Reference: [`../api/`](../api/index.md).

| Method and path | Purpose |
|---|---|
| `GET /api/scheduled-tasks/task-types?detailed=` | handlers available to the workspace (admin-only ones excluded) |
| `GET` / `POST /api/scheduled-tasks` | list / create |
| `GET` / `PATCH` / `DELETE /api/scheduled-tasks/{id_or_slug}` | read / update (slug and workspace cannot change; a schedule change recomputes `next_run_at`) / delete |
| `POST /api/scheduled-tasks/{id_or_slug}/execute` | manual run, returns 202 and emits `scheduled_task_triggered` |
| `GET /api/scheduled-tasks/{id_or_slug}/history?limit=50` | that task's execution rows (`executed_at`, `status`, `duration_ms`, `output`, `error_message`, `retry_attempt`) |
| `GET /api/scheduled-tasks/log?limit=100` | all executions in the workspace |

Agents and MCP clients read the same data through the `list_scheduled_tasks` and `get_scheduled_task_history` tools.

**The history is only the runs worth reporting.** A routine success with nothing to report (a frequent task's usual run: the Social engine's every 5 minutes when nothing matched) leaves no row, so the newest row can be hours or days older than the last run. The task's page shows its real **last run**, status and **next run** above the history, and both it and the overview's history panel say quiet runs aren't listed; `get_scheduled_task_history` returns `lastRunAt`, `lastStatus`, `nextRunAt` and a `note` saying the same, so an agent doesn't read a quiet history as a stopped task.

## Settings

| Setting | Default | Meaning |
|---|---|---|
| `SCHEDULER_ENABLED` | `true` | whether this process joins the scheduler at all; safe to leave on across replicas |
| `SCHEDULER_INTERVAL_SECONDS` | `60` (min 10) | cadence of the tick that fires due tasks, delivers webhooks and renews the lease |
| `SCHEDULER_LEASE_TTL_SECONDS` | `150` | lease lifetime; validated to be at least 2× the interval or leadership flaps |

**Leader election.** Every replica starts the scheduler, but a tick runs only in the process holding a lease on a single `scheduler_lock` row. The claim is a conditional `UPDATE` (renew if mine, or take it if expired), so the database picks the winner on SQLite and Postgres alike; a dead leader is replaced within the TTL, and a clean shutdown releases the lease immediately. If the database cannot be reached the process treats itself as not the leader and skips the tick.

## Since

`run_integration_action`: rc.78 (`49490df8`). Quiet no-op runs, manual runs always logged, prune handler: rc.96 (`c34e516f`). Prune shipped as a system task: rc.97 (`ce6b4c5f`). Coalesced `request_site_rebuild`: rc.121. Scheduled Publish and Expiration Date saved in the viewer's time zone, a read-only Published date, and a scheduled publish that runs once and skips archived entries: rc.168. Publish/expire as 5-minute system tasks, publishing by any route clears the schedule: rc.170. Scheduled publish and expiry fire the same entry events as a manual change: rc.171. Placeholder links block publishing: rc.172. Expiry clears `expire_at` and a passed expiration blocks publishing: rc.175. Scheduled Publish waiting (recorded reason, `entry_scheduled_publish_blocked`, the editor's notice and save-error banner) and **Scheduled publish only for approved entries**: rc.176. A routine run with nothing to report also emits no `scheduled_task_completed`: rc.178. Leader election and the `SCHEDULER_*` settings predate these.

## Related

- [Agents and Ask](agents-and-ask.md) — the `automation_read` category exposes task history to agents.
- [Marvin as an MCP server](marvin-as-mcp-server.md) — `marvin_list_scheduled_tasks`, `marvin_get_scheduled_task_history`.
- [Glossary](../glossary.md) · [API reference](../api/index.md)
