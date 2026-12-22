"""app record types and records

What people own on a workspace's site: the record types a package declares and the records people keep under them. A record has
exactly one owner (a frontend account or a Marvin user, by CHECK) and is removed with its workspace or its owner. No ON DELETE on the
type: removing a type must never silently remove people's records. Nothing here touches an existing table.

Revision ID: d74d808f82d6
Revises: 9cdc2720c5a8
Create Date: 2026-12-22 03:38:14.011428

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
import marvin.db.migration_types

# revision identifiers, used by Alembic.
revision: str = "d74d808f82d6"
down_revision: str | None = "9cdc2720c5a8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "app_record_types",
        sa.Column("id", marvin.db.migration_types.GUID(), nullable=False),
        sa.Column("group_id", marvin.db.migration_types.GUID(), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("route", sa.String(length=64), nullable=False),
        sa.Column("schema_json", sa.JSON(), nullable=False),
        sa.Column("ownership_json", sa.JSON(), nullable=False),
        sa.Column("source_package", sa.String(length=120), nullable=True),
        sa.Column("created_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.Column("update_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.ForeignKeyConstraint(["group_id"], ["groups.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("group_id", "route", name="uq_app_record_types_group_route"),
        sa.UniqueConstraint("group_id", "slug", name="uq_app_record_types_group_slug"),
    )
    with op.batch_alter_table("app_record_types", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_app_record_types_created_at"), ["created_at"], unique=False)
        batch_op.create_index(batch_op.f("ix_app_record_types_group_id"), ["group_id"], unique=False)

    op.create_table(
        "app_records",
        sa.Column("id", marvin.db.migration_types.GUID(), nullable=False),
        sa.Column("workspace_id", marvin.db.migration_types.GUID(), nullable=False),
        sa.Column("record_type_id", marvin.db.migration_types.GUID(), nullable=False),
        sa.Column("owner_account_id", marvin.db.migration_types.GUID(), nullable=True),
        sa.Column("owner_user_id", marvin.db.migration_types.GUID(), nullable=True),
        sa.Column("data_json", sa.JSON(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.Column("update_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.CheckConstraint("(owner_account_id IS NULL) <> (owner_user_id IS NULL)", name="ck_app_records_one_owner"),
        sa.ForeignKeyConstraint(["owner_account_id"], ["app_accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["record_type_id"],
            ["app_record_types.id"],
        ),
        sa.ForeignKeyConstraint(["workspace_id"], ["groups.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("app_records", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_app_records_created_at"), ["created_at"], unique=False)
        batch_op.create_index(batch_op.f("ix_app_records_owner_account_id"), ["owner_account_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_app_records_owner_user_id"), ["owner_user_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_app_records_record_type_id"), ["record_type_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_app_records_workspace_id"), ["workspace_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("app_records", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_app_records_workspace_id"))
        batch_op.drop_index(batch_op.f("ix_app_records_record_type_id"))
        batch_op.drop_index(batch_op.f("ix_app_records_owner_user_id"))
        batch_op.drop_index(batch_op.f("ix_app_records_owner_account_id"))
        batch_op.drop_index(batch_op.f("ix_app_records_created_at"))

    op.drop_table("app_records")
    with op.batch_alter_table("app_record_types", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_app_record_types_group_id"))
        batch_op.drop_index(batch_op.f("ix_app_record_types_created_at"))

    op.drop_table("app_record_types")
