"""The workspace Event Log filters in the query, so `limit` counts matching events only."""

import uuid
from datetime import UTC, datetime, timedelta

from marvin.db.models.groups import Groups
from marvin.db.models.platform.event_log import EventLogModel
from marvin.db.models.users.roles import WorkspaceRole
from tests.signed_in import team  # noqa: F401


def _log(db_session, team, *, entity_id, user_id, age_minutes: int, workspace_id=None) -> None:
    db_session.add(
        EventLogModel(
            event_id=uuid.uuid4(),
            event_type="entry.updated",
            workspace_id=workspace_id or team.gid,
            entity_id=entity_id,
            entity_type="entry",
            user_id=user_id,
            occurred_at=datetime.now(UTC) - timedelta(minutes=age_minutes),
            message_title="t",
            message_body="b",
            event_data={},
            integration_id="test",
        )
    )


def test_an_entity_filter_reaches_past_newer_events(db_session, team):  # noqa: F811
    wanted, actor = uuid.uuid4(), team.uid
    _log(db_session, team, entity_id=wanted, user_id=actor, age_minutes=60)
    for minute in range(3):
        _log(db_session, team, entity_id=uuid.uuid4(), user_id=None, age_minutes=minute)
    db_session.commit()
    try:
        client = team.client(WorkspaceRole.ADMIN)
        for url in (
            f"/api/platform/events?entity_id={wanted}&limit=2",
            f"/api/platform/events/entity/{wanted}?limit=2",
            f"/api/platform/events/user/{actor}?limit=2",
        ):
            res = client.get(url)
            assert res.status_code == 200, res.text
            assert [e["entityId"] for e in res.json()] == [str(wanted)], url
    finally:
        db_session.rollback()
        db_session.query(EventLogModel).filter(EventLogModel.workspace_id == team.gid).delete()
        db_session.commit()


def test_a_users_activity_is_paged_within_this_workspace(db_session, team):  # noqa: F811
    actor, mine = team.uid, uuid.uuid4()
    tag = uuid.uuid4().hex[:8]
    other = Groups(session=db_session, name=f"other-{tag}", slug=f"other-{tag}")
    db_session.add(other)
    db_session.flush()
    elsewhere = other.id
    _log(db_session, team, entity_id=mine, user_id=actor, age_minutes=60)
    for minute in range(3):
        _log(db_session, team, entity_id=uuid.uuid4(), user_id=actor, age_minutes=minute, workspace_id=elsewhere)
    db_session.commit()
    try:
        res = team.client(WorkspaceRole.ADMIN).get(f"/api/platform/events/user/{actor}?limit=2")
        assert [e["entityId"] for e in res.json()] == [str(mine)], res.text
    finally:
        db_session.rollback()
        db_session.query(EventLogModel).filter(EventLogModel.workspace_id.in_([team.gid, elsewhere])).delete()
        db_session.query(Groups).filter(Groups.id == elsewhere).delete()
        db_session.commit()
