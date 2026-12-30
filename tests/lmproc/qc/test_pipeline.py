# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/qc/test_pipeline.py -- the QC steps end to end on a synthetic archive (qc_synth.py).

Covered
    * validate passes on the synthetic tables (separate process, python -m lmproc.qc);
    * intensity-metrics -> intensity-flags -> intensity-report: the bright treated item and the bright positive control
      are 'above control', the treated item at control level is 'not above control', references are 'not assessable';
      the report's hard checks pass and INTENSITY_METHODS.md is written;
    * intensity-flags is deterministic (two runs give identical tables) and keeps one row per item;
    * consolidate: one row per item, evidence classes from the flags and the blinded scores;
    * review-select round 1: reproducible with the configured seed (--check against the stored key passes) and refused
      without a seed (exit code 2);
    * review-sheets round 1 writes one contact sheet per six coded items (outside the repository);
    * avg-thumbnails, avg-build (self-check against the flags, one document per group) and avg-summary (tables).
How to run (repository root)
    python -m unittest discover -s tests/lmproc -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for _p in (str(ROOT), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import qc_synth  # noqa: E402
from lmproc.qc import cli  # noqa: E402


def run(*argv):
    """Run one step in this process; returns (exit code, captured stdout)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cli.main(list(argv))
    return rc, buf.getvalue()


class TestPipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.mkdtemp(prefix="lmproc_qc_test_")
        cls.root, cls.qc = qc_synth.make_archive(cls.base)
        cls.cfg = qc_synth.write_config(cls.base)
        rc, cls.out_metrics = run("intensity-metrics", "--qc", cls.qc, "--workers", "2")
        assert rc == 0, cls.out_metrics
        rc, out = run("intensity-flags", "--qc", cls.qc, "--config", cls.cfg)
        assert rc == 0, out
        cls.flags = pd.read_csv(os.path.join(cls.qc, "intensity", "intensity_flags.csv")).set_index("item_id")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.base, ignore_errors=True)

    def test_01_validate_in_a_separate_process(self):
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        r = subprocess.run([sys.executable, "-m", "lmproc.qc", "validate", "--qc", self.qc], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("0 error(s)", r.stdout)

    def test_02_intensity_flags(self):
        f = self.flags.flag
        self.assertEqual(f["IT-04"], "above control")
        self.assertEqual(f["IT-06"], "above control")
        self.assertEqual(f["IT-05"], "not above control")
        for r in ("IT-01", "IT-02", "IT-03"):
            self.assertEqual(f[r], "not assessable")
            self.assertTrue(self.flags.reason[r].startswith("reference image"))
        self.assertEqual(self.flags.item_role["IT-06"], "positive control")
        self.assertEqual(len(self.flags), 6)
        thr = pd.read_csv(os.path.join(self.qc, "intensity", "thresholds.csv"))
        self.assertTrue((thr.n_control == 3).all())

    def test_03_intensity_flags_deterministic(self):
        p = os.path.join(self.qc, "intensity", "intensity_flags.csv")
        a = pd.read_csv(p)
        rc, _ = run("intensity-flags", "--qc", self.qc, "--config", self.cfg)
        self.assertEqual(rc, 0)
        pd.testing.assert_frame_equal(a, pd.read_csv(p))

    def test_04_intensity_report(self):
        rc, out = run("intensity-report", "--qc", self.qc, "--config", self.cfg)
        self.assertEqual(rc, 0, out)
        md = Path(self.qc, "intensity", "INTENSITY_METHODS.md").read_text(encoding="utf-8")
        self.assertIn("## 9. Results", md)
        for f in ("intensity_metrics.py", "intensity_flags.py", "intensity_report.py", "qa_checks.json", "report_key_numbers.json"):
            self.assertTrue(os.path.exists(os.path.join(self.qc, "intensity", f)), f)

    def test_05_consolidate(self):
        rc, out = run("consolidate", "--qc", self.qc)
        self.assertEqual(rc, 0, out)
        t = pd.read_csv(os.path.join(self.qc, "treatment_flags.csv")).set_index("item_id")
        self.assertEqual(len(t), 6)
        self.assertEqual(t.evidence_summary_posthoc["IT-04"], "intensity and visual evidence")
        self.assertEqual(t.evidence_summary_posthoc["IT-05"], "no evidence of signal above autofluorescence")
        self.assertEqual(t.item_role["IT-01"], "reference")
        self.assertEqual(t.reference_excitation_match["IT-04"], "all references share the excitation lines")
        s = pd.read_csv(os.path.join(self.qc, "treatment_flags_summary_by_date.csv"))
        self.assertEqual(int(s.n_images.sum()), 2)                     # two independent treated items

    def test_06_review_select_reproducible(self):
        out = os.path.join(self.base, "work", "review")
        rc, txt = run("review-select", "--qc", self.qc, "--round", "1", "--out", out, "--config", self.cfg)
        self.assertEqual(rc, 0, txt)
        key = pd.read_csv(os.path.join(out, "review_key_UNBLINDED.csv"))
        self.assertTrue({"IT-04", "IT-06"} <= set(key.item_id))      # above control and positive control are always drawn
        vr = os.path.join(self.qc, "visual_review")
        shutil.copy(os.path.join(out, "review_key_UNBLINDED.csv"), os.path.join(vr, "review_key_UNBLINDED.csv"))
        rc, txt = run("review-select", "--qc", self.qc, "--round", "1", "--out", out + "_2", "--config", self.cfg, "--check")
        self.assertEqual(rc, 0, txt)
        self.assertIn("identical to the stored key", txt)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(run("review-select", "--qc", self.qc, "--round", "1", "--out", out + "_3")[0], 2)   # no seed configured

    def test_07_review_sheets(self):
        out = os.path.join(self.base, "work", "review")
        if not os.path.exists(os.path.join(out, "render_list.csv")):
            run("review-select", "--qc", self.qc, "--round", "1", "--out", out, "--config", self.cfg)
        rc, txt = run("review-sheets", "--round", "1", "--work", os.path.join(self.base, "work"), "--qc", self.qc)
        self.assertEqual(rc, 0, txt)
        n = len(pd.read_csv(os.path.join(out, "render_list.csv")))
        sheets = sorted(os.listdir(os.path.join(out, "sheets")))
        self.assertEqual(len(sheets), -(-n // 6))
        log = pd.read_csv(os.path.join(out, "render_log.csv"))
        self.assertTrue((log.status == "ok").all())
        self.assertTrue(log.raw_max_matches_metrics.all())
        # an image that was converted again after it was measured (known issue 350): one other pixel, the highest value is the same
        import tifffile
        key = pd.read_csv(os.path.join(out, "review_key_UNBLINDED.csv")).set_index("item_id").loc["IT-04"]
        with open(key.tif_path, "rb") as fh:
            whole = fh.read()
        try:
            shown = pd.read_csv(os.path.join(out, "render_list.csv")).set_index("code").display_channel[key.code]
            with tifffile.TiffFile(key.tif_path) as tf:
                img, xml = tf.asarray(), tf.ome_metadata
            y, x = np.unravel_index(int(np.argsort(img[shown], axis=None)[img[shown].size // 2]), img[shown].shape)
            img[shown, y, x] += 1
            tifffile.imwrite(key.tif_path, img, photometric="minisblack", description=xml.encode("utf8"), metadata=None)
            rc, txt = run("review-sheets", "--round", "1", "--work", os.path.join(self.base, "work"), "--qc", self.qc)
        finally:
            with open(key.tif_path, "wb") as fh:
                fh.write(whole)
        self.assertEqual(rc, 1, txt)
        log = pd.read_csv(os.path.join(out, "render_log.csv")).set_index("code")
        self.assertRegex(log.status[key.code], "^not the image that intensity-metrics measured: min, max, mean ")
        self.assertTrue((log.status.drop(key.code) == "ok").all(), log.status)
        self.assertEqual(run("review-sheets", "--round", "1", "--work", os.path.join(self.base, "work"), "--qc", self.qc)[0], 0)

    def test_08_averages(self):
        if not os.path.exists(os.path.join(self.qc, "treatment_flags.csv")):
            run("consolidate", "--qc", self.qc)
        rc, txt = run("avg-thumbnails", "--qc", self.qc)
        self.assertEqual(rc, 0, txt)
        self.assertEqual(len([f for f in os.listdir(os.path.join(self.qc, "averages", "_thumbs")) if f.endswith(".npz")]), 6)
        rc, txt = run("avg-build", "--qc", self.qc, "--root", self.root, "--config", self.cfg)
        self.assertEqual(rc, 0, txt)
        self.assertIn("self-check against intensity_flags.csv: 3/3 image values and 3/3 reference maxima equal", txt)   # 2 treated + positive control
        log = pd.read_csv(os.path.join(self.qc, "averages", "avg_build_log.csv"))
        self.assertTrue((log.status == "ok").all(), log.to_string())
        self.assertEqual(len(log), 3)                                   # treated, positive control, references
        for p in log.pdf:
            self.assertTrue(os.path.exists(os.path.join(self.root, p)))
        rc, txt = run("avg-summary", "--qc", self.qc, "--root", self.root, "--config", self.cfg)
        self.assertEqual(rc, 0, txt)
        bt = pd.read_csv(os.path.join(self.qc, "treatment_flag_summary_by_treatment.csv"))
        self.assertEqual(int(bt.n_images.sum()), 2)
        for f in ("treatment_flag_summary.pdf", "treatment_flag_summary_by_group.csv", "treatment_flag_summary_ratios.csv",
                  "treatment_flag_workflow_model.png"):
            self.assertTrue(os.path.exists(os.path.join(self.qc, f)), f)

    def test_09_avg_summary_names_groups_not_built(self):
        """avg-summary over an avg_build_log.csv with an ERROR group and a skipped group (1.2.0, failure-path review).

        In 1.1.0 avg-summary read only the 'ok' rows and ended with exit code 0, so a summary over an incomplete set
        of groups looked complete. Now it still writes the report, names every group not built, and ends with exit
        code 1 when a group has status ERROR. The log is restored afterwards so that the other tests are unaffected.
        """
        log_path = os.path.join(self.qc, "averages", "avg_build_log.csv")
        if not os.path.exists(log_path):                                 # test_08 builds the averages; run it if needed
            self.test_08_averages()
        saved = log_path + ".saved_by_test"
        shutil.copy2(log_path, saved)
        try:
            log = pd.read_csv(log_path)
            extra = pd.DataFrame([
                {"session": "S_err", "family": "FAM_E", "label": "groupE", "status": "ERROR: ValueError('synthetic')"},
                {"session": "S_skip", "family": "FAM_S", "label": "groupS",
                 "status": "skipped: no assessable independent image"},
            ])
            pd.concat([log, extra], ignore_index=True).to_csv(log_path, index=False)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc, txt = run("avg-summary", "--qc", self.qc, "--root", self.root, "--config", self.cfg)
            self.assertEqual(rc, 1, txt + err.getvalue())
            self.assertIn("FAILED: the summary covers an incomplete set", err.getvalue())
            self.assertIn("S_err / FAM_E / groupE", err.getvalue())
            self.assertNotIn("S_skip", err.getvalue())                  # a skipped group is named in the report only
            self.assertIn("averaged analyses not built: 1 with an avg-build error, 1 skipped", txt)
            self.assertTrue(os.path.exists(os.path.join(self.qc, "treatment_flag_summary.pdf")))
            # Unchanged: the summary tables are built from the 'ok' groups only.
            bt = pd.read_csv(os.path.join(self.qc, "treatment_flag_summary_by_treatment.csv"))
            self.assertEqual(int(bt.n_images.sum()), 2)
        finally:
            shutil.move(saved, log_path)


if __name__ == "__main__":
    unittest.main()
