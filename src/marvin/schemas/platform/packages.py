"""Package schemas: a named, versioned bundle of blueprints, as one JSON file.

A *package* groups what belongs together (a "Brand kit" package: its entry types, its workflows) so it can be installed, shown as one
collapsed section on the Workflows page, downloaded and uploaded. It is a list of ordinary `Blueprint`s (`schemas/platform/blueprints.py`),
applied with the same rules: create what is missing, never overwrite what exists, and everything that acts when on starts disabled.

A package file comes from outside, so it is checked harder than a blueprint the code ships: only the kinds that are plain workspace
content, a size cap, no ids that belong to another workspace, and no secret values (a secret is named by a `{{NAME}}` reference).
"""

import re
from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints, field_validator, model_validator

from marvin.schemas._marvin import _MarvinModel
from marvin.schemas.platform.blueprints import CORE_SOURCE, Blueprint, BlueprintApplyResult

#: Kinds a package may carry: workspace content. Not `event_subscription` (it wires one existing connection, so it cannot travel).
#: A `wizard` is plain data (a guided setup the package ships) and stays in the stored manifest: there is nothing to create, so it is inert.
#: A `view` is plain data too (a way of looking at an entry, e.g. a story's timeline) and stays in the manifest the same way.
#: A `playbook` travels as text (the Playbook blueprint's own checks: no scripts, capped) and arrives as a draft, never published.
PACKAGEABLE_KINDS = (
    "entry_type",
    "entry_fields",
    "collection",
    "workflow",
    "scheduled_task",
    "incoming_webhook",
    "playbook",
    "wizard",
    "view",
    "record_type",
)

MAX_BLUEPRINTS = 200
MAX_MANIFEST_BYTES = 2_000_000

#: Where the app sidebar shows a package's collections and view links: a group inside the Collections fold (the default), a section
#: of its own (like Audience), or nowhere (they are still on All collections and in search).
SidebarPlace = Literal["collections", "section", "hidden"]

PACKAGE_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)
#: A key that holds a credential. Its value may only be a reference (`{{NAME}}` or `${...}`), never the secret itself.
_SECRET_KEY = re.compile(r"^(password|passwd|token|secret|api[_-]?key|private[_-]?key|client[_-]?secret|authorization)$", re.IGNORECASE)
_REFERENCE = re.compile(r"^\s*(\{\{[^}]+\}\}|\$\{[^}]+\})\s*$")


def content_problems(value: Any, path: str = "") -> list[str]:
    """What in this content must not travel in a package: another workspace's ids, and secret values. `path` says where, for the message."""
    found: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            where = f"{path}.{key}" if path else str(key)
            if _SECRET_KEY.match(str(key)) and isinstance(item, str) and item.strip() and not _REFERENCE.match(item):
                found.append(f"{where} holds a secret value: name a workspace secret with {{{{NAME}}}} instead")
            else:
                found.extend(content_problems(item, where))
    elif isinstance(value, list):
        for i, item in enumerate(value):
            found.extend(content_problems(item, f"{path}[{i}]"))
    elif isinstance(value, str) and _UUID.search(value):
        found.append(f"{path} contains an id ({_UUID.search(value).group(0)[:8]}…) that belongs to one workspace: refer to things by slug")
    return found


class PackageManifest(_MarvinModel):
    """The file: what a package is and the blueprints it brings."""

    format: Literal[1] = 1
    """Version of this file layout, so a later change can be told apart."""

    slug: Annotated[str, StringConstraints(strip_whitespace=True)]
    """Identifies the package in a workspace; lower-case letters, digits and hyphens. Installing the same slug again adds what is missing."""

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    """The group label: the heading of its section on the Workflows page."""

    description: str = ""
    version: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)] = "1"

    blueprints: list[Blueprint] = Field(min_length=1, max_length=MAX_BLUEPRINTS)

    @field_validator("slug")
    @classmethod
    def _slug_shape(cls, value: str) -> str:
        if not PACKAGE_SLUG.match(value):
            raise ValueError("slug is lower-case letters, digits and hyphens, starting with a letter or digit (up to 64)")
        return value

    @model_validator(mode="after")
    def _only_content_that_travels(self):
        seen: set[tuple[str, str]] = set()
        problems: list[str] = []
        for blueprint in self.blueprints:
            if blueprint.kind not in PACKAGEABLE_KINDS:
                problems.append(f"{blueprint.kind} '{blueprint.slug}': a package carries {', '.join(PACKAGEABLE_KINDS)}, not {blueprint.kind}")
            key = (blueprint.kind, blueprint.slug)
            if key in seen:
                problems.append(f"{blueprint.kind} '{blueprint.slug}' is listed twice")
            seen.add(key)
            problems.extend(f"{blueprint.kind} '{blueprint.slug}': {p}" for p in content_problems(blueprint.payload, "payload"))
        # A wizard's button starts a workflow of this same package: never one it did not bring, whatever its label says.
        workflows = {b.slug for b in self.blueprints if b.kind == "workflow"}
        wizards = {b.slug for b in self.blueprints if b.kind == "wizard"}
        views = {b.slug for b in self.blueprints if b.kind == "view"}
        for blueprint in (b for b in self.blueprints if b.kind == "wizard"):
            for step in (blueprint.payload or {}).get("steps") or []:
                if isinstance(step, dict) and isinstance(step.get("generate"), dict):
                    step = {"id": step.get("id"), "kind": "run", "workflow": step["generate"].get("workflow")}
                if isinstance(step, dict) and step.get("kind") == "run" and step.get("workflow") not in workflows:
                    problems.append(
                        f"wizard '{blueprint.slug}': step {step.get('id')!r} runs {step.get('workflow')!r}, which this package does not bring"
                    )
            # A gallery shows the approvals of workflows: those of this same package only.
            for step in (blueprint.payload or {}).get("steps") or []:
                for slug in step.get("approve") if isinstance(step, dict) and isinstance(step.get("approve"), list) else []:
                    if slug not in workflows:
                        problems.append(
                            f"wizard '{blueprint.slug}': step {step.get('id')!r} shows approvals of {slug!r}, which this package does not bring"
                        )
            # The end button opens the entry in a view of this same package: a view another package brings may not be there.
            opened = ((blueprint.payload or {}).get("open") or {}).get("view")
            if opened is not None and opened not in views:
                problems.append(f"wizard '{blueprint.slug}': open.view names {opened!r}, which this package does not bring")
        # A lane opens a guided setup of this same package on the piece clicked.
        for blueprint in (b for b in self.blueprints if b.kind == "view"):
            for lane in (blueprint.payload or {}).get("lanes") or []:
                opened_setup = (lane.get("open") or {}).get("wizard") if isinstance(lane, dict) and isinstance(lane.get("open"), dict) else None
                if opened_setup is not None and opened_setup not in wizards:
                    problems.append(f"view '{blueprint.slug}': lane {lane.get('id')!r} opens {opened_setup!r}, which this package does not bring")
        # A view's buttons start a wizard or a workflow of this same package, for the same reason.
        for blueprint in (b for b in self.blueprints if b.kind == "view"):
            for action in (blueprint.payload or {}).get("actions") or []:
                if not isinstance(action, dict):
                    continue
                if action.get("wizard") is not None and action["wizard"] not in wizards:
                    problems.append(
                        f"view '{blueprint.slug}': action {action.get('label')!r} opens {action['wizard']!r}, which this package does not bring"
                    )
                if action.get("workflow") is not None and action["workflow"] not in workflows:
                    problems.append(
                        f"view '{blueprint.slug}': action {action.get('label')!r} runs {action['workflow']!r}, which this package does not bring"
                    )
        if problems:
            raise ValueError("; ".join(problems[:8]) + (f" (and {len(problems) - 8} more)" if len(problems) > 8 else ""))
        # A file cannot name an integration as its source: that would link what it creates to a connection it has no right to claim.
        self.blueprints = [b if b.source == CORE_SOURCE else b.model_copy(update={"source": CORE_SOURCE}) for b in self.blueprints]
        return self


class PackageItem(_MarvinModel):
    """One blueprint's outcome in a preview or an install."""

    slug: str
    kind: str
    name: str = ""
    status: Literal["create", "created", "exists", "blocked", "update", "updated", "current", "edited"]
    """`create`: a preview, it would be made. `created`: it was. `exists`: already here, left exactly as it is.
    `blocked`: it could not be made (see `detail`). An update adds: `update` (a preview) / `updated`: what is here was brought up to
    the package's version; `current`: it already is; `edited`: it was changed in this workspace, so it was left unless the update said to replace
    such changes (`detail` says what the update would replace)."""
    detail: str = ""
    summary: str = ""
    """For a workflow: when it runs and what it does, in a line, so the person installing can read what they are switching on."""


class PackageResult(_MarvinModel):
    package: str
    name: str
    items: list[PackageItem]
    created: int = 0
    existing: int = 0
    blocked: int = 0
    updated: int = 0
    """An update: how many were (or would be) brought up to the package's version."""
    current: int = 0
    edited: int = 0
    """An update: how many were left because they were changed in this workspace (a repeat with `replace_edits` replaces them)."""


class PackageRead(_MarvinModel):
    """An installed package, with what it holds in this workspace."""

    slug: str
    name: str
    description: str = ""
    version: str = "1"
    entry_types: list[str] = Field(default_factory=list)
    """Slugs of the entry types it brings (these carry no marker; the manifest is the record)."""
    playbooks: list[str] = Field(default_factory=list)
    """Names of the Playbooks it brings. They arrive as drafts: `playbooks_published` is how many of them someone has published here."""
    playbooks_published: int = 0
    wizards: list[str] = Field(default_factory=list)
    """Slugs of the guided setups it brings. They live in the stored manifest and are listed under Guided setups."""
    views: list[str] = Field(default_factory=list)
    """Slugs of the views it brings (a story's timeline). They live in the stored manifest too; an entry of a view's type shows its button."""
    workflows: int = 0
    workflows_on: int = 0
    collections: int = 0
    scheduled_tasks: int = 0
    incoming_webhooks: int = 0
    sidebar: SidebarPlace = "collections"
    """Where the app sidebar shows its collections and view links: `collections` (a group under Collections), `section` (a section of
    its own) or `hidden`. The workspace's choice: an update or a re-install keeps it."""


class PackageSettings(_MarvinModel):
    """What a workspace may change on an installed package."""

    sidebar: SidebarPlace
    """`collections`, `section` or `hidden`."""


class PackagePlace(_MarvinModel):
    """Where the sidebar puts one installed package: what every page's sidebar reads, so anyone in the workspace may."""

    slug: str
    name: str
    sidebar: SidebarPlace = "collections"


class PackageExportRequest(_MarvinModel):
    """What to bundle from this workspace's own content."""

    slug: str
    name: str
    description: str = ""
    version: str = "1"
    workflows: list[str] = Field(default_factory=list)
    """Workflow slugs."""
    entry_types: list[str] = Field(default_factory=list)
    collections: list[str] = Field(default_factory=list)
    adopt: bool = False
    """Also group the chosen workflows and collections into the package here (nothing is recreated), and keep the manifest
    so it can be downloaded again."""


class PackageEnableResult(_MarvinModel):
    switched_on: int
    already_on: int


__all__ = [
    "PACKAGEABLE_KINDS",
    "MAX_MANIFEST_BYTES",
    "BlueprintApplyResult",
    "PackageEnableResult",
    "PackageExportRequest",
    "PackageItem",
    "PackageManifest",
    "PackagePlace",
    "PackageRead",
    "PackageResult",
    "PackageSettings",
    "SidebarPlace",
    "content_problems",
]
