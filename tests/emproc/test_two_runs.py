# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/test_two_runs.py -- two runs into one work_dir at the same time (known issue 403).

Purpose
    Up to 1.4.2 a second run that was started before the first one had ended mixed its tables and pictures with those of the first, and
    could end with exit code 0. It is refused now, before it writes anything. Other steps, or sessions with other tags, of vEmProc
    do not meet, so they still run side by side; a run that was killed blocks nobody.
How to run
    python -m unittest tests.emproc.test_two_runs        (made-up files only)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from emproc import outputs  # noqa: E402
from emproc.sem import cli as sem_cli  # noqa: E402
from emproc.sem import synthetic  # noqa: E402
from emproc.vem import cli as vem_cli  # noqa: E402

# A process that holds a place, says so, and waits for a line on its standard input.
HOLDER = "import sys; from emproc import outputs; h = outputs.hold([(sys.argv[1], sys.argv[2])]); print(len(h), flush=True); sys.stdin.readline(); outputs.release(h)"


class TwoRuns(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    @contextlib.contextmanager
    def other_process(self, folder, name):
        p = subprocess.Popen([sys.executable, "-c", HOLDER, str(folder), name], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(p.stdout.readline().strip(), "1")
            yield p
        finally:
            p.kill()
            p.communicate()

    def run_cli(self, main, argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = main(argv)
        return code, out.getvalue()

    def test_semproc(self):
        synthetic.write_zeiss(self.dir / "src" / "a.tif")
        work = self.dir / "work"
        argv = ["--config", str(synthetic.write_config(self.dir / "c.yaml", [self.dir / "src"], work)), "--steps", "all"]
        with self.other_process(work, "run"):
            code, text = self.run_cli(sem_cli.main, argv)
            self.assertEqual(code, 2, text)
            self.assertIn("another run is writing to", text)
            self.assertEqual([p.name for p in work.iterdir()], ["_unfinished"])
        code, text = self.run_cli(sem_cli.main, argv)                   # the other process was killed: its lock file is there, and blocks nobody
        self.assertEqual(code, 0, text)
        self.assertFalse((work / "_unfinished").exists())

    def test_vemproc_refuses_the_same_step_only(self):
        (self.dir / "data").mkdir()
        (self.dir / "data" / "a.ORSSession").write_bytes(b"CAIFZ" + b"0" * 100)
        work, config = self.dir / "work", self.dir / "c.yaml"
        config.write_text(f"work_dir: '{work}'\ninventory: {{roots: ['{self.dir / 'data'}']}}\nversions: {{roots: ['{self.dir / 'data'}'], name_contains: a}}\n",
                          encoding="utf-8")
        with self.other_process(work / "inventory", "inventory"):
            code, text = self.run_cli(vem_cli.main, ["--config", str(config), "--steps", "versions"])
            self.assertEqual(code, 0, text)
            code, text = self.run_cli(vem_cli.main, ["--config", str(config), "--steps", "inventory,versions"])
            self.assertEqual(code, 2, text)
            self.assertFalse((work / "versions" / "_unfinished").exists())        # what was held for the other step is free again
        code, text = self.run_cli(vem_cli.main, ["--config", str(config), "--steps", "inventory,versions"])
        self.assertEqual(code, 0, text)
        self.assertFalse((work / "inventory" / "_unfinished").exists())

    def test_a_drive_without_locks_gives_a_note(self):
        with mock.patch.object(outputs, "_lock", side_effect=OSError(38, "Function not implemented")):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(outputs.hold([(self.dir / "work", "run")]), [])
        self.assertIn("cannot be locked", out.getvalue())

    def test_another_error_while_a_run_ends_is_tried_again(self):
        """macOS gave an error of another kind for a folder that was taken away at that moment (known issue 403)."""
        answers = [OSError(22, "Invalid argument"), OSError(66, "Directory not empty"), None]

        def lock(fh):
            err = answers.pop(0)
            if err:
                raise err
        with mock.patch.object(outputs, "_lock", side_effect=lock):
            held = outputs.hold([(self.dir / "work", "run")])
        self.assertEqual((len(held), answers), (1, []))
        outputs.release(held)

    def test_an_empty_folder_of_the_person_stays(self):
        mine, new = self.dir / "mine", self.dir / "new"
        mine.mkdir()
        outputs.release(outputs.hold([(mine, "run"), (new, "run")]))
        self.assertEqual((mine.is_dir(), list(mine.iterdir()), new.exists()), (True, [], False))

    def test_never_two_at_once(self):
        """Six processes that take and release the same place as fast as they can: a file that both would write shows it."""
        code = ("import sys, os; from emproc import outputs\nwon = 0\nfor _ in range(400):\n try: h = outputs.hold([(sys.argv[1], 'run')])\n except outputs.InUse: continue\n if not h: sys.exit(3)\n"
                " os.close(os.open(sys.argv[2], os.O_CREAT | os.O_EXCL)); os.unlink(sys.argv[2]); won += len(h); outputs.release(h)\nprint(won)")
        ps = [subprocess.Popen([sys.executable, "-c", code, str(self.dir / "work"), str(self.dir / "alone")], cwd=ROOT, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True) for _ in range(6)]
        ended = [p.communicate() for p in ps]
        self.assertEqual([p.returncode for p in ps], [0] * 6, [e[0][-600:] + e[1][-600:] for e in ended])
        self.assertGreater(sum(int(e[0].split()[-1]) for e in ended), 0)


if __name__ == "__main__":
    unittest.main()
