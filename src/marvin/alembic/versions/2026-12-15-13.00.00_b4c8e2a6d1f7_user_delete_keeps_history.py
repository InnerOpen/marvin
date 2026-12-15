"""deleting a user keeps what they made: the author columns take NULL

``assets.uploaded_by``, ``resources.created_by``, ``api_clients.created_by`` and ``long_live_tokens.created_by`` were
``ON DELETE SET NULL`` foreign keys on NOT NULL columns, so deleting a user who had ever made one failed. They become nullable
(the key already says SET NULL), and ``event_log.user_id`` (nullable, but with no ``ON DELETE``, so deleting a user who had
caused a logged event failed) gets ``ON DELETE SET NULL``. Rows are kept, with no author.

Downgrade restores NOT NULL and drops the event_log key's ``ON DELETE``. It refuses, naming the column, when an authorless row
exists (inventing an author would be false), so it can only be undone before such a user is deleted.

Revision ID: b4c8e2a6d1f7
Revises: e3a7c9d1b5f2
Create Date: 2026-12-15 13:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import marvin.db.migration_types as mt

# revision identifiers, used by Alembic.
revision: str = "b4c8e2a6d1f7"
down_revision: str | None = "e3a7c9d1b5f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (table, column) pairs whose NOT NULL goes; the key on each is already ON DELETE SET NULL.
_AUTHORS = (
    ("assets", "uploaded_by"),
    ("resources", "created_by"),
    ("api_clients", "created_by"),
    ("long_live_tokens", "created_by"),
)

_EVENT_FK = "fk_event_log_user_id"
# The initial schema left event_log's key unnamed. PostgreSQL named it `event_log_user_id_fkey`; SQLite has no name, so batch
# mode gives it the one this convention makes (it only applies to a key reflected with no name).
_CONVENTION = {"fk": "fk_%(table_name)s_%(column_0_name)s"}


def _event_fk_name(bind) -> str:
    for fk in sa.inspect(bind).get_foreign_keys("event_log"):
        if fk["constrained_columns"] == ["user_id"]:
            return fk["name"] or _EVENT_FK
    return _EVENT_FK


def _replace_event_fk(ondelete: str | None) -> None:
    old = _event_fk_name(op.get_bind())
    with op.batch_alter_table("event_log", schema=None, naming_convention=_CONVENTION) as batch_op:
        batch_op.drop_constraint(old, type_="foreignkey")
        batch_op.create_foreign_key(_EVENT_FK, "users", ["user_id"], ["id"], ondelete=ondelete)


def upgrade() -> None:
    for table, column in _AUTHORS:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.alter_column(column, existing_type=mt.GUID(), nullable=True)
    _replace_event_fk("SET NULL")


def _refuse_authorless(bind, table: str, column: str) -> None:
    t = sa.table(table, sa.column(column, mt.GUID()))
    if bind.execute(sa.select(sa.func.count()).select_from(t).where(t.c[column].is_(None))).scalar():
        raise RuntimeError(
            f"cannot downgrade: {table}.{column} holds rows with no author (made by a user since deleted); give them an author or delete them first"
        )


def downgrade() -> None:
    bind = op.get_bind()
    for table, column in _AUTHORS:
        _refuse_authorless(bind, table, column)
    _replace_event_fk(None)
    for table, column in _AUTHORS:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.alter_column(column, existing_type=mt.GUID(), nullable=False)
