# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_colour_camera.py -- the PNG of a colour-camera image (known issue 138; since 1.4.1).

What is tested (offline, no Java: projection, conversion record and saved metadata are written here)
    * 8 bits per sample: the PNG holds the values as they are, range 0 to 255;
    * 12, 14 and 16 bits: 0 to 2^bits - 1 is drawn as 0 to 255, one scale for red, green and blue; nothing is cut; the range is in
      display_ranges.csv with its source; the bits are those that the file states, those of the OME-XML, or, when neither
      says less than the storage type, the fewest that hold the image;
    * floating-point samples; a NaN; a time series has one range for both of its PNGs;
    * render.label_display_range works for such an image.
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc -p test_colour_camera.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)

from PIL import Image  # noqa: E402

from lmproc import render as rd  # noqa: E402
from lmproc.convert import PROJECTION_VALUES  # noqa: E402
from test_display_groups import FOLDER, render_cfg  # noqa: E402

Y, X = np.mgrid[0:48, 0:96]
GRADIENT = np.stack([X / 95, Y / 47, (X + Y) / 142], -1)                  # 0 to 1 in each colour


class TestColourCamera(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="lmproc_colour_")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.meta = os.path.join(self.root, FOLDER, "meta")
        os.makedirs(self.meta)

    def draw(self, img, kind, ext=".czi", stated=None, ome_bits=None, tmax=None, **render):
        """PNGs of a colour image as {variant: (pixels, row of display_ranges.csv, text)}."""
        d = {"t0": img[None].astype(np.float32), "bin": np.int32(1)}
        if tmax is not None:
            d["tmax"] = tmax[None].astype(np.float32)
        pm = {"channels": [dict(index=0, name="RGB", role="RGB", colour=None)], "bin": 1, "size_t": 1 if tmax is None else 2,
              "size_z": 1, "physical_size_x_um": 0.5, "physical_size_y_um": 0.5}
        np.savez(os.path.join(self.meta, "a.proj.npz"), **d, meta=np.bytes_(json.dumps(pm)))
        facts = {"significant_bits": {"expected": ome_bits, "read_back": ome_bits, "same": True}}
        for name, value in (("conversion", {"status": "ok", "source": "a" + ext, "source_series": 0, "series_info": {"pixel_type": kind},
                                            "projection": {"values": PROJECTION_VALUES},
                                            "verification": {"checks": {"pixel_facts": facts}}}),
                            ("original_metadata", {"global": {"Information|Image|ComponentBitCount": str(stated)} if stated else {},
                                                   "series": {}})):
            with open(os.path.join(self.meta, f"a.{name}.json"), "w", encoding="utf8") as fh:
                json.dump(value, fh)
        row = dict(series=0, out_base="a", out_folder=FOLDER, path="a" + ext, name="a", action="convert", construct="",
                   out_tif=os.path.join(self.root, FOLDER, "tif", "a.ome.tif"),
                   out_png_dir=os.path.join(self.root, FOLDER, "png"), enrich=float("nan"))
        out = {}
        for r in rd.render_series(row, render_cfg(**render), {"lmproc": "test"})[0]:
            with Image.open(r["png"]) as im:
                out[r["variant"]] = (np.asarray(im.convert("RGB")).astype(int), r, dict(im.text))
        return out

    def test_eight_bits_as_they_are(self):
        a = np.round(GRADIENT * 255)
        got, row, _ = self.draw(a, "uint8")["rgb"]
        np.testing.assert_array_equal(got, a)
        self.assertEqual((row["lo"], row["hi"], row["range_source"]), (0, 255, "native values (colour camera)"))

    def test_more_bits_are_not_cut(self):
        for what, top, hi, kw in (("stated by the .czi, 16 in the OME-XML", 14250, 16383, dict(stated=14, ome_bits=16)),
                                  ("stated, a dark image", 900, 16383, dict(stated=14)),
                                  ("16 bits stated, a dark image", 900, 65535, dict(stated=16)),
                                  ("in the OME-XML", 3000, 4095, dict(ome_bits=12, ext=".oir")),
                                  ("not stated", 3000, 4095, dict(ome_bits=16, ext=".oir")),
                                  ("not stated, all 16", 60000, 65535, dict(ext=".oir")),
                                  ("stated 12, the image holds more", 5000, 16383, dict(stated=12)),
                                  ("16 bits that hold 8", 200, 255, {})):
            with self.subTest(what=what):
                a = np.round(GRADIENT * top)
                got, row, _ = self.draw(a, "uint16", **kw)["rgb"]
                self.assertEqual((row["lo"], row["hi"], row["own_hi"], row["saturated_fraction"]), (0, hi, hi, 0.0))
                self.assertLessEqual(abs(got - a * 255 / hi).max(), 0.51)
                self.assertEqual(row["range_source"], "native values (colour camera)" if hi == 255 else
                                 f"full range of {hi.bit_length()} bits (colour camera)")

    def test_signed_samples(self):
        """Known issue 335: a signed sample of 16 bits ends at 32,767; with a range to 65,535 the picture had half of its brightness."""
        for kind, top, hi in (("int16", 32000, 32767), ("int16", 16384, 32767), ("int16", 16000, 16383), ("int16", 3000, 4095), ("int8", 100, 127)):
            with self.subTest(kind=kind, top=top):
                a = np.round(GRADIENT * top)
                got, row, _ = self.draw(a, kind)["rgb"]
                self.assertEqual((row["hi"], row["range_source"]), (hi, f"full range of {hi.bit_length()} bits (colour camera)"))
                self.assertLessEqual(abs(got - a * 255 / hi).max(), 0.51)

    def test_the_bits_of_the_file_cannot_be_read(self):
        """Known issue 282: the picture was up to 64 times brighter than others of the same camera, and nothing said why."""
        a = np.round(GRADIENT * 900)
        self.assertEqual(self.draw(a, "uint16", stated=16)["rgb"][1]["hi"], 65535)
        for error in (PermissionError(13, "Permission denied"), ValueError("no JSON object")):
            with mock.patch("lmproc.analysis.bits_of_the_file", side_effect=error):
                _, row, text = self.draw(a, "uint16", stated=16)["rgb"]
            self.assertEqual(row["hi"], 1023)
            self.assertEqual(row["range_source"], "full range of 10 bits (colour camera); original_metadata.json could not be read, so the bits that the file states are not known")

    def test_floating_point_and_nan(self):
        a = GRADIENT * 0.8
        a[0, 0] = np.nan
        got, row, _ = self.draw(a, "float")["rgb"]
        self.assertAlmostEqual(row["hi"], 0.8, places=6)
        self.assertEqual((got[0, 0].tolist(), got[47, 95].tolist()), ([0, 0, 0], [255, 255, 255]))

    def test_one_range_for_a_time_series(self):
        out = self.draw(np.round(GRADIENT * 900), "uint16", tmax=np.round(GRADIENT * 3000))
        self.assertEqual({v: r[1]["hi"] for v, r in out.items()}, {"rgb__t0": 4095, "rgb__Tmax": 4095})

    def test_label(self):
        for kind, top, words in (("uint8", 255, "native values (colour camera)"),
                                 ("uint16", 3000, "full range of 12 bits (colour camera)")):
            got, _, text = self.draw(np.round(GRADIENT * top), kind, label_display_range=True)["rgb"]
            self.assertEqual(text["DisplayRange_label"], words)


if __name__ == "__main__":
    unittest.main()
