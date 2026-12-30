# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/improc/test_run_record.py -- the run keys in the record, identical bytes on request, output classes,
`python -m improc verify` and manifest failures (improc.provenance and improc.cli, ImProc 1.2.0).

Covered (offline, synthetic files written by the tests; standard library + numpy; matplotlib and pypdf where
installed)
    * the switch: IMPROC_IDENTICAL_BYTES unset, "0" or empty is off (the default), "1" is on, any other value is
      refused (ValueError; the command lines give exit code 2, tested here for `python -m improc quickstart` and
      `provenance --show`); --identical-bytes sets the variable;
    * switch off (default): the record of a run ends with its run keys (run id, install id, start time,
      configuration hash), and the records of two runs differ only in those keys; a PNG, an OME-XML and a PDF
      carry them; the manifest's run block says identical_bytes false;
    * switch on: the embedded record is the same in two runs (new run id, new start time, other configuration):
      only the manifest's run block differs, which says identical_bytes true; conversion_id and its UUID depend
      on the source hash, the series and the version only;
    * a worker process (a child process, and a process of a ProcessPoolExecutor started with "spawn") carries
      the run id of its run, and the mode;
    * savez: the same SHA-256 when written as on Windows and as on other systems, and two seconds later
      (numpy.savez_compressed records the operating system), and the arrays read back equal;
    * pdf_metadata: a matplotlib PDF written twice, more than a second apart, has one SHA-256 when
      SOURCE_DATE_EPOCH is unset; with it set, its date is written;
    * output classes: the patterns of RUN_RECORD_PATTERNS; the manifest records the class of every file;
      check_manifest and verify_manifest: a changed run-record file is listed but is not a problem, a missing
      file is a problem whatever its class;
    * `python -m improc verify`: a clean folder gives exit code 0 and reports no file; one byte changed in one
      output gives 1 and names that file; a changed run record is printed with its class and gives 0; a missing
      manifest, a folder without one and an unreadable manifest give 2; a manifest whose "files" is not a
      non-empty list ([], {}, "", null, a number, absent; also a manifest that is a JSON list) gives 2 and is
      never reported OK, and check_manifest/verify_manifest raise ValueError for it; a file that only the
      manifest of an earlier run lists (kept in `_superseded`) is checked once, as it lies in the folder, against
      the newest manifest that lists it (a second run that rewrites one file or only a record, nested output
      folders, also when both list the file, a missing file, the archived layout, a manifest without
      run.created_utc, a folder with superseded manifests only, an unreadable superseded manifest); a file that a
      later run replaced is reported only with --include-superseded, which checks every superseded manifest in
      full; so is _failed/<base>.ome.tif (1.3.0: <base>.FAILED.ome.tif) once a newer manifest lists <base>.ome.tif
      (for the name of 1.3.0 also _failed/<base>.ome.tif: the series failed again after an upgrade), or when the file
      itself lies in _superseded/ beside its place, and nothing else that is missing or changed is hidden by that;
      a missing file that lies in _superseded/ is named with that place;
    * a manifest that cannot be written: write_run_manifests returns it in `.failed` (and still writes the
      others).
How to run (repository root; either environment)
    python -m unittest discover -s tests/improc -t . -v
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import datetime as dt
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
import uuid
import zipfile
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from improc import cli as icli  # noqa: E402
from improc import provenance as pv  # noqa: E402

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
except ImportError:                                  # pragma: no cover
    plt = None


def sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_cli(*argv) -> tuple[int, str, str]:
    """python -m improc verify <argv> in this process: (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = icli.main(["verify", *map(str, argv)])
    return code, out.getvalue(), err.getvalue()


class Isolated(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self._env = mock.patch.dict(os.environ, {pv.ENV_CONFIG_DIR: str(self.dir / "cfg")})
        self._env.start()
        os.environ.pop(pv.ENV_IDENTICAL_BYTES, None)            # the default mode, whatever the shell has set
        pv._install_cache.clear()

    def tearDown(self):
        self._env.stop()
        pv._install_cache.clear()
        self._tmp.cleanup()

    def run_folder(self, files: dict, step="render") -> Path:
        """A finished run: `files` (relative path -> bytes) written into <dir>/out and its manifest."""
        out = self.dir / "out"
        before = pv.snapshot_roots([out])
        pv.start_run(b"settings: 1\n")
        for rel, data in files.items():
            (out / rel).parent.mkdir(parents=True, exist_ok=True)
            (out / rel).write_bytes(data)
        written = pv.write_run_manifests([out], before, "lmproc", step)
        self.assertEqual(written.failed, [])
        return out


# ------------------------------------------------------------------------------------------------
class TestIdenticalBytesSwitch(Isolated):
    def test_values_of_the_variable(self):
        self.assertFalse(pv.identical_bytes())                  # unset: the default
        for v, want in (("0", False), ("", False), ("1", True), (" 1 ", True)):
            os.environ[pv.ENV_IDENTICAL_BYTES] = v
            self.assertIs(pv.identical_bytes(), want, repr(v))
        for v in ("yes", "true", "on", "2", "-1", "1.0"):
            os.environ[pv.ENV_IDENTICAL_BYTES] = v
            with self.assertRaises(ValueError) as cm:
                pv.identical_bytes()
            self.assertIn(pv.ENV_IDENTICAL_BYTES, str(cm.exception))
            with self.assertRaises(ValueError):                 # a record is never written in an unknown mode
                pv.record("lmproc", "render")

    def test_the_option_sets_the_variable(self):
        self.assertFalse(pv.identical_bytes_switch(False))
        self.assertNotIn(pv.ENV_IDENTICAL_BYTES, os.environ)
        self.assertTrue(pv.identical_bytes_switch(True))
        self.assertEqual(os.environ[pv.ENV_IDENTICAL_BYTES], "1")          # worker processes inherit it
        os.environ[pv.ENV_IDENTICAL_BYTES] = "yes"
        with self.assertRaises(ValueError):
            pv.identical_bytes_switch(False)
        self.assertTrue(pv.identical_bytes_switch(True))       # the option replaces an unknown value
        import argparse
        ap = argparse.ArgumentParser()
        pv.add_identical_bytes_argument(ap)
        self.assertEqual((ap.parse_args([]).identical_bytes, ap.parse_args(["--identical-bytes"]).identical_bytes),
                         (False, True))

    def test_default_records_of_two_runs_differ_only_in_the_run_keys(self):
        pv.start_run(b"config one\n")
        a, run_a = pv.record("lmproc", "convert", conversion_id="x"), pv.run_record()
        time.sleep(1.1)                                        # the start time has a resolution of one second
        pv.start_run(b"config two\n")
        b, run_b = pv.record("lmproc", "convert", conversion_id="x"), pv.run_record()
        self.assertEqual(tuple(a), pv.RECORD_KEYS + ("conversion_id",) + pv.RUN_KEYS)
        self.assertEqual({k: a[k] for k in pv.RUN_KEYS}, run_a)
        self.assertEqual({k: b[k] for k in pv.RUN_KEYS}, run_b)
        self.assertEqual({k: v for k, v in a.items() if k not in pv.RUN_KEYS},
                         {k: v for k, v in b.items() if k not in pv.RUN_KEYS})
        self.assertEqual([k for k in a if a[k] != b[k]], ["run_id", "created_utc", "config_sha256"])
        self.assertEqual(a["install_id"], b["install_id"])     # the same installation

    def test_png_ome_xml_and_pdf_carry_the_run_keys_by_default(self):
        run = pv.start_run(b"settings\n")
        want = pv.run_record()
        self.assertEqual(want["run_id"], run["run_id"])
        xml = ('<?xml version="1.0" encoding="UTF-8"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">'
               '<Image ID="Image:0"><Pixels ID="Pixels:0" DimensionOrder="XYZCT" Type="uint8" SizeX="1" SizeY="1" '
               'SizeZ="1" SizeC="1" SizeT="1"><Channel ID="Channel:0:0"/><TiffData/></Pixels></Image></OME>')
        got = pv.read_ome_xml(pv.embed_ome_xml(xml, pv.record("lmproc", "convert", conversion_id="c")))
        self.assertEqual({k: got[k] for k in pv.RUN_KEYS}, want)
        try:
            from PIL import Image
        except ImportError:                                    # pragma: no cover
            Image = None
        if Image is not None:
            png = self.dir / "a.png"
            Image.fromarray(np.arange(16, dtype=np.uint8).reshape(4, 4)).save(png)
            self.assertEqual(pv.embed_png(png, "lmproc", "render"), "embedded")
            self.assertEqual({k: pv.read_png(png)[k] for k in pv.RUN_KEYS}, want)
        try:
            import pypdf  # noqa: F401
        except ImportError:
            pypdf = None
        if plt is not None and pypdf is not None:
            pdf = self.dir / "a.pdf"
            fig = plt.figure(figsize=(1, 1))
            fig.savefig(pdf, metadata=pv.pdf_metadata())
            plt.close(fig)
            self.assertEqual(pv.embed_pdf(pdf, "lmproc", "analyse"), "embedded")
            self.assertEqual({k: pv.read_pdf(pdf)[k] for k in pv.RUN_KEYS}, want)
            xmp = pv.read_pdf_xmp(pdf)
            self.assertEqual((xmp["run_id"], xmp["created_utc"]), (want["run_id"], want["created_utc"]))

    def test_manifest_says_whether_the_switch_was_on(self):
        out = self.run_folder({"t.csv": b"a\n1\n"})
        doc = json.loads((out / pv.MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertIs(doc["run"]["identical_bytes"], False)
        self.assertEqual({k: doc["record"][k] for k in pv.RUN_KEYS}, {k: doc["run"][k] for k in pv.RUN_KEYS})
        self.assertIn("carries the run keys", doc["statement"])
        os.environ[pv.ENV_IDENTICAL_BYTES] = "1"
        out = self.run_folder({"t.csv": b"a\n2\n"})
        doc = json.loads((out / pv.MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertIs(doc["run"]["identical_bytes"], True)
        self.assertEqual(tuple(doc["record"]), pv.RECORD_KEYS)
        self.assertRegex(doc["run"]["run_id"], r"^[0-9a-f-]{36}$")              # the run keys stay in the manifest
        self.assertIn("asked for identical bytes", doc["statement"])
        self.assertIn("must match this manifest", pv.CLASS_TEXT[pv.DATA])
        self.assertIn("--identical-bytes", pv.CLASS_TEXT[pv.DATA])

    def test_a_worker_process_carries_the_run(self):
        import subprocess
        from concurrent.futures import ProcessPoolExecutor
        import multiprocessing
        run = pv.start_run(b"x\n")
        code = ("import json, sys; sys.path.insert(0, sys.argv[1]); from improc import provenance as pv; "
                "print(json.dumps(pv.record('lmproc', 'worker')))")
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        for same in (False, True):
            os.environ[pv.ENV_IDENTICAL_BYTES] = "1" if same else "0"
            env[pv.ENV_IDENTICAL_BYTES] = os.environ[pv.ENV_IDENTICAL_BYTES]
            r = subprocess.run([sys.executable, "-c", code, str(ROOT)], capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            child = json.loads(r.stdout)
            if same:
                self.assertEqual(tuple(child), pv.RECORD_KEYS)
            else:
                self.assertEqual((child["run_id"], child["created_utc"]), (run["run_id"], run["created_utc"]))
                self.assertEqual(child["install_id"], pv.install_id())
            with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as ex:
                pooled = ex.submit(pv.record, "lmproc", "flim").result(timeout=120)
            self.assertEqual("run_id" in pooled, not same)
            if not same:
                self.assertEqual(pooled["run_id"], run["run_id"])

    def test_command_lines_refuse_an_unknown_value_with_exit_code_2(self):
        os.environ[pv.ENV_IDENTICAL_BYTES] = "yes"
        target, copy = self.dir / "qs", self.dir / "template.yaml"
        (self.dir / "m").mkdir()
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            codes = [icli.main(["quickstart", str(target)]), icli.main(["provenance", "--show"]),
                     icli.main(["provenance", "--explain"]), icli.main(["verify", str(self.dir / "m")]),
                     icli.main(["templates", "--list"]),
                     icli.main(["templates", sorted(icli.rs.template_names())[0], "--out", str(copy)])]
        self.assertEqual(codes, [2] * 6)
        self.assertEqual(err.getvalue().count(pv.ENV_IDENTICAL_BYTES), 6)
        self.assertFalse(target.exists())                      # refused before anything was written
        self.assertFalse(copy.exists())

    def test_every_command_takes_the_option(self):
        # one script can pass --identical-bytes to every command line of the toolkit; where the command embeds no
        # record the option changes nothing, and `provenance --show` shows the record of a run with the switch
        (self.dir / "m").mkdir()
        cases = {("provenance", "--explain"): 0, ("templates", "--list"): 0, ("verify", str(self.dir / "m")): 2}
        for argv, code in cases.items():
            os.environ.pop(pv.ENV_IDENTICAL_BYTES, None)
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                self.assertEqual(icli.main([*argv, "--identical-bytes"]), code, argv)
            self.assertNotIn("unrecognized arguments", err.getvalue(), argv)
            self.assertEqual(os.environ.get(pv.ENV_IDENTICAL_BYTES), "1", argv)
        for argv, line in ((["provenance", "--show"], "identical bytes off"),
                           (["provenance", "--show", "--identical-bytes"], "identical bytes on")):
            os.environ.pop(pv.ENV_IDENTICAL_BYTES, None)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(icli.main(argv), 0)
            self.assertIn(line, out.getvalue())


    def test_every_command_line_shows_every_name(self):
        """Each one that takes the option above also sees to it that a letter which its output cannot hold is shown as an
        escape and does not end the run (KNOWN_ISSUES 76; the effect: tests/improc/test_earlier_runs.py)."""
        texts = {p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8")
                 for arm in ("improc", "lmproc", "emproc") for p in (ROOT / arm).rglob("*.py")}
        takes = {p for p, text in texts.items() if re.search(r"^ +(\w+ = )?_?\w+\.identical_bytes_switch\(", text, re.M)}
        self.assertGreater(len(takes), 10)
        self.assertEqual({p for p in takes if ".show_every_name()\n" not in texts[p]}, {"improc/quickstart.py"})   # from improc.cli


class TestRecordIsTheSameInEveryRun(Isolated):
    """With identical bytes (IMPROC_IDENTICAL_BYTES=1, --identical-bytes) the embedded record holds no run key."""

    def setUp(self):
        super().setUp()
        os.environ[pv.ENV_IDENTICAL_BYTES] = "1"

    def test_two_runs_one_record(self):
        pv.start_run(b"config one\n")
        a, run_a = pv.record("lmproc", "convert", conversion_id="x"), pv.run_record()
        time.sleep(1.1)                                        # the start time has a resolution of one second
        pv.start_run(b"config two\n")
        b, run_b = pv.record("lmproc", "convert", conversion_id="x"), pv.run_record()
        self.assertEqual(a, b)
        self.assertEqual(pv.record_json(a), pv.record_json(b))
        for k in ("run_id", "created_utc", "config_sha256"):
            self.assertNotEqual(run_a[k], run_b[k], k)

    def test_conversion_id_and_uuid(self):
        one = pv.conversion_id({"/data/a/img.vsi": "aa", "/data/a/_img_/stack1/frame_t.ets": "bb"}, 0)
        moved = pv.conversion_id({"/elsewhere/img.vsi": "aa", "/x/frame_t.ets": "bb"}, 0)
        self.assertEqual(one, moved)                          # the folder does not enter, only names and hashes
        self.assertRegex(one, r"^[0-9a-f]{64}$")
        self.assertNotEqual(one, pv.conversion_id({"img.vsi": "aa", "frame_t.ets": "bc"}, 0))   # another source
        self.assertNotEqual(one, pv.conversion_id({"img.vsi": "aa", "frame_t.ets": "bb"}, 1))   # another series
        self.assertNotEqual(one, pv.conversion_id({"img.vsi": "aa", "frame_t.ets": "bb"}, 0, "9.9.9"))
        u = pv.conversion_uuid(one)
        self.assertTrue(u.startswith("urn:uuid:"))
        self.assertEqual(uuid.UUID(u[len("urn:uuid:"):]).version, 5)
        self.assertEqual(u, pv.conversion_uuid(one))
        self.assertNotEqual(u, pv.conversion_uuid(pv.conversion_id("cc", 0)))

    def test_two_source_files_of_one_name(self):
        """Known issue 29: files of one name in two folders both enter, each with its folder inside the source."""
        def files(top, one, two, sep="/"):
            return {sep.join((top, *k.split("/"))): v for k, v in
                    {"img.vsi": "aa", "_img_/stack1/frame_t.ets": one, "_img_/stack2/frame_t.ets": two}.items()}
        names = pv.source_names(files("/data/a", "bb", "cc"))
        self.assertEqual(sorted(names.values()), ["_img_/stack1/frame_t.ets", "_img_/stack2/frame_t.ets", "img.vsi"])
        self.assertEqual(pv.source_names(names.values()), {n: n for n in names.values()})       # names stay names
        one = pv.conversion_id(files("/data/a", "bb", "cc"), 0)
        self.assertEqual(one, pv.conversion_id({names[k]: v for k, v in files("/data/a", "bb", "cc").items()}, 0))
        self.assertEqual(one, pv.conversion_id(files("/elsewhere", "bb", "cc"), 0))             # moved
        self.assertEqual(one, pv.conversion_id(files("X:\\elsewhere", "bb", "cc", "\\"), 0))    # on Windows
        for other in (("bX", "cc"), ("bb", "cX"), ("cc", "bb")):                                # each file counts
            self.assertNotEqual(one, pv.conversion_id(files("/data/a", *other), 0), other)
        self.assertEqual(pv.source_names([]), {})


class TestSavez(Isolated):
    def test_same_bytes_on_every_platform_and_readable(self):
        """numpy.savez_compressed writes the operating system into each ZIP member header (0 on Windows, 3
        elsewhere: zipfile.ZipInfo); savez writes 3 and a fixed mode and date everywhere."""
        arrays = dict(t0=np.arange(24, dtype=np.float32).reshape(2, 3, 4), bin=np.int32(2),
                      meta=np.bytes_(json.dumps({"k": 1})))
        a, b, c, d = (self.dir / n for n in ("a.npz", "b.npz", "c.npz", "d.npz"))
        pv.savez(a, **arrays)
        np.savez_compressed(c, **arrays)
        other = "linux" if sys.platform == "win32" else "win32"
        with mock.patch.object(sys, "platform", other):
            pv.savez(b, **arrays)
            np.savez_compressed(d, **arrays)
        self.assertEqual(sha(a), sha(b))
        self.assertNotEqual(sha(c), sha(d))                   # the reason for savez
        time.sleep(2.1)                                       # ZIP times have a resolution of two seconds
        pv.savez(d, **arrays)
        self.assertEqual(sha(a), sha(d))
        with np.load(a) as z:
            self.assertEqual(sorted(z.files), ["bin", "meta", "t0"])
            np.testing.assert_array_equal(z["t0"], arrays["t0"])
            self.assertEqual(int(z["bin"]), 2)
            self.assertEqual(json.loads(z["meta"].tobytes().decode()), {"k": 1})
        with zipfile.ZipFile(a) as zf:
            self.assertEqual({i.date_time for i in zf.infolist()}, {(1980, 1, 1, 0, 0, 0)})
            self.assertEqual({i.compress_type for i in zf.infolist()}, {zipfile.ZIP_DEFLATED})


@unittest.skipIf(plt is None, "matplotlib needed")
class TestPdfMetadata(Isolated):
    def write(self, path, md):
        fig, ax = plt.subplots(figsize=(2, 2))
        ax.plot([0, 1], [1, 0])
        fig.savefig(path, metadata=md)
        plt.close(fig)

    def test_no_date_unless_source_date_epoch(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SOURCE_DATE_EPOCH", None)
            md = pv.pdf_metadata({"Title": "t"})
            self.assertEqual(md, {"Title": "t", "CreationDate": None})
            self.write(self.dir / "a.pdf", md)
            time.sleep(1.1)
            self.write(self.dir / "b.pdf", pv.pdf_metadata({"Title": "t"}))
            self.assertEqual(sha(self.dir / "a.pdf"), sha(self.dir / "b.pdf"))
            self.assertNotIn(b"/CreationDate", (self.dir / "a.pdf").read_bytes())
        with mock.patch.dict(os.environ, {"SOURCE_DATE_EPOCH": "1700000000"}):
            md = pv.pdf_metadata({"Title": "t"})
            self.assertNotIn("CreationDate", md)              # honoured: matplotlib writes that date
            self.write(self.dir / "c.pdf", md)
            self.assertIn(b"/CreationDate (D:20231114", (self.dir / "c.pdf").read_bytes())


# ------------------------------------------------------------------------------------------------
class TestClasses(Isolated):
    def test_patterns(self):
        rr = ["run.log", "_pipeline/run.log", "x/conversion_log.csv", "meta/img_01.conversion.json",
              "run_config.used.yaml", "source_hashes.csv", "report/run_info.json", "review/render_log_round2.csv",
              "averages/_thumbs/_log.csv", "intensity/intensity_metrics_log.csv"]
        data = ["tif/img_01.ome.tif", "meta/img_01.proj.npz", "png/a__merge_all.png", "reports/channel_table.csv",
                "intensity/per_image_mask.csv", "intensity/verification_summary.json", "a__analysis.json",
                "catalog/micrographs.csv", "logo.png",
                "analysis/HeLa_log_phase__intensity_stats.csv", "2030_01_01_Ab_log_phase/analysis/a__ch00_intensity.csv",
                "analysis/growth_log.csv", "x_conversion_log.csv", "render_log_round2.csv/a.csv"]
        for p in rr:
            self.assertEqual(pv.output_class(p), pv.RUN_RECORD, p)
        for p in data:
            self.assertEqual(pv.output_class(p), pv.DATA, p)

    def test_manifest_records_the_class_and_verify_counts_data_only(self):
        out = self.run_folder({"t.csv": b"a\n1\n", "run.log": b"[t] start\n", "meta/a.conversion.json": b"{}"})
        doc = json.loads((out / pv.MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertEqual({e["path"]: e["class"] for e in doc["files"]},
                         {"t.csv": "data", "run.log": "run-record", "meta/a.conversion.json": "run-record"})
        self.assertEqual(doc["classes"], pv.CLASS_TEXT)
        with open(out / "run.log", "ab") as fh:                 # a later command appends to the log
            fh.write(b"[t] next command\n")
        self.assertEqual(pv.verify_manifest(out / pv.MANIFEST_NAME), [])
        self.assertEqual([(e["path"], e["status"]) for e in pv.check_manifest(out / pv.MANIFEST_NAME)
                          if e["status"] != "same"], [("run.log", "changed")])
        (out / "run.log").unlink()
        self.assertEqual(pv.verify_manifest(out / pv.MANIFEST_NAME), ["run.log: missing"])

    def test_a_table_of_an_image_with_log_in_its_name(self):
        """Known issue 140: a changed table was called a run-record, "expected to differ", and verify said OK. The manifests of
        1.2.0 to 1.4.0 hold that class; their files are checked as data now, and a true log is still not counted."""
        table = "2030_01_01_Ab_x/analysis/HeLa_log_phase__intensity_stats.csv"
        out = self.run_folder({table: b"mean\n100\n", "run.log": b"[t] start\n"})
        manifest = out / pv.MANIFEST_NAME
        doc = json.loads(manifest.read_text(encoding="utf-8"))
        for old in (False, True):
            if old:
                for e in doc["files"]:
                    e["class"] = pv.RUN_RECORD
                manifest.write_text(json.dumps(doc), encoding="utf-8")
            (out / table).write_bytes(b"mean\n100\n")
            self.assertEqual(pv.verify_manifest(manifest), [])
            (out / table).write_bytes(b"mean\n900\n")
            with open(out / "run.log", "ab") as fh:
                fh.write(b"[t] next\n")
            self.assertEqual(pv.verify_manifest(manifest), [table + ": changed"])
            self.assertEqual({e["path"]: e["class"] for e in pv.check_manifest(manifest)}, {table: pv.DATA, "run.log": pv.RUN_RECORD})

    def test_a_damaged_conversion_record_counts(self):
        """Known issue 189: the only record of the checks of an image was "expected to differ", emptied or edited, and verify
        said OK. Only what a later command changes without listing it again is excused, and not when it is empty."""
        record, log = "2030_01_01_Ab_x/meta/a.conversion.json", "run.log"
        files = {record: b'{"status": "ok"}', log: b"[t] start\n", "source_hashes.csv": b"path,sha256\n",
                 "run_config.used.yaml": b"a: 1\n", "report/run_info.json": b"{}", "t.csv": b"a\n"}
        out = self.run_folder(files)
        self.assertEqual(verify_cli(out)[0], 0)
        for rel, data, code, word in ((record, b"", 1, "CHANGED  run-record"), (record, b'{"status": "ko"}', 1, "CHANGED  run-record"),
                                      ("report/run_info.json", b"[]", 1, "CHANGED  run-record"), (log, b"", 1, "CHANGED  run-record"),
                                      (log, files[log] + b"[t] next\n", 0, "changed  run-record"),
                                      ("source_hashes.csv", b"path,sha256\na,b\n", 0, "changed  run-record"),
                                      ("run_config.used.yaml", b"a: 2\n", 0, "changed  run-record")):
            with self.subTest(rel, data=data):
                (out / rel).write_bytes(data)
                got, so, _ = verify_cli(out)
                self.assertEqual(got, code, so)
                self.assertIn(f"  {word} {rel}", so)
                self.assertIn("1 run-record file(s) " + ("damaged or edited, 0 missing" if code else "changed (not counted): OK"), so)
                self.assertEqual(pv.verify_manifest(out / pv.MANIFEST_NAME), [rel + ": changed"] if code else [])
                (out / rel).write_bytes(files[rel])

    def test_manifest_before_1_2_0_without_classes(self):
        out = self.dir / "old"
        out.mkdir()
        (out / "run.log").write_bytes(b"x")
        (out / "t.csv").write_bytes(b"y")
        files = [{"path": n, "size": 1, "sha256": sha(out / n), "embedded": None} for n in ("run.log", "t.csv")]
        (out / pv.MANIFEST_NAME).write_text(json.dumps({"manifest_schema": "improc-manifest/1", "files": files}),
                                            encoding="utf-8")
        self.assertEqual([e["class"] for e in pv.check_manifest(out / pv.MANIFEST_NAME)], ["run-record", "data"])


# ------------------------------------------------------------------------------------------------
class TestVerifyCommand(Isolated):
    FILES = {"tif/a.ome.tif": b"II*\x00" + bytes(64), "png/a.png": b"\x89PNG" + bytes(16), "t.csv": b"a,b\n1,2\n",
             "run.log": b"[t] start\n"}

    def test_clean_folder_is_0_and_reports_nothing(self):
        out = self.run_folder(self.FILES)
        code, so, se = verify_cli(out)
        self.assertEqual(code, 0, so + se)
        self.assertNotIn("CHANGED", so)
        self.assertNotIn("MISSING", so)
        self.assertIn("0 data file(s) changed, 0 missing", so)
        self.assertNotIn(str(self.dir), so)                    # paths are relative to the folder given
        code, so, _ = verify_cli(out / pv.MANIFEST_NAME)        # the manifest itself may be named
        self.assertEqual(code, 0, so)

    def test_one_byte_changed_is_1_and_names_the_file(self):
        out = self.run_folder(self.FILES)
        data = bytearray((out / "tif/a.ome.tif").read_bytes())
        data[10] ^= 1
        (out / "tif/a.ome.tif").write_bytes(bytes(data))
        code, so, _ = verify_cli(out)
        self.assertEqual(code, 1, so)
        bad = [ln for ln in so.splitlines() if ln.strip().startswith(("CHANGED", "MISSING", "changed"))]
        self.assertEqual(len(bad), 1, so)
        self.assertIn("tif/a.ome.tif", bad[0])
        self.assertIn("data", bad[0])
        (out / "png/a.png").unlink()
        code, so, _ = verify_cli(out)
        self.assertEqual(code, 1)
        self.assertRegex(so, r"MISSING\s+data\s+png/a\.png")

    def test_changed_run_record_is_shown_with_its_class_and_not_counted(self):
        out = self.run_folder(self.FILES)
        with open(out / "run.log", "ab") as fh:
            fh.write(b"[t] a later command\n")
        code, so, _ = verify_cli(out)
        self.assertEqual(code, 0, so)
        self.assertRegex(so, r"changed\s+run-record\s+run\.log\s+\(run record: expected to differ; not counted\)")
        self.assertIn("1 run-record file(s) changed (not counted)", so)

    def test_missing_or_unreadable_manifest_is_2(self):
        code, _, se = verify_cli(self.dir / "absent")
        self.assertEqual(code, 2)
        self.assertIn("does not exist", se)
        (self.dir / "empty").mkdir()
        code, _, se = verify_cli(self.dir / "empty")
        self.assertEqual(code, 2)
        self.assertIn("no improc_manifest.json", se)
        (self.dir / "bad").mkdir()
        (self.dir / "bad" / pv.MANIFEST_NAME).write_text("{not json", encoding="utf-8")
        code, _, se = verify_cli(self.dir / "bad")
        self.assertEqual(code, 2)
        self.assertIn("cannot read", se)
        (self.dir / "bad" / pv.MANIFEST_NAME).write_text('{"record": {}}', encoding="utf-8")
        self.assertEqual(verify_cli(self.dir / "bad")[0], 2)
        self.assertEqual(icli.main(["verify"]), 2)              # wrong command line

    def test_manifest_that_lists_no_file_is_2_never_ok(self):
        """A manifest whose "files" is not a non-empty JSON array lists nothing that could be checked: exit code 2
        with "cannot read" on stderr, never "OK" with exit code 0 (as 1.2.0 release candidates did for [], {}, "")."""
        bad = self.dir / "nofiles"
        bad.mkdir()
        for files in ([], {}, "", None, 0, {"path": "a", "size": 1, "sha256": "0" * 64}):
            with self.subTest(files=files):
                (bad / pv.MANIFEST_NAME).write_text(json.dumps({"files": files}), encoding="utf-8")
                code, so, se = verify_cli(bad)
                self.assertEqual(code, 2, so + se)
                self.assertIn("cannot read", se)
                self.assertNotIn("OK", so)
                with self.assertRaises(ValueError):
                    pv.check_manifest(bad / pv.MANIFEST_NAME)
                with self.assertRaises(ValueError):
                    pv.verify_manifest(bad / pv.MANIFEST_NAME)
        for doc in ({"record": {}}, [{"path": "a", "size": 1, "sha256": "0" * 64}]):   # no "files"; not an object
            with self.subTest(doc=doc):
                (bad / pv.MANIFEST_NAME).write_text(json.dumps(doc), encoding="utf-8")
                self.assertEqual(verify_cli(bad)[0], 2)
                with self.assertRaises(ValueError):
                    pv.check_manifest(bad / pv.MANIFEST_NAME)
        (bad / pv.MANIFEST_NAME).write_text(json.dumps({"files": []}), encoding="utf-8")
        _, _, se = verify_cli(bad)
        self.assertIn("lists no file", se)
        # a real manifest with files is still read: one file, unchanged -> 0
        out = self.run_folder({"t.csv": b"1\n"})
        self.assertEqual(verify_cli(out)[0], 0)
        self.assertEqual(len(pv.check_manifest(out / pv.MANIFEST_NAME)), 1)

    def test_superseded_manifests_only_on_request(self):
        out = self.run_folder({"t.csv": b"1\n"})
        before = pv.snapshot_roots([out])
        pv.start_run(None)
        (out / "t.csv").write_bytes(b"2\n")                    # a second run rewrites the table
        pv.write_run_manifests([out], before, "lmproc", "report")
        code, so, _ = verify_cli(out)
        self.assertEqual(code, 0, so)
        self.assertIn("1 superseded manifest(s) not checked", so)
        code, so, _ = verify_cli(out, "--include-superseded")
        self.assertEqual(code, 1, so)                          # correct for the earlier manifest: t.csv was replaced
        self.assertRegex(so, r"CHANGED\s+data\s+t\.csv")

    # ---- a file that only the manifest of an earlier run lists --------------------------------------------
    def later_run(self, out: Path, files: dict, created: str | None = None, step="convert", moved=()) -> Path:
        """A run that writes `files` (relative path -> bytes) into `out` and lists only these in its manifest;
        the manifest that was there is moved to _superseded/, as every command line does. created: its
        run.created_utc (given where two runs of one test must not fall into one second of the clock). moved: the files
        that it moves aside before it writes, 5 seconds after its start, as LmProc does, and lists as moved."""
        pv.start_run(None)
        moves = [self.move_aside(out / rel, created) for rel in moved]
        for rel, data in files.items():
            (out / rel).parent.mkdir(parents=True, exist_ok=True)
            (out / rel).write_bytes(data)
        run = pv.run_record()
        if created:
            run = dict(run, created_utc=created)
        self.run_block = run
        return pv.write_manifest(out, [out / rel for rel in files], pv.record("lmproc", step), run, moves)

    @staticmethod
    def move_aside(path: Path, created: str) -> tuple:
        """Move a file to _superseded/ as LmProc does, in a run that began at `created`; (path, new path)."""
        at = dt.datetime.fromisoformat(created) + dt.timedelta(seconds=5)
        to = path.parent / "_superseded" / f"{at:%Y%m%dT%H%M%SZ}__{path.name}"
        to.parent.mkdir(exist_ok=True)
        path.rename(to)
        return path, to

    @staticmethod
    def flagged(so: str) -> list:
        """The paths of the lines `  CHANGED|MISSING|changed  <class>  <path>`, in the order printed."""
        return [ln.split()[2] for ln in so.splitlines() if ln.strip().startswith(("CHANGED", "MISSING", "changed"))]

    def superseded(self, out: Path) -> list:
        return sorted(p for p in (out / "_superseded").rglob("*" + pv.MANIFEST_NAME))

    def test_second_run_rewrites_one_file_and_the_other_is_still_checked(self):
        out = self.dir / "out"
        self.later_run(out, {"tif/a.ome.tif": b"A" * 100, "tif/b.ome.tif": b"B" * 100})
        self.later_run(out, {"tif/b.ome.tif": b"b" * 100})              # the second run rewrites b only
        code, so, se = verify_cli(out)
        self.assertEqual(code, 0, so + se)
        old = self.superseded(out)[0].relative_to(out).as_posix()
        self.assertIn(f"manifest {old}: 1 of 2 files checked (listed in no newer manifest) (1 data, 0 run-record)",
                      so)
        self.assertIn("verify: 2 manifest(s), 2 files; 0 data file(s) changed, 0 missing; 0 run-record file(s) "
                      "changed (not counted); 1 file(s) checked against an earlier run's manifest: OK", so)
        self.assertNotIn("not checked", so)
        (out / "tif/a.ome.tif").write_bytes(b"X" * 100)                 # a changes later; the size is the same
        code, so, _ = verify_cli(out)
        self.assertEqual(code, 1, so)
        self.assertEqual(self.flagged(so), ["tif/a.ome.tif"], so)       # b is not reported
        self.assertRegex(so, r"CHANGED\s+data\s+tif/a\.ome\.tif")
        self.assertIn("DIFFERENCES FOUND", so)

    def test_the_manifests_of_earlier_runs_are_gone(self):
        """Known issue 193: without `_superseded/` the files of the earlier runs are not checked, and the result was OK."""
        out = self.dir / "out"
        self.later_run(out, {"tif/a.ome.tif": b"A" * 100, "t.csv": b"1"})
        self.assertEqual(json.loads((out / pv.MANIFEST_NAME).read_text(encoding="utf-8"))["replaces"], "")
        self.later_run(out, {"t.csv": b"2"})
        self.later_run(out, {"t.csv": b"3"})
        now = json.loads((out / pv.MANIFEST_NAME).read_text(encoding="utf-8"))["replaces"]
        self.assertIn(out / now, self.superseded(out))
        self.assertEqual(verify_cli(out)[0], 0)
        (out / "tif/a.ome.tif").write_bytes(b"X" * 100)
        kept = self.dir / "kept"
        (out / "_superseded").rename(kept)
        code, so, _ = verify_cli(out)
        self.assertEqual(code, 1, so)
        self.assertRegex(so, rf"MISSING  manifest   {re.escape(now)}  \(of an earlier run; it can list some of the 1 files")
        self.assertIn("NOT CHECKED: 1 file(s)", so)
        self.assertIn("1 missing", so)
        kept.rename(out / "_superseded")                                # put back: the changed file is found
        self.assertEqual(self.flagged(verify_cli(out)[1]), ["tif/a.ome.tif"])
        (out / json.loads((out / now).read_text(encoding="utf-8"))["replaces"]).unlink()      # the first one only
        code, so, _ = verify_cli(out)
        self.assertEqual((code, so.count("MISSING  manifest")), (1, 1), so)
        (out / "tif/a.ome.tif").unlink()                                # no file is left that nothing lists: nothing depends on it
        self.assertEqual(verify_cli(out)[0], 0)

    def test_the_manifest_that_a_pipeline_archived_is_named(self):
        """`lmproc catalog` moves the tables of work_dir and their manifest to `_superseded/<UTC time>/`."""
        out = self.dir / "out"
        self.later_run(out, {"t.csv": b"1"})
        aside = out / "_superseded" / "20300102T101500Z"
        aside.mkdir(parents=True)
        (out / pv.MANIFEST_NAME).rename(aside / pv.MANIFEST_NAME)
        self.later_run(out, {"u.csv": b"1"})
        doc = json.loads((out / pv.MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertEqual(doc["replaces"], f"_superseded/20300102T101500Z/{pv.MANIFEST_NAME}")

    def test_second_run_rewrites_only_a_record_and_the_data_are_still_checked(self):
        out = self.dir / "out"
        first = {"s/tif/x.ome.tif": b"II*\x00" + bytes(64), "s/proj/x.proj.npz": b"PK" + bytes(30),
                 "s/meta/x.conversion.json": b'{"status": "ok"}'}
        self.later_run(out, first)
        self.later_run(out, {"s/meta/x.conversion.json": b'{"status": "ok", "output_sha256": "00"}'})
        code, so, se = verify_cli(out)
        self.assertEqual(code, 0, so + se)
        self.assertIn(f"manifest {pv.MANIFEST_NAME}: 1 files (0 data, 1 run-record)", so)
        self.assertIn("2 of 3 files checked (listed in no newer manifest) (2 data, 0 run-record)", so)
        self.assertIn("verify: 2 manifest(s), 3 files;", so)
        self.assertIn("; 2 file(s) checked against an earlier run's manifest", so)
        self.assertEqual(self.flagged(so), [])                          # the rewritten record is not held against
        data = bytearray((out / "s/tif/x.ome.tif").read_bytes())        # the earlier manifest
        data[20] ^= 1
        (out / "s/tif/x.ome.tif").write_bytes(bytes(data))
        code, so, _ = verify_cli(out)
        self.assertEqual(code, 1, so)
        self.assertEqual(self.flagged(so), ["s/tif/x.ome.tif"], so)

    def test_file_replaced_by_a_later_run_is_reported_only_with_include_superseded(self):
        out = self.dir / "out"
        self.later_run(out, {"a.csv": b"1\n", "b.csv": b"1\n"}, created="2030-01-01T00:00:00+00:00")
        self.later_run(out, {"b.csv": b"2\n"}, created="2030-01-02T00:00:00+00:00")
        self.later_run(out, {"b.csv": b"3\n", "c.csv": b"3\n"}, created="2030-01-03T00:00:00+00:00")
        code, so, se = verify_cli(out)
        self.assertEqual(code, 0, so + se)                              # b: the current manifest lists the new one
        self.assertEqual(self.flagged(so), [])
        self.assertIn("1 of 2 files checked (listed in no newer manifest)", so)      # a, from the first run
        self.assertIn("verify: 2 manifest(s), 3 files;", so)
        self.assertIn("; 1 file(s) checked against an earlier run's manifest", so)
        self.assertIn("; 1 superseded manifest(s) not checked (--include-superseded)", so)   # the second: b only
        code, so, _ = verify_cli(out, "--include-superseded")
        self.assertEqual(code, 1, so)                                   # every manifest in full, in its own right
        self.assertEqual(self.flagged(so), ["b.csv", "b.csv"], so)
        self.assertIn("verify: 3 manifest(s), 5 files; 2 data file(s) changed", so)
        self.assertNotIn("earlier run's manifest", so)
        out, rec = self.dir / "records", "s/meta/x.conversion.json"     # a record that a later run wrote again is neither damaged nor edited
        self.later_run(out, {rec: b"1\n"}, created="2030-01-01T00:00:00+00:00")
        self.later_run(out, {rec: b"2\n"}, created="2030-01-02T00:00:00+00:00")
        self.later_run(out, {"c.csv": b"3\n"}, created="2030-01-03T00:00:00+00:00")
        code, so, _ = verify_cli(out, "--include-superseded")
        self.assertEqual((code, self.flagged(so)), (0, [rec]), so)
        self.assertIn("a later run wrote it again, and it is as that run left it; not counted", so)
        for data, times in ((b"9\n", 2), (b"1\n", 1)):                  # edited; or the earlier one put back: not as the last run left it
            (out / rec).write_bytes(data)
            code, so, _ = verify_cli(out, "--include-superseded")
            self.assertEqual((code, so.count("CHANGED  run-record"), verify_cli(out)[0]), (1, times, 1), so)
            if times == 2:                                              # also when the later run's clock was behind, or one manifest is named
                (out / rec).write_bytes(b"2\n")
        self.assertEqual(verify_cli(out)[0], 1)
        for k, second in enumerate(("2029-12-31T23:58:00+00:00", "2030-01-01T00:00:00+00:00", "2030-01-02T00:00:00+00:00")):
            out = self.dir / f"clock{k}"
            self.later_run(out, {rec: b"1\n"}, created="2030-01-01T00:00:00+00:00")
            self.later_run(out, {rec: b"2\n"}, created=second)
            old, = (out / "_superseded").glob("*improc_manifest.json")
            for said in ((out, "--include-superseded"), (old,), (old, "--include-superseded")):
                code, so, _ = verify_cli(*said)
                self.assertEqual((code, self.flagged(so)), (0, [rec]), so)
            (out / rec).write_bytes(b"1\n")                             # the record of the first run is not that of the last one
            self.assertEqual((verify_cli(out)[0], verify_cli(out, "--include-superseded")[0]), (1, 1))
        out = self.dir / "copy"                                         # an archived copy of a record was damaged: no later run wrote it
        self.later_run(out, {"conversion_log.csv": b"1\n"}, created="2030-01-01T00:00:00+00:00")
        folder = out / "_superseded" / "20300102T000000Z"
        folder.mkdir(parents=True)
        (folder / "conversion_log.csv").write_bytes(b"1\n")
        (out / "improc_manifest.json").rename(folder / "improc_manifest.json")
        self.later_run(out, {"conversion_log.csv": b"2\n"}, created="2030-01-02T00:00:00+00:00")
        self.assertEqual(verify_cli(out, "--include-superseded")[0], 0)
        (folder / "conversion_log.csv").write_bytes(b"damaged\n")
        self.assertEqual(verify_cli(out, "--include-superseded")[0], 1)
        out = self.dir / "folder"                                       # the folder _superseded itself; and an output folder that lies in one
        self.later_run(out, {rec: b"1\n"}, created="2030-01-01T00:00:00+00:00")
        self.later_run(out, {rec: b"2\n"}, created="2030-01-02T00:00:00+00:00")
        for more in ((), ("--include-superseded",)):
            code, so, _ = verify_cli(out / "_superseded", *more)
            self.assertEqual((code, self.flagged(so)), (0, [rec]), so)
        for name in ("out", "20300101_study"):
            aside = self.dir / "old" / "_superseded" / name
            shutil.copytree(out, aside)
            self.assertEqual((verify_cli(aside)[0], verify_cli(aside / "improc_manifest.json")[0]), (0, 0), name)
        with mock.patch.object(pv, "file_sha256", side_effect=PermissionError(13, "Permission denied")):     # a record that nobody can open now: exit code 2, as without the option
            code, so, se = verify_cli(out, "--include-superseded")
        self.assertEqual((code, "Traceback" in se), (2, False), so + se)
        (out / "improc_manifest.json").write_bytes(b"")                 # what the last run left is not known: exit code 2, and no record is called edited
        old, = (out / "_superseded").glob("*improc_manifest.json")
        code, so, se = verify_cli(old)
        self.assertEqual((code, "cannot read" in se, "CHANGED" in so), (2, True, False), so + se)

    def test_newest_superseded_manifest_that_lists_a_file_is_the_one_used(self):
        """Three runs write a; the third manifest is superseded by a run that writes b. a is checked against the
        third (the newest that lists it), whatever the names of the superseded manifests sort to."""
        out = self.dir / "out"
        self.later_run(out, {"a.csv": b"1\n"}, created="2030-01-03T00:00:00+00:00")
        self.later_run(out, {"a.csv": b"2\n"}, created="2030-01-01T00:00:00+00:00")      # clock set back: older
        code, so, _ = verify_cli(out)
        self.assertEqual(code, 0, so)                                   # the current manifest wins over any date
        self.later_run(out, {"b.csv": b"9\n"}, created="2030-01-04T00:00:00+00:00")
        code, so, _ = verify_cli(out)
        self.assertEqual(code, 1, so)                                   # by created_utc the first is the newer:
        self.assertEqual(self.flagged(so), ["a.csv"], so)               # a is no longer what that run wrote
        (out / "a.csv").write_bytes(b"1\n")
        code, so, _ = verify_cli(out)
        self.assertEqual(code, 0, so)
        self.assertIn("; 1 file(s) checked against an earlier run's manifest; 1 superseded manifest(s) not checked",
                      so)

    def test_manifest_without_created_utc_is_ordered_by_the_stamp_in_its_name(self):
        out = self.dir / "out"
        sup = out / "_superseded"
        sup.mkdir(parents=True)
        (out / "a.csv").write_bytes(b"2\n")
        (out / "b.csv").write_bytes(b"9\n")

        def manifest(path, content, run=None):
            path.parent.mkdir(parents=True, exist_ok=True)
            doc = {"files": [{"path": "a.csv", "size": len(content), "sha256": hashlib.sha256(content).hexdigest()}]}
            if run:
                doc["run"] = run
            path.write_text(json.dumps(doc), encoding="utf-8")
            return path

        first = manifest(sup / ("20300101T000000Z_aaaaaa__" + pv.MANIFEST_NAME), b"1\n",
                         {"created_utc": "2031-01-01T00:00:00+00:00"})  # one has a date, the other none: by name
        second = manifest(sup / "20300102T000000Z" / pv.MANIFEST_NAME, b"2\n")
        (out / pv.MANIFEST_NAME).write_text(json.dumps({"files": [
            {"path": "b.csv", "size": 2, "sha256": hashlib.sha256(b"9\n").hexdigest()}]}), encoding="utf-8")
        os.utime(second, ns=(1, 1))                                     # the file time does not decide
        code, so, se = verify_cli(out)
        self.assertEqual(code, 0, so + se)
        self.assertIn(f"manifest _superseded/20300102T000000Z/{pv.MANIFEST_NAME}: 1 of 1 files checked", so)
        self.assertNotIn(first.name, so)
        self.assertIn("; 1 superseded manifest(s) not checked", so)
        (out / "a.csv").write_bytes(b"1\n")                            # what the older manifest lists
        code, so, _ = verify_cli(out)
        self.assertEqual(code, 1, so)
        self.assertEqual(self.flagged(so), ["a.csv"], so)

    def test_nested_output_folders_every_path_is_checked_once(self):
        """A work folder inside the output folder, each with a current and a superseded manifest. Both list a
        path of the same name (t.csv); each is resolved against the base of its own manifest."""
        out = self.dir / "out"
        work = out / "_pipeline"
        self.later_run(out, {"tif/a.ome.tif": b"A" * 50, "tif/b.ome.tif": b"B" * 50, "t.csv": b"out 1\n"})
        self.later_run(work, {"catalog.csv": b"c 1\n", "t.csv": b"work 1\n", "plan.csv": b"p 1\n"})
        self.later_run(out, {"tif/b.ome.tif": b"b" * 50})
        self.later_run(work, {"catalog.csv": b"c 2\n"})
        code, so, se = verify_cli(out)
        self.assertEqual(code, 0, so + se)
        self.assertEqual(self.flagged(so), [])
        lines = [ln for ln in so.splitlines() if ln.startswith("manifest ")]
        self.assertEqual(len(lines), 4, so)
        self.assertEqual(sum("2 of 3 files checked (listed in no newer manifest) (2 data, 0 run-record)" in ln
                             for ln in lines), 2, so)
        self.assertTrue(any(ln.startswith("manifest _pipeline/_superseded/") for ln in lines), so)
        self.assertIn("verify: 4 manifest(s), 6 files;", so)             # six files lie there; each once
        self.assertIn("; 4 file(s) checked against an earlier run's manifest: OK", so)
        self.assertNotIn("not checked", so)
        (work / "t.csv").write_bytes(b"work 2\n")                       # the t.csv of the work folder only
        code, so, _ = verify_cli(out)
        self.assertEqual(code, 1, so)
        self.assertEqual(self.flagged(so), ["t.csv"], so)
        block = so[so.index("manifest _pipeline/_superseded/"):]
        self.assertRegex(block.splitlines()[1], r"CHANGED\s+data\s+t\.csv")
        code, so, _ = verify_cli(work)                                  # the work folder alone
        self.assertEqual(code, 1, so)
        self.assertIn("verify: 2 manifest(s), 3 files; 1 data file(s) changed", so)

    def test_file_listed_only_in_a_superseded_manifest_is_missing(self):
        out = self.dir / "out"
        self.later_run(out, {"tif/a.ome.tif": b"A" * 100, "tif/b.ome.tif": b"B" * 100})
        self.later_run(out, {"tif/b.ome.tif": b"b" * 100})
        (out / "tif/a.ome.tif").unlink()
        code, so, _ = verify_cli(out)
        self.assertEqual(code, 1, so)
        self.assertRegex(so, r"MISSING\s+data\s+tif/a\.ome\.tif")
        self.assertEqual(self.flagged(so), ["tif/a.ome.tif"], so)
        self.assertIn("0 data file(s) changed, 1 missing", so)

    BAD, GOOD, REC = "s/tif/_failed/x.ome.tif", "s/tif/x.ome.tif", "s/meta/x.conversion.json"
    BAD_1_3_0 = "s/tif/x.FAILED.ome.tif"

    def for_both_names(self):
        """Yields once for each name of a failed file: that of 1.3.0 and earlier, and the present one."""
        for self.BAD in (self.BAD_1_3_0, type(self).BAD):
            shutil.rmtree(self.dir / "out", ignore_errors=True)
            yield self.BAD

    def failed_then_converted(self) -> Path:
        """What LmProc `convert` leaves: run 1 writes the failed file of x (a check failed), its record and y; run 2
        converts x again, moves the failed file to _superseded/ beside it and writes x.ome.tif and its record."""
        out = self.dir / "out"
        self.later_run(out, {self.BAD: b"bad" * 30, self.REC: b"failed", "s/tif/y.ome.tif": b"Y" * 90},
                       created="2030-01-01T00:00:00+00:00")
        aside = (out / self.BAD).parent / "_superseded" / ("20300102T000000Z__" + Path(self.BAD).name)
        aside.parent.mkdir()
        (out / self.BAD).rename(aside)
        self.later_run(out, {self.GOOD: b"good" * 30, self.REC: b"ok"}, created="2030-01-02T00:00:00+00:00")
        return out

    def test_failed_conversion_converted_by_a_later_run_is_not_missing(self):
        for _ in self.for_both_names():
            out = self.failed_then_converted()
            code, so, se = verify_cli(out)
            self.assertEqual((code, self.flagged(so)), (0, []), so + se)
            self.assertIn("1 of 3 files checked (listed in no newer manifest) (1 data, 0 run-record)", so)       # y
            self.later_run(out, {"t.csv": b"1\n"}, created="2030-01-03T00:00:00+00:00")     # both manifests superseded
            code, so, se = verify_cli(out)
            self.assertEqual((code, self.flagged(so)), (0, []), so + se)
            code, so, _ = verify_cli(out, "--include-superseded")           # the first manifest in its own right
            self.assertEqual((code, self.flagged(so)), (1, [self.REC, self.BAD]), so)

    def test_replaced_failed_conversion_hides_no_missing_or_changed_file(self):
        """The good file and every other file are still checked, with the good file in the current manifest and in
        a superseded one; a failed file that is still in its place is checked too."""
        for _ in self.for_both_names():
            for later in (False, True):
                for path, change in ((self.GOOD, None), (self.GOOD, b"GOOD" * 30), (self.GOOD, b"g"),
                                     ("s/tif/y.ome.tif", None), ("s/tif/y.ome.tif", b"Z" * 90), (self.BAD, b"BAD" * 30)):
                    with self.subTest(later=later, path=path, change=change):
                        out = self.failed_then_converted()
                        if later:
                            self.later_run(out, {"t.csv": b"1\n"}, created="2030-01-03T00:00:00+00:00")
                        self.assertEqual(verify_cli(out)[0], 0)
                        if change is None:
                            (out / path).unlink()
                        else:
                            (out / path).write_bytes(change)
                        code, so, _ = verify_cli(out)
                        self.assertEqual((code, self.flagged(so)), (1, [path]), so)
                        self.assertIn("MISSING" if change is None else "CHANGED", so)
                        shutil.rmtree(out)

    def test_failed_conversion_that_nothing_replaced_is_missing(self):
        """The failed file is gone and no NEWER manifest lists x.ome.tif: none lists it, only an older one does
        (converted, then failed when it was converted again), or a newer one lists it in another folder. Or
        nothing shows that it was a failed conversion of x: a source named "x.FAILED" that converted well gives the
        file name of 1.3.0, with a record of its own, also beside a failed conversion of a source named "x"."""
        for _ in self.for_both_names():
            out = self.dir / "out"
            bad = {self.BAD: b"b", self.REC: b"failed"}
            own = {self.BAD: b"b", "s/meta/x.FAILED.conversion.json": b"ok"}
            cases = {"no good file": [bad, {"t.csv": b"1"}],
                     "good file is older": [{self.GOOD: b"g"}, bad, {"t.csv": b"1"}],
                     "good file of another folder": [bad, {"r/tif/x.ome.tif": b"g"}],
                     "good file of another name": [bad, {"s/tif/x2.ome.tif": b"g"}],
                     "no record": [{self.BAD: b"b"}, {self.GOOD: b"g"}],
                     "a source named x.FAILED": [own, {self.GOOD: b"g", self.REC: b"ok"}]}
            if self.BAD == self.BAD_1_3_0:             # the present name is never that of another source
                cases["sources named x and x.FAILED"] = [{**own, self.REC: b"failed"},
                                                         {self.GOOD: b"g", self.REC: b"ok"}]
            for name, runs in cases.items():
                with self.subTest(name):
                    for day, files in enumerate(runs, 1):
                        self.later_run(out, files, created=f"2030-01-0{day}T00:00:00+00:00")
                    (out / self.BAD).unlink()
                    code, so, _ = verify_cli(out)
                    self.assertEqual((code, self.flagged(so)), (1, [self.BAD]), so)
                    shutil.rmtree(out)

    def test_failed_file_of_a_series_named_x_FAILED_beside_one_named_x_FAILED_FAILED(self):
        """The present place of a failed file (_failed/) belongs to one series only, whatever its name ends in: the
        record of a series "x.FAILED.FAILED" says nothing about the failed file of the series "x.FAILED"."""
        out = self.dir / "out"
        bad, rec = "s/tif/_failed/x.FAILED.ome.tif", "s/meta/x.FAILED.conversion.json"
        self.later_run(out, {bad: b"bad", rec: b"failed", "s/tif/x.FAILED.FAILED.ome.tif": b"other",
                             "s/meta/x.FAILED.FAILED.conversion.json": b"ok"}, created="2030-01-01T00:00:00+00:00")
        aside = out / "s/tif/_failed/_superseded/20300102T000000Z__x.FAILED.ome.tif"
        aside.parent.mkdir()
        (out / bad).rename(aside)
        self.later_run(out, {"s/tif/x.FAILED.ome.tif": b"good", rec: b"ok"}, created="2030-01-02T00:00:00+00:00")
        code, so, se = verify_cli(out)
        self.assertEqual((code, self.flagged(so)), (0, []), so + se)
        (out / "s/tif/x.FAILED.FAILED.ome.tif").unlink()                     # the other series is still looked for
        code, so, se = verify_cli(out)
        self.assertEqual((code, self.flagged(so)), (1, ["s/tif/x.FAILED.FAILED.ome.tif"]), so + se)

    def test_failed_file_of_1_3_0_whose_series_fails_again_is_not_missing(self):
        """An output folder of 1.3.0 with a failed series, run again by a later version, which gives the failed file
        another name: x.FAILED.ome.tif is moved to _superseded/, _failed/x.ome.tif is written. Every other file is
        still looked for, the new failed file and one of a source named "x.FAILED" too."""
        old, new = self.BAD_1_3_0, self.BAD
        for name, first, change, expected in (
                ("nothing is lost", {old: b"b", self.REC: b"failed"}, None, []),
                ("another file is lost", {old: b"b", self.REC: b"failed", "s/tif/y.ome.tif": b"y"}, "s/tif/y.ome.tif",
                 ["s/tif/y.ome.tif"]),
                ("the new failed file is lost", {old: b"b", self.REC: b"failed"}, new, [new]),
                ("no record of x", {old: b"b"}, None, [old]),
                ("a source named x.FAILED", {old: b"b", self.REC: b"failed", "s/meta/x.FAILED.conversion.json": b"ok"},
                 None, [old])):
            with self.subTest(name):
                out = self.dir / "out"
                shutil.rmtree(out, ignore_errors=True)
                self.later_run(out, first, created="2030-01-01T00:00:00+00:00")
                self.assertEqual(verify_cli(out)[0], 0)
                (out / old).unlink()
                self.later_run(out, {new: b"b2", self.REC: b"failed again"}, created="2030-01-02T00:00:00+00:00")
                if change:
                    (out / change).unlink()
                code, so, se = verify_cli(out)
                self.assertEqual((code, self.flagged(so)), (int(bool(expected)), expected), so + se)

    def test_failed_file_that_a_run_without_output_moved_aside(self):
        """The later run moved the failed file aside and then stopped with an error (the Java heap ran out), so no
        newer manifest lists a file of the series. The failed file itself, with the SHA-256 of the manifest, shows
        that it is not lost; a copy with another content, of another file or in another folder does not."""
        for _ in self.for_both_names():
            name = Path(self.BAD).name
            for where, content, lost in (("_superseded/20300102T000000Z__" + name, b"bad", False),
                                         ("_superseded/20300102T000000Z_2__" + name, b"bad", False),
                                         ("_superseded/20300102T000000Z__" + name, b"BAD", True),
                                         ("_superseded/20300102T000000Z__" + name, b"ba", True),
                                         ("_superseded/20300102T000000Z__x2" + name[1:], b"bad", True),
                                         ("_superseded/" + name, b"bad", True),
                                         ("other/20300102T000000Z__" + name, b"bad", True),
                                         (None, None, True)):
                with self.subTest(name=self.BAD, where=where, content=content):
                    out = self.dir / "out"
                    shutil.rmtree(out, ignore_errors=True)
                    self.later_run(out, {self.BAD: b"bad", self.REC: b"failed"}, created="2030-01-01T00:00:00+00:00")
                    (out / self.BAD).unlink()
                    if where:
                        aside = (out / self.BAD).parent / where
                        aside.parent.mkdir()
                        aside.write_bytes(content)
                    self.later_run(out, {self.REC: b"heap"}, created="2030-01-02T00:00:00+00:00")
                    code, so, se = verify_cli(out)
                    self.assertEqual((code, self.flagged(so)), (int(lost), [self.BAD] * lost), so + se)
                    self.assertNotIn("moved it to", so)

    def test_a_copy_of_an_earlier_run_does_not_hide_a_file_that_is_lost(self):
        """`analyse --force` moves a table aside and writes the same bytes again. When the new one is lost, the copy of
        the run before is no explanation; that a later run moved the file is. The same for a failed conversion."""
        for rel in ("s/analysis/x__intensity_stats.csv", "s/tif/_failed/x.ome.tif"):
            with self.subTest(rel):
                out = self.dir / "out"
                shutil.rmtree(out, ignore_errors=True)
                self.later_run(out, {rel: b"same", self.REC: b"1"}, created="2020-01-01T00:00:00+00:00")
                self.later_run(out, {rel: b"same", self.REC: b"2"}, created="2020-01-02T00:00:00+00:00", moved=[rel])
                self.assertEqual(verify_cli(out)[0], 0)
                for later in (False, True):                                  # also when the second manifest is superseded
                    if later:
                        self.later_run(out, {"s/png/x__a.png": b"p"}, created="2020-01-03T00:00:00+00:00")
                        self.assertEqual(verify_cli(out)[0], 0)
                    (out / rel).rename(self.dir / "lost")
                    code, so, se = verify_cli(out)
                    self.assertEqual((code, self.flagged(so)), (1, [rel]), so + se)
                    self.assertNotIn("moved it to", so)
                    (self.dir / "lost").rename(out / rel)
                self.later_run(out, {"s/png/x__a.png": b"q"}, created="2020-01-04T00:00:00+00:00", moved=[rel])
                code, so, se = verify_cli(out)
                self.assertEqual((code, self.flagged(so)), (0, []), so + se)

    def test_the_lost_file_is_found_in_every_layout(self):
        """The case above with what a real run leaves: a second manifest of the same run (work_dir in output_root), a run
        into another folder or into one inside that began while this one ran, a clock that was set back, and manifests of
        1.3.1, which do not list what was moved."""
        rel = "s/analysis/x__intensity_stats.csv"
        for layout in ("plain", "work_dir inside", "another output", "another run inside", "clock set back",
                       "manifests of 1.3.1"):
            with self.subTest(layout):
                shutil.rmtree(self.dir / "all", ignore_errors=True)
                out = self.dir / "all" / "out"
                days = ("01", "03", "02") if layout == "clock set back" else ("01", "02", "03")
                for day in days:
                    again = day != "01"
                    self.later_run(out, {rel: b"same", self.REC: day.encode()}, created=f"2020-01-{day}T00:00:00+00:00",
                                   moved=[rel] if again else [])
                    if layout == "work_dir inside":                          # the same run: one manifest in each folder
                        (out / "_pipeline").mkdir(exist_ok=True)
                        (out / "_pipeline/t.csv").write_bytes(day.encode())
                        pv.write_manifest(out / "_pipeline", [out / "_pipeline/t.csv"], pv.record("lmproc", "analyse"),
                                          self.run_block)
                    if layout.startswith("another"):
                        where = out / "checks" if "inside" in layout else self.dir / "all" / "out 2"
                        self.later_run(where, {"v.csv": day.encode()}, created=f"2020-01-{day}T00:00:03+00:00")
                (out / rel).unlink()
                if layout == "manifests of 1.3.1":
                    for m in out.rglob("*" + pv.MANIFEST_NAME):
                        doc = json.loads(m.read_text(encoding="utf-8"))
                        del doc["moved_aside"]
                        m.write_text(json.dumps(doc), encoding="utf-8")
                for later in (False, True):
                    if later:
                        self.later_run(out, {"s/png/x__a.png": b"p"}, created="2020-01-04T00:00:00+00:00")
                    code, so, se = verify_cli(self.dir / "all")
                    lost = [ln.split()[2].rsplit("/", 1)[1] for ln in so.splitlines() if ln.startswith("  MISSING")]
                    self.assertEqual((code, lost), (1, [Path(rel).name]), so + se)

    def test_a_run_that_only_moved_figures_aside(self):
        """A series whose conversion is no longer verified: `analyse` moves its figures aside and makes none. The run
        writes a manifest that says so and lists no file; the figures are then not looked for, whether the copies are
        kept or not. A verified OME-TIFF that a run moved aside is still missing, and with --include-superseded every
        file that is gone is."""
        fig, rec = "s/analysis/x__z_profile.csv", "s/analysis/x__analysis.json"
        out = self.dir / "out"
        self.later_run(out, {fig: b"z", rec: b"1", self.GOOD: b"g"}, created="2020-01-01T00:00:00+00:00")
        m = self.later_run(out, {}, created="2020-01-02T00:00:00+00:00", moved=[fig, rec])
        doc = json.loads(m.read_text(encoding="utf-8"))
        self.assertEqual((doc["files"], doc["moved_aside"]), ([], [
            {"path": p, "to": f"s/analysis/_superseded/20200102T000005Z__{Path(p).name}"} for p in (fig, rec)]))
        code, so, se = verify_cli(out)
        self.assertEqual((code, self.flagged(so)), (0, []), so + se)
        self.assertIn("2 manifest(s), 1 files", so)
        code, so, _ = verify_cli(out, "--include-superseded")
        self.assertEqual((code, self.flagged(so)), (1, [rec, fig]), so)
        self.assertIn(f"{fig}  (a later run moved it to s/analysis/_superseded/20200102T000005Z__x__z_profile.csv)", so)
        code, so, se = verify_cli(m)                                         # by itself it lists nothing to check
        self.assertEqual((code, so.count("OK")), (2, 0), so + se)
        self.assertIn("nothing to check", se)
        shutil.rmtree(out / "s/analysis/_superseded")
        self.assertEqual(verify_cli(out)[0], 0)
        self.later_run(out, {}, created="2020-01-03T00:00:00+00:00", moved=[self.GOOD])
        code, so, _ = verify_cli(out)
        self.assertEqual((code, self.flagged(so)), (1, [self.GOOD]), so)

    def test_figures_that_a_stopped_run_moved_aside_are_missing(self):
        """Ctrl-C, a closed window or a power cut during `analyse --force`: the figures were moved, the new ones not
        made, and the run wrote no manifest. Up to a run that makes them again they are missing, also after a run of
        another step; the line says where the earlier ones are."""
        fig, rec = "s/analysis/x__z_profile.csv", "s/analysis/x__analysis.json"
        out = self.dir / "out"
        self.later_run(out, {fig: b"z", rec: b"1", self.REC: b"ok"}, created="2020-01-01T00:00:00+00:00")
        for path in (fig, rec):
            self.move_aside(out / path, "2020-01-02T00:00:00+00:00")
        for report in (False, True):
            if report:
                self.later_run(out, {"_pipeline/t.csv": b"t"}, created="2020-01-03T00:00:00+00:00")
            code, so, se = verify_cli(out)
            self.assertEqual((code, self.flagged(so)), (1, [rec, fig]), so + se)
            self.assertIn(f"{fig}  (a later run moved it to s/analysis/_superseded/20200102T000005Z__x__z_profile.csv)", so)
        self.later_run(out, {fig: b"z", rec: b"2"}, created="2020-01-04T00:00:00+00:00")
        self.assertEqual(verify_cli(out)[0], 0)

    def test_failed_file_moved_aside_by_a_run_that_wrote_nothing_else(self):
        """The series fails, and the next `convert` moves its failed file aside and stops with an error for it: the
        manifest of that run lists the move only, and nothing is missing."""
        out = self.dir / "out"
        self.later_run(out, {self.BAD: b"bad", self.REC: b"failed"}, created="2020-01-01T00:00:00+00:00")
        self.later_run(out, {}, created="2020-01-02T00:00:00+00:00", moved=[self.BAD])
        code, so, se = verify_cli(out)
        self.assertEqual((code, self.flagged(so)), (0, []), so + se)

    def test_a_table_that_was_moved_and_not_written_again_is_missing(self):
        """What a run replaces in the output folder itself, or in its reports/, belongs to no series."""
        for rel in ("verification.csv", "reports/worked_up_images.csv"):
            with self.subTest(rel):
                out = self.dir / "out"
                shutil.rmtree(out, ignore_errors=True)
                self.later_run(out, {rel: b"t", self.GOOD: b"g"}, created="2020-01-01T00:00:00+00:00")
                self.later_run(out, {}, created="2020-01-02T00:00:00+00:00", moved=[rel])
                code, so, se = verify_cli(out)
                self.assertEqual((code, self.flagged(so)), (1, [rel]), so + se)

    def test_good_file_that_a_later_run_set_aside_is_missing_and_the_line_says_where_it_is(self):
        """A verified output whose series has no output any more (a re-run did not accept it and could not replace it):
        the folder no longer holds it, exit code 1; the line names the place of the file, when it is that file."""
        for content, note in ((b"good", True), (b"GOOD", False)):
            with self.subTest(content=content):
                out = self.dir / "out"
                shutil.rmtree(out, ignore_errors=True)
                self.later_run(out, {self.GOOD: b"good", self.REC: b"ok"}, created="2030-01-01T00:00:00+00:00")
                (out / self.GOOD).unlink()
                aside = out / "s/tif/_superseded/20300102T000000Z__x.ome.tif"
                aside.parent.mkdir()
                aside.write_bytes(content)
                code, so, _ = verify_cli(out)                               # the current manifest lists it
                self.assertEqual((code, self.flagged(so)), (1, [self.GOOD]), so)
                self.later_run(out, {self.REC: b"not converted"}, created="2030-01-02T00:00:00+00:00")
                for so in (so, verify_cli(out)[1]):                         # ... and that of an earlier run
                    self.assertEqual("(a later run moved it to s/tif/_superseded/20300102T000000Z__x.ome.tif)" in so,
                                     note, so)
                    self.assertIn("0 data file(s) changed, 1 missing", so)
                with mock.patch.object(os, "listdir", side_effect=PermissionError("no access")):
                    code, so, se = verify_cli(out)                          # a folder that cannot be read shows nothing
                self.assertEqual((code, self.flagged(so)), (1, [self.GOOD]), so + se)
                self.assertNotIn("moved it to", so)

    def test_good_file_replaced_by_a_failed_conversion_is_missing(self):
        """The other way round: the file that passed was moved aside and a failed one lies in its place. The folder
        no longer holds the verified output, so that is reported."""
        for _ in self.for_both_names():
            out = self.dir / "out"
            self.later_run(out, {self.GOOD: b"g"}, created="2030-01-01T00:00:00+00:00")
            (out / self.GOOD).unlink()
            self.later_run(out, {self.BAD: b"b"}, created="2030-01-02T00:00:00+00:00")
            code, so, _ = verify_cli(out)
            self.assertEqual((code, self.flagged(so)), (1, [self.GOOD]), so)

    def test_file_listed_from_two_nested_output_folders_newest_manifest_wins(self):
        """in/x is written by a run into the outer folder and later by a run into the inner one; then both folders
        get a newer manifest without it. The content of the inner run is the right one, for either order of the
        folder names and also when the manifests are those of 1.1.0 (created_utc in "record", no "run")."""
        for inner in ("in", "Z_in"):
            for old_layout in (False, True):
                with self.subTest(inner=inner, old_layout=old_layout):
                    out = self.dir / "out"
                    work = out / inner
                    for where, files, day in ((out, {inner + "/x.csv": b"1\n"}, 1), (work, {"x.csv": b"2\n"}, 2),
                                              (work, {"w.csv": b"w\n"}, 3), (out, {"o.csv": b"o\n"}, 4)):
                        self.later_run(where, files, created=f"2030-01-0{day}T00:00:00+00:00")
                    if old_layout:
                        for m in out.rglob("*" + pv.MANIFEST_NAME):
                            doc = json.loads(m.read_text(encoding="utf-8"))
                            doc["record"]["created_utc"] = doc.pop("run")["created_utc"]
                            m.write_text(json.dumps(doc), encoding="utf-8")
                    code, so, se = verify_cli(out)
                    self.assertEqual((code, self.flagged(so)), (0, []), so + se)
                    self.assertIn("verify: 3 manifest(s), 3 files;", so)            # x once, from the inner folder
                    (work / "x.csv").write_bytes(b"1\n")               # what the older, outer manifest lists
                    code, so, _ = verify_cli(out)
                    self.assertEqual((code, self.flagged(so)), (1, ["x.csv"]), so)
                    shutil.rmtree(out)

    def test_archived_layout_the_file_in_the_folder_is_checked_not_the_archived_copy(self):
        """_superseded/<UTC>/improc_manifest.json with copies of the tables beside it, as the LmProc catalogue
        step keeps them. Checked in full (--include-superseded) the copy beside the manifest is read; by default
        the question is whether the file in the folder is still what was written."""
        work = self.dir / "work"
        self.later_run(work, {"catalog.csv": b"c 1\n", "plan.csv": b"p 1\n"})
        arch = work / "_superseded" / "20300101T000000Z"
        arch.mkdir(parents=True)
        for name in ("catalog.csv", pv.MANIFEST_NAME):                  # copied aside; the tables stay
            (arch / name).write_bytes((work / name).read_bytes())
        (work / pv.MANIFEST_NAME).unlink()
        self.later_run(work, {"catalog.csv": b"c 2\n"})                 # the next run rewrites the catalogue
        code, so, se = verify_cli(work)
        self.assertEqual(code, 0, so + se)
        self.assertIn(f"manifest _superseded/20300101T000000Z/{pv.MANIFEST_NAME}: 1 of 2 files checked "
                      "(listed in no newer manifest) (1 data, 0 run-record)", so)
        self.assertIn("verify: 2 manifest(s), 2 files;", so)
        (arch / "plan.csv").write_bytes(b"p 1\n")                       # an archived copy of plan.csv, unchanged
        (work / "plan.csv").write_bytes(b"p 2\n")                       # the delivered plan.csv changes
        code, so, _ = verify_cli(work)
        self.assertEqual(code, 1, so)
        self.assertEqual(self.flagged(so), ["plan.csv"], so)
        code, so, _ = verify_cli(work, "--include-superseded")          # as before: the archived copies are read
        self.assertEqual(code, 0, so)
        self.assertEqual(self.flagged(so), [])

    def test_folder_with_superseded_manifests_only_is_checked(self):
        out = self.dir / "out"
        self.later_run(out, {"a.csv": b"1\n"})
        sup = out / "_superseded"
        sup.mkdir()
        (out / pv.MANIFEST_NAME).rename(sup / ("20300101T000000Z_abcdef__" + pv.MANIFEST_NAME))
        code, so, se = verify_cli(out)
        self.assertEqual(code, 0, so + se)
        self.assertIn("verify: 1 manifest(s), 1 files;", so)
        self.assertIn("; 1 file(s) checked against an earlier run's manifest: OK", so)
        (out / "a.csv").write_bytes(b"2\n")
        self.assertEqual(verify_cli(out)[0], 1)

    def test_unreadable_superseded_manifest_is_2(self):
        out = self.dir / "out"
        self.later_run(out, {"a.csv": b"1\n", "b.csv": b"1\n"})
        self.later_run(out, {"b.csv": b"2\n"})
        old = self.superseded(out)[0]
        good = old.read_text(encoding="utf-8")
        entry = json.loads(good)["files"][0]
        for text in ("{not json", json.dumps({"files": []}), json.dumps({"record": {}}),
                     json.dumps({"files": [{k: v for k, v in entry.items() if k != "sha256"}]}),
                     json.dumps({"files": [dict(entry, path=None)]}), json.dumps({"files": [dict(entry, path=7)]})):
            with self.subTest(text=text[:30]):
                old.write_text(text, encoding="utf-8")
                code, so, se = verify_cli(out)
                self.assertEqual(code, 2, so + se)
                self.assertIn("cannot read", se)
                self.assertIn(old.name, se)
                self.assertNotIn("OK", so)
        old.write_text(good, encoding="utf-8")
        self.assertEqual(verify_cli(out)[0], 0)

    def test_module_entry_point(self):
        out = self.run_folder(self.FILES)
        import subprocess
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        r = subprocess.run([sys.executable, "-m", "improc", "verify", str(out)], capture_output=True, text=True,
                           env=env, cwd=str(self.dir))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        (out / "t.csv").write_bytes(b"a,b\n1,3\n")
        r = subprocess.run([sys.executable, "-m", "improc", "verify", str(out)], capture_output=True, text=True,
                           env=env, cwd=str(self.dir))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)


# ------------------------------------------------------------------------------------------------
class TestManifestFailure(Isolated):
    def test_failure_is_returned_and_other_roots_are_written(self):
        good, bad = self.dir / "good", self.dir / "bad"
        good.mkdir()
        bad.mkdir()
        before = pv.snapshot_roots([good, bad])
        (good / "a.csv").write_bytes(b"1\n")
        (bad / "b.csv").write_bytes(b"2\n")
        real = pv.write_manifest

        def refuse(root, *a, **k):
            if Path(root) == bad:
                raise PermissionError(13, "Permission denied", str(Path(root) / pv.MANIFEST_NAME))
            return real(root, *a, **k)
        err = io.StringIO()
        with mock.patch.object(pv, "write_manifest", side_effect=refuse), contextlib.redirect_stderr(err):
            res = pv.write_run_manifests([good, bad], before, "lmproc", "render")
        self.assertEqual(list(res), [good / pv.MANIFEST_NAME])
        self.assertEqual([r for r, _why in res.failed], [bad])
        self.assertIn("PermissionError", res.failed[0][1])
        self.assertIn("not written", err.getvalue())
        self.assertFalse((bad / pv.MANIFEST_NAME).exists())


if __name__ == "__main__":
    unittest.main()
