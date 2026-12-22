"""app files

The index of what people keep as private files on a site (the bytes are in a private folder, never under the public asset root). A file
has exactly one owner, a frontend account or a Marvin user, by CHECK, and goes with its workspace, its owner or its record. Nothing
here touches an existing table.

Revision ID: 23d2abaa4f91
Revises: d74d808f82d6
Create Date: 2026-12-22 03:43:43.153665

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
import marvin.db.migration_types

# revision identifiers, used by Alembic.
revision: str = "23d2abaa4f91"
down_revision: str | None = "d74d808f82d6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "app_files",
        sa.Column("id", marvin.db.migration_types.GUID(), nullable=False),
        sa.Column("workspace_id", marvin.db.migration_types.GUID(), nullable=False),
        sa.Column("owner_account_id", marvin.db.migration_types.GUID(), nullable=True),
        sa.Column("owner_user_id", marvin.db.migration_types.GUID(), nullable=True),
        sa.Column("record_id", marvin.db.migration_types.GUID(), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=127), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("created_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.Column("update_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.CheckConstraint("(owner_account_id IS NULL) <> (owner_user_id IS NULL)", name="ck_app_files_one_owner"),
        sa.ForeignKeyConstraint(["owner_account_id"], ["app_accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["record_id"], ["app_records.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["groups.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("app_files", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_app_files_created_at"), ["created_at"], unique=False)
        batch_op.create_index(batch_op.f("ix_app_files_owner_account_id"), ["owner_account_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_app_files_owner_user_id"), ["owner_user_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_app_files_record_id"), ["record_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_app_files_workspace_id"), ["workspace_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("app_files", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_app_files_workspace_id"))
        batch_op.drop_index(batch_op.f("ix_app_files_record_id"))
        batch_op.drop_index(batch_op.f("ix_app_files_owner_user_id"))
        batch_op.drop_index(batch_op.f("ix_app_files_owner_account_id"))
        batch_op.drop_index(batch_op.f("ix_app_files_created_at"))

    op.drop_table("app_files")
