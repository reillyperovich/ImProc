#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tools/compare_lock.py -- what differs between an environment and the lock file that records it.

    micromamba list > listing.txt          (or: conda list > listing.txt)
    python tools/compare_lock.py environment-lmproc.lock.txt listing.txt [--ignore coverage] [--notice "<title>"]

Purpose
    The lock files record the environments in which the tests passed. A fresh build from the `.yml` file takes the newest
    dependencies that fit, so it can hold other ones. The workflow "tests" builds the environments on Windows and Linux, and
    this script says there how each differs from its lock file.
Inputs
    A lock file of either kind: name=version=build and, after the line '# pip', name==version (Windows); or the explicit
    kind with one address for each package and the packages of pip in the line 'python -m pip install --no-deps ...' (Linux).
    A listing as `micromamba list` or `conda list` writes it.
Output
    One line per difference: the package, what the lock file has, what the environment has. With --notice, after that, the same
    as one annotation of GitHub Actions, which the page of the pull request shows. GitHub cuts the text of an annotation after
    4096 characters (about 60 differences); the log of the job has the whole list.
Exit codes: 0 also when something differs (a newer dependency is no fault); 2 a file that cannot be read as what it should be.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import re
import sys
from pathlib import Path

PIP = "pip"                                                          # stands in the place of the build


def key(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def read_lock(text: str) -> dict:
    """{name: (version, build)} of a lock file; a package that pip installed has the build "pip"."""
    found = {}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("http"):                                  # <address>/<name>-<version>-<build>.conda#<md5>
            name, version, build = re.sub(r"(\.conda|\.tar\.bz2)(#.*)?$", "", line.rsplit("/", 1)[1]).rsplit("-", 2)
            found[key(name)] = (version, build)
        elif line.startswith("#"):
            if "pip install --no-deps" in line:
                found.update({key(n): (v, PIP) for n, v in re.findall(r"(\S+?)==(\S+)", line)})
        elif "==" in line:
            name, version = line.split("==")
            found[key(name)] = (version, PIP)
        elif line.count("=") == 2:
            name, version, build = line.split("=")
            found[key(name)] = (version, build)
    return found


def read_listing(text: str) -> dict:
    """The same of the output of `micromamba list` or `conda list`."""
    found = {}
    for line in text.splitlines():
        words = line.split()
        if len(words) in (3, 4) and not line.startswith("#") and words[0] != "Name":
            found[key(words[0])] = (words[1], PIP if words[2].startswith("pypi") else words[2])
    return found


def differences(lock: dict, listing: dict, ignore: tuple = ()) -> list:
    """["name: <lock file> -> <environment>"], in the order of the names."""
    def show(entry):
        return " ".join(entry) if entry else "absent"
    return [f"{name}: {show(lock.get(name))} -> {show(listing.get(name))}" for name in sorted(set(lock) | set(listing))
            if lock.get(name) != listing.get(name) and name not in {key(x) for x in ignore}]


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("lock")
    ap.add_argument("listing")
    ap.add_argument("--ignore", nargs="*", default=[], help="packages that are not compared")
    ap.add_argument("--notice", metavar="TITLE", help="write one annotation of GitHub Actions with this title")
    a = ap.parse_args(argv)
    read = []
    for path, reader in ((a.lock, read_lock), (a.listing, read_listing)):
        try:
            packages = reader(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as err:
            print(f"compare_lock: {path}: {err}", file=sys.stderr)
            return 2
        if not packages:
            print(f"compare_lock: {path}: no package found in it", file=sys.stderr)
            return 2
        read.append(packages)
    rows = differences(*read, a.ignore)
    text = f"{len(read[1])} packages, {len(rows)} other than in {Path(a.lock).name}" + "".join("\n" + r for r in rows)
    print(text)
    if a.notice:                                                     # a line break in an annotation is written as %0A
        print(f"::notice title={a.notice}::" + text.replace("%", "%25").replace("\n", "%0A"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
