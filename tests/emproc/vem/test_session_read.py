# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/vem/test_session_read.py -- the validation checks of the step `session_read` must PASS
on a good synthetic session and FAIL on deliberately corrupted ones.

Covered
    good file          every hard check and every control passes; the object catalogue equals
                       the known content (voxel counts, runs, z ranges, label names)
    truncated file     the record walk fails -> hard check failed, step returns 1
    wrong record length (array object; image channel) -> hard check failed, step returns 1
    overlapping runs   (one ROI) -> hard check failed, step returns 1, other objects still listed
    wrong TotalLabelSize (one multi-ROI) -> hard check failed, step returns 1
    In every failing case both tables are still written.

How to run (repository root)
    python -m unittest discover -s tests/emproc/vem -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
for _p in (str(ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import synth  # noqa: E402
from emproc.vem.config import Config  # noqa: E402
from emproc.vem.steps import session_read  # noqa: E402


def run_step(session_path, work_dir, tag="t", **section):
    """Run the step on one session; return (return value, validation table, object table)."""
    cfg = Config({"work_dir": str(work_dir), "session": {"path": str(session_path), "tag": tag},
                  "session_read": {"label_controls": 2, **section}})
    cfg.check_step("session_read")
    with contextlib.redirect_stdout(io.StringIO()):
        code = session_read.run(cfg)
    out = Path(work_dir) / "session_read"
    return code, pd.read_csv(out / f"reader_validation_{tag}.csv"), pd.read_csv(out / f"session_objects_{tag}.csv")


class GoodSessionTests(unittest.TestCase):
    """A valid synthetic session: every check passes and the catalogue equals the known content."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.scene = synth.write_session(base / "session.ORSSession")
        cls.code, cls.checks, cls.objects = run_step(cls.scene["path"], base / "work")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_step_succeeds_and_every_check_passes(self):
        self.assertEqual(self.code, 0)
        hard = self.checks[self.checks.kind == "hard"]
        control = self.checks[self.checks.kind == "control"]
        self.assertEqual(len(hard), 7)
        self.assertTrue(hard.passed.all(), hard[~hard.passed].to_string())
        # channel layout, two ROI grey-level controls, one multi-ROI variance control
        self.assertEqual(len(control), 4)
        self.assertTrue(control.passed.all(), control[~control.passed].to_string())

    def test_check_values(self):
        value = self.checks.set_index("check")["value"].astype(str)
        self.assertEqual(value["record walk ends at end of file"], str(Path(self.scene["path"]).stat().st_size))
        self.assertEqual(value["records == sum of _dataRecordCount"], str(self.scene["n_records"]))
        self.assertEqual(value["array objects with record length == size * item size"], "1")
        self.assertEqual(value["ROIs passing the run-table checks"], "5")
        self.assertEqual(value["multi-ROIs passing the tree / TotalLabelSize checks"], "4")
        note = self.checks.set_index("check")["note"]
        self.assertIn("1 empty", note["multi-ROIs passing the tree / TotalLabelSize checks"])

    def test_catalogue_matches_known_content(self):
        obj, scene = self.objects, self.scene
        self.assertEqual(list(obj.columns), session_read.OBJECT_COLUMNS + ["tag", "source_session"])          # the last two since 1.4.1
        chan = obj[obj.cls == "CxvChannel"].iloc[0]
        self.assertEqual((chan.title, chan.nx, chan.ny, chan.nz, chan.voxels), ("image 1", synth.NX, synth.NY, synth.NZ, scene["image"].size))
        # metres in the XML times 1e9: equal to the nanometre values up to floating-point rounding
        np.testing.assert_allclose([chan.spacing_x_nm, chan.spacing_y_nm, chan.spacing_z_nm], synth.SPACING_NM, rtol=1e-12)
        rois = obj[obj.cls == "CxvVolume_ROI"].set_index("title")
        for title, key in [("class_b ROI", "class_b"), ("class_c ROI", "class_c"), ("object 1", "object1"),
                           ("object 2", "object2"), (scene["undo_title"], "undo1")]:
            zs = np.flatnonzero(scene[key].any(axis=(1, 2)))
            self.assertEqual(int(rois.loc[title, "voxels"]), int(scene[key].sum()), title)
            self.assertEqual((int(rois.loc[title, "z_first"]), int(rois.loc[title, "z_last"])), (int(zs[0]), int(zs[-1])), title)
        self.assertEqual(int(rois.loc["object 1", "runs"]), len(synth.volume_to_runs(scene["object1"])[0]))
        self.assertEqual(str(rois.loc[scene["undo_title"], "representable"]).lower(), "false")
        multi = obj[(obj.cls == "CxvLabeledMultiROI") & (obj.title == "labels 1")].set_index("label")
        counts = np.bincount(scene["labels"].ravel())
        for k, name in scene["names"].items():
            self.assertEqual(int(multi.loc[k, "voxels"]), int(counts[k]))
            self.assertEqual(multi.loc[k, "name"], name)
        self.assertEqual(int(multi.voxels.sum()), scene["labels"].size)         # full coverage
        empty = obj[obj.title == "empty labels"].iloc[0]
        self.assertEqual((empty["name"], int(empty.voxels)), ("(empty)", 0))
        frame = obj[obj.title == "frame 1"].iloc[0]
        self.assertEqual((int(frame.nz), int(frame.voxels)), (1, int(scene["frame"].astype(bool).sum())))


class CorruptedSessionTests(unittest.TestCase):
    """Deliberately corrupted sessions: the matching hard check fails and the step returns 1."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def _run(self, corrupt):
        scene = synth.write_session(self.base / f"{corrupt}.ORSSession", corrupt=corrupt)
        code, checks, objects = run_step(scene["path"], self.base / f"work_{corrupt}")
        return code, checks.set_index("check"), objects

    def test_truncated_file_fails(self):
        code, checks, objects = self._run("truncate")
        self.assertEqual(code, 1)
        row = checks.loc["record walk ends at end of file"]
        self.assertEqual((row.kind, bool(row.passed)), ("hard", False))
        self.assertEqual(len(objects), 0)                   # nothing could be decoded; the table still exists

    def test_wrong_array_record_length_fails(self):
        code, checks, objects = self._run("array_length")
        self.assertEqual(code, 1)
        row = checks.loc["array objects with record length == size * item size"]
        self.assertEqual((str(row.value), str(row.expected), bool(row.passed)), ("0", "1", False))
        self.assertGreater(len(objects), 0)

    def test_wrong_channel_record_length_fails(self):
        code, checks, _objects = self._run("channel_length")
        self.assertEqual(code, 1)
        row = checks.loc["channel 'image 1' decodes"]
        self.assertEqual((row.kind, bool(row.passed)), ("hard", False))
        self.assertIn("channel record holds", row.note)

    def test_overlapping_runs_fail(self):
        code, checks, objects = self._run("overlap")
        self.assertEqual(code, 1)
        row = checks.loc["ROIs passing the run-table checks"]
        self.assertEqual((str(row.value), str(row.expected), bool(row.passed)), ("4", "5", False))
        self.assertIn("class_c ROI", row.note)
        self.assertNotIn("class_c ROI", set(objects.title))                 # the bad object is not catalogued
        self.assertIn("class_b ROI", set(objects.title))                    # the good ones are
        self.assertTrue(bool(checks.loc["multi-ROIs passing the tree / TotalLabelSize checks"].passed))

    def test_wrong_total_label_size_fails(self):
        code, checks, _objects = self._run("total")
        self.assertEqual(code, 1)
        row = checks.loc["multi-ROIs passing the tree / TotalLabelSize checks"]
        self.assertEqual((str(row.value), str(row.expected), bool(row.passed)), ("3", "4", False))
        self.assertIn("TotalLabelSize", row.note)

    def test_good_file_passes_next_to_the_corrupted_ones(self):
        code, checks, _objects = self._run(None)
        self.assertEqual(code, 0)
        self.assertTrue(checks[checks.kind == "hard"].passed.all())


if __name__ == "__main__":
    unittest.main()
