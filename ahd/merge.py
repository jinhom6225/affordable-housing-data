"""Combine HUD layers that describe the same buildings."""

from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Iterable
from typing import Any, Final

from ahd.geo import distance_m
from ahd.normalize import name_tokens, norm_address

NEAR_METRES: Final = 50.0
# At least 50 m of longitude up to 77 degrees north, so that a match is always
# in the same or an adjacent cell. The northernmost US town is at 71 degrees.
_CELL_DEGREES: Final = 0.002

# Words that many unrelated properties have in their names.
_GENERIC_WORDS: Final = frozenset(
    "MANOR MANORS VILLAGE VILLAGES VILLA VILLAS PLAZA TOWER TOWERS PHASE HOUSE "
    "HOUSES PLACE COURT COURTS TERRACE GARDEN GARDENS SENIOR SENIORS ELDERLY "
    "PARK SQUARE COMMONS ESTATES HEIGHTS CENTER CENTRE RESIDENCE RESIDENCES "
    "COMMUNITY LIVING AFFORDABLE FAMILY LTD LIMITED PARTNERSHIP ASSOCIATES "
    "COMPLEX BUILDING BUILDINGS CENTRAL DE DEL LA LAS LOS EL Y "
    "NORTH SOUTH EAST WEST AND AT ON IN FOR NEW STREET ST AVENUE AVE".split()
)
# A number, a single letter or a roman numeral up to 39. Higher numerals are
# left out because DIX and similar are names.
_NUMBERING: Final = re.compile(r"[0-9]+|[A-Z]|X{0,3}(?:IX|IV|V?I{0,3})")

Record = dict[str, Any]
_Cell = tuple[int, int]


def add_202(mf: list[Record], s202: list[Record]) -> list[Record]:
    """Return the multifamily places plus the Section 202 places missing there."""
    known = {place["id"] for place in mf}
    return [*mf, *(place for place in s202 if place["id"] not in known)]


def dedupe_lihtc(
    places: list[Record], lihtc: list[Record]
) -> tuple[list[Record], list[Record]]:
    """Fold tax credit places into another place at the same building.

    Returns:
        The other places, with ``alsoLihtc`` set on the matched ones, and
        the tax credit places that matched nothing.
    """
    matches = find_lihtc_matches(places, lihtc)
    merged_ids = {place_id for place_id, _ in matches.values()}
    return (
        [{**p, "alsoLihtc": True} if p["id"] in merged_ids else p for p in places],
        [p for p in lihtc if p["id"] not in matches],
    )


def find_lihtc_matches(
    places: list[Record], lihtc: list[Record]
) -> dict[str, tuple[str, str]]:
    """Map tax credit ids to the id of the matching place and the rule that matched.

    The rule is ``address`` (same address and ZIP code) or ``near`` (within
    50 m with matching names, see ``_names_match``). An address match
    wins over a near one, then the nearest place, then the lowest id.
    """
    by_address: defaultdict[tuple[str, str], list[Record]] = defaultdict(list)
    by_cell: defaultdict[_Cell, list[Record]] = defaultdict(list)
    for place in places:
        key = _address_key(place)
        if key:
            by_address[key].append(place)
        by_cell[_cell(place)].append(place)

    matches: dict[str, tuple[str, str]] = {}
    for credit in lihtc:
        key = _address_key(credit)
        rule = "address"
        found = _nearest(credit, by_address.get(key, []) if key else [])
        if found is None:
            rule = "near"
            found = _nearest(credit, _near_candidates(credit, by_cell))
        if found is not None:
            matches[credit["id"]] = (found["id"], rule)
    return matches


def _address_key(place: Record) -> tuple[str, str] | None:
    """Return the address and ZIP to match on, or ``None`` if either is blank."""
    address = norm_address(place["address"])
    return (address, place["zip"]) if address and place["zip"] else None


def _cell(place: Record) -> _Cell:
    """Return the grid cell of a place."""
    return (
        math.floor(place["lat"] / _CELL_DEGREES),
        math.floor(place["lon"] / _CELL_DEGREES),
    )


def _near_candidates(
    credit: Record, by_cell: dict[_Cell, list[Record]]
) -> Iterable[Record]:
    """Yield places within 50 m with a matching name."""
    row, column = _cell(credit)
    for near_row in range(row - 1, row + 2):
        for near_column in range(column - 1, column + 2):
            for place in by_cell.get((near_row, near_column), ()):
                if _distance(credit, place) <= NEAR_METRES and _names_match(
                    credit, place
                ):
                    yield place


def _names_match(a: Record, b: Record) -> bool:
    """Return whether two neighbours have the same name or share a telling word.

    Generic housing words, numbering and the words of either city do not count
    as telling, but names with exactly the same words always match.
    """
    a_words, b_words = name_tokens(a["name"]), name_tokens(b["name"])
    if a_words == b_words:
        return bool(a_words)
    cities = name_tokens(a["city"]) | name_tokens(b["city"])
    return any(
        not _NUMBERING.fullmatch(word)
        for word in (a_words & b_words) - _GENERIC_WORDS - cities
    )


def _nearest(origin: Record, places: Iterable[Record]) -> Record | None:
    """Return the closest place, the lowest id on a tie."""
    return min(places, key=lambda p: (_distance(origin, p), p["id"]), default=None)


def _distance(a: Record, b: Record) -> float:
    return distance_m(a["lat"], a["lon"], b["lat"], b["lon"])
