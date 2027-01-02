# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""The tables that a run takes over from the run before: one that was changed or damaged is not used (KNOWN_ISSUES 78 and 79).

Tables such as display_ranges.csv keep the rows of the images that a run does not make again (--match, --limit), and are listed in
the manifest of that run. Up to 1.3.1 a value that was changed in the old table was so listed as right from then on, and a table
that was cut inside a quoted cell, or held one byte that is no text, ended every later run with an error.

What is tested (no Java and no microscope file: the stand-ins of test_convert_jobs)
  - each table of `convert`, `render` and `analyse`: a digit changed, or the table cut. The step with --match goes on, sets it
    aside with a WARNING, and `improc verify` finds no difference afterwards; the step without --match makes every row again;
  - the same table as a run left it keeps its rows, with no word;
  - a table that cannot be moved (Windows: open in another program) is not used in that run, a table of hashes included;
  - `report` goes on without a table that cannot be read;
  - content_hashes.csv that was set aside, when no file needs a hash any more, is not MISSING for ever;
  - run.log gets its line also when nobody reads the output any more; a file that is damaged while a run goes on is said, also
    one of another step (a PNG, a combined PDF, a table), and so is one when `render` ends with an error;
  - the rows of spectral_missing.csv of an archive that 1.3.1 made come back from the side files;
  - rows behind those that the last manifest lists in content_hashes.csv are dropped, and the others stay in use.

    python -m unittest discover -s tests/lmproc -p test_tables.py -v      (repository root, env lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)
sys.path.insert(0, HERE)
from improc import provenance as pv  # noqa: E402
from lmproc import analysis as an  # noqa: E402
from lmproc import catalog as cat  # noqa: E402
from lmproc import cli  # noqa: E402
from lmproc import convert as cv  # noqa: E402
from lmproc import dedupe as dd  # noqa: E402
from lmproc import tables  # noqa: E402
from lmproc.render import GROUP_SKIP_VARIANT  # noqa: E402
import test_core_failure_reporting as core  # noqa: E402
import test_names_and_leftovers as nl  # noqa: E402
import test_path_limit_and_errors as tp  # noqa: E402
import test_stopped_runs as ts  # noqa: E402

TABLES = {"convert": ["source_checks.csv"], "render": ["display_ranges.csv", "scale_bar_missing.csv", "png_skipped.csv"],
          "analyse": ["reports/analysis_index.csv", "reports/analysis_skipped.csv", "reports/spectral_missing.csv",
                      "reports/qa_combined_pdfs.csv"]}


def read(path):
    with open(path, "rb") as fh:
        return fh.read()


class TestDamagedTables(tp.Case):
    def rows(self, root):
        return [dict(r, channels=json.dumps(nl.TWO)) for r in super().rows(root)]

    def run_of(self, step, **opts):
        """A step as the command line runs it, with its manifests; returns the lines of the log."""
        roots = [os.path.join(self.root, "_pipeline"), self.root]
        with contextlib.redirect_stdout(io.StringIO()):
            pv.start_run(None)
            before = pv.snapshot_roots(roots, "lmproc", step)
        if step == "convert":
            logs = []
            core.write_catalog(self.wd, self.rows(self.root))
            with ts.tj.worker_setup():
                failed = cli.run_steps(core.ns(jobs=1, **opts), dict(core.CONVERT_CFG, output_root=self.root), self.wd, [step],
                                       core.VERSIONS, lambda *x, at=None: logs.append(" ".join(map(str, x))))
        else:
            failed, logs = self.steps(self.root, self.rows(self.root), [step], **opts)
        self.assertEqual({k: n for k, n in failed.items() if n}, {}, logs)
        self.said = self.manifests_of(roots, before, step)
        return [x for x in ts.tj.without_sizes(logs) if "WARNING" in x]

    def manifests_of(self, roots, before, step):
        """Write them as the command line does; returns what it said of files that something else changed. Every file that the
        run made again was noted or moved aside, if is_noted_or_not_ours says so: else a right file would be called changed."""
        real = pv._changed_meanwhile

        def checked(root, files, was, noted, moved, *more):
            aside = {os.path.relpath(m[0], root).replace(os.sep, "/") for m in moved}
            made = {os.path.relpath(f, root).replace(os.sep, "/") for f in files}
            self.assertEqual([r for r in sorted(made & set(was) - set(noted) - aside - self.disturbed)
                              if pv.output_class(r) == pv.DATA and cli.is_noted_or_not_ours(r, [step])], [])
            return real(root, files, was, noted, moved, *more)
        with mock.patch.object(pv, "_changed_meanwhile", checked), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(pv.write_run_manifests(roots, before, "lmproc", step,
                                                    lambda rel, _: cli.is_noted_or_not_ours(rel, [step])).failed, [])
        return err.getvalue()

    disturbed = CATALOGUE = frozenset(("catalog_files.csv", "catalog_series.csv"))         # what a test itself writes during a run

    def setUp(self):
        super().setUp()
        self.root = os.path.join(self.tmp, "o")
        self.wd = os.path.join(self.root, "_pipeline")
        os.makedirs(self.wd)

    @staticmethod
    def changes(data: bytes):
        """(what, the table with that change)"""
        at = [m.start() for m in re.finditer(rb"\d", data)][-1]
        yield "a digit", data[:at] + (b"7" if data[at:at + 1] != b"7" else b"3") + data[at + 1:]
        yield "a byte that is no text", data[:at] + b"\xff" + data[at + 1:]
        yield "cut in a cell with quotes", data.rstrip() + b',"cut'
        yield "nothing left", b""

    def test_a_step_with_match(self):
        for step, names in TABLES.items():
            self.assertEqual(self.run_of(step), [])
            right = {n: read(os.path.join(self.wd, n)) for n in names}
            keys = {n: len(pd.read_csv(os.path.join(self.wd, n), dtype=str)) for n in names}
            self.assertEqual(self.run_of(step, match=r"b\.scn"), [])          # the rows of the other images are kept
            self.assertEqual({n: len(pd.read_csv(os.path.join(self.wd, n), dtype=str)) for n in names}, keys)
            self.assertEqual(ts.verify(self.root)[0], 0)
            for name in names:
                for what, bad in self.changes(right[name]):
                    with self.subTest(name, change=what):
                        with open(os.path.join(self.wd, name), "wb") as fh:
                            fh.write(bad)
                        self.assertEqual(ts.verify(self.root)[0], 1)
                        said = self.run_of(step, match=r"b\.scn")
                        self.assertEqual(len(said), 1, said)
                        self.assertRegex(said[0], rf"^WARNING: {name} is not as the last run manifest lists it: it is not used, it is "
                                                  rf"now .*_superseded.*; {step} without --match and --limit makes")
                        aside = said[0].split("it is now ")[1].split(". The rows")[0]
                        self.assertEqual(read(aside), bad)
                        self.assertEqual(ts.verify(self.root)[0], 0)
                        self.assertLess(len(pd.read_csv(os.path.join(self.wd, name), dtype=str)), keys[name])
                        self.assertEqual(self.run_of(step), [])
                        self.assertEqual(len(pd.read_csv(os.path.join(self.wd, name), dtype=str)), keys[name])

    def test_files_that_another_step_made(self):
        """Changed while `convert` goes on, which does not write them: the PNG, the figures, the tables and the reports were listed
        as right from then on, and the next `render` took the changed value over."""
        for step in ("convert", "render", "analyse", "report"):
            self.assertEqual((self.run_of(step), self.said), ([], ""))
        self.assertEqual((self.run_of("render"), self.run_of("report"), self.said), ([], [], ""))
        listed = {}
        for folder in (self.root, self.wd):
            with open(os.path.join(folder, pv.MANIFEST_NAME), encoding="utf8") as fh:
                names = [e["path"] for e in json.load(fh)["files"]]
            for m in pv.manifests_below(os.path.join(folder, "_superseded")):
                names += [e["path"] for e in pv.manifest_entries(m)[1]]
            for rel in names:
                f = os.path.join(folder, *rel.split("/"))
                if os.path.exists(f) and os.path.getsize(f) and pv.output_class(rel) == pv.DATA:
                    listed[f] = rel
        others = sorted(f for f, rel in listed.items() if rel.split("/")[-1] not in ("source_checks.csv", "content_hashes.csv"))
        self.assertGreaterEqual({f.split(os.sep)[-2] for f in others}, {"tif", "meta", "png", "analysis", "analysis_ALL", "_pipeline",
                                                                        "reports"})
        others = [f for f in others if not os.path.basename(f).startswith("catalog_")]        # run_of writes these itself
        real = cli.write_source_checks

        def later(*a):
            for f in others:
                ts.flip(f)
            return real(*a)
        self.disturbed = self.CATALOGUE | {listed[f] for f in others}
        with mock.patch.object(cli, "write_source_checks", later):
            self.assertEqual(self.run_of("convert", match=r"b\.scn"), [])
        self.assertEqual(sorted(x.split("WARNING: ")[1].split(" was changed by something else while this run went on")[0]
                                for x in self.said.splitlines()), others)
        code, said = ts.verify(self.root)
        self.assertEqual((code, said.count("  CHANGED ")), (1, len(others)), said)
        self.disturbed = self.CATALOGUE
        self.assertEqual([len(self.run_of(step, force=True)) for step in ("convert", "render", "analyse", "report")], [0, 4, 4, 0])
        self.assertEqual(ts.verify(self.root), (0, mock.ANY))                 # force: a changed record can still say "ok"

    def test_files_that_no_step_of_this_run_writes(self):
        """An OME-TIFF that failed a check, a combined PDF of an earlier analysis.combined_dir, and a table of qa_full_run."""
        steps = ("catalog", "convert", "render", "analyse", "report")
        for rel in ("s/tif/_failed/x.ome.tif", "s/figs/x__analysis_ALL.pdf", "reports/flim_fit_summary.csv", "reports/qa_summary.json"):
            self.assertTrue(cli.is_noted_or_not_ours(rel, steps), rel)
        for rel in ("reports/summary.json", "notes.txt", "s/figs/x.pdf"):
            self.assertFalse(cli.is_noted_or_not_ours(rel, steps), rel)
        self.assertTrue(cli.is_noted_or_not_ours("earlier/reports/summary.json", steps))       # of another work_dir
        self.assertTrue(cli.is_noted_or_not_ours("s/analysis_AVG/x.pdf", steps, {"qc.avg-build", "qc.avg-summary"}))
        self.assertFalse(cli.is_noted_or_not_ours("s/analysis_AVG/x.pdf", steps, {"qc.avg-build", "analyse"}))

    def test_an_error_that_ends_render(self):
        """The PNGs that it had made were in no note: they would be left out of the manifest as changed by something else."""
        from lmproc.render import EarlierPngs
        for step in ("convert", "render"):
            self.run_of(step)
        roots = [self.wd, self.root]
        with contextlib.redirect_stdout(io.StringIO()):
            pv.start_run(None)
            before = pv.snapshot_roots(roots, "lmproc", "render")
        with mock.patch.object(EarlierPngs, "set_aside", side_effect=RuntimeError("no")), self.assertRaisesRegex(RuntimeError, "no"):
            self.steps(self.root, self.rows(self.root), ["render"])
        self.assertEqual((self.manifests_of(roots, before, "render"), ts.verify(self.root)[0]), ("", 0))

    def test_spectral_missing_of_an_archive_of_1_3_1(self):
        """Its records do not hold these rows. When the table was set aside they were gone for good, with exit code 0."""
        for step in ("convert", "analyse"):
            self.run_of(step)
        records = [os.path.join(d, f) for d, _, names in os.walk(self.root) for f in names
                   if f.endswith("__analysis.json") and "_superseded" not in d]
        for p in records:
            with open(p, encoding="utf8") as fh:
                rec = json.load(fh)
            with open(p, "w", encoding="utf8") as fh:
                json.dump({k: v for k, v in rec.items() if k not in ("index", "spectral_missing")}, fh)
        shutil.rmtree(os.path.join(self.root, "_superseded"), True)           # as if they had been written so
        for f in (self.root, self.wd):
            os.remove(os.path.join(f, pv.MANIFEST_NAME))
        pv.start_run(None)
        pv.write_run_manifests([self.wd, self.root], {}, "lmproc", "analyse")
        table = os.path.join(self.wd, "reports", "spectral_missing.csv")
        columns = ["out_folder", "series", "source", "channel", "field", "reason"]

        def rows():
            t = pd.read_csv(table, dtype=str, keep_default_na=False)
            return sorted(map(tuple, t[columns].to_numpy())) if len(t) else []
        right = rows()
        self.assertGreater(len(right), len(records))
        self.assertEqual((self.run_of("analyse"), rows()), ([], right))
        for opts in ({}, dict(match=r"b\.scn")):
            with self.subTest(opts):
                with open(table, "ab") as fh:
                    fh.write(b"\r\n")
                self.assertEqual(len(self.run_of("analyse", **opts)), 1)
                self.assertEqual(len(rows()) < len(right), bool(opts))
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual((self.run_of("analyse"), rows(), ts.verify(self.root)[0]), ([], right, 0))
        for p in records:                                                     # and no series was analysed again
            with open(p, encoding="utf8") as fh:
                self.assertNotIn("index", json.load(fh))

    def test_no_diagram_of_the_detection_windows(self):
        """A record of 1.3.1. Every colour-camera image was analysed again: it has no such diagram, and no missing fields."""
        rec = dict(series="x", inputs=dict(source="a.lif"))
        for skipped, right in (([dict(kind="spectral", reason="colour-camera (RGB)")], []),
                               ([dict(kind="spectral_windows", reason="no image x"), dict(kind="emission_profile", reason="no image x")],
                                [dict(series="x", source="a.lif", channel="", field="all", reason="no image x")]),
                               ([dict(kind="spectral_windows", reason="no channel records")], None),
                               ([dict(kind="intensity", reason="lifetime")], None), (None, None)):
            with self.subTest(skipped):
                self.assertEqual(an.missing_fields(dict(rec, skipped=skipped), self.tmp), right)

    def test_a_manifest_that_cannot_be_read_is_named(self):
        """Known issue 294: the changed table is used, as nothing shows the change, but not without a word."""
        self.assertEqual(self.run_of("render"), [])
        path = os.path.join(self.wd, pv.MANIFEST_NAME)
        whole = read(path)
        for bad in (whole[:-20], b"", b"[]", b"\xff" + whole):
            with open(path, "wb") as fh:
                fh.write(bad)
            said = []
            tables.name_unreadable_manifests([self.wd, self.wd, self.root, None], said.append)
            self.assertEqual(len(said), 1, said)
            self.assertTrue(said[0].startswith(f"WARNING: {path} cannot be read ("), said)
            self.assertEqual(len([x for x in self.run_of("render", match=r"b\.scn") if x.startswith(f"WARNING: {path} cannot be read (")]), 1)
        with open(path, "wb") as fh:
            fh.write(whole)
        tables.name_unreadable_manifests([self.wd, self.root], said := [].append)
        self.assertEqual(said.__self__, [])

    def test_a_table_that_no_manifest_lists_and_that_cannot_be_read(self):
        """An archive without manifests, or a table that a run of 1.3.1 left cut short in its first run."""
        for step in ("convert", "render"):
            self.run_of(step)
        for f in (self.root, self.wd):
            os.remove(os.path.join(f, pv.MANIFEST_NAME))
            shutil.rmtree(os.path.join(f, "_superseded"), True)
        name = os.path.join(self.wd, "display_ranges.csv")
        with open(name, "ab") as fh:
            fh.write(b'2030,"cut')
        said = self.run_of("render", match=r"b\.scn")
        self.assertEqual(len(said), 1, said)
        self.assertRegex(said[0], r"^WARNING: display_ranges.csv cannot be read \(ParserError: ")

    def test_a_table_that_cannot_be_moved(self):
        for step in ("convert", "render"):
            self.run_of(step)
        n = len(pd.read_csv(os.path.join(self.wd, "scale_bar_missing.csv")))
        with open(os.path.join(self.wd, "scale_bar_missing.csv"), "ab") as fh:
            fh.write(b"\n1,2\n")
        real = cv.move_aside

        def move_aside(path):
            if path.endswith("scale_bar_missing.csv"):
                raise PermissionError("open")
            return real(path)
        with mock.patch("lmproc.convert.move_aside", move_aside):
            said = self.run_of("render", match=r"b\.scn")
        self.assertEqual(len(said), 1, said)
        self.assertIn("it could not be moved to _superseded/ (PermissionError; is it open in another program?)", said[0])
        self.assertLess(len(pd.read_csv(os.path.join(self.wd, "scale_bar_missing.csv"))), n)       # its rows were not read
        self.assertEqual(ts.verify(self.root)[0], 0)

    def test_report(self):
        for step in ("convert", "render", "analyse"):
            self.run_of(step)
        reports = os.path.join(self.wd, "reports")
        for name in ("source_checks.csv", "scale_bars.csv"):
            with open(os.path.join(self.wd, name), "ab") as fh:
                fh.write(b'2030,"cut')
        failed, logs = self.steps(self.root, self.rows(self.root), ["report"])
        self.assertEqual(failed["report"], 0, logs)
        self.assertEqual([x.split(" cannot be read")[0] for x in logs if "WARNING" in x],
                         ["WARNING: source_checks.csv", "WARNING: scale_bars.csv"])
        self.assertEqual((os.path.exists(os.path.join(reports, "scale_bars.csv")),
                          os.path.exists(os.path.join(reports, "display_ranges.csv"))), (False, True))
        with open(os.path.join(reports, "summary.json"), encoding="utf8") as fh:
            summary = json.load(fh)
        self.assertIsNone(summary["pngs_with_scale_bar"])
        self.assertGreater(summary["pngs_without_scale_bar"], 0)
        with open(os.path.join(reports, "METHODS_batch_conversion.md"), encoding="utf8") as fh:
            self.assertIn("(an unknown number of PNGs)", fh.read())

    def test_the_report_counts_the_png_files_of_now(self):
        """An image that has another output folder now: the PNGs in the earlier folder, and their rows, stay. They were counted too."""
        rows, seen = self.rows, []
        for folder in ("", "another"):
            with mock.patch.object(self, "rows", lambda root: [{k: v.replace(r["out_folder"], folder or r["out_folder"]) if k.startswith("out_") else v for k, v in r.items()}
                                                               for r in rows(root)]):
                for step in ("convert", "render"):
                    self.run_of(step)
                self.assertEqual(self.steps(self.root, self.rows(self.root), ["report"])[0]["report"], 0)
            with open(os.path.join(self.wd, "reports", "summary.json"), encoding="utf8") as fh:
                summary = json.load(fh)
            tables = [pd.read_csv(os.path.join(self.wd, d, "scale_bar_missing.csv")) for d in ("reports", "")]
            seen.append((summary["png_files"], summary["pngs_with_scale_bar"], summary["pngs_without_scale_bar"], len(tables[0])))
        self.assertEqual((seen[0], len(tables[1])), (seen[1], 2 * len(tables[0])))
        self.assertEqual(set(tables[0].out_folder), {"another"})

    def test_the_report_keeps_every_other_row(self):
        """A member of a display group that is no image of the catalogue has the row "folder/name": it was left out as one of an earlier folder. A table with a header only stays one."""
        for step in ("convert", "render"):
            self.run_of(step)
        path, header = os.path.join(self.wd, "png_skipped.csv"), os.path.join(self.wd, "scale_bar_missing.csv")
        table = pd.read_csv(path, dtype=str, keep_default_na=False)
        table = pd.concat([table, pd.DataFrame([dict(base="a_folder/no_image", variant=GROUP_SKIP_VARIANT, reason="is not a series to convert in the catalogue"),
                                                dict(base="gone", variant="all", reason="render failed")])], ignore_index=True).fillna("")
        table.to_csv(path, index=False)
        pd.read_csv(header, dtype=str)[:0].to_csv(header, index=False)
        self.assertEqual(self.steps(self.root, self.rows(self.root), ["report"])[0]["report"], 0)
        reported = pd.read_csv(os.path.join(self.wd, "reports", "png_skipped.csv"), dtype=str, keep_default_na=False)
        self.assertEqual(reported.values.tolist(), table[:-1].values.tolist())
        self.assertEqual(read(os.path.join(self.wd, "reports", "scale_bar_missing.csv")), read(header))

    @unittest.skipUnless(hasattr(os, "chown"), "no owner and group of a file")
    def test_the_rights_of_the_table_of_sessions(self):
        """sessions.csv that a group shares: the new file had the group of the person who ran the program. In a folder without the right to make a file it is written in its place."""
        path, table = os.path.join(self.wd, "sessions.csv"), pd.DataFrame([dict(session="a", date="2030-01-01")])
        for text in ("before", "again"):
            with open(path, "w") as fh:
                fh.write(text)
            os.chmod(path, 0o664)
            was, given = os.stat(path), []
            with mock.patch.object(os, "chown", side_effect=lambda p, *owner: given.append(owner)):
                cat.write_sessions(table, path)
            self.assertEqual((given, os.stat(path).st_mode), ([(was.st_uid, was.st_gid)], was.st_mode))
            with mock.patch.object(os, "chown", side_effect=lambda p, *owner: given.append(owner) or (_ for _ in ()).throw(PermissionError())):
                cat.write_sessions(table, path)
            self.assertEqual(given[1:], [(was.st_uid, was.st_gid), (-1, was.st_gid)])
        number = os.stat(path).st_ino
        with mock.patch.object(cat, "written_whole", side_effect=PermissionError):
            cat.write_sessions(table[:0], path)
        self.assertEqual((os.stat(path).st_ino, read(path).split()), (number, [b"session,date"]))


class TestTablesOfHashes(unittest.TestCase):
    def setUp(self):
        self.wd = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.wd, True)
        self.table = os.path.join(self.wd, "content_hashes.csv")

    def run_of(self, *rows):
        """A run that uses the table and adds rows; returns (whether the table was used, what it said)."""
        said = []
        with contextlib.redirect_stdout(io.StringIO()):
            pv.start_run(None)
            before = pv.snapshot_roots([self.wd], "lmproc", "catalog")
        usable = dd.check_hash_table(self.table, said.append)
        for r in rows if usable else ():
            dd.add_hash_row(self.table, dict(path=r, bytes=1, mtime_ns="1", sha256="0" * 64))
        with open(os.path.join(self.wd, "run.log"), "a", encoding="utf8") as fh:
            fh.write("a line\n")
        self.assertEqual(pv.write_run_manifests([self.wd], before, "lmproc", "catalog").failed, [])
        return usable, said

    def test_it_cannot_be_moved(self):
        """The run ended with a traceback (Windows: the table is open in Excel)."""
        self.run_of("a", "b")
        with open(self.table, "ab") as fh:
            fh.write(b"c")
        bad = read(self.table)
        with mock.patch("lmproc.convert.move_aside", side_effect=PermissionError("open")):
            usable, said = self.run_of("d")
        self.assertEqual((usable, len(said), read(self.table)), (False, 1, bad))
        self.assertRegex(said[0], "^WARNING: content_hashes.csv is not as .* could not be moved .*Files are hashed again$")
        self.assertEqual(ts.verify(self.wd)[0], 1)                            # and this run did not list it as right
        usable, said = self.run_of("d")
        self.assertEqual((usable, len(said), ts.verify(self.wd)[0]), (True, 1, 0))

    def test_rows_behind_the_listed_ones(self):
        """A run was stopped after it had added a row and before it could note it, or 1.3.1 was stopped: every file was hashed again."""
        self.run_of("a", "b")
        listed = read(self.table)
        for more in (b"c,1,1," + b"0" * 64 + b"\n", b"c,1"):
            with open(self.table, "ab") as fh:
                fh.write(more)
            usable, said = self.run_of()
            self.assertEqual((usable, len(said), read(self.table), ts.verify(self.wd)[0]), (True, 1, listed, 0))
            self.assertRegex(said[0], "^content_hashes.csv: the rows behind those that the last run manifest lists are not used ")
            self.assertEqual(read(said[0].split(" is now ")[1]), listed + more)
        with open(self.table, "wb") as fh:                                    # a change in a listed row
            fh.write(listed.replace(b"a,1", b"a,2") + more)
        usable, said = self.run_of()
        self.assertEqual((usable, os.path.exists(self.table), said[0].split(":")[0]), (True, False, "WARNING"))

    def test_catalog_goes_on_without_it(self):
        src = os.path.join(self.wd, "raw")
        os.makedirs(src)
        for n in "ab":
            with open(os.path.join(src, n + ".lsm"), "wb") as fh:         # of a .czi that cannot be read, the copies are opened as well (known issue 573)
                fh.write(b"x" * 100)
        cfg = dict(core.template_cfg(self.wd), work_dir=self.wd, output_root=self.wd, config_dir=self.wd, sources=[src])
        for usable in (False, True):
            with mock.patch.object(cat, "start_jvm"), mock.patch.object(cat, "probe_file", side_effect=RuntimeError("no")), \
                    mock.patch.object(dd, "check_hash_table", return_value=usable):
                got = cat.build_catalog(cfg, log=lambda *x: None)
            self.assertEqual((sorted(got["files"].file_class)[0], os.path.exists(self.table)), ("duplicate", usable))

    def test_it_was_set_aside_and_is_not_needed_any_more(self):
        """`improc verify` gave it as MISSING for good."""
        self.run_of("a", "b")
        ts.flip(self.table)
        self.assertEqual(len(self.run_of()[1]), 1)
        self.assertEqual((os.path.exists(self.table), ts.verify(self.wd)[0]), (False, 0))
        self.run_of("d")
        os.remove(self.table)                                                 # somebody else did that
        self.assertEqual(ts.verify(self.wd)[0], 1)


class TestARunThatIsDisturbed(ts.tj.JobsCase):
    def test_the_command_line(self):
        """`python -m lmproc ... | tee log.txt` and Ctrl+C: tee has ended, and the line 'run stopped' was lost with exit code 1.
        And a file that is damaged while a run goes on that does not write it."""
        c = dict(core.template_cfg(self.tmp))
        c["tiff"]["threads"] = 1
        root, cfg = c["output_root"], core.write_cfg(self.tmp, c)
        core.write_catalog(c["work_dir"], self.rows(root))

        def main(out=None):
            with ts.tj.worker_setup(), contextlib.redirect_stdout(out or io.StringIO()), \
                    mock.patch.object(cli, "collect_versions", return_value=dict(core.VERSIONS)), \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                return cli.main(["--config", cfg, "--steps", "convert"]), err.getvalue()
        self.assertEqual(main()[0], 0)

        class Gone(io.StringIO):
            def write(self, text):
                if "convert: ok" in text:
                    raise KeyboardInterrupt
                if "run stopped" in text:
                    raise BrokenPipeError(32, "Broken pipe")
                return super().write(text)
        self.assertEqual(main(Gone())[0], 130)
        with open(os.path.join(c["work_dir"], "run.log"), encoding="utf8") as fh:
            self.assertIn("run stopped (Ctrl+C", fh.read().splitlines()[-1])

        with mock.patch.object(pv, "write_run_manifests", side_effect=KeyboardInterrupt):
            self.assertEqual(main()[0], 130)
        with open(os.path.join(c["work_dir"], "run.log"), encoding="utf8") as fh:
            self.assertEqual([x.split("] ")[1].split(" (")[0] for x in fh.read().splitlines()[-2:]],
                             ["run ended: every requested step ran", "run stopped"])

        image, real = os.path.join(root, ts.FOLDER, "tif", "a_01.ome.tif"), cli.write_source_checks

        def later(*a):
            ts.flip(image)
            return real(*a)
        with mock.patch.object(cli, "write_source_checks", later):
            code, err = main()
        self.assertEqual(code, 0)
        self.assertIn("improc: WARNING: " + image + " was changed by something else while this run went on", err)
        self.assertRegex(ts.verify(root)[1], r"CHANGED .*a_01\.ome\.tif")


class TestTablesInUse(unittest.TestCase):
    """Known issue 288: a table that another program holds is named before anything runs. Up to 1.4.1 the run ended with a traceback
    when it came to write the table."""

    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.tmp = held.name
        self.config = core.write_cfg(self.tmp)
        self.wd = cli.load_config(self.config, core.REPO)["work_dir"]
        os.makedirs(os.path.join(self.wd, "reports"))
        for n in ("scale_bars.csv", "source_hashes.csv", "reports/methods.csv", "reports/methods.md"):
            with open(os.path.join(self.wd, *n.split("/")), "w", encoding="utf8") as fh:
                fh.write("a,b\n1,2\n")

    def run_with(self, steps, *held):
        """cli.main while another program holds these files: (exit code, whether the steps ran, stderr)."""
        real, held = os.rename, {os.path.join(self.wd, *n.split("/")) for n in held}

        def rename(a, b, **kw):
            if str(a) in held:
                raise PermissionError(13, "in use", str(a))
            return real(a, b, **kw)
        with mock.patch.object(os, "rename", rename):
            code, steps_mock, err = core.run_main(["--config", self.config, "--steps", steps])
        return code, steps_mock.called, err

    def test_a_table_that_is_held_stops_the_run_before_its_start(self):
        code, ran, err = self.run_with("render,report", "scale_bars.csv", "reports/methods.csv")
        self.assertEqual((code, ran), (2, False))
        self.assertIn("2 table(s) in " + self.wd, err)
        self.assertIn("scale_bars.csv, reports/methods.csv", err)
        self.assertNotIn("Traceback", err)

    def test_what_the_steps_do_not_replace_is_no_reason(self):
        """Another step's table, a file that is no table, and a table without which a run goes on."""
        for steps, held in (("convert", "scale_bars.csv"), ("report", "reports/methods.md"), ("convert", "source_hashes.csv")):
            with self.subTest(steps, held=held):
                self.assertEqual(self.run_with(steps, held)[:2], (0, True))

    def test_the_table_of_sessions_and_the_texts_are_asked_too(self):
        """KNOWN_ISSUES 582: catalog read every source file and ended with a traceback when sessions.csv was open in a spreadsheet program."""
        cfg = os.path.join(self.wd, "config")
        os.makedirs(cfg)
        os.makedirs(os.path.join(self.wd, "reports"), exist_ok=True)
        ours = [os.path.join(cfg, "sessions.csv"), os.path.join(self.wd, "reports", "METHODS_batch_conversion.md")]
        for p in ours:
            Path(p).write_text("x", encoding="utf8")
        rename = os.rename
        def held(a, b):
            if a in ours:
                raise PermissionError(13, "in use", a)
            rename(a, b)
        with mock.patch.object(os, "rename", held):
            self.assertEqual(tables.tables_in_use(["catalog"], self.wd, cfg), ["sessions.csv"])
            self.assertEqual(tables.tables_in_use(["convert"], self.wd, cfg), [])
            self.assertIn("reports/METHODS_batch_conversion.md", tables.tables_in_use(["report"], self.wd, cfg))

    def test_the_question_changes_nothing(self):
        p = os.path.join(self.wd, "scale_bars.csv")
        before = os.stat(p)
        self.assertEqual(tables.tables_in_use(["render", "analyze", "report"], self.wd), [])
        self.assertEqual((os.stat(p).st_mtime_ns, os.stat(p).st_size), (before.st_mtime_ns, before.st_size))

    @unittest.skipUnless(os.name == "nt", "only Windows refuses it")
    def test_a_file_that_is_open_on_windows(self):
        with open(os.path.join(self.wd, "scale_bars.csv"), encoding="utf8"):
            self.assertEqual(tables.tables_in_use(["render"], self.wd), ["scale_bars.csv"])


if __name__ == "__main__":
    unittest.main()
