# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_lifetimes_without_signal.py -- the quality of a lifetime from a decay that holds little or no signal (known issue 398).

Every photon is drawn by itself, not from the model that is fitted: 1.5 ns + normal(0, 0.08 ns) + exponential(3 ns), wrapped at 12.5 ns; the background is even.
How to run: python -m unittest discover -s tests/lmproc -p test_lifetimes_without_signal.py -v          (environment-lmproc.yml)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from lmproc import flim as F  # noqa: E402

PERIOD, BINS = 12.5, 129
STEP = PERIOD / BINS


def fits(background, signal, seeds, **more):
    fc = F.settings({"flim": {"fit": more}})["fit"]
    out = []
    for seed in seeds:
        r = np.random.default_rng([398, background, signal, seed])
        n = r.poisson(signal)
        t = np.concatenate([1.5 + r.normal(0, .08, n) + r.exponential(3, n), r.random(r.poisson(background)) * PERIOD]) % PERIOD
        y = np.histogram(t, BINS, (0, PERIOD))[0]
        out.append(F._validate(F.fit_decay(y, (np.arange(BINS) + .5) * STEP * 1e-9, STEP * 1e-9, PERIOD * 1e-9, 1, fc), fc))
    return out


class TestQuality(unittest.TestCase):
    def test_background_only(self):
        off = fits(200_000, 0, range(5), max_relative_se=None)
        self.assertGreaterEqual(sum(r["quality"] == "ok" for r in off), 2)                    # every other criterion is met; the others end at a bound (known issue 276)
        self.assertTrue(all(r["quality"] == "ok" or "end of the allowed range" in r["quality"] for r in off))
        for r in fits(200_000, 0, range(5)):
            self.assertRegex(r["quality"], "poor: .*error of the lifetime")

    def test_a_clear_signal_on_the_same_background_is_ok(self):
        for r in fits(200_000, 30_000, range(3)):
            self.assertEqual(r["quality"], "ok")
            self.assertAlmostEqual(r["headline_lifetime_ns"], 3, delta=.4)

    def test_the_limit(self):
        fc = F.settings({})["fit"]
        r = dict(n_photons=1e5, chi2_red=1.0, converged=True, headline_lifetime_ns=2.0)
        for se, quality in ((0.4, "ok"), (0.41, "poor: error of the lifetime 0.41 of 2 ns > 20 %"), (float("nan"), "poor: the error of the lifetime is not known"),
                            (float("inf"), "poor: the error of the lifetime is not known")):
            self.assertEqual(F.quality_flag({**r, "headline_lifetime_ns_se_sys": se}, fc), quality)
            self.assertEqual(F.quality_flag({**r, "headline_lifetime_ns_se_sys": se}, {**fc, "max_relative_se": None}), "ok")


if __name__ == "__main__":
    unittest.main()
