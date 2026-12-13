# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/tools/test_check_install.py -- tools/check_install.py runs exactly the commands that docs/INSTALL.md lists under
"Check the installation", and splits them into the right words.

The installation itself is checked by the tool in the test workflow (job "wheel"), on a new installation of the
wheel; these tests keep the tool and the guide equal, so that the guide cannot promise a command the tool
does not run, or the reverse. Check 8 (the quick start for every arm the installation can run) is run here on the
code of this clone, in a new folder outside it: an arm that can run must end with exit code 0, an arm that cannot is
printed as SKIP and not counted, and an installation that can run no arm is a failure.
    python -m unittest discover -s tests/tools -t . -v      (repository root)
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import importlib.util
import io
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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


class TestQuickstartCheck(unittest.TestCase):
    """Check 8 of tools/check_install.py, run on the code of this clone (PYTHONPATH), outside the clone."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="check_install_quickstart_")
        self.env = {k: v for k, v in os.environ.items() if k != "PYTHONSAFEPATH"}
        self.env.update(PYTHONPATH=str(ROOT), IMPROC_CONFIG_DIR=os.path.join(self.tmp, "improc_config"),
                        MPLBACKEND="Agg", PYTHONUTF8="1")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_every_arm_that_can_run_ends_with_exit_code_0(self):
        import sys
        sys.path.insert(0, str(ROOT))
        from improc import quickstart as q
        can = [a for a in q.ARMS if q.arm_problem(a) is None]
        if not can:
            self.skipTest("no arm of the quick start can run in this environment")
        c, out = ci.Checker(), io.StringIO()
        with contextlib.redirect_stdout(out):
            ran = ci.quickstart_check(c, self.tmp, self.env)
        self.assertEqual(sorted(ran), sorted(can), out.getvalue())
        self.assertEqual((c.passed, c.failed), (len(can), 0), out.getvalue())
        for arm in q.ARMS:
            self.assertIn(("PASS" if arm in can else "SKIP") + "  python -m improc quickstart", out.getvalue())

    def test_no_arm_that_can_run_is_a_failure(self):
        c, out = ci.Checker(), io.StringIO()
        reasons = '{"sem": "module x not found", "lm": "no Java runtime found"}'
        done = mock.Mock(returncode=0, stdout=reasons + "\n", stderr="")
        with mock.patch.object(ci.subprocess, "run", return_value=done) as run, contextlib.redirect_stdout(out):
            ran = ci.quickstart_check(c, self.tmp, self.env)
        self.assertEqual(ran, [])
        self.assertEqual(run.call_count, 1)                    # only the probe: no quick start was started
        self.assertEqual((c.passed, c.failed), (0, 1))
        self.assertEqual(out.getvalue().count("SKIP"), 2)


if __name__ == "__main__":
    unittest.main()
