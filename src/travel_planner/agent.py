"""The agent loop.

This function is the agent. Each turn asks the model what to do next, dispatches
at most one tool, appends the observation, and stops on a finished itinerary,
a clarifying question, or the step cap. No framework runs this loop.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from travel_planner.decisions import Decision, ModelOutputError
from travel_planner.schemas import Itinerary, itinerary_problems
from travel_planner.tools import call_tool
from travel_planner.trace import TraceLog, run_id_for, stamp, write_trace


@dataclass
class AgentResult:
    status: str
    clean: bool
    termination_reason: str
    question: str | None
    itinerary: dict | None
    steps: int
    trace: dict


def run_agent(
    trip: dict,
    model,
    *,
    mode: str = "offline",
    trace_path: Path | None = None,
    max_steps: int = 12,
    clock=None,
) -> AgentResult:
    started = _now(clock)
    log = TraceLog(
        run_id=run_id_for(trip if isinstance(trip, dict) else {}),
        mode=mode,
        model=getattr(model, "name", "unknown"),
        trip=trip,
        started_at=stamp(started),
    )
    result = AgentResult(
        status="error",
        clean=False,
        termination_reason="unexpected_exception",
        question=None,
        itinerary=None,
        steps=0,
        trace={},
    )
    try:
        _loop(trip, model, log, result, max_steps=max_steps)
    finally:
        result.steps = sum(1 for event in log.events if event.get("kind") == "decision")
        payload = log.payload(
            status=result.status,
            clean=result.clean,
            termination_reason=result.termination_reason,
            question=result.question,
            itinerary=result.itinerary,
            finished_at=stamp(_now(clock)),
            steps=result.steps,
        )
        result.trace = payload
        if trace_path is not None:
            write_trace(Path(trace_path), payload)
    return result


def _loop(trip: dict, model, log: TraceLog, result: AgentResult, *, max_steps: int) -> None:
    history: list[dict] = []
    budget_rejects = 0
    parse_failures = 0

    for step in range(1, max_steps + 1):
        try:
            decision = model.next_action(trip, history)
        except ModelOutputError as exc:
            parse_failures += 1
            observation = _observation(
                step,
                "_model",
                {},
                {
                    "ok": False,
                    "result": None,
                    "error": {
                        "code": "MODEL_OUTPUT",
                        "message": str(exc),
                        "details": {},
                    },
                },
            )
            _record(history, log, observation)
            if parse_failures >= 3:
                _stop(
                    result,
                    status="stopped",
                    reason="model_output",
                    question="I stopped because the model did not return a usable action three times.",
                )
                return
            continue

        if not isinstance(decision, Decision):
            parse_failures += 1
            _record(
                history,
                log,
                _observation(
                    step,
                    "_model",
                    {},
                    {
                        "ok": False,
                        "result": None,
                        "error": {
                            "code": "MODEL_OUTPUT",
                            "message": "The model returned no decision.",
                            "details": {},
                        },
                    },
                ),
            )
            if parse_failures >= 3:
                _stop(
                    result,
                    status="stopped",
                    reason="model_output",
                    question="I stopped because the model did not return a usable action three times.",
                )
                return
            continue

        decision_event = {"step": step, "kind": "decision", **decision.as_dict()}
        _record(history, log, decision_event)

        if decision.action == "clarify":
            _stop(result, status="needs_clarification", reason="clarifying_question", question=decision.question)
            return

        if decision.action == "finish":
            problems = itinerary_problems(decision.itinerary, trip if isinstance(trip, dict) else {}, require_within_budget=True)
            if problems:
                budget_rejects += 1
                code = "BUDGET_EXCEEDED" if any("over the" in problem for problem in problems) else "INVALID_ITINERARY"
                _record(
                    history,
                    log,
                    _observation(
                        step,
                        "budget_check",
                        {},
                        {
                            "ok": False,
                            "result": None,
                            "error": {"code": code, "message": " ".join(problems), "details": {}},
                        },
                    ),
                )
                if budget_rejects >= 2:
                    _stop(
                        result,
                        status="needs_clarification",
                        reason="rejected_itinerary",
                        question=(
                            "I stopped because the itinerary was still over budget or failed validation after a retry. "
                            + problems[0]
                        ),
                    )
                    return
                continue
            result.status = "success"
            result.clean = True
            result.termination_reason = "final_itinerary"
            result.question = None
            result.itinerary = Itinerary.model_validate(decision.itinerary).model_dump(mode="json")
            return

        if decision.action != "tool" or not decision.tool:
            parse_failures += 1
            _record(
                history,
                log,
                _observation(
                    step,
                    "_model",
                    {},
                    {
                        "ok": False,
                        "result": None,
                        "error": {
                            "code": "MODEL_OUTPUT",
                            "message": "The action was not tool, clarify, or finish.",
                            "details": {},
                        },
                    },
                ),
            )
            if parse_failures >= 3:
                _stop(
                    result,
                    status="stopped",
                    reason="model_output",
                    question="I stopped because the model did not return a usable action three times.",
                )
                return
            continue

        arguments = decision.arguments or {}
        real_failures = _matching_failures(history, decision.tool, arguments, code="REPEATED_FAILURE", invert=True)
        warnings = _matching_failures(history, decision.tool, arguments, code="REPEATED_FAILURE", invert=False)
        if real_failures >= 1 and warnings >= 1:
            _stop(
                result,
                status="needs_clarification",
                reason="repeated_tool_error",
                question=(
                    f"I stopped because {decision.tool} failed twice with the same arguments. "
                    "Change the destination, dates, or budget and run the planner again."
                ),
            )
            return
        if real_failures >= 1:
            _record(
                history,
                log,
                _observation(
                    step,
                    decision.tool,
                    arguments,
                    {
                        "ok": False,
                        "result": None,
                        "error": {
                            "code": "REPEATED_FAILURE",
                            "message": (
                                f"{decision.tool} already failed with these arguments. "
                                "Change the arguments, or ask a clarifying question."
                            ),
                            "details": {},
                        },
                    },
                ),
            )
            continue

        outcome = call_tool(decision.tool, arguments)
        _record(history, log, _observation(step, decision.tool, arguments, outcome))

    _stop(
        result,
        status="stopped",
        reason="max_steps",
        question=(
            f"I stopped after {max_steps} steps without a finished itinerary. "
            "Narrow the trip or raise the budget and run it again."
        ),
    )


def _record(history: list[dict], log: TraceLog, event: dict) -> None:
    snapshot = copy.deepcopy(event)
    history.append(snapshot)
    log.add(snapshot)


def _observation(step: int, tool: str, arguments: dict, outcome: dict) -> dict:
    return {
        "step": step,
        "kind": "observation",
        "tool": tool,
        "arguments": arguments,
        "ok": outcome["ok"],
        "result": outcome["result"],
        "error": outcome["error"],
    }


def _stop(result: AgentResult, *, status: str, reason: str, question: str | None) -> None:
    result.status = status
    result.clean = True
    result.termination_reason = reason
    result.question = question
    result.itinerary = None


def _matching_failures(history: list[dict], tool: str, arguments: dict, *, code: str, invert: bool) -> int:
    target = _signature(arguments)
    count = 0
    for event in history:
        if event.get("kind") != "observation" or event.get("tool") != tool or event.get("ok"):
            continue
        error_code = (event.get("error") or {}).get("code")
        matches_code = error_code == code
        if invert:
            matches_code = not matches_code
        if matches_code and _signature(event.get("arguments") or {}) == target:
            count += 1
    return count


def _signature(arguments: dict) -> str:
    return json.dumps(arguments, sort_keys=True, default=str)


def _now(clock):
    if clock is None:
        return datetime.now(timezone.utc)
    return clock()
