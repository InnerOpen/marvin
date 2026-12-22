"""
This module defines the core enumerations and Pydantic models that structure
events within the Marvin application's event bus system.

These types are used to create, categorize, and carry data for events that
are dispatched and handled by various listeners and publishers.
"""

import uuid  # For generating unique event IDs
from datetime import UTC, datetime  # For timestamping events
from enum import Enum, auto  # For creating enumerations
from typing import TYPE_CHECKING, Any  # For generic type hints

from pydantic import (
    UUID4,
    Field,
    SerializeAsAny,
    field_serializer,
    field_validator,
)  # Core Pydantic components. Removed unused ValidationInfo.

from marvin.schemas._marvin import _MarvinModel  # Base Pydantic model

if TYPE_CHECKING:
    from marvin.db.models.platform.scheduled_tasks import ScheduledTaskModel
    from marvin.schemas.platform.assets import AssetRead

# Default integration ID for events originating from generic user actions or internal Marvin processes.
INTERNAL_INTEGRATION_ID = "marvin_generic_user"


# Example: USER = "user_events", TASK = "task_events"


class EventTypeBase(Enum):
    """
    Abstract base class for event types.
    Subclasses should define specific event types using `auto()` or string values.
    """

    ...  # Ellipsis indicates this is an abstract base.


class EventTypes(EventTypeBase):
    """
    Enumeration of specific event types within the application.

    The event type is crucial for determining which subscribers (listeners)
    should receive and process an event. Each event type defined here typically
    corresponds to a configurable notification option or an internal trigger.

    If these event types are stored in a database (e.g., for user subscriptions),
    changes here (additions, renames, deletions) might require corresponding
    database migrations to keep them in sync.

    For more granular metadata about the event (e.g., specific details of a
    sub-record involved in an event, like a shopping list item), the
    `EventDocumentDataBase` and its subclasses should be used, as they are not
    directly tied to database subscription fields like these event types might be.
    """

    # ==========================================================================
    # System Events
    # ==========================================================================
    webhook_task = auto()
    """An event that triggers scheduled webhook processing."""

    # ==========================================================================
    # User & Authentication Events
    # ==========================================================================
    user_signup = auto()
    """Event dispatched when a new user signs up."""
    user_updated = auto()
    """Event dispatched when a user profile is updated."""
    user_deleted = auto()
    """Event dispatched when a user account is deleted."""
    app_account_signed_up = auto()
    """A person made an account on the workspace's site (accepted an invitation)."""
    app_account_locked = auto()
    """A site account was locked after too many wrong passwords."""
    app_account_status_changed = auto()
    """An admin disabled or re-enabled a site account."""
    app_account_deleted = auto()
    """A site account was deleted, by the person or by an admin, with everything it owned."""
    app_account_promoted = auto()
    """An admin made a site account a workspace member."""
    app_account_demoted = auto()
    """An admin turned a workspace member into a site account."""
    app_record_saved = auto()
    """A site person created or changed one of their records."""
    app_record_deleted = auto()
    """A site person deleted one of their records."""
    app_file_uploaded = auto()
    """A site person uploaded a private file."""
    app_usage_cap_reached = auto()
    """A site person reached their monthly AI cost cap."""
    user_password_reset_requested = auto()
    """Event dispatched when a user requests a password reset."""
    user_password_reset_completed = auto()
    """Event dispatched when a user completes a password reset."""
    token_refreshed = auto()
    """Event dispatched when a user's access token is refreshed."""

    # ==========================================================================
    # Workspace Lifecycle Events
    # ==========================================================================
    workspace_created = auto()
    """Event dispatched when a new workspace is created."""
    workspace_updated = auto()
    """Event dispatched when a workspace is updated."""
    workspace_deleted = auto()
    """Event dispatched when a workspace is deleted."""
    workspace_activated = auto()
    """Event dispatched when a user switches to a different workspace."""
    workspace_settings_changed = auto()
    """Event dispatched when workspace preferences/settings are modified."""

    # ==========================================================================
    # Workspace Member Events
    # ==========================================================================
    member_added = auto()
    """Event dispatched when a new member is added to a workspace."""
    member_removed = auto()
    """Event dispatched when a member is removed from a workspace."""
    member_role_changed = auto()
    """Event dispatched when a member's role is changed."""

    # ==========================================================================
    # Invitation Events
    # ==========================================================================
    invitation_created = auto()
    """Event dispatched when a workspace invitation is created."""
    invitation_sent = auto()
    """Event dispatched when a workspace invitation is sent via email."""
    invitation_accepted = auto()
    """Event dispatched when a workspace invitation is accepted."""
    invitation_revoked = auto()
    """Event dispatched when a workspace invitation is revoked."""

    # ==========================================================================
    # Email Template Events
    # ==========================================================================
    email_template_created = auto()
    """Event dispatched when an email template is created."""
    email_template_updated = auto()
    """Event dispatched when an email template is updated."""
    email_template_deleted = auto()
    """Event dispatched when an email template is deleted."""

    # ==========================================================================
    # Entry Events (Content Management)
    # ==========================================================================
    entry_created = auto()
    """Event dispatched when a new entry is created."""
    entry_updated = auto()
    """Event dispatched when an entry is updated."""
    entry_deleted = auto()
    """Event dispatched when an entry is deleted."""
    entry_published = auto()
    """Event dispatched when an entry is published."""
    entry_unpublished = auto()
    """Event dispatched when an entry is unpublished."""
    entry_archived = auto()
    """Event dispatched when an entry is archived."""
    entry_restored = auto()
    """Event dispatched when an archived entry is restored, or a trashed one is restored from the Trash."""
    entry_trashed = auto()
    """Event dispatched when an entry is moved to the Trash (Delete, the `trash` workflow op, trash_entries)."""
    # ==========================================================================
    # Worker Job Events (a `job` entry's life: queued, picked up, running, ended, errored)
    # ==========================================================================
    job_queued = auto()
    """A job was queued: a `job` entry was made, or put back, with status `queued`, waiting for a worker."""
    job_claimed = auto()
    """A worker picked a queued job up (status `claimed`)."""
    job_started = auto()
    """A worker began running a job (status `running`)."""
    job_done = auto()
    """A job ended successfully (status `done`); its result is on the job entry."""
    job_failed = auto()
    """A job ended in error (status `failed`); the reason is on the job entry's log."""
    worker_offline = auto()
    """A worker's heartbeat went quiet (a `worker` entry's `last_seen` is older than three minutes): it stopped, or lost its connection."""
    worker_online = auto()
    """A worker that had gone quiet reported in again."""

    entry_scheduled_publish_blocked = auto()
    """An entry's Scheduled Publish time arrived but the scheduled publish is holding it back (the publish gate
    refused it, or the workspace publishes only approved entries on schedule). Once per distinct reason."""

    # ==========================================================================
    # Form Events
    # ==========================================================================
    form_created = auto()
    """Event dispatched when a new form is created."""
    form_updated = auto()
    """Event dispatched when a form is updated."""
    form_deleted = auto()
    """Event dispatched when a form is deleted."""
    form_published = auto()
    """Event dispatched when a form is published."""
    form_archived = auto()
    """Event dispatched when a form is archived."""
    form_submission_received = auto()
    """Event dispatched when a form submission is received."""
    form_submission_processed = auto()
    """Event dispatched when a form submission is processed."""
    form_submission_failed = auto()
    """Event dispatched when a form submission fails."""

    # ==========================================================================
    # Secret & Variable Events (workspace config)
    # ==========================================================================
    secret_created = auto()
    """A workspace secret was created. Payload carries the slug/name only — never the value."""
    secret_updated = auto()
    """A workspace secret's name, description, or value changed. Payload is value-free."""
    secret_deleted = auto()
    """A workspace secret was deleted. Payload is value-free."""
    variable_created = auto()
    """A workspace variable was created. Variables are plain-text, so the payload may carry the value."""
    variable_updated = auto()
    """A workspace variable changed. The payload may carry the (new) value."""
    variable_deleted = auto()
    """A workspace variable was deleted."""

    # ==========================================================================
    # Collection Events
    # ==========================================================================
    collection_created = auto()
    """Event dispatched when a new collection is created."""
    collection_updated = auto()
    """Event dispatched when a collection is updated."""
    collection_deleted = auto()
    """Event dispatched when a collection is deleted."""
    entry_added_to_collection = auto()
    """Event dispatched when an entry is added to a collection."""
    entry_removed_from_collection = auto()
    """Event dispatched when an entry is removed from a collection."""
    entry_resource_attached = auto()
    """Event dispatched when a resource is attached to an entry."""
    entry_resource_detached = auto()
    """Event dispatched when a resource is detached from an entry."""
    entry_tag_attached = auto()
    """Event dispatched when a tag is attached to an entry."""
    entry_tag_detached = auto()
    """Event dispatched when a tag is detached from an entry."""

    # ==========================================================================
    # Asset Events (Media Management)
    # ==========================================================================
    asset_uploaded = auto()
    """Event dispatched when a new asset is uploaded."""
    asset_updated = auto()
    """Event dispatched when an asset metadata is updated."""
    asset_deleted = auto()
    """Event dispatched when an asset is deleted."""
    asset_attached_to_entry = auto()
    """Event dispatched when an asset is attached to an entry."""
    asset_detached_from_entry = auto()
    """Event dispatched when an asset is detached from an entry."""
    asset_trashed = auto()
    """Event dispatched when an asset is moved to the Trash (its file stays in storage until the Trash is emptied)."""
    asset_restored = auto()
    """Event dispatched when an asset is restored from the Trash."""

    # ==========================================================================
    # Entry Type Events (Schema Management)
    # ==========================================================================
    entry_type_created = auto()
    """Event dispatched when a new entry type is created."""
    entry_type_updated = auto()
    """Event dispatched when an entry type is updated."""
    entry_type_deleted = auto()
    """Event dispatched when an entry type is deleted."""

    # ==========================================================================
    # Publishing Events
    # ==========================================================================
    site_published = auto()
    """Event dispatched when a site is published/deployed."""
    site_deployment_started = auto()
    """Event dispatched when a site deployment begins."""
    site_deployment_completed = auto()
    """Event dispatched when a site deployment completes."""
    site_deployment_failed = auto()
    """Event dispatched when a site deployment fails."""
    site_build_started = auto()
    """Event dispatched when a site build process starts."""
    site_build_completed = auto()
    """Event dispatched when a site build process completes."""
    site_build_failed = auto()
    """Event dispatched when a site build process fails."""
    site_rebuild_queued = auto()
    """A site rebuild request opened a new coalesced batch; `webhook_triggered` sends it once requests go quiet."""

    # ==========================================================================
    # Webhook Events
    # ==========================================================================
    webhook_created = auto()
    """Event dispatched when a new webhook is created."""
    webhook_updated = auto()
    """Event dispatched when a webhook is updated."""
    webhook_deleted = auto()
    """Event dispatched when a webhook is deleted."""
    webhook_triggered = auto()
    """A queued site rebuild was sent ("Site Rebuild Sent"): the event deploy hooks listen to."""
    webhook_delivery_succeeded = auto()
    """Never sent: the webhook's own activity log records each delivery (hidden in the catalog)."""
    webhook_delivery_failed = auto()
    """Event dispatched when an outgoing webhook delivery fails after its retries."""

    # ==========================================================================
    # API & Integration Events
    # ==========================================================================
    api_token_created = auto()
    """Event dispatched when a new API token is created."""
    api_token_rotated = auto()
    """Event dispatched when an API token is rotated."""
    api_token_revoked = auto()
    """Event dispatched when an API token is revoked."""
    api_rate_limit_exceeded = auto()
    """Event dispatched when an API rate limit is exceeded."""
    api_client_created = auto()
    """Event dispatched when a new API client is registered."""
    api_client_updated = auto()
    """Event dispatched when an API client is updated."""
    api_client_deleted = auto()
    """Event dispatched when an API client is deleted."""
    api_client_token_rotated = auto()
    """Event dispatched when an API client token is rotated."""
    api_client_enabled = auto()
    """Event dispatched when an API client is enabled."""
    api_client_disabled = auto()
    """Event dispatched when an API client is disabled."""
    incoming_webhook_verified = auto()
    """A sender's verification request to an incoming webhook (a GET with a challenge and a matching verify token) was
    answered. Separate from deliveries: a workflow on `incoming_webhook` never starts on one."""
    incoming_webhook = auto()
    """An external system POSTed to a tokened incoming-webhook URL. Carries the request payload so
    automations (and any other subscriber) can react — the ingress side of the webhook story."""

    # ==========================================================================
    # Resource Events
    # ==========================================================================
    resource_created = auto()
    """Event dispatched when a new resource is created."""
    resource_updated = auto()
    """Event dispatched when a resource is updated."""
    resource_deleted = auto()
    """Event dispatched when a resource is deleted."""
    resource_trashed = auto()
    """Event dispatched when a resource is moved to the Trash."""
    resource_restored = auto()
    """Event dispatched when a resource is restored from the Trash."""
    trash_auto_empty_soon = auto()
    trash_emptied = auto()
    entries_bulk_deleted = auto()
    entry_template_applied = auto()
    """Event dispatched once a day per workspace when the Trash's auto-empty will delete items forever within a day."""

    # ==========================================================================
    # Collaboration Events
    # ==========================================================================
    comment_added = auto()
    """Event dispatched when a comment is added to an entry."""
    comment_updated = auto()
    """Event dispatched when a comment is updated."""
    comment_deleted = auto()
    """Event dispatched when a comment is deleted."""
    entry_shared = auto()
    """Event dispatched when an entry is shared with another user."""
    mention_created = auto()
    """Event dispatched when a user is mentioned in content."""

    # ==========================================================================
    # Workflow & Automation Events
    # ==========================================================================
    approval_requested = auto()
    """Event dispatched when content approval is requested."""
    approval_granted = auto()
    """Event dispatched when content approval is granted."""
    approval_rejected = auto()
    """Event dispatched when content approval is rejected."""

    # ==========================================================================
    # Scheduled Task Events
    # ==========================================================================
    scheduled_task_created = auto()
    """Event dispatched when a scheduled task is created."""
    scheduled_task_updated = auto()
    """Event dispatched when a scheduled task is updated."""
    scheduled_task_deleted = auto()
    """Event dispatched when a scheduled task is deleted."""
    scheduled_task_triggered = auto()
    """Event dispatched when a scheduled task is triggered by the scheduler."""
    scheduled_task_started = auto()
    """Event dispatched when a scheduled task starts execution."""
    scheduled_task_completed = auto()
    """Event dispatched when a scheduled task completes successfully."""
    scheduled_task_failed = auto()
    """Event dispatched when a scheduled task execution fails."""
    scheduled_task_cancelled = auto()
    """Event dispatched when a scheduled task execution is cancelled."""

    # ==========================================================================
    # Security & Audit Events
    # ==========================================================================
    suspicious_activity_detected = auto()
    """Event dispatched when suspicious activity is detected."""
    login_failed_multiple_times = auto()
    """Event dispatched when multiple login failures occur."""
    submission_surge_detected = auto()
    """Event dispatched when one submittable entry type receives an unusual burst of submissions."""

    # ==========================================================================
    # Storage & Backup Events
    # ==========================================================================
    backup_started = auto()
    """Event dispatched when a backup process starts."""
    backup_completed = auto()
    """Event dispatched when a backup process completes."""
    backup_failed = auto()
    """Event dispatched when a backup process fails."""
    storage_quota_warning = auto()
    """Event dispatched when storage quota reaches warning threshold."""
    storage_quota_exceeded = auto()
    """Event dispatched when storage quota is exceeded."""
    storage_provider_changed = auto()
    """Event dispatched when a platform admin changes where new asset uploads are stored."""
    workspace_storage_copy_started = auto()
    """Copying a workspace's existing files into its own bucket started: how many files and how much data."""
    workspace_storage_copy_finished = auto()
    """Copying into a workspace's own bucket finished: how many moved, were already there or failed (failures listed)."""
    workspace_storage_unhealthy = auto()
    """A workspace's own bucket failed its hourly check twice in a row and was marked failing: uploads stop."""
    workspace_storage_recovered = auto()
    """A workspace's own bucket that was failing passed its hourly check again: uploads go there again."""
    workspace_backup_saved = auto()
    """A workspace's backup bundle was saved to its own private backup bucket."""
    workspace_backup_failed = auto()
    """A workspace's backup couldn't be saved to its own backup bucket."""
    mcp_connection_authorized = auto()
    """A user approved an MCP client (claude.ai, ChatGPT, Claude Code…) to use Marvin as them in one workspace."""
    mcp_connection_revoked = auto()
    """An MCP client's access was revoked (by the user, an admin, or Marvin: membership lost, a reused token…)."""
    mcp_token_reuse_detected = auto()
    """An MCP client presented a refresh token that had already been used: a copy may be in someone else's hands. Its
    access was revoked."""
    storage_public_domain_changed = auto()
    """Event dispatched when a platform admin changes the public domain a workspace's remote assets are served from."""
    platform_settings_changed = auto()
    """Event dispatched when a platform admin changes a platform-wide setting (e.g. where platform alerts go)."""

    # ==========================================================================
    # AI Events
    # ==========================================================================
    ai_operation_executed = auto()
    """Event dispatched when an AI operation completes successfully."""
    ai_operation_failed = auto()
    """Event dispatched when an AI operation fails."""
    ai_embeddings_reindexed = auto()
    """Event dispatched when workspace embeddings are (re)indexed for semantic search / RAG."""
    ai_budget_threshold_reached = auto()
    """Event dispatched when workspace AI spend crosses a budget warning threshold (~80%)."""
    automation_started = auto()
    """A Flavor B automation run began — the activity toaster's "running" toast (not a workflow trigger)."""
    automation_ran = auto()
    """A Flavor B automation finished running (its pipeline completed) — for chained triggers."""
    automation_failed = auto()
    """A Flavor B automation's pipeline failed a step — for on-error triggers."""
    workflow_approval_requested = auto()
    """A workflow run is waiting at an Approval step — the approvers are told (push, Automation → Approvals)."""
    workflow_approval_decided = auto()
    """A waiting workflow run was approved, denied, expired or found stale — and went on."""
    workflow_alert = auto()
    """A workflow's Send an alert step: the bell shows it, and Notifications sends it where "Sent by a workflow" goes."""
    automation_enabled = auto()
    """A workflow was switched on — from its page, the API, or an agent with the admin's approval."""
    automation_disabled = auto()
    """A workflow was switched off — from its page, the API, or an agent with the admin's approval."""
    ai_budget_exceeded = auto()
    """Event dispatched when the workspace monthly AI cost limit is reached."""
    ai_model_unpriced = auto()
    """A workspace started running an AI model with no price: its runs don't count toward the cost limit."""
    ai_provider_quota_exceeded = auto()
    """Event dispatched when the AI provider rejects a call for lack of quota/credits (no tokens available)."""

    # ==========================================================================
    # Integration Events
    # ==========================================================================
    integration_attention_needed = auto()
    """A connection needs attention: an integration failed in a way its provider says admins should
    know about. Sent when the alert opens and again on each reminder window — never once per item."""
    integration_attention_resolved = auto()
    """A connection that needed attention is working again (a passing check, a successful action, or
    an admin's Resolve). Goes back through the channels that delivered the alert."""
    integration_action_enabled = auto()
    """An integration action (an event → action connection, e.g. Slack send_message on entry_published)
    was switched on — from the Events page, the API, or an agent with the admin's approval."""
    integration_action_disabled = auto()
    """An integration action was switched off."""
    social_comment_received = auto()
    """A new comment, reply or mention arrived on a connected social network (found by the engagement poll, once each).
    Never the account's own."""


class EventDocumentTypeBase(Enum):
    """
    Abstract base class for event document types.
    Defines the category of the data/document associated with an event.
    """

    ...


class EventDocumentType(EventDocumentTypeBase):
    """
    Enumeration for the type of document or data payload associated with an event.
    Helps listeners understand the nature of `EventDocumentDataBase` content.
    """

    generic = "generic"
    """A generic document type, for events with non-specific or simple data."""
    app_account = "app_account"
    """Indicates the event data pertains to a site account (a person of the workspace's website)."""
    app_record = "app_record"
    """Indicates the event data pertains to a record a site person keeps."""
    app_file = "app_file"
    """Indicates the event data pertains to a private file a site person keeps."""
    user = "user"
    """Indicates the event data pertains to a user entity."""
    workspace = "workspace"
    """Indicates the event data pertains to a workspace entity."""
    entry = "entry"
    """Indicates the event data pertains to an entry entity."""
    form = "form"
    """Indicates the event data pertains to a form entity."""
    form_submission = "form_submission"
    """Indicates the event data pertains to a form submission entity."""
    collection = "collection"
    """Indicates the event data pertains to a collection entity."""
    asset = "asset"
    """Indicates the event data pertains to an asset entity."""
    webhook = "webhook"
    """Indicates the event data pertains to a webhook entity."""
    member = "member"
    """Indicates the event data pertains to a workspace member."""
    invitation = "invitation"
    """Indicates the event data pertains to an invitation."""
    secret = "secret"
    """Indicates the event data pertains to a workspace secret (value never included)."""
    variable = "variable"
    """Indicates the event data pertains to a workspace variable."""
    api_token = "api_token"
    """Indicates the event data pertains to an API token."""
    api_client = "api_client"
    """Indicates the event data pertains to an API client."""
    entry_type = "entry_type"
    """Indicates the event data pertains to an entry type."""
    resource = "resource"
    """Indicates the event data pertains to a resource."""
    deployment = "deployment"
    """Indicates the event data pertains to a site deployment."""
    ai = "ai"
    """Indicates the event data pertains to an AI operation or execution."""
    integration = "integration"
    """Indicates the event data pertains to a workspace integration (a connection)."""


class WebhookMode(str, Enum):
    """Determines when a webhook fires and what payload it sends."""

    generic = "generic"
    user = "user"
    entries = "entries"
    event_driven = "event_driven"
    workflow = "workflow"


WEBHOOK_MODE_DESCRIPTIONS: dict[str, str] = {
    "generic": "Fires on a schedule and sends your custom payload as-is. Use this for simple timed pings or custom data pushes.",
    "user": "Fires on a schedule and includes workspace member statistics (total members, new members since last run) alongside your custom payload.",
    "entries": "Fires on a schedule and includes content entry statistics (totals, published, draft, new since last run) "
    "alongside your custom payload.",
    "event_driven": "Fires immediately when a subscribed workspace event occurs (e.g. entry published, member added). "
    "Connect events from the Events page after creating.",
    "workflow": "Never fires on its own. A workflow's “Call webhook” step sends it — URL, method, headers and payload "
    "live here so the workflow just points at it. Templates (${event…}, {{SECRET}}) resolve at send time.",
}


class EventOperationBase(Enum):
    """
    Abstract base class for event operation types.
    Describes the action performed that led to the event (e.g., create, update).
    """

    ...


class EventOperation(EventOperationBase):
    """
    Enumeration for the type of operation that an event represents.
    Commonly used for CRUD-like events or informational messages.
    """

    info = "info"  # Informational event, not necessarily a data change.
    create = "create"  # Event related to the creation of a resource.
    update = "update"  # Event related to the update of a resource.
    delete = "delete"  # Event related to the deletion of a resource.


class EventDocumentDataBase(_MarvinModel):
    """
    Base Pydantic model for the data payload (document) of an event.
    Subclasses should define specific fields relevant to their document type and operation.

    NOTE: This model currently uses `...` (Ellipsis) as a placeholder for fields.
    It should ideally have common fields or be fully abstract if no common fields exist
    beyond `document_type` and `operation` which are often set by subclasses.
    """

    document_type: EventDocumentTypeBase | None = None
    """The type of document/data this payload represents (e.g., generic, user)."""
    operation: EventOperationBase  # Should this be optional or have a default?
    """The operation that this event pertains to (e.g., create, info)."""
    # Ellipsis (`...`) as a field definition is unusual in Pydantic.
    # It implies the field is required but its type is not specified here,
    # or it's a placeholder for subclasses to define actual data fields.
    # If this is intended as a base with no common data fields beyond type/op,
    # it can be left as is, or fields can be made `Any` if truly variable.
    # For now, assuming subclasses will define their specific data fields.
    # If `...` means "no other fields", it can be removed.
    # If it's a placeholder for actual fields, they should be defined.
    # For a base class, it's common to have no fields or only truly common ones.
    # Removing `...` as it's not standard Pydantic field definition.
    # Subclasses will add their own specific fields.


class EventTokenRefreshData(EventDocumentDataBase):
    """
    Data payload for an event indicating a user's access token has been refreshed.
    """

    document_type: EventDocumentTypeBase = EventDocumentType.generic  # Specific document type
    operation: EventOperationBase = EventOperation.info  # Operation type is informational
    username: str
    """The username of the user whose token was refreshed."""


class EventLoginFailedData(EventDocumentDataBase):
    """An account is being refused sign-ins after repeated failures (services/security/login_throttle.py)."""

    document_type: EventDocumentTypeBase = EventDocumentType.user
    operation: EventOperationBase = EventOperation.info
    username: str
    """The account name typed — which may not be a real account."""
    attempt_count: int
    ip_address: str = ""
    """The client IP of the failure that started the refusal."""


class EventUserSignupData(EventDocumentDataBase):
    """
    Data payload for an event indicating a new user has signed up.
    """

    document_type: EventDocumentTypeBase = EventDocumentType.user  # Specific document type
    operation: EventOperationBase = EventOperation.create  # Operation type is creation
    username: str
    """The username of the newly signed-up user."""
    email: str
    """The email address of the newly signed-up user."""
    user_full_name: str | None = None
    """The user's name, for a greeting."""
    workspace_name: str | None = None
    """The workspace they joined."""


class EventAppAccountData(EventDocumentDataBase):
    """A site account's event. Ids and a status only: never the email, name, password or anything the person saved. The Event Log is open to
    every member of the workspace and events reach webhooks and email subscriptions."""

    document_type: EventDocumentTypeBase = EventDocumentType.app_account
    operation: EventOperationBase = EventOperation.info
    account_id: UUID4 | None = None
    """The account. Empty on an event sent after the account was removed (deleted, promoted)."""
    status: str | None = None
    """active or disabled, for a status change."""
    previous_status: str | None = None
    user_id: UUID4 | None = None
    """For a promotion: the Marvin user the account became."""
    role: str | None = None
    """For a promotion: the workspace role given."""
    workspace_name: str | None = None
    records_removed: int | None = None
    """For a deletion: how many records went with it."""


class EventAppRecordData(EventDocumentDataBase):
    """A record a site person keeps was saved or deleted. Which person, which kind, how big: never what is in it."""

    document_type: EventDocumentTypeBase = EventDocumentType.app_record
    operation: EventOperationBase = EventOperation.create
    record_id: UUID4
    record_type: str
    """The record type's slug (project, measurement-profile…)."""
    account_id: UUID4 | None = None
    """The site account, when the person is one; empty for a workspace member using the site (see `user_id`)."""
    user_id: UUID4 | None = None
    size_bytes: int = 0
    file_count: int = 0
    workspace_name: str | None = None


class EventAppFileData(EventDocumentDataBase):
    """A site person uploaded a private file. Its id, size and type: never its name or contents."""

    document_type: EventDocumentTypeBase = EventDocumentType.app_file
    operation: EventOperationBase = EventOperation.create
    file_id: UUID4
    account_id: UUID4 | None = None
    user_id: UUID4 | None = None
    content_type: str | None = None
    size_bytes: int = 0
    workspace_name: str | None = None


class EventAppUsageData(EventDocumentDataBase):
    """A site person reached their monthly AI cost cap."""

    document_type: EventDocumentTypeBase = EventDocumentType.app_account
    operation: EventOperationBase = EventOperation.info
    account_id: UUID4
    cap_usd: float
    spent_usd: float
    workspace_name: str | None = None


class EventPasswordResetData(EventDocumentDataBase):
    """Data payload for a password reset request event: who asked, never the reset link. The link is a live
    credential, so PasswordResetService emails it to the user directly; this event fans out to listeners and is
    stored in the Event Log."""

    document_type: EventDocumentTypeBase = EventDocumentType.user
    operation: EventOperationBase = EventOperation.info
    email: str
    """The email address of the user requesting a password reset. Resolves as email_address convenience alias."""
    username: str | None = None
    """The username of the user requesting the reset."""


class EventWorkspaceCreatedData(EventDocumentDataBase):
    """
    Data payload for an event indicating a workspace has been created.
    """

    document_type: EventDocumentTypeBase = EventDocumentType.generic
    operation: EventOperationBase = EventOperation.create
    workspace_id: UUID4
    """The unique identifier of the created workspace."""
    workspace_name: str
    """The name of the created workspace."""
    creator_id: UUID4
    """The user ID of the workspace creator."""
    creator_name: str | None = None
    """The full name or username of the workspace creator."""


class EventWorkspaceData(EventDocumentDataBase):
    """Data payload for workspace-related events (updates, settings changes)."""

    document_type: EventDocumentTypeBase = EventDocumentType.workspace
    workspace_id: UUID4
    """The unique identifier of the workspace."""
    workspace_name: str
    """The name of the workspace."""
    workspace_slug: str
    """The slug of the workspace."""


class EventWorkspaceSettingsData(EventDocumentDataBase):
    """Data payload for workspace settings/preferences change events."""

    document_type: EventDocumentTypeBase = EventDocumentType.workspace
    workspace_id: UUID4
    """The unique identifier of the workspace."""
    workspace_name: str | None = None
    """The human-readable name of the workspace."""
    changed_fields: list[str]
    """List of preference fields that were modified (e.g., ['site_title', 'site_logo'])."""
    changed_by_name: str | None = None
    """The full name of the user who changed the settings."""


class EventWebhookData(EventDocumentDataBase):
    """
    Data payload specifically for `webhook_task` events.
    Contains information needed by WebhookEventListener to find and trigger scheduled webhooks.
    """

    document_type: EventDocumentTypeBase = EventDocumentType.generic
    operation: EventOperationBase = EventOperation.info
    webhook_start_dt: datetime
    webhook_end_dt: datetime


# =============================================================================
# Entry Event Data Models
# =============================================================================


class EventEntryData(EventDocumentDataBase):
    """Data payload for entry-related events."""

    document_type: EventDocumentTypeBase = EventDocumentType.entry
    entry_id: UUID4
    """The unique identifier of the entry."""
    entry_title: str
    """The title of the entry."""
    entry_slug: str | None = None
    """The entry's URL slug."""
    entry_type: str | None = None
    """The type/schema of the entry."""
    workspace_id: UUID4
    """The workspace containing the entry."""
    workspace_name: str | None = None
    """The human-readable name of the workspace."""
    author_id: UUID4 | None = None
    """The user who created/modified the entry."""
    author_name: str | None = None
    """The full name of the entry author."""

    # What an update changed. Deliberately SCALAR + bounded (status/title/slug) — never full
    # snapshots or rich/relationship values by value, so the payload stays small and we don't persist
    # content into event_log that the user may later delete. `before`/`after` carry ONLY the changed
    # fields, so `event.after.status == "review"` reads as "status changed to review".
    changed_fields: list[str] = []
    """Names of the (tracked scalar) fields that changed on an update. Empty for create/delete."""
    before: dict = {}
    """Prior scalar values for the changed fields (only). On `entry_deleted` — the row is gone — `before.status`
    is the status the entry had when it was deleted (a published one was on the site, a trashed one was not)."""
    after: dict = {}
    """New scalar values for the changed fields (only)."""


class EventEntryCollectionData(EventEntryData):
    """Data payload for `entry_added_to_collection` / `entry_removed_from_collection`."""

    collection_id: UUID4 | None = None
    """The collection the entry joined or left."""
    collection_name: str | None = None
    """The name of that collection."""


class EventEntryResourceData(EventEntryData):
    """Data payload for `entry_resource_attached` / `entry_resource_detached`."""

    resource_id: UUID4 | None = None
    """The resource that was attached or detached."""
    resource_name: str | None = None
    """The name of that resource."""


class EventEntryTagData(EventEntryData):
    """Data payload for `entry_tag_attached` / `entry_tag_detached`."""

    tag_name: str | None = None
    """The tag that was attached or detached."""


class EventScheduledPublishBlockedData(EventEntryData):
    """Data payload for `entry_scheduled_publish_blocked`: why a due entry hasn't gone out."""

    operation: EventOperationBase = EventOperation.info
    waiting_for: str
    """"requirements" (the publish gate refused it) or "approval" (only approved entries publish on schedule)."""
    reason: str
    """One line: the unmet requirements joined, or "Waiting for approval"."""
    issues: list[str] = []
    """Each unmet requirement, as the publish gate words it."""
    publish_at: datetime | None = None
    """The Scheduled Publish time that has arrived."""


class EventFormSubmissionData(EventDocumentDataBase):
    """Data payload for form submission events."""

    document_type: EventDocumentTypeBase = EventDocumentType.form_submission
    operation: "EventOperation"
    """The operation performed."""
    form_id: UUID4
    """The unique identifier of the form."""
    form_name: str
    """The name of the form."""
    submission_id: UUID4 | None
    """The unique identifier of the submission (if persisted)."""
    submission_data: dict
    """The submitted form data."""
    workspace_id: UUID4
    """The workspace containing the form."""
    workspace_name: str | None = None
    """The human-readable name of the workspace."""
    status: str | None = None
    """Status the submission landed with: ``inbox``, or ``needs_review`` when flagged."""
    flagged: bool = False
    """True when submission protection found the submission suspicious."""
    review_reasons: list[str] = []
    """Why it was flagged (e.g. ``disposable_domain:mailinator.com``); empty when not flagged."""
    ip_address: str | None = None
    """Submitter IP (only when client-info capture is enabled)."""
    user_agent: str | None = None
    """Submitter user agent (only when client-info capture is enabled)."""
    duplicate: bool = False
    """True when the submission came from someone already on file (the type's ``match_field``) and
    updated their entry instead of creating one; ``submission_id`` is then that entry."""
    existing_entry_id: UUID4 | None = None
    """The entry the submission matched by ``match_field``, if any. Set on a duplicate, and on a flagged
    submission that matched (which still lands as a new ``needs_review`` entry)."""
    previous_status: str | None = None
    """The matched entry's status before this submission (e.g. ``published`` = already confirmed);
    None when nothing matched."""


class EventSubmissionSurgeData(EventDocumentDataBase):
    """Data payload for ``submission_surge_detected``."""

    document_type: EventDocumentTypeBase = EventDocumentType.form_submission
    operation: "EventOperation"
    form_id: UUID4
    """The submittable entry type receiving the surge."""
    form_name: str
    workspace_id: UUID4
    workspace_name: str | None = None
    submission_count: int
    """Submissions seen in the window when the threshold was crossed."""
    threshold: int
    window_minutes: int


class EventSecretData(EventDocumentDataBase):
    """Data payload for workspace secret events. The secret VALUE is never included — refs only."""

    document_type: EventDocumentTypeBase = EventDocumentType.secret
    slug: str
    """The secret's reference slug (used in {{SLUG}} interpolation)."""
    name: str | None = None
    """The secret's human-readable label."""
    workspace_id: UUID4
    """The workspace the secret belongs to."""
    workspace_name: str | None = None
    """The human-readable name of the workspace."""


class EventVariableData(EventDocumentDataBase):
    """Data payload for workspace variable events. Variables are plain-text, so the value MAY appear."""

    document_type: EventDocumentTypeBase = EventDocumentType.variable
    slug: str
    """The variable's reference slug (used in {{SLUG}} interpolation)."""
    name: str | None = None
    """The variable's human-readable label."""
    value: str | None = None
    """The variable's plain-text value (variables are not secret)."""
    workspace_id: UUID4
    """The workspace the variable belongs to."""
    workspace_name: str | None = None
    """The human-readable name of the workspace."""


class EventCollectionData(EventDocumentDataBase):
    """Data payload for collection-related events."""

    document_type: EventDocumentTypeBase = EventDocumentType.collection
    collection_id: UUID4
    """The unique identifier of the collection."""
    collection_name: str
    """The name of the collection."""
    workspace_id: UUID4
    """The workspace containing the collection."""
    workspace_name: str | None = None
    """The human-readable name of the workspace."""
    entry_count: int | None = None
    """The number of entries in the collection."""
    is_public: bool | None = None
    """Whether the collection is "Visible to sites" (`is_public`), as of this event."""
    before: dict = {}
    """Prior values of the changed scalar fields an update tracks (only `is_public` today)."""


class EventAssetData(EventDocumentDataBase):
    """Data payload for asset-related events."""

    document_type: EventDocumentTypeBase = EventDocumentType.asset
    asset_id: UUID4
    """The unique identifier of the asset."""
    slug: str
    """The asset slug."""
    name: str
    """The asset name."""
    mime_type: str
    """The MIME type of the asset."""
    asset_type: str
    """The asset type classification (image, document, video, audio, archive, svg, other)."""
    storage_key: str
    """The storage key for the asset."""
    workspace_id: UUID4 | None = None
    """The workspace the asset belongs to."""
    workspace_name: str | None = None
    """The human-readable name of the workspace."""
    uploader_id: UUID4 | None = None
    """The user who uploaded the asset."""
    uploader_name: str | None = None
    """The full name of the uploader."""
    role: str | None = None
    """On asset_attached_to_entry: the role the asset was attached in (hero, gallery…), if any."""
    visible_to_sites: bool | None = None
    """On asset_deleted: whether the publishing API was serving the asset when it went (not in the Trash and
    attached to a published entry, in a public collection, or named by the site settings). None: not recorded."""

    @classmethod
    def from_schema(
        cls,
        asset: "AssetRead",
        *,
        workspace_id: "UUID4 | None" = None,
        workspace_name: str | None = None,
        uploader_id: "UUID4 | None" = None,
        uploader_name: str | None = None,
    ) -> "EventAssetData":
        """
        Create EventAssetData from an AssetRead schema.

        Args:
            asset: AssetRead schema instance
            workspace_id: The workspace ID (optional)
            workspace_name: The workspace name (optional)
            uploader_id: The uploader user ID (optional)
            uploader_name: The uploader full name (optional)

        Returns:
            EventAssetData instance
        """

        return cls(
            operation=EventOperation.info,
            asset_id=asset.id,
            slug=asset.slug,
            name=asset.name,
            mime_type=asset.mime_type,
            asset_type=asset.asset_type,
            storage_key=asset.storage_key,
            workspace_id=workspace_id,
            workspace_name=workspace_name,
            uploader_id=uploader_id,
            uploader_name=uploader_name,
        )


class EventAssetLinkData(EventAssetData):
    """Data payload for `asset_attached_to_entry` / `asset_detached_from_entry`: the asset, and the entry it is about."""

    entry_title: str | None = None
    """The title of that entry."""


class EventMemberData(EventDocumentDataBase):
    """Data payload for workspace member events."""

    document_type: EventDocumentTypeBase = EventDocumentType.member
    workspace_id: UUID4
    """The workspace ID."""
    workspace_name: str | None = None
    """The human-readable name of the workspace."""
    user_id: UUID4
    """The user ID of the member."""
    username: str
    """The username of the member."""
    user_full_name: str | None = None
    """The full name of the member."""
    role: str
    """The role of the member (OWNER, ADMIN, EDITOR, AUTHOR, VIEWER)."""
    previous_role: str | None = None
    """The previous role (for role change events)."""


class EventInvitationData(EventDocumentDataBase):
    """Data payload for invitation events. Never the invitation token or link: anyone holding one joins the workspace,
    and every member can read an event's payload. The invitation email is sent directly with the link."""

    document_type: EventDocumentTypeBase = EventDocumentType.invitation
    invitation_id: UUID4 | None = None
    """The invitation's id (also the event's entity_id)."""
    workspace_id: UUID4
    """The workspace the invitation is for."""
    workspace_name: str | None = None
    """The name of the workspace."""
    inviter_name: str | None = None
    """The name of the user who created the invitation."""
    username: str | None = None
    """The username of the person who accepted (`invitation_accepted`)."""
    user_full_name: str | None = None
    """Their name."""
    invitee_email: str | None = None
    """The email address of the invited user (if applicable)."""
    uses_left: int | None = None
    """The number of remaining uses for the invitation."""


class EventWorkspaceStorageCopyData(EventDocumentDataBase):
    """Data payload for `workspace_storage_copy_started` and `workspace_storage_copy_finished`: a workspace's existing
    files copied into its own bucket. Counts only, plus each failed file (a short list, and the one to act on)."""

    document_type: EventDocumentTypeBase = EventDocumentType.generic
    connection_id: str
    """The bucket connection files go into."""
    location: str
    """What moved files now record: ``ws:<connection id>``."""
    bucket_label: str | None = None
    files: int = 0
    """Files to copy (started)."""
    bytes: int = 0
    """Their size in bytes (started)."""
    moved: int = 0
    already_there: int = 0
    """Files whose copy was already in the bucket (an earlier, interrupted run)."""
    changed_meanwhile: int = 0
    """Files changed or deleted while being copied (left as they were)."""
    failed: int = 0
    failures: list[dict] = []
    """Each failed file: {asset_id, error}."""
    copied_bytes: int = 0
    started_by_name: str | None = None


class EventWorkspaceStorageHealthData(EventDocumentDataBase):
    """Data payload for `workspace_storage_unhealthy` and `workspace_storage_recovered`."""

    document_type: EventDocumentTypeBase = EventDocumentType.generic
    connection_id: str
    location: str
    """``ws:<connection id>``."""
    bucket_label: str | None = None
    error: str | None = None
    """Why the last check failed (unhealthy): the failing step and its plain explanation, never a key."""
    consecutive_failures: int = 0


class EventWorkspaceBackupData(EventDocumentDataBase):
    """Data payload for `workspace_backup_saved` and `workspace_backup_failed`."""

    document_type: EventDocumentTypeBase = EventDocumentType.generic
    bucket_label: str | None = None
    key: str | None = None
    """Where it was saved: ``marvin-backups/<workspace>/<stamp>-<bundle>.zip`` (saved)."""
    size: int = 0
    pruned: int = 0
    """Older backups deleted to keep the workspace's chosen number (saved)."""
    trigger: str = "scheduled"
    """``scheduled`` (the daily bundles task) or ``manual`` (Back up now)."""
    error: str | None = None
    """Why it failed (failed): never a key."""


class EventMcpConnectionData(EventDocumentDataBase):
    """Data payload for `mcp_connection_authorized`, `mcp_connection_revoked` and `mcp_token_reuse_detected`. Never
    a token, a hash or a client secret."""

    document_type: EventDocumentTypeBase = EventDocumentType.generic
    grant_id: str
    client_name: str
    """What the client calls itself (unverified)."""
    redirect_host: str
    """Where the approval was sent back to (verified)."""
    access: str
    """``read`` or ``write``."""
    workspace_id: str
    workspace_name: str | None = None
    user_name: str | None = None
    reason: str | None = None
    """Why it was revoked: user, admin, membership_lost, reuse_detected, code_reuse, client, dev_refresh."""


class EventStorageProviderChangedData(EventDocumentDataBase):
    """Data payload for `storage_provider_changed`: where new uploads went, and go now."""

    document_type: EventDocumentTypeBase = EventDocumentType.generic
    previous_provider: str | None = None
    """The admin's previous choice, None when uploads followed STORAGE_PROVIDER."""
    provider: str | None = None
    """The new choice, None to follow STORAGE_PROVIDER."""
    effective_provider: str
    """Where new uploads go now."""
    changed_by_name: str | None = None
    """The full name of the admin who changed it."""


class EventStoragePublicDomainChangedData(EventDocumentDataBase):
    """Data payload for `storage_public_domain_changed`: a workspace's own public asset domain."""

    document_type: EventDocumentTypeBase = EventDocumentType.generic
    previous_url: str | None = None
    """The previous domain, None for the platform default (STORAGE_REMOTE_PUBLIC_URL)."""
    url: str | None = None
    """The new domain, None for the platform default."""
    changed_by_name: str | None = None
    """The full name of the admin who changed it."""


class EventPlatformSettingsChangedData(EventDocumentDataBase):
    """Data payload for `platform_settings_changed`: which platform setting a super admin changed, and how.
    Never a value that could be a credential (an alert route's arguments are named, not shown)."""

    document_type: EventDocumentTypeBase = EventDocumentType.generic
    setting: str
    """The platform setting's key, e.g. `platform_alerts`."""
    changes: list[str] = []
    """What changed, one line each, e.g. `Backup recovered: off`."""
    changed_by_name: str | None = None
    """The full name of the admin who changed it."""


class EventBackupData(EventDocumentDataBase):
    """Data payload for `backup_completed` / `backup_failed`: one backup target's run (or its absence).

    Sent by the backend's backup health check (services/backup_health) from the `backup_runs` rows the
    backup CronJobs write, so it never carries a credential: the target's name, type and `describe()`,
    sizes, counts and a scrubbed error."""

    document_type: EventDocumentTypeBase = EventDocumentType.generic
    target_name: str
    """The chart's backup.targets[].name, e.g. `r2`."""
    target_type: str
    """`local`, or a storage plugin's target slug, e.g. `s3`."""
    status: str
    """The run's status: ok, partial, failed, or missed (no successful run in time)."""
    reason: str
    """Why the event was sent: completed, recovered (the first ok run after failed, partial or overdue
    ones), failed, partial (the database was saved, another step failed) or overdue. Failed and partial
    are sent once per incident, not for each retry."""
    run_id: UUID4 | None = None
    location: str | None = None
    """Where the target writes, e.g. `s3://marvin-backups (….r2.cloudflarestorage.com)`; never a credential."""
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_seconds: float | None = None
    duration: str | None = None
    """The run's duration for people, e.g. `8.7s`."""
    db_bytes: int | None = None
    backup_size: str | None = None
    """The database backup's size for people, e.g. `7.4 MB`."""
    error_message: str | None = None
    """What went wrong (failed, partial, overdue)."""
    last_success_at: datetime | None = None
    """The last successful run's start (overdue: how long it has been)."""
    schedule: str | None = None
    time_zone: str | None = None


class EventAPITokenData(EventDocumentDataBase):
    """Data payload for personal API token events. Never the token value or its hash."""

    document_type: EventDocumentTypeBase = EventDocumentType.api_token
    token_id: UUID4
    """The unique identifier of the API token."""
    token_name: str
    """The name of the API token."""
    user_id: UUID4
    """The user who owns the token."""
    user_name: str | None = None
    """The owner's full name (or username)."""
    token_prefix: str | None = None
    """The prefix of the token (for identification)."""


class EventWebhookConfigData(EventDocumentDataBase):
    """Data payload for `webhook_created` / `webhook_updated` / `webhook_deleted`: an outgoing webhook's settings.
    Never its URL or headers (either can carry a credential)."""

    document_type: EventDocumentTypeBase = EventDocumentType.webhook
    webhook_id: UUID4
    """The outgoing webhook."""
    webhook_name: str | None = None
    """Its name."""
    webhook_type: str
    """Its type (event_driven, workflow, generic, …)."""
    enabled: bool
    """Whether it is switched on."""
    subscribed_events: list[str] = []
    """The event types it is subscribed to (event-driven webhooks)."""
    changed_by_name: str | None = None
    """Who created, changed or deleted it."""


class EventWebhookDeliveryData(EventDocumentDataBase):
    """Data payload for `webhook_delivery_failed`: one delivery that failed after its retries.
    Never the URL, headers, request body or response body."""

    document_type: EventDocumentTypeBase = EventDocumentType.webhook
    operation: EventOperationBase = EventOperation.info
    webhook_id: UUID4
    """The outgoing webhook."""
    webhook_name: str | None = None
    """Its name."""
    delivered_event_type: str | None = None
    """The event it was delivering (webhook_task for a scheduled or test send)."""
    status_code: int | None = None
    """The HTTP status of the last attempt, when the host answered."""
    error_message: str
    """What went wrong on the last attempt (an HTTP status or the kind of connection error)."""
    attempts: int
    """How many attempts were made."""


class EventDeploymentData(EventDocumentDataBase):
    """Data payload for site deployment events."""

    document_type: EventDocumentTypeBase = EventDocumentType.deployment
    workspace_id: UUID4
    """The workspace being deployed."""
    workspace_name: str | None = None
    """The human-readable name of the workspace."""
    deployment_id: str | None = None
    """The unique identifier of the deployment."""
    site_url: str | None = None
    """The URL of the deployed site."""
    triggered_by: UUID4 | None = None
    """The user who triggered the deployment — None when a host reported it (a deploy notification webhook)."""
    triggered_by_name: str | None = None
    """The full name of the user who triggered the deployment."""
    status: str | None = None
    """The status of the deployment (started, completed, failed)."""
    error_message: str | None = None
    """Error message if deployment failed."""


class SiteRebuildChange(_MarvinModel):
    """One content change a coalesced site rebuild covers (marvin.services.site_rebuild)."""

    label: str
    """What changed, worded like the event log (e.g. "Entry 'Summer menu' published")."""
    event: str | None = None
    """The event type name that queued it (e.g. entry_published); None for a manual/workflow request."""
    entity_type: str | None = None
    """What kind of thing changed (entry, collection, asset, resource, workspace), when known."""
    entity_id: str | None = None
    """Its id, when known — the admin links an entry change to the entry."""


class EventSiteRebuildData(EventDocumentDataBase):
    """Data payload for the `webhook_triggered` event a coalesced site rebuild sends."""

    document_type: EventDocumentTypeBase = EventDocumentType.deployment
    operation: EventOperationBase = EventOperation.info
    workspace_id: UUID4
    """The workspace whose site is being rebuilt."""
    request_count: int
    """How many rebuild requests this one build covers — can exceed len(changes)."""
    changes: list[SiteRebuildChange] = []
    """The changes it covers, newest last, capped (repeat edits of one thing collapse to one line)."""


class EventSiteRebuildQueuedData(EventDocumentDataBase):
    """Data payload for `site_rebuild_queued`: a request opened a new coalesced rebuild batch."""

    document_type: EventDocumentTypeBase = EventDocumentType.deployment
    operation: EventOperationBase = EventOperation.info
    workspace_id: UUID4
    """The workspace whose site will be rebuilt."""
    reason: str | None = None
    """Why the first request asked for a rebuild (e.g. "content change: …", "scheduled")."""
    change: SiteRebuildChange | None = None
    """The first change the batch covers, when the request said what changed."""
    quiet_seconds: int
    """The batch is sent once requests have been quiet this long (SITE_REBUILD_QUIET_SECONDS)."""
    max_wait_seconds: int
    """…or at the latest this long after the first request (SITE_REBUILD_MAX_WAIT_SECONDS)."""
    queued_at: datetime
    """When the first request arrived."""
    expected_send_at: datetime
    """queued_at + quiet_seconds — when it goes out if nothing else joins it."""


class EventAPIClientData(EventDocumentDataBase):
    """Data payload for API client events."""

    document_type: EventDocumentTypeBase = EventDocumentType.api_client
    api_client_id: UUID4
    """The unique identifier of the API client."""
    api_client_name: str
    """The name of the API client."""
    api_client_slug: str
    """The slug of the API client."""
    workspace_id: UUID4
    """The workspace the API client belongs to."""
    workspace_name: str | None = None
    """The human-readable name of the workspace."""
    permissions: dict
    """The permissions granted to the API client."""
    enabled: bool
    """Whether the API client is enabled."""
    token_prefix: str | None = None
    """The prefix of the token (for token rotation events)."""
    created_by_name: str | None = None
    """The full name of the user who created/manages the API client."""


class EventEmailTemplateData(EventDocumentDataBase):
    """Data payload for system email template lifecycle events."""

    document_type: EventDocumentTypeBase = EventDocumentType.generic
    template_id: str
    """The unique identifier of the email template."""
    template_type: str | None = None
    """The template's type/slug (e.g. "welcome", "password_reset")."""
    system_template: bool = True
    """Whether this is a system (non-workspace) template."""
    workspace_id: UUID4 | None = None
    """The workspace the template belongs to (None for system templates)."""


class EventIncomingWebhookData(EventDocumentDataBase):
    """Data payload for an `incoming_webhook` event.

    Carries which ingress webhook fired plus the raw request `payload`, so an automation's
    `incoming_webhook` trigger can key on the webhook slug and its conditions/actions can reach the
    body via `$event.payload.*`.
    """

    document_type: EventDocumentTypeBase = EventDocumentType.generic
    operation: EventOperationBase = EventOperation.info
    webhook_id: UUID4
    """The incoming webhook that received the request."""
    webhook_slug: str
    """The webhook's slug — an `incoming_webhook` trigger may target it by slug."""
    webhook_name: str
    """The webhook's human-readable name."""
    payload: dict = {}
    """The parsed JSON request body (empty dict if none / unparseable)."""
    source_ip: str | None = None
    """The caller's IP address, best-effort."""
    workspace_id: UUID4
    """The workspace the webhook belongs to."""


class EventCustomData(EventDocumentDataBase):
    """Data payload for a workspace's own `custom.<name>` event (services/events/custom_events.py).

    `payload` holds the fields the event was registered with, typed (string, number, boolean, date); a workflow
    reads it as `$event.payload.*`, a subscription receives it in `documentData.payload`.
    """

    document_type: EventDocumentTypeBase = EventDocumentType.generic
    operation: EventOperationBase = EventOperation.info
    event_name: str
    """The event's name without the prefix (`milestone` for `custom.milestone`)."""
    payload: dict = {}
    """The registered fields' values; a field the sender left empty is left out."""
    workspace_id: UUID4
    """The workspace that registered the event."""


class EventEntryTypeData(EventDocumentDataBase):
    """Data payload for entry type events."""

    document_type: EventDocumentTypeBase = EventDocumentType.entry_type
    entry_type_id: UUID4
    """The unique identifier of the entry type."""
    entry_type_name: str
    """The name of the entry type."""
    entry_type_slug: str
    """The slug of the entry type."""
    workspace_id: UUID4
    """The workspace the entry type belongs to."""
    workspace_name: str | None = None
    """The human-readable name of the workspace."""
    description: str | None = None
    """The description of the entry type."""


class EventResourceData(EventDocumentDataBase):
    """Data payload for resource events."""

    document_type: EventDocumentTypeBase = EventDocumentType.resource
    resource_id: UUID4
    """The unique identifier of the resource."""
    resource_name: str
    """The name of the resource."""
    resource_slug: str
    """The slug of the resource."""
    resource_type: str
    """The type of resource (fabric, tool, supplier, etc.)."""
    workspace_id: UUID4
    """The workspace the resource belongs to."""
    workspace_name: str | None = None
    """The human-readable name of the workspace."""
    url: str | None = None
    """The external URL of the resource."""
    visible_to_sites: bool | None = None
    """On resource_deleted: whether the publishing API was serving the resource when it went (not in the Trash and
    attached to a published entry or in a public collection). None: not recorded."""


class EventTrashEmptiedData(EventDocumentDataBase):
    """Data payload for `trash_emptied`: items deleted forever from a workspace's Trash in one go — someone's Empty
    trash (``how: emptied``, the event's user is who) or the hourly auto-empty (``how: auto_empty``). Each item also
    sends its own ``entry_deleted`` / ``asset_deleted`` / ``resource_deleted``."""

    document_type: EventDocumentTypeBase = EventDocumentType.generic
    workspace_id: UUID4
    workspace_name: str | None = None
    how: str
    """``emptied`` (Empty trash) or ``auto_empty`` (items past the workspace's auto-empty setting)."""
    total: int
    """Entries, assets and resources together."""
    entries: int = 0
    assets: int = 0
    resources: int = 0
    trash_collection_id: UUID4 | None = None
    """The workspace's Trash (the system collection)."""


class EventEntriesBulkDeletedData(EventDocumentDataBase):
    """Data payload for `entries_bulk_deleted`: the entries a saved search selected, moved to the Trash (``mode: trash``)
    or deleted for good (``mode: permanent``) in one bulk delete (services/entries/bulk_delete.py). The entries send no
    ``entry_trashed`` / ``entry_deleted`` of their own: this one event stands for all of them."""

    document_type: EventDocumentTypeBase = EventDocumentType.generic
    workspace_id: UUID4
    workspace_name: str | None = None
    mode: str
    """``trash`` (restorable from the Trash) or ``permanent``."""
    total: int
    """How many entries went."""
    by_type: dict[str, int] = {}
    """Entry type slug → how many of that type went."""
    description: str | None = None
    """What the caller said the entries were (e.g. what an import made for a story)."""
    complete: bool = True
    """False when the job stopped part way (an error): ``total`` is what went before it stopped."""


class EventEntryTemplateAppliedData(EventDocumentDataBase):
    """Data payload for `entry_template_applied`: a template made entries from pictures and/or filled existing ones, in
    one go (services/entries/templates.py). The entries send no ``entry_created`` / ``entry_updated`` of their own: this
    one event stands for all of them."""

    document_type: EventDocumentTypeBase = EventDocumentType.generic
    workspace_id: UUID4
    workspace_name: str | None = None
    entry_type: str
    """The entry type's slug."""
    template: str
    """The template's slug."""
    template_name: str | None = None
    created: int = 0
    """How many entries were made."""
    updated: int = 0
    """How many existing entries were filled."""
    entry_ids: list[str] = []
    """The entries made and filled."""


class EventTrashAutoEmptyData(EventDocumentDataBase):
    """Data payload for `trash_auto_empty_soon`: what the workspace's Trash auto-empty will delete forever within
    the next 24 hours (services/trash.py remind_auto_empty), sent at most once a day per workspace."""

    document_type: EventDocumentTypeBase = EventDocumentType.generic
    workspace_id: UUID4
    workspace_name: str | None = None
    total: int
    """Entries, assets and resources together."""
    entries: int = 0
    assets: int = 0
    resources: int = 0
    days: int
    """The workspace's effective auto-empty setting: items go this many days after they were trashed."""
    trash_collection_id: UUID4 | None = None
    """The workspace's Trash (the system collection the admin opens)."""


class EventScheduledTaskData(EventDocumentDataBase):
    """Data payload for scheduled task events."""

    document_type: EventDocumentTypeBase = EventDocumentType.generic
    task_id: UUID4
    """The unique identifier of the scheduled task."""
    task_name: str
    """The name of the scheduled task."""
    task_slug: str
    """The slug of the scheduled task."""
    task_type: str
    """The type of task (e.g., 'publish', 'cleanup')."""
    workspace_id: UUID4 | None = None
    """The workspace the task belongs to (None for system tasks)."""
    workspace_name: str | None = None
    """The human-readable name of the workspace."""
    enabled: bool = True
    """Whether the task is enabled."""
    next_run_at: datetime | None = None
    """Next scheduled execution time."""
    last_status: str | None = None
    """Status of last execution."""
    consecutive_failures: int | None = None
    """On a failure: how many runs in a row have now failed (1 = the first)."""
    transient: bool | None = None
    """On a failure: a network blip (a timeout, a dropped connection) rather than a real error."""
    error_message: str | None = None
    """On a failure: what went wrong (the first 500 characters), for a workflow's `${event.error_message}`."""
    alert_deferred: bool | None = None
    """On a failure: a blip not announced yet — failing for under ten minutes with the next run due within ten
    (services/scheduled_tasks/blips.py). Notifications and the bell skip it; the event log keeps it."""

    @classmethod
    def from_model(cls, task: "ScheduledTaskModel", workspace_name: str | None = None) -> "EventScheduledTaskData":
        """
        Create EventScheduledTaskData from a ScheduledTaskModel.

        Args:
            task: ScheduledTaskModel instance
            workspace_name: Human-readable workspace name (optional)

        Returns:
            EventScheduledTaskData instance
        """

        return cls(
            operation=EventOperation.info,
            task_id=task.id,
            task_name=task.name,
            task_slug=task.slug,
            task_type=task.task_type,
            workspace_id=task.group_id,
            workspace_name=workspace_name,
            enabled=task.enabled,
            next_run_at=task.next_run_at,
            last_status=task.last_status,
        )


class EventAIOperationData(EventDocumentDataBase):
    """Data payload for AI operation execution events (executed / failed)."""

    document_type: EventDocumentTypeBase = EventDocumentType.ai
    operation: EventOperationBase = EventOperation.info
    operation_slug: str
    """The AI operation that ran (e.g. 'generate-summary')."""
    provider_type: str
    """The provider used (openai, anthropic, google, ...)."""
    model_id: str
    """The model used."""
    status: str
    """Execution status (completed | failed)."""
    execution_id: UUID4 | None = None
    """The ai_executions row id."""
    entity_type: str | None = None
    """The target entity type (entry, asset, resource, ...)."""
    entity_id: UUID4 | None = None
    """The target entity id."""
    total_tokens: int | None = None
    """Total tokens used."""
    estimated_cost_usd: float | None = None
    """Estimated cost in USD."""
    error_message: str | None = None
    """Error detail when status is failed."""
    workspace_id: UUID4
    """The workspace the operation ran in."""
    workspace_name: str | None = None
    """The human-readable name of the workspace."""


class EventWorkflowApprovalData(EventDocumentDataBase):
    """Data payload for a workflow run waiting at an Approval step (workflow_approval_requested) and its outcome
    (workflow_approval_decided)."""

    document_type: EventDocumentTypeBase = EventDocumentType.generic
    operation: EventOperationBase = EventOperation.info
    approval_id: UUID4
    automation_id: UUID4
    automation_name: str | None = None
    automation_slug: str | None = None
    message: str
    """What the approvers are asked."""
    min_role: int
    """Who may decide: a member at this workspace role rank or above."""
    status: str
    """pending | approved | denied | expired | stale"""
    entry_id: UUID4 | None = None
    expires_at: str | None = None
    note: str | None = None
    edited_fields: list[str] | None = None
    """The boxes (`fields`) the approver changed: their names only — the texts stay on the approval."""


class EventWorkflowAlertData(EventDocumentDataBase):
    """Data payload for a workflow's own alert (workflow_alert): what it says up front, and the details it opens to."""

    document_type: EventDocumentTypeBase = EventDocumentType.generic
    operation: EventOperationBase = EventOperation.info
    automation_id: UUID4 | None = None
    automation_name: str | None = None
    automation_slug: str | None = None
    title: str
    level: str = "info"
    """info, warning or error."""
    message: str | None = None
    details: str | None = None
    """The longer part, shown when the alert is expanded."""
    link: str | None = None
    """A page in the admin (a path) or a web address."""
    entry_id: UUID4 | None = None


class EventAIApprovalData(EventDocumentDataBase):
    """Data payload for an agent run that paused for the user's approval (approval_requested), and
    for the decision (approval_granted / approval_rejected)."""

    document_type: EventDocumentTypeBase = EventDocumentType.ai
    operation: EventOperationBase = EventOperation.info
    agent_slug: str
    """The agent whose run is waiting."""
    thread_id: UUID4
    """The Ask thread the paused run is parked on."""
    execution_id: UUID4 | None = None
    """The ai_executions row of the run."""
    calls: list[dict] = []
    """The tool calls in question: [{id, tool, arguments}]."""
    decisions: dict[str, str] | None = None
    """On granted/rejected: {call id: approve | deny}. A specialist's call is keyed by its path (`c1/c7`)."""
    via_agent: str | None = None
    """When every call in the event belongs to one specialist Marvin handed off to: its slug."""
    child_thread_id: UUID4 | None = None
    """That specialist's thread (where its paused run is parked)."""
    child_execution_id: UUID4 | None = None
    """That specialist's ai_executions row."""
    decided_by: UUID4 | None = None
    """On granted/rejected: the user who decided (None when the system ended it, e.g. expiry)."""
    surface: str | None = None
    """On granted/rejected: where the decision was taken (ask_page, bubble, …)."""
    reason: str | None = None
    """On rejected without a user's decision: abandoned | expired | no_longer_permitted."""
    workspace_id: UUID4
    """The workspace the run is in."""
    workspace_name: str | None = None
    """The human-readable name of the workspace."""


class EventAIEmbeddingsData(EventDocumentDataBase):
    """Data payload for AI embedding reindex events."""

    document_type: EventDocumentTypeBase = EventDocumentType.ai
    operation: EventOperationBase = EventOperation.info
    model_id: str
    """The embedding model used."""
    entities_indexed: int
    """Number of entities embedded."""
    chunks_indexed: int
    """Number of chunks embedded."""
    skipped: int = 0
    """Items unchanged since their last embedding (not re-embedded)."""
    failed: int = 0
    """Items that could not be embedded."""
    error: str | None = None
    """The first failure message, when any failed."""
    workspace_id: UUID4
    """The workspace reindexed."""
    workspace_name: str | None = None
    """The human-readable name of the workspace."""


class EventAutomationData(EventDocumentDataBase):
    """Data payload for automation lifecycle events (automation_started / automation_ran / automation_failed).

    Carries which Flavor B automation ran so chained / on-error triggers can key on it, and the run's
    id so the start and end of one run can be paired (the activity toaster updates one toast per run).
    """

    document_type: EventDocumentTypeBase = EventDocumentType.ai
    operation: EventOperationBase = EventOperation.info
    automation_id: UUID4
    """The automation that ran (or failed)."""
    automation_slug: str
    """The automation's slug — chained/on-error triggers may target it by slug."""
    ok: bool = True
    """Whether the pipeline completed (True) or a step failed (False)."""
    error: str | None = None
    """Failure detail, when ok is False."""
    workspace_id: UUID4 | None = None
    execution_id: UUID4 | None = None
    """The run's id — its automation_executions row, or a fresh id when the run isn't recorded.
    The same on automation_started and on the automation_ran / automation_failed that ends it."""
    automation_name: str | None = None
    """The automation's display name."""
    trigger: str | None = None
    """What started the run: manual, schedule, chat, event, incoming_webhook, chained or on_error."""
    target_count: int | None = None
    """For a target-query run, how many entries it acts on; None for a single-context run."""
    trigger_entity_type: str | None = None
    """What the triggering event was about (entry, incoming_webhook, automation, …) — the run's
    related subject beside the workflow itself. None for a manual / scheduled run."""
    trigger_entity_id: uuid.UUID | None = None
    """Its id (any UUID version, so an odd id never costs the run its event)."""
    trigger_entity_label: str | None = None
    """Its name as the run saw it (an entry's title, a webhook's name), for display."""
    steps: list[dict] = []
    """On automation_ran / automation_failed: what each step did, in order — ``{kind, target,
    outcome, ok, count}``, repeats across a target query's rows collapsed into one line with a count;
    ``on_failure: true`` marks a step the definition's on_failure list ran after a step failed."""
    handled: bool = False
    """On automation_failed: every failure in the run was taken care of by the integration's error
    policy (sent to review, retry scheduled, …) — still a failure, but nobody needs to act on it."""
    handling: list[str] = []
    """On automation_failed: how the policy handled each failure, e.g. "handled by Square: sent to review"."""
    retry_attempt: int | None = None
    """When the run is a retry of an earlier failed step: which retry it is (1-based)."""


class EventAutomationToggledData(EventDocumentDataBase):
    """Data payload for automation_enabled / automation_disabled and integration_action_enabled /
    integration_action_disabled: who switched which automation, from where, and whether it will now run."""

    document_type: EventDocumentTypeBase = EventDocumentType.integration
    operation: EventOperationBase = EventOperation.update
    kind: str
    """workflow | integration_action"""
    automation_id: UUID4
    """The workflow, or the integration action's subscription row."""
    name: str
    """The workflow's name, or "<integration> → <action>"."""
    enabled: bool
    """The new switch position."""
    effective: bool
    """Whether it will now actually run: an integration action also needs its integration switched on."""
    reacts_to: str | None = None
    """The event type it reacts to (a workflow with another trigger: its trigger type)."""
    source_blueprint: str | None = None
    """The integration blueprint that installed it, if one did."""
    via: str
    """agent | ui (the admin pages and the API share the routes, so ui covers both)"""
    reason: str | None = None
    """The agent's stated reason, when an agent made the change."""
    workspace_id: UUID4 | None = None


class EventIntegrationAttentionData(EventDocumentDataBase):
    """Data payload for integration_attention_needed / integration_attention_resolved.

    ``summary`` is the ready-made one-line text a Slack or Apprise subscription sends (`{{summary}}`);
    ``channels`` names the notification channels and subscription rows the alert went out through, so
    the "resolved" notice goes back through exactly those.
    """

    document_type: EventDocumentTypeBase = EventDocumentType.integration
    operation: EventOperationBase = EventOperation.info
    alert_id: UUID4
    integration_id: UUID4
    integration_slug: str
    integration_name: str | None = None
    provider: str
    """The provider's registry key, e.g. 'square'."""
    provider_name: str | None = None
    """The provider's display name, e.g. 'Square'."""
    code: str
    """The provider's error code, e.g. 'auth'."""
    error: str | None = None
    """The latest failure's message (None on resolved)."""
    count: int = 1
    """Failures counted since the alert opened."""
    first_at: datetime | None = None
    last_at: datetime | None = None
    reminder: bool = False
    """True when this is a reminder for an alert that is still open."""
    resolution: str | None = None
    """On resolved: check | action | manual."""
    title: str
    """Short heading, e.g. "Square needs attention"."""
    summary: str
    """One line with the detail, for chat/notification channels."""
    channels: dict = {}
    """{"notify": [notification channels], "email": [subscription ids], "integration": [subscription ids]} — where the alert went."""
    settings_url: str | None = None
    """Where to look: the workspace's Settings → Integrations page."""
    workspace_id: UUID4


class EventSocialAuthor(_MarvinModel):
    """Who wrote a comment, as the network says: any of these may be None."""

    id: str | None = None
    handle: str | None = None
    name: str | None = None


class EventSocialCommentData(EventDocumentDataBase):
    """Data payload for social_comment_received: one new item from a connected network's ``social.comments``, as the
    plugin normalised it, plus the connection it came through. A workflow reads it as ``${event.<field>}`` and replies
    with ``{"integration": "${event.integration}", "capability": "social.reply", "args": {"comment_id": "${event.id}"}}``."""

    document_type: EventDocumentTypeBase = EventDocumentType.integration
    operation: EventOperationBase = EventOperation.info
    id: str
    """The item's id on its network: the ``comment_id`` every engagement capability takes."""
    kind: str
    """comment | reply | mention."""
    post_id: str | None = None
    post_url: str | None = None
    author: EventSocialAuthor = Field(default_factory=EventSocialAuthor)
    text: str = ""
    created_at: str | None = None
    """When it was written (ISO 8601, UTC), as the network gave it."""
    url: str | None = None
    """The item's own address."""
    network: str
    """The network's name, e.g. "instagram"."""
    integration: str
    """The connection's slug: what a step's ``integration`` names."""
    bucket: str | None = None
    """What it needs, when Marvin sorted it on arrival: keyword (it hit a rule's keyword) or support (only emoji, tags or a few
    words of praise); empty while unsorted (services/integrations/social_buckets.py)."""
    integration_id: UUID4


class EventAIBudgetData(EventDocumentDataBase):
    """Data payload for AI budget / quota events (threshold, exceeded, provider quota)."""

    document_type: EventDocumentTypeBase = EventDocumentType.ai
    operation: EventOperationBase = EventOperation.info
    reason: str
    """What triggered it: 'monthly_cost' | 'provider_quota' | 'unpriced_model'."""
    current_value: float | None = None
    """Current spend (USD) for cost events."""
    limit_value: float | None = None
    """The configured limit (USD) for cost events."""
    percent: float | None = None
    """Percent of the limit reached."""
    provider_type: str | None = None
    """The provider involved (for provider_quota, unpriced_model)."""
    model_id: str | None = None
    """The model involved (for unpriced_model)."""
    operation_slug: str | None = None
    """The operation that triggered it (for provider_quota)."""
    detail: str | None = None
    """Human-readable detail / provider error text."""
    workspace_id: UUID4
    """The workspace this pertains to."""
    workspace_name: str | None = None
    """The human-readable name of the workspace."""


class EventBusMessage(_MarvinModel):
    """
    Pydantic model for the user-facing message content within an event.
    Includes a title and a body for the notification.
    """

    title: str
    """The title of the event message (e.g., for a notification header)."""
    body: str = ""
    """The main body content of the event message. Defaults to an empty string."""

    @classmethod
    def from_type(cls, event_type: EventTypeBase, body: str = "") -> "EventBusMessage":
        """
        Factory method to create an `EventBusMessage` from an `EventTypes` enum member.
        The title is the event catalog's display name (`event_title`), else generated by formatting
        the enum member's name (replacing underscores with spaces and title-casing).

        Args:
            event_type (EventTypes): The enum member representing the type of event.
            body (str, optional): The body content for the message. Defaults to "".

        Returns:
            EventBusMessage: A new instance of `EventBusMessage`.
        """
        # Imported here: the catalog is plain data, but event_types is imported by nearly everything.
        from marvin.services.events.event_catalog import event_title

        # The catalog's name (webhook_triggered -> "Site Rebuild Sent"), else one generated from the
        # type's name (e.g., user_signup -> "User Signup").
        title = event_title(event_type.name) or event_type.name.replace("_", " ").title()
        return cls(title=title, body=body)

    @field_validator("body", mode="before")  # Run before Pydantic's own validation
    @classmethod
    def ensure_body_is_not_empty(cls, v: str | None) -> str:
        """
        Pydantic validator to ensure the 'body' field is not empty.

        If the body is empty or None, it defaults to the string "generic". Downstream
        consumers (e.g. notification integrations) treat "generic" as "no body".

        Args:
            v (str | None): The input value for the 'body' field.

        Returns:
            str: The validated (and potentially defaulted) body string.
        """
        return v if v and v.strip() else "generic"  # Ensure non-empty and not just whitespace


EMPTY_BODY = "generic"
"""What an `EventBusMessage` holds for no body (webhook payloads carry it); templates and the log read it as empty."""


class Event(_MarvinModel):
    """
    The main Pydantic model representing an event to be dispatched via the event bus.

    Encapsulates the message content, event type, source integration ID,
    and any associated document data. Event ID and timestamp are automatically
    generated upon instantiation.
    """

    message: EventBusMessage
    """The user-facing message content of the event."""
    event_type: EventTypeBase  # Should be EventTypes for specific values
    """The type of the event (e.g., user_signup, test_message)."""
    integration_id: str
    """An identifier for the system or integration that generated the event."""

    # `SerializeAsAny` allows `document_data` to be any subclass of `EventDocumentDataBase`
    # and be correctly serialized/deserialized by Pydantic if `type` field is used for discrimination.
    document_data: SerializeAsAny[EventDocumentDataBase] | None  # Made optional
    """
    The data payload associated with the event. Its specific schema depends on
    the `event_type` and `document_data.document_type`. Can be None.
    """

    # Fields automatically set at instantiation
    covered_by: tuple[str, ...] = Field(default=(), exclude=True)
    """Event types that already put this in the Event Log. The event is still dispatched to everything that reacts; the
    log skips it when the workspace records any of these. Not part of the payload."""
    event_id: UUID4 = Field(default_factory=uuid.uuid4)
    """A unique identifier for this specific event instance."""
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    """Timestamp (UTC) of when the event object was created."""

    # Core identifiers for audit and filtering
    workspace_id: UUID4 | None = None
    """The workspace this event pertains to (None for system-wide events, e.g. system scheduled tasks)."""
    user_id: UUID4 | None = None
    """The user who triggered this event (None for system events)."""
    app_account_id: UUID4 | None = None
    """The site person it was done for, when that was not a Marvin user (core/acting.py). Read by `dispatch` from the ambient scope."""
    entity_id: UUID4 | None = None
    """The ID of the primary entity this event is about (entry, asset, etc.)."""
    entity_type: str | None = None
    """The type of the primary entity (entry, asset, workspace, etc.)."""
    reaction_depth: int = 0
    """How many automation/reaction hops produced this event. A user/system action starts at 0; an
    automation's `emit_event`/write-back re-dispatches at depth+1. The automation listener refuses to
    react past a cap, so data-defined automations that emit events can't cascade infinitely."""
    correlation_id: str | None = None
    """Id shared by every event + execution in one causal chain (see services/event_bus_service/
    correlation.py). Set by `dispatch` from the ambient correlation scope, so a whole reaction cascade
    threads under one id. None only for events built outside `dispatch`."""
    caused_by_workflows: list[str] = Field(default_factory=list)
    """The workflows (automation ids) whose runs sent this event, read by `dispatch` from the runs on the call stack
    (correlation.workflows_running). Empty for what no workflow did. A failed delivery of this event can happen after
    the run ended; it is announced with these, so the workflows that caused it don't answer it."""

    @field_serializer("event_type", when_used="json")
    def _event_type_name(self, value) -> str:
        """The name, not the enum's ordinal (which moves when a member is added): stored rows and payloads are read by it."""
        return getattr(value, "name", value)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """
        Initializes an Event instance.

        Event ID and timestamp are automatically generated if not provided.
        The `super().__init__` handles Pydantic model initialization with `kwargs`.
        `*args` is included for flexibility but typically not used with Pydantic.
        """
        # Pydantic v2 handles default_factory for event_id and timestamp automatically.
        # Explicit setting in __init__ is more of a Pydantic v1 pattern or for complex defaults.
        # If `event_id` and `timestamp` are meant to be overridable via kwargs but default
        # if not given, Field(default_factory=...) is the idiomatic Pydantic v2 way.
        # The original code had them as `None` initially then set in `__init__`.
        # With `default_factory` in field definitions, this explicit __init__ for them is not strictly needed
        # unless there's logic before `super().__init__` that they depend on, which isn't the case here.
        super().__init__(*args, **kwargs)
        # If event_id or timestamp were passed in kwargs, super().__init__ would have set them.
        # If not, default_factory would be used.
        # This re-assignment ensures they are always set, overriding any potential None from kwargs
        # if the fields were not Optional[None] = Field(default=None) but just Optional[None].
        # Given default_factory, this is fine but slightly redundant unless kwargs might pass `None`.
        if self.event_id is None:  # Should not be None due to default_factory
            self.event_id = uuid.uuid4()
        if self.timestamp is None:  # Should not be None due to default_factory
            self.timestamp = datetime.now(UTC)


# A payload's own id field → the entity type it names, in precedence order (an asset attached to an
# entry is about the entry).
_DOCUMENT_ID_FIELDS = (
    ("entry_id", "entry"),
    ("collection_id", "collection"),
    ("asset_id", "asset"),
    ("api_client_id", "api_client"),
)


def event_entity(event: Any) -> tuple[str | None, Any]:
    """The (entity_type, entity_id) an event is about, as the event log records it.

    Read from the document data's id field, overridden by the event's own entity_type/entity_id when
    set. Shared so everything that points back at the changed thing (the audit log, the site-rebuild
    change list) agrees on what that thing is.
    """
    entity_type: str | None = None
    entity_id: Any = None
    data = getattr(event, "document_data", None)
    if data:
        # Most payloads carry a workspace_id beside their own id, so the subject is looked up by its
        # own id field first and by document type last — never "has a workspace_id, so a workspace".
        for field, kind in _DOCUMENT_ID_FIELDS:
            if hasattr(data, field):
                entity_type, entity_id = kind, getattr(data, field)
                break
        else:
            document_type = getattr(getattr(data, "document_type", None), "value", None)
            if document_type == "workspace" and hasattr(data, "workspace_id"):
                entity_type, entity_id = "workspace", data.workspace_id
            elif document_type == "member" and hasattr(data, "user_id"):
                entity_type, entity_id = "member", data.user_id
    if getattr(event, "entity_id", None):
        entity_id = event.entity_id
    if getattr(event, "entity_type", None):
        entity_type = event.entity_type
    return entity_type, entity_id
