"""Structured trip output. The agent may finish only with an object that passes these checks."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError


class BudgetBreakdown(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currency: Literal["USD"]
    limit: int
    flights: int
    lodging: int
    activities: int
    food: int
    local_transport: int
    total: int
    remaining: int
    within_budget: bool


class Block(BaseModel):
    model_config = ConfigDict(extra="forbid")

    time: str
    kind: Literal["transit", "lodging", "activity", "meal", "transport", "free"]
    name: str
    notes: str
    cost_usd: int


class DayPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: str
    weekday: str
    title: str
    weather: str
    note: str
    blocks: list[Block]
    day_cost_usd: int


class FlightSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    summary: str
    origin_airport: str
    destination_airport: str
    stops: int
    cabin: str
    total_usd: int
    price_per_person_usd: int


class LodgingSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    neighborhood: str
    nightly_usd: int
    nights: int
    rooms: int
    rating: float
    total_usd: int


class Itinerary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    destination: str
    origin: str
    start_date: str
    end_date: str
    travelers: int
    pace: Literal["relaxed", "moderate", "fast"]
    interests: list[str]
    dietary: str
    spending_mode: Literal["value", "economy"]
    summary: str
    flight: FlightSummary
    lodging: LodgingSummary
    days: list[DayPlan]
    budget: BudgetBreakdown
    assumptions: list[str]


def itinerary_problems(payload: object, trip: dict, *, require_within_budget: bool) -> list[str]:
    """Return human-readable problems. An empty list means the object is acceptable."""
    try:
        itinerary = Itinerary.model_validate(payload)
    except ValidationError as exc:
        first = exc.errors()[0]
        loc = ".".join(str(part) for part in first["loc"])
        return [f"Itinerary failed schema validation at {loc}: {first['msg']}."]

    problems: list[str] = []
    budget = itinerary.budget
    parts = budget.flights + budget.lodging + budget.activities + budget.food + budget.local_transport
    if parts != budget.total:
        problems.append(f"Budget parts sum to ${parts} but total is ${budget.total}.")
    if budget.limit - budget.total != budget.remaining:
        problems.append("Remaining is not limit minus total.")
    if (budget.total <= budget.limit) != budget.within_budget:
        problems.append("within_budget does not match the totals.")
    if any(amount < 0 for amount in (budget.flights, budget.lodging, budget.activities, budget.food, budget.local_transport, budget.total, budget.limit)):
        problems.append("Budget amounts other than remaining must be zero or positive.")

    block_sum = 0
    for day in itinerary.days:
        day_sum = sum(block.cost_usd for block in day.blocks)
        block_sum += day_sum
        if day_sum != day.day_cost_usd:
            problems.append(f"{day.date} day_cost_usd does not match its blocks.")
        if any(block.cost_usd < 0 for block in day.blocks):
            problems.append(f"{day.date} has a negative cost.")
    if block_sum != budget.total:
        problems.append(f"Day block costs sum to ${block_sum}, budget total is ${budget.total}.")

    flights = sum(block.cost_usd for day in itinerary.days for block in day.blocks if block.kind == "transit")
    lodging = sum(block.cost_usd for day in itinerary.days for block in day.blocks if block.kind == "lodging")
    activities = sum(block.cost_usd for day in itinerary.days for block in day.blocks if block.kind == "activity")
    food = sum(block.cost_usd for day in itinerary.days for block in day.blocks if block.kind == "meal")
    transport = sum(block.cost_usd for day in itinerary.days for block in day.blocks if block.kind == "transport")
    if flights != budget.flights:
        problems.append("Flight blocks do not match budget.flights.")
    if lodging != budget.lodging:
        problems.append("Lodging blocks do not match budget.lodging.")
    if activities != budget.activities:
        problems.append("Activity blocks do not match budget.activities.")
    if food != budget.food:
        problems.append("Meal blocks do not match budget.food.")
    if transport != budget.local_transport:
        problems.append("Transit blocks do not match budget.local_transport.")

    dates = trip.get("dates") if isinstance(trip, dict) else None
    if isinstance(dates, dict) and isinstance(dates.get("start"), str) and isinstance(dates.get("end"), str):
        try:
            from datetime import date, timedelta

            start = date.fromisoformat(dates["start"])
            end = date.fromisoformat(dates["end"])
        except ValueError:
            start = end = None
        if start is not None and end is not None and end >= start:
            expected: list[str] = []
            cursor = start
            while cursor <= end:
                expected.append(cursor.isoformat())
                cursor += timedelta(days=1)
            got = [day.date for day in itinerary.days]
            if got != expected:
                problems.append("Days do not cover every date from start through end.")

    requested = trip.get("budget") if isinstance(trip, dict) else None
    if isinstance(requested, int) and not isinstance(requested, bool) and budget.limit != requested:
        problems.append(f"Budget limit ${budget.limit} does not match the requested ${requested}.")

    if require_within_budget and (budget.total > budget.limit or not budget.within_budget):
        problems.append(
            f"Total ${budget.total} is over the ${budget.limit} budget. "
            "Replan with a cheaper hotel or fewer paid activities, or ask the traveler to raise the budget."
        )
    return problems
