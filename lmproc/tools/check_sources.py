# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.tools.check_sources -- are the source files of a folder complete? (no conversion, no Java)

Purpose
    The check that `convert` makes of every source file before it opens it (lmproc/complete.py), for whole folders and
    without converting anything: to look through an archive, or through a copy before the original is deleted.

How to run (repository root, conda env lmproc)
    python -m lmproc.tools.check_sources <folder or file> [...] [--out <table>.csv] [--counts]

Inputs   the vendor files below the folders (the formats of `catalog`: .vsi, .lif, .oif, .oib, .oir, .czi, .nd2, .lsm,
         .ims), opened read-only. Of each a few small parts are read, so a large file takes no longer than a small one.
Output   one line per file that is incomplete, could not be read, ends in a long run of zeros or was never closed, and per
         .vsi with stack folders that hold no .ets file; then, per format, the number of files with each outcome.
         --counts prints the numbers only, without a path.
         --out CSV, one row per file: path, ext, bytes, outcome ('complete' | 'ends in zeros' | 'not closed' |
         'incomplete' | 'not checked' | 'ERROR'), reason, missing_bytes, zero_bytes_at_end, warning, file (the .ets
         file of a .vsi or the .tif file of an .oif that the row is about; reason and warning begin with its name).
         An earlier table of that name is moved to _superseded/. The name must end in .csv, so that it can never be
         that of a source file.
Limits   those of lmproc/complete.py: it finds files that were cut short, not every damage. Only a checksum of the
         original shows that a copy is whole.
Exit code 0 = no file is incomplete and all could be read; 1 = at least one is, or could not be read, or a link to a folder was not followed, or no vendor file
         was found (NOT CHECKED; a file that is named and is not of these formats is listed and does not count); 2 = wrong command line, a path that is not there, --out inside the code repository,
         in a folder with the files to check (since 1.4.1) or without the ending .csv, or a value of IMPROC_IDENTICAL_BYTES other than 1, 0 or empty. --identical-bytes is
         accepted, as on every command line of the toolkit, and changes nothing here.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import collections
import csv
import os
import sys

from improc import provenance as _prov
from lmproc import complete
from lmproc.jobs import check_source

ERROR = "ERROR"
COLUMNS = ["path", "ext", "bytes", "outcome", "reason", "missing_bytes", "zero_bytes_at_end", "warning", "file"]


def vendor_files(paths: list, unread: list, links: list) -> list:
    """The vendor files named by `paths` or below them, sorted; a folder that cannot be listed goes to `unread`. `links` gets (path, reason) of
    each link that is not followed, or that leads to nothing, unless its target is looked at anyway (known issue 368)."""
    from lmproc.catalog import TIF_EXT, VENDOR_EXT, is_companion, link_target
    from lmproc.dedupe import is_under
    found = set()
    for p in paths:
        if os.path.isfile(p):
            found.add(os.path.abspath(p))
            continue
        for d, below, names in os.walk(p, onerror=unread.append):
            for n in below:
                target = link_target(os.path.join(d, n))
                if target and not is_companion(n, names) and not any(is_under(target, os.path.realpath(x)) for x in paths):
                    links.append((os.path.join(d, n), f"a link to {target}, which is not followed: name that folder too"))
            for n in names:
                f = os.path.join(d, n)
                if os.path.islink(f) and not os.path.exists(f) and not n.startswith(".") and os.path.splitext(n)[1].lower() not in VENDOR_EXT | TIF_EXT:
                    links.append((f, f"a link to {os.readlink(f)}, which is not there (a drive that is not connected?)"))
            found.update(os.path.abspath(os.path.join(d, n)) for n in names
                         if os.path.splitext(n)[1].lower() in VENDOR_EXT)
    return sorted(found)


def row(path: str) -> dict:
    """One row of the table: complete.check(path), or ERROR when the file cannot be read."""
    try:
        size = os.path.getsize(path)
        r = check_source(path)
        if r["reason"].startswith("the file could not be read"):
            r["outcome"] = ERROR
    except OSError as e:
        size, r = None, {"outcome": ERROR, "reason": str(e)[:300]}
    return dict(r, path=path, ext=os.path.splitext(path)[1].lower(), bytes=size)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m lmproc.tools.check_sources",
                                 description="Look for source files that were cut short (no conversion, no Java).")
    ap.add_argument("paths", nargs="+", metavar="FOLDER", help="folders (with their subfolders) or files")
    ap.add_argument("--out", help="table of every file, a name that ends in .csv, outside the repository and "
                                      "outside the folders to check")
    ap.add_argument("--counts", action="store_true", help="print the numbers only, no path")
    _prov.add_identical_bytes_argument(ap, help=_prov.IDENTICAL_BYTES_NO_EFFECT_HELP)
    a = ap.parse_args(argv)
    _prov.show_every_name()
    try:                                                 # the switch of every command line (docs/PROVENANCE.md)
        _prov.identical_bytes_switch(a.identical_bytes)
    except ValueError as e:
        print(f"check_sources: {e}", file=sys.stderr)
        return 2
    from lmproc.cli import _inside                       # the test the main command applies to its output folders
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    gone = [p for p in a.paths if not os.path.exists(p)]
    if gone or (a.out and _inside(a.out, repo)):
        print(f"check_sources: not found: {', '.join(gone)}" if gone else
              f"check_sources: --out ({a.out}) is inside the code repository; choose a place outside it", file=sys.stderr)
        return 2
    if a.out and (os.path.isdir(a.out) or not a.out.lower().endswith(".csv")):
        # an existing file of this name is moved aside: it must never be a source file
        print(f"check_sources: --out ({a.out}) must be the name of a file that ends in .csv", file=sys.stderr)
        return 2
    folders = [p if os.path.isdir(p) else os.path.dirname(os.path.abspath(p)) for p in a.paths]
    if a.out and any(_inside(a.out, f) for f in folders):          # nothing is written beside source files (since 1.4.1)
        print(f"check_sources: --out ({a.out}) lies in a folder with the files to check, and nothing is ever written there; choose "
              "another folder", file=sys.stderr)
        return 2
    from lmproc.catalog import VENDOR_EXT
    known = {*VENDOR_EXT, *complete.CHECKS}              # an .ets file that was named is checked by itself
    unread, links, rows = [], [], []
    for p in vendor_files(a.paths, unread, links):
        r = row(p)
        rows.append(r)
        if not a.counts and (r["outcome"] in (complete.INCOMPLETE, ERROR) or r.get("warning")):
            word = {complete.INCOMPLETE: "INCOMPLETE", ERROR: ERROR}.get(r["outcome"], "WARNING")
            print(f"{word} {p}: {r['reason'] if word != 'WARNING' else r['warning']}")
        elif not a.counts and (r["reason"].startswith("none of its")         # a .vsi without any .ets file
                               or r["ext"] not in known):                    # a file that was named
            print(f"NOT CHECKED {p}: {r['reason']}")
    for e in unread:
        print("ERROR a folder could not be listed" + ("" if a.counts else f": {e}"))
    for p, why in links:
        print("NOT CHECKED" + (": a link that is not followed or leads to nothing" if a.counts else f" {p}: {why}"))
    if a.out:
        from lmproc.convert import move_aside            # an earlier table is moved aside, never overwritten
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        move_aside(a.out)
        with open(a.out, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, COLUMNS, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
    by = collections.defaultdict(collections.Counter)
    for r in rows:
        by[r["ext"]][r["outcome"]] += 1
    for ext in sorted(by):
        print(f"{ext}: {sum(1 for r in rows if r['ext'] == ext)} files: "
              + ", ".join(f"{n} {k}" for k, n in sorted(by[ext].items()) if n))
    bad = sum(1 for r in rows if r["outcome"] in (complete.INCOMPLETE, ERROR))
    none = not any(r["ext"] in known for r in rows)
    if none:
        print("check_sources: NOT CHECKED: no vendor file found")
    else:
        print(f"check_sources: {len(rows)} files, {bad} incomplete or not readable")
    return 1 if bad or unread or links or none else 0


if __name__ == "__main__":
    sys.exit(main())
