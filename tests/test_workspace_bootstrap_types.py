"""A new workspace's entry types are copies of the system ones (capabilities and recipes included), plus named extras."""

import json

from marvin.repos.seed.resources.system_entry_types import system_entry_types
from marvin.services.workspace.workspace_bootstrap_service import WorkspaceBootstrapService


def test_bootstrap_types_match_the_seed_file():
    seed = {d["slug"]: d for d in json.loads(system_entry_types.read_text(encoding="utf-8"))}
    copies = {d["slug"]: d for d in WorkspaceBootstrapService.default_entry_types()}

    assert tuple(copies) == WorkspaceBootstrapService.DEFAULT_ENTRY_TYPE_SLUGS
    for slug, copy in copies.items():
        assert copy["capabilities_json"] == seed[slug]["capabilitiesJson"], slug
        assert copy.get("recipe_json") == seed[slug].get("recipeJson"), slug
    assert copies["faq"]["capabilities_json"]["routable"] is False
    assert [f["key"] for f in copies["article"]["schema_json"]["fields"]] == ["body", "heroImage"]
