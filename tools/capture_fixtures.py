"""One-off capture of the HUD layer and Census gazetteer test fixtures.

Usage:
    python3.12 -I tools/capture_fixtures.py DOWNLOAD_DIR

DOWNLOAD_DIR must be an existing empty directory outside the repository. The
gazetteer zip is stored there; only the sampled lines are written to the repo.
"""

from __future__ import annotations

import io
import json
import sys
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

BASE_URL: Final = "https://services.arcgis.com/VTyQ9soqVukalItT/arcgis/rest/services"
GAZETTEER_URL: Final = (
    "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/"
    "2024_Gazetteer/2024_Gaz_zcta_national.zip"
)
FIXTURE_DIR: Final = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
STATES: Final = ("CA", "NJ", "NY")
STATE_QUOTA: Final = (7, 7, 6)
PAGE_SIZE: Final = sum(STATE_QUOTA)
REQUIRED_ZIPS: Final = ("07302", "10001", "90012")
GAZETTEER_DATA_LINES: Final = 49
ZIP_PREFIXES: Final = ("07", "08", "1", "9")
TIMEOUT_SECONDS: Final = 60

MULTIFAMILY_FIELDS: Final = (
    "PROPERTY_ID,PROPERTY_NAME_TEXT,STD_ADDR,STD_CITY,STD_ST,STD_ZIP5,LAT,LON,"
    "CLIENT_GROUP_TYPE,TOTAL_UNIT_COUNT,TOTAL_ASSISTED_UNIT_COUNT,"
    "HAS_ACTIVE_ASSISTANCE_IND,PROPERTY_ON_SITE_PHONE_NUMBER,MGMT_AGENT_ORG_NAME,"
    "MGMT_CONTACT_MAIN_PHN_NBR"
)


class CaptureError(RuntimeError):
    """Raised when a response does not have the shape a fixture needs."""


@dataclass(frozen=True)
class Layer:
    """One HUD feature layer and the fixture captured from it."""

    fixture: str
    name: str
    state_field: str
    out_fields: str


MULTIFAMILY: Final = Layer(
    "multifamily_page.json",
    "MULTIFAMILY_PROPERTIES_ASSISTED",
    "STD_ST",
    MULTIFAMILY_FIELDS,
)

LAYERS: Final = (
    MULTIFAMILY,
    Layer("s202_page.json", "HUD_Section_202_Properties", "STD_ST", MULTIFAMILY_FIELDS),
    Layer(
        "lihtc_page.json",
        "LIHTC",
        "PROJ_ST",
        "HUD_ID,PROJECT,STD_ADDR,STD_CITY,PROJ_ST,STD_ZIP5,LAT,LON,"
        "N_UNITS,LI_UNITS,YR_PIS,NONPROG",
    ),
    Layer(
        "pha_page.json",
        "Public_Housing_Authorities",
        "STD_ST",
        "PARTICIPANT_CODE,FORMAL_PARTICIPANT_NAME,HA_PHN_NUM,STD_ADDR,STD_CITY,"
        "STD_ST,STD_ZIP5,LAT,LON,SECTION8_UNITS_CNT,HA_PROGRAM_TYPE",
    ),
    Layer(
        "public_housing_page.json",
        "Public_Housing_Developments",
        "STD_ST",
        "DEVELOPMENT_CODE,PARTICIPANT_CODE,PROJECT_NAME,STD_ADDR,STD_CITY,"
        "STD_ST,STD_ZIP5,LAT,LON,TOTAL_DWELLING_UNITS",
    ),
)


def fetch(url: str) -> bytes:
    """Return the body of an HTTPS GET request."""
    with urllib.request.urlopen(url, timeout=TIMEOUT_SECONDS) as response:
        return response.read()


def query(layer: Layer, params: dict[str, str | int]) -> bytes:
    """Run one query against a layer and return the raw response body."""
    encoded = urllib.parse.urlencode(
        {"returnGeometry": "false", "f": "json", "orderByFields": "OBJECTID"} | params
    )
    return fetch(f"{BASE_URL}/{layer.name}/FeatureServer/0/query?{encoded}")


def object_ids(layer: Layer, where: str, count: int) -> list[int]:
    """Return the first ``count`` OBJECTIDs matching ``where``."""
    body: dict[str, Any] = json.loads(
        query(
            layer,
            {"where": where, "outFields": "OBJECTID", "resultRecordCount": count},
        )
    )
    ids = [feature["attributes"]["OBJECTID"] for feature in body.get("features", [])]
    if len(ids) != count:
        raise CaptureError(f"{layer.name}: wanted {count} ids, got {len(ids)}")
    return ids


def mixed_ids(layer: Layer, skip: int) -> list[int]:
    """Return one page of ids spread over STATES, skipping ``skip`` per state."""
    ids: list[int] = []
    for state, quota in zip(STATES, STATE_QUOTA, strict=True):
        where = f"{layer.state_field}='{state}'"
        ids += object_ids(layer, where, skip + quota)[skip:]
    return ids


def capture_page(layer: Layer, ids: list[int], fixture: str, has_more: bool) -> None:
    """Request PAGE_SIZE records out of ``ids`` and save the response verbatim."""
    states = ",".join(f"'{state}'" for state in STATES)
    id_list = ",".join(map(str, ids))
    raw = query(
        layer,
        {
            "where": f"{layer.state_field} IN ({states}) AND OBJECTID IN ({id_list})",
            "outFields": layer.out_fields,
            "resultOffset": 0,
            "resultRecordCount": PAGE_SIZE,
        },
    )
    body: dict[str, Any] = json.loads(raw)
    count = len(body.get("features", []))
    if count != PAGE_SIZE or bool(body.get("exceededTransferLimit")) != has_more:
        raise CaptureError(
            f"{fixture}: {count} records, "
            f"exceededTransferLimit={body.get('exceededTransferLimit')}"
        )
    (FIXTURE_DIR / fixture).write_bytes(raw)
    print(f"{fixture}: {count} records")


def capture_layer(layer: Layer) -> None:
    """Capture a first page whose server response says more records exist."""
    ids = mixed_ids(layer, skip=0)
    states = ",".join(f"'{state}'" for state in STATES)
    # Higher ids sort after the mixed page, so they only trigger the paging flag.
    extra = object_ids(
        layer, f"{layer.state_field} IN ({states}) AND OBJECTID>{max(ids)}", 5
    )
    capture_page(layer, ids + extra, layer.fixture, has_more=True)


def capture_error() -> None:
    """Save the real error returned for a query on a missing field."""
    raw = query(MULTIFAMILY, {"where": "NO_SUCH_FIELD=1", "outFields": "PROPERTY_ID"})
    if json.loads(raw).get("error", {}).get("code") != 400:
        raise CaptureError(f"expected a code 400 error, got {raw[:200]!r}")
    (FIXTURE_DIR / "arcgis_error.json").write_bytes(raw)
    print("arcgis_error.json: code 400")


def capture_gazetteer(download_dir: Path) -> None:
    """Save the header and a sample of CA, NJ and NY lines of the ZCTA gazetteer."""
    archive = download_dir / "2024_Gaz_zcta_national.zip"
    archive.write_bytes(fetch(GAZETTEER_URL))
    with zipfile.ZipFile(archive) as bundle:
        (member,) = bundle.namelist()
        with bundle.open(member) as handle:
            header, *rows = io.TextIOWrapper(handle, encoding="utf-8").read().splitlines()

    by_zip = {row.split("\t", 1)[0]: row for row in rows}
    others = [
        code
        for code in by_zip
        if code.startswith(ZIP_PREFIXES) and code not in REQUIRED_ZIPS
    ]
    wanted = GAZETTEER_DATA_LINES - len(REQUIRED_ZIPS)
    sampled = others[:: len(others) // wanted][:wanted]
    codes = sorted([*REQUIRED_ZIPS, *sampled])
    lines = [header, *(by_zip[code] for code in codes)]
    (FIXTURE_DIR / "gazetteer_sample.txt").write_text(
        "".join(f"{line.rstrip()}\n" for line in lines), encoding="utf-8"
    )
    print(f"gazetteer_sample.txt: {len(lines)} lines")


def main() -> None:
    """Capture every fixture."""
    if len(sys.argv) != 2:
        raise SystemExit("usage: capture_fixtures.py DOWNLOAD_DIR")
    download_dir = Path(sys.argv[1]).resolve()
    if not download_dir.is_dir() or any(download_dir.iterdir()):
        raise SystemExit("DOWNLOAD_DIR must be an existing empty directory")

    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    for layer in LAYERS:
        capture_layer(layer)
    capture_page(
        MULTIFAMILY,
        mixed_ids(MULTIFAMILY, skip=max(STATE_QUOTA)),
        "multifamily_last_page.json",
        has_more=False,
    )
    capture_error()
    capture_gazetteer(download_dir)


if __name__ == "__main__":
    main()
