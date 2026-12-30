#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tools/run_tests.py -- run one suite of unit tests with several test files at a time, each file in a process of its own.

Why     The tests of LmProc take about 36 minutes when one process runs all files one after the other. The files do not depend on
        each other, so they can run side by side. unittest has no option for that, and no other test program is needed.
What    1. All tests of the suite are listed as `python -m unittest discover` finds them (same start folder, same top folder).
        2. Each test file runs in a new process; the largest files start first, so that no long one is left for the end.
        3. The tests that ended are compared with the list of step 1. A test that was found and did not run, or that ran and was
           not found, is an error, as is a file whose process ended without a result. A test cannot be lost in silence.
Usage   python tools/run_tests.py tests/lmproc                        as many processes as the computer has cores, at most 4
        python tools/run_tests.py tests/lmproc --processes 3
        python tools/run_tests.py tests/lmproc --pattern "test_czi*.py"
        python tools/run_tests.py tests/lmproc --results a.tsv        writes one line for each test: its name, tab, its result
        python tools/run_tests.py --from-log ut.txt --results b.tsv   the same table from the output of `python -m unittest ... -v`
                                                                      (Python 3.11 and later), to compare the two ways to run
        Coverage: python -m coverage run tools/run_tests.py tests/lmproc   (.coveragerc measures the processes, too)
Exit    0 every test passed or was skipped; 1 a test failed or is missing; 2 wrong command line or no test found.
Output  the output of each file when it ends; then a summary. On GitHub also a notice with the number of tests and with the
        SHA-256 of the sorted table of results: two runs with the same SHA-256 ran the same tests with the same results.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OK, SKIPPED, FAILED = "ok", "skipped", "FAILED"


def tests_of(suite) -> list[unittest.TestCase]:
    """All single tests of a suite, in their order."""
    out = []
    for t in suite:
        out.extend(tests_of(t) if isinstance(t, unittest.TestSuite) else [t])
    return out


def discover(start: str, pattern: str) -> list[unittest.TestCase]:
    """The tests that `python -m unittest discover -s <start> [-t .] -p <pattern>` finds, with the same names.
    A folder that is a package (it has an __init__.py) is discovered from the root of the repository."""
    top = "." if (Path(start) / "__init__.py").is_file() else None
    return tests_of(unittest.TestLoader().discover(start, pattern=pattern, top_level_dir=top))


def file_of(test: unittest.TestCase) -> Path | None:
    """The file that defines the test; None for the stand-in that unittest makes for a file that cannot be imported."""
    f = getattr(sys.modules.get(type(test).__module__), "__file__", None)
    return None if type(test).__module__.startswith("unittest.") or f is None else Path(f).resolve()


class Names(unittest.TextTestResult):
    """The usual text output, and the result of each test under its name."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.seen: dict[str, str] = {}

    def note(self, test, result):
        # a failure is never replaced by a later "ok" (a test that fails in a subtest is reported more than once)
        if self.seen.get(test.id()) != FAILED:
            self.seen[test.id()] = result

    def addSuccess(self, test):
        super().addSuccess(test)
        self.note(test, OK)

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        # a skipped subtest does not make its whole test a skipped one
        self.note(getattr(test, "test_case", test), SKIPPED)

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.note(test, FAILED)

    def addError(self, test, err):
        super().addError(test, err)
        self.note(test, FAILED)

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            self.note(test, FAILED)

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self.note(test, OK)

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self.note(test, FAILED)


def whole_classes(seen: dict[str, str], names: list[str]) -> dict[str, str]:
    """setUpClass and setUpModule stand for tests that did not run at all: give each of those the result of its class or file.
    unittest writes them as `setUpClass (module.Class)` and `setUpModule (module)`."""
    out = {}
    for name, result in seen.items():
        m = re.fullmatch(r"(setUp|tearDown)(Class|Module) \((.+)\)", name)
        if not m:
            out[name] = result
            continue
        if result == FAILED:
            out[name] = result                      # stays visible under its own name, too
        if m[1] == "setUp":
            out.update({n: result for n in names if n.startswith(m[3] + ".") and n not in seen})
    return out


def one_file(start: str, file: Path, out: Path) -> int:
    """Run the tests of one file in this process and write {test: result}. The file is found from the start folder of the whole
    suite, so that the names, and what is on the path, are those of a run of the whole suite."""
    mine = [t for t in discover(start, file.name) if file_of(t) in (file, None)]
    run = unittest.TextTestRunner(verbosity=2, resultclass=Names).run(unittest.TestSuite(mine))
    seen = whole_classes(run.seen, [t.id() for t in mine])
    out.write_text(json.dumps(seen), encoding="utf-8")
    return 0 if run.wasSuccessful() else 1


def from_log(text: str) -> dict[str, str]:
    """{test: result} from the output of `python -m unittest ... -v`.
    A test is written as `name (module.Class.name)`, on the next line the first line of its docstring if it has one, then
    ` ... ` and the result. What the test itself prints can stand between the dots and the result, so the result is the last word
    of the kind at the end of a line before the next test. A test that has failed only in a subtest has no result of its own there. The reason of a skipped test is in quotation
    marks, which tells it from the word in a docstring."""
    head = re.compile(r"^(?:  )?(\w+) \(([\w.]+)\)(?: [\[(].*)?(?=\n| \.\.\. )", re.M)
    word = re.compile(r"(ok|FAIL|ERROR|skipped [\x22'].*|expected failure|unexpected success)$", re.M)
    text = text.replace("\r\n", "\n")
    text = re.split(r"^={70}$|^-{70}\nRan ", text, maxsplit=1, flags=re.M)[0]
    found = list(head.finditer(text))
    out: dict[str, str] = {}
    for m, n in zip(found, found[1:] + [None]):
        name = m[2] if m[2].endswith("." + m[1]) else f"{m[1]} ({m[2]})"
        w = ([None] + list(word.finditer(text, m.end(), n.start() if n else len(text))))[-1]
        result = FAILED if not w or w[1] in ("FAIL", "ERROR", "unexpected success") else SKIPPED if w[1][:4] == "skip" else OK
        if out.get(name) != FAILED:
            out[name] = result
    return out


def report(results: dict[str, str], title: str, table: str | None) -> str:
    """Write the table of results, print the numbers, and on GitHub a notice. Returns the SHA-256 of the table."""
    lines = "".join(f"{n}\t{r}\n" for n, r in sorted(results.items()))
    digest = hashlib.sha256(lines.encode("utf-8")).hexdigest()
    if table:
        Path(table).write_bytes(lines.encode("utf-8"))
    n = {r: sum(v == r for v in results.values()) for r in (OK, SKIPPED, FAILED)}
    text = f"{len(results)} tests: {n[OK]} passed, {n[SKIPPED]} skipped, {n[FAILED]} failed; SHA-256 of the table {digest}"
    print(text, flush=True)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::notice title={title}::{text}", flush=True)
    return digest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0].strip(), epilog="See the head of this file.")
    ap.add_argument("suite", nargs="?", help="folder of the tests, such as tests/lmproc")
    ap.add_argument("--processes", type=int, default=min(4, os.cpu_count() or 1), help="test files at a time (default %(default)s)")
    ap.add_argument("--pattern", default="test*.py", help="names of the test files (default %(default)s)")
    ap.add_argument("--timeout", type=float, default=45, help="minutes after which a test file is ended (default %(default)s)")
    ap.add_argument("--results", metavar="FILE", help="write a table with the result of each test")
    ap.add_argument("--from-log", metavar="FILE", help="run nothing; read the output of `python -m unittest ... -v`")
    ap.add_argument("--one-file", nargs=2, metavar=("FILE", "OUT"), help=argparse.SUPPRESS)      # used by this program itself
    a = ap.parse_args(argv)
    if a.from_log:
        results = from_log(Path(a.from_log).read_text(encoding="utf-8", errors="replace"))
        report(results, f"from {Path(a.from_log).name}", a.results)
        return 1 if FAILED in results.values() else 0 if results else 2
    if a.suite is None or not (ROOT / a.suite).is_dir() or a.processes < 1:
        ap.error("give the folder of a suite, such as tests/lmproc, and at least one process")
    # `python -m unittest` has the current folder first on the path, a script its own folder: take the former
    os.chdir(ROOT)
    sys.path[0] = str(ROOT)
    if a.one_file:
        return one_file(a.suite, Path(a.one_file[0]).resolve(), Path(a.one_file[1]))

    # The list of all tests. It imports every test file, so it is made in this process, apart from the runs.
    listed = discover(a.suite, a.pattern)
    names = {t.id(): file_of(t) for t in listed}
    broken = sorted(n for n, f in names.items() if f is None)
    files = sorted({f for f in names.values() if f}, key=lambda f: (-f.stat().st_size, str(f)))
    if not names:
        print(f"no tests found in {a.suite}")
        return 2
    print(f"{len(names)} tests in {len(files)} files, {a.processes} at a time", flush=True)
    # OpenBLAS starts a thread for each core in every process, and threads that wait for work use the processor all the same: with four
    # processes on four cores the fits of test_flim.py took 18 s of the processor instead of 5 s. The cores are shared out instead.
    threads = str(max(1, (os.cpu_count() or 1) // a.processes))
    env = {"OPENBLAS_NUM_THREADS": threads, "OMP_NUM_THREADS": threads, **os.environ} if a.processes > 1 else None
    results = {n: FAILED for n in broken}            # a test file that cannot be imported
    trouble = [f"cannot be imported: {n}" for n in broken]

    with tempfile.TemporaryDirectory(prefix="improc_run_tests_") as tmp:
        def run(job):
            i, f = job
            out, log, t0 = Path(tmp, f"{i}.json"), Path(tmp, f"{i}.log"), time.monotonic()
            with open(log, "wb") as fh:
                try:
                    code = subprocess.run([sys.executable, str(Path(__file__).resolve()), a.suite, "--one-file", str(f), str(out)],
                                          cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=fh, stderr=subprocess.STDOUT,
                                          timeout=a.timeout * 60).returncode
                except subprocess.TimeoutExpired:
                    code = f"none, ended after {a.timeout:g} minutes"
            seen = json.loads(out.read_text(encoding="utf-8")) if out.is_file() else None
            return f, code, seen, log.read_text(encoding="utf-8", errors="replace"), time.monotonic() - t0

        with concurrent.futures.ThreadPoolExecutor(a.processes) as pool:
            for done in concurrent.futures.as_completed([pool.submit(run, j) for j in enumerate(files)]):
                f, code, seen, text, seconds = done.result()
                rel = f.relative_to(ROOT).as_posix() if f.is_relative_to(ROOT) else f.name
                print(f"\n===== {rel}: exit code {code}, {seconds:.0f} s =====\n{text}", flush=True)
                if seen is None:
                    trouble.append(f"{rel}: its process ended without a result, exit code {code}")
                    seen = {}
                elif code != 0:
                    trouble.append(f"{rel}: exit code {code}")
                results.update(seen)

    # what was found and what ran must be the same
    for n in sorted(set(names) - set(results)):
        trouble.append(f"found, but did not run: {n}")
        results[n] = FAILED
    for n in sorted(set(results) - set(names)):
        trouble.append(f"ran, but is not in the list of tests: {n}")
    trouble += [f"failed: {n}" for n, r in sorted(results.items()) if r == FAILED]
    print("\n===== summary =====")
    print("\n".join(trouble) if trouble else "every test that was found ran, and none failed")
    report(results, f"{a.suite} in {a.processes} processes", a.results)
    return 1 if trouble else 0


if __name__ == "__main__":
    sys.exit(main())
