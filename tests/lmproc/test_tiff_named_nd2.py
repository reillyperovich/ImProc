# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
A TIFF file with the ending .nd2, as ImageJ makes one when it saves an image under the name that it had (known issue 440): it is decoded a second time with
tifffile. All files are made up here; the planes are read with Bio-Formats and compared with those that were written.

    python -m unittest discover -s tests/lmproc -p test_tiff_named_nd2.py

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import hashlib
import os
import struct
import sys
import tempfile
import unittest

import numpy as np
import tifffile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from lmproc import verify as V  # noqa: E402


def sha(a):
    return hashlib.sha256(np.ascontiguousarray(a).tobytes()).hexdigest()


class TiffNamedNd2(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path = os.path.join(t.name, "a.nd2")
        self.data = np.random.default_rng(1).integers(0, 60000, (2, 3, 2, 16, 24)).astype(np.uint16)           # T Z C Y X
        self.info = dict(series=0, size_t=2, size_z=3, size_c=2, size_y=16, size_x=24, rgb_channel_count=1, pixel_type="uint16")
        self.zct = [(z, c, t) for t in range(2) for z in range(3) for c in range(2)]
        self.right = [sha(self.data[t, z, c]) for z, c, t in self.zct]

    def write(self, data=None, **more):
        tifffile.imwrite(self.path, self.data if data is None else data, **{"imagej": True, "metadata": {"axes": "TZCYX"}, **more})

    def check(self, hashes=None, info=None, zct=None, **more):
        return V.second_decoder_check(self.path, ".nd2", {**self.info, **(info or {})}, self.zct if zct is None else zct, hashes or self.right, **more)

    def test_the_planes_are_compared(self):
        for more in ({}, {"compression": "zlib", "imagej": False, "metadata": None}, {"byteorder": "<", "rowsperstrip": 5}):
            self.write(**more)
            rec = self.check()
            self.assertEqual((rec["status"], rec["passed"], rec["planes"], rec["decoder"].split()[0]), ("identical", True, 12, "tifffile"), rec)
            wrong = [*self.right[:5], self.right[6], *self.right[6:]]
            rec = self.check(wrong)
            self.assertEqual((rec["status"], rec["n_mismatched"], rec["mismatched_planes"][0]["zct"]), ("MISMATCH", 1, [2, 1, 0]), rec)

    def test_a_colour_picture(self):
        colour = self.data[0, 0, 0, :, :, None].repeat(3, axis=2).astype(np.uint8)
        colour[..., 1] += 7
        colour[..., 2] += 9
        self.write(colour, imagej=False, metadata=None, photometric="rgb")
        info = dict(size_t=1, size_z=1, size_c=3, rgb_channel_count=3, pixel_type="uint8")
        self.assertEqual(self.check([sha(colour)], info, [(0, 0, 0)])["status"], "identical")
        self.assertEqual(self.check([sha(colour[..., ::-1])], info, [(0, 0, 0)])["status"], "MISMATCH")

    def test_what_cannot_be_paired_is_not_compared(self):
        self.write()
        for said, more in (("with 12 directories", dict(n_series=2)), ("12 directories", dict(zct=self.zct[:6], hashes=self.right[:6])),
                           ("ImageJ wrote", dict(info=dict(size_z=2, size_t=3))), ("24 x 16 pixels", dict(info=dict(size_x=16, size_y=24)))):
            rec = self.check(**more)
            self.assertEqual((rec["status"], rec["passed"]), ("not compared", None), rec)
            self.assertIn(said, rec["reason"])
        self.write(photometric="miniswhite", imagej=False, metadata=None)                    # Bio-Formats inverts such a picture, tifffile does not
        self.assertIn("photometric interpretation 0", self.check()["reason"])

    def test_a_file_that_was_cut_is_not_identical(self):
        self.write()
        with open(self.path, "rb") as fh:
            whole = fh.read()
        with tifffile.TiffFile(self.path) as t:
            tag = t.pages[4].tags["StripOffsets"]
            place = tag.offset + 8
        damaged = bytearray(whole)
        struct.pack_into(">I", damaged, place, len(whole) - 100)
        with open(self.path, "wb") as fh:
            fh.write(damaged)
        rec = self.check()
        self.assertEqual((rec["status"], rec["planes_unreadable"]), ("not compared", 1), rec)
        self.assertIn("Z 2 C 0 T 0", rec["warning"])

    def test_a_file_that_ends_between_two_directories(self):
        """Both readers end their list of planes at the last whole directory, so that fewer planes looked like a whole file."""
        from lmproc.second_decode import NotCompared, tiff_directories
        for big in (False, True):
            for order in "<>":
                self.write(imagej=False, metadata=None, bigtiff=big, byteorder=order)
                self.assertEqual((tiff_directories(self.path), self.check()["status"]), (12, "identical"))
                with tifffile.TiffFile(self.path) as t:
                    places = [p.offset for p in t.pages]
                    ends = [max(p.dataoffsets[0] + p.databytecounts[0], p.offset) for p in t.pages]
                with open(self.path, "rb") as fh:
                    whole = fh.read()
                for k in (3, 7, 11):
                    for cut in (places[k], places[k] + 5, max(ends[:k])):
                        with open(self.path, "wb") as fh:
                            fh.write(whole[:cut])
                        with self.assertRaises(NotCompared, msg=(big, order, k, cut)):
                            tiff_directories(self.path)
                        rec = self.check(self.right[:k], dict(size_t=1, size_c=1, size_z=k), [(z, 0, 0) for z in range(k)])
                        self.assertEqual(rec["status"], "not compared", rec)
                        self.assertIn("cut or damaged", rec["reason"])

    def test_bio_formats_opens_such_a_file_and_gives_the_same_planes(self):
        """The pairing by the number of the directory holds for Bio-Formats itself."""
        from lmproc.bf import Source
        self.write(self.data[:1, :, :], resolution=(5, 5))
        with Source(self.path) as src:
            self.assertEqual(src.series_count, 1)
            info = src.series_info(0)
            zct = [tuple(int(v) for v in src.reader.getZCTCoords(i)) for i in range(int(src.reader.getImageCount()))]
            hashes = [hashlib.sha256(np.ascontiguousarray(src.read_plane(0, i)).tobytes()).hexdigest() for i in range(len(zct))]
        self.assertEqual((info["size_z"], info["size_c"], info["size_t"]), (3, 2, 1))
        self.assertEqual(hashes, [sha(self.data[t, z, c]) for z, c, t in zct])
        self.assertEqual(V.second_decoder_check(self.path, ".nd2", info, zct, hashes, n_series=1)["status"], "identical")

    def test_the_pixel_size_is_compared(self):
        """X, Y and Z of an ImageJ TIFF are read a second time, and only micrometres are taken."""
        from lmproc.bf import Source
        from lmproc.nd2_pixel_size import nd2_pixel_sizes
        for unit in ("micron", "um", "\\u00B5m"):
            self.write(resolution=(4.0, 5.0), metadata={"axes": "TZCYX", "unit": unit, "spacing": 0.75})
            with Source(self.path) as src:
                info = src.series_info(0)
            size = nd2_pixel_sizes(self.path, [info])[0]
            self.assertEqual([size[f"{a}_um"] for a in "xyz"], [0.25, 0.2, 0.75], unit)
            check = V.check_pixel_size(info, size, ".nd2")
            self.assertEqual([check["axes"][a]["outcome"] for a in "xyz"], ["ok"] * 3, (unit, check))
            wrong = V.check_pixel_size({**info, "physical_size_z_um": 0.7}, size, ".nd2")
            self.assertEqual((wrong["outcome"], wrong["axes"]["z"]["outcome"]), ("mismatch", "mismatch"), wrong)
        for more in ({"metadata": {"axes": "TZCYX", "unit": "inch"}}, {"metadata": {"axes": "TZCYX"}}, {"imagej": False, "metadata": None}):
            self.write(resolution=(4.0, 5.0), **more)
            size = nd2_pixel_sizes(self.path, [self.info])[0]
            self.assertNotIn("x_um", size)
            self.assertIn("does not state its size in micrometres", size["not_checked"]["x"])


if __name__ == "__main__":
    unittest.main()
