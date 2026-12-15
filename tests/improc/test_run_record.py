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
      never reported OK, and check_manifest/verify_manifest raise ValueError for it; superseded manifests are
      left out unless --include-superseded;
    * a manifest that cannot be written: write_run_manifests returns it in `.failed` (and still writes the
      others).
How to run (repository root; either environment)
    python -m unittest discover -s tests/improc -t . -v
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import hashlib
import io
import json
import os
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
                "catalog/micrographs.csv", "logo.png"]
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
