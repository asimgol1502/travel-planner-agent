"""Trace logs. One JSON document per run, with every decision and observation."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


def run_id_for(trip: dict) -> str:
    destination = "trip"
    start = "undated"
    if isinstance(trip, dict):
        raw_destination = trip.get("destination")
        if isinstance(raw_destination, str) and raw_destination.strip():
            destination = "".join(char if char.isalnum() else "-" for char in raw_destination.casefold()).strip("-") or "trip"
        dates = trip.get("dates")
        if isinstance(dates, dict) and isinstance(dates.get("start"), str):
            start = dates["start"]
    return f"{destination}-{start}"


def stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_highlights(events: list[dict]) -> list[str]:
    """Short reading of tool errors and budget replans, in order."""
    lines: list[str] = []
    for index, event in enumerate(events):
        if event.get("kind") != "observation":
            continue
        nxt = next((item for item in events[index + 1 :] if item.get("kind") == "decision"), None)
        if event.get("ok") and event.get("tool") == "day_planner":
            budget = event["result"]["itinerary"]["budget"]
            if not budget["within_budget"]:
                mode = event["arguments"].get("spending_mode")
                text = (
                    f"Step {event['step']}: day_planner in {mode} mode totaled "
                    f"${budget['total']}, which is over the ${budget['limit']} budget."
                )
                if nxt and nxt.get("action") == "tool":
                    retry_mode = (nxt.get("arguments") or {}).get("spending_mode")
                    text += f" Step {nxt['step']} replanned with {nxt.get('tool')} ({retry_mode} mode)."
                elif nxt and nxt.get("action") == "clarify":
                    text += f" Step {nxt['step']} asked a clarifying question and stopped."
                lines.append(text)
            continue
        if event.get("ok"):
            continue
        code = (event.get("error") or {}).get("code", "ERROR")
        message = (event.get("error") or {}).get("message", "")
        text = f"Step {event['step']}: {event.get('tool')} returned {code}. {message}"
        if nxt and nxt.get("action") == "tool":
            text += f" Step {nxt['step']} retried with {nxt.get('tool')}."
        elif nxt and nxt.get("action") == "clarify":
            text += f" Step {nxt['step']} asked a clarifying question and stopped."
        lines.append(text)
    return lines


def format_trace_summary(trace: dict) -> str:
    lines = [
        f"run_id: {trace['run_id']}",
        f"status: {trace['status']}",
        f"model: {trace['model']}",
        f"termination: {trace['termination_reason']} (clean={str(trace['clean']).lower()})",
        "",
        "Highlights:",
    ]
    highlights = trace.get("highlights") or []
    if highlights:
        lines.extend(f"- {item}" for item in highlights)
    else:
        lines.append("- (none)")
    lines.append("")
    lines.append("Steps:")
    for event in trace["events"]:
        if event["kind"] == "decision":
            if event["action"] == "tool":
                lines.append(f"  {event['step']}. decide {event['tool']} — {event['thought']}")
            elif event["action"] == "clarify":
                lines.append(f"  {event['step']}. clarify — {event['question']}")
            else:
                lines.append(f"  {event['step']}. finish — {event['thought']}")
        elif event.get("ok"):
            lines.append(f"     observed {event['tool']}: ok")
        else:
            code = (event.get("error") or {}).get("code", "ERROR")
            lines.append(f"     observed {event['tool']}: {code}")
    itinerary = (trace.get("result") or {}).get("itinerary")
    if itinerary:
        budget = itinerary["budget"]
        lines.append("")
        lines.append(
            f"Budget: ${budget['total']} of ${budget['limit']} "
            f"(${budget['remaining']} left), within_budget={str(budget['within_budget']).lower()}"
        )
    question = (trace.get("result") or {}).get("question")
    if question:
        lines.append("")
        lines.append(f"Question: {question}")
    return "\n".join(lines)


class TraceLog:
    def __init__(self, *, run_id: str, mode: str, model: str, trip: dict, started_at: str) -> None:
        self.run_id = run_id
        self.mode = mode
        self.model = model
        self.trip = trip
        self.started_at = started_at
        self.events: list[dict] = []

    def add(self, event: dict) -> None:
        self.events.append(event)

    def payload(
        self,
        *,
        status: str,
        clean: bool,
        termination_reason: str,
        question: str | None,
        itinerary: dict | None,
        finished_at: str,
        steps: int,
    ) -> dict:
        return {
            "trace_version": 1,
            "run_id": self.run_id,
            "mode": self.mode,
            "model": self.model,
            "started_at": self.started_at,
            "finished_at": finished_at,
            "input": self.trip,
            "status": status,
            "clean": clean,
            "termination_reason": termination_reason,
            "steps": steps,
            "tools": [
                "weather_lookup",
                "flight_lookup",
                "hotel_lookup",
                "attraction_lookup",
                "day_planner",
            ],
            "highlights": build_highlights(self.events),
            "question": question,
            "events": self.events,
            "result": {
                "status": status,
                "itinerary": itinerary,
                "question": question,
            },
        }


def write_trace(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
