"""who a run was for and a per person cap

A site person is not a Marvin user, so events, workflow runs and AI runs done for one could not name them. Each gets a nullable ``app_account_id``
(ON DELETE SET NULL: deleting an account drops its attribution, privacy over billing), and the workspace's site settings get an optional
``person_month_usd`` cap on what one person may cost in a month.

``event_log`` can be a very large table, and the old pods keep writing to it while this runs, so on PostgreSQL nothing here holds a lock for
long or scans the table under one: a ``lock_timeout`` (fail at once rather than queue behind a long reader and stall every write behind
us), the foreign keys added ``NOT VALID`` and validated afterwards (a validation does not block writes), and the indexes partial (only the
rows made for a site person, nearly none) and built ``CONCURRENTLY``. Every PostgreSQL step can be run again if one is interrupted.
SQLite (a small install) just rebuilds the tables.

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

_TABLES = ("ai_executions", "automation_executions", "event_log")
_ONLY_PEOPLE = sa.text("app_account_id IS NOT NULL")


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if _postgres():
        op.execute("ALTER TABLE app_workspace_settings ADD COLUMN IF NOT EXISTS person_month_usd DOUBLE PRECISION")
    else:
        with op.batch_alter_table("app_workspace_settings", schema=None) as batch_op:
            batch_op.add_column(sa.Column("person_month_usd", sa.Float(), nullable=True))

    if not _postgres():
        for table in _TABLES:
            with op.batch_alter_table(table, schema=None) as batch_op:
                batch_op.add_column(sa.Column("app_account_id", marvin.db.migration_types.GUID(), nullable=True))
                batch_op.create_index(f"ix_{table}_app_account_id", ["app_account_id"], unique=False, sqlite_where=_ONLY_PEOPLE)
                batch_op.create_foreign_key(f"fk_{table}_app_account_id", "app_accounts", ["app_account_id"], ["id"], ondelete="SET NULL")
        return

    op.execute("SET LOCAL lock_timeout = '15s'")
    for table in _TABLES:
        op.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS app_account_id UUID")  # no default: no rewrite, no scan
        op.execute(
            f"""
            DO $$ BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_{table}_app_account_id') THEN
                    ALTER TABLE {table} ADD CONSTRAINT fk_{table}_app_account_id
                        FOREIGN KEY (app_account_id) REFERENCES app_accounts (id) ON DELETE SET NULL NOT VALID;
                END IF;
            END $$
            """
        )
    # CREATE INDEX CONCURRENTLY cannot run in a transaction. A build that was interrupted leaves an INVALID index behind, which IF NOT EXISTS
    # would then skip: so drop it first.
    with op.get_context().autocommit_block():
        for table in _TABLES:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS ix_{table}_app_account_id")
            op.execute(f"CREATE INDEX CONCURRENTLY ix_{table}_app_account_id ON {table} (app_account_id) WHERE app_account_id IS NOT NULL")
    for table in _TABLES:
        op.execute(f"ALTER TABLE {table} VALIDATE CONSTRAINT fk_{table}_app_account_id")


def downgrade() -> None:
    if _postgres():
        op.execute("SET LOCAL lock_timeout = '15s'")
    for table in reversed(_TABLES):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_index(f"ix_{table}_app_account_id")
            batch_op.drop_column("app_account_id")

    with op.batch_alter_table("app_workspace_settings", schema=None) as batch_op:
        batch_op.drop_column("person_month_usd")
