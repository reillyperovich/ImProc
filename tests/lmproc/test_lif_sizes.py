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
import hashlib
import json
import os
import re
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

import numpy as np
import tifffile
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lif_files as lif  # noqa: E402
import test_core_failure_reporting as core  # noqa: E402
from lmproc.catalog import lif_entry_of_each_series, lif_vendor_pixel_size  # noqa: E402

SETTING = lif.setting({1: ("Leica/FITC", "Green")}, {488: 1})
METRES = ((1, 24, "2.3e-006", "m"), (2, 16, "1.5e-006", "m"))                    # 0.1 um per pixel, as LAS AF writes the numbers
SNAPSHOT = ((1, 24, "2.400000e+001", "Pixel"), (2, 16, "1.600000e+001", "Pixel"))
XT = ((1, 24, "2.3e-006", "m"), (4, 16, "1.500000e-001", "s"))


def colour_snapshot(name="photo", x=24, y=16):
    """A picture of the screen in colour, as LAS AF stores it: 8-bit samples side by side, blue first. Red rises with y, green with x. Each row is
    filled up to a multiple of 4 bytes."""
    row = -(-3 * x // 4) * 4
    a = np.zeros((y, x, 3), "u1")
    a[..., 2], a[..., 1] = np.arange(y)[:, None] * 10, np.arange(x) * 10
    channels = "".join(f'<ChannelDescription DataType="0" ChannelTag="{tag}" Resolution="8" NameOfMeasuredQuantity="" Min="0.000000e+000" '
                       f'Max="2.550000e+002" Unit="" LUTName="" IsLUTInverted="0" BytesInc="{k}" BitInc="0" />' for k, tag in enumerate((3, 2, 1)))
    size = "".join(f'<DimensionDescription DimID="{d}" NumberOfElements="{n}" Origin="0.000000e+000" Length="{n:.6e}" Unit="Pixel" '
                   f'BitInc="0" BytesInc="{b}" />' for d, n, b in ((1, x, 3), (2, y, row)))
    return name, (f'<Data><Image TextDescription=""><ImageDescription><Channels>{channels}</Channels><Dimensions>{size}</Dimensions>'
                  '</ImageDescription></Image></Data>'), np.pad(a.reshape(y, -1), ((0, 0), (0, row - 3 * x))).tobytes()


def image(name, dims):
    """An image of 24 x 16 pixels with these (DimID, NumberOfElements, Length, Unit)."""
    name, xml, pixels = lif.image(name, ["Green"], SETTING)
    size = "".join(f'<DimensionDescription DimID="{d}" NumberOfElements="{n}" Origin="0" Length="{length}" Unit="{unit}" BitInc="0" '
                   f'BytesInc="{2 if d == 1 else 48}" />' for d, n, length, unit in dims)
    return name, re.sub("<Dimensions>.*</Dimensions>", f"<Dimensions>{size}</Dimensions>", xml), pixels


def row_of(path):
    """A row of the list of files, as `catalog` has it."""
    source = mock.MagicMock(path=path, ext=".lif")
    source.__getitem__.side_effect = lambda k: os.path.basename(path)
    return source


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

    def test_images_whose_names_have_a_letter_beyond_latin_1_are_compared_by_their_place(self):
        """Bio-Formats gives other characters for such a name, so the image was not found in the file, and its size not compared."""
        from lmproc.catalog import probe_file
        wide = ((1, 24, "4.6e-006", "m"), (2, 16, "3.0e-006", "m"))                      # 0.2 um
        lif.write_lif(self.path, [image("\u0394recA", METRES), image("recA", wide), image("H2B\u2019mCherry", wide), image("last", METRES)])
        found = [json.loads(r["enrich"])["vendor_pixel_size"]["x_um"] for r in probe_file(row_of(self.path), {})[0]]
        self.assertEqual([round(x, 9) for x in found], [0.1, 0.2, 0.2, 0.1])
        # one image that does not fit its place: nothing is taken by place
        entries = [dict(path=n, dims=("Y", "X"), shape=(16, 24), tiles=t) for n, t in (("a", 1), ("\u0394 tiles", 2), ("b", 1))]
        infos = [dict(name=n, size_x=24) for n in ("a", "   tiles", "   tiles", "b")]
        self.assertEqual([e["path"] for e in lif_entry_of_each_series(entries, infos)], ["a", "\u0394 tiles", "\u0394 tiles", "b"])
        for wrong in (infos[:3], infos[::-1], [*infos[:3], dict(infos[3], size_x=25)], [*infos[:3], dict(infos[3], name="c")]):
            self.assertEqual(lif_entry_of_each_series(entries, wrong), [])

    def test_one_image_that_liffile_refuses_does_not_hide_the_others(self):
        """Known issue 177: with a colour snapshot whose rows are filled up, the whole file was `unreadable`, and no image of it was converted."""
        from lmproc.catalog import probe_file
        lif.write_lif(self.path, [image("scan", METRES), colour_snapshot("photo", 25), image("last", METRES)])
        rows, reason = probe_file(row_of(self.path), {})[:2]
        self.assertEqual([r["name"] for r in rows], ["scan", "photo", "last"], reason)
        sizes = [json.loads(r["enrich"])["vendor_pixel_size"] for r in rows]
        self.assertEqual([round(v["x_um"], 9) if "x_um" in v else sorted(v["no_length"]) for v in sizes], [0.1, ["x", "y"], 0.1])

    def test_two_images_of_one_name_are_not_compared_and_the_reason_is_true(self):
        """liffile before 2026.10.3 gives one of them only, and which one is not known. A later one gives both: each has its own size."""
        import liffile

        from lmproc.catalog import probe_file
        wide = ((1, 24, "4.6e-006", "m"), (2, 16, "3.0e-006", "m"))
        lif.write_lif(self.path, [image("a", METRES), image("b", METRES), image("a", wide)])
        sizes = [json.loads(r["enrich"])["vendor_pixel_size"] for r in probe_file(row_of(self.path), {})[0]]
        with liffile.LifFile(self.path) as f:
            both = len(f.images) == 3
        if both:
            self.assertEqual([round(v["x_um"], 9) for v in sizes], [0.1, 0.1, 0.2])
            return
        self.assertEqual(["x_um" in v for v in sizes], [False, True, False])
        for v in (sizes[0], sizes[2]):
            self.assertIn("2 image(s) or tile(s) of the name 'a', and liffile gives 1", v["not_checked"]["x"])

    def converted(self, dims):
        """(record of the conversion as text, OME-XML) of a .lif with one image, catalogued and converted."""
        rec, xml, _row, _cfg = self.converted_image(image("a", dims))
        return rec, xml

    def converted_image(self, one):
        """converted() for an image of write_lif, with the catalogue row and the configuration for the steps after it."""
        from lmproc.bf import Source
        from lmproc.catalog import probe_file
        from lmproc.convert import convert_series
        from test_failed_conversions import RENDER_CFG, series_row
        lif.write_lif(self.path, [one])
        series = probe_file(row_of(self.path), {})[0][0]
        row = {**series_row(self.tmp), "path": self.path, "name": series["name"], "channels": series["channels"],
               "enrich": series["enrich"], "ext": ".lif"}
        cfg = {"tiff": {"compression": "zlib", "zlib_level": 6, "threads": 2, "tile": 512, "tile_above": 4096, "bigtiff_above_gb": 4},
               "render": RENDER_CFG}
        with Source(self.path) as src:
            rec = convert_series(src, row, cfg, {}, core.VERSIONS)
        self.assertEqual(rec["status"], "ok", rec)
        with tifffile.TiffFile(row["out_tif"]) as tf:
            return json.dumps(rec), tf.ome_metadata, row, cfg

    def test_a_snapshot_has_no_size_and_the_record_says_why(self):
        rec, xml = self.converted(SNAPSHOT)
        self.assertIn("Pixels.PhysicalSizeX(removed)", rec)
        self.assertIn("Pixels.PhysicalSizeY(removed)", rec)
        self.assertNotIn('PhysicalSizeX="', xml)
        self.assertNotIn('PhysicalSizeY="', xml)

    def test_a_snapshot_in_colour_gets_one_picture_in_its_colours(self):
        """`catalog` took the three samples for three channels, and `render` ended with an error (1.4.0 and earlier)."""
        from lmproc.render import render_series
        rec, xml, row, cfg = self.converted_image(colour_snapshot())
        self.assertIn("Pixels.PhysicalSizeX(removed)", rec)
        self.assertEqual([c["role"] for c in json.loads(row["channels"])], ["RGB"])
        bars, missing = [], []
        pngs, _skipped = render_series(row, cfg, core.VERSIONS, bars, missing)
        self.assertEqual((len(pngs), len(bars), len(missing)), (1, 0, 1))
        with Image.open(pngs[0]["png"]) as im:
            self.assertEqual(im.size, (24, 16))
            self.assertEqual([im.getpixel(xy) for xy in ((0, 0), (5, 0), (0, 7), (23, 15))], [(0, 0, 0), (0, 50, 0), (70, 0, 0), (150, 230, 0)])

    def test_a_snapshot_that_an_earlier_version_converted_gets_its_picture(self):
        """The conversion of 1.4.0 is complete, so `convert` does not repeat it; its projection still names three channels, and `render` ended
        with an error at every run."""
        from lmproc.convert import record_path, series_records
        from lmproc.render import render_series
        _rec, _xml, row, cfg = self.converted_image(colour_snapshot())
        new = render_series(row, cfg, core.VERSIONS, [], [])[0][0]
        with Image.open(new["png"]) as im:
            want = np.asarray(im)
        three = [dict(index=i, name=f"Ch{i + 1}", role="FL", colour=c, rule="lut") for i, c in enumerate(("red", "green", "blue"))]
        path = series_records(os.path.dirname(record_path(row)), row["out_base"])[2]
        with np.load(path) as d:
            parts = {k: d[k] for k in d.files}
        parts["meta"] = np.frombuffer(json.dumps({**json.loads(bytes(parts["meta"]).decode()), "channels": three}).encode(), np.uint8)
        np.savez(path, **parts)
        with open(record_path(row), encoding="utf-8") as fh:
            record = json.load(fh)
        with open(path, "rb") as fh:
            record["projection"]["sha256"] = hashlib.sha256(fh.read()).hexdigest()
        with open(record_path(row), "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        os.remove(new["png"])
        pngs, _skipped = render_series({**row, "channels": json.dumps(three)}, cfg, core.VERSIONS, [], [])
        self.assertEqual([p["png"] for p in pngs], [new["png"]])
        with Image.open(pngs[0]["png"]) as im:
            np.testing.assert_array_equal(np.asarray(im), want)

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
