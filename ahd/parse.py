"""Turn raw HUD rows into the records published in the state files.

Every parser returns ``None`` for a row without an id, name, state or
coordinates.
"""

from __future__ import annotations

from typing import Any, Final, TypedDict

from ahd.normalize import client_group, normalize_phone, organisation_name

_COORDINATE_DECIMALS: Final = 5
# Excludes the placeholders 0000, 8888 and 9999.
_VALID_YEARS: Final = range(1900, 2101)


class _Location(TypedDict):
    """Fields shared by places and housing authorities."""

    name: str
    address: str
    city: str
    state: str
    zip: str
    lat: float
    lon: float


class Place(TypedDict):
    """One property in a state file."""

    id: str
    kind: str
    name: str
    address: str
    city: str
    state: str
    zip: str
    lat: float
    lon: float
    group: str | None
    units: int | None
    assistedUnits: int | None
    lowIncomeUnits: int | None
    yearPlacedInService: int | None
    phone: str | None
    phoneSource: str | None
    mgmtName: str | None
    alsoLihtc: bool
    phaCode: str | None


class Pha(TypedDict):
    """One public housing authority in a state file."""

    code: str
    name: str
    phone: str | None
    address: str
    city: str
    state: str
    zip: str
    lat: float
    lon: float
    voucherUnits: int | None
    programType: str | None


def has_ended(a: dict[str, Any]) -> bool:
    """Return whether HUD marks the row as no longer part of its program.

    A subsidized property without active assistance charges ordinary rent. A tax
    credit project with ``NONPROG`` is no longer monitored, mostly because its use
    restrictions expired, so its rent may be ordinary too.
    """
    return a.get("HAS_ACTIVE_ASSISTANCE_IND") == "N" or a.get("NONPROG") == "1"


def parse_multifamily(a: dict[str, Any]) -> Place | None:
    """Parse a Multifamily Assisted or Section 202 row."""
    property_id = _text(a.get("PROPERTY_ID"))
    location = _location(a, "PROPERTY_NAME_TEXT", "STD_ST")
    if property_id is None or location is None:
        return None
    phone = normalize_phone(a.get("PROPERTY_ON_SITE_PHONE_NUMBER"))
    source = "site" if phone else None
    if phone is None:
        phone = normalize_phone(a.get("MGMT_CONTACT_MAIN_PHN_NBR"))
        source = "mgmt" if phone else None
    return _place(
        f"mf:{property_id}",
        "subsidized",
        location,
        group=client_group(a.get("CLIENT_GROUP_TYPE")),
        units=_count(a.get("TOTAL_UNIT_COUNT")),
        assisted_units=_count(a.get("TOTAL_ASSISTED_UNIT_COUNT")),
        phone=phone,
        phone_source=source,
        mgmt_name=organisation_name(a.get("MGMT_AGENT_ORG_NAME")),
    )


def parse_lihtc(a: dict[str, Any]) -> Place | None:
    """Parse a Low-Income Housing Tax Credit row."""
    hud_id = _text(a.get("HUD_ID"))
    location = _location(a, "PROJECT", "PROJ_ST")
    if hud_id is None or location is None:
        return None
    return _place(
        f"lihtc:{hud_id}",
        "lihtc",
        location,
        units=_count(a.get("N_UNITS")),
        low_income_units=_count(a.get("LI_UNITS")),
        year=_year(a.get("YR_PIS")),
    )


def parse_public_housing(a: dict[str, Any]) -> Place | None:
    """Parse a public housing development row."""
    code = _text(a.get("DEVELOPMENT_CODE"))
    location = _location(a, "PROJECT_NAME", "STD_ST")
    if code is None or location is None:
        return None
    return _place(
        f"ph:{code}",
        "publicHousing",
        location,
        units=_count(a.get("TOTAL_DWELLING_UNITS")),
        pha_code=_text(a.get("PARTICIPANT_CODE")),
    )


def parse_pha(a: dict[str, Any]) -> Pha | None:
    """Parse a public housing authority row."""
    code = _text(a.get("PARTICIPANT_CODE"))
    location = _location(a, "FORMAL_PARTICIPANT_NAME", "STD_ST")
    if code is None or location is None:
        return None
    return Pha(
        code=code,
        phone=normalize_phone(a.get("HA_PHN_NUM")),
        voucherUnits=_count(a.get("SECTION8_UNITS_CNT")),
        programType=_text(a.get("HA_PROGRAM_TYPE")),
        **location,
    )


def _place(
    place_id: str,
    kind: str,
    location: _Location,
    *,
    group: str | None = None,
    units: int | None = None,
    assisted_units: int | None = None,
    low_income_units: int | None = None,
    year: int | None = None,
    phone: str | None = None,
    phone_source: str | None = None,
    mgmt_name: str | None = None,
    pha_code: str | None = None,
) -> Place:
    """Build a place with every output key present."""
    return Place(
        id=place_id,
        kind=kind,
        group=group,
        units=units,
        assistedUnits=assisted_units,
        lowIncomeUnits=low_income_units,
        yearPlacedInService=year,
        phone=phone,
        phoneSource=phone_source,
        mgmtName=mgmt_name,
        alsoLihtc=False,
        phaCode=pha_code,
        **location,
    )


def _location(a: dict[str, Any], name_field: str, state_field: str) -> _Location | None:
    """Read name, address and coordinates, or ``None`` if a required one is missing."""
    name = _text(a.get(name_field))
    state = _text(a.get(state_field))
    lat, lon = a.get("LAT"), a.get("LON")
    # Zero is a placeholder: no US property is on the equator or prime meridian.
    if name is None or state is None or not lat or not lon:
        return None
    return _Location(
        name=name,
        address=_text(a.get("STD_ADDR")) or "",
        city=_text(a.get("STD_CITY")) or "",
        state=state,
        zip=_zip(a.get("STD_ZIP5")),
        lat=round(float(lat), _COORDINATE_DECIMALS),
        lon=round(float(lon), _COORDINATE_DECIMALS),
    )


def _text(value: str | None) -> str | None:
    """Strip a text column; blank becomes ``None``."""
    return (value or "").strip() or None


def _zip(value: str | None) -> str:
    """Return a ZIP code; the LIHTC layer drops leading zeros, as in ``6120``."""
    text = _text(value) or ""
    return text.zfill(5) if text.isdecimal() else text


def _count(value: int | None) -> int | None:
    """Return a unit count; missing and negative placeholders become ``None``."""
    return None if value is None or value < 0 else int(value)


def _year(value: str | None) -> int | None:
    """Return a year from 1900 to 2100; anything else becomes ``None``."""
    text = (value or "").strip()
    if len(text) != 4 or not text.isdecimal():
        return None
    year = int(text)
    return year if year in _VALID_YEARS else None
