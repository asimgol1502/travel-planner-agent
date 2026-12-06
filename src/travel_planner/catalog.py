"""Deterministic mock catalog for the travel tools.

Prices are assignment fixtures, not live quotes. The agent still has to call
the tools; nothing here is scheduled until day_planner runs.
"""

from __future__ import annotations

CITY_ALIASES = {
    "kyoto": "Kyoto",
    "kyoto japan": "Kyoto",
    "lisbon": "Lisbon",
    "lisboa": "Lisbon",
    "lisbon portugal": "Lisbon",
}

ORIGIN_ALIASES = {
    "jfk": ("JFK", "New York"),
    "new york": ("JFK", "New York"),
    "new york (jfk)": ("JFK", "New York"),
    "nyc": ("JFK", "New York"),
}

# (origin airport, destination airport, stops, cabin) -> fare facts.
FLIGHTS: dict[tuple[str, str, int, str], dict] = {
    ("JFK", "KIX", 1, "economy"): {"price": 1100, "hours": 19.5, "via": "ORD"},
    ("JFK", "KIX", 1, "business"): {"price": 3400, "hours": 17.5, "via": "ORD"},
    ("JFK", "LIS", 0, "economy"): {"price": 680, "hours": 7.5, "via": None},
    ("JFK", "LIS", 1, "economy"): {"price": 590, "hours": 11.0, "via": "BOS"},
    ("JFK", "LIS", 0, "business"): {"price": 2400, "hours": 7.5, "via": None},
}

CONDITIONS = {
    "sunny": {"precip": 10, "indoor": False, "high_adj": 2},
    "partly cloudy": {"precip": 25, "indoor": False, "high_adj": 0},
    "cloudy": {"precip": 40, "indoor": False, "high_adj": -1},
    "rain": {"precip": 75, "indoor": True, "high_adj": -3},
}

CITIES: dict[str, dict] = {
    "Kyoto": {
        "name": "Kyoto",
        "airport": "KIX",
        "transfer_note": "Kansai Airport (KIX) to central Kyoto is about 75 minutes by Haruka express or airport bus.",
        "daily_transport_usd": 15,
        "climate": {
            4: {"high": 19, "low": 8, "pattern": ["partly cloudy", "sunny", "rain", "sunny", "cloudy"]},
            "default": {"high": 20, "low": 10, "pattern": ["partly cloudy", "sunny", "cloudy", "rain"]},
        },
        "meals": {
            "vegetarian": [
                {"name": "Tofu and miso breakfast", "notes": "Rice, tofu, pickles, and miso.", "cost_usd": 11},
                {"name": "Vegetable soba lunch", "notes": "Buckwheat noodles and greens.", "cost_usd": 15},
                {"name": "Vegetable dinner", "notes": "Shojin-ryori style set, no meat or fish.", "cost_usd": 16},
            ],
            "standard": [
                {"name": "Breakfast set", "notes": "Grilled fish, rice, and miso, or a bakery stop.", "cost_usd": 12},
                {"name": "Lunch set", "notes": "A teishoku plate near the next stop.", "cost_usd": 16},
                {"name": "Dinner", "notes": "An izakaya dinner.", "cost_usd": 22},
            ],
        },
        "hotels": [
            {
                "id": "gion-garden-ryokan",
                "name": "Gion Garden Ryokan",
                "neighborhood": "Gion",
                "nightly_usd": 360,
                "rating": 4.9,
                "max_guests": 2,
                "summary": "A small ryokan a few lanes off Hanamikoji. The rate is for the room, kaiseki not included.",
            },
            {
                "id": "downtown-machiya-hotel",
                "name": "Downtown Machiya Hotel",
                "neighborhood": "Downtown",
                "nightly_usd": 155,
                "rating": 4.4,
                "max_guests": 2,
                "summary": "A machiya-style hotel between Kawaramachi and the market streets.",
            },
            {
                "id": "kyoto-station-inn",
                "name": "Kyoto Station Inn",
                "neighborhood": "Kyoto Station",
                "nightly_usd": 92,
                "rating": 3.9,
                "max_guests": 2,
                "summary": "Compact rooms a short walk from Kyoto Station, the subway, and the airport train.",
            },
        ],
        "activities": [
            {
                "id": "fushimi-inari",
                "name": "Fushimi Inari Taisha",
                "short_name": "Fushimi Inari",
                "tags": ["temples", "sightseeing", "walking"],
                "cost_usd": 0,
                "duration_hours": 2.5,
                "indoor": False,
                "slot": "morning",
                "highlight": True,
                "blurb": "Walk the torii tunnels early, before the tour groups fill the mountain path.",
            },
            {
                "id": "kiyomizu-dera",
                "name": "Kiyomizu-dera",
                "short_name": "Kiyomizu-dera",
                "tags": ["temples", "sightseeing"],
                "cost_usd": 8,
                "duration_hours": 2,
                "indoor": False,
                "slot": "afternoon",
                "highlight": True,
                "blurb": "The wooden stage looks over the eastern hills. The lanes below are worth the walk down.",
            },
            {
                "id": "arashiyama",
                "name": "Arashiyama bamboo grove and Tenryu-ji",
                "short_name": "Arashiyama",
                "tags": ["gardens", "temples"],
                "cost_usd": 10,
                "duration_hours": 3,
                "indoor": False,
                "slot": "morning",
                "highlight": True,
                "blurb": "The bamboo grove is free; Tenryu-ji's garden is the part with a ticket.",
            },
            {
                "id": "philosophers-path",
                "name": "Philosopher's Path",
                "short_name": "Philosopher's Path",
                "tags": ["gardens", "walking"],
                "cost_usd": 0,
                "duration_hours": 2,
                "indoor": False,
                "slot": "afternoon",
                "highlight": False,
                "blurb": "A canal-side walk between Ginkaku-ji and Nanzen-ji. Stop whenever a side temple looks open.",
            },
            {
                "id": "nishiki",
                "name": "Nishiki Market tasting walk",
                "short_name": "Nishiki Market",
                "tags": ["food"],
                "cost_usd": 25,
                "duration_hours": 1.5,
                "indoor": True,
                "slot": "afternoon",
                "highlight": True,
                "blurb": "Pick vegetable tamagoyaki, tofu sweets, and pickled greens. Skip the seafood stalls.",
            },
            {
                "id": "tea-ceremony",
                "name": "Machikado tea ceremony",
                "short_name": "Tea ceremony",
                "tags": ["food", "culture"],
                "cost_usd": 38,
                "duration_hours": 1,
                "indoor": True,
                "slot": "afternoon",
                "highlight": True,
                "blurb": "A one-hour whisked-tea sitting with a sweet. The sweet is bean paste, so it stays vegetarian.",
            },
            {
                "id": "kyoto-museum",
                "name": "Kyoto National Museum",
                "short_name": "Kyoto National Museum",
                "tags": ["culture", "sightseeing"],
                "cost_usd": 10,
                "duration_hours": 2,
                "indoor": True,
                "slot": "afternoon",
                "highlight": False,
                "blurb": "A dry indoor backup when the hills are raining. Collections rotate.",
            },
            {
                "id": "nijo",
                "name": "Nijo Castle",
                "short_name": "Nijo Castle",
                "tags": ["history", "sightseeing"],
                "cost_usd": 15,
                "duration_hours": 1.5,
                "indoor": True,
                "slot": "morning",
                "highlight": False,
                "blurb": "Nightingale floors and a pine garden. Most of the route is under a roof.",
            },
            {
                "id": "gion-walk",
                "name": "Gion evening walk",
                "short_name": "Gion walk",
                "tags": ["culture", "walking"],
                "cost_usd": 0,
                "duration_hours": 1.5,
                "indoor": False,
                "slot": "evening",
                "highlight": False,
                "blurb": "Shirakawa canal and the side streets south of Shijo. Look, don't stop the people working.",
            },
        ],
    },
    "Lisbon": {
        "name": "Lisbon",
        "airport": "LIS",
        "transfer_note": "Lisbon Airport (LIS) to downtown is about 25 minutes by metro or rideshare.",
        "daily_transport_usd": 12,
        "climate": {
            6: {"high": 27, "low": 16, "pattern": ["sunny", "sunny", "partly cloudy", "sunny"]},
            "default": {"high": 21, "low": 12, "pattern": ["sunny", "partly cloudy", "cloudy", "sunny"]},
        },
        "meals": {
            "vegetarian": [
                {"name": "Fruit, bread, and coffee", "notes": "Ask for milk on the side.", "cost_usd": 10},
                {"name": "Vegetable prato do dia", "notes": "Many tascas will do a meatless plate if you ask.", "cost_usd": 14},
                {"name": "Vegetarian petiscos", "notes": "Cheese, peppers, and bread, skipping the grilled sardines.", "cost_usd": 18},
            ],
            "standard": [
                {"name": "Coffee and a pastel de nata", "notes": "Stand at the counter if the place is busy.", "cost_usd": 12},
                {"name": "Tasca lunch plate", "notes": "The grilled fish or the daily stew, plus a small side.", "cost_usd": 16},
                {"name": "Dinner near the hotel", "notes": "A short petiscos sitting, not a tasting menu.", "cost_usd": 20},
            ],
        },
        "hotels": [
            {
                "id": "alfama-miradouro-suites",
                "name": "Alfama Miradouro Suites",
                "neighborhood": "Alfama",
                "nightly_usd": 295,
                "rating": 4.8,
                "max_guests": 2,
                "summary": "A viewpoint suite above the cathedral. The stairs are part of the deal.",
            },
            {
                "id": "baixa-city-hotel",
                "name": "Baixa City Hotel",
                "neighborhood": "Baixa",
                "nightly_usd": 128,
                "rating": 4.3,
                "max_guests": 2,
                "summary": "A straightforward hotel on the grid, close to the Rossio metro.",
            },
            {
                "id": "intendente-guesthouse",
                "name": "Intendente Guesthouse",
                "neighborhood": "Intendente",
                "nightly_usd": 74,
                "rating": 3.8,
                "max_guests": 2,
                "summary": "A small guesthouse a few stops east of Baixa, with a quiet room and a simple breakfast nearby.",
            },
        ],
        "activities": [
            {
                "id": "senhora-do-monte",
                "name": "Miradouro da Senhora do Monte",
                "short_name": "Senhora do Monte",
                "tags": ["viewpoints", "sightseeing"],
                "cost_usd": 0,
                "duration_hours": 1.5,
                "indoor": False,
                "slot": "afternoon",
                "highlight": True,
                "blurb": "The high view over the castle and the river. Go before the light drops.",
            },
            {
                "id": "alfama-walk",
                "name": "Alfama and São Jorge walk",
                "short_name": "Alfama walk",
                "tags": ["sightseeing", "history", "walking"],
                "cost_usd": 0,
                "duration_hours": 3,
                "indoor": False,
                "slot": "morning",
                "highlight": True,
                "blurb": "Climb from the cathedral toward the castle walls. The castle grounds have a separate ticket if you go in.",
            },
            {
                "id": "tram-28",
                "name": "Tram 28 ride",
                "short_name": "Tram 28",
                "tags": ["sightseeing"],
                "cost_usd": 10,
                "duration_hours": 1,
                "indoor": True,
                "slot": "afternoon",
                "highlight": False,
                "blurb": "Ride a short section rather than the whole crowded loop. Have the transit card ready.",
            },
            {
                "id": "belem",
                "name": "Belém Tower and Jerónimos",
                "short_name": "Belém",
                "tags": ["history", "sightseeing"],
                "cost_usd": 18,
                "duration_hours": 3,
                "indoor": False,
                "slot": "morning",
                "highlight": True,
                "blurb": "The monastery cloister is the part worth the ticket. Pastéis de Belém is across the avenue.",
            },
            {
                "id": "fado",
                "name": "Fado in a small Alfama house",
                "short_name": "Fado",
                "tags": ["music"],
                "cost_usd": 32,
                "duration_hours": 2,
                "indoor": True,
                "slot": "evening",
                "highlight": True,
                "blurb": "A two-set fado sitting with one drink. The price is the cover, not a full dinner.",
            },
            {
                "id": "timeout-market",
                "name": "Time Out Market",
                "short_name": "Time Out Market",
                "tags": ["food"],
                "cost_usd": 20,
                "duration_hours": 1.5,
                "indoor": True,
                "slot": "afternoon",
                "highlight": False,
                "blurb": "One proper plate, not a crawl of every stall. Easy to keep vegetarian or not.",
            },
            {
                "id": "lx-factory",
                "name": "LX Factory",
                "short_name": "LX Factory",
                "tags": ["food", "sightseeing"],
                "cost_usd": 0,
                "duration_hours": 2,
                "indoor": True,
                "slot": "afternoon",
                "highlight": False,
                "blurb": "Bookshops and courtyards in an old industrial block under the bridge. Wandering is free.",
            },
            {
                "id": "tile-museum",
                "name": "National Tile Museum",
                "short_name": "Tile Museum",
                "tags": ["culture", "art"],
                "cost_usd": 8,
                "duration_hours": 1.5,
                "indoor": True,
                "slot": "afternoon",
                "highlight": False,
                "blurb": "A quiet indoor hour in a convent, useful if the afternoon is too bright or too wet.",
            },
        ],
    },
}


def known_city_names() -> list[str]:
    return list(CITIES)


def resolve_city(name: object) -> dict | None:
    if not isinstance(name, str) or not name.strip():
        return None
    key = " ".join(name.casefold().replace(",", " ").split())
    canon = CITY_ALIASES.get(key)
    if canon is None:
        return None
    return CITIES[canon]


def resolve_origin(name: object) -> tuple[str, str] | None:
    if not isinstance(name, str) or not name.strip():
        return None
    key = " ".join(name.strip().casefold().split())
    return ORIGIN_ALIASES.get(key)
