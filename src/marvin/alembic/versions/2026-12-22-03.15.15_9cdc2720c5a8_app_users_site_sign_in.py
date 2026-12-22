"""app users site sign-in

Site sign-in for a workspace's frontend, apart from Marvin's own users: per-workspace settings, frontend-only accounts (unique by
email within a workspace), emailed invitations, password-reset links and opaque sessions (only their SHA-256 is kept). Every
table is scoped to a workspace with ON DELETE CASCADE, so deleting a workspace removes its accounts and sign-ins rather than
leaving them behind. Nothing here touches an existing table.

Revision ID: 9cdc2720c5a8
Revises: b4c8e2a6d1f7
Create Date: 2026-12-22 03:15:15.148294

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
import marvin.db.migration_types

# revision identifiers, used by Alembic.
revision: str = "9cdc2720c5a8"
down_revision: str | None = "b4c8e2a6d1f7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "app_accounts",
        sa.Column("id", marvin.db.migration_types.GUID(), nullable=False),
        sa.Column("workspace_id", marvin.db.migration_types.GUID(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("full_name", sa.String(length=255), nullable=True),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="active", nullable=False),
        sa.Column("email_verified_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.Column("last_sign_in_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.Column("created_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.Column("update_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.ForeignKeyConstraint(["workspace_id"], ["groups.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "email", name="uq_app_accounts_workspace_email"),
    )
    with op.batch_alter_table("app_accounts", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_app_accounts_created_at"), ["created_at"], unique=False)
        batch_op.create_index(batch_op.f("ix_app_accounts_workspace_id"), ["workspace_id"], unique=False)

    op.create_table(
        "app_workspace_settings",
        sa.Column("id", marvin.db.migration_types.GUID(), nullable=False),
        sa.Column("workspace_id", marvin.db.migration_types.GUID(), nullable=False),
        sa.Column("signin_enabled", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("registration_mode", sa.String(length=16), server_default="invite", nullable=False),
        sa.Column("site_url", sa.String(length=500), nullable=True),
        sa.Column("created_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.Column("update_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.ForeignKeyConstraint(["workspace_id"], ["groups.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", name="uq_app_workspace_settings_workspace"),
    )
    with op.batch_alter_table("app_workspace_settings", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_app_workspace_settings_created_at"), ["created_at"], unique=False)

    op.create_table(
        "app_account_tokens",
        sa.Column("id", marvin.db.migration_types.GUID(), nullable=False),
        sa.Column("account_id", marvin.db.migration_types.GUID(), nullable=False),
        sa.Column("purpose", sa.String(length=16), server_default="reset", nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", marvin.db.migration_types.NaiveDateTime(), nullable=False),
        sa.Column("created_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.Column("update_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.ForeignKeyConstraint(["account_id"], ["app_accounts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("app_account_tokens", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_app_account_tokens_account_id"), ["account_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_app_account_tokens_created_at"), ["created_at"], unique=False)
        batch_op.create_index(batch_op.f("ix_app_account_tokens_token_hash"), ["token_hash"], unique=False)

    op.create_table(
        "app_invites",
        sa.Column("id", marvin.db.migration_types.GUID(), nullable=False),
        sa.Column("workspace_id", marvin.db.migration_types.GUID(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", marvin.db.migration_types.NaiveDateTime(), nullable=False),
        sa.Column("invited_by", marvin.db.migration_types.GUID(), nullable=True),
        sa.Column("created_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.Column("update_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.ForeignKeyConstraint(["invited_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["groups.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("app_invites", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_app_invites_created_at"), ["created_at"], unique=False)
        batch_op.create_index(batch_op.f("ix_app_invites_token_hash"), ["token_hash"], unique=False)
        batch_op.create_index(batch_op.f("ix_app_invites_workspace_id"), ["workspace_id"], unique=False)

    op.create_table(
        "app_sessions",
        sa.Column("id", marvin.db.migration_types.GUID(), nullable=False),
        sa.Column("workspace_id", marvin.db.migration_types.GUID(), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("account_id", marvin.db.migration_types.GUID(), nullable=True),
        sa.Column("user_id", marvin.db.migration_types.GUID(), nullable=True),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", marvin.db.migration_types.NaiveDateTime(), nullable=False),
        sa.Column("last_used_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.Column("credential_stamp", sa.String(length=32), nullable=True),
        sa.Column("created_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.Column("update_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.ForeignKeyConstraint(["account_id"], ["app_accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["groups.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_app_sessions_token_hash"),
    )
    with op.batch_alter_table("app_sessions", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_app_sessions_account_id"), ["account_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_app_sessions_created_at"), ["created_at"], unique=False)
        batch_op.create_index(batch_op.f("ix_app_sessions_user_id"), ["user_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_app_sessions_workspace_id"), ["workspace_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("app_sessions", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_app_sessions_workspace_id"))
        batch_op.drop_index(batch_op.f("ix_app_sessions_user_id"))
        batch_op.drop_index(batch_op.f("ix_app_sessions_created_at"))
        batch_op.drop_index(batch_op.f("ix_app_sessions_account_id"))

    op.drop_table("app_sessions")
    with op.batch_alter_table("app_invites", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_app_invites_workspace_id"))
        batch_op.drop_index(batch_op.f("ix_app_invites_token_hash"))
        batch_op.drop_index(batch_op.f("ix_app_invites_created_at"))

    op.drop_table("app_invites")
    with op.batch_alter_table("app_account_tokens", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_app_account_tokens_token_hash"))
        batch_op.drop_index(batch_op.f("ix_app_account_tokens_created_at"))
        batch_op.drop_index(batch_op.f("ix_app_account_tokens_account_id"))

    op.drop_table("app_account_tokens")
    with op.batch_alter_table("app_workspace_settings", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_app_workspace_settings_created_at"))

    op.drop_table("app_workspace_settings")
    with op.batch_alter_table("app_accounts", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_app_accounts_workspace_id"))
        batch_op.drop_index(batch_op.f("ix_app_accounts_created_at"))

    op.drop_table("app_accounts")
