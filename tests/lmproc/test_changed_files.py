# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of the steps after `convert` on files that were changed after it (KNOWN_ISSUES 86 and 87).

Purpose
    `convert` compares an OME-TIFF with its conversion record on every run; `render` and `analyse`, run by themselves, did not:
    figures and tables of a changed image were given with status ok, and they stayed after `convert` had made the image again.
    These tests show that
      * `analyse` refuses an OME-TIFF that is not the file that was verified (size or SHA-256), counts it as failed, names it in
        run.log and analysis_skipped.csv, writes nothing and leaves the figures that are there;
      * `render` and `analyse` refuse a projection file (proj.npz) that is not the one that `convert` wrote, and `convert`
        makes both files again;
      * after that the next run ends without an error, and an analysis of 1.3.1 or earlier is made again when `analyse` found
        a changed file beside it, or `convert` has made the image more than once; until then the combined PDF and qa_full_run
        do not call it ok;
      * unchanged files are used as before, and a record without a SHA-256 (1.2.0, or for the projection 1.3.1) is not refused:
        the run says that the file was not compared.
Inputs
    none: the stand-in reader of test_convert_jobs.py (no Java, no microscope file) in a temporary folder.
How to run
    python -m unittest discover -s tests/lmproc -p test_changed_files.py -v    (repository root, environment lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import json
import os
import shutil
import sys
import unittest
from unittest import mock

import numpy as np
import pandas as pd
import tifffile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from improc import provenance as pv  # noqa: E402
from lmproc import analysis as an  # noqa: E402
from lmproc import convert as cv  # noqa: E402
import test_names_and_leftovers as tn  # noqa: E402

FOLDER = tn.FOLDER
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class Changed(tn.Case):
    FILES = (("a.vsi", 1), ("b.vsi", 1))

    def setUp(self):
        super().setUp()
        failed, _, self.root = self.run_convert("o", 1)
        self.assertEqual(failed["convert"], 0)
        self.a, self.b = self.rows(self.root)
        pd.DataFrame([dict(path=r["path"], file_class="raw", bytes=1, payload_bytes=1, reason="", converted_copy="") for r in (self.a, self.b)]) \
            .to_csv(os.path.join(self.root, "_pipeline", "catalog_files.csv"), index=False)      # `report` reads it

    def rows(self, root):
        """With the columns that `report` reads."""
        return [dict(dict(enrich="{}", physical_size_x_um=0.5, physical_size_z_um=float("nan"), acq_local_date="2030-01-01", date_source="metadata", root="R",
                          session="s", construct_window="", naming_status="CONFIRMED", size_x=8, size_y=8, size_z=1, size_c=1, size_t=1, pixel_type="uint16",
                          ext=".vsi", series_class="raw"), **r) for r in super().rows(root)]

    def run_steps(self, *steps, **opts):
        pv.start_run(None)                         # a run of the command line keeps no digest of an earlier one
        return self.steps(self.root, self.rows(self.root), list(steps), **opts)

    def qa(self, code, **cfg):
        """What qa_full_run says, and its two tables."""
        import yaml
        from lmproc.tools import qa_full_run
        path, out, wd = os.path.join(self.tmp, "run.yaml"), io.StringIO(), os.path.join(self.root, "_pipeline")
        with open(path, "w", encoding="utf8") as fh:
            yaml.safe_dump(dict(dict(work_dir=wd, output_root=self.root), **cfg), fh)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.assertEqual(qa_full_run.main(["--config", path]), code, out.getvalue())
        rep = os.path.join(wd, "reports")
        return out.getvalue(), pd.read_csv(os.path.join(rep, "qa_series_status.csv")).set_index("series"), \
            pd.read_csv(os.path.join(rep, "qa_scale_bars.csv"))

    def convert_again(self):
        return self.run_convert("o", 1)

    @staticmethod
    def change_pixels(row, size=False):
        """One grey level changed in place (the file keeps its size), or a longer file."""
        with tifffile.TiffFile(row["out_tif"]) as tf:
            at = tf.pages.first.dataoffsets[0] + 5
        with open(row["out_tif"], "r+b") as fh:
            fh.seek(at)
            value = fh.read(1)[0]
            fh.seek(at)
            fh.write(bytes([value ^ 1]))
            if size:
                fh.seek(0, 2)
                fh.write(b"\0")

    @staticmethod
    def proj(row):
        return cv.series_records(os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "meta"), row["out_base"])[2]

    def change_projection(self, row):
        """The same arrays with twice the grey values: a file that opens as before and gives another picture."""
        with np.load(self.proj(row)) as z:
            arrays = {k: z[k] * 2 if k in ("t0", "tmax") else z[k] for k in z.files}
        np.savez(self.proj(row), **arrays)

    @staticmethod
    def edit_record(row, change):
        with open(cv.record_path(row), encoding="utf8") as fh:
            rec = json.load(fh)
        change(rec)
        with open(cv.record_path(row), "w", encoding="utf8") as fh:
            json.dump(rec, fh)

    def analysis_json(self, base):
        for d, _, names in os.walk(os.path.join(self.root, FOLDER)):
            if base + "__analysis.json" in names and "_superseded" not in d:
                return os.path.join(d, base + "__analysis.json")
        return None

    def record_of(self, base):
        with open(self.analysis_json(base), encoding="utf8") as fh:
            return json.load(fh)

    def analysis_files(self, base):
        """name -> bytes of every file of the analysis of one series (not the combined PDF, which --force makes again of them)."""
        found = {}
        for d, _, names in os.walk(os.path.join(self.root, FOLDER)):
            for n in names:
                if n.startswith(base) and os.path.basename(d) == "analysis":
                    with open(os.path.join(d, n), "rb") as fh:
                        found[n] = fh.read()
        return found

    def as_1_3_1_wrote_them(self, *bases):
        """The analysis records without the note that the OME-TIFF was compared."""
        for base in bases:
            with open(self.analysis_json(base), encoding="utf8") as fh:
                j = json.load(fh)
            self.assertTrue(j["inputs"].pop("ome_tiff_compared"))
            with open(self.analysis_json(base), "w", encoding="utf8") as fh:
                json.dump(j, fh)

    def skipped(self, base):
        t = pd.read_csv(os.path.join(self.root, "_pipeline", "reports", "analysis_skipped.csv"))
        return t[(t.series == base) & (t.kind == "all")].reason.tolist()


class TestAnOmeTiffChangedAfterConvert(Changed):
    def test_analyse_refuses_it_and_goes_on_with_the_others(self):
        for size in (False, True):
            with self.subTest(size=size):
                self.change_pixels(self.a, size)
                failed, logs = self.run_steps("analyse", force=True)
                self.assertEqual(failed["analyse"], 1, logs)
                line, = [x for x in logs if x.startswith(f"analyse ERROR {FOLDER}/a_01: ")]
                self.assertIn("the OME-TIFF is not the file that convert verified (" + (
                    f"{os.path.getsize(self.a['out_tif'])} bytes, the record has " if size else "SHA-256 "), line)
                self.assertIn("): not analysed, run convert. Figures and tables that it has stay as they are", line)
                self.assertEqual(self.analysis_files("a_01"), {})
                self.assertTrue(self.analysis_files("b_01"))
                reason, = self.skipped("a_01")
                self.assertIn("not analysed, run convert", reason)

    def test_the_figures_of_the_right_image_stay(self):
        self.assertEqual(self.run_steps("analyse")[0]["analyse"], 0)
        before = self.analysis_files("a_01")
        self.change_pixels(self.a)
        failed, _ = self.run_steps("analyse", force=True)
        self.assertEqual((failed["analyse"], self.analysis_files("a_01")), (1, before))
        index = pd.read_csv(os.path.join(self.root, "_pipeline", "reports", "analysis_index.csv"))
        self.assertTrue((index.series == "a_01").any())                      # with their rows
        self.convert_again()                                                 # the right image again, analysed before
        failed, logs = self.run_steps("analyse")
        self.assertEqual(failed["analyse"], 0, logs)
        self.assertTrue([x for x in logs if "already analysed 2" in x], logs)
        self.assertEqual(self.skipped("a_01"), [])

    def test_figures_that_1_3_1_made_of_it_are_made_again(self):
        """1.3.1 analysed the changed file: its record says ok, and convert then gives the right file with the same planes. Whether
        1.3.1 or this version made the file again, the record of that in meta/_superseded/ tells it."""
        self.assertEqual(self.run_steps("analyse")[0]["analyse"], 0)
        self.as_1_3_1_wrote_them("a_01", "b_01")
        self.assertTrue([x for x in self.run_steps("analyse")[1] if "already analysed 2" in x])     # nothing changed: kept
        self.change_pixels(self.a)
        failed, logs, _ = self.convert_again()
        self.assertEqual(failed["convert"], 0, logs)
        self.assertTrue([x for x in logs if x.startswith(f"NOT ACCEPTED AS DONE {FOLDER}/a_01")], logs)
        cfg = dict(tn.core.template_cfg(self.root), output_root=self.root)
        status = {r["out_base"]: an.analysis_status(r, an.settings(cfg, REPO))[0] for r in (self.a, self.b)}
        self.assertEqual(status, {"a_01": an.STATUS_OF_A_CHANGED_FILE, "b_01": "ok"})         # for the combined PDF and qa_full_run
        failed, logs = self.run_steps("analyse", combine=True)
        self.assertEqual(failed["combine"], 1, logs)
        self.assertTrue([x for x in logs if "combine a_01: not-verified (analysis status ANALYSIS_OF_A_CHANGED_FILE, run the steps "
                                            "convert and analyse); not combined" in x], logs)
        failed, logs = self.run_steps("analyse")
        self.assertEqual(failed["analyse"], 0, logs)
        self.assertTrue([x for x in logs if f"{FOLDER}/a_01: its figures can be those of a changed OME-TIFF" in x], logs)
        self.assertTrue([x for x in logs if "ok 1, failed 0, already analysed 1" in x], logs)
        self.assertTrue([x for x in self.run_steps("analyse")[1] if "already analysed 2" in x])     # once

    def test_figures_of_1_3_1_while_the_changed_file_is_still_there(self):
        """Nothing says whether 1.3.1 read the right file or the changed one. Figures of this version are of the right one."""
        self.assertEqual(self.run_steps("analyse")[0]["analyse"], 0)
        self.change_pixels(self.a)
        self.assertTrue([x for x in self.run_steps("analyse")[1] if "already analysed 2" in x])
        self.as_1_3_1_wrote_them("a_01", "b_01")
        for _ in range(2):                                                   # the second run does not forget it
            failed, logs = self.run_steps("analyse")
            self.assertEqual(failed["analyse"], 1, logs)
            line, = [x for x in logs if x.startswith(f"analyse ERROR {FOLDER}/a_01: the OME-TIFF is not the file that convert ")]
            self.assertIn("did not compare the file (1.3.1 or earlier) and can be those of the changed one", line)
            self.assertTrue([x for x in logs if "ok 0, failed 1, already analysed 1" in x], logs)
            self.assertFalse([x for x in logs if "analysed again" in x], logs)
            self.assertIn("not analysed, run convert", self.skipped("a_01")[0])
            for combine in (logs, self.run_steps("analyse", combine=True)[1]):       # in the same run, and by itself
                self.assertTrue([x for x in combine if "combine a_01: not-verified (analysis status ANALYSIS_OF_A_CHANGED_FILE, "
                                                       "run the steps convert and analyse); not combined" in x], combine)
        self.assertEqual(self.convert_again()[0]["convert"], 0)
        self.assertTrue([x for x in self.run_steps("analyse")[1] if "ok 1, failed 0, already analysed 1" in x])
        self.assertTrue([x for x in self.run_steps("analyse")[1] if "already analysed 2" in x])
        self.assertEqual(self.skipped("a_01"), [])

    def test_figures_of_1_3_1_are_made_again_when_the_right_file_was_put_back(self):
        """`analyse` said that they can be wrong. It does not forget that when `convert` has nothing to find any more."""
        self.assertEqual(self.run_steps("analyse")[0]["analyse"], 0)
        self.as_1_3_1_wrote_them("a_01", "b_01")
        real = cv.file_sha256_now

        def not_read(path):
            if path == self.a["out_tif"]:
                raise PermissionError(13, "not now")
            return real(path)
        with mock.patch.object(cv, "file_sha256_now", not_read):             # nothing was compared: it is no changed file
            failed, logs = self.run_steps("analyse")
        self.assertEqual(failed["analyse"], 1, logs)
        self.assertIn(f"{cv.OUTPUT_NOT_READ} (PermissionError(13, 'not now')): not analysed, run convert. Figures and tables that "
                      "it has stay", [x for x in logs if x.startswith(f"analyse ERROR {FOLDER}/a_01")][0])
        self.assertTrue([x for x in self.run_steps("analyse")[1] if "already analysed 2" in x])
        with open(self.a["out_tif"], "rb") as fh:
            right = fh.read()
        self.change_pixels(self.a)
        failed, logs = self.run_steps("analyse", force=True)                 # b_01 is analysed again, a_01 is refused
        self.assertEqual(failed["analyse"], 1, logs)
        self.assertTrue([x for x in logs if x.startswith(f"analyse ERROR {FOLDER}/a_01") and "can be those of the changed one" in x])
        with open(self.a["out_tif"], "wb") as fh:
            fh.write(right)
        failed, logs, _ = self.convert_again()
        self.assertFalse([x for x in logs if "NOT ACCEPTED" in x], logs)
        failed, logs = self.run_steps("analyse")
        self.assertEqual(failed["analyse"], 0, logs)
        self.assertTrue([x for x in logs if f"{FOLDER}/a_01: its figures can be those of a changed OME-TIFF that was replaced since "
                                            "(version 1.3.1 or earlier): analysed again" in x], logs)
        self.assertTrue([x for x in logs if "ok 1, failed 0, already analysed 1" in x], logs)
        self.assertTrue([x for x in self.run_steps("analyse")[1] if "already analysed 2" in x])
        figure = next(f for f in an.listed_outputs(self.record_of("a_01")) if f.endswith(".png"))
        os.remove(os.path.join(os.path.dirname(self.analysis_json("a_01")), figure))
        with mock.patch.object(cv, "converted_again", side_effect=PermissionError(13, "folder")):    # not asked for another reason
            logs = self.run_steps("analyse")[1]
        self.assertTrue([x for x in logs if "files that its record lists are gone" in x], logs)
        self.assertTrue([x for x in logs if "ok 1, failed 0, already analysed 1" in x], logs)

    def test_figures_of_1_3_1_are_made_again_when_the_image_was_converted_a_second_time(self):
        """With --force, or because its OME-TIFF or its record was gone: then no message has named a changed file."""
        for how in ("force", "deleted", "cut record"):
            with self.subTest(how=how):
                self.assertEqual(self.run_steps("analyse", force=True)[0]["analyse"], 0)
                self.as_1_3_1_wrote_them("a_01", "b_01")
                record = os.path.join(os.path.dirname(self.proj(self.a)), "a_01.conversion.json")
                shutil.rmtree(os.path.join(os.path.dirname(record), "_superseded"), ignore_errors=True)
                self.edit_record(self.a, lambda rec: rec.update(converted_utc="2026-01-01T00:00:00+00:00"))
                self.assertTrue([x for x in self.run_steps("analyse")[1] if "already analysed 2" in x])
                if how == "cut record":
                    with open(record, "w", encoding="utf8") as fh:
                        fh.write('{"status": "ok"')
                elif how == "deleted":
                    os.remove(self.a["out_tif"])
                log = self.run_convert("o", 1, force=how == "force")[1]
                failed, logs = self.run_steps("analyse")
                self.assertEqual(failed["analyse"], 0, logs)
                if how == "cut record":          # which OME-TIFF its figures show is not known: convert moves them away (1.4.1)
                    self.assertTrue([x for x in log if "picture(s) and table(s) of the earlier conversion of" in x], (log, logs))
                else:                            # the OME-TIFF is the same, byte for byte
                    self.assertTrue([x for x in logs if f"{FOLDER}/a_01: its figures can be those of a changed OME-TIFF that "
                                                        "convert has made again since" in x], (log, logs))
                n = 2 if how == "force" else 1                           # --force made both images again
                self.assertTrue([x for x in logs if f"ok {n}, failed 0, already analysed {2 - n}" in x], logs)
                self.assertTrue([x for x in self.run_steps("analyse")[1] if "already analysed 2" in x])

    def test_figures_of_a_file_that_was_made_again_because_nothing_could_be_compared(self):
        """1.2.0 accepted a file by its size; `convert` makes one without a SHA-256 and without a manifest again."""
        self.assertEqual(self.run_steps("analyse")[0]["analyse"], 0)
        self.as_1_3_1_wrote_them("a_01", "b_01")
        self.change_pixels(self.a)
        self.edit_record(self.a, lambda rec: rec.pop("output_sha256"))
        failed, logs, _ = self.convert_again()
        self.assertEqual(failed["convert"], 0, logs)
        self.assertTrue([x for x in logs if x.startswith(f"NOT ACCEPTED AS DONE {FOLDER}/a_01: {cv.RESUME_NO_HASH}")], logs)
        self.assertTrue([x for x in self.run_steps("analyse")[1] if "ok 1, failed 0, already analysed 1" in x])
        self.assertTrue([x for x in self.run_steps("analyse")[1] if "already analysed 2" in x])

    def test_one_record_that_was_edited_by_hand_does_not_end_the_step(self):
        self.edit_record(self.a, lambda rec: rec.update(projection="none", output_sha256=rec["output_sha256"].upper()))
        self.edit_record(self.b, lambda rec: rec.update(output_sha256=rec["output_sha256"][:20]))     # nothing to compare with
        failed, logs = self.run_steps("analyse")
        self.assertEqual(failed["analyse"], 0, logs)
        with open(self.analysis_json("b_01"), encoding="utf8") as fh:
            self.assertFalse(json.load(fh)["inputs"]["ome_tiff_compared"])
        self.assertTrue([x for x in logs if x.startswith("analyse: 1 OME-TIFF(s) could not be compared")], logs)
        # an analysis record that is not the file that the last manifest lists is not written again, and so not listed as right
        before = pv.snapshot_roots([self.root])
        pv.start_run(None)
        self.as_1_3_1_wrote_them("a_01")
        self.assertEqual(pv.write_run_manifests([self.root], before, "lmproc", "analyse").failed, [])
        with open(self.analysis_json("a_01"), encoding="utf8") as fh:
            edited = dict(json.load(fh), n_outputs=999)
        with open(self.analysis_json("a_01"), "w", encoding="utf8") as fh:
            json.dump(edited, fh)
        self.change_pixels(self.a)
        failed, logs = self.run_steps("analyse")
        self.assertEqual(failed["analyse"], 1, logs)
        self.assertTrue([x for x in logs if x.startswith(f"WARNING analyse {FOLDER}/a_01: its __analysis.json was changed after an "
                                                         "earlier run had written it: moved to _superseded/")], logs)
        self.assertIsNone(self.analysis_json("a_01"))
        self.assertTrue([x for x in logs if "combine a_01: not-verified" in x], logs)
        self.assertEqual(self.convert_again()[0]["convert"], 0)              # b_01 too: its record held no whole SHA-256
        logs = self.run_steps("analyse")[1]
        self.assertTrue([x for x in logs if "ok 2, failed 0, already analysed 0" in x], logs)
        self.assertTrue([x for x in self.run_steps("analyse")[1] if "already analysed 2" in x])

    def test_a_record_without_a_sha256_is_used_and_said(self):
        self.edit_record(self.a, lambda rec: rec.pop("output_sha256"))
        failed, logs = self.run_steps("analyse")
        self.assertEqual(failed["analyse"], 0, logs)
        with open(self.analysis_json("a_01"), encoding="utf8") as fh:
            self.assertFalse(json.load(fh)["inputs"]["ome_tiff_compared"])
        self.assertTrue([x for x in logs if x.startswith("analyse: 1 OME-TIFF(s) could not be compared")], logs)
        logs = self.run_steps("analyse")[1]                                  # its figures are kept, and it is said again
        self.assertTrue([x for x in logs if "already analysed 2" in x], logs)
        self.assertTrue([x for x in logs if x.startswith("analyse: 1 OME-TIFF(s) could not be compared")], logs)

    def test_the_quality_check_does_not_call_it_ok(self):
        """qa_full_run said ok, with exit code 0, for an image that `analyse` had just refused, for files of 0 bytes and after a `render` that ended
        with an error."""
        steps = ("render", "analyse", "report")
        self.run_steps(*steps)
        said, st, _ = self.qa(0)
        self.assertEqual((set(st.conversion), set(st.analysis)), ({"ok"}, {"ok"}), said)
        log = os.path.join(self.root, "_pipeline", "reports", "conversion_log.csv")
        self.change_pixels(self.a)                                                   # the same number of bytes
        self.assertEqual(self.run_steps("analyse", force=True)[0]["analyse"], 1)
        said, st, _ = self.qa(1)
        self.assertEqual((st.analysis["a_01"], st.analysis["b_01"]), ("ANALYSIS_REFUSED", "ok"), said)
        self.assertIn("run convert", st.reason["a_01"])
        with open(self.a["out_tif"], "wb"):                                          # as a copy that was stopped leaves it
            pass
        failed, logs = self.run_steps("report")
        self.assertEqual((sum(failed.values()) > 0, pd.read_csv(log).set_index("image").status["a_01"]), (True, "OUTPUT_CHANGED"), logs)
        self.assertEqual(self.qa(1)[1].conversion["a_01"], "OUTPUT_CHANGED")
        self.convert_again()
        self.assertEqual(sum(sum(self.run_steps(s)[0].values()) for s in steps), 0)
        self.qa(0)
        png = [os.path.join(d, f) for d, _, fs in os.walk(self.root) for f in fs if f.startswith("b_01") and os.path.basename(d) == "png"][0]
        figure = [os.path.join(d, f) for d, _, fs in os.walk(self.root) for f in fs
                  if f.startswith("b_01") and f.endswith(".png") and os.path.basename(d) == "analysis"][0]
        for path, table in ((png, "png"), (figure, "analysis:")):
            with open(path, "rb") as fh:
                was = fh.read()
            with open(path, "wb"):
                pass
            said, st, bars = self.qa(1)
            row, = [r for r in bars.to_dict("records") if os.path.basename(r["file"]) == os.path.basename(path)]
            self.assertEqual((row["kind"].startswith(table), row["has_bar"], row["reason"]), (True, False, "THE FILE IS EMPTY (0 bytes)"))
            with open(path, "wb") as fh:
                fh.write(was)
        self.qa(0)
        with mock.patch("lmproc.render.render_series", side_effect=OSError("the disk is full")):
            self.assertEqual(self.run_steps("render", force=True)[0]["render"], 2)
        self.assertIn("2 series whose pictures `render` could not make", self.qa(1)[0])
        shutil.copy(png if os.path.exists(png) else figure, os.path.join(os.path.dirname(png), "b_01__unknown.png"))
        self.run_steps("render", "analyse")
        shutil.copy(figure, os.path.join(os.path.dirname(png), "b_01__unknown.png"))
        self.assertIn("1 PNG(s) in png/ that no table of `render` names", self.qa(0)[0])

    def test_a_copy_of_the_archive_is_not_checked_in_the_place_of_the_original(self):
        """`report` and qa_full_run looked at the files of the original, and called a damaged copy right."""
        self.run_steps("render", "analyse", "report")
        self.qa(0)
        new = os.path.join(self.tmp, "copy")
        shutil.copytree(self.root, new)
        shutil.rmtree(os.path.join(new, FOLDER))
        wd = os.path.join(new, "_pipeline")
        log = os.path.join(wd, "reports", "conversion_log.csv")
        os.remove(log)
        said, _, _ = self.qa(1, work_dir=wd, output_root=new)
        self.assertIn("NOT VERIFIED: the catalogue in ", said)
        self.assertIn("Nothing was checked", said)
        old, self.root = self.root, new
        try:
            rows = [dict(r, out_tif=r["out_tif"].replace(new, old), out_png_dir=r["out_png_dir"].replace(new, old)) for r in self.rows(new)]
            failed, logs = self.steps(new, rows, ["report"])
        finally:
            self.root = old
        self.assertEqual((failed, os.path.exists(log)), ({"catalogue_of_another_place": 2}, False), logs)


class TestAProjectionChangedAfterConvert(Changed):
    def pngs(self, base):
        return [f for f in self.names(self.root, "png") if f.startswith(base)]

    def test_render_refuses_it_and_convert_makes_it_again(self):
        self.assertEqual(self.run_steps("render")[0]["render"], 0)
        whole = self.pngs("a_01")
        self.change_projection(self.a)
        failed, logs = self.run_steps("render")
        self.assertEqual(failed["render"], 1, logs)
        line, = [x for x in logs if x.startswith("render ERROR a_01: ")]
        self.assertIn("a_01.proj.npz is not the file that convert wrote (SHA-256 ", line)
        self.assertIn("run convert", line)
        self.assertEqual((self.pngs("a_01"), len(self.pngs("b_01"))), ([], len(whole)))
        failed, logs, _ = self.convert_again()
        self.assertEqual(failed["convert"], 0, logs)
        self.assertTrue([x for x in logs if x.startswith(f"NOT ACCEPTED AS DONE {FOLDER}/a_01: {cv.RESUME_PROJECTION}")], logs)
        self.assertFalse([x for x in logs if x.startswith(f"NOT ACCEPTED AS DONE {FOLDER}/b_01")], logs)
        failed, logs = self.run_steps("render")
        self.assertEqual((failed["render"], self.pngs("a_01")), (0, whole), logs)

    def test_analyse_refuses_it_too(self):
        """The figures and the table hold the display range of the projection."""
        self.change_projection(self.a)
        failed, logs = self.run_steps("analyse")
        self.assertEqual((failed["analyse"], self.analysis_files("a_01")), (1, {}), logs)
        self.assertIn(cv.RESUME_PROJECTION + " (SHA-256 ", self.skipped("a_01")[0])
        os.unlink(self.proj(self.a))                                         # not there: computed from the OME-TIFF, as before
        failed, logs = self.run_steps("analyse")
        self.assertEqual((failed["analyse"], bool(self.analysis_files("a_01"))), (0, True), logs)

    def test_a_record_of_1_3_1_is_used_and_said(self):
        for r in (self.a, self.b):
            self.edit_record(r, lambda rec: rec["projection"].pop("sha256"))
        failed, logs = self.run_steps("render")
        self.assertEqual(failed["render"], 0, logs)
        self.assertTrue([x for x in logs if x.startswith("render: the projections of 2 series could not be compared")], logs)
        failed, logs = self.run_steps("analyse")
        self.assertEqual(failed["analyse"], 0, logs)
        self.assertTrue([x for x in logs if x.startswith("analyse: the projections of 2 series could not be compared")], logs)
        self.as_1_3_1_wrote_them("a_01", "b_01")                             # figures of 1.3.1 are kept, and it is said of them too
        logs = self.run_steps("analyse")[1]
        self.assertTrue([x for x in logs if "already analysed 2" in x], logs)
        self.assertTrue([x for x in logs if x.startswith("analyse: the projections of 2 series could not be compared")], logs)
        failed, logs, _ = self.convert_again()
        self.assertEqual(failed["convert"], 0, logs)
        self.assertFalse([x for x in logs if "NOT ACCEPTED" in x], logs)     # nothing is made again

    def test_nothing_is_said_of_unchanged_files(self):
        failed, logs = self.run_steps("render", "analyse")
        self.assertEqual((failed["render"], failed["analyse"]), (0, 0), logs)
        logs = [x for x in logs if "a second reading of the file" not in x]                  # on the pixel size of these made-up files, not on a change
        self.assertFalse([x for x in logs if "compared" in x or "ERROR" in x or "WARNING" in x], logs)
        self.assertFalse([x for x in self.convert_again()[1] if "NOT ACCEPTED" in x])


if __name__ == "__main__":
    unittest.main()
