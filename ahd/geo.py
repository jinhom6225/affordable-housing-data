"""Distance on the earth's surface."""

from __future__ import annotations

import math
from typing import Final

_EARTH_RADIUS_METRES: Final = 6_371_008.8


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return the great-circle distance in metres."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    half_lat = (phi2 - phi1) / 2
    half_lon = math.radians(lon2 - lon1) / 2
    a = (
        math.sin(half_lat) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(half_lon) ** 2
    )
    return 2 * _EARTH_RADIUS_METRES * math.asin(math.sqrt(a))
