"""Optional OpenAI-compatible model. Offline mode does not import or call this."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from travel_planner.decisions import Decision, ModelOutputError, parse_decision
from travel_planner.tools import tool_specs


class MissingCredentials(Exception):
    """LLM mode was requested without an API key."""


class OpenAIChatModel:
    """Asks a chat model for the next JSON action. The agent loop still dispatches tools."""

    def __init__(self, api_key: str, base_url: str, model: str, transport=None) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model_name = model
        self._transport = transport or urllib_transport

    @property
    def name(self) -> str:
        return f"openai-compatible:{self.model_name}"

    def next_action(self, trip: dict, history: list[dict]) -> Decision:
        body = {
            "model": self.model_name,
            "temperature": 0,
            "messages": build_messages(trip, history),
        }
        content = self._transport(f"{self.base_url}/chat/completions", self.api_key, body)
        return parse_decision(content)


def build_model_from_env():
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise MissingCredentials(
            "LLM mode needs OPENAI_API_KEY. Use --mode offline to run without a key."
        )
    return OpenAIChatModel(
        api_key=api_key,
        base_url=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
        model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
    )


def build_messages(trip: dict, history: list[dict]) -> list[dict]:
    messages = [
        {"role": "system", "content": system_prompt()},
        {"role": "user", "content": "Trip request:\n" + json.dumps(trip, indent=2)},
    ]
    for event in history:
        if event.get("kind") == "decision":
            visible = {key: value for key, value in event.items() if key not in {"kind", "step"}}
            messages.append({"role": "assistant", "content": json.dumps(visible)})
        elif event.get("kind") == "observation":
            messages.append({"role": "user", "content": "Observation:\n" + json.dumps(event, indent=2)})
    return messages


def system_prompt() -> str:
    specs = json.dumps(tool_specs(), indent=2)
    return f"""You are a travel planner. You do not have prices of your own. You must get them from tools.

On every turn, return one JSON object and nothing else:
{{
  "thought": "why you are choosing this action",
  "action": "tool" | "clarify" | "finish",
  "tool": "tool name when action is tool",
  "arguments": {{}},
  "question": "when action is clarify",
  "itinerary": {{}}
}}

Rules:
- Use action "tool" to call one tool. Available tools:
{specs}
- If a tool returns BAD_INPUT, fix the arguments when the correction is obvious. Otherwise use action "clarify" and ask the traveler.
- If a tool returns NO_RESULTS, replan with broader arguments (more stops, no neighborhood filter, interests ["sightseeing"]). Do not repeat the same arguments.
- If a tool returns UNKNOWN_DESTINATION or UNKNOWN_ORIGIN, ask a clarifying question and stop.
- Call day_planner only after you have weather, a flight offer, and at least one hotel search. Pass those results in. Try spending_mode "value" first.
- If the itinerary's budget.within_budget is false, call day_planner again with spending_mode "economy" and a cheaper hotel from the search results.
- Use action "finish" only when the day_planner itinerary has within_budget true. Pass that itinerary through unchanged. Do not invent prices.
- If the cheaper plan is still over budget, use action "clarify" and tell the traveler the shortfall.
- Meals and local transit are filled in by day_planner. Do not add a sixth tool for them.
"""


def urllib_transport(url: str, api_key: str, body: dict) -> str:
    data = json.dumps(body).encode()
    request = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:500]
        raise ModelOutputError(f"The model API returned HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise ModelOutputError(f"The model API could not be reached: {exc.reason}") from exc
    try:
        return payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ModelOutputError("The model API response did not include a message.") from exc
