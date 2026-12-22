"""
This module defines the FastAPI controller for administrative "about" information
for the Marvin application.

It provides endpoints for administrators to retrieve general application details,
version information, configuration status, and basic statistics.
"""

from fastapi import APIRouter

from marvin.core.release_checker import get_latest_version
from marvin.core.settings.static import APP_VERSION  # Current application version
from marvin.db.models.platform import FormSubmissions
from marvin.routes._base import BaseAdminController, controller  # Base controller for admin routes
from marvin.schemas.admin.about import (  # Pydantic schemas for response models
    AdminAboutInfo,
    AppStatistics,
    CheckAppConfig,
    EmbeddingsInfo,
    FeatureStatusRead,
)
from marvin.services import platform_smtp
from marvin.services.email.email_senders import email_ready

# APIRouter for admin "about" section, prefixed with /about
# All routes in this controller will be under /admin/about due to AdminAPIRouter in main app and this prefix.
router = APIRouter(prefix="/about")


def latest_version_label(url: str) -> str:
    """The latest release as the About page shows it: "unknown" when it could not be read (never a made-up version string)."""
    return get_latest_version(url) or "unknown"


@controller(router)
class AdminAboutController(BaseAdminController):
    """
    Controller for administrative endpoints providing information about the application.

    This includes version details, current configuration status (like SMTP, LDAP readiness),
    and basic application statistics (e.g., total users, groups).
    All endpoints require administrator privileges.
    """

    @router.get("", response_model=AdminAboutInfo, summary="Get Application Information")
    def get_app_info(self) -> AdminAboutInfo:
        """
        Retrieves general information about the application instance.

        This includes versioning, demo status, API configuration, database details,
        and feature enablement status for OIDC and OpenAI.
        Accessible only by administrators.

        Returns:
            AdminAboutInfo: A Pydantic model containing various application details.
        """
        from marvin.services.ai.embeddings import embeddings_status

        settings = self.settings  # Access application settings via base controller property

        # Construct and return the AdminAboutInfo response model
        return AdminAboutInfo(
            production=settings.PRODUCTION,
            version=APP_VERSION,
            versionLatest=latest_version_label(settings.GITHUB_VERSION_URL),  # Fetches latest version from GitHub
            demo_status=settings.IS_DEMO,
            environment_label=settings.ENVIRONMENT_LABEL,
            api_port=settings.API_PORT,
            api_docs=settings.API_DOCS,
            db_type=settings.DB_ENGINE,
            db_url=settings.DB_URL_PUBLIC,  # Public (masked) database URL
            allow_signup=settings.ALLOW_SIGNUP,
            build_id=settings.GIT_COMMIT_HASH,  # Git commit hash for the build
            enable_oidc=settings.OIDC_AUTH_ENABLED,
            oidc_redirect=settings.OIDC_AUTO_REDIRECT,
            oidc_provider_name=settings.OIDC_PROVIDER_NAME,
            enable_openai=settings.OPENAI_ENABLED,
            enable_openai_image_services=settings.OPENAI_ENABLED,
            embeddings=EmbeddingsInfo(**embeddings_status(self.session)),  # no model load
        )

    @router.get("/statistics", response_model=AppStatistics, summary="Get Application Statistics")
    def get_app_statistics(self) -> AppStatistics:
        """
        Retrieves comprehensive statistics for the application.

        Includes counts for users, groups, content (entries, collections, entry types),
        assets, resources, and API/integration resources (tokens, clients, webhooks).
        Accessible only by administrators.

        Returns:
            AppStatistics: A Pydantic model containing application statistics.
        """
        # Platform-wide AI usage — no group filter, so it spans every account.
        from sqlalchemy import func

        from marvin.db.models.app_users import AppAccounts, AppWorkspaceSettings
        from marvin.db.models.groups.agents import WorkspaceAgentModel
        from marvin.db.models.groups.ai_executions import AIExecutionModel
        from marvin.db.models.groups.automations import WorkspaceAutomationModel
        from marvin.db.models.groups.incoming_webhooks import WorkspaceIncomingWebhookModel
        from marvin.db.models.groups.workflow_approvals import APPROVAL_PENDING, WorkflowApprovalModel
        from marvin.db.models.platform.entries import Entries
        from marvin.db.models.platform.entry_types import EntryTypes
        from marvin.db.models.platform.oauth import OAuthGrantModel
        from marvin.schemas.platform.entries import TRASHED
        from marvin.services.playbooks import PLAYBOOK_TYPE

        session = self.repos.session
        ai_ops = session.query(AIExecutionModel).count()
        ai_tokens, ai_cost = session.query(
            func.coalesce(func.sum(AIExecutionModel.total_tokens), 0),
            func.coalesce(func.sum(AIExecutionModel.estimated_cost_usd), 0.0),
        ).one()

        playbooks = (
            session.query(func.count(Entries.id))
            .join(EntryTypes, Entries.entry_type_id == EntryTypes.id)
            .filter(EntryTypes.slug == PLAYBOOK_TYPE, Entries.status != TRASHED)
            .scalar()
        )

        # Utilize repositories to fetch counts
        return AppStatistics(
            # User & Group stats
            total_users=self.repos.users.count_all(),
            total_groups=self.repos.groups.count_all(),
            # Content stats
            total_entries=self.repos.entries.count_all(),
            total_collections=self.repos.collections.count_all(),
            total_entry_types=self.repos.entry_types.count_all(),
            # Asset & Resource stats
            total_assets=self.repos.assets.count_all(),
            total_resources=self.repos.resources.count_all(),
            # API & Integration stats
            total_api_tokens=self.repos.api_tokens.count_all(),
            total_api_clients=self.repos.api_clients.count_all(),
            total_webhooks=self.repos.webhooks.count_all(),
            # AI usage (platform-wide)
            total_ai_operations=ai_ops,
            total_ai_tokens=int(ai_tokens or 0),
            total_ai_cost_usd=float(ai_cost or 0.0),
            # Automation, agents and connections
            total_workflows=session.query(WorkspaceAutomationModel).count(),
            enabled_workflows=session.query(WorkspaceAutomationModel).filter(WorkspaceAutomationModel.enabled.is_(True)).count(),
            pending_approvals=session.query(WorkflowApprovalModel).filter(WorkflowApprovalModel.status == APPROVAL_PENDING).count(),
            total_agents=session.query(WorkspaceAgentModel).count(),
            total_playbooks=int(playbooks or 0),
            total_integrations=self.repos.integrations.count_all(),
            total_scheduled_tasks=self.repos.scheduled_tasks.count_all(),
            total_incoming_webhooks=session.query(WorkspaceIncomingWebhookModel).count(),
            total_form_submissions=session.query(FormSubmissions).count(),
            connected_apps=session.query(OAuthGrantModel).filter(OAuthGrantModel.revoked_at.is_(None)).count(),
            total_site_accounts=session.query(AppAccounts).count(),
            site_sign_in_workspaces=session.query(AppWorkspaceSettings).filter(AppWorkspaceSettings.signin_enabled.is_(True)).count(),
        )

    @router.get("/roles-matrix", summary="Workspace role → capability matrix")
    def get_roles_matrix(self) -> dict:
        """The workspace roles and what each can do, generated from the enforced
        `workspace_role_can_*` helpers so it can never drift from actual behaviour."""
        from marvin.db.models.users.roles import (
            WORKSPACE_ROLE_HIERARCHY,
            WorkspaceRole,
            workspace_role_can_create_entries,
            workspace_role_can_edit_all_entries,
            workspace_role_can_manage_members,
            workspace_role_can_manage_publishing,
            workspace_role_can_manage_settings,
        )

        # Highest privilege first.
        roles = sorted(WorkspaceRole, key=lambda r: -WORKSPACE_ROLE_HIERARCHY.get(r, 0))
        # (key, label, predicate) — least to most privileged. View is the base level (every role).
        caps = [
            ("view_content", "View content", lambda r: True),
            ("create_entries", "Create entries", workspace_role_can_create_entries),
            ("edit_all_entries", "Edit all entries", workspace_role_can_edit_all_entries),
            ("manage_publishing", "Manage publishing", workspace_role_can_manage_publishing),
            ("manage_members", "Manage workspace members", workspace_role_can_manage_members),
            ("manage_settings", "Manage workspace settings", workspace_role_can_manage_settings),
        ]
        # Platform SUPER_ADMIN sits above every workspace role (level 6): it can do everything a
        # workspace role can, in every workspace, PLUS it's the only role with platform admin access.
        SUPER = "SUPER_ADMIN"
        role_list = [{"role": SUPER, "level": 6, "platform": True}]
        role_list += [{"role": r.value, "level": WORKSPACE_ROLE_HIERARCHY.get(r, 0), "platform": False} for r in roles]

        capabilities = [{"key": key, "label": label, "roles": [SUPER, *(r.value for r in roles if fn(r))]} for key, label, fn in caps]
        # Platform-only capability — SUPER_ADMIN alone.
        capabilities.append({"key": "platform_admin", "label": "Platform administration (/admin)", "roles": [SUPER]})

        return {"roles": role_list, "capabilities": capabilities}

    @router.get("/startup-info", summary="Get Application Startup Information (Admin)")
    def get_startup_info(self):
        """
        Retrieves application startup information including all feature availability.

        Returns the full settings object with all feature flags and configuration status.
        Excludes sensitive fields like SECRET and ENV_SECRETS.
        Accessible only by administrators.

        Returns:
            dict: Settings dictionary with all feature flags and configuration (camelCase).
        """
        from humps import camelize

        settings = self.settings

        # Get settings as dict, excluding sensitive fields
        # DB_PROVIDER is an internal provider object (holds raw connection fields); the useful,
        # safe view is DB_ENGINE + the masked DB_URL below, so keep the object itself out of the dump.
        data = settings.public_dump(exclude_none=True)
        # Surface a masked connection URL in place of the excluded provider object.
        data["DB_URL"] = settings.DB_URL_PUBLIC

        # Add computed @property fields that aren't in model_dump
        # FeatureDetails is a NamedTuple, convert to dict with _asdict()
        smtp = platform_smtp.effective()  # the environment's SMTP_* with Admin → Email's per-field overrides
        data["SMTP_ENABLED"] = smtp.ready
        data["SMTP_FEATURE"] = {"enabled": smtp.ready, "description": smtp.problem}
        data["LDAP_ENABLED"] = settings.LDAP_ENABLED
        data["LDAP_FEATURE"] = settings.LDAP_FEATURE._asdict() if settings.LDAP_FEATURE else None
        data["OIDC_READY"] = settings.OIDC_READY
        data["OIDC_FEATURE"] = settings.OIDC_FEATURE._asdict() if settings.OIDC_FEATURE else None
        data["OPENAI_ENABLED"] = settings.OPENAI_ENABLED
        data["OPENAI_FEATURE"] = settings.OPENAI_FEATURE._asdict() if settings.OPENAI_FEATURE else None

        # Convert keys to camelCase (lowercase first since env vars are SCREAMING_SNAKE_CASE)
        return {camelize(key.lower()): value for key, value in data.items()}

    @router.get("/features-status", response_model=list[FeatureStatusRead], summary="Features as they are in force (Admin)")
    def get_features_status(self) -> list[FeatureStatusRead]:
        """
        Each feature's EFFECTIVE state, where it comes from and, when it is off, why.

        `startup-info` is the raw settings dump (what the environment says). A feature an admin can switch in the UI
        (remote MCP, the platform SMTP server) can differ from it, so the Features Status card reads this instead.
        Accessible only by administrators.
        """
        from marvin.services.features_status import features_status_view

        return [FeatureStatusRead(**row) for row in features_status_view(self.settings)]

    @router.get("/check", response_model=CheckAppConfig, summary="Check Application Configuration Status")
    def check_app_config(self) -> CheckAppConfig:
        """
        Checks and returns the status of various application configurations.

        This helps administrators understand if key features like email (SMTP),
        LDAP, OIDC, and OpenAI are properly configured and ready. It also checks
        if the application is up-to-date and if the base URL has been customized.
        Accessible only by administrators.

        Returns:
            CheckAppConfig: A Pydantic model indicating the readiness of different configurations.
        """
        settings = self.settings  # Access application settings

        # Determine if the application is considered up-to-date.
        # 'develop' or 'nightly' versions are always considered "up-to-date" for this check.
        # Otherwise, compare current APP_VERSION with the latest fetched version.
        # An unknown latest version (offline) is not "up to date" and not a version either: it never equals APP_VERSION.
        is_up_to_date_status = APP_VERSION in ["develop", "nightly"] or get_latest_version(settings.GITHUB_VERSION_URL) == APP_VERSION

        return CheckAppConfig(
            email_ready=email_ready(),  # the platform SMTP server (environment + Admin → Email overrides)
            ldap_ready=settings.LDAP_ENABLED,  # LDAP configured and enabled
            base_url_set=settings.BASE_URL != "http://localhost:8080",  # Base URL customized from default
            is_up_to_date=is_up_to_date_status,  # Application version is current
            oidc_ready=settings.OIDC_READY,  # OIDC configured and ready
            enable_openai=settings.OPENAI_ENABLED,  # OpenAI configured and enabled
        )
