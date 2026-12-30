# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""convert, catalog and qa_full_run: a re-run that does not accept an output, and runs with nothing to read
(KNOWN_ISSUES 52 and 46).

What is tested:
  - an output with an "ok" record that a re-run does not accept (the output was changed, or the source file was
    replaced) is shown as not converted by its record at once: the file is in _superseded/, the record has the
    status FAILED_NOT_CONVERTED and no "output", and the NOT ACCEPTED AS DONE line names where the file is. A new
    conversion that fails (the source cannot be opened, the conversion raises) leaves that record with the error,
    with one job and with two; one that passes leaves the usual record;
  - an output whose record holds no SHA-256 (1.2.0 or earlier) stays in its place with its record when the source file
    cannot be opened, and is moved aside when it can;
  - a catalogue without one image series ends with one "catalog FAILED" line and exit code 1, with files of which
    none can be read and with no file at all, and the steps after it, `report` included, are not run;
  - qa_full_run before the analyse step, before any step, and on a catalogue without series ends with a
    NOT VERIFIED message and exit code 1, and writes no table.
No Java and no microscope file: the stand-ins of test_convert_jobs.

    python -m unittest discover -s tests/lmproc -p test_rerun_and_empty_runs.py -v   (repository root, env lmproc)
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

import pandas as pd
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)
sys.path.insert(0, HERE)
from improc import provenance as pv  # noqa: E402
from lmproc import catalog as cat  # noqa: E402
from lmproc import cli  # noqa: E402
from lmproc import convert as cv  # noqa: E402
from lmproc import jobs  # noqa: E402
from lmproc import report  # noqa: E402
import test_convert_jobs as tj  # noqa: E402
import test_core_failure_reporting as core  # noqa: E402
import test_everyday_fixes as ev  # noqa: E402



def write(path, data):
    with open(path, "wb") as fh:
        fh.write(data)


def later(path, seconds=5):
    """Give the file a later modification time (a file that is written again has one)."""
    st = os.stat(path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + seconds * 1_000_000_000))


HELD = "LMPROC_TEST_HELD_FILE"                    # names the file that held_reader() refuses to move


def held_reader():
    """tj.worker_setup(), and one file that cannot be moved, as on Windows while another program holds it open."""
    ctx, real, held = tj.worker_setup(), os.replace, os.path.normcase(os.environ[HELD])

    def replace(src, dst):
        if held in (os.path.normcase(src), os.path.normcase(dst)):
            raise PermissionError(13, "the file is in use")
        return real(src, dst)
    ctx.enter_context(mock.patch.object(os, "replace", replace))
    return ctx


class Case(tj.JobsCase):
    """The convert step on real files with the stand-in reader; `cfg` is added to the configuration."""

    def run_convert(self, name, n_jobs=1, rows=None, force=False, cfg=None, reader=tj.worker_setup):
        root = os.path.join(self.tmp, name)
        wd = os.path.join(root, "_pipeline")
        core.write_catalog(wd, self.rows(root) if rows is None else rows(root))
        logs = []

        def log(*x, at=None):
            logs.append(" ".join(str(i) for i in x))

        cfg = dict(core.CONVERT_CFG, output_root=root, **(cfg or {}))
        pv.start_run(None)
        with mock.patch.object(jobs, "worker_init", reader), reader():
            failed = cli.run_steps(core.ns(jobs=n_jobs, force=force), cfg, wd, ["convert"], core.VERSIONS, log)
        return failed, logs, root

    def src(self, name):
        return os.path.join(self.tmp, "src", name)

    def row(self, root, base):
        return [r for r in self.rows(root) if r["out_base"] == base][0]

    def record(self, root, base):
        with open(cv.record_path(self.row(root, base)), encoding="utf8") as fh:
            return json.load(fh)

    def superseded(self, root, base):
        d = os.path.join(os.path.dirname(self.row(root, base)["out_tif"]), "_superseded")
        return [os.path.join(d, f) for f in (os.listdir(d) if os.path.isdir(d) else [])
                if f.endswith(f"__{base}.ome.tif")]

    def summary(self, logs):
        return [x for x in logs if x.startswith("convert: ok ")][-1]


# ---------------------------------------------------------------------------------------------------------------
# ---------------------------------------------------------------------------------------------------------------
class TestNotAcceptedOutputIsNotShownAsConverted(Case):
    """An output with an "ok" record that a re-run does not accept: the record says so before the new conversion
    starts, so a conversion that fails leaves no table saying ok."""

    def change_output(self, root, base="b_01"):
        p = self.row(root, base)["out_tif"]
        data = bytearray(core.read_bytes(p))
        data[len(data) // 2] ^= 0x01
        write(p, bytes(data))
        return bytes(data)

    def statuses(self, root):
        series = pd.DataFrame(self.rows(root))
        return {r["_row"]["out_base"]: r["status"] for r in report._load_reports(series)}

    def check_failed(self, failed, logs, root, changed, error, why="not the file that was verified"):
        self.assertEqual(failed["convert"], 1, logs)
        row = self.row(root, "b_01")
        rec = self.record(root, "b_01")
        self.assertEqual(rec["status"], cv.STATUS_FAILED_NOT_CONVERTED)
        self.assertNotIn("output", rec)
        self.assertIn(why, rec["reason"])
        self.assertIn(error, rec["error"])
        self.assertFalse(os.path.exists(row["out_tif"]))
        self.assertFalse(cv.already_done(row))
        kept = self.superseded(root, "b_01")
        self.assertEqual([core.read_bytes(p) for p in kept], [changed])      # moved aside, not deleted
        self.assertEqual(os.path.normcase(rec["output_moved_to"]), os.path.normcase(kept[0]))
        said = [x for x in logs if "NOT ACCEPTED AS DONE" in x]
        self.assertEqual(len(said), 1, logs)
        self.assertIn(rec["output_moved_to"], said[0])                       # the line names where the file is
        st = self.statuses(root)                                             # what conversion_log.csv is made from
        self.assertEqual(st["b_01"], cv.STATUS_FAILED_NOT_CONVERTED)
        self.assertEqual([v for k, v in st.items() if k != "b_01"], ["ok"] * 5)

    def test_the_source_cannot_be_opened(self):
        for n_jobs in (1, 2):
            with self.subTest(jobs=n_jobs):
                name = f"o{n_jobs}"
                _, _, root = self.run_convert(name)
                good = core.read_bytes(self.row(root, "b_01")["out_tif"])
                changed = self.change_output(root)
                os.environ[tj.BAD] = "b.scn"
                failed, logs, root = self.run_convert(name, n_jobs)
                self.check_failed(failed, logs, root, changed, "could not be opened")
                del os.environ[tj.BAD]
                failed, logs, root = self.run_convert(name, n_jobs)         # the next run converts it
                self.assertEqual(failed["convert"], 0, logs)
                self.assertIn("ok 1", self.summary(logs))
                self.assertEqual(self.record(root, "b_01")["status"], "ok")
                self.assertEqual(core.read_bytes(self.row(root, "b_01")["out_tif"]), good)

    def test_an_output_without_a_sha256_stays_when_its_source_cannot_be_opened(self):
        """Nothing shows that it is wrong, and the source files may only be on another disk."""
        for n_jobs in (1, 2):
            with self.subTest(jobs=n_jobs):
                name = f"o{n_jobs}"
                _, _, root = self.run_convert(name)
                row = self.row(root, "b_01")
                good = core.read_bytes(row["out_tif"])
                old = {k: v for k, v in self.record(root, "b_01").items() if k != "output_sha256"}
                write(cv.record_path(row), json.dumps(old).encode())
                os.environ[tj.BAD] = "b.scn"
                failed, logs, root = self.run_convert(name, n_jobs)
                del os.environ[tj.BAD]
                self.assertEqual(failed["convert"], 1, logs)
                self.assertEqual(self.record(root, "b_01"), old)
                self.assertEqual(core.read_bytes(row["out_tif"]), good)
                self.assertEqual(self.superseded(root, "b_01"), [])
                said = [x for x in logs if "NOT ACCEPTED AS DONE" in x]
                self.assertEqual(len(said), 1, logs)
                self.assertIn(cv.RESUME_NO_HASH, said[0])
                self.assertIn("the present file stays as it is", said[0])
                with mock.patch.object(cv, "convert_series", side_effect=RuntimeError("the reader failed")):
                    failed, logs, root = self.run_convert(name)              # it can be opened, the conversion fails
                self.check_failed(failed, logs, root, good, "the reader failed", cv.RESUME_NO_HASH)

    def test_the_conversion_raises(self):
        _, _, root = self.run_convert("o")
        changed = self.change_output(root)
        with mock.patch.object(cv, "convert_series", side_effect=RuntimeError("the reader failed")):
            failed, logs, root = self.run_convert("o")
        self.check_failed(failed, logs, root, changed, "the reader failed")

    def test_an_output_that_another_program_holds_open(self):
        """Windows refuses to move it: it stays under its name, and the tables do not say ok, whether the conversion
        fails before it writes its file or when it puts the file in place."""
        for case, n_jobs in (("the reader failed", 1), ("in place", 1), ("in place", 2)):
            with self.subTest(case=case, jobs=n_jobs):
                name = f"{case[-6:]}{n_jobs}"
                _, _, root = self.run_convert(name)
                row = self.row(root, "b_01")
                changed = self.change_output(root)
                os.environ[HELD] = row["out_tif"]
                fails = mock.patch.object(cv, "convert_series", side_effect=RuntimeError(case))
                with fails if case != "in place" else contextlib.nullcontext():
                    failed, logs, root = self.run_convert(name, n_jobs, reader=held_reader)
                del os.environ[HELD]
                self.assertEqual(failed["convert"], 1, logs)
                self.assertEqual(core.read_bytes(row["out_tif"]), changed)
                self.assertFalse(cv.already_done(row))
                self.assertEqual(self.statuses(root)["b_01"], cv.STATUS_FAILED_NOT_CONVERTED)
                rec = self.record(root, "b_01")
                self.assertIsNone(rec.get("output_moved_to"))
                self.assertIn("PermissionError", rec["output_not_moved"])
                self.assertTrue(cv.was_not_moved(row))       # refuse_source: it does not stay when the source is refused
                self.assertIn("could not be moved aside", rec["reason"])
                self.assertIn(case if case != "in place" else "PermissionError", rec["error"])
                said = [x for x in logs if "NOT ACCEPTED AS DONE" in x]
                self.assertEqual(len(said), 1, logs)
                self.assertIn("could not be moved to _superseded/", said[0])
                failed, logs, root = self.run_convert(name)                 # the file is free again
                self.assertEqual(failed["convert"], 0, logs)
                self.assertEqual(self.record(root, "b_01")["status"], "ok")
                self.assertEqual([core.read_bytes(p) for p in self.superseded(root, "b_01")], [changed])

    def test_a_conversion_that_passes_leaves_the_usual_record(self):
        _, _, root = self.run_convert("o")
        before = self.record(root, "b_01")
        self.change_output(root)
        failed, logs, root = self.run_convert("o")
        self.assertEqual(failed["convert"], 0, logs)
        rec = self.record(root, "b_01")
        self.assertEqual(rec["status"], "ok")
        self.assertEqual(rec["output_sha256"], before["output_sha256"])
        self.assertEqual(sorted(rec), sorted(before))                       # no field of the failure record stays



    def test_a_replaced_source_whose_conversion_fails_is_not_shown_as_converted(self):
        _, _, root = self.run_convert("o")
        good = core.read_bytes(self.row(root, "b_01")["out_tif"])
        write(self.src("b.scn"), b"another acquisition " * 40)
        later(self.src("b.scn"))
        with mock.patch.object(cv, "convert_series", side_effect=RuntimeError("the reader failed")):
            failed, logs, root = self.run_convert("o")
        self.check_failed(failed, logs, root, good, "the reader failed", cv.RESUME_SOURCE_CHANGED)

    def test_an_output_name_given_to_another_series_whose_conversion_fails(self):
        """A new catalogue gives the name a_01 to another series, or to a series of another source file: the output
        under that name is not its image, whatever its record says."""
        def other_series(root):
            out = self.rows(root)
            [r for r in out if r["out_base"] == "a_01"][0]["series"] = 1
            return [r for r in out if r["out_base"] != "a_02"]

        def other_source(root):
            out = self.rows(root)
            [r for r in out if r["out_base"] == "a_01"][0]["path"] = self.src("n.scn")
            return out

        write(self.src("n.scn"), b"another file " * 40)
        for name, rows, others in (("s", other_series, 4), ("f", other_source, 5)):
            with self.subTest(case=rows.__name__):
                _, _, root = self.run_convert(name)
                good = core.read_bytes(self.row(root, "a_01")["out_tif"])
                with mock.patch.object(cv, "convert_series", side_effect=RuntimeError("the reader failed")):
                    failed, logs, root = self.run_convert(name, rows=rows)
                self.assertEqual(failed["convert"], 1, logs)
                rec = self.record(root, "a_01")
                self.assertEqual(rec["status"], cv.STATUS_FAILED_NOT_CONVERTED)
                self.assertIn(cv.RESUME_OTHER_SERIES, rec["reason"])
                self.assertIn("the reader failed", rec["error"])
                self.assertFalse(os.path.exists(self.row(root, "a_01")["out_tif"]))
                self.assertEqual([core.read_bytes(p) for p in self.superseded(root, "a_01")], [good])
                self.assertEqual(len([x for x in logs if "NOT ACCEPTED AS DONE" in x]), 1, logs)
                st = {r["_row"]["out_base"]: r["status"] for r in report._load_reports(pd.DataFrame(rows(root)))}
                self.assertEqual(st.pop("a_01"), cv.STATUS_FAILED_NOT_CONVERTED)
                self.assertEqual(list(st.values()), ["ok"] * others)
                failed, logs, root = self.run_convert(name, rows=rows)      # the next run converts it
                self.assertEqual(failed["convert"], 0, logs)
                self.assertEqual(self.record(root, "a_01")["status"], "ok")

    def test_a_record_of_another_series_that_is_not_ok_is_left_to_the_conversion(self):
        _, _, root = self.run_convert("o")
        row = self.row(root, "a_01")
        rec = dict(self.record(root, "a_01"), status="FAILED_VERIFICATION")
        write(cv.record_path(row), json.dumps(rec).encode())
        row["series"] = 1
        done, why = cv.resume_state(row, root)
        self.assertFalse(done)
        self.assertFalse(why.startswith(cv.RESUME_OTHER_SERIES), why)


class TestVerifyOfAFolderWithANotAcceptedOutput(Case):
    """`python -m improc verify` on the output folder, with the manifests that each run of the command line writes."""

    def run_as_the_command_line(self, name, **kw):
        root = os.path.join(self.tmp, name)
        roots = [os.path.join(root, "_pipeline"), root]
        before = pv.snapshot_roots(roots)
        failed, logs, root = self.run_convert(name, **kw)
        pv.write_run_manifests(roots, before, "lmproc", "convert")
        return failed, logs, root

    def verify(self, root):
        from improc import cli as icli
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = icli.main(["verify", root])
        return code, out.getvalue()

    def lines(self, text):
        return [ln.split()[0] + " " + ln.split()[2] for ln in text.splitlines()
                if ln.strip().startswith(("CHANGED", "MISSING"))]

    def test_verify_names_the_output_as_missing_until_a_conversion_passes(self):
        for case in ("the output was changed", "the source was replaced"):
            with self.subTest(case):
                name = case.split()[1]
                _, _, root = self.run_as_the_command_line(name)
                self.assertEqual(self.verify(root)[0], 0)
                if name == "output":
                    TestNotAcceptedOutputIsNotShownAsConverted.change_output(self, root)
                    code, text = self.verify(root)
                    self.assertEqual((code, self.lines(text)), (1, ["CHANGED 2030_01_01_Ab_test/tif/b_01.ome.tif"]), text)
                else:
                    write(self.src("b.scn"), b"another acquisition " * 40)
                    later(self.src("b.scn"))
                    self.assertEqual(self.verify(root)[0], 0)                # the source is not in the manifest
                with mock.patch.object(cv, "convert_series", side_effect=RuntimeError("the reader failed")):
                    failed, _, _ = self.run_as_the_command_line(name)
                self.assertEqual(failed["convert"], 1)
                self.assertEqual(self.record(root, "b_01")["status"], cv.STATUS_FAILED_NOT_CONVERTED)
                code, text = self.verify(root)
                self.assertEqual((code, self.lines(text)), (1, ["MISSING 2030_01_01_Ab_test/tif/b_01.ome.tif"]), text)
                self.assertIn("0 data file(s) changed, 1 missing", text)
                self.assertIn("DIFFERENCES FOUND", text)
                failed, _, _ = self.run_as_the_command_line(name)           # the next run converts it
                self.assertEqual(failed["convert"], 0)
                code, text = self.verify(root)
                self.assertEqual((code, self.lines(text)), (0, []), text)


# ---------------------------------------------------------------------------------------------------------------
class TestNothingToReadEndsWithAMessage(unittest.TestCase):
    """A catalogue without one image series, and qa_full_run before its tables are there: a message and exit
    code 1, no traceback."""

    def catalog(self, names):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        cfg = core.template_cfg(d.name)
        for p in (cfg["sources"][0], cfg["work_dir"], cfg["config_dir"]):
            os.makedirs(p, exist_ok=True)
        for n in names:
            write(os.path.join(cfg["sources"][0], n), b"not an image " * 50)
        logs = []
        with mock.patch.object(cat, "probe_file", side_effect=RuntimeError("cannot be read")), \
                mock.patch.object(cat, "start_jvm"):
            failed = cli.run_steps(core.ns(), cfg, cfg["work_dir"], ["catalog"], core.VERSIONS,
                                   lambda *a, **k: logs.append(" ".join(map(str, a))))
        return failed, logs, cfg

    def test_catalog_of_files_of_which_none_can_be_read(self):
        failed, logs, cfg = self.catalog(["a.vsi", "b.vsi"])
        self.assertEqual(failed["catalog_no_series"], 1)
        said = [x for x in logs if "no image series was found" in x]
        self.assertEqual(len(said), 1, logs)
        self.assertIn("None of the 2 file(s)", said[0])
        self.assertIn("catalog_files.csv", said[0])
        files = pd.read_csv(os.path.join(cfg["work_dir"], "catalog_files.csv"))
        self.assertEqual(len(files), 2)

    def test_catalog_of_a_source_without_a_file(self):
        failed, logs, cfg = self.catalog([])
        self.assertEqual(failed, {"catalog": 0, "catalog_no_series": 1})
        said = [x for x in logs if "no image series was found" in x]
        self.assertEqual(len(said), 1, logs)
        self.assertIn("No file was found", said[0])

    def test_the_steps_after_such_a_catalog_select_nothing(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        cfg = core.template_cfg(d.name)
        for p in (cfg["sources"][0], cfg["work_dir"], cfg["config_dir"]):
            os.makedirs(p, exist_ok=True)
        logs = []
        with mock.patch.object(cat, "start_jvm"), mock.patch("lmproc.bf.start_jvm"):
            for steps in (["catalog", "convert"], ["catalog", "convert", "render", "analyse", "report"], ["report"]):
                del logs[:]
                failed = cli.run_steps(core.ns(), cfg, cfg["work_dir"], steps, core.VERSIONS,
                                       lambda *a, **k: logs.append(" ".join(map(str, a))))
                self.assertEqual(failed.get("catalog_no_series"), 1 if "catalog" in steps else None)
                self.assertEqual(failed.get("nothing_selected"), 1)
                said = [x for x in logs if x.startswith("NOT VERIFIED")]
                self.assertEqual(said, ["NOT VERIFIED: the catalogue has no image series; step(s) "
                                        + ", ".join(x for x in steps if x != "catalog") + " not run"])

    def test_the_exit_code_is_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, _, _ = core.run_main(["--config", core.write_cfg(tmp), "--steps", "catalog"],
                                       steps_result={"catalog": 0, "catalog_no_series": 1})
        self.assertEqual(code, 1)

    def qa(self, present, catalog_series=None):
        from lmproc.tools import qa_full_run
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        out = os.path.join(d.name, "out")
        wd = os.path.join(out, "_pipeline")
        os.makedirs(os.path.join(wd, "reports"))
        if "catalog" in present:
            core.write_catalog(wd, [core.converted_row(out)])
        if "empty catalog" in present:
            write(os.path.join(wd, "catalog_series.csv"), b"")
        if catalog_series is not None:
            write(os.path.join(wd, "catalog_series.csv"), catalog_series)
        if "render" in present:
            pd.DataFrame(columns=["png", "bar_um"]).to_csv(os.path.join(wd, "scale_bars.csv"), index=False)
        if "render without a bar" in present:             # as the render step writes it when no PNG has a scale bar
            pd.DataFrame([]).to_csv(os.path.join(wd, "scale_bars.csv"), index=False)
        if "blank scale_bars.csv" in present:
            write(os.path.join(wd, "scale_bars.csv"), b"")
        if "analyse" in present:
            pd.DataFrame(columns=["series", "kind", "file"]).to_csv(
                os.path.join(wd, "reports", "analysis_index.csv"), index=False)
        cfg = os.path.join(d.name, "pipeline.yaml")
        with open(cfg, "w", encoding="utf8") as fh:
            yaml.safe_dump({"work_dir": wd, "output_root": out}, fh)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = qa_full_run.main(["--config", cfg])
        return code, err.getvalue(), wd

    def test_qa_full_run_before_the_analyse_step(self):
        code, err, wd = self.qa(("catalog", "render"))
        self.assertEqual(code, 1)
        self.assertIn("NOT VERIFIED", err)
        self.assertIn("analysis_index.csv", err)
        self.assertIn("'analyse'", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(os.listdir(os.path.join(wd, "reports")), [])        # no table of a run that was not checked

    def test_qa_full_run_before_any_step(self):
        code, err, _ = self.qa(())
        self.assertEqual(code, 1)
        for name in ("catalog_series.csv", "scale_bars.csv", "analysis_index.csv"):
            self.assertIn(name, err)

    def test_qa_full_run_on_a_catalogue_without_series(self):
        code, err, _ = self.qa(("empty catalog", "render", "analyse"))
        self.assertEqual(code, 1)
        self.assertIn("NOT VERIFIED", err)
        self.assertIn("holds no series", err)

    def test_qa_full_run_on_a_catalogue_written_without_series(self):
        """The table that the catalog step writes then: read here from a catalog step that found no file."""
        _, _, cfg = self.catalog([])
        with open(os.path.join(cfg["work_dir"], "catalog_series.csv"), "rb") as fh:
            written = fh.read()
        code, err, wd = self.qa(("render", "analyse"), catalog_series=written)
        self.assertEqual(code, 1)
        self.assertIn("NOT VERIFIED", err)
        self.assertIn("holds no series", err)
        self.assertEqual(os.listdir(os.path.join(wd, "reports")), ["analysis_index.csv"])

    def test_qa_full_run_names_every_step_that_is_needed(self):
        for present, steps in (((), "catalog,convert,render,analyse"), (("catalog",), "convert,render,analyse"),
                               (("catalog", "render"), "analyse"), (("render", "analyse"), "catalog,convert,render,analyse")):
            with self.subTest(present=present):
                code, err, _ = self.qa(present)
                self.assertEqual(code, 1)
                self.assertIn(f"--steps {steps}` first", err)

    def test_qa_full_run_with_a_scale_bar_table_without_a_row(self):
        """No PNG with a scale bar: the table has no column name, or is blank. The series are still checked."""
        for kind in ("render without a bar", "blank scale_bars.csv"):
            with self.subTest(kind):
                code, err, wd = self.qa(("catalog", kind, "analyse"))
                self.assertNotIn("Traceback", err)
                self.assertEqual(code, 1)                                    # the series is not analysed
                st = pd.read_csv(os.path.join(wd, "reports", "qa_series_status.csv"))
                self.assertEqual(list(st.series), ["img_01"])
                with open(os.path.join(wd, "reports", "qa_summary.json"), encoding="utf8") as fh:
                    self.assertEqual(json.load(fh)["png_files"], 0)


if __name__ == "__main__":
    unittest.main()
