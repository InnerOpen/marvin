"""Small fixes to backup listing, playbook tool lists, owner invitations and storage dry runs."""

import logging
import uuid
from types import SimpleNamespace

from marvin.db.models.groups import Groups
from marvin.repos.all_repositories import get_repositories
from marvin.repos.seed.workspace_seed_loader import WorkspaceSeedLoader
from marvin.routes.platform.workspace_controller import WorkspaceController
from marvin.services.playbooks import parse_allowed_tools


def test_a_workspace_is_not_given_the_bundles_of_a_slug_that_starts_like_its_own():
    own, theirs = "a-backup-2026-12-13-0f.zip", "a-backup-x-backup-2026-12-13-0f.zip"

    assert WorkspaceController._is_own_backup(own, ("a-backup-",))
    assert not WorkspaceController._is_own_backup(theirs, ("a-backup-",))
    assert WorkspaceController._is_own_backup(theirs, ("a-backup-x-backup-",))


def test_allowed_tools_are_split_one_way():
    assert parse_allowed_tools("Read, Bash(git add:*) Read x(a (b) c)") == ["Read", "Bash(git add:*)", "x(a (b) c)"]


def _workspace(db_session) -> Groups:
    tag = uuid.uuid4().hex[:8]
    group = Groups(session=db_session, name=f"invite-{tag}", slug=f"invite-{tag}")
    db_session.add(group)
    db_session.commit()
    return group


def test_an_owner_invitation_is_single_use_and_not_logged_once_emailed(db_session, monkeypatch, caplog):
    from marvin.db.models.groups import GroupInviteToken
    from marvin.services.email import email_senders, email_service

    group = _workspace(db_session)
    monkeypatch.setattr(email_senders, "email_ready", lambda: True)
    monkeypatch.setattr(email_service, "EmailService", lambda: SimpleNamespace(send_invitation=lambda **kwargs: True))
    try:
        with caplog.at_level(logging.INFO):
            WorkspaceSeedLoader(get_repositories(db_session, group_id=group.id))._send_owner_invitation("a@b.test", group)

        token = db_session.query(GroupInviteToken).filter_by(group_id=group.id).one()
        assert token.uses_left == 1
        assert token.token not in caplog.text
    finally:
        db_session.rollback()
        db_session.query(GroupInviteToken).filter_by(group_id=group.id).delete()
        db_session.query(Groups).filter(Groups.id == group.id).delete()
        db_session.commit()
