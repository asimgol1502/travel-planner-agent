"""Small helpers shared by the tools and the offline model."""

from __future__ import annotations

from datetime import date, timedelta

from travel_planner.errors import ToolError


def parse_iso_date(value: object, field: str) -> date:
    """Parse a YYYY-MM-DD string or raise ToolError(BAD_INPUT)."""
    if not isinstance(value, str):
        raise ToolError("BAD_INPUT", f"{field} must be a YYYY-MM-DD string.")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ToolError(
            "BAD_INPUT",
            f"{field} must be YYYY-MM-DD, got {value!r}.",
        ) from exc


def trip_dates(start: date, end: date) -> list[date]:
    """Inclusive date range. Requires at least one night and at most 14."""
    if end < start:
        raise ToolError("BAD_INPUT", f"end date {end.isoformat()} is before start date {start.isoformat()}.")
    nights = (end - start).days
    if nights < 1:
        raise ToolError("BAD_INPUT", "The trip needs at least one night. Give an end date after the start date.")
    if nights > 14:
        raise ToolError("BAD_INPUT", "This planner caps trips at 14 nights. Shorten the date range.")
    days: list[date] = []
    cursor = start
    while cursor <= end:
        days.append(cursor)
        cursor += timedelta(days=1)
    return days


def coerce_budget(value: object) -> int | None:
    """Return a positive-or-zero dollar amount, or None when the value is not a whole number."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        text = value.strip().replace(",", "")
        if text.isdigit():
            return int(text)
    return None


def normalize_dietary(value: str) -> str:
    key = " ".join(value.strip().casefold().split())
    aliases = {
        "none": "none",
        "no": "none",
        "no restrictions": "none",
        "no restriction": "none",
        "anything": "none",
        "unrestricted": "none",
        "omnivore": "none",
        "vegetarian": "vegetarian",
        "vegan": "vegan",
        "halal": "halal",
        "gluten-free": "gluten-free",
        "gluten free": "gluten-free",
    }
    return aliases.get(key, key)


def dietary_note(dietary: str) -> str:
    normalized = normalize_dietary(dietary)
    if normalized == "vegetarian":
        return " Fits a vegetarian diet."
    if normalized == "vegan":
        return " Order the vegan version (no eggs, no fish stock)."
    if normalized == "halal":
        return " Choose the halal option."
    if normalized == "gluten-free":
        return " Ask for the gluten-free version."
    if normalized == "none":
        return ""
    return f" Tell the kitchen about this preference: {dietary.strip()}."
