"""Tests for turning HUD rows into output records."""

from __future__ import annotations

import unittest
from collections.abc import Callable
from typing import Any

from support import fixture_rows

from ahd.parse import parse_lihtc, parse_multifamily, parse_pha, parse_public_housing

PLACE_KEYS = {
    "id", "kind", "name", "address", "city", "state", "zip", "lat", "lon",
    "group", "units", "assistedUnits", "lowIncomeUnits", "yearPlacedInService",
    "phone", "phoneSource", "mgmtName", "alsoLihtc", "phaCode",
}  # fmt: skip
PHA_KEYS = {
    "code", "name", "phone", "address", "city", "state", "zip", "lat", "lon",
    "voucherUnits", "programType",
}  # fmt: skip


def multifamily_row(**overrides: Any) -> dict[str, Any]:
    return {**fixture_rows("multifamily_page.json")[0], **overrides}


def lihtc_row(**overrides: Any) -> dict[str, Any]:
    return {**fixture_rows("lihtc_page.json")[0], **overrides}


class ParseMultifamilyTest(unittest.TestCase):
    def test_full_record(self) -> None:
        self.assertEqual(
            parse_multifamily(multifamily_row()),
            {
                "id": "mf:800000040",
                "kind": "subsidized",
                "name": "Ken-Ton Presbyterian Village",
                "address": "3735 Delaware Ave",
                "city": "Buffalo",
                "state": "NY",
                "zip": "14217",
                "lat": 42.98551,
                "lon": -78.87277,
                "group": "elderly",
                "units": 151,
                "assistedUnits": 150,
                "lowIncomeUnits": None,
                "yearPlacedInService": None,
                "phone": "7168746070",
                "phoneSource": "site",
                "mgmtName": "Beechwood Continuing Care, Inc.",
                "alsoLihtc": False,
                "phaCode": None,
            },
        )

    def test_parse_multifamily_phone_fallback(self) -> None:
        for site in (None, "", "555-1234"):
            with self.subTest(site=site):
                place = parse_multifamily(
                    multifamily_row(
                        PROPERTY_ON_SITE_PHONE_NUMBER=site,
                        MGMT_CONTACT_MAIN_PHN_NBR="614-451-2151",
                    )
                )
                self.assertEqual(place["phone"], "6144512151")
                self.assertEqual(place["phoneSource"], "mgmt")

    def test_placeholder_site_phone_falls_back_to_mgmt(self) -> None:
        place = parse_multifamily(
            multifamily_row(
                PROPERTY_ON_SITE_PHONE_NUMBER="000-000-0000",
                MGMT_CONTACT_MAIN_PHN_NBR="614-451-2151",
            )
        )
        self.assertEqual(place["phone"], "6144512151")
        self.assertEqual(place["phoneSource"], "mgmt")

    def test_no_phone_at_all(self) -> None:
        place = parse_multifamily(
            multifamily_row(
                PROPERTY_ON_SITE_PHONE_NUMBER=None, MGMT_CONTACT_MAIN_PHN_NBR=None
            )
        )
        self.assertIsNone(place["phone"])
        self.assertIsNone(place["phoneSource"])

    def test_personal_management_name_is_hidden(self) -> None:
        place = parse_multifamily(multifamily_row(MGMT_AGENT_ORG_NAME="Jane Example"))
        self.assertIsNone(place["mgmtName"])
        self.assertEqual(place["phone"], "7168746070")

    def test_section_202_rows(self) -> None:
        places = [parse_multifamily(a) for a in fixture_rows("s202_page.json")]
        self.assertEqual(len(places), 20)
        for place in places:
            self.assertEqual(set(place), PLACE_KEYS)
            self.assertEqual(place["kind"], "subsidized")
            self.assertTrue(place["id"].startswith("mf:"))


class ParseLihtcTest(unittest.TestCase):
    def test_record(self) -> None:
        place = parse_lihtc(lihtc_row())
        self.assertEqual(set(place), PLACE_KEYS)
        self.assertEqual(place["id"], "lihtc:CAA00000032")
        self.assertEqual(place["kind"], "lihtc")
        self.assertEqual(place["name"], "ARC LIGHT")
        self.assertEqual((place["lat"], place["lon"]), (37.78001, -122.39283))
        self.assertEqual(place["units"], 19)
        self.assertIsNone(place["lowIncomeUnits"])
        self.assertIsNone(place["yearPlacedInService"])
        self.assertIsNone(place["phone"])
        self.assertIsNone(place["phoneSource"])
        self.assertFalse(place["alsoLihtc"])

    def test_year_placed_in_service(self) -> None:
        cases = {"1998": 1998, "8888": None, "9999": None, "": None, None: None}
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                place = parse_lihtc(lihtc_row(YR_PIS=raw))
                self.assertEqual(place["yearPlacedInService"], expected)

    def test_year_out_of_range(self) -> None:
        cases = {"0000": None, "1899": None, "1900": 1900, "2100": 2100, "2101": None}
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                place = parse_lihtc(lihtc_row(YR_PIS=raw))
                self.assertEqual(place["yearPlacedInService"], expected)

    def test_zip_gets_its_leading_zeros_back(self) -> None:
        cases = {"6120": "06120", "802": "00802", "90012": "90012", "": "", "7A": "7A"}
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(parse_lihtc(lihtc_row(STD_ZIP5=raw))["zip"], expected)

    def test_null_numbers_and_address(self) -> None:
        place = parse_lihtc(lihtc_row(N_UNITS=None, LI_UNITS=None, STD_ADDR=None))
        self.assertIsNone(place["units"])
        self.assertIsNone(place["lowIncomeUnits"])
        self.assertEqual(place["address"], "")


class ParsePhaTest(unittest.TestCase):
    def test_record(self) -> None:
        self.assertEqual(
            parse_pha(fixture_rows("pha_page.json")[0]),
            {
                "code": "NJ071",
                "name": "Fort Lee Housing Authority",
                "phone": "2019477400",
                "address": "1403 Teresa Dr",
                "city": "Fort Lee",
                "state": "NJ",
                "zip": "07024",
                "lat": 40.85034,
                "lon": -73.98349,
                "voucherUnits": 536,
                "programType": "Combined",
            },
        )

    def test_blank_program_type(self) -> None:
        row = {**fixture_rows("pha_page.json")[0], "HA_PROGRAM_TYPE": "  "}
        self.assertIsNone(parse_pha(row)["programType"])


class ParsePublicHousingTest(unittest.TestCase):
    def test_record(self) -> None:
        place = parse_public_housing(fixture_rows("public_housing_page.json")[0])
        self.assertEqual(set(place), PLACE_KEYS)
        self.assertEqual(place["id"], "ph:CA002000008")
        self.assertEqual(place["kind"], "publicHousing")
        self.assertEqual(place["phaCode"], "CA002")
        self.assertEqual(place["units"], 407)
        self.assertEqual(place["address"], "230 E 130th St")
        self.assertIsNone(place["phone"])
        self.assertFalse(place["alsoLihtc"])


class SkipTest(unittest.TestCase):
    CASES: tuple[tuple[Callable[..., Any], str, str, str, str], ...] = (
        (parse_multifamily, "multifamily", "PROPERTY_ID", "PROPERTY_NAME_TEXT", "STD_ST"),
        (parse_lihtc, "lihtc", "HUD_ID", "PROJECT", "PROJ_ST"),
        (parse_pha, "pha", "PARTICIPANT_CODE", "FORMAL_PARTICIPANT_NAME", "STD_ST"),
        (parse_public_housing, "public_housing", "DEVELOPMENT_CODE", "PROJECT_NAME", "STD_ST"),
    )  # fmt: skip

    def assert_skipped(self, key: str, values: tuple[Any, ...]) -> None:
        for parse, fixture, *fields in self.CASES:
            row = fixture_rows(f"{fixture}_page.json")[0]
            field = {"id": fields[0], "name": fields[1], "state": fields[2]}.get(
                key, key
            )
            for value in values:
                with self.subTest(layer=fixture, field=field, value=value):
                    self.assertIsNone(parse({**row, field: value}))

    def test_parse_skips_missing_coords(self) -> None:
        self.assert_skipped("LAT", (None,))
        self.assert_skipped("LON", (None,))

    def test_zero_coordinate_means_missing(self) -> None:
        self.assert_skipped("LAT", (0, 0.0))
        self.assert_skipped("LON", (0, 0.0))

    def test_parse_skips_missing_name_state_or_id(self) -> None:
        for key in ("name", "state", "id"):
            self.assert_skipped(key, (None, "", "   "))

    def test_every_fixture_row_parses(self) -> None:
        for parse, fixture, *_ in self.CASES:
            keys = PHA_KEYS if fixture == "pha" else PLACE_KEYS
            for row in fixture_rows(f"{fixture}_page.json"):
                self.assertEqual(set(parse(row)), keys)


if __name__ == "__main__":
    unittest.main()
