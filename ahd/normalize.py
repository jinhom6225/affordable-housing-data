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

_CARE_OF: Final = re.compile(r"\bc/o\b", re.IGNORECASE)
# Words that a person's name does not have. "Trust" and "Estate" alone are left
# out: they also name the trust or the estate of one person.
_ORGANISATION: Final = re.compile(
    r"\b(?:REAL ESTATE|"
    + "|".join(
        """
        AFFORDABLE AGENCY AGING ALLIANCE APARTMENT APARTMENTS APTS ARC ASSET ASSETS
        ASSOC ASSOCIATES ASSOCIATION AUTHORITY BEHAVIORAL BOARD CARE CATHOLIC CENTER
        CENTERS CENTRE CHARITIES CHRISTIAN CHURCH CITY CLUB CO COMMISSION COMMUNITIES
        COMMUNITY COMPANIES COMPANY CONSULTING COOPERATIVE CORP CORPORATION COUNCIL
        COUNTY DEPARTMENT DEVELOPERS DEVELOPMENT DISABILITIES DISTRICT ENTERPRISE
        ENTERPRISES EQUITIES ESTATES FOUNDATION FUND GROUP HA HDFC HEALTH HEALTHCARE
        HOLDING HOLDINGS HOME HOMES HOSPITAL HOUSING HRA HSG INC INCORPORATED
        INSTITUTE INTERNATIONAL INVESTMENT INVESTMENTS INVESTORS LIMITED LIVING LLC
        LLP LP LTD LUTHERAN MANAGEMENT MANAGERS MANOR METHODIST MGMT MGT MHA
        MINISTRIES MINISTRY MORTGAGE NATIONAL NETWORK ORGANIZATION PARTNERS
        PARTNERSHIP PLAZA PROGRAM PROGRAMS PROPERTIES PROPERTY REALTORS REALTY
        REDEVELOPMENT RENTAL RENTALS RESIDENCE RESIDENCES RESIDENTIAL RESOURCES
        RETIREMENT RHA SENIOR SENIORS SERVICE SERVICES SOCIETY SOLUTIONS TERRACE
        TOWER TOWERS TOWN UNITED UNIVERSITY VILLAGE VOLUNTEERS YMCA YWCA
        """.split()
    )
    + r")\b"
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


def organisation_name(name: str | None) -> str | None:
    """Return the name of an organisation, or ``None`` for anything else.

    HUD's column for the management organisation also holds names of private
    landlords. Only a name with a word such as ``Inc`` or ``Housing`` passes, so
    a few organisations are hidden too. Anything after ``c/o`` is cut.
    """
    kept = _CARE_OF.split(name or "", maxsplit=1)[0].strip()
    upper = kept.upper()
    # "L.L.C." needs its periods dropped, "Co.Inc." needs them as separators.
    words = f"{upper.replace('.', '')} {upper.replace('.', ' ')}"
    return kept if _ORGANISATION.search(words) else None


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
