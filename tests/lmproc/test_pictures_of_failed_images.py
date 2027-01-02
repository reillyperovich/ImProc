# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of the pictures of an image that is not verified any more (known issue 271).

Purpose
    Up to 1.4.1 `render` drew an image again whose OME-TIFF was gone (its projection was still there), while the tables of the same run said
    OUTPUT_MISSING; and the pictures of an earlier conversion stayed under their names after the new conversion had failed, until `render` and
    `analyse` ran. These tests show that
      * `render` draws nothing of an image whose OME-TIFF is gone or has another size, counts it as failed and says what to do;
      * after a conversion that failed, `convert` alone moves the earlier pictures, figures and tables to _superseded/, and deletes none;
      * the pictures of an image whose earlier output stays in use (its source is cut now) stay, too;
      * other images are not touched.
Inputs
    none: the stand-in reader of test_convert_jobs.py (no Java, no microscope file) in a temporary folder.
How to run
    python -m unittest discover -s tests/lmproc -p test_pictures_of_failed_images.py -v    (repository root, environment lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lmproc import complete, jobs  # noqa: E402
from lmproc import convert as cv  # noqa: E402
import test_changed_files as tc  # noqa: E402
import test_convert_jobs as tj  # noqa: E402

FOLDER = tc.FOLDER


class PicturesOfFailedImages(tc.Changed):
    def pngs(self, base, *aside):
        return [f for f in self.names(self.root, "png", *aside) if base in f]

    def test_render_draws_nothing_when_the_ome_tiff_is_gone_or_has_another_size(self):
        for what, change in (("OUTPUT_MISSING", os.remove), ("OUTPUT_CHANGED", lambda p: os.truncate(p, 100))):
            with self.subTest(what):
                self.assertEqual(self.run_steps("render")[0]["render"], 0)
                whole = self.pngs("b_01")
                self.assertTrue(self.pngs("a_01"))
                change(self.a["out_tif"])
                failed, logs = self.run_steps("render")
                self.assertEqual(failed["render"], 1, logs)
                line, = [x for x in logs if x.startswith("render ERROR a_01: ")]
                self.assertIn(what, line)
                self.assertIn("Run --steps convert", line)
                self.assertEqual((self.pngs("a_01"), self.pngs("b_01")), ([], whole))
                self.assertEqual(self.convert_again()[0]["convert"], 0)          # and everything is as before
                self.assertEqual(self.run_steps("render")[0]["render"], 0)
                self.assertTrue(self.pngs("a_01"))

    def test_a_projection_that_is_gone_is_made_again_by_convert(self):
        """Known issue 530: `convert` took the image as done, `render` ended in an error each time, and its good pictures were moved away."""
        self.assertEqual(self.run_steps("render")[0]["render"], 0)
        before, proj = self.pngs("a_01"), cv.series_records(os.path.join(os.path.dirname(os.path.dirname(self.a["out_tif"])), "meta"), "a_01")[2]
        os.remove(proj)
        failed, logs = self.run_steps("render")
        self.assertEqual(failed["render"], 1, logs)
        self.assertTrue(any("a_01.proj.npz is not in meta/ any more: run convert" in x for x in logs), logs)
        self.assertEqual(self.convert_again()[0]["convert"], 0)
        self.assertTrue(os.path.exists(proj))
        self.assertEqual(self.run_steps("render")[0]["render"], 0)
        self.assertEqual(self.pngs("a_01"), before)

    def fail(self, order):
        """a.vsi is replaced by another file, whose conversion fails."""
        with open(self.a["path"], "wb") as fh:
            fh.write(b"another file, " * 50 + order.encode())
        os.environ[order] = "a.vsi"
        failed, logs, _ = self.convert_again()
        self.assertEqual(failed["convert"], 1, logs)
        return logs

    def test_convert_alone_moves_the_pictures_of_an_image_that_failed(self):
        for order in (tj.FAIL, tj.BAD):                                 # an error while it is read; the file cannot be opened
            with self.subTest(order):
                self.assertEqual(self.run_steps("render", "analyse")[0]["render"], 0)
                before, others, figures = self.pngs("a_01"), self.pngs("b_01"), self.analysis_files("a_01")
                self.assertTrue(before and figures)
                logs = self.fail(order)
                self.assertNotEqual(cv.recorded_conversion(self.a)[0], "ok")
                self.assertEqual((self.pngs("a_01"), self.pngs("b_01"), self.analysis_files("a_01")), ([], others, {}), logs)
                aside = self.pngs("a_01", "_superseded")
                self.assertTrue(all(any(x.endswith(f) for x in aside) for f in before), aside)
                self.assertTrue(any("are moved to _superseded/" in x for x in logs), logs)
                os.environ.pop(order)
                self.assertEqual(self.convert_again()[0]["convert"], 0)

    def test_pictures_of_an_output_that_stays_in_use_stay(self):
        self.assertEqual(self.run_steps("render")[0]["render"], 0)
        before = self.pngs("a_01")
        cut = dict(complete.check(self.a["path"]), outcome=complete.INCOMPLETE, reason="cut short")
        good = jobs.check_source
        with open(self.a["path"], "r+b") as fh:                                  # not the file that was converted: the output of the whole one stays
            fh.truncate(11)
        with mock.patch.object(jobs, "check_source", lambda p: cut if p == self.a["path"] else good(p)):
            failed, logs, _ = self.convert_again()
        self.assertEqual((failed["convert"], cv.recorded_conversion(self.a)[0]), (1, "ok"), logs)
        self.assertEqual(self.pngs("a_01"), before, logs)


del tc.Changed                                    # its tests run from their own file


if __name__ == "__main__":
    unittest.main()
