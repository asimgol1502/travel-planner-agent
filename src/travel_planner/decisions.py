"""The action the model returns on each turn of the loop."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass


class ModelOutputError(Exception):
    """The model replied, but the reply was not a usable action."""


@dataclass
class Decision:
    thought: str
    action: str
    tool: str | None = None
    arguments: dict | None = None
    question: str | None = None
    itinerary: dict | None = None

    def as_dict(self) -> dict:
        payload: dict = {"thought": self.thought, "action": self.action}
        if self.action == "tool":
            payload["tool"] = self.tool
            payload["arguments"] = self.arguments or {}
        elif self.action == "clarify":
            payload["question"] = self.question
        elif self.action == "finish":
            payload["itinerary"] = self.itinerary
        return payload


def clarify(thought: str, question: str) -> Decision:
    return Decision(thought=thought, action="clarify", question=question)


def tool_call(thought: str, name: str, arguments: dict) -> Decision:
    return Decision(thought=thought, action="tool", tool=name, arguments=arguments)


def finish(thought: str, itinerary: dict) -> Decision:
    return Decision(thought=thought, action="finish", itinerary=itinerary)


def parse_decision(raw: str) -> Decision:
    """Parse the model's JSON action. Fenced blocks are accepted."""
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ModelOutputError(f"The model did not return JSON: {exc.msg}.") from exc
    if not isinstance(payload, dict):
        raise ModelOutputError("The model JSON must be an object.")
    action = payload.get("action")
    thought = payload.get("thought") or ""
    if not isinstance(thought, str):
        raise ModelOutputError("thought must be a string.")
    if action == "tool":
        name = payload.get("tool")
        arguments = payload.get("arguments", {})
        if not isinstance(name, str) or not name.strip():
            raise ModelOutputError("A tool action needs a tool name.")
        if not isinstance(arguments, dict):
            raise ModelOutputError("Tool arguments must be an object.")
        return tool_call(thought, name, arguments)
    if action == "clarify":
        question = payload.get("question")
        if not isinstance(question, str) or not question.strip():
            raise ModelOutputError("A clarify action needs a question.")
        return clarify(thought, question.strip())
    if action == "finish":
        itinerary = payload.get("itinerary")
        if not isinstance(itinerary, dict):
            raise ModelOutputError("A finish action needs an itinerary object.")
        return finish(thought, itinerary)
    raise ModelOutputError("action must be tool, clarify, or finish.")
