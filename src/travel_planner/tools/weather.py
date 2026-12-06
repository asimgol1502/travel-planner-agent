"""Mock weather for the trip dates."""

from __future__ import annotations

from travel_planner.catalog import CONDITIONS, known_city_names, resolve_city
from travel_planner.errors import ToolError
from travel_planner.util import parse_iso_date, trip_dates


def weather_lookup(destination: str, start_date: str, end_date: str) -> dict:
    """Return a daily forecast. Unknown cities and bad dates are tool errors."""
    city = resolve_city(destination)
    if city is None:
        known = ", ".join(known_city_names())
        raise ToolError(
            "UNKNOWN_DESTINATION",
            f"No weather data for {destination!r}. Known destinations: {known}.",
            {"known_destinations": known_city_names()},
        )
    start = parse_iso_date(start_date, "start_date")
    end = parse_iso_date(end_date, "end_date")
    days = trip_dates(start, end)
    forecast = []
    for day in days:
        month = city["climate"].get(day.month) or city["climate"]["default"]
        condition_name = month["pattern"][day.toordinal() % len(month["pattern"])]
        condition = CONDITIONS[condition_name]
        high = month["high"] + condition["high_adj"]
        low = min(month["low"] + condition["high_adj"], high - 4)
        summary = (
            f"{condition_name.capitalize()}, high {high}°C / low {low}°C, "
            f"{condition['precip']}% chance of precipitation"
        )
        forecast.append(
            {
                "date": day.isoformat(),
                "weekday": day.strftime("%A"),
                "high_c": high,
                "low_c": low,
                "conditions": condition_name,
                "precip_probability": condition["precip"],
                "indoor_preferred": condition["indoor"],
                "summary": summary,
            }
        )
    return {
        "destination": city["name"],
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "days": forecast,
        "source": "mock",
    }
