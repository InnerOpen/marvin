"""a workspace can encrypt its own backup bundles to keys only it holds

Adds ``group_preferences.backup_encryption_json`` (nullable JSON): ``{"recipients": [{"key", "label"}], "includePlatformKey": bool}``.
Only public keys (age or SSH) are stored. NULL is no workspace encryption, which is every workspace today, unchanged.

Revision ID: b5e1d9c3a7f2
Revises: a7d2c9e41b63
Create Date: 2026-12-29 18:00:00.000000

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "b5e1d9c3a7f2"
down_revision: str | None = "a7d2c9e41b63"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("group_preferences", schema=None) as batch_op:
        batch_op.add_column(sa.Column("backup_encryption_json", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("group_preferences", schema=None) as batch_op:
        batch_op.drop_column("backup_encryption_json")
