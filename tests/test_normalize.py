"""Tests for value normalization."""

from __future__ import annotations

import unittest

import support  # noqa: F401  (puts the repo root on sys.path)

from ahd.normalize import (
    client_group,
    name_tokens,
    norm_address,
    normalize_phone,
    organisation_name,
)


class NormalizePhoneTest(unittest.TestCase):
    def test_normalize_phone(self) -> None:
        self.assertEqual(normalize_phone("(213) 555-1234 x12"), "2135551234")
        self.assertEqual(normalize_phone("1-800-555-0100"), "8005550100")
        self.assertIsNone(normalize_phone("555-1234"))
        self.assertIsNone(normalize_phone(None))

    def test_formats_seen_in_hud_data(self) -> None:
        cases = {
            "607.772.6766 ex. 302": "6077726766",
            "716-833-4986 ext309": "7168334986",
            "716-833-4986 Extension 9": "7168334986",
            "716-833-4986 #4": "7168334986",
            "518 373-1900": "5183731900",
            " 2019477400 ": "2019477400",
            "+1 (310) 829-9833": "3108299833",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(normalize_phone(raw), expected)

    def test_unusable_values(self) -> None:
        for raw in ("", "   ", "N/A", "212-555-0100 / 212-555-0101", "21255501000"):
            with self.subTest(raw=raw):
                self.assertIsNone(normalize_phone(raw))

    def test_non_nanp_placeholders(self) -> None:
        for raw in (
            "000-000-0000",
            "1111111111",
            "123-555-1234",
            "213-055-1234",
            "213-155-1234",
        ):
            with self.subTest(raw=raw):
                self.assertIsNone(normalize_phone(raw))


class ClientGroupTest(unittest.TestCase):
    def test_client_group(self) -> None:
        self.assertEqual(client_group("Elderly"), "elderly")
        self.assertEqual(client_group("Disabled"), "disabled")
        self.assertEqual(client_group(" Family "), "family")
        self.assertIsNone(client_group("Health Care"))
        self.assertIsNone(client_group(""))
        self.assertIsNone(client_group(None))


class NormAddressTest(unittest.TestCase):
    def test_uppercase_and_single_spaces(self) -> None:
        self.assertEqual(norm_address("  21  Clarence\tPl   "), "21 CLARENCE PL")

    def test_missing(self) -> None:
        self.assertEqual(norm_address(None), "")
        self.assertEqual(norm_address("   "), "")


class NameTokensTest(unittest.TestCase):
    def test_name_tokens_drop_stopwords(self) -> None:
        self.assertEqual(
            name_tokens("EHP OLIVE TREE PLAZA LP"),
            frozenset({"OLIVE", "TREE", "PLAZA"}),
        )

    def test_punctuation_and_case(self) -> None:
        self.assertEqual(
            name_tokens("St. Mary's Apartments, L.P. (The Homes of)"),
            frozenset({"ST", "MARYS"}),
        )
        self.assertEqual(name_tokens("Ken-Ton Village"), {"KEN", "TON", "VILLAGE"})

    def test_missing(self) -> None:
        self.assertEqual(name_tokens(None), frozenset())


class OrganisationNameTest(unittest.TestCase):
    def test_organisations_are_kept(self) -> None:
        for name in (
            "Beechwood Continuing Care, Inc.",
            "RA Management LLC",
            "HOUSING AUTHORITY OF THE CITY OF X",
            "Example Partners, L.L.C.",
            "Morrow Realty Co.Inc.",
            "PINE RIVER HRA",
            "Hudson Real Estate",
        ):
            with self.subTest(name=name):
                self.assertEqual(organisation_name(name), name)

    def test_personal_names_are_hidden(self) -> None:
        for name in (
            "Jane Q. Example",
            "JANEEXAMPLE",
            "Jane Example and John P. Example",
            "JOHN B.EXAMPLE, GENERAL PARTNER",
            "Jane Example (Estate of John Example)",
            "Jane L Example Trust",
            "The Jane Example Family Trust, dated March 2",
            "Coey Example",
            None,
            "  ",
        ):
            with self.subTest(name=name):
                self.assertIsNone(organisation_name(name))

    def test_person_after_care_of_is_cut(self) -> None:
        self.assertEqual(
            organisation_name("Square Partnership c/o Jane Example"),
            "Square Partnership",
        )
        self.assertIsNone(organisation_name("Jane Example c/o Example LLC"))


if __name__ == "__main__":
    unittest.main()
