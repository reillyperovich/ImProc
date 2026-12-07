# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of the metadata part of the two read-backs of LmProc (changed in 1.1.0).

Purpose
    Before 1.1.0 the read-back compared pixels, plane count, shape and pixel type, and the Bio-Formats read-back
    compared channel names; the pixel size was only checked for being present. A file with every pixel right
    and a wrong pixel size, or with a renamed channel as seen by tifffile, therefore passed. Since 1.1.0
      * both read-backs fail when a pixel size that the source has reads back with another value or not at all;
      * the tifffile read-back fails when the channel names differ, and compares them as parsed XML;
      * an OME-XML block that cannot be parsed fails the tifffile read-back.
    The cases below damage only metadata and leave every pixel as it was.
Inputs
    small synthetic OME-TIFF files written here with tifffile (no microscope data)
How to run
    python -m unittest discover -s tests/lmproc        (the tests that need Java skip themselves without it)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import hashlib
import json
import os
import re
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_failed_conversions import RENDER_CFG, java_missing, series_row  # noqa: E402

from lmproc import channels as ch  # noqa: E402
from lmproc.convert import (_same_size, expected_physical_um, ome_xml_facts,  # noqa: E402
                            verify_with_tifffile)

NAMES = ["DIC", "GFP & <RFP>"]                      # the second name has characters that XML escapes


def write_source(folder, names=NAMES, px=0.25):
    """A two-channel 8-bit OME-TIFF and the facts the read-back is given: info, plane hashes."""
    import tifffile
    data = np.random.default_rng(2).integers(0, 255, size=(2, 24, 30), dtype=np.uint8)          # C Y X
    path = os.path.join(folder, "meta_source.ome.tif")
    tifffile.imwrite(path, data, metadata={"axes": "CYX", "PhysicalSizeX": px, "PhysicalSizeY": px,
                                           "Channel": {"Name": list(names)}})
    info = {"pixel_type": "uint8", "size_y": 24, "size_x": 30,
            "physical_size_x_um": px, "physical_size_y_um": px, "physical_size_z_um": None}
    hashes = [hashlib.sha256(np.ascontiguousarray(p).tobytes()).hexdigest() for p in data]
    return path, info, hashes


def rewrite_xml(path, change):
    """The same planes with a changed OME-XML: only metadata differs from the file at `path`."""
    import tifffile
    with tifffile.TiffFile(path) as tf:
        planes, xml = [p.asarray() for p in tf.pages], tf.ome_metadata
    new = change(xml)
    assert new != xml, "the change did not alter the XML"
    out = os.path.join(tempfile.mkdtemp(prefix="lmproc_test_"), os.path.basename(path))
    with tifffile.TiffWriter(out, ome=False) as tw:
        for k, a in enumerate(planes):
            tw.write(a, description=new.encode("utf-8") if k == 0 else None, metadata=None, contiguous=False,
                     photometric="minisblack")
    return out


def double_pixel_size(xml):
    m = re.search(r'PhysicalSizeX="([0-9.eE+-]+)"', xml)
    return xml[:m.start(1)] + repr(float(m.group(1)) * 2) + xml[m.end(1):]


class XmlFacts(unittest.TestCase):
    XML = ('<?xml version="1.0" encoding="UTF-8"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">'
           '<Image ID="Image:0"><Pixels ID="Pixels:0" PhysicalSizeX="325" PhysicalSizeXUnit="nm" PhysicalSizeY="0.325" '
           'PhysicalSizeZ="2" PhysicalSizeZUnit="pixel"><Channel ID="Channel:0:0" Name="a &amp; b"/>'
           '<Channel ID="Channel:0:1"/></Pixels></Image></OME>')

    def test_names_sizes_and_units(self):
        f = ome_xml_facts(self.XML)
        self.assertEqual(f["channel_names"], ["a & b", None])                 # parsed, not matched as text
        self.assertAlmostEqual(f["physical_um"]["x"], 0.325)                  # 325 nm
        self.assertEqual(f["physical_um"]["y"], 0.325)                        # no unit attribute = micrometre
        self.assertIsNone(f["physical_um"]["z"])
        self.assertEqual(f["units_not_compared"], ["Z:pixel"])

    def test_xml_without_pixels_is_an_error(self):
        with self.assertRaises(ValueError):
            ome_xml_facts("<OME><Image/></OME>")

    def test_expected_sizes_prefer_the_source_and_fill_from_the_vendor_value(self):
        info = {"physical_size_x_um": 0.5, "physical_size_y_um": None, "physical_size_z_um": None}
        self.assertEqual(expected_physical_um(info), {"x": 0.5, "y": None, "z": None})
        self.assertEqual(expected_physical_um(info, {"physical_size_x_um": 9.0, "physical_size_y_um": 0.5}),
                         {"x": 0.5, "y": 0.5, "z": None})

    def test_same_size(self):
        self.assertTrue(_same_size(0.1, 0.1 * (1 + 1e-12)))
        self.assertFalse(_same_size(0.1, 0.1001))
        self.assertFalse(_same_size(0.1, None))


class TifffileReadBack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import tifffile  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("tifffile is not installed")
        cls.tmp = tempfile.mkdtemp(prefix="lmproc_test_")                      # rule: nothing is deleted
        cls.path, cls.info, cls.hashes = write_source(cls.tmp)

    def check(self, path=None, names=NAMES, physical_um=None):
        return verify_with_tifffile(path or self.path, self.info, self.hashes, 24, names, physical_um)

    def test_untouched_file_passes_and_records_the_values(self):
        v = self.check()
        self.assertTrue(v["passed"], json.dumps(v, indent=1))
        self.assertEqual(v["checks"]["channel_names"], NAMES)
        self.assertEqual(v["checks"]["physical_size_um"]["x"], {"expected_um": 0.25, "read_back_um": 0.25, "same": True})
        self.assertTrue(v["checks"]["physical_size_um"]["z"]["same"])          # the source has no Z size: nothing to compare

    def test_no_names_given_means_none_are_compared(self):
        self.assertTrue(self.check(names=[])["passed"])

    def test_doubled_pixel_size_fails_although_every_pixel_is_right(self):
        v = self.check(rewrite_xml(self.path, double_pixel_size))
        self.assertEqual(v["checks"]["planes_identical"], [2, 2])
        self.assertFalse(v["checks"]["physical_size_um"]["x"]["same"])
        self.assertFalse(v["passed"])

    def test_missing_pixel_size_fails(self):
        v = self.check(rewrite_xml(self.path, lambda x: re.sub(r' PhysicalSizeX="[^"]*"', "", x, count=1)))
        self.assertIsNone(v["checks"]["physical_size_um"]["x"]["read_back_um"])
        self.assertFalse(v["passed"])

    def test_another_expected_value_fails(self):
        self.assertFalse(self.check(physical_um={"x": 0.5, "y": 0.25, "z": None})["passed"])

    def test_renamed_channel_fails(self):
        v = self.check(rewrite_xml(self.path, lambda x: x.replace('Name="DIC"', 'Name="altered"')))
        self.assertFalse(v["checks"]["channel_names_in_ome"])
        self.assertFalse(v["passed"])

    def test_a_wrong_expected_name_fails(self):
        self.assertFalse(self.check(names=["DIC", "mCherry"])["passed"])

    def test_unparsable_xml_fails(self):
        v = self.check(rewrite_xml(self.path, lambda x: x.replace("</OME>", "")))
        self.assertNotEqual(v["checks"]["ome_xml_parsed"], True)
        self.assertFalse(v["passed"])


class BothReadBacksAfterAConversion(unittest.TestCase):
    """The conversion itself, and the Bio-Formats read-back, on a file whose only fault is its pixel size."""

    def test_conversion_passes_and_a_doubled_pixel_size_is_rejected_by_both_readers(self):
        why = java_missing()
        if why:
            self.skipTest(why)
        from lmproc.bf import Source, start_jvm
        from lmproc.convert import convert_series, verify_with_bioformats
        start_jvm("512m")
        tmp = tempfile.mkdtemp(prefix="lmproc_test_")
        src_path, _info, _hashes = write_source(tmp, names=["DIC", "GFP"])
        cfg = {"tiff": {"compression": "zlib", "zlib_level": 6, "threads": 2, "tile": 512,
                        "tile_above": 2048, "bigtiff_above_gb": 3.5}, "render": RENDER_CFG}
        with Source(src_path) as src:
            info = src.series_info(0)
            row = series_row(os.path.join(tmp, "out"), base="meta")
            row.update(channels=json.dumps(ch.classify_generic(info)), enrich=json.dumps({}), path=src_path)
            rep = convert_series(src, row, cfg, {}, {"lmproc": "test"})
        ver = rep["verification"]
        self.assertEqual(rep["status"], "ok", json.dumps(ver, indent=1)[:3000])
        for part in (ver["checks"], ver["bioformats_readback"]["checks"]):
            self.assertEqual(part["physical_size_um"]["x"], {"expected_um": 0.25, "read_back_um": 0.25, "same": True})
        hashes, rows, names = rep["plane_sha256"], info["size_y"], ["DIC", "GFP"]
        self.assertTrue(verify_with_bioformats(rep["output"], info, hashes, rows, names)["passed"])
        self.assertFalse(verify_with_bioformats(rep["output"], info, hashes, rows, names,
                                                {"x": 0.5, "y": 0.25, "z": None})["passed"])
        bad = rewrite_xml(rep["output"], double_pixel_size)
        t = verify_with_tifffile(bad, info, hashes, rows, names)
        b = verify_with_bioformats(bad, info, hashes, rows, names)
        self.assertEqual((t["checks"]["planes_identical"], b["checks"]["planes_identical"]), ([2, 2], [2, 2]))
        self.assertFalse(t["passed"])
        self.assertFalse(b["passed"])


if __name__ == "__main__":
    unittest.main()
