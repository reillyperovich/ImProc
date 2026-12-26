# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/tools/test_compare_lock.py -- tools/compare_lock.py reads both kinds of lock file and the listing of an environment.

    python -m unittest discover -s tests/tools -t . -v      (repository root)
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("compare_lock_under_test", ROOT / "tools" / "compare_lock.py")
cl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cl)

BY_NAME = "# a header\nca-certificates=2026.11.20=h4c7d964_0\npython=3.12.16=h1_0_cpython\n# pip\ntyping_extensions==4.16.0\n"
EXPLICIT = ("# then:\n#   python -m pip install --no-deps typing_extensions==4.16.0\n@EXPLICIT\n"
            "https://conda.anaconda.org/conda-forge/noarch/ca-certificates-2026.11.20-h4c7d964_0.conda#0123456789abcdef\n"
            "https://conda.anaconda.org/conda-forge/win-64/python-3.12.16-h1_0_cpython.conda#0123456789abcdef\n")
LISTING = """List of packages in environment: "/x"

  Name               Version     Build            Channel
\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500
  ca-certificates    2026.11.20  h4c7d964_0       conda-forge
  python             3.12.16     h1_0_cpython     conda-forge
  typing-extensions  4.16.0      pypi_0           pypi
"""


class CompareLock(unittest.TestCase):

    def call(self, lock, listing, *options):
        out, err = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            paths = [Path(d, "environment-x.lock.txt"), Path(d, "listing.txt")]
            for path, text in zip(paths, (lock, listing)):
                path.write_text(text, encoding="utf-8")
            code = cl.main([*map(str, paths), *options])
        return code, out.getvalue() + err.getvalue()

    def test_both_kinds_of_lock_file(self):
        for lock in (BY_NAME, EXPLICIT):
            self.assertEqual(self.call(lock, LISTING), (0, "3 packages, 0 other than in environment-x.lock.txt\n"))

    def test_what_differs(self):
        changed = LISTING.replace("3.12.16     h1_0_cpython", "3.12.17     h2_0_cpython") + "  coverage  7.18.0  pypi_0  pypi\n  zlib  1.3  h5  conda-forge\n"
        code, text = plain = self.call(BY_NAME, changed, "--ignore", "coverage")
        self.assertEqual((code, text.splitlines()[1:]), (0, ["python: 3.12.16 h1_0_cpython -> 3.12.17 h2_0_cpython", "zlib: absent -> 1.3 h5"]))
        _, text = self.call(BY_NAME, changed, "--ignore", "coverage", "--notice", "a title")
        self.assertTrue(text.startswith(plain[1]), text)                       # the whole list first, for the log of the job
        notice = text[len(plain[1]):]
        self.assertEqual(notice.count("\n"), 1)
        self.assertTrue(notice.startswith("::notice title=a title::5 packages, 2 other than in environment-x.lock.txt%0Apython: "), text)

    def test_a_file_without_packages(self):
        self.assertEqual(self.call("# nothing\n", LISTING)[0], 2)
        self.assertEqual(self.call(BY_NAME, "nothing\n")[0], 2)

    def test_the_lock_files_of_the_repository(self):
        for arm in ("lmproc", "emproc"):
            for kind in ("lock.txt", "linux-64.lock.txt"):
                lock = cl.read_lock((ROOT / f"environment-{arm}.{kind}").read_text(encoding="utf-8"))
                self.assertGreater(len(lock), 60)
                self.assertTrue(lock["python"][0].startswith("3.12."), lock["python"])


if __name__ == "__main__":
    unittest.main()
