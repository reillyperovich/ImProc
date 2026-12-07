# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
check_install.py -- check an installed ImProc (a wheel, or `pip install` from a git+ or archive URL) from outside
any clone.

Purpose
    docs/INSTALL.md promises that a pip installation runs every arm's command line and can start a pipeline from
    its own copy of the configuration templates. This script checks that promise on the installation of the
    Python that runs it, the same way on every machine (CI, a laboratory PC, a laptop):
      1. lmproc, emproc and improc are imported from the installation, not from a clone or the working folder;
      2. the three versions are equal (and equal --expect-version when given);
      3. every command of INSTALL.md "Check the installation" exits 0 (the console scripts are taken from the
         installation's scripts folder);
      4. `python -m improc templates --list` finds every template inside the installed package (improc/_config,
         improc/_macros), none MISSING;
      5. each template copied with `python -m improc templates <name> --out ...` is byte-identical to the
         installed file and, with --repo, to the file of that repository (the release the wheel was built from);
      6. `lmproc --config <unfilled copy of the LmProc template> --steps catalog` stops with exit code 2 because of
         the placeholders, not because a template is missing, and starts nothing;
      7. the LmProc analysis settings come from the installed parameter block.
Inputs
    --expect-version X   optional; the version every package must report. Default with --repo: the version
                         in that repository's pyproject.toml
    --repo <folder>      optional; a clone of the release, to compare the installed templates with
Outputs
    One line per check, PASS or FAIL with the reason, then a summary line. Writes only to a temporary folder,
    which it deletes; the install id of the provenance record is created in a temporary IMPROC_CONFIG_DIR, so
    the user's own id is neither read nor created. Nothing is written to the installation.
How to run (any folder OUTSIDE a clone; the Python of the environment that holds the installation)
    python <clone>/tools/check_install.py --repo <clone>              (expects the clone's version)
    python <clone>/tools/check_install.py --expect-version 1.1.0
Exit code
    0 every check passed; 1 at least one check failed; 2 wrong command line, or the packages are not installed.
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile

# INSTALL.md "Check the installation", in that order (tests/tools/test_check_install.py keeps the two equal).
# "{py}" is this Python; the first word otherwise names a console script of the installation.
CHECK_COMMANDS = [
    "{py} -c \"import lmproc, emproc, improc; print(lmproc.__version__, emproc.__version__, improc.__version__)\"",
    "lmproc --help",
    "vemproc --help",
    "semproc --help",
    "vemproc --version",
    "semproc --version",
    "{py} -m lmproc --help",
    "{py} -m emproc.vem --help",
    "{py} -m emproc.sem --help",
    "{py} -m emproc --arms",
    "{py} -m lmproc.qc --list-steps",
    "{py} -m improc provenance --show",
    "{py} -m improc templates --list",
]


def split_command(cmd: str) -> list[str]:
    """Words of a CHECK_COMMANDS line; a double-quoted part is one word (no shell is used)."""
    out, cur, quoted = [], "", False
    for ch in cmd:
        if ch == '"':
            quoted = not quoted
        elif ch == " " and not quoted:
            if cur:
                out.append(cur)
            cur = ""
        else:
            cur += ch
    if cur:
        out.append(cur)
    return out


def script_path(name: str) -> str | None:
    """The console script `name` of this Python's installation (Scripts\\ on Windows, bin/ elsewhere)."""
    folder = sysconfig.get_path("scripts")
    for cand in (name, name + ".exe"):
        p = os.path.join(folder, cand)
        if os.path.isfile(p):
            return p
    return shutil.which(name, path=folder)


def _inside(path: str, folder: str) -> bool:
    p, r = os.path.normcase(os.path.realpath(path)), os.path.normcase(os.path.realpath(folder))
    return p == r or p.startswith(r.rstrip(os.sep) + os.sep)


class Checker:
    def __init__(self):
        self.failed = 0
        self.passed = 0

    def report(self, ok: bool, what: str, why: str = "") -> bool:
        print(f"{'PASS' if ok else 'FAIL'}  {what}" + (f"  ({why})" if why else ""))
        if ok:
            self.passed += 1
        else:
            self.failed += 1
        return ok


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python tools/check_install.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("--expect-version", default=None)
    ap.add_argument("--repo", default=None, help="clone of the release, to compare the templates with")
    a = ap.parse_args(argv)
    if a.repo and not os.path.isdir(os.path.join(a.repo, "config")):
        print(f"check_install: --repo {a.repo} holds no config/ folder", file=sys.stderr)
        return 2
    if a.repo and a.expect_version is None:
        try:
            import tomllib
            with open(os.path.join(a.repo, "pyproject.toml"), "rb") as fh:
                a.expect_version = tomllib.load(fh)["project"]["version"]
        except (ImportError, OSError, KeyError, ValueError) as err:
            print(f"check_install: cannot read the version from {a.repo}/pyproject.toml ({err}); "
                  "give --expect-version", file=sys.stderr)
            return 2

    tmp = tempfile.mkdtemp(prefix="improc_check_install_")
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONSAFEPATH")}
    env.update(IMPROC_CONFIG_DIR=os.path.join(tmp, "improc_config"), MPLBACKEND="Agg", PYTHONUTF8="1")
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # the clone holding this script
    c = Checker()
    try:
        # 1-2: where the packages come from, and their versions (in a child process started outside any clone)
        probe = ("import json, os, lmproc, emproc, improc\n"
                 "try:\n    import improc.resources as rs; packaged = rs.PACKAGED\n"
                 "except ImportError:\n    packaged = {}          # an installation older than 1.0.1\n"
                 "print(json.dumps(dict(files=[m.__file__ for m in (lmproc, emproc, improc)],"
                 " versions=[m.__version__ for m in (lmproc, emproc, improc)], packaged=packaged)))")
        r = subprocess.run([sys.executable, "-c", probe], cwd=tmp, env=env, capture_output=True, text=True,
                           timeout=300)
        if r.returncode != 0:
            print(f"check_install: the packages cannot be imported by {sys.executable}:\n{r.stderr.strip()}",
                  file=sys.stderr)
            return 2
        info = json.loads(r.stdout.strip().splitlines()[-1])
        from_clone = [f for f in info["files"] if _inside(f, here) or (a.repo and _inside(f, a.repo))]
        c.report(not from_clone, "packages imported from the installation, not from a clone",
                 "; ".join(info["files"]) if from_clone else os.path.dirname(os.path.dirname(info["files"][0])))
        v = info["versions"]
        c.report(len(set(v)) == 1 and (a.expect_version is None or v[0] == a.expect_version),
                 f"versions lmproc, emproc, improc = {', '.join(v)}",
                 f"expected {a.expect_version}" if a.expect_version else "")

        # 3: INSTALL.md "Check the installation"
        for line in CHECK_COMMANDS:
            words = split_command(line.replace("{py}", "\0"))
            words = [sys.executable if w == "\0" else w for w in words]
            if words[0] != sys.executable:
                exe = script_path(words[0])
                if exe is None:
                    c.report(False, line.replace("{py}", "python"), "console script not installed")
                    continue
                words[0] = exe
            r = subprocess.run(words, cwd=tmp, env=env, capture_output=True, text=True, timeout=300)
            tail = (r.stderr or r.stdout).strip().splitlines()[-1:] if r.returncode else []
            c.report(r.returncode == 0, line.replace("{py}", "python"), f"exit {r.returncode}: {' '.join(tail)}"
                     if r.returncode else "")

        # 4-5: the templates come from the installed package and copy unchanged
        r = subprocess.run([sys.executable, "-c",
                            "import json, improc.resources as rs; print(json.dumps({n: [rel, rs.find(rel)] "
                            "for n, (rel, _) in rs.TEMPLATES.items()}))"],
                           cwd=tmp, env=env, capture_output=True, text=True, timeout=120)
        found = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else {}
        c.report(bool(found), "improc.resources lists the templates", r.stderr.strip()[-200:])
        inst_roots = list(info["packaged"].values())
        for name, (rel, path) in found.items():
            ok = path is not None and any(_inside(path, root) for root in inst_roots)
            if not c.report(ok, f"template {name} found in the installed package", str(path)):
                continue
            dest = os.path.join(tmp, "copies", name + os.path.splitext(rel)[1])
            r = subprocess.run([sys.executable, "-m", "improc", "templates", name, "--out", dest], cwd=tmp,
                               env=env, capture_output=True, text=True, timeout=120)
            same = r.returncode == 0 and os.path.isfile(dest) and open(dest, "rb").read() == open(path, "rb").read()
            why = r.stderr.strip()
            if same and a.repo:
                repo_file = os.path.join(a.repo, *rel.split("/"))
                same = os.path.isfile(repo_file) and open(dest, "rb").read() == open(repo_file, "rb").read()
                why = "" if same else f"differs from {repo_file}"
            c.report(same, f"template {name} copied byte-identical" + (" to the release" if a.repo else ""), why)

        # 6: an unfilled LmProc template is refused for its placeholders, before anything starts
        lm = os.path.join(tmp, "copies", "lmproc.yaml")
        exe = script_path("lmproc")
        if os.path.isfile(lm) and exe:
            r = subprocess.run([exe, "--config", lm, "--steps", "catalog"], cwd=tmp, env=env, capture_output=True,
                               text=True, timeout=300)
            ok = r.returncode == 2 and "placeholder" in r.stderr and "found neither" not in r.stderr \
                and "Traceback" not in r.stderr
            c.report(ok, "lmproc refuses the unfilled template for its placeholders (exit 2)",
                     f"exit {r.returncode}: {r.stderr.strip()[-300:]}" if not ok else "")
        else:
            c.report(False, "lmproc refuses the unfilled template for its placeholders (exit 2)",
                     "no copied template or no lmproc script")

        # 7: analysis settings read the installed block
        r = subprocess.run([sys.executable, "-c", "from lmproc import analysis as an; "
                            "print(an.settings({}).get('_block_file'))"], cwd=tmp, env=env, capture_output=True,
                           text=True, timeout=300)
        blk = r.stdout.strip().splitlines()[-1] if r.returncode == 0 and r.stdout.strip() else ""
        c.report(bool(blk) and any(_inside(blk, root) for root in inst_roots),
                 "LmProc analysis settings read the installed parameter block", blk or r.stderr.strip()[-200:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"{c.passed} passed, {c.failed} failed")
    return 0 if c.failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
