# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Places of EmProc where a small fault in the code was noticed by no test.

Purpose
    105 places of the modules that calculate something were chosen by chance, one small fault was put into each (a number one higher, a < that became
    a <=), and the tests of that module were run. Each test here is for a fault that none of them noticed, and it was seen to fail with that fault:
    * the segments of a record of a Dragonfly session can be one byte long, and one of no bytes is refused;
    * a list of objects that was cut says how many it left out;
    * twelve strokes at equal distances are a pattern of the specimen, and eleven are the scale that the microscope drew.
Inputs
    Bytes and pictures that are made here
How to run
    python -m unittest tests.emproc.test_small_faults -v      (repository root, env emproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import io
import re
import struct
import unittest

import numpy as np

from emproc.sem import databar
from emproc.vem import caifz


class Segments(unittest.TestCase):
    def test_segments_of_one_byte(self):
        parts = [b"a", b"bcd", b"e", b"fghij"]
        data = b"".join(struct.pack("<Q", len(p)) + p for p in parts)
        self.assertEqual(caifz._SegmentCursor(io.BytesIO(data), 0, len(data)).read(10), b"abcdefghij")
        cursor = caifz._SegmentCursor(io.BytesIO(data), 0, len(data))
        cursor.skip(4)
        self.assertEqual(cursor.read(6), b"efghij")

    def test_a_segment_of_no_bytes_or_behind_the_end(self):
        for n, there in ((0, 4), (5, 4)):
            data = struct.pack("<Q", n) + bytes(there)
            with self.subTest(n=n), self.assertRaisesRegex(ValueError, f"implausible segment length {n} at byte 0"):
                caifz._SegmentCursor(io.BytesIO(data), 0, len(data)).read(1)


class ShortenedLists(unittest.TestCase):
    def test_every_object_is_named_or_counted(self):
        for n in (1, 10, 11, 12, 30):
            objects = [dict(title=f"object {k:02d}", geom=caifz._NoGeometry(f"object {k:02d}: no box")) for k in range(n)]
            line, = [x for x in caifz.voxel_size_lines(objects) if "no voxel grid that can be used" in x]
            more = re.search(r"and (\d+) more", line)
            self.assertIn(f"{n} object(s)", line)
            self.assertEqual(len(re.findall(r"object \d\d: no box", line)) + (int(more[1]) if more else 0), n, line)


class Strokes(unittest.TestCase):
    def picture(self, strokes, first):
        """A dark picture of 960 x 1280 pixels with short strokes, 60 pixels apart, near its lower edge."""
        a = np.full((960, 1280), 60, np.uint8)
        for k in range(strokes):
            a[880:912, first + 60 * k:first + 60 * k + 3] = 255
        return a

    def test_eleven_strokes_are_a_scale_and_twelve_are_not(self):
        found = databar.tick_bar(self.picture(11, 560))
        self.assertIsNotNone(found)
        self.assertEqual(found[1], 560)
        for first in (500, 560):
            self.assertIsNone(databar.tick_bar(self.picture(12, first)), first)


if __name__ == "__main__":
    unittest.main()
