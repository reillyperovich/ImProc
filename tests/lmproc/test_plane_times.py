# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""lmproc/plane_times.py: the time between two time points. For .oif and .oib see also the tests with Bio-Formats in test_oif_pixel_size.py.

Run:     PYTHONPATH=<ImProc> python -m unittest test_plane_times     (in this folder, lmproc environment)
Credit:  Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import shutil
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lmproc import bf                                                              # noqa: E402
from lmproc.plane_times import interval, seconds                                   # noqa: E402
from test_lsm_pixel_size import settings, write_lsm                                # noqa: E402


class Interval(unittest.TestCase):
    def test_equal_intervals(self):
        self.assertEqual(interval([0.0, 0.13024, 0.26048, 0.39072])[0], 0.13024)
        self.assertEqual(interval([5.0, 7.0])[0], 2.0)
        self.assertEqual(interval([0.0, 10.0, 20.5, 30.0])[0], 10.0)                              # within a tenth

    def test_none(self):
        for times, why in (([], "one time point"), ([0.0], "one time point"), ([None, 1.0], "no times"), ([0.0, 0.0, 0.0], "not at equal"),
                           ([0.0, 1.0, 5.0], "not at equal"), ([0.0, 1.2, 2.0], "not at equal"), ([3.0, 2.0, 1.0], "not at equal")):
            got = interval(times)
            self.assertIsNone(got[0])
            self.assertIn(why, got[1])


class Lsm(unittest.TestCase):
    """Small .lsm files whose settings hold a time between two stacks, read with Bio-Formats."""
    @classmethod
    def setUpClass(cls):
        bf.start_jvm("2g")

    def read(self, setting, **kw):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        track = (struct.pack("<III", 0x20000000, 0, 0) + struct.pack("<III", 0x40000000, 0, 0) + struct.pack("<IIIi", 0x40000006, 4, 4, 1)
                 + struct.pack("<IIId", 0x4000000B, 5, 8, setting) + struct.pack("<III", 0xFFFFFFFF, 0, 0) * 2)
        with bf.Source(write_lsm(os.path.join(tmp, "a.lsm"), info=settings((0.1, 0.1, 1.0), more=track), **kw)) as src:
            self.assertEqual(src.series_info(0)["size_t"], kw.get("t", 1))
            return (src.pixel_facts(0)["time_increment_s"], src.times_corrected.get(0, {}),
                    [seconds(src.meta.getPlaneDeltaT(0, p)) for p in range(src.meta.getPlaneCount(0))])

    def test_the_time_that_passed_and_not_the_one_that_was_set(self):
        got = self.read(20.0, t=4, scan=3, stamps=[100.0, 120.8, 141.7, 162.4])
        self.assertEqual(got[0], 20.8)
        self.assertIn("20 s -> 20.8 s", got[1]["Pixels.TimeIncrement(corrected)"])
        self.assertEqual(self.read(0.0, t=3, scan=3, stamps=[0.0, 2.0, 4.0])[0], 2.0)               # set: as fast as possible
        self.assertEqual(self.read(2.0, t=3, scan=3, stamps=[0.0, 2.0, 4.0])[:2], (2.0, {}))        # the same: nothing is changed

    def test_none(self):
        got = self.read(1.0)
        self.assertIsNone(got[0])
        self.assertIn("1 s: the image has one time point", got[1]["Pixels.TimeIncrement(removed)"])
        for stamps, why in ((None, "the planes have no times"), ([0.0, 2.0], "the planes have no times"), ([0.0, 2.0, 60.0], "not at equal intervals")):
            got = self.read(2.0, t=3, scan=3, stamps=stamps)                       # no times, one too few, and a pause
            self.assertIsNone(got[0])
            self.assertIn(why, got[1]["Pixels.TimeIncrement(removed)"])


if __name__ == "__main__":
    unittest.main()
