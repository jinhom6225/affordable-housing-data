"""Tests for combining the HUD layers."""

from __future__ import annotations

import copy
import unittest
from typing import Any

from support import make_place

from ahd.merge import add_202, dedupe_lihtc, find_lihtc_matches

# One metre of latitude in degrees.
METRE = 1 / 111_195


def lihtc(**overrides: Any) -> dict[str, Any]:
    """Return a tax credit place with an address no subsidized place has."""
    values = {"id": "lihtc:A", "kind": "lihtc", "address": "900 Other Rd"}
    return make_place(**{**values, **overrides})


class Add202Test(unittest.TestCase):
    def test_add_202_only_missing(self) -> None:
        mf = [make_place(id="mf:1"), make_place(id="mf:2", name="From MF")]
        s202 = [make_place(id="mf:2", name="From 202"), make_place(id="mf:3")]
        result = add_202(mf, s202)
        self.assertEqual([p["id"] for p in result], ["mf:1", "mf:2", "mf:3"])
        self.assertEqual(result[1]["name"], "From MF")
        self.assertEqual((len(mf), len(s202)), (2, 2))


class DedupeLihtcTest(unittest.TestCase):
    def assert_merged(self, subsidized: dict, credit: dict, merged: bool) -> None:
        kept, rest = dedupe_lihtc([subsidized], [credit])
        self.assertEqual(kept, [{**subsidized, "alsoLihtc": merged}])
        self.assertEqual(rest, [] if merged else [credit])

    def test_dedupe_same_address(self) -> None:
        self.assert_merged(
            make_place(address="1 Main  St"),
            lihtc(address="1 MAIN ST", name="Unrelated", lat=34.01),
            merged=True,
        )

    def test_same_address_other_zip_is_separate(self) -> None:
        self.assert_merged(
            make_place(), lihtc(address="1 Main St", zip="90013", lat=34.01), False
        )

    def test_empty_address_or_zip_never_matches(self) -> None:
        for blank in ({"address": ""}, {"zip": ""}):
            with self.subTest(blank=blank):
                shared = {"address": "1 Main St", **blank}
                self.assert_merged(
                    make_place(**shared), lihtc(**shared, name="Unrelated"), False
                )

    def test_dedupe_near_with_shared_name(self) -> None:
        self.assert_merged(
            make_place(name="AUBURN VILLA APTS"),
            lihtc(name="AUBURN VILLA", lat=34.0 + 10 * METRE),
            merged=True,
        )

    def test_no_dedupe_near_different_name(self) -> None:
        self.assert_merged(
            make_place(name="ELDRIDGE GONOWAY APTS"),
            lihtc(name="J. L. RICHARD TERRACE", lat=34.0 + 36 * METRE),
            merged=False,
        )

    def test_near_needs_a_distinctive_shared_word(self) -> None:
        self.assert_merged(
            make_place(name="Oak Apartments"), lihtc(name="Elm Apartments LP"), False
        )

    def test_fifty_metre_limit(self) -> None:
        # Longitude is checked at a high latitude, where degrees are shortest.
        lon_metre = METRE / 0.32557  # cos(71 degrees)
        for metres, merged in ((49, True), (51, False)):
            for key, base, step in (("lat", 34.0, METRE), ("lon", -156.0, lon_metre)):
                with self.subTest(metres=metres, axis=key):
                    spot = {"lat": 71.0, "lon": -156.0} if key == "lon" else {}
                    near = {**spot, key: base + metres * step}
                    self.assert_merged(make_place(**spot), lihtc(**near), merged)

    def test_prefers_address_then_nearest_then_lowest_id(self) -> None:
        near = make_place(id="mf:1", address="5 Side St")
        address = make_place(id="mf:9", address="900 Other Rd", lat=34.02)
        far = make_place(id="mf:0", address="6 Side St", lat=34.0 + 30 * METRE)
        twin = make_place(id="mf:2", address="7 Side St")
        for subsidized, expected in (
            ([near, address, far], ("mf:9", "address")),
            ([far, near], ("mf:1", "near")),
            ([twin, near], ("mf:1", "near")),
        ):
            with self.subTest(expected=expected):
                self.assertEqual(
                    find_lihtc_matches(subsidized, [lihtc()]), {"lihtc:A": expected}
                )

    def test_several_credits_can_join_one_place(self) -> None:
        kept, rest = dedupe_lihtc(
            [make_place()], [lihtc(), lihtc(id="lihtc:B"), lihtc(id="lihtc:C", lat=35)]
        )
        self.assertTrue(kept[0]["alsoLihtc"])
        self.assertEqual([p["id"] for p in rest], ["lihtc:C"])

    def test_inputs_are_not_changed(self) -> None:
        subsidized, credits = [make_place()], [lihtc()]
        before = copy.deepcopy((subsidized, credits))
        dedupe_lihtc(subsidized, credits)
        self.assertEqual((subsidized, credits), before)


if __name__ == "__main__":
    unittest.main()
