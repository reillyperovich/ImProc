"""
tests/lmproc/qc/test_failure_review_flim.py -- failure paths of `lmproc.qc flim-flags` found by the 1.2.0 review
of failure paths (docs/FAILURE_REVIEW.md, rows L1 to L5).

Each test states what 1.1.0 did and what the step does now. Every input is synthetic: the acquisition of
`flim_archive` (tests/lmproc/qc/test_qc_failure_reporting.py) and, for the per-pixel maps, a stand-in for the
`liffile` module, so that no `.lif` file is read and nothing is downloaded.

    L1  perpixel_spread returned an empty result, without a reason, when the LAS X phasor maps were not stored as
        exactly one image each, when a channel was outside the map stack, or when the fitted-IRF phasor was not
        finite. Now each such channel gets a reason (px_note), carried into value_caveat of
        flim_evidence_per_channel.csv.
    L3  An expected channel that no FLIM detector recorded: shift wrote no row for it, and reference stopped with an
        IndexError. Now both write a row that says so.
    L4  shift with no reference subgroup large enough for the leave-one-out check stopped with KeyError 'layer'.
        Now the table is written with its columns and no rows, and the log says why.
    L5  evidence with no row holding a value of a lifetime column (no __flim_fits.csv anywhere in the run), and shift
        with no value compared with a baseline (a run without reference acquisitions), stopped later steps with a
        KeyError. Now the columns are written as NA and every row says why in its status.

Run from the repository root:  python -m unittest discover -s tests/lmproc -p "test_failure_review_flim.py"

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for _p in (str(ROOT), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import qc_synth  # noqa: E402
from lmproc.qc import lifetime  # noqa: E402
from test_qc_failure_reporting import flim_archive, run  # noqa: E402

EXCITATION_920 = json.dumps([{"nm": 920.0, "pct": 5.0}])


# ---------------------------------------------------------------------------------------------- stand-in for liffile
class _Image:
    def __init__(self, path, array):
        self.path = path
        self._a = np.asarray(array)

    def asarray(self):
        return self._a


def fake_liffile(images):
    """A module object with LifFile(path) -> context manager whose .images are `images` (list of _Image)."""
    class LifFile:
        def __init__(self, path):
            self.images = images

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False
    return types.SimpleNamespace(LifFile=LifFile)


def maps(base, n_channels=1, size=6, photons=100.0, g=0.5, s=0.3):
    """The three LAS X per-pixel phasor maps of image `base`: uniform G, S and photon count per channel."""
    shape = (n_channels, size, size)
    return [_Image(base + "/Phasor Real", np.full(shape, g)),
            _Image(base + "/Phasor Imaginary", np.full(shape, s)),
            _Image(base + "/Phasor Intensity", np.full(shape, photons))]


def phasor_rows(*channels, irf_phase=0.0, irf_mod=1.0):
    return pd.DataFrame([dict(channel=c, irf_phase_rad=irf_phase, irf_modulation=irf_mod) for c in channels])


SUMMARY = {"lif_path": "synthetic.lif", "image_path": "img"}


class TestL1PerPixelSpreadReasons(unittest.TestCase):
    def spread(self, images, rows):
        with mock.patch.dict(sys.modules, {"liffile": fake_liffile(images)}):
            return lifetime.perpixel_spread(SUMMARY, rows)

    def test_maps_absent_give_a_reason_per_channel(self):
        res = self.spread([], phasor_rows(1, 2))
        self.assertEqual(sorted(res), [1, 2])
        for c in (1, 2):
            self.assertEqual(set(res[c]), {"px_note"})
            self.assertIn("0 images named 'img/Phasor Real'", res[c]["px_note"])

    def test_a_map_stored_twice_gives_a_reason(self):
        imgs = maps("img") + [_Image("img/Phasor Real", np.zeros((1, 6, 6)))]
        res = self.spread(imgs, phasor_rows(1))
        self.assertIn("2 images named 'img/Phasor Real'", res[1]["px_note"])

    def test_channel_outside_the_stack_gives_a_reason(self):
        res = self.spread(maps("img", n_channels=1), phasor_rows(1, 2))
        self.assertIn("px_G_recomputed", res[1])                        # channel 1 computed as before
        self.assertIn("channel 2 is not in the LAS X phasor map stack", res[2]["px_note"])

    def test_non_finite_irf_phasor_gives_a_reason(self):
        res = self.spread(maps("img"), phasor_rows(1, irf_phase=float("nan")))
        self.assertIn("fitted-IRF phasor (phase, modulation) of this channel is not finite", res[1]["px_note"])

    def test_values_unchanged_where_the_maps_are_complete(self):
        res = self.spread(maps("img", g=0.5, s=0.3, photons=100.0), phasor_rows(1))
        self.assertNotIn("px_note", res[1])
        self.assertEqual(res[1]["px_n_pixels_recomputed"], 36)
        self.assertAlmostEqual(res[1]["px_G_recomputed"], 0.5)
        self.assertAlmostEqual(res[1]["px_S_recomputed"], 0.3)
        self.assertAlmostEqual(res[1]["px_sd_G"], 0.0)

    def test_reason_reaches_value_caveat_and_does_not_fail_the_step(self):
        d = tempfile.mkdtemp(prefix="lmproc_flim_l1_")
        self.addCleanup(shutil.rmtree, d, True)
        cfg = qc_synth.write_config(d)
        qc, out = flim_archive(d, EXCITATION_920, lif_summary=True)
        with mock.patch.dict(sys.modules, {"liffile": fake_liffile([])}):
            rc, txt = run("flim-flags", "evidence", "--qc", qc, "--out-dir", out, "--config", cfg)
        self.assertEqual(rc, 0, txt)                                       # a reason, not a read error
        ev = pd.read_csv(os.path.join(out, "flim_evidence_per_channel.csv"), comment="#")
        ch1 = ev[ev.flim_channel == 1].iloc[0]
        self.assertIn("per-pixel spread not computed: 0 images named", ch1.ph_px_note)
        self.assertIn("per-pixel spread not computed", ch1.value_caveat)


class TestL3L4L5ShiftAndReference(unittest.TestCase):
    """One treated acquisition, no reference acquisition, no __flim_fits.csv; expected channels 0 (recorded by
    HyD NDD 1) and 3 (recorded by no FLIM detector)."""

    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp(prefix="lmproc_flim_l3_")
        cls.cfg = qc_synth.write_config(cls.d)
        px = pd.DataFrame([dict(item_id="F-01", flim_channel=1, px_n_pixels_recomputed=100)])
        cls.qc, cls.out = flim_archive(cls.d, EXCITATION_920, px_cache=px, lif_summary=False)
        f = os.path.join(cls.qc, "04_control_assignment.csv")
        t = pd.read_csv(f)
        t["expected_channels"] = "0;3"
        t.to_csv(f, index=False)
        cls.rc, cls.txt = {}, {}
        for step in (["evidence"], ["baseline"], ["shift"], ["reference", "--synthetic"]):
            cls.rc[step[0]], cls.txt[step[0]] = run("flim-flags", step[0], "--qc", cls.qc, "--out-dir", cls.out,
                                                    "--config", cls.cfg, *step[1:])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def table(self, name):
        return pd.read_csv(os.path.join(self.out, name), comment="#")

    def test_every_step_ends_with_exit_code_0(self):
        for step in ("evidence", "baseline", "shift", "reference"):
            self.assertEqual(self.rc[step], 0, f"{step}: {self.txt[step]}")

    def test_L5_lifetime_columns_absent_from_every_row_are_written_as_na(self):
        ev = self.table("flim_evidence_per_channel.csv")
        for c in lifetime.W_METRICS:
            self.assertIn(c, ev.columns)
            self.assertTrue(ev[c].isna().all(), c)
        self.assertIn("columns written as NA", self.txt["evidence"])
        self.assertTrue((ev.own_fit_quality == "no fit").all())             # each row says why

    def test_L3_shift_names_the_expected_channel_without_a_flim_detector(self):
        sh = self.table("flim_shift_vs_baseline.csv")
        r = sh[sh.intensity_channel_index == 3]
        self.assertEqual(len(r), 1)
        self.assertEqual(r.iloc[0].detector, "no FLIM detector")
        self.assertEqual(r.iloc[0].status, lifetime.NOT_A_FLIM_CHANNEL.format(ch=3))

    def test_L5_shift_without_any_baseline_says_why_in_every_row(self):
        sh = self.table("flim_shift_vs_baseline.csv")
        for c in ("baseline_id", "phasor_outside_95", "phasor_p", "combo_shifted"):
            self.assertIn(c, sh.columns)
        self.assertFalse((sh.status == "compared").any())
        self.assertTrue(sh.status.notna().all())
        r0 = sh[(sh.intensity_channel_index == 0) & (sh.layer == "pulse-resolved")]
        self.assertTrue(r0.status.str.startswith("no matched baseline").all(), r0.status.tolist())
        self.assertIn("no value was compared with a baseline", self.txt["shift"])

    def test_L4_leave_one_out_table_has_columns_and_no_rows(self):
        loo = self.table("flim_baseline_leave_one_out.csv")
        self.assertEqual(len(loo), 0)
        for c in ("item_id", "layer", "phasor_outside_95"):
            self.assertIn(c, loo.columns)
        self.assertIn("leave-one-out: no reference subgroup has more than", self.txt["shift"])

    def test_L3_reference_names_the_expected_channel_without_a_flim_detector(self):
        co = self.table("flim_fluorophore_consistency_SYNTHETIC_TEST.csv")
        r = co[co.intensity_channel_index == 3]
        self.assertEqual(len(r), 1)
        self.assertTrue(r.iloc[0].reference_status.startswith("not evaluated: expected channel 3 was not recorded"))
        self.assertEqual(r.iloc[0].row_class, lifetime.NOT_A_FLIM_CHANNEL.format(ch=3))
        r0 = co[co.intensity_channel_index == 0]                            # the recorded channel: as in 1.1.0
        self.assertEqual(len(r0), 1)
        self.assertTrue(r0.iloc[0].reference_status.startswith("not assessable: no published reference lifetime"))


if __name__ == "__main__":
    unittest.main()
