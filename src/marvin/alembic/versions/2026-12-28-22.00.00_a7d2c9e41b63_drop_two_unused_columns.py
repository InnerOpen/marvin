"""drop two columns nothing reads or writes

Drops ``social_inbox_items.reply_log_slug`` (it pointed at an older ``social-reply-log`` entry from before a reply was recorded on
the inbox item; ``ef911a9c1779`` moved those into the item, and since then the code only ever wrote ``None`` to it) and
``form_submissions.processed_at`` (nothing writes or reads it now that the legacy form path is retired, and no route or schema serves
it). Neither is part of a workspace bundle or any API response. Jared decided 2026-12-28 to drop both. Any value they hold is gone after
this runs; the downgrade only puts the empty columns back.

Revision ID: a7d2c9e41b63
Revises: 4b9e2d7a6f10
Create Date: 2026-12-28 22:00:00.000000

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

import marvin.db.migration_types

# revision identifiers, used by Alembic.
revision: str = "a7d2c9e41b63"
down_revision: str | None = "4b9e2d7a6f10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("social_inbox_items", schema=None) as batch_op:
        batch_op.drop_column("reply_log_slug")
    with op.batch_alter_table("form_submissions", schema=None) as batch_op:
        batch_op.drop_column("processed_at")


def downgrade() -> None:
    with op.batch_alter_table("form_submissions", schema=None) as batch_op:
        batch_op.add_column(sa.Column("processed_at", marvin.db.migration_types.NaiveDateTime(), nullable=True))
    with op.batch_alter_table("social_inbox_items", schema=None) as batch_op:
        batch_op.add_column(sa.Column("reply_log_slug", sa.String(), nullable=True))
