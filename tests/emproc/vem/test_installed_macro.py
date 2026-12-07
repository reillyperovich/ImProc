# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
vEmProc finds the Dragonfly export macro in an installed package (ImProc 1.0.1; INSTALL.md, "Known limits of a
plain pip install", item 2 of 1.0.0).

`session-read` reuses the TIFF writer of macros/emproc/dragonfly_export_session.py. In a clone the default is the
repository file; in a wheel installation it is the copy in improc/_macros/ (pyproject.toml). The test builds the
installed layout (packages emproc and improc, plus improc/_macros/ filled as pyproject.toml's package-data says)
in a temporary folder and starts Python with only that folder on its path, outside the repository.
Checked: the default macro is the installed copy, byte-identical to the repository file, and it imports;
a configured session_read.macro_file still wins; in the clone the repository file is used.

    python -m unittest discover -s tests/emproc -t . -p test_installed_macro.py -v      (repository root)
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
import fnmatch
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from emproc.vem.steps import session_read  # noqa: E402

try:
    import tomllib
except ImportError:                                  # pragma: no cover (Python < 3.11)
    tomllib = None

MACRO = ROOT / "macros" / "emproc" / "dragonfly_export_session.py"
PROBE = """
import sys
from emproc.vem.steps import session_read
class Cfg:
    def __init__(self, macro): self.macro = macro
    def get(self, section, key, default=None):
        return self.macro if (section, key) == ("session_read", "macro_file") else default
mod = session_read.load_macro(Cfg(sys.argv[1] if len(sys.argv) > 1 else None))
print(mod.__file__)
print(callable(getattr(mod, "write_tiff", None)))
"""


@unittest.skipIf(tomllib is None, "tomllib needs Python 3.11")
class TestInstalledMacro(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="improc_site_")
        cls.site = os.path.join(cls.tmp, "site-packages")
        with open(ROOT / "pyproject.toml", "rb") as fh:
            st = tomllib.load(fh)["tool"]["setuptools"]
        ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
        for top in ("improc", "emproc"):
            shutil.copytree(ROOT / top, os.path.join(cls.site, top), ignore=ignore)
        src, pats = ROOT / st["package-dir"]["improc._macros"], st["package-data"]["improc._macros"]
        for f in glob.glob(str(src / "**" / "*"), recursive=True):
            rel = Path(f).relative_to(src).as_posix()
            if os.path.isfile(f) and "__pycache__" not in rel and any(fnmatch.fnmatch(rel, p) for p in pats):
                dst = Path(cls.site, "improc", "_macros", rel)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, dst)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def probe(self, *args):
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONSAFEPATH")}
        env.update(PYTHONPATH=self.site, IMPROC_CONFIG_DIR=os.path.join(self.tmp, "cfg"))
        r = subprocess.run([sys.executable, "-c", PROBE, *args], cwd=self.tmp, env=env,
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout.strip().splitlines()

    def test_default_is_the_installed_copy(self):
        path, has_writer = self.probe()
        inst = os.path.join(self.site, "improc", "_macros", "emproc", "dragonfly_export_session.py")
        self.assertEqual(os.path.normcase(os.path.realpath(path)), os.path.normcase(os.path.realpath(inst)))
        self.assertEqual(has_writer, "True")
        self.assertEqual(Path(inst).read_bytes(), MACRO.read_bytes())

    def test_configured_macro_file_wins(self):
        mine = os.path.join(self.tmp, "my_macro.py")
        shutil.copyfile(MACRO, mine)
        path, _ = self.probe(mine)
        self.assertEqual(os.path.normcase(os.path.realpath(path)), os.path.normcase(os.path.realpath(mine)))

    def test_clone_uses_the_repository_file(self):
        class Cfg:
            def get(self, section, key, default=None):
                return default
        mod = session_read.load_macro(Cfg())
        self.assertEqual(os.path.normcase(os.path.realpath(mod.__file__)), os.path.normcase(os.path.realpath(MACRO)))


if __name__ == "__main__":
    unittest.main()
