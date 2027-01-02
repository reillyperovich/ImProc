# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests that planes which hold exactly the picture of an earlier plane are named (lmproc.verify.repeated_planes; known issue 236).

Purpose
    NIS-Elements fills a channel that was recorded at some time points only with copies of its last picture, and a recording
    can repeat a picture. The pixels are those of the file, so every check passes, and a curve over them shows no measurement.
    These tests show that such planes are found by the SHA-256 that every record of a conversion holds; that planes of zeros
    and scans of one row are left out; and that `convert` and conversion_log.csv say it.
Inputs
    no microscope file and no Java: records of conversions are written here into a temporary folder.
How to run
    python -m unittest discover -s tests/lmproc -p test_repeated_planes.py -v      (repository root, environment lmproc)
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
from lmproc import convert  # noqa: E402
from lmproc import report as rp  # noqa: E402
from lmproc.verify import repeated_planes  # noqa: E402

WHY = "): a channel that was recorded at fewer time points or depths than the others was filled up with copies, the recording repeated a picture, or all pixels have one value"


def record(pictures, zct=None, rows=3, columns=5):
    """The record of an image of two channels over time. pictures: one letter for each plane, "0" a plane of zeros; equal letters are equal pictures."""
    zct = zct or [[0, k % 2, k // 2] for k in range(len(pictures))]
    planes = [np.full((rows, columns), 0 if p == "0" else ord(p), "<u2") for p in pictures]
    return {"status": "ok", "series_info": dict(pixel_type="uint16", size_x=columns, size_y=rows, rgb_channel_count=1), "plane_zct": zct,
            "plane_sha256": [hashlib.sha256(p.tobytes()).hexdigest() for p in planes]}


class TestRepeatedPlanes(unittest.TestCase):
    def test_a_channel_that_was_recorded_once(self):
        self.assertEqual(repeated_planes(record("AbAcAdAeAf")), "4 of the 10 planes hold exactly the picture of an earlier plane "
                         "(C 1 T 2 = C 1 T 1, C 1 T 3 = C 1 T 1, C 1 T 4 = C 1 T 1, ..., counted from 1" + WHY)

    def test_one_picture_that_came_twice(self):
        """Seen in a public .oif: two time points are those of four time points before."""
        self.assertEqual(repeated_planes(record("abcdefab", [[0, 0, t] for t in range(8)])),
                         "2 of the 8 planes hold exactly the picture of an earlier plane (T 7 = T 1, T 8 = T 2, counted from 1" + WHY)
        self.assertTrue(repeated_planes(record("aba", [[z, 0, 0] for z in range(3)])).startswith(
            "1 of the 3 planes holds exactly the picture of an earlier plane (Z 3 = Z 1, counted from 1)"))

    def test_nothing_to_say(self):
        for pictures in ("", "a", "abcdef", "0000", "a0b0c0"):                        # planes of zeros have a note of their own (known issue 231)
            with self.subTest(pictures=pictures):
                self.assertEqual(repeated_planes(record(pictures)), "")
        self.assertTrue(repeated_planes(record("a0a0")).startswith("1 of the 4 planes holds exactly"))

    def test_scans_of_one_row_are_left_out(self):
        self.assertEqual(repeated_planes(record("aaaa", rows=1)), "")
        self.assertNotEqual(repeated_planes(record("aaaa", rows=2)), "")

    def test_a_record_that_does_not_hold_the_values(self):
        full = record("aaaa")
        for bad in ({}, {"status": "ok"}, {**full, "series_info": None}, {**full, "series_info": {**full["series_info"], "pixel_type": "bit"}},
                    {**full, "plane_sha256": None}, {**full, "plane_zct": None}, {**full, "plane_zct": full["plane_zct"][:2]}):
            self.assertEqual(repeated_planes(bad), "")

    def test_the_line_of_convert_and_the_column_of_the_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = core.template_cfg(tmp)
            rows = []
            for k, pictures in enumerate(["AbAc", "A0A0", "abcd"] + ["AbAc"] * 21):
                r = core.two_channel_row(cfg["output_root"], f"i{k:02d}")
                r.update(path=os.path.join("R", f"i{k:02d}.nd2"), size_x=5, size_y=3, size_z=1, size_c=2, size_t=2, pixel_type="uint16", ext=".nd2",
                         series_class="raw", rel=f"i{k:02d}.nd2", root="R", session="s", physical_size_x_um=0.5, physical_size_z_um=float("nan"),
                         acq_local_date="2030-01-01", date_source="metadata", construct_window="", naming_status="CONFIRMED")
                core.write_record(r, **record(pictures), output_bytes=1, uncompressed_bytes=2)
                with open(r["out_tif"], "wb") as fh:
                    fh.write(b"0")                                                    # as many bytes as the record says
                rows.append(r)
            line, = convert.repeated_plane_lines(rows)
            self.assertIn("in 23 image(s) some planes hold exactly the picture of an earlier plane", line)
            self.assertIn(", and 3 more. A copy is no measurement", line)
            self.assertEqual(convert.repeated_plane_lines(rows[2:3]), [])
            core.write_record(rows[3], **{**record("AbAc"), "status": "FAILED_VERIFICATION"})
            self.assertIn("in 22 image(s)", convert.repeated_plane_lines(rows)[0])
            core.write_record(rows[3], **record("AbAc"), output_bytes=1, uncompressed_bytes=2)

            core.write_catalog(cfg["work_dir"], rows)
            pd.DataFrame([dict(path=r["path"], file_class="raw", bytes=1, payload_bytes=1, reason="", converted_copy="")
                          for r in rows]).to_csv(os.path.join(cfg["work_dir"], "catalog_files.csv"), index=False)
            self.assertEqual(rp.build_reports(cfg, core.VERSIONS, log=lambda *x: None)["series_converted_ok"], 24)
            t = pd.read_csv(os.path.join(cfg["work_dir"], "reports", "conversion_log.csv"), keep_default_na=False).set_index("image").source_check_note
            again = "1 of the 4 planes holds exactly the picture of an earlier plane (C 1 T 2 = C 1 T 1, counted from 1" + WHY
            self.assertEqual((t["i00"], t["i02"]), (again, ""))
            self.assertTrue(t["i01"].startswith("2 of the 4 planes hold nothing but zeros") and t["i01"].endswith(". " + again))

    def test_two_images_with_the_same_planes_are_named(self):
        """Known issue 275: one recording in two files, with another name or time of the image, was converted twice without a word."""
        with tempfile.TemporaryDirectory() as tmp:
            cfg = core.template_cfg(tmp)
            rows = []
            for k, (pictures, size) in enumerate([("abcd", {}), ("abcd", {}), ("abdc", {}), ("0000", {}), ("0000", {}), ("abcd", dict(rows=1)), ("abcd", dict(rows=1)),
                                                  ("abcd", dict(zct=[[k, 0, 0] for k in range(4)])), ("a", {}), ("a", {})]):
                r = core.two_channel_row(cfg["output_root"], f"i{k}")
                rec = record(pictures, **size)
                rec["series_info"].update(size_z=4 if "zct" in size else 1)
                core.write_record(r, **rec, output_bytes=1)
                rows.append(r)
            line, = convert.same_image_lines(rows)
            folder = rows[0]["out_folder"]
            self.assertIn(f"2 group(s) of images hold exactly the same pixels. Their files differ (another name, time or identifier of the image in the "
                          f"file, two files of one recording, or two images of one file), or duplicates.by_content is false and copies are converted: {folder}/i0 = {folder}/i1; {folder}/i8 = {folder}/i9. Count", line)
            self.assertEqual(convert.same_image_lines(rows[1:8]), [])
            core.write_record(rows[1], **{**record("abcd"), "status": "FAILED_VERIFICATION"})
            self.assertNotIn("i0", convert.same_image_lines(rows)[0])


if __name__ == "__main__":
    unittest.main()
