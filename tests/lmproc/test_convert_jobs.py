# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""convert in worker processes (--jobs N, convert.jobs; lmproc/jobs.py).

What is tested:
  - --jobs and convert.jobs below 1, or not a whole number, are refused with exit code 2 before anything starts;
    the default is one job and starts no process;
  - with 3 jobs every OME-TIFF and proj.npz has the bytes of a run with one job, the conversion records hold the
    same content apart from the time and the durations, source_hashes.csv has the same rows in the same order, and
    run.log has the same lines in the same order, each with the mark of its file, whatever the order in which the
    workers finish;
  - a source file whose series all fail, a worker that ends its own process and a worker that is killed fail only
    their file, the run reports them as failed (exit code 1 of the command line), and the next run takes the
    finished series as done and converts the others;
  - a cellSens projection file is not started before the file of its parent is finished;
  - the run manifest takes the digests that the workers computed, for the same run and the unchanged file only.

No Java and no microscope file: the workers replace the reader and the Bio-Formats parts of the conversion with
the stand-ins of test_core_failure_reporting (worker_setup below, through lmproc.jobs.worker_init); the conversion
itself, its checks and its records are the real ones. The stand-ins take their orders from environment variables,
which the worker processes inherit.
"""
import contextlib
import hashlib
import io
import json
import os
import re
import signal
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)
sys.path.insert(0, HERE)
from improc import provenance as pv  # noqa: E402
from lmproc import cli  # noqa: E402
from lmproc import czi_names  # noqa: E402
from lmproc import jobs  # noqa: E402
import test_core_failure_reporting as core  # noqa: E402
from test_czi_names import write_czi  # noqa: E402

SLOW, END, KILL, BAD, TRACE, IDLE = ("LMPROC_TEST_SLOW", "LMPROC_TEST_END", "LMPROC_TEST_KILL", "LMPROC_TEST_BAD",
                                     "LMPROC_TEST_TRACE", "LMPROC_TEST_IDLE")
FAIL, STOP, STOP_AT_OPEN = "LMPROC_TEST_FAIL", "LMPROC_TEST_STOP", "LMPROC_TEST_STOP_AT_OPEN"
TERM, OTHER = "LMPROC_TEST_TERM", "LMPROC_TEST_OTHER"
UNTIL, OTHER_FILE = "LMPROC_TEST_UNTIL", "LMPROC_TEST_OTHER_FILE"
ORDERS = (SLOW, END, KILL, BAD, TRACE, IDLE, FAIL, STOP, STOP_AT_OPEN, TERM, OTHER, UNTIL, OTHER_FILE)
_patches = []
_java_ended = []                                  # not empty: Ctrl+C has ended the Java virtual machine of this process


def _java_ends():
    _java_ended.append(True)
    raise RuntimeError("Java Virtual Machine is not running")


def _ordered(var, path) -> bool:
    names = [x for x in os.environ.get(var, "").split(";") if x]
    return os.path.basename(str(path)) in names


def _trace(event) -> None:
    """Append one line to the file named by TRACE. Several worker processes write to it: a lock file lets one write at
    a time. On Windows, appending is a move to the end and then a write, so without the lock two processes can write
    at the same place and one of the two lines is lost."""
    path = os.environ.get(TRACE)
    if not path:
        return
    lock, limit = path + ".lock", time.monotonic() + 30
    while True:
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL))
            break
        except (FileExistsError, PermissionError):      # PermissionError: Windows, while the lock is being deleted
            if time.monotonic() > limit:
                raise
            time.sleep(0.005)
    try:
        with open(path, "a", encoding="utf8") as fh:
            fh.write(event + "\n")
    finally:
        os.unlink(lock)


class Src(core.FakeVendorSource):
    """lmproc.bf.Source stand-in. Orders by file name: UNTIL waits before the file is opened until another process
    has opened OTHER_FILE (60 s at most, so it does not depend on the speed of the computer), SLOW waits there for 1.5 s, after
    UNTIL when a file has both, BAD fails to open it,
    END ends the process and KILL kills it when the second series of the file is read, IDLE ends it a moment after the
    file is closed, when the worker waits for its next file. FAIL gives an error for the first series. STOP is Ctrl+C when
    the second series is read, STOP_AT_OPEN when the file is opened: Java ends first, and every call of it fails. TERM is a
    signal to this process alone when the second series is read: Java ends too, and then the process with exit code 143.
    OTHER gives other pixels, so that a second conversion has other bytes, as the time of the run gives a real one."""

    def __init__(self, path):
        self.path = str(path)
        self.read = set()

    def __enter__(self):
        _trace(f"open {os.path.basename(self.path)}")
        if _ordered(UNTIL, self.path):
            limit = time.monotonic() + 60
            opened = f"open {os.environ[OTHER_FILE]}\n"
            while opened not in Path(os.environ[TRACE]).read_text(encoding="utf8") and time.monotonic() < limit:
                time.sleep(0.05)
        if _ordered(SLOW, self.path):
            time.sleep(1.5)
        if _ordered(BAD, self.path):
            raise OSError("this file cannot be opened")
        if _java_ended or _ordered(STOP_AT_OPEN, self.path):
            _java_ends()
        return self

    def __exit__(self, *a):
        _trace(f"close {os.path.basename(self.path)}")
        if _ordered(IDLE, self.path):
            threading.Timer(0.6, os._exit, (4,)).start()
        return False

    def used_files(self):
        return [self.path]

    def series_info(self, s):
        self.read.add(s)
        if len(self.read) == 1 and _ordered(FAIL, self.path):
            raise RuntimeError("a damaged plane")
        if len(self.read) == 2 and _ordered(TERM, self.path):
            threading.Timer(0.3, os._exit, (143,)).start()
            _java_ends()
        if _java_ended or (len(self.read) == 2 and _ordered(STOP, self.path)):
            _java_ends()
        if len(self.read) == 2:
            if _ordered(END, self.path):
                os._exit(3)
            if _ordered(KILL, self.path):
                os.kill(os.getpid(), signal.SIGTERM)
                time.sleep(30)
        return super().series_info(s)

    def read_plane(self, s, i, *a):
        return super().read_plane(s, i, *a) ^ (1 if _ordered(OTHER, self.path) else 0)


def worker_setup():
    """In a worker process (and, for one job, in the test process): no Java, the stand-in reader."""
    from lmproc import bf
    ctx = contextlib.ExitStack()
    ctx.enter_context(core.bioformats_replaced())
    ctx.enter_context(mock.patch.object(bf, "start_jvm", lambda *a, **k: None))
    ctx.enter_context(mock.patch.object(bf, "Source", Src))
    _java_ended.clear()
    ctx.enter_context(mock.patch.object(bf, "jvm_gone", lambda: bool(_java_ended)))
    ctx.enter_context(mock.patch.object(jobs, "WAIT_FOR_JAVA", 2))
    _patches.append(ctx)
    return ctx


def strip_times(rec):
    rec = dict(rec)
    for k in ("converted_utc", "seconds"):
        rec.pop(k, None)
    return rec


class JobsCase(unittest.TestCase):
    FILES = (("a.scn", 2), ("b.scn", 1), ("c.scn", 2), ("d.scn", 1))

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = os.path.realpath(d.name)
        self.addCleanup(lambda: [os.environ.pop(v, None) for v in ORDERS])
        for v in ORDERS:
            os.environ.pop(v, None)
        os.makedirs(os.path.join(self.tmp, "src"))
        for name, _ in self.FILES:
            with open(os.path.join(self.tmp, "src", name), "wb") as fh:
                fh.write(name.encode() * 100)

    def rows(self, root):
        out = []
        for name, n in self.FILES:
            for s in range(n):
                row = core.converted_row(root, base=f"{name[0]}_{s + 1:02d}",
                                         path=os.path.join(self.tmp, "src", name), series=s)
                row.update(channels=json.dumps([dict(index=0, name="a"), dict(index=1, name="b")]), enrich="{}",
                           size_x=20, size_y=16, size_z=1, size_c=2, size_t=1)
                out.append(row)
        return out

    def run_convert(self, name, n_jobs, rows=None, force=False, notes=False):
        """The convert step into <tmp>/<name>; returns (failed, lines of the log, output root). notes: it notes what it has
        finished, as a run of the command line does."""
        root = os.path.join(self.tmp, name)
        wd = os.path.join(root, "_pipeline")
        core.write_catalog(wd, self.rows(root) if rows is None else rows(root))
        logs = []

        def log(*x, at=None):
            logs.append(" ".join(str(i) for i in x))

        cfg = dict(core.CONVERT_CFG, output_root=root)
        pv.start_run(None)
        if notes:
            pv.snapshot_roots([root], "lmproc", "convert")
        with mock.patch.object(jobs, "worker_init", worker_setup), worker_setup():
            failed = cli.run_steps(core.ns(jobs=n_jobs, force=force), cfg, wd, ["convert"], core.VERSIONS, log)
        return failed, without_sizes(logs), root

    @staticmethod
    def outputs(root):
        """relative path -> SHA-256 of every OME-TIFF and proj.npz below root."""
        found = {}
        for d, _, names in os.walk(root):
            for n in names:
                if n.endswith((".ome.tif", ".npz")):
                    p = os.path.join(d, n)
                    found[os.path.relpath(p, root)] = hashlib.sha256(core.read_bytes(p)).hexdigest()
        return found

    @staticmethod
    def records(root):
        found = {}
        for d, _, names in os.walk(root):
            for n in names:
                if n.endswith(".conversion.json"):
                    with open(os.path.join(d, n), encoding="utf8") as fh:
                        text = fh.read().replace(json.dumps(root)[1:-1], "<root>")
                    found[n] = strip_times(json.loads(text))
        return found


def without_sizes(lines) -> list:
    """The log without its two lines on the pixel size: the sources of these tests have no second reading (test_confirmed_pixel_sizes).
    Also without the one on images with the same pixels, which the stand-in reader gives to every image (test_repeated_planes)."""
    return [x for x in lines if not x.startswith(("convert: pixel size of the ", "WARNING convert: the pixel size of "))
            and "hold exactly the same pixels" not in x]


TAG = re.compile(r"^\[file (\d+)/(\d+)\] ")


def untagged(lines, root):
    """The lines of a run with jobs as a run with one job writes them: no mark, no line that names a file or the
    number of processes; durations and the output root replaced."""
    out = []
    for x in lines:
        m = TAG.match(x)
        if m and x.endswith(" series") and ".scn: " in x:
            continue
        if x.startswith("convert: ") and "worker processes" in x:
            continue
        x = TAG.sub("", x)
        out.append(re.sub(r"\d+s$", "Ns", x).replace(root, "<root>"))
    return out


class TestOptionAndKey(unittest.TestCase):
    def test_values_below_one_are_refused_before_anything_starts(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = core.write_cfg(tmp)
            for value in ("0", "-2"):
                code, rs, err = core.run_main(["--config", cfg, "--jobs", value])
                self.assertEqual(code, 2)
                self.assertIn(f"--jobs {value}", err)
                rs.assert_not_called()
            for value in (0, -1, 1.5, "two", True):
                c = core.template_cfg(tmp)
                c["convert"]["jobs"] = value
                code, rs, err = core.run_main(["--config", core.write_cfg(tmp, c)])
                self.assertEqual(code, 2, value)
                self.assertIn("convert.jobs", err)
                rs.assert_not_called()
            self.assertFalse(os.path.exists(os.path.join(tmp, "out")))

    def test_default_is_one_and_the_option_takes_precedence(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(core.template_cfg(tmp)["convert"]["jobs"], 1)
        self.assertEqual(cli.convert_jobs(core.ns(), {}), 1)
        self.assertEqual(cli.convert_jobs(core.ns(jobs=None), {"convert": {"jobs": 3}}), 3)
        self.assertEqual(cli.convert_jobs(core.ns(jobs=2), {"convert": {"jobs": 3}}), 2)
        self.assertEqual(cli.convert_jobs(core.ns(jobs=1), {"convert": {"jobs": 3}}), 1)


class TestSameResults(JobsCase):
    def test_one_job_starts_no_process_and_writes_no_mark(self):
        with mock.patch.object(jobs, "run_jobs", side_effect=AssertionError("a worker process")):
            failed, logs, _ = self.run_convert("one", 1)
        self.assertEqual(failed["convert"], 0)
        self.assertFalse([x for x in logs if TAG.match(x) or "worker" in x], logs)
        self.assertTrue(logs[-2].startswith("convert: ok 6, failed 0, already done 0"), logs)

    def test_three_jobs_give_what_one_job_gives_whatever_the_order_of_finishing(self):
        os.environ[SLOW] = "a.scn"                                    # the first file finishes last
        f1, logs1, root1 = self.run_convert("one", 1)
        f3, logs3, root3 = self.run_convert("three", 3)
        self.assertEqual((f1["convert"], f3["convert"]), (0, 0))
        out1, out3 = self.outputs(root1), self.outputs(root3)
        self.assertEqual(len([k for k in out1 if k.endswith(".ome.tif")]), 6)
        self.assertEqual(len([k for k in out1 if k.endswith(".npz")]), 6)
        self.assertEqual(out1, out3)
        self.assertEqual(self.records(root1), self.records(root3))
        self.assertEqual(len(self.records(root3)), 6)
        h1 = pd.read_csv(os.path.join(root1, "_pipeline", "source_hashes.csv"))
        h3 = pd.read_csv(os.path.join(root3, "_pipeline", "source_hashes.csv"))
        self.assertEqual([os.path.basename(p) for p in h3.path], ["a.scn", "b.scn", "c.scn", "d.scn"])
        pd.testing.assert_frame_equal(h1, h3)
        self.assertEqual(untagged(logs1, root1), untagged(logs3, root3))

    def test_every_line_of_a_file_carries_its_mark_and_files_are_not_mixed(self):
        os.environ[SLOW] = "a.scn"
        os.environ[BAD] = "c.scn"
        failed, logs, root = self.run_convert("three", 3)
        self.assertEqual(failed["convert"], 2)
        self.assertIn("4 source files in 3 worker processes", logs[0])
        body = [x for x in logs if not x.startswith("convert: ")]
        self.assertTrue(all(TAG.match(x) for x in body), body)
        marks = [int(TAG.match(x).group(1)) for x in body]
        self.assertEqual(marks, sorted(marks))                        # one file after the other, in catalogue order
        self.assertEqual(sorted(set(marks)), [1, 2, 3, 4])
        heads = [x for x in body if x.endswith(" series")]
        self.assertEqual([os.path.basename(x.split("] ", 1)[1].rsplit(":", 1)[0]) for x in heads],
                         ["a.scn", "b.scn", "c.scn", "d.scn"])
        self.assertEqual(len([x for x in body if "] OK  " in x]), 4)
        self.assertTrue([x for x in body if x.startswith("[file 3/4] ERROR opening")], body)
        self.assertTrue([x for x in logs if x.startswith("convert: ok 4, failed 2, already done 0")], logs)

    def test_the_time_of_a_held_line_is_the_time_of_the_event(self):
        os.environ[SLOW] = "a.scn"
        times = []
        root = os.path.join(self.tmp, "t")
        wd = os.path.join(root, "_pipeline")
        core.write_catalog(wd, self.rows(root))
        pv.start_run(None)
        with mock.patch.object(jobs, "worker_init", worker_setup), worker_setup():
            cli.run_steps(core.ns(jobs=3), dict(core.CONVERT_CFG, output_root=root), wd, ["convert"], core.VERSIONS,
                          lambda *x, at=None: times.append((" ".join(str(i) for i in x), at)))
        ok = {TAG.match(x).group(1): at for x, at in times if "] OK  " in x}
        self.assertTrue(all(at is not None for at in ok.values()))
        self.assertLess(ok["2"], ok["1"])                             # written after file 1, made before it

    def test_second_run_takes_every_series_as_done(self):
        self.run_convert("three", 3)
        before = self.outputs(os.path.join(self.tmp, "three"))
        failed, logs, root = self.run_convert("three", 3)
        self.assertEqual(failed["convert"], 0)
        self.assertTrue([x for x in logs if x.startswith("convert: ok 0, failed 0, already done 6")], logs)
        self.assertEqual(self.outputs(root), before)
        self.assertFalse(os.path.exists(os.path.join(root, "2030_01_01_Ab_test", "tif", "_superseded")))


class TestWorkerThatFails(JobsCase):
    def check_lost_file(self, order):
        os.environ[order] = "c.scn"                                   # stops at the second series of c.scn
        failed, logs, root = self.run_convert("three", 3)
        self.assertEqual(failed["convert"], 1)
        self.assertTrue([x for x in logs if x.startswith("convert: ok 5, failed 1, already done 0")], logs)
        said = [x for x in logs if "ERROR worker process" in x]
        self.assertEqual(len(said), 1, logs)
        self.assertTrue(said[0].startswith("[file 3/4] "), said)
        self.assertIn("c.scn", said[0])
        self.assertIn("1 series of this file not finished", said[0])
        self.assertRegex(said[0], r"exit code -?\d+")
        done = self.outputs(root)
        self.assertEqual(len([k for k in done if k.endswith(".ome.tif")]), 5)   # the other files are whole
        self.assertFalse(os.path.exists(os.path.join(root, "2030_01_01_Ab_test", "tif", "c_02.ome.tif")))
        os.environ.pop(order)
        failed, logs, root = self.run_convert("three", 3)             # the next run
        self.assertEqual(failed["convert"], 0)
        self.assertTrue([x for x in logs if x.startswith("convert: ok 1, failed 0, already done 5")], logs)
        again = self.outputs(root)
        self.assertEqual({k: v for k, v in again.items() if k in done}, done)   # nothing converted twice
        _, _, ref = self.run_convert("one", 1)
        self.assertEqual(self.outputs(ref), again)                    # and the result is that of one job

    def test_what_a_worker_moved_aside_is_in_the_manifest_of_the_run(self):
        """`python -m improc verify` needs it: a file that a run moved to _superseded/ is not a lost one."""
        lists = []
        for name, n in (("one", 1), ("two", 2)):
            _, _, root = self.run_convert(name, n)
            before = pv.snapshot_roots([root])
            self.run_convert(name, n, force=True)
            self.assertEqual(pv.write_run_manifests([root], before, "lmproc", "convert").failed, [])
            with open(os.path.join(root, pv.MANIFEST_NAME), encoding="utf8") as fh:
                moved = json.load(fh)["moved_aside"]
            self.assertEqual([m for m in moved if not os.path.exists(os.path.join(root, m["to"]))], [])
            lists.append(sorted(m["path"] for m in moved))
        self.assertEqual(lists[0], lists[1])
        for f in ("tif/a_01.ome.tif", "meta/a_01.conversion.json", "tif/c_02.ome.tif"):
            self.assertIn(f"2030_01_01_Ab_test/{f}", lists[1])

    def test_worker_that_ends_its_process(self):
        self.check_lost_file(END)

    def test_one_job_goes_on_when_a_jpeg_xr_file_ends_java(self):
        """Known issue 257: the library for JPEG XR can crash with a damaged block, and up to 1.4.1 the whole run ended there."""
        self.assertFalse(czi_names.holds_jpeg_xr(os.path.join(self.tmp, "src", "c.scn")))
        c = os.path.join(self.tmp, "src", "c.scn")
        write_czi(c, [(np.zeros((8, 8), np.uint8), {"X": 8 * k}) for k in range(3)])
        self.assertFalse(czi_names.holds_jpeg_xr(c))
        with open(c, "rb") as fh:
            whole = fh.read()
        at = whole.index(b"DV", whole.index(b"ZISRAWDIRECTORY") + 128)
        with open(c, "wb") as fh:
            fh.write(whole[:at + 18] + b"\4\0\0\0" + whole[at + 22:])
        self.assertTrue(czi_names.holds_jpeg_xr(c))
        late = os.path.join(self.tmp, "late.czi")                         # only the last of 150 blocks: up to 1.4.2 the first 100 were looked at
        write_czi(late, [(np.zeros((2, 2), np.uint8), {"X": 2 * k}) for k in range(150)])
        with open(late, "rb") as fh:
            whole = fh.read()
        at = whole.rindex(b"DV")
        self.assertGreater(at, whole.index(b"ZISRAWDIRECTORY"))
        self.assertFalse(czi_names.holds_jpeg_xr(late))
        with open(late, "wb") as fh:
            fh.write(whole[:at + 18] + b"\4\0\0\0" + whole[at + 22:])
        self.assertTrue(czi_names.holds_jpeg_xr(late))
        os.environ[END] = "c.scn"
        failed, logs, root = self.run_convert("one_apart", 1)
        self.assertEqual(failed["convert"], 1)
        self.assertTrue([x for x in logs if x.startswith("convert: the pixels of 1 .czi file(s) are stored as JPEG XR")], logs)
        self.assertTrue([x for x in logs if x.startswith("convert: ok 5, failed 1, already done 0")], logs)
        self.assertEqual(len([x for x in logs if x.startswith("ERROR worker process 1 stopped (exit code 3) while it converted ") and "c.scn" in x]), 1, logs)
        self.assertFalse([x for x in logs if TAG.match(x)])                # one job: no mark
        self.assertEqual(len([k for k in self.outputs(root) if k.endswith(".ome.tif")]), 5)

    def test_worker_that_is_killed(self):
        self.check_lost_file(KILL)

    def test_worker_that_gets_a_signal_to_end(self):
        """Not Ctrl+C, although Java ends first here too: the other files go on."""
        self.check_lost_file(TERM)

    def test_file_that_cannot_be_opened_fails_its_series_only(self):
        os.environ[BAD] = "a.scn"
        f1, logs1, root1 = self.run_convert("one", 1)
        f3, logs3, root3 = self.run_convert("three", 3)
        self.assertEqual((f1["convert"], f3["convert"]), (2, 2))
        self.assertEqual(untagged(logs1, root1), untagged(logs3, root3))
        self.assertEqual(self.outputs(root1), self.outputs(root3))

    def test_worker_that_cannot_start_java_fails_every_file_and_the_run_ends(self):
        with mock.patch.object(jobs, "worker_init", raise_in_worker):
            root = os.path.join(self.tmp, "x")
            wd = os.path.join(root, "_pipeline")
            core.write_catalog(wd, self.rows(root))
            logs = []
            failed = cli.run_steps(core.ns(jobs=2), dict(core.CONVERT_CFG, output_root=root), wd, ["convert"],
                                   core.VERSIONS, lambda *x, at=None: logs.append(" ".join(str(i) for i in x)))
        self.assertEqual(failed["convert"], 6)
        self.assertEqual(len([x for x in logs if "could not start: RuntimeError: no Java here" in x]), 4, logs)

    def test_command_line_ends_with_exit_code_1(self):
        os.environ[END] = "c.scn"
        root = os.path.join(self.tmp, "out")
        c = core.template_cfg(self.tmp)
        c["tiff"]["threads"] = 1
        cfg = core.write_cfg(self.tmp, c)
        core.write_catalog(c["work_dir"], self.rows(root))
        with mock.patch.object(jobs, "worker_init", worker_setup), worker_setup(), \
                mock.patch.object(cli, "collect_versions", return_value=dict(core.VERSIONS)), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--config", cfg, "--steps", "convert", "--jobs", "2"])
        self.assertEqual(code, 1)
        with open(os.path.join(c["work_dir"], "run.log"), encoding="utf8") as fh:
            lines = fh.read().splitlines()
        self.assertTrue([x for x in lines if "convert: ok 5, failed 1, already done 0" in x], lines)
        self.assertTrue([x for x in lines if "exit code 1: failed or not verified: convert 1" in x], lines)
        stamp = re.compile(r"^\[\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\] ")
        self.assertTrue(all(stamp.match(x) for x in lines), lines)    # whole lines only
        marked = [x for x in lines if TAG.match(stamp.sub("", x))]
        self.assertEqual(len(marked), 4 + 5 + 1)                      # 4 files named, 5 OK lines, 1 ERROR line
        with open(os.path.join(root, pv.MANIFEST_NAME), encoding="utf8") as fh:
            listed = [e["path"] for e in json.load(fh)["files"]]
        self.assertEqual(len([p for p in listed if p.endswith(".ome.tif")]), 5)
        self.assertEqual(pv.verify_manifest(os.path.join(root, pv.MANIFEST_NAME)), [])


def raise_in_worker():
    raise RuntimeError("no Java here")


class TestParentBeforeProjection(JobsCase):
    FILES = (("parent.scn", 1), ("other.scn", 1), ("proj.scn", 1))

    def test_blockers(self):
        a, b, c = (os.path.join(self.tmp, n) for n in ("a.scn", "b.scn", "c.scn"))
        files = [(a, [dict(raw_parent="")]), (b, [dict(raw_parent=float("nan"))]),
                 (c, [dict(raw_parent=a, _csmip_parents=json.dumps([dict(path=a, series=0)]))])]
        self.assertEqual(jobs.file_blockers(files), [[], [], [0]])
        files = [(c, [dict(_csmip_parents=json.dumps([dict(path=b)]))]), (a, [{}]), (b, [{}])]
        self.assertEqual(jobs.file_blockers(files), [[], [], [0]])    # catalogue order is kept between the two
        self.assertEqual(jobs.file_blockers([(a, [dict(_csmip_parents="not json")])]), [[]])

    def test_projection_file_starts_after_its_parent_file_is_finished(self):
        os.environ[UNTIL], os.environ[OTHER_FILE] = "parent.scn", "other.scn"
        os.environ[SLOW] = "parent.scn"                # time in which a projection that does not wait is opened, and seen
        trace = os.path.join(self.tmp, "trace.txt")
        os.environ[TRACE] = trace

        def rows(root):
            out = self.rows(root)
            out[2].update(file_class="cs_projection", raw_parent=out[0]["path"])
            for r in out:
                r.setdefault("raw_parent", "")
            return out

        failed, logs, root = self.run_convert("three", 3, rows=rows)
        self.assertEqual(failed["convert"], 0)
        with open(trace, encoding="utf8") as fh:
            seen = fh.read().split("\n")
        self.assertLess(seen.index("close parent.scn"), seen.index("open proj.scn"), seen)
        self.assertLess(seen.index("open other.scn"), seen.index("close parent.scn"), seen)   # others do not wait

    def test_a_worker_that_was_ended_while_it_waited_gets_no_file(self):
        """KNOWN_ISSUES 42: it was given its next file all the same, whose series were then counted as failed."""
        os.environ[SLOW], os.environ[IDLE] = "parent.scn", "other.scn"

        def rows(root):
            parent, other, proj = self.rows(root)
            proj.update(file_class="cs_projection", raw_parent=parent["path"])
            return [dict(r, raw_parent=r.get("raw_parent", "")) for r in (other, parent, proj)]
        failed, logs, _ = self.run_convert("two", 2, rows=rows)
        self.assertEqual(failed["convert"], 0, logs)
        self.assertTrue([x for x in logs if x.startswith("convert: ok 3, failed 0")], logs)

    def test_more_jobs_than_source_files_is_said(self):
        note = "convert: note: 5 jobs were asked for; a source file is converted by one process, and there are 3"
        self.assertIn(note, self.run_convert("five", 5)[1])
        self.assertFalse([x for x in self.run_convert("three", 3)[1] if "were asked for" in x])

    def test_no_more_jobs_on_windows_than_it_can_wait_for(self):
        """With 32 worker processes not one file was converted: ValueError, need at most 63 handles (known issue 532)."""
        with mock.patch.object(jobs, "MOST_ON_WINDOWS", 2):
            for platform, said in (("win32", ["convert: note: 3 jobs are more than Windows can wait for; 2 are started"]), ("linux", [])):
                with mock.patch.object(cli.sys, "platform", platform), mock.patch.object(jobs, "run_jobs") as run:
                    logs = self.run_convert("w" + platform, 3)[1]
                    self.assertEqual(([x for x in logs if "can wait for" in x], run.call_args.args[1]), (said, 2 if said else 3))


class TestDigestsForTheManifest(JobsCase):
    def test_parent_takes_the_digests_of_the_workers_and_does_not_read_the_outputs_again(self):
        failed, logs, root = self.run_convert("three", 3)
        self.assertEqual(failed["convert"], 0)
        read = []
        real = pv.file_sha256

        def counting(path, *a, **k):
            read.append(os.path.basename(str(path)))
            return real(path, *a, **k)

        with mock.patch.object(pv, "file_sha256", counting):
            m = pv.write_run_manifests([root], {}, "lmproc", "convert")
        self.assertEqual(m.failed, [])
        self.assertFalse([n for n in read if n.endswith(".ome.tif")], read)
        self.assertIn("a_01.conversion.json", read)
        with open(m[0], encoding="utf8") as fh:
            files = {os.path.normpath(e["path"]): e for e in json.load(fh)["files"]}
        tifs = {k: v for k, v in self.outputs(root).items() if k.endswith(".ome.tif")}
        self.assertEqual(len(tifs), 6)
        for rel, sha in tifs.items():
            self.assertEqual(files[os.path.normpath(rel)]["sha256"], sha)
        self.assertEqual(pv.verify_manifest(m[0]), [])


if __name__ == "__main__":
    unittest.main()
