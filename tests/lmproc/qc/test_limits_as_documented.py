# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/qc/test_limits_as_documented.py -- what METHODS.md, INTENSITY_METHODS.md and UPGRADING.md (entries 270 to 273) say about few references, tried.

What is tested (made-up numbers and images; no microscope file, no network, no Java)
    TestSharesOfTheLimit    how often an unlabelled image lies above the 95 % limit of c1: log-normal images, a bright or a scattered one in ten, the studies with
                            many such images, references of one specimen; from how many references on the limit can lie below the brightest one
    TestWholeRule           images without label through the program: "above control" in at most 1 of 20, "candidate" in about 1 of n + 1
    TestReferencesWithoutSignal  no limit can be computed: the maximum, and "candidate" at most
    TestLeaveOneOut         each reference against the others is judged with the number of references of the group
    TestPooling             how often two small groups that differ by twice their spread are taken as equal (lmproc.qc.lifetime)
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc/qc -p test_limits_as_documented.py -v          (about a minute)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import sys
import unittest

import numpy as np
from scipy import stats

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.abspath(os.path.join(HERE, "..", "..", ".."))]
import test_flags_against_chance as chance  # noqa: E402
from lmproc.qc import intensity_flags as flags  # noqa: E402
from lmproc.qc import lifetime  # noqa: E402

DISC = chance.DISC


def limits(x):
    """The 95 % prediction limit of every row, from the formula in the documents; the first rows are compared with the program."""
    y, n = np.log(x), x.shape[1]
    out = np.exp(y.mean(1) + stats.t.ppf(.95, n - 1) * y.std(1, ddof=1) * np.sqrt(1 + 1 / n))
    for row, want in zip(x[:20], out):
        assert np.isclose(flags.prediction_limit(list(row)), want, rtol=1e-9), (row, want)
    return out


class TestSharesOfTheLimit(unittest.TestCase):
    N = 100_000

    def setUp(self):
        self.rng = np.random.default_rng(271)

    def images(self, n, outlier=None):
        y = self.rng.normal(0, .3, (self.N, n))
        odd = self.rng.random((self.N, n)) < .1
        return np.exp(np.where(odd, 3 * y, y) if outlier == "scattered" else np.where(odd, y + np.log(3), y) if outlier == "bright" else y)

    def share(self, n, outlier=None):
        return 100 * np.mean(self.images(1, outlier)[:, 0] > limits(self.images(n, outlier)))

    def test_log_normal_images_and_one_odd_image_in_ten(self):
        for n in (3, 5, 9):
            with self.subTest(n=n):
                self.assertAlmostEqual(self.share(n), 5, delta=.3)
                self.assertTrue(4.9 < self.share(n, "scattered") < 6.3)                # "5 to 6 %"
                self.assertAlmostEqual(self.share(n, "bright"), 8.3, delta=.5)         # "8 %"

    def test_within_one_study_the_share_is_uneven(self):
        """The images of one study share their references: 5 % is the mean, and 1 study in 12 with 3 references has more than 20 %."""
        of_study = stats.norm.sf(np.log(limits(self.images(3))) / .3)
        self.assertAlmostEqual(100 * of_study.mean(), 5, delta=.3)
        self.assertAlmostEqual(np.mean(of_study > .2), 1 / 12, delta=.006)

    def test_references_of_one_specimen_and_an_image_of_another(self):
        """Specimens that differ as much as the images of one: 10 to 16 %, and more references do not help."""
        found = []
        for n in (3, 10, 20):
            one = np.exp(self.rng.normal(0, .3, (self.N, 1)) + self.rng.normal(0, .3, (self.N, n)))
            other = np.exp(self.rng.normal(0, .3, self.N) + self.rng.normal(0, .3, self.N))
            found.append(100 * np.mean(other > limits(one)))
        self.assertTrue(9.5 < found[0] < found[1] < found[2] < 17, found)
        self.assertAlmostEqual(found[2], 100 * stats.norm.sf(1.645 / 3 ** .5), delta=1.5)             # with very many references: three spreads in place of one

    def test_from_seven_references_on_the_limit_can_lie_below_the_brightest(self):
        for n in range(3, 12):                                    # the farthest that one of n values can lie from their mean is (n - 1) / sqrt(n) SD
            self.assertEqual((n - 1) / n ** .5 > stats.t.ppf(.95, n - 1) * (1 + 1 / n) ** .5, n >= 7, n)
        x = self.images(20)
        self.assertAlmostEqual(np.mean(limits(x) < x.max(1)), .6, delta=.03)           # "6 of 10 studies with 20 references"

    def test_times_their_mean_for_a_spread_of_30_percent(self):
        for n, times in ((3, 2.8), (5, 2.0)):
            self.assertAlmostEqual(np.exp(stats.t.ppf(.95, n - 1) * .3 * (1 + 1 / n) ** .5), times, delta=.1)


class TestWholeRule(chance._Case):
    def test_images_without_label(self):
        """20 studies of 20 images for 3 references and for 5: both channels vary by 30 %, each for itself."""
        rng = np.random.default_rng(7)
        found = {}
        for n, studies in ((3, 20), (5, 20)):
            for k in range(studies):
                image = lambda: rng.poisson(np.stack([100 + DISC * 200 * rng.lognormal(0, .3), 100 + DISC * 200 * rng.lognormal(0, .3)]))
                for j in range(n):
                    self.s.add(f"R{k}_{j}", image())
                for j in range(20):
                    self.s.add(f"T{k}_{j}", image(), "A same date", [f"R{k}_{i}" for i in range(n)])
            f = self.s.flags()
            found[n] = f[f.item_role == "treated"].flag.value_counts(normalize=True)
            self.reset()
        for n, candidates in ((3, .20), (5, .10)):
            with self.subTest(n=n):
                self.assertLess(found[n]["above control"], .05)
                self.assertAlmostEqual(found[n]["candidate"], candidates, delta=.08)
        self.assertLess(found[5]["candidate"], found[3]["candidate"])


class TestReferencesWithoutSignal(chance._Case):
    def test_no_limit_from_a_reference_without_signal(self):
        """Three references, one of which is not above its background: no logarithm. The image is compared with the maximum, which 1 of 4 unlabelled images exceeds."""
        rng = np.random.default_rng(5)
        for k, level in enumerate((40, 45, 0)):
            image = rng.poisson(np.stack([100 + DISC * level, 100 + DISC * 60]))
            if not level:
                image[0] = 100                                                          # as its background everywhere
            self.s.add(f"R{k}", image)
        self.s.add("T", rng.poisson(np.stack([100 + DISC * 400, 100 + DISC * 60])), "A same date", ["R0", "R1", "R2"])
        t = self.s.flags().loc["T"]
        self.assertEqual((t.n_control, t.c1_limit_kind, t.c1_probability_by_chance, t.flag), (3, "control maximum", .25, "candidate"))
        self.assertIn("no prediction limit can be computed", t.reason)


class TestLeaveOneOut(chance._Case):
    def test_the_number_of_references_is_that_of_the_group(self):
        """Of three references one is ten times as bright: it is above the limit of the other two, and three are enough for the flag."""
        rng = np.random.default_rng(6)
        for k, level in enumerate((40, 41, 2000)):
            self.s.add(f"R{k}", rng.poisson(np.stack([100 + DISC * level, 100 + DISC * 60])))
        self.s.add("T", rng.poisson(np.stack([100 + DISC * 40, 100 + DISC * 60])), "A same date", ["R0", "R1", "R2"])
        for asked, flag in ((3, "above control"), (4, "candidate")):
            with self.subTest(asked=asked):
                self.s.flags(f"intensity: {{min_references_above_control: {asked}}}\n")
                loo = self.s.table("reference_leave_one_out")
                self.assertEqual(loo[loo.reference_item == "R2"].loo_flag.tolist(), [flag])


class TestPooling(unittest.TestCase):
    def test_how_often_a_difference_of_twice_the_spread_is_not_found(self):
        """The lifetimes alone (tools/pooling_rule_power.py looks at the phasor, too, which finds a few more)."""
        rng = np.random.default_rng(270)
        for na, nb, runs, low, high in ((3, 3, 20, 1, 1), (3, 4, 400, .55, .72), (5, 5, 200, .13, .31)):
            with self.subTest(na=na, nb=nb):
                missed = [lifetime.permutation_test(rng.normal(2, .05, na), rng.normal(2.1, .05, nb))["p"] >= .05 for _ in range(runs)]
                self.assertTrue(low <= np.mean(missed) <= high, np.mean(missed))


if __name__ == "__main__":
    unittest.main()
