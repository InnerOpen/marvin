"""What counts as a place, for an entry type's `location` field: `{"lat": degrees, "lng": degrees}` and an optional one-line `name`."""

import math
from typing import Any

MAX_NAME_LENGTH = 200
KEYS = {"lat", "lng", "name"}


def _degrees(value: Any, label: str, limit: int) -> str | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return f"{label} must be a number of degrees, got {type(value).__name__}"
    if isinstance(value, float) and not math.isfinite(value):
        return f"{label} must be a finite number"
    if not -limit <= value <= limit:
        return f"{label} is from -{limit} to {limit} degrees, not {value}"
    return None


def place_problem(value: Any) -> str | None:
    """Why `value` is not a place, or None when it is: an object with a latitude (-90 to 90), a longitude (-180 to 180) and at most a name."""
    if not isinstance(value, dict):
        return f'Expected a place like {{"lat": 40.7, "lng": -74.0}}, got {type(value).__name__}'
    extra = sorted(str(key) for key in value if key not in KEYS)
    if extra:
        return f"A place has only lat, lng and name, not {', '.join(extra)}"
    if "lat" not in value or "lng" not in value:
        return "A place needs both lat and lng"
    if (problem := _degrees(value["lat"], "Latitude", 90)) or (problem := _degrees(value["lng"], "Longitude", 180)):
        return problem
    name = value.get("name")
    if "name" in value:
        if not isinstance(name, str):
            return f"A place's name must be text, got {type(name).__name__}"
        if not name.strip() or name != name.strip() or "\n" in name or "\r" in name:
            return "A place's name must be one line of text with nothing empty and no space around it"
        if len(name) > MAX_NAME_LENGTH:
            return f"A place's name is longer than {MAX_NAME_LENGTH} characters"
    return None
