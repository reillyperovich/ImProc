# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests that planes which hold nothing but zeros are named (lmproc.verify.planes_of_zeros; known issue 231).

Purpose
    A recording that was stopped keeps its full size in a Leica .lif, and every reader gives zeros for the planes that were
    never recorded. These tests show which images are named: those with some black planes, by the SHA-256 that every record of
    a conversion holds, so those of earlier versions too; that an image of which all planes or none are black is not named, nor
    one whose record says already that planes were never recorded; that `convert` says it in one line at its end that names 20
    images at most; and that the column source_check_note of conversion_log.csv has it.
Inputs
    no microscope file and no Java: records of conversions are written here into a temporary folder.
How to run
    python -m unittest discover -s tests/lmproc -p test_planes_of_zeros.py -v      (repository root, environment lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import hashlib
import os
import sys
import tempfile
import unittest

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), HERE]

import test_core_failure_reporting as core  # noqa: E402
from lmproc import convert, czi_names  # noqa: E402
from lmproc import report as rp  # noqa: E402
from lmproc.verify import planes_of_zeros  # noqa: E402

SHAPE = (3, 5)                                                                       # rows, columns
NOTE = ("2 of the 4 planes hold nothing but zeros (Z 1 C 1 T 2, Z 1 C 2 T 2, counted from 1): they were never recorded, as when a recording was "
        "stopped, or nothing was seen there")


def record(black, pixel_type="uint16", dtype="<u2", samples=1, **more):
    """The record of an image of two channels and two time points; black: the planes, counted from 0, that are zeros."""
    planes = [np.zeros(SHAPE + (samples,), dtype) for _ in range(4)]
    for k in set(range(4)) - set(black):
        planes[k][-1, -1, -1] = k + 1                                                 # one sample is enough for a picture; no two are equal
    return {"status": "ok", "series_info": dict(pixel_type=pixel_type, size_x=SHAPE[1], size_y=SHAPE[0], rgb_channel_count=samples),
            "plane_zct": [[0, 0, 0], [0, 1, 0], [0, 0, 1], [0, 1, 1]],
            "plane_sha256": [hashlib.sha256(p.tobytes()).hexdigest() for p in planes], **more}


class TestPlanesOfZeros(unittest.TestCase):
    def test_some_black_planes_are_named(self):
        self.assertEqual(planes_of_zeros(record([2, 3])), NOTE)
        self.assertTrue(planes_of_zeros(record([3])).startswith("1 of the 4 planes holds nothing but zeros (Z 1 C 2 T 2, counted from 1)"))

    def test_every_pixel_type_and_colour_images(self):
        for pixel_type, dtype in dict(int8="i1", uint8="u1", int16="<i2", uint16=">u2", int32="<i4", uint32="<u4", float="<f4",
                                      double="<f8").items():
            for samples in (1, 3):
                with self.subTest(pixel_type=pixel_type, samples=samples):
                    self.assertEqual(planes_of_zeros(record([2, 3], pixel_type, dtype, samples)), NOTE)
                    self.assertEqual(planes_of_zeros(record([], pixel_type, dtype, samples)), "")

    def test_all_or_none(self):
        """A picture that is black altogether, and an image of one plane, are not taken for a stopped recording."""
        self.assertEqual(planes_of_zeros(record([])), "")
        self.assertEqual(planes_of_zeros(record([0, 1, 2, 3])), "")
        one = record([0])
        one.update(plane_zct=one["plane_zct"][:1], plane_sha256=one["plane_sha256"][:1])
        self.assertEqual(planes_of_zeros(one), "")

    def test_the_planes_are_named_in_every_format(self):
        """The records of an .ims and of a .czi can say already that planes were never recorded, and not which ones."""
        said = f"the file holds 3 of the 4 planes that its channels, Z positions and time points make: {czi_names.NEVER_RECORDED} 1."
        want = planes_of_zeros(record([2]))
        self.assertIn("1 of the ", want)
        for more in (dict(verification={"second_decoder": {"planes_not_recorded": 1}}), dict(source_check={"outcome": "complete", "warning": said}),
                     dict(source_check={"outcome": "ends in zeros", "warning": "zeros"})):
            self.assertEqual(planes_of_zeros(record([2], **more)), want)

    def test_a_record_that_does_not_hold_the_values(self):
        for bad in ({}, {"status": "ok"}, {**record([2]), "series_info": None}, {**record([2]), "series_info": {"pixel_type": "bit"}},
                    {**record([2]), "plane_sha256": None}):
            self.assertEqual(planes_of_zeros(bad), "")

    def test_the_line_of_convert_and_the_column_of_the_table(self):
        """Images that an earlier version converted are named from their records; one line, 20 names, and no other status."""
        with tempfile.TemporaryDirectory() as tmp:
            cfg = core.template_cfg(tmp)
            rows = []
            for k in range(24):
                r = core.two_channel_row(cfg["output_root"], f"i{k:02d}")
                r.update(path=os.path.join("R", f"i{k:02d}.lif"), size_x=5, size_y=3, size_z=1, size_c=2, size_t=2, pixel_type="uint16", ext=".lif",
                         series_class="raw", rel=f"i{k:02d}.lif", root="R", session="s", physical_size_x_um=0.5, physical_size_z_um=float("nan"),
                         acq_local_date="2030-01-01", date_source="metadata", construct_window="", naming_status="CONFIRMED")
                rec = record([] if k == 23 else [2, 3])
                if k == 1:
                    rec["source_check"] = {"outcome": "ends in zeros", "reason": "3", "warning": "the file ends in zeros"}
                core.write_record(r, **rec, output_bytes=1, uncompressed_bytes=2)
                with open(r["out_tif"], "wb") as fh:
                    fh.write(b"x")                                  # output_bytes=1: the size that the record has
                rows.append(r)
            names = [f"{r['out_folder']}/{r['out_base']}" for r in rows]
            line, = convert.black_plane_lines(rows)
            self.assertIn("in 23 image(s) some planes hold nothing but zeros", line)
            self.assertTrue(all(n in line for n in names[:20]) and not any(n in line for n in names[20:]))
            self.assertIn(", and 3 more. Look which of the two it is: leave planes that were never recorded out of measurements", line)
            self.assertEqual(convert.black_plane_lines(rows[23:]), [])
            for said in ({"verification": {"second_decoder": {"planes_not_recorded": 2}}}, {"source_check": {"warning": czi_names.NEVER_RECORDED}}):
                core.write_record(rows[23], **record([2, 3], **said))                                  # it is named in this line all the same
                self.assertIn("in 24 image(s)", convert.black_plane_lines(rows)[0])
            core.write_record(rows[23], **record([]), output_bytes=1, uncompressed_bytes=2)
            core.write_record(rows[0], **{**record([2, 3]), "status": "FAILED_VERIFICATION"})      # one that failed has no output to look at
            self.assertIn("in 22 image(s)", convert.black_plane_lines(rows)[0])
            core.write_record(rows[0], **record([2, 3]), output_bytes=1, uncompressed_bytes=2)

            core.write_catalog(cfg["work_dir"], rows)
            pd.DataFrame([dict(path=r["path"], file_class="raw", bytes=1, payload_bytes=1, reason="", converted_copy="")
                          for r in rows]).to_csv(os.path.join(cfg["work_dir"], "catalog_files.csv"), index=False)
            self.assertEqual(rp.build_reports(cfg, core.VERSIONS, log=lambda *x: None)["series_converted_ok"], 24)
            t = pd.read_csv(os.path.join(cfg["work_dir"], "reports", "conversion_log.csv"), keep_default_na=False).set_index("image")
            self.assertEqual(set(t.status), {"ok"})
            self.assertEqual((t.source_check_note["i00"], t.source_check_note["i01"], t.source_check_note["i23"]),
                             (NOTE, "the file ends in zeros. " + NOTE, ""))
            said = f"the file holds 6 of the 8 planes: {czi_names.NEVER_RECORDED} 2."                    # a .czi whose recording was stopped
            core.write_record(rows[2], **record([2, 3], source_check={"outcome": "complete", "reason": "", "warning": said}), output_bytes=1,
                              uncompressed_bytes=2)
            rp.build_reports(cfg, core.VERSIONS, log=lambda *x: None)
            t = pd.read_csv(os.path.join(cfg["work_dir"], "reports", "conversion_log.csv"), keep_default_na=False).set_index("image")
            self.assertEqual(t.source_check_note["i02"], f"{said} {NOTE}")


if __name__ == "__main__":
    unittest.main()
