"""Migration ``a7d2c9e41b63``: ``social_inbox_items.reply_log_slug`` and ``form_submissions.processed_at`` go and nothing else does;
the downgrade puts both back as empty nullable columns. Run on a scratch SQLite database built from the current models, with the two
columns added back first so it starts where production is before the migration."""

import sqlalchemy as sa

from tests._migrations import load_migration, scratch_connection, step_runner

mig = load_migration("a7d2c9e41b63")
_run = step_runner(mig)

INBOX, FORMS = "social_inbox_items", "form_submissions"


def _columns(conn, table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(conn).get_columns(table)}


def _before_the_migration(conn) -> None:
    conn.execute(sa.text(f"ALTER TABLE {INBOX} ADD COLUMN reply_log_slug VARCHAR"))
    conn.execute(sa.text(f"ALTER TABLE {FORMS} ADD COLUMN processed_at DATETIME"))


def test_upgrade_drops_exactly_the_two_columns():
    with scratch_connection() as conn:
        keep_inbox, keep_forms = _columns(conn, INBOX), _columns(conn, FORMS)  # the current models: neither column is in them
        _before_the_migration(conn)
        assert {"reply_log_slug"} <= _columns(conn, INBOX) and {"processed_at"} <= _columns(conn, FORMS)

        _run(conn, "upgrade")

        assert _columns(conn, INBOX) == keep_inbox
        assert _columns(conn, FORMS) == keep_forms
        assert "reply_log_slug" not in keep_inbox and "processed_at" not in keep_forms


def test_downgrade_puts_both_back_empty_and_nullable():
    with scratch_connection() as conn:
        _before_the_migration(conn)
        _run(conn, "upgrade")
        _run(conn, "downgrade")

        inbox = {c["name"]: c for c in sa.inspect(conn).get_columns(INBOX)}
        forms = {c["name"]: c for c in sa.inspect(conn).get_columns(FORMS)}
        assert inbox["reply_log_slug"]["nullable"] is True
        assert forms["processed_at"]["nullable"] is True
