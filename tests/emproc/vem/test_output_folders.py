# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/vem/test_output_folders.py -- vEmProc refuses a work_dir inside a source folder.

Covered
    * a work_dir inside (or equal to) a folder of inventory.roots or versions.roots is refused by the command line
      with exit code 2, a message naming the source folder, and nothing written;
    * a work_dir beside the source folder is accepted by the configuration loader.

How to run (repository root)
    python -m unittest discover -s tests/emproc/vem -t . -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from emproc.vem import cli as vcli  # noqa: E402
from emproc.vem.config import Config, ConfigError  # noqa: E402


class WorkDirInsideASource(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="vem_outdirs_")
        self.src = os.path.join(self.tmp, "data")
        os.makedirs(self.src)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cli(self, cfg: dict, step: str):
        p = os.path.join(self.tmp, f"{step}.yaml")
        with open(p, "w", encoding="utf8") as fh:
            yaml.safe_dump(cfg, fh)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = vcli.main(["--config", p, "--steps", step])
        return code, err.getvalue()

    def test_refused_with_exit_code_2_and_nothing_written(self):
        for section, extra in (("inventory", {}), ("versions", {"name_contains": "x"})):
            for work in (os.path.join(self.src, "vem_out"), self.src):
                code, err = self.run_cli({"work_dir": work, section: {"roots": [self.src], **extra}}, section)
                self.assertEqual(code, 2, (section, work))
                self.assertIn("inside the source folder", err)
                self.assertIn(f"'{section}.roots'", err)
                self.assertFalse(os.path.exists(os.path.join(self.src, "vem_out")))
                self.assertEqual(os.listdir(self.src), [])

    def test_work_dir_beside_the_source_is_accepted(self):
        cfg = Config({"work_dir": os.path.join(self.tmp, "vem_out"), "inventory": {"roots": [self.src]}})
        self.assertEqual(cfg.work_dir, Path(self.tmp, "vem_out"))
        with self.assertRaises(ConfigError):
            Config({"work_dir": os.path.join(self.src, "x"), "versions": {"roots": [self.src], "name_contains": "y"}})


if __name__ == "__main__":
    unittest.main()
