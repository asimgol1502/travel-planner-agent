"""Direct tests for tool errors and a couple of happy-path lookups."""

from travel_planner.errors import ToolError
from travel_planner.tools.attractions import attraction_lookup
from travel_planner.tools.flights import flight_lookup
from travel_planner.tools.hotels import hotel_lookup
from travel_planner.tools.weather import weather_lookup


def test_weather_rejects_unknown_city_and_bad_dates():
    try:
        weather_lookup("Atlantis", "2026-07-01", "2026-07-04")
    except ToolError as exc:
        assert exc.code == "UNKNOWN_DESTINATION"
    else:
        raise AssertionError("expected UNKNOWN_DESTINATION")

    try:
        weather_lookup("Kyoto", "2026-04-10", "2026-04-06")
    except ToolError as exc:
        assert exc.code == "BAD_INPUT"
    else:
        raise AssertionError("expected BAD_INPUT")


def test_weather_covers_every_date():
    result = weather_lookup("Kyoto", "2026-04-06", "2026-04-10")
    assert [day["date"] for day in result["days"]] == [
        "2026-04-06",
        "2026-04-07",
        "2026-04-08",
        "2026-04-09",
        "2026-04-10",
    ]
    assert result["source"] == "mock"
    assert any(day["indoor_preferred"] for day in result["days"])


def test_kyoto_has_no_nonstop_and_lisbon_does():
    try:
        flight_lookup("New York (JFK)", "Kyoto", "2026-04-06", "2026-04-10", 1, cabin="economy", max_stops=0)
    except ToolError as exc:
        assert exc.code == "NO_RESULTS"
    else:
        raise AssertionError("expected no nonstop to Kyoto")

    kyoto = flight_lookup("JFK", "Kyoto", "2026-04-06", "2026-04-10", 1, max_stops=1)
    assert kyoto["offers"][0]["total_usd"] == 1100
    assert kyoto["offers"][0]["stops"] == 1

    lisbon = flight_lookup("New York (JFK)", "Lisbon", "2026-06-12", "2026-06-15", 1, max_stops=0)
    assert lisbon["offers"][0]["total_usd"] == 680
    assert lisbon["offers"][0]["stops"] == 0


def test_hotel_neighborhood_filter_can_miss():
    try:
        hotel_lookup("Kyoto", "2026-04-06", "2026-04-10", 1, max_nightly=212, min_rating=4.7, neighborhood="Gion")
    except ToolError as exc:
        assert exc.code == "NO_RESULTS"
    else:
        raise AssertionError("expected no Gion room under the cap")

    found = hotel_lookup("Kyoto", "2026-04-06", "2026-04-10", 1, max_nightly=212, min_rating=3.5)
    names = {hotel["name"] for hotel in found["hotels"]}
    assert "Kyoto Station Inn" in names
    assert "Downtown Machiya Hotel" in names
    assert "Gion Garden Ryokan" not in names


def test_unknown_interest_has_no_activities():
    try:
        attraction_lookup("Kyoto", ["scuba"])
    except ToolError as exc:
        assert exc.code == "NO_RESULTS"
    else:
        raise AssertionError("expected no scuba activities")

    found = attraction_lookup("Kyoto", ["temples"])
    assert found["activities"]
    assert all("temples" in activity["tags"] for activity in found["activities"])
