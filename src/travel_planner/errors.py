"""Errors a tool returns to the agent loop. These are observations, not crashes."""

from __future__ import annotations


class ToolError(Exception):
    def __init__(self, code: str, message: str, details: dict | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}
