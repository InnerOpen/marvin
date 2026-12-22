"""Request and response shapes for site sign-in (``/api/app-users``). camelCase on the wire, like the rest of the API."""

from datetime import datetime

from pydantic import UUID4

from marvin.schemas._marvin import _MarvinModel


class AcceptInvite(_MarvinModel):
    token: str
    password: str
    full_name: str | None = None


class SignInRequest(_MarvinModel):
    email: str
    password: str


class EmailOnly(_MarvinModel):
    email: str


class ResetPasswordRequest(_MarvinModel):
    token: str
    password: str


class AppMe(_MarvinModel):
    kind: str
    """"account" (a frontend-only person of this site) or "user" (a Marvin user who is a member of this workspace)."""
    id: UUID4
    email: str
    full_name: str | None = None
    role: str | None = None
    """The workspace role, for kind "user" only."""
    workspace_id: UUID4
    expires_at: datetime


class SessionOut(_MarvinModel):
    session_token: str
    expires_at: datetime
    me: AppMe


class AppSettingsRead(_MarvinModel):
    signin_enabled: bool
    registration_mode: str
    site_url: str | None = None


class AppSettingsUpdate(_MarvinModel):
    signin_enabled: bool | None = None
    site_url: str | None = None


class InviteCreate(_MarvinModel):
    email: str


class AppAccountRead(_MarvinModel):
    id: UUID4
    email: str
    full_name: str | None = None
    status: str
    email_verified_at: datetime | None = None
    last_sign_in_at: datetime | None = None
    created_at: datetime | None = None


class AppAccountStatus(_MarvinModel):
    status: str


class RecordIn(_MarvinModel):
    data: dict


class RecordCreate(_MarvinModel):
    type: str
    data: dict


class RecordRead(_MarvinModel):
    id: UUID4
    type: str
    data: dict
    created_at: datetime | None = None
    update_at: datetime | None = None


class RecordList(_MarvinModel):
    items: list[RecordRead]
    total: int
    limit: int
    offset: int


class InventoryLine(_MarvinModel):
    record_type: str
    count: int
    bytes: int
    first_saved: datetime | None = None
    last_changed: datetime | None = None


class FileRead(_MarvinModel):
    id: UUID4
    name: str
    content_type: str
    size_bytes: int
    sha256: str


class PromoteRequest(_MarvinModel):
    role: str


class ClaimRequest(_MarvinModel):
    password: str


class ClaimResult(_MarvinModel):
    records_moved: int


class FileTotals(_MarvinModel):
    count: int
    bytes: int


class AccountInventory(_MarvinModel):
    records: list[InventoryLine]
    files: FileTotals


class FormerMember(_MarvinModel):
    user_id: UUID4
    email: str | None = None
    records: int
    files: FileTotals


class FileListItem(_MarvinModel):
    id: UUID4
    name: str
    content_type: str
    size_bytes: int
    attached: bool
    created_at: datetime | None = None


class FileList(_MarvinModel):
    items: list[FileListItem]
    total: int
    limit: int
    offset: int
