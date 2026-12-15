"""Platform models."""

from .api_clients import APIClients
from .asset_tags import AssetTags
from .assets import Assets
from .auth_throttles import AuthThrottleModel
from .backup_runs import BackupRunModel
from .character_packs import CharacterPackModel
from .collection_assets import CollectionAssets
from .collection_resources import CollectionResources
from .collections import Collections
from .deleted_workspace_storage import DeletedWorkspaceStorageModel
from .entries import Entries
from .entry_assets import EntryAssets
from .entry_collections import EntryCollections
from .entry_resources import EntryResources
from .entry_snapshots import EntrySnapshotModel
from .entry_tags import EntryTags
from .entry_types import EntryTypes
from .event_log import EventLogModel
from .form_rate_limits import FormRateLimits
from .form_submissions import FormSubmissions
from .forms import Forms
from .media_embed_cache import MediaEmbedCacheModel
from .oauth import McpUploadLinkModel, OAuthAuthorizationRequestModel, OAuthClientModel, OAuthGrantModel, OAuthTokenModel
from .oidc_login_codes import OidcLoginCodeModel
from .platform_settings import PlatformSettingsModel
from .resource_tags import ResourceTags
from .resources import Resources
from .scheduled_tasks import ScheduledTaskExecutionLogModel, ScheduledTaskModel
from .scheduler_lock import SCHEDULER_LOCK_ID, SchedulerLockModel
from .site_rebuild_requests import SiteRebuildRequestModel
from .storage_key_aliases import StorageKeyAliasModel
from .submission_rate_limits import SubmissionRateLimits
from .tags import Tags

# isort: split
# END: PLATFORM_MODEL_IMPORTS

__all__ = [
    "APIClients",
    "AssetTags",
    "Assets",
    "BackupRunModel",
    "FormRateLimits",
    "Forms",
    "FormSubmissions",
    "CharacterPackModel",
    "CollectionAssets",
    "CollectionResources",
    "Collections",
    "Entries",
    "EntryAssets",
    "EntryCollections",
    "EntryResources",
    "EntrySnapshotModel",
    "EntryTags",
    "EntryTypes",
    "EventLogModel",
    "McpUploadLinkModel",
    "MediaEmbedCacheModel",
    "OAuthAuthorizationRequestModel",
    "OAuthClientModel",
    "OAuthGrantModel",
    "OAuthTokenModel",
    "PlatformSettingsModel",
    "ResourceTags",
    "Resources",
    "SCHEDULER_LOCK_ID",
    "ScheduledTaskExecutionLogModel",
    "ScheduledTaskModel",
    "SchedulerLockModel",
    "SiteRebuildRequestModel",
    "DeletedWorkspaceStorageModel",
    "StorageKeyAliasModel",
    "SubmissionRateLimits",
    "AuthThrottleModel",
    "OidcLoginCodeModel",
    "Tags",
    # END: PLATFORM_MODEL_ALL
]
