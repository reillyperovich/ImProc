# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Ctrl+C ends a command that uses Java, whatever Java does at that moment (lmproc.bf; KNOWN_ISSUES 74).

Java's own handler of Ctrl+C ended the process through exit() of the C library. With h5py loaded that could wait for ever,
and while Java started it could crash. Now Java leaves Ctrl+C to Python (option -Xrs), and the process ends some seconds later
at the latest (bf.ends_after_ctrl_c).

What is tested, each with a real Ctrl+C (SIGINT to the process group; on Windows CTRL_C_EVENT to a console of its own) to a
child process that has started Java as every step does:
  - Java returns after a moment: Python takes Ctrl+C, the code behind it runs, exit code 130;
  - Java does not return: the process is ended after the limit with exit code 130, also with h5py loaded;
  - Ctrl+C at several moments while Java starts: exit code 130, no file hs_err_pid*.log;
  - Ctrl+C twice, and a main function that returns while a thread of the program never ends: the process is ended after the
    limit all the same, and Python has nothing to say about the second one;
  - the output goes into a pipe that is full and that nobody reads: the same;
  - a main function that has returned leaves no trace: the wake-up of Python is as before and the thread has ended;
  - in an interactive session, and where no socket can be opened, the main function runs without the limit.
How to run (repository root, environment-lmproc.yml; the tests with Java are skipped without JPype or the Bio-Formats jar)
    python -m unittest discover -s tests/lmproc -t tests/lmproc -p test_ctrl_c.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)
from lmproc import bf  # noqa: E402

# The child: argv = seconds of the call of Java, limit, folder for its messages. "start" is there just before Java starts,
# "ready" just before the call, "python" when Python has taken Ctrl+C.
CHILD = r"""
import os, sys, time
if os.name == "nt":                       # a parent can have switched Ctrl+C off for its children
    import ctypes
    ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)
from lmproc import bf
say = lambda name: open(os.path.join(sys.argv[3], name), "x").close()

@bf.ends_after_ctrl_c(float(sys.argv[2]))
def main():
    try:
        import h5py
        say("start")
        bf.start_jvm("256m")
        from java.lang import Thread
        say("ready")
        Thread.sleep(int(1000 * float(sys.argv[1])))
        time.sleep(1)
        return 0
    except KeyboardInterrupt:
        say("python")
        return 130

sys.exit(main())
"""
# argv as above; the main function takes two Ctrl+C and returns, but a thread is left for which Python waits at its end.
CHILD_TWICE = CHILD[:CHILD.index("@bf")] + r"""
import threading
@bf.ends_after_ctrl_c(float(sys.argv[2]))
def main():
    say("ready")
    for name in ("first", "python"):
        try:
            time.sleep(float(sys.argv[1]))
        except KeyboardInterrupt:
            say(name)
    threading.Thread(target=time.sleep, args=(float(sys.argv[1]),)).start()
    return 130

sys.exit(main())
"""
# On Windows Ctrl+C goes to every process of a console: this one owns the console, starts the child in it, and sends it.
WINDOWS_CONSOLE = r"""
import ctypes, os, subprocess, sys, time
folder, seen, wait, presses = sys.argv[1], sys.argv[2], float(sys.argv[3]), int(sys.argv[4])
kernel32 = ctypes.windll.kernel32
child = subprocess.Popen(sys.argv[5:], stdout=open(os.path.join(folder, "output"), "wb"), stderr=subprocess.STDOUT)
while child.poll() is None and not os.path.exists(os.path.join(folder, seen)):
    time.sleep(0.02)
time.sleep(wait)
kernel32.SetConsoleCtrlHandler(None, True)
start = time.monotonic()
with open(os.path.join(folder, "sent"), "w") as fh:
    fh.write(str(kernel32.GenerateConsoleCtrlEvent(0, 0)))
for _ in range(presses - 1):
    time.sleep(0.5)
    kernel32.GenerateConsoleCtrlEvent(0, 0)
code = child.wait()
with open(os.path.join(folder, "end"), "w") as fh:
    fh.write(f"{code} {time.monotonic() - start}")
"""


def _no_java() -> str:
    try:
        import h5py  # noqa: F401
        import jpype  # noqa: F401
        bf.locate_jvm()
        bf.find_bioformats_jar()
        return ""
    except Exception as e:  # noqa: BLE001 - whatever is missing: nothing can be started here
        return f"no Java, Bio-Formats or h5py: {type(e).__name__}: {e}"


def watchers() -> list:
    """The threads of bf.ends_after_ctrl_c in this process."""
    return [t for t in threading.enumerate() if t.name == "lmproc-ctrl-c"]


def wait_for_their_end() -> None:
    """Such a thread ends when the main function has returned: a moment later, at a time that nothing here decides."""
    for t in watchers():
        t.join(60)


class TestCtrlC(unittest.TestCase):
    def stop(self, seconds, limit, seen="ready", wait=0.3, script=CHILD, presses=1, stderr=None):
        """(exit code, seconds from Ctrl+C to the end, whether Python took it, output)"""
        with tempfile.TemporaryDirectory() as d:
            child = [sys.executable, "-c", script, str(seconds), str(limit), d]
            env = dict(os.environ, PYTHONPATH=REPO)
            if os.name == "nt":
                window = subprocess.STARTUPINFO()
                window.dwFlags |= subprocess.STARTF_USESHOWWINDOW            # the console is not shown
                subprocess.run([sys.executable, "-c", WINDOWS_CONSOLE, d, seen, str(wait), str(presses), *child], cwd=d, env=env,
                               timeout=180, check=True, startupinfo=window, creationflags=subprocess.CREATE_NEW_CONSOLE)
                with open(os.path.join(d, "sent")) as fh:
                    self.assertNotEqual(fh.read(), "0", "Ctrl+C could not be sent")
                with open(os.path.join(d, "end")) as fh:
                    code, took = fh.read().split()
            else:
                with open(os.path.join(d, "output"), "wb") as out:
                    p = subprocess.Popen(child, cwd=d, env=env, stdout=out, stderr=stderr or subprocess.STDOUT, start_new_session=True,
                                         preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
                try:
                    while p.poll() is None and not os.path.exists(os.path.join(d, seen)):
                        time.sleep(0.02)
                    time.sleep(wait)
                    start = time.monotonic()
                    os.killpg(p.pid, signal.SIGINT)
                    for _ in range(presses - 1):
                        time.sleep(0.5)
                        os.killpg(p.pid, signal.SIGINT)
                    code, took = p.wait(120), time.monotonic() - start
                finally:
                    if p.poll() is None:
                        p.kill()
                        p.wait()
            with open(os.path.join(d, "output"), encoding="utf-8", errors="replace") as fh:
                said = fh.read()
            self.assertEqual([f for f in os.listdir(d) if f.startswith("hs_err")], [], said)
            return int(code), float(took), os.path.exists(os.path.join(d, "python")), said

    @unittest.skipIf(_no_java(), _no_java())
    def test_java_returns_after_a_moment(self):
        code, took, python, said = self.stop(seconds=2, limit=60)
        self.assertEqual((code, python), (130, True), said)
        self.assertLess(took, 40)
        self.assertIn("lmproc: stopping (Ctrl+C)", said)

    @unittest.skipIf(_no_java(), _no_java())
    def test_java_does_not_return(self):
        code, took, python, said = self.stop(seconds=600, limit=2)
        self.assertEqual((code, python), (130, False), said)
        self.assertGreater(took, 1.5)
        self.assertIn("lmproc: stopping (Ctrl+C)", said)

    @unittest.skipIf(_no_java(), _no_java())
    def test_while_java_starts(self):
        for wait in (0, 0.05, 0.1, 0.2, 0.4):
            with self.subTest(wait=wait):
                code, _, python, said = self.stop(seconds=5, limit=60, seen="start", wait=wait)
                self.assertEqual((code, python), (130, True), said)

    def test_twice_and_a_thread_that_does_not_end(self):
        """The limit was switched off when the main function returned: with a second Ctrl+C, and for worker processes that did
        not end, the program then waited for ever."""
        code, took, python, said = self.stop(seconds=600, limit=2, script=CHILD_TWICE, presses=2)
        self.assertEqual((code, python), (130, True), said)
        self.assertGreater(took, 1.5)
        self.assertLess(took, 60)
        self.assertEqual(said.count("lmproc: stopping (Ctrl+C)"), 1, said)
        self.assertNotIn("wakeup", said)

    @unittest.skipIf(os.name == "nt", "a pipe that is full before the child starts: Linux and macOS")
    def test_an_output_that_nobody_reads(self):
        read, write = os.pipe()
        try:
            os.set_blocking(write, False)
            with contextlib.suppress(BlockingIOError):
                while True:
                    os.write(write, b"x" * 4096)
            with contextlib.suppress(BlockingIOError):
                while True:
                    os.write(write, b"x")
            os.set_blocking(write, True)
            code, took, _, _ = self.stop(seconds=600, limit=1, script=CHILD_TWICE, stderr=write)
        finally:
            os.close(read)
            os.close(write)
        self.assertEqual(code, 130)
        self.assertLess(took, 60)

    def test_without_the_limit(self):
        """In a session where a user calls the main function, the end of the process would be the end of the session."""
        @bf.ends_after_ctrl_c()
        def main():
            return len(watchers())
        wait_for_their_end()
        self.assertEqual(main(), 1)
        wait_for_their_end()
        with mock.patch.object(sys, "ps1", ">>> ", create=True):
            self.assertEqual(main(), 0)
        with mock.patch.object(bf.socket, "socketpair", side_effect=OSError("not allowed")):
            self.assertEqual(main(), 0)

    def test_after_the_main_function(self):
        @bf.ends_after_ctrl_c()
        def main(n):
            self.assertEqual(len(watchers()), 1)
            if n < 0:
                raise ValueError(n)
            return n
        before = signal.set_wakeup_fd(-1)
        wait_for_their_end()
        self.assertEqual(main(3), 3)
        wait_for_their_end()
        with self.assertRaises(ValueError):
            main(-1)
        self.assertEqual(signal.set_wakeup_fd(before), -1)
        wait_for_their_end()
        self.assertEqual(watchers(), [])
        other = threading.Thread(target=lambda: self.assertEqual(bf.ends_after_ctrl_c()(lambda: len(watchers()))(), 0))
        other.start()                                         # only the main thread can ask Python for this
        other.join()


if __name__ == "__main__":
    unittest.main()
