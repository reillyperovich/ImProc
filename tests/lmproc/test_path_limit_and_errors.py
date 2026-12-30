# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Output paths at the limit of Windows, and what a conversion leaves that ends with an error (KNOWN_ISSUES 72 to 74).

What is tested:
  - improc.provenance.long_path: which path gets the prefix \\\\?\\ , also on a network folder; temporary names;
  - convert, render, analyse and report, twice (--force), for a series whose longest output path has the 250 characters
    that the catalogue lets through, with the limit of Windows (259 characters, 247 for a new folder) in force: no step
    opens a longer name without the prefix, no temporary file stays, every PNG and PDF holds its embedded record (and the
    run manifest says so), and `python -m improc verify` finds everything, also the files with longer names in
    _superseded/ and those of an output folder that was copied to a longer place;
  - the copies of the tables of an earlier run in a deep work_dir;
  - the length that the catalogue checks counts the folder of analysis.output_root, and its advice names the folder that
    is too long;
  - a conversion that ends with an error, a source file that cannot be opened and a worker process that stops give a series
    with the status FAILED_NOT_CONVERTED and the error, never NOT_RUN; no OME-TIFF stays under its name without a record,
    and none without a record is rendered; an earlier good output stays, with its record; the tables name the error of the
    last run, and that of the series when a worker process stops after it;
  - Ctrl+C: nothing is recorded as failed, the exit code is 130 and run.log says that the run was stopped;
  - an analysis that fails moves the combined PDF of an earlier run aside, or says that it could not; the numbers of
    PNGs and of scale bars agree when a PNG could not be written; qa_full_run finds the scale bars of an archive that
    was moved; the last line of a run in run.log.
No Java and no microscope file: the stand-ins of test_convert_jobs. The limit of Windows is put on the functions of
Python that open, move or make a file, on every platform.

    python -m unittest discover -s tests/lmproc -p test_path_limit_and_errors.py -v      (repository root, env lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import builtins
import contextlib
import errno
import genericpath
import io
import json
import ntpath
import os
import pathlib
import shutil
import sys
import types
import unittest
from unittest import mock

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)
sys.path.insert(0, HERE)
from improc import cli as improc_cli  # noqa: E402
from improc import provenance as pv  # noqa: E402
from lmproc import analysis as an  # noqa: E402
from lmproc import catalog as cat  # noqa: E402
from lmproc import cli  # noqa: E402
from lmproc import convert as cv  # noqa: E402
from lmproc import jobs  # noqa: E402
from lmproc import naming as nm  # noqa: E402
from lmproc import report  # noqa: E402
from lmproc.tools import qa_full_run as qa  # noqa: E402
import test_convert_jobs as tj  # noqa: E402
import test_core_failure_reporting as core  # noqa: E402
import test_names_and_leftovers as nl  # noqa: E402

PREFIX = "\\\\?\\"
FILE, FOLDER = 259, 247                           # the longest name that Windows opens, and that of a folder it makes


@contextlib.contextmanager
def limit_of_windows():
    """A path that is too long for Windows without the prefix is refused as Windows does it (WinError 206 and 3 are a
    FileNotFoundError), on every platform. The prefix is taken off before another system gets the path."""
    def checked(path, limit=FILE):
        if isinstance(path, (int, bytes)) or path is None:
            return path
        p = os.fspath(path)
        if p.startswith(PREFIX):
            return p if os.name == "nt" else p[len(PREFIX):]
        if len(os.path.join(cwd, p)) > limit:
            raise FileNotFoundError(errno.ENOENT, "No such file or directory", p)
        return path
    cwd, ctx = os.getcwd(), contextlib.ExitStack()

    def limited(module, name, n_paths=1, limit=FILE):
        real = getattr(module, name)

        def call(*a, **k):
            return real(*(checked(x, limit) for x in a[:n_paths]), *a[n_paths:], **k)
        ctx.enter_context(mock.patch.object(module, name, call))

    def answers(name):
        real = getattr(os.path, name)

        def call(path):
            try:
                return real(checked(path))
            except FileNotFoundError:
                return False
        ctx.enter_context(mock.patch.object(os.path, name, call))
    with ctx:
        ctx.enter_context(mock.patch.object(pv, "WINDOWS", True))
        for name in ("stat", "lstat", "remove", "unlink", "listdir", "scandir", "utime", "open", "chmod", "listxattr", "chflags"):
            if hasattr(os, name):                 # listxattr: Linux; chflags: macOS (shutil.copy2)
                limited(os, name)
        limited(os, "mkdir", limit=FOLDER)
        limited(os, "replace", 2)
        limited(os, "rename", 2)
        limited(io, "open")
        limited(builtins, "open")
        if os.path.exists is not genericpath.exists:     # from Python 3.12 these ask Windows itself, and no longer os.stat
            for name in ("exists", "isfile", "isdir", "islink"):
                answers(name)
        yield


class TestLongPath(unittest.TestCase):
    def test_which_path_gets_the_prefix(self):
        with mock.patch.object(pv, "WINDOWS", True), mock.patch.object(os.path, "abspath", ntpath.abspath):
            for n in (100, 239):
                path = "C:" + "\\" + "a" * (n - 3)
                self.assertEqual(pv.long_path(path), path)
            for n in (240, 400):
                path = "C:" + "\\" + "a" * (n - 3)
                self.assertEqual(pv.long_path(path), PREFIX + path)
                self.assertEqual(pv.long_path(PREFIX + path), PREFIX + path)          # once
                self.assertEqual(nm.lp(path), PREFIX + path)
            share = "\\\\server\\share\\" + "a" * 240
            self.assertEqual(pv.long_path(share), PREFIX + "UNC\\server\\share\\" + "a" * 240)
            self.assertEqual(pv._plain(pv.long_path(share)), (share,))               # as a manifest names it
        with mock.patch.object(pv, "WINDOWS", False):
            self.assertEqual(pv.long_path("/" + "a" * 400), "/" + "a" * 400)

    def test_a_temporary_name_does_not_grow_with_the_name_of_the_output(self):
        with mock.patch.object(pv, "WINDOWS", False):
            short, long = (pv.temporary_name(os.path.join("d", "a" * n)) for n in (1, 200))
        self.assertEqual((os.path.dirname(short), len(short)), ("d", len(long)))
        self.assertNotEqual(short, long)
        self.assertTrue(pv._skipped(("d", os.path.basename(short))))                 # not listed in a manifest


class Case(nl.Case):
    """`convert` with the stand-in reader and the steps after it, `report` included."""

    def rows(self, root):
        out = super().rows(root)
        for r in out:
            r.update(ext=".vsi", series_class="raw", root="src", session="s", naming_status="CONFIRMED", construct_window="",
                     physical_size_x_um=0.5, physical_size_z_um=float("nan"), acq_local_date="2030-01-01",
                     date_source="metadata", date_status="ok", pixel_type="uint16")
        return out

    def steps(self, root, rows, steps, **opts):
        wd = os.path.join(root, "_pipeline")
        os.makedirs(wd, exist_ok=True)
        files = {r["path"]: dict(path=r["path"], file_class="raw", bytes=1, payload_bytes=1, reason="", converted_copy="")
                 for r in rows}
        pd.DataFrame(list(files.values())).to_csv(os.path.join(wd, "catalog_files.csv"), index=False)
        return super().steps(root, rows, steps, **opts)


class TestAtTheLimit(Case):
    """A series whose longest output path is as long as the catalogue lets through."""

    FILES = (("a.vsi", 1),)

    def rows(self, root):
        """The output folder gets the length that makes the longest path exactly nm.MAX_OUTPUT_PATH characters."""
        channel = dict(index=0, name="n" * 30, role="FL", colour="magenta")
        row = dict(super().rows(root)[0], out_base="b" * self.base, channels=json.dumps([channel, dict(channel, index=1)]))
        row["out_folder"] = "F" * (nm.MAX_OUTPUT_PATH - cat.longest_output(types.SimpleNamespace(**dict(row, out_folder="")),
                                                                         root) - 1)
        session = os.path.join(root, row["out_folder"])
        row.update(out_tif=os.path.join(session, "tif", row["out_base"] + ".ome.tif"), out_png_dir=os.path.join(session, "png"))
        self.assertEqual(cat.longest_output(types.SimpleNamespace(**row), root), nm.MAX_OUTPUT_PATH)
        return [row]

    def test_every_step_twice(self):
        for self.base in (60, 3):                                    # a long name, and a short one in a deep folder
            with self.subTest(base=self.base), limit_of_windows():
                name = f"o{self.base}"
                self.addCleanup(shutil.rmtree, (PREFIX if os.name == "nt" else "") + os.path.join(self.tmp, name), True)
                for force in (False, True):
                    root = os.path.join(self.tmp, name)
                    before = pv.snapshot_roots([root])
                    failed, logs, root = self.run_convert(name, 1, force=force)
                    self.assertEqual(failed["convert"], 0, logs)
                    failed, more = self.steps(root, self.rows(root), ["render", "analyse", "report"], force=force)
                    self.assertEqual({k: v for k, v in failed.items() if v}, {}, more)
                    self.assertEqual(pv.write_run_manifests([root], before, "lmproc", "test").failed, [])
                row = self.rows(root)[0]
                self.assertEqual(self.statuses([row]), {row["out_base"]: "ok"})
                said = io.StringIO()
                with contextlib.redirect_stdout(said):
                    self.assertEqual(improc_cli.main(["verify", root]), 0, said.getvalue())
            files = [os.path.join(d, f) for d, _, names in os.walk(root) for f in names]
            self.assertEqual([f for f in files if f.endswith(".tmp")], [])
            now = [f for f in files if "_superseded" not in f]
            pngs, pdfs = ([f for f in now if f.endswith(e)] for e in (".png", ".pdf"))
            self.assertTrue(pngs and pdfs)
            for f in pngs:
                self.assertIsNotNone(pv.read_png(f), f)
            for f in pdfs:
                self.assertIsNotNone(pv.read_pdf(f), f)
            self.assertGreaterEqual(max(map(len, pngs)), 240)
            entries = pv.manifest_entries(os.path.join(root, pv.MANIFEST_NAME))[1]
            said = {e["path"]: e.get("embedded") for e in entries if e["path"].endswith((".png", ".pdf"))}
            self.assertEqual(len(said), len(pngs) + len(pdfs))
            self.assertEqual({k: v for k, v in said.items() if "embedded" not in str(v)}, {})
            self.files_of_the_first_run(root)

    def files_of_the_first_run(self, root):
        """They have the longer names of _superseded/ now, and `verify` finds them there."""
        (manifest,) = (f for f in os.listdir(os.path.join(root, "_superseded")) if f.endswith(pv.MANIFEST_NAME))
        with open(os.path.join(root, "_superseded", manifest), encoding="utf8") as fh:
            entries = [e for e in json.load(fh)["files"] if "/png/" in e["path"]]
        self.assertTrue(entries)
        with limit_of_windows():
            for e in entries:
                place, to = os.path.join(root, *e["path"].split("/")), improc_cli.moved_aside(pathlib.Path(root), e)
                self.assertIsNotNone(to, e["path"])
                self.assertGreater(len(str(to)), len(place))
                self.assertEqual(pv._copy_in(os.path.join(os.path.dirname(place), "_superseded"), os.path.basename(place), e, {}),
                                 str(to))
        self.assertGreater(max(len(e["path"]) for e in entries) + len(root) + len("/_superseded/20300101T000000Z__"), FILE)

    def test_the_simulated_limit_refuses_what_windows_refuses(self):
        long = os.path.join(self.tmp, "x" * (FILE + 1 - len(self.tmp) - 1))
        with limit_of_windows():
            with self.assertRaises(FileNotFoundError):
                open(long, "w")
            self.assertFalse(os.path.exists(self.tmp + os.sep + "y" * 300))

    def test_the_folder_of_the_figures_counts(self):
        row = types.SimpleNamespace(out_folder="F", out_base="b", file_class="raw", size_t=1,
                                    channels=json.dumps([dict(index=0, name="GFP", role="FL", colour="green")]))
        length = lambda *p: len(os.path.join(*p))                                                          # noqa: E731
        self.assertEqual(cat.longest_output(row, "R", figures_root="R" * 9),
                         length("R" * 9, "F", "analysis", "b__flim_lasx_components_ch00.json"))
        self.assertEqual(cat.longest_output(row, "R", combined_dir="c" * 60), length("R", "F", "c" * 60, "b__analysis_ALL.pdf"))
        case = core.TestOutputPathTooLong()
        case.setUp()
        self.addCleanup(shutil.rmtree, case.tmp)
        self.assertEqual(set(case.names(case.short_root).action), {"convert"})
        case.cfg["analysis"] = {"output_root": case.short_root + os.sep + "f" * 200}
        with self.assertRaises(nm.OutputPathTooLong) as cm:
            case.names(case.short_root)
        said = str(cm.exception)
        self.assertIn(f"an analysis.output_root of {len(case.short_root) + 201} characters. Shorten analysis.output_root by", said)
        self.assertNotIn("with an output_root", said)

    def test_the_advice_names_the_folder_that_is_too_long(self):
        """It can be the shorter one, because the names below the two folders have different lengths."""
        row = dict(out_folder="F", out_base="b", file_class="raw", size_t=1,
                   channels=json.dumps([dict(index=0, name="GFP", role="FL", colour="green")]))
        held = pd.DataFrame([row, dict(row, out_base="b2")])
        at = lambda n: os.path.join(self.tmp, "x" * (n - len(self.tmp) - 1))                             # noqa: E731
        places = dict(out_root=at(212), figures_root=at(210), merges=(), combined_dir="analysis_ALL")
        below = cat.longest_outputs(types.SimpleNamespace(**dict(row, out_base="b2")), **places)
        self.assertLess(below[0], nm.MAX_OUTPUT_PATH)
        self.assertGreater(below[1], nm.MAX_OUTPUT_PATH)
        said = cat.how_to_shorten(held, places)
        n = below[1] - nm.MAX_OUTPUT_PATH
        self.assertIn(f"the longest is {below[1]} characters, with an analysis.output_root of 210 characters. Shorten "
                      f"analysis.output_root by at least {n} characters, or", said)
        cut = dict(places, figures_root=at(210 - n))
        self.assertLessEqual(max(cat.longest_outputs(types.SimpleNamespace(**dict(row, out_base="b2")), **cut)), nm.MAX_OUTPUT_PATH)
        said = cat.how_to_shorten(held, dict(places, out_root=at(230)))
        self.assertIn("Shorten output_root by at least", said)
        self.assertIn(f"and analysis.output_root by at least {n} characters", said)
        self.assertIn("run the catalog step again", cat.how_to_shorten(held, dict(places, figures_root=None)))
        said = cat.how_to_shorten(held, dict(places, out_root=at(230), figures_root=at(230)))      # one folder, two keys
        self.assertIn("Shorten output_root by at least", said)
        self.assertIn(f"and analysis.output_root by at least {n + 20} characters", said)

    def deep(self, n):
        """A folder below the test folder whose path has n characters; removed with the prefix that Windows needs."""
        root = os.path.join(self.tmp, "d" * (n - len(self.tmp) - 1))
        self.addCleanup(shutil.rmtree, (PREFIX if os.name == "nt" else "") + root, True)
        return root

    def test_the_tables_of_an_earlier_run_in_a_deep_work_dir(self):
        """Their copies in _superseded/<UTC>/reports/ are up to 75 characters longer than work_dir."""
        wd, table = self.deep(200), "worked_up_images_not_ok.csv"
        with limit_of_windows():
            os.makedirs(os.path.join(wd, "reports"))
            with open(os.path.join(wd, "reports", table), "w", encoding="utf8") as fh:
                fh.write("a table")
            cli.archive_previous_tables(wd)
            (stamp,) = os.listdir(os.path.join(wd, "_superseded"))
            copy = os.path.join(wd, "_superseded", stamp, "reports", table)
            self.assertGreater(len(copy), FILE - 10)
            with open(nm.lp(copy), encoding="utf8") as fh:
                self.assertEqual(fh.read(), "a table")

    def test_verify_after_a_copy_to_a_longer_place(self):
        short, deep = os.path.join(self.tmp, "short"), self.deep(230)
        for d in ("meta", os.path.join("_superseded", "20300101T000000Z", "reports")):
            os.makedirs(os.path.join(short, d))
        before = pv.snapshot_roots([short])
        name = os.path.join("meta", "n" * 40 + ".json")
        for f in (name, "reports.csv"):
            with open(os.path.join(short, f), "w", encoding="utf8") as fh:
                fh.write(f)
        pv.start_run(None)
        self.assertEqual(pv.write_run_manifests([short], before, "lmproc", "test").failed, [])
        shutil.copy2(os.path.join(short, pv.MANIFEST_NAME), os.path.join(short, "_superseded", "20300101T000000Z"))
        shutil.copytree(short, (PREFIX if os.name == "nt" else "") + deep)
        self.assertGreater(len(os.path.join(deep, name)), FILE)
        with limit_of_windows():
            self.assertFalse(os.path.exists(os.path.join(deep, name)))
            got = {e["path"]: e["status"] for e in pv.check_manifest(os.path.join(deep, pv.MANIFEST_NAME))}
            self.assertEqual(got, {name.replace(os.sep, "/"): "same", "reports.csv": "same"})
            self.assertEqual(len(pv.manifests_below(deep)), 2)                   # the path of one is longer than the limit
            for more in (), ("--include-superseded",):
                with contextlib.redirect_stdout(io.StringIO()) as said:
                    self.assertEqual(improc_cli.main(["verify", deep, *more]), 0, said.getvalue())
            earlier = os.path.join(deep, "_superseded", "20300101T000000Z", pv.MANIFEST_NAME)
            self.assertGreater(len(earlier), FILE)
            for target in earlier, os.path.join(deep, "_superseded", "20300101T000000Z", "reports"):
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as said:
                    improc_cli.main(["verify", target])
                self.assertNotIn("does not exist", said.getvalue())
            with open(nm.lp(os.path.join(deep, name)), "a", encoding="utf8") as fh:
                fh.write("!")
            self.assertEqual(pv.check_manifest(os.path.join(deep, pv.MANIFEST_NAME))[0]["status"], "changed")


class TestConversionThatEndsWithAnError(Case):
    """The tables say FAILED_NOT_CONVERTED with the error; nothing without a record passes for an output."""

    def failing(self, name, n_jobs=1, step=".original_metadata.json", **kw):
        """run_convert, where b_01 fails when the file `step` of its meta/ folder is written: the OME-TIFF has its name."""
        real = cv.write_json_atomic

        def write(path, obj, *finished, **dump_args):
            if path.endswith("b_01" + step):
                raise OSError(errno.ENOSPC, "No space left on device")
            return real(path, obj, *finished, **dump_args)
        with mock.patch.object(cv, "write_json_atomic", write):
            return self.run_convert(name, n_jobs, **kw)

    def record(self, root, base="b_01"):
        with open(cv.record_path([r for r in self.rows(root) if r["out_base"] == base][0]), encoding="utf8") as fh:
            return json.load(fh)

    def loaded(self, root, base="b_01"):
        return [r for r in report._load_reports(pd.DataFrame(self.rows(root))) if r["_row"]["out_base"] == base][0]

    def check_failed(self, root, *words):
        got = self.loaded(root)
        self.assertEqual(got["status"], cv.STATUS_FAILED_NOT_CONVERTED)
        for w in words:
            self.assertIn(w, got["reason"])
        self.assertNotIn("output", self.record(root))

    def test_an_error_after_the_ome_tiff_has_its_name(self):
        failed, logs, root = self.failing("o")
        self.assertEqual(failed["convert"], 1)
        self.assertEqual(len([x for x in logs if x.startswith("ERROR b_01: OSError(28")]), 1, logs)
        self.check_failed(root, "ended with an error", cv.STEP_RECORDS, "No space left")
        self.assertEqual(self.names(root, "tif"), ["a_01.ome.tif", "a_02.ome.tif"])
        moved = self.record(root)["output_moved_to"]
        self.assertTrue(os.path.isfile(moved))
        failed, logs = self.steps(root, self.rows(root), ["render", "analyse", "report"])
        self.assertEqual([f for f in self.names(root, "png") if f.startswith("b_01")], [])
        self.assertIn("render: 1 series NOT rendered because their conversion is not verified (png_skipped.csv)", logs)
        self.assertEqual(failed["report"], 1)
        said = json.loads([x for x in logs if x.startswith("summary:")][0].partition(" ")[2])
        self.assertEqual((said["series_failed"], said["series_not_run"]), (1, 0))
        t = pd.read_csv(os.path.join(root, "_pipeline", "reports", "conversion_log.csv")).set_index("image").loc["b_01"]
        self.assertEqual(t.status, cv.STATUS_FAILED_NOT_CONVERTED)
        self.assertIn("No space left", t.status_reason)
        failed, logs, _ = self.run_convert("o", 1)                               # the next run converts it
        self.assertEqual((failed["convert"], self.loaded(root)["status"]), (0, "ok"), logs)
        self.assertTrue([x for x in logs if x.startswith("convert: ok 1, failed 0, already done 2")], logs)

    def test_an_earlier_output_and_record_are_kept_aside(self):
        """--force: both were moved to _superseded/ before the new file took the name, as for every conversion."""
        self.run_convert("o", 1)
        _, _, root = self.failing("o", force=True)
        self.check_failed(root, "No space left")
        aside = [f.partition("__")[2] for f in self.names(root, "tif", "_superseded")]
        self.assertEqual(aside.count("b_01.ome.tif"), 2)

    def test_an_output_that_cannot_be_moved_keeps_its_record(self):
        """--force on Windows while another program holds the good OME-TIFF open: it is still the file of its record."""
        self.run_convert("o", 1)
        root = os.path.join(self.tmp, "o")
        before, real, good = self.record(root), cv.move_aside, self.rows(root)[-1]["out_tif"]

        def held(path):
            if path == good:
                raise PermissionError(13, "held open", path)
            return real(path)
        with mock.patch.object(cv, "move_aside", held):
            failed, logs, _ = self.run_convert("o", 1, force=True)
        self.assertEqual(failed["convert"], 1, logs)
        self.assertTrue([x for x in logs if x.startswith("ERROR b_01: PermissionError")], logs)
        self.assertEqual((self.record(root), self.loaded(root)["status"]), (before, "ok"))
        self.assertTrue(cv.already_done(self.rows(root)[-1]))

    def test_a_failed_check_is_not_forgotten_when_the_earlier_output_is_held(self):
        """--force: the source gives no good output now, so the earlier one does not stay "ok", whether the OME-TIFF is held
        or its record."""
        decoder, real = {"passed": False, "outcome": "MISMATCH plane 0", "decoder": "another"}, cv.move_aside
        for what in "the OME-TIFF", "the record":
            with self.subTest(what):
                _, _, root = self.run_convert(what[4:], 1)
                row = self.rows(root)[-1]
                in_use = row["out_tif"] if what == "the OME-TIFF" else cv.record_path(row)

                def held(path):
                    if path == in_use:
                        raise PermissionError(13, "held open", path)
                    return real(path)
                with mock.patch.object(cv, "move_aside", held), \
                        mock.patch.object(cv, "second_decoder_check", return_value=decoder):
                    failed, logs, _ = self.run_convert(what[4:], 1, force=True)
                self.assertEqual(failed["convert"], 3, logs)
                said = [x for x in logs if x.startswith("ERROR b_01")]
                self.assertTrue("second decoder" in said[0] and "PermissionError" in said[0], logs)
                if what == "the OME-TIFF":
                    self.check_failed(root, "second decoder", "PermissionError")
                self.assertNotEqual(self.loaded(root)["status"], "ok")
                self.assertTrue(os.path.isfile(in_use))
                failed, logs, _ = self.run_convert(what[4:], 1)                  # the next run checks it again
                self.assertEqual((failed["convert"], self.loaded(root)["status"]), (0, "ok"), logs)
                self.assertTrue([x for x in logs if x.startswith("convert: ok 3")], logs)

    def table_reason(self, root):
        """status_reason of b_01 in conversion_log.csv."""
        self.steps(root, self.rows(root), ["report"])
        t = pd.read_csv(os.path.join(root, "_pipeline", "reports", "conversion_log.csv")).set_index("image").loc["b_01"]
        self.assertEqual(t.status, cv.STATUS_FAILED_NOT_CONVERTED)
        return t.status_reason

    def test_the_tables_name_the_error_of_the_last_run(self):
        _, _, root = self.failing("o")
        self.assertIn("No space left", self.table_reason(root))
        first = dict(self.record(root), failed_utc="2030-01-01T00:00:00+00:00")
        cv.write_json_atomic(cv.record_path(self.rows(root)[-1]), first)
        os.environ[tj.BAD] = "b.vsi"
        self.run_convert("o", 1)
        said, now = self.table_reason(root), self.record(root)
        self.assertIn("could not be opened", said)
        self.assertNotIn("No space left", said)
        self.assertEqual((now["output_moved_to"], now["step"]), (first["output_moved_to"], None))
        self.assertNotEqual(now["failed_utc"], first["failed_utc"])

    def test_why_an_output_was_not_accepted_stays_before_the_error(self):
        _, _, root = self.run_convert("o", 1)
        with open(self.rows(root)[-1]["out_tif"], "ab") as fh:
            fh.write(b"!")
        os.environ[tj.FAIL] = "b.vsi"
        for _ in range(2):                                                       # a second run does not pile them up
            self.run_convert("o", 1)
            said = self.table_reason(root)
            self.assertEqual([said.count(x) for x in ("is not the file that was verified", "a damaged plane")], [1, 1], said)
            self.assertLess(said.index("not the file"), said.index("a damaged plane"))

    def test_a_worker_process_that_stops_after_a_series_that_failed(self):
        os.environ[tj.FAIL] = os.environ[tj.END] = "a.vsi"
        failed, logs, root = self.run_convert("o", 2)
        self.assertEqual(failed["convert"], 2, logs)
        why = [self.loaded(root, b)["reason"] for b in ("a_01", "a_02")]
        self.assertIn("a damaged plane", why[0])
        self.assertNotIn("worker process", why[0] + self.record(root, "a_01")["error"])
        self.assertIn("the worker process stopped (exit code 3)", why[1])

    def test_a_worker_process_that_stops_on_an_output_that_was_not_accepted(self):
        """The record that this run has just written for it holds no error yet."""
        _, _, root = self.run_convert("o", 1)
        for row in self.rows(root)[:2]:
            with open(row["out_tif"], "ab") as fh:
                fh.write(b"!")
        os.environ[tj.END] = "a.vsi"
        self.run_convert("o", 2)
        got = self.loaded(root, "a_02")["reason"]
        self.assertIn("is not the file that was verified", got)
        self.assertIn("the worker process stopped (exit code 3)", got)

    def test_the_failed_file_of_1_3_0_is_moved_after_an_early_error_too(self):
        root = os.path.join(self.tmp, "o")
        row = self.rows(root)[-1]
        old = row["out_tif"].replace(".ome.tif", ".FAILED.ome.tif")
        with open(old, "wb") as fh:
            fh.write(b"of 1.3.0")
        core.write_record(row, status="FAILED_VERIFICATION", output=old, reason="1 of 2 planes differ", source=row["path"],
                          source_series=0)
        os.environ[tj.FAIL] = "b.vsi"
        self.run_convert("o", 1)
        self.assertEqual(self.record(root)["status"], "FAILED_VERIFICATION")     # it names the file
        os.environ.pop(tj.FAIL)
        self.assertEqual(self.run_convert("o", 1)[0]["convert"], 0)
        self.assertEqual(self.names(root, "tif"), ["a_01.ome.tif", "a_02.ome.tif", "b_01.ome.tif"])

    def test_ctrl_c_records_nothing_as_failed(self):
        """Java ends before Python does, so every file that is left fails in that moment."""
        for n_jobs in (1, 2):
            for order, file, done in (tj.STOP, "a.vsi", {"a_01"}), (tj.STOP_AT_OPEN, "b.vsi", {"a_01", "a_02"}):
                with self.subTest(jobs=n_jobs, order=order):
                    name = f"o{n_jobs}{order[-4:]}"
                    root = os.path.join(self.tmp, name)
                    os.environ[order] = file
                    if order == tj.STOP_AT_OPEN and n_jobs == 2:
                        os.environ[tj.SLOW] = file                                       # a.vsi is finished by then
                    with self.assertRaises(KeyboardInterrupt):
                        self.run_convert(name, n_jobs)
                    for v in tj.ORDERS:
                        os.environ.pop(v, None)
                    left = {k: v for k, v in self.statuses(self.rows(root)).items() if v != "ok"}
                    self.assertEqual(set(left.values()), {report.STATUS_NOT_RUN}, left)
                    if n_jobs == 1:
                        self.assertEqual({"a_01", "a_02", "b_01"} - set(left), done)
                    failed, logs, _ = self.run_convert(name, n_jobs)                     # the next run goes on
                    self.assertEqual(failed["convert"], 0, logs)
                    self.assertEqual(set(self.statuses(self.rows(root)).values()), {"ok"})

    def test_ctrl_c_during_the_check_of_the_written_file(self):
        """A check that cannot read the file does not pass; the file is not called wrong for it."""
        def check(*a, **k):
            tj._java_ended.append(True)
            return {"passed": False, "checks": {}, "error": "Java Virtual Machine is not running"}
        root, real = os.path.join(self.tmp, "o"), core.bioformats_replaced

        @contextlib.contextmanager
        def replaced():
            with real(), mock.patch.object(cv, "verify_with_bioformats", check):
                yield
        with mock.patch.object(core, "bioformats_replaced", replaced), self.assertRaises(KeyboardInterrupt):
            self.run_convert("o", 1)
        self.assertEqual(set(self.statuses(self.rows(root)).values()), {report.STATUS_NOT_RUN})
        self.assertEqual(self.names(root, "tif") + self.names(root, "tif", "_failed"), [])

    def test_an_error_before_leaves_a_good_output_as_it_is(self):
        self.run_convert("o", 1)
        root = os.path.join(self.tmp, "o")
        before = self.record(root)
        with mock.patch.object(cv, "single_image_metadata", side_effect=RuntimeError("the reader failed")), \
                mock.patch.object(tj.Src, "read_plane", side_effect=RuntimeError("the reader failed")):
            failed, logs, _ = self.run_convert("o", 1, force=True)
        self.assertEqual(failed["convert"], 3, logs)
        self.assertEqual(self.record(root), before)
        self.assertEqual(self.loaded(root)["status"], "ok")

    def test_an_error_takes_the_place_of_an_earlier_failure(self):
        root = os.path.join(self.tmp, "o")
        row = self.rows(root)[-1]
        core.write_record(row, status="FAILED_VERIFICATION", reason="1 of 2 planes differ", source=row["path"], source_series=0)
        self.failing("o")
        self.check_failed(root, "No space left")

    def test_a_source_file_that_cannot_be_opened(self):
        for n_jobs in (1, 2):
            with self.subTest(jobs=n_jobs):
                os.environ[tj.BAD] = "b.vsi"
                failed, logs, root = self.run_convert(f"o{n_jobs}", n_jobs)
                self.assertEqual(failed["convert"], 1, logs)
                self.check_failed(root, "the source file could not be opened", "this file cannot be opened")

    def test_the_disk_with_the_source_and_the_output_is_away(self):
        """A record that says ok stays: the OME-TIFF can come back."""
        _, _, root = self.run_convert("o", 1)
        row = self.rows(root)[-1]
        os.replace(row["out_tif"], row["out_tif"] + ".away")
        os.environ[tj.BAD] = "b.vsi"
        self.run_convert("o", 1)
        self.assertEqual(self.loaded(root)["status"], report.STATUS_OUTPUT_MISSING)
        os.replace(row["out_tif"] + ".away", row["out_tif"])
        self.assertTrue(cv.already_done(row))

    def test_a_worker_process_that_stops(self):
        os.environ[tj.END] = "a.vsi"                                             # at its second series
        failed, logs, root = self.run_convert("o", 2)
        self.assertEqual(failed["convert"], 1, logs)
        self.assertEqual(self.statuses(self.rows(root)),
                         {"a_01": "ok", "a_02": cv.STATUS_FAILED_NOT_CONVERTED, "b_01": "ok"})
        self.assertIn("the worker process stopped (exit code 3)", self.loaded(root, "a_02")["reason"])

    def test_a_worker_process_that_cannot_start(self):
        conn, sent = mock.Mock(), []
        root = os.path.join(self.tmp, "o")
        conn.recv.side_effect = [(0, "b.vsi", self.rows(root)[-1:]), None]
        conn.send.side_effect = sent.append
        with mock.patch("lmproc.bf.start_jvm", side_effect=RuntimeError("no Java")):
            jobs._worker(conn, {}, core.VERSIONS, False, {}, None)
        self.assertIn((0, "fail", 1), sent)
        self.check_failed(root, "the worker process could not start", "no Java")

    def test_a_record_that_cannot_be_written_is_said(self):
        with mock.patch.object(cv, "_write_no_output_record", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            failed, logs, root = self.failing("o")
        self.assertEqual(failed["convert"], 1)
        self.assertTrue([x for x in logs if x.startswith("ERROR b_01: conversion.json could not be written")], logs)
        got = self.loaded(root)
        self.assertEqual(got["status"], report.STATUS_NOT_RUN)
        failed, logs = self.steps(root, self.rows(root), ["render"])             # an OME-TIFF without a record
        self.assertIn("render: no PNG of b_01 (not converted: it has no conversion record)", logs)
        self.assertEqual([f for f in self.names(root, "png") if f.startswith("b_01")], [])

    def test_a_java_heap_that_ran_out_leaves_no_ome_tiff_either(self):
        root = os.path.join(self.tmp, "o")
        row = self.rows(root)[-1]
        with open(row["out_tif"], "wb") as fh:
            fh.write(b"of a conversion that did not end")
        self.assertEqual(cv.write_heap_failure_record(row, "why", "error", "step", "1g", 0, core.VERSIONS), "written")
        self.assertFalse(os.path.exists(row["out_tif"]))
        self.assertTrue(os.path.isfile(self.record(root)["output_moved_to"]))


class TestCombinedPdfOfAnEarlierRun(nl.TestEarlierFigures):
    """When the present figures cannot be made, the combined PDF of the earlier ones does not stay as a current one."""

    def failed_run(self, move=None):
        self.step(self.image(3))
        self.pdf = os.path.join(self.tmp, nl.FOLDER, "analysis_ALL", "x__analysis_ALL.pdf")
        self.assertTrue(os.path.isfile(self.pdf))
        with mock.patch.object(an, "_intensity_figure", side_effect=RuntimeError("the figure failed")):
            with mock.patch.object(cv, "move_aside", move) if move else contextlib.nullcontext():
                failed, logs, pdfs = self.step(self.image(2))
        self.assertEqual((failed["analyse"], pdfs.status), (1, "not-verified"), logs)
        return [x for x in logs if x.startswith("combine x: not-verified")][0]

    def test_it_is_moved_aside(self):
        line = self.failed_run()
        self.assertFalse(os.path.exists(self.pdf))
        self.assertIn("The combined PDF of an earlier run is now in _superseded/", line)

    def test_one_that_is_held_open_is_named(self):
        real = cv.move_aside

        def held(path):
            if path.endswith("__analysis_ALL.pdf"):
                raise PermissionError(13, "held open", path)
            return real(path)
        line = self.failed_run(held)
        self.assertTrue(os.path.exists(self.pdf))
        self.assertIn("do not use it: " + self.pdf, line)


for _name in [n for n in dir(TestCombinedPdfOfAnEarlierRun) if n.startswith("test_") and n not in vars(TestCombinedPdfOfAnEarlierRun)]:
    setattr(TestCombinedPdfOfAnEarlierRun, _name, None)              # those of the base class run in their own module


class TestWhatARunSays(Case):
    def test_png_and_scale_bar_numbers_agree_when_a_png_is_held(self):
        _, _, root = self.run_convert("o", 1)
        rows = [dict(r, channels=json.dumps(nl.TWO)) for r in self.rows(root)]
        self.steps(root, rows, ["render"])
        held, real = self.names(root, "png")[1], os.replace

        def replace(src, dst):
            if os.path.basename(str(src)) == held:
                raise PermissionError(13, "the file is in use")
            return real(src, dst)
        with mock.patch.object(os, "replace", replace):
            failed, logs = self.steps(root, rows, ["render"])
        self.assertEqual(failed["render"], 1)
        line = [x for x in logs if x.startswith("render: ") and "scale bar on" in x][0]
        n = int(line.split()[1])
        t = pd.concat(pd.read_csv(os.path.join(root, "_pipeline", f)) if os.path.getsize(os.path.join(root, "_pipeline", f)) > 2
                      else pd.DataFrame(columns=["png"]) for f in ("scale_bars.csv", "scale_bar_missing.csv"))
        self.assertEqual(n, len(t), line)
        self.assertNotIn(held, [os.path.basename(p) for p in t.png])             # it is of the run before
        self.assertLess(n, len(self.names(root, "png")) + 1)

    def test_qa_full_run_on_an_archive_that_was_moved(self):
        _, _, root = self.run_convert("o", 1)
        self.steps(root, self.rows(root), ["render", "analyse", "report"])
        there = os.path.join(self.tmp, "moved")
        os.replace(root, there)
        rows = self.rows(there)
        core.write_catalog(os.path.join(there, "_pipeline"), rows)               # the step catalog on the new place
        cfg = core.template_cfg(there)
        cfg.update(output_root=there, work_dir=os.path.join(there, "_pipeline"))
        with contextlib.redirect_stdout(io.StringIO()):
            qa.main(["--config", core.write_cfg(there, cfg)])
        with open(os.path.join(there, "_pipeline", "reports", "qa_summary.json"), encoding="utf8") as fh:
            got = json.load(fh)
        self.assertGreater(got["png_files"], 0)
        reasons = {x["reason"] for x in got["png_without_bar"]}                  # these images have no pixel size, or a bar
        self.assertFalse([x for x in reasons if "NOT IN" in x], reasons)

    def test_the_last_line_of_a_run(self):
        for steps, code, last in ({"render": 0}, 0, "run ended: "), ({"render": 1}, 1, "exit code 1: "):
            cfg = core.write_cfg(self.tmp)
            self.assertEqual(core.run_main(["--config", cfg], steps_result=steps)[0], code)
            with open(os.path.join(cli.load_config(cfg, REPO)["work_dir"], "run.log"), encoding="utf8") as fh:
                line = fh.read().splitlines()[-1]
            self.assertTrue(line.partition("] ")[2].startswith(last), line)

    def last_line(self, start_jvm=None, steps_result=None, **patches):
        cfg = core.write_cfg(self.tmp)
        with contextlib.ExitStack() as ctx:
            for name, value in patches.items():
                ctx.enter_context(mock.patch.object(cli._prov, name, value))
            code = core.run_main(["--config", cfg], start_jvm, steps_result)[0]
        with open(os.path.join(cli.load_config(cfg, REPO)["work_dir"], "run.log"), encoding="utf8") as fh:
            return code, fh.read().splitlines()[-1].partition("] ")[2]

    def test_a_run_manifest_that_cannot_be_written(self):
        lost = pv.ManifestRun([], [("the folder", "OSError: held open")])
        self.assertEqual(self.last_line(write_run_manifests=lambda *a: lost),
                         (1, "exit code 1: 1 run manifest(s) not written: the folder: OSError: held open"))

    def test_a_run_that_was_stopped(self):
        """Also when the last step ended while Java was going away; no manifest calls the run a whole one."""
        manifests = mock.Mock(side_effect=AssertionError("no manifest"))
        with mock.patch("lmproc.bf.jvm_gone", return_value=True):
            code, line = self.last_line(write_run_manifests=manifests)
        stopped = (130, "run stopped (Ctrl+C or a signal to end): what was not finished is not recorded as failed")
        self.assertEqual((code, line), stopped)
        for how in (dict(steps_result=RuntimeError("JVM cannot be restarted")), dict(start_jvm=RuntimeError("no loci.common"))):
            with self.subTest(how), mock.patch("lmproc.bf.jvm_gone", return_value=True):
                self.assertEqual(self.last_line(write_run_manifests=manifests, **how), stopped)
        for how in dict(steps_result=KeyboardInterrupt()), dict(start_jvm=KeyboardInterrupt()):     # Python got it first
            with self.subTest(how):
                self.assertEqual(self.last_line(write_run_manifests=manifests, **how), stopped)

    def test_a_run_that_an_exception_stops(self):
        with self.assertRaises(PermissionError):
            self.last_line(steps_result=PermissionError(13, "scale_bars.csv is open"))
        with open(os.path.join(cli.load_config(core.write_cfg(self.tmp), REPO)["work_dir"], "run.log"), encoding="utf8") as fh:
            lines = fh.read().splitlines()
        self.assertIn("exit code 1: the run was stopped by an exception", lines[-1])
        self.assertIn("scale_bars.csv is open", lines[-2])

    def test_the_catalogue_of_a_run_that_was_stopped_is_not_written(self):
        """A file that cannot be opened because Java has ended is not unreadable."""
        from lmproc import bf
        self.assertFalse(bf.jvm_gone())                      # no JVM was started here, or it runs
        with mock.patch.object(bf, "_JVM_STARTED", True), mock.patch.dict(
                sys.modules, jpype=types.SimpleNamespace(isJVMStarted=lambda: False)):
            self.assertTrue(bf.jvm_gone())
            with self.assertRaises(KeyboardInterrupt):
                bf.stop_if_jvm_gone()
        wd = os.path.join(self.tmp, "_pipeline")
        os.makedirs(wd)
        cfg = core.template_cfg(self.tmp)
        cfg.update(work_dir=wd, sources=[os.path.join(self.tmp, "src")])
        for i in range(2):
            with mock.patch.object(cat, "probe_file", side_effect=RuntimeError("Java Virtual Machine is not running")), \
                    mock.patch.object(cat, "start_jvm"), mock.patch.object(bf, "jvm_gone", return_value=not i), \
                    contextlib.nullcontext() if i else self.assertRaises(KeyboardInterrupt):
                cat.build_catalog(cfg, lambda *x: None)
            self.assertEqual(os.path.isfile(os.path.join(wd, "catalog_files.csv")), bool(i))


if __name__ == "__main__":
    unittest.main()
