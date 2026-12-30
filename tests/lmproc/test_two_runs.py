# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Two runs with one work_dir at the same time (known issue 367): the second one is refused before it writes anything, and a run that was killed blocks nobody.
Up to 1.4.2 both ran, the tables of the first held the images of the second, and both ended with exit code 0. No Java and no microscope file.

    python -m unittest discover -s tests/lmproc -p test_two_runs.py -v      (repository root)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import errno
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)
sys.path.insert(0, HERE)
from lmproc import cli, one_run  # noqa: E402
from test_core_failure_reporting import run_main, write_cfg  # noqa: E402

HOLDER = "import sys\nfrom lmproc import one_run\nheld = one_run.hold(sys.argv[1])\nprint(len(held), flush=True)\nsys.stdin.read()\n"


def files_below(root):
    return sorted(os.path.relpath(os.path.join(d, n), root) for d, _, names in os.walk(root) for n in names)


class TwoRuns(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = os.path.realpath(t.name)
        self.cfg = write_cfg(self.tmp)
        with open(self.cfg, encoding="utf8") as fh:
            import yaml
            self.wd = yaml.safe_load(fh)["work_dir"]

    def other_run(self):
        """Another process that holds work_dir, until its input ends or it is killed."""
        p = subprocess.Popen([sys.executable, "-c", HOLDER, self.wd], cwd=REPO, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdin.close(), p.stdout.close()))
        self.assertEqual(p.stdout.readline().strip(), "1")
        return p

    def test_the_second_run_is_refused_and_a_killed_run_blocks_nobody(self):
        p = self.other_run()
        before = files_below(self.tmp)
        code, steps, err = run_main(["--config", self.cfg])
        self.assertEqual(code, 2)
        steps.assert_not_called()
        self.assertIn(f"another run is writing to work_dir {self.wd}", err)
        self.assertEqual(files_below(self.tmp), before)                      # no table, no line in run.log
        p.kill()
        p.wait()
        code, steps, err = run_main(["--config", self.cfg])
        self.assertEqual((code, err), (0, ""))
        steps.assert_called_once()
        self.assertFalse(os.path.exists(os.path.join(self.wd, "_unfinished")))

    def test_the_lock_is_held_while_the_steps_run_and_ends_with_every_kind_of_end(self):
        seen = []

        def steps(*_):
            with self.assertRaises(one_run.InUse):
                one_run.hold(self.wd)
            seen.append(1)
            return {}
        for result in ({}, {"convert": 1}, KeyboardInterrupt(), RuntimeError("stop")):
            with mock.patch("lmproc.bf.start_jvm"), mock.patch.object(cli, "collect_versions", return_value={"lmproc": "test"}), \
                    mock.patch.object(cli, "run_steps", side_effect=lambda *x, result=result: self.end(steps(*x), result)), \
                    contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()), contextlib.suppress(RuntimeError):
                cli.main(["--config", self.cfg])
            held = one_run.hold(self.wd)
            self.assertEqual(len(held), 1)
            one_run.release(held)
        self.assertEqual(len(seen), 4)

    def test_another_error_while_a_run_ends_is_tried_again(self):
        """macOS gave an error of another kind for a folder that was taken away at that moment (known issue 403). Only a drive without locks is not asked again."""
        for errors, held_now, left in (([OSError(22, "Invalid argument"), OSError(66, "Directory not empty"), None], 1, 0), ([OSError(errno.ENOTSUP, "no locks"), None], 0, 1)):
            with self.subTest(errors=errors), mock.patch.object(one_run, "_lock", side_effect=errors) as lock, contextlib.redirect_stderr(io.StringIO()) as said:
                held = one_run.hold(self.wd)
                self.assertEqual((len(held), len(errors) - lock.call_count, "cannot be locked" in said.getvalue()), (held_now, left, bool(left)))
            one_run.release(held)

    @staticmethod
    def end(_, result):
        if isinstance(result, BaseException):
            raise result
        return result

    def test_another_work_dir_is_free(self):
        self.other_run()
        held = one_run.hold(self.wd + "_2")
        self.assertEqual(len(held), 1)
        one_run.release(held)
        self.assertEqual(held, [])
        self.assertEqual(os.listdir(self.wd + "_2"), [])

    def test_a_folder_that_another_run_deletes_at_this_moment(self):
        """The other run deletes _unfinished between two steps of makedirs: FileExistsError. Tried again; and when nothing helps, it is said."""
        real, n = os.makedirs, []

        def makedirs(*a, **k):
            n.append(1)
            if len(n) < 3:
                raise FileExistsError(17, "File exists")
            return real(*a, **k)
        with mock.patch.object(one_run.os, "makedirs", makedirs):
            held = one_run.hold(self.wd)
        self.assertEqual(len(held), 1)
        one_run.release(held)
        err = io.StringIO()
        with mock.patch.object(one_run.os, "makedirs", side_effect=FileExistsError(17, "File exists")), mock.patch.object(one_run.time, "sleep"), \
                contextlib.redirect_stderr(err):
            self.assertEqual(one_run.hold(self.wd), [])
        self.assertIn("do not start a second run with it", err.getvalue())

    def test_never_two_at_once(self):
        """Six processes take and give back one work_dir as fast as they can: never two at once, and never a hold without a lock."""
        code = ("import os, sys, time\n"
                "from lmproc import one_run\n"
                "wd, seen, end = sys.argv[1], [0, 0, 0], time.time() + 3\n"
                "while time.time() < end:\n"
                "    try:\n"
                "        held = one_run.hold(wd)\n"
                "    except one_run.InUse:\n"
                "        continue\n"
                "    seen[0] += 1\n"
                "    seen[1] += not held\n"
                "    try:\n"
                "        os.close(os.open(wd + '.mark', os.O_CREAT | os.O_EXCL))\n"
                "    except FileExistsError:\n"
                "        seen[2] += 1\n"
                "    while os.path.exists(wd + '.mark'):\n"          # Windows: a virus scanner can hold it for a moment
                "        try:\n"
                "            os.unlink(wd + '.mark')\n"
                "        except OSError:\n"
                "            time.sleep(0.01)\n"
                "    one_run.release(held)\n"
                "print(*seen)\n")
        ps = [subprocess.Popen([sys.executable, "-c", code, self.wd], stdout=subprocess.PIPE, text=True, cwd=REPO) for _ in range(6)]
        n = [[int(v) for v in p.communicate(timeout=120)[0].split()] for p in ps]
        self.assertGreater(sum(v[0] for v in n), 0)
        self.assertEqual([sum(v[k] for v in n) for k in (1, 2)], [0, 0], "holds without a lock, two at once")

    def test_a_drive_without_locks_is_named_and_the_run_goes_on(self):
        for error, said in ((OSError(95, "Operation not supported"), True), (PermissionError(13, "denied"), True)):
            err = io.StringIO()
            with mock.patch.object(one_run, "_lock", side_effect=error), mock.patch.object(one_run.time, "sleep"), contextlib.redirect_stderr(err):
                self.assertEqual(one_run.hold(self.wd), [])
            self.assertEqual("do not start a second run with it" in err.getvalue(), said)
        with mock.patch.object(one_run.os, "makedirs", side_effect=PermissionError(13, "denied")):
            self.assertEqual(one_run.hold(self.wd), [])


if __name__ == "__main__":
    unittest.main()
