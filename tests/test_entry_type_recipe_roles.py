"""Assets take a type recipe's roles by position, the same way for compose and for a bulk image import."""

import pytest

from marvin.schemas.platform.entry_type_recipe import asset_roles, role_at

RECIPE = {"assets": {"roles": [{"role": "hero"}, {"role": "gallery"}]}}


def test_asset_roles_are_the_recipes_in_order():
    assert asset_roles(RECIPE) == ["hero", "gallery"]
    assert asset_roles(None) == [] and asset_roles({}) == []


@pytest.mark.parametrize(("position", "role"), [(0, "hero"), (1, "gallery"), (7, "gallery")])
def test_role_at_reuses_the_last_role_past_the_end(position, role):
    assert role_at(["hero", "gallery"], position) == role


def test_role_at_without_roles_is_none():
    assert role_at([], 0) is None
