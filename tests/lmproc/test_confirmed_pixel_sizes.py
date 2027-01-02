# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of what LmProc says of the pixel size behind each scale bar (since 1.4.1).

Purpose
    A pixel size that nothing confirmed, or that is wrong, cannot be seen in a picture. So
      * every converted image is "confirmed" by a second reading of its file, or named as NOT COMPARED: in run.log, in conversion_log.csv,
        in scale_bars.csv and in the text of each PNG;
      * an image that an earlier version converted with another pixel size than its file states is not "ok" any more: `convert` makes it
        again, and no other step makes a picture of it until then.
Inputs
    one small OME-TIFF with pixels of 0.5 um, written here (no microscope data), and made second readings in the catalogue
How to run
    python -m unittest discover -s tests/lmproc        (the tests that need Java skip themselves without it)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
import pandas as pd
import yaml
from PIL import Image
from PIL.PngImagePlugin import PngInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_cli_strict import filled  # noqa: E402
from test_failed_conversions import java_missing, series_row  # noqa: E402

from improc import cli as improc_cli, provenance as pv  # noqa: E402
from lmproc import channels as ch, cli  # noqa: E402
from lmproc import convert as cv  # noqa: E402
from lmproc import verify as V  # noqa: E402
from lmproc.czi_pixel_size import PICTURE  # noqa: E402


def second_reading(um, **more):
    return {"vendor_pixel_size": {"x_um": um, "y_um": um, "source": "a second reader", "convention": "per pixel",
                                  "not_checked": {"z": "test"}, **more}}


class WhatTheCheckSays(unittest.TestCase):
    def said(self, bf, vendor, written=None, ext=".czi"):
        check = V.check_pixel_size({"physical_size_x_um": bf, "physical_size_y_um": bf}, vendor and vendor["vendor_pixel_size"], ext)
        return V.bar_size_check(check, written or {"x": {"um": bf, "source": "bioformats" if bf else "none"}})

    def test_each_outcome(self):
        self.assertEqual(self.said(0.5, second_reading(0.5)), (V.SIZE_CONFIRMED, "equal to a second reader"))
        self.assertEqual(self.said(0.143, second_reading(0.14282), ext=".ims")[0], V.SIZE_MISMATCH)                  # 0.13 %; 1.4.0 accepted 5 %
        self.assertEqual(self.said(0.5, second_reading(5.0))[0], V.SIZE_MISMATCH)
        self.assertEqual(self.said(0.5, second_reading(5.0), {"x": {"um": 5.0, "source": "vendor_on_mismatch"}})[0], V.SIZE_REPLACED)
        self.assertEqual(self.said(None, None)[0], V.SIZE_NONE)
        self.assertEqual(self.said(None, second_reading(5.0), {"x": {"um": 5.0, "source": "vendor"}})[0], V.SIZE_NOT_COMPARED)
        self.assertEqual(V.bar_size_check(None, None)[0], V.SIZE_CHECK_NOT_RECORDED)          # a record of 1.1.0 or before

    def test_without_a_second_reading_the_reason_is_given(self):
        got = self.said(0.5, second_reading(None, x_um=None, not_checked={"x": "a line scan"}))
        self.assertEqual(got, (V.SIZE_NOT_COMPARED, "a line scan"))
        self.assertEqual(self.said(0.5, None)[0], V.SIZE_NOT_COMPARED)

    def test_a_size_of_exactly_one_micrometre_gets_a_remark(self):
        """The default of programs that write a file without knowing a size; it can also be true, so it stays."""
        for x, y, remark in ((1.0, 1.0, True), (1.0, 0.5, False), (1.0, None, False), (1.0000001, 1.0000001, False)):
            with self.subTest(x=x, y=y):
                outcome, text = self.said(x, second_reading(x), {"x": {"um": x, "source": "bioformats"}, "y": {"um": y, "source": "bioformats"}})
                self.assertEqual((outcome, V.ONE_UM in text), (V.SIZE_CONFIRMED, remark))

    def test_an_odd_size_gets_a_remark(self):
        """Known issue 354: one damaged digit in the file is in both readings, so the size is "confirmed"."""
        for x, y, remark in ((6e6, 6e6, V.NO_MICROSCOPE), (0.2, 6e6, V.NO_MICROSCOPE), (0.0009, 0.0009, V.NO_MICROSCOPE), (0.17, 0.77, V.NOT_SQUARE), (0.103, 0.1, V.NOT_SQUARE),
                             (0.1005, 0.1, ""), (0.001, 0.001, ""), (1000.0, 1000.0, ""), (0.2, None, ""), (None, None, "")):
            with self.subTest(x=x, y=y):
                self.assertTrue(V.odd_size(x, y).startswith(remark) and bool(V.odd_size(x, y)) == bool(remark), V.odd_size(x, y))
                if x:
                    outcome, text = self.said(x, second_reading(x), {"x": {"um": x, "source": "bioformats"}, "y": {"um": y, "source": "bioformats"}})
                    self.assertEqual((outcome, f"; {remark}" in text if remark else "; " not in text), (V.SIZE_CONFIRMED, True))

    def test_the_resolution_of_a_screen_is_no_pixel_size(self):
        """72 and 96 dots per inch, which programs write into a file when they know no size, with or without a second reading."""
        for um, outcome in ((25400 / 72, "no_length"), (352.77734375, "no_length"), (25400 / 96, "no_length"), (352.0, "ok"), (0.5, "ok")):
            for vendor in (None, second_reading(um)["vendor_pixel_size"]):
                with self.subTest(um=um, vendor=bool(vendor)):
                    sizes = {"physical_size_x_um": um, "physical_size_y_um": um, "physical_size_z_um": 1.0}
                    axes = V.check_pixel_size(sizes, vendor, ".ims")["axes"]
                    self.assertEqual(axes["x"]["outcome"], outcome if vendor or outcome != "ok" else "not_checked")
                    self.assertEqual(axes["z"]["outcome"], "not_checked")
                    self.assertEqual("resolution of a screen" in axes["x"]["reason"], outcome == "no_length")

    def test_the_resolution_of_a_screen_in_whole_pixels_per_metre_or_centimetre(self):
        """TIFF holds pixels per centimetre and PNG and BMP pixels per metre, often as whole numbers. Print resolutions (300 dots per inch) can be
        the true size of a scan and stay, like the sizes of slide photos (35.5 to 46.6 um in the public files)."""
        for um in (1e6 / 2835, 1e6 / 2834, 1e6 / 3780, 1e6 / 3779, 1e4 / 28.35, 1e4 / 28, 1e4 / 38):
            with self.subTest(um=um):
                self.assertIn("resolution of a screen", V.screen_resolution(um))
        for um in (352.0, 353.0, 357.0, 263.0, 264.0, 265.0, 25400 / 100, 25400 / 300, 25400 / 600, 35.5125, 46.6, 1.0, None):
            with self.subTest(um=um):
                self.assertEqual(V.screen_resolution(um), "")

    def test_a_stated_size_that_is_the_resolution_of_a_screen_is_none_either(self):
        """In a file whose unit Bio-Formats does not know, only the second reading has this number; the policy `vendor` wrote it."""
        sizes = {"physical_size_x_um": 0.264583, "physical_size_y_um": 0.264583, "physical_size_z_um": 1.0}
        axes = V.check_pixel_size(sizes, second_reading(25400 / 96)["vendor_pixel_size"], ".ims")["axes"]
        self.assertEqual((axes["x"]["outcome"], axes["y"]["outcome"]), ("no_length", "no_length"))

    def test_the_smaller_levels_of_such_an_image_have_no_size_either(self):
        """An .ims gives each smaller level as an image of its own, with 2, 4 or 8 times the resolution of the screen."""
        from lmproc.catalog import ims_pixel_size

        def info(series, n, z, um, um_z):
            return dict(series=series, size_x=n, size_y=n, size_z=z, physical_size_x_um=um, physical_size_y_um=um, physical_size_z_um=um_z)

        for um, um_z, x, z in ((25400 / 72, 25400 / 72, "no_length", "no_length"), (25400 / 96, 2.0, "no_length", "ok"), (0.5, 2.0, "ok", "ok")):
            extent = {"um_per_unit": 1.0, "x": 1024 * um, "y": 1024 * um, "z": 48 * um_z}
            full = info(0, 1024, 48, um, um_z)
            for level in (info(1, 512, 48, 2 * um, um_z), info(2, 128, 24, 8 * um, 2 * um_z)):
                with self.subTest(um=um, level=level["series"]):
                    axes = V.check_pixel_size(level, ims_pixel_size(level, extent, full), ".ims")["axes"]
                    self.assertEqual({ax: a["outcome"] for ax, a in axes.items()}, {"x": x, "y": x, "z": z})


class OrderOfVersions(unittest.TestCase):
    def test_a_development_version_comes_after_the_release_before_it(self):
        """What `convert` and `report` ask of the version in a record ("was it before 1.4.1?") must have the same answer for a development version."""
        order = [cv.version_of_record({"versions": {"lmproc": v}}) for v in ("", "1.3.1", "1.4.0", "1.4.1", "1.4.2", "1.5.0.dev0")]
        self.assertEqual(order, sorted(set(order)))
        self.assertGreater(order[-1], cv.SIZES_COMPARED_SINCE)


class ThroughTheCommandLine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = java_missing()
        if why:
            raise unittest.SkipTest(why)
        import tifffile
        from lmproc.bf import Source, start_jvm
        start_jvm("512m")
        cls.tmp = tempfile.mkdtemp(prefix="lmproc_test_")                   # rule: nothing is deleted
        cls.data = np.random.default_rng(9).integers(0, 255, size=(2, 120, 200), dtype=np.uint8)
        cls.first = os.path.join(cls.tmp, "first.ome.tif")
        tifffile.imwrite(cls.first, cls.data, metadata={"axes": "CYX", "PhysicalSizeX": 0.5, "PhysicalSizeY": 0.5,
                                                        "Channel": {"Name": ["DIC", "GFP"]}})
        with Source(cls.first) as src:
            cls.info = src.series_info(0)

    def archive(self, name, policy=None):
        """A configuration, and a source file of its own that can be taken away."""
        self.run_dir = os.path.join(self.tmp, name)
        self.cfg = filled(self.run_dir)
        self.cfg["tiff"]["threads"] = 2
        if policy:
            self.cfg.setdefault("convert", {})["on_pixel_size_mismatch"] = policy
        for d in (self.cfg["work_dir"], self.cfg["config_dir"], os.path.join(self.run_dir, "src")):
            os.makedirs(d)
        self.src = os.path.join(self.run_dir, "src", "image.ome.tif")
        with open(self.first, "rb") as a, open(self.src, "wb") as b:
            b.write(a.read())

    def lmproc(self, steps, enrich, *more, version="1.4.1"):
        """(exit code, run.log of this run) of the command line with this second reading in the catalogue, which this version of ImProc wrote."""
        self.row = row = series_row(self.cfg["output_root"])
        row.update({k: v for k, v in self.info.items() if not isinstance(v, (dict, list))})
        row.update(channels=json.dumps(ch.classify_generic(self.info)), path=self.src, ext=".czi", enrich=json.dumps(enrich), action="convert",
                   series_class="raw", derived_rule="", parent_acquisition="", name=self.info["name"], root=self.run_dir, rel="image.ome.tif",
                   file_class="raw", acq_local_date="2030-01-01", date_source="test", session="s")
        row["catalog_version"] = version
        if not version:                                                                # 1.4.0 and before: no such column
            del row["catalog_version"]
        pd.DataFrame([row]).to_csv(os.path.join(self.cfg["work_dir"], "catalog_series.csv"), index=False)
        path = os.path.join(self.run_dir, "pipeline.yaml")
        with open(path, "w", encoding="utf8") as fh:
            yaml.safe_dump(self.cfg, fh)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main(["--config", path, "--steps", steps, *more])
        return code, out.getvalue()

    def pngs(self):
        d = self.row["out_png_dir"]
        return sorted(f for f in os.listdir(d) if f.endswith(".png")) if os.path.isdir(d) else []

    def written(self):
        import tifffile
        with tifffile.TiffFile(self.row["out_tif"]) as tf:
            return cv.ome_xml_facts(tf.ome_metadata)["physical_um"]["x"]

    def test_a_confirmed_size_and_one_that_nothing_confirmed(self):
        from PIL import Image
        for name, enrich, said in (("yes", second_reading(0.5), V.SIZE_CONFIRMED), ("no", {}, V.SIZE_NOT_COMPARED)):
            with self.subTest(name):
                self.archive("confirmed_" + name)
                code, log = self.lmproc("convert,render", enrich)
                self.assertEqual(code, 0, log)
                self.assertEqual("WARNING convert: the pixel size of 1 image(s) could not be confirmed" in log, name == "no", log)
                self.assertIn(f"confirmed by a second reading of the file {int(name == 'yes')}, not compared {int(name == 'no')}", log)
                bars = pd.read_csv(os.path.join(self.cfg["work_dir"], "scale_bars.csv"))
                self.assertEqual(set(bars.pixel_size_x_check), {said})
                for f in self.pngs():
                    self.assertTrue(Image.open(os.path.join(self.row["out_png_dir"], f)).text["PixelSize_check"].startswith(said + ": "))
                self.assertEqual(cv.recorded_bar_size_check(self.row)[0], said)
                # the second run says the same of the image that is already done
                again = self.lmproc("convert", enrich)[1]
                self.assertIn("already done 1", again)
                self.assertEqual("could not be confirmed" in again, name == "no", again)

    def test_what_the_record_calls_confirmed_is_said_in_the_words_of_this_version(self):
        """1.4.0 did not say that the values of an .ims fix its size to 1 % only, and `report` repeated its words over an archive of 1.4.0."""
        more = "the values in the file fix the size to 1.2 % only"
        confirmed, nothing, again = (V.SIZE_CONFIRMED, "0.2 um"), (V.SIZE_NOT_COMPARED, "h5py is not installed"), (V.SIZE_CONFIRMED, more)
        replaced = V.SIZE_REPLACED, "0.2 um"
        unread = V.SIZE_NOT_COMPARED, f"{cv.READ_BY_AN_EARLIER_VERSION}. The step catalog of this version could not read it: h5py is not installed. It found: 0.2 um"
        for by, earlier, later, now, want in ((None, confirmed, None, again, again), (None, nothing, None, again, again), ("1.4.1", confirmed, None, again, again),
                                              ("1.4.1", confirmed, None, nothing, confirmed),
                                              # `catalog` of this version could not read what 1.4.0 had read, which may have been wrong ...
                                              (None, confirmed, None, nothing, unread), (None, replaced, None, nothing, unread), (None, replaced, None, again, replaced),
                                              ("1.4.1", replaced, None, nothing, replaced), (None, replaced, replaced, nothing, replaced),
                                              # ... but an earlier run of this version had compared it, and its words stay
                                              (None, confirmed, again, nothing, again)):
            for source, expected in (("bioformats", want), ("vendor", earlier))[:1 if by is None and earlier is confirmed else 2]:       # vendor: the present reading wrote it
                record = {"verification": {"pixel_size_check": {"says": earlier, "catalog_version": by}},
                          **({cv.COMPARED_LATER: {"outcome": later[0], "note": later[1]}} if later else {})}
                with self.subTest(by=by, earlier=earlier, later=later, now=now, source=source), \
                        mock.patch.object(cv, "recorded_conversion", return_value=("ok", record)), \
                        mock.patch.object(cv, "written_size_now", return_value=({"x": {"source": source}}, {"says": now})), \
                        mock.patch.object(cv, "bar_size_check", side_effect=lambda check, written: check["says"]):
                    self.assertEqual(cv.recorded_bar_size_check({"catalog_version": "1.4.1"}), expected)

    def test_a_size_that_is_the_only_reading_of_the_file_is_not_called_confirmed(self):
        """Bio-Formats gives none, and ImProc writes its own reading: comparing that with itself said "confirmed by a second reading"."""
        import tifffile
        bare = os.path.join(self.tmp, "bare.ome.tif")
        tifffile.imwrite(bare, self.data, metadata={"axes": "CYX", "Channel": {"Name": ["DIC", "GFP"]}})
        from lmproc.bf import Source
        with Source(bare) as src, mock.patch.object(self, "info", src.series_info(0)), mock.patch.object(self, "first", bare):
            self.archive("only")
            code, log = self.lmproc("convert,render", {"physical_size_x_um": 0.5, "physical_size_y_um": 0.5, **second_reading(0.5)})
        self.assertEqual(code, 0, log)
        self.assertTrue(V._same_size(self.written(), 0.5))
        self.assertIn("confirmed by a second reading of the file 0, not compared 1", log)
        self.assertIn("scale bars rest on one reading of it, or on what an earlier version compared", log)
        self.assertEqual(cv.recorded_bar_size_check(self.row)[0], V.SIZE_NOT_COMPARED)

    def test_render_alone_names_the_sizes_that_nothing_confirmed(self):
        self.archive("render_alone")
        self.assertEqual(self.lmproc("convert", {})[0], 0)
        code, log = self.lmproc("render", {})
        self.assertEqual(code, 0, log)
        self.assertIn("the pixel size of 1 image(s) could not be confirmed by a second reading", log)

    def test_the_pictures_of_a_wrong_image_do_not_stay_when_the_new_conversion_fails(self):
        self.archive("fails")
        self.lmproc("convert,render", {})
        self.assertTrue(self.pngs())
        with open(self.src, "wb") as fh:                                  # nothing can be read from it any more
            fh.write(b"no image")
        with mock.patch.object(cv, "recorded_sources", return_value={}), mock.patch("lmproc.jobs.source_state", return_value=("same", ""), create=True):
            code, log = self.lmproc("convert", second_reading(5.0))
        self.assertEqual((code, self.pngs()), (1, []), log)
        self.assertIn("moved to _superseded/", log)

    def test_an_image_of_exactly_one_micrometre_per_pixel_is_named(self):
        self.archive("one", policy="vendor")
        code, log = self.lmproc("convert", second_reading(1.0))
        self.assertEqual(code, 0, log)
        self.assertIn(f"WARNING convert: 1 image(s) have {V.ONE_UM}, before you use a scale bar: {self.row['out_folder']}/{self.row['out_base']}", log)

    def test_a_line_names_the_images_with_an_odd_size(self):
        rows = [dict(out_folder="f", out_base=b, path="a.czi", catalog_version="1.5") for b in ("square", "long", "huge")]
        said = {"square": (V.SIZE_CONFIRMED, "equal to it"), "long": (V.SIZE_CONFIRMED, "equal to it; " + V.odd_size(0.17, 0.77)), "huge": (V.SIZE_CONFIRMED, "equal to it; " + V.odd_size(6e6, 6e6))}
        with mock.patch.object(cv, "recorded_bar_size_check", side_effect=lambda r: said[r["out_base"]]):
            lines = [x for x in cv.pixel_size_lines(rows)[0] if x.startswith("WARNING")]
        self.assertEqual(len(lines), 2, lines)
        self.assertIn("1 image(s) have a size that no light microscope has: f/huge (X 6000000.0 um, Y 6000000.0 um; expected: 1 nm to 1 mm). The number in the file is damaged or wrong", lines[0])
        self.assertIn("1 image(s) have pixels that are not square: f/long (X 0.17 um, Y 0.77 um). This is right for a scan along Z", lines[1])

    def test_a_wrong_size_is_named_beside_another_reason(self):
        """UPGRADING, entry 78: a person looks for these words, and measures again in the images that they name."""
        for stated, text in ((5.0, f"; {cv.RESUME_PIXEL_SIZE}: X 0.5 um, stated 5 um"), (0.5, "")):
            self.archive(f"late, {stated}", policy="vendor")
            self.assertEqual(self.lmproc("convert", {})[0], 0)
            with mock.patch.object(cv, "lsm_date_was_late", return_value=True):
                code, log = self.lmproc("convert", second_reading(stated))
            line = next(x for x in log.splitlines() if "NOT ACCEPTED AS DONE" in x)
            self.assertEqual((code, cv.RESUME_LATE_DATE + text in line, cv.RESUME_PIXEL_SIZE in line), (0, True, bool(text)), log)
        with open(self.src, "ab") as fh:                                 # another file: the size of the image that was there may be right
            fh.write(b"0")
        with mock.patch.object(cv, "lsm_date_was_late", return_value=True):
            line = next(x for x in self.lmproc("convert", second_reading(5.0))[1].splitlines() if "NOT ACCEPTED AS DONE" in x)
        self.assertEqual((f"{cv.RESUME_LATE_DATE}; {cv.RESUME_SOURCE_CHANGED}" in line, cv.RESUME_PIXEL_SIZE in line), (True, False), line)

    def test_a_wrong_size_of_an_earlier_version_is_made_again(self):
        self.archive("again", policy="vendor")
        self.assertEqual(self.lmproc("convert,render", {})[0], 0)                      # as an earlier version: nothing compared
        self.assertTrue(V._same_size(self.written(), 0.5))
        before = self.pngs()
        self.assertTrue(before)
        # the catalogue of this version states 5 um: no step takes the image as right
        code, log = self.lmproc("render", second_reading(5.0))
        self.assertEqual((code, self.pngs()), (1, []), log)
        self.assertIn("WARNING: 1 image(s) that an earlier version converted have a wrong pixel size (status WRONG_PIXEL_SIZE)", log)
        self.assertEqual(cv.recorded_conversion(self.row), (cv.STATUS_WRONG_PIXEL_SIZE, {}))
        code, log = self.lmproc("convert,render", second_reading(5.0))
        self.assertEqual(code, 0, log)
        self.assertIn(f"NOT ACCEPTED AS DONE {self.row['out_folder']}/{self.row['out_base']}: {cv.RESUME_PIXEL_SIZE}: X 0.5 um, stated 5 um", log)
        self.assertTrue(V._same_size(self.written(), 5.0))
        self.assertEqual(self.pngs(), before)
        bars = pd.read_csv(os.path.join(self.cfg["work_dir"], "scale_bars.csv"))
        self.assertEqual((set(bars.physical_size_x_um), set(bars.pixel_size_x_check)), ({5.0}, {V.SIZE_REPLACED}))
        self.assertIn("already done 1", self.lmproc("convert", second_reading(5.0))[1])            # once only

    def test_a_wrong_size_in_an_archive_of_1_2_0_is_found_by_the_first_run(self):
        """Such a record holds no SHA-256 of the OME-TIFF; the first run takes it from the manifest of the run that converted the image. It compares the
        pixel size all the same, also in 1.4.1, where this run asked the other questions of a re-run not yet (KNOWN_ISSUES 267)."""
        for name, stated in (("wrong_1_2_0", 5.0), ("right_1_2_0", 0.5)):                 # the image has 0.5 um
            with self.subTest(name):
                self.archive(name, policy="vendor")
                self.assertEqual(self.lmproc("convert", {})[0], 0)                       # nothing compared
                record = cv.record_path(self.row)
                with open(record, encoding="utf8") as fh:
                    rec = json.load(fh)
                del rec["output_sha256"]                                                # as 1.2.0 wrote it
                with open(record, "w", encoding="utf8") as fh:
                    json.dump(rec, fh)
                manifest = os.path.join(self.cfg["output_root"], "improc_manifest.json")
                with open(manifest, encoding="utf8") as fh:
                    m = json.load(fh)
                m["run"]["created_utc"] = "2020-01-01T00:00:00+00:00"                    # the conversion of a test takes less than a second
                entry = next(e for e in m["files"] if e["path"].endswith(os.path.basename(record)))
                entry.update(sha256=cv.file_sha256(record), size=os.path.getsize(record))
                with open(manifest, "w", encoding="utf8") as fh:
                    json.dump(m, fh)
                code, log = self.lmproc("convert", second_reading(stated))
                self.assertEqual(code, 0, log)
                said = [x.split("  ")[-1] for x in log.splitlines() if "ACCEPTED AS DONE" in x]
                self.assertEqual(len(said), 1, log)
                if stated == 0.5:
                    self.assertNotIn("NOT ACCEPTED", said[0])
                    self.assertIn(cv.RESUME_ADOPTED, said[0])                             # this path was taken
                else:
                    self.assertIn(f"NOT ACCEPTED AS DONE {self.row['out_folder']}/{self.row['out_base']}: {cv.RESUME_PIXEL_SIZE}: X 0.5 um, stated 5 um", said[0])
                self.assertTrue(V._same_size(self.written(), stated))

    def test_no_bar_is_drawn_by_a_catalogue_of_an_earlier_version(self):
        """Known issue 192: `render` alone drew the wrong bar of an earlier version again, on the photo of a whole slide for example."""
        photo = {"vendor_pixel_size": {"source": "test", "convention": "per pixel", "no_length": dict.fromkeys("xyz", PICTURE),
                                       "not_checked": dict.fromkeys("xyz", PICTURE)}}
        for name, stated, bars in (("photo", photo, 0), ("palm", second_reading(0.05), 4), ("scan", second_reading(0.5), 4)):
            with self.subTest(name):
                self.archive("earlier_" + name, policy="vendor")
                code, log = self.lmproc("convert", {}, version="")                     # draws nothing: allowed
                self.assertEqual((code, "STOPPED" in log), (0, False), log)
                record = cv.record_path(self.row)
                first = os.stat(record).st_mtime_ns
                for steps in ("render", "analyse", "report", "convert,render", "render,analyse,report"):
                    code, log = self.lmproc(steps, {}, version="")
                    self.assertEqual((code, self.pngs()), (1, []), log)
                    self.assertIn("STOPPED: ImProc 1.4.0 or an earlier version wrote the catalogue", log)
                    self.assertIn("scale bars of the 1 selected image(s) can be wrong", log)
                # what the message says: a new catalogue, then all steps. Only an image with another size than the stated one is made again
                code, log = self.lmproc("convert,render", stated)
                self.assertEqual((code, "STOPPED" in log), (0, False), log)
                self.assertEqual(os.stat(record).st_mtime_ns == first, name == "scan", log)
                table = os.path.join(self.cfg["work_dir"], "scale_bars.csv")
                drawn = pd.read_csv(table) if os.path.isfile(table) and os.path.getsize(table) > 2 else []
                self.assertEqual((len(drawn), len(self.pngs())), (bars, 4), log)
                if bars:
                    self.assertTrue(all(V._same_size(x, stated["vendor_pixel_size"]["x_um"]) for x in drawn.physical_size_x_um))

    def test_pictures_without_a_bar_when_the_source_files_are_gone(self):
        """The way through for an archive whose source files are not there any more, so that `catalog` finds no image."""
        from PIL import Image
        self.archive("no_source")
        self.lmproc("convert", {}, version="")
        os.rename(self.src, self.src + ".away")
        code, log = self.lmproc("render", {}, version="")
        self.assertEqual((code, self.pngs()), (1, []), log)
        self.assertIn("render.scale_bar.enabled: false", log)
        self.cfg.setdefault("render", {}).setdefault("scale_bar", {})["enabled"] = False
        code, log = self.lmproc("render", {}, version="")
        self.assertEqual((code, len(self.pngs())), (0, 4), log)
        for f in self.pngs():
            self.assertNotIn("ScaleBar_um", Image.open(os.path.join(self.row["out_png_dir"], f)).text)
        self.assertEqual(set(pd.read_csv(os.path.join(self.cfg["work_dir"], "scale_bar_missing.csv")).reason),
                         {"scale bars disabled in config (render.scale_bar.enabled = false)"})

    def test_a_size_that_only_version_1_4_0_read_twice_is_called_confirmed_nowhere(self):
        """run.log said "confirmed 0", and the tables, the pictures and the text for a paper "confirmed", also of sizes that were 1.5 % off."""
        from PIL import Image
        self.archive("read_by_1.4.0")
        self.assertIn("confirmed by a second reading of the file 1,", self.lmproc("convert", second_reading(0.5))[1])
        pd.DataFrame([dict(path=self.src, file_class="raw", bytes=1, payload_bytes=1, reason="", converted_copy="")]).to_csv(
            os.path.join(self.cfg["work_dir"], "catalog_files.csv"), index=False)
        self.cfg.setdefault("render", {}).setdefault("scale_bar", {})["enabled"] = False
        code, log = self.lmproc("render,report", second_reading(0.5), version="")
        self.assertEqual((code, len(self.pngs())), (0, 4), log)
        why = "only version 1.4.0 or earlier read the size a second time"
        for f in self.pngs():
            said = Image.open(os.path.join(self.row["out_png_dir"], f)).text["PixelSize_check"]
            self.assertTrue(said.startswith(f"{V.SIZE_NOT_COMPARED}: {why}"), said)
        wd = self.cfg["work_dir"]
        self.assertEqual(set(pd.read_csv(os.path.join(wd, "scale_bar_missing.csv")).pixel_size_x_check), {V.SIZE_NOT_COMPARED})
        table = pd.read_csv(os.path.join(wd, "reports", "conversion_log.csv"))
        self.assertEqual((table.pixel_size_x_check[0], table.pixel_size_x_note[0].startswith(why)), (V.SIZE_NOT_COMPARED, True))
        with open(os.path.join(wd, "reports", "METHODS_batch_conversion.md"), encoding="utf8") as fh:
            self.assertIn("Of the 1 OME-TIFFs: 1 not confirmed by a second value (the reason", " ".join(fh.read().split()))

    def test_the_record_of_a_wrong_size_that_cannot_be_made_again_says_so(self):
        """Without its source file the image stays, and a reader of its record alone must not find "ok" beside the wrong size."""
        self.archive("away", policy="vendor")
        self.lmproc("convert", {})

        def record():
            with open(cv.record_path(self.row), encoding="utf8") as fh:
                return json.load(fh)
        before = record()
        away = self.src + ".away"
        os.rename(self.src, away)
        for run in (1, 2):                                                             # the second run finds the status in the record
            code, log = self.lmproc("convert", second_reading(5.0) if run == 1 else {})
            self.assertEqual(code, 1, log)
            self.assertIn(f"(status {cv.STATUS_WRONG_PIXEL_SIZE}; in brackets the axes): {self.row['out_folder']}/{self.row['out_base']} (X, Y). Where X is", log)
            after = record()
            self.assertEqual((after["status"], after["status_before"]), (cv.STATUS_WRONG_PIXEL_SIZE, "ok"))
            self.assertIn("X 0.5 um, stated 5 um", after["status_reason"])
            self.assertEqual({k: v for k, v in after.items() if not k.startswith("status")}, {k: v for k, v in before.items() if k != "status"})
            self.assertEqual(cv.recorded_conversion(self.row), (cv.STATUS_WRONG_PIXEL_SIZE, {}))
        aside = os.path.join(os.path.dirname(cv.record_path(self.row)), "_superseded")
        self.assertEqual(len([f for d in os.walk(aside) for f in d[2] if f.endswith(".conversion.json")]), 1)
        os.rename(away, self.src)
        code, log = self.lmproc("convert", second_reading(5.0))
        self.assertEqual((code, record()["status"]), (0, "ok"), log)
        self.assertTrue(V._same_size(self.written(), 5.0))

    def test_an_equal_size_of_an_earlier_version_is_confirmed_and_not_made_again(self):
        self.archive("equal")
        self.lmproc("convert", {})
        code, log = self.lmproc("convert", second_reading(0.5))
        self.assertEqual(code, 0, log)
        self.assertIn("already done 1", log)
        self.assertIn("confirmed by a second reading of the file 1, not compared 0", log)
        self.assertNotIn("WARNING convert: the pixel size", log)

    def test_no_picture_of_an_earlier_conversion_stays_beside_the_new_one(self):
        """`convert` alone: the PNGs with the earlier scale bar stayed in png/, and nothing said so (KNOWN_ISSUES 150)."""
        self.archive("alone")
        self.lmproc("convert,render,analyse", {})
        analysis = os.path.join(os.path.dirname(self.row["out_png_dir"]), "analysis")

        def there(d):
            return [f for f in os.listdir(d) if os.path.isfile(os.path.join(d, f))]
        pngs, made = self.pngs(), there(analysis)
        self.assertTrue(pngs and made)
        code, log = self.lmproc("convert", {})                                         # already done: they stay
        self.assertEqual((self.pngs(), there(analysis)), (pngs, made), log)
        code, log = self.lmproc("convert", second_reading(5.0))                        # refused: the earlier image is out of the way
        self.assertEqual((code, self.pngs(), there(analysis)), (1, [], []), log)       # and so are its pictures
        self.assertIn("of the earlier conversion of 1 image(s) are moved to _superseded/", log)
        self.cfg.setdefault("convert", {})["on_pixel_size_mismatch"] = "vendor"
        code, log = self.lmproc("convert", second_reading(5.0))
        self.assertEqual((code, self.pngs(), there(analysis)), (0, [], []), log)
        self.assertEqual(self.lmproc("render,analyse", second_reading(5.0))[0], 0)
        self.assertEqual((self.pngs(), sorted(there(analysis))), (pngs, sorted(made)))

    def test_an_axis_that_is_no_length_gets_no_size(self):
        """A line scan: Bio-Formats gives a length for Y, which is time."""
        import tifffile
        no_length = {"vendor_pixel_size": {"x_um": 0.5, "source": "a second reader", "no_length": {"y": "the image Y is time"}, "not_checked": {}}}
        self.archive("line")
        self.lmproc("convert", {})                                                    # an earlier version: 0.5 um in Y too
        code, log = self.lmproc("convert,render", no_length)
        self.assertEqual(code, 0, log)
        self.assertIn(f"{cv.RESUME_PIXEL_SIZE}: Y 0.5 um, the image Y is time", log)
        with tifffile.TiffFile(self.row["out_tif"]) as tf:
            self.assertNotIn("PhysicalSizeY", tf.ome_metadata)
            self.assertTrue(V._same_size(cv.ome_xml_facts(tf.ome_metadata)["physical_um"]["x"], 0.5))
        self.assertTrue(self.pngs())
        self.assertIn("already done 1", self.lmproc("convert", no_length)[1])

    def test_the_choice_of_the_user_stays(self):
        self.archive("ome", policy="ome")
        self.assertEqual(self.lmproc("convert", second_reading(5.0))[0], 0)
        code, log = self.lmproc("convert", second_reading(5.0))
        self.assertEqual(code, 0, log)
        self.assertIn("already done 1", log)
        self.assertIn("WARNING convert: 1 image(s) keep the pixel size of Bio-Formats although the file states another one", log)

    def test_another_setting_makes_the_image_again_and_refuse_withdraws_it(self):
        """Known issue 274: after a change of convert.on_pixel_size_mismatch the image was "already done", with the size of the former setting."""
        self.archive("setting", policy="ome")
        self.assertEqual(self.lmproc("convert,render", second_reading(5.0))[0], 0)
        self.assertTrue(self.pngs())
        for now, um, then in (("vendor", 5.0, "ome"), ("ome", 0.5, "vendor")):
            with self.subTest(now):
                self.cfg["convert"]["on_pixel_size_mismatch"] = now
                code, log = self.lmproc("convert", second_reading(5.0))
                self.assertEqual(code, 0, log)
                self.assertIn(f"{cv.RESUME_SETTING}: {then} then, {now} now (X, Y)", log)
                self.assertTrue(V._same_size(self.written(), um))
                self.assertEqual(self.pngs(), [])                                                         # the bar of the former size
                self.assertIn("already done 1", self.lmproc("convert", second_reading(5.0))[1])            # once only
        self.assertEqual(self.lmproc("render", second_reading(5.0))[0], 0)
        self.assertTrue(self.pngs())
        self.cfg["convert"]["on_pixel_size_mismatch"] = "refuse"
        code, log = self.lmproc("render", second_reading(5.0))                                             # `render` alone can only name it
        self.assertEqual((code, os.path.exists(self.row["out_tif"])), (0, True), log)
        self.assertIn("1 image(s) were accepted with another value of convert.on_pixel_size_mismatch", log)
        self.assertIn("(ome then, refuse now (X, Y))", log)
        for _ in range(2):                                                                                 # known issue 586: and it stays refused
            code, log = self.lmproc("convert", second_reading(5.0))
            self.assertEqual((code, os.path.exists(self.row["out_tif"]), self.pngs()), (1, False, []), log)
            self.assertNotIn("were accepted with another value", log)
        aside = os.path.join(os.path.dirname(self.row["out_tif"]), "_superseded")
        self.assertTrue([f for f in os.listdir(aside) if f.endswith(os.path.basename(self.row["out_tif"]))])
        self.cfg["convert"]["on_pixel_size_mismatch"] = "ome"                                              # the way back
        self.assertEqual((self.lmproc("convert", second_reading(5.0))[0], os.path.exists(self.row["out_tif"])), (0, True))

    def test_another_setting_leaves_an_image_whose_size_it_does_not_decide(self):
        self.archive("agree", policy="ome")
        self.assertEqual(self.lmproc("convert", second_reading(0.5))[0], 0)
        for now in ("vendor", "refuse"):
            self.cfg["convert"]["on_pixel_size_mismatch"] = now
            code, log = self.lmproc("convert", second_reading(0.5))
            self.assertEqual((code, "already done 1" in log, "another value of convert" in log), (0, True, False), log)

    def test_the_setting_of_an_earlier_version_is_no_choice_for_an_image_that_it_did_not_compare(self):
        """1.4.0 wrote on_pixel_size_mismatch: ome into the record of every image, also where it had nothing to compare with."""
        for now in ("ome", "vendor"):
            with self.subTest(now):
                self.archive("ome_unseen_" + now, policy="ome")
                self.assertEqual(self.lmproc("convert", {})[0], 0)
                self.cfg["convert"]["on_pixel_size_mismatch"] = now
                code, log = self.lmproc("convert", second_reading(5.0))
                self.assertEqual(code, 0, log)
                self.assertIn(f"{cv.RESUME_PIXEL_SIZE}: X 0.5 um, stated 5 um", log)
                self.assertTrue(V._same_size(self.written(), 0.5 if now == "ome" else 5.0))
                self.assertEqual("keep the pixel size of Bio-Formats although the file states another one" in log, now == "ome", log)
                self.assertIn("already done 1", self.lmproc("convert", second_reading(5.0))[1])            # once only

    def test_the_reason_when_the_catalogue_is_of_an_earlier_version(self):
        """Nothing was compared because `catalog` of 1.4.0 read no second size: the microscope is not what helps then."""
        said = "for 1 of these 1 image(s) this version made no second reading, because 1.4.0 or an earlier version wrote the catalogue"
        for version in ("", "1.4.1"):
            with self.subTest(version):
                self.archive("why_" + (version or "earlier"))
                for more in ((), ("--force",)):
                    code, log = self.lmproc("convert", {}, *more, version=version)
                    self.assertEqual((code, said in log, "Run --steps catalog,convert" in log), (0, not version, not version), log)
        self.archive("confirmed by 1.4.0")                             # its reading could be a wrong one itself, as for some .ims
        self.assertIn("confirmed by a second reading of the file 1,", self.lmproc("convert", second_reading(0.5))[1])
        _, log = self.lmproc("convert", second_reading(0.5), version="")
        self.assertIn("confirmed by a second reading of the file 0, not compared 1,", log)
        self.assertIn(said, log)

    def test_a_wrong_size_that_the_run_did_not_select_is_named(self):
        self.archive("selected")
        self.lmproc("convert", {})
        first = dict(self.row)
        table = os.path.join(self.cfg["work_dir"], "catalog_series.csv")
        both = [dict(first, enrich=json.dumps(second_reading(5.0))), dict(first, out_base="other", out_tif=first["out_tif"].replace(first["out_base"], "other"))]
        real = pd.DataFrame.to_csv

        def two_rows(frame, path=None, *a, **k):
            return real(pd.DataFrame(both) if path == table else frame, path, *a, **k)

        with mock.patch.object(pd.DataFrame, "to_csv", two_rows):
            code, log = self.lmproc("convert", {}, "--match-base", "^other$")
        self.assertEqual(code, 0, log)
        self.assertIn("WARNING: 1 image(s) that an earlier version converted, and that this run did not select, have a wrong pixel size", log)
        self.assertIn(f"--limit: {first['out_folder']}/{first['out_base']}", log)

    def test_a_kept_row_of_a_version_without_the_check_says_so(self):
        self.archive("kept_rows")
        self.lmproc("convert,render", second_reading(0.5))
        table = os.path.join(self.cfg["work_dir"], "scale_bars.csv")
        rows = pd.read_csv(table)
        gone = rows.head(1).drop(columns=["pixel_size_x_check"]).assign(base="gone", out_folder="earlier", png="gone__ch00.png")
        gone.to_csv(table, index=False)                                   # as 1.4.0 left it, for an image that is in no catalogue now
        with mock.patch.object(cli, "set_aside_changed"):                 # a table that somebody edited goes to _superseded/
            self.assertEqual(self.lmproc("render", second_reading(0.5))[0], 0)
        now = pd.read_csv(table).groupby("base").pixel_size_x_check.agg(set).to_dict()
        self.assertEqual(now, {"gone": {V.SIZE_CHECK_NOT_RECORDED}, self.row["out_base"]: {V.SIZE_CONFIRMED}})

    def test_the_own_pngs_are_known_whatever_their_size(self):
        """Pillow refuses to open a picture of more than 178,956,970 pixels, and `convert` called a good conversion failed for it."""
        from PIL import Image
        self.archive("large")
        self.lmproc("convert,render", second_reading(0.5))
        n = len(self.pngs())
        with mock.patch.object(Image, "MAX_IMAGE_PIXELS", 100):
            code, log = self.lmproc("convert", second_reading(0.5), "--force")
            self.assertEqual(Image.MAX_IMAGE_PIXELS, 100)
            self.assertEqual((code, len(self.pngs()) in (0, n)), (0, True), log)
            from lmproc.render import EarlierPngs
            EarlierPngs().set_aside(self.row)
        self.assertEqual(self.pngs(), [])

    def test_a_wrong_size_whose_source_file_is_gone_is_named(self):
        self.archive("gone")
        self.lmproc("convert,render", {})
        os.rename(self.src, self.src + ".away")
        code, log = self.lmproc("convert,render", second_reading(5.0))
        self.assertEqual((code, self.pngs()), (1, []), log)
        self.assertNotEqual(cv.recorded_conversion(self.row)[0], "ok")
        self.assertIn("have a wrong pixel size, and could not be converted again", log)
        self.assertIn(f"{self.row['out_folder']}/{self.row['out_base']} (X, Y). Where X is wrong, the scale bar is, too.", log)

    def test_a_wrong_size_whose_source_file_was_cut_since_is_named_and_recorded(self):
        """The source file is refused, the image that an earlier version made of the whole file stays: its record must not say "ok"."""
        self.archive("cut")
        self.lmproc("convert,render", {})
        found = dict(outcome="incomplete", reason="test", missing_bytes=30, zero_bytes_at_end=0, warning="")
        with mock.patch("lmproc.jobs.check_source", return_value=found, create=True), mock.patch("lmproc.complete.check", return_value=found):
            os.utime(self.src, (1.9e9, 1.9e9))
            with open(self.src, "ab") as fh:                              # another content than the one that was converted
                fh.write(b"x")
            code, log = self.lmproc("convert,render", second_reading(5.0))
        self.assertEqual((code, self.pngs()), (1, []), log)
        with open(cv.record_path(self.row), encoding="utf8") as fh:
            self.assertEqual(json.load(fh)["status"], cv.STATUS_WRONG_PIXEL_SIZE)
        self.assertIn("because their source file is not there or was refused (status WRONG_PIXEL_SIZE", log)

    def test_an_image_that_a_later_run_compared_keeps_that_when_its_source_file_is_gone(self):
        """1.4.1 confirmed the size of an image of 1.4.0, and said "not compared with anything" as soon as the source file was away."""
        for given, named in ((second_reading(0.5), False), (None, True)):                    # confirmed by a later run; no run in between
            with self.subTest(given):
                self.archive(f"later_{'none' if given is None else len(given)}")
                self.lmproc("convert", second_reading(0.5))
                path = cv.record_path(self.row)
                with open(path, encoding="utf8") as fh:
                    before = dict(json.load(fh), versions={"lmproc": "1.3.1"})
                with open(path, "w", encoding="utf8") as fh:
                    json.dump(before, fh)
                os.remove(os.path.join(self.cfg["output_root"], "improc_manifest.json"))      # it lists the record as it was before this test changed it
                for _ in range(2 if given is not None else 0):
                    self.assertEqual(self.lmproc("convert", given)[0], 0)
                    with open(path, encoding="utf8") as fh:
                        now = json.load(fh)
                    self.assertEqual(now.pop(cv.COMPARED_LATER)["outcome"], V.SIZE_CONFIRMED)
                    self.assertEqual(now, json.loads(json.dumps(before)))
                gone = [dict(self.row, series=9, out_base="another", out_tif=self.row["out_tif"].replace(self.row["out_base"], "another"))]
                old, wrong, moved, unread, *_ = cv.outside_the_catalogue(self.cfg["output_root"], [dict(gone[0], path="/gone/b.lif")])
                self.assertEqual((bool(old or unread), wrong, moved), (named, [], []))

    def test_a_record_that_was_edited_is_not_written_again(self):
        """The first run of 1.4.1 wrote its result into a record of 1.4.0 that somebody had edited, and `improc verify` called it right from then on."""
        self.archive("edited")
        self.assertEqual(self.lmproc("convert", {})[0], 0)
        path = cv.record_path(self.row)
        with open(path, encoding="utf8") as fh:
            rec = json.load(fh)
        rec["versions"]["lmproc"], rec["plane_sha256"] = "1.3.1", ["0" * 64]
        with open(path, "w", encoding="utf8") as fh:
            json.dump(rec, fh)
        for _ in range(2):
            code, log = self.lmproc("convert", second_reading(0.5))
            self.assertEqual(code, 0)
            self.assertIn("WARNING convert: the record(s) of 1 image(s) that were already done are not as the last manifest lists them", log)
            self.assertIn(f'--steps catalog,convert --force --match-base "^({re.escape(self.row["out_base"])})$"', log)
            with open(path, encoding="utf8") as fh:
                self.assertEqual(json.load(fh), rec)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(improc_cli.main(["verify", self.cfg["output_root"]]), 1)
            self.assertRegex(out.getvalue(), r"CHANGED\s+run-record\s+\S+conversion[.]json")

    def test_a_manifest_that_cannot_be_read_is_named(self):
        """Up to 1.4.1 it counted as one that lists nothing, so the warning on edited records was lost without a word (KNOWN_ISSUES 262)."""
        self.archive("manifest_cut")
        said = "WARNING convert: a run manifest of the output folder cannot be read"
        self.assertNotIn(said, self.lmproc("convert", {})[1])
        manifest = os.path.join(self.cfg["output_root"], pv.MANIFEST_NAME)
        with open(manifest, "r+", encoding="utf8") as fh:
            fh.truncate(100)
        code, log = self.lmproc("convert", {})
        self.assertEqual(code, 0)
        self.assertEqual(log.count(said), 1, log)
        self.assertRegex(log, re.escape(said) + ".*" + re.escape(f"{pv.MANIFEST_NAME} cannot be read"))

    def test_an_image_that_a_later_run_could_not_compare_goes_on_being_named(self):
        """1.4.1 noted for an image of 1.4.0 that nothing could confirm its size, and then took this note for a comparison: once the source file was away, no step named the image."""
        self.archive("later_without_a_reading")
        self.lmproc("convert", {})                                  # the file has no second reading
        path = cv.record_path(self.row)
        with open(path, encoding="utf8") as fh:
            before = dict(json.load(fh), versions={"lmproc": "1.3.1"})
        with open(path, "w", encoding="utf8") as fh:
            json.dump(before, fh)
        os.remove(os.path.join(self.cfg["output_root"], "improc_manifest.json"))
        for _ in range(2):
            code, log = self.lmproc("convert", {})
            self.assertEqual(code, 0)
            self.assertIn("confirmed by a second reading of the file 0, not compared 1", log)
        other = [dict(self.row, series=9, out_base="another", path="/gone/b.lif", out_tif=self.row["out_tif"].replace(self.row["out_base"], "another"))]
        old, wrong, moved, unread, *_ = cv.outside_the_catalogue(self.cfg["output_root"], other)
        self.assertEqual((len(old) + len(unread), wrong, moved), (1, [], []))

    def test_an_image_that_the_catalogue_no_longer_holds_is_named(self):
        """`catalog` reads source files only: an image whose source file is gone is in no row, and no step compares its size."""
        self.archive("outside")
        self.lmproc("convert", second_reading(0.5))
        folder = os.path.join(self.cfg["output_root"], "2030-01-01_Xx_other")
        for d in ("tif", "meta"):
            os.makedirs(os.path.join(folder, d))
        with open(cv.record_path(self.row), encoding="utf8") as fh:
            rec = json.load(fh)

        def other(base, version, status="ok", image=True, source="/gone/a.lif"):
            with open(os.path.join(folder, "meta", base + ".conversion.json"), "w", encoding="utf8") as fh:
                files = rec["source_used_files_sha256"] if source == rec["source"] else {source: "d" * 64}
                json.dump(dict(rec, status=status, source=source, source_used_files_sha256=files, versions={"lmproc": version} if version else {}), fh)
            if image:
                open(os.path.join(folder, "tif", base + ".ome.tif"), "wb").close()
        other("early", "1.4.0"), other("no_version", ""), other("of_now", "1.4.1"), other("later", "1.10.0")
        other("image_deleted", "1.3.1", image=False), other("failed", "1.4.0", "FAILED_VERIFICATION")
        code, log = self.lmproc("convert", second_reading(0.5))
        self.assertEqual(code, 0, log)
        said = [x for x in log.splitlines() if "was not compared with anything" in x]
        self.assertEqual(len(said), 1, log)
        self.assertIn("WARNING convert: the pixel size of 2 image(s) that an earlier version converted", said[0])
        self.assertTrue(said[0].endswith(": 2030-01-01_Xx_other/early, 2030-01-01_Xx_other/no_version"), said[0])
        self.assertNotIn("have another folder or name now", log)
        # known issue 262: an image whose record cannot be read was in no line at all
        damaged = os.path.join(folder, "meta", "early.conversion.json")
        with open(damaged, encoding="utf8") as fh:
            whole = fh.read()
        for text in "{", "[]":
            with open(damaged, "w", encoding="utf8") as fh:
                fh.write(text)
            code, log = self.lmproc("convert", second_reading(0.5))
            self.assertEqual(code, 0, log)
            said = [x for x in log.splitlines() if "the conversion record of" in x]
            self.assertEqual(len(said), 1, log)
            self.assertIn("WARNING convert: the conversion record of 1 image(s)", said[0])
            self.assertTrue(said[0].endswith(": 2030-01-01_Xx_other/early"), said[0])
        with open(damaged, "w", encoding="utf8") as fh:
            fh.write(whole)
        other("dated_wrongly", "1.4.0", source=rec["source"])                # the same image, which the catalogue puts elsewhere now
        code, log = self.lmproc("convert", second_reading(0.5))
        self.assertEqual(code, 0, log)
        said = [x for x in log.splitlines() if "have another folder or name now" in x]
        self.assertEqual(len(said), 1, log)
        self.assertTrue(said[0].endswith(f": 2030-01-01_Xx_other/dated_wrongly -> {self.row['out_folder']}/{self.row['out_base']}"), said[0])
        # the same with an image that this version converted: the time zone, a name in sessions.csv or the number of images in a .lif can change at any time
        other("renamed_since", ".".join(map(str, cv.SIZES_COMPARED_SINCE)), source=rec["source"])
        code, log = self.lmproc("convert", second_reading(0.5))
        self.assertEqual(code, 0, log)
        said = [x for x in log.splitlines() if "have another folder or name now" in x]
        self.assertIn("WARNING convert: 2 image(s) that an earlier run converted", said[0])
        self.assertIn(f"2030-01-01_Xx_other/renamed_since -> {self.row['out_folder']}/{self.row['out_base']}", said[0])
        self.assertIn("the pixel size of 2 image(s)", log)
        # the source file is there, and this Bio-Formats cannot read it: "put the source files back" was no help
        unreadable = self.src + ".ims"
        open(unreadable, "wb").close()
        other("read_by_another_release", "1.3.1", source=unreadable)
        code, log = self.lmproc("convert", second_reading(0.5))
        self.assertEqual(code, 0, log)
        said = [x for x in log.splitlines() if "their source file is there, but the catalogue has no image of it" in x]
        self.assertEqual(len(said), 1, log)
        self.assertIn("WARNING convert: 1 image(s)", said[0])
        self.assertTrue(said[0].endswith(": 2030-01-01_Xx_other/read_by_another_release"), said[0])
        self.assertIn("the pixel size of 2 image(s)", log)
        # a size that is known to be wrong is a failure as long as the image is there
        other("known", "1.4.0", cv.STATUS_WRONG_PIXEL_SIZE)
        code, log = self.lmproc("convert", second_reading(0.5))
        self.assertEqual(code, 1, log)
        self.assertRegex(log, r"WARNING convert: 1 image\(s\) in the output folders have a wrong pixel size .*: 2030-01-01_Xx_other/known")
        for i in range(30):
            other(f"many_{i:02d}", "1.3.1")
        self.assertIn("in the folders 2030-01-01_Xx_other (32)", self.lmproc("convert", second_reading(0.5))[1])

    def earlier(self, folder, base, **other):
        """An image of 1.4.0 in this output folder; other: what its record has instead of the values of the image of now."""
        for d, name, text in (("tif", base + ".ome.tif", ""), ("meta", base + ".conversion.json", json.dumps({**self.rec, "versions": {"lmproc": "1.4.0"}, "output_bytes": 0, **other}))):
            os.makedirs(os.path.join(self.cfg["output_root"], folder, d), exist_ok=True)
            with open(os.path.join(self.cfg["output_root"], folder, d, name), "w", encoding="utf8") as fh:
                fh.write(text)

    def converted(self, name):
        """An archive with one image of now; its name and the table of the images under an earlier name."""
        self.archive(name)
        self.lmproc("convert", second_reading(0.5))
        with open(cv.record_path(self.row), encoding="utf8") as fh:
            self.rec = json.load(fh)
        return f"{self.row['out_folder']}/{self.row['out_base']}", os.path.join(self.cfg["work_dir"], cv.EARLIER_IMAGES)

    def test_the_table_of_the_images_under_an_earlier_name(self):
        """An image got a new folder because another file left its source folder; the line said that its date, its place or a setting had changed, named the folders
        only when there were more than 20 images, and "delete the earlier folders" also held for a folder with images of now, or with the only copy of one."""
        now, table = self.converted("earlier_names")
        self.assertFalse(os.path.exists(table))                                     # nothing to say: no table
        for i in range(25):
            self.earlier("many", f"i{i:02d}")
        self.earlier("mixed", "a"), self.earlier("mixed", "only_copy", source="/gone/b.lif", source_used_files_sha256={"/gone/b.lif": "d" * 64}), self.earlier(self.row["out_folder"], "earlier_base")
        code, log = self.lmproc("convert", second_reading(0.5))
        self.assertEqual(code, 0, log)
        said = [x for x in log.splitlines() if "have another folder or name now" in x]
        self.assertEqual(len(said), 1, log)
        self.assertIn("or other files were put into their folder or taken out of it, or this version reads another date, or none, in a name (UPGRADING.md, entry 419). They are converted under the new name. The earlier files stay", said[0])
        self.assertIn("earlier_images.csv lists them all", said[0])
        rows = pd.read_csv(table).values.tolist()
        self.assertEqual(sorted(rows), sorted([[f"many/i{i:02d}", now, "ok", True] for i in range(25)] + [["mixed/a", now, "ok", False], [f"{self.row['out_folder']}/earlier_base", now, "ok", False]]))
        self.assertEqual(list(pd.read_csv(table)), ["earlier_image", "image_now", "image_now_status", "earlier_folder_can_be_deleted"])
        shutil.rmtree(os.path.join(self.cfg["output_root"], "many"))
        os.remove(os.path.join(self.cfg["output_root"], "mixed", "tif", "a.ome.tif"))
        os.remove(os.path.join(self.cfg["output_root"], self.row["out_folder"], "tif", "earlier_base.ome.tif"))
        code, log = self.lmproc("convert", second_reading(0.5))                     # the earlier images are gone: so is the table, and verify does not miss it
        self.assertEqual((code, os.path.exists(table), "have another folder or name now" in log), (0, False, False), log)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.assertEqual(improc_cli.main(["verify", self.cfg["work_dir"]]), 0, out.getvalue())

    def test_an_earlier_folder_that_holds_more_than_images_with_a_new_one_is_not_to_be_deleted(self):
        """The table said True as soon as the catalogue had an image for each OME-TIFF of the folder: before it was converted, and when it was refused."""
        now, _ = self.converted("earlier_more")
        self.earlier("old", "a"), self.earlier("old", "b")
        out, row = self.cfg["output_root"], self.row

        def table(rows=(), converted=True):
            return [(x["image_now_status"], x["earlier_folder_can_be_deleted"]) for x in cv.outside_the_catalogue_lines(out, [row, *rows], converted)[2]]
        self.assertEqual(table(), [("ok", True)] * 2)
        self.assertEqual(table(converted=False), [("ok", False)] * 2)
        # the catalogue puts an image into the folder that is not converted yet
        self.assertEqual(table([dict(row, path="/src/new.czi", out_base="c", out_folder="old", out_tif=os.path.join(out, "old", "tif", "c.ome.tif"))]), [("ok", False)] * 2)
        for place, said in (("tif/_superseded/20260101T000000Z__a.ome.tif", False), ("tif/_failed/a.ome.tif", False), ("meta/refused.conversion.json", False), ("notes.txt", False),
                            ("analysis_AVG/a__average.pdf", False), ("png/of_mine/a__ch00.png", False), ("png/c__ch00.png", False), ("png/_superseded/20260101T000000Z_2__a__ch00.png", True),
                            ("png/a__ch00_grey.png", True), ("png/a__s00_x__ch00.png", False), ("png/a__RoiSet.zip", False), ("png/a__drawn_by_me.png", False),
                            ("analysis/b__analysis.json", True), ("analysis/b__t_profile.csv", True), ("analysis/b__my_counts.csv", False), ("analysis/b__t_profile.xlsx", False),
                            ("analysis_ALL/a__analysis_ALL.pdf", True), ("analysis_ALL/a__notes.pdf", False), ("meta/a.proj.npz", True), ("tif/a.txt", False)):
            with self.subTest(place):
                path = os.path.join(out, "old", *place.split("/"))
                os.makedirs(os.path.dirname(path), exist_ok=True)
                open(path, "wb").close()
                if path.endswith(".png") and "by_me" not in path:               # `render` writes into a PNG of which OME-TIFF it was made
                    text = PngInfo()
                    text.add_text("OME-TIFF", "a__s00_x.ome.tif" if "s00" in path else os.path.join(out, "old", "tif", "a.ome.tif"))
                    Image.new("L", (2, 2)).save(path, pnginfo=text)
                self.assertEqual(table(), [("ok", said)] * 2)
                os.remove(path)
        self.assertEqual(table(), [("ok", True)] * 2)
        tif = os.path.join(out, "old", "tif", "a.ome.tif")
        with open(tif, "w", encoding="utf8") as fh:                                 # it was saved again by somebody
            fh.write("other")
        self.assertEqual(table(), [("ok", False)] * 2)
        open(tif, "w").close()
        elsewhere = os.path.join(self.tmp, "a_folder_of_mine")                      # a folder behind a link is looked at, too
        os.makedirs(elsewhere)
        try:
            os.symlink(elsewhere, os.path.join(out, "old", "png", "_superseded"), target_is_directory=True)
        except (OSError, NotImplementedError):                                      # Windows without the right to make links
            pass
        else:
            self.assertEqual(table(), [("ok", True)] * 2)
            open(os.path.join(elsewhere, "notes.txt"), "w").close()
            self.assertEqual(table(), [("ok", False)] * 2)
            os.remove(os.path.join(out, "old", "png", "_superseded"))
        real = os.scandir

        def scandir(path="."):
            if str(path).rstrip("/\\").endswith("png"):
                raise PermissionError(13, "Permission denied", path)
            return real(path)
        self.assertEqual(table(), [("ok", True)] * 2)
        with mock.patch("os.scandir", scandir):                                     # what is in a folder that cannot be read is not known
            self.assertEqual(table(), [("ok", False)] * 2)
        # the new image was refused, or its OME-TIFF is not there
        os.rename(row["out_tif"], row["out_tif"] + ".away")
        self.assertEqual(table(), [("OUTPUT_MISSING", False)] * 2)
        with open(cv.record_path(row), "w", encoding="utf8") as fh:
            json.dump(dict(self.rec, status=cv.STATUS_REFUSED_SOURCE), fh)
        self.assertEqual(table(), [(cv.STATUS_REFUSED_SOURCE, False)] * 2)
        os.remove(cv.record_path(row))
        self.assertEqual(table(), [("NOT_RUN", False)] * 2)
        said = [x for x in cv.outside_the_catalogue_lines(out, [row])[0] if "have another folder or name now" in x]
        self.assertIn("but for 2 of them there is no new image yet (not converted by this run, failed or refused), and it can be another recording whose file has the "
                      "same name: keep the earlier one of each. ", said[0])
        self.assertTrue(said[0].endswith(f": old/a -> {now}, old/b -> {now}"), said[0])

    def test_the_image_of_now_is_no_earlier_one_by_whichever_path(self):
        """output_root was written as another path to the same folder, and `convert` or `report` ran without `catalog`: each image was the earlier one of itself, and
        the folder of the only conversion was to be deleted. The same with a name in other capitals on a disk that does not tell them apart."""
        self.converted("two_paths")
        out, row, other = self.cfg["output_root"], self.row, self.row["out_folder"].swapcase()
        self.assertNotEqual(other, row["out_folder"])
        self.earlier(other, "a")                                                    # two folders, or one on Windows and macOS
        self.assertEqual([(x["earlier_image"].casefold(), x["earlier_folder_can_be_deleted"]) for x in cv.outside_the_catalogue_lines(out, [row])[2]],
                         [(f"{other}/a".casefold(), False)])
        os.remove(os.path.join(out, other, "tif", "a.ome.tif"))
        capitals = dict(row, out_folder=other, out_tif=os.path.join(out, other, "tif", row["out_base"] + ".ome.tif"))
        with mock.patch.object(cv, "file_key", return_value=None):                  # a disk that gives the files no number
            self.assertEqual(cv.outside_the_catalogue_lines(out, [capitals]), ([], 0, []))
        link = os.path.join(self.tmp, "another_path")
        try:
            os.symlink(out, link, target_is_directory=True)
        except (OSError, NotImplementedError):                                      # Windows without the right to make links
            return
        self.assertEqual(cv.outside_the_catalogue_lines(link, [row]), ([], 0, []))
        where = out                                                                 # the catalogue has the name in capitals, the folder has not
        if not os.path.exists(os.path.join(out, row["out_folder"].upper())):        # a disk that tells capitals apart: a link stands for the other name
            where = self.tmp
            os.symlink(os.path.join(out, row["out_folder"]), os.path.join(self.tmp, row["out_folder"].upper()), target_is_directory=True)
        named = dict(row, out_folder=row["out_folder"].upper(), out_tif=os.path.join(where, row["out_folder"].upper(), "tif", row["out_base"] + ".ome.tif"))
        self.assertEqual(cv.outside_the_catalogue_lines(out, [named]), ([], 0, []))
        self.earlier(row["out_folder"], "a")
        self.assertEqual([x["earlier_folder_can_be_deleted"] for x in cv.outside_the_catalogue_lines(out, [named])[2]], [False])

    def test_the_image_of_now_on_a_disk_that_numbers_each_spelling_of_a_path(self):
        """Some network disks open a folder in any capitals and give each spelling of its path another number: the only conversion was called the earlier image of itself."""
        self.converted("spellings")
        out, row, listdir, scandir = self.cfg["output_root"], self.row, os.listdir, os.scandir
        capitals = row["out_folder"].upper()
        there = os.path.exists(os.path.join(out, capitals))                         # Windows, macOS
        if not there:
            try:
                os.symlink(os.path.join(out, row["out_folder"]), os.path.join(out, capitals), target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("no right to make links")
        named = dict(row, out_folder=capitals, out_tif=os.path.join(out, capitals, "tif", row["out_base"] + ".ome.tif"))
        with mock.patch.object(cv, "file_key", side_effect=lambda path: (1, os.path.abspath(path))):
            if not there:                                                           # the link is a folder of its own as long as the disk lists it
                self.assertEqual([x["earlier_folder_can_be_deleted"] for x in cv.outside_the_catalogue_lines(out, [named])[2]], [False])
            with mock.patch.object(os, "listdir", side_effect=lambda path: [n for n in listdir(path) if n != capitals]), \
                    mock.patch.object(cv.os, "scandir", side_effect=lambda path: [e for e in scandir(path) if e.name != capitals]):
                self.assertEqual(cv.outside_the_catalogue_lines(out, [named]), ([], 0, []))

    def test_another_recording_with_the_same_file_name_is_no_earlier_image(self):
        """Image0001.oib of two days, one output folder: the only conversion of the first day was called the earlier image of the second, and its folder was to be deleted."""
        now, _ = self.converted("other_recording")
        files, planes = {"/day1/image.ome.tif": "a" * 64}, ["b" * 64, "c" * 64]
        self.earlier("day1", "a", source_used_files_sha256=files, plane_sha256=planes)
        self.earlier("same_file", "a", source_used_files_sha256={"/elsewhere/image.ome.tif": next(iter(self.rec["source_used_files_sha256"].values()))}, plane_sha256=planes)
        self.earlier("same_planes", "a", source_used_files_sha256=files)
        self.earlier("no_hashes", "a", source_used_files_sha256={}, plane_sha256=[])
        now_is = dict(self.rec, plane_sha256=["e" * 64] * 3, series_info={"acquisition_date": "2030-01-01T00:00:00"})
        for day, planes_are, same in ("2030-01-01", ["e" * 64] * 3, True), ("2030-01-02", ["e" * 64] * 3, False), ("2030-01-01", ["e" * 10] * 3, False):
            then = dict(source_used_files_sha256=files, plane_sha256=planes_are, series_info={"acquisition_date": day + "T00:00:00"})
            self.assertEqual(cv._same_recording(then, dict(now_is, plane_sha256=planes_are)), same)             # all planes are black, or the hashes are none
        for value, same in (0, False), (7, True):                                   # without a date, planes of zeros show nothing
            its = dict(plane_sha256=[hashlib.sha256(bytes([value]) * 24).hexdigest()], series_info=dict(pixel_type="uint8", size_x=6, size_y=4))
            self.assertEqual(cv._same_recording(dict(its, source_used_files_sha256=files), dict(its, source_used_files_sha256={"/b": "f" * 64})), same)
        old, wrong, moved, unread, *_ = cv.outside_the_catalogue(self.cfg["output_root"], [self.row])
        self.assertEqual((old, wrong, moved, unread), (["day1/a", "no_hashes/a"], [], [("same_file/a", now, "ok"), ("same_planes/a", now, "ok")], []))
        # two source folders hold a file of this name: the new image is that of the same recording, wherever its row stands
        other = dict(self.row, path="/day3/image.ome.tif", out_folder="day3", out_tif=os.path.join(self.cfg["output_root"], "day3", "tif", "image.ome.tif"))
        self.assertEqual(cv.outside_the_catalogue(self.cfg["output_root"], [other, self.row])[2][2:], [("same_file/a", now, "ok"), ("same_planes/a", now, "ok")])

    def test_an_image_whose_source_file_or_folder_was_renamed(self):
        """Its record names a file that is not there: the image was made again under the new name, and no message named the earlier one."""
        now, table = self.converted("renamed")
        files = {"/elsewhere/other_name.czi": next(iter(self.rec["source_used_files_sha256"].values()))}
        self.earlier("other_name", "a", source="/elsewhere/other_name.czi", source_used_files_sha256=files, versions={"lmproc": "1.4.1"})
        self.earlier("other_series", "a", source="/elsewhere/other_name.czi", source_used_files_sha256=files, versions={"lmproc": "1.4.1"}, source_series=1)
        self.earlier("no_hash", "a", source="/elsewhere/other_name.czi", source_used_files_sha256={"/elsewhere/other_name.czi": ""}, versions={"lmproc": "1.4.1"})
        code, log = self.lmproc("convert", second_reading(0.5))
        self.assertEqual((code, pd.read_csv(table).values.tolist()[0]), (0, ["other_name/a", now, "ok", True]), log)
        self.assertIn("WARNING convert: 1 image(s) that an earlier run converted have another folder or name now", log)
        os.rename(self.row["out_tif"], self.row["out_tif"] + ".away")                   # no new image: nothing shows that it is the same one
        lines, _, rows = cv.outside_the_catalogue_lines(self.cfg["output_root"], [self.row])
        self.assertEqual([x["image_now_status"] for x in rows], [cv.NO_IMAGE_NOW] * 3)          # the earlier ones are the only ones (known issue 608)
        self.assertEqual([x["earlier_folder_can_be_deleted"] for x in rows], [False] * 3)
        self.assertEqual(len(lines), 1)

    def test_an_image_whose_source_was_left_out_is_named(self):
        """Known issue 608: the advice on two pixel sizes is to leave one file out, and its image stayed with the wrong scale bar, without a word."""
        now, table = self.converted("left_out")
        self.earlier("left", "a", source="/elsewhere/other.czi", source_used_files_sha256={"/elsewhere/other.czi": "a" * 64}, versions={"lmproc": "1.5.0"})
        code, log = self.lmproc("convert", second_reading(0.5))
        self.assertEqual(code, 0, log)
        self.assertIn("WARNING convert: 1 image(s) of an earlier run stay in the output folders, and the catalogue has no image of them now", log)
        self.assertEqual(pd.read_csv(table, keep_default_na=False).values.tolist(), [["left/a", "", cv.NO_IMAGE_NOW, False]])

    def test_an_image_with_damaged_planes_after_a_change_of_the_setting(self):
        """Known issue 609."""
        rec = dict(status="ok", verification=dict(second_decoder=dict(planes_unreadable=2, passed=None)))
        self.assertIn("the data of 2 plane(s) cannot be decoded", cv.damage_setting_changed(rec, "refuse"))
        for other, now in ((rec, "convert"), (dict(rec, status="FAILED"), "refuse"), (dict(rec, verification={}), "refuse"), ({}, "refuse")):
            self.assertEqual(cv.damage_setting_changed(other, now), "")
        self.assertEqual(cv.damage_setting_changed(rec, "refuse", second_on=False), "")          # made again, nothing would find the damage
        self.converted("damaged")
        with open(cv.record_path(self.row), "w", encoding="utf8") as fh:
            json.dump(dict(self.rec, verification=dict(self.rec["verification"], second_decoder=dict(planes_unreadable=1, passed=None, status="not compared"))), fh)
        self.cfg["convert"]["on_incomplete_source"] = "convert"
        self.assertIn("already done 1", self.lmproc("convert", second_reading(0.5))[1])
        self.cfg["convert"]["on_incomplete_source"] = "refuse"
        self.assertIn(cv.RESUME_DAMAGED, self.lmproc("convert", second_reading(0.5))[1])

    def test_an_image_of_a_later_file_is_only_to_be_deleted_when_there_is_one_of_all_files(self):
        """The line said "use that one, and delete these" also when the image of the whole recording was refused or not converted yet, so that the only one was deleted."""
        self.converted("parts")
        ours = next(iter(self.rec["source_used_files_sha256"].values()))
        for folder, files in ("part", {"/src/E (1).czi": "b" * 64}), ("other", {"/src/F (1).czi": "c" * 64}), ("none", {}):
            self.earlier(folder, "a", source="/src/E (1).czi", source_used_files_sha256=files, versions={"lmproc": "1.4.1"})
        with open(cv.record_path(self.row), "w", encoding="utf8") as fh:                # the image of now was made of two files
            json.dump(dict(self.rec, source_used_files_sha256={"/src/E.czi": ours, "/src/E (1).czi": "b" * 64}), fh)

        def said():
            lines = cv.outside_the_catalogue_lines(self.cfg["output_root"], [self.row])[0]
            return {what: [x.rsplit(": ", 1)[1] for x in lines if what in x] for what in ("is there now, under the name", "There is no image now")}
        self.assertEqual(said(), {"is there now, under the name": ["part/a"], "There is no image now": []})
        with mock.patch("lmproc.czi_names.parts_not_read", return_value=iter(["/src/E.czi"])), mock.patch("os.path.isfile", return_value=True):
            self.assertEqual(said(), {"is there now, under the name": ["part/a"], "There is no image now": ["other/a"]})
        os.rename(self.row["out_tif"], self.row["out_tif"] + ".away")
        with mock.patch("lmproc.czi_names.parts_not_read", side_effect=lambda *a: iter(["/src/E.czi"])), mock.patch("os.path.isfile", return_value=True):
            self.assertEqual(said(), {"is there now, under the name": [], "There is no image now": ["other/a, part/a"]})

    def test_the_table_is_open_in_another_program(self):
        """Windows does not let a file be moved that a spreadsheet program holds open: `convert` ended with a traceback, although the WARNING says to look at this table."""
        _, table = self.converted("open_table")
        self.earlier("old", "a")
        self.assertEqual(self.lmproc("convert", second_reading(0.5))[0], 0)
        real = os.replace

        def replace(a, b):
            if str(a).endswith(cv.EARLIER_IMAGES) or str(b).endswith(os.sep + cv.EARLIER_IMAGES):
                raise PermissionError(13, "The process cannot access the file because it is being used by another process", a)
            return real(a, b)
        with mock.patch("os.replace", replace):
            code, log = self.lmproc("convert", second_reading(0.5), "--force")
            self.assertEqual((code, "STOPPED: earlier_images.csv in" in log, "OK   " in log), (1, True, False), log)
            with mock.patch("lmproc.report.build_reports", return_value={}):
                code, log = self.lmproc("report", second_reading(0.5))
        self.assertEqual((code, "ERROR earlier_images.csv in" in log), (1, True), log)
        self.assertEqual((self.lmproc("convert", second_reading(0.5))[0], os.path.exists(table)), (0, True))

    def test_no_table_of_an_earlier_run_stays_with_true(self):
        """The table was made before `convert`: after a conversion that failed or a run that was stopped it still said that the earlier folder can be deleted."""
        now, table = self.converted("stopped")
        self.earlier("old", "a")

        def column():
            return pd.read_csv(table)[["image_now_status", "earlier_folder_can_be_deleted"]].values.tolist() if os.path.exists(table) else None
        self.assertEqual((self.lmproc("convert", second_reading(0.5))[0], column()), (0, [["ok", True]]))
        with mock.patch("lmproc.report.build_reports", return_value={}):
            self.assertEqual((self.lmproc("report", second_reading(0.5))[0], column()), (0, [["ok", True]]))
        with mock.patch("lmproc.catalog.build_catalog", return_value=dict(series=pd.DataFrame(), files=pd.DataFrame())):         # the catalogue is that of lmproc()
            self.lmproc("catalog", second_reading(0.5))
            self.assertEqual(column(), [["ok", False]])
            self.lmproc("catalog,convert", second_reading(0.5), "--match", "none_of_them")
            self.assertEqual(column(), [["ok", False]])
            self.assertEqual((self.lmproc("convert", second_reading(0.5))[0], column()), (0, [["ok", True]]))
            folder = os.path.join(self.cfg["output_root"], "old")
            os.rename(folder, folder + "_away"), shutil.move(folder + "_away", self.tmp)
            self.lmproc("catalog", second_reading(0.5))                             # it is deleted: `catalog` alone leaves no table that names it
            self.assertIsNone(column())
            shutil.move(os.path.join(self.tmp, "old_away"), folder)
        for error, code in ((KeyboardInterrupt, 130), (RuntimeError, None)):
            with self.subTest(error):
                self.assertEqual((self.lmproc("convert", second_reading(0.5))[0], column()), (0, [["ok", True]]))
                with mock.patch("lmproc.jobs.convert_file", side_effect=error):
                    if code is None:
                        self.assertRaises(error, self.lmproc, "convert", second_reading(0.5))
                    else:
                        self.assertEqual(self.lmproc("convert", second_reading(0.5))[0], code)
                self.assertIsNone(column())
        with open(self.src, "wb") as fh:                                            # nothing can be read from it any more
            fh.write(b"no image")
        code, log = self.lmproc("convert", second_reading(0.5))
        self.assertEqual((code, column()), (1, [["FAILED_NOT_CONVERTED", False]]), log)
        self.assertIn("but for 1 of them there is no new image yet", log)


if __name__ == "__main__":
    unittest.main()
