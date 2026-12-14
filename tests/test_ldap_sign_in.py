"""LDAP sign-in against a directory that, like Active Directory, accepts a bind with a name and no password.

`python-ldap` is an optional dependency, so a fake stands in for the module.
"""

import importlib
import sys
import types
import uuid

import pytest

from marvin.db.models.users.users import Users
from marvin.schemas.user.auth import CredentialsRequest

MODULE = "marvin.core.security.providers.ldap_provider"


@pytest.fixture
def directory(monkeypatch, db_session):
    """A directory holding one user who is not yet in Marvin; `binds` records every bind it was asked for."""
    name = f"ldap-{uuid.uuid4().hex[:8]}"
    binds: list[tuple] = []
    filters: list[str] = []

    class Connection:
        def set_option(self, *args): ...

        def simple_bind_s(self, who=None, password=None):
            binds.append((who, password))

        def search_s(self, *args, **kwargs):
            filters.append(args[2])
            return [(f"uid={name},dc=test", {"uid": [name.encode()], "name": [name.encode()], "mail": [f"{name}@t.test".encode()]})]

        def unbind_s(self): ...

    fake = types.ModuleType("ldap")
    for error in ("INVALID_CREDENTIALS", "NO_SUCH_OBJECT", "FILTER_ERROR"):
        setattr(fake, error, type(error, (Exception,), {}))
    fake.OPT_PROTOCOL_VERSION = fake.OPT_REFERRALS = fake.SCOPE_SUBTREE = fake.SCOPE_BASE = 0
    fake.initialize = lambda url: Connection()
    ldapobject = types.ModuleType("ldap.ldapobject")
    ldapobject.LDAPObject = Connection
    monkeypatch.setitem(sys.modules, "ldap", fake)
    monkeypatch.setitem(sys.modules, "ldap.ldapobject", ldapobject)
    ldapfilter = types.ModuleType("ldap.filter")
    ldapfilter.escape_filter_chars = lambda value: "".join(f"\\{ord(c):02x}" if c in "\\*()\x00" else c for c in value)
    fake.filter = ldapfilter
    monkeypatch.setitem(sys.modules, "ldap.filter", ldapfilter)
    monkeypatch.delitem(sys.modules, MODULE, raising=False)
    provider = importlib.import_module(MODULE).LDAPProvider

    from marvin.core.config import get_app_settings

    settings = get_app_settings()
    monkeypatch.setattr(settings, "LDAP_QUERY_BIND", "cn=reader,dc=test")
    monkeypatch.setattr(settings, "LDAP_ADMIN_FILTER", None)
    monkeypatch.setattr(settings, "LDAP_ID_ATTRIBUTE", "uid")
    monkeypatch.setattr(settings, "LDAP_NAME_ATTRIBUTE", "name")
    monkeypatch.setattr(settings, "LDAP_MAIL_ATTRIBUTE", "mail")

    yield types.SimpleNamespace(
        name=name,
        binds=binds,
        filters=filters,
        sign_in=lambda password, username=name: provider(db_session, CredentialsRequest(username=username, password=password)).authenticate(),
    )

    sys.modules.pop(MODULE, None)
    db_session.rollback()
    db_session.query(Users).filter(Users.username == name).delete()
    db_session.commit()


def test_an_empty_password_signs_nobody_in_and_never_reaches_the_directory(directory, db_session):
    assert directory.sign_in("") is None

    assert directory.binds == []
    assert db_session.query(Users).filter(Users.username == directory.name).count() == 0


def test_the_typed_name_is_only_ever_a_value_in_the_search_filter(directory, monkeypatch):
    from marvin.core.config import get_app_settings

    monkeypatch.setattr(get_app_settings(), "LDAP_USER_FILTER", "(uid={input})")

    directory.sign_in("secret", username="a*)(uid=*")

    assert "a*)" not in directory.filters[0]
    assert directory.filters[0].count(r"a\2a\29\28uid=\2a") == 3
