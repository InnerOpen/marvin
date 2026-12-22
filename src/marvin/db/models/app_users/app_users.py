"""Sign-in for the people who use a site (a workspace's frontend), kept apart from Marvin's own users.

A workspace is the tenant. These tables never grant anything on the admin or workspace API: a frontend session is an opaque
``marvin_ap_`` token that only ``/api/app-users`` accepts (services/app_users/). Frontend-only people are ``AppAccounts``,
unique per workspace by email, so the same email on two sites is two unrelated accounts. An existing workspace member signs
in with their own Marvin account and gets an ``AppSessions`` row of kind "user".
"""

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, Session, mapped_column

from .. import BaseMixins, SqlAlchemyBase
from .._model_utils.auto_init import auto_init
from .._model_utils.datetime import NaiveDateTime
from .._model_utils.guid import GUID

ACCOUNT_STATUS_ACTIVE = "active"
ACCOUNT_STATUS_DISABLED = "disabled"


class AppWorkspaceSettings(SqlAlchemyBase, BaseMixins):
    """Per-workspace switches for site sign-in. No row means off."""

    __tablename__ = "app_workspace_settings"

    id: Mapped[GUID] = mapped_column(GUID, primary_key=True, default=GUID.generate)
    workspace_id: Mapped[GUID] = mapped_column(GUID, sa.ForeignKey("groups.id", ondelete="CASCADE"), nullable=False)
    signin_enabled: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, default=False, server_default=sa.false())
    registration_mode: Mapped[str] = mapped_column(sa.String(16), nullable=False, default="invite", server_default="invite")
    """"invite" only for now; open sign-up is a later, explicit choice."""
    site_url: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)
    """Where the site lives (https://...): the base of the links in invitation and reset emails."""
    person_month_usd: Mapped[float | None] = mapped_column(sa.Float, nullable=True)
    """The most AI cost one site person may cause in a calendar month (None: no cap). Checked before a run starts."""

    __table_args__ = (sa.UniqueConstraint("workspace_id", name="uq_app_workspace_settings_workspace"),)

    @auto_init()
    def __init__(self, session: Session, **kwargs) -> None:
        pass


class AppAccounts(SqlAlchemyBase, BaseMixins):
    """A frontend-only person of one workspace's site. Never a Marvin user, never a workspace member."""

    __tablename__ = "app_accounts"

    id: Mapped[GUID] = mapped_column(GUID, primary_key=True, default=GUID.generate)
    workspace_id: Mapped[GUID] = mapped_column(GUID, sa.ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(sa.String(320), nullable=False)
    """Lower-cased. Unique within the workspace only."""
    full_name: Mapped[str | None] = mapped_column(sa.String(255), nullable=True)
    password_hash: Mapped[str] = mapped_column(sa.String(255), nullable=False)
    status: Mapped[str] = mapped_column(sa.String(16), nullable=False, default=ACCOUNT_STATUS_ACTIVE, server_default=ACCOUNT_STATUS_ACTIVE)
    email_verified_at: Mapped[datetime | None] = mapped_column(NaiveDateTime, nullable=True)
    last_sign_in_at: Mapped[datetime | None] = mapped_column(NaiveDateTime, nullable=True)

    __table_args__ = (sa.UniqueConstraint("workspace_id", "email", name="uq_app_accounts_workspace_email"),)

    @auto_init()
    def __init__(self, session: Session, **kwargs) -> None:
        pass


class AppInvites(SqlAlchemyBase, BaseMixins):
    """An emailed invitation to make an account on a workspace's site. Only the token's hash is kept."""

    __tablename__ = "app_invites"

    id: Mapped[GUID] = mapped_column(GUID, primary_key=True, default=GUID.generate)
    workspace_id: Mapped[GUID] = mapped_column(GUID, sa.ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(sa.String(320), nullable=False)
    token_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(NaiveDateTime, nullable=False)
    invited_by: Mapped[GUID | None] = mapped_column(GUID, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    @auto_init()
    def __init__(self, session: Session, **kwargs) -> None:
        pass


class AppAccountTokens(SqlAlchemyBase, BaseMixins):
    """A password-reset link for an account. One live link per account; only the hash is kept."""

    __tablename__ = "app_account_tokens"

    id: Mapped[GUID] = mapped_column(GUID, primary_key=True, default=GUID.generate)
    account_id: Mapped[GUID] = mapped_column(GUID, sa.ForeignKey("app_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    purpose: Mapped[str] = mapped_column(sa.String(16), nullable=False, default="reset", server_default="reset")
    token_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(NaiveDateTime, nullable=False)

    @auto_init()
    def __init__(self, session: Session, **kwargs) -> None:
        pass


class AppSessions(SqlAlchemyBase, BaseMixins):
    """One frontend sign-in. The token (``marvin_ap_...``) is random bytes; only its SHA-256 is stored.

    ``kind`` "account" points at an ``AppAccounts`` row; "user" at an existing Marvin user who is a member of the workspace
    (re-checked on every call, so removing the membership ends the session).
    """

    __tablename__ = "app_sessions"

    id: Mapped[GUID] = mapped_column(GUID, primary_key=True, default=GUID.generate)
    workspace_id: Mapped[GUID] = mapped_column(GUID, sa.ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(sa.String(8), nullable=False)
    account_id: Mapped[GUID | None] = mapped_column(GUID, sa.ForeignKey("app_accounts.id", ondelete="CASCADE"), nullable=True, index=True)
    user_id: Mapped[GUID | None] = mapped_column(GUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    token_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(NaiveDateTime, nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(NaiveDateTime, nullable=True)
    credential_stamp: Mapped[str | None] = mapped_column(sa.String(32), nullable=True)
    """For a member's sign-in: a short fingerprint of the Marvin password it was made with. Changing the password makes it no longer match,
    which ends the sign-in (a member's Marvin password is theirs to change elsewhere, so this cannot be done by deleting rows there)."""

    __table_args__ = (sa.UniqueConstraint("token_hash", name="uq_app_sessions_token_hash"),)

    @auto_init()
    def __init__(self, session: Session, **kwargs) -> None:
        pass


class AppHandoffCodes(SqlAlchemyBase, BaseMixins):
    """A one-time code that lets a site's own server take over a person's sign-in on Marvin's hosted pages.

    Made from a hosted sign-in, for one redirect address of the site, and spent by the site's server (with its API client) within a minute:
    the spending makes a new, separate session for the same person. Only the SHA-256 of the code is stored. It goes when the sign-in it
    came from does."""

    __tablename__ = "app_handoff_codes"

    id: Mapped[GUID] = mapped_column(GUID, primary_key=True, default=GUID.generate)
    workspace_id: Mapped[GUID] = mapped_column(GUID, sa.ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True)
    session_id: Mapped[GUID] = mapped_column(GUID, sa.ForeignKey("app_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    redirect_uri: Mapped[str] = mapped_column(sa.String(1000), nullable=False)
    """The address the code was sent to. Spending it names the same address."""
    expires_at: Mapped[datetime] = mapped_column(NaiveDateTime, nullable=False)

    __table_args__ = (sa.UniqueConstraint("token_hash", name="uq_app_handoff_codes_token_hash"),)

    @auto_init()
    def __init__(self, session: Session, **kwargs) -> None:
        pass
