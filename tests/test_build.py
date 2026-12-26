"""Tests for the guards and for writing the published files."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest import mock

from support import FIXTURE_DIR, fixture_rows, make_place, run_build_script

from ahd import build
from ahd.arcgis import LAYERS, ArcgisError, LayerSpec
from ahd.build import GuardError, bbox, guard

GAZETTEER = FIXTURE_DIR / "gazetteer_sample.txt"
FIRST = datetime(2026, 12, 22, 1, 2, 3, tzinfo=UTC)
LATER = datetime(2027, 1, 22, tzinfo=UTC)
PRIVATE = {
    "MGMT_CONTACT_FULL_NAME": "Jane Privateperson",
    "MGMT_CONTACT_EMAIL_TEXT": "jane@example.org",
    "EXEC_DIR_EMAIL": "director@example.org",
    "PROJECT_MANAGER_NAME_TEXT": "Paul Projectmanager",
    "HA_EMAIL_ADDR_TEXT": "agency@example.org",
}

Rows = dict[str, list[dict[str, Any]]]


def layer_rows() -> Rows:
    """Return the fixture rows by layer key."""
    return {key: fixture_rows(f"{key}_page.json") for key in LAYERS}


def rows_without(state: str) -> Rows:
    """Return the fixture rows without one state."""
    return {
        key: [r for r in layer if r.get("STD_ST", r.get("PROJ_ST")) != state]
        for key, layer in layer_rows().items()
    }


def with_guam() -> Rows:
    """Return the fixture rows plus one tax credit place in Guam."""
    rows = layer_rows()
    rows["lihtc"].append({**rows["lihtc"][0], "HUD_ID": "GUA1", "PROJ_ST": "GU"})
    return rows


class GuardTest(unittest.TestCase):
    def test_guard(self) -> None:
        with self.assertRaises(GuardError):
            guard("CA", 0, 6000)
        with self.assertRaises(GuardError):
            guard("CA", 4000, 6000)
        guard("CA", 4300, 6000)
        guard("WY", 12, None)

    def test_limits(self) -> None:
        guard("CA", 70, 100)
        with self.assertRaises(GuardError):
            guard("CA", 69, 100)
        with self.assertRaises(GuardError):
            guard("CA", 0, None)


class BboxTest(unittest.TestCase):
    def test_bbox(self) -> None:
        places = [
            make_place(lat=34.0, lon=-118.0),
            make_place(lat=33.0, lon=-117.0),
            make_place(lat=35.5, lon=-120.25),
        ]
        self.assertEqual(bbox(places), [33.0, -120.25, 35.5, -117.0])


class RunTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.docs = self.root / "docs"
        self.v1 = self.docs / "v1"

    def run_build(
        self,
        rows: Rows | None = None,
        now: datetime = FIRST,
        fail: str = "",
        accept_drop: tuple[str, ...] = (),
        gazetteer: Path = GAZETTEER,
    ) -> dict[str, Any]:
        by_name = {LAYERS[key].name: r for key, r in (rows or layer_rows()).items()}

        def fetch(spec: LayerSpec, where: str) -> list[dict[str, Any]]:
            self.assertEqual(where, "1=1")
            if spec.name == fail:
                raise ArcgisError(f"{spec.name} is down")
            return by_name[spec.name]

        return build.run(
            build.Paths(self.docs),
            fetch=fetch,
            gazetteer_path=gazetteer,
            now=now,
            accept_drop=accept_drop,
        )

    def snapshot(self) -> dict[str, tuple[bytes, int]]:
        """Return bytes and mtime of every file, including staging leftovers."""
        return {
            str(path.relative_to(self.root)): (
                path.read_bytes(),
                path.stat().st_mtime_ns,
            )
            for path in self.root.rglob("*")
            if path.is_file()
        }

    def index(self) -> dict[str, Any]:
        return json.loads((self.v1 / "index.json").read_bytes())

    def assert_guard_keeps_files(self, rows: Rows, message: str) -> None:
        before = self.snapshot()
        with self.assertRaisesRegex(GuardError, message):
            self.run_build(rows, now=LATER)
        self.assertEqual(self.snapshot(), before)

    def test_places_out_of_their_program_are_left_out(self) -> None:
        rows = layer_rows()
        ended = {"HAS_ACTIVE_ASSISTANCE_IND": "N"}
        # In both layers: the Section 202 copy must not bring it back.
        for key in ("multifamily", "s202"):
            row = {**rows["multifamily"][0], "PROPERTY_ID": 99, **ended}
            rows[key].append(row)
        rows["lihtc"].append({**rows["lihtc"][0], "HUD_ID": "GONE", "NONPROG": "1"})
        layers = self.run_build(rows)["layers"]
        self.assertEqual(
            {key: layers[key]["ended"] for key in ("multifamily", "s202", "lihtc")},
            # One captured row has ended too, and is in both layers.
            {"multifamily": 2, "s202": 2, "lihtc": 1},
        )
        published = "".join(p.read_text() for p in self.v1.glob("states/*.json"))
        self.assertIn('"mf:800000040"', published)
        self.assertNotIn('"mf:99"', published)
        self.assertNotIn('"lihtc:GONE"', published)

    def test_misplaced_place_is_left_out(self) -> None:
        rows = layer_rows()
        source = next(r for r in rows["lihtc"] if r["PROJ_ST"] == "NJ")
        far = {"HUD_ID": "NJA_FAR", "LAT": 34.05, "LON": -118.2}
        rows["lihtc"].append({**source, **far})
        stats = self.run_build(rows)
        self.assertEqual(stats["misplaced"], ["lihtc:NJA_FAR"])
        self.assertNotIn("NJA_FAR", (self.v1 / "states/NJ.json").read_text())
        entry = next(e for e in self.index()["states"] if e["state"] == "NJ")
        self.assertGreater(entry["bbox"][1], -76)

    def test_files_match_schema(self) -> None:
        stats = self.run_build()
        self.assertFalse(stats["unchanged"])
        self.assertEqual([p.name for p in self.root.iterdir()], ["docs"])
        self.assertEqual((self.docs / ".nojekyll").read_bytes(), b"")
        self.assertEqual((self.docs / "index.html").read_text().count("\n"), 1)
        index = self.index()
        self.assertEqual(
            (index["schemaVersion"], index["generatedAt"]), (1, "2026-12-22T01:02:03Z")
        )
        self.assertEqual([e["state"] for e in index["states"]], ["CA", "NJ", "NY"])
        for entry in index["states"]:
            raw = (self.v1 / entry["file"]).read_bytes()
            data = json.loads(raw)
            self.assertEqual(
                list(data), ["schemaVersion", "generatedAt", "state", "places", "phas"]
            )
            self.assertEqual(data["schemaVersion"], 1)
            self.assertEqual(data["generatedAt"], index["generatedAt"])
            self.assertEqual(data["state"], entry["state"])
            self.assertEqual(entry["file"], f"states/{entry['state']}.json")
            self.assertEqual(entry["bytes"], len(raw))
            self.assertEqual(entry["sha256"], hashlib.sha256(raw).hexdigest())
            self.assertEqual(entry["count"], len(data["places"]))
            self.assertEqual(entry["bbox"], bbox(data["places"]))
            self.assertEqual(entry["counts"]["phas"], len(data["phas"]))
            kinds = [p["kind"] for p in data["places"]]
            for kind in ("subsidized", "publicHousing", "lihtc"):
                self.assertEqual(entry["counts"][kind], kinds.count(kind))
            for records, key in ((data["places"], "id"), (data["phas"], "code")):
                ids = [r[key] for r in records]
                self.assertEqual(ids, sorted(set(ids)))
                self.assertEqual({r["state"] for r in records}, {entry["state"]})

    def test_tax_credits_fold_into_public_housing_after_subsidized(self) -> None:
        rows = layer_rows()
        subsidized, housing = rows["multifamily"][0], rows["public_housing"][0]
        spot = ("STD_ADDR", "STD_CITY", "STD_ZIP5", "LAT", "LON")
        credit = rows["lihtc"][0]
        rows["public_housing"] = [
            *rows["public_housing"],
            # The same building as the first subsidized place.
            {**housing, "DEVELOPMENT_CODE": "NY1", "STD_ST": "NY"}
            | {key: subsidized[key] for key in spot},
        ]
        before = self.run_build(rows)
        rows["lihtc"] = [
            *rows["lihtc"],
            {**credit, "HUD_ID": "BOTH", "PROJ_ST": "NY"}
            | {key: subsidized[key] for key in spot},
            {**credit, "HUD_ID": "HOUSING"} | {key: housing[key] for key in spot},
        ]
        stats = self.run_build(rows, now=LATER)
        for kind in ("subsidized", "publicHousing"):
            self.assertEqual(
                stats["mergedLihtc"][kind], before["mergedLihtc"][kind] + 1, kind
            )
        self.assertEqual(stats["counts"], before["counts"])
        places = {
            place["id"]: place
            for path in (self.v1 / "states").iterdir()
            for place in json.loads(path.read_bytes())["places"]
        }
        self.assertTrue(places[f"mf:{subsidized['PROPERTY_ID']}"]["alsoLihtc"])
        self.assertTrue(places[f"ph:{housing['DEVELOPMENT_CODE']}"]["alsoLihtc"])
        self.assertFalse(places["ph:NY1"]["alsoLihtc"])
        self.assertFalse({"lihtc:BOTH", "lihtc:HOUSING"} & places.keys())

    def test_zip_table_file(self) -> None:
        self.run_build()
        lines = (self.v1 / "zips.csv").read_text().splitlines()
        self.assertEqual(len(lines), 49)
        self.assertIn("07302,40.7188,-74.0446,NJ", lines)
        states = {line.split(",")[0]: line.split(",")[3] for line in lines}
        self.assertEqual((states["10001"], states["90012"]), ("NY", "CA"))

    def test_json_is_compact_utf8(self) -> None:
        rows = layer_rows()
        rows["pha"][0]["FORMAL_PARTICIPANT_NAME"] = "Mayagüez"
        self.run_build(rows)
        raw = (self.v1 / "states" / "NJ.json").read_text(encoding="utf-8")
        self.assertIn('"name":"Mayagüez"', raw)
        self.assertNotIn('": ', raw)

    def test_layer_failure_keeps_previous_files(self) -> None:
        self.run_build()
        before = self.snapshot()
        with self.assertRaises(ArcgisError):
            self.run_build(now=LATER, fail="LIHTC")
        self.assertEqual(self.snapshot(), before)

    def test_layer_failure_on_first_run_writes_nothing(self) -> None:
        with self.assertRaises(ArcgisError):
            self.run_build(fail="LIHTC")
        self.assertEqual(self.snapshot(), {})

    def test_output_has_no_private_fields(self) -> None:
        rows = {
            key: [{**row, **PRIVATE} for row in layer]
            for key, layer in layer_rows().items()
        }
        self.run_build(rows)
        text = b"".join(raw for raw, _ in self.snapshot().values()).decode()
        for needle in (*PRIVATE, *PRIVATE.values(), "EXEC_DIR"):
            self.assertNotIn(needle, text)

    def test_email_in_an_allowed_column_fails(self) -> None:
        self.run_build()
        rows = layer_rows()
        rows["multifamily"][0]["MGMT_AGENT_ORG_NAME"] = "jane.doe@example.org Inc"
        self.assert_guard_keeps_files(rows, "e-mail")

    def test_email_error_names_the_record_not_the_value(self) -> None:
        for key, field, record_id in (
            ("multifamily", "MGMT_AGENT_ORG_NAME", "mf:800000040"),
            ("pha", "FORMAL_PARTICIPANT_NAME", "NJ071"),
        ):
            rows = layer_rows()
            rows[key][0][field] = "jane.doe@example.org Inc"
            with self.subTest(layer=key), self.assertRaises(GuardError) as caught:
                self.run_build(rows)
            self.assertIn(record_id, str(caught.exception))
            self.assertNotIn("jane", str(caught.exception))
            self.assertNotIn("example", str(caught.exception))

    def test_unchanged_states_not_rewritten(self) -> None:
        self.run_build()
        before = self.snapshot()
        stats = self.run_build(now=LATER)
        self.assertTrue(stats["unchanged"])
        self.assertEqual(stats["filesWritten"], 0)
        self.assertEqual(self.snapshot(), before)

    def test_only_changed_state_and_index_are_rewritten(self) -> None:
        self.run_build()
        before = self.snapshot()
        rows = layer_rows()
        rows["pha"][0]["FORMAL_PARTICIPANT_NAME"] = "New Name"  # an NJ authority
        stats = self.run_build(rows, now=LATER)
        after = self.snapshot()
        self.assertFalse(stats["unchanged"])
        self.assertEqual(
            {name for name in after if after[name] != before[name]},
            {"docs/v1/states/NJ.json", "docs/v1/index.json"},
        )
        self.assertEqual(self.index()["generatedAt"], "2027-01-22T00:00:00Z")

    def test_changed_zip_table_rewrites_index(self) -> None:
        self.run_build()
        (self.v1 / "zips.csv").write_text("07302,1.0000,1.0000,NJ\n")
        self.run_build(now=LATER)
        self.assertEqual(self.index()["generatedAt"], "2027-01-22T00:00:00Z")
        self.assertEqual(len((self.v1 / "zips.csv").read_text().splitlines()), 49)

    def test_interrupted_replace_is_repaired_by_next_run(self) -> None:
        self.run_build()
        old_index = (self.v1 / "index.json").read_bytes()
        rows = layer_rows()
        rows["pha"][0]["FORMAL_PARTICIPANT_NAME"] = "New Name"
        real_replace = build.os.replace

        def replace(source: Path, target: Path) -> None:
            if Path(target).name == "index.json":
                raise OSError("disk full")
            real_replace(source, target)

        with mock.patch.object(build.os, "replace", replace):
            with self.assertRaises(OSError):
                self.run_build(rows, now=LATER)
        self.assertEqual((self.v1 / "index.json").read_bytes(), old_index)
        self.assertIn("New Name", (self.v1 / "states" / "NJ.json").read_text())
        self.assertEqual([p.name for p in self.root.iterdir()], ["docs"])
        self.run_build(rows, now=LATER)
        for entry in self.index()["states"]:
            raw = (self.v1 / entry["file"]).read_bytes()
            self.assertEqual(entry["sha256"], hashlib.sha256(raw).hexdigest())

    def test_empty_layer_fails(self) -> None:
        self.run_build()
        for key in LAYERS:
            with self.subTest(layer=key):
                self.assert_guard_keeps_files({**layer_rows(), key: []}, key)

    def test_state_missing_from_new_result_fails(self) -> None:
        self.run_build()
        self.assert_guard_keeps_files(rows_without("NJ"), "NJ")

    def test_accepted_drop_removes_a_state_without_data(self) -> None:
        self.run_build(with_guam())
        before = self.snapshot()
        with self.assertRaisesRegex(GuardError, "GU"):
            self.run_build(now=LATER)
        self.assertEqual(self.snapshot(), before)
        stats = self.run_build(now=LATER, accept_drop=("GU",))
        self.assertFalse(stats["unchanged"])
        self.assertEqual(stats["removedStates"], ["GU"])
        self.assertNotIn("GU", [e["state"] for e in self.index()["states"]])
        self.assertEqual(
            before.keys() - self.snapshot().keys(), {"docs/v1/states/GU.json"}
        )
        stats = self.run_build(now=LATER, accept_drop=("GU",))
        self.assertTrue(stats["unchanged"])
        self.assertEqual(stats["removedStates"], [])

    def test_state_file_is_removed_only_after_the_index(self) -> None:
        self.run_build(with_guam())
        before = self.snapshot()
        with mock.patch.object(build.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.run_build(now=LATER, accept_drop=("GU",))
        self.assertEqual(self.snapshot(), before)

    def test_accepted_drop_keeps_a_state_that_still_has_authorities(self) -> None:
        rows = with_guam()
        rows["pha"].append(
            {**rows["pha"][0], "PARTICIPANT_CODE": "GQ901", "STD_ST": "GU"}
        )
        self.run_build(rows)
        stats = self.run_build(
            {**rows, "lihtc": layer_rows()["lihtc"]}, now=LATER, accept_drop=("GU",)
        )
        self.assertEqual(stats["removedStates"], [])
        entry = next(e for e in self.index()["states"] if e["state"] == "GU")
        self.assertEqual((entry["count"], entry["counts"]["phas"]), (0, 1))

    def test_accepted_drop_covers_only_that_state(self) -> None:
        self.run_build(with_guam())
        before = self.snapshot()
        with self.assertRaisesRegex(GuardError, "NJ"):
            self.run_build(rows_without("NJ"), now=LATER, accept_drop=("GU",))
        self.assertEqual(self.snapshot(), before)

    def test_accepted_drop_does_not_skip_national_guards(self) -> None:
        rows = layer_rows()
        rows["lihtc"] += [
            {**rows["lihtc"][0], "HUD_ID": f"G{n}", "PROJ_ST": "GU"} for n in range(50)
        ]
        self.run_build(rows)
        with self.assertRaisesRegex(GuardError, "national lihtc"):
            self.run_build(now=LATER, accept_drop=("GU",))

    def test_accepted_drop_of_an_unknown_state_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "XX"):
            self.run_build(accept_drop=("XX",))

    def test_shrunken_zip_table_fails(self) -> None:
        self.run_build()
        before = self.snapshot()
        lines = GAZETTEER.read_text().splitlines(keepends=True)
        with tempfile.TemporaryDirectory() as folder:
            short = Path(folder) / "gaz.txt"
            short.write_text("".join(lines[:31]))
            with self.assertRaisesRegex(GuardError, "zips.csv: 30 records"):
                self.run_build(now=LATER, gazetteer=short)
        self.assertEqual(self.snapshot(), before)

    def test_empty_previous_zip_table_is_replaced(self) -> None:
        self.run_build()
        (self.v1 / "zips.csv").write_text("")
        self.assertFalse(self.run_build(now=LATER)["unchanged"])

    def test_missing_index_with_state_files_fails(self) -> None:
        self.run_build()
        (self.v1 / "index.json").unlink()
        self.assert_guard_keeps_files(layer_rows(), "index")

    def test_national_drop_of_one_kind_fails(self) -> None:
        # The other layers hide the loss: every state total stays above 70%.
        rows = layer_rows()
        rows["multifamily"] = [
            {**row, "PROPERTY_ID": f"{row['PROPERTY_ID']}{copy}"}
            for row in rows["multifamily"]
            for copy in range(10)
        ]
        self.run_build(rows)
        for key, kind in (("public_housing", "publicHousing"), ("pha", "phas")):
            with self.subTest(layer=key):
                self.assert_guard_keeps_files({**rows, key: rows[key][:5]}, kind)

    def test_unreadable_previous_index_fails(self) -> None:
        self.run_build()
        for text in ("{", "[]", '{"states":[]}', '{"states":[{"state":"CA"}]}'):
            with self.subTest(text=text):
                (self.v1 / "index.json").write_text(text)
                self.assert_guard_keeps_files(layer_rows(), "previous index")

    def test_state_with_only_authorities_is_published_not_guarded(self) -> None:
        rows = layer_rows()
        rows["pha"].append(
            {**rows["pha"][0], "PARTICIPANT_CODE": "GQ901", "STD_ST": "GU",
             "LAT": 13.45, "LON": 144.78}
        )  # fmt: skip
        for now in (FIRST, LATER):
            stats = self.run_build(rows, now=now)
            self.assertEqual(stats["phaOnlyStates"], ["GU"])
        entry = next(e for e in self.index()["states"] if e["state"] == "GU")
        self.assertEqual((entry["count"], entry["counts"]["phas"]), (0, 1))
        self.assertEqual(entry["bbox"], [13.45, 144.78, 13.45, 144.78])

    def test_other_states_duplicates_and_skipped_rows_are_reported(self) -> None:
        rows = layer_rows()
        first = rows["lihtc"][0]
        rows["lihtc"] += [
            {**first, "PROJECT": "SECOND COPY"},
            {**first, "HUD_ID": "X1", "PROJ_ST": "FM"},
            {**first, "HUD_ID": "X2", "LAT": None},
        ]
        layer = self.run_build(rows)["layers"]["lihtc"]
        self.assertEqual(layer["fetched"], len(rows["lihtc"]))
        self.assertEqual(layer["kept"], len(rows["lihtc"]) - 3)
        self.assertEqual((layer["skipped"], layer["duplicates"]), (1, 1))
        self.assertEqual(layer["otherStates"], {"FM": 1})
        text = (self.v1 / "states" / "CA.json").read_text()
        self.assertNotIn("SECOND COPY", text)

    def test_script_output_and_exit_code(self) -> None:
        by_name = {LAYERS[key].name: rows for key, rows in layer_rows().items()}
        options: list[str] = []

        def call() -> tuple[object, str]:
            code, output = run_build_script(self.docs, by_name, *options)
            return code, output.splitlines()[-1]

        code, line = call()
        self.assertEqual(code, 0)
        self.assertRegex(line, r"^wrote states=3 places=\d+ stats=\{.*\}$")
        code, line = call()
        self.assertEqual(code, 0)
        self.assertRegex(line, r"^unchanged stats=\{.*\}$")
        by_name["LIHTC"] = with_guam()["lihtc"]
        self.assertEqual(call()[0], 0)
        by_name["LIHTC"] = layer_rows()["lihtc"]
        self.assertEqual(call()[0], 1)
        options += ["--accept-drop", "GU", "--accept-drop", "AS"]
        code, line = call()
        self.assertEqual(code, 0)
        self.assertIn('"removedStates":["GU"]', line)
        by_name["LIHTC"] = []
        code, line = call()
        self.assertEqual(code, 1)
        self.assertIn("lihtc", line)


if __name__ == "__main__":
    unittest.main()
