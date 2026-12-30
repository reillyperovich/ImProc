# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of lmproc.qc.earlier_sizes: the QC sheets and thumbnails draw no scale bar from a pixel size that an earlier version of ImProc
compared with nothing (KNOWN_ISSUES 192).

Inputs
    one small OME-TIFF with pixels of 0.5 um, its conversion record and a catalogue, all written here (no microscope data)
How to run
    python -m unittest discover -s tests/lmproc/qc -t .
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import json
import os
import tempfile
import unittest

import numpy as np
import pandas as pd
import tifffile

from lmproc.qc import cli, earlier_sizes
from lmproc.qc.guards import pixel_size_for_bar


class EarlierSizes(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="lmproc_qc_test_")               # rule: nothing is deleted
        self.tif = os.path.join(self.root, "s", "tif", "img.ome.tif")
        self.record = os.path.join(self.root, "s", "meta", "img.conversion.json")
        for p in (self.tif, self.record):
            os.makedirs(os.path.dirname(p))
        a = np.random.default_rng(2).integers(0, 4000, size=(1, 240, 300), dtype=np.uint16)
        tifffile.imwrite(self.tif, a, metadata={"axes": "CYX", "PhysicalSizeX": 0.5, "PhysicalSizeY": 0.5, "Channel": {"Name": ["GFP"]}})
        earlier_sizes.WORK_DIRS[:] = []

    def converted_by(self, version, status="ok"):
        rec = dict(status=status, source="/data/img.czi", source_series=0, versions=dict(lmproc=version), verification={},
                   series_info=dict(physical_size_x_um=0.5, physical_size_y_um=0.5, size_z=1),
                   physical_size_written={a: dict(um=0.5, source="bioformats") for a in "xy"})
        with open(self.record, "w", encoding="utf8") as fh:
            json.dump(rec, fh)

    def catalogue(self, stated, version="1.4.1", folder=None):
        """catalog_series.csv with the size that the source file states, as `catalog` of `version` writes it."""
        folder = folder or os.path.join(self.root, "_pipeline")
        os.makedirs(folder, exist_ok=True)
        size = dict(x_um=stated, y_um=stated, source="test", convention="per pixel", not_checked=dict(z="test"))
        row = dict(path="/data/img.czi", series=0, ext=".czi", action="convert", out_folder="s", out_base="img", out_tif=self.tif,
                   physical_size_x_um=0.5, physical_size_y_um=0.5, enrich=json.dumps(dict(vendor_pixel_size=size)))
        if version:
            row["catalog_version"] = version
        pd.DataFrame([row]).to_csv(os.path.join(folder, "catalog_series.csv"), index=False)

    def refused(self):
        with self.assertRaises(ValueError) as e:
            pixel_size_for_bar(self.tif, "0.5;0.5;")
        return str(e.exception)

    def test_an_image_of_this_version_or_of_another_program(self):
        self.assertEqual(pixel_size_for_bar(self.tif, "0.5;0.5;"), 0.5)       # no record: LmProc did not write it
        for version in ("1.4.1", "1.5.0", "2.0.0"):
            self.converted_by(version)
            self.assertEqual(pixel_size_for_bar(self.tif, "0.5;0.5;"), 0.5)

    def test_an_image_of_an_earlier_version_needs_the_new_catalogue(self):
        """Table 01 and the OME-TIFF have the same wrong size, so comparing the two cannot show it."""
        for version in ("1.4.0", "1.2.0", None):
            self.converted_by(version)
            self.assertIn("did not compare this pixel size: run all steps of this version first", self.refused())
        self.catalogue(0.5, version="")                                         # the catalogue is of 1.4.0, too
        self.assertIn("did not compare this pixel size", self.refused())
        self.catalogue(0.05)
        os.utime(os.path.join(self.root, "_pipeline", "catalog_series.csv"), (1.9e9, 1.9e9))
        self.assertIn("X 0.5 um, stated 0.05 um", self.refused())
        self.catalogue(0.5)
        os.utime(os.path.join(self.root, "_pipeline", "catalog_series.csv"), (1.91e9, 1.91e9))
        self.assertEqual(pixel_size_for_bar(self.tif, "0.5;0.5;"), 0.5)

    def test_a_catalogue_in_another_folder(self):
        self.converted_by("1.4.0")
        away = os.path.join(tempfile.mkdtemp(prefix="lmproc_qc_test_"), "work")
        self.catalogue(0.5, folder=away)
        self.assertIn("did not compare this pixel size", self.refused())
        earlier_sizes.WORK_DIRS[:] = [away]
        self.assertEqual(pixel_size_for_bar(self.tif, "0.5;0.5;"), 0.5)

    def test_an_image_that_is_not_ok(self):
        self.converted_by("1.4.1", status="FAILED_VERIFICATION")
        self.assertIn("status FAILED_VERIFICATION: run convert", self.refused())

    def test_the_sheet_has_no_bar_and_its_row_is_not_ok(self):
        self.converted_by("1.4.0")
        work = os.path.join(self.root, "work")
        os.makedirs(os.path.join(work, "review"))
        away = os.path.join(self.root, "elsewhere", "deeper")
        self.catalogue(0.5, folder=away)
        for name, row in (("render_list_round2.csv", dict(display_channel=0, fl_channels=json.dumps([[0, "green"]]), um_per_px=0.5)),
                          ("review_key_round2_UNBLINDED.csv", dict(item_id="X-1", tif_path=self.tif))):
            pd.DataFrame([dict(code="W001", **row)]).to_csv(os.path.join(work, "review", name), index=False)
        for more, code, bar in (((), 1, None), (("--work-dir", away), 0, 20.0)):
            with self.subTest(more), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(["review-sheets", "--round", "2", "--work", work, *more]), code)
                row = pd.read_csv(os.path.join(work, "review", "render_log_round2.csv")).iloc[0]
                self.assertEqual((None if pd.isna(row.scale_bar_um) else row.scale_bar_um, row.status == "ok"), (bar, code == 0), row.status)

    def test_a_thumbnail_of_an_earlier_version_gives_no_bar(self):
        z = dict(um_per_px=np.float64(0.5))
        self.assertTrue(np.isnan(earlier_sizes.thumbnail_size(z)))
        self.assertTrue(np.isnan(earlier_sizes.thumbnail_size(dict(z, made_from=np.array(json.dumps(dict(pixel_size_um="0.5")))))))
        self.assertTrue(np.isnan(earlier_sizes.thumbnail_size(dict(z, made_from=np.array("")))))
        self.assertEqual(earlier_sizes.thumbnail_size(dict(z, made_from=np.array(json.dumps({earlier_sizes.SIZE_ASKED: True})))), 0.5)


if __name__ == "__main__":
    unittest.main()
