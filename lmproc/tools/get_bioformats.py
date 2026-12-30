# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.tools.get_bioformats -- fetch the release of Bio-Formats that this version of ImProc was tested with.

Purpose
    LmProc reads vendor files with Bio-Formats, a Java library in one file, bioformats_package.jar. Up to ImProc 1.4.2 the
    conda package `bftools` brought it. The conda channels hold no release after 8.1.1, so this command fetches the file that
    the Open Microscopy Environment publishes, checks it, and puts it where LmProc looks first. It works in the same way on
    Windows, Linux and macOS, in a conda environment and in a Python virtual environment.
    The release, its address, its size and its SHA-256 are fixed in lmproc/bf.py (BIOFORMATS): the same version of ImProc
    always gets the same file. A file that differs in one byte is not installed.

How to run (once for each environment, with the Python of that environment)
    python -m lmproc.tools.get_bioformats                      fetch, check and install (about 50 MB)
    python -m lmproc.tools.get_bioformats --check              only say which file a run would use, and whether it is the
                                                               tested one; nothing is fetched or written
    python -m lmproc.tools.get_bioformats --from-file <jar>    for a computer without the internet: check and install a copy
                                                               that was downloaded elsewhere (from the address that
                                                               --check prints)
    python -m lmproc.tools.get_bioformats --to <folder>        put it into another folder, for an environment that cannot be
                                                               written to; the command prints how to set LMPROC_BF_JAR

Outputs
    <environment>/share/bioformats-<version>/bioformats_package.jar, or <folder>/bioformats_package.jar with --to. The file
    is written under another name in that folder, checked, and only then given its name, so a download that stops leaves no
    jar behind. When the tested file is there already, nothing is fetched. Nothing else is changed: a jar of `bftools` in the
    same environment stays, and is not used any more.

Network
    One request to github.com (which hands over to its file server); no data about you or your files are sent. A proxy is taken
    from the environment (HTTPS_PROXY), and a certificate file from SSL_CERT_FILE.

Licence
    ImProc does not contain Bio-Formats. bioformats_package.jar is published by the Open Microscopy Environment under the GNU
    General Public License, version 2 or later (THIRD_PARTY_NOTICES.md, section 1a).

Exit code
    0  the tested file is installed (with --check: a run would use the tested file)
    1  it is not: the download or the check failed, or it cannot be written (with --check: a run would use another file, or
       none)
    2  wrong command line

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import http.client
import os
import sys
import time
import urllib.error
import urllib.request
import zipfile

from improc import provenance as _prov

from ..bf import BIOFORMATS, bioformats_jar_target, find_bioformats_jar, jar_sha256

JAR_NAME = "bioformats_package.jar"
PART = 2 ** 20                # bytes read at a time
TRIES = 4                     # of the download; the waits between them are 2, 4 and 8 seconds
TIMEOUT = 60                  # seconds without an answer or without data


def say(text: str) -> None:
    print(f"get_bioformats: {text}", flush=True)


def jar_version(path: str) -> str:
    """The release that a jar states in its manifest (Implementation-Version), or "unknown". No Java is started."""
    try:
        with zipfile.ZipFile(path) as z:
            for line in z.read("META-INF/MANIFEST.MF").decode("utf-8", "replace").splitlines():
                key, _, value = line.partition(":")
                if key.strip() == "Implementation-Version":
                    return value.strip() or "unknown"
    except (OSError, KeyError, zipfile.BadZipFile):
        pass
    return "unknown"


def is_tested(path: str) -> bool:
    """True when `path` is the file of BIOFORMATS: the size first, then the SHA-256."""
    try:
        return os.path.getsize(path) == BIOFORMATS["bytes"] and jar_sha256(path) == BIOFORMATS["sha256"]
    except OSError:
        return False


def copy_checked(source, out, progress=None) -> str:
    """Copy the stream `source` into the open file `out`; "" when what came is the tested file, else what differs. More
    bytes than expected are not read: a wrong address cannot fill the disk."""
    h, n = hashlib.sha256(), 0
    while part := source.read(PART):
        n += len(part)
        if n > BIOFORMATS["bytes"]:
            return f"it is larger than {BIOFORMATS['bytes']:,} bytes"
        h.update(part)
        try:
            out.write(part)
            out.flush()
        except OSError as err:                         # a full disk: named, so that install() does not take it for the network
            err.filename = err.filename or getattr(out, "name", None) or "the new file"
            raise
        if progress:
            progress(n)
    if n != BIOFORMATS["bytes"]:
        return f"it has {n:,} bytes, not {BIOFORMATS['bytes']:,}"
    if h.hexdigest() != BIOFORMATS["sha256"]:
        return f"its SHA-256 is {h.hexdigest()}, not {BIOFORMATS['sha256']}"
    return ""


def progress_line():
    """A function that prints one line for each fifth of the file."""
    shown = [0]

    def show(n):
        fifth = 5 * n // BIOFORMATS["bytes"]
        if fifth > shown[0]:
            shown[0] = fifth
            say(f"  {n / 1e6:.0f} of {BIOFORMATS['bytes'] / 1e6:.0f} MB")
    return show


def open_url(url: str):
    """The answer of the server, a stream (a function so that tests can put a stand-in in its place)."""
    request = urllib.request.Request(url, headers={"User-Agent": "python-urllib"})
    return urllib.request.urlopen(request, timeout=TIMEOUT)


def install(target: str, from_file: str | None = None) -> str:
    """Put the tested file at `target`, from its address or from `from_file`. Returns "" or why it was not installed. The
    file gets its name only after the check (os.replace), so `target` is the tested file, the file that was there before, or
    not there."""
    folder = os.path.dirname(target)
    part = os.path.join(folder, f".{JAR_NAME}.{os.getpid()}.part")
    try:
        if from_file:
            try:
                open(from_file, "rb").close()
            except OSError as err:
                return f"cannot read {from_file}: {type(err).__name__}: {err}"
        os.makedirs(folder, exist_ok=True)
        if from_file:
            with open(from_file, "rb") as src, open(part, "wb") as out:
                wrong = copy_checked(src, out)
            if wrong:
                return f"{from_file} is not the file of Bio-Formats {BIOFORMATS['version']}: {wrong}"
        else:
            why = ""
            for attempt in range(TRIES):
                if attempt:
                    say(f"  {why}; trying again")
                    time.sleep(2 ** attempt)
                try:
                    with open_url(BIOFORMATS["url"]) as src, open(part, "wb") as out:
                        why = copy_checked(src, out, progress_line())
                except urllib.error.HTTPError as err:
                    why = f"the server answers {err.code} {err.reason}"
                    err.close()
                    if err.code in (401, 403, 404, 407, 410):          # asking again does not change these
                        break
                except (urllib.error.URLError, http.client.HTTPException, OSError) as err:
                    if isinstance(err, OSError) and err.filename:       # the disk, not the network
                        raise
                    why = f"{type(err).__name__}: {str(getattr(err, 'reason', None) or err).strip()}"
                if not why:
                    break
            if why:
                return (f"the download failed: {why}. Fetch {BIOFORMATS['url']} with a browser, also on another computer, and "
                        "run this command with --from-file <that file>")
        os.replace(part, target)
    except OSError as err:
        return (f"cannot write {target}: {type(err).__name__}: {err}. When a run is active, wait for its end; when the "
                "disk is full, free some space; when the environment cannot be written to, use --to <folder>")
    finally:
        with contextlib.suppress(OSError):
            os.remove(part)
    return "" if is_tested(target) else f"{target} was written, but reads back differently: is the disk full or damaged?"


def check() -> int:
    """--check: which file a run would use now."""
    say(f"tested release: Bio-Formats {BIOFORMATS['version']}, {BIOFORMATS['bytes']:,} bytes, SHA-256 {BIOFORMATS['sha256']}")
    say(f"its address:    {BIOFORMATS['url']}")
    try:
        jar = find_bioformats_jar()
    except FileNotFoundError as err:
        say(f"a run finds no Bio-Formats: {err}")
        return 1
    by = "LMPROC_BF_JAR" if os.environ.get("LMPROC_BF_JAR") else "the environment"
    if is_tested(jar):
        say(f"OK: a run uses {jar} (named by {by}), the tested file")
        return 0
    say(f"NOT THE TESTED FILE: a run uses {jar} (named by {by}), Bio-Formats {jar_version(jar)}, SHA-256 {jar_sha256(jar)}")
    return 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m lmproc.tools.get_bioformats",
        description=f"Fetch Bio-Formats {BIOFORMATS['version']}, the release that this version of ImProc was tested with, "
                    "check it, and put it into the environment that runs this Python.")
    how = ap.add_mutually_exclusive_group()
    how.add_argument("--check", action="store_true", help="only say which file a run would use; nothing is fetched or written")
    how.add_argument("--from-file", metavar="JAR", help="install this copy of the file instead of fetching it")
    ap.add_argument("--to", metavar="FOLDER", help="put the file into this folder instead of the environment")
    _prov.add_identical_bytes_argument(ap, help=_prov.IDENTICAL_BYTES_NO_EFFECT_HELP)
    a = ap.parse_args(argv)
    _prov.show_every_name()
    try:                                                 # the switch of every command line (docs/PROVENANCE.md)
        _prov.identical_bytes_switch(a.identical_bytes)
    except ValueError as err:
        print(f"get_bioformats: {err}", file=sys.stderr)
        return 2
    if a.check:
        if a.to:
            ap.error("--to is not used with --check")
        return check()
    if a.to:                                             # as every other output folder (known issue 449)
        from ..qc.config import ConfigError
        from ..qc.guards import refuse_inside_repository
        try:
            refuse_inside_repository({"--to": a.to})
        except ConfigError as err:
            print(f"get_bioformats: {err}", file=sys.stderr)
            return 2
    target = os.path.join(os.path.abspath(a.to), JAR_NAME) if a.to else bioformats_jar_target()
    if is_tested(target):
        say(f"OK: {target} is there already, the tested file (Bio-Formats {BIOFORMATS['version']})")
    else:
        say(f"Bio-Formats {BIOFORMATS['version']} from " + (a.from_file or BIOFORMATS["url"]))
        wrong = install(target, a.from_file)
        if wrong:
            say(f"FAILED: {wrong}")
            return 1
        say(f"OK: {target} (Bio-Formats {BIOFORMATS['version']}, SHA-256 {BIOFORMATS['sha256']})")
    named = os.environ.get("LMPROC_BF_JAR")
    same = bool(named) and os.path.normcase(os.path.abspath(named)) == os.path.normcase(target)
    if a.to and not same:
        say(f'to use it, set LMPROC_BF_JAR. Windows PowerShell: $env:LMPROC_BF_JAR = "{target}"; Linux and macOS: '
            f"export LMPROC_BF_JAR='{target}'")
    elif named and not same:
        say(f"note: LMPROC_BF_JAR is set to {named} and wins: a run uses that file until the variable is removed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
