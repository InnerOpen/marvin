"""oidc login codes

Revision ID: e3a7c9d1b5f2
Revises: d7d1512b87a5
Create Date: 2026-12-15 11:00:00.000000

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
import marvin.db.migration_types

# revision identifiers, used by Alembic.
revision: str = "e3a7c9d1b5f2"
down_revision: str | None = "d7d1512b87a5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "oidc_login_codes",
        sa.Column("id", marvin.db.migration_types.GUID(), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("token", sa.Text(), nullable=False),
        sa.Column("expires_at", marvin.db.migration_types.NaiveDateTime(), nullable=False),
        sa.Column("created_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.Column("update_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code_hash"),
    )
    with op.batch_alter_table("oidc_login_codes", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_oidc_login_codes_created_at"), ["created_at"], unique=False)
        batch_op.create_index(batch_op.f("ix_oidc_login_codes_expires_at"), ["expires_at"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("oidc_login_codes", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_oidc_login_codes_expires_at"))
        batch_op.drop_index(batch_op.f("ix_oidc_login_codes_created_at"))

    op.drop_table("oidc_login_codes")
