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
import shutil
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


class ComparisonModule(unittest.TestCase):
    """The comparison functions live in lmproc/verify.py; lmproc.convert provides the same objects under the old
    names (moved after 1.1.0 without a change), so convert_series() and existing imports use the moved code."""

    NAMES = ("_UM_PER_UNIT", "_no_name", "_same_size", "expected_physical_um", "ome_xml_facts",
             "verify_with_bioformats", "verify_with_tifffile")

    def test_convert_provides_the_objects_of_verify(self):
        from lmproc import convert, verify
        for name in self.NAMES:
            self.assertIs(getattr(convert, name), getattr(verify, name), name)

    def test_functions_are_defined_in_verify(self):
        from lmproc import verify
        for name in self.NAMES:
            obj = getattr(verify, name)
            if callable(obj):
                self.assertEqual(obj.__module__, "lmproc.verify", name)

    def test_writing_functions_stay_in_convert(self):
        from lmproc import convert, verify
        for name in ("ome_xml_with_tiffdata", "final_names", "enrich_metadata", "convert_series"):
            self.assertEqual(getattr(convert, name).__module__, "lmproc.convert", name)
            self.assertFalse(hasattr(verify, name), name)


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



# ---------------------------------------------------------------------------------------------------------------
# One pixel size for the OME-XML, the read-back comparison and the scale bar (known issue 5;
# since after 1.1.0). Before: the value saved for the bar was `enrich.get(...) or info[...]` (vendor value first),
# while the OME-XML kept the Bio-Formats value wherever Bio-Formats gave one.
# ---------------------------------------------------------------------------------------------------------------
class OnePixelSize(unittest.TestCase):
    """lmproc.verify.pixel_sizes_written: value and source per axis (no Java, no tifffile)."""

    def test_bioformats_values_are_used_and_named(self):
        from lmproc.verify import pixel_sizes_written
        info = {"physical_size_x_um": 0.25, "physical_size_y_um": 0.25, "physical_size_z_um": 1.0}
        got = pixel_sizes_written(info, {"physical_size_x_um": 9.0})          # a vendor value never replaces one
        self.assertEqual(got, {"x": {"um": 0.25, "source": "bioformats"}, "y": {"um": 0.25, "source": "bioformats"},
                               "z": {"um": 1.0, "source": "bioformats"}})

    def test_vendor_value_fills_only_an_empty_axis(self):
        """The corner case of known issue 5: Bio-Formats gives Y and not X. X is the vendor value, Y stays the
        Bio-Formats value (the old expression saved the vendor Y for the bar)."""
        from lmproc.verify import pixel_sizes_written
        info = {"physical_size_x_um": None, "physical_size_y_um": 0.5, "physical_size_z_um": None}
        enrich = {"physical_size_x_um": 0.4, "physical_size_y_um": 0.45}
        got = pixel_sizes_written(info, enrich)
        self.assertEqual(got["x"], {"um": 0.4, "source": "vendor"})
        self.assertEqual(got["y"], {"um": 0.5, "source": "bioformats"})
        self.assertEqual(got["z"], {"um": None, "source": "none"})
        self.assertNotEqual(got["y"]["um"], enrich.get("physical_size_y_um") or info["physical_size_y_um"])

    def test_the_record_of_enrich_metadata_decides_where_the_vendor_value_was_written(self):
        from lmproc.verify import pixel_sizes_written
        info = {"physical_size_x_um": None, "physical_size_y_um": None, "physical_size_z_um": None}
        enrich = {"physical_size_x_um": 0.4, "physical_size_y_um": 0.4}
        got = pixel_sizes_written(info, enrich, {"Pixels.PhysicalSizeX": "0.4 um"})
        self.assertEqual(got["x"], {"um": 0.4, "source": "vendor"})
        # not filled (for example, the field held a size in a unit without a length): nothing in micrometres
        self.assertEqual(got["y"], {"um": None, "source": "none"})
        self.assertEqual(pixel_sizes_written(info, enrich, {})["x"], {"um": None, "source": "none"})

    def test_expected_values_are_the_written_values(self):
        from lmproc.verify import expected_physical_um, pixel_sizes_written
        info = {"physical_size_x_um": None, "physical_size_y_um": 0.5, "physical_size_z_um": 2.0}
        enrich = {"physical_size_x_um": 0.4, "physical_size_y_um": 0.45}
        for filled in (None, {"Pixels.PhysicalSizeX": "0.4 um"}):
            self.assertEqual(expected_physical_um(info, enrich, filled),
                             {ax: v["um"] for ax, v in pixel_sizes_written(info, enrich, filled).items()})
        self.assertEqual(expected_physical_um(info, enrich), {"x": 0.4, "y": 0.5, "z": 2.0})


class _OneSeriesSource:
    """lmproc.bf.Source stand-in for convert_series: 2 channels of 16 x 20 uint8 pixels; Bio-Formats gives a Y
    pixel size and no X pixel size."""
    DATA = np.random.default_rng(5).integers(0, 255, size=(2, 16, 20), dtype=np.uint8)
    series_count = 1                         # lmproc.verify.lif_series_occurrence counts the series of a name

    def series_info(self, s):
        return dict(size_x=20, size_y=16, size_z=1, size_c=2, size_t=1, rgb_channel_count=1, image_count=2,
                    pixel_type="uint8", physical_size_x_um=None, physical_size_y_um=0.5, physical_size_z_um=None,
                    dimension_order="XYCZT", name="img", ome_channel_names=["a", "b"])

    def zct(self, s, i):
        return (0, i, 0)

    def read_plane(self, s, i, *a):
        return self.DATA[i]

    def global_metadata(self):
        return {}

    def series_metadata(self, s):
        return {}


class ConvertUsesOnePixelSize(unittest.TestCase):
    """convert_series: the value compared by both read-backs, the value saved for the scale bar and the value in
    conversion.json are the same, with the same source (Bio-Formats is replaced by stand-ins; needs tifffile)."""

    def test_corner_case_bioformats_gives_y_and_not_x(self):
        try:
            import tifffile  # noqa: F401
        except ImportError:
            self.skipTest("tifffile is not installed")
        import types
        from unittest import mock
        from lmproc import convert as cv
        tmp = tempfile.mkdtemp(prefix="lmproc_test_")                               # rule: nothing is deleted
        row = series_row(os.path.join(tmp, "out"), base="px")
        row.update(channels=json.dumps([dict(index=0, name="a"), dict(index=1, name="b")]),
                   enrich=json.dumps({"physical_size_x_um": 0.4, "physical_size_y_um": 0.45}), path="source.vsi")
        cfg = {"tiff": {"zlib_level": 6, "threads": 1, "tile": 512, "tile_above": 2048, "bigtiff_above_gb": 3.5},
               "render": {"max_png_px": 8192}}
        prov = types.SimpleNamespace(embed_ome_xml=lambda xml, rec, validate=None: xml, record=lambda *a, **k: {})
        ok = {"passed": True, "checks": {}}
        with mock.patch.object(cv, "single_image_metadata", return_value=(None, None)), \
                mock.patch.object(cv, "enrich_metadata", return_value={"Pixels.PhysicalSizeX": "0.4 um"}), \
                mock.patch.object(cv, "ome_xml_with_tiffdata", return_value=(b"<OME/>", True)), \
                mock.patch.object(cv, "_prov", prov), mock.patch.object(cv, "final_names", return_value=["a", "b"]), \
                mock.patch.object(cv, "verify_with_tifffile", return_value=dict(ok)) as vt, \
                mock.patch.object(cv, "verify_with_bioformats", return_value=dict(ok)) as vb, \
                mock.patch("lmproc.csmip.inherit_names", side_effect=lambda row, info, fn, chans, cfg: (chans, None)):
            rep = cv.convert_series(_OneSeriesSource(), row, cfg, {}, {"lmproc": "test"})
        want = {"x": 0.4, "y": 0.5, "z": None}
        self.assertEqual(vt.call_args.args[5], want)                                  # tifffile read-back
        self.assertEqual(vb.call_args.args[5], want)                                  # Bio-Formats read-back
        self.assertEqual(rep["physical_size_written"],
                         {"x": {"um": 0.4, "source": "vendor"}, "y": {"um": 0.5, "source": "bioformats"},
                          "z": {"um": None, "source": "none"}})
        with open(os.path.join(tmp, "out", row["out_folder"], "meta", "px.conversion.json"), encoding="utf8") as fh:
            self.assertEqual(json.load(fh)["physical_size_written"], rep["physical_size_written"])
        d = np.load(rep["projection"]["file"])
        pm = json.loads(bytes(d["meta"]).decode())
        self.assertEqual((pm["physical_size_x_um"], pm["physical_size_y_um"]), (0.4, 0.5))   # 0.45 before
        self.assertEqual((pm["physical_size_x_source"], pm["physical_size_y_source"]), ("vendor", "bioformats"))


class RealConversionUsesOnePixelSize(unittest.TestCase):
    """The same corner case through Bio-Formats: a source with PhysicalSizeY and no PhysicalSizeX, a vendor value
    for both. The OME-XML of the written file and the value saved for the scale bar agree on both axes."""

    def test_written_ome_xml_and_saved_value_agree(self):
        why = java_missing()
        if why:
            self.skipTest(why)
        import tifffile
        from lmproc.bf import Source, start_jvm
        from lmproc.convert import convert_series
        start_jvm("512m")
        tmp = tempfile.mkdtemp(prefix="lmproc_test_")
        data = np.random.default_rng(6).integers(0, 255, size=(2, 24, 30), dtype=np.uint8)
        src_path = os.path.join(tmp, "y_only.ome.tif")
        tifffile.imwrite(src_path, data, metadata={"axes": "CYX", "PhysicalSizeY": 0.5,
                                                   "Channel": {"Name": ["DIC", "GFP"]}})
        cfg = {"tiff": {"compression": "zlib", "zlib_level": 6, "threads": 2, "tile": 512,
                        "tile_above": 2048, "bigtiff_above_gb": 3.5}, "render": RENDER_CFG}
        with Source(src_path) as src:
            info = src.series_info(0)
            if info["physical_size_x_um"] is not None or info["physical_size_y_um"] is None:
                self.skipTest(f"this Bio-Formats does not read the synthetic source as Y-only: {info}")
            row = series_row(os.path.join(tmp, "out"), base="yonly")
            row.update(channels=json.dumps(ch.classify_generic(info)), path=src_path,
                       enrich=json.dumps({"physical_size_x_um": 0.4, "physical_size_y_um": 0.45}))
            rep = convert_series(src, row, cfg, {}, {"lmproc": "test"})
        self.assertEqual(rep["status"], "ok", json.dumps(rep["verification"], indent=1)[:3000])
        with tifffile.TiffFile(rep["output"]) as tf:
            facts = ome_xml_facts(tf.ome_metadata)
        pm = json.loads(bytes(np.load(rep["projection"]["file"])["meta"]).decode())
        self.assertTrue(_same_size(facts["physical_um"]["x"], 0.4))
        self.assertTrue(_same_size(facts["physical_um"]["y"], 0.5))
        self.assertTrue(_same_size(pm["physical_size_x_um"], facts["physical_um"]["x"]))
        self.assertTrue(_same_size(pm["physical_size_y_um"], facts["physical_um"]["y"]))
        self.assertEqual(rep["physical_size_written"]["x"]["source"], "vendor")
        self.assertEqual(rep["physical_size_written"]["y"]["source"], "bioformats")


class RenderNamesThePixelSizeSource(unittest.TestCase):
    """render_series: the PNG text and the scale-bar tables name where the pixel size came from (no Java)."""

    def render(self, base, px, source, py=None):
        from PIL import Image
        from lmproc import render as rd
        tmp = tempfile.mkdtemp(prefix="lmproc_test_")
        row = series_row(tmp, base=base)
        meta = os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "meta")
        pm = dict(channels=[dict(index=0, name="GFP", role="FL", colour="green")], bin=1, size_t=1, size_z=1,
                  physical_size_x_um=px, physical_size_y_um=py or px)
        if source is not None:
            pm["physical_size_x_source"] = pm["physical_size_y_source"] = source
        np.savez_compressed(os.path.join(meta, base + ".proj.npz"),
                            t0=np.random.default_rng(7).random((1, 300, 400)).astype(np.float32), bin=np.int32(1),
                            meta=np.bytes_(json.dumps(pm)))
        with open(os.path.join(meta, base + ".conversion.json"), "w", encoding="utf8") as fh:
            json.dump(dict(status="ok"), fh)                      # no PNG is made of an image without a record
        bars, miss = [], []
        pngs, _ = rd.render_series(row, {"render": dict(RENDER_CFG, scale_bar={})}, {"lmproc": "t"},
                                   bars=bars, bars_missing=miss)
        self.assertTrue(pngs)
        return bars, miss, Image.open(pngs[0]["png"]).text

    def test_vendor_source_is_named(self):
        bars, miss, text = self.render("vendor", 0.5, "vendor")
        self.assertEqual(len(miss), 0)
        self.assertEqual({b["physical_size_x_source"] for b in bars}, {"vendor"})
        self.assertTrue(text["PixelSize_source"].startswith("vendor ("))
        self.assertIn("vendor metadata value", text["ScaleBar_calibration"])
        self.assertEqual((text["PixelSize_um"], text["PixelSize_y_um"]), ("0.5", "0.5"))
        text = self.render("not_square", 0.5, "vendor", py=0.75)[2]                              # known issue 298: only X was there
        self.assertEqual((text["PixelSize_um"], text["PixelSize_y_um"]), ("0.5", "0.75"))

    def test_bioformats_source_is_named(self):
        bars, _, text = self.render("bf", 0.5, "bioformats")
        self.assertEqual({b["physical_size_x_source"] for b in bars}, {"bioformats"})
        self.assertIn("Bio-Formats", text["ScaleBar_calibration"])

    def test_projection_of_an_earlier_version_says_not_recorded(self):
        bars, _, text = self.render("old", 0.5, None)
        self.assertEqual({b["physical_size_x_source"] for b in bars}, {"not recorded"})
        self.assertTrue(text["PixelSize_source"].startswith("not recorded"))

    def test_uncalibrated_series_lists_its_source_with_the_missing_bar(self):
        bars, miss, text = self.render("none", None, "none")
        self.assertEqual(len(bars), 0)
        self.assertEqual({m["physical_size_x_source"] for m in miss}, {"none"})
        self.assertEqual(text["ScaleBar"], "none")



# ---------------------------------------------------------------------------------------------------------------
# The read-back covers the whole OME-XML (since after 1.1.0). Before: the read-backs compared pixels,
# plane count, shape, pixel type, pixel sizes and channel names, and nothing else of the metadata; the Bio-Formats
# read-back never counted the image file directories; the tifffile read-back passed when every expected channel
# name was among more names.
# ---------------------------------------------------------------------------------------------------------------
FACT_NAMES = ["DIC", "GFP"]


def write_facts_source(folder):
    """A 2-channel, 2-plane Z stack (uint16, 12 significant bits) whose OME-XML holds every fact compared since
    after 1.1.0: dimension order, Z step, time increment and units, significant bits. Returns path, info, hashes."""
    import tifffile
    data = np.random.default_rng(8).integers(0, 4095, size=(2, 2, 24, 30), dtype=np.uint16)       # Z C Y X
    path = os.path.join(folder, "facts_source.ome.tif")
    tifffile.imwrite(path, data, metadata={"axes": "ZCYX", "PhysicalSizeX": 0.25, "PhysicalSizeY": 0.25,
                                           "PhysicalSizeZ": 1.5, "TimeIncrement": 2.0, "TimeIncrementUnit": "s",
                                           "SignificantBits": 12, "Channel": {"Name": FACT_NAMES}})
    with tifffile.TiffFile(path) as tf:
        planes = [p.asarray() for p in tf.pages]
    info = {"pixel_type": "uint16", "size_y": 24, "size_x": 30,
            "physical_size_x_um": 0.25, "physical_size_y_um": 0.25, "physical_size_z_um": 1.5}
    hashes = [hashlib.sha256(np.ascontiguousarray(p).tobytes()).hexdigest() for p in planes]
    return path, info, hashes


def facts_of(path):
    """The pixel facts that the undamaged file holds, as expected_pixel_facts() gives them."""
    import tifffile
    from lmproc.verify import PIXEL_FACTS
    with tifffile.TiffFile(path) as tf:
        f = ome_xml_facts(tf.ome_metadata)
    return {k: f[k] for k in PIXEL_FACTS}


def sub_attr(name, value):
    """A change of one attribute of the Pixels element (added when absent)."""
    def change(xml):
        if re.search(rf' {name}="[^"]*"', xml):
            return re.sub(rf' {name}="[^"]*"', f' {name}="{value}"', xml, count=1)
        return xml.replace("<Pixels ", f'<Pixels {name}="{value}" ', 1)
    return change


class PixelFactsTifffile(unittest.TestCase):
    """Each new fact, changed alone in the OME-XML (every pixel as it was), fails the tifffile read-back."""

    @classmethod
    def setUpClass(cls):
        try:
            import tifffile  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("tifffile is not installed")
        cls.tmp = tempfile.mkdtemp(prefix="lmproc_test_")
        cls.path, cls.info, cls.hashes = write_facts_source(cls.tmp)
        cls.want = facts_of(cls.path)

    def check(self, path, want="default", names=FACT_NAMES):
        return verify_with_tifffile(path, self.info, self.hashes, 24, names, None,
                                    pixel_facts=self.want if want == "default" else want)

    def test_the_source_holds_every_fact(self):
        self.assertEqual(self.want, {"dimension_order": "XYCZT", "significant_bits": 12, "time_increment_s": 2.0,
                                     "units": {"x": "µm", "y": "µm", "z": "µm", "t": "s"}})

    def test_undamaged_file_passes_and_records_each_fact(self):
        v = self.check(self.path)
        self.assertTrue(v["passed"], json.dumps(v, indent=1))
        self.assertTrue(all(x["same"] for k, x in v["checks"]["pixel_facts"].items() if k != "units"))
        self.assertTrue(all(x["same"] for x in v["checks"]["pixel_facts"]["units"].values()))

    def test_each_wrong_fact_fails(self):
        cases = {"dimension order": sub_attr("DimensionOrder", "XYZCT"),
                 "Z step": sub_attr("PhysicalSizeZ", "3.0"),
                 "time increment": sub_attr("TimeIncrement", "4.0"),
                 "unit of a physical size": sub_attr("PhysicalSizeXUnit", "nm"),
                 "unit of the time increment": sub_attr("TimeIncrementUnit", "ms"),
                 "significant bits": sub_attr("SignificantBits", "16")}
        for what, change in cases.items():
            with self.subTest(what):
                v = self.check(rewrite_xml(self.path, change))
                self.assertEqual(v["checks"]["planes_identical"], [4, 4])           # every pixel is right
                self.assertFalse(v["passed"], what)

    def test_without_expected_facts_nothing_is_compared_and_the_record_says_so(self):
        v = self.check(rewrite_xml(self.path, sub_attr("DimensionOrder", "XYZCT")), want=None)
        self.assertEqual(v["checks"]["pixel_facts"], {"not_compared": "no expected values were given"})
        self.assertTrue(v["passed"])

    def test_one_channel_more_than_expected_fails(self):
        """Before: passed, because every expected name was among the names found."""
        def add_channel(xml):
            m = re.search(r"<Channel [^>]*?/>|<Channel [^>]*?>.*?</Channel>", xml, re.S)
            extra = re.sub(r'ID="[^"]*"', 'ID="Channel:0:9"', m.group(0), count=1)
            extra = re.sub(r'Name="[^"]*"', 'Name="extra"', extra, count=1)
            return xml[:m.end()] + extra + xml[m.end():]
        v = self.check(rewrite_xml(self.path, add_channel))
        self.assertEqual(v["checks"]["channel_count"], [3, 2])
        self.assertFalse(v["checks"]["channel_names_in_ome"])
        self.assertFalse(v["passed"])


class PixelFactsComparison(unittest.TestCase):
    """compare_pixel_facts and expected_pixel_facts (no reader needed)."""

    def test_a_fact_the_reader_does_not_expose_is_not_compared_never_passed(self):
        from lmproc.verify import compare_pixel_facts
        want = {"dimension_order": "XYCZT", "significant_bits": 8, "time_increment_s": None,
                "units": {"x": "µm", "y": "µm", "z": None, "t": None}}
        rec, ok = compare_pixel_facts(want, {"dimension_order": "XYCZT"})
        self.assertTrue(ok)
        self.assertEqual(rec["significant_bits"], {"not_compared": "not exposed by this reader"})
        self.assertNotIn("same", rec["units"])
        rec, ok = compare_pixel_facts(want, {"dimension_order": "XYZCT"})
        self.assertFalse(ok)

    def test_a_vendor_filled_axis_is_expected_in_micrometres(self):
        from lmproc.verify import expected_pixel_facts
        src = {"dimension_order": "XYCZT", "significant_bits": 16, "time_increment_s": None,
               "units": {"x": None, "y": None, "z": "nm", "t": None}}
        written = {"x": {"um": 0.3, "source": "vendor"}, "y": {"um": 0.3, "source": "vendor"},
                   "z": {"um": 0.2, "source": "bioformats"}}
        self.assertEqual(expected_pixel_facts(src, written)["units"], {"x": "µm", "y": "µm", "z": "nm", "t": None})
        self.assertIsNone(expected_pixel_facts(None, written))


class OmeXmlWriteCheck(unittest.TestCase):
    """The check of the write: the block on disk is, byte for byte, the text the writer was given."""

    @classmethod
    def setUpClass(cls):
        try:
            import tifffile  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("tifffile is not installed")

    def write(self, given: bytes):
        import tifffile
        path = os.path.join(tempfile.mkdtemp(prefix="lmproc_test_"), "w.ome.tif")
        with tifffile.TiffWriter(path, ome=False, byteorder="<") as tw:
            tw.write(np.zeros((8, 8), np.uint8), description=given, metadata=None, photometric="minisblack")
        return path

    GIVEN = '<?xml version="1.0" encoding="UTF-8"?><OME><Image><Pixels PhysicalSizeXUnit="µm"/></Image></OME>'.encode()

    def test_undamaged_block_passes_with_equal_hashes(self):
        from lmproc.verify import ome_xml_write_check
        r = ome_xml_write_check(self.write(self.GIVEN), self.GIVEN)
        self.assertTrue(r["passed"], r)
        self.assertEqual(r["given_sha256"], r["read_back_sha256"])
        self.assertEqual(r["given_sha256"], hashlib.sha256(self.GIVEN).hexdigest())

    def test_one_byte_changed_in_the_block_on_disk_fails(self):
        from lmproc.verify import ome_xml_write_check
        path = self.write(self.GIVEN)
        with open(path, "r+b") as fh:                                         # one byte inside the block
            data = fh.read()
            k = data.index(b"<Image>") + 1
            fh.seek(k)
            fh.write(b"J")
        r = ome_xml_write_check(path, self.GIVEN)
        self.assertFalse(r["passed"])
        self.assertNotEqual(r["given_sha256"], r["read_back_sha256"])

    def test_a_file_without_a_block_fails_with_the_reason(self):
        import tifffile
        from lmproc.verify import ome_xml_write_check
        path = os.path.join(tempfile.mkdtemp(prefix="lmproc_test_"), "n.tif")
        tifffile.imwrite(path, np.zeros((8, 8), np.uint8), metadata=None)
        r = ome_xml_write_check(path, self.GIVEN)
        self.assertFalse(r["passed"])
        self.assertIn("no ImageDescription", r["error"])

    def test_a_block_altered_on_the_way_to_disk_fails_the_conversion(self):
        """convert_series with stand-ins for Bio-Formats: a writer that changes one byte of the OME-XML gives
        FAILED_VERIFICATION and the FAILED file name (the run then ends with exit code 1)."""
        import tifffile
        import types
        from unittest import mock
        from lmproc import convert as cv
        orig = tifffile.TiffWriter.write

        def altering_write(self_, *a, **kw):
            if kw.get("description") is not None:
                kw["description"] = kw["description"].replace(b"OME", b"OMX", 1)
            return orig(self_, *a, **kw)
        tmp = tempfile.mkdtemp(prefix="lmproc_test_")
        cfg = {"tiff": {"zlib_level": 6, "threads": 1, "tile": 512, "tile_above": 2048, "bigtiff_above_gb": 3.5},
               "render": {"max_png_px": 8192}}
        prov = types.SimpleNamespace(embed_ome_xml=lambda xml, rec, validate=None: xml, record=lambda *a, **k: {})
        ok = {"passed": True, "checks": {}}
        reps = {}
        for label, patch_write in (("undamaged", False), ("altered", True)):
            row = series_row(os.path.join(tmp, label), base="w")
            row.update(channels=json.dumps([dict(index=0, name="a"), dict(index=1, name="b")]), enrich="{}")
            with mock.patch.object(cv, "single_image_metadata", return_value=(None, None)), \
                    mock.patch.object(cv, "enrich_metadata", return_value={}), \
                    mock.patch.object(cv, "ome_xml_with_tiffdata", return_value=(self.GIVEN, True)), \
                    mock.patch.object(cv, "_prov", prov), \
                    mock.patch.object(cv, "final_names", return_value=["a", "b"]), \
                    mock.patch.object(cv, "verify_with_tifffile", return_value=dict(ok)), \
                    mock.patch.object(cv, "verify_with_bioformats", return_value=dict(ok)), \
                    mock.patch("lmproc.csmip.inherit_names", side_effect=lambda r, i, f, c, g: (c, None)), \
                    mock.patch.object(tifffile.TiffWriter, "write", altering_write if patch_write else orig):
                reps[label] = (row, cv.convert_series(_OneSeriesSource(), row, cfg, {}, {"lmproc": "test"}))
        row, rep = reps["undamaged"]
        self.assertEqual(rep["status"], "ok")
        w = rep["verification"]["ome_xml_write_check"]
        self.assertEqual(w["given_sha256"], w["read_back_sha256"])
        row, rep = reps["altered"]
        self.assertEqual(rep["status"], "FAILED_VERIFICATION")
        self.assertTrue(rep["output"].endswith(os.path.join("_failed", "w.ome.tif")))
        self.assertFalse(os.path.exists(row["out_tif"]))
        w = rep["verification"]["ome_xml_write_check"]
        self.assertFalse(w["passed"])
        self.assertNotEqual(w["given_sha256"], w["read_back_sha256"])


class WholeOmeXmlThroughBioFormats(unittest.TestCase):
    """With Java: a real conversion records equal hashes and every fact; each changed fact also fails the
    Bio-Formats read-back; a file without its last image file directory fails it although its blank last plane
    reads back as zeros."""

    @classmethod
    def setUpClass(cls):
        why = java_missing()
        if why:
            raise unittest.SkipTest(why)
        from lmproc.bf import Source, start_jvm
        from lmproc.convert import convert_series
        start_jvm("512m")
        cls.tmp = tempfile.mkdtemp(prefix="lmproc_test_")
        cls.src_path, _, _ = write_facts_source(cls.tmp)
        cfg = {"tiff": {"compression": "zlib", "zlib_level": 6, "threads": 2, "tile": 512,
                        "tile_above": 2048, "bigtiff_above_gb": 3.5}, "render": RENDER_CFG}
        with Source(cls.src_path) as src:
            cls.info = src.series_info(0)
            cls.src_facts = src.pixel_facts(0)
            row = series_row(os.path.join(cls.tmp, "out"), base="facts")
            row.update(channels=json.dumps(ch.classify_generic(cls.info)), enrich=json.dumps({}), path=cls.src_path)
            cls.rep = convert_series(src, row, cfg, {}, {"lmproc": "test"})

    def test_conversion_passes_and_records_the_new_checks(self):
        rep = self.rep
        ver = rep["verification"]
        self.assertEqual(rep["status"], "ok", json.dumps(ver, indent=1)[:3000])
        w = ver["ome_xml_write_check"]
        self.assertTrue(w["passed"])
        self.assertEqual(w["given_sha256"], w["read_back_sha256"])
        self.assertEqual(ver["bioformats_readback"]["checks"]["ifd_count"], [4, 4])
        for part in (ver["checks"], ver["bioformats_readback"]["checks"]):
            facts = part["pixel_facts"]
            self.assertEqual(facts["significant_bits"], {"expected": 12, "read_back": 12, "same": True})
            self.assertEqual(facts["time_increment_s"], {"expected": 2.0, "read_back": 2.0, "same": True})
            self.assertTrue(facts["units"]["z"]["same"])

    def test_each_wrong_fact_fails_the_bioformats_readback(self):
        from lmproc.convert import verify_with_bioformats
        from lmproc.verify import expected_pixel_facts
        want = expected_pixel_facts(self.src_facts, self.rep["physical_size_written"])
        hashes, names = self.rep["plane_sha256"], ["DIC", "GFP"]
        self.assertTrue(verify_with_bioformats(self.rep["output"], self.info, hashes, 24, names, None, want)["passed"])
        cases = {"dimension order": sub_attr("DimensionOrder", "XYZCT"),
                 "Z step": sub_attr("PhysicalSizeZ", "3.0"),
                 "time increment": sub_attr("TimeIncrement", "4.0"),
                 "unit of a physical size": sub_attr("PhysicalSizeZUnit", "nm"),
                 "unit of the time increment": sub_attr("TimeIncrementUnit", "ms"),
                 "significant bits": sub_attr("SignificantBits", "16")}
        for what, change in cases.items():
            with self.subTest(what):
                b = verify_with_bioformats(rewrite_xml(self.rep["output"], change), self.info, hashes, 24, names,
                                           None, want)
                self.assertFalse(b["passed"], what)

    def test_missing_last_directory_with_a_blank_last_plane_fails_the_bioformats_readback(self):
        import tifffile
        from lmproc.bf import Source
        from lmproc.convert import convert_series, verify_with_bioformats
        data = np.random.default_rng(9).integers(1, 255, size=(3, 16, 20), dtype=np.uint8)
        data[-1] = 0                                                          # the last plane is blank
        src_path = os.path.join(self.tmp, "blank_last.ome.tif")
        tifffile.imwrite(src_path, data, metadata={"axes": "ZYX", "PhysicalSizeX": 0.5, "PhysicalSizeY": 0.5})
        with Source(src_path) as src:
            info = src.series_info(0)
            row = series_row(os.path.join(self.tmp, "out_blank"), base="blank")
            row.update(channels=json.dumps(ch.classify_generic(info)), enrich=json.dumps({}), path=src_path)
            rep = convert_series(src, row, {"tiff": {"zlib_level": 6, "threads": 1, "tile": 512, "tile_above": 2048,
                                                     "bigtiff_above_gb": 3.5}, "render": RENDER_CFG},
                                 {}, {"lmproc": "test"})
        self.assertEqual(rep["status"], "ok")
        with tifffile.TiffFile(rep["output"]) as tf:
            planes, xml = [p.asarray() for p in tf.pages], tf.ome_metadata
        cut = os.path.join(tempfile.mkdtemp(prefix="lmproc_test_"), os.path.basename(rep["output"]))
        with tifffile.TiffWriter(cut, ome=False) as tw:                      # the same file without its last IFD
            for k, a in enumerate(planes[:-1]):
                tw.write(a, description=xml.encode("utf-8") if k == 0 else None, metadata=None,
                         contiguous=False, photometric="minisblack")
        b = verify_with_bioformats(cut, info, rep["plane_sha256"], info["size_y"], [None])
        self.assertEqual(b["checks"]["planes_identical"], [3, 3])      # the missing blank plane reads as zeros
        self.assertEqual(b["checks"]["ifd_count"], [2, 3])              # before: not counted, and the file passed
        self.assertFalse(b["passed"])



# ---------------------------------------------------------------------------------------------------------------
# Since after 1.1.0: an independent check of the pixel size
# ---------------------------------------------------------------------------------------------------------------
def las_x_image(dims):
    """A LAS X image element as liffile gives it (xml_element), with one DimensionDescription per
    (DimID, NumberOfElements, Length, Unit)."""
    import xml.etree.ElementTree as ET
    root = ET.Element("Element")
    d = ET.SubElement(ET.SubElement(ET.SubElement(ET.SubElement(root, "Data"), "Image"), "ImageDescription"),
                      "Dimensions")
    for dim_id, n, length, unit in dims:
        ET.SubElement(d, "DimensionDescription", DimID=str(dim_id), NumberOfElements=str(n), Origin="0",
                      Length=repr(length), Unit=unit, BitInc="0", BytesInc="1")
    return root


class VendorPixelSizeReaders(unittest.TestCase):
    """The vendor readers of the catalogue and the comparison (no Java)."""

    def test_a_lif_description_of_512_pixels_compares_as_ok_under_the_stated_convention(self):
        from lmproc.catalog import LIF_PIXEL_SIZE_CONVENTION, lif_vendor_pixel_size
        from lmproc.verify import check_pixel_size
        # 512 pixels of 0.2 um: LAS X stores the length from the first to the last element, 511 x 0.2 um
        v = lif_vendor_pixel_size(las_x_image([(1, 512, 511 * 0.2e-6, "m"), (2, 512, 511 * 0.2e-6, "m"),
                                               (3, 10, 9 * 1e-6, "m")]))
        self.assertAlmostEqual(v["x_um"], 0.2, places=12)
        self.assertEqual(v["convention"], LIF_PIXEL_SIZE_CONVENTION)
        self.assertAlmostEqual(v["z_um"], 1.0, places=12)
        info = {"physical_size_x_um": 0.2, "physical_size_y_um": 0.2, "physical_size_z_um": 1.0}
        chk = check_pixel_size(info, v, ".lif")
        self.assertEqual(chk["outcome"], "ok")
        self.assertEqual([chk["axes"][a]["outcome"] for a in "xyz"], ["ok", "ok", "ok"])
        # the other convention (length / N) differs by 1 / (N - 1), about 0.2 % at 512 pixels: a mismatch
        other = dict(v, x_um=511 * 0.2 / 512, y_um=511 * 0.2 / 512)
        chk = check_pixel_size(info, other, ".lif")
        self.assertEqual(chk["outcome"], "mismatch")
        self.assertAlmostEqual(chk["axes"]["x"]["relative_difference"], 1 / 512, places=9)

    def test_lif_descriptions_that_give_no_value(self):
        from lmproc.catalog import lif_vendor_pixel_size
        v = lif_vendor_pixel_size(las_x_image([(1, 1, 0.0, "m")]))                 # one X element, nothing else
        self.assertNotIn("x_um", v)
        self.assertIn("element", v["not_checked"]["x"])
        self.assertIn("no Y, Z or T", v["not_checked"]["y"])
        v = lif_vendor_pixel_size(las_x_image([(1, 64, 1.0, "Ks"), (2, 64, -1e-5, "m")]))
        self.assertIn("unit", v["no_length"]["x"])
        self.assertIn("not positive", v["not_checked"]["y"])

    def test_an_xz_scan_takes_its_y_from_z_as_bio_formats_does(self):
        """Bio-Formats 8.0.0 takes the image Y from the first of DimID 2, 3 and 4 in the listed order (XZ and XT
        scans). The numbers are those of the XZ scan 'xzy' of the public file xz-example.lif (dimensions listed
        X, Z, Y), whose image Y Bio-Formats gives as 0.1402787401574803 um."""
        from lmproc.catalog import lif_vendor_pixel_size
        from lmproc.verify import check_pixel_size
        v = lif_vendor_pixel_size(las_x_image([(1, 128, 1.781554e-05, "m"), (3, 128, 1.781540e-05, "m"),
                                               (2, 23, 5.039354e-06, "m")]))
        self.assertIn("XZ", v["y_dimension"])
        self.assertAlmostEqual(v["y_um"], 1.781540e-05 * 1e6 / 127, places=15)
        chk = check_pixel_size({"physical_size_x_um": 0.14027984251968503, "physical_size_y_um": 0.1402787401574803,
                                "physical_size_z_um": None}, v, ".lif")
        self.assertEqual(chk["outcome"], "ok")
        self.assertIn("XZ", chk["y_dimension"])
        # taking DimID 2 (the stack axis of this scan) as Y would give 5.039354e-06 m / 22: 39 % off
        self.assertNotAlmostEqual(v["y_um"], 5.039354e-06 * 1e6 / 22, places=3)
        v = lif_vendor_pixel_size(las_x_image([(1, 64, 1e-5, "m"), (4, 20, 10.07, "s")]))     # XT scan
        self.assertIn("XT scan", v["no_length"]["y"])
        self.assertNotIn("y_um", v)
        v = lif_vendor_pixel_size(las_x_image([(1, 64, 1e-5, "m"), (2, 64, 1e-5, "m"), (3, 5, 4e-6, "m")]))
        self.assertEqual(v["y_dimension"], "DimID 2 (Y)")                       # an XY image: Y is DimID 2

    def test_the_tolerance_is_measured_or_provisional(self):
        from lmproc.verify import (PIXEL_SIZE_REL_TOLERANCE, check_pixel_size, pixel_size_tolerance)
        for ext in (".LIF", ".vsi", ".czi", ".nd2", ".lsm", ".oif", ".oib", ".oir"):
            tol, why = pixel_size_tolerance(ext)
            self.assertEqual(tol, 1e-9)
            self.assertIn("measured", why)
        self.assertNotIn("TODO", pixel_size_tolerance(".lif")[1])
        why_vsi = pixel_size_tolerance(".vsi")[1]                                  # the reason says what was measured
        self.assertIn("files that are not public", why_vsi)
        self.assertNotIn("no public .vsi", why_vsi)                                # public .vsi files exist
        self.assertIn("licence of these files was not established", why_vsi)
        self.assertIn("TODO", why_vsi)
        tol, why = pixel_size_tolerance(".tif")                                    # a format without a measurement
        self.assertEqual(tol, PIXEL_SIZE_REL_TOLERANCE)
        self.assertIn("TODO", why)
        info = {"physical_size_x_um": 0.5, "physical_size_y_um": 0.5, "physical_size_z_um": None}
        near = {"x_um": 0.5 * (1 + 1e-6), "y_um": 0.5}             # 1e-6: beyond the measured tolerances
        self.assertEqual(check_pixel_size(info, near, ".lif")["outcome"], "mismatch")
        self.assertEqual(check_pixel_size(info, near, ".vsi")["outcome"], "mismatch")
        self.assertEqual(check_pixel_size(info, near, ".tif")["outcome"], "ok")
        chk = check_pixel_size(info, near, ".lif", tolerance=1e-3)
        self.assertEqual((chk["outcome"], chk["tolerance_relative"], chk["tolerance_reason"]),
                         ("ok", 1e-3, "given by the caller"))
        # rounding of the size measured on the public files (2e-16) is within the .lif tolerance
        self.assertEqual(check_pixel_size(info, {"x_um": 0.5 * (1 + 2e-16), "y_um": 0.5}, ".lif")["outcome"], "ok")

    def test_vsi_calibration_is_returned_whenever_present_and_fills_only_an_empty_field(self):
        from lmproc.catalog import vsi_enrichment
        smd = {"Calibration": "0.3225, 0.3226", "Calibration units": "10^-6m, 10^-6m"}
        e = vsi_enrichment({"physical_size_x_um": 0.32, "physical_size_z_um": None, "size_z": 1}, smd)
        self.assertEqual((e["vendor_pixel_size"]["x_um"], e["vendor_pixel_size"]["y_um"]), (0.3225, 0.3226))
        self.assertNotIn("physical_size_x_um", e)                   # Bio-Formats has X: nothing is filled
        e = vsi_enrichment({"physical_size_x_um": None, "physical_size_z_um": None, "size_z": 1}, smd)
        self.assertEqual((e["physical_size_x_um"], e["physical_size_y_um"]), (0.3225, 0.3226))   # as before

    def test_the_unit_of_a_vsi_calibration_is_read(self):
        """Bio-Formats 8.0.0 takes the number for micrometres, whatever the unit (KNOWN_ISSUES 146)."""
        from lmproc.catalog import vsi_enrichment
        info = {"physical_size_x_um": 322.5, "physical_size_z_um": 200.0, "size_z": 5}
        for unit, um in (("10^-6m^1", 1.0), ("10^-9m^1", 1e-3), ("10^-3m^1", 1e3), ("m", 1e6)):
            v = vsi_enrichment(info, {"Calibration": "(322.5, 322.5)", "Calibration units": unit, "Z incrementValue": "-200.0",
                                      "Z incrementUnits": unit})["vendor_pixel_size"]
            self.assertEqual((v["x_um"], v["y_um"], v["z_um"]), (322.5 * um, 322.5 * um, 200.0 * um), unit)
        for unit in ("pixel", "s", ""):
            v = vsi_enrichment(info, {"Calibration": "(322.5, 322.5)", "Calibration units": unit})["vendor_pixel_size"]
            self.assertEqual(sorted(v["no_length"]), ["x", "y"], unit)
            self.assertNotIn("x_um", v)
        # an empty Z is filled from the number and its unit, never from the digits of the unit
        empty = {**info, "physical_size_z_um": None}
        self.assertEqual(vsi_enrichment(empty, {"Z incrementValue": "200", "Z incrementUnits": "10^-9m^1"})["physical_size_z_um"], 0.2)
        self.assertNotIn("physical_size_z_um", vsi_enrichment(empty, {"Z incrementValue": "200", "Z incrementUnits": "pixel"}))

    def test_z_of_a_lif_is_compared_only_with_the_planes_that_it_describes(self):
        from lmproc.catalog import lif_size_of_series, lif_vendor_pixel_size
        from lmproc.verify import check_pixel_size
        stated = lif_vendor_pixel_size(las_x_image([(1, 64, 63e-7, "m"), (2, 64, 63e-7, "m"), (3, 10, -9e-6, "m")]))
        info = {"physical_size_x_um": 0.1, "physical_size_y_um": 0.1, "physical_size_z_um": 1.0000004, "size_z": 10}
        self.assertEqual(check_pixel_size(info, lif_size_of_series(stated, info), ".lif")["axes"]["z"]["outcome"], "ok")
        info["physical_size_z_um"] = 0.9                                     # length / N
        self.assertEqual(check_pixel_size(info, lif_size_of_series(stated, info), ".lif")["axes"]["z"]["outcome"], "mismatch")
        for planes, why in ((1, "a single plane"), (4, "describes 10 planes")):
            v = lif_size_of_series(stated, {**info, "size_z": planes})
            self.assertNotIn("z_um", v)
            self.assertIn(why, v["not_checked"]["z"])

    def test_every_outcome_of_the_comparison(self):
        from lmproc.verify import check_pixel_size, pixel_size_tolerance
        info = {"physical_size_x_um": 0.5, "physical_size_y_um": 0.5, "physical_size_z_um": None}
        tol = pixel_size_tolerance(".vsi")[0]
        vendor = {"x_um": 0.5 * (1 + tol / 2), "y_um": 0.52, "source": "s", "convention": "c"}
        chk = check_pixel_size(info, vendor, ".vsi")
        self.assertEqual((chk["axes"]["x"]["outcome"], chk["axes"]["y"]["outcome"]), ("ok", "mismatch"))
        self.assertEqual(chk["outcome"], "mismatch")
        self.assertEqual((chk["axes"]["y"]["bioformats_um"], chk["axes"]["y"]["vendor_um"]), (0.5, 0.52))
        self.assertEqual(chk["tolerance_reason"], pixel_size_tolerance(".vsi")[1])
        chk = check_pixel_size(info, None, ".czi")
        self.assertEqual(chk["outcome"], "not_checked")
        self.assertIn("no vendor value", chk["axes"]["x"]["reason"])
        chk = check_pixel_size(dict(info, physical_size_x_um=None), {"x_um": 0.5, "y_um": 0.5}, ".vsi")
        self.assertEqual(chk["axes"]["x"]["outcome"], "not_checked")
        self.assertEqual(chk["outcome"], "ok")

    def test_the_policy_key_is_checked_and_defaults_to_refuse(self):
        import yaml
        from lmproc import cli
        from lmproc.verify import PIXEL_SIZE_POLICIES
        self.assertEqual(cli.PIXEL_SIZE_POLICIES, PIXEL_SIZE_POLICIES)
        repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        with open(os.path.join(repo, "config", "lmproc", "pipeline.example.yaml"), encoding="utf8") as fh:
            tpl = yaml.safe_load(fh)
        self.assertEqual(tpl["convert"]["on_pixel_size_mismatch"], "refuse")
        with tempfile.TemporaryDirectory() as tmp:
            c = dict(tpl, sources=[tmp], output_root=os.path.join(tmp, "o"), work_dir=os.path.join(tmp, "w"),
                     config_dir=os.path.join(tmp, "c"), timezone="Etc/GMT+8", convert={"on_pixel_size_mismatch": "ask"})
            with self.assertRaises(cli.ConfigError) as e:
                cli.check_config(c, repo)
            self.assertIn("on_pixel_size_mismatch", str(e.exception))

    def test_the_conversion_table_has_both_values_and_the_outcome(self):
        from lmproc.report import _pixel_size_check_columns
        cols = _pixel_size_check_columns({"outcome": "mismatch", "policy": "refuse", "axes": {
            "x": {"bioformats_um": 0.5, "vendor_um": 0.52, "relative_difference": 0.02 / 0.52}}})
        self.assertEqual((cols["pixel_size_check"], cols["pixel_size_x_vendor_um"]), ("mismatch", 0.52))
        self.assertEqual(_pixel_size_check_columns(None)["pixel_size_check"], "not recorded")


class IndependentPixelSizeThroughConvert(unittest.TestCase):
    """convert_series and `python -m lmproc --steps convert` through Bio-Formats on a synthetic source of 0.5 um
    pixels, with a vendor value in the catalogue row that agrees (0.5) or disagrees (0.52)."""

    @classmethod
    def setUpClass(cls):
        why = java_missing()
        if why:
            raise unittest.SkipTest(why)
        import tifffile
        from lmproc.bf import start_jvm
        start_jvm("512m")
        cls.tmp = tempfile.mkdtemp(prefix="lmproc_test_")                   # rule: nothing is deleted
        cls.data = np.random.default_rng(9).integers(0, 255, size=(2, 24, 30), dtype=np.uint8)
        cls.src = os.path.join(cls.tmp, "src", "px.ome.tif")
        os.makedirs(os.path.dirname(cls.src))
        tifffile.imwrite(cls.src, cls.data, metadata={"axes": "CYX", "PhysicalSizeX": 0.5, "PhysicalSizeY": 0.5,
                                                      "Channel": {"Name": ["DIC", "GFP"]}})

    @staticmethod
    def vendor(v):
        return {"x_um": v, "y_um": v, "source": "test", "convention": "per pixel", "not_checked": {"z": "test"}}

    def convert(self, base, enrich, policy=None):
        from lmproc.bf import Source
        from lmproc.convert import convert_series
        cfg = {"tiff": {"compression": "zlib", "zlib_level": 6, "threads": 2, "tile": 512, "tile_above": 2048,
                        "bigtiff_above_gb": 3.5}, "render": RENDER_CFG}
        if policy:
            cfg["convert"] = {"on_pixel_size_mismatch": policy}
        with Source(self.src) as src:
            info = src.series_info(0)
            row = series_row(os.path.join(self.tmp, "out", base), base=base)
            row.update(channels=json.dumps(ch.classify_generic(info)), enrich=json.dumps(enrich), path=self.src,
                       ext=".vsi")
            return convert_series(src, row, cfg, {}, {"lmproc": "test"})

    def written(self, rep):
        import tifffile
        with tifffile.TiffFile(rep["output"]) as tf:
            facts = ome_xml_facts(tf.ome_metadata)
        pm = json.loads(bytes(np.load(rep["projection"]["file"])["meta"]).decode())
        return facts["physical_um"]["x"], pm["physical_size_x_um"], pm["physical_size_x_source"]

    def test_agreeing_values_are_ok(self):
        rep = self.convert("agree", {"vendor_pixel_size": self.vendor(0.5)})
        chk = rep["verification"]["pixel_size_check"]
        self.assertEqual((rep["status"], chk["outcome"], chk["refused"]), ("ok", "ok", False))

    def test_disagreeing_values_with_refuse_fail_and_record_both_values(self):
        rep = self.convert("refuse", {"vendor_pixel_size": self.vendor(0.52)})
        self.assertEqual(rep["status"], "FAILED_VERIFICATION")
        self.assertTrue(rep["output"].endswith(os.path.join("_failed", "refuse.ome.tif")))
        chk = rep["verification"]["pixel_size_check"]
        self.assertEqual((chk["outcome"], chk["policy"], chk["refused"]), ("mismatch", "refuse", True))
        self.assertEqual((chk["axes"]["x"]["bioformats_um"], chk["axes"]["x"]["vendor_um"]), (0.5, 0.52))
        # the pixels themselves were verified
        self.assertEqual(rep["verification"]["checks"]["planes_identical"], [2, 2])

    def test_ome_and_vendor_keep_the_chosen_value_in_the_ome_xml_and_for_the_scale_bar(self):
        rep = self.convert("ome", {"vendor_pixel_size": self.vendor(0.52)}, policy="ome")
        self.assertEqual(rep["status"], "ok", json.dumps(rep["verification"], indent=1)[:2000])
        xml_x, bar_x, src = self.written(rep)
        self.assertTrue(_same_size(xml_x, 0.5) and _same_size(bar_x, 0.5))
        self.assertEqual(src, "bioformats")
        rep = self.convert("vendor", {"vendor_pixel_size": self.vendor(0.52)}, policy="vendor")
        self.assertEqual(rep["status"], "ok", json.dumps(rep["verification"], indent=1)[:2000])
        xml_x, bar_x, src = self.written(rep)
        self.assertTrue(_same_size(xml_x, 0.52) and _same_size(bar_x, 0.52))
        self.assertEqual(src, "vendor_on_mismatch")
        self.assertIn("Pixels.PhysicalSizeX(replaced on mismatch)", rep["enriched"])

    def test_no_vendor_value_is_not_checked_and_converts_as_before(self):
        rep = self.convert("none", {})
        chk = rep["verification"]["pixel_size_check"]
        self.assertEqual((rep["status"], chk["outcome"]), ("ok", "not_checked"))
        xml_x, bar_x, src = self.written(rep)
        self.assertTrue(_same_size(xml_x, 0.5) and _same_size(bar_x, 0.5))

    def test_exit_code_0_when_the_values_agree_and_1_with_refuse_on_a_mismatch(self):
        import contextlib
        import io
        import pandas as pd
        import yaml
        from lmproc import cli
        from lmproc.bf import Source
        from test_cli_strict import filled
        with Source(self.src) as src:
            info = src.series_info(0)
        codes = {}
        for label, value in (("agree", 0.5), ("disagree", 0.52)):
            run = os.path.join(self.tmp, "run_" + label)
            os.makedirs(run)
            cfg = filled(run)
            cfg["tiff"]["threads"] = 2
            os.makedirs(cfg["work_dir"])
            row = series_row(cfg["output_root"], base="px_" + label)
            row.update(channels=json.dumps(ch.classify_generic(info)), path=self.src, ext=".vsi",
                       enrich=json.dumps({"vendor_pixel_size": self.vendor(value)}), action="convert",
                       series_class="raw", derived_rule="", parent_acquisition="", name=info["name"])
            pd.DataFrame([row]).to_csv(os.path.join(cfg["work_dir"], "catalog_series.csv"), index=False)
            cfg_path = os.path.join(run, "pipeline.yaml")
            with open(cfg_path, "w", encoding="utf8") as fh:
                yaml.safe_dump(cfg, fh)
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                codes[label] = cli.main(["--config", cfg_path, "--steps", "convert"])
            meta = os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "meta",
                                f"px_{label}.conversion.json")
            with open(meta, encoding="utf8") as fh:
                rec = json.load(fh)
            self.assertEqual(rec["verification"]["pixel_size_check"]["outcome"],
                             "ok" if label == "agree" else "mismatch")
        self.assertEqual(codes, {"agree": 0, "disagree": 1})


class PixelSizeAgreementTool(unittest.TestCase):
    """lmproc.tools.pixel_size_agreement: the measurement behind the tolerance (no Java; catalogue tables only)."""

    SECRET = "Secret_sample_name"

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pxagree_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def catalog(self, rows, name="catalog_series.csv"):
        import pandas as pd
        base = dict(series=0, name=self.SECRET, action="convert", series_class="", physical_size_y_um=0.5)
        recs = []
        for i, r in enumerate(rows):
            rec = dict(base, series=i, path=os.path.join(self.tmp, f"{self.SECRET}_{i}{r.get('ext', '.lif')}"))
            rec.update(r)
            v = rec.pop("vendor", None)
            rec["enrich"] = json.dumps({"vendor_pixel_size": v if isinstance(v, dict) else {"x_um": v, "y_um": 0.5}} if v is not None else {})
            recs.append(rec)
        p = os.path.join(self.tmp, name)
        pd.DataFrame(recs).to_csv(p, index=False)
        return p

    def run_tool(self, *argv):
        import contextlib
        import io
        from lmproc.tools import pixel_size_agreement as tool
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            code = tool.main(list(argv))
        return code, buf.getvalue()

    def test_agreeing_values_exit_0_and_the_summary_names_no_file_image_or_value(self):
        cat = self.catalog([dict(ext=".lif", physical_size_x_um=0.5, vendor=0.5 * (1 + 2e-16)),
                            dict(ext=".vsi", physical_size_x_um=0.32, vendor=0.32 * (1 + 3e-13)),
                            dict(ext=".lif", physical_size_x_um=10000.0, vendor=1e6, action="skip:lasx_derived"),
                            dict(ext=".lif", physical_size_x_um=0.5)])               # no vendor value
        out = os.path.join(self.tmp, "out")
        code, printed = self.run_tool("--catalog", cat, "--out", out)
        self.assertEqual(code, 0, printed)                     # the derived mismatch is not a series to convert
        self.assertIn("AGREE", printed)
        with open(os.path.join(out, "pixel_size_agreement_summary.json"), encoding="utf-8") as fh:
            text = fh.read()
        for private in (self.SECRET, self.tmp, "0.32", "10000"):
            self.assertNotIn(private, text)
            self.assertNotIn(private, printed)
        summary = {(g["format"], g["group"]): g for g in json.loads(text)["groups"]}
        lif = summary[(".lif", "to convert")]
        self.assertEqual((lif["series"], lif["series_compared"], lif["format_tolerance"]), (2, 1, 1e-9))
        self.assertEqual(lif["series_above"]["1e-12"], 0)
        self.assertEqual(summary[(".vsi", "to convert")]["series_above"], {"1e-12": 0, "1e-09": 0, "1e-06": 0,
                                                                           "0.0001": 0, "0.001": 0})
        derived = summary[(".lif", "not converted")]
        self.assertEqual(derived["outcomes_at_format_tolerance"], {"mismatch": 1})
        self.assertEqual(derived["series_above"]["0.001"], 1)
        self.assertIn("within 0.001: no (1 above)", printed)
        self.assertNotIn("largest relative difference", printed)
        code, printed = self.run_tool("--catalog", cat, "--out", out, "--print-values")
        self.assertIn("largest relative difference", printed)
        self.assertTrue(os.path.isdir(os.path.join(out, "_superseded")))    # the first outputs were moved aside
        import pandas as pd
        rows = pd.read_csv(os.path.join(out, "pixel_size_agreement.csv"))
        self.assertEqual(len(rows), 4)
        self.assertEqual(sorted(rows.outcome), ["mismatch", "not_checked", "ok", "ok"])

    def test_a_mismatch_or_nothing_measured_exits_1_and_wrong_input_exits_2(self):
        out = os.path.join(self.tmp, "out")
        cat = self.catalog([dict(ext=".lif", physical_size_x_um=0.5, vendor=0.5 * 511 / 512)])
        code, printed = self.run_tool("--catalog", cat, "--out", out)
        self.assertEqual(code, 1)
        self.assertIn("MISMATCH: 1 series", printed)
        cat = self.catalog([dict(ext=".czi", physical_size_x_um=0.5)], name="none.csv")
        code, printed = self.run_tool("--catalog", cat, "--out", out)
        self.assertEqual(code, 1)
        self.assertIn("NOT VERIFIED", printed)
        # a value that can only show an error (a level of an .ims, without h5py) agrees with nothing
        only = dict(x_um=0.5, y_um=0.5, only_differs={"x": "not read", "y": "not read"})
        for x, says in ((0.5, "NOT VERIFIED"), (0.25, "MISMATCH: 1 series")):
            cat = self.catalog([dict(ext=".ims", physical_size_x_um=x, vendor=only)], name=f"level_{x}.csv")
            code, printed = self.run_tool("--catalog", cat, "--out", out)
            self.assertEqual((code, says in printed), (1, True), printed)
        repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self.assertEqual(self.run_tool("--catalog", cat, "--out", os.path.join(repo, "px_out"))[0], 2)
        self.assertFalse(os.path.exists(os.path.join(repo, "px_out")))
        bad = os.path.join(self.tmp, "bad.csv")
        with open(bad, "w", encoding="utf-8") as fh:
            fh.write("path,series\nx.lif,0\n")
        self.assertEqual(self.run_tool("--catalog", bad, "--out", out)[0], 2)
        self.assertEqual(self.run_tool("--catalog", cat, "--out", out, "--tolerances", "0,1e-9")[0], 2)


if __name__ == "__main__":
    unittest.main()
