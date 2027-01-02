# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""convert: an incomplete source file, a source file that was replaced, and the place of a file that failed a check
(KNOWN_ISSUES 54, 55 and 53).

What is tested:
  - no series of an incomplete source file is converted: one ERROR line, a record with the status
    REFUSED_INCOMPLETE_SOURCE for each series, each counted as failed, the file never opened by the reader, the
    other files converted, the same with two worker processes; the whole file is converted by the next run;
  - an output that an earlier version made from the same incomplete file is moved to _superseded/; an output that was
    made from the whole file stays, with its record;
  - convert.on_suspect_source: refuse refuses a file that ends in zeros, and leaves an accepted output as it is;
  - convert.on_incomplete_source: convert converts it with a WARNING and keeps the finding in the record; other values
    of the key are refused before anything starts; an end of zeros is a WARNING and no failure;
  - a re-run converts a series again when a source file was replaced (also an .ets file of a .vsi), and takes it as
    done, without reading the source, when nothing changed or the archive was moved; a file with a new time and the
    same content is read once; a source that is gone, or a record without digests, leaves the series done as before;
  - a file that fails a check is in tif/_failed/, so the output of a source called <name>.FAILED stays in its place,
    in either order; the failed file of 1.3.0 is moved aside only when the record of the series names it.
No Java and no microscope file: the stand-ins of test_convert_jobs, on .czi files that test_complete builds.

    python -m unittest discover -s tests/lmproc -p test_source_state.py -v      (repository root, env lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)
from improc import provenance as pv  # noqa: E402
from lmproc import cli  # noqa: E402
from lmproc import convert as cv  # noqa: E402
from lmproc import dedupe as dd  # noqa: E402
from lmproc import jobs  # noqa: E402
from lmproc import report  # noqa: E402
from lmproc import source_change as sc  # noqa: E402
import test_complete as tc  # noqa: E402
import test_convert_jobs as cj  # noqa: E402
import test_core_failure_reporting as core  # noqa: E402

FOLDER = "2030_01_01_Ab_test"


class SourceCase(cj.JobsCase):
    FILES = (("a.czi", 1), ("b.czi", 2))

    def setUp(self):
        super().setUp()
        self.whole = {name: tc.czi(2 + i) for i, (name, _) in enumerate(self.FILES)}
        self.day = 0
        for name, data in self.whole.items():
            self.put(name, data)

    def src(self, name):
        return os.path.join(self.tmp, "src", name)

    def put(self, name, data):
        """Write a source file; every file written gets a later time of change than the one before."""
        os.makedirs(os.path.dirname(self.src(name)), exist_ok=True)
        with open(self.src(name), "wb") as fh:
            fh.write(data)
        self.day += 1
        os.utime(self.src(name), (1.9e9 + 86400 * self.day,) * 2)

    def run_convert(self, name="out", n_jobs=1, policy=None, suspect=None, rows=None, reader=cj.worker_setup, second=False, **opts):
        root = os.path.join(self.tmp, name)
        wd = os.path.join(root, "_pipeline")
        core.write_catalog(wd, rows or self.rows(root))
        logs = []
        # the files hold no image that czifile could decode; the tests of the second decode replace it
        cfg = dict(core.CONVERT_CFG, output_root=root, second_decoder={"enabled": second})
        if policy:
            cfg["convert"] = {"on_incomplete_source": policy}
        if suspect:
            cfg["convert"] = {"on_suspect_source": suspect}
        pv.start_run(None)
        with mock.patch.object(jobs, "worker_init", reader), reader():
            failed = cli.run_steps(core.ns(jobs=n_jobs, **opts), cfg, wd, ["convert"], core.VERSIONS,
                                   lambda *x, at=None: logs.append(cj.TAG.sub("", " ".join(str(i) for i in x))))
        return failed["convert"], cj.without_sizes(logs), root

    @staticmethod
    def tif(root, base):
        return os.path.join(root, FOLDER, "tif", base + ".ome.tif")

    @staticmethod
    def record(root, base):
        with open(os.path.join(root, FOLDER, "meta", base + ".conversion.json"), encoding="utf8") as fh:
            return json.load(fh)

    @staticmethod
    def aside(root, base):
        d = os.path.join(root, FOLDER, "tif", "_superseded")
        return [os.path.join(d, f) for f in os.listdir(d) if f.endswith(f"__{base}.ome.tif")] if os.path.isdir(d) else []

    def lines(self, logs, start):
        return [x for x in logs if x.startswith(start)]

    def summary(self, logs):
        return self.lines(logs, "convert: ok")[0].split(" in ")[0]


class TestIncompleteSource(SourceCase):
    def check_refused(self, n_jobs):
        self.put("b.czi", self.whole["b.czi"][:-30])
        os.environ[cj.TRACE] = os.path.join(self.tmp, "trace.txt")
        failed, logs, root = self.run_convert(n_jobs=n_jobs)
        self.assertEqual(failed, 2, logs)
        self.assertIn("ok 1, failed 2, already done 0", self.summary(logs))
        said = self.lines(logs, "ERROR ")
        self.assertEqual(len(said), 1, logs)
        self.assertIn("the source file is incomplete: the subblock directory ends at byte", said[0])
        self.assertIn("2 series not converted. Copy the file again", said[0])
        with open(os.environ[cj.TRACE], encoding="utf8") as fh:
            self.assertEqual(fh.read().split("\n"), ["open a.czi", "close a.czi", ""])      # b.czi: not opened
        for base in ("b_01", "b_02"):
            r = self.record(root, base)
            self.assertEqual((r["status"], r["source_check"]["outcome"], r["source_check"]["missing_bytes"]),
                             (cv.STATUS_REFUSED_SOURCE, "incomplete", 30))
            self.assertNotIn("output", r)
            self.assertFalse(os.path.exists(self.tif(root, base)))
        self.assertEqual(self.record(root, "a_01")["source_check"]["outcome"], "complete")
        return root

    def test_refused_and_converted_when_the_whole_file_is_there(self):
        self.check_refused(1)
        self.put("b.czi", self.whole["b.czi"])
        failed, logs, root = self.run_convert()
        self.assertEqual((failed, self.lines(logs, "ERROR ")), (0, []), logs)
        self.assertIn("ok 2, failed 0, already done 1", self.summary(logs))
        self.assertEqual(self.record(root, "b_02")["status"], "ok")

    def test_the_same_in_worker_processes(self):
        self.check_refused(2)

    def test_output_made_from_the_same_incomplete_file_is_set_aside(self):
        """What 1.3.0 left: a verified output with status ok, made from a file that was not whole."""
        self.put("b.czi", self.whole["b.czi"][:-30])
        self.assertEqual(self.run_convert(policy="convert")[0], 0)
        root = os.path.join(self.tmp, "out")
        for base in ("b_01", "b_02"):
            r = self.record(root, base)
            self.assertEqual(r["status"], "ok")
            del r["source_check"]                                             # a record of 1.3.0 has no such entry
            with open(os.path.join(root, FOLDER, "meta", base + ".conversion.json"), "w", encoding="utf8") as fh:
                json.dump(r, fh)
        before = core.read_bytes(self.tif(root, "b_01"))
        pictures = []
        with mock.patch.object(cv, "set_aside_pictures", lambda r, cfg: (pictures.append(r["out_base"]) or 3, [])):
            failed, logs, _ = self.run_convert()
        self.assertEqual(failed, 2, logs)
        self.assertIn("ok 0, failed 2, already done 1", self.summary(logs))
        self.assertEqual(len(self.lines(logs, f"SET ASIDE {FOLDER}/b_0")), 2, logs)
        self.assertEqual(pictures, ["b_01", "b_02"])                          # what was drawn of these files goes with them (1.4.1)
        self.assertEqual(sum("6 picture(s) and table(s) of the earlier conversion of 2 image(s) are moved to _superseded/" in x for x in logs), 1, logs)
        self.assertFalse(os.path.exists(self.tif(root, "b_01")))
        self.assertEqual([core.read_bytes(p) for p in self.aside(root, "b_01")], [before])    # moved, not deleted
        self.assertEqual(self.record(root, "b_01")["output_set_aside"], self.aside(root, "b_01")[0])
        failed, logs, _ = self.run_convert()                                  # and again: nothing more to set aside
        self.assertEqual((failed, self.lines(logs, "SET ASIDE")), (2, []), logs)

    def test_an_output_of_the_incomplete_file_that_another_program_holds_open(self):
        """Windows refuses to move it: the run goes on, and the record does not say ok."""
        self.put("a.czi", self.whole["a.czi"][:-30])
        self.assertEqual(self.run_convert(policy="convert")[0], 0)
        root = os.path.join(self.tmp, "out")
        held, real = self.tif(root, "a_01"), os.replace

        def replace(src, dst):
            if os.path.normcase(src) == os.path.normcase(held):
                raise PermissionError(13, "the file is in use")
            return real(src, dst)
        with mock.patch.object(os, "replace", replace):
            failed, logs, _ = self.run_convert()
        self.assertIn("ok 0, failed 1, already done 2", self.summary(logs))
        self.assertTrue(os.path.exists(held))
        r = self.record(root, "a_01")
        self.assertEqual((r["status"], "output_set_aside" in r), (cv.STATUS_REFUSED_SOURCE, False))
        self.assertIn("in use", r["output_not_moved"])
        self.assertEqual(self.lines(logs, "SET ASIDE"), [])
        self.assertIn("could not be moved to _superseded/", self.lines(logs, f"WARNING {FOLDER}/a_01")[0])
        before = core.read_bytes(held)                             # the other program was closed: the next run moves it
        failed, logs, _ = self.run_convert()
        self.assertEqual((failed, os.path.exists(held), len(self.lines(logs, f"SET ASIDE {FOLDER}/a_01"))), (1, False, 1))
        self.assertEqual([core.read_bytes(p) for p in self.aside(root, "a_01")], [before])
        self.assertEqual(self.record(root, "a_01")["output_set_aside"], self.aside(root, "a_01")[0])

    def test_files_of_a_conversion_that_did_not_end_are_named(self):
        """KNOWN_ISSUES 45: they stay in tif/_staging/, and the run did not mention them."""
        self.assertFalse([x for x in self.run_convert()[1] if "_staging" in x])
        root = os.path.join(self.tmp, "out")
        stage = os.path.join(root, FOLDER, "tif", "_staging")
        with open(os.path.join(stage, "a_01.ome.tif"), "wb") as fh:
            fh.write(b"half")
        said = self.lines(self.run_convert()[1], "convert: note: 1 file(s) of conversions that did not end")
        self.assertEqual(len(said), 1)
        self.assertIn(stage, said[0])

    def test_output_made_from_the_whole_file_stays(self):
        _, _, root = self.run_convert()
        before = self.outputs(root), self.record(root, "b_01")
        self.put("b.czi", self.whole["b.czi"][:-30])
        failed, logs, _ = self.run_convert()
        self.assertEqual(failed, 2, logs)
        self.assertEqual((self.outputs(root), self.record(root, "b_01")), before)
        self.assertEqual(len(self.lines(logs, "2 output(s) of an earlier conversion of ")), 1, logs)
        self.put("b.czi", self.whole["b.czi"])                                # the whole file again: all is done
        failed, logs, _ = self.run_convert()
        self.assertIn("ok 0, failed 0, already done 3", self.summary(logs))

    def test_an_output_name_that_passed_to_an_incomplete_file(self):
        """The catalogue gives the names of b.czi to c.czi, which was cut short. The image of b.czi is not that of
        c.czi: it is moved aside, and the tables do not give c.czi as converted."""
        _, _, root = self.run_convert()
        before = core.read_bytes(self.tif(root, "b_01"))
        self.put("c.czi", self.whole["b.czi"][:-30])
        rows = self.rows(root)
        for r in rows:
            if r["out_base"].startswith("b_"):
                r["path"] = self.src("c.czi")
        failed, logs, _ = self.run_convert(rows=rows)
        self.assertEqual(failed, 2, logs)
        self.assertIn("ok 0, failed 2, already done 1", self.summary(logs))
        said = self.lines(logs, f"SET ASIDE {FOLDER}/b_01: ")
        self.assertEqual(len(said), 1, logs)
        self.assertIn("the image of another source file or series", said[0])
        for base in ("b_01", "b_02"):
            r = self.record(root, base)
            self.assertEqual((r["status"], r["source"]), (cv.STATUS_REFUSED_SOURCE, self.src("c.czi")))
            self.assertFalse(os.path.exists(self.tif(root, base)))
        self.assertEqual([core.read_bytes(p) for p in self.aside(root, "b_01")], [before])    # moved, not deleted

    def test_policy_convert_converts_with_a_warning(self):
        self.put("b.czi", self.whole["b.czi"][:-30])
        failed, logs, root = self.run_convert(policy="convert")
        self.assertEqual(failed, 0)
        said = self.lines(logs, "WARNING ")
        self.assertEqual(len(said), 1, logs)
        self.assertIn("(convert.on_incomplete_source: convert)", said[0])
        r = self.record(root, "b_01")
        self.assertEqual((r["status"], r["source_check"]["outcome"]), ("ok", "incomplete"))

    def test_other_values_of_the_keys_are_refused_before_anything_starts(self):
        for key, default in (("on_incomplete_source", "refuse"), ("on_suspect_source", "convert")):
            with tempfile.TemporaryDirectory() as tmp:
                c = core.template_cfg(tmp)
                self.assertEqual((c["convert"][key], cli.SOURCE_POLICIES[key]), (default, default))
                c["convert"][key] = "ignore"
                code, rs, err = core.run_main(["--config", core.write_cfg(tmp, c)])
                self.assertEqual(code, 2)
                self.assertIn(f"'convert.{key}' is 'ignore'; valid values: refuse, convert", err)
                rs.assert_not_called()

    def test_an_end_of_zeros_is_a_warning_said_again_at_the_end(self):
        """The status of such a series is "ok", so the last lines of the step and a table name it, on every run."""
        self.put("b.czi", tc.pixels(500) + b"\0" * 9000)                       # under this name: a structure not known
        for n_jobs, done in ((1, 0), (1, 3), (2, 3)):
            failed, logs, root = self.run_convert(n_jobs=n_jobs)
            self.assertEqual(failed, 0)
            self.assertIn(f"already done {done}", self.summary(logs))
            said = [x for x in logs if "WARNING " in x]
            self.assertEqual(len(said), 1, logs)
            self.assertIn("bytes of the file are zero", said[0])
            self.assertTrue(logs[-1].startswith("convert: LOOK AT 2 series of 1 source file(s) with the check "
                                                "'ends in zeros': planes, mostly the last ones, can be missing"), logs)
            r = self.record(root, "b_02")["source_check"]
            self.assertEqual((r["outcome"], r["zero_bytes_at_end"]), ("ends in zeros", 9000))
            t = pd.read_csv(os.path.join(root, "_pipeline", "source_checks.csv"))
            self.assertEqual([(os.path.basename(x.path), x.series, x.outcome) for x in t.itertuples()],
                             [("a.czi", 1, "complete"), ("b.czi", 2, "ends in zeros")])
        self.put("b.czi", self.whole["b.czi"])
        self.assertEqual(self.lines(self.run_convert()[1], "convert: LOOK AT"), [])

    def test_the_table_keeps_the_files_that_a_run_did_not_look_at(self):
        with tempfile.TemporaryDirectory() as tmp:
            p, row = os.path.join(tmp, "source_checks.csv"), dict(series=1, outcome="complete", reason="r", zero_bytes_at_end=0)
            cli.write_source_checks(p, [dict(row, path="b"), dict(row, path="a", missing_bytes=None)])
            cli.write_source_checks(p, [dict(row, path="b", outcome="incomplete", missing_bytes=7)])
            cli.write_source_checks(p, [])
            t = pd.read_csv(p, dtype=str, keep_default_na=False)
            self.assertEqual([(x.path, x.outcome, x.missing_bytes) for x in t.itertuples()],
                             [("a", "complete", ""), ("b", "incomplete", "7")])


class TestSuspectSource(SourceCase):
    """convert.on_suspect_source: refuse. A file that ends in zeros is not converted, and an output that is accepted
    stays."""

    def setUp(self):
        super().setUp()
        self.put("b.czi", tc.pixels(500) + b"\0" * 9000)

    def check_refused(self, n_jobs):
        failed, logs, root = self.run_convert(n_jobs=n_jobs, suspect="refuse")
        self.assertEqual(failed, 2, logs)
        self.assertIn("ok 1, failed 2, already done 0", self.summary(logs))
        said = self.lines(logs, "ERROR ")
        self.assertEqual(len(said), 1, logs)
        self.assertIn("the source file may be incomplete: the last 9,000 bytes of the file are zero", said[0])
        self.assertIn("2 series not converted.", said[0])
        self.assertIn("convert it once with convert.on_suspect_source: convert", said[0])
        look = self.lines(logs, "convert: LOOK AT")
        self.assertEqual(len(look), 1, logs)
        self.assertIn("so their series are not converted", look[0])
        for base in ("b_01", "b_02"):
            r = self.record(root, base)
            self.assertEqual((r["status"], r["source_check"]["outcome"]), (cv.STATUS_REFUSED_SUSPECT, "ends in zeros"))
            self.assertNotIn("output", r)
            self.assertFalse(os.path.exists(self.tif(root, base)))

    def test_refused_then_converted_once_and_kept(self):
        self.check_refused(1)
        failed, logs, root = self.run_convert()                       # looked at, found whole: converted once
        self.assertEqual(failed, 0, logs)
        self.assertIn("ok 2, failed 0, already done 1", self.summary(logs))
        before = core.read_bytes(self.tif(root, "b_01"))
        for opts in ({}, {"force": True}):                            # later runs leave the outputs, with --force too
            failed, logs, _ = self.run_convert(suspect="refuse", **opts)
            self.assertEqual((failed, self.lines(logs, "ERROR ")), (0, []), logs)
            self.assertIn("ok 1, failed 0, already done 2" if opts else "ok 0, failed 0, already done 3", self.summary(logs))
            self.assertEqual(core.read_bytes(self.tif(root, "b_01")), before)
            self.assertEqual(self.record(root, "b_01")["status"], "ok")

    def test_the_same_in_worker_processes(self):
        self.check_refused(2)

    def test_an_output_that_changed_is_set_aside(self):
        _, _, root = self.run_convert()
        with open(self.tif(root, "b_01"), "ab") as fh:
            fh.write(b"x")
        failed, logs, _ = self.run_convert(suspect="refuse")
        self.assertEqual(failed, 1, logs)
        said = self.lines(logs, f"SET ASIDE {FOLDER}/b_01: ")
        self.assertEqual(len(said), 1, logs)
        self.assertIn("this output is not the file that was verified", said[0])
        self.assertTrue(said[0].endswith("it is now in _superseded/"), said[0])      # known issue 448: "PNGs ... are still in png/", and then they were moved
        self.assertEqual(self.record(root, "b_01")["status"], cv.STATUS_REFUSED_SUSPECT)
        self.assertEqual(len(self.aside(root, "b_01")), 1)
        self.assertEqual(self.record(root, "b_02")["status"], "ok")

    def test_an_output_of_the_file_before_it_was_replaced_stays(self):
        self.put("b.czi", self.whole["b.czi"])
        _, _, root = self.run_convert()
        before = core.read_bytes(self.tif(root, "b_01"))
        self.put("b.czi", tc.pixels(500) + b"\0" * 9000)
        failed, logs, _ = self.run_convert(suspect="refuse")
        self.assertEqual(failed, 2, logs)
        self.assertEqual(len([x for x in logs if x.startswith("2 output(s) of an earlier conversion")]), 1, logs)
        self.assertEqual(core.read_bytes(self.tif(root, "b_01")), before)

    def test_a_complete_file_is_not_concerned(self):
        self.put("b.czi", self.whole["b.czi"])
        failed, logs, _ = self.run_convert(suspect="refuse")
        self.assertEqual((failed, self.lines(logs, "convert: LOOK AT")), (0, []), logs)


class TestSecondDecoderThatCannotRead(SourceCase):
    def test_the_reason_is_in_the_log_and_the_series_passes(self):
        why = {"status": "not compared", "passed": None, "reason": "liffile cannot decode this image: cut", "exception": "cut"}
        other = {"status": "not compared", "passed": None, "reason": "no second decoder for .vsi"}
        for got, n in ((why, 3), (other, 0)):
            with mock.patch.object(cv, "second_decoder_check", return_value=got):
                failed, logs, _ = self.run_convert(name=f"out{n}")
            said = [x for x in self.lines(logs, "WARNING ") if "were decoded by Bio-Formats alone" not in x]     # one line for all of them at the end
            self.assertEqual((failed, len(said)), (0, n), logs)
            if n:
                self.assertEqual(said[0], f"WARNING {FOLDER}/a_01: not compared by the second decoder: {why['reason']}")

    def test_a_warning_of_the_second_decoder_is_in_the_log_and_in_the_table(self):
        """.ims: blocks that the file never stored are zeros for both readers, so the comparison passes."""
        from lmproc import report as rp
        got = {"status": "identical", "passed": True, "reason": "", "warning": "4 of the 90 blocks are not stored"}
        with mock.patch.object(cv, "second_decoder_check", return_value=got):
            failed, logs, root = self.run_convert()
        said = self.lines(logs, "WARNING ")
        self.assertEqual((failed, len(said)), (0, 3), logs)
        self.assertEqual(said[0], f"WARNING {FOLDER}/a_01: 4 of the 90 blocks are not stored")
        self.assertEqual(rp._second_decoder_note(self.record(root, "a_01")), got["warning"])

    def test_a_warning_is_said_for_a_series_that_fails_too(self):
        """It can tell why the readers disagree."""
        from lmproc import report as rp
        got = {"status": "MISMATCH", "passed": False, "reason": "1 of 2 differ", "warning": "a block of pixels is missing"}
        with mock.patch.object(cv, "second_decoder_check", return_value=got):
            failed, logs, root = self.run_convert()
        self.assertEqual((failed, self.lines(logs, "WARNING ")[0]), (3, f"WARNING {FOLDER}/a_01: a block of pixels is missing"), logs)
        self.assertEqual(rp._second_decoder_note(self.record(root, "a_01")), "1 of 2 differ; a block of pixels is missing")

    def test_the_reason_why_a_series_was_not_compared_is_a_note(self):
        """For the formats of Zeiss and Olympus. A package that is missing is said once, at the end."""
        for reason, n in (("a picture of the label", 3), ("czifile is not installed", 0), ("switched off by the configuration", 0)):
            got = {"status": "not compared", "passed": None, "reason": reason}
            with mock.patch.object(cv, "second_decoder_check", return_value=got):
                failed, logs, _ = self.run_convert(name=f"note{n}{len(reason)}")
            said = self.lines(logs, "note: ")
            self.assertEqual((failed, len(said)), (0, n), logs)
            self.assertTrue(not n or said[0] == f"note: {FOLDER}/a_01: not compared by the second decoder: {reason}", said)
        got = {"status": "not compared", "passed": None, "reason": "compression 121", "warning": "look at the image"}
        with mock.patch.object(cv, "second_decoder_check", return_value=got):              # a warning does not take its place
            failed, logs, _ = self.run_convert(name="note_and_warning")
        self.assertEqual((failed, len(self.lines(logs, "note: ")), len(self.lines(logs, "WARNING "))), (0, 3, 4), logs)     # the 4th: KNOWN_ISSUES 184

    def test_a_package_that_cannot_be_loaded_does_not_end_the_run(self):
        import sys
        from lmproc import cli

        class Broken:
            def find_spec(self, name, path=None, target=None):
                if name == "oiffile":
                    raise ValueError("numpy.dtype size changed")
        kept, finder = sys.modules.pop("oiffile", None), Broken()
        sys.meta_path.insert(0, finder)
        try:
            with mock.patch.object(cli, "git_tree_sha", return_value="a"), \
                    mock.patch.object(cli, "git_commit_state", return_value=dict(git_commit=None, git_check="", log="")):
                self.assertEqual(cli.collect_versions(self.tmp)["oiffile"], "cannot be loaded (ValueError)")
        finally:
            sys.meta_path.remove(finder)
            if kept:
                sys.modules["oiffile"] = kept

    def test_a_package_that_is_missing_is_said_at_the_end(self):
        """Also on later runs, whose series are already done; and an output of an earlier version is told apart."""
        old = {"status": "not compared", "passed": None, "reason": "no second decoder for .czi"}
        lacks = dict(old, reason="czifile is not installed; to compare the planes of a .czi: pip install czifile")
        equal = {"status": "identical", "passed": True, "reason": ""}
        run = '--steps convert --match "[.](czi)$" --force'
        for name, got, start in (("lacks", lacks, "WARNING convert: 2 file(s) (.czi) are ok without the second decode, because czifile was"),
                                 ("old", old, "convert: note: 2 file(s) (.czi) are ok without the second decode, because an earlier version"),
                                 ("equal", equal, None)):
            with self.subTest(name), mock.patch.object(cv, "second_decoder_check", return_value=got):
                for _ in range(2):
                    _, logs, _ = self.run_convert(name=name, second=True)
                    said = [x for x in logs if "without the second decode" in x]
                    self.assertEqual(len(said), 1 if start else 0, logs)
                    self.assertTrue(not start or said[0].startswith(start) and run in said[0], said)
                self.assertFalse([x for x in self.run_convert(name=name)[1] if "without the second decode" in x])     # switched off

    def test_an_image_made_from_another_file_is_not_said_to_lack_the_second_decode(self):
        """Its source file is refused now (known issue 107), so the advice to convert it again would never help."""
        old = {"status": "not compared", "passed": None, "reason": "no second decoder for .czi"}
        with mock.patch.object(cv, "second_decoder_check", return_value=old):
            self.run_convert(name="named", second=True)
        for named, files in (({"a_01"}, 1), ({"a_01", "b_01"}, 1), ({"a_01", "b_01", "b_02"}, 0)):
            with self.subTest(named), mock.patch.object(cv, "czi_of_other_files", lambda r: r["out_base"] in named):
                _, logs, _ = self.run_convert(name="named", second=True)
                self.assertEqual(len(self.lines(logs, f"WARNING convert: {len(named)} .czi image(s) were made from other files too")), 1, logs)
                said = self.lines(logs, "convert: note: ")
                self.assertEqual([x.split(" are ok")[0] for x in said], [f"convert: note: {files} file(s) (.czi)"] if files else [], logs)

    def test_a_file_of_one_tile_is_not_said_to_lack_the_second_decode(self):
        """It is refused now (known issue 110), with the pictures of its label and overview, which the warning does not name."""
        old = {"status": "not compared", "passed": None, "reason": "no second decoder for .czi"}
        with mock.patch.object(cv, "second_decoder_check", return_value=old):
            self.run_convert(name="tile", second=True)
        for named, files in (({"a_01"}, 1), ({"a_01", "b_01"}, 0)):                          # b_02 stands for a picture of the label
            with self.subTest(named), mock.patch.object(cv, "czi_of_one_tile", lambda rows, _: [r for r in rows if r["out_base"] in named]):
                _, logs, _ = self.run_convert(name="tile", second=True)
                self.assertEqual(len(self.lines(logs, f"WARNING convert: {len(named)} .czi image(s) hold one tile only of a mosaic")), 1, logs)
                said = self.lines(logs, "convert: note: ")
                self.assertEqual([x.split(" are ok")[0] for x in said], [f"convert: note: {files} file(s) (.czi)"] if files else [], logs)


class TestReplacedSource(SourceCase):
    """Issue 55: up to 1.3.0 a re-run compared only the output with its record."""

    def rerun(self, **kw):
        """A second run; also the source files that were read for a SHA-256."""
        read, sha = [], cv.file_sha256

        def counted(p, *a, **k):
            read.append(os.path.basename(str(p)))
            return sha(p, *a, **k)
        with mock.patch.object(cv, "file_sha256", counted):
            failed, logs, root = self.run_convert(**kw)
        return failed, logs, root, [x for x in read if not x.endswith(".ome.tif")]

    def test_a_replaced_file_is_converted_again(self):
        _, _, root = self.run_convert()
        old = self.record(root, "b_01")["source_used_files_sha256"]
        self.put("b.czi", tc.czi(3))                                 # another file of the same name and size
        self.assertEqual(os.path.getsize(self.src("b.czi")), len(self.whole["b.czi"]))
        failed, logs, _, _ = self.rerun()
        self.assertIn("ok 2, failed 0, already done 1", self.summary(logs))
        said = self.lines(logs, f"NOT ACCEPTED AS DONE {FOLDER}/b_0")
        self.assertEqual(len(said), 2, logs)
        self.assertIn(cv.RESUME_SOURCE_CHANGED, said[0])
        self.assertIn(list(old.values())[0], said[0])
        self.assertNotEqual(self.record(root, "b_01")["source_used_files_sha256"], old)
        self.assertEqual(len(self.aside(root, "b_01")), 1)

    def test_the_same_in_worker_processes(self):
        self.run_convert()
        self.put("b.czi", tc.czi(3))
        failed, logs, _ = self.run_convert(n_jobs=2)
        self.assertIn("ok 2, failed 0, already done 1", self.summary(logs))

    def test_a_replaced_file_while_the_table_of_the_hashes_is_locked(self):
        """source_hashes.csv is open in another program or write-protected. Up to 1.4.0 the replaced file counted as the one that was
        converted: "already done", new pictures of the earlier image, exit code 0, and no word about it."""
        locked = mock.patch.object(dd, "add_hash_row", side_effect=PermissionError(13, "Permission denied"))
        _, _, root = self.run_convert()
        old = self.record(root, "b_01")["source_used_files_sha256"]
        self.put("a.czi", self.whole["a.czi"])                       # a new time of change, the same content
        self.put("b.czi", tc.czi(3))
        with locked:
            found = sc.replaced_sources(self.rows(root), os.path.join(root, "_pipeline"), (said := []).append)
        self.assertEqual(sorted(found), [(FOLDER, "b_01"), (FOLDER, "b_02")])
        self.assertEqual(len([x for x in said if "source_hashes.csv cannot be written" in x]), 1, said)
        for n_jobs in (1, 2):
            with self.subTest(n_jobs=n_jobs):
                self.put("b.czi", tc.czi(3))                         # another content each time
                with locked:
                    failed, logs, _ = self.run_convert(n_jobs=n_jobs)
                self.assertEqual(failed, 0, logs)
                self.assertIn("ok 2, failed 0, already done 1", self.summary(logs))
                self.assertEqual(len([x for x in logs if x.startswith("WARNING: ") and "source_hashes.csv cannot be written" in x]), 1, logs)
        self.assertNotEqual(self.record(root, "b_01")["source_used_files_sha256"], old)

    def test_an_unchanged_source_is_not_read(self):
        self.run_convert()
        failed, logs, _, read = self.rerun()
        self.assertIn("ok 0, failed 0, already done 3", self.summary(logs))
        self.assertEqual(read, [])

    def test_a_new_time_and_the_same_content_is_read_once(self):
        self.run_convert()
        self.put("b.czi", self.whole["b.czi"])
        failed, logs, _, read = self.rerun()
        self.assertIn("ok 0, failed 0, already done 3", self.summary(logs))
        self.assertEqual(read, ["b.czi"])
        self.assertEqual(self.rerun()[3], [])                                 # the digest is in source_hashes.csv

    def test_force_reads_a_source_that_was_replaced_by_one_of_the_same_size_and_time(self):
        """No later run can see such a file. --force converts it, and the record holds the SHA-256 of what was read."""
        for n_jobs in (1, 2):
            with self.subTest(jobs=n_jobs):
                self.put("b.czi", self.whole["b.czi"])
                name = f"o{n_jobs}"
                _, _, root = self.run_convert(name)
                st, data = os.stat(self.src("b.czi")), bytearray(self.whole["b.czi"])
                data[200] ^= 1                                                # inside the file header, not looked at
                with open(self.src("b.czi"), "wb") as fh:
                    fh.write(data)
                os.utime(self.src("b.czi"), ns=(st.st_atime_ns, st.st_mtime_ns))
                failed, logs, _ = self.run_convert(name)
                self.assertIn("ok 0, failed 0, already done 3", self.summary(logs))
                failed, logs, _ = self.run_convert(name, n_jobs, force=True)
                self.assertIn("ok 3, failed 0, already done 0", self.summary(logs))
                now = cv.file_sha256(self.src("b.czi"))
                for base in ("b_01", "b_02"):
                    self.assertEqual(list(self.record(root, base)["source_used_files_sha256"].values()), [now])
                rows = pd.read_csv(os.path.join(root, "_pipeline", "source_hashes.csv"))
                self.assertEqual(rows[rows.path == self.src("b.czi")].sha256.tolist()[1:], [now])     # one row more
                self.assertEqual(int((rows.path == self.src("a.czi")).sum()), 1)                    # the same file: none
                failed, logs, _ = self.run_convert(name)
                self.assertIn("ok 0, failed 0, already done 3", self.summary(logs))

    def test_a_moved_archive_is_not_read(self):
        """The same files under another source root, with their times: the digests of the old paths are used."""
        def rows(folder):
            out = self.rows(os.path.join(self.tmp, "out"))
            for r in out:
                r["root"] = os.path.join(self.tmp, folder)
                r["rel"] = os.path.basename(r["path"])
                r["path"] = os.path.join(r["root"], r["rel"])
            return out
        self.run_convert(rows=rows("src"))
        os.rename(os.path.join(self.tmp, "src"), os.path.join(self.tmp, "moved"))
        failed, logs, _, read = self.rerun(rows=rows("moved"))
        self.assertIn("ok 0, failed 0, already done 3", self.summary(logs))
        self.assertEqual(read, [])
        with open(os.path.join(self.tmp, "moved", "a.czi"), "wb") as fh:      # and a file replaced there is noticed
            fh.write(tc.czi(1))
        failed, logs, _, read = self.rerun(rows=rows("moved"))
        self.assertIn("ok 1, failed 0, already done 2", self.summary(logs))

    def windows_archive(self, name="out"):
        """An archive as `convert` leaves it on Windows, read here: the paths of the records are those of Windows."""
        def rows(root):
            return [dict(r, root=os.path.join(self.tmp, "src"), rel=os.path.basename(r["path"])) for r in self.rows(root)]
        root = os.path.join(self.tmp, name)
        self.assertEqual(self.run_convert(name=name, rows=rows(root), policy="convert")[0], 0)
        for base in ("a_01", "b_01", "b_02"):
            r = self.record(root, base)
            r["source"] = "D:\\archive\\src\\" + os.path.basename(r["source"])
            r["source_used_files_sha256"] = {"D:\\archive\\src\\" + os.path.basename(p): sha
                                             for p, sha in r["source_used_files_sha256"].items()}
            with open(os.path.join(root, FOLDER, "meta", base + ".conversion.json"), "w", encoding="utf8") as fh:
                json.dump(r, fh)
        return root, rows(root)

    def test_a_record_of_windows_and_a_source_that_was_replaced(self):
        root, rows = self.windows_archive()
        failed, logs, _ = self.run_convert(rows=rows)
        self.assertIn("ok 0, failed 0, already done 3", self.summary(logs))          # nothing changed: nothing is done
        self.put("a.czi", tc.czi(3))
        failed, logs, _ = self.run_convert(rows=rows)
        self.assertIn("ok 1, failed 0, already done 2", self.summary(logs))
        self.assertIn(cv.RESUME_SOURCE_CHANGED, self.lines(logs, f"NOT ACCEPTED AS DONE {FOLDER}/a_01")[0])

    def test_another_file_with_the_same_output_name(self):
        """Two runs, each with a catalogue of its own, and one output_root: the second image replaced the first without a WARNING (known issue 462)."""
        root = os.path.join(self.tmp, "one")
        rows = [dict(r, root=os.path.join(self.tmp, "src"), rel=os.path.basename(r["path"])) for r in self.rows(root)]
        self.assertEqual(self.run_convert(name="one", rows=rows)[0], 0)
        first, second = self.src("a.czi"), os.path.join(self.tmp, "src", "disk2", "a.czi")
        self.put(os.path.join("disk2", "a.czi"), tc.czi(7))
        other = [dict(r, path=second) if r["path"] == first else r for r in rows]
        _, logs, _ = self.run_convert(name="one", rows=other)
        self.assertIn(f"{cv.TWO_SOURCES}: {first};", self.lines(logs, f"NOT ACCEPTED AS DONE {FOLDER}/a_01")[0])
        said = self.lines(logs, "WARNING ")
        self.assertEqual(len(said), 1, logs)
        self.assertIn(f"two source files have this output name, {first} and {second}. The image", said[0])
        os.remove(second)          # the first file is away: it can be another image, or the same file, moved and saved again (known issue 674)
        self.put(os.path.join("disk2", "a.czi"), tc.czi(8))
        os.remove(first)
        r = self.record(root, "a_01")
        r["source"], r["source_used_files_sha256"] = first, {first: "0" * 64}
        with open(os.path.join(root, FOLDER, "meta", "a_01.conversion.json"), "w", encoding="utf8") as fh:
            json.dump(r, fh)
        _, logs, _ = self.run_convert(name="one", rows=other)
        said = self.lines(logs, "WARNING ")
        self.assertEqual((len(self.lines(logs, "NOT ACCEPTED")), len(said)), (1, 1), logs)
        self.assertIn(f"was made of {first}; converted again" if "; converted again" in said[0] else f"was made of {first}, which is not there now", said[0])

    def test_a_record_of_windows_and_a_source_that_was_cut_short(self):
        self.put("a.czi", self.whole["a.czi"][:-30])                                  # as 1.3.0 converted it
        root, rows = self.windows_archive()
        failed, logs, _ = self.run_convert(rows=rows)
        self.assertEqual(failed, 1, logs)
        self.assertEqual(self.record(root, "a_01")["status"], cv.STATUS_REFUSED_SOURCE)
        self.assertEqual(len(self.lines(logs, f"SET ASIDE {FOLDER}/a_01")), 1, logs)
        self.assertFalse(os.path.exists(self.tif(root, "a_01")))

    def test_the_files_beside_the_main_file_in_a_record_of_windows(self):
        row = core.two_channel_row(self.tmp)
        row["path"] = self.src("v.vsi")
        for home in ("D:\\archive", "\\\\server\\share\\archive", "//server/share/archive"):        # as the configuration gives it
            core.write_record(row, status="ok", source=home + "\\v.vsi", source_series=0, source_used_files_sha256={
                home + "\\v.vsi": "1", home + "\\_v_\\stack1\\frame_t_0.ets": "2"})
            self.assertEqual(cv.recorded_sources(row), {
                self.src("v.vsi"): (home + "\\v.vsi", "1"),
                os.path.join(self.tmp, "src", "_v_", "stack1", "frame_t_0.ets"):
                    (home + "\\_v_\\stack1\\frame_t_0.ets", "2")})

    def test_a_source_that_is_gone_or_a_record_without_digests_leaves_the_series_done(self):
        _, _, root = self.run_convert()
        os.unlink(self.src("a.czi"))
        r = self.record(root, "b_01")
        r["source_used_files_sha256"] = {}
        with open(os.path.join(root, FOLDER, "meta", "b_01.conversion.json"), "w", encoding="utf8") as fh:
            json.dump(r, fh)
        self.put("b.czi", tc.czi(3))
        failed, logs, _, _ = self.rerun()
        self.assertEqual(failed, 0, logs)
        self.assertIn("ok 1, failed 0, already done 2", self.summary(logs))   # b_02 has digests

    def test_an_ets_file_of_a_vsi_that_was_replaced(self):
        row = core.two_channel_row(self.tmp)
        row["path"] = self.src("v.vsi")
        self.put("v.vsi", b"II*\0" + tc.pixels(50))
        self.put("_v_/stack1/frame_t_0.ets", tc.ets())
        ets = os.path.join(self.tmp, "src", "_v_", "stack1", "frame_t_0.ets")
        core.write_record(row, status="ok", source=row["path"], source_series=0, source_used_files_sha256={
            row["path"]: cv.file_sha256(row["path"]), ets: cv.file_sha256(ets)})
        self.assertEqual(cv.source_state(row, lambda *a: None, cv.file_sha256)[0], "same")
        self.put("_v_/stack1/frame_t_0.ets", tc.ets())
        state, why = cv.source_state(row, lambda *a: None, cv.file_sha256)
        self.assertEqual(state, "changed")
        self.assertIn("frame_t_0.ets", why)
        os.unlink(ets)
        self.assertEqual(cv.source_state(row, lambda *a: None, cv.file_sha256)[0], "not compared")

    def test_a_replaced_file_is_found_beside_a_recorded_file_that_is_gone(self):
        """Three recorded files; the first or the second is not there any more and the last was replaced."""
        row = core.two_channel_row(self.tmp)
        row["path"] = self.src("v.vsi")
        self.put("v.vsi", b"II*\0" + tc.pixels(50))
        names = ["_v_/stack1/frame_t_0.ets", "_v_/stack2/frame_t_0.ets"]
        for n in names:
            self.put(n, tc.ets())
        files = [row["path"]] + [self.src(n) for n in names]
        core.write_record(row, status="ok", source=row["path"], source_series=0,
                          source_used_files_sha256={p: cv.file_sha256(p) for p in files})
        self.put(names[1], tc.ets())
        for gone in (names[0], "v.vsi"):
            with self.subTest(gone=gone):
                kept = self.src(gone) + ".kept"
                os.rename(self.src(gone), kept)
                state, why = cv.source_state(row, lambda *a: None, cv.file_sha256)
                os.rename(kept, self.src(gone))
                self.assertEqual(state, "changed", why)
                self.assertIn(os.path.join("stack2", "frame_t_0.ets"), why)
        self.put(names[1], tc.ets())                                         # nothing differs: as before
        core.write_record(row, status="ok", source=row["path"], source_series=0,
                          source_used_files_sha256={p: cv.file_sha256(p) for p in files})
        os.unlink(self.src(names[0]))
        state, why = cv.source_state(row, lambda *a: None, cv.file_sha256)
        self.assertEqual(state, "not compared")
        self.assertIn(os.path.join("stack1", "frame_t_0.ets"), why)


class TestSourceChangedBetweenSteps(SourceCase):
    """lmproc/source_change.py (since 1.4.1): catalog, convert and the later steps belong to one state of a source file."""

    def stamped(self, root):
        rows = self.rows(root)
        for r in rows:
            r["source_stamp"] = sc.stamp(r["path"])
        return rows

    def test_a_file_changed_after_catalog_is_not_converted(self):
        for n_jobs in (1, 2):
            with self.subTest(jobs=n_jobs):
                self.put("b.czi", self.whole["b.czi"])
                rows = self.stamped(os.path.join(self.tmp, f"o{n_jobs}"))
                self.put("b.czi", tc.czi(3))                          # one day later, the same size
                failed, logs, root = self.run_convert(f"o{n_jobs}", rows=rows, n_jobs=n_jobs)
                self.assertIn("ok 1, failed 2, already done 0", self.summary(logs))
                self.assertEqual(failed, 2)
                self.assertTrue(any("changed after the step catalog read it" in x and "2 series not converted" in x for x in logs), logs)
                self.assertFalse(os.path.exists(self.tif(root, "b_01")))
                self.assertEqual(self.record(root, "b_01")["status"], cv.STATUS_FAILED_NOT_CONVERTED)
                failed, logs, _ = self.run_convert(f"o{n_jobs}", rows=self.stamped(root), n_jobs=n_jobs)      # catalog has run again
                self.assertIn("ok 2, failed 0, already done 1", self.summary(logs))

    def test_the_earlier_image_is_kept_aside_and_a_file_that_did_not_change_is_done(self):
        rows = self.stamped(os.path.join(self.tmp, "out"))
        _, _, root = self.run_convert(rows=rows)
        before = core.read_bytes(self.tif(root, "b_01"))
        self.put("b.czi", tc.czi(3))
        failed, logs, _ = self.run_convert(rows=rows)
        self.assertIn("ok 0, failed 2, already done 1", self.summary(logs))
        self.assertEqual([core.read_bytes(p) for p in self.aside(root, "b_01")], [before])
        self.assertEqual(self.record(root, "b_01")["status"], cv.STATUS_FAILED_NOT_CONVERTED)
        failed, logs, _ = self.run_convert(rows=self.stamped(root))
        self.assertIn("ok 2, failed 0, already done 1", self.summary(logs))
        self.assertEqual(len(self.aside(root, "b_01")), 1)

    def test_what_counts_as_changed(self):
        p, t = self.src("a.czi"), 1_900_000_000 * 10 ** 9
        os.utime(p, ns=(t, t))
        seen = sc.stamp(p)
        self.assertEqual(sc.changed_since_catalog(p, seen), "")
        for seconds, changed in ((1, False), (2, False), (5, True), (3600, False), (-3600, False), (3601, False), (1800, True), (7200, True)):
            with self.subTest(seconds=seconds):
                os.utime(p, ns=(t, t + seconds * 10 ** 9))
                self.assertEqual(bool(sc.changed_since_catalog(p, seen)), changed)
        os.utime(p, ns=(t, t))
        for then in (None, float("nan"), "", "of another kind"):              # a catalogue of 1.4.0 or earlier has no stamp
            self.assertEqual(sc.changed_since_catalog(p, then), "")
        with open(p, "ab") as fh:
            fh.write(b"0")
        os.utime(p, ns=(t, t))
        self.assertIn("run catalog", sc.changed_since_catalog(p, seen))
        self.assertEqual(sc.stamp(p + ".gone"), "")

    def test_the_further_files_of_a_long_oir_count_too(self):
        """KNOWN_ISSUES 265: up to 1.4.1 a file `long_00001` that was changed, added or taken away between `catalog` and `convert` was not noticed."""
        p, part = self.src("long.oir"), self.src("long_00001")
        for x in (p, part):
            with open(x, "wb") as fh:
                fh.write(b"abc")
        seen, old = sc.stamp(p), sc.stamp(p).split("+")[0]
        self.assertTrue(seen.startswith(old + "+1:3@"), seen)
        self.assertEqual(sc.changed_since_catalog(p, seen), "")
        with open(part, "ab") as fh:
            fh.write(b"d")
        self.assertIn("run catalog", sc.changed_since_catalog(p, seen))
        self.assertEqual(sc.changed_since_catalog(p, old), "")            # the catalogue of 1.4.1 says nothing of them
        os.remove(part)
        self.assertIn("run catalog", sc.changed_since_catalog(p, seen))
        alone = sc.stamp(p)
        self.assertTrue(alone.endswith("+0:0@0"), alone)
        with open(part, "wb") as fh:                                      # one that came after `catalog`
            fh.write(b"abc")
        self.assertIn("run catalog", sc.changed_since_catalog(p, alone))
        self.assertEqual(sc.changed_since_catalog(p + ".gone", seen), "")

    def test_the_pixel_files_of_a_vsi_count(self):
        self.put("v.vsi", b"v" * 50)
        names = [os.path.join("_v_", f"stack{k}", "frame_t_0.ets") for k in (1, 2)]
        for n in names:
            self.put(n, tc.ets())
        seen = sc.stamp(self.src("v.vsi"))
        self.assertEqual(sc.changed_since_catalog(self.src("v.vsi"), seen), "")
        self.put(names[0], tc.ets())
        self.assertIn("run catalog", sc.changed_since_catalog(self.src("v.vsi"), seen))
        seen = sc.stamp(self.src("v.vsi"))
        os.unlink(self.src(names[1]))
        self.assertIn("run catalog", sc.changed_since_catalog(self.src("v.vsi"), seen))

    def test_another_image_under_the_number(self):
        row = dict(series=1, name="Series002", size_x=64, size_y=48, size_z=1, size_c=3, size_t=1)
        info = {k: v for k, v in row.items() if k != "series"}
        self.assertEqual(sc.other_image(info, row), "")
        self.assertEqual(sc.other_image(dict(info, name="Series002 "), row), "")
        self.assertEqual(sc.other_image(info, dict(row, name=float("nan"))), "")                          # no name in one of them
        self.assertEqual(sc.other_image({"name": "Series002"}, row), "")                                  # no sizes known
        for kw in (dict(name="Series001"), dict(size_x=65), dict(size_c=2), dict(size_t=4)):
            with self.subTest(**kw):
                self.assertIn("run catalog", sc.other_image(dict(info, **kw), row))

    def test_a_replaced_file_is_found_before_the_later_steps(self):
        _, _, root = self.run_convert()
        wd, rows, logs = os.path.join(root, "_pipeline"), self.rows(root), []
        self.assertEqual(sc.replaced_sources(rows, wd, logs.append), {})
        self.assertEqual(logs, [])                                             # nothing is read when nothing is new
        self.put("b.czi", self.whole["b.czi"])                                 # a new time, the same content
        self.assertEqual(sc.replaced_sources(rows, wd, logs.append), {})
        self.assertEqual(len(logs), 1)
        self.assertEqual(sc.replaced_sources(rows, wd, logs.append), {})
        self.assertEqual(len(logs), 1)                                         # its SHA-256 is known from now on
        self.put("b.czi", self.whole["b.czi"][:-40])                           # cut short: convert keeps the image of the whole file
        self.assertEqual(sc.replaced_sources(rows, wd, logs.append), {})
        self.put("b.czi", tc.czi(3))
        self.assertEqual(sorted(sc.replaced_sources(rows, wd, logs.append)), [(FOLDER, "b_01"), (FOLDER, "b_02")])
        os.unlink(self.src("b.czi"))                                           # an archive without its source files stays in use
        self.assertEqual(sc.replaced_sources(rows, wd, logs.append), {})

    def test_a_source_that_cannot_be_read_or_is_incomplete_now_is_named(self):
        """Known issue 280: the image of the earlier conversion was drawn, with exit code 0 and without a word."""
        _, _, root = self.run_convert()
        wd, rows, real = os.path.join(root, "_pipeline"), self.rows(root), cv.file_sha256
        self.put("a.czi", tc.czi(4))
        self.put("b.czi", self.whole["b.czi"][:-40])

        def held(path, *a):
            if path == self.src("a.czi"):
                raise PermissionError(13, "Permission denied", path)
            return real(path, *a)
        with mock.patch.object(cv, "file_sha256", held):
            self.assertEqual(sc.replaced_sources(rows, wd, (said := []).append), {})
            found = [x for x in said if x.startswith("WARNING")]
            self.assertEqual(len(found), 2, said)
            self.assertRegex(found[0], r"a source file is there but cannot be read: .*1 image\(s\).*: \S+/a_01$")
            for its, n in (({"a_01"}, 0), ({"b_01", "b_02"}, 1)):              # `convert` has named the first; it never saw the second, which --match left out
                sc.replaced_sources(rows, wd, (said_now := []).append, read={}, said={(str(r["out_folder"]), str(r["out_base"])) for r in rows if r["out_base"] in its})
                self.assertEqual(sum("cannot be read" in x for x in said_now), n, said_now)
            self.assertRegex(found[1], r"the source file of 2 image\(s\) is another file now, and an incomplete one.*: \S+/b_01, \S+/b_02$")
            os.unlink(self.src("a.czi"))                                      # not there: an archive that was put away, as before
            sc.replaced_sources(rows, wd, (said := []).append)
            self.assertNotIn("cannot be read", " ".join(said))

    def test_a_file_of_the_same_relative_path_in_another_source_folder(self):
        """Up to 1.4.0 render, analyse and report took the image of src/b.czi for that of second/b.czi: the relative path was the same."""
        def rows(folder):
            out = self.rows(os.path.join(self.tmp, "out"))
            for r in out:
                r.update(root=os.path.join(self.tmp, folder), rel=os.path.basename(r["path"]), channels=channels)
                r["path"] = os.path.join(r["root"], r["rel"])
            return out
        channels = json.dumps([dict(index=c, name=f"c{c}", role="FL", colour="green") for c in range(2)])
        failed, _, root = self.run_convert(rows=rows("src"))
        self.assertEqual(failed, 0)
        wd, second = os.path.join(root, "_pipeline"), os.path.join(self.tmp, "second")
        shutil.copytree(os.path.join(self.tmp, "src"), second)                 # with the times of the files
        self.assertEqual(sc.replaced_sources(rows("second"), wd, self.fail), {})
        with open(os.path.join(second, "b.czi"), "wb") as fh:
            fh.write(tc.czi(3))                                                # the same name and size, another image
        core.write_catalog(wd, rows("second"))
        cfg, logs = dict(core.template_cfg(self.tmp), output_root=root, work_dir=wd), []
        cli.run_steps(core.ns(), cfg, wd, ["render"], core.VERSIONS, lambda *x, at=None: logs.append(" ".join(str(i) for i in x)))
        said = [x for x in logs if x.startswith("WARNING: the source file of 2 image(s) is not the file that was converted")]
        self.assertEqual(len(said), 1, logs)
        self.assertIn(f"{FOLDER}/b_01, {FOLDER}/b_02", said[0])
        self.assertEqual({f[:4] for f in os.listdir(os.path.join(root, FOLDER, "png")) if f.endswith(".png")}, {"a_01"})

    def test_the_report_does_not_show_the_image_of_the_earlier_file(self):
        _, _, root = self.run_convert()
        wd = os.path.join(root, "_pipeline")
        self.put("b.czi", tc.czi(3))
        logs = []
        with mock.patch("lmproc.report.build_reports", return_value={"series_failed": 0}) as build:
            cli.run_steps(core.ns(), dict(core.CONVERT_CFG, output_root=root, config_dir=root), wd, ["report"], core.VERSIONS,
                          lambda *x, at=None: logs.append(" ".join(str(i) for i in x)))
        said = [x for x in logs if x.startswith("WARNING: the source file of 2 image(s)")]
        self.assertEqual(len(said), 1, logs)
        self.assertIn(f"{FOLDER}/b_01, {FOLDER}/b_02", said[0])
        table = sc.mark(report.read_catalog_csv(os.path.join(wd, "catalog_series.csv")), build.call_args.kwargs["replaced"])
        self.assertEqual({d["_row"]["out_base"]: d["status"] for d in report._load_reports(table)},
                         {"a_01": "ok", "b_01": cv.STATUS_RECORD_OF_ANOTHER, "b_02": cv.STATUS_RECORD_OF_ANOTHER})


class TestMovedAsideInTheSameSecond(unittest.TestCase):
    def test_every_file_is_kept(self):
        class Noon(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2030, 1, 1, 12, tzinfo=tz)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(cv, "dt", types.SimpleNamespace(datetime=Noon, timezone=dt.timezone)):
            p, kept = os.path.join(tmp, "x.conversion.json"), []
            for text in "abc":
                with open(p, "w", encoding="utf8") as fh:
                    fh.write(text)
                kept.append(cv.move_aside(p))
            self.assertEqual([os.path.basename(k) for k in kept],
                             [f"20300101T120000Z{n}__x.conversion.json" for n in ("", "_2", "_3")])
            self.assertEqual([core.read_bytes(k) for k in kept], [b"a", b"b", b"c"])


class TestFailedFolder(unittest.TestCase):
    """Issue 53: x.lsm and x.FAILED.lsm in one folder. Up to 1.3.0 the failed file of x was x.FAILED.ome.tif."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = d.name
        self.x, self.other = core.two_channel_row(self.tmp, "x"), core.two_channel_row(self.tmp, "x.FAILED")
        self.other["path"] = "source.FAILED.vsi"
        self.failed = os.path.join(self.tmp, FOLDER, "tif", "_failed", "x.ome.tif")

    def test_the_output_of_the_other_source_stays_in_either_order(self):
        for first_x in (True, False):
            with self.subTest(x_first=first_x):
                for row, passes in ((self.x, False), (self.other, True))[::1 if first_x else -1]:
                    core.fake_convert(row, bf_passes=passes)
                good = core.read_bytes(self.other["out_tif"])
                rec = core.read_bytes(os.path.join(self.tmp, FOLDER, "meta", "x.FAILED.conversion.json"))
                self.assertEqual(json.loads(rec)["status"], "ok")
                self.assertEqual(json.loads(rec)["output_sha256"], cv.file_sha256(self.other["out_tif"]))
                self.assertTrue(os.path.exists(self.failed))
                self.assertFalse(os.path.exists(self.x["out_tif"]))
                rep = core.fake_convert(self.x)                               # x passes now
                self.assertEqual((rep["status"], os.path.exists(self.failed)), ("ok", False))
                self.assertEqual(core.read_bytes(self.other["out_tif"]), good)
                kept = os.listdir(os.path.join(os.path.dirname(self.failed), "_superseded"))
                self.assertEqual([k.split("__")[1] for k in kept], ["x.ome.tif"])
                shutil.rmtree(os.path.join(self.tmp, FOLDER))
                self.setUp()

    def test_the_failed_file_of_1_3_0_is_moved_aside_only_when_the_record_names_it(self):
        old = self.other["out_tif"]
        named = dict(status="FAILED_VERIFICATION", output=old)
        cases = {"the record names it": (named, None, True),
                 "written on Windows": (dict(named, output="out\\tif\\x.FAILED.ome.tif"), None, True),
                 "a source of that name has a record": (named, dict(status="ok", output=old), False),
                 "the record names another file": (dict(status="ok", output=self.x["out_tif"]), None, False),
                 "no record": (None, None, False)}
        for name, (mine, others, moved) in cases.items():
            with self.subTest(name):
                with open(old, "wb") as fh:
                    fh.write(b"failed")
                for row, rec in ((self.x, mine), (self.other, others)):
                    p = os.path.join(self.tmp, FOLDER, "meta", row["out_base"] + ".conversion.json")
                    if rec:
                        core.write_record(row, **rec)
                    elif os.path.exists(p):
                        os.unlink(p)
                self.assertEqual(core.fake_convert(self.x)["status"], "ok")
                self.assertEqual(os.path.exists(old), not moved)

    def test_a_name_that_the_catalogue_gives_to_a_series_is_not_the_failed_file_of_1_3_0(self):
        """Another worker has put the output of x.FAILED in place and not yet written its record."""
        old = self.other["out_tif"]
        with open(old, "wb") as fh:
            fh.write(b"verified output of the other series")
        core.write_record(self.x, status="FAILED_VERIFICATION", output=old)
        self.assertEqual(cv.failed_path_1_3_0(self.x), old)                  # nothing known of the catalogue: as before
        self.assertEqual(cv.failed_path_1_3_0(self.x, {cv.path_key(self.x["out_tif"])}), old)
        self.assertIsNone(cv.failed_path_1_3_0(self.x, {cv.path_key(old)}))


class TestFailedFileOf130BesideASeriesOfThatName(SourceCase):
    """The convert step knows the catalogue: x has the record of a failed check of 1.3.0, and the file under the
    name of that failed file is the output of the series x.FAILED, in place before its record is written."""

    def test_the_convert_step_leaves_the_output_of_the_other_series(self):
        for n_jobs in (1, 2):
            with self.subTest(jobs=n_jobs):
                root = os.path.join(self.tmp, f"o{n_jobs}")
                rows = self.rows(root)[:2]
                for r, base in zip(rows, ("x", "x.FAILED")):
                    r.update(out_base=base, out_tif=self.tif(root, base))
                good = b"verified output of the other series"
                with open(rows[1]["out_tif"], "wb") as fh:
                    fh.write(good)
                core.write_record(rows[0], status="FAILED_VERIFICATION", output=rows[1]["out_tif"])
                failed, logs, _ = self.run_convert(f"o{n_jobs}", n_jobs, rows=rows, match_base="^x$")
                self.assertEqual(failed, 0, logs)
                self.assertEqual(self.record(root, "x")["status"], "ok")
                self.assertEqual(core.read_bytes(rows[1]["out_tif"]), good)
                self.assertEqual(self.aside(root, "x.FAILED"), [])
                self.assertNotIn(cv.CATALOGUE_OUTPUTS, json.dumps(self.record(root, "x")))


class TestReportColumns(unittest.TestCase):
    def report_of(self, tmp, bases, **more):
        """(cfg, rows, summary) of a report on one series per name; `more` goes into each row of the catalogue."""
        from lmproc import report as rp
        cfg = core.template_cfg(tmp)
        rows = []
        for b in bases:
            r = core.two_channel_row(cfg["output_root"], b)
            r.update(path=os.path.join("R", b + ".lif"), size_x=8, size_y=8, size_z=1, size_c=1, size_t=1,
                     pixel_type="uint16", ext=".lif", series_class="raw", rel=b + ".lif", root="R", session="s",
                     physical_size_x_um=0.5, physical_size_z_um=float("nan"), acq_local_date="2030-01-01",
                     date_source="metadata", date_status="ok", construct_window="", naming_status="CONFIRMED", **more)
            rows.append(r)
        core.write_catalog(cfg["work_dir"], rows)
        pd.DataFrame([dict(path=r["path"], file_class="raw", bytes=1, payload_bytes=1, reason="", converted_copy="")
                      for r in rows]).to_csv(os.path.join(cfg["work_dir"], "catalog_files.csv"), index=False)
        return cfg, rows, lambda: rp.build_reports(cfg, core.VERSIONS, log=lambda *x: None)

    def test_a_catalogue_in_which_every_series_is_held(self):
        """The report has its tables, with the same columns, and does not end in a traceback."""
        from lmproc import report as rp
        with tempfile.TemporaryDirectory() as tmp:
            cfg, _, report = self.report_of(tmp, ("a", "b"), action="hold:PATH_TOO_LONG")
            s = report()
            self.assertEqual((s["series_converted_ok"], s["series_failed"], s["series_not_run"]), (0, 0, 0))
            for name, columns in (("conversion_log.csv", rp.LOG_COLUMNS), ("worked_up_images.csv", rp.WORKED_UP_COLUMNS)):
                t = pd.read_csv(os.path.join(cfg["work_dir"], "reports", name))
                self.assertEqual((len(t), list(t.columns)), (0, columns))
        with tempfile.TemporaryDirectory() as tmp:                           # the columns of a table with rows
            cfg, _, report = self.report_of(tmp, ("a",))
            report()
            for name, columns in (("conversion_log.csv", rp.LOG_COLUMNS),
                                  ("worked_up_images_not_ok.csv", rp.WORKED_UP_COLUMNS)):
                t = pd.read_csv(os.path.join(cfg["work_dir"], "reports", name))
                self.assertEqual((len(t), list(t.columns)), (1, columns))

    def test_an_archive_that_was_converted_in_another_place(self):
        """The tables name the files where they are; the names of the tables of `render` keep their zeros."""
        with tempfile.TemporaryDirectory() as tmp:
            cfg, rows, report = self.report_of(tmp, ("001", "002"))
            core.write_record(rows[0], status="ok", output="D:\\out\\S\\tif\\001.ome.tif")
            open(rows[0]["out_tif"], "wb").close()
            core.write_record(rows[1], status="FAILED_VERIFICATION", output="/old/out/S/tif/_failed/002.ome.tif")
            pd.DataFrame([dict(base="001", png="x.png")]).to_csv(os.path.join(cfg["work_dir"], "scale_bars.csv"), index=False)
            report()
            rep = os.path.join(cfg["work_dir"], "reports")
            t = pd.read_csv(os.path.join(rep, "conversion_log.csv"), dtype=str)
            self.assertEqual(list(t.ome_tiff), [rows[0]["out_tif"], os.path.join(
                os.path.dirname(rows[1]["out_tif"]), "_failed", "002.ome.tif")])
            t = pd.read_csv(os.path.join(rep, "worked_up_images.csv"), dtype=str)
            self.assertEqual(list(t.ome_tiff), [os.path.relpath(rows[0]["out_tif"], cfg["output_root"])])
            self.assertEqual(list(pd.read_csv(os.path.join(rep, "scale_bars.csv"), dtype=str).base), ["001"])

    def test_the_table_of_the_conversions_names_the_check_and_the_reason_of_the_second_decoder(self):
        from lmproc import report as rp
        with tempfile.TemporaryDirectory() as tmp:
            cfg = core.template_cfg(tmp)
            rows = []
            for b in ("whole", "part", "zeros", "refused", "old", "older"):
                r = core.two_channel_row(cfg["output_root"], b)
                r.update(path=os.path.join("R", b + ".lif"), size_x=8, size_y=8, size_z=1, size_c=1, size_t=1,
                         pixel_type="uint16", ext=".lif", series_class="raw", rel=b + ".lif", root="R", session="s",
                         physical_size_x_um=0.5, physical_size_z_um=float("nan"), acq_local_date="2030-01-01",
                         date_source="metadata", construct_window="", naming_status="CONFIRMED")
                rows.append(r)
            ok = dict(status="ok", output_bytes=1, uncompressed_bytes=2)
            sd = {"second_decoder": {"status": "not compared", "reason": "liffile could not read the image"}}
            core.write_record(rows[0], **ok, source_check={"outcome": "complete", "reason": "3 blocks", "warning": ""})
            core.write_record(rows[1], **ok, verification=sd,
                              source_check={"outcome": "incomplete", "reason": "30 bytes missing", "warning": ""})
            core.write_record(rows[2], **ok, source_check={"outcome": "ends in zeros", "reason": "3", "warning": "zeros"})
            core.write_record(rows[3], status=cv.STATUS_REFUSED_SOURCE, reason="r",
                              source_check={"outcome": "incomplete", "reason": "cut", "warning": ""})
            core.write_record(rows[4], **ok)                                 # records of 1.3.0; "old" was looked at again
            core.write_record(rows[5], **ok)
            for k in (0, 1, 2, 4, 5):                                        # only a series whose OME-TIFF is there
                core.stand_in(rows[k], 1)                                # counts as converted ok
            os.makedirs(cfg["work_dir"], exist_ok=True)
            cli.write_source_checks(os.path.join(cfg["work_dir"], "source_checks.csv"),
                                    [dict(path=rows[k]["path"], outcome="ends in zeros", reason="3", warning="zeros now")
                                     for k in (0, 4)])
            core.write_catalog(cfg["work_dir"], rows)
            pd.DataFrame([dict(path=r["path"], file_class="raw", bytes=1, payload_bytes=1, reason="",
                               converted_copy="") for r in rows]).to_csv(
                os.path.join(cfg["work_dir"], "catalog_files.csv"), index=False)
            s = rp.build_reports(cfg, core.VERSIONS, log=lambda *x: None)
            self.assertEqual((s["series_converted_ok"], s["series_failed"]), (5, 1))
            self.assertEqual(s["source_check_of_series_converted_ok"],
                             {"complete": 1, "ends_in_zeros": 2, "not_closed": 0, "incomplete": 1, "not_checked": 0,
                              "not_recorded": 1})
            with open(os.path.join(cfg["work_dir"], "reports", "METHODS_batch_conversion.md"), encoding="utf-8") as fh:
                self.assertIn("TODO: 3 of the 5 verified OME-TIFFs come from source files that end in zeros (2), were not "
                              "closed by the program that recorded them (0) or are incomplete or cannot be read as they are (1).", fh.read())
            whole = rp.methods_text({**s, "source_check_of_series_converted_ok": {"complete": 5}}, cfg)
            self.assertNotIn("end in zeros", whole)
            self.assertNotIn("was not checked for", whole)
            self.assertIn("Note: whether the source file is complete was not checked for 3 of the 5 verified OME-TIFFs",            # since 1.4.2
                          rp.methods_text({**s, "source_check_of_series_converted_ok": {"complete": 2, "not_checked": 2, "not_recorded": 1}}, cfg))
            t = pd.read_csv(os.path.join(cfg["work_dir"], "reports", "conversion_log.csv"), keep_default_na=False)
            self.assertEqual({r.image: (r.source_check, r.source_check_note) for r in t.itertuples()},
                             {"whole": ("complete", ""), "part": ("incomplete", "30 bytes missing"),
                              "zeros": ("ends in zeros", "zeros"), "refused": ("incomplete", "cut"),
                              "old": ("ends in zeros", "zeros now"), "older": ("", "")})
            self.assertEqual(dict(zip(t.image, t.second_decoder_reason))["part"], "liffile could not read the image")


if __name__ == "__main__":
    unittest.main()
