# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/test_published_promises_tables.py -- sentences of the public documents about the tables of vEmProc and SEmProc that
had no test of their own.

Each test gives the sentence word for word, and the document it stands in, in its docstring. The tests hold the program to
the sentence: when one of them fails, the program is to be put right, not the test.

What is tested (offline; the synthetic data of tests/emproc/vem/synth.py and of emproc.sem.synthetic; no microscope file)
    TestSeveralSessions        docs/emproc/vem/WORKFLOW.md, section 2: every step that reads a session, with two sessions and one
                               configuration, through the command line; no file of a session is replaced by those of another
    TestWhatWasNotChecked      docs/emproc/vem/WORKFLOW.md, section 1: things that a step cannot check have a row, or a named
                               value, in the table of the check
    TestBlankFields            docs/emproc/sem/WORKFLOW.md, section 1: every blank metadata field of a micrograph that was read
    TestNothingBesideSources   docs/emproc/vem/WORKFLOW.md, section 4: every place that the steps write to
How to run (repository root, environment-emproc.yml)
    python -m unittest discover -s tests/emproc -t . -p test_published_promises_tables.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import collections
import contextlib
import csv
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def load(name: str, path: Path):
    """Import a test helper by its file under a name of its own (tests/emproc/vem and tests/emproc/sem both hold a module synth)."""
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        sys.modules[name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules[name])
    return sys.modules[name]


H = load("emproc_promises_sem_helpers", ROOT / "tests" / "emproc" / "sem" / "_helpers.py")


def rows_of(path) -> list[dict]:
    """The rows of a CSV table; every cell is text, and an empty cell is ''."""
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


class VemCase(unittest.TestCase):
    """A temporary folder, the generator of vEmProc inputs, and the command line of vEmProc in this process."""

    def setUp(self):
        try:
            self.synth = load("emproc_promises_vem_synth", ROOT / "tests" / "emproc" / "vem" / "synth.py")
            from emproc.vem import cli
        except ImportError as err:
            self.skipTest(f"emproc.vem not importable here ({err})")
        self.cli = cli
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = Path(d.name).resolve()

    def config(self, data: dict, name: str = "pipeline.yaml") -> Path:
        path = self.tmp / name
        path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        return path

    def run_steps(self, config, steps, *extra) -> tuple[int, dict, str]:
        """(exit code, {step: how it ended} of the line `summary`, what was printed)."""
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            code = self.cli.main(["--config", str(config), "--steps", steps, *map(str, extra)])
        line = [x for x in said.getvalue().splitlines() if x.startswith("summary: ")]
        ends = dict(x.split(" ", 1) for x in line[0][len("summary: "):].split(", ")) if line else {}
        return code, ends, said.getvalue()


class TestSeveralSessions(VemCase):
    # the steps that write tables of a session; the test below checks that the list is complete
    STEPS = ["session-index", "session-read", "export-compare", "morpho", "traced", "mesh"]
    # files about the folder and not about one session: which session a tag stands for, and what the last run wrote
    OF_THE_FOLDER = ("session_tags.csv", "improc_manifest.json")

    def files(self) -> dict:
        """Path below work_dir -> bytes, without the files of the folder and without what a step moved aside."""
        return {p.relative_to(self.work).as_posix(): p.read_bytes() for p in sorted(self.work.rglob("*"))
                if p.is_file() and p.name not in self.OF_THE_FOLDER and "_superseded" not in p.parts}

    def whose(self, name: str) -> tuple[set, set]:
        """What a table says in tag and in source_session, in columns or in rows of these names."""
        rows = rows_of(self.work / name)
        self.assertTrue(rows, name)
        if "measure" in rows[0] and "tag" not in rows[0]:
            value = {r["measure"]: r["value"] for r in rows}
            return {value.get("tag")}, {value.get("source_session")}
        return {r.get("tag") for r in rows}, {r.get("source_session") for r in rows}

    def test_no_table_of_a_session_is_replaced_by_another_session(self):
        """WORKFLOW.md, section 2: "`--session <file>` and `--tag <name>` replace `session.path` and `session.tag` for one run, so
        the same configuration can be used on several saved versions of a session.", and "all of these tables say in `tag` and
        `source_session` which session they describe"."""
        from emproc.vem.config import STEP_KEYS
        from emproc.vem.steps import cli_name
        self.assertEqual({cli_name(s) for s, keys in STEP_KEYS.items() if keys["session"]}, set(self.STEPS))

        dataset = self.synth.write_dataset(self.tmp)
        real = self.synth.synthetic_scene

        def saved_later():                                   # one more slice was painted with class_c
            scene = real()
            scene["labels"][26, 2:6, 36:44] = 3
            scene.update(class_b=scene["labels"] == 2, class_c=scene["labels"] == 3)
            return scene
        later = dataset["data"] / "later.ORSSession"
        with mock.patch.object(self.synth, "synthetic_scene", saved_later):
            self.synth.write_session(later)

        # An export of the first session, as if Dragonfly had written it, so that export-compare has something to compare.
        data = self.synth.config_dict(dataset, self.tmp / "before", export=True)
        self.assertEqual(self.run_steps(self.config(data), "session-read")[0], 0)
        export = self.synth.as_dragonfly(self.tmp / "before" / "session_read" / "export_synthetic")

        self.work = self.tmp / "work"
        data["work_dir"], data["export_compare"] = str(self.work), {"export_dir": str(export)}
        del data["morpho"]["compare_session"], data["morpho"]["compare_roi_to_label"]
        config = self.config(data)
        first, second = "session.ORSSession", "later.ORSSession"
        # (options, tag, session, how export-compare ends: the later version differs from the export of the first one)
        runs = [([], "synthetic", first, "ok"),
                (["--session", later, "--tag", "second"], "second", second, "FAILED"),
                (["--session", later], "later", second, "FAILED"),         # the tag is made from the name of the file
                (["--tag", "again"], "again", first, "ok"),
                ([], "synthetic", first, "ok")]                            # the first session once more
        there, made = {}, {}
        for number, (extra, tag, session, compared) in enumerate(runs):
            with self.subTest(run=number, tag=tag):
                _code, ends, said = self.run_steps(config, ",".join(self.STEPS), *extra)
                self.assertEqual(ends, {**dict.fromkeys(self.STEPS, "ok"), "export-compare": compared}, said)
                before, there = there, self.files()
                self.assertEqual([n for n in before if there.get(n) != before[n]], [], "files of an earlier run were changed or replaced")
                new = sorted(set(there) - set(before))
                if number == len(runs) - 1:                                # the same session: the same files
                    self.assertEqual(new, [])
                else:
                    made[tag] = new
                    tables = [n for n in new if n.endswith(".csv") and n.count("/") == 1]
                    self.assertEqual(len(tables), 11, tables)
                    self.assertEqual({n.split("/")[0] for n in tables}, {s.replace("-", "_") for s in self.STEPS})
                    for name in tables:
                        self.assertEqual(self.whose(name), ({tag}, {session}), name)
                    self.assertEqual({n.split("/")[1] for n in new if n not in tables}, {f"export_{tag}"})     # the TIFF files
        # The two versions are different, so their tables are: the later one was read, and not the first one a second time.
        for table in ("session_read/session_objects_{}.csv", "morpho/morphometrics_{}.csv", "mesh/mesh_vs_voxels_{}.csv"):
            voxels = [[r.get("voxels") or r.get("value") for r in rows_of(self.work / table.format(t))
                       if r.get("measure", "voxel_count") == "voxel_count"] for t in ("again", "second")]
            self.assertNotEqual(voxels[0], voxels[1], table)
        self.assertEqual({len(names) for names in made.values()}, {len(made["synthetic"])})


class TestWhatWasNotChecked(VemCase):
    # every table of vEmProc: those that report a check, and those that hold a list or measured values
    CHECKS = {"inventory_errors.csv", "versions_errors.csv", "mrc_skipped_not_mrc.csv", "mrc_headers.csv", "mrc_crosscheck.csv",
              "reader_validation_synthetic.csv", "reader_vs_export_dragonfly_export.csv", "morphometrics_comparison.csv",
              "traced_slices_detector_validation.csv", "mesh_vs_voxels.csv"}
    OTHERS = {"inventory.csv", "inventory_summary.csv", "z_interpolation_summary.csv", "noise_vs_blend.csv", "noise_regimes.csv",
              "session_index_classes.csv", "session_index_objects.csv", "session_objects_synthetic.csv", "export_manifest.csv",
              "morphometrics.csv", "traced_slices.csv", "traced_slices_summary.csv", "session_history.csv", "session_tags.csv"}

    def test_the_tables_of_checks_are_these(self):
        """A new table of a step has to be put into one of the two lists above, and a new check into the test below."""
        dataset = self.synth.write_dataset(self.tmp)
        data = self.synth.config_dict(dataset, self.tmp / "work", export=True)
        data["mrc"] = {"crosscheck": True}
        self.run_steps(self.config(data), "all")
        self.assertEqual({p.name for p in (self.tmp / "work").rglob("*.csv")}, self.CHECKS | self.OTHERS)

    def test_what_could_not_be_checked_is_in_the_table(self):
        """WORKFLOW.md, section 1: "Every table that reports a check lists what was not checked". One set of inputs that no check
        can be made on, and each table of a check says so in a row or a named value."""
        synth = self.synth
        sources, work, gone = self.tmp / "data", self.tmp / "work", self.tmp / "not there"
        synth.write_mrc_with_sidecar(sources)
        whole = (sources / "volume_trueZ.mrc").read_bytes()
        (sources / "cut.mrc").write_bytes(whole[:-1000])
        (sources / "short.mrc").write_bytes(b"\1" * 100)                  # too short for a header
        (sources / "other.map").write_bytes(b"\1" * 2000)                 # another format with the extension .map
        # As many columns as rows: no control of the order of x and y. No undo buffer: no direct evidence. An empty frame.
        lab = np.zeros((8, 48, 48), np.uint8)
        lab[2:6, 10:20, 10:30] = 1
        image = np.random.default_rng(0).integers(60, 200, lab.shape).astype(np.uint8)
        session = synth.write_objects(sources / "s.ORSSession", channels=[("image", image)], rois=[("object 1", lab == 1)],
                                      multis=[("labels", lab, {1: "cell"}), ("empty frame", np.zeros((1, 48, 48), np.uint8), {})])
        size, origin = np.array(synth.SPACING_NM) * 1e-6, np.array(synth.ORIGIN_NM) * 1e-6              # millimetres
        synth.write_stl_box(self.tmp / "open.stl", origin + size * (10, 10, 2), origin + size * (30, 20, 6), open_surface=True)
        data = {"work_dir": str(work), "session": {"path": session, "tag": "t"},
                "inventory": {"roots": [str(sources), str(gone)]}, "mrc": {"crosscheck": True},
                "versions": {"roots": [str(sources), str(gone)], "name_contains": "s"},
                "session_read": {"export_titles": ["image", "object 1", "labels"]},
                "export_compare": {"export_dir": str(work / "session_read" / "export_t")},
                "morpho": {"multiroi_title": "labels", "class_roi_titles": ["class of a mistyped name"], "object_roi_prefixes": ["no such"],
                           "max_objects": 5, "compare_session": session,
                           "compare_roi_to_label": {"object 1": "cell", "missing there": "cell", "object 1 ": "missing here"}},
                "traced": {"object_roi_prefixes": ["object ", "no such"], "rim_yes": 0.5, "rim_uncertain": 0.2, "sparse_below": 0.5,
                           "filled_from": 0.9, "round_multiple": 5},
                "mesh": {"multiroi_title": "labels", "label_name": "cell", "stl": str(self.tmp / "open.stl")}}
        config = self.config(data)
        from emproc.vem import mrc as reader
        with mock.patch.object(reader, "second_reader", lambda: None):    # as where the library mrcfile is not installed
            self.run_steps(config, "inventory,mrc,versions,session-read")
        # The export: a file of the reader itself, an object that Dragonfly could not export, one that is in no session file.
        manifest = work / "session_read" / "export_t" / "export_manifest.csv"
        rows = rows_of(manifest)
        self.assertEqual([r["title"] for r in rows], ["image", "object 1", "labels"])
        rows[1].update(status="ERROR", error="RuntimeError: made up", output_file="", array_route="getNDArray")
        rows[2].update(title="made at load time", guid="F" * 32, is_representable="False", array_route="getNDArray")
        with open(manifest, "w", encoding="utf-8", newline="") as fh:
            out = csv.DictWriter(fh, list(rows[0]))
            out.writeheader()
            out.writerows(rows)
        self.run_steps(config, "export-compare,morpho,traced,mesh")

        with self.subTest(table="inventory_errors.csv and versions_errors.csv"):       # a folder that could not be walked
            for name in ("inventory/inventory_errors.csv", "versions/versions_errors.csv"):
                self.assertEqual([(r["path"], bool(r["error"])) for r in rows_of(work / name)], [(str(gone), True)], name)
        with self.subTest(table="mrc_headers.csv and mrc_skipped_not_mrc.csv"):        # every file that is called .mrc or .map
            headers = {Path(r["path"]).name: r for r in rows_of(work / "mrc" / "mrc_headers.csv")}
            self.assertEqual({n: r["complete"] for n, r in headers.items()}, {"volume_trueZ.mrc": "True", "cut.mrc": "False", "short.mrc": ""})
            self.assertTrue(headers["short.mrc"]["error"])
            self.assertEqual([Path(r["path"]).name for r in rows_of(work / "mrc" / "mrc_skipped_not_mrc.csv")], ["other.map"])
        with self.subTest(table="mrc_crosscheck.csv"):
            got = {Path(r["path"]).name: (r["result"], bool(r["note"])) for r in rows_of(work / "mrc" / "mrc_crosscheck.csv")}
            self.assertEqual(got, {"volume_trueZ.mrc": ("not run", True), "cut.mrc": ("not compared", True), "short.mrc": ("not compared", True)})
        with self.subTest(table="reader_validation_t.csv"):                            # the three controls of the voxel layout
            checks = rows_of(work / "session_read" / "reader_validation_t.csv")
            self.assertEqual([r["check"] for r in checks if r["kind"] == "control"], [])
            named = [r["check"].split(" ")[0].rstrip(":") for r in checks if r["kind"] == "not applicable" and r["note"]]
            self.assertEqual(named, ["channel", "ROIs", "multi-ROIs"])
        with self.subTest(table="reader_vs_export_dragonfly_export.csv"):
            got = {r["title"]: (r["result"], bool(r["diagnosis"]))
                   for r in rows_of(work / "export_compare" / "reader_vs_export_dragonfly_export.csv")}
            want = {"image": ("written by this reader (not compared)", True), "object 1": ("export failed (not compared)", True),
                    "made at load time": ("runtime-only (not compared)", True)}
            self.assertEqual({k: v for k, v in got.items() if k in want}, want)
            self.assertEqual([k for k, (result, why) in got.items() if "not compared" not in result or not why], [])     # nor is another
        with self.subTest(table="morphometrics_comparison.csv"):
            got = {r["quantity"]: r for r in rows_of(work / "morpho" / "morphometrics_comparison.csv")}
            self.assertEqual(sorted(q for q, r in got.items() if r["agree"] == "NOT COMPARED" and r["note"]),
                             ["class 'cell' vs ROI 'missing there'", "class 'missing here' vs ROI 'object 1 '"])
            self.assertIn("not measured", got["class ROI 'class of a mistyped name' found exactly once"]["note"])
            self.assertEqual(got["object_roi_prefixes: ROIs whose title begins with 'no such'"]["agree"], "False")
            self.assertEqual(got["voxel set of label 'cell' vs ROI 'object 1'"]["agree"], "True")
            for missing in (["compare_roi_to_label"], ["compare_session", "compare_roi_to_label"]):      # no comparison was asked for
                less = {**data, "morpho": {k: v for k, v in data["morpho"].items() if k not in missing}}
                self.run_steps(self.config(less, "less.yaml"), "morpho")
                got = [r["note"] for r in rows_of(work / "morpho" / "morphometrics_comparison.csv") if r["agree"] == "NOT COMPARED"]
                self.assertEqual(got, [f"{missing[0]} not given"])
        with self.subTest(table="traced_slices_detector_validation.csv"):
            value = {r["measure"]: r["value"] for r in rows_of(work / "traced" / "traced_slices_detector_validation.csv")}
            self.assertEqual(value["objects with both direct evidence and detector call"], "0")
            self.assertEqual((value["detector 'yes' sensitivity"], value["detector 'yes' precision"]), ("", ""))        # no number is made up
            self.assertEqual(value["single-slice multi-ROIs not placed on the full grid (no rows)"], "1")
            self.assertIn("empty frame: empty", value["single-slice multi-ROIs not placed: titles and reasons"])
            self.assertEqual(value["object_roi_prefixes that match no named ROI"], "'no such'")
        with self.subTest(table="mesh_vs_voxels.csv"):                                 # a surface with a gap holds no volume
            got = {r["measure"]: r for r in rows_of(work / "mesh" / "mesh_vs_voxels.csv")}
            self.assertEqual((got["result"]["value"], got["stl_volume_um3"]["value"]), ("volume not compared", ""))
            self.assertIn("gaps", got["result"]["note"])


class TestBlankFields(unittest.TestCase):
    # the fields that the document lists in the table "Normalised core fields"
    FIELDS = """instrument serial software_version date time pixel_size_x_nm pixel_size_y_nm field_width_um field_height_um magnification
        accelerating_voltage_kv landing_energy_kv working_distance_mm detector detector_b mixing vacuum_mode chamber_pressure_pa
        probe_current_a dwell_time_ns line_averaging frame_averaging noise_reduction_mode scan_rotation_deg stage_x_mm stage_y_mm
        stage_z_mm stage_tilt_deg stage_rotation_deg cryo_stage_fitted cryo_stage_set_c cryo_stage_actual_c user_text sample_id
        operator_text""".split()
    REASONS = (r"absent|empty|(unit_unknown|format_unknown|not_applicable):\S.*|not_recorded_by_vendor"
               r"|refused:calibration_mismatch")

    def micrographs(self, src: Path) -> None:
        """Made-up micrographs whose headers lack one value, all values, or hold values that cannot be read."""
        import tifffile
        from emproc.sem import synthetic as s
        zeiss = [k for k, _label, _value in s.ZEISS_ENTRIES]
        sidecar = [k for k, _value in s.HITACHI_KEYS if k != "ImageName"]
        numbers = [k for k in zeiss if k.startswith("AP_") and k not in ("AP_DATE", "AP_TIME")]
        for i, (name, tag) in enumerate({
                "z_whole": s.czsem_bytes(),
                "z_none": s.czsem_bytes(drop=tuple(k for k in zeiss if k != "AP_TEST_1_8V"), unnamed=("0",)),
                "z_empty": s.czsem_bytes(dict.fromkeys(zeiss, "")),
                "z_unit": s.czsem_bytes(dict.fromkeys(numbers, "1.5 furlong")),
                "z_text": s.czsem_bytes(dict.fromkeys(zeiss, "what")),
                "z_on": s.czsem_bytes({"DP_STAGE_BIAS_HIGH": "On", "DP_CRYO_STAGE_FITTED": "Yes"}, drop=("AP_CRYO_STAGE_SET_T",)),
                "z_on_none": s.czsem_bytes({"DP_STAGE_BIAS_HIGH": "On", "AP_LANDING_ENERGY": ""}),
                "z_two_sizes": s.czsem_bytes({"AP_WIDTH": "9.000 \u00b5m"})}.items()):
            s.write_zeiss(src / f"{name}.tif", frame=s.content(seed=i), tag=tag)
        for i, (name, changed, drop) in enumerate((
                ("h_whole", {}, ()), ("h_none", {}, tuple(sidecar)), ("h_empty", dict.fromkeys(sidecar, ""), ()),
                ("h_unit", dict.fromkeys(sidecar, "1.5 furlong"), ()), ("h_text", dict.fromkeys(sidecar, "what"), ()),
                ("h_two_sizes", {"FOV": "9.00 \u03bcm"}, ()))):
            image = src / f"{name}.tif"
            tifffile.imwrite(image, s.content(seed=20 + i), photometric="minisblack", metadata=None)
            s.write_sidecar(src / f"{name}.txt", s.sidecar_text(image.name, changed, drop))
        tifffile.imwrite(src / "plain.tif", s.content(seed=40), photometric="minisblack", metadata=None)

    def test_every_blank_field_has_its_reason(self):
        """docs/emproc/sem/WORKFLOW.md, section 1: "`missing_fields.csv` gives every blank field with its reason (`absent`, `empty`,
        `unit_unknown:…`, `format_unknown:…`, `not_recorded_by_vendor`, `not_applicable:…`); the `missing_fields` column leaves out
        the last two." Counted for every micrograph that was read: no blank field without a reason, and no reason for a field that
        holds a value. (A refused pixel size is blank too; its reason `refused:calibration_mismatch` is in the same section.)"""
        with tempfile.TemporaryDirectory() as folder:
            src, work = Path(folder) / "src", Path(folder) / "work"
            src.mkdir()
            self.micrographs(src)
            cfg = H.write_config(Path(folder) / "cfg.yaml", [src], work)
            code, out, err = H.run_cli(["--config", str(cfg), "--steps", "catalog"])
            self.assertEqual(code, 1, out + err)                          # the two refused pixel sizes
            rows = rows_of(work / "catalog" / "micrographs.csv")
            missing = rows_of(work / "catalog" / "missing_fields.csv")
            kinds = {r["relpath"]: r["kind"] for r in rows_of(work / "catalog" / "files.csv")}
        self.assertEqual(({r["status"] for r in rows}, len(rows)), ({"ok"}, 14))
        self.assertLessEqual(set(self.FIELDS), set(rows[0]))
        self.assertEqual(kinds["plain.tif"], "tiff_other")                # no micrograph for SEmProc: it has no fields, blank or not
        self.assertNotIn("plain.tif", {r["relpath"] for r in rows})

        name_of = {r["id"]: Path(r["relpath"]).stem for r in rows}
        # a field that came later (the tilt correction) is counted when the table has it
        fields = self.FIELDS + sorted({r["field"] for r in missing} | ({"tilt_correction", "tilt_correction_deg"} & set(rows[0])))
        blank = collections.Counter((name_of[r["id"]], f) for r in rows for f in dict.fromkeys(fields) if r[f] == "")
        given = collections.Counter((name_of[r["id"]], r["field"]) for r in missing)
        self.assertEqual(sorted((blank - given).elements()), [], "blank, and no reason is given")
        self.assertEqual(sorted((given - blank).elements()), [], "a reason is given twice, or for a field that is not blank")
        self.assertGreater(sum(blank.values()), 200)
        for r in missing:
            self.assertRegex(r["reason"], f"^({self.REASONS})$", (name_of[r["id"]], r["field"]))

        reason = {(name_of[r["id"]], r["field"]): r["reason"] for r in missing}
        for key, want in {                                                # the right reason, one of each kind
                ("z_none", "magnification"): "absent", ("z_empty", "magnification"): "empty",
                ("z_unit", "magnification"): "unit_unknown:ap_mag", ("z_text", "magnification"): "format_unknown:ap_mag",
                ("z_text", "date"): "format_unknown:ap_date", ("z_none", "pixel_size_y_nm"): "absent",
                ("z_whole", "landing_energy_kv"): "not_applicable:beam_deceleration_off",
                ("z_whole", "cryo_stage_set_c"): "not_applicable:cryo_stage_not_fitted", ("z_on", "cryo_stage_set_c"): "absent",
                ("z_on_none", "landing_energy_kv"): "empty", ("z_two_sizes", "pixel_size_y_nm"): "refused:calibration_mismatch",
                ("h_none", "vacuum_mode"): "absent", ("h_whole", "detector_b"): "empty",
                ("h_empty", "chamber_pressure_pa"): "not_applicable:high_vacuum",
                ("h_unit", "working_distance_mm"): "unit_unknown:WorkingDistance", ("h_text", "time"): "format_unknown:Time",
                ("h_whole", "mixing"): "not_recorded_by_vendor", ("h_whole", "stage_tilt_deg"): "unit_unknown:StagePositionT",
                ("h_two_sizes", "pixel_size_x_nm"): "refused:calibration_mismatch"}.items():
            self.assertEqual(reason.get(key), want, key)
        self.assertNotIn(("z_on", "landing_energy_kv"), reason)

        # The column of micrographs.csv: the same fields without the last two reasons; an unknown unit or format is named by its key.
        for r in rows:
            want = {x["reason"] if x["reason"].startswith(("unit_unknown", "format_unknown")) else x["field"] for x in missing
                    if x["id"] == r["id"] and not x["reason"].startswith(("not_recorded_by_vendor", "not_applicable"))}
            self.assertEqual(set(filter(None, r["missing_fields"].split(";"))), want, r["relpath"])


class TestNothingBesideSources(VemCase):
    # The steps in a process of their own that notes every file or folder that is written, made, renamed or deleted. So a file that
    # is deleted again is seen too, and what other processes do in the repository meanwhile is not.
    CHILD = """
import json, os, sys
sys.path.insert(0, {root!r})
noted, on = set(), [False]
WRITES = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
CHANGES = {{"os.mkdir": 1, "os.rename": 2, "os.remove": 1, "os.rmdir": 1, "os.link": 2, "os.symlink": 2, "os.truncate": 1, "os.utime": 1,
           "os.chmod": 1}}
def hook(event, args):
    if not on[0]:
        return
    if event == "open":
        names = args[:1] if isinstance(args[2], int) and args[2] & WRITES else ()
    else:
        names = args[:CHANGES.get(event, 0)]
    for name in names:
        if isinstance(name, (str, bytes, os.PathLike)):
            noted.add(os.path.abspath(os.fsdecode(name)))
sys.addaudithook(hook)
from emproc.vem import cli
on[0] = True
codes = [cli.main(["--config", {cfg!r}, "--steps", "all", *extra]) for extra in {runs!r}]
on[0] = False
print("NOTED " + json.dumps([codes, sorted(noted)]))
"""

    def inputs(self) -> tuple[dict, Path, Path]:
        """The synthetic data with the session, its surface and the volume in a folder that no `roots` names."""
        dataset = self.synth.write_dataset(self.tmp)
        apart = self.tmp / "session folder"
        apart.mkdir()
        for name in ("session.ORSSession", "grid_box.stl", "volume_trueZ.mrc", "volume_trueZ.mrc_interpolation.xml"):
            shutil.copy2(dataset["data"] / name, apart / name)
        data = self.synth.config_dict(dataset, self.tmp / "work", export=True)
        data["session"]["path"] = data["morpho"]["compare_session"] = str(apart / "session.ORSSession")
        data["mesh"]["stl"] = str(apart / "grid_box.stl")
        data["truez"].update(mrc=str(apart / "volume_trueZ.mrc"), interpolation_xml=str(apart / "volume_trueZ.mrc_interpolation.xml"))
        data["mrc"] = {"crosscheck": True}
        return data, dataset["data"], apart

    @staticmethod
    def census(*folders) -> dict:
        """Every folder, and the size, time of change and SHA-256 of every file."""
        return {str(p): (p.stat().st_size, p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest()) if p.is_file() else "folder"
                for folder in folders for p in sorted(Path(folder).rglob("*"))}

    def test_every_write_is_below_work_dir(self):
        """WORKFLOW.md, section 4: "Nothing is written next to the sources and nothing is written into the repository." All steps,
        twice (a second run moves tables aside), and once with another tag."""
        data, sources, apart = self.inputs()
        config, work = self.config(data), Path(data["work_dir"])
        before = self.census(sources, apart)
        child = self.CHILD.format(root=str(ROOT), cfg=str(config), runs=[[], [], ["--tag", "other"]])
        # -B: Python does not keep compiled modules (`__pycache__`), which are not written by the steps
        done = subprocess.run([sys.executable, "-B", "-c", child], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              cwd=ROOT, env={**os.environ, "PYTHONIOENCODING": "utf-8"}, timeout=300)
        said = done.stdout + done.stderr
        self.assertEqual(done.returncode, 0, said)
        codes, noted = json.loads([x for x in done.stdout.splitlines() if x.startswith("NOTED ")][-1][6:])
        self.assertEqual(codes, [1, 1, 1], said)                          # a cut volume, and an export of the reader itself
        for step in ("inventory", "truez", "session-index", "session-read", "morpho", "traced", "versions", "mesh"):
            self.assertEqual(said.count(f"--- step {step}: ok"), 3, step)
        self.assertEqual(self.census(sources, apart), before)
        noted = {Path(p).parent.resolve() / Path(p).name for p in noted}
        for name, folder in (("repository", ROOT), ("sources", sources.resolve()), ("folder of the session", apart.resolve())):
            self.assertEqual(sorted(str(p) for p in noted if p == folder or folder in p.parents), [], f"written into the {name}")
        # The notes are complete: nearly every file that is there now was seen when it was written.
        tables = {p.resolve() for p in work.rglob("*") if p.suffix in (".csv", ".tif") and "_superseded" not in p.parts}
        self.assertGreater(len(tables), 30)
        self.assertEqual(sorted(str(p) for p in tables - noted), [])

    def test_no_source_file_is_changed_when_work_dir_is_the_folder_of_the_session(self):
        """KNOWN_ISSUES 187, on a `work_dir` that is the folder of the session file: "No source file is changed." Whether the
        program accepts such a folder or refuses it, the session and the files beside it stay as they are."""
        data, sources, apart = self.inputs()
        data["work_dir"] = str(apart)
        data["export_compare"]["export_dir"] = str(apart / "session_read" / "export_synthetic")
        before = self.census(sources, apart)
        self.run_steps(self.config(data), "all")
        after = self.census(sources, apart)
        self.assertEqual({p: after.get(p) for p in before}, before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
