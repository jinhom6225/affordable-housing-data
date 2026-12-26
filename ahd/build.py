"""Build and publish the per-state files, the index and the ZIP table."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections import Counter
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from ahd import arcgis, parse
from ahd.merge import Record, add_202, dedupe_lihtc
from ahd.misplaced import split_misplaced
from ahd.zips import build_zip_table, format_zip_table, read_gazetteer

SCHEMA_VERSION: Final = 1
# 50 states, DC and the territories HUD serves.
STATES: Final = frozenset(
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT "
    "NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY "
    "DC PR VI GU MP AS".split()
)
KINDS: Final = ("subsidized", "publicHousing", "lihtc")
INDEX: Final = "v1/index.json"
ZIPS: Final = "v1/zips.csv"
_STATIC_FILES: Final = {
    ".nojekyll": b"",
    "index.html": (
        b"<!doctype html><title>Data files</title><p>Data files for an apartment "
        b"finder app. Independent app. Not affiliated with HUD or any government "
        b"agency.</p>\n"
    ),
}
_PARSERS: Final[dict[str, Callable[[Record], Any]]] = {
    "multifamily": parse.parse_multifamily,
    "s202": parse.parse_multifamily,
    "lihtc": parse.parse_lihtc,
    "pha": parse.parse_pha,
    "public_housing": parse.parse_public_housing,
}
_EMAIL: Final = re.compile(r"[\w.+-]+@[\w-]+\.\w")

Fetch = Callable[[arcgis.LayerSpec, str], list[Record]]


class GuardError(Exception):
    """Raised when a result is too suspicious to publish."""


@dataclass(frozen=True)
class Paths:
    """Output location. The parent of ``docs`` must be on the same file system."""

    docs: Path


@dataclass(frozen=True)
class _StateData:
    """Sorted records of one state."""

    state: str
    places: list[Record]
    phas: list[Record]

    def counts(self) -> dict[str, int]:
        """Return the number of places by kind and of housing authorities."""
        kinds = Counter(place["kind"] for place in self.places)
        return {**{kind: kinds[kind] for kind in KINDS}, "phas": len(self.phas)}


def guard(state: str, new_count: int, prev_count: int | None) -> None:
    """Reject an empty result or one below 70% of the previous count.

    Args:
        state: Name of what is counted, used in the message.
        new_count: Number of records in this run.
        prev_count: Number published last time, ``None`` if there is none.

    Raises:
        GuardError: The new count is not plausible.
    """
    if new_count == 0:
        raise GuardError(f"{state}: no records (previously {prev_count})")
    if prev_count is not None and new_count * 10 < prev_count * 7:
        raise GuardError(f"{state}: {new_count} records, previously {prev_count}")


def bbox(records: list[Record]) -> list[float]:
    """Return ``[minLat, minLon, maxLat, maxLon]``."""
    lats = [record["lat"] for record in records]
    lons = [record["lon"] for record in records]
    return [min(lats), min(lons), max(lats), max(lons)]


def run(
    paths: Paths,
    *,
    gazetteer_path: Path,
    now: datetime,
    fetch: Fetch = arcgis.fetch_layer,
    accept_drop: Collection[str] = (),
) -> dict[str, Any]:
    """Download every layer and publish the files that changed.

    Nothing under ``docs`` is touched unless every layer was downloaded and
    every guard passed.

    Args:
        paths: Output location.
        gazetteer_path: Census ZCTA Gazetteer file.
        now: Time to record in changed files.
        fetch: Downloads all rows of a layer.
        accept_drop: States whose own count may fall. One that has no data left
            is removed from the index and its file is deleted.

    Returns:
        Statistics of the run; ``unchanged`` is true if no file was written or
        removed.

    Raises:
        ArcgisError: A layer could not be downloaded.
        GuardError: A result is empty, much smaller than the published one or
            contains an e-mail address, or the published index is unusable.
        ValueError: The gazetteer is malformed or ``accept_drop`` has an
            unknown state.
    """
    unknown = sorted(set(accept_drop) - STATES)
    if unknown:
        raise ValueError(f"unknown state in accept_drop: {', '.join(unknown)}")
    gazetteer = read_gazetteer(gazetteer_path)
    previous = _previous_entries(paths.docs)
    layers: dict[str, list[Record]] = {}
    layer_stats: dict[str, dict[str, Any]] = {}
    for key, spec in arcgis.LAYERS.items():
        layers[key], layer_stats[key] = _clean_layer(key, fetch(spec, "1=1"))

    subsidized = add_202(layers["multifamily"], layers["s202"])
    # Subsidized places go first, so they win when both kinds match.
    subsidized, unmatched = dedupe_lihtc(subsidized, layers["lihtc"])
    public_housing, lihtc = dedupe_lihtc(layers["public_housing"], unmatched)
    merged = [*subsidized, *public_housing, *lihtc]
    zip_table = build_zip_table(gazetteer, [*merged, *layers["pha"]])
    # Before the table is used to judge the places.
    old_zips = _read(paths.docs / ZIPS)
    old_zip_count = None if old_zips is None else len(old_zips.splitlines())
    guard("zips.csv", len(zip_table), old_zip_count)
    places, misplaced = split_misplaced(merged, zip_table)
    states = _by_state(places, layers["pha"])
    _guard_totals(states, previous, accept_drop)
    _reject_emails([*places, *layers["pha"]])

    files = _changed_files(paths.docs, states, format_zip_table(zip_table), now)
    gone = sorted(set(accept_drop) - {data.state for data in states})
    removed = [s for s in gone if (paths.docs / _state_file(s)).exists()]
    _publish(paths.docs, files)
    # Only now, so that the published index never lists a missing file.
    for state in removed:
        (paths.docs / _state_file(state)).unlink()
    return {
        "unchanged": not files and not removed,
        "filesWritten": len(files),
        "states": len(states),
        "places": len(places),
        "zips": len(zip_table),
        "counts": _national(state.counts() for state in states),
        "added202": len(subsidized) - len(layers["multifamily"]),
        "mergedLihtc": {
            "subsidized": len(layers["lihtc"]) - len(unmatched),
            "publicHousing": len(unmatched) - len(lihtc),
        },
        "misplaced": sorted(place["id"] for place in misplaced),
        "removedStates": removed,
        "phaOnlyStates": [state.state for state in states if not state.places],
        "layers": layer_stats,
    }


def _clean_layer(key: str, rows: list[Record]) -> tuple[list[Record], dict[str, Any]]:
    """Parse one layer, keeping known states and the first record of each id."""
    id_field = "code" if key == "pha" else "id"
    kept: dict[str, Record] = {}
    other_states: Counter[str] = Counter()
    ended = skipped = duplicates = 0
    for row in rows:
        if parse.has_ended(row):
            ended += 1
            continue
        record = _PARSERS[key](row)
        if record is None:
            skipped += 1
        elif record["state"] not in STATES:
            other_states[record["state"]] += 1
        elif record[id_field] in kept:
            duplicates += 1
        else:
            kept[record[id_field]] = record
    guard(f"layer {key}", len(kept), None)
    return list(kept.values()), {
        "fetched": len(rows),
        "kept": len(kept),
        "ended": ended,
        "skipped": skipped,
        "duplicates": duplicates,
        "otherStates": dict(sorted(other_states.items())),
    }


def _by_state(places: list[Record], phas: list[Record]) -> list[_StateData]:
    """Group and sort the records, one entry per state that has any."""
    grouped: dict[str, tuple[list[Record], list[Record]]] = {
        state: ([], [])
        for state in sorted({record["state"] for record in [*places, *phas]})
    }
    for place in places:
        grouped[place["state"]][0].append(place)
    for pha in phas:
        grouped[pha["state"]][1].append(pha)
    return [
        _StateData(
            state,
            sorted(state_places, key=lambda place: place["id"]),
            sorted(state_phas, key=lambda pha: pha["code"]),
        )
        for state, (state_places, state_phas) in grouped.items()
    ]


def _state_file(state: str) -> str:
    """Return the path of a state file below ``docs``."""
    return f"v1/states/{state}.json"


def _previous_entries(docs: Path) -> dict[str, Any]:
    """Return the published index entries by state, empty before the first run.

    Raises:
        GuardError: Files were published but the index is missing or unusable,
            so nothing can be compared.
    """
    path = docs / INDEX
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        if any((docs / "v1" / "states").glob("*.json")):
            raise GuardError(f"{path} is missing but state files exist") from None
        return {}
    try:
        entries = {
            entry["state"]: {
                "count": int(entry["count"]),
                "counts": {k: int(entry["counts"][k]) for k in (*KINDS, "phas")},
            }
            for entry in json.loads(raw)["states"]
        }
    except (ValueError, KeyError, TypeError) as error:
        raise GuardError(f"previous index {path} is unreadable: {error!r}") from error
    if not entries:
        raise GuardError(f"previous index {path} lists no states")
    return entries


def _guard_totals(
    states: list[_StateData], previous: dict[str, Any], accept_drop: Collection[str]
) -> None:
    """Compare every state and every national total with the published index.

    States in ``accept_drop`` count only towards the national totals.
    """
    current = {data.state: data for data in states}
    for state in sorted((current.keys() | previous.keys()) - set(accept_drop)):
        old = previous[state]["count"] if state in previous else None
        data = current.get(state)
        # A state with authorities only never had places to lose.
        if data is not None and not data.places and not old:
            continue
        guard(state, len(data.places) if data else 0, old)
    totals = _national(data.counts() for data in states)
    old_totals = _national(entry["counts"] for entry in previous.values())
    for kind, total in totals.items():
        guard(f"national {kind}", total, old_totals[kind] if previous else None)


def _reject_emails(records: list[Record]) -> None:
    """Raise ``GuardError`` if a record holds an e-mail address.

    The message names the record only: logs may be public.
    """
    for record in records:
        if _EMAIL.search(json.dumps(record, ensure_ascii=False)):
            record_id = record.get("id") or record["code"]
            if _EMAIL.search(record_id):
                record_id = f"a {record['state']} record"
            raise GuardError(f"{record_id}: contains an e-mail address")


def _national(counts: Iterable[dict[str, int]]) -> dict[str, int]:
    """Add up per-state counts."""
    total: Counter[str] = Counter()
    for state_counts in counts:
        total.update(state_counts)
    return {kind: total[kind] for kind in (*KINDS, "phas")}


def _changed_files(
    docs: Path, states: list[_StateData], zips: str, now: datetime
) -> dict[str, bytes]:
    """Return new contents by path below ``docs``, with the index last."""
    generated_at = now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    contents = {**_STATIC_FILES, ZIPS: zips.encode()}
    entries = []
    for data in states:
        path = _state_file(data.state)
        body = {"state": data.state, "places": data.places, "phas": data.phas}
        raw = _render_or_keep(docs / path, body, generated_at)
        contents[path] = raw
        entries.append(
            {
                "state": data.state,
                "file": path.removeprefix("v1/"),
                "bytes": len(raw),
                "count": len(data.places),
                "counts": data.counts(),
                "sha256": hashlib.sha256(raw).hexdigest(),
                "bbox": bbox(data.places or data.phas),
            }
        )

    changed = {
        name: raw for name, raw in contents.items() if _read(docs / name) != raw
    }
    index = {"states": entries}
    if changed.keys() - _STATIC_FILES.keys():
        changed[INDEX] = _render(index, generated_at)
    else:
        # Differs only if an earlier run stopped before it replaced the index.
        raw = _render_or_keep(docs / INDEX, index, generated_at)
        if _read(docs / INDEX) != raw:
            changed[INDEX] = raw
    return changed


def _render(body: Record, generated_at: str) -> bytes:
    """Return compact UTF-8 JSON with the common header fields first."""
    header = {"schemaVersion": SCHEMA_VERSION, "generatedAt": generated_at}
    return json.dumps(
        {**header, **body},
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ).encode()


def _render_or_keep(path: Path, body: Record, generated_at: str) -> bytes:
    """Render ``body``, or return the published bytes if only the time differs."""
    old = _read(path)
    if old is not None:
        try:
            unchanged = _render(body, json.loads(old)["generatedAt"]) == old
        except (ValueError, KeyError, TypeError):
            unchanged = False  # damaged file: replace it
        if unchanged:
            return old
    return _render(body, generated_at)


def _read(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _publish(docs: Path, files: dict[str, bytes]) -> None:
    """Stage every file next to ``docs``, then move them in, in dict order."""
    if not files:
        return
    docs.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".docs-staging-", dir=docs.parent))
    staged = {name: staging / name.replace("/", "__") for name in files}
    try:
        for name, raw in files.items():
            staged[name].write_bytes(raw)
            if staged[name].read_bytes() != raw:
                raise OSError(f"{staged[name]} was not written completely")
        for name, source in staged.items():
            target = docs / name
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(source, target)
    finally:
        for source in staged.values():
            source.unlink(missing_ok=True)
        staging.rmdir()
