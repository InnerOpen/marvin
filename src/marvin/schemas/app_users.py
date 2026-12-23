"""Request and response shapes for site sign-in (``/api/app-users``). camelCase on the wire, like the rest of the API."""

from datetime import datetime
from typing import Literal

from pydantic import UUID4, Field

from marvin.schemas._marvin import _MarvinModel


class AcceptInvite(_MarvinModel):
    token: str
    password: str
    full_name: str | None = None


class SignInRequest(_MarvinModel):
    email: str
    password: str


class AppUpdateProfile(_MarvinModel):
    """What a person may change about their own account. Empty clears the name."""

    full_name: str | None = Field(default=None, max_length=255)


class AppChangePassword(_MarvinModel):
    current_password: str
    new_password: str


class EmailOnly(_MarvinModel):
    email: str


class ResetPasswordRequest(_MarvinModel):
    token: str
    password: str


class AppAbout(_MarvinModel):
    """What a sign-in page may say about the site it is for."""

    name: str
    site_url: str | None = None


class HandoffRequest(_MarvinModel):
    """Ask where to send a signed-in visitor so the site can take their sign-in over. `state` is the site's own, handed back untouched."""

    redirect_uri: str
    state: str | None = Field(default=None, max_length=500)


class HandoffLocation(_MarvinModel):
    location: str


class ExchangeRequest(_MarvinModel):
    code: str
    redirect_uri: str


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
    platform_enabled: bool = True
    """Marvin as a whole allows site sign-in (Admin > Site settings). Off: a workspace cannot turn it on and nothing of it runs."""
    registration_mode: str
    site_url: str | None = None
    person_month_usd: float | None = None


class AppSettingsUpdate(_MarvinModel):
    signin_enabled: bool | None = None
    site_url: str | None = None
    person_month_usd: float | None = None
    """The most AI cost one site person may cause in a month; send null to remove the cap."""


class InviteCreate(_MarvinModel):
    email: str


class AppInviteOut(_MarvinModel):
    message: str
    error: bool = False
    link: str | None = None
    """The invitation link: always given, so the admin can copy it. When the email could not be sent it is the only way to get it to the person."""


class AppBulkInviteCreate(_MarvinModel):
    emails: list[str] = Field(min_length=1, max_length=50)


class AppBulkInviteResult(_MarvinModel):
    email: str
    status: Literal["sent", "not_sent", "member", "exists", "invalid"]
    """sent; not_sent (saved, the email could not be sent: the link is given); member (already a team member, signs in with their own login);
    exists (already has an account); invalid (not an email)."""
    link: str | None = None


class AppBulkInviteOut(_MarvinModel):
    results: list[AppBulkInviteResult]
    sent: int
    problems: int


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


class PeopleNumbers(_MarvinModel):
    accounts: int
    active: int
    disabled: int
    locked: int
    signed_up_last_7_days: int
    last_sign_up_at: datetime | None = None
    last_sign_in_at: datetime | None = None
    last_member_sign_in_at: datetime | None = None
    open_sign_ins: int
    pending_invites: int
    members_using_site: int


class StorageSummary(_MarvinModel):
    records: int
    record_bytes: int
    files: int
    file_bytes: int
    files_location: str
    in_marvin_backups: dict[str, bool]
    note: str


class RecordTypeLine(_MarvinModel):
    slug: str
    name: str
    route: str
    source_package: str | None = None
    records: int
    record_bytes: int
    files: int
    file_bytes: int
    people: int
    admin_can_see: list[str]
    accepts_files: bool
    limits: dict


class AiThisMonth(_MarvinModel):
    runs: int
    cost_usd: float
    cap_usd: float | None = None
    people_over_cap: int


class Overview(_MarvinModel):
    signin_enabled: bool
    platform_enabled: bool = True
    registration_mode: str
    site_url: str | None = None
    hosted_sign_in_url: str
    person_month_usd: float | None = None
    ai_this_month: AiThisMonth
    clients_with_signin: list[str]
    people: PeopleNumbers
    storage: StorageSummary
    record_types: list[RecordTypeLine]
    members_with_role: int


class Summary(_MarvinModel):
    """The workspace Dashboard's Site users panel."""

    platform_enabled: bool
    signin_enabled: bool
    accounts: int
    active: int
    signed_up_last_7_days: int
    last_sign_in_at: datetime | None = None
    pending_invites: int
    locked: int
    ai_runs_this_month: int
    ai_cost_this_month_usd: float


class AccountDetail(_MarvinModel):
    id: UUID4
    email: str
    full_name: str | None = None
    status: str
    email_verified_at: datetime | None = None
    created_at: datetime | None = None
    last_sign_in_at: datetime | None = None
    locked_until: datetime | None = None
    open_sign_ins: int
    records: int
    files: int
    bytes: int
    ai_runs_this_month: int = 0
    ai_cost_this_month_usd: float = 0.0


class AccountPage(_MarvinModel):
    """One page of the site's accounts; `total` counts every match, not just this page."""

    items: list[AccountDetail]
    total: int


class MemberOnSite(_MarvinModel):
    user_id: UUID4
    email: str | None = None
    role: str | None = None
    last_used_at: datetime | None = None
    first_seen_at: datetime | None = None
    open_sign_ins: int


class PendingInvite(_MarvinModel):
    id: UUID4
    email: str
    created_at: datetime | None = None
    expires_at: datetime
    invited_by: str | None = None


class LockedEmail(_MarvinModel):
    email: str
    locked_until: datetime
    has_account: bool


class RecordLabel(_MarvinModel):
    id: UUID4
    label: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    bytes: int
    files: int
    file_bytes: int


class PersonRecordsOfType(_MarvinModel):
    slug: str
    name: str
    count: int
    bytes: int
    admin_can_see: list[str]
    items: list[RecordLabel]


class PrivacyLine(_MarvinModel):
    type: str
    name: str
    workspace_admins_can_see: list[str]
    note: str
    count: int = 0  # how many of these this person has saved


class SiteTypeField(_MarvinModel):
    key: str
    label: str | None = None
    type: str
    required: bool = False
    options: list[str] | None = None
    help_text: str | None = None


class SiteTypeInfo(_MarvinModel):
    """One kind of thing this site lets a person keep: what to call it, where it lives and what it holds, so a site can build its pages
    from what the workspace's packages provide instead of assuming it."""

    slug: str
    name: str
    route: str
    title: str | None = None
    intro: str | None = None
    empty_text: str | None = None
    icon: str | None = None
    order: int = 100
    takes_files: bool = False
    fields: list[SiteTypeField]


class UsageLine(_MarvinModel):
    account_id: UUID4
    email: str | None = None
    runs: int
    tokens: int
    cost_usd: float
    unpriced_runs: int
    cap_usd: float | None = None
    over_cap: bool


class UsageReport(_MarvinModel):
    month: str
    cap_usd: float | None = None
    total_cost_usd: float
    total_runs: int
    people: list[UsageLine]
