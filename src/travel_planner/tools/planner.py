"""Calendar helper. It turns tool results into a day-by-day itinerary and a budget."""

from __future__ import annotations

import math

from travel_planner.catalog import resolve_city
from travel_planner.errors import ToolError
from travel_planner.schemas import itinerary_problems
from travel_planner.util import dietary_note, normalize_dietary, parse_iso_date, trip_dates

PACE_FULL = {"relaxed": 1, "moderate": 2, "fast": 3}
PACE_EDGE = {"relaxed": 1, "moderate": 1, "fast": 1}

SLOT_TIMES = {
    "morning": ["09:30", "11:00"],
    "afternoon": ["14:30", "16:15"],
    "evening": ["20:30"],
}


def _require_dict(value: object, field: str) -> dict:
    if not isinstance(value, dict):
        raise ToolError("BAD_INPUT", f"{field} must be an object.")
    return value


def _meals(city: dict, dietary: str, pace: str) -> list[dict]:
    style = "vegetarian" if normalize_dietary(dietary) in {"vegetarian", "vegan"} else "standard"
    meals = [dict(item) for item in city["meals"][style]]
    if pace == "relaxed":
        meals[2]["cost_usd"] += 8
        meals[2]["notes"] += " Dinner is a longer sitting because the pace is relaxed."
    elif pace == "fast":
        meals[2]["cost_usd"] = max(10, meals[2]["cost_usd"] - 4)
        meals[2]["notes"] += " Dinner stays simple because the pace is fast."
    suffix = dietary_note(dietary)
    for meal in meals:
        meal["notes"] = meal["notes"] + suffix
    return meals


def _interest_match(activity: dict, interests: list[str]) -> bool:
    wants = {item.casefold() for item in interests}
    if wants & {"sightseeing", "general", "anything"}:
        return True
    tags = {tag.casefold() for tag in activity.get("tags", [])}
    return bool(wants & tags)


def _select_activities(
    activities: list[dict],
    interests: list[str],
    slots: int,
    spending_mode: str,
    activity_budget: int,
) -> list[dict]:
    def sort_key(activity: dict) -> tuple:
        matched = 0 if _interest_match(activity, interests) else 1
        highlight = 0 if activity.get("highlight") else 1
        if spending_mode == "economy":
            return (matched, activity["cost_usd"], highlight, activity["name"])
        return (matched, highlight, activity["name"])

    ranked = sorted(activities, key=sort_key)
    if spending_mode == "value":
        return ranked[:slots]
    chosen: list[dict] = []
    spent = 0
    for activity in ranked:
        if len(chosen) >= slots:
            break
        cost = activity["cost_usd"]
        if spent + cost <= activity_budget:
            chosen.append(activity)
            spent += cost
    return chosen


def _take(pool: list[dict], weather: dict, count: int, prefer_slot: str) -> list[dict]:
    def sort_key(activity: dict) -> tuple:
        indoor_rank = 0 if (not weather["indoor_preferred"] or activity["indoor"]) else 1
        slot_rank = 0 if activity.get("slot") == prefer_slot else 1
        return (indoor_rank, slot_rank)

    ordered = sorted(pool, key=sort_key)
    picked = ordered[:count]
    picked_ids = {activity["id"] for activity in picked}
    pool[:] = [activity for activity in pool if activity["id"] not in picked_ids]
    return picked


def _meal_block(meal: dict, time: str) -> dict:
    return {
        "time": time,
        "kind": "meal",
        "name": meal["name"],
        "notes": meal["notes"],
        "cost_usd": meal["cost_usd"],
    }


def _activity_block(activity: dict, time: str, raining: bool) -> dict:
    notes = f"{activity['blurb']} About {activity['duration_hours']} hours."
    if raining and not activity["indoor"]:
        notes += " Rain is likely; bring a compact umbrella."
    return {
        "time": time,
        "kind": "activity",
        "name": activity["name"],
        "notes": notes,
        "cost_usd": activity["cost_usd"],
    }


def _free_block(time: str, destination: str, pace: str) -> dict:
    if pace == "relaxed":
        notes = "Left open on purpose. A relaxed day keeps one planned stop and time to wander."
    elif pace == "fast":
        notes = "A spare hour if an earlier stop runs long."
    else:
        notes = "Unscheduled time in the neighborhood."
    return {
        "time": time,
        "kind": "free",
        "name": f"Open time in {destination}",
        "notes": notes,
        "cost_usd": 0,
    }


def _place_full_day(activities: list[dict], raining: bool) -> list[dict]:
    """Spread stops across the day.

    Two sights that both prefer the morning still cannot both happen before
    lunch when each one takes a couple of hours. Evening is reserved for
    activities tagged that way.
    """
    if not activities:
        return []
    if len(activities) == 1:
        slot = activities[0].get("slot") if activities[0].get("slot") in SLOT_TIMES else "afternoon"
        return [_activity_block(activities[0], SLOT_TIMES[slot][0], raining)]

    evening = [activity for activity in activities if activity.get("slot") == "evening"]
    daytime = [activity for activity in activities if activity.get("slot") != "evening"]
    assigned: list[tuple[str, dict]] = []
    if len(daytime) == 1:
        slot = daytime[0].get("slot") if daytime[0].get("slot") in {"morning", "afternoon"} else "afternoon"
        assigned.append((slot, daytime[0]))
    else:
        for index, activity in enumerate(daytime):
            preferred = activity.get("slot")
            if index == 0:
                slot = preferred if preferred in {"morning", "afternoon"} else "morning"
            elif index == 1:
                slot = "afternoon" if assigned[0][0] == "morning" else "morning"
            else:
                slot = "afternoon"
            assigned.append((slot, activity))
    assigned.extend(("evening", activity) for activity in evening)

    used = {slot: 0 for slot in SLOT_TIMES}
    blocks = []
    for slot, activity in assigned:
        options = SLOT_TIMES[slot]
        time = options[min(used[slot], len(options) - 1)]
        used[slot] += 1
        blocks.append(_activity_block(activity, time, raining))
    return blocks


def _title(role: str, activities: list[dict], destination: str) -> str:
    if not activities:
        if role == "arrival":
            return f"Arrive in {destination}"
        if role == "departure":
            return "Departure day"
        return f"Unhurried day in {destination}"
    first = activities[0].get("short_name") or activities[0]["name"]
    if role == "arrival":
        return f"Arrive and see {first}"
    if role == "departure":
        return f"Last morning: {first}"
    if len(activities) == 1:
        return first
    second = activities[1].get("short_name") or activities[1]["name"]
    return f"{first} and {second}"


def _lodging_block(hotel: dict, rooms: int, cost: int, time: str, checkout: bool) -> dict:
    if checkout:
        return {
            "time": time,
            "kind": "lodging",
            "name": f"Check out of {hotel['name']}",
            "notes": hotel["summary"],
            "cost_usd": 0,
        }
    room_word = "room" if rooms == 1 else "rooms"
    return {
        "time": time,
        "kind": "lodging",
        "name": f"Stay at {hotel['name']}",
        "notes": f"{rooms} {room_word} at ${hotel['nightly_usd']} per night. {hotel['summary']}",
        "cost_usd": cost,
    }


def day_planner(
    destination: str,
    origin: str,
    start_date: str,
    end_date: str,
    budget: int,
    travelers: int,
    pace: str,
    interests: list[str],
    dietary: str,
    spending_mode: str,
    flight: dict,
    hotel: dict,
    activities: list[dict],
    weather: list[dict],
) -> dict:
    """Assemble the itinerary. Over-budget plans are returned with within_budget false."""
    city = resolve_city(destination)
    if city is None:
        raise ToolError("BAD_INPUT", f"day_planner has no meal table for {destination!r}.")
    if pace not in PACE_FULL:
        raise ToolError("BAD_INPUT", "pace must be relaxed, moderate, or fast.")
    if spending_mode not in {"value", "economy"}:
        raise ToolError("BAD_INPUT", "spending_mode must be value or economy.")
    if isinstance(budget, bool) or not isinstance(budget, int) or budget <= 0:
        raise ToolError("BAD_INPUT", "budget must be a positive whole number of US dollars.")
    if isinstance(travelers, bool) or not isinstance(travelers, int) or not 1 <= travelers <= 6:
        raise ToolError("BAD_INPUT", "travelers must be an integer from 1 to 6.")
    if not isinstance(interests, list):
        raise ToolError("BAD_INPUT", "interests must be a list.")
    if not isinstance(dietary, str) or not dietary.strip():
        raise ToolError("BAD_INPUT", "dietary must be a non-empty string.")
    flight = _require_dict(flight, "flight")
    hotel = _require_dict(hotel, "hotel")
    if not isinstance(activities, list) or not all(isinstance(item, dict) for item in activities):
        raise ToolError("BAD_INPUT", "activities must be a list of objects.")
    for activity in activities:
        for field in ("id", "name", "cost_usd", "duration_hours", "indoor", "blurb"):
            if field not in activity:
                raise ToolError("BAD_INPUT", f"Each activity needs {field}.")
    if not isinstance(weather, list) or not weather or not all(isinstance(item, dict) for item in weather):
        raise ToolError("BAD_INPUT", "weather must be a non-empty list of forecast days.")

    start = parse_iso_date(start_date, "start_date")
    end = parse_iso_date(end_date, "end_date")
    dates = trip_dates(start, end)
    if [day.isoformat() for day in dates] != [item.get("date") for item in weather]:
        raise ToolError("BAD_INPUT", "weather days must match start_date through end_date.")

    for field in ("id", "summary", "origin_airport", "destination_airport", "stops", "cabin", "total_usd", "price_per_person_usd"):
        if field not in flight:
            raise ToolError("BAD_INPUT", f"flight.{field} is required.")
    for field in ("id", "name", "neighborhood", "nightly_usd", "rating", "max_guests", "summary"):
        if field not in hotel:
            raise ToolError("BAD_INPUT", f"hotel.{field} is required.")
    if flight["total_usd"] != flight["price_per_person_usd"] * travelers:
        raise ToolError("BAD_INPUT", "flight.total_usd does not match price_per_person_usd times travelers.")
    if hotel["max_guests"] < 1:
        raise ToolError("BAD_INPUT", "hotel.max_guests must be at least 1.")

    nights = (end - start).days
    rooms = math.ceil(travelers / hotel["max_guests"])
    nightly_total = hotel["nightly_usd"] * rooms
    meals = _meals(city, dietary, pace)
    food_per_day = sum(meal["cost_usd"] for meal in meals)
    transport_per_day = city["daily_transport_usd"]
    fixed = flight["total_usd"] + nightly_total * nights + food_per_day * len(dates) + transport_per_day * len(dates)
    activity_budget = max(0, budget - fixed)

    full_days = max(0, len(dates) - 2)
    slot_count = PACE_EDGE[pace] + full_days * PACE_FULL[pace] + PACE_EDGE[pace]
    selected = _select_activities(activities, interests, slot_count, spending_mode, activity_budget)
    pool = list(selected)

    traveler_word = "traveler" if travelers == 1 else "travelers"
    room_word = "room" if rooms == 1 else "rooms"
    days = []
    for index, current in enumerate(dates):
        forecast = weather[index]
        raining = bool(forecast.get("indoor_preferred"))
        if index == 0:
            role = "arrival"
            wanted = PACE_EDGE[pace]
            chosen = _take(pool, forecast, wanted, "evening")
        elif index == len(dates) - 1:
            role = "departure"
            wanted = PACE_EDGE[pace]
            chosen = _take(pool, forecast, wanted, "morning")
        else:
            role = "full"
            wanted = PACE_FULL[pace]
            chosen = _take(pool, forecast, wanted, "morning")

        blocks: list[dict] = []
        if role == "arrival":
            blocks.append(_meal_block(meals[0], "07:30"))
            blocks.append(_meal_block(meals[1], "11:30"))
            blocks.append(
                {
                    "time": "15:00",
                    "kind": "transit",
                    "name": f"Arrive at {flight['destination_airport']} and transfer to {city['name']}",
                    "notes": f"{flight['summary']}. {flight.get('transfer_note', city['transfer_note'])} The round-trip fare is counted on this line.",
                    "cost_usd": flight["total_usd"],
                }
            )
            blocks.append(
                {
                    "time": "16:30",
                    "kind": "transport",
                    "name": "Local transit",
                    "notes": f"Day pass and short rides, ${transport_per_day}. The airport transfer is covered by this allowance.",
                    "cost_usd": transport_per_day,
                }
            )
            blocks.append(
                _lodging_block(hotel, rooms, 0, "17:00", checkout=False)
                | {"name": f"Check in at {hotel['name']}", "cost_usd": 0}
            )
            evening_activity = bool(chosen and chosen[0].get("slot") == "evening")
            if not chosen:
                blocks.append(_free_block("18:00", city["name"], pace))
                blocks.append(_meal_block(meals[2], "19:30"))
                stay_time = "21:00"
            elif evening_activity:
                blocks.append(_meal_block(meals[2], "19:00"))
                blocks.append(_activity_block(chosen[0], "20:30", raining))
                stay_time = "22:30"
            else:
                blocks.append(_activity_block(chosen[0], "18:00", raining))
                blocks.append(_meal_block(meals[2], "19:30"))
                stay_time = "21:00"
            blocks.append(_lodging_block(hotel, rooms, nightly_total, stay_time, checkout=False))
        elif role == "departure":
            blocks.append(_meal_block(meals[0], "07:30"))
            blocks.append(
                {
                    "time": "08:15",
                    "kind": "transport",
                    "name": "Local transit",
                    "notes": f"Morning rides and the ride toward the airport, ${transport_per_day}.",
                    "cost_usd": transport_per_day,
                }
            )
            if chosen:
                blocks.append(_activity_block(chosen[0], "09:00", raining))
            else:
                blocks.append(_free_block("09:00", city["name"], pace))
            blocks.append(_lodging_block(hotel, rooms, 0, "11:00", checkout=True))
            blocks.append(_meal_block(meals[1], "11:30"))
            blocks.append(
                {
                    "time": "12:30",
                    "kind": "transit",
                    "name": f"Transfer to {flight['destination_airport']} and fly to {flight['origin_airport']}",
                    "notes": "The return flight is included in the round-trip fare already counted on the arrival day.",
                    "cost_usd": 0,
                }
            )
            dinner = _meal_block(meals[2], "17:00")
            dinner["notes"] += " Counted on the travel day, before boarding."
            blocks.append(dinner)
        else:
            blocks.append(_meal_block(meals[0], "08:00"))
            blocks.append(
                {
                    "time": "08:40",
                    "kind": "transport",
                    "name": "Local transit",
                    "notes": f"Bus, subway, or a short taxi, ${transport_per_day} set aside for the day.",
                    "cost_usd": transport_per_day,
                }
            )
            activity_blocks = _place_full_day(chosen, raining)
            if pace == "relaxed" and len(activity_blocks) <= 1:
                blocks.append(_free_block("16:15", city["name"], pace))
            blocks.extend(activity_blocks)
            blocks.append(_meal_block(meals[1], "12:30"))
            blocks.append(_meal_block(meals[2], "19:00"))
            blocks.append(_lodging_block(hotel, rooms, nightly_total, "21:30", checkout=False))
            used_times = {block["time"] for block in blocks}
            if len(chosen) < wanted and "16:15" not in used_times:
                blocks.append(_free_block("16:15", city["name"], pace))
            blocks.sort(key=lambda block: block["time"])

        if raining:
            note = "Rain is likely, so indoor stops are scheduled first."
        else:
            note = "The forecast is comfortable for outdoor stops."
        day_cost = sum(block["cost_usd"] for block in blocks)
        short_by_name = {activity["name"]: activity.get("short_name") or activity["name"] for activity in chosen}
        titled = [
            {"name": short_by_name.get(block["name"], block["name"]), "short_name": short_by_name.get(block["name"], block["name"])}
            for block in blocks
            if block["kind"] == "activity"
        ]
        days.append(
            {
                "date": current.isoformat(),
                "weekday": current.strftime("%A"),
                "title": _title(role, titled, city["name"]),
                "weather": forecast.get("summary", ""),
                "note": note,
                "blocks": blocks,
                "day_cost_usd": day_cost,
            }
        )

    def _sum(kind: str) -> int:
        return sum(block["cost_usd"] for day in days for block in day["blocks"] if block["kind"] == kind)

    flights = _sum("transit")
    lodging = _sum("lodging")
    activity_total = _sum("activity")
    food = _sum("meal")
    local_transport = _sum("transport")
    total = flights + lodging + activity_total + food + local_transport
    remaining = budget - total
    within = total <= budget
    mode_text = "the cheaper room and only activities that fit" if spending_mode == "economy" else "the higher-rated room"
    if within:
        summary = (
            f"{len(dates)} days in {city['name']} from {origin}, {start.isoformat()} to {end.isoformat()}, "
            f"at a {pace} pace for {travelers} {traveler_word}. "
            f"Stay at {hotel['name']} in {hotel['neighborhood']} ({nights} nights, {rooms} {room_word}). "
            f"The plan comes to ${total} of the ${budget} budget, with ${remaining} left."
        )
    else:
        summary = (
            f"{len(dates)} days in {city['name']} using {mode_text} comes to ${total}, "
            f"which is ${total - budget} over the ${budget} budget."
        )
    assumptions = [
        "Airfare, rooms, activities, meals, and local transit are deterministic mock prices, not live quotes.",
        "The budget is the whole-party total in US dollars.",
        f"The party is {travelers} {traveler_word} in {rooms} {room_word}.",
        "Meal prices are daily allowances chosen for the dietary preference, not restaurant reservations.",
        city["transfer_note"],
    ]
    itinerary = {
        "destination": city["name"],
        "origin": origin,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "travelers": travelers,
        "pace": pace,
        "interests": list(interests),
        "dietary": dietary,
        "spending_mode": spending_mode,
        "summary": summary,
        "flight": {
            "id": flight["id"],
            "summary": flight["summary"],
            "origin_airport": flight["origin_airport"],
            "destination_airport": flight["destination_airport"],
            "stops": flight["stops"],
            "cabin": flight["cabin"],
            "total_usd": flight["total_usd"],
            "price_per_person_usd": flight["price_per_person_usd"],
        },
        "lodging": {
            "id": hotel["id"],
            "name": hotel["name"],
            "neighborhood": hotel["neighborhood"],
            "nightly_usd": hotel["nightly_usd"],
            "nights": nights,
            "rooms": rooms,
            "rating": hotel["rating"],
            "total_usd": lodging,
        },
        "days": days,
        "budget": {
            "currency": "USD",
            "limit": budget,
            "flights": flights,
            "lodging": lodging,
            "activities": activity_total,
            "food": food,
            "local_transport": local_transport,
            "total": total,
            "remaining": remaining,
            "within_budget": within,
        },
        "assumptions": assumptions,
    }
    problems = itinerary_problems(
        itinerary,
        {
            "budget": budget,
            "dates": {"start": start.isoformat(), "end": end.isoformat()},
        },
        require_within_budget=False,
    )
    if problems:
        raise RuntimeError("day_planner produced an invalid itinerary: " + " ".join(problems))
    return {"itinerary": itinerary, "source": "mock"}
