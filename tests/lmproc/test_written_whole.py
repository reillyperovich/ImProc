# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests that a run which is stopped while it writes leaves no part of a file under its name (known issue 277).

Purpose
    `render`, `analyse` and `report` wrote their pictures, figures and tables straight to their place. A run that was killed in that moment
    left a picture that is cut, and the table of the run before called it ok. Each writer is stopped here in the middle of a file.
Inputs
    none: small arrays and tables that are made here; no Java, no microscope file
How to run
    python -m unittest discover -s tests/lmproc -p test_written_whole.py -v      (repository root, environment lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), HERE]


class Killed(BaseException):
    """As a run that is stopped: no `except Exception` catches it."""


def part_of(real, at):
    """`real`, a function that writes to the file named by its argument number `at`, stopped when half of the file is there."""
    def write(*args, **kwargs):
        real(*args, **kwargs)
        with open(args[at], "rb+") as fh:
            fh.truncate(max(1, os.path.getsize(args[at]) // 2))
        raise Killed
    return write


class TestNoPartOfAFile(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = d.name

    def test_a_picture_of_render(self):
        from PIL import Image

        from lmproc import render
        path, a = os.path.join(self.d, "a.png"), np.arange(48, dtype=np.uint8).reshape(4, 4, 3)
        with mock.patch.object(Image.Image, "save", part_of(Image.Image.save, 1)), self.assertRaises(Killed):
            render.save_png(path, a, {"Key": "text"})
        self.assertEqual(os.listdir(self.d), [])
        render.save_png(path, a, {"Key": "text"})
        with Image.open(path) as im:
            self.assertEqual((np.asarray(im).tolist(), im.text["Key"], "improc-provenance" in im.text), (a.tolist(), "text", True))
        self.assertEqual(os.listdir(self.d), ["a.png"])

    def test_the_figures_and_tables_of_analyse(self):
        from lmproc import analysis, flim
        plt = flim._style(flim.settings({}))
        from matplotlib.figure import Figure
        fig = plt.figure(figsize=(1, 1))
        self.addCleanup(plt.close, fig)
        writer = flim._Writer(self.d, "a", {"source": {}, "software": {}}, flim.settings({}), {})
        table = pd.DataFrame({"x": range(9)})
        for write, what, names in (
                (lambda: analysis.save_figure(fig, os.path.join(self.d, "f"), "t", "d", {}), (Figure, "savefig"), ["f.pdf", "f.png"]),
                (lambda: analysis.write_csv(table, os.path.join(self.d, "t.csv")), (pd.DataFrame, "to_csv"), ["t.csv"]),
                (lambda: writer.figure(fig, "k", 1, None, None, "", {}), (Figure, "savefig"), ["a__flim_k.json", "a__flim_k.pdf", "a__flim_k.png"])):
            with self.subTest(names[0]):
                with mock.patch.object(*what, part_of(getattr(*what), 1)), self.assertRaises(Killed):
                    write()
                self.assertEqual([f for f in os.listdir(self.d) if f != "_superseded"], [])
                write()
                self.assertEqual(sorted(f for f in os.listdir(self.d) if f != "_superseded"), names)
                for f in names:
                    os.remove(os.path.join(self.d, f))

    def test_the_tables_of_report(self):
        import test_core_failure_reporting as core
        from lmproc import report
        cfg = core.template_cfg(self.d)
        row = core.two_channel_row(cfg["output_root"], "i1")
        row.update(path="i1.lif", size_x=5, size_y=3, size_z=1, size_c=2, size_t=1, pixel_type="uint16", ext=".lif", series_class="raw", rel="i1.lif", root="R",
                   session="s", physical_size_x_um=0.5, physical_size_z_um=float("nan"), acq_local_date="2030-01-01", date_source="metadata", construct_window="",
                   naming_status="CONFIRMED")
        core.write_catalog(cfg["work_dir"], [row])
        pd.DataFrame([dict(path="i1.lif", file_class="raw", bytes=1, payload_bytes=1, reason="", converted_copy="")]).to_csv(
            os.path.join(cfg["work_dir"], "catalog_files.csv"), index=False)
        with mock.patch.object(pd.DataFrame, "to_csv", part_of(pd.DataFrame.to_csv, 1)), self.assertRaises(Killed):
            report.build_reports(cfg, core.VERSIONS, log=lambda *x: None)
        self.assertEqual(os.listdir(os.path.join(cfg["work_dir"], "reports")), [])
        report.build_reports(cfg, core.VERSIONS, log=lambda *x: None)
        self.assertIn("conversion_log.csv", os.listdir(os.path.join(cfg["work_dir"], "reports")))


class TestOutputsThatCannotBeHandled(unittest.TestCase):
    """Known issue 281: two places where an error of the disk made the next run forget something that is wrong."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.png, self.meta = (os.path.join(d.name, "s", x) for x in ("png", "meta"))
        for x in (self.png, self.meta):
            os.makedirs(x)
        self.row = dict(out_png_dir=self.png, out_base="a", out_tif=os.path.join(d.name, "s", "tif", "a.ome.tif"))

    def test_a_picture_that_cannot_be_read_is_named(self):
        from PIL import Image

        from lmproc import render
        for name in ("a__one.png", "a__two.png"):
            render.save_png(os.path.join(self.png, name), np.zeros((4, 4, 3), np.uint8), {"OME-TIFF": self.row["out_tif"]})
        with open(os.path.join(self.png, "a__no_picture.png"), "wb") as fh:
            fh.write(b"text")
        os.mkdir(os.path.join(self.png, "a__folder.png"))
        real = Image.open

        def opened(path, *a):
            if str(path).endswith(("a__two.png", "a__folder.png")):       # Windows says so for every folder
                raise PermissionError(13, "Permission denied", path)
            return real(path, *a)
        with mock.patch.object(Image, "open", opened):
            self.assertEqual(render.EarlierPngs().set_aside(self.row), (1, ["a__two.png"]))
        self.assertEqual(sorted(os.listdir(self.png)), ["_superseded", "a__folder.png", "a__no_picture.png", "a__two.png"])

    def test_the_record_stays_when_the_new_one_cannot_be_written(self):
        import json

        from lmproc import convert as cv
        path = os.path.join(self.meta, "a.conversion.json")
        with open(path, "w", encoding="utf8") as fh:
            json.dump({"status": "ok", "source_series": 0}, fh)
        with mock.patch.object(cv.json, "dump", side_effect=OSError(28, "No space left on device")), self.assertRaises(OSError):
            cv.record_wrong_pixel_size(self.row, "why")
        self.assertEqual(os.listdir(self.meta), ["a.conversion.json"])
        cv.record_wrong_pixel_size(self.row, "why")
        with open(path, encoding="utf8") as fh:
            self.assertEqual(json.load(fh), {"status": cv.STATUS_WRONG_PIXEL_SIZE, "status_before": "ok", "status_reason": "why", "source_series": 0})
        self.assertEqual(sorted(os.listdir(self.meta)), ["_superseded", "a.conversion.json"])


if __name__ == "__main__":
    unittest.main()
