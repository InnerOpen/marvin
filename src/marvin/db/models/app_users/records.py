"""What people own on a site: record types a package declares, and the records people keep under them.

Not entries and not assets: the entry list, search, publishing, the AI index and MCP never read these tables. A record belongs to
exactly one owner, a frontend account or a Marvin user (a workspace member using the site), enforced by a CHECK. The workspace
Admin sees who has records and how many; there is no route that returns their contents.

``AppRecordTypes`` names its workspace column ``group_id`` like the rows the package installer already handles, so its generic
lookups work on it unchanged.
"""

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, Session, mapped_column

from .. import BaseMixins, SqlAlchemyBase
from .._model_utils.auto_init import auto_init
from .._model_utils.guid import GUID


class AppRecordTypes(SqlAlchemyBase, BaseMixins):
    """One kind of thing people own on a workspace's site, declared by a package (blueprint kind ``record_type``)."""

    __tablename__ = "app_record_types"

    id: Mapped[GUID] = mapped_column(GUID, primary_key=True, default=GUID.generate)
    group_id: Mapped[GUID] = mapped_column(GUID, sa.ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True)
    slug: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    name: Mapped[str] = mapped_column(sa.String(120), nullable=False)
    route: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    """The friendly path under /my/ (``projects`` serves /my/projects). Defaults to the slug."""
    schema_json: Mapped[dict] = mapped_column(sa.JSON, nullable=False)
    """Entry-style fields (``{"fields": [...]}``): the same validator as entries checks a record's data against it."""
    ownership_json: Mapped[dict] = mapped_column(sa.JSON, nullable=False)
    """visibility, limits, sharing and the rest of what the package says about who may see what. Never widened by an update."""
    source_package: Mapped[str | None] = mapped_column(sa.String(120), nullable=True)

    __table_args__ = (
        sa.UniqueConstraint("group_id", "slug", name="uq_app_record_types_group_slug"),
        sa.UniqueConstraint("group_id", "route", name="uq_app_record_types_group_route"),
    )

    @auto_init()
    def __init__(self, session: Session, **kwargs) -> None:
        pass


class AppRecords(SqlAlchemyBase, BaseMixins):
    """One thing a person owns. Exactly one of ``owner_account_id`` and ``owner_user_id`` is set."""

    __tablename__ = "app_records"

    id: Mapped[GUID] = mapped_column(GUID, primary_key=True, default=GUID.generate)
    workspace_id: Mapped[GUID] = mapped_column(GUID, sa.ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True)
    record_type_id: Mapped[GUID] = mapped_column(GUID, sa.ForeignKey("app_record_types.id"), nullable=False, index=True)
    """No ON DELETE: removing a type must never silently remove people's records (packages never remove rows either)."""
    owner_account_id: Mapped[GUID | None] = mapped_column(GUID, sa.ForeignKey("app_accounts.id", ondelete="CASCADE"), nullable=True, index=True)
    owner_user_id: Mapped[GUID | None] = mapped_column(GUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    data_json: Mapped[dict] = mapped_column(sa.JSON, nullable=False)
    size_bytes: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0, server_default="0")

    __table_args__ = (sa.CheckConstraint("(owner_account_id IS NULL) <> (owner_user_id IS NULL)", name="ck_app_records_one_owner"),)

    @auto_init()
    def __init__(self, session: Session, **kwargs) -> None:
        pass


class AppFiles(SqlAlchemyBase, BaseMixins):
    """A file a person keeps (a pattern PDF, a project bundle). The bytes are in the private store (services/app_users/private_files.py),
    never under the public ``/assets`` mount; this row is how they are found, counted and deleted. Exactly one owner, like a record.

    ``record_id`` is empty until a record that names the file is saved; a file nobody names is swept after a day."""

    __tablename__ = "app_files"

    id: Mapped[GUID] = mapped_column(GUID, primary_key=True, default=GUID.generate)
    workspace_id: Mapped[GUID] = mapped_column(GUID, sa.ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True)
    owner_account_id: Mapped[GUID | None] = mapped_column(GUID, sa.ForeignKey("app_accounts.id", ondelete="CASCADE"), nullable=True, index=True)
    owner_user_id: Mapped[GUID | None] = mapped_column(GUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    record_id: Mapped[GUID | None] = mapped_column(GUID, sa.ForeignKey("app_records.id", ondelete="CASCADE"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(sa.String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(sa.String(127), nullable=False)
    size_bytes: Mapped[int] = mapped_column(sa.BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(sa.String(64), nullable=False)

    __table_args__ = (sa.CheckConstraint("(owner_account_id IS NULL) <> (owner_user_id IS NULL)", name="ck_app_files_one_owner"),)

    @auto_init()
    def __init__(self, session: Session, **kwargs) -> None:
        pass
