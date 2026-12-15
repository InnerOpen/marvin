"""
This module defines the FastAPI controller for managing group-specific webhooks
within the Marvin application.

It provides endpoints for CRUD operations on webhooks, as well as utilities
for re-running all scheduled webhooks for the day and testing individual webhooks.

Workspace-admin only (except the static `/types` list): a webhook sends workspace event data to any
URL, and its headers and execution logs can carry credentials and payloads.
"""

from datetime import UTC, datetime, time  # Added time for type hint
from functools import cached_property  # For lazy-loading properties

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status  # Added status for HTTP_201_CREATED
from pydantic import UUID4  # For UUID type validation

# Marvin base controllers, schemas, services, and utilities
from marvin.routes._base.base_controllers import BaseUserController
from marvin.routes._base.checks import refuse_platform_events, require_workspace_admin
from marvin.routes._base.controller import controller
from marvin.routes._base.mixins import HttpRepo
from marvin.schemas.group.webhook import (
    WebhookCreate,
    WebhookExecutionLogRead,
    WebhookMode,
    WebhookPagination,
    WebhookRead,
    WebhookSave,
)
from marvin.schemas.mapper import cast
from marvin.schemas.response.pagination import PaginationQuery
from marvin.services.event_bus_service.event_types import (
    WEBHOOK_MODE_DESCRIPTIONS,
    EventOperation,
    EventTypes,
    EventWebhookConfigData,
)
from marvin.services.scheduler.tasks.post_webhooks import post_group_webhooks, post_single_webhook

# EventDocumentType was imported but not used in the current code.
# from marvin.services.event_bus_service.event_types import EventDocumentType

router = APIRouter(prefix="/groups/webhooks")


def _validate_webhook_mode(data: WebhookCreate) -> None:
    """Enforce scheduling constraints based on webhook_type.

    event_driven webhooks fire on subscribed events (connected via the Events page) and
    workflow webhooks only when a workflow step calls them, so neither needs a
    scheduled_time. All other types require one.
    """
    if data.webhook_type not in (WebhookMode.event_driven, WebhookMode.workflow):
        if not data.scheduled_time:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"{data.webhook_type.value} webhooks must have a scheduled_time.",
            )


_WEBHOOK_EVENTS = {
    EventOperation.create: (EventTypes.webhook_created, "added"),
    EventOperation.update: (EventTypes.webhook_updated, "updated"),
    EventOperation.delete: (EventTypes.webhook_deleted, "deleted"),
}


@controller(router)
class WebhookReadController(BaseUserController):  # Consider renaming to WebhookController if it handles full CRUD
    """
    Controller for managing webhook configurations for the current user's group.

    Provides full CRUD (Create, Read, Update, Delete) functionality for webhooks,
    along with endpoints to manually trigger or test webhooks. All operations
    are scoped to the authenticated user's group.
    """

    @cached_property
    def repo(self):  # Type hint could be GroupRepositoryGeneric[WebhookRead, WebhookModel, ...]
        """
        Provides a cached instance of the webhooks repository (`self.repos.webhooks`).
        This repository is scoped to the current user's group.
        """
        return self.repos.webhooks

    @property
    def mixins(self) -> HttpRepo[WebhookCreate, WebhookRead, WebhookCreate]:  # HttpRepo[C, R, U]
        """
        Provides an instance of `HttpRepo` configured for Webhook CRUD operations.

        Note: The Update schema (U) is currently specified as `WebhookCreate`.
        This might be intentional if update operations expect the same fields as creation,
        or it could be an area for review if `WebhookUpdate` is intended for updates.
        """
        # HttpRepo[CreateSchema, ReadSchema, UpdateSchema]
        # Currently, UpdateSchema is WebhookCreate. If WebhookUpdate is the intended schema for updates,
        # this should be HttpRepo[WebhookCreate, WebhookRead, WebhookUpdate].
        return HttpRepo[WebhookCreate, WebhookRead, WebhookCreate](
            self.repo,
            self.logger,
            # Assuming registered_exceptions is available from BaseUserController
            # self.registered_exceptions
        )

    def _announce(self, operation: EventOperation, webhook: WebhookRead) -> None:
        """webhook_created / _updated / _deleted: the webhook's name, type, switch and subscriptions — never its URL or
        headers (either can carry a credential)."""
        event_type, verb = _WEBHOOK_EVENTS[operation]
        webhook_type = getattr(webhook.webhook_type, "value", webhook.webhook_type)
        self.event_bus.dispatch(
            integration_id="webhook_management",
            group_id=self.group_id,
            event_type=event_type,
            document_data=EventWebhookConfigData(
                operation=operation,
                webhook_id=webhook.id,
                webhook_name=webhook.name,
                webhook_type=str(webhook_type),
                enabled=bool(webhook.enabled),
                subscribed_events=list(webhook.subscribed_events or []),
                changed_by_name=getattr(self.user, "full_name", None) or getattr(self.user, "username", None),
            ),
            message=f"Outgoing webhook '{webhook.name}' {verb}",
            user_id=self.user.id,
            entity_id=webhook.id,
            entity_type="webhook",
        )

    @router.get("/types", summary="List available webhook types with descriptions")
    def get_types(self) -> list[dict]:
        """Return webhook modes and their descriptions (source of truth is event_types.py)."""
        return [{"value": mode.value, "description": WEBHOOK_MODE_DESCRIPTIONS.get(mode.value, "")} for mode in WebhookMode]

    @router.get("", response_model=WebhookPagination, summary="List Webhooks for Group")
    def get_all(self, q: PaginationQuery = Depends(PaginationQuery)) -> WebhookPagination:
        """
        Retrieves a paginated list of webhooks configured for the current user's group.

        Args:
            q (PaginationQuery): FastAPI dependency for pagination query parameters.

        Returns:
            WebhookPagination: Paginated list of webhooks.
        """
        require_workspace_admin(self.user, self.group_id)
        # `self.repo` is already group-scoped by BaseUserController logic.
        paginated_response = self.repo.page_all(
            pagination=q,
            override_schema=WebhookRead,  # Ensure items are serialized as WebhookRead
        )
        paginated_response.set_pagination_guides(router.url_path_for("get_all"), q.model_dump())
        return paginated_response

    @router.post("", response_model=WebhookRead, status_code=status.HTTP_201_CREATED, summary="Create a Webhook for Group")
    def create_one(self, data: WebhookCreate) -> WebhookRead:
        """
        Creates a new webhook configuration for the current user's group.

        The `group_id` is automatically assigned based on the current user's group.
        The input `WebhookCreate` data is cast to `WebhookUpdate` before creation;
        this might be part of a specific data processing pipeline or could be simplified
        if `WebhookCreate` is directly usable by the repository.
        (Note: Original code casts to WebhookUpdate, but mixin is typed with WebhookCreate for C.
        This suggests `WebhookCreate` is indeed the intended input for the repo's create method here.)

        Args:
            data (WebhookCreate): Pydantic schema containing data for the new webhook.

        Returns:
            WebhookRead: The Pydantic schema of the newly created webhook.
        """
        require_workspace_admin(self.user, self.group_id)
        # The original code casts `data` (WebhookCreate) to `WebhookUpdate` then to `WebhookCreate` for the mixin.
        # This seems circuitous. If `WebhookCreate` is the correct input for `repo.create`,
        # and `group_id` needs to be added, it's better to create a new `WebhookCreate` instance
        # or modify a dict representation.
        # Assuming the goal is to ensure group_id is set:
        _validate_webhook_mode(data)
        refuse_platform_events(data.subscribed_events)
        save_data_dict = data.model_dump()
        save_data_dict["group_id"] = self.group_id
        create_payload = WebhookCreate(**save_data_dict)
        save_data = cast(create_payload, WebhookSave, group_id=self.group_id)
        created = self.mixins.create_one(save_data)
        self._announce(EventOperation.create, created)
        return created

    @router.get("/rerun", summary="Re-run All Scheduled Webhooks for Today", status_code=status.HTTP_202_ACCEPTED)
    def rerun_webhooks(self) -> dict[str, str]:
        """
        Manually re-fires all previously scheduled webhooks for the current day
        for the user's group.

        This triggers a background task to post group webhooks starting from the
        beginning of the current UTC day.

        Returns:
            dict[str, str]: A message indicating the process has been initiated.
        """
        require_workspace_admin(self.user, self.group_id)
        # Determine the start of the current UTC day
        start_of_day_utc: time = datetime.min.time()  # Midnight
        start_datetime_utc: datetime = datetime.combine(datetime.now(UTC).date(), start_of_day_utc)

        # Dispatch the task to post group webhooks for the current group
        # This is a fire-and-forget style, actual execution happens in background.
        # TODO: Consider if `post_group_webhooks` should be an async task managed by BackgroundTasks
        # for better handling if it's a long-running process. For now, it's called synchronously.
        post_group_webhooks(start_dt=start_datetime_utc, group_id=self.group.id)
        self.logger.info(f"Manual rerun of webhooks initiated for group ID {self.group.id} for today.")
        return {"message": "Re-running scheduled webhooks for today has been initiated."}

    @router.get("/log", response_model=list[WebhookExecutionLogRead], summary="Get Workspace Webhook Execution Log")
    def get_workspace_log(self, limit: int = Query(100, ge=1, le=1000)) -> list[WebhookExecutionLogRead]:
        """Get recent webhook execution log entries for the current workspace."""
        require_workspace_admin(self.user, self.group_id)
        return self.repos.webhook_logs.get_all(limit=limit, order_by="executed_at")

    @router.get("/{item_id}", response_model=WebhookRead, summary="Get a Specific Webhook")
    def get_one(self, item_id: UUID4) -> WebhookRead:
        """
        Retrieves a specific webhook configuration by its ID.

        The webhook must belong to the current user's group.

        Args:
            item_id (UUID4): The unique identifier of the webhook.

        Returns:
            WebhookRead: The Pydantic schema of the requested webhook.
        """
        require_workspace_admin(self.user, self.group_id)
        return self.mixins.get_one(item_id)

    @router.get("/{item_id}/test", summary="Test a Specific Webhook", status_code=status.HTTP_202_ACCEPTED)
    def test_one(self, item_id: UUID4, bg_tasks: BackgroundTasks) -> dict[str, str]:
        """
        Sends a test request to a specific webhook configuration.

        The test is performed as a background task to avoid blocking the request.
        The webhook must belong to the current user's group.

        Args:
            item_id (UUID4): The ID of the webhook to test.
            bg_tasks (BackgroundTasks): FastAPI dependency for running background tasks.

        Returns:
            dict[str, str]: A message indicating that the test has been scheduled.
        """
        require_workspace_admin(self.user, self.group_id)
        webhook_to_test = self.mixins.get_one(item_id)  # Fetches WebhookRead schema
        if not webhook_to_test.enabled:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot test a disabled webhook. Enable it first.",
            )
        # Add the actual webhook posting as a background task
        bg_tasks.add_task(post_single_webhook, webhook_to_test, "Test Webhook from Marvin", self.user.id)
        self.logger.info(f"Test for webhook ID {item_id} scheduled in background.")
        return {"message": f"Test for webhook '{webhook_to_test.name or item_id}' has been scheduled."}

    @router.get("/{item_id}/logs", response_model=list[WebhookExecutionLogRead], summary="Get Execution Logs for a Webhook")
    def get_webhook_logs(self, item_id: UUID4, limit: int = Query(50, ge=1, le=1000)) -> list[WebhookExecutionLogRead]:
        """Get execution history for a specific webhook."""
        require_workspace_admin(self.user, self.group_id)
        from sqlalchemy import desc, select

        from marvin.db.models.groups.webhook_execution_logs import WebhookExecutionLogModel

        stmt = (
            select(WebhookExecutionLogModel)
            .where(WebhookExecutionLogModel.webhook_id == item_id, WebhookExecutionLogModel.group_id == self.group_id)
            .order_by(desc(WebhookExecutionLogModel.executed_at))
            .limit(limit)
        )
        results = self.session.execute(stmt).scalars().all()
        return [WebhookExecutionLogRead.model_validate(r) for r in results]

    @router.put("/{item_id}", response_model=WebhookRead, summary="Update a Webhook")
    def update_one(self, item_id: UUID4, data: WebhookCreate) -> WebhookRead:  # data type is WebhookCreate
        """
        Updates an existing webhook configuration.

        The webhook must belong to the current user's group.
        Uses WebhookSave internally to ensure `headers` is mapped to the ORM column
        `headers_json` before the update is persisted.

        Args:
            item_id (UUID4): The ID of the webhook to update.
            data (WebhookCreate): Pydantic schema with the update data.

        Returns:
            WebhookRead: The Pydantic schema of the updated webhook.
        """
        require_workspace_admin(self.user, self.group_id)
        _validate_webhook_mode(data)
        refuse_platform_events(data.subscribed_events)
        # Only what the caller sent: `cast` would mark every field as set, and a left-out list or payload
        # would be saved as empty. An explicit null still clears.
        save_data = WebhookSave(**data.model_dump(exclude_unset=True), group_id=self.group_id)
        updated = self.mixins.update_one(item_id=item_id, data=save_data)
        self._announce(EventOperation.update, updated)
        return updated

    @router.delete("/{item_id}", summary="Delete a Webhook")
    def delete_one(self, item_id: UUID4) -> dict:
        """
        Deletes a webhook configuration by its ID.

        The webhook must belong to the current user's group.

        Args:
            item_id (UUID4): The ID of the webhook to delete.

        Returns:
            dict: Status message on successful deletion.
        """
        require_workspace_admin(self.user, self.group_id)
        deleted = self.mixins.delete_one(item_id)  # type: ignore
        self._announce(EventOperation.delete, deleted)
        return {"status": "ok", "message": "Webhook deleted successfully"}
