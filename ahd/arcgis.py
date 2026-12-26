"""Download rows from the HUD Open Data ArcGIS feature layers."""

from __future__ import annotations

import http.client
import json
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final

BASE_URL: Final = "https://services.arcgis.com/VTyQ9soqVukalItT/arcgis/rest/services"
TIMEOUT_SECONDS: Final = 60
ATTEMPTS: Final = 3
PAGE_PAUSE_SECONDS: Final = 1
# The largest layer needs about 26 pages; more means the server is not paging.
MAX_PAGES: Final = 100

# Columns for personal names and e-mail addresses are never requested: every list
# below is an explicit allow-list. MGMT_AGENT_ORG_NAME still holds some personal
# names, which organisation_name() removes.
_MULTIFAMILY_FIELDS: Final = (
    "PROPERTY_ID",
    "PROPERTY_NAME_TEXT",
    "STD_ADDR",
    "STD_CITY",
    "STD_ST",
    "STD_ZIP5",
    "LAT",
    "LON",
    "CLIENT_GROUP_TYPE",
    "TOTAL_UNIT_COUNT",
    "TOTAL_ASSISTED_UNIT_COUNT",
    "HAS_ACTIVE_ASSISTANCE_IND",
    "PROPERTY_ON_SITE_PHONE_NUMBER",
    "MGMT_AGENT_ORG_NAME",
    "MGMT_CONTACT_MAIN_PHN_NBR",
)


@dataclass(frozen=True)
class LayerSpec:
    """One feature layer: service name, requested columns and page size."""

    name: str
    fields: tuple[str, ...]
    page_size: int


LAYERS: Final[dict[str, LayerSpec]] = {
    "multifamily": LayerSpec(
        "MULTIFAMILY_PROPERTIES_ASSISTED", _MULTIFAMILY_FIELDS, 2000
    ),
    "s202": LayerSpec("HUD_Section_202_Properties", _MULTIFAMILY_FIELDS, 1000),
    "lihtc": LayerSpec(
        "LIHTC",
        (
            "HUD_ID",
            "PROJECT",
            "STD_ADDR",
            "STD_CITY",
            "PROJ_ST",
            "STD_ZIP5",
            "LAT",
            "LON",
            "N_UNITS",
            "LI_UNITS",
            "YR_PIS",
            "NONPROG",
        ),
        2000,
    ),
    "pha": LayerSpec(
        "Public_Housing_Authorities",
        (
            "PARTICIPANT_CODE",
            "FORMAL_PARTICIPANT_NAME",
            "HA_PHN_NUM",
            "STD_ADDR",
            "STD_CITY",
            "STD_ST",
            "STD_ZIP5",
            "LAT",
            "LON",
            "SECTION8_UNITS_CNT",
            "HA_PROGRAM_TYPE",
        ),
        10000,
    ),
    "public_housing": LayerSpec(
        "Public_Housing_Developments",
        (
            "DEVELOPMENT_CODE",
            "PARTICIPANT_CODE",
            "PROJECT_NAME",
            "STD_ADDR",
            "STD_CITY",
            "STD_ST",
            "STD_ZIP5",
            "LAT",
            "LON",
            "TOTAL_DWELLING_UNITS",
        ),
        10000,
    ),
}


class ArcgisError(Exception):
    """Raised when a layer cannot be downloaded completely."""


def fetch_layer(
    spec: LayerSpec,
    where: str,
    opener: Callable[..., Any] = urllib.request.urlopen,
    sleep: Callable[[float], object] = time.sleep,
) -> list[dict[str, Any]]:
    """Return the attributes of every row of a layer that matches ``where``.

    Pages are requested in OBJECTID order with a one second pause between them.

    Args:
        spec: Layer to query.
        where: ArcGIS SQL filter, ``1=1`` for every row.
        opener: Called as ``opener(url, timeout=...)``; returns a context
            manager with a ``read`` method.
        sleep: Called with the number of seconds to wait.

    Raises:
        ArcgisError: A page still failed on the third attempt, or the server
            still reported more rows after ``MAX_PAGES`` pages.
    """
    rows: list[dict[str, Any]] = []
    for _ in range(MAX_PAGES):
        page, has_more = _fetch_page(spec, where, len(rows), opener, sleep)
        rows.extend(page)
        if not has_more:
            return rows
        sleep(PAGE_PAUSE_SECONDS)
    raise ArcgisError(f"{spec.name} still has more rows after {MAX_PAGES} pages")


def _fetch_page(
    spec: LayerSpec,
    where: str,
    offset: int,
    opener: Callable[..., Any],
    sleep: Callable[[float], object],
) -> tuple[list[dict[str, Any]], bool]:
    """Download one page, retrying with exponential backoff."""
    query = urllib.parse.urlencode(
        {
            "where": where,
            "outFields": ",".join(spec.fields),
            "returnGeometry": "false",
            "f": "json",
            "orderByFields": "OBJECTID",
            "resultOffset": offset,
            "resultRecordCount": spec.page_size,
        }
    )
    url = f"{BASE_URL}/{spec.name}/FeatureServer/0/query?{query}"
    for attempt in range(ATTEMPTS):
        if attempt:
            sleep(2**attempt)
        try:
            with opener(url, timeout=TIMEOUT_SECONDS) as response:
                return _read_page(response.read())
        # OSError covers URLError, HTTPError and timeouts; ValueError covers
        # undecodable bodies and unexpected shapes.
        except (OSError, http.client.HTTPException, ValueError) as error:
            last_error = error
    raise ArcgisError(
        f"{spec.name} at offset {offset} failed {ATTEMPTS} times: {last_error}"
    ) from last_error


def _read_page(raw: bytes) -> tuple[list[dict[str, Any]], bool]:
    """Return the rows of a response body and whether more rows follow.

    Raises:
        ValueError: The body is not a result page. ArcGIS reports failures as
            an ``error`` object with HTTP status 200.
    """
    body = json.loads(raw)
    if not isinstance(body, dict):
        raise ValueError("response is not a JSON object")
    if "error" in body:
        raise ValueError(f"server error: {body['error']}")
    features = body.get("features")
    if not isinstance(features, list):
        raise ValueError("response has no feature list")
    try:
        rows = [feature["attributes"] for feature in features]
    except (KeyError, TypeError) as error:
        raise ValueError("feature without attributes") from error
    has_more = bool(body.get("exceededTransferLimit"))
    if has_more and not rows:
        raise ValueError("empty page that claims more rows")
    return rows, has_more
