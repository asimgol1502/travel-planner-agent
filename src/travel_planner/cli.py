"""Command line entry. Run from the repository root."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from travel_planner.agent import run_agent
from travel_planner.llm import MissingCredentials, build_model_from_env
from travel_planner.model import OfflineTravelModel
from travel_planner.trace import format_trace_summary

DEMOS = (
    ("examples/kyoto.json", "traces/kyoto_april_vegetarian.trace.json"),
    ("examples/lisbon.json", "traces/lisbon_june_relaxed.trace.json"),
)


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="travel-planner", description="Plan a trip with an explicit tool-calling loop.")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="Plan one trip from a JSON file.")
    run.add_argument("input", type=Path, help="Trip JSON. See examples/.")
    run.add_argument("--trace", type=Path, help="Where to write the full trace.")
    run.add_argument("--mode", choices=("offline", "llm"), help="Default: offline, or TRAVEL_PLANNER_MODE.")
    run.add_argument("--max-steps", type=int, default=12)

    show = sub.add_parser("show-trace", help="Print a short reading of a trace file.")
    show.add_argument("path", type=Path)

    sub.add_parser("demo", help="Run the two example trips and write traces/.")

    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            return _run(args.input, trace=args.trace, mode=args.mode, max_steps=args.max_steps)
        if args.command == "show-trace":
            return _show(args.path)
        if args.command == "demo":
            return _demo()
    except MissingCredentials as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 1


def _run(path: Path, *, trace: Path | None, mode: str | None, max_steps: int) -> int:
    trip = _load_trip(path)
    if trip is None:
        return 1
    model, selected = _model(mode)
    result = run_agent(trip, model, mode=selected, trace_path=trace, max_steps=max_steps)
    if result.status == "success" and result.itinerary is not None:
        budget = result.itinerary["budget"]
        print(json.dumps(result.itinerary, indent=2, ensure_ascii=False))
        location = f" Trace: {trace}" if trace else ""
        print(
            f"Planned {result.itinerary['destination']} for ${budget['total']} of ${budget['limit']}.{location}",
            file=sys.stderr,
        )
        return 0
    if result.question:
        print(result.question)
    print(
        f"status={result.status} reason={result.termination_reason} clean={str(result.clean).lower()}",
        file=sys.stderr,
    )
    return 2 if result.status == "needs_clarification" else 1


def _show(path: Path) -> int:
    try:
        trace = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Could not read {path}: {exc}", file=sys.stderr)
        return 1
    print(format_trace_summary(trace))
    return 0


def _demo() -> int:
    root = project_root()
    for example, trace_name in DEMOS:
        code = _run(root / example, trace=root / trace_name, mode="offline", max_steps=12)
        if code != 0:
            return code
    return 0


def _load_trip(path: Path) -> dict | None:
    try:
        payload = json.loads(path.read_text())
    except FileNotFoundError:
        print(f"Could not find {path}", file=sys.stderr)
        return None
    except json.JSONDecodeError as exc:
        print(f"Could not parse {path}: {exc}", file=sys.stderr)
        return None
    if not isinstance(payload, dict):
        print(f"{path} must contain a JSON object.", file=sys.stderr)
        return None
    return payload


def _model(mode: str | None):
    import os

    selected = mode or os.environ.get("TRAVEL_PLANNER_MODE", "offline")
    if selected == "offline":
        return OfflineTravelModel(), selected
    if selected == "llm":
        return build_model_from_env(), selected
    raise MissingCredentials(f"Unknown mode {selected!r}. Use offline or llm.")


if __name__ == "__main__":
    sys.exit(main())
