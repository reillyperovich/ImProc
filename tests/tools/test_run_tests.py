# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/tools/test_run_tests.py -- tools/run_tests.py runs the tests that `python -m unittest discover` runs, and loses none in silence.

Small made-up suites in a temporary folder; the tool is started as a user starts it.
    python -m unittest discover -s tests/tools -t . -p test_run_tests.py -v      (repository root, either environment)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "run_tests.py"

# every kind of result that is no failure, with text of the tests themselves between the name and the result
GOOD = '''
import sys, unittest
class A(unittest.TestCase):
    def test_plain(self): pass
    def test_with_a_docstring(self):
        """A sentence (in brackets) that ends with ok"""
    def test_that_prints(self):
        print("a line on the console ... FAIL", flush=True); sys.stderr.write("a line of the error stream\\n")
    def test_parts(self):
        for i in range(3):
            with self.subTest(i=i): self.assertLess(i, 3)
    def test_words(self):
        """One group that was skipped and one that failed: ok"""
    @unittest.skip("not here")
    def test_skipped(self): pass
    @unittest.expectedFailure
    def test_known(self): self.fail()
'''
SKIPPED_CLASS = '''
import unittest
class B(unittest.TestCase):
    @classmethod
    def setUpClass(cls): raise unittest.SkipTest("the library is missing")
    def test_one(self): pass
    def test_two(self): pass
'''


class RunTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = Path(d.name).resolve()
        self.suite = self.tmp / "suite"
        self.suite.mkdir()
        self.env = {k: v for k, v in os.environ.items() if k != "GITHUB_ACTIONS"} | {"PYTHONUTF8": "1"}

    def write(self, **files):
        for name, text in files.items():
            (self.suite / f"{name}.py").write_text(text, encoding="utf-8")

    def tool(self, *args):
        p = subprocess.run([sys.executable, str(TOOL), *map(str, args)], cwd=self.tmp, env=self.env, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=300)
        return p.returncode, p.stdout + p.stderr

    def run_suite(self):
        table = self.tmp / "table.tsv"
        code, text = self.tool(self.suite, "--processes", "2", "--results", table)
        return code, text, dict(l.split("\t") for l in table.read_text(encoding="utf-8").splitlines())

    def test_same_tests_and_results_as_unittest(self):
        self.write(test_a=GOOD, test_b=GOOD.replace("class A", "class Other"))
        code, text, rows = self.run_suite()
        self.assertEqual(code, 0, text)
        self.assertEqual(len(rows), 14)
        self.assertEqual(rows["test_a.A.test_skipped"], "skipped")
        self.assertEqual({r for n, r in rows.items() if not n.endswith("skipped")}, {"ok"})
        p = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", str(self.suite), "-v"], cwd=self.tmp, env=self.env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
        log, serial = self.tmp / "ut.txt", self.tmp / "serial.tsv"
        log.write_bytes(p.stdout)
        code, out = self.tool("--from-log", log, "--results", serial)
        self.assertEqual(code, 0, out + p.stdout.decode("utf-8", "replace"))
        self.assertEqual(serial.read_bytes(), (self.tmp / "table.tsv").read_bytes())

    def test_a_class_that_is_skipped_counts_with_each_of_its_tests(self):
        self.write(test_c=SKIPPED_CLASS)
        code, text, rows = self.run_suite()
        self.assertEqual((code, rows), (0, {"test_c.B.test_one": "skipped", "test_c.B.test_two": "skipped"}), text)

    def test_each_kind_of_failure_is_found(self):
        self.write(
            test_good=GOOD,
            test_fails="import unittest\nclass F(unittest.TestCase):\n    def test_x(self): self.fail('no')\n",
            test_part="import unittest\nclass P(unittest.TestCase):\n    def test_x(self):\n"
                      "        with self.subTest(i=1): self.fail('no')\n",
            test_unexpected="import unittest\nclass U(unittest.TestCase):\n    @unittest.expectedFailure\n    def test_x(self): pass\n",
            test_setup=SKIPPED_CLASS.replace('unittest.SkipTest("the library is missing")', "OSError('broken')"),
            test_import="import a_module_that_does_not_exist\n",
            # the process ends in the middle with exit code 0: only the list of tests shows that something is missing
            test_ends="import os, unittest\nclass E(unittest.TestCase):\n    def test_a(self): os._exit(0)\n    def test_b(self): pass\n")
        code, text, rows = self.run_suite()
        self.assertEqual(code, 1, text)
        bad = {n for n, r in rows.items() if r == "FAILED"}
        for name in ("test_fails.F.test_x", "test_part.P.test_x", "test_unexpected.U.test_x", "test_setup.B.test_one",
                     "test_setup.B.test_two", "test_ends.E.test_a", "test_ends.E.test_b"):
            self.assertIn(name, bad, text)
        self.assertTrue(any("test_import" in n for n in bad), text)
        self.assertIn("test_ends.py: its process ended without a result, exit code 0", text)
        self.assertIn("found, but did not run: test_ends.E.test_b", text)
        self.assertFalse([n for n in bad if n.startswith("test_good")], text)

    def test_a_folder_without_tests_is_refused(self):
        self.assertEqual(self.tool(self.suite)[0], 2)
        self.assertEqual(self.tool(self.tmp / "no such folder")[0], 2)


if __name__ == "__main__":
    unittest.main()
