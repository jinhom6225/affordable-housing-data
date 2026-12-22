"""Tests for the ZIP table."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from support import FIXTURE_DIR, make_place

from ahd.zips import build_zip_table, format_zip_table, read_gazetteer


class ReadGazetteerTest(unittest.TestCase):
    def read(self, text: str) -> list[tuple[str, float, float]]:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "gaz.txt"
            path.write_text(text, encoding="utf-8")
            return read_gazetteer(path)

    def test_sample(self) -> None:
        rows = read_gazetteer(FIXTURE_DIR / "gazetteer_sample.txt")
        self.assertEqual(len(rows), 49)
        self.assertIn(("07302", 40.718808, -74.044634), rows)

    def test_padded_header_and_values(self) -> None:
        text = "GEOID\tINTPTLAT\tINTPTLONG     \n00601\t18.180555\t-66.749961   \n"
        self.assertEqual(self.read(text), [("00601", 18.180555, -66.749961)])

    def test_bad_files_raise(self) -> None:
        header = "GEOID\tINTPTLAT\tINTPTLONG\n"
        for text in (
            "",
            header,
            "ZIP\tLAT\tLON\n00601\t18.1\t-66.7\n",
            header + "601\t18.1\t-66.7\n",
            header + "00601\t18.1\n",
            header + "00601\tx\t-66.7\n",
            header + "00601\tnan\t-66.7\n",
            header + "00601\t95\t-66.7\n",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.read(text)


class BuildZipTableTest(unittest.TestCase):
    def test_zip_state_majority_then_nearest(self) -> None:
        records = [
            make_place(zip="07302", state="NJ", lat=40.7, lon=-74.0),
            make_place(zip="07305", state="NJ", lat=40.7, lon=-74.1),
            make_place(zip="07399", state="NY", lat=40.7, lon=-74.0),
            make_place(zip="90012", state="CA", lat=34.0, lon=-118.2),
        ]
        gazetteer = [
            ("90001", 33.9, -118.2),
            ("07310", 40.73, -74.03),
            ("89101", 36.1, -115.1),  # prefix 891 has no record: CA is nearest
        ]
        self.assertEqual(
            build_zip_table(gazetteer, records),
            [
                ("07310", 40.73, -74.03, "NJ"),
                ("89101", 36.1, -115.1, "CA"),
                ("90001", 33.9, -118.2, "CA"),
            ],
        )

    def test_exact_zip_majority_wins_over_prefix(self) -> None:
        records = [
            *(make_place(zip="96910", state="GU") for _ in range(3)),
            *(make_place(zip="96950", state="MP") for _ in range(2)),
            make_place(zip="96950", state="GU"),
        ]
        gazetteer = [("96950", 15.2, 145.8), ("96999", 13.4, 144.8)]
        table = build_zip_table(gazetteer, records)
        self.assertEqual([row[3] for row in table], ["MP", "GU"])

    def test_majority_tie_takes_first_state_code(self) -> None:
        records = [make_place(zip="86515", state=s) for s in ("NM", "AZ")]
        table = build_zip_table([("86500", 35.0, -109.0)], records)
        self.assertEqual(table[0][3], "AZ")

    def test_records_without_zip_only_count_as_neighbours(self) -> None:
        records = [make_place(zip="", state="NV"), make_place(zip="90012")]
        table = build_zip_table([("90099", 34.0, -118.0)], records)
        self.assertEqual(table[0][3], "CA")

    def test_format(self) -> None:
        self.assertEqual(
            format_zip_table([("07302", 40.718808, -74.044634, "NJ")]),
            "07302,40.7188,-74.0446,NJ\n",
        )


if __name__ == "__main__":
    unittest.main()
