"""The workspace's own backup keys (Settings > Backups): public keys its bundles are encrypted to."""

from pydantic import Field

from marvin.schemas._marvin import _MarvinModel


class BackupRecipientIn(_MarvinModel):
    key: str = Field(max_length=2048, description="An age public key (age1...) or an SSH public key (ssh-ed25519 ... or ssh-rsa ...).")
    label: str = Field(default="", max_length=60, description="Who or what it is for, shown beside its fingerprint.")


class BackupEncryptionUpdate(_MarvinModel):
    recipients: list[BackupRecipientIn] = Field(
        default_factory=list,
        max_length=10,
        description="The keys to encrypt this workspace's bundles to. An empty list turns the workspace's encryption off.",
    )
    include_platform_key: bool = Field(
        default=True,
        description="Also encrypt to the platform's recovery key (when the operator set one), so the operator can restore a bundle if "
        "every key of yours is lost. Without it only your keys open the bundle.",
    )


class BackupRecipientRead(_MarvinModel):
    key: str
    label: str = ""
    kind: str | None = Field(None, description='"age" or "ssh"')
    fingerprint: str = Field(description="To compare by eye: the key's start and end (age) or ssh-keygen's SHA256 (SSH).")


class PlatformKeyRead(_MarvinModel):
    fingerprint: str = Field(description="To compare by eye with the key you hold: the key's start and end.")
    kind: str | None = Field(None, description='"age" or "ssh"; none when the operator set a value that is not a valid key')


class BackupEncryptionRead(_MarvinModel):
    recipients: list[BackupRecipientRead]
    include_platform_key: bool
    platform_key_available: bool = Field(description="Whether the operator set a recovery key that include_platform_key would add.")
    platform_keys: list[PlatformKeyRead] = Field(default_factory=list, description="Which recovery key(s): fingerprints only.")
    encrypted: bool = Field(description="Whether bundles made now are encrypted: the workspace has at least one key.")
