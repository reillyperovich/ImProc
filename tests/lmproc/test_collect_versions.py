# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of the git commit that lmproc records for a run (lmproc.cli.git_commit_state, collect_versions): a commit
that was read is kept when the check for local changes fails or gives no answer in time, the check takes no lock
in the checkout and does not write .git/index, a changed or added file gives -dirty, a file that git ignores does
not, and without git the commit is None. Temporary git repositories only; no Java (the Bio-Formats version and the
JVM start are replaced).

    python -m unittest discover -s tests/lmproc -p test_collect_versions.py -v      (repository root)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)

from lmproc import cli  # noqa: E402

TEMPLATE = os.path.join(REPO, "config", "lmproc", "pipeline.example.yaml")
REAL_RUN = subprocess.run
FOLDERS = ("lmproc", "config/lmproc")


def git(repo, *args):
    r = REAL_RUN(["git", "-C", repo, *args], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout.strip()


def put(repo, rel, text):
    path = os.path.join(repo, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(text.encode())
    return path


def make_repo(tmp):
    """A repository with lmproc/ and config/lmproc/ committed; returns (folder, short commit id)."""
    repo = os.path.join(tmp, "checkout")
    os.makedirs(repo)
    git(repo, "init", "-q")
    for key, value in (("user.name", "test"), ("user.email", "test"), ("commit.gpgsign", "false"),
                       ("core.fsmonitor", "false")):
        git(repo, "config", key, value)
    put(repo, ".gitignore", "*.local.yaml\n__pycache__/\n")
    put(repo, "lmproc/__init__.py", "x = 1\n")
    put(repo, "lmproc/sub/module.py", "y = 2\n")
    put(repo, "config/lmproc/pipeline.example.yaml", "a: 1\n")
    put(repo, "README.md", "text\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "first")
    return repo, git(repo, "rev-parse", "--short=12", "HEAD")


def is_git(cmd):
    return isinstance(cmd, (list, tuple)) and len(cmd) > 0 and cmd[0] == "git"


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class TestGitCommitState(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo, self.commit = make_repo(tmp.name)
        self.lock = os.path.join(self.repo, ".git", "index.lock")
        self.index = os.path.join(self.repo, ".git", "index")

    def watched(self, calls, fail=None):
        """subprocess.run that notes each git command, and whether .git/index.lock was there when it returned.
        fail(cmd) may raise or return a result in place of the call."""
        def run(cmd, *a, **kw):
            if not is_git(cmd):
                return REAL_RUN(cmd, *a, **kw)
            self.assertIn("timeout", kw, cmd)
            try:
                if fail is not None:
                    r = fail(cmd)
                    if r is not None:
                        return r
                return REAL_RUN(cmd, *a, **kw)
            finally:
                calls.append((list(cmd), os.path.exists(self.lock)))
        return run

    def state(self, fail=None, **kw):
        calls = []
        with mock.patch.object(cli.subprocess, "run", side_effect=self.watched(calls, fail)):
            s = cli.git_commit_state(self.repo, **kw)
        for cmd, lock in calls:
            self.assertFalse(lock, f".git/index.lock present after {cmd}")
            if "status" in cmd:
                self.assertIn("--no-optional-locks", cmd, "a plain git status takes the index lock")
        return s, [c for c, _ in calls]

    def index_state(self):
        with open(self.index, "rb") as fh:
            return os.stat(self.index).st_mtime_ns, fh.read()

    # ---- clean checkout
    def test_clean_checkout_no_lock_and_index_untouched(self):
        # A new modification time with the same content: a plain `git status` would now refresh .git/index
        # (through .git/index.lock). Without this the index would stay as it is whatever command is used.
        later = time.time() + 10
        os.utime(os.path.join(self.repo, "lmproc", "__init__.py"), (later, later))
        before = self.index_state()
        s, calls = self.state()
        self.assertEqual(s, {"git_commit": self.commit, "git_check": "clean", "log": None})
        self.assertFalse(os.path.exists(self.lock))
        self.assertEqual(self.index_state(), before, ".git/index was written")
        self.assertFalse(any("status" in c for c in calls), "a clean checkout needs object lookups only")

    def test_tree_ids_equal_those_of_git(self):
        for folder in FOLDERS:
            self.assertEqual(cli.git_tree_sha(os.path.join(self.repo, *folder.split("/"))),
                             git(self.repo, "rev-parse", "HEAD:" + folder), folder)

    def test_given_tree_id_is_used(self):
        tree = cli.git_tree_sha(os.path.join(self.repo, "lmproc"))
        s, _ = self.state(tree_lmproc=tree)
        self.assertEqual((s["git_commit"], s["git_check"]), (self.commit, "clean"))

    # ---- local changes
    def test_modified_file_is_dirty(self):
        put(self.repo, "lmproc/sub/module.py", "y = 3\n")
        before = self.index_state()
        s, _ = self.state()
        self.assertEqual(s, {"git_commit": self.commit + "-dirty", "git_check": "local changes", "log": None})
        self.assertEqual(self.index_state(), before, ".git/index was written")

    def test_added_file_is_dirty(self):
        put(self.repo, "lmproc/new_module.py", "z = 1\n")
        s, _ = self.state()
        self.assertEqual((s["git_commit"], s["git_check"]), (self.commit + "-dirty", "local changes"))

    def test_deleted_file_is_dirty(self):
        os.remove(os.path.join(self.repo, "lmproc", "sub", "module.py"))
        s, _ = self.state()
        self.assertEqual((s["git_commit"], s["git_check"]), (self.commit + "-dirty", "local changes"))

    def test_change_in_config_folder_is_dirty(self):
        put(self.repo, "config/lmproc/pipeline.example.yaml", "a: 2\n")
        s, _ = self.state()
        self.assertEqual((s["git_commit"], s["git_check"]), (self.commit + "-dirty", "local changes"))

    def test_change_elsewhere_is_not_dirty(self):
        put(self.repo, "README.md", "other text\n")
        s, _ = self.state()
        self.assertEqual((s["git_commit"], s["git_check"]), (self.commit, "clean"))

    def test_file_that_git_ignores_is_not_dirty(self):
        # The tree ids differ (the file is in the folder), so git is asked, and git ignores the file.
        put(self.repo, "config/lmproc/mine.local.yaml", "b: 1\n")
        put(self.repo, "lmproc/__pycache__/x.cpython-311.pyc", "bytes")
        os.makedirs(os.path.join(self.repo, "lmproc", "empty_folder"))
        s, calls = self.state()
        self.assertEqual(s, {"git_commit": self.commit, "git_check": "clean", "log": None})
        self.assertTrue(any("status" in c for c in calls))

    def test_line_endings_alone_are_not_dirty(self):
        put(self.repo, "lmproc/__init__.py", "x = 1\r\n")
        s, _ = self.state()
        self.assertEqual((s["git_commit"], s["git_check"]), (self.commit, "clean"))

    # ---- the comparison cannot be made: git --no-optional-locks status decides
    def test_fallback_when_tree_ids_cannot_be_read(self):
        def fail(cmd):
            if any(str(c).startswith("HEAD:") for c in cmd):
                return subprocess.CompletedProcess(cmd, 128, "", "fatal: not a valid object name")
        s, calls = self.state(fail)
        self.assertEqual((s["git_commit"], s["git_check"]), (self.commit, "clean"))
        self.assertTrue(any("status" in c for c in calls))
        put(self.repo, "lmproc/sub/module.py", "y = 3\n")
        s, _ = self.state(fail)
        self.assertEqual((s["git_commit"], s["git_check"]), (self.commit + "-dirty", "local changes"))

    # ---- the check gives no answer
    def assert_not_checked(self, s, text):
        self.assertEqual(s["git_commit"], self.commit)           # as read, and without -dirty
        self.assertTrue(s["git_check"].startswith("not checked: "), s["git_check"])
        self.assertIn(text, s["git_check"])
        self.assertIn(text, s["log"])
        self.assertIn("the commit is recorded as read", s["log"])
        self.assertIn("git_tree_lmproc in run_config.used.yaml identifies the code", s["log"])
        self.assertNotIn("\n", s["log"])

    def test_check_times_out_commit_is_kept(self):
        def fail(cmd):
            if "--short=12" not in cmd:
                raise subprocess.TimeoutExpired(cmd, cli.GIT_TIMEOUT_S)
        s, _ = self.state(fail)
        self.assert_not_checked(s, f"did not answer within {cli.GIT_TIMEOUT_S} s")

    def test_status_times_out_commit_is_kept(self):
        put(self.repo, "lmproc/sub/module.py", "y = 3\n")        # the tree ids differ, so git status is asked

        def fail(cmd):
            if "status" in cmd:
                raise subprocess.TimeoutExpired(cmd, cli.GIT_TIMEOUT_S)
        s, _ = self.state(fail)
        self.assert_not_checked(s, f"did not answer within {cli.GIT_TIMEOUT_S} s")

    def test_check_fails_commit_is_kept(self):
        def fail(cmd):
            if "--short=12" not in cmd:
                return subprocess.CompletedProcess(cmd, 128, "", "fatal: no answer")
        s, _ = self.state(fail)
        self.assert_not_checked(s, "failed")

    # ---- no commit
    def test_no_git_gives_none(self):
        with mock.patch.object(cli.subprocess, "run", side_effect=FileNotFoundError("git")):
            s = cli.git_commit_state(self.repo)
        self.assertIsNone(s["git_commit"])
        self.assertTrue(s["git_check"].startswith("not checked: "), s["git_check"])
        self.assertIsNone(s["log"])

    def test_commit_not_read_in_time_gives_none(self):
        def fail(cmd):
            raise subprocess.TimeoutExpired(cmd, cli.GIT_TIMEOUT_S)
        s, _ = self.state(fail)
        self.assertIsNone(s["git_commit"])
        self.assertIsNone(s["log"])

    def test_outside_a_checkout_gives_none(self):
        def fail(cmd):
            return subprocess.CompletedProcess(cmd, 128, "", "fatal: not a git repository")
        s, calls = self.state(fail)
        self.assertEqual((s["git_commit"], s["log"]), (None, None))
        self.assertTrue(s["git_check"].startswith("not checked: "), s["git_check"])
        self.assertEqual(len(calls), 1)

    # ---- collect_versions
    def test_collect_versions_holds_no_new_key(self):
        with mock.patch("lmproc.bf.bf_version", return_value={"bioformats": "test"}):
            git_state = {}
            v = cli.collect_versions(self.repo, git_state)
            self.assertEqual(v["git_commit"], self.commit)
            self.assertEqual(v["git_tree_lmproc"], git(self.repo, "rev-parse", "HEAD:lmproc"))
            self.assertEqual(git_state, {"git_check": "clean", "log": None})
            self.assertNotIn("git_check", v)
            self.assertNotIn("log", v)
            put(self.repo, "lmproc/new_module.py", "z = 1\n")
            self.assertEqual(cli.collect_versions(self.repo)["git_commit"], self.commit + "-dirty")
            with mock.patch.object(cli.subprocess, "run", side_effect=FileNotFoundError("git")):
                v = cli.collect_versions(self.repo)
            self.assertIsNone(v["git_commit"])
            self.assertEqual(len(v["git_tree_lmproc"]), 40)


class TestRunRecordsTheOutcome(unittest.TestCase):
    """A run writes the outcome of the check to run_config.used.yaml (top-level key git_check, not under versions)
    and, when the check gave no answer, one line to run.log."""

    def run_main(self, git_run=None, versions=None):
        with tempfile.TemporaryDirectory() as tmp:
            with open(TEMPLATE, encoding="utf8") as fh:
                cfg = yaml.safe_load(fh)
            wd = os.path.join(tmp, "out", "_pipeline")
            cfg.update(sources=[os.path.join(tmp, "src")], output_root=os.path.join(tmp, "out"), work_dir=wd,
                       config_dir=os.path.join(tmp, "sessions"), timezone="Etc/GMT+8")
            os.makedirs(cfg["sources"][0])
            cfg_path = os.path.join(tmp, "pipeline.yaml")
            with open(cfg_path, "w", encoding="utf8") as fh:
                yaml.safe_dump(cfg, fh)

            def run(cmd, *a, **kw):
                return git_run(cmd) if is_git(cmd) else REAL_RUN(cmd, *a, **kw)
            with contextlib.ExitStack() as stack:
                stack.enter_context(mock.patch("lmproc.bf.start_jvm"))
                stack.enter_context(mock.patch.object(cli, "run_steps", return_value={}))
                if versions is not None:
                    stack.enter_context(mock.patch.object(cli, "collect_versions", return_value=versions))
                else:
                    stack.enter_context(mock.patch("lmproc.bf.bf_version", return_value={"bioformats": "test"}))
                    stack.enter_context(mock.patch.object(cli.subprocess, "run", side_effect=run))
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
                code = cli.main(["--config", cfg_path, "--steps", "convert"])
            with open(os.path.join(wd, "run_config.used.yaml"), encoding="utf8") as fh:
                used = yaml.safe_load(fh)
            with open(os.path.join(wd, "run.log"), encoding="utf8") as fh:
                return code, used, fh.read().splitlines()

    def test_check_times_out(self):
        def git_run(cmd):
            if "--short=12" in cmd:
                return subprocess.CompletedProcess(cmd, 0, "abc1234\n", "")
            raise subprocess.TimeoutExpired(cmd, cli.GIT_TIMEOUT_S)
        code, used, log = self.run_main(git_run)
        self.assertEqual(code, 0)
        self.assertEqual(used["versions"]["git_commit"], "abc1234")
        self.assertNotIn("git_check", used["versions"])
        self.assertEqual(list(used), ["config", "versions", "argv", "git_check"])
        self.assertTrue(used["git_check"].startswith("not checked: "), used["git_check"])
        self.assertIn(f"did not answer within {cli.GIT_TIMEOUT_S} s", used["git_check"])
        self.assertIn(" git abc1234 ", log[0])
        lines = [x for x in log if "the check for local changes" in x]
        self.assertEqual(len(lines), 1, log)
        self.assertIn(f"did not answer within {cli.GIT_TIMEOUT_S} s", lines[0])
        self.assertIn("the commit is recorded as read", lines[0])
        self.assertIn("git_tree_lmproc in run_config.used.yaml identifies the code", lines[0])

    def test_no_git(self):
        def git_run(cmd):
            raise FileNotFoundError("git")
        code, used, log = self.run_main(git_run)
        self.assertEqual(code, 0)
        self.assertIsNone(used["versions"]["git_commit"])
        self.assertTrue(used["git_check"].startswith("not checked: "), used["git_check"])
        self.assertIn(" git None ", log[0])
        self.assertFalse([x for x in log if "the check for local changes" in x])

    def test_replaced_collect_versions_still_runs(self):
        code, used, log = self.run_main(versions={"lmproc": "test"})
        self.assertEqual(code, 0)
        self.assertEqual(used["versions"], {"lmproc": "test"})
        self.assertTrue(used["git_check"].startswith("not checked: "), used["git_check"])


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class TestThisRepository(unittest.TestCase):
    def test_tree_ids_equal_those_of_git(self):
        def ask(*args):
            return REAL_RUN(["git", "-C", REPO, *args], capture_output=True, text=True, timeout=120)
        top = ask("rev-parse", "--show-toplevel")
        if top.returncode != 0 or not os.path.samefile(top.stdout.strip(), REPO):
            self.skipTest("not a git checkout of this repository")
        status = ask("--no-optional-locks", "status", "--porcelain", "--ignored", "--", *FOLDERS)
        other = [x for x in status.stdout.splitlines()         # git_tree_sha() leaves these two kinds out
                 if not x.rstrip('"').endswith(("__pycache__/", ".pyc"))]
        if status.returncode != 0 or other:
            self.skipTest("local changes or files that git ignores in lmproc or config/lmproc")
        for folder in FOLDERS:
            r = ask("rev-parse", "HEAD:" + folder)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(cli.git_tree_sha(os.path.join(REPO, *folder.split("/"))), r.stdout.strip(), folder)


if __name__ == "__main__":
    unittest.main()
