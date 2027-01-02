# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/qc/test_qc_small_faults.py -- lines of lmproc/qc in which a small fault changed no result of the quick tests before.

Purpose
    One test for each such line of intensity_flags, lifetime, consolidate and averages_build. Every right answer is worked out by hand in the
    test. Each test was seen to pass on the code as it is and to fail with the fault that its comment names.
Inputs
    None. The numbers are written here; the two tests of consolidate use the small made-up study of qc_synth.
Outputs
    None outside temporary folders.
How to run (repository root, environment-lmproc.yml; a few seconds)
    python -m unittest discover -s tests/lmproc/qc -p test_qc_small_faults.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import math
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
for _p in (str(HERE.parents[2]), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import test_tables_and_counts as tables  # noqa: E402
from lmproc.qc import averages_build, intensity_flags, lifetime, schema  # noqa: E402


class TestIntensityFlags(unittest.TestCase):
    def test_a_reference_with_a_saturated_other_channel_sets_no_ratio(self):
        # fault: ro["sat"] >= SAT_LIMIT -> ro["sat"] > 1
        # Ratios of the references 1, 2 and 3, of the image 2.5. The mean of a saturated channel is too low, so the 3 is too high by an unknown amount.
        # Without it the largest ratio is 2, and 2.5 / 2 = 1.25 is above it; with it 2.5 / 3 would not be.
        data = types.SimpleNamespace(pool_cache={}, hist=lambda *_: (np.array([10.0]), np.array([1000])))

        def seen(item, ratio, saturated=0.0):
            return dict(item_id=item, E=0, pop="all", masked=False, E_level="strict", exp_E=0.1, bg=0.0, mean=10.0,
                        others={1: dict(ratio=ratio, median_ratio=ratio, level="strict", exp=0.1, sat=saturated, channel=1)})
        limit = intensity_flags.SAT_LIMIT
        for saturated, used, fold, above in ((limit, ["R1", "R2"], 1.25, True), (limit / 2, ["R1", "R2", "R3"], 2.5 / 3, False)):
            with self.subTest(saturated=saturated):
                refs = [seen("R1", 1.0), seen("R2", 2.0), seen("R3", 3.0, saturated)]
                ev = intensity_flags.evaluate(data, seen("T", 2.5), refs, "counts", intensity_flags.PRIMARY, True)
                self.assertEqual(ev["pairs"][0]["ref_items"], used)
                self.assertAlmostEqual(ev["pairs"][0]["fold"], fold)
                self.assertEqual(ev["c3"], above)


class TestLifetime(unittest.TestCase):
    def test_the_limit_of_the_distance_is_where_p_is_five_percent(self):
        # fault: the factor (n + 1) / n is left out of d_crit
        # Five points with the mean (0, 0) and the covariance 0.5 * identity. F(2, 3) has the closed upper tail (1 + 2 F / 3) ** -1.5, so its 95 % point is
        # 1.5 * (0.05 ** (-2 / 3) - 1) = 9.5521, and d_crit ** 2 = 9.5521 * 2 * 4 / 3 * 6 / 5 = 30.567.
        cloud = np.array([(1, 0), (-1, 0), (0, 1), (0, -1), (0, 0)], float)
        right = math.sqrt(1.5 * (0.05 ** (-2 / 3) - 1) * 2 * 4 / 3 * 6 / 5)
        self.assertAlmostEqual(right, 5.5287, places=4)
        self.assertEqual(lifetime.ALPHA, 0.05)
        self.assertAlmostEqual(lifetime.hotelling_prediction(np.array([0.1, 0.2]), cloud)["d_crit"], right, places=9)
        at = lifetime.hotelling_prediction(np.array([right * math.sqrt(0.5), 0.0]), cloud)          # a point at this distance
        self.assertAlmostEqual(at["d"], right, places=9)
        self.assertAlmostEqual(at["p"], 0.05, places=9)

    def test_groups_of_different_size_are_weighted_by_their_own_size(self):
        # fault: (na - 1) * cov(a) -> (nb - 1) * cov(a)
        # Sums of squares: a (2, 0), b (2, 2); pooled covariance diag(4, 2) / 6. Difference of the means (-3, -4):
        # T2 = 3 * 5 / 8 * (9 * 6 / 4 + 16 * 6 / 2) = 115.3125.
        a = np.array([(-1, 0), (0, 0), (1, 0)], float)
        b = np.array([(0, 1), (0, -1), (1, 0), (-1, 0), (0, 0)], float) + (3, 4)
        for first, second in ((a, b), (b, a)):
            self.assertAlmostEqual(lifetime.permutation_test(first, second)["stat"], 115.3125, places=9)

    def test_a_minor_pulse_is_compared_with_the_same_configuration_only(self):
        # fault: if c == cfg and d != date and ok(v) -> if d != date and ok(v)
        key = ("P", "HyD", "500-550", "920 nm", "20x")
        rows = pd.DataFrame(dict(tau=[1.0] * lifetime.MIN_N_BASELINE))
        same, other = ("same configuration", rows), ("other configuration", rows)

        def found(sub):
            entry = dict(sub=sub, subr={}, date={}, pooled=None, pooled_allowed=False, date_cfg_agree={}, one_cfg=set())
            return lifetime.choose_baselines({key: entry}, *key, "d1", "920@5%", minor=True)
        groups, why = found({("d2", "920@5%"): same, ("d2", "920@9%"): other})
        self.assertEqual([g[0] for g in groups], ["same configuration"])
        self.assertEqual(why, "other date, identical excitation configuration")
        groups, why = found({("d2", "920@9%"): other})
        self.assertEqual(groups, [])
        self.assertIn("minor pulse", why)

    def test_the_limits_of_the_mixing_line_have_two_sides(self):
        # fault: t.ppf(1 - ALPHA / 2, n - 1) -> t.ppf(1 - ALPHA, n - 1)
        # Three references: t with 2 degrees of freedom has the closed form 0.95 * sqrt(2 / (1 - 0.95 ** 2)) = 4.30265, and times sqrt(1 + 1 / 3) the limit
        # is 4.9683 SD. The SD is 0.01 here: a residual of 0.040 is small, one of 0.060 is not.
        right = 0.95 * math.sqrt(2 / (1 - 0.95 ** 2)) * math.sqrt(4 / 3)
        self.assertAlmostEqual(right, 4.9683, places=4)
        for residual, small in ((0.040, True), (0.060, False)):
            u = lifetime.unmix_two_component((0.5, residual), (0, 0), (1, 0), np.diag([1e-4, 1e-4]), 3)
            self.assertAlmostEqual(u["threshold_sd"], right, places=9)
            self.assertAlmostEqual(u["residual_in_baseline_sd"], residual / 0.01, places=9)
            self.assertEqual(u["residual_small"], small)


class TestConsolidate(tables.Base):
    def test_an_image_with_an_intensity_flag_only_has_evidence(self):
        # fault: "intensity only" is left out of the sum n_any_evidence
        self.cell(tables.V1, "IT-04", "visual_score", "N")
        self.cell("visual_review/visual_review_round2_unblinded.csv", "IT-04", "visual_score", "N")
        self.steps("intensity-flags", "intensity-report", "consolidate")
        t = self.table("treatment_flags.csv").set_index("item_id").loc["IT-04"]
        self.assertEqual(t.evidence_summary_posthoc, "intensity flag only (not supported by eye)")
        by_date = self.table("treatment_flags_summary_by_date.csv")
        self.assertEqual((by_date["intensity only"].sum(), by_date["intensity+visual"].sum(), by_date["visual only"].sum()), (1, 0, 0))
        self.assertEqual(by_date.n_any_evidence.sum(), 1)

    def test_one_reference_of_three_with_another_laser_line(self):
        # fault: np.mean([o == me for o in oth]) -> np.max(...)
        self.cell(schema.T03, "IT-02", "excitation", '[{"nm": 640.0, "pct": 5.0}]')
        self.steps("intensity-flags", "intensity-report", "consolidate")
        t = self.table("treatment_flags.csv").set_index("item_id").loc["IT-04"]
        self.assertEqual(t.control_items_used, "IT-01;IT-02;IT-03")
        self.assertAlmostEqual(t.reference_excitation_match_fraction, 2 / 3)
        self.assertEqual(t.reference_excitation_match, "some references share the excitation lines")


class TestAverages(unittest.TestCase):
    def setUp(self):
        met = pd.DataFrame([dict(item_id="A", channel="0", em_class="green", name="g", population="mip", exposure_s=0.5, background_population=100.0,
                                 mask_popbg_mean=40.0, mask_bgsub_mean=60.0)])
        p = mock.patch.object(averages_build, "D", types.SimpleNamespace(met=met))
        p.start()
        self.addCleanup(p.stop)

    def test_the_pixels_above_a_value_do_not_include_those_at_it(self):
        # fault: np.searchsorted(v, grid, side="right") -> side="left"
        # 90 pixels are 10 above the background, 8 are 20 and 2 are 30 above it: 10 % are above 10, 2 % above 20, none above 30.
        with tempfile.TemporaryDirectory() as qc:
            os.makedirs(os.path.join(qc, "intensity", "_cache"))
            np.savez(os.path.join(qc, "intensity", "_cache", "A.npz"), c0_mip_v=np.array([130, 110, 120]), c0_mip_n=np.array([2, 90, 8]))
            with mock.patch.object(averages_build, "QC", qc, create=True):
                np.testing.assert_allclose(averages_build.ccdf("A", "0", "mip", np.array([5, 10, 15, 20, 30, 40])), [1, .10, .10, .02, 0, 0], atol=1e-12)

    def test_the_signal_per_second_uses_the_background_of_the_same_voxels(self):
        # fault: r.mask_popbg_mean / exposure(...) -> r.mask_bgsub_mean / exposure(...)
        # 40 above the background of the same voxels in 0.5 s: 80 per second. (60 is above that of the projection.)
        self.assertEqual(averages_build.exp_signal("A", True, channel="0"), (80.0, "0", "mip"))
        self.assertEqual(averages_build.exp_signal("A", False, channel="0"), (40.0, "0", "mip"))


if __name__ == "__main__":
    unittest.main()
