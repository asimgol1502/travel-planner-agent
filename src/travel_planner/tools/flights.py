"""Mock round-trip flight prices."""

from __future__ import annotations

from travel_planner.catalog import FLIGHTS, known_city_names, resolve_city, resolve_origin
from travel_planner.errors import ToolError
from travel_planner.util import parse_iso_date, trip_dates


def flight_lookup(
    origin: str,
    destination: str,
    depart_date: str,
    return_date: str,
    passengers: int,
    cabin: str = "economy",
    max_stops: int = 1,
) -> dict:
    """Return fare options. No matching route is a NO_RESULTS error, not an empty success."""
    origin_info = resolve_origin(origin)
    if origin_info is None:
        raise ToolError(
            "UNKNOWN_ORIGIN",
            f"No flights in the catalog from {origin!r}. Known origin: New York (JFK).",
        )
    city = resolve_city(destination)
    if city is None:
        raise ToolError(
            "UNKNOWN_DESTINATION",
            f"No flights in the catalog to {destination!r}. Known destinations: {', '.join(known_city_names())}.",
        )
    if isinstance(passengers, bool) or not isinstance(passengers, int) or not 1 <= passengers <= 6:
        raise ToolError("BAD_INPUT", "passengers must be an integer from 1 to 6.")
    if cabin not in {"economy", "business"}:
        raise ToolError("BAD_INPUT", "cabin must be economy or business.")
    if isinstance(max_stops, bool) or not isinstance(max_stops, int) or max_stops < 0 or max_stops > 2:
        raise ToolError("BAD_INPUT", "max_stops must be 0, 1, or 2.")

    depart = parse_iso_date(depart_date, "depart_date")
    ret = parse_iso_date(return_date, "return_date")
    trip_dates(depart, ret)

    origin_airport, origin_city = origin_info
    offers = []
    for stops in range(max_stops + 1):
        facts = FLIGHTS.get((origin_airport, city["airport"], stops, cabin))
        if facts is None:
            continue
        via = facts["via"]
        if stops == 0:
            route = f"{origin_airport} → {city['airport']}"
        else:
            route = f"{origin_airport} → {via} → {city['airport']}"
        price = facts["price"]
        offers.append(
            {
                "id": f"{origin_airport}-{city['airport']}-{stops}-{cabin}",
                "origin_airport": origin_airport,
                "destination_airport": city["airport"],
                "origin_city": origin_city,
                "destination_city": city["name"],
                "depart_date": depart.isoformat(),
                "return_date": ret.isoformat(),
                "stops": stops,
                "via": via,
                "cabin": cabin,
                "passengers": passengers,
                "price_per_person_usd": price,
                "total_usd": price * passengers,
                "duration_hours": facts["hours"],
                "transfer_note": city["transfer_note"],
                "summary": f"{route}, {cabin}, {facts['hours']} hours outbound, {stops} stop(s)",
                "source": "mock",
            }
        )
    if not offers:
        suggestion = "Retry with max_stops=1." if max_stops == 0 else "Try another date or cabin."
        raise ToolError(
            "NO_RESULTS",
            (
                f"No {cabin} flights from {origin_airport} to {city['airport']} "
                f"with at most {max_stops} stop(s)."
            ),
            {"suggestion": suggestion, "max_stops": max_stops, "cabin": cabin},
        )
    return {
        "origin": origin_city,
        "destination": city["name"],
        "depart_date": depart.isoformat(),
        "return_date": ret.isoformat(),
        "cabin": cabin,
        "max_stops": max_stops,
        "offers": offers,
        "source": "mock",
    }
