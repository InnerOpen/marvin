"""a pinned API token can carry a role cap

Adds ``long_live_tokens.role_cap`` (nullable text, up to 16 characters): the most a pinned token may act as in its workspace, a
``WorkspaceRole`` name. NULL is no cap, which is every token that exists today, unchanged. Applied where the pinned view of the person
is built (core/dependencies: ``scoped_view``); it can only lower the owner's own role there.

Revision ID: c3a8f1d27b95
Revises: 6e1f3a9c2d84
Create Date: 2026-12-26 14:00:00.000000

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "c3a8f1d27b95"
down_revision: str | None = "6e1f3a9c2d84"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("long_live_tokens", schema=None) as batch_op:
        batch_op.add_column(sa.Column("role_cap", sa.String(length=16), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("long_live_tokens", schema=None) as batch_op:
        batch_op.drop_column("role_cap")
