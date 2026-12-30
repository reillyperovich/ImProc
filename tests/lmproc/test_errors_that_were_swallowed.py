# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""LmProc: an error of a file that a run reads or writes beside the images is named (known issues 260 to 262; since 1.4.2).

What is tested (no Java and no microscope file; an error of the system is put in the place of a call, so the tests give the same
result for an administrator, whom no write protection stops):
  - a PNG of an earlier image that cannot be read is named as one that could not be moved, not passed over;
  - content_hashes.csv that takes no row does not stop the search for duplicates, and is named once; an error of run.log in that
    moment is not taken for one of the source file;
  - a source file that is there but cannot be read: `convert`, and `render` without `convert`, name the images that they take as done;
  - after `convert`, the later steps read no source file a second time and do not name the locked table a second time;
  - an image outside the catalogue whose conversion record cannot be read is named;
  - a colour picture whose original_metadata.json cannot be read says so in display_ranges.csv;
  - crosscheck_lif without Java: one line and exit code 2.

    python -m unittest discover -s tests/lmproc -p test_errors_that_were_swallowed.py -v      (repository root, env lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
import pandas as pd
from PIL import Image, PngImagePlugin

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)
from lmproc import convert as cv  # noqa: E402
from lmproc import dedupe as dd  # noqa: E402
from lmproc import render as rd  # noqa: E402
from lmproc import source_change as sc  # noqa: E402
import test_colour_camera as cc  # noqa: E402
import test_source_state as ss  # noqa: E402

DENIED = PermissionError(13, "Permission denied")


class TestPngThatCannotBeRead(unittest.TestCase):
    def test_named_not_passed_over(self):
        d = tempfile.mkdtemp(prefix="lmproc_png_")
        row = dict(out_png_dir=d, out_base="a", out_tif=os.path.join(d, "a.ome.tif"))
        info = PngImagePlugin.PngInfo()
        info.add_text("OME-TIFF", row["out_tif"])
        Image.fromarray(np.zeros((4, 4), np.uint8)).save(os.path.join(d, "a__merge.png"), pnginfo=info)
        with open(os.path.join(d, "a__no_picture.png"), "wb") as fh:
            fh.write(b"text")                                                     # of a person: neither moved nor named
        whole = Image.open
        with mock.patch.object(rd.Image, "open", side_effect=lambda p: (_ for _ in ()).throw(DENIED) if "merge" in str(p) else whole(p)):
            self.assertEqual(rd.EarlierPngs().set_aside(row), (0, ["a__merge.png"]))
            self.assertEqual(rd.made_of(os.path.join(d, "a__merge.png")), "")     # other callers: as before
        self.assertEqual(rd.EarlierPngs().set_aside(row), (1, []))
        self.assertEqual(sorted(f for f in os.listdir(d) if f.endswith(".png")), ["a__no_picture.png"])


class TestLockedHashTable(unittest.TestCase):
    def test_duplicates_are_found_all_the_same(self):
        d, logs = tempfile.mkdtemp(prefix="lmproc_dup_"), []
        for name in ("a.lif", "b.lif"):
            with open(os.path.join(d, name), "wb") as fh:
                fh.write(b"same" * 100)
        df = pd.DataFrame([dict(path=os.path.join(d, n), file_class="raw", payload_bytes=400, root_priority=0) for n in ("a.lif", "b.lif")])
        unhashed = []
        with mock.patch.object(dd, "add_hash_row", side_effect=DENIED):
            got = dd.find_content_duplicates(df, {"raw"}, {}, os.path.join(d, "content_hashes.csv"), logs.append, unhashed)
        self.assertEqual((len(got), unhashed), (1, []))
        self.assertEqual(len([x for x in logs if x.startswith("WARNING") and "content_hashes.csv cannot be written" in x]), 1, logs)

    def test_a_table_that_cannot_be_read_either(self):
        """A folder in its place, which no program can open as a file: `catalog` ended with a traceback up to 1.4.1."""
        d, logs = tempfile.mkdtemp(prefix="lmproc_dup_"), []
        for name in ("a.lif", "b.lif"):
            with open(os.path.join(d, name), "wb") as fh:
                fh.write(b"same" * 100)
        table = os.path.join(d, "content_hashes.csv")
        os.mkdir(table)
        df = pd.DataFrame([dict(path=os.path.join(d, n), file_class="raw", payload_bytes=400, root_priority=0) for n in ("a.lif", "b.lif")])
        unhashed = []
        got = dd.find_content_duplicates(df, {"raw"}, {}, table, logs.append, unhashed)
        self.assertEqual((len(got), unhashed), (1, []))
        for what in ("read", "written"):
            self.assertEqual(len([x for x in logs if x.startswith("WARNING") and f"content_hashes.csv cannot be {what}" in x]), 1, logs)
        with self.assertRaises(OSError):                       # other callers, without a log: as before
            dd.hash_rows(table, ("mtime_ns", int))

    def test_the_log_on_the_same_full_disk(self):
        refused = []
        with mock.patch.object(dd, "add_hash_row", side_effect=OSError(28, "No space left on device")):
            dd.keep_hash_row("source_hashes.csv", {}, mock.Mock(side_effect=OSError(28, "No space left on device")), refused)
        self.assertEqual(refused, ["source_hashes.csv"])


class TestSourceThatCannotBeRead(ss.SourceCase):
    def test_images_taken_as_done_are_named(self):
        _, _, root = self.run_convert()
        self.put("b.czi", self.whole["b.czi"])                                    # another time of change: the file has to be read
        whole = cv.file_sha256

        def read(path, *a, **k):
            if os.path.basename(path) == "b.czi":
                raise DENIED
            return whole(path, *a, **k)
        with mock.patch.object(cv, "file_sha256", read):
            failed, logs, _ = self.run_convert()
            self.assertIn("ok 0, failed 0, already done 3", self.summary(logs))           # as before
            self.assertEqual(failed, 0)
            said = [x for x in logs if x.startswith(f"WARNING {cv.SOURCE_NOT_READ}")]
            self.assertEqual(len(said), 1, logs)
            self.assertIn("2 image(s) that an earlier run made of it are taken as they are", said[0])
            alone, after = [], []
            rows = self.rows(root)
            self.assertEqual(sc.replaced_sources(rows, tempfile.mkdtemp(), alone.append), {})                  # `render` alone
            self.assertEqual(sc.replaced_sources(rows, tempfile.mkdtemp(), after.append, True, {}, [], {(str(r["out_folder"]), str(r["out_base"])) for r in rows}), {})    # after `convert`, which said it
        self.assertEqual([sum("cannot be read" in x for x in logs) for logs in (alone, after)], [1, 0])

    def test_a_source_that_is_away_is_not_named(self):
        _, _, root = self.run_convert()
        os.remove(self.src("b.czi"))
        row = [r for r in self.rows(root) if r["path"].endswith("b.czi")][0]
        state, why = cv.source_state(row, lambda *a: None, cv.file_sha256)
        self.assertEqual(state, "not compared")
        self.assertNotIn(cv.SOURCE_NOT_READ, why)

    def test_nothing_is_read_or_named_twice(self):
        _, _, root = self.run_convert()
        rows, logs = self.rows(root), []
        read = {}
        for r in rows:
            for path in cv.recorded_sources(r):
                st = os.stat(path)
                read[path, st.st_size, st.st_mtime] = cv.file_sha256(path)
        with mock.patch.object(cv, "file_sha256", side_effect=AssertionError("read again")):
            self.assertEqual(sc.replaced_sources(rows, tempfile.mkdtemp(), logs.append, True, read, ["source_hashes.csv"]), {})
        self.assertEqual(logs, [])


class TestRecordThatCannotBeRead(unittest.TestCase):
    def test_named(self):
        root = tempfile.mkdtemp(prefix="lmproc_record_")
        for folder, name in (("meta", "x.conversion.json"), ("tif", "x.ome.tif")):
            os.makedirs(os.path.join(root, ss.FOLDER, folder))
            with open(os.path.join(root, ss.FOLDER, folder, name), "w", encoding="utf8") as fh:
                fh.write('{"status": ')
        lines, n_wrong, earlier = cv.outside_the_catalogue_lines(root, [])
        self.assertEqual((len(lines), n_wrong, len(earlier)), (1, 0, 0))
        self.assertIn("the conversion record of 1 image(s) in the output folders that the catalogue does not hold cannot be read", lines[0])
        self.assertTrue(lines[0].endswith(f"{ss.FOLDER}/x"), lines[0])


class TestColourPictureWithoutItsMetadata(unittest.TestCase):
    setUp, draw = cc.TestColourCamera.setUp, cc.TestColourCamera.draw

    def test_range_source_says_so(self):
        from lmproc import analysis
        img = np.round(cc.GRADIENT * 1000)
        good = self.draw(img, "uint16", stated=14)["rgb"][1]
        self.assertEqual((good["hi"], good["range_source"]), (16383, "full range of 14 bits (colour camera)"))
        with mock.patch.object(analysis, "bits_of_the_file", side_effect=DENIED):
            bad = self.draw(img, "uint16", stated=14)["rgb"][1]
        self.assertEqual((bad["hi"], bad["range_source"]), (1023, "full range of 10 bits (colour camera); original_metadata.json could not be read, "
                                                                  "so the bits that the file states are not known"))


class TestCrosscheckWithoutJava(unittest.TestCase):
    def test_exit_code_2(self):
        from lmproc.tools import crosscheck_lif as xc
        d = tempfile.mkdtemp(prefix="lmproc_xc_")
        pd.DataFrame([dict(path="a.lif", ext=".lif", action="convert", series=0)]).to_csv(os.path.join(d, "c.csv"), index=False)
        with mock.patch.object(xc, "start_jvm", side_effect=FileNotFoundError("no Java was found")), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(xc.main(["--catalog", os.path.join(d, "c.csv"), "--out", os.path.join(d, "o.csv")]), 2)
        self.assertEqual(err.getvalue(), "crosscheck_lif: no Java was found\n")
        self.assertFalse(os.path.exists(os.path.join(d, "o.csv")))


if __name__ == "__main__":
    unittest.main()
