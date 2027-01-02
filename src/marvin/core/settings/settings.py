"""
This module defines the main application settings for Marvin.

It includes the Pydantic model for application settings (`AppSettings`), plus helper
classes and functions for managing features, schedules, and sensitive data.

Settings are loaded from environment variables and .env files.
"""

import logging
import os
import secrets
from collections import OrderedDict
from pathlib import Path
from typing import Annotated, NamedTuple
from urllib.parse import urlparse

from dotenv import dotenv_values
from pydantic import PlainSerializer, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .db_providers import SQLITE, AbstractDBProvider, db_provider_factory, engine_is_explicit, resolve_engine
from .theme import Theme


class FeatureDetails(NamedTuple):
    """
    Represents the details of an application feature, including its status.

    Attributes:
        enabled (bool): Indicates if the feature is enabled or not.
        description (str | None): A short description explaining why the
                                 feature might be disabled or its current state.
    """

    enabled: bool
    """Indicates if the feature is enabled or not"""
    description: str | None
    """Short description describing why the feature is not ready"""

    def __str__(self) -> str:
        """Returns a string representation of the feature's status."""
        s = f"Enabled: {self.enabled}"
        if not self.enabled and self.description:
            s += f"\nReason: {self.description}"
        return s


MaskedNoneString = Annotated[
    str | None,
    PlainSerializer(lambda x: None if x is None else "*****", return_type=str | None),
]
"""
A Pydantic annotation for strings that should be masked (e.g., passwords)
when serialized, and also handles None values gracefully.
"""


def determine_secrets(data_dir: Path, production: bool) -> str:
    """
    Determines or generates the application's secret key.

    In non-production environments, a fixed test key is used.
    In production, it attempts to read the secret from a '.secret' file in the
    data directory. If the file doesn't exist, a new secret is generated and
    saved to the file.

    Args:
        data_dir (Path): The application's data directory.
        production (bool): Flag indicating if the application is in production mode.

    Returns:
        str: The application's secret key.
    """
    if not production:
        return "ssh-secret-test-key"  # Fixed secret for non-production

    secrets_file = data_dir.joinpath(".secret")
    if secrets_file.is_file():
        with open(secrets_file) as f:
            return f.read()
    else:
        data_dir.mkdir(parents=True, exist_ok=True)
        with open(secrets_file, "w") as f:
            new_secret = secrets.token_hex(32)
            f.write(new_secret)
        return new_secret


def guard_existing_install(data_dir: Path, db_path: Path) -> None:
    """Refuse to start an existing install on a brand-new SQLite database.

    An install that has run before has a `.secret` in its data directory. If the engine was left to the auto
    rule, resolved to SQLite, and there is no database file, the install lost its database configuration (a
    missing `DB_ENGINE` / `POSTGRES_*`): starting would quietly create an empty database next to the old
    secrets and look like data loss.

    Raises:
        RuntimeError: `.secret` exists, `db_path` does not.
    """
    if data_dir.joinpath(".secret").is_file() and not db_path.exists():
        raise RuntimeError(
            f"{data_dir} holds a .secret from an earlier run but no database ({db_path}), and DB_ENGINE is not set "
            "and no POSTGRES_SERVER / POSTGRES_URL_OVERRIDE is configured, so Marvin would start on an empty SQLite "
            "database. If this install uses Postgres, restore its DB_ENGINE / POSTGRES_* settings. If it uses SQLite, "
            "restore the database file or set DB_SQLITE_PATH. To start fresh on SQLite, remove the .secret too "
            "(stored secrets encrypted with it become unreadable)."
        )


ENVIRONMENT_LABEL_MAX_LENGTH = 12
"""Longest ``ENVIRONMENT_LABEL`` kept; longer values are truncated so the badge stays small."""


class AppSettings(BaseSettings):
    """
    Main application settings.

    This class defines all configuration parameters for the Marvin application,
    loaded from environment variables and .env files. It uses Pydantic for
    data validation and management.
    """

    theme: Theme = Theme()
    """The application theme settings."""

    PRODUCTION: bool = False
    """Flag indicating if the application is running in production mode."""

    IS_DEMO: bool = False

    ENVIRONMENT_LABEL: str = ""
    """Short tag naming a non-production instance (e.g. ``DEV``, ``STAGING``). When set, the UI shows
    it as a badge in the app/admin headers and on the login page, and prefixes page titles with
    ``[LABEL]``. Stripped, upper-cased and capped at 12 characters. Empty (the default) shows nothing.
    Independent of ``PRODUCTION`` (container runtime mode) and ``IS_DEMO`` (public demo mode)."""

    @field_validator("ENVIRONMENT_LABEL", mode="before")
    @classmethod
    def _normalize_environment_label(cls, v: object) -> str:
        return str(v or "").strip().upper()[:ENVIRONMENT_LABEL_MAX_LENGTH]

    BASE_URL: str = "http://localhost:8080"
    """trailing slashes are trimmed (ex. `http://localhost:8080/` becomes ``http://localhost:8080`)"""

    FRONTEND_URL: str = "http://localhost:4322"
    """URL of the frontend app. Used for OIDC callback redirects in dev. In production same-origin deployments, set to BASE_URL."""

    PUBLIC_API_URL: str = ""
    """The API's public address (e.g. ``https://api.example.com``; the chart's ``config.publicApiUrl``). The remote MCP
    server's OAuth issuer is this, and its resource is this plus ``/mcp``. Empty: in PRODUCTION remote MCP stays off;
    in development the issuer is taken from each request. Trailing slashes are trimmed."""

    CORS_ORIGINS: str = ""
    """Comma-separated list of browser origins allowed to call the API in PRODUCTION
    (e.g. ``https://marvin.example.com``). Required for SPLIT deployments where the UI
    and API are served from different hosts and the browser calls the API cross-origin.
    Leave empty for same-origin/combined deployments — no CORS middleware is added.
    In non-production, all localhost origins are allowed automatically and this is ignored."""

    TRUSTED_PROXIES: str = ""
    """Comma-separated proxies whose ``X-Forwarded-For`` the API believes: IPs, CIDR ranges, and the word ``cloudflare`` for
    Cloudflare's published ranges (e.g. ``10.128.0.0/14,cloudflare``). A request's client IP is read from that header only when
    the connection comes from one of these, and then from its right-hand end, skipping other trusted hops. Empty: only
    loopback is trusted, so a caller cannot choose the address that rate limits and spam checks see."""

    SCHEDULER_ENABLED: bool = True
    """
    Whether this process runs the scheduler at all.

    Leadership is elected against the database, so leaving this on across every replica is safe —
    exactly one of them runs each tick. Turn it off to keep a process out of the election
    entirely, which is what you want when the scheduler runs as its own single-replica deployment
    and the API pods should only serve requests.
    """

    SCHEDULER_INTERVAL_SECONDS: int = 60
    """
    How often the scheduler runs its frequent tick — the loop that delivers webhooks, fires due
    scheduled tasks, and renews the leadership lease. Lower = snappier task delivery and lease
    renewal at more database load; higher = the reverse. Also the cadence at which a due scheduled
    task can fire, so tasks may run up to one interval late.
    """

    SCHEDULER_LEASE_TTL_SECONDS: int = 150
    """
    How long the scheduler leadership lease lasts before it must be renewed.

    The leader renews it from the frequent tick (SCHEDULER_INTERVAL_SECONDS), so this must outlast
    the gap between renews or leadership flaps between replicas. It is validated to be at least
    twice the interval — enough to survive one fully missed renew. Longer = a dead leader is
    replaced more slowly; shorter = faster failover but less headroom.
    """

    @field_validator("SCHEDULER_INTERVAL_SECONDS")
    @classmethod
    def _validate_scheduler_interval(cls, v: int) -> int:
        # A sanity floor so a misconfiguration can't hammer the database every second.
        if v < 10:
            raise ValueError("SCHEDULER_INTERVAL_SECONDS must be >= 10")
        return v

    @model_validator(mode="after")
    def _validate_scheduler_lease(self) -> "AppSettings":
        # The lease is renewed once per interval; to survive a single missed renew it must last at
        # least two intervals. Below that, a normal renew delay drops the lease and flaps leadership.
        floor = self.SCHEDULER_INTERVAL_SECONDS * 2
        if self.SCHEDULER_LEASE_TTL_SECONDS < floor:
            raise ValueError(
                f"SCHEDULER_LEASE_TTL_SECONDS ({self.SCHEDULER_LEASE_TTL_SECONDS}) must be >= 2x "
                f"SCHEDULER_INTERVAL_SECONDS ({self.SCHEDULER_INTERVAL_SECONDS}) = {floor}, or leadership flaps"
            )
        return self

    INTEGRATION_HTTP_MAX_BYTES: int = 5_000_000
    """
    The largest response an integration provider may download through Marvin's HTTP client, in
    bytes. A bigger response is refused (the provider sees an error). Bounds memory per call; raise
    it for providers that move files — e.g. Square uploads an item's picture, up to 15 MB.
    """

    @field_validator("INTEGRATION_HTTP_MAX_BYTES")
    @classmethod
    def _validate_integration_http_max_bytes(cls, v: int) -> int:
        if v < 1:
            raise ValueError("INTEGRATION_HTTP_MAX_BYTES must be >= 1")
        return v

    MCP_TOOL_TIMEOUT_SECONDS: float = 45.0
    """
    How long the assistant waits for one tool call on a workspace's external MCP server, in seconds.
    A call that runs longer is reported to the model as an error. Some servers are slow — a vault
    search can take 20 s — but every call holds the chat request open, so keep it well under the
    proxy's request timeout.
    """

    MCP_TOOL_RESULT_MAX_CHARS: int = 20_000
    """
    The most text from one external MCP tool call the assistant sees; longer results are cut, with a
    note asking the model to narrow the call. A broad vault search can return 400 KB, which would
    cost ~100k tokens a call or overflow the model's context.
    """

    @field_validator("MCP_TOOL_TIMEOUT_SECONDS", "MCP_TOOL_RESULT_MAX_CHARS")
    @classmethod
    def _validate_mcp_limits(cls, v, info):
        if v <= 0:
            raise ValueError(f"{info.field_name} must be > 0")
        return v

    SITE_REBUILD_QUIET_SECONDS: int = 60
    """
    How long rebuild requests must stop arriving before a workspace's queued site rebuild is sent.

    `request_site_rebuild` (usually from a workflow) only queues a rebuild; the scheduler tick sends
    one per workspace once requests go quiet, so a bulk edit costs one static-site build. Lower =
    a single change starts building sooner; higher = longer bursts still collapse into one build.
    Checked on the scheduler tick, so the real delay is this plus up to SCHEDULER_INTERVAL_SECONDS.
    """

    SITE_REBUILD_MAX_WAIT_SECONDS: int = 600
    """
    The longest a queued site rebuild waits for requests to go quiet. A steady stream (requests
    closer together than SITE_REBUILD_QUIET_SECONDS) still gets a build at least this often.
    Validated to be >= SITE_REBUILD_QUIET_SECONDS.
    """

    @model_validator(mode="after")
    def _validate_site_rebuild_waits(self) -> "AppSettings":
        if self.SITE_REBUILD_QUIET_SECONDS < 0:
            raise ValueError("SITE_REBUILD_QUIET_SECONDS must be >= 0")
        if self.SITE_REBUILD_MAX_WAIT_SECONDS < self.SITE_REBUILD_QUIET_SECONDS:
            raise ValueError(
                f"SITE_REBUILD_MAX_WAIT_SECONDS ({self.SITE_REBUILD_MAX_WAIT_SECONDS}) must be >= "
                f"SITE_REBUILD_QUIET_SECONDS ({self.SITE_REBUILD_QUIET_SECONDS})"
            )
        return self

    FRONTEND_PORT: int | None = None
    """
    Port the frontend server binds to on startup.

    Left unset it is derived from FRONTEND_URL, so that URL is the single knob: change the port
    there and the server actually listens on it. Set this explicitly only when the bind port has
    to differ from the advertised one — behind a proxy that terminates on 443 and forwards to a
    high port, for example, where FRONTEND_URL names the public address rather than the socket.
    """

    API_DOCS: bool = True

    SECRET: str

    ENV_SECRETS: OrderedDict | None = None

    API_PORT: int = 8080

    GRACEFUL_SHUTDOWN_TIMEOUT_SECONDS: int | None = None
    """
    On SIGTERM the server stops accepting connections and waits this long for in-flight requests —
    an agent run is one synchronous request that can take minutes — before cancelling them and
    running shutdown. Unset waits indefinitely (until the orchestrator's SIGKILL). Under Kubernetes
    keep it a little below the pod's terminationGracePeriodSeconds so shutdown still gets to run;
    the Helm chart derives it from that value.
    """

    AI_INTERRUPTED_RUN_SWEEP_DELAY_SECONDS: int = 0
    """
    How long after startup to mark AI runs left `running` by a previous process as failed
    (services/ai/interrupted_runs.py). 0 sweeps at startup. Under a rolling update the old pod is
    still draining its runs when the new one starts, so the sweep must wait until the old pod is
    surely gone — the Helm chart sets terminationGracePeriodSeconds plus a margin.
    """

    AI_PARKED_RUN_TTL_HOURS: int = 168
    """
    How long an agent run waiting for the user's approval stays decidable (default 7 days). Older parks
    are ended by the hourly sweep (services/ai/parked_runs.py): pending calls denied, the execution
    failed "expired", an approval_rejected event with reason "expired". 0 keeps parks forever.
    """

    AI_AGENT_MAX_STEPS: int = 6
    """
    Tool calls an agent run may make before it must answer (Ask, the bubble). A request may ask for more, up to
    AI_AGENT_MAX_STEPS_CAP. Each step is a model call, so this bounds a run's cost.
    """

    AI_AGENT_MAX_STEPS_CAP: int = 12
    """The most steps any agent run may take, whatever it asks for."""

    AI_HANDOFF_MAX_DEPTH: int = 1
    """
    How deep agent hand-offs may nest: 1 lets Marvin hand off to a specialist that cannot hand off
    further; 2 lets that specialist hand off once more, and so on. An agent already in the chain is
    never handed to again. Each level runs inside the request of the level above it.
    """

    # JWT token lifetime in hours
    # Security vs. UX trade-off considerations:
    #   - Shorter lifetime (1-8 hours): More secure, users must re-login more often
    #   - Longer lifetime (24-48 hours): Better UX, higher risk if token is compromised
    #   - Consider implementing refresh tokens for long-lived sessions with short access tokens
    # Current: 48 hours provides balance for internal tools, but evaluate based on:
    #   - Sensitivity of data accessed
    #   - User authentication patterns
    #   - Compliance requirements (SOC2, HIPAA, etc.)
    TOKEN_TIME: int = 48

    AUTO_MIGRATE: bool = True
    """Apply pending Alembic migrations automatically at startup.

    Set to false in development to get a review gate: the dev server reloads on file changes and
    runs migrations at startup, so a freshly generated revision otherwise reaches the database
    before anyone has read it. When off, startup logs which revisions are pending and leaves the
    schema alone — apply them yourself with `task py:migrate:apply`.
    Leave true for deployments, where migrating on boot is the desired behaviour."""

    LOG_CONFIG_OVERRIDE: Path | None = None
    """ path to custom logging configuration file"""

    LOG_LEVEL: str = "info"
    """ corresponds to standard Python Log levels """

    BACKUP_RUNNER: str = ""
    """ how the `run_backup_target` scheduled task starts a backup (services/backup_runner.py): "kubernetes"
    (a Job from the target's CronJob; the chart sets it with backup.scheduledTasks.enabled), "process" (a child
    of the backend, for installs without Kubernetes), or "" (off: the task refuses to run). """

    BACKUP_TARGETS: str = ""
    """ the targets `run_backup_target` may start: `name` or `name:type`, comma separated (type defaults to
    the name). The chart fills it from backup.targets. """

    BACKUP_CRONJOB_PREFIX: str = ""
    """ kubernetes runner: a target's CronJob is this + its name (the chart's `<fullname>-backup-`). """

    WORKFLOW_RUN_RETENTION_DAYS: int = 90
    """ how long a finished workflow run (and its steps) is kept; the prune_workflow_runs task deletes older ones.
    A run still running or waiting is never deleted. 0 disables pruning (keep forever). Overridable per-task. """

    EVENT_LOG_RETENTION_DAYS: int = 90
    """ default retention for the event_log audit trail; the prune_event_logs task deletes
    rows older than this. 0 disables pruning (keep forever). Overridable per-task. """

    AI_EXECUTION_RETENTION_DAYS: int = 90
    """ default retention for ai_executions; the prune_ai_executions task deletes rows older
    than this. A workspace's logging_config.retention_days overrides it. 0 disables. """

    _logger: logging.Logger | None = None

    GITHUB_VERSION_URL: str = "https://api.github.com/repos/InnerOpen/marvin/tags"

    DOCS_BASE_URL: str = "https://inneropen.github.io/marvin/"
    """Where the user manual is published. The docs tools (search_docs / read_doc) read the manual
    bundled with this install and link each hit to this site. Not the API docs (see DOCS_URL)."""

    GIT_COMMIT_HASH: str = "unknown"

    ALLOW_SIGNUP: bool = False

    DATA_DIR: Path | None = None
    """Root directory for application data (database, assets, seeds, etc.)"""

    SEED_ON_STARTUP: bool = False
    """Import workspace bundles from {DATA_DIR}/seeds on startup even in production.

    Off by default: outside production the seed directory is always imported, but a production
    instance ignores it so a stray bundle in the data volume can't silently import a workspace.
    Load bundles there through the admin backup/import endpoints, or set this to opt back in."""

    @property
    def logger(self) -> logging.Logger:
        """
        Provides a logger instance for the application.

        Initializes the root logger if it hasn't been already.

        Returns:
            logging.Logger: The application logger.
        """
        if self._logger is None:
            from marvin.core.root_logger import get_logger

            self._logger = get_logger()

        return self._logger

        # ===============================================

    # Security Configuration

    SECURITY_MAX_LOGIN_ATTEMPTS: int = 5
    "failed sign-ins on one account name before it is refused for SECURITY_LOGIN_LOCKOUT_MINUTES (services/security/login_throttle.py)"

    SECURITY_LOGIN_LOCKOUT_MINUTES: int = 15
    "how long an account name is refused after SECURITY_MAX_LOGIN_ATTEMPTS failures"

    SECURITY_LOGIN_LONG_LOCKOUT_MINUTES: int = 60
    "how long from twice SECURITY_MAX_LOGIN_ATTEMPTS failures on: the refusal grows while the guessing goes on"

    SECURITY_LOGIN_IP_MAX_FAILURES: int = 20
    "failed sign-ins from one client IP, across any account names, before that IP is refused the same way"

    SECURITY_LOGIN_FAILURE_WINDOW_HOURS: int = 24
    "failures are counted over this long; a successful sign-in clears its account's count"

    SECURITY_PASSWORD_RESET_MAX_PER_HOUR: int = 3
    "password-reset emails one address can be sent per hour (more are dropped silently: no email bombing)"

    SECURITY_PASSWORD_RESET_IP_MAX_PER_HOUR: int = 10
    "password-reset requests one client IP can make per hour"

    SECURITY_PASSWORD_RESET_TOKEN_MINUTES: int = 60
    "how long an emailed password-reset link works; after that it is refused and deleted (a new request replaces it)"

    SECURITY_PASSWORD_MIN_LENGTH: int = 8
    "the shortest password accepted wherever one is set: registration, a reset, a change"

    SECURITY_USER_LOCKOUT_TIME: int = 24
    "time in hours; only for a lock set before sign-in throttling (users.locked_at), which nothing sets now"

    # Site users (sign-in for the people who use a workspace's website) — each is a default an admin can override (Admin → Site Settings → Site users)
    SITE_USERS_ENABLED: bool = False
    """Let workspaces turn on sign-in for their website. Off: nothing of it runs (the sites' routes and the hosted sign-in pages answer as if it
    did not exist) and a workspace is not even offered the switch."""

    SITE_USERS_HOSTED_PAGES: bool = True
    "serve the sign-in pages Marvin hosts at /site/{workspace}/... (a site's own server can still use the API without them)"

    SITE_USERS_SESSION_HOURS: int = 168
    "how long one site sign-in lasts before the person signs in again"

    SITE_USERS_SESSION_MAX_DAYS: int = 30
    "the longest a site sign-in can be kept alive by refreshing it"

    SITE_USERS_INVITE_HOURS: int = 168
    "how long an invitation to a site works"

    SITE_USERS_HANDOFF_SECONDS: int = 60
    "how long the one-time code that hands a hosted sign-in to a site's own server works"

    SITE_USERS_MAX_RECORDS_PER_TYPE: int = 10000
    "the most records of one kind one person may keep, whatever a package asks for"

    SITE_USERS_MAX_STORAGE_MB: int = 10240
    "the most file space one person may use per kind of record, whatever a package asks for"

    SITE_USERS_MAX_FILE_MB: int = 100
    "the largest single file one person may upload, whatever a package asks for"

    # Remote MCP server (OAuth sign-in) — each is a default an admin can override (Admin → Site Settings → Remote MCP)
    MCP_REMOTE_ENABLED: bool = False
    """Serve the remote MCP server with OAuth sign-in (/mcp, /oauth/*, /.well-known/oauth-*). Off: those answer 404."""

    MCP_ACCESS_TOKEN_MINUTES: int = 60
    "how long a remote MCP access token works"

    MCP_REFRESH_TOKEN_DAYS: int = 30
    "how long an unused remote MCP refresh token works; each use replaces it with a new one"

    MCP_GRANT_MAX_DAYS: int = 180
    "the longest a remote MCP connection lasts before its user must sign in again, however often it is used"

    # Token Security Settings
    SECURITY_TOKEN_PREFIX_USER: str = "marvin_tk_"
    """Prefix for user API tokens (Personal Access Tokens). Default: marvin_tk_"""

    SECURITY_TOKEN_PREFIX_CLIENT: str = "marvin_sk_"
    """Prefix for API client secret keys. Default: marvin_sk_"""

    SECURITY_TOKEN_RANDOM_BYTES: int = 32
    """Number of random bytes for token generation (32 bytes = 43 chars base64url). Default: 32"""

    SECURITY_BCRYPT_ROUNDS: int = 12
    """Bcrypt cost factor (work factor). Higher = more secure but slower. Range: 4-31. Default: 12"""

    SECURITY_TOKEN_VERIFY_CACHE_TTL: int = 300
    """Seconds an API token that bcrypt has confirmed is remembered, so later requests skip the bcrypt check.
    0 switches the cache off (every request does the bcrypt check); negative values count as 0. Default: 300"""

    SECURITY_TOKEN_VERIFY_CACHE_SIZE: int = 1000
    """Most API tokens remembered at once (least recently used goes first). Minimum 1. Default: 1000"""

    # ===============================================
    # Authentication Configuration

    AUTH_COOKIE_NAME: str = "marvin.access_token"
    """Name of the authentication cookie. Default: marvin.access_token"""

    # ===============================================
    # Publishing API Configuration

    PUBLISHING_DEFAULT_STATUS: str = "published"
    """Default entry status filter for publishing API. Default: published"""

    PUBLISHING_DEFAULT_PAGE_SIZE: int = 20
    """Default number of entries per page in publishing API. Default: 20"""

    PUBLISHING_MAX_PAGE_SIZE: int = 100
    """Maximum number of entries per page in publishing API. Default: 100"""

    PUBLISHING_MAX_EXPANDED_ENTRIES: int = 500
    """Most entries an unpaginated publishing endpoint (a collection, a resource's entries) returns in the
    full single-read shape for ``?expand=full``. A larger set comes back as plain list items, as from a
    server without ``expand``, and clients fall back to per-entry reads. Default: 500"""

    PUBLISHING_UNKNOWN_ENTRY_TYPE: str = "unknown"
    """Fallback value when entry type is missing. Default: unknown"""

    MEDIA_RENDER_BROWSER: str | None = None
    """The headless Chromium a workflow's render step screenshots its HTML with (`chromium-headless-shell`).
    Unset: found on PATH (the image installs Debian's at /usr/bin/chromium-headless-shell), else in a local
    Playwright cache. No browser: render steps fail saying so; nothing else needs it. Default: unset"""

    MEDIA_RENDER_TIMEOUT_SECONDS: int = 30
    """How long one render may take before the step fails. Default: 30"""

    MEDIA_PDF_TIMEOUT_SECONDS: int = 60
    """How long reading or rendering one PDF may take (in its own process, services/ai/media/pdf_worker.py) before the
    step — or Ask's file read — fails. Default: 60"""

    MEDIA_EMBEDS_FETCH_ENABLED: bool = True
    """Ask media providers' oEmbed endpoints (YouTube, Vimeo, Spotify, …) for a pasted link's title and
    thumbnail, and for the player id of links that don't carry one (Simplecast episodes, short links).
    Off: players are built from the link alone and links that need a lookup show as link cards.
    The test suite turns it off so no test reaches the network. Default: true"""

    # ===============================================
    # Storage Configuration

    STORAGE_PROVIDER: str = "local"
    """Storage provider to use: 'local' or 's3'. Default: local"""

    STORAGE_LOCAL_ROOT: Path | None = None
    """Root directory for local file storage. Defaults to {DATA_DIR}/assets"""

    STORAGE_LOCAL_PUBLIC_URL: str = "/assets"
    """Base URL for accessing local files. Default: /assets"""

    STORAGE_LOCAL_PUBLIC_BASE_URL: str | None = None
    """Absolute public base URL for local assets — set when the site is served from a different
    origin than the API (a CDN, a tunnel host, or a decoupled static frontend), e.g.
    https://api.example.com/assets. When set, asset URLs are fully-qualified with this base; files
    are still mounted at STORAGE_LOCAL_PUBLIC_URL (which must stay a "/"-rooted path — it is the
    mount path). Unset (default) keeps the relative path for same-origin serving. Mirrors
    STORAGE_REMOTE_PUBLIC_URL for the local provider."""

    STORAGE_S3_ENDPOINT: str | None = None
    """S3-compatible endpoint URL (for R2, MinIO, etc). Optional for AWS S3."""

    STORAGE_S3_BUCKET: str | None = None
    """S3 bucket name. Required when STORAGE_PROVIDER=s3"""

    STORAGE_S3_REGION: str = "auto"
    """S3 region. Use 'auto' for Cloudflare R2. Default: auto"""

    STORAGE_S3_ACCESS_KEY: str | None = None
    """S3 access key ID. Required when STORAGE_PROVIDER=s3"""

    STORAGE_S3_SECRET_KEY: MaskedNoneString | None = None
    """S3 secret access key. Required when STORAGE_PROVIDER=s3. Masked in output."""

    STORAGE_REMOTE_PUBLIC_URL: str | None = None
    """Public base URL for remote storage assets (CDN, custom domain, etc). Works with S3, R2, MinIO, Spaces, etc. Optional."""

    STORAGE_ALLOW_WORKSPACE_STORAGE: bool = False
    """Whether workspaces may keep their assets in their own bucket ("bring your own storage"), until a platform admin
    decides otherwise (platform setting `workspace_storage`). Off by default."""

    # ===============================================
    # Secrets Backend Configuration

    SECRET_BACKEND: str = "database"
    """Secret storage backend: 'database' | 'disk' | 'env' | 'vault' | 'bitwarden'. Default: database"""

    @field_validator("SECRET_BACKEND", mode="before")
    @classmethod
    def known_secret_backend(cls, v: str | None) -> str:
        """One spelling for every reader, and a mistyped name stops the start instead of storing secrets elsewhere."""
        name = str(v or "").strip().lower() or "database"
        known = ("database", "disk", "env", "vault", "bitwarden")
        if name not in known:
            raise ValueError(f"SECRET_BACKEND={v!r}: use one of {', '.join(known)}")
        return name

    SECRETS_DIR: Path | None = None
    """Directory for disk backend secret files. Defaults to {DATA_DIR}/secrets/"""

    # HashiCorp Vault
    VAULT_ADDR: str | None = None
    """Vault server URL. Required for vault backend. e.g. http://127.0.0.1:8200"""

    VAULT_TOKEN: MaskedNoneString | None = None
    """Vault authentication token. Required for vault backend. Masked in output."""

    VAULT_MOUNT: str = "secret"
    """Vault KV v2 mount path. Default: secret"""

    VAULT_PATH_PREFIX: str = "marvin"
    """Path prefix within the Vault mount. Default: marvin"""

    # Bitwarden Secrets Manager
    BITWARDEN_ACCESS_TOKEN: MaskedNoneString | None = None
    """Bitwarden machine account access token. Required for bitwarden backend. Masked in output."""

    BITWARDEN_PROJECT_ID: str | None = None
    """Bitwarden Secrets Manager project UUID to scope secrets to."""

    BITWARDEN_API_URL: str | None = None
    """Bitwarden API URL. Only needed for self-hosted instances."""

    BITWARDEN_IDENTITY_URL: str | None = None
    """Bitwarden Identity URL. Only needed for self-hosted instances."""

    # Asset Upload Configuration

    ASSET_MAX_FILE_SIZE: int = 100 * 1024 * 1024
    """Maximum file size for asset uploads in bytes. Default: 100MB"""

    ASSET_ALLOWED_MIME_TYPES: list[str] | None = None
    """List of allowed MIME types for uploads. None = allow all. Default: None"""

    # ===============================================
    # Testing Config

    TESTING: bool = False

    model_config = SettingsConfigDict(arbitrary_types_allowed=True, extra="allow")

    def public_dump(self, **kwargs) -> dict:
        """The settings that may be logged or served: no secrets, no raw connection fields (`DB_PROVIDER`'s
        `POSTGRES_URL_OVERRIDE` is a plain string with the password), and none of the undeclared keys `extra="allow"`
        picks up from `.env`, which nothing here knows to mask."""
        hidden = {"theme", "SECRET", "ENV_SECRETS", "DB_PROVIDER", "_logger", *(self.model_extra or {})}
        return self.model_dump(exclude=hidden, **kwargs)

    @field_validator("BASE_URL", "FRONTEND_URL", "PUBLIC_API_URL")
    @classmethod
    def remove_trailing_slash(cls, v: str) -> str:
        """Pydantic validator to remove trailing slashes from URL settings."""
        if v and v[-1] == "/":
            return v[:-1]

        return v

    @model_validator(mode="after")
    def derive_frontend_port(self) -> "AppSettings":
        """Fill FRONTEND_PORT from FRONTEND_URL when it was not set explicitly.

        FRONTEND_URL advertised a port that nothing bound to, so changing it moved the OIDC
        redirect target while the server kept listening where it always had. Deriving the bind
        port from it makes the one setting mean what it says.
        """
        if self.FRONTEND_PORT is not None:
            return self

        parsed = urlparse(self.FRONTEND_URL)
        if parsed.port is not None:
            self.FRONTEND_PORT = parsed.port
        elif parsed.scheme == "https":
            self.FRONTEND_PORT = 443
        elif parsed.scheme == "http":
            self.FRONTEND_PORT = 80
        else:
            # Unparseable or scheme-less: keep the historical dev default rather than guess.
            self.FRONTEND_PORT = 4322

        return self

    @property
    def DOCS_URL(self) -> str | None:
        """URL for the FastAPI documentation (Swagger UI). Disabled if API_DOCS is False."""
        return "/docs" if self.API_DOCS else None

    @property
    def REDOC_URL(self) -> str | None:
        """URL for the ReDoc documentation. Disabled if API_DOCS is False."""
        return "/redoc" if self.API_DOCS else None

    # ===============================================
    # Database Config

    DB_ENGINE: str = ""
    """The database engine, 'sqlite' or 'postgres'. Unset means auto: Postgres when `POSTGRES_SERVER` or
    `POSTGRES_URL_OVERRIDE` is set, else SQLite (see `db_providers.resolve_engine`). `app_settings_constructor`
    replaces the empty default with the resolved engine, so every reader sees one of the two names."""

    DB_SQLITE_PATH: Path | None = None
    """The SQLite database file. Unset, it is `marvin.db` in `DATA_DIR`."""

    DB_SQLITE_WAL_MODE: bool = True
    """Enable WAL journal mode for SQLite (allows concurrent reads during writes)."""

    DB_SQLITE_BUSY_TIMEOUT_MS: int = 30000
    """How long (ms) SQLite waits for another connection's write lock before failing with "database is locked"."""

    DB_SQLITE_WRITE_WARN_SECONDS: float = 5.0
    """Warn when a SQLite write transaction stays open this long (it blocks every other writer); 0 turns it off."""

    DB_POOL_SIZE: int = 10
    """SQLAlchemy connection pool size (number of persistent connections). The most one process holds is this plus `DB_MAX_OVERFLOW`:
    keep that times the number of processes (API pods, the scheduler, a rolling update's extra pod) under the database's `max_connections`."""

    DB_MAX_OVERFLOW: int = 20
    """Maximum number of connections above pool_size allowed before blocking."""

    DB_POOL_TIMEOUT: int = 30
    """Seconds a request waits for a free connection before it fails with a pool timeout."""

    DB_IDLE_IN_TRANSACTION_TIMEOUT_SECONDS: int = 600
    """PostgreSQL only: the server ends a connection that sits idle inside an open transaction this long, so a session that was
    held across a slow call can never starve the pool for good. 0 turns it off. Generous on purpose: a workflow step holds its
    session while it waits on an image or AI provider (an image edit can take minutes). Tighten it (60) once nothing does that."""

    DB_PROVIDER: AbstractDBProvider | None = None
    """The database provider instance, configured by `app_settings_constructor`."""

    @property
    def DB_URL(self) -> str | None:
        """The full database connection URL. Returns None if DB_PROVIDER is not set."""
        return self.DB_PROVIDER.db_url if self.DB_PROVIDER else None

    @property
    def DB_URL_PUBLIC(self) -> str | None:
        """A public version of the database URL (credentials masked). Returns None if DB_PROVIDER is not set."""
        return self.DB_PROVIDER.db_url_public if self.DB_PROVIDER else None

    DEFAULT_EMAIL: str = "changeme@example.com"
    """Default email for the initial admin user, if created."""

    DEFAULT_PASSWORD: MaskedNoneString = None
    """
    Default password for the initial admin user, if created.

    Security: This is generated randomly at runtime rather than hardcoded.
    Set via environment variable DEFAULT_PASSWORD, or auto-generated if not set.
    A generated password is logged during database seeding for admin access; one you set is not.
    Masked when serialized, so a settings dump (the startup-info endpoints) never carries it.
    """

    _default_password_generated: bool = False

    @property
    def default_password_for_log(self) -> str:
        """The initial password as the seeding log may show it: only one Marvin generated, which is nowhere else."""
        return self.DEFAULT_PASSWORD if self._default_password_generated else "(the DEFAULT_PASSWORD you set)"

    def model_post_init(self, __context) -> None:
        """Generate default password if not provided via environment."""
        if not self.DEFAULT_PASSWORD:
            self.DEFAULT_PASSWORD = secrets.token_urlsafe(16)
            self._default_password_generated = True

    _DEFAULT_INTEGRATION_ID: str = "generic"
    """# Default identifier for integrations if not specified when creating an API token."""

    # ===============================================
    # Email Configuration

    EMAIL_TEMPLATE: str = "branded.html"
    """HTML wrapper template filename. Options bundled: branded.html, default.html. Its name, footer and colour come from
    the email branding (services/email/branding.py). Set via EMAIL_TEMPLATE env var; a file of that name in the data
    templates dir replaces the bundled one, for every email."""
    SMTP_HOST: str | None = None
    """SMTP server hostname or IP address."""
    SMTP_PORT: str | None = "587"
    """SMTP server port."""
    SMTP_FROM_NAME: str | None = "Marvin"
    """The name to display in the 'From' field of emails."""
    SMTP_FROM_EMAIL: str | None = None
    """The email address to use in the 'From' field of emails."""
    SMTP_USER: MaskedNoneString = None
    """SMTP username for authentication (masked in logs/output)."""
    SMTP_PASSWORD: MaskedNoneString = None
    """SMTP password for authentication (masked in logs/output)."""
    SMTP_AUTH_STRATEGY: str | None = "TLS"
    """SMTP authentication strategy. Options: 'TLS', 'SSL', 'NONE'."""

    @property
    def SMTP_ENABLED(self) -> bool:
        """Indicates if SMTP is configured and enabled."""
        return self.SMTP_FEATURE.enabled

    @property
    def SMTP_FEATURE(self) -> FeatureDetails:
        """Details about the SMTP feature status, including validation."""
        return AppSettings.validate_smtp(
            self.SMTP_HOST,
            self.SMTP_PORT,
            self.SMTP_FROM_NAME,
            self.SMTP_FROM_EMAIL,
            self.SMTP_AUTH_STRATEGY,
            self.SMTP_USER,
            self.SMTP_PASSWORD,
        )

    @staticmethod
    def validate_smtp(
        host: str | None = None,
        port: str | None = None,
        from_name: str | None = None,
        from_email: str | None = None,
        strategy: str | None = None,
        user: str | None = None,
        password: str | None = None,
    ) -> FeatureDetails:
        """
        Validates that all necessary SMTP settings are provided.

        Args:
            host: SMTP host.
            port: SMTP port.
            from_name: SMTP from name.
            from_email: SMTP from email.
            strategy: SMTP authentication strategy.
            user: SMTP username.
            password: SMTP password.

        Returns:
            FeatureDetails: An object indicating if SMTP is enabled and a
                            description of any missing settings.
        """
        description = None
        required = {
            "SMTP_HOST": host,
            "SMTP_PORT": port,
            "SMTP_FROM_NAME": from_name,
            "SMTP_FROM_EMAIL": from_email,
            "SMTP_AUTH_STRATEGY": strategy,
        }
        missing_values = [key for (key, value) in required.items() if value is None]
        if missing_values:
            description = f"Missing required values for {missing_values}"

        if strategy and strategy.upper() in {"TLS", "SSL"}:
            required["SMTP_USER"] = user
            required["SMTP_PASSWORD"] = password
            if not description:
                missing_values = [key for (key, value) in required.items() if value is None]
                description = f"Missing required values for {missing_values} because SMTP_AUTH_STRATEGY is not None"

        not_none = "" not in required.values() and None not in required.values()

        return FeatureDetails(enabled=not_none, description=description)

    # ===============================================
    # Web Push (VAPID)

    VAPID_PUBLIC_KEY: str | None = None
    """The VAPID public key (base64url, uncompressed P-256 point) browsers subscribe with. Generate a pair
    with ``python -m marvin.scripts.vapid``."""
    VAPID_PRIVATE_KEY: MaskedNoneString = None
    """The VAPID private key (base64url) push messages are signed with (masked in logs/output)."""
    VAPID_SUBJECT: str | None = None
    """Who push services contact about this server: ``mailto:ops@example.com`` or an https URL."""

    @property
    def WEB_PUSH_ENABLED(self) -> bool:
        """Web Push is on: all three VAPID settings are set (and the subject is a mailto: or https: URL)."""
        subject = (self.VAPID_SUBJECT or "").strip()
        return bool((self.VAPID_PUBLIC_KEY or "").strip() and (self.VAPID_PRIVATE_KEY or "").strip() and subject.startswith(("mailto:", "https://")))

    # ===============================================
    # LDAP Configuration

    LDAP_AUTH_ENABLED: bool = False
    LDAP_SERVER_URL: str | None = None
    LDAP_TLS_INSECURE: bool = False
    LDAP_TLS_CACERTFILE: str | None = None
    LDAP_ENABLE_STARTTLS: bool = False
    LDAP_BASE_DN: str | None = None
    LDAP_QUERY_BIND: str | None = None
    LDAP_QUERY_PASSWORD: MaskedNoneString = None
    LDAP_USER_FILTER: str | None = None
    LDAP_ADMIN_FILTER: str | None = None
    LDAP_ID_ATTRIBUTE: str = "uid"
    LDAP_MAIL_ATTRIBUTE: str = "mail"
    LDAP_NAME_ATTRIBUTE: str = "name"

    @property
    def LDAP_FEATURE(self) -> FeatureDetails:
        """Details about the LDAP feature status, including validation."""
        description = None if self.LDAP_AUTH_ENABLED else "LDAP_AUTH_ENABLED is false"
        required = {
            "LDAP_SERVER_URL": self.LDAP_SERVER_URL,
            "LDAP_BASE_DN": self.LDAP_BASE_DN,
            "LDAP_ID_ATTRIBUTE": self.LDAP_ID_ATTRIBUTE,
            "LDAP_MAIL_ATTRIBUTE": self.LDAP_MAIL_ATTRIBUTE,
            "LDAP_NAME_ATTRIBUTE": self.LDAP_NAME_ATTRIBUTE,
        }
        not_none = None not in required.values()
        if not not_none and not description:
            missing_values = [key for (key, value) in required.items() if value is None]
            description = f"Missing required values for {missing_values}"

        return FeatureDetails(
            enabled=self.LDAP_AUTH_ENABLED and not_none,
            description=description,
        )

    @property
    def LDAP_ENABLED(self) -> bool:
        """Indicates if LDAP authentication is configured and enabled."""
        return self.LDAP_FEATURE.enabled

    # ===============================================
    # OIDC Configuration
    OIDC_AUTH_ENABLED: bool = False
    """Flag to enable OpenID Connect (OIDC) authentication."""
    OIDC_CLIENT_ID: str | None = None
    """OIDC client ID."""
    OIDC_CLIENT_SECRET: MaskedNoneString = None
    """OIDC client secret (masked)."""
    OIDC_CONFIGURATION_URL: str | None = None
    """URL to the OIDC provider's configuration discovery document."""
    OIDC_SIGNUP_ENABLED: bool = True
    """Flag to allow new user sign-ups via OIDC."""
    OIDC_USER_GROUP: str | None = None
    """OIDC group claim value required for regular user access."""
    OIDC_ADMIN_GROUP: str | None = None
    """OIDC group claim value required for admin access."""
    OIDC_AUTO_REDIRECT: bool = False
    """Flag to automatically redirect to OIDC provider for login."""
    OIDC_PROVIDER_NAME: str = "OAuth"
    """Display name for the OIDC provider on the login page."""
    OIDC_REMEMBER_ME: bool = False
    """Flag to enable "remember me" functionality for OIDC logins."""
    OIDC_USER_CLAIM: str = "email"
    """The OIDC claim to use as the primary user identifier (e.g., 'email', 'sub')."""
    OIDC_NAME_CLAIM: str = "name"
    """The OIDC claim to use for the user's full name."""
    OIDC_GROUPS_CLAIM: str | None = "groups"
    """The OIDC claim containing the user's group memberships."""
    OIDC_SCOPES_OVERRIDE: str | None = None
    """Optional override for OIDC scopes (comma-separated)."""
    OIDC_TLS_CACERTFILE: str | None = None
    """Path to a CA certificate file for OIDC provider TLS validation."""

    @property
    def OIDC_REQUIRES_GROUP_CLAIM(self) -> bool:
        """Indicates if OIDC authentication requires group claim validation."""
        return self.OIDC_USER_GROUP is not None or self.OIDC_ADMIN_GROUP is not None

    @property
    def OIDC_FEATURE(self) -> FeatureDetails:
        """Details about the OIDC feature status, including validation."""
        description = None if self.OIDC_AUTH_ENABLED else "OIDC_AUTH_ENABLED is false"
        required = {
            "OIDC_CLIENT_ID": self.OIDC_CLIENT_ID,
            "OIDC_CLIENT_SECRET": self.OIDC_CLIENT_SECRET,
            "OIDC_CONFIGURATION_URL": self.OIDC_CONFIGURATION_URL,
            "OIDC_USER_CLAIM": self.OIDC_USER_CLAIM,
        }
        not_none = None not in required.values()
        if not not_none and not description:
            missing_values = [key for (key, value) in required.items() if value is None]
            description = f"Missing required values for {missing_values}"

        valid_group_claim = True
        if self.OIDC_REQUIRES_GROUP_CLAIM and self.OIDC_GROUPS_CLAIM is None:
            if not description:
                description = "OIDC_GROUPS_CLAIM is required when OIDC_USER_GROUP or OIDC_ADMIN_GROUP are provided"
            valid_group_claim = False

        return FeatureDetails(
            enabled=self.OIDC_AUTH_ENABLED and not_none and valid_group_claim,
            description=description,
        )

    @property
    def OIDC_READY(self) -> bool:
        """Indicates if OIDC authentication is configured and ready to use."""
        return self.OIDC_FEATURE.enabled

    # ===============================================
    # OpenAI Configuration

    OPENAI_BASE_URL: str | None = None
    """The base URL for the OpenAI API. Leave this unset for most use cases."""
    OPENAI_API_KEY: MaskedNoneString = None
    """Your OpenAI API key. Required to enable OpenAI features (masked)."""
    OPENAI_MODEL: str = "gpt-4o-mini"
    """Which OpenAI model to send requests to. Leave this unset for most use cases."""

    @property
    def OPENAI_FEATURE(self) -> FeatureDetails:
        """Details about the OpenAI feature status, including validation."""
        description = None
        if not self.OPENAI_API_KEY:
            description = "OPENAI_API_KEY is not set"
        elif not self.OPENAI_MODEL:  # Corrected: check if OPENAI_MODEL is not set
            description = "OPENAI_MODEL is not set"

        return FeatureDetails(
            enabled=bool(self.OPENAI_API_KEY and self.OPENAI_MODEL),
            description=description,
        )

    @property
    def OPENAI_ENABLED(self) -> bool:
        """Indicates if OpenAI integration is configured and enabled."""
        return self.OPENAI_FEATURE.enabled

    # ===============================================
    # Additional AI Providers (platform credential mode)

    AI_DEFAULT_PROVIDER: str = ""
    """Provider used by workspaces in platform credential mode, by slug (openai, anthropic, google, azure, ollama or
    a plugin's). Empty: the first installed of openai, anthropic, google, azure, ollama (services/ai/registry.py
    default_provider). Set to a provider nothing provides, startup refuses."""
    AI_PRICE_FEED_URL: str = "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json"
    """The daily AI price feed's default URL (LiteLLM's format; services/ai/price_feed.py). Admin → AI Pricing can
    point it elsewhere or switch it off; https only."""
    AI_ALLOW_WORKSPACE_CREDENTIALS: bool = True
    """Whether workspaces may use their own AI credentials (credential_mode='workspace').
    When false, only platform-provided credentials are allowed and the workspace option is
    rejected + hidden in the UI."""
    ANTHROPIC_API_KEY: MaskedNoneString = None
    """Anthropic API key for platform credential mode (masked)."""
    AI_ALLOWED_PRIVATE_HOSTS: str = ""
    """Comma-separated host names, IP addresses or CIDR networks on a private network that workspaces may point AI
    providers and MCP servers at. In PRODUCTION every other non-public address is refused. The platform's own
    ``<SLUG>_BASE_URL`` settings need no entry."""

    ANTHROPIC_BASE_URL: str | None = None
    """Override the Anthropic API base URL. Leave unset for the default endpoint."""
    ANTHROPIC_MODEL: str = "claude-sonnet-5"
    """Default Anthropic model for platform credential mode."""

    GOOGLE_API_KEY: MaskedNoneString = None
    """Google Gemini API key for platform credential mode (masked)."""
    GOOGLE_BASE_URL: str | None = None
    """Override the Google API base URL. Leave unset for the default endpoint."""
    GOOGLE_MODEL: str | None = None
    """Default Google model for platform credential mode. Unset: the provider plugin's own default."""

    AZURE_API_KEY: MaskedNoneString = None
    """Azure OpenAI API key for platform credential mode (masked)."""
    AZURE_BASE_URL: str | None = None
    """Azure OpenAI endpoint, e.g. https://<resource>.openai.azure.com — required for the azure provider.
    Note: a custom api_version can only be set via a workspace provider row's metadata, not env;
    platform mode uses the provider default."""

    OLLAMA_API_KEY: MaskedNoneString = None
    """Unused — Ollama requires no API key. Declared so platform-mode credential lookup is explicit."""
    OLLAMA_BASE_URL: str | None = None
    """Ollama REST endpoint. Leave unset to use http://localhost:11434
    (e.g. http://host.docker.internal:11434 when the backend runs in Docker)."""

    AI_BUDGET_WARNING_PERCENT: float = 80.0
    """Percent (0-100) of a workspace's monthly AI cost limit at which to fire the
    `ai_budget_threshold_reached` event. Set to 0 to disable the early warning."""

    # ── Embeddings / RAG ──
    OPENAI_EMBEDDING_MODEL: str = "text-embedding-3-small"
    """Embedding model for the OpenAI (and Azure) providers."""
    GOOGLE_EMBEDDING_MODEL: str | None = None
    """Embedding model for the Google provider. Unset: the provider plugin's own default."""
    OLLAMA_EMBEDDING_MODEL: str = "nomic-embed-text"
    """Embedding model for the Ollama provider."""
    EMBEDDINGS_BUILTIN_ENABLED: bool = True
    """Index and search with Marvin's own embedding model (BAAI/bge-small-en-v1.5, run in-process), whatever a
    workspace's chat provider, so changing provider never breaks search. Off: the provider's own embedding model
    (none for Anthropic, which then searches titles only)."""
    AI_RAG_TOP_K: int = 5
    """Number of similar chunks retrieved per RAG question."""
    AI_EMBED_CHUNK_SIZE: int = 1500
    """Max characters per embedded text chunk."""
    AI_EMBED_CHUNK_OVERLAP: int = 150
    """Character overlap between consecutive embedded chunks."""

    # ── Generation defaults ──
    AI_DEFAULT_TEMPERATURE: float | None = None
    """Sampling temperature sent with every AI call. Unset (the default) sends none, so each model uses its
    own default — reasoning models refuse any other value. Set it only to force one for every model."""
    AI_DEFAULT_MAX_TOKENS: int | None = None
    """Default max output tokens for AI operations (None = provider default)."""

    # ===============================================
    # TLS

    TLS_CERTIFICATE_PATH: str | os.PathLike[str] | None = None
    """Path where the TLS certificate resides."""

    TLS_PRIVATE_KEY_PATH: str | os.PathLike[str] | None = None
    """Path where the TLS private key resides."""


def app_settings_constructor(
    data_dir: Path,
    production: bool,
    env_file: Path,
    env_secrets: Path,
    secrets_dir: Path | None,
    env_encoding: str = "utf-8",
) -> AppSettings:
    """
    Factory function to create and configure the main `AppSettings` object.

    This function handles the initialization of settings, including loading
    from .env files, determining the secret key, and configuring the database
    provider.

    Args:
        data_dir (Path): The application's data directory.
        production (bool): Flag indicating if in production mode.
        env_file (Path): Path to the main .env file.
        env_secrets (Path): Path to the .env.secrets file.
        secrets_dir (Path): Directory for storing secrets.
        env_encoding (str): Encoding for .env files.

    Returns:
        AppSettings: The configured application settings object.
    """

    env = {**{k: v for k, v in dotenv_values(env_file).items() if v is not None}, **os.environ}
    engine = resolve_engine(env)
    sqlite_path = Path(env["DB_SQLITE_PATH"]) if env.get("DB_SQLITE_PATH") else None
    if engine == SQLITE and not engine_is_explicit(env):
        db_path = sqlite_path or data_dir / "marvin.db"
        # Before determine_secrets: it would create the `.secret` this check reads.
        guard_existing_install(data_dir, db_path)
        # A fresh install gets its database file along with its `.secret`: a process that only reads the settings
        # (docker/start.sh asking for the port) writes one, and the next start would take that for a lost database.
        if not db_path.exists():
            db_path.parent.mkdir(parents=True, exist_ok=True)
            db_path.touch()

    app_settings = AppSettings(
        _env_file=env_file,  # type: ignore # pydantic-settings internal
        _env_file_encoding=env_encoding,  # type: ignore
        _secrets_dir=secrets_dir,  # type: ignore
        **{"SECRET": determine_secrets(data_dir, production)},
        **{"ENV_SECRETS": dotenv_values(env_secrets)},
        **{"DATA_DIR": data_dir},
    )

    app_settings.DB_ENGINE = engine
    app_settings.DB_PROVIDER = db_provider_factory(
        engine,
        data_dir,
        env_file=env_file,
        env_encoding=env_encoding,
        sqlite_path=app_settings.DB_SQLITE_PATH,
    )
    return app_settings
