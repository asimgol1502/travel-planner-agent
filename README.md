# Travel-Planner Agent

A tool-calling travel planner for a short trip. You give it a destination, dates, a budget, and preferences (pace, interests, dietary). It returns a day-by-day itinerary as JSON, with a budget breakdown that stays inside the limit.

Prices come from a small mock catalog (Kyoto and Lisbon, flying from New York). The agent still has to call the tools, read what they return, and replan when a search fails or the first draft is too expensive. No API key is required.

## Architecture

The loop in `src/travel_planner/agent.py` (`run_agent`) is the agent. Nothing else calls the tools.

```
trip JSON
    |
    v
run_agent                         for step in 1 .. max_steps:
    |                                 decision = model.next_action(trip, history)
    |                                 record the decision
    |                                 finish  -> validate the itinerary and the budget
    |                                            reject it back into the history, or stop
    |                                 clarify -> ask a question and stop
    |                                 tool    -> observation = call_tool(name, arguments)
    |                                            append the observation and continue
    v
model
    |-- OfflineTravelModel          default, no network, same decision every time
    |-- OpenAIChatModel             optional, OPENAI_API_KEY, any chat-completions URL
    v
tools
    weather_lookup                  forecast for the dates
    flight_lookup                   round-trip fares
    hotel_lookup                    lodging under a nightly cap
    attraction_lookup               activities for the interests
    day_planner                     calendar helper: days + budget from those results
    v
Itinerary JSON  +  a trace file of every decision and observation
```

Offline mode and the optional model use that same loop. The offline model only chooses the next action. It does not call tools itself, and it does not hide a second loop.

A turn is one JSON action:

| action | what the loop does |
| --- | --- |
| `tool` | Runs that tool and appends the observation, including a structured error. |
| `finish` | Accepts the itinerary only when it matches the schema, the parts add up, and the total is within the budget. |
| `clarify` | Stops and prints the question. Exit code 2. No stack trace. |

Tool errors use codes the next decision can see: `BAD_INPUT`, `NO_RESULTS`, `UNKNOWN_DESTINATION`, `UNKNOWN_ORIGIN`. The offline model reacts like this:

- Bad dates or an unknown city: ask for a correction and stop.
- No nonstop flight: search again with one stop.
- No rooms in the first neighborhood (Gion or Alfama) under the nightly cap: search the whole city at a lower rating.
- No activities for an interest: search again with `sightseeing`.
- The same arguments already failed: do not call the tool again. A second repeat stops with a question.
- The value itinerary is over budget: call `day_planner` again in economy mode with the cheaper hotel.
- The economy itinerary is still over budget: stop and say how much it is over.
- Twelve steps with no plan: stop. The cap is `--max-steps`.

`day_planner` is the calendar. It places meals, transit, and the activities the other tools returned, then totals flights, lodging, activities, food, and local transport. Meal and transit figures are daily allowances in that tool, not a sixth lookup. The loop will not accept a plan whose block costs disagree with the budget object.

## Setup

Python 3.11 or newer. From the repository root:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

If `python` is not on your PATH, use `python3`. Run commands from the repository root so `examples/` resolves. Either install the package or set `PYTHONPATH`:

```bash
pip install -e ".[dev]"
# or, without an editable install:
export PYTHONPATH=src
```

Tests:

```bash
pytest
```

Offline mode is the default. It does not read an API key and it does not open a network connection.

### Optional model

The same loop can ask an OpenAI-compatible chat model what to do next. Copy `.env.example` and export the variables, or pass `--mode llm`.

```bash
export TRAVEL_PLANNER_MODE=llm
export OPENAI_API_KEY=sk-...
export OPENAI_BASE_URL=https://api.openai.com/v1   # optional
export OPENAI_MODEL=gpt-4o-mini                     # optional
python -m travel_planner run examples/kyoto.json --mode llm --trace /tmp/kyoto-llm.trace.json
```

If `OPENAI_API_KEY` is missing, the process exits with a short message instead of a traceback. The two traces in `traces/` were produced in offline mode, so they stay stable without a key.

## Example inputs

`origin` defaults to New York (JFK). `travelers` defaults to 1. The budget is the whole-party total in US dollars.

Kyoto, five days, moderate pace, vegetarian, **$1950**. The mock nonstop fare does not exist, the Gion ryokan does not fit the nightly cap, and the nicer downtown hotel plus meals overshoots. The saved plan uses Kyoto Station Inn and lands at **$1834**, with **$116** left.

```bash
python -m travel_planner run examples/kyoto.json --trace /tmp/kyoto.trace.json
```

```json
{
  "origin": "New York (JFK)",
  "destination": "Kyoto",
  "dates": {"start": "2026-04-06", "end": "2026-04-10"},
  "budget": 1950,
  "travelers": 1,
  "preferences": {
    "pace": "moderate",
    "interests": ["temples", "gardens", "food"],
    "dietary": "vegetarian"
  }
}
```

Lisbon, four days, relaxed pace, no dietary limits, **$1300**. There is a nonstop fare. Alfama has no room under the cap, and the Baixa hotel puts the draft over the budget. The saved plan uses Intendente Guesthouse and lands at **$1226**, with **$74** left.

```bash
python -m travel_planner run examples/lisbon.json --trace /tmp/lisbon.trace.json
```

A city outside the catalog stops after the weather tool returns `UNKNOWN_DESTINATION` and asks which city to use. Exit code 2.

```bash
python -m travel_planner run examples/unknown_city.json
```

Regenerate both committed traces:

```bash
python -m travel_planner demo
```

A successful run prints the itinerary JSON on stdout. The one-line budget total goes to stderr. Exit codes: `0` finished a plan, `2` stopped with a question, `1` stopped for another clean reason (step cap, or the model never returned a usable action).

## Traces

| file | trip |
| --- | --- |
| `traces/kyoto_april_vegetarian.trace.json` | Kyoto, 6–10 April 2026, $1950, vegetarian |
| `traces/lisbon_june_relaxed.trace.json` | Lisbon, 12–15 June 2026, $1300, relaxed |

Each file is one JSON document.

- `status`, `clean`, and `termination_reason` say how the run ended. Both saved runs are `success` / `final_itinerary` / `clean: true`.
- `highlights` is the short version: each tool error and the budget replan, with the step that recovered.
- `events` is the full loop. `kind: decision` is the model action (`thought`, `action`, and either a tool call or the final itinerary). The next `kind: observation` is what the tool returned. `ok: false` and `error.code` are a failed call. The following decision is the replan or the question.
- `result.itinerary` is the structured plan. `result.itinerary.budget` has `flights`, `lodging`, `activities`, `food`, `local_transport`, `total`, `remaining`, and `within_budget`.
- `started_at` and `finished_at` are wall-clock times. The decisions themselves do not use the clock, so a fresh offline run matches the saved events.

Read a trace from the terminal:

```bash
python -m travel_planner show-trace traces/kyoto_april_vegetarian.trace.json
```

The Kyoto highlights look like this:

```
Step 2: flight_lookup returned NO_RESULTS. No economy flights from JFK to KIX with at most 0 stop(s). Step 3 retried with flight_lookup.
Step 4: hotel_lookup returned NO_RESULTS. ... neighborhood=Gion ... Step 5 retried with hotel_lookup.
Step 7: day_planner in value mode totaled $2086, which is over the $1950 budget. Step 8 replanned with day_planner (economy mode).
```

Lisbon does not miss the flight. It misses Alfama, then replaces a $1388 draft with the $1226 plan.

`assumptions` on the itinerary says the prices are mock quotes. The catalog is `src/travel_planner/catalog.py`.

## Layout

```
examples/                 kyoto.json, lisbon.json, unknown_city.json
src/travel_planner/
  agent.py                the loop
  model.py                offline decisions
  llm.py                  optional HTTP model
  tools/                  weather, flights, hotels, attractions, day_planner
  schemas.py              itinerary model and budget checks
traces/                   the two successful runs
tests/                    loop, budget, tool errors, trace lock
```
