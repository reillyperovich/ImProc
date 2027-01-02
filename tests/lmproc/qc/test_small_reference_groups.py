# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/qc/test_small_reference_groups.py -- groups of references that are too small for the pooling test (known issue 338).

flim-flags pools two groups of references when a permutation test finds no difference. With three and three the smallest possible p
is 0.1, so up to 1.4.2 they were always pooled and called "agree", however far apart they were.

What is tested (made-up lifetimes on the self-made archive of qc_synth.py; no microscope file, no network, no Java)
    TestSmallestP        smallest_p is what the test gives for groups as far apart as can be
    TestThreeAndThree    two settings of one day and two days, 1.0 and 3.0 ns: not pooled, with the reason; the flag
    TestFourAndFour      groups that the test can judge are treated as before
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc/qc -p test_small_reference_groups.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
for _p in (str(HERE.parents[2]), str(HERE.parent), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import test_published_promises_studies as studies  # noqa: E402
from lmproc.qc import lifetime  # noqa: E402

TABLE = "flim_baseline_pooling_tests.csv"


class TestSmallestP(unittest.TestCase):
    def test_against_the_test_itself(self):
        for na in range(2, 7):
            for nb in range(2, 7):
                with self.subTest(na=na, nb=nb):
                    far = np.r_[np.arange(na) * 1e-3, 1e3 + np.arange(nb) ** 1.5 * 1e-3]
                    self.assertAlmostEqual(lifetime.smallest_p(na, nb), lifetime.permutation_test(far[:na], far[na:])["p"], places=12)

    def test_sizes_that_cannot_be_told_apart(self):
        few = {(a, b) for a in range(3, 9) for b in range(a, 9) if lifetime.smallest_p(a, b) >= 0.05}
        self.assertEqual(few, {(3, 3)})
        with mock.patch.object(lifetime, "PERM_MAX_EXACT", 10):                      # drawn at random: 20000 draws and the one at hand
            self.assertAlmostEqual(lifetime.smallest_p(3, 3), 1 / 20001)


class Groups(studies.Lifetimes):
    def groups(self, n, second, tau=2.0, days=None):
        """n references about 1.0 ns and n about `second`, of two laser powers or two days, and a treated image with a third."""
        self.study({**self.references([f"A-{k}" for k in range(n)], 1.0), **self.references([f"B-{k}" for k in range(n)], second, power=5.0 if days else 9.0),
                    "F-40": dict(tau=tau, power=40.0)})
        if days:
            for name in (studies.T03, studies.T04):
                path = os.path.join(self.qc, name)
                t = pd.read_csv(path)
                t.assign(acq_date=[days[str(i)[0]] for i in t.item_id]).to_csv(path, index=False)
        self.flim("all")
        tests = studies.read(self.out, TABLE)
        return tests[tests.layer == "pulse-resolved"].iloc[0], self.shift().loc["F-40"], studies.read(self.out, "flim_flags.csv").set_index("item_id").loc["F-40"]


class TestThreeAndThree(Groups):
    def test_two_settings_of_one_day(self):
        test, shift, flag = self.groups(3, 3.0)
        self.assertEqual((test.n_a, test.n_b, bool(test.testable), bool(test.agree_at_alpha)), (3, 3, False, False))
        self.assertEqual(test.conclusion, "not testable (with 3 and 3 references p cannot be below 0.1, and the limit is 0.05): not pooled")
        self.assertNotEqual(shift.status, "compared")                               # no other day has a baseline either
        self.assertEqual(flag.flim_flag, lifetime.FLAG_NOT_ASSESSABLE)

    def test_two_days(self):
        """Each day is a baseline of its own, and the value is shifted when it lies outside both."""
        test, shift, flag = self.groups(3, 3.0, days=dict(A="2000-01-01", B="2000-01-02", F="2000-01-03"))
        self.assertFalse(test.agree_at_alpha)
        self.assertEqual(shift.baseline_n.tolist(), [3, 3])                       # one row for each day, not one row of six references
        self.assertTrue(shift.baseline_match.str.contains("date-specific baselines disagree or are untested").all())
        self.assertTrue(shift.phasor_outside_95.all())
        self.assertNotEqual(flag.flim_flag, lifetime.FLAG_NOT_ASSESSABLE)
        self.assertNotIn("not distinguishable", flag.flim_flag)


class TestFourAndFour(Groups):
    def test_as_before(self):
        for second, agree in ((1.003, True), (3.0, False)):
            with self.subTest(second=second):
                test, _, _ = self.groups(4, second)
                self.assertEqual((bool(test.testable), bool(test.agree_at_alpha)), (True, agree))
                self.assertIn("pooling allowed" if agree else "DISAGREE", test.conclusion)


if __name__ == "__main__":
    unittest.main()
