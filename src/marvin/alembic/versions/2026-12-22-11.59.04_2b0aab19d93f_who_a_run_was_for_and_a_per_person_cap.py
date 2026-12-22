"""who a run was for and a per person cap

A site person is not a Marvin user, so events, workflow runs and AI runs done for one could not name them. Each gets a nullable ``app_account_id``
(ON DELETE SET NULL: deleting an account drops its attribution, privacy over billing), and the workspace's site settings get an optional
``person_month_usd`` cap on what one person may cost in a month.

Revision ID: 2b0aab19d93f
Revises: 23d2abaa4f91
Create Date: 2026-12-22 11:59:04.564212

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
import marvin.db.migration_types

# revision identifiers, used by Alembic.
revision: str = "2b0aab19d93f"
down_revision: str | None = "23d2abaa4f91"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("ai_executions", schema=None) as batch_op:
        batch_op.add_column(sa.Column("app_account_id", marvin.db.migration_types.GUID(), nullable=True))
        batch_op.create_index(batch_op.f("ix_ai_executions_app_account_id"), ["app_account_id"], unique=False)
        batch_op.create_foreign_key("fk_ai_executions_app_account_id", "app_accounts", ["app_account_id"], ["id"], ondelete="SET NULL")

    with op.batch_alter_table("app_workspace_settings", schema=None) as batch_op:
        batch_op.add_column(sa.Column("person_month_usd", sa.Float(), nullable=True))

    with op.batch_alter_table("automation_executions", schema=None) as batch_op:
        batch_op.add_column(sa.Column("app_account_id", marvin.db.migration_types.GUID(), nullable=True))
        batch_op.create_index(batch_op.f("ix_automation_executions_app_account_id"), ["app_account_id"], unique=False)
        batch_op.create_foreign_key("fk_automation_executions_app_account_id", "app_accounts", ["app_account_id"], ["id"], ondelete="SET NULL")

    with op.batch_alter_table("event_log", schema=None) as batch_op:
        batch_op.add_column(sa.Column("app_account_id", marvin.db.migration_types.GUID(), nullable=True))
        batch_op.create_index(batch_op.f("ix_event_log_app_account_id"), ["app_account_id"], unique=False)
        batch_op.create_foreign_key("fk_event_log_app_account_id", "app_accounts", ["app_account_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    with op.batch_alter_table("event_log", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_event_log_app_account_id"))
        batch_op.drop_column("app_account_id")

    with op.batch_alter_table("automation_executions", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_automation_executions_app_account_id"))
        batch_op.drop_column("app_account_id")

    with op.batch_alter_table("app_workspace_settings", schema=None) as batch_op:
        batch_op.drop_column("person_month_usd")

    with op.batch_alter_table("ai_executions", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_ai_executions_app_account_id"))
        batch_op.drop_column("app_account_id")
