"""Tests for paging, retries and layer definitions."""

from __future__ import annotations

import http.client
import json
import unittest
import urllib.error

from support import FakeOpener, fixture_bytes

from ahd.arcgis import LAYERS, MAX_PAGES, ArcgisError, fetch_layer

SPEC = LAYERS["multifamily"]


class LayerSpecTest(unittest.TestCase):
    def test_layers_and_page_sizes(self) -> None:
        self.assertEqual(
            {key: (spec.name, spec.page_size) for key, spec in LAYERS.items()},
            {
                "multifamily": ("MULTIFAMILY_PROPERTIES_ASSISTED", 2000),
                "s202": ("HUD_Section_202_Properties", 1000),
                "lihtc": ("LIHTC", 2000),
                "pha": ("Public_Housing_Authorities", 10000),
                "public_housing": ("Public_Housing_Developments", 10000),
            },
        )

    def test_out_fields_match_captured_fixtures(self) -> None:
        for key, spec in LAYERS.items():
            body = json.loads(fixture_bytes(f"{key}_page.json"))
            returned = set(body["features"][0]["attributes"])
            self.assertEqual(set(spec.fields), returned, key)

    def test_out_fields_exclude_private(self) -> None:
        for spec in LAYERS.values():
            self.assertFalse(
                {
                    "MGMT_CONTACT_FULL_NAME",
                    "MGMT_CONTACT_EMAIL_TEXT",
                    "EXEC_DIR_PHONE",
                    "EXEC_DIR_EMAIL",
                    "PROJECT_MANAGER_NAME_TEXT",
                    "HA_EMAIL_ADDR_TEXT",
                }
                & set(spec.fields)
            )
            self.assertFalse([f for f in spec.fields if f.startswith("EXEC_DIR")])


class FetchLayerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.sleeps: list[float] = []

    def fetch(self, opener: FakeOpener, where: str = "1=1") -> list[dict]:
        return fetch_layer(SPEC, where, opener=opener, sleep=self.sleeps.append)

    def test_paging_until_no_transfer_limit(self) -> None:
        opener = FakeOpener(
            fixture_bytes("multifamily_page.json"),
            fixture_bytes("multifamily_last_page.json"),
        )
        rows = self.fetch(opener)
        self.assertEqual(len(opener.urls), 2)
        self.assertEqual(len(rows), 40)
        self.assertEqual(rows[0]["PROPERTY_ID"], "800000040")
        self.assertEqual(self.sleeps, [1])
        self.assertEqual(opener.params(0)["resultOffset"], "0")
        self.assertEqual(opener.params(1)["resultOffset"], "20")

    def test_query_parameters(self) -> None:
        opener = FakeOpener(fixture_bytes("multifamily_last_page.json"))
        self.fetch(opener, where="STD_ST='CA'")
        self.assertTrue(
            opener.urls[0].startswith(
                "https://services.arcgis.com/VTyQ9soqVukalItT/arcgis/rest/services/"
                "MULTIFAMILY_PROPERTIES_ASSISTED/FeatureServer/0/query?"
            )
        )
        self.assertEqual(
            opener.params(0),
            {
                "where": "STD_ST='CA'",
                "outFields": ",".join(SPEC.fields),
                "returnGeometry": "false",
                "f": "json",
                "orderByFields": "OBJECTID",
                "resultOffset": "0",
                "resultRecordCount": "2000",
            },
        )

    def test_error_payload_raises_after_retries(self) -> None:
        error = fixture_bytes("arcgis_error.json")
        opener = FakeOpener(error, error, error)
        with self.assertRaisesRegex(ArcgisError, "Cannot perform query"):
            self.fetch(opener)
        self.assertEqual(len(opener.urls), 3)
        self.assertEqual(self.sleeps, [2, 4])

    def test_transient_failures_are_retried(self) -> None:
        page = fixture_bytes("multifamily_last_page.json")
        failures: list[bytes | Exception] = [
            urllib.error.HTTPError("u", 503, "busy", None, None),
            urllib.error.URLError("down"),
            TimeoutError("slow"),
            http.client.IncompleteRead(b""),
            b"<html>not json</html>",
            fixture_bytes("arcgis_error.json"),
            b'{"unexpected": true}',
            b"[]",
            b'{"features": [{}]}',
        ]
        for failure in failures:
            with self.subTest(failure=failure):
                opener = FakeOpener(failure, page)
                self.assertEqual(len(self.fetch(opener)), 20)
                self.assertEqual(opener.urls[0], opener.urls[1])

    def test_http_errors_raise_after_three_attempts(self) -> None:
        opener = FakeOpener(*[urllib.error.URLError("down")] * 3)
        with self.assertRaises(ArcgisError):
            self.fetch(opener)
        self.assertEqual(len(opener.urls), 3)

    def test_empty_page_that_claims_more_raises(self) -> None:
        stuck = b'{"features": [], "exceededTransferLimit": true}'
        with self.assertRaises(ArcgisError):
            self.fetch(FakeOpener(stuck, stuck, stuck))

    def test_endless_paging_stops_at_page_ceiling(self) -> None:
        page = fixture_bytes("multifamily_page.json")
        opener = FakeOpener(*[page] * (MAX_PAGES + 1))
        with self.assertRaisesRegex(ArcgisError, SPEC.name):
            self.fetch(opener)
        self.assertEqual(len(opener.urls), MAX_PAGES)


if __name__ == "__main__":
    unittest.main()
