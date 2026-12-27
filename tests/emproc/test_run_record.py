# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/test_run_record.py -- run record of both EM arms (ImProc 1.2.0; docs/PROVENANCE.md).

What is tested (offline, the synthetic data of tests/emproc/vem/synth.py and tests/emproc/sem/_helpers.py)
    * vEmProc: two runs of every step with the same configuration and --identical-bytes (the first run's work
      folder moved aside, so both write to the same paths) give one SHA-256 for every output of class "data";
      vEmProc has no thread setting; the run records of each step folder are named; the TIFF exports, whose JSON
      description cannot carry the record, show the skip in the manifest's `embedded` field. vEmProc embeds the
      record in no data file, so two runs without the switch also give one SHA-256 for every data output; only
      the manifests' run blocks differ (identical_bytes false);
    * SEmProc: every OME-TIFF and PNG holds the ImProc record, and it equals the record of the run manifest (the
      step of the file is one of the manifest's steps; the OME-TIFF adds the conversion identifier of its source):
      by default with the run keys of the manifest's run block, with --identical-bytes without them; the
      determinism tests of tests/emproc/sem/test_sem_steps.py cover both modes over two runs;
    * both command lines refuse an unknown value of IMPROC_IDENTICAL_BYTES with exit code 2. Neither arm starts a
      worker process (the run keys reach a worker through the environment: tests/improc/test_run_record.py);
    * an output folder whose manifest cannot be written gives exit code 1 in both arms (the run is otherwise
      successful; before 1.2.0 the exit code stayed 0).
How to run (repository root, environment-emproc.yml)
    python -m unittest discover -s tests/emproc -t . -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from improc import provenance as pv  # noqa: E402

VEM_STEPS = ["inventory", "mrc", "truez", "session-index", "session-read", "export-compare", "morpho", "traced",
             "versions", "mesh"]


def load(name: str, path: Path):
    """Import a test helper by its file under a name of its own (tests/emproc/vem and tests/emproc/sem both hold a
    module called synth, and the other test modules import theirs by that name)."""
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return fn(*a, **k)


def manifests(work: Path) -> dict:
    """relative manifest path -> manifest document, for every current manifest below work."""
    return {m.relative_to(work).as_posix(): json.loads(m.read_text(encoding="utf-8"))
            for m in sorted(work.rglob(pv.MANIFEST_NAME)) if "_superseded" not in m.parts}


def refuse_in(root: Path):
    """A patch of improc.provenance.write_manifest that cannot write into `root` (as a read-only folder)."""
    real = pv.write_manifest

    def fake(out, *a, **k):
        if Path(out) == Path(root):
            raise PermissionError(13, "Permission denied", str(Path(out) / pv.MANIFEST_NAME))
        return real(out, *a, **k)
    return mock.patch.object(pv, "write_manifest", side_effect=fake)


class Isolated(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="emproc_runrecord_"))
        self._env = mock.patch.dict(os.environ, {pv.ENV_CONFIG_DIR: str(self.tmp / "improc_config")})
        self._env.start()
        os.environ.pop(pv.ENV_IDENTICAL_BYTES, None)            # the default mode, whatever the shell has set
        pv._install_cache.clear()

    def tearDown(self):
        self._env.stop()
        pv._install_cache.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestVemTwoRuns(Isolated):
    def setUp(self):
        super().setUp()
        try:
            synth = load("emproc_vem_runrecord_synth", ROOT / "tests" / "emproc" / "vem" / "synth.py")
            from emproc.vem import cli
        except ImportError as err:
            self.skipTest(f"emproc.vem not importable here ({err})")
        self.cli = cli
        ds = synth.write_dataset(self.tmp / "data")
        self.work = self.tmp / "work"
        self.cfg = self.tmp / "pipeline.yaml"
        self.cfg.write_text(yaml.safe_dump(json.loads(json.dumps(synth.config_dict(ds, self.work, export=True),
                                                                 default=str)), sort_keys=False), encoding="utf-8")

    def run_all(self, *extra):
        codes = {s: quiet(self.cli.main, ["--config", str(self.cfg), "--steps", s, *extra]) for s in VEM_STEPS}
        return codes

    def test_data_outputs_identical_and_run_records_named(self):
        first_codes = self.run_all("--identical-bytes")
        first = self.tmp / "work_first"
        os.replace(self.work, first)
        second_codes = self.run_all("--identical-bytes")
        # the synthetic data folder holds a deliberately truncated volume, so mrc fails by design (tests/emproc/vem), and
        # export-compare gets files of the reader itself, which verify nothing (since 1.4.1)
        self.assertEqual(first_codes, {s: (1 if s in ("mrc", "export-compare") else 0) for s in VEM_STEPS})
        self.assertEqual(first_codes, second_codes)
        a, b = manifests(first), manifests(self.work)
        self.assertEqual(sorted(a), sorted(b))
        self.assertGreaterEqual(len(a), 8)
        differ, run_records, n_data = [], [], 0
        for m in a:
            fa = {e["path"]: e for e in a[m]["files"]}
            fb = {e["path"]: e for e in b[m]["files"]}
            self.assertEqual(sorted(fa), sorted(fb), m)
            for p, e in fa.items():
                self.assertIn(e["class"], (pv.DATA, pv.RUN_RECORD))
                if e["class"] == pv.RUN_RECORD:
                    run_records.append(f"{m.rsplit('/', 1)[0]}/{p}")
                    continue
                n_data += 1
                if e["sha256"] != fb[p]["sha256"]:
                    differ.append(f"{m.rsplit('/', 1)[0]}/{p}")
            self.assertNotEqual(a[m]["run"]["run_id"], b[m]["run"]["run_id"])
        self.assertGreater(n_data, 20)
        self.assertEqual(differ, [], "vEmProc data outputs differ between two runs")
        self.assertEqual(run_records, [])                       # vEmProc writes no log or clock time into a file
        exports = [e for e in a["session_read/improc_manifest.json"]["files"] if e["path"].endswith(".tif")]
        self.assertTrue(exports)
        for e in exports:
            self.assertEqual(e["embedded"], "tiff: skipped (ImageDescription is not OME-XML)")
        self.assertEqual({d["run"]["identical_bytes"] for d in list(a.values()) + list(b.values())}, {True})

    def test_without_the_switch_the_data_outputs_are_identical_too(self):
        """vEmProc embeds the record in no data file, so the default mode changes only the manifests."""
        self.run_all()
        first = self.tmp / "work_first"
        os.replace(self.work, first)
        self.run_all()
        a, b = manifests(first), manifests(self.work)
        self.assertEqual(sorted(a), sorted(b))
        for m in a:
            self.assertIs(a[m]["run"]["identical_bytes"], False)
            self.assertNotEqual(a[m]["run"]["run_id"], b[m]["run"]["run_id"])
            self.assertEqual({k: a[m]["record"][k] for k in pv.RUN_KEYS}, {k: a[m]["run"][k] for k in pv.RUN_KEYS})
            fa = {e["path"]: e["sha256"] for e in a[m]["files"] if e["class"] == pv.DATA}
            fb = {e["path"]: e["sha256"] for e in b[m]["files"] if e["class"] == pv.DATA}
            self.assertEqual(fa, fb, m)

    def test_unknown_switch_value_is_exit_code_2(self):
        os.environ[pv.ENV_IDENTICAL_BYTES] = "true"
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = self.cli.main(["--config", str(self.cfg), "--steps", "inventory"])
        self.assertEqual(code, 2)
        self.assertIn(pv.ENV_IDENTICAL_BYTES, err.getvalue())
        self.assertFalse(self.work.exists())

    def test_unwritable_manifest_is_exit_code_1(self):
        code = quiet(self.cli.main, ["--config", str(self.cfg), "--steps", "inventory"])
        self.assertEqual(code, 0)
        os.replace(self.work, self.tmp / "work_first")
        with refuse_in(self.work / "inventory"):
            code = quiet(self.cli.main, ["--config", str(self.cfg), "--steps", "inventory"])
        self.assertEqual(code, 1)
        self.assertFalse((self.work / "inventory" / pv.MANIFEST_NAME).exists())


class TestSem(Isolated):
    def setUp(self):
        super().setUp()
        try:
            H = load("emproc_sem_runrecord_helpers", ROOT / "tests" / "emproc" / "sem" / "_helpers.py")
        except ImportError as err:
            self.skipTest(f"emproc.sem helpers not importable ({err})")
        self.H = H
        self.src = self.tmp / "src"
        H.build_tree(self.src)
        self.work = self.tmp / "work"
        self.cfg = H.write_config(self.tmp / "cfg.yaml", [self.src], self.work)

    def test_outputs_hold_the_record_of_the_manifest(self):
        self.check_records(identical=False)

    def test_with_the_switch_the_outputs_hold_no_run_key(self):
        self.check_records(identical=True)

    def test_unknown_switch_value_is_exit_code_2(self):
        os.environ[pv.ENV_IDENTICAL_BYTES] = "2"
        code, out, err = self.H.run_cli(["--config", str(self.cfg), "--steps", "all"])
        self.assertEqual(code, 2, out + err)
        self.assertIn(pv.ENV_IDENTICAL_BYTES, err)
        self.assertFalse(self.work.exists())

    def check_records(self, identical):
        extra = ["--identical-bytes"] if identical else []
        code, out, err = self.H.run_cli(["--config", str(self.cfg), "--steps", "all", *extra])
        self.assertEqual(code, 0, out + err)
        doc = json.loads((self.work / pv.MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertIs(doc["run"]["identical_bytes"], identical)
        self.assertRegex(doc["run"]["settings_sha256"], "^[0-9a-f]{64}$")
        steps = doc["record"]["step"].split(",")
        same = {k: v for k, v in doc["record"].items() if k != "step"}
        tifs = sorted((self.work / "convert" / "tif").glob("*.ome.tif"))
        pngs = sorted((self.work / "render" / "png").glob("*.png"))
        self.assertTrue(tifs and pngs)
        for f, reader, step in [(t, pv.read_tiff, "convert") for t in tifs] + [(p, pv.read_png, "render") for p in pngs]:
            rec = reader(f)
            self.assertIsNotNone(rec, f.name)
            self.assertEqual(rec["step"], step)
            self.assertIn(rec["step"], steps)
            self.assertEqual({k: v for k, v in rec.items() if k not in ("step", "conversion_id")}, same, f.name)
            for k in pv.RUN_KEYS:
                if identical:
                    self.assertNotIn(k, rec)
                else:
                    self.assertEqual(rec[k], doc["run"][k], f"{f.name} {k}")
            if step == "convert":
                self.assertRegex(rec["conversion_id"], r"^[0-9a-f]{64}$")
        # The OME-TIFF carries the record inside the OME-XML written with it (as lmproc convert does), so the
        # manifest's `embedded` field, which reports embedding into a finished file, is empty for it; the record
        # itself is read back above with read_tiff.
        listed = {e["path"]: e["embedded"] for e in doc["files"]}
        self.assertTrue(all(listed[p.relative_to(self.work).as_posix()] == "png: embedded (iTXt)" for p in pngs))
        self.assertEqual([e["path"] for e in doc["files"] if e["class"] == pv.RUN_RECORD], ["report/run_info.json"])

    def test_unwritable_manifest_is_exit_code_1(self):
        with refuse_in(self.work):
            code, out, err = self.H.run_cli(["--config", str(self.cfg), "--steps", "all"])
        self.assertEqual(code, 1, out + err)
        self.assertIn("run manifest(s) not written", out)
        self.assertIn("summary: catalog ok", out)               # every step itself succeeded


if __name__ == "__main__":
    unittest.main()
