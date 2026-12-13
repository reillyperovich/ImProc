# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/improc/test_quickstart.py -- `python -m improc quickstart` (improc/quickstart.py; 1.2.0 package 7, item 6).

What is tested (offline; everything is generated in a temporary folder)
    * the SEM arm: synthetic SEM inputs of the unit tests, `python -m emproc.sem --steps all`, verification of the
      result folder; the command ends with exit code 0 and leaves a run manifest that verifies (skipped where the
      emproc packages cannot be imported);
    * the SEM arm from a copy of the packages alone (improc/ and emproc/ in a new folder, no tests/, no clone), as an
      installed package has them: exit code 0 and a folder that verifies (1.2.0 plan package 20);
    * the builders of the synthetic inputs are in the package: the module names no file of tests/, and the test
      helpers hand out the package's builders;
    * LmProc counts as an arm that can run only where the Bio-Formats jar and a Java runtime are found;
    * refusals with exit code 2 and nothing written: a folder that is not empty, a folder inside the code folder,
      an environment where no arm can run, an unknown --arm;
    * the module imports no network library.
The LmProc arm (needs Java) is tested in tests/lmproc/test_quickstart.py.
How to run (repository root, either environment)
    python -m unittest discover -s tests/improc -t . -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from improc import cli, quickstart as qs  # noqa: E402
from improc import provenance as pv  # noqa: E402


def run_main(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="improc_quickstart_"))
        self._env = mock.patch.dict(os.environ, {pv.ENV_CONFIG_DIR: str(self.tmp / "improc_config")})
        self._env.start()
        pv._install_cache.clear()

    def tearDown(self):
        self._env.stop()
        pv._install_cache.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestSemArm(Base):
    def test_sem_arm_ends_with_exit_code_0(self):
        why = qs.arm_problem("sem")
        if why:
            self.skipTest(f"SEmProc not importable here: {why}")
        folder = self.tmp / "first run"
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        env.pop("PYTHONSAFEPATH", None)
        r = subprocess.run([sys.executable, "-m", "improc", "quickstart", str(folder), "--arm", "sem"],
                           capture_output=True, text=True, env=env, cwd=str(self.tmp))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("quickstart: sem in", r.stdout)
        self.assertIn(": OK", r.stdout)
        manifest = folder / "sem" / "work" / pv.MANIFEST_NAME
        self.assertTrue(manifest.is_file())
        self.assertEqual(pv.verify_manifest(manifest), [])
        self.assertTrue(list((folder / "sem" / "work" / "convert" / "tif").glob("*.ome.tif")))
        self.assertEqual(run_main(["verify", str(folder / "sem" / "work")])[0], 0)


class TestWithoutAClone(Base):
    def test_sem_arm_from_the_packages_alone(self):
        why = qs.arm_problem("sem")
        if why:
            self.skipTest(f"SEmProc not importable here: {why}")
        site = self.tmp / "site"                                # what an installation holds: the packages, no tests/
        for pkg in ("improc", "emproc"):
            shutil.copytree(ROOT / pkg, site / pkg, ignore=shutil.ignore_patterns("__pycache__"))
        self.assertFalse((site / "tests").exists())
        folder = self.tmp / "first run"
        env = dict(os.environ, PYTHONPATH=str(site))
        env.pop("PYTHONSAFEPATH", None)
        probe = subprocess.run([sys.executable, "-c", "import improc, emproc.sem.synthetic as s; print(improc.__file__);"
                                " print(s.__file__)"], capture_output=True, text=True, env=env, cwd=str(self.tmp))
        self.assertEqual(probe.returncode, 0, probe.stderr)
        for line in probe.stdout.split():                       # the copies are used, not this clone
            self.assertTrue(Path(line).resolve().is_relative_to(site.resolve()), line)
        r = subprocess.run([sys.executable, "-m", "improc", "quickstart", str(folder), "--arm", "sem"],
                           capture_output=True, text=True, env=env, cwd=str(self.tmp))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(": OK", r.stdout)
        self.assertNotIn("clone", r.stdout + r.stderr)
        self.assertEqual(pv.verify_manifest(folder / "sem" / "work" / pv.MANIFEST_NAME), [])
        self.assertEqual(sorted(p.name for p in (folder / "sem" / "source" / "zeiss").glob("*.tif")),
                         ["plain.tif", "stack.tif", "zone.tif"])

    def test_the_builders_are_in_the_package(self):
        src = (ROOT / "improc" / "quickstart.py").read_text(encoding="utf-8")
        code = src.split('"""', 2)[2]                           # the code after the module docstring
        self.assertNotIn("tests", code.replace("tests/lmproc/test_identical_bytes.py", ""))
        sys.path.insert(0, str(ROOT / "tests" / "emproc" / "sem"))
        try:
            import _helpers as H                                # the test helpers hand out the package's builders
        except ImportError as err:
            self.skipTest(f"the SEM test helpers need the emproc packages: {err}")
        from emproc.sem import synthetic
        self.assertIs(H.build_tree, synthetic.build_tree)
        self.assertIs(H.write_config, synthetic.write_config)
        self.assertIs(H.synth, synthetic)

    def test_lm_needs_the_jar_and_java(self):
        found = mock.Mock(return_value=object())               # every module "found"
        with mock.patch.object(qs.importlib.util, "find_spec", found), \
                mock.patch("lmproc.bf.find_bioformats_jar", side_effect=FileNotFoundError("no jar")):
            why = qs.arm_problem("lm")
        self.assertIn("Bio-Formats", why)
        with mock.patch.object(qs.importlib.util, "find_spec", found), \
                mock.patch("lmproc.bf.find_bioformats_jar", return_value="x.jar"), \
                mock.patch("lmproc.bf.find_jvm", return_value=str(self.tmp / "no_jvm_here")):
            why = qs.arm_problem("lm")
        self.assertIn("no Java runtime", why)
        with mock.patch.object(qs.importlib.util, "find_spec", found), \
                mock.patch("lmproc.bf.find_bioformats_jar", return_value="x.jar"), \
                mock.patch("lmproc.bf.find_jvm", return_value=__file__):
            self.assertIsNone(qs.arm_problem("lm"))


class TestRefusals(Base):
    def test_folder_not_empty(self):
        folder = self.tmp / "used"
        folder.mkdir()
        (folder / "keep.txt").write_text("x", encoding="utf-8")
        code, _out, err = run_main(["quickstart", str(folder)])
        self.assertEqual(code, 2)
        self.assertIn("not an empty folder", err)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["keep.txt"])

    def test_folder_inside_the_code_folder(self):
        folder = ROOT / "_quickstart_refusal_test"
        self.assertFalse(folder.exists())
        code, _out, err = run_main(["quickstart", str(folder)])
        self.assertEqual(code, 2)
        self.assertIn("inside the code folder", err)
        self.assertFalse(folder.exists())

    def test_no_arm_can_run(self):
        folder = self.tmp / "new"
        with mock.patch.object(qs, "arm_problem", return_value="module x not found"):
            code, out, err = run_main(["quickstart", str(folder)])
        self.assertEqual(code, 2)
        self.assertIn("no arm can run", err)
        self.assertIn("[sem] not run in this environment", out)
        self.assertFalse(folder.exists())

    def test_unknown_arm(self):
        with contextlib.redirect_stderr(io.StringIO()):
            code, _out, _err = run_main(["quickstart", str(self.tmp / "x"), "--arm", "tem"])
        self.assertEqual(code, 2)

    def test_source_imports_no_network_library(self):
        src = (ROOT / "improc" / "quickstart.py").read_text(encoding="utf-8")
        for lib in ("socket", "urllib", "http", "requests", "httpx", "ftplib", "smtplib", "ssl", "asyncio"):
            self.assertIsNone(re.search(rf"^\s*(import|from)\s+{lib}\b", src, re.M), lib)


if __name__ == "__main__":
    unittest.main()
