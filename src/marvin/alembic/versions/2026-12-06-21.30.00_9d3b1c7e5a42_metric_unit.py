"""metric observations: the unit a Metric step names for its number

Schema (additive):
  - ``metric_observations.unit`` — what the number counts ("" when the step named none), up to 16 characters.

Revision ID: 9d3b1c7e5a42
Revises: 405a40177415
Create Date: 2026-12-06 21:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9d3b1c7e5a42"
down_revision: str | None = "405a40177415"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("metric_observations", schema=None) as batch_op:
        batch_op.add_column(sa.Column("unit", sa.String(length=16), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("metric_observations", schema=None) as batch_op:
        batch_op.drop_column("unit")
