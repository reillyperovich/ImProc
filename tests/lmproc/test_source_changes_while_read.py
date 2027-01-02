# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of a source file that is changed, cut or taken away while `convert` reads it (known issue 270).

Purpose
    A source file on a network drive can be replaced, or a copy of it can still be running, while its images are converted. Then the
    pixels come from two states of the file, and the SHA-256 in the conversion record is that of one of them. Up to 1.4.1 such an image was
    `ok` with exit code 0. These tests show that
      * a file whose content changes after it was hashed gives no image: the one that is being read and those after it fail, with the reason, and
        those that were finished before stay;
      * the same for a file that is cut, that is taken away, and that changes between the opening and the SHA-256;
      * a file whose time of change alone differs is read once more, has the same SHA-256 and is converted as before;
      * an earlier output that was good stays when a conversion with --force meets a file that changes;
      * the next run converts what is missing.
Inputs
    none: the stand-in reader of test_convert_jobs.py (no Java, no microscope file) in a temporary folder.
How to run
    python -m unittest discover -s tests/lmproc -p test_source_changes_while_read.py -v    (repository root, environment lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lmproc import convert as cv  # noqa: E402
import test_convert_jobs as tj  # noqa: E402

CHANGED = "changed while it was converted"


class ChangesWhileRead(tj.JobsCase):
    FILES = (("a.vsi", 3), ("b.vsi", 1))

    def convert(self, change=None, series=1, when="plane", **opts):
        """Runs convert; change(path) is called once: while the first plane of image `series` of a.vsi is read, or when the file is
        opened (when="open")."""
        done = []

        class Src(tj.Src):
            def once(self):
                if change and not done and os.path.basename(self.path) == "a.vsi":
                    done.append(True)
                    change(self.path)

            def used_files(self):
                if when == "open":
                    self.once()
                return super().used_files()

            def read_plane(self, s, i, *a):
                if when == "plane" and s == series:
                    self.once()
                return super().read_plane(s, i, *a)

        with mock.patch.object(tj, "Src", Src):
            failed, logs, root = self.run_convert("o", 1, **opts)
        self.assertEqual(bool(done), bool(change))
        return failed["convert"], logs, root

    def state(self, root):
        """{image: status in its record}, and the images that have an OME-TIFF under their name."""
        out, there = {}, []
        for r in self.rows(root):
            out[r["out_base"]] = cv.recorded_conversion(r)[0]
            there += [r["out_base"]] * os.path.isfile(r["out_tif"])
        return out, there

    @staticmethod
    def other_content(path):
        with open(path, "r+b") as fh:
            fh.write(b"other")

    @staticmethod
    def cut(path):
        os.truncate(path, 7)

    def check_only_finished_images_stay(self, change):
        failed, logs, root = self.convert(change)
        self.assertEqual(failed, 2, logs)                                           # the second image of a.vsi, and the third
        status, there = self.state(root)
        self.assertEqual(there, ["a_01", "b_01"])
        self.assertEqual((status["a_01"], status["b_01"]), ("ok", "ok"))
        self.assertEqual((status["a_02"], status["a_03"]), (cv.STATUS_FAILED_NOT_CONVERTED,) * 2)
        lines = [x for x in logs if CHANGED in x]
        self.assertEqual(len(lines), 2, logs)
        self.assertTrue(all("a.vsi" in x for x in lines), lines)
        for base in ("a_02", "a_03"):
            row = next(r for r in self.rows(root) if r["out_base"] == base)
            self.assertIn(CHANGED, cv.recorded_conversion(row)[1]["reason"])
        return root

    def test_another_content(self):
        root = self.check_only_finished_images_stay(self.other_content)
        failed, logs, _ = self.convert()                                            # the file is at rest now
        self.assertEqual(failed, 0, logs)
        status, there = self.state(root)
        self.assertEqual((set(status.values()), len(there)), ({"ok"}, 4))
        shas = {json.dumps(sorted(cv.recorded_conversion(r)[1]["source_used_files_sha256"].values()))
                for r in self.rows(root) if r["out_base"].startswith("a_")}
        self.assertEqual(len(shas), 1)                                              # all three are of the same file: a_01 was made again

    def test_a_file_that_is_cut(self):
        self.check_only_finished_images_stay(self.cut)

    def test_a_file_that_is_taken_away(self):
        self.check_only_finished_images_stay(os.remove)

    def test_a_change_between_the_opening_and_the_hash(self):
        """The reader has the head of the earlier file, and the SHA-256 would be that of the later one."""
        failed, logs, root = self.convert(self.other_content, when="open")
        self.assertEqual(failed, 3, logs)
        self.assertEqual(self.state(root)[1], ["b_01"])
        self.assertTrue(any(CHANGED in x for x in logs), logs)

    def test_another_time_alone_is_no_change(self):
        failed, logs, root = self.convert(lambda p: os.utime(p, (1_000_000_000, 1_000_000_000)))
        self.assertEqual(failed, 0, logs)
        self.assertEqual(len(self.state(root)[1]), 4)
        self.assertFalse([x for x in logs if CHANGED in x], logs)

    def test_a_good_output_stays_when_force_meets_a_change(self):
        _, _, root = self.convert()
        before = self.outputs(root)
        failed, logs, _ = self.convert(self.other_content, series=0, force=True)
        self.assertEqual(failed, 3, logs)
        after = self.outputs(root)
        for name in before:
            if os.path.basename(name).startswith("a_"):
                self.assertEqual(after.get(name), before[name], name)


if __name__ == "__main__":
    unittest.main()
