"""Every variable the event catalog offers for a sent event is filled from that event's payload: a template that uses one
does not send a blank, and a recipient field offered for an event can be sent to."""

import uuid
from types import SimpleNamespace

import pytest

from marvin.services.event_bus_service import event_types as T
from marvin.services.events.event_catalog import CATALOG, COMMON_VARS
from marvin.services.events.event_variables import build_event_variables
from tests._entry_service_links import workspace  # noqa: F401 — fixture

# Event type (or a prefix ending in "_") → the payload class its sender builds. The first match wins.
_SENDERS: list[tuple[str, str]] = [
    ("invitation_", "EventInvitationData"),
    ("member_", "EventMemberData"),
    ("user_signup", "EventUserSignupData"),
    ("app_account_", "EventAppAccountData"),
    ("app_record_", "EventAppRecordData"),
    ("app_file_", "EventAppFileData"),
    ("app_usage_", "EventAppUsageData"),
    ("user_password_reset_requested", "EventPasswordResetData"),
    ("token_refreshed", "EventTokenRefreshData"),
    ("workspace_created", "EventWorkspaceCreatedData"),
    ("workspace_updated", "EventWorkspaceData"),
    ("workspace_settings_changed", "EventWorkspaceSettingsData"),
    ("workspace_storage_copy_", "EventWorkspaceStorageCopyData"),
    ("workspace_storage_", "EventWorkspaceStorageHealthData"),
    ("workspace_backup_", "EventWorkspaceBackupData"),
    ("job_", "EventEntryData"),
    ("worker_", "EventEntryData"),
    ("entry_added_to_collection", "EventEntryCollectionData"),
    ("entry_removed_from_collection", "EventEntryCollectionData"),
    ("entry_resource_", "EventEntryResourceData"),
    ("entry_tag_", "EventEntryTagData"),
    ("entry_type_", "EventEntryTypeData"),
    ("entry_scheduled_publish_blocked", "EventScheduledPublishBlockedData"),
    ("entry_template_applied", "EventEntryTemplateAppliedData"),
    ("entry_", "EventEntryData"),
    ("entries_bulk_deleted", "EventEntriesBulkDeletedData"),
    ("collection_", "EventCollectionData"),
    ("resource_", "EventResourceData"),
    ("trash_auto_empty_soon", "EventTrashAutoEmptyData"),
    ("trash_emptied", "EventTrashEmptiedData"),
    ("asset_attached_to_entry", "EventAssetLinkData"),
    ("asset_detached_from_entry", "EventAssetLinkData"),
    ("asset_", "EventAssetData"),
    ("form_submission_", "EventFormSubmissionData"),
    ("submission_surge_detected", "EventSubmissionSurgeData"),
    ("site_rebuild_queued", "EventSiteRebuildQueuedData"),
    ("webhook_triggered", "EventSiteRebuildData"),
    ("site_deployment_", "EventDeploymentData"),
    ("integration_attention_", "EventIntegrationAttentionData"),
    ("integration_action_", "EventAutomationToggledData"),
    ("social_comment_received", "EventSocialCommentData"),
    ("incoming_webhook", "EventIncomingWebhookData"),
    ("incoming_webhook_", "EventIncomingWebhookData"),
    ("webhook_delivery_", "EventWebhookDeliveryData"),
    ("webhook_", "EventWebhookConfigData"),
    ("api_client_", "EventAPIClientData"),
    ("email_template_", "EventEmailTemplateData"),
    ("api_token_", "EventAPITokenData"),
    ("login_failed_multiple_times", "EventLoginFailedData"),
    ("scheduled_task_", "EventScheduledTaskData"),
    ("automation_enabled", "EventAutomationToggledData"),
    ("automation_disabled", "EventAutomationToggledData"),
    ("automation_", "EventAutomationData"),
    ("workflow_approval_", "EventWorkflowApprovalData"),
    ("workflow_alert", "EventWorkflowAlertData"),
    ("approval_", "EventAIApprovalData"),
    ("storage_provider_changed", "EventStorageProviderChangedData"),
    ("storage_public_domain_changed", "EventStoragePublicDomainChangedData"),
    ("platform_settings_changed", "EventPlatformSettingsChangedData"),
    ("mcp_", "EventMcpConnectionData"),
    ("backup_", "EventBackupData"),
    ("ai_operation_", "EventAIOperationData"),
    ("ai_embeddings_", "EventAIEmbeddingsData"),
    ("ai_", "EventAIBudgetData"),
    ("secret_", "EventSecretData"),
    ("variable_", "EventVariableData"),
]

_COMMON = {v.slug for v in COMMON_VARS}
# A sent event and the variables it offers beyond the ones every event has.
_OFFERED = {e.event_type: [v.slug for v in e.variables if v.slug not in _COMMON] for e in CATALOG if e.sent_by}


def _sender(event_type: str) -> str | None:
    return next((cls for key, cls in _SENDERS if event_type == key or (key.endswith("_") and event_type.startswith(key))), None)


def _variables(document: dict) -> dict:
    return build_event_variables(
        SimpleNamespace(
            document_data=document,
            event_type=SimpleNamespace(name="x"),
            timestamp=None,
            workspace_id=uuid.uuid4(),
            user_id=None,
            entity_id=None,
            message=None,
        )
    )


@pytest.mark.parametrize("event_type", sorted(name for name, offered in _OFFERED.items() if offered))
def test_every_offered_variable_is_filled_by_the_payload_that_sends_it(event_type):
    cls = getattr(T, _sender(event_type) or "", None)
    assert cls is not None, f"name the payload that sends {event_type} in _SENDERS"
    variables = _variables(dict.fromkeys(cls.model_fields, "x"))
    variables.setdefault("login_url", "x")  # enrich_variables fills it from BASE_URL

    empty = [slug for slug in _OFFERED[event_type] if not variables.get(slug)]

    assert not empty, f"{event_type}: {empty} are never filled by {cls.__name__}"


def test_the_events_marvin_emails_offer_their_recipient_field():
    from marvin.services.email.system_email_events import SYSTEM_TEMPLATE_EVENT_MAP

    for mapping in SYSTEM_TEMPLATE_EVENT_MAP.values():
        assert mapping["recipient_field"] in _OFFERED[mapping["event_type"]], mapping["event_type"]


# ── the senders fill what their payload declares ──────────────────────


class _Bus:
    def __init__(self):
        self.sent: dict[str, T.EventDocumentDataBase] = {}

    def dispatch(self, *, event_type, document_data, **_):
        self.sent[event_type.name] = document_data

    def variables(self, event_type: str) -> dict:
        return _variables(self.sent[event_type].model_dump(mode="json", exclude_none=True))


def test_link_events_name_both_sides(db_session, workspace):  # noqa: F811
    from marvin.db.models.platform import Assets, Entries, Resources
    from marvin.services.entries import EntryService

    gid, entry_id, asset_id = workspace
    slug = db_session.get(Entries, entry_id).slug
    resource = Resources(session=db_session, group_id=gid, name="Field guide", slug="field-guide", resource_type="link")
    resource.created_by = db_session.get(Assets, asset_id).uploaded_by
    db_session.add(resource)
    db_session.commit()
    bus = _Bus()
    service = EntryService(db_session, gid, event_bus=bus, integration_id="automation")

    try:
        service.attach_tag(entry_id, "Waxed Canvas")
        service.attach_asset(entry_id, "hero-img")
        service.attach_resource(entry_id, "field-guide")

        assert bus.variables("entry_tag_attached")["tag_name"] == "Waxed Canvas"
        assert bus.variables("entry_tag_attached")["entry_slug"] == slug
        assert bus.variables("asset_attached_to_entry")["entry_title"] == "T"
        assert bus.variables("asset_attached_to_entry")["asset_name"] == "Hero Image"
        assert bus.variables("entry_resource_attached")["resource_name"] == "Field guide"
    finally:
        service.detach_resource(entry_id, "field-guide")
        db_session.delete(resource)
        db_session.commit()


def test_the_welcome_email_greets_the_new_user_by_name(db_session, workspace, monkeypatch):  # noqa: F811
    from fastapi.testclient import TestClient

    from marvin.app import app
    from marvin.db.models.groups import Groups
    from marvin.repos.all_repositories import get_repositories
    from marvin.schemas.group.invite_token import InviteTokenSave
    from marvin.services.email.system_templates import SYSTEM_TEMPLATES
    from marvin.services.event_bus_service.event_bus_service import EventBusService

    gid = workspace[0]
    bus = _Bus()
    monkeypatch.setattr(EventBusService, "dispatch", lambda self, **kwargs: bus.dispatch(**kwargs))
    token = f"tok-{gid.hex[:8]}"
    get_repositories(db_session, group_id=None).group_invite_tokens.create(InviteTokenSave(uses_left=1, group_id=gid, token=token))
    username = f"grace-{gid.hex[:8]}"

    res = TestClient(app).post(
        "/api/users/register",
        json={
            "groupToken": token,
            "email": f"{username}@t.test",
            "username": username,
            "fullName": "Grace Hopper",
            "password": "long-enough-pw",
            "passwordConfirm": "long-enough-pw",
        },
    )

    assert res.status_code == 201, res.text
    welcome = next(t for t in SYSTEM_TEMPLATES if t.template_type == "welcome")
    variables = bus.variables("user_signup")
    assert variables["first_name"] == "Grace"
    assert variables["workspace_name"] == db_session.get(Groups, gid).name
    assert variables["email_address"] == f"{username}@t.test"
    assert {name for name in ("first_name", "workspace_name") if "{{" + name + "}}" in welcome.body_markdown} <= set(variables)
    accepted = bus.variables("invitation_accepted")
    assert (accepted["username"], accepted["first_name"]) == (username, "Grace")
