"""Build the table of ZIP codes with a position and a state."""

from __future__ import annotations

import csv
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Final

from ahd.geo import distance_m

_ZIP: Final = re.compile(r"[0-9]{5}")
_COLUMNS: Final = ("GEOID", "INTPTLAT", "INTPTLONG")

ZipRow = tuple[str, float, float, str]


def read_gazetteer(path: Path) -> list[tuple[str, float, float]]:
    """Read ZIP, latitude and longitude from a Census ZCTA Gazetteer file.

    Raises:
        ValueError: A column is missing, a row is malformed or there are no rows.
    """
    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.reader(file, delimiter="\t", quoting=csv.QUOTE_NONE)
        header = [name.strip() for name in next(reader, [])]
        if not set(_COLUMNS) <= set(header):
            raise ValueError(f"gazetteer needs the columns {', '.join(_COLUMNS)}")
        positions = [header.index(name) for name in _COLUMNS]
        rows = []
        for cells in reader:
            try:
                zip_code, lat, lon = (cells[i].strip() for i in positions)
                rows.append(_checked(zip_code, float(lat), float(lon)))
            except (IndexError, ValueError) as error:
                raise ValueError(
                    f"gazetteer line {reader.line_num} is malformed"
                ) from error
    if not rows:
        raise ValueError("gazetteer has no rows")
    return rows


def build_zip_table(
    gazetteer_rows: list[tuple[str, float, float]], records: list[dict[str, Any]]
) -> list[ZipRow]:
    """Add a state to every ZIP code, in ZIP order.

    The state is the most common one among the records with that ZIP, else among
    those whose ZIP starts with the same three digits, else that of the nearest
    record.
    Ties go to the first state code in alphabetical order.
    """
    counts: defaultdict[str, Counter[str]] = defaultdict(Counter)
    for record in records:
        if _ZIP.fullmatch(record["zip"]):
            for key in (record["zip"], record["zip"][:3]):
                counts[key][record["state"]] += 1
    majority = {
        key: min(states, key=lambda state: (-states[state], state))
        for key, states in counts.items()
    }
    return [
        (
            code,
            lat,
            lon,
            majority.get(code)
            or majority.get(code[:3])
            or _nearest_state(lat, lon, records),
        )
        for code, lat, lon in sorted(gazetteer_rows)
    ]


def format_zip_table(rows: list[ZipRow]) -> str:
    """Return the table as CSV without a header, coordinates to four decimals."""
    return "".join(
        f"{code},{lat:.4f},{lon:.4f},{state}\n" for code, lat, lon, state in rows
    )


def _checked(code: str, lat: float, lon: float) -> tuple[str, float, float]:
    """Return the values unchanged, or raise ``ValueError`` if one is impossible."""
    # The comparisons are also false for NaN.
    if not (_ZIP.fullmatch(code) and -90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("value out of range")
    return code, lat, lon


def _nearest_state(lat: float, lon: float, records: list[dict[str, Any]]) -> str:
    nearest = min(
        records,
        key=lambda r: (distance_m(lat, lon, r["lat"], r["lon"]), r["state"]),
    )
    return str(nearest["state"])
