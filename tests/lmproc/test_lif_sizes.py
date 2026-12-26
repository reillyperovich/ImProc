# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests that no pixel size is made up for a Leica .lif image whose file states no length (since 1.4.1).

Purpose
    Bio-Formats 8.0.0 takes the number of every unit but "m" as micrometres. LAS AF stores a picture of the screen ("Snapshot") with
    Length="9.100000e+002" Unit="Pixel": it came out with 0.01 um per pixel and a scale bar. The Y of an XT scan is time in seconds, and
    came out as micrometres too. These sizes are taken out, with the reason in the record of the conversion, and no other size is touched.
Inputs
    none: small .lif files with invented values (lif_files.py)
How to run
    python -m unittest discover -s tests/lmproc -p test_lif_sizes.py -v    (repository root, environment lmproc; WithBioFormats needs Java)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import json
import os
import re
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

import tifffile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lif_files as lif  # noqa: E402
import test_core_failure_reporting as core  # noqa: E402
from lmproc.catalog import lif_vendor_pixel_size  # noqa: E402

SETTING = lif.setting({1: ("Leica/FITC", "Green")}, {488: 1})
METRES = ((1, 24, "2.3e-006", "m"), (2, 16, "1.5e-006", "m"))                    # 0.1 um per pixel, as LAS AF writes the numbers
SNAPSHOT = ((1, 24, "2.400000e+001", "Pixel"), (2, 16, "1.600000e+001", "Pixel"))
XT = ((1, 24, "2.3e-006", "m"), (4, 16, "1.500000e-001", "s"))


def image(name, dims):
    """An image of 24 x 16 pixels with these (DimID, NumberOfElements, Length, Unit)."""
    name, xml, pixels = lif.image(name, ["Green"], SETTING)
    size = "".join(f'<DimensionDescription DimID="{d}" NumberOfElements="{n}" Origin="0" Length="{length}" Unit="{unit}" BitInc="0" '
                   f'BytesInc="{2 if d == 1 else 48}" />' for d, n, length, unit in dims)
    return name, re.sub("<Dimensions>.*</Dimensions>", f"<Dimensions>{size}</Dimensions>", xml), pixels


class TestWhatTheFileStates(unittest.TestCase):
    def axes(self, *dims):
        return lif_vendor_pixel_size(ET.fromstring(f"<Element>{image('a', dims)[1]}</Element>")).get("no_length") or {}

    def test_axes_without_a_length(self):
        self.assertEqual(self.axes(*METRES), {})
        self.assertEqual(self.axes((1, 24, "2.3", "um"), (3, 16, "1500", "nm")), {})          # an XZ scan; other units of length
        self.assertEqual(sorted(self.axes(*SNAPSHOT)), ["x", "y"])
        self.assertIn("'Pixel'", self.axes(*SNAPSHOT)["x"])
        self.assertEqual(sorted(self.axes((1, 24, "24", ""), (2, 16, "1.5e-006", "m"))), ["x"])
        self.assertEqual(list(self.axes(*XT)), ["y"])
        self.assertIn("time", self.axes(*XT)["y"])
        self.assertEqual(lif_vendor_pixel_size(None).get("no_length") or {}, {})


class WithBioFormats(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = core.java_missing()
        if why:
            raise unittest.SkipTest(why)
        from lmproc.bf import start_jvm
        start_jvm()

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = os.path.realpath(d.name)
        self.path = os.path.join(self.tmp, "a.lif")

    def bio_formats(self, *images):
        """[(X, Y)] in um of each series, as Bio-Formats gives them."""
        from lmproc.bf import Source
        lif.write_lif(self.path, images)
        with Source(self.path) as src:
            infos = [src.series_info(s) for s in range(src.series_count)]
        return [tuple(None if i[f"physical_size_{a}_um"] is None else round(i[f"physical_size_{a}_um"], 9) for a in "xy") for i in infos]

    def test_bio_formats_makes_up_the_size(self):
        """The reason for all this. When this test fails after a change of Bio-Formats, look whether it is still needed."""
        self.assertEqual(self.bio_formats(image("scan", METRES), image("snapshot", SNAPSHOT), image("line", XT)),
                         [(0.1, 0.1), (round(2.4 / 23, 9), round(1.6 / 15, 9)), (0.1, 0.01)])

    def converted(self, dims):
        """(record of the conversion as text, OME-XML) of a .lif with one image, catalogued and converted."""
        from lmproc.bf import Source
        from lmproc.catalog import probe_file
        from lmproc.convert import convert_series
        from test_failed_conversions import RENDER_CFG, series_row
        lif.write_lif(self.path, [image("a", dims)])
        source = mock.MagicMock(path=self.path, ext=".lif")
        source.__getitem__.side_effect = lambda k: "a.lif"
        series = probe_file(source, {})[0][0]
        row = {**series_row(self.tmp), "path": self.path, "name": series["name"], "channels": series["channels"],
               "enrich": series["enrich"], "ext": ".lif"}
        cfg = {"tiff": {"compression": "zlib", "zlib_level": 6, "threads": 2, "tile": 512, "tile_above": 4096, "bigtiff_above_gb": 4},
               "render": RENDER_CFG}
        with Source(self.path) as src:
            rec = convert_series(src, row, cfg, {}, core.VERSIONS)
        self.assertEqual(rec["status"], "ok", rec)
        with tifffile.TiffFile(row["out_tif"]) as tf:
            return json.dumps(rec), tf.ome_metadata

    def test_a_snapshot_has_no_size_and_the_record_says_why(self):
        rec, xml = self.converted(SNAPSHOT)
        self.assertIn("Pixels.PhysicalSizeX(removed)", rec)
        self.assertIn("Pixels.PhysicalSizeY(removed)", rec)
        self.assertNotIn('PhysicalSizeX="', xml)
        self.assertNotIn('PhysicalSizeY="', xml)

    def test_an_xt_scan_keeps_its_x(self):
        rec, xml = self.converted(XT)
        self.assertNotIn("Pixels.PhysicalSizeX(removed)", rec)
        self.assertIn("Pixels.PhysicalSizeY(removed)", rec)
        self.assertIn('PhysicalSizeX="', xml)
        self.assertNotIn('PhysicalSizeY="', xml)

    def test_an_image_with_a_length_keeps_both(self):
        rec, xml = self.converted(METRES)
        self.assertNotIn("(removed)", rec)
        self.assertIn('PhysicalSizeX="', xml)
        self.assertIn('PhysicalSizeY="', xml)


if __name__ == "__main__":
    unittest.main()
