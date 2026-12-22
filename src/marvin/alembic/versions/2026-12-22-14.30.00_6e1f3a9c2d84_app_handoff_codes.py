"""one-time codes for handing a hosted sign-in over to a site's own server

A site's own pages send a visitor to the sign-in Marvin hosts; once signed in, the visitor comes back with a one-time code that the site's
server spends for a session of its own. The code is stored hashed, tied to the hosted sign-in it came from (and gone with it), to the
workspace, and to the redirect address it was sent to, and lives about a minute.

Revision ID: 6e1f3a9c2d84
Revises: 2b0aab19d93f
Create Date: 2026-12-22 14:30:00.000000

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
import marvin.db.migration_types

# revision identifiers, used by Alembic.
revision: str = "6e1f3a9c2d84"
down_revision: str | None = "2b0aab19d93f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "app_handoff_codes",
        sa.Column("id", marvin.db.migration_types.GUID(), nullable=False),
        sa.Column("workspace_id", marvin.db.migration_types.GUID(), nullable=False),
        sa.Column("session_id", marvin.db.migration_types.GUID(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("redirect_uri", sa.String(length=1000), nullable=False),
        sa.Column("expires_at", marvin.db.migration_types.NaiveDateTime(), nullable=False),
        sa.Column("created_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.Column("update_at", marvin.db.migration_types.NaiveDateTime(), nullable=True),
        sa.ForeignKeyConstraint(["session_id"], ["app_sessions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["groups.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_app_handoff_codes_token_hash"),
    )
    with op.batch_alter_table("app_handoff_codes", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_app_handoff_codes_session_id"), ["session_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_app_handoff_codes_workspace_id"), ["workspace_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("app_handoff_codes", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_app_handoff_codes_workspace_id"))
        batch_op.drop_index(batch_op.f("ix_app_handoff_codes_session_id"))

    op.drop_table("app_handoff_codes")
