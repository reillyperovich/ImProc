# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_identical_bytes.py -- two runs of LmProc on one synthetic source: identical data outputs with
--identical-bytes, and the run keys in every embedded record without it (ImProc 1.2.0; docs/PROVENANCE.md).

What is tested (offline; a synthetic 2-channel, 3-slice, 2-time-point uint16 OME-TIFF made here; Java and
Bio-Formats needed for convert, so the test SKIPS cleanly without them)
With the switch on (IMPROC_IDENTICAL_BYTES=1, as --identical-bytes sets it):
    * convert (tiled, so that the thread count matters), render, analyse and the combined PDF run twice with the same
      settings except the thread count (tiff.threads 1, then 4); the first run's folder is moved aside before the
      second run, so both write to the same paths, as a re-run with the same configuration does;
    * every output of class "data" in the run manifest has one SHA-256 in both runs; the files of class
      "run-record" are named (conversion.json); every file is in one of the two classes;
    * no data output holds the run id, the install id or the start time of its run (searched as bytes);
    * the OME-TIFF carries the record of improc.provenance.record("lmproc", "convert", conversion_id) with the
      conversion identifier of this source, series and version, and its OME UUID is the name-based UUID of that
      identifier;
    * the manifest's run block holds the run id, which differs between the runs, and identical_bytes true;
    * the step `verify` run twice on one synthetic pair with --identical-bytes: every data file has one SHA-256 in
      both runs, its record `<name>.verify.json` is a run record, and an unwritable run manifest ends the step with
      exit code 1.
With the switch off (the default):
    * the same pipeline run twice: every PNG, the OME-TIFF and every PDF carry the run id and start time of their
      run (those of the manifest's run block, which says identical_bytes false); the records of the two runs differ
      only in the run keys; the pixels of the OME-TIFF and of every PNG are equal, and every data file that carries
      no record (tables, projections) has the same bytes;
    * worker processes started as LmProc starts them (a ProcessPoolExecutor, as lmproc/flim.py does, and a child
      process with a copy of the environment, as lmproc/qc/lifetime.py does) carry the run id of the run;
    * `python -m lmproc`, `python -m lmproc verify` and `python -m lmproc.qc` refuse an unknown value of
      IMPROC_IDENTICAL_BYTES with exit code 2 before anything is written.
How to run (repository root)
    python -m unittest discover -s tests/lmproc -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)

from improc import provenance as pv  # noqa: E402

VERSIONS = {"lmproc": "test", "git_commit": None, "git_tree_lmproc": "test"}


def heavy_deps_missing() -> str:
    """Reason when tifffile, JPype, Java or the Bio-Formats jar are missing ('' when all are present)."""
    try:
        import jpype  # noqa: F401
        import tifffile  # noqa: F401
        from lmproc.bf import find_bioformats_jar, find_jvm
        find_bioformats_jar()
        jvm = find_jvm()
        return "" if jvm and os.path.exists(jvm) else "no JVM found"
    except Exception as e:  # noqa: BLE001 - any failure to locate the stack = skip
        return f"tifffile/Bio-Formats/JVM unavailable: {e}"


def base_cfg(out_root, threads):
    import yaml
    with open(os.path.join(REPO, "config", "lmproc", "pipeline.example.yaml"), encoding="utf8") as fh:
        cfg = yaml.safe_load(fh)
    cfg.update(output_root=out_root, work_dir=os.path.join(out_root, "_pipeline"))
    cfg["tiff"].update(threads=threads, tile=32, tile_above=48)        # 64 x 80 planes: tiled, 6 tiles each
    cfg["render"].update(max_png_px=8192, merges={"green_red": {"colours": ["green", "red"]}}, single_channels=True)
    return cfg


class TwoRuns(unittest.TestCase):
    """Two runs of convert, render, analyse and combine on one synthetic source; IDENTICAL: the switch."""
    IDENTICAL = True
    THREADS = (1, 4)

    @classmethod
    def setUpClass(cls):
        why = heavy_deps_missing()
        if why:
            raise unittest.SkipTest(why)
        from lmproc.bf import start_jvm
        start_jvm("512m")
        cls.tmp = tempfile.mkdtemp(prefix="lmproc_identical_")
        cls._cfg_env = os.environ.get(pv.ENV_CONFIG_DIR)
        cls._same_env = os.environ.get(pv.ENV_IDENTICAL_BYTES)
        os.environ[pv.ENV_CONFIG_DIR] = os.path.join(cls.tmp, "improc_config")    # install id of this test only
        os.environ[pv.ENV_IDENTICAL_BYTES] = "1" if cls.IDENTICAL else "0"
        pv._install_cache.clear()
        from improc.quickstart import synthetic_lm_source      # the source of the quick start (in the package)
        cls.src = os.path.join(cls.tmp, "src", "synthetic_source.ome.tif")
        cls.data = synthetic_lm_source(cls.src)           # T Z C Y X, uint16, seed 7, structure in channel 0
        cls.out = os.path.join(cls.tmp, "run")
        cls.runs = []
        for i, threads in enumerate(cls.THREADS):
            cls.runs.append(cls.one_run(threads))
            if i == 0:
                os.replace(cls.out, cls.out + "_first")                 # the second run writes to the same paths
        cls.first = cls.out + "_first"

    @classmethod
    def tearDownClass(cls):
        for k, v in ((pv.ENV_CONFIG_DIR, cls._cfg_env), (pv.ENV_IDENTICAL_BYTES, cls._same_env)):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        pv._install_cache.clear()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def one_run(cls, threads):
        """convert, render, analyse and combine into cls.out; returns (manifest document, run block)."""
        from lmproc import analysis as an
        from lmproc import channels as ch
        from lmproc import combine as cb
        from lmproc import render as rd
        from lmproc.bf import Source
        from lmproc.convert import convert_series
        cfg = base_cfg(cls.out, threads)
        pv.start_run(json.dumps(cfg, sort_keys=True).encode())
        before = pv.snapshot_roots([cls.out])
        sess = os.path.join(cls.out, "2030_01_01_Ab_test")
        with Source(cls.src) as s:
            info = s.series_info(0)
            chans = ch.classify_generic(info)
            row = dict(series=0, channels=json.dumps(chans), enrich=json.dumps({}), path=cls.src, out_base="synthetic",
                       out_tif=os.path.join(sess, "tif", "synthetic.ome.tif"), out_png_dir=os.path.join(sess, "png"),
                       out_folder="2030_01_01_Ab_test", name="synthetic", series_class="raw", action="convert")
            rep = convert_series(s, row, cfg, {}, VERSIONS)
        assert rep["status"] == "ok", json.dumps(rep["verification"])[:2000]
        cls.info, cls.row = info, row
        rd.render_series(row, cfg, VERSIONS)
        acfg = an.settings(cfg, REPO)
        res = an.analyse_series(row, cfg, VERSIONS, acfg)
        assert res.get("status") == "ok", res
        adir = an.analysis_dir(row, acfg)
        q = cb.combine_item(adir, row["out_base"], meta={"item": row["out_base"]})
        assert q.get("status") == "ok", q
        written = pv.write_run_manifests([cls.out], before, "lmproc", "convert,render,analyse")
        assert not written.failed and len(written) == 1, written.failed
        with open(written[0], encoding="utf-8") as fh:
            return json.load(fh), pv.run_record()

    def files(self, doc, cls_name):
        return {e["path"]: e["sha256"] for e in doc["files"] if e["class"] == cls_name}


class TestTwoRunsSameBytes(TwoRuns):
    """The switch on (IMPROC_IDENTICAL_BYTES=1): identical bytes in every data output."""

    def test_the_manifest_says_identical_bytes(self):
        for doc, _run in self.runs:
            self.assertIs(doc["run"]["identical_bytes"], True)
            self.assertEqual(tuple(doc["record"]), pv.RECORD_KEYS)

    def test_the_source_of_two_quick_starts(self):
        """`python -m improc quickstart --identical-bytes` twice: the OME-TIFF of 1.4.0 differed, because its synthetic source did."""
        from improc.quickstart import synthetic_lm_source
        again = os.path.join(tempfile.mkdtemp(prefix="lmproc_identical_"), "again.ome.tif")
        synthetic_lm_source(again)
        with open(self.src, "rb") as a, open(again, "rb") as b:
            x, y = a.read(), b.read()
        name = os.path.basename(self.src).encode()
        self.assertEqual(x.replace(name, b"again.ome.tif"), y)
        shutil.rmtree(os.path.dirname(again))

    def test_data_outputs_identical_with_another_thread_count(self):
        (a, _ra), (b, _rb) = self.runs
        da, db = self.files(a, pv.DATA), self.files(b, pv.DATA)
        self.assertEqual(sorted(da), sorted(db))
        kinds = {os.path.splitext(p)[1] for p in da}
        for ext in (".tif", ".npz", ".png", ".pdf", ".csv", ".json"):   # every kind of output took part
            self.assertIn(ext, kinds)
        differ = [p for p in da if da[p] != db[p]]
        self.assertEqual(differ, [], "data outputs differ between two runs")
        # and on disk, byte for byte, not only in the manifests
        for p in da:
            with open(os.path.join(self.first, p), "rb") as f1, open(os.path.join(self.out, p), "rb") as f2:
                self.assertEqual(f1.read(), f2.read(), p)

    def test_every_file_has_a_class_and_the_run_records_are_named(self):
        (a, _ra), _ = self.runs
        self.assertEqual({e["class"] for e in a["files"]}, {pv.DATA, pv.RUN_RECORD})
        rr = sorted(self.files(a, pv.RUN_RECORD))
        self.assertEqual(rr, ["2030_01_01_Ab_test/meta/synthetic.conversion.json"])
        with open(os.path.join(self.first, rr[0]), encoding="utf8") as fh:
            conv = json.load(fh)
        self.assertIn("converted_utc", conv)                   # the time is here, not in the OME-TIFF
        self.assertIn("seconds", conv)

    def test_no_data_output_holds_a_run_value(self):
        for (doc, run), folder in zip(self.runs, (self.first, self.out)):
            values = [run["run_id"], run["created_utc"], run["install_id"], run["created_utc"][:16]]
            self.assertNotEqual(doc["run"]["run_id"], self.runs[1 - self.runs.index((doc, run))][0]["run"]["run_id"])
            for p in self.files(doc, pv.DATA):
                with open(os.path.join(folder, p), "rb") as fh:
                    data = fh.read()
                for v in values:
                    self.assertNotIn(v.encode(), data, f"{p} holds {v}")

    def test_ome_tiff_record_and_uuid(self):
        import tifffile
        tif = self.row["out_tif"]
        cid = pv.conversion_id({os.path.basename(self.src): pv.file_sha256(self.src)}, 0)
        self.assertEqual(pv.read_tiff(tif), pv.record("lmproc", "convert", conversion_id=cid))
        with tifffile.TiffFile(tif) as t:
            xml = t.pages.first.tags[270].value
        xml = xml.decode("utf-8") if isinstance(xml, bytes) else xml
        self.assertIn(f'UUID="{pv.conversion_uuid(cid)}"', xml)
        self.assertNotIn("converted_utc", xml)
        np.testing.assert_array_equal(tifffile.imread(tif).reshape(self.data.shape), self.data)   # still lossless


RECORD_READERS = {".png": "read_png", ".tif": "read_tiff", ".pdf": "read_pdf"}


class TestTwoRunsDefaultRecord(TwoRuns):
    """The switch off (the default, as in 1.1.0): every embedded record carries the run keys of its run."""
    IDENTICAL = False
    THREADS = (2, 2)

    def records(self, doc, folder):
        """{relative path: embedded record} of every PNG, OME-TIFF and PDF of the run."""
        out = {}
        for p in self.files(doc, pv.DATA):
            ext = os.path.splitext(p)[1]
            if ext in RECORD_READERS:
                out[p] = getattr(pv, RECORD_READERS[ext])(os.path.join(folder, p))
        return out

    def test_png_ome_tiff_and_pdf_carry_the_run_keys_of_their_run(self):
        for (doc, run), folder in zip(self.runs, (self.first, self.out)):
            self.assertIs(doc["run"]["identical_bytes"], False)
            recs = self.records(doc, folder)
            self.assertEqual({os.path.splitext(p)[1] for p in recs}, set(RECORD_READERS))   # all three kinds
            for p, rec in recs.items():
                self.assertIsNotNone(rec, p)
                self.assertEqual({k: rec[k] for k in pv.RUN_KEYS}, {k: doc["run"][k] for k in pv.RUN_KEYS}, p)
                self.assertEqual(rec["run_id"], run["run_id"], p)
                self.assertTrue(rec["created_utc"], p)

    def test_two_runs_differ_only_in_the_run_keys(self):
        (a, ra), (b, rb) = self.runs
        self.assertNotEqual(ra["run_id"], rb["run_id"])
        rec_a, rec_b = self.records(a, self.first), self.records(b, self.out)
        self.assertEqual(sorted(rec_a), sorted(rec_b))
        for p in rec_a:
            strip = [{k: v for k, v in r.items() if k not in pv.RUN_KEYS} for r in (rec_a[p], rec_b[p])]
            self.assertEqual(strip[0], strip[1], p)
            self.assertNotEqual(rec_a[p]["run_id"], rec_b[p]["run_id"], p)
        # every data file that carries no record has the same bytes; those that carry one differ
        da, db = self.files(a, pv.DATA), self.files(b, pv.DATA)
        self.assertEqual(sorted(da), sorted(db))
        differ = sorted(p for p in da if da[p] != db[p])
        self.assertEqual(differ, sorted(rec_a), "only the files that carry the record may differ")
        for ext in (".npz", ".csv"):
            self.assertTrue(any(p.endswith(ext) for p in da), ext)

    def test_pixels_and_table_values_are_equal(self):
        import tifffile
        from PIL import Image
        (a, _), _ = self.runs
        tif = os.path.relpath(self.row["out_tif"], self.out).replace(os.sep, "/")
        np.testing.assert_array_equal(tifffile.imread(os.path.join(self.first, tif)),
                                      tifffile.imread(os.path.join(self.out, tif)))
        n = 0
        for p in self.files(a, pv.DATA):
            if p.endswith(".png"):
                with Image.open(os.path.join(self.first, p)) as i1, Image.open(os.path.join(self.out, p)) as i2:
                    np.testing.assert_array_equal(np.asarray(i1), np.asarray(i2), err_msg=p)
                n += 1
        self.assertGreater(n, 3)

    def test_worker_processes_carry_the_run_id(self):
        import subprocess
        from concurrent.futures import ProcessPoolExecutor
        run = pv.start_run(b"workers\n")
        with ProcessPoolExecutor(max_workers=1) as ex:          # as lmproc/flim.py starts its fit workers
            pooled = ex.submit(pv.record, "lmproc", "analyse").result(timeout=120)
        self.assertEqual((pooled["run_id"], pooled["created_utc"]), (run["run_id"], run["created_utc"]))
        env = dict(os.environ, PYTHONPATH=REPO)                 # as lmproc/qc/lifetime.py starts _fitworker
        code = "import json; from improc import provenance as pv; print(json.dumps(pv.record('lmproc', 'qc')))"
        r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["run_id"], run["run_id"])


class TestUnknownSwitchValue(unittest.TestCase):
    """An unknown value of IMPROC_IDENTICAL_BYTES is refused by every LmProc command line (exit code 2)."""

    def test_exit_code_2_before_anything_runs(self):
        import contextlib
        import io
        from unittest import mock
        from lmproc import cli, verify_cli
        from lmproc.qc import cli as qcli
        tmp = tempfile.mkdtemp(prefix="lmproc_switch_")
        try:
            out = os.path.join(tmp, "out")
            err = io.StringIO()
            with mock.patch.dict(os.environ, {pv.ENV_IDENTICAL_BYTES: "yes"}), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                codes = [cli.main(["--config", os.path.join(tmp, "absent.yaml")]),
                         verify_cli.main(["--source", "a", "--series", "0", "--ome-tiff", "b", "--out", out]),
                         qcli.main(["references", "--out", out])]
            self.assertEqual(codes, [2, 2, 2], err.getvalue())
            self.assertEqual(err.getvalue().count(pv.ENV_IDENTICAL_BYTES), 3)
            self.assertFalse(os.path.exists(out))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_the_tools_take_the_option_and_refuse_an_unknown_value(self):
        # lmproc.tools embed no record; they take the option as every command line does, and refuse a bad value
        import contextlib
        import io
        import importlib
        from unittest import mock
        tools = {}
        for name in ("crosscheck_lif", "pixel_size_agreement", "qa_full_run"):
            try:
                tools[name] = importlib.import_module(f"lmproc.tools.{name}")
            except ImportError as e:                           # crosscheck_lif needs the Java bridge to import
                if name != "crosscheck_lif":
                    raise
                print(f"skipped {name}: {e}")
        tmp = tempfile.mkdtemp(prefix="lmproc_tools_switch_")
        try:
            cfg = os.path.join(tmp, "cfg.yaml")
            with open(cfg, "w", encoding="utf-8") as fh:
                fh.write(f"work_dir: {os.path.join(tmp, 'work')}\n")
            argv = {"crosscheck_lif": ["--catalog", os.path.join(tmp, "absent.csv"), "--out", os.path.join(tmp, "x.csv")],
                    "pixel_size_agreement": ["--catalog", os.path.join(tmp, "absent.csv"), "--out", os.path.join(tmp, "o")],
                    "qa_full_run": ["--config", cfg]}
            for name, mod in tools.items():
                err = io.StringIO()
                with mock.patch.dict(os.environ, {pv.ENV_IDENTICAL_BYTES: "yes"}), \
                        contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                    self.assertEqual(mod.main(argv[name]), 2, name)
                self.assertIn(pv.ENV_IDENTICAL_BYTES, err.getvalue(), name)
                err = io.StringIO()
                with mock.patch.dict(os.environ, {pv.ENV_IDENTICAL_BYTES: "0"}), \
                        contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                    try:
                        mod.main([*argv[name], "--identical-bytes"])   # fails later, on the absent input
                    except (OSError, KeyError, ValueError, SystemExit):
                        pass
                    self.assertEqual(os.environ[pv.ENV_IDENTICAL_BYTES], "1", name)
                self.assertNotIn("unrecognized arguments", err.getvalue(), name)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestVerifyStepRunRecord(unittest.TestCase):
    """The LmProc step `verify` (lmproc/verify_cli.py) under the rules of 1.2.0: two runs on one pair write the same
    bytes into every data file, `<name>.verify.json` (start time and run times) is a run record, and a run manifest
    that cannot be written ends the step with exit code 1."""

    @classmethod
    def setUpClass(cls):
        why = heavy_deps_missing()
        if why:
            raise unittest.SkipTest(why)
        import tifffile
        cls.tmp = tempfile.mkdtemp(prefix="lmproc_verify_bytes_")
        data = np.random.default_rng(5).integers(0, 4095, size=(3, 2, 24, 32), dtype=np.uint16)
        md = {"axes": "ZCYX", "PhysicalSizeX": 0.25, "PhysicalSizeY": 0.25, "PhysicalSizeZ": 1.5,
              "Channel": {"Name": ["DIC", "GFP"]}}
        os.makedirs(os.path.join(cls.tmp, "src"))
        os.makedirs(os.path.join(cls.tmp, "files"))
        cls.source = os.path.join(cls.tmp, "src", "source.ome.tif")
        cls.checked = os.path.join(cls.tmp, "files", "copy.ome.tif")
        tifffile.imwrite(cls.source, data, metadata=md)
        tifffile.imwrite(cls.checked, data, metadata=md, compression="zlib")   # another converter's layout

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_step(self, out, refuse_manifest=False, identical=True):
        import contextlib
        import io
        from unittest import mock
        from lmproc import verify_cli
        real = pv.write_manifest

        def write(folder, *a, **k):
            if refuse_manifest:
                raise PermissionError(13, "Permission denied", os.path.join(str(folder), pv.MANIFEST_NAME))
            return real(folder, *a, **k)
        argv = ["--source", self.source, "--series", "0", "--ome-tiff", self.checked, "--out", out]
        argv += ["--identical-bytes"] if identical else []
        with mock.patch.dict(os.environ, {pv.ENV_CONFIG_DIR: os.path.join(self.tmp, "improc_config"),
                                          pv.ENV_IDENTICAL_BYTES: "0"}), \
                mock.patch.object(pv, "write_manifest", side_effect=write), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            pv._install_cache.clear()
            code = verify_cli.main(argv)
        pv._install_cache.clear()
        return code

    def test_two_runs_same_data_bytes_and_the_record_is_a_run_record(self):
        outs = [os.path.join(self.tmp, "out", f"run{i}") for i in (1, 2)]
        self.assertEqual([self.run_step(o) for o in outs], [0, 0])
        docs = []
        for o in outs:
            with open(os.path.join(o, pv.MANIFEST_NAME), encoding="utf8") as fh:
                docs.append(json.load(fh))
        files = [{f["path"]: f for f in d["files"]} for d in docs]
        self.assertEqual(set(files[0]), set(files[1]))
        self.assertEqual(files[0]["copy.verify.json"]["class"], pv.RUN_RECORD)
        self.assertEqual(files[0]["copy.verify.csv"]["class"], pv.DATA)
        data = sorted(p for p, f in files[0].items() if f["class"] == pv.DATA)
        self.assertTrue(data)
        for p in data:
            self.assertEqual(files[0][p]["sha256"], files[1][p]["sha256"], f"{p} differs between two runs")
        with open(os.path.join(outs[0], "copy.verify.json"), encoding="utf8") as fh:
            self.assertIn("started_utc", json.load(fh))                # the time is in the run record
        self.assertEqual([d["run"]["identical_bytes"] for d in docs], [True, True])

    def test_without_the_switch_the_record_names_the_run(self):
        out = os.path.join(self.tmp, "out", "default")
        self.assertEqual(self.run_step(out, identical=False), 0)
        with open(os.path.join(out, pv.MANIFEST_NAME), encoding="utf8") as fh:
            doc = json.load(fh)
        with open(os.path.join(out, "copy.verify.json"), encoding="utf8") as fh:
            rec = json.load(fh)["provenance"]
        self.assertIs(doc["run"]["identical_bytes"], False)
        self.assertEqual(rec["run_id"], doc["run"]["run_id"])

    def test_unwritable_manifest_is_exit_code_1(self):
        out = os.path.join(self.tmp, "out", "refused_manifest")
        self.assertEqual(self.run_step(out, refuse_manifest=True), 1)
        self.assertFalse(os.path.exists(os.path.join(out, pv.MANIFEST_NAME)))
        self.assertTrue(os.path.exists(os.path.join(out, "copy.verify.json")))   # the step's own outputs are kept


if __name__ == "__main__":
    unittest.main()
