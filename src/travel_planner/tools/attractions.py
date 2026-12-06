"""Mock activities filtered by the traveler's interests."""

from __future__ import annotations

import copy

from travel_planner.catalog import known_city_names, resolve_city
from travel_planner.errors import ToolError


def _matches(activity: dict, interests: list[str]) -> bool:
    wants = {item.casefold() for item in interests}
    if wants & {"sightseeing", "general", "anything"}:
        return True
    tags = {tag.casefold() for tag in activity["tags"]}
    return bool(wants & tags)


def attraction_lookup(destination: str, interests: list[str]) -> dict:
    city = resolve_city(destination)
    if city is None:
        raise ToolError(
            "UNKNOWN_DESTINATION",
            f"No activities for {destination!r}. Known destinations: {', '.join(known_city_names())}.",
        )
    if not isinstance(interests, list) or not interests or not all(isinstance(item, str) and item.strip() for item in interests):
        raise ToolError("BAD_INPUT", "interests must be a non-empty list of strings.")
    matched = [copy.deepcopy(activity) for activity in city["activities"] if _matches(activity, interests)]
    if not matched:
        raise ToolError(
            "NO_RESULTS",
            (
                f"No activities in {city['name']} matched interests {interests}. "
                "Try broader interests such as sightseeing."
            ),
            {"suggestion": "Call again with interests ['sightseeing']."},
        )
    return {
        "destination": city["name"],
        "interests": list(interests),
        "activities": matched,
        "source": "mock",
    }
