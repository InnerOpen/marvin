"""Wizards a workspace's installed packages bring, as the Guided setups page reads them."""

from typing import Literal

from pydantic import Field

from marvin.schemas._marvin import _MarvinModel


class WizardButtonCondition(_MarvinModel):
    """One thing an entry must be for a button to show on it."""

    field: str
    """One of the entry's own fields, or `metadata.<path>`."""
    op: Literal["eq", "neq", "set", "unset"]
    value: str | None = None
    """What `eq` and `neq` compare with."""


class WizardButton(_MarvinModel):
    """A button an entry's page shows to open a setup on that entry."""

    entry_type: str
    label: str
    key: str
    """The context key the entry fills (a choose step's `as`)."""
    step: str | None = None
    also: dict[str, str] = Field(default_factory=dict)
    """More context from the entry's own fields: {context key: field key}."""
    when: list[WizardButtonCondition] = Field(default_factory=list)
    """The button shows only on entries that meet every condition (none: on every entry of the type)."""


class WizardSummary(_MarvinModel):
    """One guided setup in the list."""

    slug: str
    name: str
    description: str = ""
    steps: int = 0
    package: str
    """Slug of the package that brings it."""
    package_name: str
    button: WizardButton | None = None
    """Where an entry's page offers this setup, when the wizard says so. In a list for one type of entry, the button on that type."""
    buttons: list[WizardButton] = Field(default_factory=list)
    """Every button the wizard puts on entries' pages (one per type of entry)."""


class WizardRead(WizardSummary):
    """A wizard with its definition (title, steps), as the wizard page draws it."""

    definition: dict = Field(default_factory=dict)
