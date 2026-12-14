"""The OIDC and LDAP admin groups decide who is a platform super admin, both ways, when one is configured."""

import importlib
import sys
import types
import uuid

import pytest

from marvin.core.config import get_app_settings
from marvin.db.models.users.roles import PlatformRole
from marvin.db.models.users.users import AuthMethod, Users
from marvin.schemas.user.auth import CredentialsRequest

LDAP_MODULE = "marvin.core.security.providers.ldap_provider"
SUPER, NONE = PlatformRole.SUPER_ADMIN, PlatformRole.NONE


def _oidc_sign_in(monkeypatch, db_session, name: str, *, configured: bool, in_group: bool):
    from marvin.core.security.providers.openid_provider import OpenIDProvider

    settings = get_app_settings()
    for key, value in {
        "OIDC_ADMIN_GROUP": "bosses" if configured else None,
        "OIDC_USER_GROUP": None,
        "OIDC_SIGNUP_ENABLED": True,
        "OIDC_USER_CLAIM": "email",
        "OIDC_NAME_CLAIM": "name",
        "OIDC_GROUPS_CLAIM": "groups",
    }.items():
        monkeypatch.setattr(settings, key, value)
    claims = {"email": f"{name}@t.test", "name": name, "preferred_username": name, "groups": ["bosses" if in_group else "staff"]}
    return OpenIDProvider(db_session, claims).authenticate()


def _ldap_sign_in(monkeypatch, db_session, name: str, *, configured: bool, in_group: bool):
    """`python-ldap` is an optional dependency, so a fake stands in for the module."""

    class Connection:
        def set_option(self, *args): ...

        def simple_bind_s(self, who=None, password=None): ...

        def search_s(self, base, scope, *args):
            if scope == fake.SCOPE_BASE:  # the admin filter, asked of the user's own entry
                return [("dn", {})] if in_group else []
            return [(f"uid={name},dc=test", {"uid": [name.encode()], "name": [name.encode()], "mail": [f"{name}@t.test".encode()]})]

        def unbind_s(self): ...

    fake = types.ModuleType("ldap")
    for error in ("INVALID_CREDENTIALS", "NO_SUCH_OBJECT", "FILTER_ERROR"):
        setattr(fake, error, type(error, (Exception,), {}))
    fake.OPT_PROTOCOL_VERSION = fake.OPT_REFERRALS = fake.SCOPE_BASE = 0
    fake.SCOPE_SUBTREE = 2
    fake.initialize = lambda url: Connection()
    ldapobject = types.ModuleType("ldap.ldapobject")
    ldapobject.LDAPObject = Connection
    monkeypatch.setitem(sys.modules, "ldap", fake)
    monkeypatch.setitem(sys.modules, "ldap.ldapobject", ldapobject)
    ldapfilter = types.ModuleType("ldap.filter")
    ldapfilter.escape_filter_chars = lambda value: value
    monkeypatch.setitem(sys.modules, "ldap.filter", ldapfilter)
    monkeypatch.delitem(sys.modules, LDAP_MODULE, raising=False)
    provider = importlib.import_module(LDAP_MODULE).LDAPProvider

    settings = get_app_settings()
    for key, value in {
        "LDAP_QUERY_BIND": "cn=reader,dc=test",
        "LDAP_ADMIN_FILTER": "(memberOf=bosses)" if configured else None,
        "LDAP_USER_FILTER": None,
        "LDAP_ID_ATTRIBUTE": "uid",
        "LDAP_NAME_ATTRIBUTE": "name",
        "LDAP_MAIL_ATTRIBUTE": "mail",
    }.items():
        monkeypatch.setattr(settings, key, value)
    try:
        return provider(db_session, CredentialsRequest(username=name, password="secret")).authenticate()
    finally:
        sys.modules.pop(LDAP_MODULE, None)


@pytest.fixture(params=[(_oidc_sign_in, AuthMethod.OIDC), (_ldap_sign_in, AuthMethod.LDAP)], ids=["oidc", "ldap"])
def directory(request, monkeypatch, db_session):
    """One provider, with a name not yet in Marvin, and no super admins but the ones a test makes."""
    sign_in, method = request.param
    name = f"sso-{uuid.uuid4().hex[:8]}"
    made = [name]
    others = [u.id for u in db_session.query(Users).filter(Users.platform_role == SUPER)]
    db_session.query(Users).filter(Users.id.in_(others)).update({Users.platform_role: NONE})
    db_session.commit()

    def add(role: PlatformRole, username: str = name, auth_method=method) -> None:
        made.append(username)
        db_session.execute(
            Users.__table__.insert().values(
                id=uuid.uuid4(), username=username, email=f"{username}@t.test", full_name=username, password="x",
                auth_method=auth_method, platform_role=role, admin=False, is_superuser=False,
            )
        )  # fmt: skip
        db_session.commit()

    def role() -> PlatformRole:
        db_session.expire_all()
        return db_session.query(Users).filter(Users.username == name).one().platform_role

    def sign(*, configured: bool = True, in_group: bool) -> None:
        assert sign_in(monkeypatch, db_session, name, configured=configured, in_group=in_group), "sign-in refused"

    yield types.SimpleNamespace(add=add, role=role, sign_in=sign, another_super_admin=lambda: add(SUPER, f"{name}-other", AuthMethod.MARVIN))

    db_session.rollback()
    db_session.query(Users).filter(Users.username.in_(made)).delete()
    db_session.query(Users).filter(Users.id.in_(others)).update({Users.platform_role: SUPER})
    db_session.commit()


def test_a_new_account_in_the_admin_group_is_a_super_admin(directory):
    directory.sign_in(in_group=True)

    assert directory.role() == SUPER


def test_joining_the_admin_group_promotes_at_the_next_sign_in(directory):
    directory.add(NONE)

    directory.sign_in(in_group=True)

    assert directory.role() == SUPER


def test_leaving_the_admin_group_demotes_at_the_next_sign_in(directory):
    directory.add(SUPER)
    directory.another_super_admin()

    directory.sign_in(in_group=False)

    assert directory.role() == NONE


def test_the_last_super_admin_is_never_demoted(directory):
    directory.add(SUPER)

    directory.sign_in(in_group=False)

    assert directory.role() == SUPER


@pytest.mark.parametrize("before", [SUPER, NONE], ids=["super admin", "user"])
def test_with_no_admin_group_configured_a_sign_in_changes_no_role(directory, before):
    directory.add(before)
    directory.another_super_admin()

    directory.sign_in(configured=False, in_group=False)

    assert directory.role() == before


@pytest.mark.parametrize("directory", [(_oidc_sign_in, AuthMethod.OIDC)], indirect=True, ids=["oidc"])
def test_oidc_never_signs_into_an_account_that_signs_in_another_way(directory):
    """An identity provider that hands out a matching email must not take over a password account."""
    directory.add(SUPER, auth_method=AuthMethod.MARVIN)
    directory.another_super_admin()

    with pytest.raises(AssertionError, match="sign-in refused"):
        directory.sign_in(in_group=False)

    assert directory.role() == SUPER
