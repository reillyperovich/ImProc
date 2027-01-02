# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/qc/test_flag_criteria.py -- the three criteria of intensity-flags one by one, on numbers small enough to count by hand.

Purpose
    docs/lmproc/qc/METHODS.md, section 3: "above control" = c1 and c2 and c3. In a whole study an image that meets one of the first two mostly meets
    the other, too, so a flag that asks for one of them only would not be seen there. Here each criterion is met alone.
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc/qc -p test_flag_criteria.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import sys
import types
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from lmproc.qc import intensity_flags as fl  # noqa: E402

# {image: {grey value: pixels}}, 1,000 pixels each, background 0. Of the 3,000 pixels of the references sorted by value, the one at 99.9 % is number 2,997:
# 2,970 of 10, 17 of 50, 10 of 60: 60. Above it are 0, 0 and 3 of 1,000. The one at 99 %, number 2,970, is 10. Means: 10.4, 10.5 and 10.55.
REFERENCES = {"R1": {10: 990, 50: 10}, "R2": {10: 990, 60: 10}, "R3": {10: 990, 50: 7, 100: 3}}
BOTH, MEAN, PIXELS, SHARE, WITHIN, NONE = {20: 990, 200: 10}, {20: 1000}, {9: 996, 100: 4}, {20: 997, 100: 3}, {10: 990, 55: 10}, {9: 1000}
RATIOS = {"R1": (1.0, 0.5), "R2": (2.0, 0.5), "R3": (3.0, 0.5)}           # to the first and to the second other channel


def evidence(pixels, ratios):
    """The evidence for an image with these pixels, against the three references with the same settings."""
    images = {**REFERENCES, "T": pixels}
    data = types.SimpleNamespace(pool_cache={}, hist=lambda item, *_: (np.array(list(images[item]), float), np.array(list(images[item].values()))))

    def seen(item, ratios):
        return dict(item_id=item, E=0, pop="all", masked=False, E_level="strict", exp_E=0.1, bg=0.0, mean=sum(v * n for v, n in images[item].items()) / 1000,
                    others={k: dict(ratio=r, median_ratio=r, level="strict", exp=0.1, sat=0.0, channel=k) for k, r in enumerate(ratios, 1)})
    return fl.evaluate(data, seen("T", ratios), [seen(r, RATIOS[r]) for r in REFERENCES], "counts", fl.PRIMARY, True)


class TestCriteria(unittest.TestCase):
    ABOVE = (3.5, 0.6)

    def test_mean_and_bright_pixels(self):
        """c1: the mean is above the 95 % limit of the references (10.744: ln of 10.4, 10.5, 10.55 has the mean 2.34977 and the SD 0.007294; t = 2.92); c2: more pixels above 60 than in every reference (0.003)."""
        for pixels, mean, share, c1, c2, flag in ((BOTH, 21.8, .01, True, True, "above control"), (MEAN, 20, 0, True, False, "candidate"),
                                                  (PIXELS, 9.364, .004, False, True, "candidate"), (SHARE, 20.24, .003, True, False, "candidate"),
                                                  (WITHIN, 10.45, 0, False, False, "candidate"), (NONE, 9, 0, False, False, "candidate")):
            with self.subTest(pixels=pixels):
                ev = evidence(pixels, self.ABOVE)
                self.assertEqual((ev["pixel_threshold"], ev["ctrl_max_frac"], ev["ctrl_means_max"]), (60, .003, 10.55))
                self.assertAlmostEqual(ev["c1_bound"], 10.744, places=3)
                self.assertAlmostEqual(ev["signal"], mean)
                self.assertAlmostEqual(ev["frac_above"], share)
                self.assertEqual((ev["c1"], ev["c2"], ev["abs_ok"], ev["c3"]), (c1, c2, c1 and c2, True))
                self.assertEqual(fl.decide(ev, "above control")[0], flag)

    def test_ratio_to_every_other_channel(self):
        """c3: the ratio to each other channel is above the largest one of the references (3 and 0.5), not only above their mean (2) or for one channel."""
        for ratios, folds, c3 in (((3.5, .6), (3.5 / 3, 1.2), True), ((2.5, .6), (2.5 / 3, 1.2), False), ((3.5, .4), (3.5 / 3, .8), False), ((3, .6), (1, 1.2), False)):
            with self.subTest(ratios=ratios):
                ev = evidence(BOTH, ratios)
                np.testing.assert_allclose([p["fold"] for p in ev["pairs"]], folds)
                self.assertEqual(ev["c3"], c3)
                self.assertEqual(fl.decide(ev, "above control")[0], "above control" if c3 else "not above control")


if __name__ == "__main__":
    unittest.main()
