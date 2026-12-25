"""Find places whose position is far outside their state."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Final

from ahd.geo import distance_m
from ahd.zips import ZipRow

# HUD has places with the position of another state. One of them stretches the
# box of its state, so the app would download that state far away from it.
# Correct places in remote Alaska are up to about 60 miles from a ZIP centre.
_LIMIT_METRES: Final = 100 * 1609.344

Record = dict[str, Any]


def split_misplaced(
    places: list[Record], zip_table: list[ZipRow]
) -> tuple[list[Record], list[Record]]:
    """Separate places over 100 miles from every ZIP centre of their state.

    A state without ZIP codes in the table keeps all its places.

    Returns:
        The places to keep and the misplaced ones, both in the given order.
    """
    centres: defaultdict[str, dict[str, tuple[float, float]]] = defaultdict(dict)
    for code, lat, lon, state in zip_table:
        centres[state][code] = (lat, lon)
    kept: list[Record] = []
    misplaced: list[Record] = []
    for place in places:
        is_near = _is_near(place, centres.get(place["state"], {}))
        (kept if is_near else misplaced).append(place)
    return kept, misplaced


def _is_near(place: Record, centres: dict[str, tuple[float, float]]) -> bool:
    if not centres:
        return True
    # The place's own ZIP almost always settles it without a full search.
    own = centres.get(place["zip"])
    candidates = [own, *centres.values()] if own else centres.values()
    return any(
        distance_m(place["lat"], place["lon"], lat, lon) <= _LIMIT_METRES
        for lat, lon in candidates
    )
