# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of the grey-value counts of `analyse`, which are made in parts (known issue 272).

Purpose
    np.bincount on a whole plane makes a copy of 8 bytes per value. For a photo of 32,534 x 36,252 pixels in colour the system ended the run without a
    message. These tests show that counting in parts
      * gives the counts of np.bincount for every integer type of up to 16 bits, signed ones too, for each length around the size of a part, for an empty array
        and for one that does not lie in one piece in memory;
      * leaves the statistics of Hist and the threshold of otsu_threshold as they were;
      * needs less additional memory than the values themselves.
Inputs
    none: random numbers.
How to run
    python -m unittest discover -s tests/lmproc -p test_counts_in_parts.py -v    (repository root, environment lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import sys
import tracemalloc
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from lmproc import analysis as an  # noqa: E402

PCTS = (0, 1, 50, 99.8, 100)


class CountsInParts(unittest.TestCase):
    def arrays(self):
        rng = np.random.default_rng(272)
        for dtype in (np.uint8, np.int8, np.uint16, np.int16):
            i = np.iinfo(dtype)
            for n in (0, 1, 99, 100, 101, 1000, 1234):
                for lo, hi in ((i.min, i.max), (max(i.min, -3), 9)):
                    yield rng.integers(lo, hi, n, dtype, endpoint=True)
            yield rng.integers(i.min, i.max, (30, 40, 3), dtype)[..., 1]             # one colour of a photo: not in one piece

    def test_the_counts_are_those_of_bincount(self):
        with mock.patch.object(an, "COUNT_AT_ONCE", 100):
            for a in self.arrays():
                for lowest in {int(np.iinfo(a.dtype).min), int(a.min()) if a.size else 0}:
                    want = np.bincount(a.ravel().astype(np.int64) - lowest)
                    np.testing.assert_array_equal(an.count_values(a, lowest), want)

    def test_statistics_and_threshold_do_not_depend_on_the_parts(self):
        def results(a):
            h = an.Hist(a.dtype)
            h.add(a)
            h.add(a[: len(a) // 3])
            return h.stats(PCTS), an.otsu_threshold(a)
        for a in self.arrays():
            if a.size:
                whole = results(a)
                with mock.patch.object(an, "COUNT_AT_ONCE", 100):
                    self.assertEqual(results(a), whole)

    def test_the_additional_memory_does_not_grow_with_the_image(self):
        a = np.zeros(40_000_000, np.uint8)
        with mock.patch.object(an, "COUNT_AT_ONCE", 1 << 20):
            tracemalloc.start()
            try:
                an.Hist(a.dtype).add(a)
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
        self.assertLess(peak, a.nbytes)                                             # 320 MB up to 1.4.1


if __name__ == "__main__":
    unittest.main()
