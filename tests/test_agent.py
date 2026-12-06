"""The loop, the budget, recovery from tool errors, and the committed traces."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from travel_planner.agent import run_agent
from travel_planner.decisions import finish, parse_decision, tool_call
from travel_planner.llm import MissingCredentials, OpenAIChatModel, build_messages, build_model_from_env
from travel_planner.model import OfflineTravelModel
from travel_planner.trace import format_trace_summary

ROOT = Path(__file__).resolve().parents[1]
KYOTO = json.loads((ROOT / "examples" / "kyoto.json").read_text())
LISBON = json.loads((ROOT / "examples" / "lisbon.json").read_text())
TRACES = {
    "kyoto": ROOT / "traces" / "kyoto_april_vegetarian.trace.json",
    "lisbon": ROOT / "traces" / "lisbon_june_relaxed.trace.json",
}


class Scripted:
    name = "scripted"

    def __init__(self, decisions):
        self.decisions = list(decisions)

    def next_action(self, trip, history):
        if not self.decisions:
            raise AssertionError("scripted model ran out of decisions")
        return self.decisions.pop(0)


def _decisions(result, tool=None):
    rows = [event for event in result.trace["events"] if event["kind"] == "decision" and event["action"] == "tool"]
    if tool is None:
        return rows
    return [event for event in rows if event["tool"] == tool]


def _observations(result, tool):
    return [
        event
        for event in result.trace["events"]
        if event["kind"] == "observation" and event["tool"] == tool
    ]


def _assert_budget(itinerary, limit):
    budget = itinerary["budget"]
    parts = budget["flights"] + budget["lodging"] + budget["activities"] + budget["food"] + budget["local_transport"]
    assert parts == budget["total"]
    assert budget["limit"] == limit
    assert budget["remaining"] == limit - budget["total"]
    assert budget["total"] <= limit
    assert budget["within_budget"] is True
    assert budget["currency"] == "USD"
    block_sum = sum(block["cost_usd"] for day in itinerary["days"] for block in day["blocks"])
    assert block_sum == budget["total"]
    lodging = itinerary["lodging"]
    assert budget["lodging"] == lodging["nightly_usd"] * lodging["nights"] * lodging["rooms"]


def test_kyoto_run_stays_in_budget_after_replans():
    result = run_agent(KYOTO, OfflineTravelModel(), mode="offline")
    assert result.status == "success"
    assert result.clean is True
    assert result.termination_reason == "final_itinerary"
    assert result.question is None
    itinerary = result.itinerary
    assert itinerary is not None
    _assert_budget(itinerary, 1950)
    assert itinerary["budget"]["total"] == 1834
    assert itinerary["spending_mode"] == "economy"
    assert itinerary["lodging"]["name"] == "Kyoto Station Inn"
    assert len(itinerary["days"]) == 5
    assert [day["date"] for day in itinerary["days"]][0] == "2026-04-06"
    assert [day["date"] for day in itinerary["days"]][-1] == "2026-04-10"

    tools = [event["tool"] for event in _decisions(result)]
    assert tools == [
        "weather_lookup",
        "flight_lookup",
        "flight_lookup",
        "hotel_lookup",
        "hotel_lookup",
        "attraction_lookup",
        "day_planner",
        "day_planner",
    ]
    flights = _decisions(result, "flight_lookup")
    assert [call["arguments"]["max_stops"] for call in flights] == [0, 1]
    assert _observations(result, "flight_lookup")[0]["error"]["code"] == "NO_RESULTS"
    assert _observations(result, "flight_lookup")[1]["ok"] is True

    hotels = _decisions(result, "hotel_lookup")
    assert hotels[0]["arguments"]["neighborhood"] == "Gion"
    assert "neighborhood" not in hotels[1]["arguments"]
    assert _observations(result, "hotel_lookup")[0]["error"]["code"] == "NO_RESULTS"
    assert _observations(result, "hotel_lookup")[1]["ok"] is True

    plans = _decisions(result, "day_planner")
    assert [call["arguments"]["spending_mode"] for call in plans] == ["value", "economy"]
    value = _observations(result, "day_planner")[0]["result"]["itinerary"]["budget"]
    assert value["within_budget"] is False
    assert value["total"] == 2086

    text = json.dumps(itinerary)
    assert "vegetarian" in text
    assert "Shojin-ryori" in text
    fushimi = next(day for day in itinerary["days"] if "Fushimi" in day["title"])
    times = {block["name"]: block["time"] for block in fushimi["blocks"] if block["kind"] == "activity"}
    assert times["Fushimi Inari Taisha"] == "09:30"
    assert times["Arashiyama bamboo grove and Tenryu-ji"] == "14:30"
    assert any("Rain" in day["weather"] or "Rain" in day["note"] for day in itinerary["days"])
    assert result.trace["highlights"]


def test_lisbon_run_uses_a_different_input_and_replans():
    result = run_agent(LISBON, OfflineTravelModel(), mode="offline")
    assert result.status == "success"
    assert result.clean is True
    itinerary = result.itinerary
    _assert_budget(itinerary, 1300)
    assert itinerary["budget"]["total"] == 1226
    assert itinerary["spending_mode"] == "economy"
    assert itinerary["lodging"]["name"] == "Intendente Guesthouse"
    assert itinerary["pace"] == "relaxed"
    assert len(itinerary["days"]) == 4

    flights = _decisions(result, "flight_lookup")
    assert len(flights) == 1
    assert flights[0]["arguments"]["max_stops"] == 0
    assert _observations(result, "flight_lookup")[0]["ok"] is True

    hotels = _decisions(result, "hotel_lookup")
    assert hotels[0]["arguments"]["neighborhood"] == "Alfama"
    assert "neighborhood" not in hotels[1]["arguments"]
    assert _observations(result, "hotel_lookup")[0]["ok"] is False

    plans = _observations(result, "day_planner")
    assert plans[0]["result"]["itinerary"]["budget"]["total"] == 1388
    assert plans[0]["result"]["itinerary"]["budget"]["within_budget"] is False
    assert plans[1]["result"]["itinerary"]["budget"]["within_budget"] is True

    fado = next(block for day in itinerary["days"] for block in day["blocks"] if "Fado" in block["name"])
    assert fado["time"] == "20:30"
    assert any(block["kind"] == "free" for day in itinerary["days"] for block in day["blocks"])
    assert "pastel de nata" in json.dumps(itinerary)


def test_two_runs_are_deterministic():
    first = run_agent(KYOTO, OfflineTravelModel(), mode="offline")
    second = run_agent(KYOTO, OfflineTravelModel(), mode="offline")
    assert first.itinerary == second.itinerary
    assert first.trace["events"] == second.trace["events"]
    assert first.trace["highlights"] == second.trace["highlights"]


def test_high_budget_keeps_the_nicer_kyoto_hotel():
    trip = json.loads(json.dumps(KYOTO))
    trip["budget"] = 5000
    result = run_agent(trip, OfflineTravelModel(), mode="offline")
    assert result.status == "success"
    assert result.itinerary["lodging"]["name"] == "Gion Garden Ryokan"
    assert result.itinerary["spending_mode"] == "value"
    assert len(_decisions(result, "hotel_lookup")) == 1
    _assert_budget(result.itinerary, 5000)


def test_omitted_origin_and_travelers_use_defaults():
    trip = json.loads(json.dumps(KYOTO))
    del trip["origin"]
    del trip["travelers"]
    result = run_agent(trip, OfflineTravelModel(), mode="offline")
    assert result.status == "success"
    assert result.itinerary["origin"] == "New York (JFK)"
    assert result.itinerary["travelers"] == 1
    assert result.itinerary["budget"]["total"] == 1834


def test_unknown_city_asks_and_stops_cleanly():
    trip = json.loads((ROOT / "examples" / "unknown_city.json").read_text())
    result = run_agent(trip, OfflineTravelModel(), mode="offline")
    assert result.status == "needs_clarification"
    assert result.clean is True
    assert result.termination_reason == "clarifying_question"
    assert result.itinerary is None
    assert "Atlantis" in result.question
    assert _observations(result, "weather_lookup")[0]["error"]["code"] == "UNKNOWN_DESTINATION"
    assert _decisions(result, "flight_lookup") == []


def test_bad_dates_become_a_tool_error_then_a_question():
    trip = json.loads(json.dumps(KYOTO))
    trip["dates"] = {"start": "2026-04-10", "end": "2026-04-06"}
    result = run_agent(trip, OfflineTravelModel(), mode="offline")
    assert result.status == "needs_clarification"
    assert result.clean is True
    assert result.itinerary is None
    assert _observations(result, "weather_lookup")[0]["error"]["code"] == "BAD_INPUT"
    assert _decisions(result, "flight_lookup") == []
    assert "YYYY-MM-DD" in result.question or "before" in result.question


def test_missing_pace_asks_before_any_tool():
    trip = json.loads(json.dumps(KYOTO))
    trip["preferences"]["pace"] = "speedy"
    result = run_agent(trip, OfflineTravelModel(), mode="offline")
    assert result.status == "needs_clarification"
    assert result.clean is True
    assert result.trace["events"][0]["action"] == "clarify"
    assert not any(event["kind"] == "observation" for event in result.trace["events"])


def test_flight_over_budget_asks_instead_of_inventing_a_plan():
    trip = json.loads(json.dumps(KYOTO))
    trip["budget"] = 100
    result = run_agent(trip, OfflineTravelModel(), mode="offline")
    assert result.status == "needs_clarification"
    assert result.clean is True
    assert result.itinerary is None
    assert "1100" in result.question
    assert _decisions(result, "hotel_lookup") == []


def test_no_hotel_under_the_cap_asks_after_both_searches():
    trip = json.loads(json.dumps(KYOTO))
    trip["budget"] = 1400
    result = run_agent(trip, OfflineTravelModel(), mode="offline")
    assert result.status == "needs_clarification"
    assert result.clean is True
    assert [event["ok"] for event in _observations(result, "hotel_lookup")] == [False, False]
    assert "lodging" in result.question.lower() or "budget" in result.question.lower()


def test_unknown_interest_is_broadened_and_the_trip_still_fits():
    trip = json.loads(json.dumps(KYOTO))
    trip["preferences"]["interests"] = ["scuba"]
    result = run_agent(trip, OfflineTravelModel(), mode="offline")
    assert result.status == "success"
    lookups = _decisions(result, "attraction_lookup")
    assert lookups[0]["arguments"]["interests"] == ["scuba"]
    assert lookups[1]["arguments"]["interests"] == ["sightseeing"]
    assert _observations(result, "attraction_lookup")[0]["error"]["code"] == "NO_RESULTS"
    _assert_budget(result.itinerary, 1950)


def test_loop_rejects_an_over_budget_finish_and_stops_cleanly():
    seed = run_agent(KYOTO, OfflineTravelModel(), mode="offline")
    over = _observations(seed, "day_planner")[0]["result"]["itinerary"]
    assert over["budget"]["within_budget"] is False
    result = run_agent(
        KYOTO,
        Scripted([finish("submit the expensive plan", over), finish("submit it again", over)]),
        mode="offline",
    )
    assert result.status == "needs_clarification"
    assert result.clean is True
    assert result.termination_reason == "rejected_itinerary"
    assert result.itinerary is None
    assert any(
        event.get("tool") == "budget_check" and (event.get("error") or {}).get("code") == "BUDGET_EXCEEDED"
        for event in result.trace["events"]
    )


def test_repeated_identical_tool_failure_stops_cleanly():
    bad = tool_call(
        "same call",
        "weather_lookup",
        {"destination": "Kyoto", "start_date": "2026-04-10", "end_date": "2026-04-06"},
    )
    result = run_agent(KYOTO, Scripted([bad, bad, bad]), mode="offline", max_steps=6)
    assert result.status == "needs_clarification"
    assert result.clean is True
    assert result.termination_reason == "repeated_tool_error"
    real_errors = [
        event
        for event in _observations(result, "weather_lookup")
        if event["error"]["code"] == "BAD_INPUT"
    ]
    assert len(real_errors) == 1


def test_step_cap_stops_cleanly():
    class Repeat:
        name = "repeat-weather"

        def next_action(self, trip, history):
            return tool_call(
                "check the forecast again",
                "weather_lookup",
                {"destination": "Kyoto", "start_date": "2026-04-06", "end_date": "2026-04-10"},
            )

    result = run_agent(KYOTO, Repeat(), mode="offline", max_steps=2)
    assert result.status == "stopped"
    assert result.clean is True
    assert result.termination_reason == "max_steps"
    assert result.steps == 2


def test_unusable_model_output_stops_after_three_tries():
    def transport(url, api_key, body):
        assert api_key == "test-key"
        assert url == "https://example.invalid/v1/chat/completions"
        return "this is not json"

    model = OpenAIChatModel("test-key", "https://example.invalid/v1", "fake", transport=transport)
    result = run_agent(KYOTO, model, mode="llm", max_steps=6)
    assert result.status == "stopped"
    assert result.clean is True
    assert result.termination_reason == "model_output"
    assert result.trace["model"] == "openai-compatible:fake"


def test_llm_transport_can_drive_the_same_loop():
    calls = {"n": 0}

    def transport(url, api_key, body):
        calls["n"] += 1
        assert any(message["role"] == "system" for message in body["messages"])
        if calls["n"] == 1:
            return json.dumps(
                {
                    "thought": "Start with the forecast.",
                    "action": "tool",
                    "tool": "weather_lookup",
                    "arguments": {
                        "destination": "Kyoto",
                        "start_date": "2026-04-06",
                        "end_date": "2026-04-10",
                    },
                }
            )
        assert "Observation" in body["messages"][-1]["content"]
        return "```json\n" + json.dumps(
            {"thought": "Enough for this test.", "action": "clarify", "question": "What pace do you want?"}
        ) + "\n```"

    model = OpenAIChatModel("test-key", "https://example.invalid/v1", "fake", transport=transport)
    result = run_agent(KYOTO, model, mode="llm")
    assert calls["n"] == 2
    assert result.status == "needs_clarification"
    assert result.question == "What pace do you want?"
    assert _observations(result, "weather_lookup")[0]["ok"] is True


def test_parse_decision_and_prompt_cover_the_tools():
    parsed = parse_decision(
        '```json\n{"thought": "ask", "action": "clarify", "question": "Which city?"}\n```'
    )
    assert parsed.action == "clarify"
    assert parsed.question == "Which city?"
    prompt = build_messages(KYOTO, [])[0]["content"]
    for name in ("weather_lookup", "flight_lookup", "hotel_lookup", "attraction_lookup", "day_planner"):
        assert name in prompt


def test_llm_mode_without_a_key_fails_clearly(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(MissingCredentials):
        build_model_from_env()


def test_trace_summary_mentions_status_and_budget():
    result = run_agent(LISBON, OfflineTravelModel(), mode="offline")
    text = format_trace_summary(result.trace)
    assert "status: success" in text
    assert "1226" in text
    assert "NO_RESULTS" in text or "over the" in text


def test_committed_traces_match_a_fresh_run():
    fresh = {
        "kyoto": run_agent(KYOTO, OfflineTravelModel(), mode="offline"),
        "lisbon": run_agent(LISBON, OfflineTravelModel(), mode="offline"),
    }
    for name, path in TRACES.items():
        assert path.is_file(), f"missing {path}. Run: python -m travel_planner demo"
        saved = json.loads(path.read_text())
        assert saved["status"] == "success"
        assert saved["clean"] is True
        assert saved["termination_reason"] == "final_itinerary"
        assert saved["result"]["itinerary"]["budget"]["within_budget"] is True
        assert saved["events"] == fresh[name].trace["events"]
        assert saved["highlights"] == fresh[name].trace["highlights"]
        assert saved["result"]["itinerary"] == fresh[name].itinerary


def test_cli_run_and_unknown_city(tmp_path):
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    env["TRAVEL_PLANNER_MODE"] = "offline"
    trace = tmp_path / "kyoto.trace.json"
    completed = subprocess.run(
        [sys.executable, "-m", "travel_planner", "run", str(ROOT / "examples" / "kyoto.json"), "--trace", str(trace), "--mode", "offline"],
        cwd=ROOT,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["budget"]["within_budget"] is True
    assert json.loads(trace.read_text())["status"] == "success"

    unknown = subprocess.run(
        [sys.executable, "-m", "travel_planner", "run", str(ROOT / "examples" / "unknown_city.json"), "--mode", "offline"],
        cwd=ROOT,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    assert unknown.returncode == 2
    assert "Atlantis" in unknown.stdout
    assert "Traceback" not in unknown.stderr
