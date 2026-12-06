"""Tool registry. The agent loop dispatches by name; it does not import each tool itself."""

from __future__ import annotations

import copy
from collections.abc import Callable

from travel_planner.errors import ToolError
from travel_planner.tools.attractions import attraction_lookup
from travel_planner.tools.flights import flight_lookup
from travel_planner.tools.hotels import hotel_lookup
from travel_planner.tools.planner import day_planner
from travel_planner.tools.weather import weather_lookup

ToolFn = Callable[..., dict]


class Tool:
    def __init__(self, name: str, description: str, parameters: dict, fn: ToolFn) -> None:
        self.name = name
        self.description = description
        self.parameters = parameters
        self.fn = fn


TOOLS: dict[str, Tool] = {
    "weather_lookup": Tool(
        "weather_lookup",
        "Daily forecast for a destination and date range. Use this before scheduling outdoor stops.",
        {
            "type": "object",
            "properties": {
                "destination": {"type": "string"},
                "start_date": {"type": "string", "description": "YYYY-MM-DD"},
                "end_date": {"type": "string", "description": "YYYY-MM-DD"},
            },
            "required": ["destination", "start_date", "end_date"],
        },
        weather_lookup,
    ),
    "flight_lookup": Tool(
        "flight_lookup",
        "Mock round-trip flight prices. Raise max_stops if a nonstop search returns NO_RESULTS.",
        {
            "type": "object",
            "properties": {
                "origin": {"type": "string"},
                "destination": {"type": "string"},
                "depart_date": {"type": "string"},
                "return_date": {"type": "string"},
                "passengers": {"type": "integer"},
                "cabin": {"type": "string", "enum": ["economy", "business"]},
                "max_stops": {"type": "integer"},
            },
            "required": ["origin", "destination", "depart_date", "return_date", "passengers"],
        },
        flight_lookup,
    ),
    "hotel_lookup": Tool(
        "hotel_lookup",
        "Mock lodging. If the neighborhood filter returns NO_RESULTS, search again without it.",
        {
            "type": "object",
            "properties": {
                "destination": {"type": "string"},
                "check_in": {"type": "string"},
                "check_out": {"type": "string"},
                "guests": {"type": "integer"},
                "max_nightly": {"type": "integer"},
                "min_rating": {"type": "number"},
                "neighborhood": {"type": "string"},
            },
            "required": ["destination", "check_in", "check_out", "guests", "max_nightly", "min_rating"],
        },
        hotel_lookup,
    ),
    "attraction_lookup": Tool(
        "attraction_lookup",
        "Activities that match the traveler's interests. Broaden to sightseeing when nothing matches.",
        {
            "type": "object",
            "properties": {
                "destination": {"type": "string"},
                "interests": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["destination", "interests"],
        },
        attraction_lookup,
    ),
    "day_planner": Tool(
        "day_planner",
        "Calendar helper. Assembles a day-by-day itinerary and a budget from the flight, hotel, activities, and weather you pass in. spending_mode value keeps the nicer room; economy keeps the trip inside the budget.",
        {
            "type": "object",
            "properties": {
                "destination": {"type": "string"},
                "origin": {"type": "string"},
                "start_date": {"type": "string"},
                "end_date": {"type": "string"},
                "budget": {"type": "integer"},
                "travelers": {"type": "integer"},
                "pace": {"type": "string"},
                "interests": {"type": "array", "items": {"type": "string"}},
                "dietary": {"type": "string"},
                "spending_mode": {"type": "string", "enum": ["value", "economy"]},
                "flight": {"type": "object"},
                "hotel": {"type": "object"},
                "activities": {"type": "array"},
                "weather": {"type": "array"},
            },
            "required": [
                "destination",
                "origin",
                "start_date",
                "end_date",
                "budget",
                "travelers",
                "pace",
                "interests",
                "dietary",
                "spending_mode",
                "flight",
                "hotel",
                "activities",
                "weather",
            ],
        },
        day_planner,
    ),
}


def tool_names() -> list[str]:
    return list(TOOLS)


def tool_specs() -> list[dict]:
    return [
        {"name": tool.name, "description": tool.description, "parameters": tool.parameters}
        for tool in TOOLS.values()
    ]


def call_tool(name: str, arguments: object) -> dict:
    """Run one tool. Failures come back as {ok: false}; they do not raise."""
    if name not in TOOLS:
        return {
            "ok": False,
            "result": None,
            "error": {
                "code": "UNKNOWN_TOOL",
                "message": f"Unknown tool {name!r}. Available tools: {', '.join(TOOLS)}.",
                "details": {},
            },
        }
    if not isinstance(arguments, dict):
        return {
            "ok": False,
            "result": None,
            "error": {
                "code": "BAD_INPUT",
                "message": "Tool arguments must be a JSON object.",
                "details": {},
            },
        }
    try:
        result = TOOLS[name].fn(**copy.deepcopy(arguments))
    except ToolError as exc:
        return {
            "ok": False,
            "result": None,
            "error": {"code": exc.code, "message": exc.message, "details": exc.details},
        }
    except TypeError as exc:
        return {
            "ok": False,
            "result": None,
            "error": {"code": "BAD_INPUT", "message": str(exc), "details": {}},
        }
    return {"ok": True, "result": result, "error": None}
