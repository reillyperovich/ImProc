# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/qc/test_flags_against_chance.py -- intensity-flags on made-up images without any label: what must not lift a flag.

Purpose
    Known issues 391, 392, 393 and 395. Every image is made from one rule with a fixed seed, so the right answer is known.
How to run
    python -m unittest tests.lmproc.qc.test_flags_against_chance -v          (from the repository folder, about 1 minute)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import shutil
import sys
import tempfile
import unittest

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.abspath(os.path.join(HERE, "..", "..", ".."))]
import qc_synth  # noqa: E402

YY, XX = np.mgrid[:64, :64]
DISC = (YY - 32) ** 2 + (XX - 32) ** 2 < 450


class Study:
    """The study of qc_synth with other images: add() takes the pixels (C, Y, X), a tier (None: a reference), and the exposure time of each channel."""

    def __init__(self, top):
        self.top, self.items = top, []

    def add(self, iid, pixels, tier=None, refs=(), exposure=0.1, saturation=65535.0):
        n = len(pixels)
        self.items.append(dict(iid=iid, a=np.asarray(pixels, np.uint16), tier=tier, refs=list(refs), sat=saturation,
                               exposure=[exposure] * n if np.isscalar(exposure) else list(exposure)))

    def write(self):
        import tifffile
        qc, adir = os.path.join(self.top, "qc"), os.path.join(self.top, "analysis")
        os.makedirs(qc, exist_ok=True)
        os.makedirs(adir, exist_ok=True)
        t01, t03, t04 = [], [], []
        for i in self.items:
            iid, a, name = i["iid"], i["a"], f"img_{i['iid']}"
            tif, ref = os.path.join(self.top, name + ".ome.tif"), i["tier"] is None
            tifffile.imwrite(tif, a, photometric="minisblack", metadata={"axes": "CYX"}, ome=True)
            rows = []
            for c, cls in enumerate(("green", "red")[:len(a)]):
                st = dict(qc_synth.lmproc_stats(a[c]), saturation_value=i["sat"], saturated_n=int((a[c] >= i["sat"]).sum()))
                rows += [dict(channel=c, population=p, role="FL", detector_class="camera", name=cls + "x", background_method="m", **st) for p in ("all_voxels", "mip")]
                t03.append(dict(item_id=iid, acq_date="2000-01-01", session_folder="S1", channel=c, name=cls + "x", em_class=cls, exposure_s=i["exposure"][c],
                                sig_strict=f"{cls}|{i['exposure'][c]}", sig_relaxed=cls, excitation="[]", detector="camera", gain=1, objective="o"))
            pd.DataFrame(rows).to_csv(os.path.join(adir, name + "__intensity_stats.csv"), index=False)
            t01.append(dict(item_id=iid, ome_tiff_relpath=os.path.relpath(tif, self.top), pixel_size_um_xyz="0.5;0.5;1", raw_rel=f"raw/{name}.vsi"))
            t04.append(dict(item_id=iid, acq_date="2000-01-01", session_folder="S1", image_name=name, organism="orgA", instrument="ins", ch_family="SpinSR_SD",
                            series_class="raw", parent_item=np.nan, unit_role="independent observation (raw acquisition)", treatment="untreated" if ref else "construct-A",
                            reference_class=qc_synth.REF_CLASS if ref else np.nan, expected_colour=np.nan if ref else "green", expected_channels=np.nan if ref else "0",
                            secondary_channels=np.nan, channel_map_status="reference (no expected fluorophore channel)" if ref else "resolved", fl_classes="green;red", flim="n",
                            flim_no_stored_decay=False, assessability="assessable", objective="o", control_tier=np.nan if ref else i["tier"], n_control=len(i["refs"]),
                            control_items=";".join(i["refs"]) or np.nan, tif_path=tif, analysis_dir=adir))
        for name, rows in (("01_sheet_catalogue_reconciliation", t01), ("03_acquisition_settings_per_channel", t03), ("04_control_assignment", t04)):
            pd.DataFrame(rows).to_csv(os.path.join(qc, name + ".csv"), index=False)

    def flags(self, config=""):
        self.write()
        cfg = os.path.join(self.top, "c.yaml")
        with open(cfg, "w", encoding="utf-8") as fh:
            fh.write(config)
        from lmproc.qc import intensity_flags, intensity_metrics
        qc = os.path.join(self.top, "qc")
        for step, args in ((intensity_metrics.main, ["--qc", qc, "--workers", "1"]), (intensity_flags.main, ["--qc", qc, "--config", cfg])):
            code = step(args)
            assert not code, code
        self.out = os.path.join(qc, "intensity")
        return self.table("intensity_flags").set_index("item_id")

    def table(self, name):
        return pd.read_csv(os.path.join(self.out, name + ".csv"))


class _Case(unittest.TestCase):
    def setUp(self):
        self.top = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.top, True)
        self.s = Study(self.top)

    def reset(self):
        shutil.rmtree(self.top)
        os.makedirs(self.top)
        self.s = Study(self.top)


class TestSaturatedOtherChannel(_Case):
    """Known issue 395. References 1 : 7.4; the image is 1.5 times as thick, with the same ratio, or labelled."""

    def study(self, green, cut):
        rng = np.random.default_rng(4)
        im = lambda g, f: np.minimum(rng.poisson(np.stack([100 + DISC * 500 * f * g, 100 + DISC * 3700 * f])), cut)
        for k, f in enumerate((.95, 1, .9)):
            self.s.add(f"R{k}", im(1, f), saturation=float(cut))
        self.s.add("T", im(green, 1.5), "A same date", ["R0", "R1", "R2"], saturation=float(cut))
        return self.s.flags().loc["T"]

    def test_not_saturated(self):
        t = self.study(1, 65535)
        self.assertEqual((t.flag, t.c3_ratio_above_ctrl), ("not above control", False))

    def test_saturated_and_above_is_no_evidence(self):
        t = self.study(1, 4095)
        self.assertEqual(t.flag, "candidate")                       # up to 1.4.2 'above control', 'stable'
        self.assertTrue(pd.isna(t.c3_ratio_above_ctrl))
        self.assertIn("saturated channel", t.reason)
        self.assertIn("other channel redx saturated in", t.notes)

    def test_saturated_and_not_above_stays_a_result(self):
        t = self.study(.5, 4095)                                    # the true ratio is lower still
        self.assertEqual((t.flag, t.c3_ratio_above_ctrl), ("not above control", False))


class TestShorterExposure(_Case):
    """Known issue 393. No light at all in the expected channel: offset 100 and read noise only, whatever the exposure; tissue in the other channel."""

    def study(self, exposure, rate=0, n=20, channels=2):                       # rate: light of the images, none in the references
        rng = np.random.default_rng(8)
        im = lambda t, rate: np.clip(np.round(rng.normal(100, 3, (2, 64, 64)) + rng.poisson([DISC * rate * t, DISC * 300 * .2])), 0, None)[:channels]
        for k in range(4):
            self.s.add(f"R{k}", im(.2, 0), exposure=[.2, .2][:channels])
        for k in range(n):
            self.s.add(f"T{k}", im(exposure, rate), "A- same date", [f"R{j}" for j in range(4)], exposure=[exposure, .2][:channels])
        f = self.s.flags()
        return f[f.item_role == "treated"]

    def seen(self, f, column):
        return set(f[column].astype(str))

    def test_a_shorter_exposure_without_light_is_not_flagged(self):
        f = self.study(.1)
        self.assertLessEqual((f.flag == "candidate").sum(), 3)              # by chance, as with equal exposures; up to 1.4.2 all 20
        self.assertGreaterEqual((f.flag == "not assessable").sum(), 12)     # brighter per second than the references, but not by more than the factor 2
        self.assertLessEqual((f.c1_mean_above_ctrl.astype(str) == "True").sum(), 6)
        self.assertLess(abs(f.c1_fold_over_ctrl_max.median() - 1), .05)     # up to 1.4.2: 2

    def test_a_shorter_exposure_and_no_other_channel(self):
        f = self.study(.1, channels=1)
        self.assertLessEqual((f.flag == "candidate").sum(), 6)              # up to 1.4.2 all 20

    def test_a_shorter_exposure_with_label_is_found(self):
        f = self.study(.1, rate=1000, n=5)
        self.assertEqual((self.seen(f, "flag"), self.seen(f, "c1_mean_above_ctrl"), self.seen(f, "c3_ratio_above_ctrl")), ({"candidate"}, {"True"}, {"True"}))

    def test_a_label_weaker_than_the_factor_is_not_called_absent(self):
        """References with tissue, an image with 0.5, 3 and 20 times that at a quarter of the exposure: only between the two bounds nothing is said."""
        for n, (times, flag) in enumerate(((.5, "not above control"), (3, "not assessable"), (20, "candidate"))):
            for channels in (2, 1):
                with self.subTest(times=times, channels=channels):
                    self.reset()
                    rng = np.random.default_rng(80 + n)
                    im = lambda t, rate: rng.poisson(np.stack([100 + DISC * rate * t, 100 + DISC * 60_000 * .2]))[:channels]
                    for k in range(3):
                        self.s.add(f"R{k}", im(.4, 10_000), exposure=[.4, .2][:channels])
                    self.s.add("T", im(.1, 10_000 * times), "A- same date", ["R0", "R1", "R2"], exposure=[.1, .2][:channels])
                    t = self.s.flags().loc["T"]
                    self.assertEqual(t.flag, flag)
                    self.assertEqual("by a factor of 4 " in t.reason, times == 3)
                    self.assertEqual(str(t.c1_mean_above_ctrl), {.5: "False", 3: "nan", 20: "True"}[times])

    def test_a_longer_exposure_is_compared_as_before(self):
        self.assertEqual(self.seen(self.study(.4, n=5), "c1_mean_above_ctrl"), {"False"})
        self.reset()
        self.assertEqual(self.seen(self.study(.4, rate=2000, n=5), "c1_mean_above_ctrl"), {"True"})

    def test_a_longer_exposure_of_the_other_channel_does_not_lift_the_ratio(self):
        """The other channel holds no light either: the ratio of noise to noise."""
        rng = np.random.default_rng(9)
        im = lambda: np.clip(np.round(rng.normal(100, 3, (2, 64, 64))), 0, None)
        for k in range(4):
            self.s.add(f"R{k}", im(), exposure=[.2, .1])
        for k in range(20):
            self.s.add(f"T{k}", im(), "D settings differ", [f"R{j}" for j in range(4)], exposure=[.2, .4])
        f = self.s.flags()
        self.assertLessEqual((f.c3_ratio_above_ctrl.astype(str) == "True").sum(), 8)      # up to 1.4.2 all 20


class TestFewReferences(_Case):
    """Known issue 391. Three references and one bright image."""

    def study(self, config="", image=400, references=(40, 45, 50)):
        rng = np.random.default_rng(3)
        im = lambda g: rng.poisson(np.stack([100 + DISC * g, 100 + DISC * 60]))
        for k, g in enumerate(references):
            self.s.add(f"R{k}", im(g))
        self.s.add("T", im(image), "A same date", [f"R{k}" for k in range(len(references))])
        return self.s.flags(config).loc["T"]

    def test_the_probability_by_chance_stands_beside_the_flag(self):
        t = self.study()
        self.assertEqual((t.flag, t.n_control, t.c1_probability_by_chance, t.c1_limit_kind), ("above control", 3, .05, "95 % prediction limit"))
        self.assertIn("5% of unlabelled images exceed it", t.bound_note)
        self.assertGreater(t.c1_limit, t.ctrl_max_mask_bgsub_mean)
        self.assertAlmostEqual(t.c1_fold_over_limit, t.item_mask_bgsub_mean / t.c1_limit)
        self.assertAlmostEqual(t.c1_fold_over_ctrl_max, t.item_mask_bgsub_mean / t.ctrl_max_mask_bgsub_mean)

    def test_brighter_than_each_of_three_but_within_their_spread(self):
        """References 20, 40 and 80, the image 120: brighter than each, and no evidence. Up to 1.4.2 'above control'."""
        t = self.study(image=120, references=(20, 40, 80))
        self.assertEqual((str(t.c1_mean_above_ctrl), t.alt_bound_control_maximum), ("False", "above control"))
        self.assertNotEqual(t.flag, "above control")
        self.assertGreater(t.c1_fold_over_ctrl_max, 1)

    def test_one_or_two_references_give_a_candidate_at_most(self):
        for n in (1, 2):
            with self.subTest(n=n):
                t = self.study(references=(40, 45)[:n])
                self.assertEqual((t.flag, t.stability, t.c1_limit_kind, t.c1_probability_by_chance), ("candidate", "stable", "control maximum", round(1 / (n + 1), 4)))
                self.assertIn(f"only {n} reference image(s), 3 are asked for", t.reason)
                self.reset()

    def test_a_smallest_number_of_references(self):
        loo = lambda: list(self.s.table("reference_leave_one_out").loo_flag)
        self.assertEqual(self.study(config="intensity: {min_references_above_control: 3}\n").flag, "above control")
        enough = loo()
        self.reset()
        t = self.study(config="intensity: {min_references_above_control: 4}\n")
        self.assertEqual((t.flag, t.stability), ("candidate", "stable"))
        self.assertIn("only 3 reference image(s), 4 are asked for", t.reason)
        self.assertEqual(loo(), [f.replace("above control", "candidate") if f == "above control" else f for f in enough])

    def test_five_in_a_hundred_unlabelled_images_lie_above_the_limit(self):
        """The limit itself, 20,000 made-up studies for each number of references; the maximum beside it."""
        from lmproc.qc.intensity_flags import by_chance, prediction_limit, upper_bound
        rng = np.random.default_rng(391)
        for n in (2, 3, 5, 12):
            x = rng.lognormal(3, .3, (20_000, n + 1))
            self.assertAlmostEqual(np.mean([v[-1] > prediction_limit(v[:-1]) for v in x]), .05, delta=.006, msg=n)
            self.assertAlmostEqual(np.mean([v[-1] > upper_bound(v[:-1], "max") for v in x]), by_chance(n), delta=.012, msg=n)
        self.assertAlmostEqual(prediction_limit([1, 1, np.e ** 3]), float(np.exp(1 + 2.919986 * 3 ** .5 * (4 / 3) ** .5)), delta=.01)     # by hand: mean 1, SD 3 ** 0.5, t = 2.92
        self.assertIsNone(prediction_limit([5.]))
        self.assertIsNone(prediction_limit([5., 0., 3.]))

    def test_a_setting_that_is_no_number_is_refused(self):
        from lmproc.qc.config import ConfigError, load_config
        p = os.path.join(self.top, "x.yaml")
        for bad in ("0", "2", "3.5", "true", "many"):
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(f"intensity: {{min_references_above_control: {bad}}}\n")
            with self.assertRaises(ConfigError, msg=bad):
                load_config(p)


class TestLeaveOneOut(_Case):
    """Known issue 392. Of two references one is the brighter, whatever the images are. From three on the limit is made from the others (known issue 391)."""

    def test_the_share_follows_from_the_number_of_references(self):
        for n, spread in ((2, .01), (3, 1), (5, .3)):
            rng = np.random.default_rng(n)
            for k in range(n):
                self.s.add(f"R{k}", rng.poisson(np.stack([100 + DISC * 60 * rng.lognormal(0, spread), 100 + DISC * 60])))
            self.s.add("T", rng.poisson(np.stack([100 + DISC * 60, 100 + DISC * 60])), "A same date", [f"R{k}" for k in range(n)])
            self.s.flags()
            s = self.s.table("reference_leave_one_out_summary").set_index("subset")
            self.assertAlmostEqual(s.rate_c1["all groups"], 1 / 2 if n == 2 else 0)      # up to 1.4.2: 1 / n
            self.reset()

    def test_no_document_calls_it_specificity(self):
        top = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
        for name in ("lmproc/qc/averages_summary.py", "lmproc/qc/intensity_report.py", "lmproc/qc/intensity_flags.py", "docs/lmproc/qc/METHODS.md"):
            with open(os.path.join(top, name), encoding="utf-8") as fh:
                text = " ".join(fh.read().split())
            for word in ("Specificity check", "leave-one-out specificity", "empirical false-positive rate of the rule", "false-flag rate on tissue"):
                self.assertFalse(word in text, f"{name}: {word}")


if __name__ == "__main__":
    unittest.main()
