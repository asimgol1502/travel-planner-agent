"""Deterministic stand-in for the LLM.

It only chooses the next action from the trip and the observations so far.
The agent loop is what calls the tools.
"""

from __future__ import annotations

import copy
from datetime import date

from travel_planner.decisions import Decision, clarify, finish, tool_call
from travel_planner.util import coerce_budget

# Neighborhoods a traveler might ask for first. They are tips, not prices.
# The hotel tool often returns no rooms there once the nightly cap is applied.
NEIGHBORHOOD_TIPS = {
    "Kyoto": "Gion",
    "Lisbon": "Alfama",
}

STRICT_RATING = 4.7
BROAD_RATING = 3.5


class OfflineTravelModel:
    """Chooses the next tool call, a cheaper replan, or a clarifying question."""

    name = "offline-deterministic"

    def next_action(self, trip: dict, history: list[dict]) -> Decision:
        question = _input_question(trip)
        if question is not None:
            return question

        weather = _successes(history, "weather_lookup")
        if not weather:
            errors = _failures(history, "weather_lookup")
            if errors:
                return _question_for_error("weather_lookup", errors[-1], trip)
            dates = trip["dates"]
            return tool_call(
                "I'll start with the forecast so rainy days can prefer indoor stops.",
                "weather_lookup",
                {
                    "destination": trip["destination"],
                    "start_date": dates["start"],
                    "end_date": dates["end"],
                },
            )

        forecast = weather[-1]["result"]
        destination = forecast["destination"]
        start_date = forecast["start_date"]
        end_date = forecast["end_date"]
        budget = coerce_budget(trip["budget"])
        assert budget is not None and budget > 0
        travelers = trip.get("travelers", 1)
        origin = trip.get("origin", "New York (JFK)")
        preferences = trip["preferences"]

        flight_decision = _flight_decision(
            history,
            origin=origin,
            destination=destination,
            start_date=start_date,
            end_date=end_date,
            travelers=travelers,
            budget=budget,
            trip=trip,
        )
        if isinstance(flight_decision, Decision):
            return flight_decision
        flight = flight_decision

        nights = (date.fromisoformat(end_date) - date.fromisoformat(start_date)).days
        remaining_after_flight = budget - flight["total_usd"]
        max_nightly = remaining_after_flight // nights
        if max_nightly < 1:
            return clarify(
                "The flight leaves less than a dollar a night for a room, so I should stop and ask.",
                (
                    f"The cheapest flight I can use is ${flight['total_usd']} ({flight['summary']}). "
                    f"After that, ${remaining_after_flight} is left for {nights} nights, which is not enough for a room. "
                    "What budget should I use, or should the trip be shorter?"
                ),
            )

        hotel_decision = _hotel_decision(
            history,
            destination=destination,
            start_date=start_date,
            end_date=end_date,
            travelers=travelers,
            max_nightly=max_nightly,
            trip=trip,
        )
        if isinstance(hotel_decision, Decision):
            return hotel_decision
        hotels = hotel_decision

        attraction_decision = _attraction_decision(history, destination, preferences["interests"], trip)
        if isinstance(attraction_decision, Decision):
            return attraction_decision
        activities = attraction_decision

        return _planner_decision(
            history,
            trip=trip,
            origin=origin,
            destination=destination,
            start_date=start_date,
            end_date=end_date,
            budget=budget,
            travelers=travelers,
            preferences=preferences,
            flight=flight,
            hotels=hotels,
            activities=activities,
            weather=forecast["days"],
        )


def _input_question(trip: dict) -> Decision | None:
    if not isinstance(trip, dict):
        return clarify(
            "The request is not an object, so I can't choose a tool yet.",
            "Send the trip as a JSON object with destination, dates, budget, and preferences.",
        )
    destination = trip.get("destination")
    if not isinstance(destination, str) or not destination.strip():
        return clarify("The destination is missing.", "Which city should I plan?")
    dates = trip.get("dates")
    if not isinstance(dates, dict) or not isinstance(dates.get("start"), str) or not isinstance(dates.get("end"), str):
        return clarify(
            "The dates are missing, so I can't call the weather tool yet.",
            "I need dates.start and dates.end as YYYY-MM-DD strings.",
        )
    if "budget" not in trip:
        return clarify("The budget is missing.", "What is the total budget in US dollars?")
    budget = coerce_budget(trip.get("budget"))
    if budget is None:
        return clarify(
            "The budget is not a whole number of dollars.",
            "The budget needs to be a whole number of US dollars. What should I use?",
        )
    if budget <= 0:
        return clarify(
            "A zero or negative budget cannot pay for the trip.",
            "The budget has to be a positive number of US dollars. What should I use?",
        )
    preferences = trip.get("preferences")
    if not isinstance(preferences, dict):
        return clarify(
            "Preferences are missing.",
            "I need preferences.pace, preferences.interests, and preferences.dietary.",
        )
    pace = preferences.get("pace")
    if pace not in {"relaxed", "moderate", "fast"}:
        return clarify(
            f"Pace {pace!r} is not one of the three paces I can schedule.",
            "Pace must be relaxed, moderate, or fast. Which do you want?",
        )
    interests = preferences.get("interests")
    if not isinstance(interests, list) or not interests or not all(isinstance(item, str) and item.strip() for item in interests):
        return clarify(
            "I need at least one interest before I look up activities.",
            "List at least one interest, for example temples, food, or museums.",
        )
    dietary = preferences.get("dietary")
    if not isinstance(dietary, str) or not dietary.strip():
        return clarify(
            "Dietary preference is missing.",
            "Any dietary needs? You can say none.",
        )
    travelers = trip.get("travelers", 1)
    if isinstance(travelers, bool) or not isinstance(travelers, int) or not 1 <= travelers <= 6:
        return clarify(
            "The traveler count is outside the range I can book.",
            "How many travelers? I can plan for 1 to 6.",
        )
    origin = trip.get("origin", "New York (JFK)")
    if not isinstance(origin, str) or not origin.strip():
        return clarify("The origin is blank.", "Which city are you flying from? New York (JFK) works with this catalog.")
    return None


def _flight_decision(history, *, origin, destination, start_date, end_date, travelers, budget, trip):
    observations = _observations(history, "flight_lookup")
    blocking = [item for item in observations if not item["ok"] and item["error"]["code"] in {"BAD_INPUT", "UNKNOWN_ORIGIN", "UNKNOWN_DESTINATION"}]
    if blocking:
        return _question_for_error("flight_lookup", blocking[-1], trip)

    nonstop_tried = any(item["arguments"].get("max_stops") == 0 for item in observations)
    onestop_tried = any(item["arguments"].get("max_stops", 0) >= 1 for item in observations)
    offers = [offer for item in observations if item["ok"] for offer in item["result"]["offers"]]

    if not nonstop_tried:
        return tool_call(
            f"Next I need a round-trip fare from {origin} to {destination}. I'll ask for nonstop economy first.",
            "flight_lookup",
            _flight_args(origin, destination, start_date, end_date, travelers, max_stops=0),
        )

    if not offers and not onestop_tried:
        message = _last_failure_message(observations)
        return tool_call(
            f"No nonstop economy flight came back ({message}). I'll allow one stop and search again.",
            "flight_lookup",
            _flight_args(origin, destination, start_date, end_date, travelers, max_stops=1),
        )

    if not offers:
        return clarify(
            "Both the nonstop and one-stop searches came back empty, so I should ask for a different route.",
            (
                f"I couldn't find a flight from {origin} to {destination} on those dates. "
                "Want a different origin, destination, or date range?"
            ),
        )

    cheapest = min(offers, key=lambda offer: (offer["total_usd"], offer["stops"], offer["id"]))
    if cheapest["total_usd"] > budget and not onestop_tried:
        return tool_call(
            (
                f"The best fare so far is ${cheapest['total_usd']}, over the ${budget} budget. "
                "I'll check one-stop flights before I give up."
            ),
            "flight_lookup",
            _flight_args(origin, destination, start_date, end_date, travelers, max_stops=1),
        )
    if cheapest["total_usd"] > budget:
        return clarify(
            f"The cheapest fare is ${cheapest['total_usd']}, which is already over the ${budget} budget.",
            (
                f"The cheapest round trip I found is ${cheapest['total_usd']} ({cheapest['summary']}), "
                f"which is already over your ${budget} budget. "
                "What total budget should I use, or should I change the destination?"
            ),
        )
    return cheapest


def _hotel_decision(history, *, destination, start_date, end_date, travelers, max_nightly, trip):
    observations = _observations(history, "hotel_lookup")
    blocking = [item for item in observations if not item["ok"] and item["error"]["code"] in {"BAD_INPUT", "UNKNOWN_DESTINATION"}]
    if blocking:
        return _question_for_error("hotel_lookup", blocking[-1], trip)

    successes = [item for item in observations if item["ok"]]
    strict_tried = any(item["arguments"].get("neighborhood") for item in observations)
    broad_tried = any(not item["arguments"].get("neighborhood") for item in observations)
    tip = NEIGHBORHOOD_TIPS.get(destination)

    if not observations:
        if tip:
            return tool_call(
                (
                    f"I'll look in {tip} first, rating at least {STRICT_RATING}, "
                    f"capped at ${max_nightly} a night so meals and transit still fit."
                ),
                "hotel_lookup",
                {
                    "destination": destination,
                    "check_in": start_date,
                    "check_out": end_date,
                    "guests": travelers,
                    "max_nightly": max_nightly,
                    "min_rating": STRICT_RATING,
                    "neighborhood": tip,
                },
            )
        return _broad_hotel_call(destination, start_date, end_date, travelers, max_nightly)

    if not successes and strict_tried and not broad_tried:
        message = _last_failure_message(observations)
        return tool_call(
            f"The neighborhood search returned no rooms ({message}). I'll drop the neighborhood and accept a lower rating.",
            "hotel_lookup",
            {
                "destination": destination,
                "check_in": start_date,
                "check_out": end_date,
                "guests": travelers,
                "max_nightly": max_nightly,
                "min_rating": BROAD_RATING,
            },
        )

    if not successes:
        return clarify(
            "The wider hotel search also returned nothing, so the budget cannot buy a room.",
            (
                f"I couldn't find lodging in {destination} at ${max_nightly} a night or less. "
                "Should I raise the budget, shorten the stay, or change the destination?"
            ),
        )
    return successes[-1]["result"]["hotels"]


def _broad_hotel_call(destination, start_date, end_date, travelers, max_nightly) -> Decision:
    return tool_call(
        f"I'll search {destination} for a room at ${max_nightly} a night or less.",
        "hotel_lookup",
        {
            "destination": destination,
            "check_in": start_date,
            "check_out": end_date,
            "guests": travelers,
            "max_nightly": max_nightly,
            "min_rating": BROAD_RATING,
        },
    )


def _attraction_decision(history, destination, interests, trip):
    observations = _observations(history, "attraction_lookup")
    blocking = [item for item in observations if not item["ok"] and item["error"]["code"] in {"BAD_INPUT", "UNKNOWN_DESTINATION"}]
    if blocking:
        return _question_for_error("attraction_lookup", blocking[-1], trip)

    successes = [item for item in observations if item["ok"]]
    if successes:
        return successes[-1]["result"]["activities"]

    broadened = any(_is_broad(item["arguments"].get("interests", [])) for item in observations)
    if not observations:
        listed = ", ".join(interests)
        return tool_call(
            f"I'll look up activities that match the interests: {listed}.",
            "attraction_lookup",
            {"destination": destination, "interests": list(interests)},
        )
    if not broadened:
        message = _last_failure_message(observations)
        return tool_call(
            f"Those interests matched nothing ({message}). I'll broaden the search to sightseeing.",
            "attraction_lookup",
            {"destination": destination, "interests": ["sightseeing"]},
        )
    return []


def _planner_decision(
    history,
    *,
    trip,
    origin,
    destination,
    start_date,
    end_date,
    budget,
    travelers,
    preferences,
    flight,
    hotels,
    activities,
    weather,
):
    plans = _successes(history, "day_planner")
    modes = [item["arguments"].get("spending_mode") for item in _observations(history, "day_planner")]
    nice = max(hotels, key=lambda hotel: (hotel["rating"], -hotel["nightly_usd"], hotel["id"]))
    cheap = min(hotels, key=lambda hotel: (hotel["nightly_usd"], -hotel["rating"], hotel["id"]))

    if "value" not in modes:
        return _plan_call(
            thought=(
                f"I have the forecast, a ${flight['total_usd']} flight, {len(hotels)} hotels, "
                f"and {len(activities)} activities. I'll ask the day planner for a value itinerary at {nice['name']}."
            ),
            spending_mode="value",
            hotel=nice,
            origin=origin,
            destination=destination,
            start_date=start_date,
            end_date=end_date,
            budget=budget,
            travelers=travelers,
            preferences=preferences,
            flight=flight,
            activities=activities,
            weather=weather,
        )

    latest = plans[-1]["result"]["itinerary"] if plans else None
    if latest is None:
        errors = _failures(history, "day_planner")
        if errors:
            return _question_for_error("day_planner", errors[-1], trip)
        return clarify(
            "The day planner did not return a plan.",
            "The day planner failed before it could build the trip. Want to try different dates?",
        )

    breakdown = latest["budget"]
    if breakdown["within_budget"] and breakdown["total"] <= breakdown["limit"]:
        return finish(
            (
                f"The {latest['spending_mode']} plan is ${breakdown['total']} of the ${breakdown['limit']} budget, "
                f"with ${breakdown['remaining']} left. I'll stop and submit it."
            ),
            copy.deepcopy(latest),
        )

    if "economy" not in modes:
        if cheap["id"] != nice["id"]:
            thought = (
                f"The value plan totals ${breakdown['total']}, which is ${breakdown['total'] - breakdown['limit']} "
                f"over the ${breakdown['limit']} budget. I'll replan in economy mode at {cheap['name']} "
                f"(${cheap['nightly_usd']} per night) instead of {nice['name']}."
            )
        else:
            thought = (
                f"The value plan totals ${breakdown['total']}, over the ${breakdown['limit']} budget. "
                "The hotel list has no cheaper room, so I'll keep the same room and drop paid activities that do not fit."
            )
        return _plan_call(
            thought=thought,
            spending_mode="economy",
            hotel=cheap,
            origin=origin,
            destination=destination,
            start_date=start_date,
            end_date=end_date,
            budget=budget,
            travelers=travelers,
            preferences=preferences,
            flight=flight,
            activities=activities,
            weather=weather,
        )

    over_by = breakdown["total"] - breakdown["limit"]
    return clarify(
        f"Even the economy plan is ${over_by} over budget. I should stop and ask for a higher budget.",
        (
            f"Even the cheaper plan is ${breakdown['total']} against a ${breakdown['limit']} budget "
            f"(${over_by} over). Flights ${breakdown['flights']}, lodging ${breakdown['lodging']}, "
            f"food ${breakdown['food']}, local transport ${breakdown['local_transport']}, "
            f"activities ${breakdown['activities']}. "
            f"Raise the budget to at least ${breakdown['total']}, or shorten the trip."
        ),
    )


def _plan_call(*, thought, spending_mode, hotel, origin, destination, start_date, end_date, budget, travelers, preferences, flight, activities, weather) -> Decision:
    return tool_call(
        thought,
        "day_planner",
        {
            "destination": destination,
            "origin": origin,
            "start_date": start_date,
            "end_date": end_date,
            "budget": budget,
            "travelers": travelers,
            "pace": preferences["pace"],
            "interests": list(preferences["interests"]),
            "dietary": preferences["dietary"],
            "spending_mode": spending_mode,
            "flight": copy.deepcopy(flight),
            "hotel": copy.deepcopy(hotel),
            "activities": copy.deepcopy(activities),
            "weather": copy.deepcopy(weather),
        },
    )


def _flight_args(origin, destination, start_date, end_date, travelers, max_stops: int) -> dict:
    return {
        "origin": origin,
        "destination": destination,
        "depart_date": start_date,
        "return_date": end_date,
        "passengers": travelers,
        "cabin": "economy",
        "max_stops": max_stops,
    }


def _question_for_error(tool: str, observation: dict, trip: dict) -> Decision:
    error = observation["error"]
    code = error["code"]
    message = error["message"]
    destination = trip.get("destination")
    if code == "UNKNOWN_DESTINATION":
        return clarify(
            f"{tool} has no data for {destination!r}. I should ask which city to use.",
            (
                f"I don't have planning data for {destination!r}. "
                "Which city should I use instead? I can build a full itinerary for Kyoto or Lisbon."
            ),
        )
    if code == "UNKNOWN_ORIGIN":
        origin = trip.get("origin")
        return clarify(
            f"{tool} does not know the origin {origin!r}.",
            f"I can't look up flights from {origin!r}. Which departure city should I use? New York (JFK) works with this catalog.",
        )
    if code == "BAD_INPUT":
        return clarify(
            f"{tool} rejected the arguments ({message}). I should ask for a correction instead of guessing.",
            f"I need a correction before I can plan. {message}",
        )
    return clarify(
        f"{tool} returned {code}. I can't recover without a different request.",
        f"{message} How should I change the trip?",
    )


def _observations(history: list[dict], tool: str) -> list[dict]:
    return [event for event in history if event.get("kind") == "observation" and event.get("tool") == tool]


def _successes(history: list[dict], tool: str) -> list[dict]:
    return [event for event in _observations(history, tool) if event.get("ok")]


def _failures(history: list[dict], tool: str) -> list[dict]:
    return [event for event in _observations(history, tool) if not event.get("ok")]


def _last_failure_message(observations: list[dict]) -> str:
    for event in reversed(observations):
        if not event.get("ok"):
            return event["error"]["message"]
    return "no results"


def _is_broad(interests: object) -> bool:
    if not isinstance(interests, list):
        return False
    return {str(item).casefold() for item in interests} <= {"sightseeing", "general", "anything"} and bool(interests)
