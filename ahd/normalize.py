"""Normalize raw HUD column values."""

from __future__ import annotations

import re
from typing import Final

_EXTENSION: Final = re.compile(
    r"\s*(?:extension|ext|ex|x|#)\s*[.:]?\s*\d+\s*$", re.IGNORECASE
)
_CLIENT_GROUPS: Final = {
    "Elderly": "elderly",
    "Disabled": "disabled",
    "Family": "family",
}
_STOPWORDS: Final = frozenset(
    "APTS APARTMENTS APARTMENT APT LP LLC INC THE OF HOUSING HOMES EHP".split()
)


def normalize_phone(raw: str | None) -> str | None:
    """Return the ten digits of a US phone number, without any extension.

    A leading country code ``1`` is removed. Anything that does not leave
    exactly ten digits gives ``None``, as does an area or exchange code that
    starts with 0 or 1 (not assignable, typically a placeholder).
    """
    if raw is None:
        return None
    digits = re.sub(r"\D", "", _EXTENSION.sub("", raw))
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) != 10 or digits[0] in "01" or digits[3] in "01":
        return None
    return digits


def client_group(raw: str | None) -> str | None:
    """Map ``CLIENT_GROUP_TYPE`` to elderly, disabled, family or ``None``."""
    return _CLIENT_GROUPS.get((raw or "").strip())


def norm_address(addr: str | None) -> str:
    """Return the address in upper case with single spaces, for matching."""
    return " ".join((addr or "").upper().split())


def name_tokens(name: str | None) -> frozenset[str]:
    """Return the distinctive words of a property name.

    Periods and apostrophes are dropped first so that ``L.P.`` matches the
    stopword ``LP``; other punctuation separates words.
    """
    compact = re.sub(r"[.'’]", "", (name or "").upper())
    return frozenset(re.findall(r"[^\W_]+", compact)) - _STOPWORDS
