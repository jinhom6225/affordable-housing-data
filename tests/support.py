"""Shared test helpers: repo import path, fixture loading and a fake opener.

``python3 -I`` leaves the repository root off ``sys.path``, so test modules
import this one before they import ``ahd``.
"""

from __future__ import annotations

import io
import json
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Final

ROOT: Final = Path(__file__).resolve().parent.parent
FIXTURE_DIR: Final = ROOT / "tests" / "fixtures"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def fixture_bytes(name: str) -> bytes:
    """Return the raw body of a fixture."""
    return (FIXTURE_DIR / name).read_bytes()


def fixture_rows(name: str) -> list[dict[str, Any]]:
    """Return the attribute rows of a fixture page."""
    body = json.loads(fixture_bytes(name))
    return [feature["attributes"] for feature in body["features"]]


class FakeOpener:
    """Stand-in for ``urlopen`` that replays bodies or raises exceptions."""

    def __init__(self, *replies: bytes | Exception) -> None:
        self._replies = list(replies)
        self.urls: list[str] = []

    def __call__(self, url: str, timeout: float | None = None) -> io.BytesIO:
        self.urls.append(url)
        reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO(reply)

    def params(self, call: int) -> dict[str, str]:
        """Return the query parameters of one recorded call."""
        query = urllib.parse.urlsplit(self.urls[call]).query
        return dict(urllib.parse.parse_qsl(query))
