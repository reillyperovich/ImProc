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
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
import pandas as pd
import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_cli_strict import filled  # noqa: E402
from test_failed_conversions import java_missing, series_row  # noqa: E402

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
        for earlier, now, want in (((V.SIZE_CONFIRMED, "0.2 um"), (V.SIZE_CONFIRMED, more), (V.SIZE_CONFIRMED, more)),
                                   ((V.SIZE_CONFIRMED, "0.2 um"), (V.SIZE_NOT_COMPARED, "no second reading"), (V.SIZE_CONFIRMED, "0.2 um")),
                                   ((V.SIZE_NOT_COMPARED, "nothing"), (V.SIZE_CONFIRMED, more), (V.SIZE_CONFIRMED, more))):
            for source, expected in (("bioformats", want), ("vendor", earlier)):                      # vendor: the present reading is the one that wrote it
                with self.subTest(earlier=earlier, now=now, source=source), \
                        mock.patch.object(cv, "recorded_conversion", return_value=("ok", {"verification": {"pixel_size_check": earlier}})), \
                        mock.patch.object(cv, "written_size_now", return_value=({"x": {"source": source}}, now)), \
                        mock.patch.object(cv, "bar_size_check", side_effect=lambda check, written: check):
                    self.assertEqual(cv.recorded_bar_size_check({}), expected)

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
        self.assertIn("scale bars rest on one reading of it alone", log)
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
        said = "for 1 of these 1 image(s) nothing was compared, because 1.4.0 or an earlier version wrote the catalogue"
        for version in ("", "1.4.1"):
            with self.subTest(version):
                self.archive("why_" + (version or "earlier"))
                for more in ((), ("--force",)):
                    code, log = self.lmproc("convert", {}, *more, version=version)
                    self.assertEqual((code, said in log, "Run --steps catalog,convert" in log), (0, not version, not version), log)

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
                for _ in range(2 if given is not None else 0):
                    self.assertEqual(self.lmproc("convert", given)[0], 0)
                    with open(path, encoding="utf8") as fh:
                        now = json.load(fh)
                    self.assertEqual(now.pop(cv.COMPARED_LATER)["outcome"], V.SIZE_CONFIRMED)
                    self.assertEqual(now, json.loads(json.dumps(before)))
                gone = [dict(self.row, series=9, out_base="another", out_tif=self.row["out_tif"].replace(self.row["out_base"], "another"))]
                old, wrong, moved, unread, _ = cv.outside_the_catalogue(self.cfg["output_root"], [dict(gone[0], path="/gone/b.lif")])
                self.assertEqual((bool(old or unread), wrong, moved), (named, [], []))

    def test_an_image_that_a_later_run_could_not_compare_goes_on_being_named(self):
        """1.4.1 noted for an image of 1.4.0 that nothing could confirm its size, and then took this note for a comparison: once the source file was away, no step named the image."""
        self.archive("later_without_a_reading")
        self.lmproc("convert", {})                                  # the file has no second reading
        path = cv.record_path(self.row)
        with open(path, encoding="utf8") as fh:
            before = dict(json.load(fh), versions={"lmproc": "1.3.1"})
        with open(path, "w", encoding="utf8") as fh:
            json.dump(before, fh)
        for _ in range(2):
            code, log = self.lmproc("convert", {})
            self.assertEqual(code, 0)
            self.assertIn("confirmed by a second reading of the file 0, not compared 1", log)
        other = [dict(self.row, series=9, out_base="another", path="/gone/b.lif", out_tif=self.row["out_tif"].replace(self.row["out_base"], "another"))]
        old, wrong, moved, unread, _ = cv.outside_the_catalogue(self.cfg["output_root"], other)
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
                json.dump(dict(rec, status=status, source=source, versions={"lmproc": version} if version else {}), fh)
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


if __name__ == "__main__":
    unittest.main()
