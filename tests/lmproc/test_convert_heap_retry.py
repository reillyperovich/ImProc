# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""convert: a series that fails with java.lang.OutOfMemoryError (lmproc/jobs.py, convert_file).

What is tested:
  - the series is converted once more in the same run, after the source was closed and opened again; when it
    passes, it is counted as ok, run.log has a RETRY line with the reason and the summary line names the number,
    and every OME-TIFF, proj.npz and conversion record is that of a run without the error;
  - a series that fails again is failed, with one line that names the Java heap, jvm_heap, the largest heap of
    the JVM, the length of the OME-XML of the file, the step and what to do; it is tried twice and not more often,
    and the next run converts it;
  - a source file whose OME-XML is not expected to fit the Java heap (100 bytes per character) has one WARNING
    line before its series, with the suggested jvm_heap, and is converted all the same; a small file, a heap that
    is large enough and a length that is not known give no such line;
  - the step named is the one that ran (building the metadata, reading planes);
  - the same inside a worker process (--jobs 2);
  - an error that is not an exhausted Java heap is not retried, and a summary line without a retry is unchanged;
  - a source that cannot be opened again fails the series that were not yet converted, each counted once.

No Java and no microscope file: the stand-ins of test_convert_jobs, with one more order (environment variables,
which the worker processes inherit). The error is the stand-in that test_catalog_formats uses for the Java error.
"""
import contextlib
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)
sys.path.insert(0, HERE)
from improc import provenance as pv  # noqa: E402
from lmproc import cli  # noqa: E402
from lmproc import jobs  # noqa: E402
import test_convert_jobs as cj  # noqa: E402
import test_core_failure_reporting as core  # noqa: E402

# FILE: the source file whose series SERIES fails; TIMES: how often; AT: "planes" or "metadata"; KIND: "heap" or
# "other"; MARKS: a folder with one file per error raised (shared by the sources of all processes);
# NO_REOPEN: the file cannot be opened after the first error. XML: "<file>=<characters>,..." the length of the
# OME-XML of source files (SMALL_XML for the others; "<file>=x": the length cannot be had).
FILE, SERIES, TIMES, AT, KIND, MARKS, NO_REOPEN, XML = (
    "LMPROC_TEST_HEAP_FILE", "LMPROC_TEST_HEAP_SERIES", "LMPROC_TEST_HEAP_TIMES", "LMPROC_TEST_HEAP_AT",
    "LMPROC_TEST_HEAP_KIND", "LMPROC_TEST_HEAP_MARKS", "LMPROC_TEST_HEAP_NO_REOPEN", "LMPROC_TEST_HEAP_XML")
ORDERS = (FILE, SERIES, TIMES, AT, KIND, MARKS, NO_REOPEN, XML)
SMALL_XML = 3279
_patches = []
LARGEST_HEAP = {"bytes": 2 ** 30}


def raised() -> int:
    return len(os.listdir(os.environ[MARKS])) if os.environ.get(MARKS) else 0


def fail_if_ordered(path, series, at):
    if os.path.basename(str(path)) != os.environ.get(FILE) or at != os.environ.get(AT, "planes"):
        return
    if int(series) != int(os.environ.get(SERIES, "1")) or raised() >= int(os.environ.get(TIMES, "1")):
        return
    with open(os.path.join(os.environ[MARKS], f"{raised()}_{os.getpid()}"), "w"):
        pass
    if os.environ.get(KIND, "heap") == "heap":
        raise RuntimeError("java.lang.OutOfMemoryError: Java heap space")
    raise RuntimeError("the reader failed")


class Src(cj.Src):
    def __enter__(self):
        if os.environ.get(NO_REOPEN) == os.path.basename(self.path) and raised():
            raise OSError("this file cannot be opened again")
        return super().__enter__()

    def read_plane(self, s, i, *a):
        if i == 1:                                # after the first plane: a part of the file is written
            fail_if_ordered(self.path, s, "planes")
        return super().read_plane(s, i, *a)


def xml_length(src) -> int:
    for item in filter(None, os.environ.get(XML, "").split(",")):
        name, n = item.split("=")
        if name == os.path.basename(str(src.path)):
            return int(n)                         # "x": ValueError, the length cannot be had
    return SMALL_XML


def worker_setup():
    """As test_convert_jobs.worker_setup, with the reader above, a metadata step that can fail, an OME-XML of a
    length that is set, and a JVM that reports a largest heap of 1024 MiB."""
    from lmproc import bf
    from lmproc import convert as cv

    def metadata(src, s):
        fail_if_ordered(src.path, s, "metadata")
        return None, None

    ctx = contextlib.ExitStack()
    ctx.enter_context(core.bioformats_replaced())
    ctx.enter_context(mock.patch.object(cv, "single_image_metadata", metadata))
    ctx.enter_context(mock.patch.object(cv, "source_ome_xml_length", xml_length))
    ctx.enter_context(mock.patch.object(bf, "start_jvm", lambda *a, **k: None))
    ctx.enter_context(mock.patch.object(bf, "jvm_max_heap", lambda: LARGEST_HEAP["bytes"]))
    ctx.enter_context(mock.patch.object(bf, "Source", Src))
    _patches.append(ctx)
    return ctx


class HeapCase(cj.JobsCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(lambda: [os.environ.pop(v, None) for v in ORDERS])
        for v in ORDERS:
            os.environ.pop(v, None)

    def order(self, name, **orders):
        """The error for <name>.vsi from now on, counted from zero."""
        marks = os.path.join(self.tmp, f"marks_{len(os.listdir(self.tmp))}")
        os.makedirs(marks)
        for v in ORDERS:
            os.environ.pop(v, None)
        os.environ.update({FILE: name, MARKS: marks}, **{k: str(v) for k, v in orders.items()})

    def run_convert(self, name, n_jobs, jvm_heap="2g", force=False):
        root = os.path.join(self.tmp, name)
        wd = os.path.join(root, "_pipeline")
        core.write_catalog(wd, self.rows(root))
        logs = []

        def log(*x, at=None):
            logs.append(" ".join(str(i) for i in x))

        cfg = dict(core.CONVERT_CFG, output_root=root, jvm_heap=jvm_heap)
        pv.start_run(None)
        with mock.patch.object(jobs, "worker_init", worker_setup), worker_setup():
            failed = cli.run_steps(core.ns(jobs=n_jobs, force=force), cfg, wd, ["convert"], core.VERSIONS, log)
        # these sources have no second reading of the pixel size: the two lines on that are not looked at here (test_confirmed_pixel_sizes)
        return failed, [x for x in logs if not x.startswith(("convert: pixel size of the ", "WARNING convert: the pixel size of "))], root

    @staticmethod
    def delivered(root):
        """The outputs in place: not what a run moved aside or left in a staging folder."""
        return {k: v for k, v in cj.JobsCase.outputs(root).items()
                if "_superseded" not in k and "_staging" not in k}

    def clean(self):
        failed, logs, root = self.run_convert("clean", 1)
        self.assertEqual(failed["convert"], 0)
        return logs, root

    def assert_same_outputs(self, root, clean_root):
        out = self.delivered(root)
        self.assertEqual(len(out), 12)
        self.assertEqual(out, self.delivered(clean_root))
        self.assertEqual(self.placed_records(root), self.placed_records(clean_root))

    @staticmethod
    def placed_records(root):
        """The records under their names: not those that a run moved to _superseded/."""
        return {k: v for k, v in cj.JobsCase.records(root).items() if "__" not in k}


RETRY = ("RETRY x/tif/c_02: the Java heap ran out during {} (jvm_heap: 2g; largest heap of the JVM: 1024 MiB; "
         "OME-XML of the file: 3,279 characters); the source is closed and opened again and the series is "
         "converted once more")

# the two lengths of the known issue: 21.1 and 18.4 million characters
LONG, LONG_2 = 21_100_000, 18_400_000
REASON = ("the Java heap ran out during reading planes (jvm_heap: 2g; largest heap of the JVM: 1024 MiB; OME-XML of "
          "the file: 21,100,000 characters), also when the series was converted once more. Raise jvm_heap in the "
          "configuration to at least 4g (2 x 21,100,000 characters x 100 bytes, rounded up to whole GiB) and run "
          "again; with --jobs N (convert.jobs), N times jvm_heap must fit the memory of the computer.")
WARNING = ("WARNING {}: the OME-XML of this file has 21,100,000 characters; building the metadata of one series is "
           "expected to need up to about 2012 MiB of Java heap (100 bytes per character), more than the largest "
           "heap of the JVM (1024 MiB; jvm_heap: 2g). Series of this file may fail with "
           "java.lang.OutOfMemoryError. Set jvm_heap to at least 4g (2 x 21,100,000 characters x 100 bytes, rounded "
           "up to whole GiB); with --jobs N (convert.jobs), N times jvm_heap must fit the memory of the computer. "
           "The conversion goes on.")


# the part of a file that the first conversion wrote stays in tif/_staging/, and the run says so (known issue 45)
LEFT = "convert: note: 1 file(s) of conversions that did not end are in 1 folder(s) tif/_staging/"


def body(lines, root):
    """The lines of a run as one job writes them, with RETRY lines, the mark of a retry and LEFT taken out."""
    lines = [x.replace(jobs.HEAP_RETRY_PASSED, "").replace(" (1 after a retry for Java heap)", "") for x in lines]
    return [x for x in cj.untagged(lines, root) if not x.startswith(("RETRY ", LEFT))]


class TestRetryOnce(HeapCase):
    def check_passed_on_retry(self, n_jobs, step, **orders):
        clean_logs, clean_root = self.clean()
        self.order("c.vsi", **orders)
        os.environ[cj.TRACE] = os.path.join(self.tmp, "trace.txt")
        failed, logs, root = self.run_convert("retry", n_jobs)
        self.assertEqual(failed["convert"], 0, logs)
        self.assertEqual(raised(), 1)
        self.assert_same_outputs(root, clean_root)
        plain = [cj.TAG.sub("", x) for x in logs]
        retry = [x for x in plain if x.startswith("RETRY ")]
        self.assertEqual(len(retry), 1, logs)
        folder = self.rows(root)[0]["out_folder"]
        self.assertEqual(retry[0], RETRY.format(step).replace("x/tif", folder))
        ok = [x for x in plain if x.startswith("OK  ")]
        self.assertEqual(len(ok), 6)
        self.assertEqual([x.endswith(jobs.HEAP_RETRY_PASSED) for x in ok], [False, False, False, False, True, False])
        self.assertIn("c_02", ok[4])
        self.assertEqual(plain.index(retry[0]) + 1, plain.index(ok[4]))          # the reason, then the result
        self.assertTrue(logs[-2].startswith(
            "convert: ok 6 (1 after a retry for Java heap), failed 0, already done 0, "), logs[-2])
        self.assertEqual(body(logs, root), cj.untagged(clean_logs, clean_root))
        left = [k for k in self.outputs(root) if "_staging/" in k.replace(os.sep, "/")]
        self.assertEqual(len([x for x in logs if x.startswith(LEFT)]), len(left), logs)      # said when there is one
        with open(os.environ[cj.TRACE], encoding="utf8") as fh:
            trace = [x for x in fh.read().split("\n") if x.endswith(" c.vsi")]
        self.assertEqual(trace, ["open c.vsi", "close c.vsi", "open c.vsi", "close c.vsi"])
        return root

    def test_plane_read_out_of_heap_once_is_retried_and_gives_the_same_bytes(self):
        root = self.check_passed_on_retry(1, "reading planes")
        # the part of the file that the first conversion wrote was moved aside, not deleted
        aside = [k for k in self.outputs(root) if "_superseded" in k or "_staging" in k]
        self.assertEqual(len(aside), 1, aside)
        self.assertIn("c_02", aside[0])

    def test_metadata_out_of_heap_once_is_retried_and_names_its_step(self):
        self.check_passed_on_retry(1, "building the metadata", **{AT: "metadata"})

    def test_the_same_inside_a_worker_process(self):
        self.check_passed_on_retry(2, "reading planes")

    def test_a_run_without_a_retry_has_the_summary_line_as_before(self):
        logs, _ = self.clean()
        self.assertTrue(logs[-2].startswith("convert: ok 6, failed 0, already done 0, "), logs[-2])
        self.assertFalse([x for x in logs if "retry" in x.lower()], logs)


class TestFailsAgain(HeapCase):
    def check_failed_twice(self, n_jobs):
        _, clean_root = self.clean()
        self.order("c.vsi", **{TIMES: 5, XML: f"c.vsi={LONG}"})
        failed, logs, root = self.run_convert("twice", n_jobs)
        self.assertEqual(failed["convert"], 1, logs)
        self.assertEqual(raised(), 2)                                 # converted twice, not more often
        plain = [cj.TAG.sub("", x) for x in logs]
        self.assertEqual(len([x for x in plain if x.startswith("RETRY ")]), 1)
        errors = [x for x in plain if x.startswith("ERROR ")]
        self.assertEqual(len(errors), 1, logs)
        for part in ("jvm_heap: 2g", "OME-XML of the file: 21,100,000 characters", "jvm_heap in the configuration to "
                     "at least 4g"):
            self.assertIn(part, errors[0])
        self.assertEqual(len([x for x in plain if x.startswith("WARNING ")]), 1, logs)     # warned before, once
        self.assertEqual(errors[0], "ERROR c_02: RuntimeError('java.lang.OutOfMemoryError: Java heap space'): " + REASON)
        self.assertTrue(logs[-2].startswith("convert: ok 5, failed 1, already done 0, "), logs[-2])
        want = {k: v for k, v in self.delivered(clean_root).items() if "c_02" not in k}
        self.assertEqual(self.delivered(root), want)                  # the other series as without the error
        # the reason is in the record of the series too; the record names no output
        self.assertEqual(sorted(self.placed_records(root)), sorted(self.placed_records(clean_root)))
        rec = self.placed_records(root)["c_02.conversion.json"]
        self.assertEqual(rec["status"], "FAILED_JAVA_HEAP")
        self.assertEqual(rec["reason"], REASON)
        self.assertEqual(rec["error"], "RuntimeError('java.lang.OutOfMemoryError: Java heap space')")
        self.assertEqual((rec["step"], rec["jvm_heap"], rec["jvm_max_heap_bytes"]), ("reading planes", "2g", 1024 << 20))
        self.assertEqual(rec["ome_xml_characters"], LONG)
        self.assertEqual(rec["source_series"], 1)
        self.assertTrue(rec["source"].endswith("c.vsi"))
        self.assertNotIn("output", rec)
        return clean_root

    def test_out_of_heap_twice_fails_the_series_and_says_what_to_do(self):
        clean_root = self.check_failed_twice(1)
        for v in ORDERS:                                              # the next run converts the series
            os.environ.pop(v, None)
        failed, logs, root = self.run_convert("twice", 1)
        self.assertEqual(failed["convert"], 0, logs)
        self.assertTrue(logs[-2].startswith("convert: ok 1, failed 0, already done 5, "), logs[-2])
        self.assert_same_outputs(root, clean_root)
        # the record of the failure was moved aside, not deleted
        aside = [k for k, v in self.records(root).items() if "__" in k]
        self.assertEqual(len(aside), 1, aside)
        self.assertTrue(aside[0].endswith("__c_02.conversion.json"))
        self.assertEqual(self.records(root)[aside[0]]["status"], "FAILED_JAVA_HEAP")

    def test_out_of_heap_twice_inside_a_worker_process(self):
        self.check_failed_twice(2)

    def test_an_earlier_output_and_its_record_are_left_as_they_are(self):
        failed, _, root = self.run_convert("again", 1)
        self.assertEqual(failed["convert"], 0)
        before = self.delivered(root), self.placed_records(root)
        self.order("c.vsi", **{TIMES: 5, XML: f"c.vsi={LONG}"})
        failed, logs, root = self.run_convert("again", 1, force=True)
        self.assertEqual(failed["convert"], 1, logs)
        errors = [x for x in logs if x.startswith("ERROR ")]
        self.assertEqual(len(errors), 1, logs)
        self.assertTrue(errors[0].endswith(REASON + jobs.HEAP_RECORD_KEPT), errors[0])
        kept = self.placed_records(root)["c_02.conversion.json"]
        self.assertEqual(kept["status"], "ok")
        self.assertEqual(kept, before[1]["c_02.conversion.json"])
        self.assertEqual({k: v for k, v in self.delivered(root).items() if "c_02" in k},
                         {k: v for k, v in before[0].items() if "c_02" in k})

    def test_the_largest_heap_is_not_invented_when_no_jvm_reports_it(self):
        self.order("c.vsi", **{TIMES: 5})
        with mock.patch.dict(LARGEST_HEAP, {"bytes": 0}):             # as bf.jvm_max_heap() without a JVM
            failed, logs, _ = self.run_convert("zero", 1, jvm_heap="1g")
        self.assertEqual(failed["convert"], 1)
        error = [x for x in logs if "ERROR" in x][0]
        self.assertIn("(jvm_heap: 1g; largest heap of the JVM: not known; OME-XML of the file: 3,279 characters)", error)
        self.assertTrue(error.endswith(" Raise jvm_heap in the configuration and run again; " + jobs.HEAP_JOBS), error)

    def test_a_heap_above_the_rule_and_a_length_that_is_not_known_give_the_advice_without_a_value(self):
        self.order("c.vsi", **{TIMES: 5, XML: "c.vsi=x"})
        failed, logs, root = self.run_convert("unknown", 1)
        self.assertEqual(failed["convert"], 1)
        error = [x for x in logs if x.startswith("ERROR ")][0]
        self.assertIn("(jvm_heap: 2g; largest heap of the JVM: 1024 MiB; OME-XML of the file: length not known)", error)
        self.assertTrue(error.endswith(" Raise jvm_heap in the configuration and run again; " + jobs.HEAP_JOBS), error)
        self.assertIsNone(self.placed_records(root)["c_02.conversion.json"]["ome_xml_characters"])
        self.assertFalse([x for x in logs if x.startswith("WARNING ")], logs)


class TestWarning(HeapCase):
    def check_warned(self, n_jobs):
        clean_logs, clean_root = self.clean()
        self.assertFalse([x for x in clean_logs if "WARNING" in x], clean_logs)      # small files: no line
        self.order("c.vsi", **{TIMES: 0, XML: f"c.vsi={LONG}"})
        failed, logs, root = self.run_convert("warned", n_jobs)
        self.assertEqual(failed["convert"], 0, logs)                  # the run goes on
        self.assert_same_outputs(root, clean_root)
        plain = [cj.TAG.sub("", x) for x in logs]
        warned = [x for x in plain if x.startswith("WARNING ")]
        self.assertEqual(warned, [WARNING.format(os.path.join(self.tmp, "src", "c.vsi"))])     # one line, for this file only
        ok = [x for x in plain if x.startswith("OK  ")]
        self.assertLess(plain.index(warned[0]), plain.index([x for x in ok if "/c_" in x][0]))   # before its series
        self.assertEqual([x for x in cj.untagged(logs, root) if not x.startswith("WARNING ")],
                         cj.untagged(clean_logs, clean_root))

    def test_a_file_whose_metadata_will_not_fit_the_heap_is_named_before_its_series(self):
        self.check_warned(1)

    def test_the_same_inside_a_worker_process(self):
        self.check_warned(2)

    def test_each_such_file_has_its_own_line_and_a_heap_that_is_large_enough_has_none(self):
        self.order("c.vsi", **{TIMES: 0, XML: f"a.vsi={LONG_2},c.vsi={LONG}"})
        failed, logs, root = self.run_convert("two", 1)
        self.assertEqual(failed["convert"], 0, logs)
        warned = [x for x in logs if x.startswith("WARNING ")]
        self.assertEqual(len(warned), 2, logs)
        self.assertIn("a.vsi: the OME-XML of this file has 18,400,000 characters", warned[0])
        self.assertIn("up to about 1755 MiB", warned[0])
        self.assertIn("Set jvm_heap to at least 4g ", warned[0])
        self.assertIn("c.vsi: the OME-XML of this file has 21,100,000 characters", warned[1])
        with mock.patch.dict(LARGEST_HEAP, {"bytes": 8 << 30}):       # as with jvm_heap: 8g
            failed, logs, _ = self.run_convert("two_8g", 1, jvm_heap="8g")
        self.assertEqual(failed["convert"], 0, logs)
        self.assertFalse([x for x in logs if "WARNING" in x], logs)

    def test_a_length_that_cannot_be_had_gives_no_line_and_does_not_stop_the_file(self):
        self.order("c.vsi", **{TIMES: 0, XML: "c.vsi=x"})
        failed, logs, root = self.run_convert("nolength", 1)
        self.assertEqual(failed["convert"], 0, logs)
        self.assertFalse([x for x in logs if "WARNING" in x], logs)
        self.assertEqual(len(self.delivered(root)), 12)

    def test_the_rule(self):
        gib = 2 ** 30
        self.assertEqual(jobs.metadata_heap(LONG), (2_110_000_000, 4))
        self.assertEqual(jobs.metadata_heap(LONG_2), (1_840_000_000, 4))
        self.assertEqual(jobs.metadata_heap(493_451), (49_345_100, 1))
        for chars in (LONG, LONG_2):
            self.assertTrue(jobs.heap_warning("f.lif", chars, gib, "1g").startswith("WARNING f.lif: "))
            self.assertEqual(jobs.heap_warning("f.lif", chars, 8 * gib, "8g"), "")
        self.assertEqual(jobs.heap_warning("f.fake", 493_451, gib, "1g"), "")
        # a heap of 32 MiB and the fake file of 1600 series: 49 MiB expected, 1g suggested
        line = jobs.heap_warning("f.fake", 493_451, 32 << 20, "32m")
        self.assertIn("493,451 characters", line)
        self.assertIn("up to about 47 MiB", line)
        self.assertIn("(32 MiB; jvm_heap: 32m)", line)
        self.assertIn("Set jvm_heap to at least 1g ", line)
        self.assertEqual(jobs.heap_warning("f", None, gib, "1g"), "")
        self.assertEqual(jobs.heap_warning("f", LONG, 0, "1g"), "")   # no JVM reports its heap: nothing to compare


class TestNotRetried(HeapCase):
    def test_another_error_is_not_retried(self):
        self.order("c.vsi", **{TIMES: 5, KIND: "other"})
        failed, logs, _ = self.run_convert("other", 1)
        self.assertEqual(failed["convert"], 1)
        self.assertEqual(raised(), 1)
        self.assertFalse([x for x in logs if x.startswith("RETRY ")], logs)
        self.assertEqual([x for x in logs if x.startswith("ERROR ")], ["ERROR c_02: RuntimeError('the reader failed')"])

    def test_a_source_that_cannot_be_opened_again_fails_the_series_left_once_each(self):
        self.order("c.vsi", **{SERIES: 0, NO_REOPEN: "c.vsi"})
        failed, logs, root = self.run_convert("closed", 1)
        self.assertEqual(failed["convert"], 2, logs)
        self.assertEqual(len([x for x in logs if x.startswith("RETRY ")]), 1)
        errors = [x for x in logs if x.startswith("ERROR ")]
        self.assertEqual(len(errors), 1)
        self.assertIn("c.vsi again: OSError('this file cannot be opened again') (2 series not converted)", errors[0])
        self.assertTrue(logs[-2].startswith("convert: ok 4, failed 2, already done 0, "), logs[-2])
        self.assertEqual(len(self.delivered(root)), 8)


class TestShared(unittest.TestCase):
    def test_one_predicate_for_the_catalogue_and_the_conversion(self):
        from lmproc import bf, catalog
        self.assertIs(catalog._out_of_java_heap, bf.out_of_java_heap)
        self.assertTrue(bf.out_of_java_heap(RuntimeError("java.lang.OutOfMemoryError: Java heap space")))
        self.assertTrue(bf.out_of_java_heap("java.lang.OutOfMemoryError('GC overhead limit exceeded')"))
        self.assertFalse(bf.out_of_java_heap(MemoryError("Unable to allocate 3 GiB")))
        self.assertFalse(bf.out_of_java_heap("java.lang.OutOfMemoryError: Requested array size exceeds VM limit"))
        self.assertFalse(bf.out_of_java_heap(OSError("no space left")))

    def test_garbage_collection_without_a_jvm_does_nothing_and_does_not_fail(self):
        from lmproc import bf
        with mock.patch("jpype.isJVMStarted", return_value=False):
            self.assertIsNone(bf.collect_garbage())


if __name__ == "__main__":
    unittest.main()
