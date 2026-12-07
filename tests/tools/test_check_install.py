# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/tools/test_check_install.py -- tools/check_install.py runs exactly the commands that docs/INSTALL.md lists under
"Check the installation", and splits them into the right words.

The installation itself is checked by the tool in the test workflow (job "wheel"), on a new installation of the
wheel; these tests only keep the tool and the guide equal, so that the guide cannot promise a command the tool
does not run, or the reverse.
    python -m unittest discover -s tests/tools -t . -v      (repository root)
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
import importlib.util
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("check_install_under_test", ROOT / "tools" / "check_install.py")
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)


def install_md_check_block() -> list[str]:
    text = (ROOT / "docs" / "INSTALL.md").read_text(encoding="utf8")
    sec = text.split("## Check the installation", 1)[1]
    block = re.search(r"```bat\n(.*?)```", sec, flags=re.S).group(1)
    return [ln.strip() for ln in block.splitlines() if ln.strip()]


class TestCheckInstall(unittest.TestCase):
    def test_commands_equal_install_md(self):
        tool = [c.replace("{py}", "python") for c in ci.CHECK_COMMANDS]
        self.assertEqual(tool, install_md_check_block())

    def test_split_keeps_a_quoted_argument_whole(self):
        words = ci.split_command(ci.CHECK_COMMANDS[0])
        self.assertEqual(words[:2], ["{py}", "-c"])
        self.assertEqual(len(words), 3)
        self.assertTrue(words[2].startswith("import lmproc, emproc, improc;"))
        self.assertEqual(ci.split_command("lmproc --help"), ["lmproc", "--help"])

    def test_inside(self):
        self.assertTrue(ci._inside(str(ROOT / "tools"), str(ROOT)))
        self.assertFalse(ci._inside(str(ROOT.parent), str(ROOT)))


if __name__ == "__main__":
    unittest.main()
