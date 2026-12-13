# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/sem/_helpers.py -- shared setup of the SEmProc tests (not a test module).

Purpose
    Put the repository root on sys.path, give the tests the synthetic generator of the package
    (emproc.sem.synthetic, as `synth`) with its standard source tree and configuration writer
    (build_tree, write_config; in the package since 1.2.0 so that the quick start needs no clone),
    run the command line in this process or in a subprocess, and take a census of a folder (size,
    mtime, SHA-256).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from emproc.sem import synthetic as synth  # noqa: E402,F401  (the generator; was tests/emproc/sem/synth.py)
from emproc.sem.synthetic import build_tree, write_config  # noqa: E402,F401  (used by the tests through H.)


def run_cli(args: list[str]) -> tuple[int, str, str]:
    """emproc.sem.cli.main in this process; returns (exit code, stdout, stderr)."""
    from emproc.sem import cli

    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(args)
    return code, out.getvalue(), err.getvalue()


def run_subprocess(args: list[str]) -> subprocess.CompletedProcess:
    """`python -m emproc.sem <args>` from the repository root in a fresh interpreter."""
    env = dict(os.environ)
    env.pop("PYTHONSAFEPATH", None)
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return subprocess.run([sys.executable, "-m", "emproc.sem", *args], cwd=str(ROOT), env=env,
                          capture_output=True, text=True, timeout=600)


def census(folder: Path) -> dict:
    """relative path -> (size, mtime_ns, SHA-256) of every file below folder."""
    out = {}
    for p in sorted(Path(folder).rglob("*")):
        if p.is_file():
            st = p.stat()
            out[p.relative_to(folder).as_posix()] = (st.st_size, st.st_mtime_ns,
                                                     hashlib.sha256(p.read_bytes()).hexdigest())
    return out


def all_bytes(folder: Path, skip=("run_info.json", "improc_manifest.json")) -> dict:
    """relative path -> bytes of every output file (for the determinism test)."""
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(Path(folder).rglob("*"))
            if p.is_file() and p.name not in skip}
