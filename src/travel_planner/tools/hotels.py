"""Mock hotel search. A filter that matches nothing is a NO_RESULTS error."""

from __future__ import annotations

import copy

from travel_planner.catalog import known_city_names, resolve_city
from travel_planner.errors import ToolError
from travel_planner.util import parse_iso_date, trip_dates


def hotel_lookup(
    destination: str,
    check_in: str,
    check_out: str,
    guests: int,
    max_nightly: int,
    min_rating: float,
    neighborhood: str | None = None,
) -> dict:
    city = resolve_city(destination)
    if city is None:
        raise ToolError(
            "UNKNOWN_DESTINATION",
            f"No lodging catalog for {destination!r}. Known destinations: {', '.join(known_city_names())}.",
        )
    if isinstance(guests, bool) or not isinstance(guests, int) or not 1 <= guests <= 6:
        raise ToolError("BAD_INPUT", "guests must be an integer from 1 to 6.")
    if isinstance(max_nightly, bool) or not isinstance(max_nightly, int) or max_nightly < 1:
        raise ToolError("BAD_INPUT", "max_nightly must be a positive whole number of US dollars.")
    if isinstance(min_rating, bool) or not isinstance(min_rating, (int, float)) or not 0 <= float(min_rating) <= 5:
        raise ToolError("BAD_INPUT", "min_rating must be a number from 0 to 5.")
    start = parse_iso_date(check_in, "check_in")
    end = parse_iso_date(check_out, "check_out")
    nights = (end - start).days
    trip_dates(start, end)

    area = neighborhood.strip() if isinstance(neighborhood, str) else ""
    matches = []
    for hotel in city["hotels"]:
        if area and hotel["neighborhood"].casefold() != area.casefold():
            continue
        if hotel["rating"] < float(min_rating):
            continue
        if hotel["nightly_usd"] > max_nightly:
            continue
        matches.append(copy.deepcopy(hotel))
    filters = {
        "neighborhood": area or None,
        "min_rating": float(min_rating),
        "max_nightly": max_nightly,
        "guests": guests,
    }
    if not matches:
        where = area or "any neighborhood"
        raise ToolError(
            "NO_RESULTS",
            (
                f"No lodging in {city['name']} matched neighborhood={where}, "
                f"min_rating={float(min_rating)}, max_nightly=${max_nightly}. "
                f"{len(city['hotels'])} hotels are in the catalog; none survived the filter."
            ),
            {"suggestion": "Drop the neighborhood or lower min_rating.", "filters": filters},
        )
    return {
        "destination": city["name"],
        "check_in": start.isoformat(),
        "check_out": end.isoformat(),
        "nights": nights,
        "filters": filters,
        "hotels": matches,
        "source": "mock",
    }
