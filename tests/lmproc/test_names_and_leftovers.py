# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""The files under an output name belong to one series only (KNOWN_ISSUES 31, 58, 59 and 60).

What is tested:
  - an output name that a new catalogue gives to another source: `render`, `analyse`, the combined PDF, `report`,
    `qa_full_run` and the channel names of a cellSens projection never use the image that lies under the name, whatever
    its record says; an archive that was moved, or a record written on another platform, is still recognized; a record
    that cannot be read, and an "ok" whose OME-TIFF is gone, are named in the tables;
  - `convert --force`: when the new conversion does not pass, an output of another source, or one that changed on disk,
    does not stay with its "ok" record; a good output of the same series stays;
  - `render` leaves only the PNGs in png/ that it made for a series: those of a channel that is gone, of an image that is
    not verified and of a display-group member without a range go to png/_superseded/; the PNGs of another series and files
    that `render` did not write stay; `python -m improc verify` does not call the moved ones missing;
  - `analyse`: a figure of an earlier image never gets into the combined PDF of the new one, and an analysis that ends
    with an error, or that is stopped, leaves no "ok"; the tables in reports/ hold the rows of every series after a run
    that was stopped.
No Java and no microscope file: the stand-ins of test_convert_jobs and small OME-TIFFs written here.

    python -m unittest discover -s tests/lmproc -p test_names_and_leftovers.py -v      (repository root, env lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import ast
import contextlib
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

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)
sys.path.insert(0, HERE)
from improc import cli as improc_cli  # noqa: E402
from improc import provenance as pv  # noqa: E402
from lmproc import analysis as an  # noqa: E402
from lmproc import cli  # noqa: E402
from lmproc import combine as cb  # noqa: E402
from lmproc import convert as cv  # noqa: E402
from lmproc import csmip, report  # noqa: E402
from lmproc import naming as nm  # noqa: E402
from lmproc.tools import qa_full_run as qa  # noqa: E402
import test_analysis as ta  # noqa: E402
import test_convert_jobs as tj  # noqa: E402
import test_core_failure_reporting as core  # noqa: E402
import test_display_groups as dg  # noqa: E402

FOLDER = "2030_01_01_Ab_test"
TWO = [dict(index=0, name="a", role="FL", colour="green"), dict(index=1, name="b", role="FL", colour="red")]


class Case(tj.JobsCase):
    """`convert` with the stand-in reader, then the steps after it on what it left."""

    FILES = (("a.scn", 2), ("b.scn", 1))

    def rows(self, root):
        out = super().rows(root)
        for r in out:
            r.update(channels=json.dumps(TWO), rel=os.path.join("src", os.path.basename(r["path"])))
        return out

    def given_to(self, root, name, base="b_01"):
        """The catalogue rows after the name `base` went to the source file `name`."""
        rows = self.rows(root)
        for r in rows:
            if r["out_base"] == base:
                r.update(path=os.path.join(self.tmp, "src", name), rel=os.path.join("src", name))
        return rows

    def steps(self, root, rows, steps, **opts):
        wd = os.path.join(root, "_pipeline")
        core.write_catalog(wd, rows)
        cfg = core.template_cfg(root)
        cfg.update(output_root=root, work_dir=wd)
        logs = []
        failed = cli.run_steps(core.ns(**opts), cfg, wd, steps, core.VERSIONS,
                               lambda *x, at=None: logs.append(" ".join(map(str, x))))
        return failed, logs

    @staticmethod
    def names(root, *parts):
        d = os.path.join(root, FOLDER, *parts)
        return sorted(f for f in os.listdir(d) if os.path.isfile(os.path.join(d, f))) if os.path.isdir(d) else []

    @staticmethod
    def statuses(rows):
        return {r["_row"]["out_base"]: r["status"] for r in report._load_reports(pd.DataFrame(rows))}


class TestNameOfAnotherSource(Case):
    def setUp(self):
        super().setUp()
        self.failed, _, self.root = self.run_convert("o", 1)
        self.assertEqual(self.failed["convert"], 0)

    def test_render_makes_no_png_of_the_other_image(self):
        failed, logs = self.steps(self.root, self.given_to(self.root, "new.scn"), ["render"])
        self.assertEqual([f for f in self.names(self.root, "png") if f.startswith("b_01")], [])
        self.assertTrue([f for f in self.names(self.root, "png") if f.startswith("a_01")])
        self.assertIn("render: 1 series NOT rendered because their conversion is not verified (png_skipped.csv)", logs)
        why = pd.read_csv(os.path.join(self.root, "_pipeline", "png_skipped.csv"))
        self.assertIn("status RECORD_OF_ANOTHER_SOURCE", why[why.base == "b_01"].reason.iloc[0])

    def test_a_good_png_of_the_other_image_is_moved_aside(self):
        self.steps(self.root, self.rows(self.root), ["render"])
        before = [f for f in self.names(self.root, "png") if f.startswith("b_01")]
        self.assertTrue(before)
        _, logs = self.steps(self.root, self.given_to(self.root, "new.scn"), ["render"])
        self.assertEqual([f for f in self.names(self.root, "png") if f.startswith("b_01")], [])
        aside = [f.partition("__")[2] for f in self.names(self.root, "png", "_superseded")]
        self.assertEqual(sorted(f for f in aside if f.startswith("b_01")), before)
        self.assertTrue([x for x in logs if x.startswith(f"render: {len(before)} earlier PNG(s)")], logs)

    def test_the_tables_do_not_call_it_converted(self):
        st = self.statuses(self.given_to(self.root, "new.scn"))
        self.assertEqual(st, {"a_01": "ok", "a_02": "ok", "b_01": cv.STATUS_RECORD_OF_ANOTHER})
        got = [r for r in report._load_reports(pd.DataFrame(self.given_to(self.root, "new.scn")))
               if r["_row"]["out_base"] == "b_01"][0]
        self.assertEqual(sorted(got), ["_row", "reason", "status"])          # no value of the other image
        self.assertIn("run convert", got["reason"])

    def test_another_series_of_the_same_file_is_another_image(self):
        rows = self.rows(self.root)
        rows[0]["series"], rows[1]["series"] = 1, 0
        st = self.statuses(rows)
        self.assertEqual((st["a_01"], st["a_02"], st["b_01"]),
                         (cv.STATUS_RECORD_OF_ANOTHER, cv.STATUS_RECORD_OF_ANOTHER, "ok"))

    def test_analyse_and_combine_leave_it_out(self):
        with mock.patch.object(an, "analyse_series", return_value=dict(index=[], skipped=[], spectral_missing=[],
                                                                      status="ok", errors=[])) as run:
            self.steps(self.root, self.given_to(self.root, "new.scn"), ["analyse"])
        self.assertEqual([c.args[0]["out_base"] for c in run.call_args_list], ["a_01", "a_02"])
        rep = os.path.join(self.root, "_pipeline", "reports")
        why = pd.read_csv(os.path.join(rep, "analysis_skipped.csv"))
        self.assertEqual(why[why.series == "b_01"].reason.tolist(),
                         ["conversion not verified (status RECORD_OF_ANOTHER_SOURCE)"])
        pdfs = pd.read_csv(os.path.join(rep, "qa_combined_pdfs.csv")).set_index("item")
        self.assertEqual(pdfs.status["b_01"], "not-verified")
        self.assertIsNone(an.input_identity(self.given_to(self.root, "new.scn")[-1])["plane_sha256_digest"])

    def test_qa_full_run_names_it(self):
        rows = self.given_to(self.root, "new.scn")
        self.steps(self.root, rows, ["render", "analyse"])
        cfg = os.path.join(self.tmp, "run.yaml")
        with open(cfg, "w", encoding="utf8") as fh:
            yaml.safe_dump(dict(work_dir=os.path.join(self.root, "_pipeline")), fh)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = qa.main(["--config", cfg])
        st = pd.read_csv(os.path.join(self.root, "_pipeline", "reports", "qa_series_status.csv")).set_index("series")
        self.assertEqual((code, st.conversion["b_01"], st.conversion["a_01"]), (1, cv.STATUS_RECORD_OF_ANOTHER, "ok"))

    def test_convert_replaces_it_and_all_is_well_again(self):
        with open(os.path.join(self.tmp, "src", "new.scn"), "wb") as fh:
            fh.write(b"new" * 50)
        failed, logs, _ = self.run_convert("o", 1, rows=lambda root: self.given_to(root, "new.scn"))
        self.assertEqual(failed["convert"], 0, logs)
        self.assertEqual(set(self.statuses(self.given_to(self.root, "new.scn")).values()), {"ok"})

    def test_an_archive_that_was_moved_is_the_same_source(self):
        rows = self.rows(self.root)
        for r in rows:
            r["path"] = os.path.join(self.tmp, "another drive", r["rel"])
            r["rel"] = os.path.basename(r["path"])
        self.assertEqual(set(self.statuses(rows).values()), {"ok"})

    def test_a_record_of_another_platform_is_recognized(self):
        row = dict(path="/data/run 1/a.lif", rel="run 1/a.lif", series=0)
        self.assertFalse(cv.names_another_series(row, dict(source="E:\\archive\\run 1\\a.lif", source_series=0)))
        self.assertTrue(cv.names_another_series(row, dict(source="E:\\archive\\run 2\\a.lif", source_series=0)))
        self.assertTrue(cv.names_another_series(row, dict(source="E:\\archive\\run 1\\a.lif", source_series=1)))
        self.assertFalse(cv.names_another_series(row, {}))                   # no evidence

    def test_unreadable_record_and_missing_output(self):
        rows = self.rows(self.root)
        with open(cv.record_path(rows[0]), "w", encoding="utf8") as fh:
            fh.write('{"status": "ok", ')
        os.remove(rows[1]["out_tif"])
        self.assertEqual(self.statuses(rows), {"a_01": cv.STATUS_RECORD_UNREADABLE,
                                               "a_02": report.STATUS_OUTPUT_MISSING, "b_01": "ok"})
        with mock.patch.object(an, "analyse_series", return_value=dict(index=[], skipped=[], spectral_missing=[],
                                                                      status="ok", errors=[])):
            self.steps(self.root, rows, ["analyse"])
        why = pd.read_csv(os.path.join(self.root, "_pipeline", "reports", "analysis_skipped.csv")).set_index("series").reason
        self.assertIn("status " + cv.STATUS_RECORD_UNREADABLE, why["a_01"])          # the word of the other tables


class TestProjectionParent(unittest.TestCase):
    def test_names_are_not_taken_from_another_image(self):
        from test_csmip import TestInheritNames, _stack
        st = _stack()
        with tempfile.TemporaryDirectory() as d:
            tif, _ = TestInheritNames()._fake_parent(d, st)
            row = TestInheritNames()._row(tif)
            record = os.path.join(d, "meta", "parent.conversion.json")
            with open(record, encoding="utf8") as fh:
                rec = json.load(fh)
            info = dict(size_x=20, size_y=16, size_z=1, size_c=3, size_t=1, rgb_channel_count=1)
            chans = [dict(index=c, name=None, role="UNKNOWN", colour=None) for c in range(3)]
            for source, want in (("src/parent.vsi", "inherited"), ("src/gone.vsi", "not-inherited")):
                with open(record, "w", encoding="utf8") as fh:
                    json.dump(dict(rec, source=source, source_series=0), fh)
                _, got = csmip.inherit_names(row, info, lambda c: st.max(axis=0)[c], [dict(c) for c in chans], {})
                self.assertEqual(got["status"], want, got["reason"])
            self.assertIn("another source file or series", got["reason"])


class TestForce(Case):
    """convert --force, the new conversion does not pass."""

    def broken(self, name, n_jobs, change):
        _, _, root = self.run_convert(name, 1)
        row = self.rows(root)[-1]
        change(row)
        os.environ[tj.BAD] = "b.scn"
        try:
            failed, logs, _ = self.run_convert(name, n_jobs, force=True)
        finally:
            del os.environ[tj.BAD]
        self.assertEqual(failed["convert"], 1, logs)
        with open(cv.record_path(row), encoding="utf8") as fh:
            return root, row, json.load(fh), logs

    @staticmethod
    def of_another_source(row):
        with open(cv.record_path(row), encoding="utf8") as fh:
            rec = json.load(fh)
        rec["source"] = os.path.join(os.path.dirname(row["path"]), "gone.scn")
        with open(cv.record_path(row), "w", encoding="utf8") as fh:
            json.dump(rec, fh)

    @staticmethod
    def changed_on_disk(row):
        data = bytearray(core.read_bytes(row["out_tif"]))
        data[len(data) // 2] ^= 1
        with open(row["out_tif"], "wb") as fh:
            fh.write(data)

    def test_an_output_that_is_not_of_this_series_or_changed_does_not_stay_ok(self):
        for n_jobs in (1, 2):
            for i, (change, why) in enumerate(((self.of_another_source, cv.RESUME_OTHER_SERIES),
                                               (self.changed_on_disk, cv.RESUME_CHANGED))):
                with self.subTest(jobs=n_jobs, why=why):
                    name = f"o{n_jobs}{i}"
                    root, row, rec, logs = self.broken(name, n_jobs, change)
                    self.assertEqual(rec["status"], cv.STATUS_FAILED_NOT_CONVERTED)
                    self.assertIn(why, rec["reason"])
                    self.assertIn("could not be opened", rec["error"])
                    self.assertFalse(os.path.exists(row["out_tif"]))
                    self.assertTrue(os.path.exists(rec["output_moved_to"]))   # moved aside, not deleted
                    self.assertEqual(len([x for x in logs if "NOT ACCEPTED AS DONE" in x]), 1, logs)
                    self.assertEqual(self.statuses(self.rows(root))["b_01"], cv.STATUS_FAILED_NOT_CONVERTED)
                    failed, logs, _ = self.run_convert(name, n_jobs)          # the next run converts it
                    self.assertEqual((failed["convert"], self.statuses(self.rows(root))["b_01"]), (0, "ok"), logs)

    def test_a_good_output_of_the_series_stays(self):
        root, row, rec, logs = self.broken("o", 1, lambda row: None)
        self.assertEqual(rec["status"], "ok")
        self.assertTrue(cv.already_done(row))
        self.assertEqual([x for x in logs if "NOT ACCEPTED" in x], [])

    def test_force_still_converts_every_series_again(self):
        self.run_convert("o", 1)
        failed, logs, root = self.run_convert("o", 1, force=True)
        self.assertEqual(failed["convert"], 0)
        self.assertTrue([x for x in logs if x.startswith("convert: ok 3, failed 0, already done 0")], logs)


class TestProjectionRecordBefore100(Case):
    """A cellSens projection whose record lacks the field of the channel-name rule, under a name that now belongs to
    another source: whose record it is comes first (KNOWN_ISSUES 57)."""

    def test_the_other_source_comes_first(self):
        _, _, root = self.run_convert("o", 1)
        row = dict(self.rows(root)[-1], file_class="cs_projection")
        with open(cv.record_path(row), encoding="utf8") as fh:
            rec = json.load(fh)
        rec.pop("channel_name_inheritance", None)
        for source, why in ((row["path"], "converted before the channel-name rule"),
                            (os.path.join(self.tmp, "src", "gone.scn"), cv.RESUME_OTHER_SERIES)):
            with open(cv.record_path(row), "w", encoding="utf8") as fh:
                json.dump(dict(rec, source=source), fh)
            done, said = cv.resume_state(row)
            self.assertFalse(done)
            self.assertTrue(said.startswith(why), said)


class TestEarlierPngs(dg.Base):
    """png/ holds, under the name of a series, only what the last render made for it."""

    def step(self, rows, stop=False, **render):
        """The step `render` with the manifest that a run writes at its end; `stop`: the run is ended before that."""
        wd = os.path.join(self.out, "_pipeline")
        core.write_catalog(wd, rows)
        cfg = dg.render_cfg(**render)
        cfg.update(output_root=self.out, work_dir=wd)
        logs = []
        before = pv.snapshot_roots([self.out])
        pv.start_run(None)
        failed = cli.run_steps(core.ns(), cfg, wd, ["render"], core.VERSIONS,
                               lambda *x, at=None: logs.append(" ".join(map(str, x))))
        if not stop:
            self.assertEqual(pv.write_run_manifests([self.out], before, "lmproc", "render").failed, [])
        return failed["render"], logs

    def pngs(self, base, *sub):
        d = os.path.join(self.out, dg.FOLDER, "png", *sub)
        return sorted(f for f in (os.listdir(d) if os.path.isdir(d) else ()) if base + "__" in f)

    def verify(self, *options):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return improc_cli.main(["verify", self.out, *options]), out.getvalue()

    def test_a_channel_that_is_gone(self):
        row = dg.write_series(self.out, "x", 4000.0)
        other = dg.write_series(self.out, "x__DECON", 4000.0)
        self.step([row, other])
        decon = self.pngs("x__DECON")
        png = os.path.join(self.out, dg.FOLDER, "png")                        # pictures that render did not write:
        Image.new("L", (4, 4)).save(os.path.join(png, "x__my own crop.png"))
        with open(os.path.join(png, "x__cut short.png"), "wb") as fh:         # and one that cannot be opened
            fh.write(core.read_bytes(os.path.join(png, decon[0]))[:200])
        gone = [f for f in self.pngs("x") if "mCherry" in f and "DECON" not in f]
        self.assertTrue(gone)
        dg.write_series(self.out, "x", 4000.0, channels=dg.NO_MCHERRY)
        failed, logs = self.step([row, other])
        self.assertEqual(failed, 0, logs)
        now = [f for f in self.pngs("x") if "DECON" not in f]
        self.assertEqual([f for f in now if "mCherry" in f], [])
        self.assertTrue([f for f in now if "GFP" in f])
        self.assertLessEqual({"x__my own crop.png", "x__cut short.png"}, set(now))
        self.assertEqual(self.pngs("x__DECON"), decon)
        aside = {f.partition("__")[2] for f in self.pngs("x", "_superseded")}
        self.assertLessEqual(set(gone), aside)
        self.assertTrue([x for x in logs if "earlier PNG(s) of these series moved to png/_superseded/" in x], logs)
        code, said = self.verify()                                           # moved on purpose: not missing
        self.assertEqual(code, 0, said)

    def test_a_png_that_a_stopped_run_moved(self):
        """No manifest says that it was moved, and the next run has nothing to move: it was missing for good."""
        for verified in (True, False):
            row = dg.write_series(self.out, "x", 4000.0)
            self.step([row])
            self.assertTrue([f for f in self.pngs("x") if "mCherry" in f])
            if verified:
                dg.write_series(self.out, "x", 4000.0, channels=dg.NO_MCHERRY)
            else:
                with open(cv.record_path(row), "w", encoding="utf8") as fh:
                    json.dump({"status": "FAILED_VERIFICATION"}, fh)
            self.step([row], stop=True)
            self.assertIn("MISSING", self.verify()[1])
            self.step([row])
            code, said = self.verify()
            self.assertEqual(code, 0, said)
            self.step([row])                                                 # said once, not in every manifest
            with open(os.path.join(self.out, pv.MANIFEST_NAME), encoding="utf8") as fh:
                self.assertEqual([m for m in json.load(fh)["moved_aside"] if "mCherry" in m["path"]], [])

    def test_a_png_that_is_lost_is_not_taken_for_moved(self):
        """The next run does not make this PNG any more, and one of an earlier image lies in `_superseded/`."""
        self.step([dg.write_series(self.out, "x", 4000.0)])
        row = dg.write_series(self.out, "x", 3000.0)
        self.step([row])
        lost = next(f for f in self.pngs("x") if "mCherry" in f)
        os.remove(os.path.join(self.out, dg.FOLDER, "png", lost))
        dg.write_series(self.out, "x", 3000.0, channels=dg.NO_MCHERRY)
        self.step([row])
        code, said = self.verify()
        self.assertEqual((code, lost in said), (1, True), said)

    def test_verify_still_finds_a_png_that_is_lost(self):
        row = dg.write_series(self.out, "x", 4000.0)
        self.step([row])
        gone = [f for f in self.pngs("x") if "mCherry" in f]
        dg.write_series(self.out, "x", 4000.0, channels=dg.NO_MCHERRY)
        self.step([row])
        png = os.path.join(self.out, dg.FOLDER, "png")
        hit = [f for f in self.pngs("x", "_superseded") if f.endswith(gone[0])]
        os.remove(os.path.join(png, "_superseded", hit[0]))                  # an earlier picture is no current output
        self.assertEqual(self.verify()[0], 0)
        code, said = self.verify("--include-superseded")
        self.assertEqual(code, 1, said)
        self.assertIn(gone[0], said)
        lost = [f for f in self.pngs("x") if "GFP" in f][0]
        os.remove(os.path.join(png, lost))
        code, said = self.verify()
        self.assertEqual(code, 1, said)
        self.assertIn(lost, said)

    def test_an_image_that_is_not_verified(self):
        row = dg.write_series(self.out, "x", 4000.0)
        self.step([row])
        n = len(self.pngs("x"))
        with open(cv.record_path(row), "w", encoding="utf8") as fh:
            json.dump({"status": "FAILED_VERIFICATION"}, fh)
        self.step([row])
        self.assertEqual((self.pngs("x"), len(self.pngs("x", "_superseded"))), ([], n))

    def test_a_group_member_without_a_range(self):
        """KNOWN_ISSUES 31."""
        rows = [dg.write_series(self.out, "sample", 4000.0),
                dg.write_series(self.out, "control", 80.0, channels=dg.NO_MCHERRY)]
        self.step(rows)
        n = len(self.pngs("control"))
        self.assertGreater(n, 0)
        failed, logs = self.step(rows, display_groups={"g": {"members": [dg.S, dg.C], "reference": dg.S}})
        self.assertEqual(failed, 1, logs)
        self.assertEqual((self.pngs("control"), len(self.pngs("control", "_superseded"))), ([], n))
        self.assertTrue(self.pngs("sample"))

    def test_a_png_that_another_program_holds_is_named(self):
        row = dg.write_series(self.out, "x", 4000.0)
        self.step([row])
        with open(cv.record_path(row), "w", encoding="utf8") as fh:
            json.dump({"status": "FAILED_VERIFICATION"}, fh)
        held, real = self.pngs("x")[0], os.replace

        def replace(src, dst):
            if os.path.basename(str(src)) == held:
                raise PermissionError(13, "the file is in use")
            return real(src, dst)
        with mock.patch.object(os, "replace", replace):
            _, logs = self.step([row])
        self.assertEqual(self.pngs("x"), [held])
        self.assertTrue([x for x in logs if x.startswith("WARNING render") and held in x], logs)

    def test_the_count_of_pngs_is_that_of_the_series(self):
        got = {}
        with tempfile.TemporaryDirectory() as d:
            for f in ("x__a.png", "x__b.png", "x__DECON__a.png", "y__a.png", "x.png", "x__a.txt"):
                open(os.path.join(d, f), "w").close()
            got = nm.files_by_base(d, ["x", "x__DECON"], ".png")
        self.assertEqual(got, {"x": ["x__a.png", "x__b.png"], "x__DECON": ["x__DECON__a.png"]})


class TestEarlierFigures(unittest.TestCase):
    """analyse and the combined PDF."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = os.path.realpath(d.name)
        self.cfg = ta.base_cfg(self.tmp)
        self.wd = self.cfg["work_dir"]

    def image(self, n_channels, status="ok", um=0.25, names=("GFP", "mCherry", "DAPI")):
        """The series x as `convert` leaves it, with `n_channels` channels."""
        names = names[:n_channels]
        row = ta.row_for(self.tmp, "x", chans=[dict(index=i, name=n, role="FL", colour="green") for i, n in enumerate(names)])
        data = np.random.default_rng(n_channels).integers(50, 900, size=(n_channels, 32, 48), dtype=np.uint16)
        ta.write_ome(row["out_tif"], data, "CYX", PhysicalSizeX=um, PhysicalSizeY=um)
        os.makedirs(os.path.dirname(cv.record_path(row)), exist_ok=True)
        with open(cv.record_path(row), "w", encoding="utf8") as fh:
            json.dump(dict(status=status, plane_sha256=[f"{n_channels}{i}" for i in range(n_channels)],
                           channels=json.loads(row["channels"]),
                           physical_size_written={ax: dict(um=um, source="bioformats") for ax in "xy"}), fh)
        return row

    def step(self, row, **opts):
        core.write_catalog(self.wd, [row])
        logs = []
        failed = cli.run_steps(core.ns(**opts), self.cfg, self.wd, ["analyse"], ta.VERSIONS,
                               lambda *x, at=None: logs.append(" ".join(map(str, x))))
        pdfs = pd.read_csv(os.path.join(self.wd, "reports", "qa_combined_pdfs.csv")).set_index("item").loc["x"]
        return failed, logs, pdfs

    def figures(self, *sub):
        d = os.path.join(self.tmp, FOLDER, *sub)
        return sorted(f for f in os.listdir(d) if f.endswith(".pdf")) if os.path.isdir(d) else []

    def test_a_figure_of_the_earlier_image_is_not_combined(self):
        failed, logs, pdfs = self.step(self.image(3))
        self.assertEqual((failed["analyse"], failed["combine"]), (0, 0), logs)
        self.assertIn("x__ch02_intensity.pdf", pdfs.inputs)
        failed, logs, pdfs = self.step(self.image(2))
        self.assertEqual((failed["analyse"], failed["combine"], pdfs.status), (0, 0, "ok"), logs)
        self.assertNotIn("x__ch02_intensity.pdf", pdfs.inputs)
        self.assertIn("x__ch01_intensity.pdf", pdfs.inputs)
        self.assertNotIn("x__ch02_intensity.pdf", self.figures("analysis"))
        self.assertTrue([f for f in self.figures("analysis", "_superseded") if f.endswith("x__ch02_intensity.pdf")])

    def test_a_decay_for_each_plane_is_not_made_and_the_run_says_so(self):
        """Known issue 364: analysis.flim.fit.z_mode: per_z gave the same tables as sum_all_z, byte for byte, without a word."""
        row = self.image(2)
        for fit, n in (({}, 0), ({"z_mode": "per_z"}, 1), ({"z_mode": "per_z", "source": "lasx_stored_decay"}, 0)):
            self.cfg["analysis"] = dict(self.cfg.get("analysis") or {}, flim={"fit": fit})
            failed, logs, _ = self.step(row)
            self.assertEqual((failed["analyse"], len([x for x in logs if x.startswith("WARNING analyse: analysis.flim.fit.z_mode: per_z does nothing")])), (0, n), logs)

    def test_figures_in_a_former_folder_are_named(self):
        """Known issue 283: after a change of analysis.output_root the earlier figures stayed under good names, and nothing said so."""
        row, words = self.image(2), "from an earlier run lie in 1 other folder(s)"
        beside, away = os.path.join(self.tmp, FOLDER, "analysis"), os.path.join(self.tmp, "elsewhere")
        _, logs, _ = self.step(row)
        self.assertNotIn(words, " ".join(logs))
        for root, former, times in ((away, beside, 2), (None, os.path.join(away, FOLDER, "analysis"), 1)):
            self.cfg["analysis"] = dict(self.cfg.get("analysis") or {}, output_root=root)
            for n in range(2):                                   # the folder beside the OME-TIFF is always looked at; another one is known from the table
                failed, logs, _ = self.step(row)
                said = [x for x in logs if words in x]
                self.assertEqual((failed["analyse"], len(said)), (0, int(n < times)), logs)
                self.assertTrue(all(x.startswith("WARNING analyse: figures and tables of 1 series") and x.endswith(": " + former) for x in said), said)

    def leftover(self, *names):
        """Figures that 1.3.1 left beside those of the last analysis: no <base>__analysis.json lists them."""
        for n in names:
            core.tiny_pdf(os.path.join(self.tmp, FOLDER, "analysis", n), 1)

    def test_a_figure_that_no_record_lists_is_left_out_and_named(self):
        """1.3.1 left it there, so moving aside what the record lists is not enough."""
        row = self.image(2)
        self.step(row)
        self.leftover("x__ch02_intensity.pdf", "x__notes.pdf")               # the second is the user's own
        failed, logs, pdfs = self.step(row)                                  # nothing is analysed again
        self.assertEqual((failed["combine"], pdfs.status), (0, "ok"), logs)
        self.assertEqual(("ch02" in pdfs.inputs, "x__notes.pdf" in pdfs.inputs), (False, True))
        self.assertEqual(pdfs.detail, "not of the last analysis, left out: x__ch02_intensity.pdf")
        self.assertTrue([x for x in logs if "left out: x__ch02_intensity.pdf" in x], logs)
        self.assertEqual(self.step(row)[2].status, "up-to-date")
        failed, logs, pdfs = self.step(row, force=True)                      # a new analysis moves it aside
        self.assertEqual([f for f in self.figures("analysis") if "ch02" in f or "notes" in f], ["x__notes.pdf"])
        self.assertTrue([f for f in self.figures("analysis", "_superseded") if f.endswith("x__ch02_intensity.pdf")])

    def test_a_figure_of_a_longer_name_is_never_that_of_this_series(self):
        """x__DECON whose __analysis.json is gone: only its conversion record says that there is such a series."""
        row = self.image(1)
        with open(os.path.join(os.path.dirname(cv.record_path(row)), "x__DECON.conversion.json"), "w", encoding="utf8") as fh:
            json.dump(dict(status="ok"), fh)
        self.step(row)
        self.leftover("x__DECON__ch00_intensity.pdf")
        _, logs, pdfs = self.step(row, force=True)
        self.assertNotIn("DECON", pdfs.inputs)
        self.assertIn("x__DECON__ch00_intensity.pdf", self.figures("analysis"))

    def test_combine_alone_does_not_take_the_figures_of_an_earlier_conversion(self):
        """`--steps analyse --combine` runs no analysis: the figures would be those of the earlier image."""
        self.step(self.image(3))
        combined = os.path.join(self.tmp, FOLDER, "analysis_ALL", "x__analysis_ALL.pdf")
        before = core.read_bytes(combined)
        row = self.image(2)                                                  # converted again from other planes
        for force in (False, True):
            failed, logs, pdfs = self.step(row, combine=True, force=force)
            self.assertEqual((failed["combine"], pdfs.status), (1, "not-verified"), logs)
            self.assertIn("ANALYSIS_OF_ANOTHER_CONVERSION, run the step analyse", pdfs.detail)
            self.assertEqual(core.read_bytes(combined), before)
        self.assertEqual(self.step(row)[2].status, "ok")
        self.assertEqual(self.step(row, combine=True)[2].status, "up-to-date")

    def test_the_same_planes_with_another_pixel_size_or_channel_name(self):
        """`convert --force` after a change of a setting: the figures show an earlier scale bar or an earlier name, and
        the OME-TIFF can have the same number of bytes."""
        first = self.image(2)
        record = os.path.join(self.tmp, FOLDER, "analysis", "x__analysis.json")
        for change in (dict(um=0.75), dict(um=0.75, names=("GFP", "DsRed22"))):
            self.assertIn(self.step(first)[2].status, ("ok", "up-to-date"))
            row = self.image(2, **change)
            with mock.patch.object(an.os.path, "getsize", return_value=1):   # the number of bytes says nothing
                with open(record, encoding="utf8") as fh:
                    rec = json.load(fh)
                rec["inputs"]["ome_tiff_bytes"] = 1
                self.assertFalse(an.already_analysed(row, an.settings(self.cfg)), change)
                self.assertTrue(an.of_another_conversion(row, rec), change)
                for k in ("pixel_size_um", "channel_names"):                 # a record of 1.3.1: it says nothing of them
                    del rec["inputs"][k]
                self.assertFalse(an.of_another_conversion(row, rec), change)
            _, logs, pdfs = self.step(row, combine=True)
            self.assertEqual(pdfs.status, "not-verified", logs)
            self.assertIn("ANALYSIS_OF_ANOTHER_CONVERSION, run the step analyse", pdfs.detail)
            self.assertEqual(self.step(row)[2].status, "ok")
            self.assertEqual(self.step(row, combine=True)[2].status, "up-to-date")
            first = row

    def test_a_lif_that_was_saved_again_with_the_same_planes(self):
        """KNOWN_ISSUES 115: a new fit in LAS X changes the lifetimes in the .lif and not the planes, and `analyse` kept the
        tables of the earlier state. record: of 1.3.1, which holds the SHA-256 of the source too."""
        def converted_from(sha, folder="/a", name="x.lif", **more):
            row = dict(self.image(2), path=f"{folder}/{name}")
            with open(cv.record_path(row), encoding="utf8") as fh:
                conv = json.load(fh)
            conv.update(source=row["path"], source_used_files_sha256={row["path"]: sha, **more})
            with open(cv.record_path(row), "w", encoding="utf8") as fh:
                json.dump(conv, fh)
            return row
        for name, other in (("x.lif", True), ("x.LIF", True), ("x.czi", False)):    # only of a .lif it reads more than the planes
            with self.subTest(name):
                row = converted_from("a" * 64, name=name)
                rec = dict(status="ok", inputs=an.input_identity(row))
                self.assertFalse(an.of_another_conversion(row, rec))
                self.assertFalse(an.of_another_conversion(converted_from("a" * 64, "/moved", name), rec))   # the archive was moved
                self.assertEqual(an.of_another_conversion(converted_from("b" * 64, name=name), rec), other)
                for nothing in ({}, None, {"x": None}):                             # not known: shows nothing
                    old = dict(rec, inputs=dict(rec["inputs"], source_sha256=nothing))
                    self.assertFalse(an.of_another_conversion(row, old), nothing)
                self.assertFalse(an.of_another_conversion(converted_from(None, name=name), rec))

    def test_the_figures_of_a_lif_that_was_saved_again_are_made_again(self):
        """The whole step: only `why` it is analysed, not what the synthetic file cannot give (FLIM)."""
        row = self.image(2)
        self.step(row)
        folder = os.path.join(self.tmp, FOLDER, "analysis")
        record, conv = os.path.join(folder, "x__analysis.json"), cv.record_path(row)

        def source(path, sha):
            with open(path, encoding="utf8") as fh:
                d = json.load(fh)
            (d["inputs"] if path == record else d)["source_sha256" if path == record else "source_used_files_sha256"] = {"x.lif": sha}
            with open(path, "w", encoding="utf8") as fh:
                json.dump(d, fh)
        can_be_read = mock.patch.object(an, "inputs_can_be_read", return_value=True)
        with mock.patch.object(an, "file_type", return_value=".lif"), mock.patch.object(an, "of_an_earlier_reading", return_value=False), \
                can_be_read as readable:
            source(record, "a")
            source(conv, "a")
            self.assertEqual(an.why_again(row, an.settings(self.cfg)).partition(" ")[0], "its")
            self.assertTrue(an.already_analysed(row, an.settings(self.cfg)))
            source(conv, "b")
            self.assertFalse(an.already_analysed(row, an.settings(self.cfg)))
            self.assertEqual(an.analysis_status(row, an.settings(self.cfg))[0], an.STATUS_OF_ANOTHER_CONVERSION)
            self.assertIn("its .lif was changed since", an.why_again(row, an.settings(self.cfg)))
            _, logs, pdfs = self.step(row, combine=True)
            self.assertEqual(pdfs.status, "not-verified", logs)
            readable.return_value = False             # the .lif, or the PTU export of its lifetimes, is not there: nothing is lost
            there = self.figures("analysis")
            for _ in range(2):
                failed, logs, pdfs = self.step(row)
                self.assertEqual((failed["analyse"], pdfs.status, self.figures("analysis")), (1, "not-verified", there), logs)
                self.assertTrue([x for x in logs if "its .lif was changed since" in x and "stay as they are" in x], logs)
            another = row["path"]
            row = dict(self.image(3), path=another)   # other planes too: the figures are of another image and do not stay
            source(conv, "b")
            self.assertFalse(an.waits_for_its_lif(row, an.settings(self.cfg)))
            row = self.image(2)
            source(conv, "b")
            self.assertTrue(an.waits_for_its_lif(row, an.settings(self.cfg)))
            readable.return_value = True
            _, logs, pdfs = self.step(row)
            self.assertTrue([x for x in logs if "its .lif was changed since" in x and x.endswith("analysed again")], logs)
            self.assertEqual(pdfs.status, "ok", logs)
            self.assertTrue([x for x in self.step(row)[1] if "already analysed 1;" in x])

    def test_zeros_that_count_are_named_in_every_run(self):
        """Known issue 672: the WARNING came only when the tables were made again."""
        row = self.image(2)
        self.step(row)
        for text, n in (("2 planes are not in the source file, and the statistics count them as measured", 1), ("They are left out of the statistics", 0), ("", 0)):
            with mock.patch.object(an, "planes_not_recorded", return_value=(frozenset(), text)):
                logs = self.step(row)[1]
            self.assertTrue([x for x in logs if "already analysed 1;" in x], logs)
            self.assertEqual(len([x for x in logs if "1 series that are analysed already have planes of zeros" in x and "x" in x]), n, logs)

    def test_the_catalogue_of_another_place(self):
        """A copy of an archive without a new `catalog`: its steps worked in the original, whose files they changed."""
        row = self.image(2)
        self.step(row)
        copy = tempfile.TemporaryDirectory()
        self.addCleanup(copy.cleanup)
        new = os.path.join(os.path.realpath(copy.name), "archive")
        shutil.copytree(self.tmp, new)
        was = {f: os.stat(os.path.join(d, f)).st_mtime_ns for d, _, files in os.walk(self.tmp) for f in files}
        self.cfg.update(output_root=new, work_dir=os.path.join(new, "_pipeline"))
        self.wd, wd = self.cfg["work_dir"], self.wd
        for steps, opts in ((["analyse"], dict(combine=True)), (["analyse"], dict(force=True)), (["render", "analyse", "report"], {})):
            logs = []
            failed = cli.run_steps(core.ns(**opts), self.cfg, self.wd, steps, ta.VERSIONS, lambda *x, at=None: logs.append(" ".join(map(str, x))))
            self.assertEqual(failed, {"catalogue_of_another_place": 1}, logs)
            self.assertIn("Run all steps, or catalog before these steps", logs[-1])
        self.assertEqual({f: os.stat(os.path.join(d, f)).st_mtime_ns for d, _, files in os.walk(self.tmp) for f in files}, was)
        # one place: as it is, a folder that is not there yet, and another spelling of the folder (a link here, a mapped drive on Windows)
        rows = pd.DataFrame([row, dict(row, out_tif=""), dict(row, out_tif=float("nan"))])
        for root in (self.tmp, self.tmp + os.sep, os.path.join(self.tmp, "x", "..")):
            self.assertEqual(cli.place_outside(rows, root), "", root)
        self.assertEqual(cli.place_outside(rows.assign(out_tif=os.path.join(self.tmp, "new", "tif", "x.ome.tif")), self.tmp), "")
        self.assertEqual(cli.place_outside(rows, new), os.path.join(self.tmp, FOLDER))
        self.assertEqual(cli.place_outside(rows, os.path.join(self.tmp, "deeper")), os.path.join(self.tmp, FOLDER))
        try:
            os.symlink(self.tmp, os.path.join(copy.name, "link"), target_is_directory=True)
        except OSError:                               # Windows without the right to make links
            return
        self.assertEqual(cli.place_outside(rows, os.path.join(copy.name, "link")), "")
        self.assertEqual(cli.place_outside(rows.assign(out_tif=os.path.join(copy.name, "link", FOLDER, "tif", "x.ome.tif")), self.tmp), "")
        self.wd = wd

    def test_the_size_of_an_axis_of_length_one_says_nothing(self):
        """A .lsm with one plane has 1e-4 fm in Z, which 1.3.1 wrote into the side files as 1e-4 um."""
        row = dict(self.image(2), size_y=32)
        self.step(row)
        record = os.path.join(self.tmp, FOLDER, "analysis", "x__analysis.json")
        with open(cv.record_path(row), encoding="utf8") as fh:
            conv = json.load(fh)
        conv["physical_size_written"]["z"] = dict(um=1e-13, source="bioformats")
        with open(cv.record_path(row), "w", encoding="utf8") as fh:
            json.dump(conv, fh)
        with open(record, encoding="utf8") as fh:
            rec = json.load(fh)
        rec["inputs"]["pixel_size_um"] = dict(x=0.25, y=0.25, z=1e-4)
        with open(record, "w", encoding="utf8") as fh:
            json.dump(rec, fh)
        for sizes, other in ((dict(size_z=1), False), (dict(size_z="1"), False), (dict(size_z=1.0), False),
                             (dict(size_z=5), True), (dict(size_z=float("nan")), True), ({}, True)):
            r = {k: v for k, v in row.items() if k != "size_z"}
            self.assertEqual(an.of_another_conversion(dict(r, **sizes), rec), other, sizes)
        line = json.loads(json.dumps(rec))                                   # a line scan: one row
        line["inputs"]["pixel_size_um"] = dict(x=0.25, y=1e-4, z=1e-4)
        self.assertFalse(an.of_another_conversion(dict(row, size_z=1, size_y=1), line))
        self.assertTrue(an.of_another_conversion(dict(row, size_z=1), line))
        line["inputs"]["pixel_size_um"]["x"] = 0.5                           # X is always compared
        self.assertTrue(an.of_another_conversion(dict(row, size_z=1, size_y=1), line))
        failed, logs, pdfs = self.step(dict(row, size_z=1), combine=True)
        self.assertEqual((failed["combine"], pdfs.status), (0, "up-to-date"), logs)
        failed, logs, pdfs = self.step(dict(row, size_z=1))
        self.assertTrue([x for x in logs if "already analysed 1;" in x], logs)
        self.assertFalse([x for x in logs if "analysed again" in x], logs)
        failed, logs, pdfs = self.step(dict(row, size_z=5), combine=True)    # with more planes it is a size of the image
        self.assertEqual((failed["combine"], pdfs.status), (1, "not-verified"), logs)

    def test_the_log_says_why_a_series_is_analysed_again(self):
        def why(row, **opts):
            return [x.split("x: ", 1)[1] for x in self.step(row, **opts)[1] if x.endswith("analysed again")]
        row = self.image(2)
        self.assertEqual(why(row), [])                                       # the first time
        self.assertEqual(why(row), [])                                       # nothing to do
        self.assertEqual(why(self.image(2, um=0.5)),
                         ["the planes, the pixel size or a channel name of its figures are not those of its conversion: "
                          "analysed again"])
        folder = os.path.join(self.tmp, FOLDER, "analysis")
        os.remove(os.path.join(folder, "x__ch01_intensity.pdf"))
        self.assertEqual(why(row), ["files that its record lists are gone: x__ch01_intensity.pdf: analysed again"])
        with open(os.path.join(folder, "x__analysis.json"), "w", encoding="utf8") as fh:
            fh.write('{"status": "o')
        self.assertEqual(why(row), ["its record cannot be read: analysed again"])
        with open(os.path.join(folder, "x__analysis.json"), encoding="utf8") as fh:
            rec = json.load(fh)
        rec["inputs"]["ome_tiff_bytes"] = 1
        with open(os.path.join(folder, "x__analysis.json"), "w", encoding="utf8") as fh:
            json.dump(rec, fh)
        self.assertEqual(why(row), ["its OME-TIFF is not the file that was analysed: analysed again"])
        self.assertEqual(why(row, force=True), [])
        record = os.path.join(folder, "x__analysis.json")
        with open(record, encoding="utf8") as fh:
            rec = json.load(fh)
        with open(record, "w", encoding="utf8") as fh:
            json.dump(dict(rec, status="partial"), fh)
        self.assertEqual(why(row), ["its last analysis has the status partial: analysed again"])
        os.remove(record)                                                    # stopped: the record is written last
        self.assertEqual(why(row), [
            "its figures have no record (a run was stopped, or ended with an error): analysed again"])
        os.remove(record)
        with mock.patch.object(an, "product_files", side_effect=PermissionError("no access")):
            self.assertEqual(an.why_again(row, an.settings(self.cfg)), "")   # the analysis itself names the error

    def test_a_record_that_cannot_be_opened_does_not_end_the_step(self):
        row = self.image(2)
        self.step(row)
        record = os.path.join(self.tmp, FOLDER, "analysis", "x__analysis.json")
        real = an.analysis_record
        for error in (PermissionError("no access"), IsADirectoryError("a folder"), AttributeError("a list")):
            with mock.patch.object(an, "analysis_record", side_effect=error):
                self.assertEqual(an.analysis_status(row, an.settings(self.cfg))[0], an.STATUS_UNREADABLE)
                _, logs, pdfs = self.step(row, combine=True)
                self.assertEqual(pdfs.status, "not-verified", logs)
        with open(record, encoding="utf8") as fh:
            rec = json.load(fh)
        with open(record, "w", encoding="utf8") as fh:
            json.dump(dict(rec, inputs=["not", "a", "dict"]), fh)
        self.assertEqual(real(row, an.settings(self.cfg))["inputs"], ["not", "a", "dict"])
        failed, logs, pdfs = self.step(row)
        self.assertEqual((failed["analyse"], pdfs.status), (0, "ok"), logs)
        self.assertTrue([x for x in logs if "its record cannot be read: analysed again" in x], logs)

    def test_an_analysis_that_was_stopped_is_not_combined(self):
        """The process was ended between two figures: no error is recorded, and __analysis.json is written last."""
        row, real = self.image(2), an._intensity_figure

        def stopped(row, st, c, *args):
            if c == 1:
                raise KeyboardInterrupt
            return real(row, st, c, *args)
        with mock.patch.object(an, "_intensity_figure", stopped), self.assertRaises(KeyboardInterrupt):
            self.step(row)
        self.assertEqual(self.figures("analysis"), ["x__ch00_intensity.pdf"])
        failed, logs, pdfs = self.step(row, combine=True)
        self.assertEqual((failed["combine"], pdfs.status, self.figures("analysis_ALL")), (1, "not-verified", []), logs)
        self.assertIn("NOT_ANALYSED (figures without x__analysis.json), run the step analyse", pdfs.detail)
        self.assertEqual(self.step(row)[2].status, "ok")

    def test_figures_without_a_conversion_record_are_not_combined(self):
        """`convert` was stopped after it had moved the earlier record aside: nothing says which image the figures show."""
        row = self.image(2)
        self.step(row)
        combined = os.path.join(self.tmp, FOLDER, "analysis_ALL", "x__analysis_ALL.pdf")
        before = core.read_bytes(combined)
        os.rename(cv.record_path(row), cv.record_path(row) + ".away")
        for force in (False, True):
            failed, logs, pdfs = self.step(row, combine=True, force=force)
            self.assertEqual((failed["combine"], pdfs.status), (1, "not-verified"), logs)
            self.assertIn("NOT_CONVERTED (no conversion record), run the step convert", pdfs.detail)
            self.assertEqual(core.read_bytes(combined), before)
        for f in os.listdir(os.path.join(self.tmp, FOLDER, "analysis")):
            os.remove(os.path.join(self.tmp, FOLDER, "analysis", f))
        self.assertEqual(self.step(row, combine=True)[2].status, "no-inputs")              # nothing was made of it yet

    def verify(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return improc_cli.main(["verify", self.tmp]), out.getvalue()

    def recorded_step(self, row, stop=False, **opts):
        """self.step with the manifest that a run writes at its end; `stop`: the run is ended between two figures, or
        while it moves the earlier files ("moving")."""
        before, real, n = pv.snapshot_roots([self.tmp]), cv.move_aside, []
        pv.start_run(None)

        def stopped_moving(path):
            if len(n) == 1:
                raise KeyboardInterrupt
            n.append(path)
            return real(path)
        if stop:
            where = mock.patch.object(cv, "move_aside", stopped_moving) if stop == "moving" else \
                mock.patch.object(an, "_intensity_figure", side_effect=KeyboardInterrupt)
            with where, self.assertRaises(KeyboardInterrupt):
                self.step(row, **opts)
            return None
        got = self.step(row, **opts)
        self.assertEqual(pv.write_run_manifests([self.tmp], before, "lmproc", "analyse").failed, [])
        return got

    def test_a_forced_analysis_that_was_stopped(self):
        """The record goes first, so what is left is never an "ok" without its figures: `improc verify` finds them
        missing, also after a later run of another step, and the next `analyse` makes them again."""
        row = self.image(2)
        self.recorded_step(row)
        figures = self.figures("analysis")
        self.assertEqual(self.verify()[0], 0)
        for stop in ("moving", "figures"):
            self.recorded_step(row, stop=stop, force=True)
            self.assertFalse(os.path.exists(os.path.join(self.tmp, FOLDER, "analysis", "x__analysis.json")), stop)
            code, said = self.verify()
            self.assertEqual(code, 1, said)
            self.assertIn("MISSING", said)
            failed, logs, pdfs = self.recorded_step(row)
            self.assertEqual((failed["analyse"], pdfs.status, self.figures("analysis")), (0, "ok", figures), logs)
            code, said = self.verify()
            self.assertEqual(code, 0, said)

    def test_a_figure_that_a_stopped_run_moved_and_that_is_not_made_again(self):
        """The next run finds nothing to move: the figure was missing for good, also when the stopped run had finished the
        series, and for a series that is not verified any more."""
        third = os.path.join("analysis", "x__ch02_intensity.p")
        for case in ("stopped in the series", "stopped after the series", "not verified"):
            with self.subTest(case):
                self.recorded_step(self.image(3))
                self.assertEqual(self.verify()[0], 0)
                row = self.image(2, status="FAILED_VERIFICATION" if case == "not verified" else "ok")
                if case == "stopped in the series":
                    self.recorded_step(row, stop=True)
                else:
                    pv.start_run(None)
                    self.step(row)                                           # and no manifest
                self.assertIn(third, self.verify()[1].replace("/", os.sep))
                self.recorded_step(row)
                said = self.verify()[1].replace("/", os.sep)
                self.assertNotIn("MISSING", said)
                self.recorded_step(row, force=True)
                code, said = self.verify()
                self.assertEqual(code, 0, said)

    def test_the_newest_file_that_was_moved(self):
        aside = os.path.join(self.tmp, "_superseded")
        os.makedirs(aside)
        stamps = ["20300101T000000Z", *(f"20300101T000000Z_{i}" for i in range(2, 12)), "20291231T235959Z_12"]
        for name in [*(s + "__x__a.csv" for s in stamps), stamps[0] + "__y.csv", "notes__z.csv", stamps[0] + "__"]:
            open(os.path.join(aside, name), "w").close()
        self.assertEqual(cv.superseded_names(self.tmp), {"x__a.csv": os.path.join(aside, "20300101T000000Z_11__x__a.csv"),
                                                         "y.csv": os.path.join(aside, "20300101T000000Z__y.csv")})

    def test_a_table_that_is_lost_is_not_taken_for_moved(self):
        """An earlier one lies in `_superseded/`, with other or even the same bytes; no run moved the one that is gone.
        So `improc verify` names it as missing until `analyse` has made it again."""
        row, lost = self.image(1), os.path.join(self.tmp, FOLDER, "analysis", "x__ch00_intensity.csv")
        for same in (False, True):
            self.recorded_step(row)
            if not same:
                self.cfg.setdefault("analysis", {}).setdefault("intensity", {})["histogram_max_bins"] = 64
            self.recorded_step(row, force=True)
            to = cv.superseded_names(os.path.dirname(lost))["x__ch00_intensity.csv"]
            self.assertEqual(core.read_bytes(to) == core.read_bytes(lost), same)
            os.remove(lost)
            code, said = self.verify()
            self.assertEqual((code, "x__ch00_intensity.csv" in said), (1, True), said)
            self.recorded_step(row)                                          # makes it again (known issue 333)
            self.assertEqual((os.path.exists(lost), self.verify()[0]), (True, 0))

    def test_a_record_that_another_program_holds_stays_with_its_figures(self):
        row = self.image(2)
        self.step(row)
        folder = os.path.join(self.tmp, FOLDER, "analysis")
        before, real = sorted(os.listdir(folder)), cv.move_aside

        def held(path):
            if path.endswith("x__analysis.json"):
                raise PermissionError(13, "held open", path)
            return real(path)
        with mock.patch.object(cv, "move_aside", held), \
                mock.patch.object(an, "write_failure", side_effect=PermissionError):
            failed, logs, _ = self.step(row, force=True)
            self.assertEqual((failed["analyse"], sorted(os.listdir(folder))), (1, before), logs)
            _, logs, _ = self.step(self.image(2, status="FAILED_VERIFICATION"))
            self.assertEqual(sorted(os.listdir(folder)), before)
            for f in ("x__analysis.json", "x__ch00_intensity.pdf", "x__analysis_ALL.pdf"):       # each is named
                self.assertTrue([x for x in logs if f"/x: {f} is not a current output" in x], (f, logs))
        failed, logs, pdfs = self.step(self.image(2))             # `combine` itself moved the PDF of the failed one aside
        self.assertEqual((failed["analyse"], pdfs.status), (0, "ok"), logs)
        self.assertEqual(self.table("index").series.unique().tolist(), ["x"])

    def table(self, name):
        return pd.read_csv(os.path.join(self.wd, "reports", f"{name}.csv".replace("index", "analysis_index")))

    def test_the_tables_after_a_run_that_was_stopped(self):
        """The tables are written after the last series: the rows of those before the stop come from their records."""
        x = self.image(3)
        self.step(x)
        x = self.image(2, um=0.5)                                            # one channel fewer, another scale bar
        y = ta.row_for(self.tmp, "y", chans=json.loads(x["channels"]))
        ta.write_ome(y["out_tif"], np.ones((2, 32, 48), np.uint16), "CYX", PhysicalSizeX=0.5, PhysicalSizeY=0.5)
        with open(cv.record_path(y), "w", encoding="utf8") as fh:
            json.dump(dict(status="ok", plane_sha256=["a", "b"], channels=json.loads(y["channels"])), fh)
        real, seen = an.analyse_series, []

        def analyse(row, *args, **kw):
            seen.append(row["out_base"])
            if row["out_base"] == "y" and len(seen) == 2:
                raise KeyboardInterrupt
            return real(row, *args, **kw)

        def run():
            core.write_catalog(self.wd, [x, y])
            logs = []
            cli.run_steps(core.ns(), self.cfg, self.wd, ["analyse"], ta.VERSIONS,
                          lambda *a, at=None: logs.append(" ".join(map(str, a))))
            return logs
        with mock.patch.object(an, "analyse_series", analyse):
            with self.assertRaises(KeyboardInterrupt):
                run()
            self.assertIn("x__ch02_intensity.pdf", " ".join(self.table("index").file).replace("png", "pdf"))
            for _ in range(2):                                               # twice: no row is doubled
                logs = run()
                self.assertEqual(seen, ["x", "y", "y"], logs)
                t = self.table("index")
                self.assertEqual(sorted(t[t.kind == "intensity"].series), ["x", "x", "y", "y"])
                self.assertEqual([f for f in t.file if not os.path.exists(f) or "ch02" in f], [])
                with open(os.path.join(self.tmp, FOLDER, "analysis", "x__analysis.json"), encoding="utf8") as fh:
                    bar = {r["scale_bar_um"] for r in json.load(fh)["index"] if r["kind"] == "intensity"}
                self.assertEqual(set(t[(t.kind == "intensity") & (t.series == "x")].scale_bar_um), bar)

    def test_records_of_1_3_1_hold_no_rows(self):
        """Their rows in the table stay. Without any, the series is analysed again: its figures would be in no table."""
        row = self.image(2)
        self.step(row)
        path = os.path.join(self.tmp, FOLDER, "analysis", "x__analysis.json")
        with open(path, encoding="utf8") as fh:
            rec = json.load(fh)
        for k in ("index", "spectral_missing"):
            del rec[k]
        with open(path, "w", encoding="utf8") as fh:
            json.dump(rec, fh)
        n = len(self.table("index"))
        _, logs, _ = self.step(row)
        self.assertIn("ok 0, failed 0, already analysed 1", " ".join(logs))
        self.assertEqual(len(self.table("index")), n)
        self.table("index").iloc[:0].to_csv(os.path.join(self.wd, "reports", "analysis_index.csv"), index=False)
        _, logs, _ = self.step(row)
        self.assertIn("ok 1, failed 0, already analysed 0", " ".join(logs))
        self.assertTrue([x for x in logs if "the tables in reports/ do not hold its rows" in x], logs)
        self.assertEqual(len(self.table("index")), n)

    def test_a_figure_that_is_gone_is_made_again(self):
        row = self.image(2)
        self.step(row)
        lost = os.path.join(self.tmp, FOLDER, "analysis", "x__ch01_intensity.png")
        self.assertIn(lost, self.table("index").file.tolist())
        for gone in (lost, lost[:-4] + ".pdf", lost[:-4] + ".csv", lost[:-4] + ".json"):      # the combined PDF is made of the PDFs; known issue 333
            os.remove(gone)
            failed, _, pdfs = self.step(row, combine=True)
            self.assertEqual((failed["combine"], pdfs.status), (1, "not-verified"))
            self.assertIn(f"ANALYSIS_FILES_MISSING ({os.path.basename(gone)}), run the step analyse", pdfs.detail)
            _, logs, pdfs = self.step(row)
            self.assertIn("ok 1, failed 0, already analysed 0", " ".join(logs))
            self.assertTrue(os.path.exists(gone))
            self.assertIn("x__ch01_intensity.pdf", pdfs.inputs)

    def test_a_record_is_never_left_in_part(self):
        """`qa_full_run` ended in a traceback on a record that a stop had cut short."""
        class Stop:
            def __str__(self):
                raise KeyboardInterrupt
        path = os.path.join(self.tmp, "x__analysis.json")
        with self.assertRaises(KeyboardInterrupt):
            an.write_json(dict(status="ok", outputs=["y" * 100], rest=Stop()), path)
        self.assertEqual([f for f in os.listdir(self.tmp) if "x__" in f], [])

    def test_only_what_analyse_makes_is_a_product(self):
        """Every kind that the steps write, read from their source; a file that somebody named flim_... is not one."""
        kinds = {"ch00_intensity", "ch12_intensity", "intensity_stats", "z_profile", "t_profile", "rgb_histogram",
                 "rgb_histogram_c1", "spectral_windows", "emission_profile"}
        with open(os.path.join(REPO, "lmproc", "flim.py"), encoding="utf8") as fh:
            calls = [n for n in ast.walk(ast.parse(fh.read())) if isinstance(n, ast.Call)
                     and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == "W"]
        for n in calls:                                                      # W = _Writer: csv(kind), figure(fig, kind)
            if n.func.attr in ("csv", "json", "figure"):
                k = n.args[1 if n.func.attr == "figure" else 0]
                kinds.add("flim_" + (k.value if isinstance(k, ast.Constant) else "".join(
                    v.value if isinstance(v, ast.Constant) else "ch3" for v in k.values)))      # {chl} is ch<n>
        self.assertGreater(len(kinds), 20)
        self.assertEqual([k for k in kinds if not cb.is_product(k)], [])
        images = ["x/FLIM Compressed", "x/FLIM_1", "x/" + "a long name " * 9, "x/" + "a long name " * 9, "x/\u03b1", "x/2.5% (b)"]                # of a series with several
        for stem in an.flim_stems("a", images):
            for k in sorted(k for k in kinds if k.startswith("flim_")):
                of_one = f"{stem}__{k}"[len("a__"):]
                self.assertTrue(cb.is_product(of_one), of_one)
                self.assertEqual(cb.group_of(of_one), cb.group_of(k))
                self.assertFalse(k == "flim_fits" and cb.is_product(f"{stem}__my_{k}"[len("a__"):]))
        for k in ("notes", "flim_notes", "flim_ch1", "flim_fit_ch1_my crop", "flim_summary_2", "flim_figure", "ch0"):
            self.assertFalse(cb.is_product(k), k)

    def test_an_ome_tiff_that_was_away_for_a_while(self):
        """The rows of its figures stay in analysis_index.csv, and the row that it is missing goes when it is back."""
        def tables():
            t = [pd.read_csv(os.path.join(self.wd, "reports", f"analysis_{n}.csv")) for n in ("index", "skipped")]
            return len(t[0]), t[1][t[1].kind == "all"].reason.tolist(), len(t[1][t[1].kind != "all"])
        row = self.image(2)
        self.step(row)
        n_index, gone, n_other = tables()
        self.assertEqual((n_index > 0, gone), (True, []))
        os.rename(row["out_tif"], row["out_tif"] + ".away")
        for _ in range(2):                                                   # twice: no row is doubled
            self.step(row)
            self.assertEqual(tables(), (n_index, ["conversion recorded as ok but the OME-TIFF is missing"], n_other))
        os.rename(row["out_tif"] + ".away", row["out_tif"])
        self.step(row)
        self.assertEqual(tables(), (n_index, [], n_other))
        session = os.path.join(self.tmp, FOLDER)                             # the same with the whole folder, records too
        os.rename(session, session + ".away")
        self.step(row)
        self.assertEqual(tables(), (n_index, ["not converted (no conversion.json)"], n_other))
        os.rename(session + ".away", session)
        self.step(row)
        self.assertEqual(tables(), (n_index, [], n_other))

    def test_a_figure_that_another_program_holds_makes_the_series_fail(self):
        """The new figures would lie beside one of the earlier image, and all of them would count as current."""
        self.step(self.image(3))
        row = self.image(2)
        real = cv.move_aside

        def held(path):
            if path.endswith("x__ch02_intensity.pdf"):
                raise PermissionError(13, "held open", path)
            return real(path)
        with mock.patch.object(cv, "move_aside", held):
            failed, logs, pdfs = self.step(row)
        self.assertEqual((failed["analyse"], pdfs.status), (1, "not-verified"), logs)
        t = pd.read_csv(os.path.join(self.wd, "reports", "analysis_skipped.csv"))
        self.assertIn("x__ch02_intensity.pdf", t[t.kind == "all"].reason.item())
        failed, logs, pdfs = self.step(row)                                  # closed: the next run makes them
        self.assertEqual((failed["analyse"], pdfs.status, "ch02" in pdfs.inputs), (0, "ok", False), logs)

    def test_an_error_leaves_no_ok_and_no_combined_pdf(self):
        self.step(self.image(3))
        combined = os.path.join(self.tmp, FOLDER, "analysis_ALL", "x__analysis_ALL.pdf")
        before = core.read_bytes(combined)
        row = self.image(2)
        real = an._intensity_figure

        def second_fails(row, st, c, *args):
            if c == 1:
                raise RuntimeError("the second figure failed")
            return real(row, st, c, *args)
        self.leftover("x__notes.pdf", "x__flim_notes.pdf")                   # the user's own
        with mock.patch.object(an, "_intensity_figure", second_fails):
            failed, logs, pdfs = self.step(row)
        self.assertEqual((failed["analyse"], pdfs.status), (1, "not-verified"), logs)
        self.assertIn("analysis status FAILED", pdfs.detail)
        self.assertFalse(os.path.exists(combined))                           # the earlier one: KNOWN_ISSUES 74
        self.assertEqual(core.read_bytes(cv.superseded_names(os.path.dirname(combined))["x__analysis_ALL.pdf"]), before)
        with open(os.path.join(self.tmp, FOLDER, "analysis", "x__analysis.json"), encoding="utf8") as fh:
            rec = json.load(fh)
        self.assertEqual((rec["status"], [os.path.basename(f) for f in rec["outputs"] if f.endswith(".pdf")]),
                         ("FAILED", ["x__ch00_intensity.pdf"]))
        failed, logs, pdfs = self.step(row)                                  # the next run analyses it again
        self.assertEqual((failed["analyse"], pdfs.status), (0, "ok"), logs)
        self.assertLessEqual({"x__notes.pdf", "x__flim_notes.pdf"}, set(self.figures("analysis")))

    def test_a_file_that_is_named_as_one_of_a_flim_image(self):
        """The files of a person stay, whatever their names are: only a flim_summary.json beside them says that a name before flim_ is that of a FLIM image."""
        row = self.image(2)
        self.step(row)
        folder = os.path.join(self.tmp, FOLDER, "analysis")
        self.leftover("x__old__flim_fit_ch1.pdf", "x__FLIM_1__flim_fit_ch1.pdf", "x__FLIM_1__flim_phasor_ch1.pdf", "x__FLIM_2__flim_fit_ch1.pdf")
        for name in ("x__FLIM_1__flim_summary.json", "x__FLIM_2__flim_summary.json", "x__SPCImage__flim_fits.csv"):
            open(os.path.join(folder, name), "w").close()
        moved, move = [], cv.move_aside
        with mock.patch.object(cv, "move_aside", side_effect=lambda path: moved.append(os.path.basename(path)) or move(path)):
            failed, logs, pdfs = self.step(row, force=True)
        self.assertEqual((failed["analyse"], pdfs.status, "x__old__flim_fit_ch1.pdf" in pdfs.inputs, "FLIM_" in pdfs.inputs), (0, "ok", True, False), logs)
        self.assertEqual(sorted(f for f in os.listdir(folder) if "flim" in f), ["x__SPCImage__flim_fits.csv", "x__old__flim_fit_ch1.pdf"])
        flim = [f for f in moved if "__flim_" in f]                          # the summaries last: a run that is stopped here leaves them beside the figures
        self.assertEqual((len(flim), flim[-2:]), (5, ["x__FLIM_1__flim_summary.json", "x__FLIM_2__flim_summary.json"]))
        there = os.path.join(self.tmp, "folder")
        os.makedirs(os.path.join(there, "analysis", "_superseded"))
        for name, text, alone in (("x__FLIM_1__flim_summary.json", '{"image_path": "x/FLIM_1"}', True), ("x__FLIM_1__flim_fits.csv", "", True),
                                  ("x__FLIM_1__flim_summary.json", '{"status": "begun", "flim_image": "x/FLIM_1"}', True),
                                  ("x__FLIM_1__flim_summary.json", '{"image_path": "x/FLIM_1", "base": "x"}', False),            # a copy that a person keeps under another name
                                  ("x__FLIM_1__flim_summary.json", '{"software": "SPCImage"}', False), ("x__FLIM_1__flim_summary.json", "", False),
                                  ("x__FLIM_1__flim_summary.json", '{"image_path": "x/FLIM_1", "base": "x__FLIM_1"}', True), ("_superseded/20261227T000000Z__x__FLIM_1__flim_fits.csv", "", False)):
            with open(os.path.join(there, "analysis", name), "w") as fh:
                fh.write(text)
            self.assertEqual(cv._holds_only(there, {"x"}), alone, (name, text))

    def test_figures_of_a_flim_image_that_stay_behind(self):
        """Those of an analysis that stopped before its end, and those that another program held open, are known as figures of a FLIM image in the next run, also when the
        series has no FLIM image of this name any more."""
        def analyse(lif, image, out_dir, stem, *args, **kwargs):             # in place of lmproc.flim.analyse_lif_flim: a figure, and the summary at the end
            figure = os.path.join(out_dir, stem + "__flim_fit_ch1.pdf")
            Image.new("L", (9, 9)).save(figure)
            if image in broken:
                raise RuntimeError("the disk is full")
            an.write_json(dict(image_path=image), os.path.join(out_dir, stem + "__flim_summary.json"))
            return [dict(file=figure)]

        def run(*images, move=cv.move_aside):
            with mock.patch.object(an, "flim_images_of", return_value=[f"x/{n}" for n in images]), \
                    mock.patch("lmproc.spectral.analyse_spectral", return_value=dict(index=[], skipped=[], missing=[])), \
                    mock.patch("lmproc.flim.analyse_lif_flim", side_effect=analyse), mock.patch.object(cv, "move_aside", side_effect=move):
                failed, logs, pdfs = self.step(dict(self.image(2), path="raw/x.lif"), force=True)
            flim = sorted(f[len("x__"):] for f in os.listdir(os.path.join(self.tmp, FOLDER, "analysis")) if "__flim_" in f)
            return failed["analyse"], flim, sorted(re.findall(r"x__(\w+)__flim_fit_ch1.pdf", str(pdfs.inputs)))

        def held(path):
            if path.endswith("x__B__flim_fit_ch1.pdf"):
                raise PermissionError(13, "held open", path)
            return move(path)
        move, broken = cv.move_aside, ["x/A"]
        of = lambda *images: [f"{n}__flim_{k}" for n in images for k in ("fit_ch1.pdf", "summary.json")]
        self.assertEqual(run("A", "B")[:2], (1, of("A", "B")))
        self.assertEqual(run("B", "C"), (0, of("B", "C"), ["B", "C"]))       # A has another name now
        self.assertEqual(run("C", "D", move=held)[:2], (1, of("B")))
        self.assertEqual(run("C", "D"), (0, of("C", "D"), ["C", "D"]))

    def test_figures_of_an_image_that_is_not_verified_are_moved_aside(self):
        self.step(self.image(2))
        self.assertTrue(self.figures("analysis") and self.figures("analysis_ALL"))
        self.step(self.image(2, status="FAILED_VERIFICATION"))
        self.assertEqual((self.figures("analysis"), self.figures("analysis_ALL")), ([], []))
        self.assertTrue(self.figures("analysis_ALL", "_superseded"))


class TestArchiveOf131(unittest.TestCase):
    """analyse and qa_full_run on what 1.3.1 left: its __analysis.json holds neither the rows of the tables nor the pixel
    size, and its analysis_index.csv can lack the folder of a series and hold the name 001 as 1."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = os.path.realpath(d.name)
        self.cfg = ta.base_cfg(self.tmp)
        self.index = os.path.join(self.cfg["work_dir"], "reports", "analysis_index.csv")

    def image(self, base, folder=FOLDER, um=0.25, um_z=None):
        """A series as `convert` leaves it; with um_z a stack of 4 planes."""
        row = ta.row_for(self.tmp, base, folder=folder, path=f"raw/{folder}/{base}.vsi",
                         chans=[dict(index=0, name="GFP", role="FL", colour="green")])
        z = {} if um_z is None else dict(PhysicalSizeZ=um_z)
        data = np.arange((4 if z else 1) * 32 * 48, dtype=np.uint16).reshape(-1, 1, 32, 48)
        ta.write_ome(row["out_tif"], data if z else data[0], "ZCYX" if z else "CYX", PhysicalSizeX=um, PhysicalSizeY=um, **z)
        os.makedirs(os.path.dirname(cv.record_path(row)), exist_ok=True)
        with open(cv.record_path(row), "w", encoding="utf8") as fh:
            json.dump(dict(status="ok", source=row["path"], source_series=0, plane_sha256=[folder + base],
                           channels=json.loads(row["channels"]),
                           physical_size_written={ax: dict(um=u, source="bioformats") for ax, u in zip("xyz", (um, um, um_z))}),
                      fh)
        return row

    def step(self, rows, **opts):
        """(the words of the last line of `analyse`, the rows of analysis_index.csv: text) after the step."""
        core.write_catalog(self.cfg["work_dir"], rows)
        logs = []
        self.failed = cli.run_steps(core.ns(**opts), self.cfg, self.cfg["work_dir"], ["analyse"], ta.VERSIONS,
                                    lambda *x, at=None: logs.append(" ".join(map(str, x))))
        self.assertEqual(self.failed["analyse"], 0, logs)
        said = next(x for x in logs if x.startswith("analyse: ok"))
        return said.split(";")[0], pd.read_csv(self.index, dtype=str, keep_default_na=False)

    def record(self, row):
        return os.path.join(self.tmp, row["out_folder"], "analysis", row["out_base"] + "__analysis.json")

    def as_131(self, rows, table=None):
        """The records and the table as 1.3.1 wrote them (its second run read the names as numbers)."""
        for row in rows:
            with open(self.record(row), encoding="utf8") as fh:
                rec = json.load(fh)
            for k in ("index", "spectral_missing"):
                rec.pop(k, None)
            for k in ("pixel_size_um", "channel_names"):
                rec["inputs"].pop(k, None)
            with open(self.record(row), "w", encoding="utf8") as fh:
                json.dump(rec, fh)
        t = pd.read_csv(self.index) if table is None else table
        t.drop(columns="out_folder").to_csv(self.index, index=False)

    def test_a_name_of_digits(self):
        rows = [self.image("001"), self.image("002")]
        _, first = self.step(rows)
        self.as_131(rows)
        self.assertEqual(sorted(set(pd.read_csv(self.index, dtype=str).series)), ["1", "2"])
        for _ in range(2):
            said, t = self.step(rows)
            self.assertEqual(said, "analyse: ok 0, failed 0, already analysed 2")
            self.assertEqual(sorted(zip(t.series, t.out_folder, t.file)), sorted(zip(first.series, first.out_folder, first.file)))

    def test_one_name_in_two_folders(self):
        """The file of a row tells which folder it is of: a new analysis of one keeps the rows of the other."""
        rows = [self.image("x", "2030_01_01_Ab_one"), self.image("x", "2030_01_02_Ab_two")]
        _, first = self.step(rows)
        self.as_131(rows)
        said, t = self.step(rows, match="Ab_one", force=True)
        self.assertEqual((said, len(t)), ("analyse: ok 1, failed 0, already analysed 0", len(first)))
        self.assertEqual(sorted(t.out_folder), sorted(first.out_folder))
        self.as_131(rows[1:], first[first.out_folder.str.endswith("one")])     # the rows of the second are not there
        said, t = self.step(rows)
        self.assertEqual((said, sorted(t.file)), ("analyse: ok 1, failed 0, already analysed 1", sorted(first.file)))

    def test_an_archive_that_was_moved(self):
        """The rows name the files where they are now, and `qa_full_run` finds them."""
        row = self.image("x")
        self.step([row])
        t = pd.read_csv(self.index)
        t["file"] = ["\\".join(("Q:", "old place", FOLDER, "analysis", os.path.basename(f))) for f in t.file]
        self.as_131([row], t)
        said, t = self.step([row])
        self.assertEqual(said, "analyse: ok 0, failed 0, already analysed 1")
        self.assertEqual([f for f in t.file if not os.path.isfile(f)], [])

    def test_another_pixel_size(self):
        """`convert --force` wrote another one: the side files of the figures hold the one that they show."""
        row = self.image("x")
        self.step([row])
        self.as_131([row])
        size = os.path.getsize(row["out_tif"])
        self.assertTrue(an.already_analysed(row, an.settings(self.cfg)))
        row = self.image("x", um=0.75)
        self.assertEqual(os.path.getsize(row["out_tif"]), size)                # nothing but the pixel size tells
        self.assertEqual(an.analysis_status(row, an.settings(self.cfg))[0], an.STATUS_OF_ANOTHER_CONVERSION)
        said, _ = self.step([row])
        self.assertEqual(said, "analyse: ok 1, failed 0, already analysed 0")

    def test_another_z_step(self):
        """It changes the axis of the profile, and no scale bar."""
        row = self.image("x", um_z=0.3)
        self.step([row])
        self.as_131([row])
        self.assertTrue(an.already_analysed(row, an.settings(self.cfg)))
        said, _ = self.step([self.image("x", um_z=0.5)])
        self.assertEqual(said, "analyse: ok 1, failed 0, already analysed 0")
        t = pd.read_csv(self.record(row).replace("__analysis.json", "__z_profile.csv"))
        self.assertEqual([round(v, 9) for v in t.z_um], [0.0, 0.5, 1.0, 1.5])

    def test_a_series_that_is_not_converted_any_more(self):
        """Its rows stay its own: they were given to the series of that name in the other folder, or of a name that reads
        as the same number."""
        one, two, digits, other = (self.image("001", "2030_01_01_Ab_one"), self.image("001", "2030_01_02_Ab_two"),
                                   self.image("1", "2030_01_01_Ab_one"), self.image("x"))
        _, first = self.step([one, two, digits, other])
        where = sorted(zip(first.series, first.file))
        self.as_131([one, two, digits, other], first)
        for row in (two, digits):
            row["action"] = "skip:excluded"
        for match in (None, "^x$"):
            said, t = self.step([one, two, digits, other], match_base=match)
            self.assertIn("ok 0, failed 0", said)
            self.assertEqual(sorted(zip(t.series, t.file)), where)
            for folder, file in zip(t.out_folder, t.file):
                self.assertIn(folder, file)

    def test_a_name_that_only_python_reads_as_a_number(self):
        rows = nm.SeriesOfRows({("f", "1_2"), ("f", "x")})
        self.assertEqual((rows("12", "f"), rows("1_2", "")), ({("f", "12")}, {("f", "1_2")}))

    def test_rows_without_a_file_and_a_folder(self):
        """png_skipped.csv and qa_combined_pdfs.csv of 1.3.1: a run for one of two folders with the name keeps the row, which
        can be that of the other."""
        rows = [self.image("x", "2030_01_01_Ab_one"), self.image("x", "2030_01_02_Ab_two")]
        for row in rows:
            row["out_png_dir"] = os.path.join(self.tmp, row["out_folder"], "png")
        wd = self.cfg["work_dir"]
        skipped, combined = os.path.join(wd, "png_skipped.csv"), os.path.join(wd, "reports", "qa_combined_pdfs.csv")
        self.step(rows)
        pd.DataFrame([dict(base="x", variant="merge_all", reason="old")]).to_csv(skipped, index=False)
        pd.DataFrame([dict(item="x", status="not-verified", detail="old", combined_pdf="")]).to_csv(combined, index=False)
        cfg = dict(self.cfg, render=dg.render_cfg()["render"])
        for opts, left in ((dict(match="Ab_one"), 1), ({}, 0)):
            cli.run_steps(core.ns(**opts), cfg, wd, ["render", "analyse"], ta.VERSIONS, lambda *x, at=None: None)
            for path, column in ((skipped, "reason"), (combined, "detail")):
                self.assertEqual(int((pd.read_csv(path)[column] == "old").sum()), left, path)

    def test_the_fields_that_are_missing_are_listed_once(self):
        """The rows of the figures are gone from their table, those of spectral_missing.csv are not."""
        row = self.image("x")
        self.step([row])
        path = os.path.join(os.path.dirname(self.index), "spectral_missing.csv")
        first = pd.read_csv(path)
        self.assertTrue(len(first))
        self.as_131([row], pd.read_csv(self.index).iloc[:0])
        said, _ = self.step([row])
        self.assertEqual(said, "analyse: ok 1, failed 0, already analysed 0")
        self.assertEqual(len(pd.read_csv(path)), len(first))

    def test_the_log_counts_the_rows_that_stay_and_names_what_was_left_out(self):
        rows = [self.image("x"), self.image("y")]
        logs = []

        def lines():
            logs.clear()
            core.write_catalog(self.cfg["work_dir"], rows)
            failed = cli.run_steps(core.ns(), self.cfg, self.cfg["work_dir"], ["analyse"], ta.VERSIONS,
                                   lambda *x, at=None: logs.append(" ".join(map(str, x))))
            self.assertEqual(failed["analyse"], 0, logs)
            return next(x for x in logs if x.startswith("analyse: ok")), [x for x in logs if "left out, because" in x]
        fields = lines()[0].split(", ")[-1].split(";")[0]
        path = os.path.join(self.cfg["work_dir"], "reports", "spectral_missing.csv")
        self.assertEqual(fields, f"{len(pd.read_csv(path))} missing spectral fields")
        self.assertNotEqual(fields, "0 missing spectral fields")
        self.as_131(rows)                                       # that table alone has their rows
        said, left_out = lines()
        self.assertIn("already analysed 2;", said)
        self.assertEqual((said.split(", ")[-1].split(";")[0], left_out), (fields, []))
        os.rename(os.path.join(self.tmp, FOLDER), os.path.join(self.tmp, "moved"))       # and no new catalogue
        said, left_out = lines()
        self.assertIn("ok 0, failed 0, already analysed 0;", said)
        self.assertEqual(len(left_out), 1)
        self.assertTrue(left_out[0].startswith("WARNING analyse: 2 series left out"), left_out)

    def test_rows_of_an_earlier_image(self):
        """`analyse` was stopped before it wrote the table: the record is that of the new image, the rows are not."""
        self.step([self.image("x")])
        old = pd.read_csv(self.index)
        row = self.image("x", um=0.75)
        _, new = self.step([row])
        bars = new[new.kind == "intensity"].scale_bar_um.tolist()
        self.assertNotEqual([float(b) for b in bars], old[old.kind == "intensity"].scale_bar_um.tolist())
        self.as_131([row], old)
        said, t = self.step([row])
        self.assertEqual(said, "analyse: ok 1, failed 0, already analysed 0")
        self.assertEqual(t[t.kind == "intensity"].scale_bar_um.tolist(), bars)


class TestCombinedOfTwoFolders(unittest.TestCase):
    """Two folders with a series of one name, which is all digits; pandas read it as a number."""

    def test_cover_and_rows_are_those_of_the_folder(self):
        from pypdf import PdfReader
        with tempfile.TemporaryDirectory() as tmp:
            cfg = ta.base_cfg(tmp)
            wd, rows, labels = cfg["work_dir"], [], {}
            for folder, label in (("2030_01_01_Ab_one", "construct ONE"), ("2031_12_31_Ab_two", "construct TWO")):
                row = ta.row_for(tmp, "001", folder=folder, path=f"raw/{folder}.vsi",
                                 chans=[dict(index=0, name="GFP", role="FL", colour="green")])
                ta.write_ome(row["out_tif"], np.zeros((1, 32, 48), dtype=np.uint16) + 7, "CYX", PhysicalSizeX=0.25,
                             PhysicalSizeY=0.25)
                os.makedirs(os.path.dirname(cv.record_path(row)))
                with open(cv.record_path(row), "w", encoding="utf8") as fh:
                    json.dump(dict(status="ok", source=row["path"], source_series=0, plane_sha256=[folder],
                                   physical_size_written={ax: dict(um=0.25, source="bioformats") for ax in "xy"}), fh)
                row.update(construct=label, acq_local_date=folder[:10].replace("_", "-"), ext=".vsi")
                rows.append(row)
                labels[folder] = [label, row["acq_local_date"], "not determined (Evident/Olympus .vsi)", "0.25 um/px"]
            os.makedirs(os.path.join(wd, "reports"))                    # the table of the run before, of other images
            pd.DataFrame([dict(out_folder=f, image="001", construct="EARLIER", acquisition_date="1999-09-09",
                               instrument="EARLIER", pixel_size_um=9.0) for f in labels]).to_csv(
                os.path.join(wd, "reports", "worked_up_images.csv"), index=False)
            core.write_catalog(wd, rows)
            qa = os.path.join(wd, "reports", "qa_combined_pdfs.csv")
            for opts in ({}, {}, dict(match="one", force=True)):
                failed = cli.run_steps(core.ns(**opts), cfg, wd, ["analyse"], ta.VERSIONS, lambda *x, at=None: None)
                self.assertEqual((failed["analyse"], failed["combine"]), (0, 0))
                t = pd.read_csv(qa, dtype=str)
                self.assertEqual(sorted(zip(t.out_folder, t["item"])), [(f, "001") for f in labels], opts)
            for folder, words in labels.items():
                text = PdfReader(os.path.join(tmp, folder, "analysis_ALL", "001__analysis_ALL.pdf")).pages[0].extract_text()
                for w in words:
                    self.assertIn(w, text)
                self.assertNotIn("EARLIER", text)


if __name__ == "__main__":
    unittest.main()
