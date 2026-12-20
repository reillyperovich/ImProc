# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/improc/test_version.py -- the version of each package can be printed as `<package>.__version__` (the line of
docs/INSTALL.md, "Check the installation") and as `<package>.version`, the shorter name that a person may try
first: both give the same text for improc, lmproc and emproc.

Importing the three packages needs nothing beyond the standard library (none of them imports an arm or a
dependency on import), so this runs in either environment.
    python -m unittest discover -s tests/improc -t . -v      (repository root)
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGES = ("improc", "lmproc", "emproc")


def run(code: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, env=env)


class TestVersionNames(unittest.TestCase):
    def test_version_equals_dunder_version(self):
        for name in PACKAGES:
            with self.subTest(package=name):
                r = run(f"import {name}; print({name}.__version__); print({name}.version)")
                self.assertEqual(r.returncode, 0, r.stderr)
                dunder, short = r.stdout.split()
                self.assertRegex(dunder, r"^\d+\.\d+\.\d+")
                self.assertEqual(short, dunder)

    def test_the_line_of_install_md(self):
        line = "import lmproc, emproc, improc; print(lmproc.__version__, emproc.__version__, improc.__version__)"
        self.assertIn(line, (ROOT / "docs" / "INSTALL.md").read_text(encoding="utf8"))
        r = run(line)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(set(r.stdout.split())), 1, r.stdout)


if __name__ == "__main__":
    unittest.main()
