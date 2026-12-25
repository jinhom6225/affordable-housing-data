"""Tests for finding places whose position is far outside their state."""

from __future__ import annotations

import unittest

from support import make_place

from ahd.misplaced import split_misplaced

ZIPS = [
    ("06880", 41.14, -73.35, "CT"),
    ("32401", 30.16, -85.66, "FL"),
    ("33101", 25.78, -80.19, "FL"),
    ("99501", 61.22, -149.89, "AK"),
]


class SplitMisplacedTest(unittest.TestCase):
    def split(self, **overrides: object) -> tuple[list[str], list[str]]:
        kept, dropped = split_misplaced([make_place(**overrides)], ZIPS)
        return [p["id"] for p in kept], [p["id"] for p in dropped]

    def test_place_in_another_state_is_dropped(self) -> None:
        connecticut = {"state": "FL", "lat": 41.1566, "lon": -73.3574}
        self.assertEqual(self.split(zip="06880", **connecticut), ([], ["mf:1"]))
        # A ZIP in the right state does not make the position right.
        self.assertEqual(self.split(zip="33101", **connecticut), ([], ["mf:1"]))

    def test_place_near_any_zip_of_its_state_is_kept(self) -> None:
        near = {"state": "FL", "lat": 26.5, "lon": -80.1}
        for zip_code in ("33101", "32401", "06880", ""):
            with self.subTest(zip=zip_code):
                self.assertEqual(self.split(zip=zip_code, **near), (["mf:1"], []))

    def test_limit_is_100_miles(self) -> None:
        # One degree of latitude is 69.1 miles.
        self.assertEqual(
            self.split(state="FL", zip="", lat=25.78 - 1.43, lon=-80.19)[1], []
        )
        self.assertEqual(
            self.split(state="FL", zip="", lat=25.78 - 1.46, lon=-80.19)[0], []
        )

    def test_state_without_zips_is_kept(self) -> None:
        self.assertEqual(
            self.split(state="GU", zip="96910", lat=13.47, lon=144.75), (["mf:1"], [])
        )

    def test_order_is_kept(self) -> None:
        places = [
            make_place(id=str(n), state="FL", zip="33101", lat=lat, lon=-80.2)
            for n, lat in enumerate((25.8, 41.0, 25.9, 40.0))
        ]
        kept, dropped = split_misplaced(places, ZIPS)
        self.assertEqual([p["id"] for p in kept], ["0", "2"])
        self.assertEqual([p["id"] for p in dropped], ["1", "3"])
