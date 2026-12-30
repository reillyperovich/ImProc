# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/tools/test_check_install.py -- tools/check_install.py runs exactly the commands that docs/INSTALL.md lists under
"Check the installation", and splits them into the right words.

The installation itself is checked by the tool in the test workflow (job "wheel"), on a new installation of the
wheel; these tests keep the tool and the guide equal, so that the guide cannot promise a command the tool
does not run, or the reverse. Check 8 (the quick start for every arm the installation can run) is run here on the
code of this clone, in a new folder outside it: an arm that can run must end with exit code 0, an arm that cannot is
printed as SKIP and not counted, and an installation that can run no arm is a failure. The comparison of a template with
the clone (check 5) is tried on small files with both kinds of line ends.
    python -m unittest discover -s tests/tools -t . -v      (repository root)
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import importlib.util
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
spec = importlib.util.spec_from_file_location("check_install_under_test", ROOT / "tools" / "check_install.py")
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))                              # improc of this clone, for two of the tests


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

    def test_a_folder_name_that_the_output_cannot_show(self):
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "check_install.py"), "--repo", "\u0394"], capture_output=True,
                           text=True, env=dict(os.environ, PYTHONIOENCODING="cp1252"))
        self.assertEqual((r.returncode, r.stderr.strip()), (2, "check_install: --repo \\u0394 holds no config/ folder"))

    def test_inside(self):
        self.assertTrue(ci._inside(str(ROOT / "tools"), str(ROOT)))
        self.assertFalse(ci._inside(str(ROOT.parent), str(ROOT)))


class TestSameAsRelease(unittest.TestCase):
    """Check 5 with --repo: a clone made with core.autocrlf=true (the default of Git for Windows) has CRLF line ends in
    its text files, and the wheel has the LF of the release."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="check_install_line_ends_")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def file(self, name: str, data: bytes) -> str:
        p = os.path.join(self.tmp, name)
        with open(p, "wb") as fh:
            fh.write(data)
        return p

    def test_a_clone_with_crlf_line_ends_passes_and_says_so(self):
        lf = self.file("installed.yaml", b"a: 1\nb: 2\n")
        self.assertEqual(ci.same_as_release(lf, self.file("same.yaml", b"a: 1\nb: 2\n")), (True, ""))
        ok, why = ci.same_as_release(lf, self.file("crlf.yaml", b"a: 1\r\nb: 2\r\n"))
        self.assertTrue(ok, why)
        self.assertIn("CRLF", why)

    def test_any_other_difference_fails(self):
        lf = self.file("installed.yaml", b"a: 1\nb: 2\n")
        for name, data in (("value", b"a: 1\r\nb: 3\r\n"), ("space", b"a: 1 \nb: 2\n"), ("end", b"a: 1\nb: 2"),
                           ("empty_line", b"a: 1\n\r\nb: 2\n"), ("lone_cr", b"a: 1\rb: 2\r")):
            with self.subTest(name):
                ok, why = ci.same_as_release(lf, self.file(name, data))
                self.assertFalse(ok)
                self.assertIn("differs from", why)
        self.assertFalse(ci.same_as_release(lf, os.path.join(self.tmp, "not_there"))[0])

    def test_an_installed_file_with_crlf_fails(self):
        ok, why = ci.same_as_release(self.file("installed.yaml", b"a: 1\r\n"), self.file("clone.yaml", b"a: 1\n"))
        self.assertFalse(ok)
        self.assertIn("has CRLF line ends", why)

    def test_the_templates_of_this_repository_are_text_without_crlf_in_the_release(self):
        """The rule rests on this: git stores every template with LF (asked of git, whatever this clone has)."""
        from improc import resources as rs
        rels = [rel for rel, _ in rs.TEMPLATES.values()]
        if not shutil.which("git"):
            self.skipTest("no git")
        r = subprocess.run(["git", "ls-files", "--eol", "--", *rels], cwd=ROOT, capture_output=True, text=True)
        if r.returncode != 0 or not r.stdout:
            self.skipTest("not a clone")
        lines = r.stdout.splitlines()
        self.assertEqual(len(lines), len(rels), r.stdout)
        self.assertEqual({ln.split()[0] for ln in lines}, {"i/lf"}, r.stdout)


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

    def test_a_warning_of_the_quick_start_is_shown(self):
        """An installation with another Bio-Formats passed without a word (known issue 489)."""
        c, out = ci.Checker(), io.StringIO()
        done = [mock.Mock(returncode=0, stdout='{"lm": null}\n', stderr=""),
                mock.Mock(returncode=0, stdout="WARNING: another Bio-Formats\nquickstart: OK\n", stderr="WARNING: another Bio-Formats\n")]
        with mock.patch.object(ci.subprocess, "run", side_effect=done), contextlib.redirect_stdout(out):
            ci.quickstart_check(c, self.tmp, self.env)
        self.assertEqual((c.passed, out.getvalue().count("WARNING: another Bio-Formats")), (1, 1), out.getvalue())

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
