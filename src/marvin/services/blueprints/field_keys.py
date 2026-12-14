"""The names a wizard's and a view's definition are checked against, so the two agree on what a field key is."""

import re

NAME = re.compile(r"^[a-z][a-z0-9_]{0,39}$")  # a context key, or a workflow input
FIELD = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,39}$")  # an entry type's field key, which may be camelCase (sellOnline)
# A view takes camelCase too, but not a capitalised key: "Scene" there is far more often a label typed by mistake.
VIEW_FIELD = re.compile(r"^[a-z][A-Za-z0-9_]{0,39}$")
SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]{0,79}$")
