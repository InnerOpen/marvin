"""
Event catalog — the one list of facts about each event type.

Each entry describes:
  - name: human-readable event name
  - description: what triggers this event
  - category: grouping for the UI
  - variables: {{slug}} values available in templates/notifications
  - enabled: whether this event is available for subscription
  - scope: "workspace" (shown in the workspace's Event Log) or "platform" (the admin Events page)
  - triggerable / trigger_group: whether a workflow can start on it, and under which heading the builder lists it
  - emittable: whether a workflow's Emit event step may send it
  - sent_by: what in Marvin sends it; leads_to: the events it causes through Marvin's own code
  - alias_of: an old name for another type; hidden: nothing sends it or it's an alias, so it's never shown

Everything else that needs one of these lists reads it from here (the workflow trigger allowlist, the
emit_event action, the builder's menus); tests/test_event_catalog_facts.py keeps them honest.
"""

from dataclasses import dataclass, field
from typing import Any, Literal

from marvin.services.event_bus_service.event_types import (
    EventAIApprovalData,
    EventAIBudgetData,
    EventAIEmbeddingsData,
    EventAIOperationData,
    EventAPIClientData,
    EventAPITokenData,
    EventAppAccountData,
    EventAppFileData,
    EventAppRecordData,
    EventAppUsageData,
    EventAssetData,
    EventAssetLinkData,
    EventAutomationData,
    EventAutomationToggledData,
    EventBackupData,
    EventCollectionData,
    EventDeploymentData,
    EventDocumentDataBase,
    EventEmailTemplateData,
    EventEntriesBulkDeletedData,
    EventEntryCollectionData,
    EventEntryData,
    EventEntryResourceData,
    EventEntryTagData,
    EventEntryTemplateAppliedData,
    EventEntryTypeData,
    EventFormSubmissionData,
    EventIncomingWebhookData,
    EventIntegrationAttentionData,
    EventInvitationData,
    EventLoginFailedData,
    EventMcpConnectionData,
    EventMemberData,
    EventPasswordResetData,
    EventPlatformSettingsChangedData,
    EventResourceData,
    EventScheduledPublishBlockedData,
    EventScheduledTaskData,
    EventSecretData,
    EventSiteRebuildData,
    EventSiteRebuildQueuedData,
    EventSocialCommentData,
    EventStorageProviderChangedData,
    EventStoragePublicDomainChangedData,
    EventSubmissionSurgeData,
    EventTokenRefreshData,
    EventTrashAutoEmptyData,
    EventTrashEmptiedData,
    EventUserSignupData,
    EventVariableData,
    EventWebhookConfigData,
    EventWebhookData,
    EventWebhookDeliveryData,
    EventWorkflowAlertData,
    EventWorkflowApprovalData,
    EventWorkspaceBackupData,
    EventWorkspaceCreatedData,
    EventWorkspaceData,
    EventWorkspaceSettingsData,
    EventWorkspaceStorageCopyData,
    EventWorkspaceStorageHealthData,
)

EventScope = Literal["workspace", "platform"]


OPERATIONS = "Operations"
"""The builder's heading for the events that report the platform failing or running short: a budget crossing, a
connection needing attention, a webhook that couldn't deliver, a scheduled task that failed."""


SOCIAL = "Social"
"""The builder's heading for events that arrive from a connected social network (a new comment, reply or mention)."""


@dataclass
class EventVariable:
    slug: str
    description: str
    example: str
    type: str = "string"


_AUDIT_LOCKED_CATEGORIES: frozenset[str] = frozenset({"Members", "Authentication", "Workspaces", "Security", "Secrets"})
_AUDIT_LOCKED_PREFIXES: tuple[str, ...] = ("api_client_", "approval_")
"""API clients (and their tokens) sit in Connect, next to webhooks: they're credentials. Approvals sit in AI:
they're a person authorising (or refusing) an AI tool call."""


@dataclass
class CatalogEntry:
    event_type: str  # matches EventTypes enum value name
    name: str
    description: str
    category: str
    variables: list[EventVariable] = field(default_factory=list)
    payload: type[EventDocumentDataBase] | None = None
    """The model of the `document_data` the event is sent with: its fields are what a workflow reads as `$event.*`, what
    a template offers as variables and what the Events page's example payload is derived from. None for an event that
    carries no data of its own (workspace_activated), one nothing sends (hidden) and a custom event (its fields are the
    workspace's own)."""
    example: dict[str, Any] | None = None
    """The example `documentData` the Events page shows, where one was written by hand (a particular operation, a
    realistic set of fields). Without it the example is a dummy built from `payload` (services/events/payload_examples.py)."""
    enabled: bool = True
    """Whether this event is offered for subscription in the Events UI."""
    audited: bool = True
    """Whether this event is persisted to the event_log audit trail by default. Set False for
    high-frequency internal plumbing whose outcomes are captured elsewhere. A workspace admin can
    override it per event type (services/events/audit_settings.py) unless the entry is locked."""
    audit_locked: bool = False
    """Always audited: no workspace override can turn it off. Who can get in and with what rights, which credentials
    exist, and how the workspace (its audit settings included: they're recorded as workspace_settings_changed) is
    configured: the record of what an admin did must not be theirs to switch off. Derived, not declared: see
    `__post_init__` (locking is by category, so a new entry in one of these categories is locked without anyone
    remembering)."""
    scope: EventScope = "workspace"
    """Whose event it is. "platform" events (accounts: sign-up, profile, password, token refresh; workspaces as a
    platform admin creates, edits and deletes them or a user switches to them; personal API tokens, which are
    user-level unlike a workspace's API clients; the platform's own security signals, backups and storage) are still
    stored with the workspace they touched and fire the same subscriptions, but only the super-admin Events page
    shows them; the workspace's Event Log, activity feeds and audit settings leave them out. They are always audited
    (most are security records, and no workspace admin owns them). What stays workspace scope: members and
    invitations, workspace_settings_changed (an admin changing their own workspace), secrets, variables, storage
    quota, content, automation, AI."""
    triggerable: bool = False
    """A workflow can start on it (an "event" trigger): the builder's trigger dropdown offers it and the
    automation listener reacts to it. Curated, not the whole firehose: only events that are actually sent and
    worth reacting to. Left out on purpose: internal/audit noise (AI runs, reindexing, deliveries,
    scheduled_task_completed, webhook_task, auth), automation_ran/automation_failed (they drive the chained /
    on_error trigger types instead), automation_started (a workflow reacting to runs starting — its own
    included — would loop) and site_rebuild_queued (rebuild progress, not content). A triggerable event's
    `document_data` is flattened into `$event.*`, so conditions can key on its fields. The OPERATIONS group
    (ai_budget_*, integration_attention_*, webhook_delivery_failed, scheduled_task_failed) is the platform
    reporting a failure; the engine never runs a workflow for one its own run caused (engine._caused_by_own_run)."""
    trigger_group: str | None = None
    """The heading the builder lists a triggerable event under, when it isn't `category` ("Entries",
    "Collections", … split the Content category the way the dropdown reads best)."""
    emittable: bool = False
    """A workflow's Emit event step may send it (services/automation/actions/emit_event.py): entry_* events,
    built from the entry in the workflow's context, and site build/deploy events — e.g. a host's "deploy
    failed" notification turned into Marvin's own event. The emitted event carries reaction_depth + 1."""
    internal: bool = False
    """Scheduler plumbing that fires on every tick: dispatch logs it at debug level and the console listener
    skips it, so the log isn't flooded."""
    sent_by: list[str] = field(default_factory=list)
    """What in Marvin sends it, one short line per sender, written from the dispatch sites. Workflows that
    send it (an Emit event step, an integration's blueprint) are data, not listed here. Empty only for an
    event nothing sends (_NO_EMITTER)."""
    leads_to: list[str] = field(default_factory=list)
    """Event types this one causes through Marvin's own code (built-in reactions, the scheduler), e.g.
    entry_published → site_rebuild_queued → webhook_triggered. What workflows cause is data, not listed here."""
    alias_of: str | None = None
    """An old name for another event type: nothing sends it, and a workflow trigger, Emit event step or
    subscription that names it is stored (and read, and run) as the event it stands for (`canonical_event_type`)."""
    hidden: bool = False
    """Not shown or offered anywhere: nothing sends it, or it's an alias (an alias is hidden whatever is declared).
    Declared on the entry that nothing sends, so advertising it would be a lie: a user could subscribe and never
    receive anything (tests/test_event_catalog.py checks the set stays accurate as emitters come and go; give one a
    real dispatch site and drop `hidden=True`). Hidden types are listed nowhere a workspace or admin browses or
    picks event types (the Events catalog, the pickers, Audit coverage, the admin Events filter, the connections
    summary); the enum member and the entry stay, so old Event Log rows keep a name."""

    def __post_init__(self) -> None:
        # An alias is never offered, triggerable or emittable; what names it is stored and run as its target
        # (`canonical_event_type`; the 2026-10-06 migration rewrote stored ones).
        if self.alias_of:
            self.hidden, self.enabled, self.triggerable, self.emittable = True, False, False, False
        elif self.hidden:
            self.enabled = False  # nothing sends it: not offered for subscription
        if self.scope == "platform" or self.category in _AUDIT_LOCKED_CATEGORIES or self.event_type.startswith(_AUDIT_LOCKED_PREFIXES):
            self.audit_locked = True  # test_audit_settings checks a locked entry isn't also declared audited=False


COMMON_VARS = [
    EventVariable("workspace_name", "Name of the workspace", "My Blog", type="name"),
    EventVariable("message_title", "Event title: the event's display name (e.g. 'Entry Published')", "Entry Published", type="string"),
    EventVariable("message_body", "Optional description passed when the event was dispatched", "", type="string"),
    EventVariable("event_type", "Machine-readable event name", "entry_published", type="string"),
    EventVariable("timestamp", "ISO 8601 timestamp of when the event fired", "2026-07-16T10:00:00Z", type="datetime"),
    EventVariable("button_link", "Primary URL from the event (invitation link, reset link, etc.)", "https://...", type="url"),
]

# Only on the events whose payload carries an email: offering it elsewhere made a "send to" field that never sends.
_EMAIL_ADDRESS = EventVariable("email_address", "Email address from the event (the invitee or the user)", "user@example.com", type="email")

# A backup target's run (backup_completed / backup_failed): never a credential.
_BACKUP_VARS = [
    EventVariable("target_name", "The backup target's name", "r2", type="name"),
    EventVariable("target_type", "The target's type: local, or a storage plugin's (s3)", "s3", type="string"),
    EventVariable("status", "The run's status: ok, partial, failed or missed", "failed", type="string"),
    EventVariable("reason", "Why it was sent: completed, recovered, failed, partial or overdue", "failed", type="string"),
    EventVariable("location", "Where the target writes (bucket and host, or a directory)", "s3://marvin-backups (r2)", type="string"),
    EventVariable("backup_size", "Size of the database backup", "7.4 MB", type="size"),
    EventVariable("duration", "How long the run took", "8.7s", type="duration"),
    EventVariable("schedule", "The target's cron schedule", "0 * * * *", type="string"),
]

_WEBHOOK_VARS = [
    EventVariable("webhook_id", "ID of the outgoing webhook", "<webhook-uuid>", type="string"),
    EventVariable("webhook_name", "Name of the outgoing webhook", "Deploy hook", type="name"),
    EventVariable("webhook_type", "Its type", "event_driven", type="string"),
    EventVariable("enabled", "Whether it is switched on", "true"),
    EventVariable("subscribed_events", "The events it is subscribed to", "[...]"),
]
"""An outgoing webhook's settings, never its URL or headers (either can carry a credential)."""

_API_TOKEN_VARS = [
    EventVariable("token_id", "ID of the token", "<token-uuid>", type="string"),
    EventVariable("token_name", "Name given to the token", "CI Deploy Token", type="name"),
    EventVariable("user_id", "ID of the user who owns it", "<user-uuid>", type="string"),
    EventVariable("user_name", "Name of the user who owns it", "Jane Smith", type="name"),
]
"""A personal API token's identity, never its value or hash."""


def _op(example: dict[str, Any], operation: str) -> dict[str, Any]:
    """A hand-written example shared by events that differ only in the operation they report."""
    return {k: operation if k == "operation" else v for k, v in example.items()}


_MEMBER_EXAMPLE = {
    "documentType": "member",
    "operation": "",
    "workspaceId": "<workspace-uuid>",
    "workspaceName": "My Workspace",
    "userId": "<user-uuid>",
    "username": "jane.smith",
    "userFullName": "Jane Smith",
    "role": "EDITOR",
}
_ENTRY_EXAMPLE = {
    "documentType": "entry",
    "operation": "",
    "entryId": "<entry-uuid>",
    "entryTitle": "My Blog Post",
    "entryType": "post",
    "workspaceId": "<workspace-uuid>",
    "workspaceName": "My Workspace",
    "authorId": "<user-uuid>",
    "authorName": "Jane Smith",
}
_COLLECTION_EXAMPLE = {
    "documentType": "collection",
    "operation": "",
    "collectionId": "<collection-uuid>",
    "collectionName": "Featured Posts",
    "workspaceId": "<workspace-uuid>",
    "workspaceName": "My Workspace",
    "isPublic": True,
}
_ENTRY_COLLECTION_EXAMPLE = {
    "documentType": "entry",
    "operation": "",
    "entryId": "<entry-uuid>",
    "entryTitle": "My Blog Post",
    "entryType": "post",
    "workspaceId": "<workspace-uuid>",
    "workspaceName": "My Workspace",
    "authorId": "<user-uuid>",
    "authorName": "Jane Smith",
    "collectionId": "<collection-uuid>",
    "collectionName": "Featured Posts",
}
_ENTRY_TYPE_EXAMPLE = {
    "documentType": "entry_type",
    "operation": "",
    "entryTypeId": "<entry-type-uuid>",
    "entryTypeName": "Blog Post",
    "entryTypeSlug": "blog-post",
    "workspaceId": "<workspace-uuid>",
    "workspaceName": "My Workspace",
}
_RESOURCE_EXAMPLE = {
    "documentType": "resource",
    "operation": "",
    "resourceId": "<resource-uuid>",
    "resourceName": "Acme Supplier",
    "resourceSlug": "acme-supplier",
    "resourceType": "supplier",
    "workspaceId": "<workspace-uuid>",
    "workspaceName": "My Workspace",
}
_ASSET_EXAMPLE = {
    "documentType": "asset",
    "operation": "",
    "assetId": "<asset-uuid>",
    "name": "photo.jpg",
    "slug": "photo-jpg",
    "mimeType": "image/jpeg",
    "assetType": "image",
    "storageKey": "assets/photo.jpg",
    "workspaceId": "<workspace-uuid>",
    "workspaceName": "My Workspace",
    "uploaderId": "<user-uuid>",
    "uploaderName": "Jane Smith",
}
_DEPLOYMENT_EXAMPLE = {
    "documentType": "deployment",
    "operation": "",
    "workspaceId": "<workspace-uuid>",
    "workspaceName": "My Workspace",
    "deploymentId": "<host-deployment-id>",
    "siteUrl": "https://my-site.pages.dev",
    "triggeredBy": None,
    "triggeredByName": None,
    "status": "started",
    "errorMessage": None,
}
_DEPLOYMENT_EXAMPLE_2 = {
    "documentType": "deployment",
    "operation": "",
    "workspaceId": "<workspace-uuid>",
    "workspaceName": "My Workspace",
    "deploymentId": "<host-deployment-id>",
    "siteUrl": "https://my-site.pages.dev",
    "triggeredBy": None,
    "triggeredByName": None,
    "status": "completed",
    "errorMessage": None,
}
_DEPLOYMENT_EXAMPLE_3 = {
    "documentType": "deployment",
    "operation": "",
    "workspaceId": "<workspace-uuid>",
    "workspaceName": "My Workspace",
    "deploymentId": "<host-deployment-id>",
    "siteUrl": "https://my-site.pages.dev",
    "triggeredBy": None,
    "triggeredByName": None,
    "status": "failed",
    "errorMessage": "Build command exited with code 1",
}
_WEBHOOK_CONFIG_EXAMPLE = {
    "documentType": "webhook",
    "operation": "",
    "webhookId": "<webhook-uuid>",
    "webhookName": "Deploy hook",
    "webhookType": "event_driven",
    "enabled": True,
    "subscribedEvents": ["webhook_triggered"],
    "changedByName": "Jane Smith",
}
_A_P_I_CLIENT_EXAMPLE = {
    "documentType": "api_client",
    "operation": "",
    "apiClientId": "<api-client-uuid>",
    "apiClientName": "My Site Client",
    "apiClientSlug": "my-site-client",
    "workspaceId": "<workspace-uuid>",
    "workspaceName": "My Workspace",
    "permissions": {"entries": True, "assets": True},
    "enabled": True,
    "createdByName": "Jane Smith",
}
_SCHEDULED_TASK_EXAMPLE = {
    "documentType": "generic",
    "operation": "",
    "taskId": "<task-uuid>",
    "taskName": "Daily Cleanup",
    "taskSlug": "daily-cleanup",
    "taskType": "cleanup_temp_files",
    "workspaceId": "<workspace-uuid>",
    "workspaceName": "My Workspace",
    "enabled": True,
}

CATALOG: list[CatalogEntry] = [
    # ── Invitations ─────────────────────────────────────────────────────────
    CatalogEntry(
        event_type="invitation_created",
        name="Invitation Created",
        description="A workspace invitation link was created.",
        category="Members",
        payload=EventInvitationData,
        example={
            "documentType": "invitation",
            "operation": "create",
            "invitationId": "<invitation-uuid>",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "inviterName": "Jane Smith",
            "usesLeft": 10,
        },
        sent_by=["Creating an invitation link (Members settings, API)"],
        variables=COMMON_VARS
        + [
            EventVariable("inviter_name", "Who created the invitation", "Jane Smith", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="invitation_sent",
        name="Invitation Sent",
        description="A user has been invited to join the workspace.",
        category="Members",
        payload=EventInvitationData,
        example={
            "documentType": "invitation",
            "operation": "info",
            "invitationId": "<invitation-uuid>",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "inviterName": "Jane Smith",
            "inviteeEmail": "user@example.com",
            "usesLeft": 5,
        },
        sent_by=["Emailing an invitation (Members settings, API)"],
        variables=COMMON_VARS
        + [
            EventVariable("inviter_name", "Name of the person who sent the invite", "Jane Smith", type="name"),
            EventVariable("recipient_email", "Email address of the invited user", "user@example.com", type="email"),
            _EMAIL_ADDRESS,
        ],
    ),
    CatalogEntry(
        event_type="invitation_accepted",
        name="Invitation Accepted",
        description="A user accepted their workspace invitation.",
        category="Members",
        payload=EventInvitationData,
        example={
            "documentType": "invitation",
            "operation": "update",
            "invitationId": "<invitation-uuid>",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "inviteeEmail": "user@example.com",
            "username": "jane.smith",
            "userFullName": "Jane Smith",
        },
        sent_by=["Signing up with an invitation link"],
        variables=COMMON_VARS
        + [
            EventVariable("username", "Username of the new member", "jsmith", type="username"),
            EventVariable("first_name", "First name of the new member", "Jane", type="name"),
            _EMAIL_ADDRESS,
        ],
    ),
    CatalogEntry(
        event_type="invitation_revoked",
        name="Invitation Revoked",
        description="A workspace invitation was revoked.",
        category="Members",
        payload=EventInvitationData,
        sent_by=["Revoking an invitation (Members settings, API)"],
        variables=COMMON_VARS
        + [
            EventVariable("inviter_name", "Who revoked the invitation", "Jane Smith", type="name"),
        ],
    ),
    # ── Members ─────────────────────────────────────────────────────────────
    CatalogEntry(
        event_type="member_added",
        name="Member Added",
        description="A new member joined the workspace.",
        category="Members",
        payload=EventMemberData,
        example=_op(_MEMBER_EXAMPLE, "create"),
        triggerable=True,
        sent_by=["Adding a member (workspace Members settings, admin Workspaces page, API)"],
        variables=COMMON_VARS
        + [
            EventVariable("username", "Username of the new member", "jsmith", type="username"),
            EventVariable("first_name", "First name of the new member", "Jane", type="name"),
            EventVariable("role", "Role assigned to the member", "EDITOR", type="role"),
        ],
    ),
    CatalogEntry(
        event_type="member_role_changed",
        name="Member Role Changed",
        description="A workspace member's role was updated.",
        category="Members",
        payload=EventMemberData,
        example={
            "documentType": "member",
            "operation": "update",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "userId": "<user-uuid>",
            "username": "jane.smith",
            "userFullName": "Jane Smith",
            "role": "ADMIN",
            "previousRole": "EDITOR",
        },
        triggerable=True,
        sent_by=["Changing a member's role (workspace Members settings, admin Workspaces page, API)"],
        variables=COMMON_VARS
        + [
            EventVariable("username", "Username of the member", "jsmith", type="username"),
            EventVariable("new_role", "New role assigned", "ADMIN", type="role"),
            EventVariable("previous_role", "Previous role", "EDITOR", type="role"),
        ],
    ),
    CatalogEntry(
        event_type="member_removed",
        name="Member Removed",
        description="A member was removed from the workspace.",
        category="Members",
        payload=EventMemberData,
        example=_op(_MEMBER_EXAMPLE, "delete"),
        sent_by=["Removing a member (workspace Members settings, admin Workspaces page, API)"],
        variables=COMMON_VARS
        + [
            EventVariable("username", "Username of the removed member", "jsmith", type="username"),
            EventVariable("role", "Role the member held", "EDITOR", type="role"),
        ],
    ),
    # ── Auth ────────────────────────────────────────────────────────────────
    CatalogEntry(
        event_type="user_signup",
        scope="platform",
        name="New User Signup",
        description="A new user account was created.",
        category="Authentication",
        payload=EventUserSignupData,
        sent_by=["Signing up"],
        variables=COMMON_VARS
        + [
            EventVariable("username", "Username of the new user", "jsmith", type="username"),
            EventVariable("first_name", "First name", "Jane", type="name"),
            EventVariable("login_url", "Link to log in", "https://...", type="url"),
            _EMAIL_ADDRESS,
        ],
    ),
    # ── Site users (the people who sign in to a workspace's website) ─────────────────────────────────────────────
    CatalogEntry(
        event_type="app_account_signed_up",
        name="Site Person Signed Up",
        description="A person made an account on the workspace's site by accepting an invitation.",
        category="Site users",
        payload=EventAppAccountData,
        triggerable=True,
        sent_by=["Accepting a site invitation"],
        variables=COMMON_VARS
        + [
            EventVariable("account_id", "The site account's id", "<account-uuid>", type="string"),
        ],
    ),
    CatalogEntry(
        event_type="app_account_locked",
        name="Site Person Locked",
        description="A site account was locked after too many wrong passwords. It unlocks by itself, or an admin can unlock it.",
        category="Site users",
        payload=EventAppAccountData,
        triggerable=True,
        sent_by=["Too many wrong passwords on a site sign-in"],
        variables=COMMON_VARS
        + [
            EventVariable("account_id", "The site account's id", "<account-uuid>", type="string"),
        ],
    ),
    CatalogEntry(
        event_type="app_account_status_changed",
        name="Site Account Status Changed",
        description="An admin disabled or re-enabled a site account.",
        category="Site users",
        payload=EventAppAccountData,
        triggerable=True,
        sent_by=["Disabling or enabling an account (Settings > Site users > People)"],
        variables=COMMON_VARS
        + [
            EventVariable("account_id", "The site account's id", "<account-uuid>", type="string"),
        ],
    ),
    CatalogEntry(
        event_type="app_account_deleted",
        name="Site Account Deleted",
        description="A site account was deleted, with everything it owned, by the person or by an admin.",
        category="Site users",
        payload=EventAppAccountData,
        triggerable=True,
        sent_by=["Delete my account on the site", "Deleting an account (Settings > Site users > People)"],
        variables=COMMON_VARS
        + [
            EventVariable("account_id", "The site account's id", "<account-uuid>", type="string"),
        ],
    ),
    CatalogEntry(
        event_type="app_account_promoted",
        name="Site Account Made a Member",
        description="An admin made a site account a workspace member. Everything the person saved went with them.",
        category="Site users",
        payload=EventAppAccountData,
        triggerable=True,
        sent_by=["Make team member (Settings > Site users > People)"],
        variables=COMMON_VARS
        + [
            EventVariable("account_id", "The site account's id", "<account-uuid>", type="string"),
        ],
    ),
    CatalogEntry(
        event_type="app_account_demoted",
        name="Member Made a Site Account",
        description="An admin turned a workspace member into a site account. Everything the person saved went with them.",
        category="Site users",
        payload=EventAppAccountData,
        triggerable=True,
        sent_by=["Make a site account (Settings > Site users > People)"],
        variables=COMMON_VARS
        + [
            EventVariable("account_id", "The site account's id", "<account-uuid>", type="string"),
        ],
    ),
    CatalogEntry(
        event_type="app_record_saved",
        name="Site Record Saved",
        description="A site person created or changed one of their records. Carries the kind, the id and the size, never the contents.",
        category="Site users",
        payload=EventAppRecordData,
        triggerable=True,
        audited=False,
        sent_by=["Saving a record on the site"],
        variables=COMMON_VARS
        + [
            EventVariable("record_type", "The kind of record (the record type's slug)", "project", type="string"),
            EventVariable("account_id", "The site account's id", "<account-uuid>", type="string"),
        ],
    ),
    CatalogEntry(
        event_type="app_record_deleted",
        name="Site Record Deleted",
        description="A site person deleted one of their records.",
        category="Site users",
        payload=EventAppRecordData,
        triggerable=True,
        audited=False,
        sent_by=["Deleting a record on the site"],
        variables=COMMON_VARS + [EventVariable("record_type", "The kind of record (the record type's slug)", "project", type="string")],
    ),
    CatalogEntry(
        event_type="app_file_uploaded",
        name="Site File Uploaded",
        description="A site person uploaded a private file. Carries its id, size and type, never its name or contents.",
        category="Site users",
        payload=EventAppFileData,
        triggerable=True,
        audited=False,
        sent_by=["Uploading a file on the site"],
        variables=COMMON_VARS + [EventVariable("account_id", "The site account's id", "<account-uuid>", type="string")],
    ),
    CatalogEntry(
        event_type="app_usage_cap_reached",
        name="Site Person Reached Their AI Cap",
        description="A site person reached their monthly AI cost cap, so further AI work for them is refused until next month.",
        category="Site users",
        payload=EventAppUsageData,
        triggerable=True,
        sent_by=["An AI run refused because the person is over their monthly cap"],
        variables=COMMON_VARS + [EventVariable("account_id", "The site account's id", "<account-uuid>", type="string")],
    ),
    CatalogEntry(
        event_type="user_updated",
        hidden=True,
        scope="platform",
        name="User Updated",
        description="A user's profile or account details were updated.",
        category="Authentication",
        variables=COMMON_VARS
        + [
            EventVariable("username", "Username of the updated user", "jsmith", type="username"),
        ],
    ),
    CatalogEntry(
        event_type="user_deleted",
        hidden=True,
        scope="platform",
        name="User Deleted",
        description="A user account was permanently deleted.",
        category="Authentication",
        variables=COMMON_VARS
        + [
            EventVariable("username", "Username of the deleted account", "jsmith", type="username"),
        ],
    ),
    CatalogEntry(
        event_type="user_password_reset_requested",
        scope="platform",
        name="Password Reset Requested",
        description="A user requested a password reset.",
        category="Authentication",
        payload=EventPasswordResetData,
        sent_by=["Asking for a password reset link"],
        variables=[
            EventVariable("username", "Username requesting the reset", "jsmith", type="username"),
        ],
    ),
    CatalogEntry(
        event_type="user_password_reset_completed",
        hidden=True,
        scope="platform",
        name="Password Reset Completed",
        description="A user successfully reset their password.",
        category="Authentication",
        variables=[
            EventVariable("username", "Username who completed the reset", "jsmith", type="username"),
        ],
    ),
    CatalogEntry(
        event_type="token_refreshed",
        scope="platform",
        name="Access Token Refreshed",
        description="A signed-in user's access token was renewed.",
        category="Authentication",
        payload=EventTokenRefreshData,
        sent_by=["Refreshing a signed-in session's token"],
        variables=COMMON_VARS
        + [
            EventVariable("username", "Username whose token was renewed", "jsmith", type="username"),
        ],
    ),
    # ── Workspaces ───────────────────────────────────────────────────────────
    CatalogEntry(
        event_type="workspace_created",
        scope="platform",
        name="Workspace Created",
        description="A new workspace was created.",
        category="Workspaces",
        payload=EventWorkspaceCreatedData,
        example={
            "documentType": "generic",
            "operation": "create",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "creatorId": "<user-uuid>",
            "creatorName": "Jane Smith",
        },
        sent_by=["A platform admin creating a workspace"],
        variables=COMMON_VARS
        + [
            EventVariable("creator_name", "Name of the user who created the workspace", "Jane Smith", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="workspace_updated",
        scope="platform",
        name="Workspace Updated",
        description="A workspace's name or configuration was updated.",
        category="Workspaces",
        payload=EventWorkspaceData,
        example={
            "documentType": "workspace",
            "operation": "update",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "workspaceSlug": "my-workspace",
        },
        sent_by=["A platform admin editing a workspace"],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("workspace_slug", "URL slug of the workspace", "my-blog", type="slug"),
        ],
    ),
    CatalogEntry(
        event_type="workspace_deleted",
        scope="platform",
        name="Workspace Deleted",
        description="A workspace was permanently deleted.",
        category="Workspaces",
        payload=EventWorkspaceData,
        sent_by=["A platform admin deleting a workspace"],
        variables=COMMON_VARS + [],
    ),
    CatalogEntry(
        event_type="workspace_activated",
        scope="platform",
        name="Workspace Activated",
        description="A user switched to this workspace.",
        category="Workspaces",
        sent_by=["Switching to a workspace"],
        variables=COMMON_VARS + [],
    ),
    CatalogEntry(
        event_type="workspace_settings_changed",
        name="Workspace Settings Changed",
        description="Workspace preferences or settings were modified.",
        category="Workspaces",
        payload=EventWorkspaceSettingsData,
        sent_by=[
            "Saving workspace preferences",
            "Changing which events the Event Log records",
            "Creating, editing or deleting an AI agent, or changing its permissions",
        ],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("changed_by_name", "Name of the user who changed settings", "Jane Smith", type="name"),
            EventVariable("changed_fields", "Comma-separated list of changed fields", "site_title, site_logo"),
        ],
    ),
    # ── Content: Entries ─────────────────────────────────────────────────────
    CatalogEntry(
        event_type="entry_created",
        name="Entry Created",
        description="A new content entry was created.",
        category="Content",
        payload=EventEntryData,
        example=_op(_ENTRY_EXAMPLE, "create"),
        trigger_group="Entries",
        triggerable=True,
        emittable=True,
        sent_by=[
            "Creating an entry (app, API, CLI)",
            "Composing an entry with AI (AI operations, assistant, MCP)",
            "A site visitor's form submission, stored as an inbox entry",
            "An integration task storing fetched records as entries",
        ],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Title of the entry", "Draft Post", type="title"),
            EventVariable("author_name", "Author's display name", "Jane Smith", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="entry_updated",
        name="Entry Updated",
        description="A content entry was updated.",
        category="Content",
        payload=EventEntryData,
        example=_op(_ENTRY_EXAMPLE, "update"),
        trigger_group="Entries",
        triggerable=True,
        emittable=True,
        sent_by=[
            "Saving an entry (app, API, CLI)",
            "Every status change (publish, unpublish, archive, restore), wherever it's made",
            "Applying or revising an entry with AI (AI suggestions, revise operations, assistant, MCP)",
            "An integration action failing on an entry (flags it for review)",
        ],
        leads_to=["site_rebuild_queued", "ai_embeddings_reindexed"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Title of the entry", "My Post", type="title"),
            EventVariable("author_name", "Who made the update", "Jane Smith", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="job_queued",
        name="Job Queued",
        description="A job was queued and is waiting for a worker.",
        category="Workers",
        payload=EventEntryData,
        example={
            "documentType": "entry",
            "operation": "update",
            "entryId": "<entry-uuid>",
            "entryTitle": "Audio cut: The Last Onion",
            "entryType": "job",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "changedFields": ["data.status"],
            "before": {"data": {"status": "running"}},
            "after": {"data": {"status": "queued"}},
        },
        triggerable=True,
        sent_by=["A `job` entry being made (or put back) with status queued: a workflow's Create entry step, the app, the API, the CLI"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Title of the job", "Audio cut: The Last Onion", type="title"),
        ],
    ),
    CatalogEntry(
        event_type="job_claimed",
        name="Job Picked Up",
        description="A worker picked a queued job up.",
        category="Workers",
        payload=EventEntryData,
        example={
            "documentType": "entry",
            "operation": "update",
            "entryId": "<entry-uuid>",
            "entryTitle": "Audio cut: The Last Onion",
            "entryType": "job",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "changedFields": ["data.status"],
            "before": {"data": {"status": "running"}},
            "after": {"data": {"status": "claimed"}},
        },
        triggerable=True,
        sent_by=["A runner or dispatcher claiming a queued job (the job's status becomes claimed)"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Title of the job", "Audio cut: The Last Onion", type="title"),
        ],
    ),
    CatalogEntry(
        event_type="job_started",
        name="Job Started",
        description="A worker started running a job.",
        category="Workers",
        payload=EventEntryData,
        example={
            "documentType": "entry",
            "operation": "update",
            "entryId": "<entry-uuid>",
            "entryTitle": "Audio cut: The Last Onion",
            "entryType": "job",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "changedFields": ["data.status"],
            "before": {"data": {"status": "running"}},
            "after": {"data": {"status": "running"}},
        },
        triggerable=True,
        sent_by=["A worker beginning a job (the job's status becomes running)"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Title of the job", "Audio cut: The Last Onion", type="title"),
        ],
    ),
    CatalogEntry(
        event_type="job_done",
        name="Job Done",
        description="A job ended successfully.",
        category="Workers",
        payload=EventEntryData,
        example={
            "documentType": "entry",
            "operation": "update",
            "entryId": "<entry-uuid>",
            "entryTitle": "Audio cut: The Last Onion",
            "entryType": "job",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "changedFields": ["data.status"],
            "before": {"data": {"status": "running"}},
            "after": {"data": {"status": "done"}},
        },
        triggerable=True,
        sent_by=["A worker finishing a job (the job's status becomes done; its result is on the job)"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Title of the job", "Audio cut: The Last Onion", type="title"),
        ],
    ),
    CatalogEntry(
        event_type="job_failed",
        name="Job Failed",
        description="A job ended in error.",
        category="Workers",
        payload=EventEntryData,
        example={
            "documentType": "entry",
            "operation": "update",
            "entryId": "<entry-uuid>",
            "entryTitle": "Audio cut: The Last Onion",
            "entryType": "job",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "changedFields": ["data.status"],
            "before": {"data": {"status": "running"}},
            "after": {"data": {"status": "failed"}},
        },
        triggerable=True,
        sent_by=["A worker, or a dispatcher whose container died, failing a job (the job's status becomes failed; the reason is on the job's log)"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Title of the job", "Audio cut: The Last Onion", type="title"),
        ],
    ),
    CatalogEntry(
        event_type="worker_offline",
        name="Worker Offline",
        description="A worker (a dispatcher or runner) stopped reporting: its heartbeat is more than three minutes old.",
        category="Workers",
        payload=EventEntryData,
        example={
            "documentType": "entry",
            "operation": "update",
            "entryId": "<entry-uuid>",
            "entryTitle": "Dispatcher on desktop",
            "entryType": "worker",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "changedFields": ["data.offline_since"],
            "before": {"data": {"offline_since": ""}},
            "after": {"data": {"offline_since": "2026-01-01T12:00:00+00:00"}},
        },
        triggerable=True,
        sent_by=["Marvin's per-minute worker check, when a `worker` record's last_seen goes stale (once per outage)"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Name of the worker", "Dispatcher on desktop", type="title"),
        ],
    ),
    CatalogEntry(
        event_type="worker_online",
        name="Worker Online",
        description="A worker that had gone quiet reported in again.",
        category="Workers",
        payload=EventEntryData,
        example={
            "documentType": "entry",
            "operation": "update",
            "entryId": "<entry-uuid>",
            "entryTitle": "Dispatcher on desktop",
            "entryType": "worker",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "changedFields": ["data.offline_since"],
            "before": {"data": {"offline_since": "2026-01-01T12:00:00+00:00"}},
            "after": {"data": {"offline_since": ""}},
        },
        triggerable=True,
        sent_by=["Marvin's per-minute worker check, when a worker that was offline has a fresh heartbeat"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Name of the worker", "Dispatcher on desktop", type="title"),
        ],
    ),
    CatalogEntry(
        event_type="entry_published",
        name="Entry Published",
        description="A content entry was published.",
        category="Content",
        payload=EventEntryData,
        example={
            "documentType": "entry",
            "operation": "update",
            "entryId": "<entry-uuid>",
            "entryTitle": "My Blog Post",
            "entrySlug": "my-blog-post",
            "entryType": "post",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "authorId": "<user-uuid>",
            "authorName": "Jane Smith",
        },
        trigger_group="Entries",
        triggerable=True,
        emittable=True,
        sent_by=["Publishing an entry (app, API, CLI)", "The Publish Scheduled Entries task (an entry's publish date)"],
        leads_to=["site_rebuild_queued", "ai_embeddings_reindexed"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Title of the published entry", "My Post", type="title"),
            EventVariable("entry_slug", "URL slug of the entry", "my-post", type="slug"),
            EventVariable("author_name", "Author's display name", "Jane Smith", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="entry_unpublished",
        name="Entry Unpublished",
        description="A published entry was taken offline.",
        category="Content",
        payload=EventEntryData,
        example=_op(_ENTRY_EXAMPLE, "update"),
        trigger_group="Entries",
        triggerable=True,
        emittable=True,
        sent_by=["Unpublishing an entry (app, API, CLI)"],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Title of the entry", "My Post", type="title"),
            EventVariable("author_name", "Who unpublished it", "Jane Smith", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="entry_archived",
        name="Entry Archived",
        description="An entry was archived.",
        category="Content",
        payload=EventEntryData,
        example=_op(_ENTRY_EXAMPLE, "update"),
        trigger_group="Entries",
        triggerable=True,
        emittable=True,
        sent_by=["Archiving an entry (app, API, CLI)", "The Unpublish Expired Entries task (an entry's expiry date)"],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Title of the archived entry", "Old Post", type="title"),
            EventVariable("author_name", "Who archived it", "Jane Smith", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="entry_restored",
        name="Entry Restored",
        description="An archived entry was restored, or a trashed entry was restored from the Trash.",
        category="Content",
        payload=EventEntryData,
        example=_op(_ENTRY_EXAMPLE, "update"),
        trigger_group="Entries",
        triggerable=True,
        emittable=True,
        sent_by=["Restoring an archived entry (app, API, CLI)", "Restoring an entry from the Trash (app, API, the restore workflow op)"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Title of the restored entry", "My Post", type="title"),
            EventVariable("author_name", "Who restored it", "Jane Smith", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="entry_trashed",
        name="Entry Moved to Trash",
        description="An entry was moved to the Trash. It can be restored until the Trash is emptied.",
        category="Content",
        payload=EventEntryData,
        example=_op(_ENTRY_EXAMPLE, "update"),
        trigger_group="Entries",
        triggerable=True,
        emittable=True,
        sent_by=["Deleting an entry (app, API, CLI)", "The trash workflow op", "The trash_entries AI tool"],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Title of the trashed entry", "Old Post", type="title"),
            EventVariable("author_name", "Who trashed it", "Jane Smith", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="entry_scheduled_publish_blocked",
        name="Scheduled Publish Waiting",
        # Once per distinct reason (and again after the entry is edited), not on every 5-minute run.
        description="An entry's Scheduled Publish time arrived but it wasn't published: it doesn't meet its type's "
        "requirements (or its expiration date has passed), or the workspace publishes only approved entries on schedule.",
        category="Content",
        payload=EventScheduledPublishBlockedData,
        example={
            "documentType": "entry",
            "operation": "info",
            "entryId": "<entry-uuid>",
            "entryTitle": "October newsletter",
            "entryType": "newsletter",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "authorId": "<user-uuid>",
            "authorName": "Jane Smith",
            "waitingFor": "requirements",
            "reason": "Required field 'Subject' is empty.",
            "issues": ["Required field 'Subject' is empty."],
            "publishAt": "2026-07-16T10:00:00Z",
        },
        trigger_group="Entries",
        triggerable=True,
        emittable=True,
        sent_by=["The Publish Scheduled Entries task, when an entry can't publish yet"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Title of the waiting entry", "October newsletter", type="title"),
            EventVariable("waiting_for", "requirements or approval", "requirements"),
            EventVariable("reason", "Why it's waiting, in one line", "Required field 'Subject' is empty."),
            EventVariable("issues", "Each unmet requirement", "[\"Required field 'Subject' is empty.\"]"),
            EventVariable("publish_at", "The Scheduled Publish time that arrived", "2026-07-16T10:00:00Z", type="datetime"),
        ],
    ),
    CatalogEntry(
        event_type="entry_deleted",
        name="Entry Deleted",
        description="A content entry was permanently deleted.",
        category="Content",
        payload=EventEntryData,
        example={
            "documentType": "entry",
            "operation": "delete",
            "entryId": "<entry-uuid>",
            "entryTitle": "My Blog Post",
            "entryType": "post",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "authorId": "<user-uuid>",
            "authorName": "Jane Smith",
            "before": {"status": "trashed"},
        },
        trigger_group="Entries",
        triggerable=True,
        emittable=True,
        sent_by=["Deleting an entry (app, API, CLI)"],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Title of the deleted entry", "Old Post", type="title"),
            EventVariable("author_name", "Who deleted it", "Jane Smith", type="name"),
        ],
    ),
    # ── Content: Collections ─────────────────────────────────────────────────
    CatalogEntry(
        event_type="collection_created",
        name="Collection Created",
        description="A new collection was created.",
        category="Content",
        payload=EventCollectionData,
        example={
            "documentType": "collection",
            "operation": "create",
            "collectionId": "<collection-uuid>",
            "collectionName": "Featured Posts",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
        },
        trigger_group="Collections",
        triggerable=True,
        sent_by=["Creating a collection (app, API, CLI)"],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("collection_name", "Name of the collection", "Featured Posts", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="collection_updated",
        name="Collection Updated",
        description="A collection was updated.",
        category="Content",
        payload=EventCollectionData,
        example=_op(_COLLECTION_EXAMPLE, "update"),
        trigger_group="Collections",
        triggerable=True,
        sent_by=["Editing a collection or reordering its entries (app, API, CLI)"],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("collection_name", "Name of the collection", "Featured Posts", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="collection_deleted",
        name="Collection Deleted",
        description="A collection was permanently deleted.",
        category="Content",
        payload=EventCollectionData,
        example=_op(_COLLECTION_EXAMPLE, "delete"),
        trigger_group="Collections",
        triggerable=True,
        sent_by=["Deleting a collection (app, API, CLI)"],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("collection_name", "Name of the deleted collection", "Featured Posts", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="entry_added_to_collection",
        name="Entry Added to Collection",
        description="An entry was added to a collection.",
        category="Content",
        payload=EventEntryCollectionData,
        example=_op(_ENTRY_COLLECTION_EXAMPLE, "update"),
        trigger_group="Collections",
        triggerable=True,
        emittable=True,
        sent_by=["Adding an entry to a collection (app, API, CLI, AI assistant, MCP)"],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Title of the entry", "My Post", type="title"),
            EventVariable("collection_name", "Name of the collection", "Featured Posts", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="entry_removed_from_collection",
        name="Entry Removed from Collection",
        description="An entry was removed from a collection.",
        category="Content",
        payload=EventEntryCollectionData,
        example=_op(_ENTRY_COLLECTION_EXAMPLE, "update"),
        trigger_group="Collections",
        triggerable=True,
        emittable=True,
        sent_by=["Removing an entry from a collection (app, API, CLI, AI assistant, MCP)"],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Title of the entry", "My Post", type="title"),
            EventVariable("collection_name", "Name of the collection", "Featured Posts", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="entry_resource_attached",
        name="Resource Attached to Entry",
        description="A reusable resource (material, technique, supplier, …) was attached to an entry.",
        category="Content",
        payload=EventEntryResourceData,
        trigger_group="Entries",
        triggerable=True,
        emittable=True,
        sent_by=["Attaching a resource to an entry (AI assistant, MCP)"],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Title of the entry", "My Post", type="title"),
            EventVariable("resource_name", "Name of the resource", "Waxed Canvas", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="entry_resource_detached",
        name="Resource Detached from Entry",
        description="A reusable resource was detached from an entry.",
        category="Content",
        payload=EventEntryResourceData,
        trigger_group="Entries",
        triggerable=True,
        emittable=True,
        sent_by=["Detaching a resource from an entry (AI assistant, MCP)"],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Title of the entry", "My Post", type="title"),
            EventVariable("resource_name", "Name of the resource", "Waxed Canvas", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="entry_tag_attached",
        name="Tag Attached to Entry",
        description="A tag was attached to an entry.",
        category="Content",
        payload=EventEntryTagData,
        trigger_group="Entries",
        triggerable=True,
        emittable=True,
        sent_by=["Tagging an entry (AI assistant, MCP)"],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Title of the entry", "My Post", type="title"),
            EventVariable("tag_name", "Name of the tag", "waxed", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="entry_tag_detached",
        name="Tag Detached from Entry",
        description="A tag was detached from an entry.",
        category="Content",
        payload=EventEntryTagData,
        trigger_group="Entries",
        triggerable=True,
        emittable=True,
        sent_by=["Untagging an entry (AI assistant, MCP)"],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Title of the entry", "My Post", type="title"),
            EventVariable("tag_name", "Name of the tag", "waxed", type="name"),
        ],
    ),
    # ── Content: Entry Types ──────────────────────────────────────────────────
    CatalogEntry(
        event_type="entry_type_created",
        name="Entry Type Created",
        description="A new content type schema was created.",
        category="Content",
        payload=EventEntryTypeData,
        example=_op(_ENTRY_TYPE_EXAMPLE, "create"),
        trigger_group="Entry types",
        triggerable=True,
        emittable=True,
        sent_by=["Creating an entry type (app, API, CLI)"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_type_name", "Name of the entry type", "Blog Post", type="name"),
            EventVariable("entry_type_slug", "Slug of the entry type", "blog-post", type="slug"),
        ],
    ),
    CatalogEntry(
        event_type="entry_type_updated",
        name="Entry Type Updated",
        description="A content type schema was updated.",
        category="Content",
        payload=EventEntryTypeData,
        example=_op(_ENTRY_TYPE_EXAMPLE, "update"),
        trigger_group="Entry types",
        triggerable=True,
        emittable=True,
        sent_by=["Editing an entry type (app, API, CLI)"],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_type_name", "Name of the entry type", "Blog Post", type="name"),
            EventVariable("entry_type_slug", "Slug of the entry type", "blog-post", type="slug"),
        ],
    ),
    CatalogEntry(
        event_type="entry_type_deleted",
        name="Entry Type Deleted",
        description="A content type schema was permanently deleted.",
        category="Content",
        payload=EventEntryTypeData,
        example=_op(_ENTRY_TYPE_EXAMPLE, "delete"),
        trigger_group="Entry types",
        triggerable=True,
        emittable=True,
        sent_by=["Deleting an entry type (app, API, CLI)"],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("entry_type_name", "Name of the entry type", "Blog Post", type="name"),
            EventVariable("entry_type_slug", "Slug of the entry type", "blog-post", type="slug"),
        ],
    ),
    # ── Content: Resources ────────────────────────────────────────────────────
    CatalogEntry(
        event_type="resource_created",
        name="Resource Created",
        description="A new resource link was added.",
        category="Content",
        payload=EventResourceData,
        example=_op(_RESOURCE_EXAMPLE, "create"),
        trigger_group="Resources",
        triggerable=True,
        sent_by=["Creating a resource (app, API, CLI)"],
        leads_to=["ai_embeddings_reindexed"],
        variables=COMMON_VARS
        + [
            EventVariable("resource_name", "Name of the resource", "API Docs", type="name"),
            EventVariable("resource_url", "URL of the resource", "https://...", type="url"),
        ],
    ),
    CatalogEntry(
        event_type="resource_updated",
        name="Resource Updated",
        description="A resource link was updated.",
        category="Content",
        payload=EventResourceData,
        example=_op(_RESOURCE_EXAMPLE, "update"),
        trigger_group="Resources",
        triggerable=True,
        sent_by=["Editing a resource (app, API, CLI)", "Tagging or untagging a resource (AI assistant, MCP)"],
        leads_to=["site_rebuild_queued", "ai_embeddings_reindexed"],
        variables=COMMON_VARS
        + [
            EventVariable("resource_name", "Name of the resource", "API Docs", type="name"),
            EventVariable("resource_url", "URL of the resource", "https://...", type="url"),
        ],
    ),
    CatalogEntry(
        event_type="resource_deleted",
        name="Resource Deleted",
        description="A resource link was deleted.",
        category="Content",
        payload=EventResourceData,
        example={
            "documentType": "resource",
            "operation": "delete",
            "resourceId": "<resource-uuid>",
            "resourceName": "Acme Supplier",
            "resourceSlug": "acme-supplier",
            "resourceType": "supplier",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "visibleToSites": False,
        },
        trigger_group="Resources",
        triggerable=True,
        sent_by=["Deleting a resource (app, API, CLI)"],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("resource_name", "Name of the deleted resource", "API Docs", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="resource_trashed",
        name="Resource Moved to Trash",
        description="A resource was moved to the Trash. It can be restored until the Trash is emptied.",
        category="Content",
        payload=EventResourceData,
        example=_op(_RESOURCE_EXAMPLE, "update"),
        trigger_group="Resources",
        triggerable=True,
        sent_by=["Deleting a resource (app, API, CLI)", "The trash workflow op", "The trash_entries AI tool"],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("resource_name", "Name of the trashed resource", "API Docs", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="resource_restored",
        name="Resource Restored",
        description="A resource was restored from the Trash.",
        category="Content",
        payload=EventResourceData,
        example=_op(_RESOURCE_EXAMPLE, "update"),
        trigger_group="Resources",
        triggerable=True,
        sent_by=["Restoring a resource from the Trash (app, API, the restore workflow op, the restore_entries AI tool)"],
        leads_to=["site_rebuild_queued", "ai_embeddings_reindexed"],
        variables=COMMON_VARS
        + [
            EventVariable("resource_name", "Name of the restored resource", "API Docs", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="trash_auto_empty_soon",
        name="Trash Emptying Soon",
        description="The Trash's auto-empty will delete items forever within a day. Once a day per workspace, while something is about to go.",
        category="Content",
        payload=EventTrashAutoEmptyData,
        example={
            "documentType": "generic",
            "operation": "info",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "total": 14,
            "entries": 9,
            "assets": 4,
            "resources": 1,
            "days": 30,
            "trashCollectionId": "<collection-uuid>",
        },
        sent_by=["The hourly Trash check, at most once a day per workspace"],
        variables=COMMON_VARS
        + [
            EventVariable("total", "How many items will be deleted forever", "14", type="count"),
        ],
    ),
    CatalogEntry(
        event_type="trash_emptied",
        name="Trash Emptied",
        description=(
            "Items were deleted forever from the Trash in one go: someone's Empty trash (how: emptied) or the auto-empty "
            "(how: auto_empty). Says how many entries, assets and resources went; each also sends its own *_deleted."
        ),
        category="Content",
        payload=EventTrashEmptiedData,
        example={
            "documentType": "generic",
            "operation": "delete",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "how": "emptied",
            "total": 14,
            "entries": 9,
            "assets": 4,
            "resources": 1,
            "trashCollectionId": "<collection-uuid>",
        },
        triggerable=True,
        sent_by=["Empty trash (Trash page, API)", "The hourly Trash auto-empty"],
        variables=COMMON_VARS
        + [
            EventVariable("total", "How many items were deleted forever", "14", type="count"),
            EventVariable("how", "emptied (Empty trash) or auto_empty", "emptied"),
        ],
    ),
    CatalogEntry(
        event_type="entries_bulk_deleted",
        name="Entries Deleted in Bulk",
        description=(
            "Many entries chosen by a search were moved to the Trash (mode: trash) or deleted for good (mode: permanent) in one "
            "go: a bulk delete from the API or a workflow's Delete entries in bulk step. Says how many went and of which types; "
            "the entries send no entry_trashed or entry_deleted of their own."
        ),
        category="Content",
        payload=EventEntriesBulkDeletedData,
        example={
            "documentType": "generic",
            "operation": "delete",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "mode": "trash",
            "total": 1889,
            "byType": {"beat": 600, "speech-line": 770, "sound": 310},
            "description": "what the import made for “The Last Onion”",
            "complete": True,
        },
        triggerable=True,
        sent_by=["Bulk delete (API: POST /entries/bulk-delete)", "A workflow's Delete entries in bulk step"],
        variables=COMMON_VARS
        + [
            EventVariable("total", "How many entries went", "1889", type="count"),
            EventVariable("mode", "trash (restorable) or permanent", "trash"),
            EventVariable("description", "What the entries were", "what the import made for “The Last Onion”"),
        ],
    ),
    CatalogEntry(
        event_type="entry_template_applied",
        name="Entries Made from a Template",
        description=(
            "A template made entries from pictures and/or filled existing entries, in one go: from the API, a workflow's "
            "Create entries from a template or Apply a template step, or an assistant. Says how many were made and filled; "
            "the entries send no entry_created or entry_updated of their own."
        ),
        category="Content",
        payload=EventEntryTemplateAppliedData,
        example={
            "documentType": "generic",
            "operation": "create",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "entryType": "artwork",
            "template": "ornament",
            "templateName": "Ornament",
            "created": 20,
            "updated": 0,
            "entryIds": ["<entry-uuid>"],
        },
        triggerable=True,
        sent_by=[
            "Entries from a template (API: POST /entries/from-template, /entries/apply-template)",
            "A workflow's Create entries from a template or Apply a template step",
        ],
        variables=COMMON_VARS
        + [
            EventVariable("template", "The template's slug", "ornament"),
            EventVariable("entry_type", "The entry type's slug", "artwork"),
            EventVariable("created", "How many entries were made", "20", type="count"),
            EventVariable("updated", "How many existing entries were filled", "0", type="count"),
        ],
    ),
    # ── Assets ──────────────────────────────────────────────────────────────
    CatalogEntry(
        event_type="asset_uploaded",
        name="Asset Uploaded",
        description="A new file or media asset was uploaded.",
        category="Assets",
        payload=EventAssetData,
        example=_op(_ASSET_EXAMPLE, "create"),
        triggerable=True,
        sent_by=["Uploading an asset (app, API, CLI)"],
        leads_to=["ai_embeddings_reindexed"],
        variables=COMMON_VARS
        + [
            EventVariable("asset_name", "Filename of the uploaded asset", "photo.jpg", type="name"),
            EventVariable("asset_type", "MIME type of the asset", "image/jpeg"),
            EventVariable("uploader_name", "Who uploaded it", "Jane Smith", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="asset_updated",
        name="Asset Updated",
        description="An asset's metadata was updated.",
        category="Assets",
        payload=EventAssetData,
        example=_op(_ASSET_EXAMPLE, "update"),
        triggerable=True,
        sent_by=["Editing an asset (app, API, CLI)", "Tagging or untagging an asset (AI assistant, MCP)"],
        leads_to=["site_rebuild_queued", "ai_embeddings_reindexed"],
        variables=COMMON_VARS
        + [
            EventVariable("asset_name", "Filename of the asset", "photo.jpg", type="name"),
            EventVariable("uploader_name", "Who updated it", "Jane Smith", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="asset_deleted",
        name="Asset Deleted",
        description="An asset was deleted from the workspace.",
        category="Assets",
        payload=EventAssetData,
        example={
            "documentType": "asset",
            "operation": "delete",
            "assetId": "<asset-uuid>",
            "name": "photo.jpg",
            "slug": "photo-jpg",
            "mimeType": "image/jpeg",
            "assetType": "image",
            "storageKey": "assets/photo.jpg",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "uploaderId": "<user-uuid>",
            "uploaderName": "Jane Smith",
            "visibleToSites": False,
        },
        triggerable=True,
        sent_by=["Deleting an asset (app, API, CLI)"],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("asset_name", "Filename of the deleted asset", "old-photo.jpg", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="asset_trashed",
        name="Asset Moved to Trash",
        description="An asset was moved to the Trash. Its file stays in storage until the Trash is emptied.",
        category="Assets",
        payload=EventAssetData,
        example=_op(_ASSET_EXAMPLE, "update"),
        triggerable=True,
        sent_by=["Deleting an asset (app, API, CLI)", "The trash workflow op", "The trash_entries AI tool"],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("asset_name", "Filename of the trashed asset", "old-photo.jpg", type="name"),
            EventVariable("uploader_name", "Who trashed it", "Jane Smith", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="asset_restored",
        name="Asset Restored",
        description="An asset was restored from the Trash.",
        category="Assets",
        payload=EventAssetData,
        example=_op(_ASSET_EXAMPLE, "update"),
        triggerable=True,
        sent_by=["Restoring an asset from the Trash (app, API, the restore workflow op, the restore_entries AI tool)"],
        leads_to=["site_rebuild_queued", "ai_embeddings_reindexed"],
        variables=COMMON_VARS
        + [
            EventVariable("asset_name", "Filename of the restored asset", "photo.jpg", type="name"),
            EventVariable("uploader_name", "Who restored it", "Jane Smith", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="asset_attached_to_entry",
        name="Asset Attached to Entry",
        description="An asset was attached to a content entry.",
        category="Assets",
        payload=EventAssetLinkData,
        trigger_group="Entries",
        triggerable=True,
        sent_by=[
            "Attaching an asset to an entry, or importing images into one (AI assistant, MCP)",
            "A workflow's image step or image-generating integration step with Attach as",
        ],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("asset_name", "Filename of the asset", "photo.jpg", type="name"),
            EventVariable("entry_title", "Title of the entry", "My Post", type="title"),
            EventVariable("role", "The role it was attached in, if any", "hero"),
        ],
    ),
    CatalogEntry(
        event_type="asset_detached_from_entry",
        name="Asset Detached from Entry",
        description="An asset was detached from a content entry.",
        category="Assets",
        payload=EventAssetLinkData,
        trigger_group="Entries",
        triggerable=True,
        sent_by=["Detaching an asset from an entry (AI assistant, MCP)"],
        leads_to=["site_rebuild_queued"],
        variables=COMMON_VARS
        + [
            EventVariable("asset_name", "Filename of the asset", "photo.jpg", type="name"),
            EventVariable("entry_title", "Title of the entry", "My Post", type="title"),
        ],
    ),
    # ── Forms ────────────────────────────────────────────────────────────────
    CatalogEntry(
        event_type="form_submission_received",
        name="Form Submission Received",
        description="Someone submitted a form in the workspace.",
        category="Forms",
        payload=EventFormSubmissionData,
        example={
            "documentType": "form_submission",
            "operation": "create",
            "formId": "<form-uuid>",
            "formName": "Contact Form",
            "submissionId": "<submission-uuid>",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "submissionData": {"name": "John Doe", "message": "Hello!"},
            "status": "inbox",
            "flagged": False,
            "reviewReasons": [],
            "ipAddress": "203.0.113.7",
            "userAgent": "Mozilla/5.0",
            "duplicate": False,
            "existingEntryId": None,
            "previousStatus": None,
        },
        triggerable=True,
        sent_by=["A site visitor submitting a form (an entry type that takes submissions)"],
        variables=COMMON_VARS
        + [
            EventVariable("form_name", "Name of the form", "Contact Form", type="name"),
            EventVariable("duplicate", "True when the submitter was already on file and their entry was updated", "false"),
            EventVariable("existing_entry_id", "The entry the submission matched by the type's match field (if any)", "<entry-uuid>"),
            EventVariable("previous_status", "The matched entry's status before this submission (if any)", "published"),
        ],
    ),
    CatalogEntry(
        event_type="form_created",
        hidden=True,  # the legacy Forms tables' own events: the system is gone; old Event Log rows keep a name
        name="Form Created",
        description="A new form was created.",
        category="Forms",
        variables=COMMON_VARS
        + [
            EventVariable("form_name", "Name of the form", "Contact Form", type="name"),
            EventVariable("author_name", "Who created the form", "Jane Smith", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="form_updated",
        hidden=True,  # the legacy Forms tables' own events: the system is gone; old Event Log rows keep a name
        name="Form Updated",
        description="A form was updated.",
        category="Forms",
        variables=COMMON_VARS
        + [
            EventVariable("form_name", "Name of the form", "Contact Form", type="name"),
            EventVariable("author_name", "Who updated it", "Jane Smith", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="form_published",
        hidden=True,  # the legacy Forms tables' own events: the system is gone; old Event Log rows keep a name
        name="Form Published",
        description="A form was published and is now accepting submissions.",
        category="Forms",
        variables=COMMON_VARS
        + [
            EventVariable("form_name", "Name of the form", "Contact Form", type="name"),
            EventVariable("author_name", "Who published it", "Jane Smith", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="form_archived",
        hidden=True,  # the legacy Forms tables' own events: the system is gone; old Event Log rows keep a name
        name="Form Archived",
        description="A form was archived and is no longer accepting submissions.",
        category="Forms",
        variables=COMMON_VARS
        + [
            EventVariable("form_name", "Name of the form", "Contact Form", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="form_deleted",
        hidden=True,  # the legacy Forms tables' own events: the system is gone; old Event Log rows keep a name
        name="Form Deleted",
        description="A form was permanently deleted.",
        category="Forms",
        variables=COMMON_VARS
        + [
            EventVariable("form_name", "Name of the deleted form", "Contact Form", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="submission_surge_detected",
        name="Submission Surge Detected",
        description="One form received an unusual burst of submissions within the configured window.",
        category="Forms",
        payload=EventSubmissionSurgeData,
        example={
            "documentType": "form_submission",
            "operation": "info",
            "formId": "<entry-type-uuid>",
            "formName": "Newsletter",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "submissionCount": 50,
            "threshold": 50,
            "windowMinutes": 10,
        },
        triggerable=True,
        sent_by=["Form submissions crossing the surge threshold (checked on each submission)"],
        variables=COMMON_VARS
        + [
            EventVariable("form_name", "Name of the form", "Newsletter", type="name"),
            EventVariable("submission_count", "Submissions seen in the window", "50"),
            EventVariable("threshold", "Configured surge threshold", "50"),
            EventVariable("window_minutes", "Window length in minutes", "10"),
        ],
    ),
    CatalogEntry(
        event_type="form_submission_processed",
        hidden=True,
        name="Form Submission Processed",
        description="A form submission was successfully processed.",
        category="Forms",
        variables=COMMON_VARS
        + [
            EventVariable("form_name", "Name of the form", "Contact Form", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="form_submission_failed",
        hidden=True,
        name="Form Submission Failed",
        description="A form submission failed to process.",
        category="Forms",
        variables=COMMON_VARS
        + [
            EventVariable("form_name", "Name of the form", "Contact Form", type="name"),
            EventVariable("error_message", "What went wrong", "Validation error", type="error"),
        ],
    ),
    # ── Publishing ───────────────────────────────────────────────────────────
    CatalogEntry(
        event_type="site_published",
        hidden=True,  # nothing publishes 'the site' as one act: site_rebuild_queued / webhook_triggered do
        name="Site Published",
        description="A site publish was triggered.",
        category="Publishing",
        variables=COMMON_VARS
        + [
            EventVariable("site_url", "URL of the site", "https://mysite.com", type="url"),
        ],
    ),
    CatalogEntry(
        event_type="site_rebuild_queued",
        name="Site Rebuild Queued",
        # One per batch: later requests join it silently, and `webhook_triggered` sends it.
        description="A change queued a site rebuild; more changes join it until requests go quiet, then it is sent.",
        category="Publishing",
        payload=EventSiteRebuildQueuedData,
        example={
            "documentType": "deployment",
            "operation": "info",
            "workspaceId": "<workspace-uuid>",
            "reason": "content change: Entry 'Summer menu' published",
            "change": {"label": "Entry 'Summer menu' published", "event": "entry_published", "entityType": "entry", "entityId": "<entry-uuid>"},
            "quietSeconds": 60,
            "maxWaitSeconds": 600,
            "queuedAt": "2026-07-16T00:00:00Z",
            "expectedSendAt": "2026-07-16T00:01:00Z",
        },
        sent_by=[
            "Queuing a site rebuild, once per pending rebuild: a content change a site can see",
            "The Rebuild site button (app, API)",
            "The Request Site Rebuild scheduled task",
        ],
        leads_to=["webhook_triggered"],
        variables=COMMON_VARS
        + [
            EventVariable("reason", "Why the first request asked for a rebuild", "content change: Entry 'Summer menu' published"),
            EventVariable("change", "The first change it covers (label, event, entity)", "{...}"),
            EventVariable("quiet_seconds", "Sent once requests have been quiet this long", "60", type="number"),
            EventVariable("max_wait_seconds", "...or at the latest this long after the first request", "600", type="number"),
            EventVariable("queued_at", "When the first request arrived", "2026-07-16T10:00:00Z", type="datetime"),
            EventVariable("expected_send_at", "When it is sent if nothing else joins it", "2026-07-16T10:01:00Z", type="datetime"),
        ],
    ),
    CatalogEntry(
        # Internal name kept: deploy-hook webhooks and integration actions subscribe to webhook_triggered.
        event_type="webhook_triggered",
        name="Site Rebuild Sent",
        description=(
            "A queued site rebuild was sent once its requests went quiet. This is the signal deploy hooks listen to: "
            "connect your host's deploy hook (an outgoing webhook, or an integration action such as Cloudflare Pages → "
            "Deploy) here and it rebuilds the site, with the changes the rebuild covers."
        ),
        category="Publishing",
        payload=EventSiteRebuildData,
        example={
            "documentType": "deployment",
            "operation": "info",
            "workspaceId": "<workspace-uuid>",
            "requestCount": 3,
            "changes": [
                {"label": "Collection 'Venues' updated", "event": "collection_updated", "entityType": "collection", "entityId": "<collection-uuid>"},
                {"label": "Entry 'Summer menu' published", "event": "entry_published", "entityType": "entry", "entityId": "<entry-uuid>"},
            ],
        },
        sent_by=["Sending a queued site rebuild once its requests go quiet (scheduler)"],
        variables=COMMON_VARS
        + [
            EventVariable("request_count", "Rebuild requests this build covers", "3", type="number"),
            EventVariable("changes", "The changes it covers (label, event, entity), newest last", "[...]"),
        ],
    ),
    CatalogEntry(
        event_type="site_deployment_started",
        name="Site Deployment Started",
        description="A site build or deployment has begun (the host reported it).",
        category="Publishing",
        payload=EventDeploymentData,
        example=_op(_DEPLOYMENT_EXAMPLE, "info"),
        trigger_group="Site",
        triggerable=True,
        emittable=True,
        sent_by=["A workflow's Emit event step (e.g. from a host's deploy notification)"],
        variables=COMMON_VARS
        + [
            EventVariable("site_url", "URL of the site being deployed", "https://mysite.com", type="url"),
        ],
    ),
    CatalogEntry(
        event_type="site_deployment_completed",
        name="Site Deployment Completed",
        description="A site build or deployment finished successfully (the host reported it).",
        category="Publishing",
        payload=EventDeploymentData,
        example=_op(_DEPLOYMENT_EXAMPLE_2, "info"),
        trigger_group="Site",
        triggerable=True,
        emittable=True,
        sent_by=["A workflow's Emit event step (e.g. from a host's deploy notification)"],
        variables=COMMON_VARS
        + [
            EventVariable("site_url", "URL of the deployed site", "https://mysite.com", type="url"),
        ],
    ),
    CatalogEntry(
        event_type="site_deployment_failed",
        name="Site Deployment Failed",
        description="A site build or deployment failed (the host reported it).",
        category="Publishing",
        payload=EventDeploymentData,
        example=_op(_DEPLOYMENT_EXAMPLE_3, "info"),
        trigger_group="Site",
        triggerable=True,
        emittable=True,
        sent_by=["A workflow's Emit event step (e.g. from a host's deploy notification)"],
        variables=COMMON_VARS
        + [
            EventVariable("error_message", "What went wrong", "Build timeout", type="error"),
        ],
    ),
    CatalogEntry(
        event_type="site_build_started",
        name="Site Build Started (old name)",
        description="Old name for Site Deployment Started: workflows and the Emit event step that name it get site_deployment_started.",
        category="Publishing",
        alias_of="site_deployment_started",
        payload=EventDeploymentData,
        example=_op(_DEPLOYMENT_EXAMPLE, "info"),
        variables=COMMON_VARS
        + [
            EventVariable("site_url", "URL of the site being built", "https://mysite.com", type="url"),
        ],
    ),
    CatalogEntry(
        event_type="site_build_completed",
        name="Site Build Completed (old name)",
        description="Old name for Site Deployment Completed: workflows and the Emit event step that name it get site_deployment_completed.",
        category="Publishing",
        alias_of="site_deployment_completed",
        payload=EventDeploymentData,
        example=_op(_DEPLOYMENT_EXAMPLE_2, "info"),
        variables=COMMON_VARS
        + [
            EventVariable("site_url", "URL of the deployed site", "https://mysite.com", type="url"),
        ],
    ),
    CatalogEntry(
        event_type="site_build_failed",
        name="Site Build Failed (old name)",
        description="Old name for Site Deployment Failed: workflows and the Emit event step that name it get site_deployment_failed.",
        category="Publishing",
        alias_of="site_deployment_failed",
        payload=EventDeploymentData,
        example=_op(_DEPLOYMENT_EXAMPLE_3, "info"),
        variables=COMMON_VARS
        + [
            EventVariable("error_message", "What went wrong", "Compilation error", type="error"),
        ],
    ),
    # ── Connect: Integrations ─────────────────────────────────────────────────
    # Workflow triggers under "Operations" — see the OPERATIONS rule: a workflow never answers a failure its own run
    # caused, so a workflow that calls the failing connection is not woken by it. The alert itself still reaches
    # people without any workflow (Settings → Automation → Notifications, Integration alerts).
    CatalogEntry(
        event_type="integration_attention_needed",
        name="Integration Needs Attention",
        description="An integration failed in a way its provider says admins should know about (expired credentials, "
        "a misconfigured account, …). Sent once when the alert opens and again after each reminder window — "
        "never once per affected item.",
        category="Connect",
        payload=EventIntegrationAttentionData,
        example={
            "documentType": "integration",
            "operation": "info",
            "alertId": "<alert-uuid>",
            "integrationId": "<integration-uuid>",
            "integrationSlug": "shop",
            "integrationName": "Shop",
            "provider": "square",
            "providerName": "Square",
            "code": "auth",
            "error": "Square rejected the access token",
            "count": 3,
            "reminder": False,
            "title": "Square needs attention",
            "summary": "Square (shop) needs attention — auth: Square rejected the access token (3 failures)",
            "channels": {"email": ["<subscription-uuid>"], "integration": []},
            "workspaceId": "<workspace-uuid>",
        },
        sent_by=["An integration failing (Alerts & health)"],
        triggerable=True,
        trigger_group=OPERATIONS,
        variables=COMMON_VARS
        + [
            EventVariable("integration_name", "The connection's name", "Shop", type="name"),
            EventVariable("integration_slug", "The connection's slug", "shop"),
            EventVariable("provider", "The provider's registry key", "square"),
            EventVariable("provider_name", "The provider's name", "Square", type="name"),
            EventVariable("alert_id", "The alert's ID (one per connection and error code)", "<alert-uuid>"),
            EventVariable("code", "The provider's error code", "auth"),
            EventVariable("error", "The latest failure's message", "The access token expired"),
            EventVariable("count", "Failures since the alert opened", "3", type="number"),
            EventVariable("reminder", "True when the alert was already open (a reminder)", "false"),
            EventVariable("title", "Short heading", "Square needs attention"),
            EventVariable("summary", "One line with the detail, for chat channels", "Square (shop) needs attention: auth — ..."),
        ],
    ),
    CatalogEntry(
        event_type="integration_attention_resolved",
        name="Integration Working Again",
        description="A connection that needed attention is working again — a passing health check, a successful action, "
        "or an admin's Resolve. Also delivered to every channel that delivered the alert.",
        category="Connect",
        payload=EventIntegrationAttentionData,
        example={
            "documentType": "integration",
            "operation": "info",
            "alertId": "<alert-uuid>",
            "integrationId": "<integration-uuid>",
            "integrationSlug": "shop",
            "integrationName": "Shop",
            "provider": "square",
            "providerName": "Square",
            "code": "auth",
            "count": 3,
            "resolution": "check",
            "title": "Square is working again",
            "summary": "Square (shop) is working again (auth resolved by a passing health check)",
            "channels": {"email": ["<subscription-uuid>"], "integration": []},
            "workspaceId": "<workspace-uuid>",
        },
        sent_by=["An integration working again: a passing health check, a successful action, or an admin"],
        triggerable=True,
        trigger_group=OPERATIONS,
        variables=COMMON_VARS
        + [
            EventVariable("integration_name", "The connection's name", "Shop", type="name"),
            EventVariable("provider_name", "The provider's name", "Square", type="name"),
            EventVariable("code", "The error code that was resolved", "auth"),
            EventVariable("resolution", "How it resolved (check, action, manual)", "check"),
            EventVariable("title", "Short heading", "Square is working again"),
            EventVariable("summary", "One line with the detail, for chat channels", "Square (shop) is working again"),
        ],
    ),
    CatalogEntry(
        event_type="integration_action_enabled",
        name="Integration Action Switched On",
        description="An integration action (an event → action connection) was switched on.",
        category="Connect",
        payload=EventAutomationToggledData,
        sent_by=["Switching an integration action on (Events page, API)", "An agent, after the admin approved it"],
        # Who turned outward-facing automation on or off is part of the security record.
        audit_locked=True,
        variables=COMMON_VARS
        + [
            EventVariable("name", "What was switched", "Slack → send_message", type="name"),
            EventVariable("automation_id", "Its id", "<automation-uuid>"),
            EventVariable("reacts_to", "The event it reacts to", "entry_published"),
            EventVariable("effective", "Whether it will now actually run", "true"),
            EventVariable("source_blueprint", "The integration blueprint that installed it", "announce-published-entries"),
            EventVariable("via", "Where it was switched: ui (a page or the API) or agent (approved by the admin)", "agent"),
            EventVariable("reason", "The agent's stated reason", "turn on publish announcements", type="string"),
        ],
    ),
    CatalogEntry(
        event_type="integration_action_disabled",
        name="Integration Action Switched Off",
        description="An integration action (an event → action connection) was switched off.",
        category="Connect",
        payload=EventAutomationToggledData,
        sent_by=["Switching an integration action off (Events page, API)", "An agent, after the admin approved it"],
        # Who turned outward-facing automation on or off is part of the security record.
        audit_locked=True,
        variables=COMMON_VARS
        + [
            EventVariable("name", "What was switched", "Slack → send_message", type="name"),
            EventVariable("automation_id", "Its id", "<automation-uuid>"),
            EventVariable("reacts_to", "The event it reacts to", "entry_published"),
            EventVariable("effective", "Whether it will now actually run", "true"),
            EventVariable("source_blueprint", "The integration blueprint that installed it", "announce-published-entries"),
            EventVariable("via", "Where it was switched: ui (a page or the API) or agent (approved by the admin)", "agent"),
            EventVariable("reason", "The agent's stated reason", "turn on publish announcements", type="string"),
        ],
    ),
    CatalogEntry(
        event_type="social_comment_received",
        name="Social Comment Received",
        description="A new comment, reply or mention arrived on a connected social network (Instagram, a Facebook Page, "
        "Bluesky, Mastodon…). Sent once per item, by the Social engagement scheduled task's poll, never for the account's own.",
        category="Connect",
        payload=EventSocialCommentData,
        sent_by=["The Social engagement scheduled task, once for each new comment, reply or mention on a connected network"],
        triggerable=True,
        trigger_group=SOCIAL,
        variables=COMMON_VARS
        + [
            EventVariable("id", "The item's id on its network (the comment_id of social.reply, .like, .hide…)", "17895695668004550"),
            EventVariable("kind", "comment, reply or mention", "comment"),
            EventVariable("text", "What was written", "What is the price?"),
            EventVariable("author", "Who wrote it: author.id, author.handle, author.name", "{handle: alice, name: Alice}", type="object"),
            EventVariable("post_id", "The post it is on, on its network", "17841400000000000"),
            EventVariable("post_url", "The post's address", "https://www.instagram.com/p/abc/"),
            EventVariable("created_at", "When it was written (ISO 8601, UTC)", "2026-10-20T11:42:00Z", type="datetime"),
            EventVariable("url", "The item's own address", "https://www.instagram.com/p/abc/c/1789/"),
            EventVariable("network", "The network's name", "instagram"),
            EventVariable("integration", "The connection's slug: what a step's `integration` names (${event.integration})", "ig"),
            EventVariable("integration_id", "The connection's id", "<integration-uuid>"),
            EventVariable(
                "bucket",
                "What it needs, when sorted on arrival: keyword (hit a rule's keyword) or support (emoji, tags, a few words of "
                "praise); empty while unsorted. One of keyword, lead, question, feedback, support, noise",
                "keyword",
            ),
        ],
    ),
    # ── Connect: Webhooks ─────────────────────────────────────────────────────
    CatalogEntry(
        event_type="incoming_webhook",
        name="Incoming Webhook Received",
        description="An external system POSTed to a tokened incoming-webhook URL. Automations can "
        "react to this and read the request body via $event.payload.",
        category="Connect",
        payload=EventIncomingWebhookData,
        sent_by=["A call to one of the workspace's incoming webhook URLs"],
        variables=COMMON_VARS
        + [
            EventVariable("webhook_slug", "Slug of the incoming webhook that fired", "stripe-payments", type="string"),
            EventVariable("webhook_name", "Name of the incoming webhook", "Stripe Payments", type="name"),
            EventVariable("source_ip", "IP address the request came from", "203.0.113.7", type="string"),
        ],
    ),
    CatalogEntry(
        event_type="incoming_webhook_verified",
        name="Incoming Webhook Verified",
        description="A sender checked one of the workspace's incoming webhook URLs before delivering (a GET with a challenge "
        "and the verify token it was given) and Marvin answered it. Deliveries are separate (Incoming Webhook Received); "
        "senders repeat checks now and then.",
        category="Connect",
        payload=EventIncomingWebhookData,
        sent_by=["A sender's verification request to an incoming webhook URL"],
        variables=COMMON_VARS
        + [
            EventVariable("webhook_slug", "Slug of the incoming webhook that was checked", "instagram-inbox", type="string"),
            EventVariable("webhook_name", "Name of the incoming webhook", "Instagram inbox", type="name"),
            EventVariable("source_ip", "IP address the request came from", "203.0.113.7", type="string"),
        ],
    ),
    CatalogEntry(
        event_type="webhook_created",
        name="Webhook Created",
        description="An outgoing webhook was added.",
        category="Connect",
        payload=EventWebhookConfigData,
        example=_op(_WEBHOOK_CONFIG_EXAMPLE, "create"),
        sent_by=["Adding an outgoing webhook (app, API)"],
        variables=COMMON_VARS + _WEBHOOK_VARS + [EventVariable("changed_by_name", "Who added it", "Jane Smith", type="name")],
    ),
    CatalogEntry(
        event_type="webhook_updated",
        name="Webhook Updated",
        description="An outgoing webhook's settings were changed.",
        category="Connect",
        payload=EventWebhookConfigData,
        example=_op(_WEBHOOK_CONFIG_EXAMPLE, "update"),
        sent_by=["Saving an outgoing webhook (app, API)"],
        variables=COMMON_VARS + _WEBHOOK_VARS + [EventVariable("changed_by_name", "Who changed it", "Jane Smith", type="name")],
    ),
    CatalogEntry(
        event_type="webhook_deleted",
        name="Webhook Deleted",
        description="An outgoing webhook was deleted.",
        category="Connect",
        payload=EventWebhookConfigData,
        example=_op(_WEBHOOK_CONFIG_EXAMPLE, "delete"),
        sent_by=["Deleting an outgoing webhook (app, API)"],
        variables=COMMON_VARS + _WEBHOOK_VARS + [EventVariable("changed_by_name", "Who deleted it", "Jane Smith", type="name")],
    ),
    CatalogEntry(
        # Hidden (_NO_EMITTER): one per delivery is noise, and the webhook's activity log already records each one.
        event_type="webhook_delivery_succeeded",
        hidden=True,  # one event per successful delivery would be noise next to the webhook's own activity log
        name="Webhook Delivery Succeeded",
        description="A webhook was delivered successfully.",
        category="Connect",
        variables=COMMON_VARS
        + [
            EventVariable("webhook_name", "Name of the webhook", "Deploy hook", type="name"),
            EventVariable("status_code", "HTTP response code received", "200", type="count"),
        ],
    ),
    CatalogEntry(
        event_type="webhook_delivery_failed",
        name="Webhook Delivery Failed",
        description="An outgoing webhook couldn't deliver an event, even after its retries.",
        category="Connect",
        payload=EventWebhookDeliveryData,
        example={
            "documentType": "webhook",
            "operation": "info",
            "webhookId": "<webhook-uuid>",
            "webhookName": "Deploy hook",
            "deliveredEventType": "webhook_triggered",
            "statusCode": 503,
            "errorMessage": "HTTP 503",
            "attempts": 3,
        },
        sent_by=["An outgoing webhook delivery failing after its retries (event, scheduled and test sends)"],
        triggerable=True,
        trigger_group=OPERATIONS,
        variables=COMMON_VARS
        + [
            EventVariable("webhook_id", "ID of the webhook", "<webhook-uuid>", type="string"),
            EventVariable("webhook_name", "Name of the webhook", "Deploy hook", type="name"),
            EventVariable("delivered_event_type", "The event it was delivering", "webhook_triggered", type="string"),
            EventVariable("status_code", "HTTP status of the last attempt (if the host answered)", "503", type="count"),
            EventVariable("error_message", "What went wrong", "HTTP 503", type="error"),
            EventVariable("attempts", "How many attempts were made", "3", type="count"),
        ],
    ),
    # ── Connect: API Clients ──────────────────────────────────────────────────
    CatalogEntry(
        event_type="api_client_created",
        name="API Client Created",
        description="A new API client was registered.",
        category="Connect",
        payload=EventAPIClientData,
        example=_op(_A_P_I_CLIENT_EXAMPLE, "create"),
        sent_by=["Creating an API client (app, API)"],
        variables=COMMON_VARS
        + [
            EventVariable("client_name", "Name of the API client", "My Site Client", type="name"),
            EventVariable("client_slug", "Slug of the API client", "my-site-client", type="slug"),
            EventVariable("created_by", "Who created the client", "Jane Smith", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="api_client_updated",
        name="API Client Updated",
        description="An API client's configuration was updated.",
        category="Connect",
        payload=EventAPIClientData,
        example=_op(_A_P_I_CLIENT_EXAMPLE, "update"),
        sent_by=["Editing an API client (app, API)"],
        variables=COMMON_VARS
        + [
            EventVariable("client_name", "Name of the API client", "My Site Client", type="name"),
            EventVariable("client_slug", "Slug of the API client", "my-site-client", type="slug"),
        ],
    ),
    CatalogEntry(
        event_type="api_client_deleted",
        name="API Client Deleted",
        description="An API client was deleted.",
        category="Connect",
        payload=EventAPIClientData,
        example=_op(_A_P_I_CLIENT_EXAMPLE, "delete"),
        sent_by=["Deleting an API client (app, API)"],
        variables=COMMON_VARS
        + [
            EventVariable("client_name", "Name of the deleted API client", "My Site Client", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="api_client_enabled",
        name="API Client Enabled",
        description="An API client was enabled.",
        category="Connect",
        payload=EventAPIClientData,
        sent_by=["Turning an API client on (app, API)"],
        variables=COMMON_VARS
        + [
            EventVariable("client_name", "Name of the API client", "My Site Client", type="name"),
            EventVariable("client_slug", "Slug of the API client", "my-site-client", type="slug"),
        ],
    ),
    CatalogEntry(
        event_type="api_client_disabled",
        name="API Client Disabled",
        description="An API client was disabled.",
        category="Connect",
        payload=EventAPIClientData,
        sent_by=["Turning an API client off (app, API)"],
        variables=COMMON_VARS
        + [
            EventVariable("client_name", "Name of the API client", "My Site Client", type="name"),
            EventVariable("client_slug", "Slug of the API client", "my-site-client", type="slug"),
        ],
    ),
    CatalogEntry(
        event_type="api_client_token_rotated",
        name="API Client Token Rotated",
        description="An API client's token was rotated (old token invalidated, new one issued).",
        category="Connect",
        payload=EventAPIClientData,
        sent_by=["Rotating an API client's token (app, API)"],
        variables=COMMON_VARS
        + [
            EventVariable("client_name", "Name of the API client", "My Site Client", type="name"),
        ],
    ),
    # ── Connect: Email templates ──────────────────────────────────────────────
    # Not subscribable and always audited, as they were before they had an entry (an uncatalogued type is
    # always audited): the record of who changed what an automated email says.
    CatalogEntry(
        event_type="email_template_created",
        name="Email Template Created",
        description="A workspace email template, or a platform admin's system template, was created.",
        category="Connect",
        payload=EventEmailTemplateData,
        sent_by=["Creating an email template (workspace Email settings, API)", "A platform admin creating a system email template"],
        enabled=False,
        audit_locked=True,
        variables=COMMON_VARS
        + [
            EventVariable("template_id", "The template's id", "<template-uuid>"),
            EventVariable("template_type", "What the template is for", "invitation"),
            EventVariable("system_template", "A platform-wide system template (not the workspace's own)", "false"),
        ],
    ),
    CatalogEntry(
        event_type="email_template_updated",
        name="Email Template Updated",
        description="A workspace email template, or a platform admin's system template, was updated.",
        category="Connect",
        payload=EventEmailTemplateData,
        sent_by=["Editing an email template (workspace Email settings, API)", "A platform admin editing a system email template"],
        enabled=False,
        audit_locked=True,
        variables=COMMON_VARS
        + [
            EventVariable("template_id", "The template's id", "<template-uuid>"),
            EventVariable("template_type", "What the template is for", "invitation"),
            EventVariable("system_template", "A platform-wide system template (not the workspace's own)", "false"),
        ],
    ),
    CatalogEntry(
        event_type="email_template_deleted",
        name="Email Template Deleted",
        description="A workspace email template, or a platform admin's system template, was deleted.",
        category="Connect",
        payload=EventEmailTemplateData,
        sent_by=["Deleting an email template (workspace Email settings, API)", "A platform admin deleting a system email template"],
        enabled=False,
        audit_locked=True,
        variables=COMMON_VARS
        + [
            EventVariable("template_id", "The template's id", "<template-uuid>"),
            EventVariable("template_type", "What the template is for", "invitation"),
            EventVariable("system_template", "A platform-wide system template (not the workspace's own)", "false"),
        ],
    ),
    # ── Security ─────────────────────────────────────────────────────────────
    CatalogEntry(
        event_type="api_token_created",
        scope="platform",
        name="API Token Created",
        description="A personal API token was created.",
        category="Security",
        payload=EventAPITokenData,
        sent_by=["Creating a personal API token (profile, API)"],
        variables=COMMON_VARS + _API_TOKEN_VARS,
    ),
    CatalogEntry(
        event_type="api_token_rotated",
        scope="platform",
        name="API Token Rotated",
        description="A personal API token was rotated (old token invalidated, new one issued).",
        category="Security",
        payload=EventAPITokenData,
        sent_by=["Rotating a personal API token (profile, API)"],
        variables=COMMON_VARS + _API_TOKEN_VARS,
    ),
    CatalogEntry(
        event_type="api_token_revoked",
        scope="platform",
        name="API Token Revoked",
        description="A personal API token was revoked or deleted, so it no longer works.",
        category="Security",
        payload=EventAPITokenData,
        sent_by=["Revoking or deleting a personal API token (profile, API)"],
        variables=COMMON_VARS + _API_TOKEN_VARS,
    ),
    CatalogEntry(
        event_type="api_rate_limit_exceeded",
        hidden=True,  # a security signal with no feature behind it yet: dispatch it, then drop hidden=True
        scope="platform",
        name="API Rate Limit Exceeded",
        description="An API rate limit was exceeded.",
        category="Security",
        variables=COMMON_VARS
        + [
            EventVariable("client_name", "Name of the API client", "My Site Client", type="name"),
            EventVariable("limit", "Rate limit that was exceeded", "1000", type="count"),
        ],
    ),
    CatalogEntry(
        event_type="login_failed_multiple_times",
        scope="platform",
        name="Repeated Login Failures",
        description="An account is being refused sign-ins after repeated failed attempts (for 15 minutes, then an hour).",
        category="Security",
        payload=EventLoginFailedData,
        sent_by=["Repeated failed sign-ins on one account (POST /api/auth/token)"],
        variables=COMMON_VARS
        + [
            EventVariable("username", "Account targeted", "jsmith", type="username"),
            EventVariable("attempt_count", "Number of failures", "5", type="count"),
            EventVariable("ip_address", "Client IP of the failure that started the refusal", "203.0.113.7", type="string"),
        ],
    ),
    CatalogEntry(
        event_type="suspicious_activity_detected",
        hidden=True,
        scope="platform",
        name="Suspicious Activity Detected",
        description="Suspicious activity was detected on an account or in the workspace.",
        category="Security",
        variables=COMMON_VARS
        + [
            EventVariable("username", "Account involved", "jsmith", type="username"),
            EventVariable("activity_description", "What was detected", "Multiple failed logins from new IP"),
        ],
    ),
    # ── Automation: Scheduled Tasks ───────────────────────────────────────────
    CatalogEntry(
        event_type="scheduled_task_created",
        name="Scheduled Task Created",
        description="A new scheduled task was created.",
        category="Automation",
        payload=EventScheduledTaskData,
        example=_op(_SCHEDULED_TASK_EXAMPLE, "info"),
        sent_by=["Creating a scheduled task (app, API)"],
        variables=COMMON_VARS
        + [
            EventVariable("task_name", "Name of the task", "Daily Cleanup", type="name"),
            EventVariable("task_type", "Type of task", "publish"),
        ],
    ),
    CatalogEntry(
        event_type="scheduled_task_updated",
        name="Scheduled Task Updated",
        description="A scheduled task's configuration was updated.",
        category="Automation",
        payload=EventScheduledTaskData,
        example=_op(_SCHEDULED_TASK_EXAMPLE, "info"),
        sent_by=["Editing a scheduled task (app, API)"],
        variables=COMMON_VARS
        + [
            EventVariable("task_name", "Name of the task", "Daily Cleanup", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="scheduled_task_deleted",
        name="Scheduled Task Deleted",
        description="A scheduled task was deleted.",
        category="Automation",
        payload=EventScheduledTaskData,
        example=_op(_SCHEDULED_TASK_EXAMPLE, "info"),
        sent_by=["Deleting a scheduled task (app, API)"],
        variables=COMMON_VARS
        + [
            EventVariable("task_name", "Name of the deleted task", "Daily Cleanup", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="automation_started",
        name="Workflow Started",
        # Not triggerable: reacting to a run starting would loop.
        description="A workflow run began; the run's automation_ran / automation_failed event carries the same execution id.",
        category="Automation",
        payload=EventAutomationData,
        example={
            "documentType": "ai",
            "operation": "info",
            "automationId": "<automation-uuid>",
            "automationSlug": "tag-new-recipes",
            "automationName": "Tag new recipes",
            "executionId": "<execution-uuid>",
            "trigger": "manual",
            "targetCount": 12,
            "ok": True,
            "workspaceId": "<workspace-uuid>",
        },
        sent_by=["A workflow starting a run"],
        variables=COMMON_VARS
        + [
            EventVariable("automation_name", "The workflow's name", "Tag new recipes", type="name"),
            EventVariable("automation_slug", "The workflow's slug", "tag-new-recipes"),
            EventVariable("execution_id", "The run's id, shared with the event that ends it", "<execution-uuid>"),
            EventVariable("trigger", "What started it (manual, schedule, chat, event, incoming_webhook, chained, on_error)", "manual"),
            EventVariable("target_count", "For a target-query run, how many entries it acts on", "12", type="number"),
        ],
    ),
    CatalogEntry(
        event_type="automation_ran",
        name="Workflow Ran",
        # Not an "event" trigger: it drives the chained / on_error trigger types. Not subscribable and always
        # audited, as before it had an entry.
        description="A workflow run finished; what each step did is in its steps.",
        category="Automation",
        payload=EventAutomationData,
        sent_by=["A workflow run finishing"],
        enabled=False,
        audit_locked=True,
        variables=COMMON_VARS
        + [
            EventVariable("automation_name", "The workflow's name", "Tag new recipes", type="name"),
            EventVariable("automation_slug", "The workflow's slug", "tag-new-recipes"),
            EventVariable("execution_id", "The run's id, shared with its automation_started event", "<execution-uuid>"),
            EventVariable("error", "Why it failed (failed runs)", "", type="error"),
        ],
    ),
    CatalogEntry(
        event_type="automation_failed",
        name="Workflow Failed",
        # Not an "event" trigger: it drives the chained / on_error trigger types. Not subscribable and always
        # audited, as before it had an entry.
        description="A workflow run failed; its error names the step that failed.",
        category="Automation",
        payload=EventAutomationData,
        sent_by=["A workflow run failing"],
        enabled=False,
        audit_locked=True,
        variables=COMMON_VARS
        + [
            EventVariable("automation_name", "The workflow's name", "Tag new recipes", type="name"),
            EventVariable("automation_slug", "The workflow's slug", "tag-new-recipes"),
            EventVariable("execution_id", "The run's id, shared with its automation_started event", "<execution-uuid>"),
            EventVariable("error", "Why it failed (failed runs)", "", type="error"),
        ],
    ),
    CatalogEntry(
        event_type="automation_enabled",
        name="Workflow Switched On",
        description="A workflow was switched on.",
        category="Automation",
        payload=EventAutomationToggledData,
        sent_by=["Switching a workflow on (Workflows page, API)", "An agent, after the admin approved it"],
        # Who turned outward-facing automation on or off is part of the security record.
        audit_locked=True,
        variables=COMMON_VARS
        + [
            EventVariable("name", "What was switched", "Slack → send_message", type="name"),
            EventVariable("automation_id", "Its id", "<automation-uuid>"),
            EventVariable("reacts_to", "The event it reacts to", "entry_published"),
            EventVariable("effective", "Whether it will now actually run", "true"),
            EventVariable("source_blueprint", "The integration blueprint that installed it", "announce-published-entries"),
            EventVariable("via", "Where it was switched: ui (a page or the API) or agent (approved by the admin)", "agent"),
            EventVariable("reason", "The agent's stated reason", "turn on publish announcements", type="string"),
        ],
    ),
    CatalogEntry(
        event_type="automation_disabled",
        name="Workflow Switched Off",
        description="A workflow was switched off.",
        category="Automation",
        payload=EventAutomationToggledData,
        sent_by=["Switching a workflow off (Workflows page, API)", "An agent, after the admin approved it"],
        # Who turned outward-facing automation on or off is part of the security record.
        audit_locked=True,
        variables=COMMON_VARS
        + [
            EventVariable("name", "What was switched", "Slack → send_message", type="name"),
            EventVariable("automation_id", "Its id", "<automation-uuid>"),
            EventVariable("reacts_to", "The event it reacts to", "entry_published"),
            EventVariable("effective", "Whether it will now actually run", "true"),
            EventVariable("source_blueprint", "The integration blueprint that installed it", "announce-published-entries"),
            EventVariable("via", "Where it was switched: ui (a page or the API) or agent (approved by the admin)", "agent"),
            EventVariable("reason", "The agent's stated reason", "turn on publish announcements", type="string"),
        ],
    ),
    CatalogEntry(
        event_type="webhook_task",
        name="Webhook Task (internal)",
        description="Internal scheduler tick that dispatches due webhooks. Not subscribable; "
        "delivery outcomes are recorded in webhook_execution_logs.",
        category="Automation",
        payload=EventWebhookData,
        internal=True,
        sent_by=["The scheduler's webhook tick", "Re-running today's scheduled webhooks or testing one (app, API)"],
        enabled=False,  # internal plumbing — not offered for subscription
        audited=False,  # high-frequency noise — kept out of the audit log
    ),
    CatalogEntry(
        event_type="scheduled_task_triggered",
        name="Scheduled Task Triggered",
        description="A scheduled task was manually triggered.",
        category="Automation",
        payload=EventScheduledTaskData,
        internal=True,
        sent_by=["The scheduler, when a task is due", "Run now (workspace or admin Scheduled Tasks)"],
        leads_to=["scheduled_task_started", "scheduled_task_completed", "scheduled_task_failed"],
        audited=False,  # internal trigger — outcome captured by started/completed/failed
        variables=COMMON_VARS
        + [
            EventVariable("task_name", "Name of the task", "Daily Cleanup", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="scheduled_task_started",
        name="Scheduled Task Started",
        description="A scheduled task has begun execution.",
        category="Automation",
        payload=EventScheduledTaskData,
        internal=True,
        sent_by=["Running a scheduled task"],
        audited=False,  # start marker — completed/failed carry the audit value
        variables=COMMON_VARS
        + [
            EventVariable("task_name", "Name of the task", "Daily Cleanup", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="scheduled_task_completed",
        name="Scheduled Task Completed",
        description=(
            "A scheduled task ran successfully and had something to report, or was run by hand. Routine runs with nothing to do are not announced."
        ),
        category="Automation",
        payload=EventScheduledTaskData,
        example={
            "documentType": "generic",
            "operation": "info",
            "taskId": "<task-uuid>",
            "taskName": "Daily Cleanup",
            "taskSlug": "daily-cleanup",
            "taskType": "cleanup_temp_files",
            "workspaceId": "<workspace-uuid>",
            "workspaceName": "My Workspace",
            "enabled": True,
            "lastStatus": "completed",
        },
        internal=True,
        sent_by=["Running a scheduled task, when it succeeds"],
        variables=COMMON_VARS
        + [
            EventVariable("task_name", "Name of the task", "Daily Cleanup", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="scheduled_task_failed",
        name="Scheduled Task Failed",
        description="A scheduled task failed to execute.",
        category="Automation",
        payload=EventScheduledTaskData,
        internal=True,
        sent_by=["Running a scheduled task, when it fails"],
        triggerable=True,
        trigger_group=OPERATIONS,
        variables=COMMON_VARS
        + [
            EventVariable("task_id", "ID of the task", "<task-uuid>"),
            EventVariable("task_name", "Name of the failed task", "Daily Cleanup", type="name"),
            EventVariable("task_slug", "The task's slug", "daily-cleanup"),
            EventVariable("task_type", "What kind of task it is", "cleanup"),
            EventVariable("error_message", "What went wrong", "Connection timeout", type="error"),
            EventVariable("consecutive_failures", "Runs in a row that have failed, this one included (1 = the first)", "2", type="count"),
            EventVariable("transient", "True for a network blip (a timeout, a dropped connection) rather than a real error", "false"),
        ],
    ),
    CatalogEntry(
        event_type="scheduled_task_cancelled",
        hidden=True,
        name="Scheduled Task Cancelled",
        description="A scheduled task execution was cancelled.",
        category="Automation",
        variables=COMMON_VARS
        + [
            EventVariable("task_name", "Name of the task", "Daily Cleanup", type="name"),
        ],
    ),
    # ── Collaboration ────────────────────────────────────────────────────────
    CatalogEntry(
        event_type="comment_added",
        hidden=True,
        name="Comment Added",
        description="A comment was added to an entry.",
        category="Collaboration",
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Entry that was commented on", "My Post", type="title"),
            EventVariable("commenter_name", "Who left the comment", "Jane Smith", type="name"),
            EventVariable("comment_excerpt", "First part of the comment", "Great post!"),
        ],
    ),
    CatalogEntry(
        event_type="comment_updated",
        hidden=True,
        name="Comment Updated",
        description="A comment on an entry was edited.",
        category="Collaboration",
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Entry that was commented on", "My Post", type="title"),
            EventVariable("commenter_name", "Who left the comment", "Jane Smith", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="comment_deleted",
        hidden=True,
        name="Comment Deleted",
        description="A comment on an entry was deleted.",
        category="Collaboration",
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Entry the comment was on", "My Post", type="title"),
            EventVariable("commenter_name", "Who left the original comment", "Jane Smith", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="mention_created",
        hidden=True,
        name="Mention",
        description="A user was mentioned in content.",
        category="Collaboration",
        variables=COMMON_VARS
        + [
            EventVariable("mentioned_user", "Username who was mentioned", "jsmith", type="username"),
            EventVariable("mentioned_by", "Who made the mention", "Jane Smith", type="name"),
            EventVariable("entry_title", "Where the mention occurred", "My Post", type="title"),
        ],
    ),
    CatalogEntry(
        event_type="entry_shared",
        hidden=True,
        name="Entry Shared",
        description="An entry was shared with another user.",
        category="Collaboration",
        emittable=True,
        variables=COMMON_VARS
        + [
            EventVariable("entry_title", "Title of the shared entry", "My Post", type="title"),
            EventVariable("shared_by", "Who shared the entry", "Jane Smith", type="name"),
            EventVariable("shared_with", "Who it was shared with", "jsmith", type="username"),
        ],
    ),
    # ── Workflows: approval steps ───────────────────────────────────────────
    CatalogEntry(
        event_type="workflow_approval_requested",
        name="Workflow Approval Requested",
        description="A workflow run is waiting at an Approval step; the approvers are told and decide in Automation → Approvals.",
        category="Automation",
        payload=EventWorkflowApprovalData,
        sent_by=["A workflow run reaching an Approval step"],
        variables=COMMON_VARS
        + [
            EventVariable("approval_id", "The waiting approval", "3c9a…", type="string"),
            EventVariable("automation_name", "The workflow's name", "Publish with sign-off", type="name"),
            EventVariable("automation_slug", "The workflow's slug", "publish-with-sign-off"),
            EventVariable("message", "What the approvers are asked", "Publish “Spring menu”?"),
            EventVariable("entry_id", "The entry the run acts on, if any", "8b1d…", type="string"),
            EventVariable("expires_at", "When it expires (the run then goes on as expired)", "2026-10-14T12:00:00"),
        ],
    ),
    CatalogEntry(
        event_type="workflow_alert",
        name="Workflow Alert",
        description="A workflow's Send an alert step: the bell shows it (with its details behind More), and Settings → Automation → "
        "Notifications sends it where “Sent by a workflow” alerts go.",
        category="Automation",
        payload=EventWorkflowAlertData,
        sent_by=["A workflow's Send an alert step"],
        variables=COMMON_VARS
        + [
            EventVariable("automation_name", "The workflow's name", "Low stock check", type="name"),
            EventVariable("automation_slug", "The workflow's slug", "low-stock-check"),
            EventVariable("title", "The alert's title", "Stock low: Brass lantern", type="title"),
            EventVariable("message", "What it says up front", "Only 2 left."),
            EventVariable("details", "The longer part, shown when it is expanded", "Ordered 14 this week…"),
            EventVariable("link", "Where it points", "/automation/workflows"),
        ],
    ),
    CatalogEntry(
        event_type="workflow_approval_decided",
        name="Workflow Approval Decided",
        description="A waiting workflow run was approved, denied, expired, or found stale (the entry changed after it was asked) — and went on.",
        category="Automation",
        payload=EventWorkflowApprovalData,
        sent_by=["Approving or denying in Automation → Approvals", "Expiring approvals left waiting (hourly)"],
        variables=COMMON_VARS
        + [
            EventVariable("approval_id", "The approval", "3c9a…", type="string"),
            EventVariable("automation_name", "The workflow's name", "Publish with sign-off", type="name"),
            EventVariable("status", "approved | denied | expired | stale", "approved"),
            EventVariable("note", "The decider's note, if any", ""),
        ],
    ),
    # ── AI: ask-first approvals ──────────────────────────────────────────────
    CatalogEntry(
        event_type="approval_requested",
        name="Agent Approval Requested",
        description=(
            'An agent run paused for the user\'s decision: a tool marked "ask first" is waiting — its own, or one a specialist it '
            "handed off to asked for (via_agent)."
        ),
        category="AI",
        payload=EventAIApprovalData,
        sent_by=["An AI run pausing to ask before a tool call"],
        variables=COMMON_VARS
        + [
            EventVariable("agent_slug", "The agent whose run is waiting", "marvin"),
            EventVariable("thread_id", "The Ask thread the run is parked on", "b7c1…", type="string"),
            EventVariable("execution_id", "The AI execution row of the run", "9f2e…", type="string"),
            EventVariable("calls", "The tool calls waiting: [{id, tool, arguments}]", "[]", type="string"),
            EventVariable("decisions", "Empty on a request", "", type="string"),
            EventVariable("via_agent", "When every call belongs to one specialist Marvin handed off to: its slug", "workshop"),
            EventVariable("child_thread_id", "That specialist's thread", "c4d2…", type="string"),
            EventVariable("child_execution_id", "That specialist's AI execution row", "1a7b…", type="string"),
        ],
    ),
    CatalogEntry(
        event_type="approval_granted",
        name="Agent Approval Granted",
        description="The user approved at least one of the tool calls a paused agent run was waiting on; the run resumed.",
        category="AI",
        payload=EventAIApprovalData,
        sent_by=["Approving a paused AI tool call"],
        variables=COMMON_VARS
        + [
            EventVariable("agent_slug", "The agent whose run resumed", "marvin"),
            EventVariable("thread_id", "The Ask thread the run was parked on", "b7c1…", type="string"),
            EventVariable("execution_id", "The AI execution row of the run", "9f2e…", type="string"),
            EventVariable("calls", "The approved tool calls: [{id, tool, arguments, via?}]", "[]", type="string"),
            EventVariable("decisions", "Per call id: approve | deny", "{}", type="string"),
            EventVariable("via_agent", "When every call belongs to one specialist Marvin handed off to: its slug", "workshop"),
            EventVariable("child_thread_id", "That specialist's thread", "c4d2…", type="string"),
            EventVariable("child_execution_id", "That specialist's AI execution row", "1a7b…", type="string"),
            EventVariable("decided_by", "The user who decided (empty when the system ended it)", "5e0a…", type="string"),
            EventVariable("surface", "Where it was decided: ask_page | bubble", "ask_page"),
        ],
    ),
    CatalogEntry(
        event_type="approval_rejected",
        name="Agent Approval Rejected",
        description=(
            "The user denied at least one of the tool calls a paused agent run was waiting on (a new message denies them all; "
            "a request not decided in time expires)."
        ),
        category="AI",
        payload=EventAIApprovalData,
        sent_by=[
            "Denying a paused AI tool call",
            "Sending a new message instead of answering (the paused call is abandoned)",
            "Expiring runs left waiting too long (hourly)",
        ],
        variables=COMMON_VARS
        + [
            EventVariable("agent_slug", "The agent whose run was waiting", "marvin"),
            EventVariable("thread_id", "The Ask thread the run was parked on", "b7c1…", type="string"),
            EventVariable("execution_id", "The AI execution row of the run", "9f2e…", type="string"),
            EventVariable("calls", "The denied tool calls: [{id, tool, arguments, via?}]", "[]", type="string"),
            EventVariable("decisions", "Per call id: approve | deny", "{}", type="string"),
            EventVariable("via_agent", "When every call belongs to one specialist Marvin handed off to: its slug", "workshop"),
            EventVariable("child_thread_id", "That specialist's thread", "c4d2…", type="string"),
            EventVariable("child_execution_id", "That specialist's AI execution row", "1a7b…", type="string"),
            EventVariable("decided_by", "The user who decided (empty when the system ended it)", "5e0a…", type="string"),
            EventVariable("surface", "Where it was decided: ask_page | bubble", "ask_page"),
            EventVariable("reason", "Set when no user decided: abandoned | expired | no_longer_permitted", "expired"),
        ],
    ),
    # ── System: Storage ───────────────────────────────────────────────────────
    CatalogEntry(
        event_type="storage_quota_warning",
        hidden=True,
        name="Storage Quota Warning",
        description="Storage usage is approaching the limit.",
        category="System",
        variables=COMMON_VARS
        + [
            EventVariable("usage_percent", "Percentage of quota used", "85", type="percent"),
            EventVariable("used_gb", "GB currently used", "8.5", type="size"),
            EventVariable("quota_gb", "Total quota in GB", "10", type="size"),
        ],
    ),
    CatalogEntry(
        event_type="storage_quota_exceeded",
        hidden=True,
        name="Storage Quota Exceeded",
        description="Storage quota has been exceeded.",
        category="System",
        variables=COMMON_VARS
        + [
            EventVariable("usage_percent", "Percentage of quota used", "103", type="percent"),
            EventVariable("used_gb", "GB currently used", "10.3", type="size"),
            EventVariable("quota_gb", "Total quota in GB", "10", type="size"),
        ],
    ),
    CatalogEntry(
        event_type="storage_provider_changed",
        scope="platform",
        name="Storage Provider Changed",
        description="A platform admin changed where new asset uploads are stored (existing files stay where they are).",
        category="System",
        payload=EventStorageProviderChangedData,
        sent_by=["A platform admin choosing the provider for new uploads (Admin → Storage)"],
        variables=COMMON_VARS
        + [
            EventVariable("previous_provider", "The previous choice (empty: STORAGE_PROVIDER)", "local"),
            EventVariable("provider", "The new choice (empty: STORAGE_PROVIDER)", "s3"),
            EventVariable("effective_provider", "Where new uploads go now", "s3"),
            EventVariable("changed_by_name", "Name of the admin who changed it", "Jane Smith", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="workspace_storage_copy_started",
        name="Copying Files to the Workspace's Bucket",
        description="Copying this workspace's existing files into its own bucket started (originals are kept).",
        category="Assets",
        payload=EventWorkspaceStorageCopyData,
        sent_by=["A workspace owner starting a copy (Workspace settings → Storage → Copy existing files here)"],
        triggerable=True,
        variables=COMMON_VARS
        + [
            EventVariable("bucket_label", "The bucket's name in Marvin", "Our R2 bucket", type="name"),
            EventVariable("location", "Where the files go: ws:<connection id>", "ws:561e4c27-9cd3-4178-bae9-a1973bb85403"),
            EventVariable("files", "Files to copy", "51", type="count"),
            EventVariable("bytes", "Their size", "3984588", type="size"),
            EventVariable("started_by_name", "Who started it", "Jane Smith", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="workspace_storage_copy_finished",
        name="Files Copied to the Workspace's Bucket",
        description="Copying this workspace's files into its own bucket finished: how many moved, and any that failed.",
        category="Assets",
        payload=EventWorkspaceStorageCopyData,
        sent_by=["The 'Copy files to …' scheduled task, when it ends (successfully or not)"],
        triggerable=True,
        variables=COMMON_VARS
        + [
            EventVariable("bucket_label", "The bucket's name in Marvin", "Our R2 bucket", type="name"),
            EventVariable("location", "Where the files went: ws:<connection id>", "ws:561e4c27-9cd3-4178-bae9-a1973bb85403"),
            EventVariable("moved", "Files now served from the bucket", "51", type="count"),
            EventVariable("already_there", "Files whose copy was already there", "0", type="count"),
            EventVariable("changed_meanwhile", "Files changed or deleted while copying (left as they were)", "0", type="count"),
            EventVariable("failed", "Files that failed (listed in failures)", "0", type="count"),
            EventVariable("copied_bytes", "Data copied", "3984588", type="size"),
        ],
    ),
    CatalogEntry(
        event_type="workspace_storage_unhealthy",
        name="Workspace Bucket Failing",
        description="The workspace's own bucket failed its hourly check twice in a row: uploads stop until it passes again.",
        category="Assets",
        payload=EventWorkspaceStorageHealthData,
        sent_by=["The hourly Check Workspace Storage system task"],
        triggerable=True,
        variables=COMMON_VARS
        + [
            EventVariable("bucket_label", "The bucket's name in Marvin", "Our R2 bucket", type="name"),
            EventVariable("location", "ws:<connection id>", "ws:561e4c27-9cd3-4178-bae9-a1973bb85403"),
            EventVariable("error", "Why the check failed", "put: the key is invalid or revoked (InvalidAccessKeyId)", type="error"),
            EventVariable("consecutive_failures", "Failed checks in a row", "2", type="count"),
        ],
    ),
    CatalogEntry(
        event_type="workspace_storage_recovered",
        name="Workspace Bucket Working Again",
        description="The workspace's own bucket passed its hourly check after failing: uploads go there again.",
        category="Assets",
        payload=EventWorkspaceStorageHealthData,
        sent_by=["The hourly Check Workspace Storage system task"],
        triggerable=True,
        variables=COMMON_VARS
        + [
            EventVariable("bucket_label", "The bucket's name in Marvin", "Our R2 bucket", type="name"),
            EventVariable("location", "ws:<connection id>", "ws:561e4c27-9cd3-4178-bae9-a1973bb85403"),
        ],
    ),
    CatalogEntry(
        event_type="workspace_backup_saved",
        name="Workspace Backup Saved",
        description="The workspace's backup bundle was saved to its own private backup bucket.",
        category="Workspaces",
        payload=EventWorkspaceBackupData,
        sent_by=["The daily Workspace Backup Bundles task", "Back up now (Workspace settings → Storage)"],
        triggerable=True,
        variables=COMMON_VARS
        + [
            EventVariable("bucket_label", "The backup bucket's name in Marvin", "Our backups", type="name"),
            EventVariable("key", "Where it was saved", "marvin-backups/mash-burn-co/20261014T030000Z-mash-burn-co-backup-2026-10-14.zip"),
            EventVariable("size", "Its size", "5242880", type="size"),
            EventVariable("pruned", "Older backups deleted", "1", type="count"),
            EventVariable("trigger", "scheduled or manual", "scheduled"),
        ],
    ),
    CatalogEntry(
        event_type="workspace_backup_failed",
        name="Workspace Backup Failed",
        description="The workspace's backup couldn't be saved to its own backup bucket.",
        category="Workspaces",
        payload=EventWorkspaceBackupData,
        sent_by=["The daily Workspace Backup Bundles task", "Back up now (Workspace settings → Storage)"],
        triggerable=True,
        variables=COMMON_VARS
        + [
            EventVariable("bucket_label", "The backup bucket's name in Marvin", "Our backups", type="name"),
            EventVariable("error", "Why it failed", "the workspace's backup bucket can't be reached", type="error"),
            EventVariable("trigger", "scheduled or manual", "scheduled"),
        ],
    ),
    CatalogEntry(
        event_type="mcp_connection_authorized",
        scope="platform",
        name="MCP App Connected",
        description="A user let an MCP app (claude.ai, ChatGPT, Claude Code…) use Marvin as them in one workspace.",
        category="Security",
        payload=EventMcpConnectionData,
        sent_by=["The remote MCP consent page (Approve)"],
        variables=COMMON_VARS
        + [
            EventVariable("client_name", "What the app calls itself (unverified)", "Claude", type="name"),
            EventVariable("redirect_host", "Where the approval went back to", "claude.ai"),
            EventVariable("access", "read or write", "read"),
            EventVariable("workspace_name", "The workspace it can use", "Mash & Burn Co", type="name"),
            EventVariable("user_name", "The user it acts as", "Jane Smith", type="name"),
            EventVariable("reason", "Why it was revoked", "user"),
        ],
    ),
    CatalogEntry(
        event_type="mcp_connection_revoked",
        scope="platform",
        name="MCP App Disconnected",
        description="An MCP app's access was revoked: by its user, an admin, or Marvin (membership lost, a reused token, a dev refresh).",
        category="Security",
        payload=EventMcpConnectionData,
        sent_by=["Connected apps (Revoke)", "Admin → Connected apps", "Marvin itself"],
        variables=COMMON_VARS
        + [
            EventVariable("client_name", "What the app calls itself (unverified)", "Claude", type="name"),
            EventVariable("redirect_host", "Where the approval went back to", "claude.ai"),
            EventVariable("access", "read or write", "read"),
            EventVariable("workspace_name", "The workspace it can use", "Mash & Burn Co", type="name"),
            EventVariable("user_name", "The user it acts as", "Jane Smith", type="name"),
            EventVariable("reason", "Why it was revoked", "user"),
        ],
    ),
    CatalogEntry(
        event_type="mcp_token_reuse_detected",
        scope="platform",
        name="MCP Token Reused",
        description="An MCP app presented a refresh token that had already been used; a copy may be elsewhere, so its access was revoked.",
        category="Security",
        payload=EventMcpConnectionData,
        sent_by=["The remote MCP token endpoint"],
        variables=COMMON_VARS
        + [
            EventVariable("client_name", "What the app calls itself (unverified)", "Claude", type="name"),
            EventVariable("redirect_host", "Where the approval went back to", "claude.ai"),
            EventVariable("access", "read or write", "read"),
            EventVariable("workspace_name", "The workspace it can use", "Mash & Burn Co", type="name"),
            EventVariable("user_name", "The user it acts as", "Jane Smith", type="name"),
            EventVariable("reason", "Why it was revoked", "user"),
        ],
    ),
    CatalogEntry(
        event_type="storage_public_domain_changed",
        scope="platform",
        name="Workspace Asset Domain Changed",
        description="A platform admin changed the public domain a workspace's remote-stored assets are served from.",
        category="System",
        payload=EventStoragePublicDomainChangedData,
        sent_by=["A platform admin setting a workspace's public asset domain (Admin → Storage)"],
        variables=COMMON_VARS
        + [
            EventVariable("previous_url", "The previous domain (empty: the platform default)", "https://assets.iwobble.com", type="url"),
            EventVariable("url", "The new domain (empty: the platform default)", "https://assets.gracemartinfranklin.com", type="url"),
            EventVariable("changed_by_name", "Name of the admin who changed it", "Jane Smith", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="platform_settings_changed",
        scope="platform",
        name="Platform Settings Changed",
        description="A platform admin changed a platform-wide setting, such as where platform alerts are sent.",
        category="System",
        payload=EventPlatformSettingsChangedData,
        sent_by=["A platform admin saving Admin → Platform alerts"],
        variables=COMMON_VARS
        + [
            EventVariable("setting", "The platform setting that changed", "platform_alerts", type="string"),
            EventVariable("changed_by_name", "Name of the admin who changed it", "Jane Smith", type="name"),
        ],
    ),
    # ── System: Backups ───────────────────────────────────────────────────────
    CatalogEntry(
        event_type="backup_started",
        hidden=True,  # a run records itself when it ends; nothing announces its start
        scope="platform",
        name="Backup Started",
        description="A database backup has started.",
        category="System",
        variables=COMMON_VARS + [],
    ),
    CatalogEntry(
        event_type="backup_completed",
        scope="platform",
        name="Backup Completed",
        description="A backup target's run finished: the database, the config archive and the asset mirror were all saved.",
        category="System",
        payload=EventBackupData,
        sent_by=[
            "The backup health check, for each successful run a backup CronJob recorded (Admin → Backup health); "
            "reason recovered on the first one after a failed, partial or overdue incident"
        ],
        variables=COMMON_VARS + _BACKUP_VARS,
    ),
    CatalogEntry(
        event_type="backup_failed",
        scope="platform",
        name="Backup Failed",
        description=(
            "A backup target's run failed, or saved the database but not everything else (partial), or no "
            "successful run arrived in time (overdue: the job never ran, or died before recording itself)."
        ),
        category="System",
        payload=EventBackupData,
        sent_by=[
            "The backup health check, for the first failed or partial run a backup CronJob recorded in an incident (not its retries)",
            "The backup health check, once per incident, when a target has no successful run within its window",
        ],
        variables=COMMON_VARS
        + _BACKUP_VARS
        + [
            EventVariable("error_message", "What went wrong", "the key is invalid or revoked — update the Secret that holds it", type="error"),
            EventVariable("last_success_at", "When the last successful run started", "2026-10-07T15:00:04Z", type="datetime"),
        ],
    ),
    # ── AI ──────────────────────────────────────────────────────────────────
    CatalogEntry(
        event_type="ai_operation_executed",
        name="AI Operation Executed",
        description="An AI operation completed successfully.",
        category="AI",
        payload=EventAIOperationData,
        sent_by=["Running an AI operation (app, API, CLI, MCP)", "An integration capability's AI call"],
        variables=COMMON_VARS
        + [
            EventVariable("operation_slug", "The operation that ran", "generate-summary"),
            EventVariable("model_id", "Model used", "gpt-4o-mini"),
            EventVariable("total_tokens", "Total tokens used", "1223", type="number"),
            EventVariable("estimated_cost_usd", "Estimated cost (USD)", "0.0002", type="number"),
        ],
    ),
    CatalogEntry(
        event_type="ai_operation_failed",
        name="AI Operation Failed",
        description="An AI operation failed to complete.",
        category="AI",
        payload=EventAIOperationData,
        sent_by=["Running an AI operation (app, API, CLI, MCP), when it fails", "An integration capability's AI call, when it fails"],
        variables=COMMON_VARS
        + [
            EventVariable("operation_slug", "The operation that ran", "generate-summary"),
            EventVariable("model_id", "Model attempted", "gpt-4o-mini"),
            EventVariable("error_message", "What went wrong", "insufficient_quota", type="error"),
        ],
    ),
    CatalogEntry(
        event_type="ai_embeddings_reindexed",
        name="AI Embeddings Reindexed",
        description="Workspace embeddings were (re)indexed for semantic search / RAG.",
        category="AI",
        payload=EventAIEmbeddingsData,
        sent_by=[
            "Reindexing the workspace for AI search (AI settings, API)",
            "Refreshing AI search after a content change (built-in)",
            "The Reindex Embeddings scheduled task",
        ],
        variables=COMMON_VARS
        + [
            EventVariable("model_id", "Embedding model", "text-embedding-3-small"),
            EventVariable("entities_indexed", "Entities embedded", "70", type="number"),
            EventVariable("chunks_indexed", "Chunks embedded", "70", type="number"),
        ],
    ),
    CatalogEntry(
        event_type="ai_budget_threshold_reached",
        name="AI Budget Threshold Reached",
        description="Workspace AI spend crossed a budget warning threshold (~80% of the monthly cost limit).",
        category="AI",
        payload=EventAIBudgetData,
        sent_by=["An AI call crossing the workspace's monthly budget warning (AI operations, workflow steps, persona lines)"],
        triggerable=True,
        trigger_group=OPERATIONS,
        variables=COMMON_VARS
        + [
            EventVariable("current_value", "Current monthly spend (USD)", "40.00", type="number"),
            EventVariable("limit_value", "Monthly cost limit (USD)", "50.00", type="number"),
            EventVariable("percent", "Percent of limit reached", "80", type="number"),
            EventVariable("detail", "One line saying what was reached", "AI spend reached 80% of the $50.00 monthly limit"),
        ],
    ),
    CatalogEntry(
        event_type="ai_model_unpriced",
        name="AI Model Has No Price",
        description=(
            "The workspace started running an AI model Marvin has no price for: its runs are counted but their cost "
            "is unknown, so the monthly cost limit can't see it. Sent once per provider and model."
        ),
        category="AI",
        payload=EventAIBudgetData,
        sent_by=["The hourly unpriced-model check (scheduler)"],
        variables=COMMON_VARS
        + [
            EventVariable("provider_type", "The AI provider", "anthropic"),
            EventVariable("model_id", "The model with no price", "claude-new-model"),
        ],
    ),
    CatalogEntry(
        event_type="ai_budget_exceeded",
        name="AI Budget Exceeded",
        description="The workspace monthly AI cost limit was reached.",
        category="AI",
        payload=EventAIBudgetData,
        sent_by=["An AI call going over the workspace's monthly budget (AI operations, workflow steps, persona lines)"],
        triggerable=True,
        trigger_group=OPERATIONS,
        variables=COMMON_VARS
        + [
            EventVariable("current_value", "Current monthly spend (USD)", "50.00", type="number"),
            EventVariable("limit_value", "Monthly cost limit (USD)", "50.00", type="number"),
            EventVariable("detail", "One line saying what was reached", "Monthly AI cost limit of $50.00 reached (spent $50.12)"),
        ],
    ),
    CatalogEntry(
        event_type="ai_provider_quota_exceeded",
        name="AI Provider Quota Exceeded",
        description="The AI provider rejected a call for lack of quota/credits (no tokens available).",
        category="AI",
        payload=EventAIBudgetData,
        sent_by=["An AI provider refusing a call for lack of quota or credits"],
        variables=COMMON_VARS
        + [
            EventVariable("provider_type", "Provider", "openai"),
            EventVariable("operation_slug", "Operation attempted", "generate-summary"),
            EventVariable("detail", "Provider error detail", "insufficient_quota", type="error"),
        ],
    ),
    # ── Secrets ─────────────────────────────────────────────────────────────
    # Payloads carry the slug/name only — never the secret value (a leak vector; see event_types.py).
    CatalogEntry(
        event_type="secret_created",
        name="Secret Created",
        description="A workspace secret was created.",
        category="Secrets",
        payload=EventSecretData,
        sent_by=["Creating a secret (Secrets settings, API)"],
        variables=COMMON_VARS
        + [
            EventVariable("slug", "The secret's reference slug", "OPENAI_API_KEY", type="string"),
            EventVariable("name", "The secret's label", "OpenAI Key", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="secret_updated",
        name="Secret Updated",
        description="A workspace secret's name, description, or value changed. The value is never included.",
        category="Secrets",
        payload=EventSecretData,
        sent_by=["Editing a secret (Secrets settings, API)"],
        variables=COMMON_VARS
        + [
            EventVariable("slug", "The secret's reference slug", "OPENAI_API_KEY", type="string"),
            EventVariable("name", "The secret's label", "OpenAI Key", type="name"),
        ],
    ),
    CatalogEntry(
        event_type="secret_deleted",
        name="Secret Deleted",
        description="A workspace secret was deleted.",
        category="Secrets",
        payload=EventSecretData,
        sent_by=["Deleting a secret (Secrets settings, API)"],
        variables=COMMON_VARS
        + [
            EventVariable("slug", "The secret's reference slug", "OPENAI_API_KEY", type="string"),
            EventVariable("name", "The secret's label", "OpenAI Key", type="name"),
        ],
    ),
    # ── Variables ───────────────────────────────────────────────────────────
    # Variables are plain-text, so the payload may carry the value.
    CatalogEntry(
        event_type="variable_created",
        name="Variable Created",
        description="A workspace variable was created.",
        category="Variables",
        payload=EventVariableData,
        sent_by=["Creating a variable (Variables settings, API)"],
        variables=COMMON_VARS
        + [
            EventVariable("slug", "The variable's reference slug", "SITE_URL", type="string"),
            EventVariable("name", "The variable's label", "Site URL", type="name"),
            EventVariable("value", "The variable's plain-text value", "https://example.com", type="string"),
        ],
    ),
    CatalogEntry(
        event_type="variable_updated",
        name="Variable Updated",
        description="A workspace variable's name, description, or value changed.",
        category="Variables",
        payload=EventVariableData,
        sent_by=["Editing a variable (Variables settings, API)"],
        variables=COMMON_VARS
        + [
            EventVariable("slug", "The variable's reference slug", "SITE_URL", type="string"),
            EventVariable("name", "The variable's label", "Site URL", type="name"),
            EventVariable("value", "The variable's plain-text value", "https://example.com", type="string"),
        ],
    ),
    CatalogEntry(
        event_type="variable_deleted",
        name="Variable Deleted",
        description="A workspace variable was deleted.",
        category="Variables",
        payload=EventVariableData,
        sent_by=["Deleting a variable (Variables settings, API)"],
        variables=COMMON_VARS
        + [
            EventVariable("slug", "The variable's reference slug", "SITE_URL", type="string"),
            EventVariable("name", "The variable's label", "Site URL", type="name"),
        ],
    ),
]

_NO_EMITTER: frozenset[str] = frozenset(e.event_type for e in CATALOG if e.hidden and not e.alias_of)
"""Declared (and once advertised) but never dispatched anywhere in the codebase; each carries `hidden=True` on its entry."""

ALIASES: dict[str, str] = {e.event_type: e.alias_of for e in CATALOG if e.alias_of}
"""site_build_* and site_deployment_* were two families for one thing (a host reporting a build/deploy); the
deployment family is the one kept. Anything that names an alias is stored and run as its target."""

HIDDEN_EVENT_TYPES: frozenset[str] = _NO_EMITTER | frozenset(ALIASES)
"""Never listed: nothing sends a _NO_EMITTER type and an alias is another type's old name."""

PLATFORM_EVENT_TYPES: frozenset[str] = frozenset(e.event_type for e in CATALOG if e.scope == "platform")
"""Every platform-scope event type: what the workspace's reads of the Event Log leave out."""

# Quick lookup
CATALOG_BY_TYPE: dict[str, CatalogEntry] = {e.event_type: e for e in CATALOG}

TRIGGERABLE_EVENT_TYPES: frozenset[str] = frozenset(e.event_type for e in CATALOG if e.triggerable)
"""What a workflow's "event" trigger can name — the automation listener reacts to exactly these (plus the
incoming_webhook / chained / on_error trigger types' own events)."""

OPERATIONAL_EVENT_TYPES: frozenset[str] = frozenset(e.event_type for e in CATALOG if e.triggerable and e.trigger_group == OPERATIONS)
"""The triggerable events that report a failure or a shortfall (the builder's Operations heading): the engine never
runs a workflow for one that workflow's own run caused."""

EMITTABLE_EVENT_TYPES: frozenset[str] = frozenset(e.event_type for e in CATALOG if e.emittable)
"""What a workflow's Emit event step accepts."""

INTERNAL_EVENT_TYPES: frozenset[str] = frozenset(e.event_type for e in CATALOG if e.internal)
"""Scheduler plumbing kept out of the info log and the console listener."""


def trigger_groups() -> dict[str, list[str]]:
    """The builder's trigger dropdown: triggerable events under their heading, both in catalog order."""
    groups: dict[str, list[str]] = {}
    for e in CATALOG:
        if e.triggerable:
            groups.setdefault(e.trigger_group or e.category, []).append(e.event_type)
    return groups


def operational_fields(event_type: str) -> dict[str, dict[str, str]]:
    """What a workflow reads of an operational event as `${event.<field>}` (and in a condition as `event.<field>`):
    each field of its payload with its type and meaning. Empty for any other event. The catalog's variables minus the
    template extras every event offers to an email (workspace_name, message_title…), which `$event` doesn't carry;
    tests/test_ops_triggers.py holds each one to the payload model that really sends it."""
    entry = CATALOG_BY_TYPE.get(event_type)
    if entry is None or not entry.triggerable or entry.trigger_group != OPERATIONS:
        return {}
    common = {v.slug for v in COMMON_VARS}
    return {v.slug: {"type": v.type, "description": v.description} for v in entry.variables if v.slug not in common}


# The events whose payload carries the update's diff (entry_service._diff).
DIFF_EVENTS = frozenset({"entry_updated", "entry_published", "entry_unpublished", "entry_archived", "entry_restored", "entry_trashed"})


def diff_fields(event_type: str) -> dict[str, dict[str, str]]:
    """What a workflow reads of an entry update's diff (`event.changed_fields`, `event.before`, `event.after`); empty for any
    other event. Status, title and slug, plus the type's own fields as `data.<key>` (values bounded: long text, lists and
    secret-like fields read ‹elided›)."""
    if event_type not in DIFF_EVENTS:
        return {}
    return {
        "changed_fields": {"type": "list", "description": "what changed: status, title, slug and data.<field> for the type's own fields"},
        "before": {"type": "object", "description": "prior values of the changed fields (before.status, before.data.<field>)"},
        "after": {
            "type": "object",
            "description": "new values of the changed fields (after.status, after.data.<field>); long text, lists and secrets read ‹elided›",
        },
    }


FORM_SUBMISSION_FIELDS: dict[str, str] = {
    "id": "the submission's id (an entry of the form's type — the same as ${entry.id})",
    "form": "the form's name",
    "form_slug": "the form's slug (its entry type's)",
    "data.<field>": "what the visitor submitted, by field",
    "status": "the submission's status (inbox, or needs_review when submission protection held it)",
    "submitted_at": "when it was received",
    "flagged": "true when submission protection held it for review",
    "review_reasons": "why it was held (a list)",
}
"""What a run on a submission reads as `${form_submission.<field>}` (engine._form_submission_context)."""


def workflow_reads(event_type: str) -> dict | None:
    """The extra namespace a workflow starting on this event can read besides `event` and `entry`: a form
    submission's `${form_submission.*}`, which classify-form-submission works on. None for any other event."""
    if event_type != "form_submission_received":
        return None
    return {
        "namespace": "form_submission",
        "fields": FORM_SUBMISSION_FIELDS,
        "note": (
            "An operation step with op classify-form-submission (input.categories: [...]) reads it itself; its answer "
            "(category, confidence, is_spam, sentiment, tags, action_required) is ${steps.<id>.output.<key>} for a `when` "
            "or a template. A dry run doesn't ask the AI: it previews with a stand-in answer."
        ),
    }


def social_fields(event_type: str) -> dict[str, dict[str, str]]:
    """What a workflow reads of a social event as `${event.<field>}` (and in a condition as `event.<field>`): each field of
    its payload with its type and meaning, `author.*` among them. Empty for any other event. tests/test_social_comment_trigger.py
    holds each one to the payload model that really sends it."""
    entry = CATALOG_BY_TYPE.get(event_type)
    if entry is None or not entry.triggerable or entry.trigger_group != SOCIAL:
        return {}
    common = {v.slug for v in COMMON_VARS}
    return {v.slug: {"type": v.type, "description": v.description} for v in entry.variables if v.slug not in common}


def offered_emittable() -> list[str]:
    """What the builder's Emit event step offers, in catalog order: emittable events that are also subscribable
    (an event nothing else sends isn't offered, though the step still accepts it)."""
    return [e.event_type for e in CATALOG if e.emittable and e.enabled]


# Categories in display order
CATEGORIES = [
    "Members",
    "Site users",
    "Authentication",
    "Workspaces",
    "Content",
    "Workers",
    "Assets",
    "Forms",
    "Publishing",
    "Connect",
    "Automation",
    "AI",
    "Collaboration",
    "Workflow",
    "Security",
    "Secrets",
    "Variables",
    "Custom",
    "System",
]


def canonical_event_type(event_type: str) -> str:
    """The event type a name stands for: an alias's target (site_build_completed → site_deployment_completed),
    anything else unchanged."""
    return ALIASES.get(event_type, event_type)


def aliases_of(event_type: str) -> list[str]:
    """The old names that stand for `event_type` (empty for most types)."""
    return [alias for alias, target in ALIASES.items() if target == event_type]


def get_catalog_entry(event_type: str) -> CatalogEntry | None:
    return CATALOG_BY_TYPE.get(event_type)


def event_title(event_type: str) -> str | None:
    """The title a newly sent event carries (`message_title` in the Event Log, notifications and payloads):
    the catalog's display name. None, so the caller derives one from the type name, for a type the catalog
    doesn't list (a plugin's own), an alias and internal plumbing — their names carry UI annotations such as
    "(old name)" or "(internal)" that don't belong in a title."""
    entry = CATALOG_BY_TYPE.get(event_type)
    if entry is None or entry.alias_of or entry.internal:
        return None
    return entry.name


def is_platform_event(event_type: str) -> bool:
    """A platform-scope event: the admin Events page shows it, a workspace's Event Log doesn't."""
    return event_type in PLATFORM_EVENT_TYPES
