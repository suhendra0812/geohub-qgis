"""Errors raised by the GeoHub client."""

from __future__ import annotations

import json


class ApiError(Exception):
    """A failed API call. ``status`` is the HTTP status, 0 for network errors."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"{status}: {message}" if status else message)
        self.status = status
        self.message = message


def error_message(body: bytes) -> str:
    """The ``error.message`` of a GeoHub error body, "" when there is none."""
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return ""
    if isinstance(data, dict) and isinstance(data.get("error"), dict):
        return str(data["error"].get("message") or "")
    return ""
