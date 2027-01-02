# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/vem/test_failure_paths.py -- every failure that a vEmProc step finds reaches the exit
code, the printed status and the step's table, on synthetic inputs.

Covered
    mrc             a truncated volume and an unreadable header give 1; complete volumes give 0
    inventory       a configured root that is not a directory, and an unreadable folder, give 1
    versions        a missing root gives 1 and is listed in versions_errors.csv; an unreadable
                    folder below a root is listed there and does not fail the step
    morpho          TotalLabelSize disagreement, voxel-set mismatch against compare_session, a
                    class ROI title not found exactly once, and a compare_session that does not
                    exist each give 1, a row in morphometrics_comparison.csv and "morpho FAILED"
    export-compare  a manifest row with status ERROR is listed as "export failed (not compared)"
                    and makes the step NOT VERIFIED (exit code 1); a difference still gives FAILED
    command line    a step named in --steps without its section gives exit code 2 before anything
                    runs; --steps all with no step section gives exit code 1 (NOT VERIFIED)
    truez           zero pixels inside the crop above ZERO_FRACTION_MAX give 1; a few stay at 0

How to run (repository root)
    python -m unittest discover -s tests/emproc -t .
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd
import tifffile

ROOT = Path(__file__).resolve().parents[3]
for _p in (str(ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import synth  # noqa: E402
from emproc.vem import cli  # noqa: E402
from emproc.vem.config import Config  # noqa: E402
from emproc.vem.mrc import read_mrc_header  # noqa: E402
from emproc.vem.steps import NOT_VERIFIED, load_step, truez  # noqa: E402


def run_step(step: str, cfg) -> tuple[int, str]:
    """Run one step in this process; return (return value, captured console text)."""
    cfg.check_step(step)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = load_step(step).run(cfg)
    return code, buf.getvalue()


def run_cli(args) -> tuple[int, str]:
    """Run the command line in this process; return (exit code, captured console text)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = cli.main([str(a) for a in args])
    return code, buf.getvalue()


def summary(console: str) -> dict:
    """The 'summary:' line of the command line as {step: status}."""
    line = [ln for ln in console.splitlines() if ln.startswith("summary: ")][-1]
    return dict(item.split(" ", 1) for item in line[len("summary: "):].split(", "))


class FailureTestCase(unittest.TestCase):
    """Shared synthetic data folder; each test writes into its own work_dir."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.tmp.name)
        cls.dataset = synth.write_dataset(cls.base)
        cls.data = cls.dataset["data"]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def cfg_dict(self, name: str, **sections) -> dict:
        """Complete configuration for the synthetic data with its own work_dir; `sections` replace sections."""
        d = synth.config_dict(self.dataset, self.base / f"work_{name}")
        d.update(sections)
        return d

    def write_yaml(self, name: str, d: dict) -> Path:
        path = self.base / f"config_{name}.yaml"
        path.write_text(synth.yaml.safe_dump(d, sort_keys=False), encoding="utf-8")
        return path


class SurveyStepFailures(FailureTestCase):
    """B18: mrc, inventory and versions."""

    def test_mrc_truncated_volume_fails(self):
        cfg = Config(self.cfg_dict("mrc_truncated"))
        self.assertEqual(run_step("inventory", cfg)[0], 0)
        code, console = run_step("mrc", cfg)
        self.assertEqual(code, 1, console)
        self.assertIn("FAILED: 1 MRC file(s) incomplete or with an unreadable header", console)
        hd = pd.read_csv(cfg.work_dir / "mrc" / "mrc_headers.csv")
        hd["file"] = hd.path.map(lambda p: Path(p).name)
        self.assertFalse(bool(hd.set_index("file").loc["truncated.mrc", "complete"]))      # the table still names it

    def test_mrc_unreadable_header_fails(self):
        folder = self.base / "mrc_short_header"
        folder.mkdir()
        shutil.copyfile(self.dataset["mrc"]["mrc"], folder / "good.mrc")
        (folder / "short.mrc").write_bytes(b"\x00" * 100)                 # shorter than the 1024-byte header
        cfg = Config(self.cfg_dict("mrc_short", inventory={"roots": [str(folder)]}))
        self.assertEqual(run_step("inventory", cfg)[0], 0)
        code, console = run_step("mrc", cfg)
        self.assertEqual(code, 1, console)
        hd = pd.read_csv(cfg.work_dir / "mrc" / "mrc_headers.csv")
        hd["file"] = hd.path.map(lambda p: Path(p).name)
        hd = hd.set_index("file")
        self.assertIn("shorter than the 1024-byte MRC header", hd.loc["short.mrc", "error"])
        self.assertTrue(bool(hd.loc["good.mrc", "complete"]))

    def test_mrc_complete_volumes_pass(self):
        folder = self.base / "mrc_only_good"
        folder.mkdir()
        shutil.copyfile(self.dataset["mrc"]["mrc"], folder / "good.mrc")
        cfg = Config(self.cfg_dict("mrc_good", inventory={"roots": [str(folder)]}))
        self.assertEqual(run_step("inventory", cfg)[0], 0)
        self.assertEqual(run_step("mrc", cfg)[0], 0)

    def test_inventory_missing_root_fails(self):
        cfg = Config(self.cfg_dict("inv_missing", inventory={"roots": [str(self.data), str(self.base / "absent")]}))
        code, console = run_step("inventory", cfg)
        self.assertEqual(code, 1, console)
        self.assertIn("FAILED: 1 root(s), folder(s) or file(s) could not be read", console)
        err = pd.read_csv(cfg.work_dir / "inventory" / "inventory_errors.csv")
        self.assertEqual(err.error.tolist(), ["root is not a readable directory"])
        # the readable root is still listed
        self.assertEqual(len(pd.read_csv(cfg.work_dir / "inventory" / "inventory.csv")), 8)

    def test_inventory_unreadable_folder_fails(self):
        """A folder that os.walk cannot list (simulated: its error is passed to onerror) fails the step."""
        real_walk = os.walk
        denied = str(self.data / "copy")

        def walk(top, onerror=None, **kw):
            onerror(PermissionError(13, "Access is denied", denied))
            yield from real_walk(top, onerror=onerror, **kw)

        cfg = Config(self.cfg_dict("inv_denied"))
        with mock.patch("os.walk", walk):
            code, console = run_step("inventory", cfg)
        self.assertEqual(code, 1, console)
        err = pd.read_csv(cfg.work_dir / "inventory" / "inventory_errors.csv")
        self.assertEqual(err.path.tolist(), [denied])

    def test_versions_missing_root_fails_and_is_recorded(self):
        absent = str(self.base / "absent_versions_root")
        d = self.cfg_dict("ver_missing")
        d["versions"] = dict(d["versions"], roots=[str(self.data), absent])
        cfg = Config(d)
        code, console = run_step("versions", cfg)
        self.assertEqual(code, 1, console)
        self.assertIn("FAILED: 1 configured root(s) could not be walked", console)
        err = pd.read_csv(cfg.work_dir / "versions" / "versions_errors.csv")
        self.assertEqual(err.values.tolist(), [[absent, "root is not a readable directory"]])
        hist = pd.read_csv(cfg.work_dir / "versions" / "session_history.csv")
        self.assertEqual(sorted(hist.name), ["session.ORSSession", "session_other_format.ORSSession"])

    def test_versions_records_unreadable_subfolder_without_failing(self):
        real_walk = os.walk
        denied = str(self.data / "copy")

        def walk(top, onerror=None, **kw):
            onerror(PermissionError(13, "Access is denied", denied))
            yield from real_walk(top, onerror=onerror, **kw)

        cfg = Config(self.cfg_dict("ver_denied"))
        with mock.patch("os.walk", walk):
            code, console = run_step("versions", cfg)
        self.assertEqual(code, 0, console)                 # a folder below a root fails inventory, not this step
        err = pd.read_csv(cfg.work_dir / "versions" / "versions_errors.csv")
        self.assertEqual(err.path.tolist(), [denied])
        self.assertIn("Access is denied", err.error.iloc[0])


class MorphoFailures(FailureTestCase):
    """B19: each failed check of morpho reaches the return value, the console and the comparison table."""

    def morpho(self, name: str, session=None, **changes) -> tuple[int, str, pd.DataFrame]:
        d = self.cfg_dict(name)
        d["morpho"] = dict(d["morpho"], **changes)
        code, console = run_step("morpho", Config(d, session=session))
        comp = pd.read_csv(Path(d["work_dir"]) / "morpho" / "morphometrics_comparison.csv")
        return code, console, comp.set_index("quantity")

    def test_total_label_size_disagreement_fails(self):
        """The reader itself refuses runs that do not sum to TotalLabelSize (ValueError), so the step fails
        before its comparison row is written; this already held before the B19 correction."""
        bad = synth.write_session(self.base / "total_off_by_one.ORSSession", corrupt="total")
        d = self.cfg_dict("morpho_total")
        code, console = run_cli(["--config", self.write_yaml("morpho_total", d), "--steps", "morpho",
                                 "--session", bad["path"]])
        self.assertEqual(code, 1, console[-2000:])
        self.assertIn("TotalLabelSize is 69121", console)
        self.assertEqual(summary(console), {"morpho": "FAILED"})

    def test_voxel_set_mismatch_fails(self):
        code, console, comp = self.morpho("morpho_mismatch", compare_roi_to_label={"class_b ROI": "class_c"})
        self.assertEqual(code, 1, console)
        self.assertEqual(str(comp.loc["voxel set of label 'class_c' vs ROI 'class_b ROI'", "agree"]), "False")

    def test_class_roi_not_found_fails_and_is_in_the_table(self):
        code, console, comp = self.morpho("morpho_noroi", class_roi_titles=["class_b ROI", "absent ROI"])
        self.assertEqual(code, 1, console)
        row = comp.loc["class ROI 'absent ROI' found exactly once"]
        self.assertEqual((str(row.agree), int(row.this_code)), ("False", 0))
        self.assertIn("not measured", row.note)

    def test_missing_compare_session_fails(self):
        code, console, comp = self.morpho("morpho_nocmp", compare_session=str(self.base / "absent.ORSSession"))
        self.assertEqual(code, 1, console)
        row = comp.loc["multi-ROI labels vs class ROIs of another session"]
        self.assertEqual((row.agree, row.note), ("NOT COMPARED", "compare_session not found"))

    def test_failure_is_the_printed_status_of_the_command_line(self):
        d = self.cfg_dict("morpho_cli")
        d["morpho"] = dict(d["morpho"], compare_session=str(self.base / "absent.ORSSession"))
        code, console = run_cli(["--config", self.write_yaml("morpho_cli", d), "--steps", "morpho"])
        self.assertEqual(code, 1, console[-2000:])
        self.assertEqual(summary(console), {"morpho": "FAILED"})


class ExportErrorRows(FailureTestCase):
    """B20: objects the export macro failed to export are listed and keep the reader NOT VERIFIED."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.work = cls.base / "work_export"
        config = synth.write_config(cls.dataset, cls.work, cls.base / "config_export.yaml", export=True)
        code, console = run_cli(["--config", config, "--steps", "session-read"])
        assert code == 0, console
        cls.export = synth.as_dragonfly(cls.work / "session_read" / "export_synthetic")

    def export_with_error_row(self, name: str) -> Path:
        folder = self.base / name
        shutil.copytree(self.export, folder)
        manifest = pd.read_csv(folder / "export_manifest.csv", dtype=str).fillna("")
        extra = manifest[manifest.title == "image 1"].iloc[0].copy()
        extra["title"], extra["guid"], extra["index"] = "failed object", "E" * 32, "98"
        extra["output_file"], extra["status"], extra["error"] = "", "ERROR", "RuntimeError: synthetic export failure"
        pd.concat([manifest, extra.to_frame().T], ignore_index=True).to_csv(folder / "export_manifest.csv", index=False)
        return folder

    def compare(self, folder: Path, tag: str) -> tuple[int, str, pd.DataFrame]:
        d = self.cfg_dict(tag)
        d["export_compare"] = dict(export_dir=str(folder), tag=tag)
        code, console = run_cli(["--config", self.write_yaml(tag, d), "--steps", "export-compare"])
        table = pd.read_csv(Path(d["work_dir"]) / "export_compare" / f"reader_vs_export_{tag}.csv").set_index("title")
        return code, console, table

    def test_error_row_is_listed_and_not_verified(self):
        code, console, table = self.compare(self.export_with_error_row("export_error"), "error_row")
        self.assertEqual(code, 1, console[-2000:])
        self.assertEqual(table.loc["failed object", "result"], "export failed (not compared)")
        self.assertIn("RuntimeError: synthetic export failure", table.loc["failed object", "diagnosis"])
        identical = sorted(table.index[table.result == "identical"])
        self.assertEqual(identical, ["class_b ROI", "frame 1", "image 1", "labels 1"])
        self.assertIn("export failed, not compared: 1", console)
        self.assertIn("NOT VERIFIED: 1 object(s) failed to export", console)
        self.assertIn("summary: export-compare NOT VERIFIED", console)
        self.assertNotIn("NOT IDENTICAL", console)        # an export failure is not reported as a voxel difference

    def test_error_row_with_a_difference_still_fails(self):
        folder = self.export_with_error_row("export_error_flipped")
        manifest = pd.read_csv(folder / "export_manifest.csv", dtype=str).fillna("").set_index("title")
        name = manifest.loc["labels 1", "output_file"]
        tifffile.imwrite(folder / name, np.flip(tifffile.imread(folder / name), axis=0))
        code, console, table = self.compare(folder, "error_flipped")
        self.assertEqual(code, 1, console[-2000:])
        self.assertEqual(table.loc["labels 1", "result"], "different")
        self.assertIn("summary: export-compare FAILED", console)

    def test_step_returns_not_verified(self):
        d = self.cfg_dict("error_direct")
        d["export_compare"] = dict(export_dir=str(self.export_with_error_row("export_error_direct")), tag="direct")
        self.assertEqual(run_step("export_compare", Config(d))[0], NOT_VERIFIED)


class CommandLineSections(FailureTestCase):
    """B21: a requested step without its section, and a run in which no step ran."""

    def test_explicit_step_without_section_is_a_configuration_error(self):
        d = self.cfg_dict("explicit_missing")
        d.pop("mrc")
        code, console = run_cli(["--config", self.write_yaml("explicit_missing", d), "--steps", "inventory,mrc"])
        self.assertEqual(code, 2, console)
        self.assertIn("error: step 'mrc' is named in --steps but the configuration has no 'mrc' section", console)
        self.assertNotIn("=== step", console)                   # nothing ran
        self.assertFalse(Path(d["work_dir"]).exists())

    def test_all_steps_with_no_section_is_not_verified(self):
        d = {"work_dir": str(self.base / "work_no_sections")}
        code, console = run_cli(["--config", self.write_yaml("no_sections", d), "--steps", "all"])
        self.assertEqual(code, 1, console)
        self.assertEqual(set(summary(console).values()), {"skipped"})
        self.assertIn("NOT VERIFIED: no step ran", console)


class TruezZeroFraction(FailureTestCase):
    """C7: zero padding inside the crop is a failed check, not only a printed number."""

    def volume_with_zeros(self, name: str, block: int) -> str:
        """Copy of the synthetic MRC with a block x block square of zeros in the middle of slice 7."""
        src = self.dataset["mrc"]["mrc"]
        hd = read_mrc_header(src)
        raw = bytearray(Path(src).read_bytes())
        offset = 1024 + int(hd["ext_header_bytes"])
        nz, ny, nx = synth.MRC_SHAPE
        vol = np.frombuffer(bytes(raw[offset:offset + nz * ny * nx]), dtype=np.uint8).reshape(nz, ny, nx).copy()
        y0, x0 = ny // 2 - block // 2, nx // 2 - block // 2 + 3      # interior of the crop: its bounds do not change
        vol[7, y0:y0 + block, x0:x0 + block] = 0
        raw[offset:offset + vol.size] = vol.tobytes()
        path = self.base / f"{name}.mrc"
        path.write_bytes(bytes(raw))
        return str(path)

    def run_truez(self, name: str, block: int) -> tuple[int, str, Path]:
        d = self.cfg_dict(name)
        d["truez"] = dict(d["truez"], mrc=self.volume_with_zeros(name, block))
        cfg = Config(d)
        self.assertEqual(run_step("inventory", cfg)[0], 0)
        code, console = run_step("truez", cfg)
        return code, console, cfg.work_dir / "truez"

    def test_zero_padding_inside_the_crop_fails(self):
        code, console, out = self.run_truez("truez_zeros", block=20)        # 400 of 3825 crop pixels
        self.assertEqual(code, 1, console)
        self.assertIn(f"exceeds {truez.ZERO_FRACTION_MAX}", console)
        for name in ("z_interpolation_summary.csv", "noise_vs_blend.csv", "noise_regimes.csv"):
            self.assertTrue((out / name).is_file(), name)              # the tables are still written

    def test_few_zero_pixels_pass(self):
        code, console, _out = self.run_truez("truez_few_zeros", block=3)    # 9 pixels, about 0.2 %
        self.assertEqual(code, 0, console)


if __name__ == "__main__":
    unittest.main()
