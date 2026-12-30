# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.tools.crosscheck_lif -- second-decoder check for Leica .lif: Bio-Formats vs liffile.

Purpose
    For every image in every .lif to convert in catalog_series.csv, decode every plane with
    Bio-Formats (the reader the pipeline uses) and with liffile (C. Gohlke; no code in common
    with Bio-Formats, see docs/lmproc/WORKFLOW.md, section 3.2, "What the three readers share")
    and compare SHA-256 per plane. A mismatch would mean the pipeline's source
    decode is itself questionable.

How to run (repository root, conda env lmproc; needs Java and the Bio-Formats jar, see lmproc/bf.py)
    python -m lmproc.tools.crosscheck_lif --catalog <work_dir>/catalog_series.csv --out <work_dir>/reports/lif_crosscheck.csv

Inputs   the catalogue (columns path, ext, action, series, lif_uuid optional) and the .lif files it
         names (opened read-only).
Output   --out CSV: file, path, series, name, match ('uuid' | 'name+occurrence' | 'none'), liffile_path,
         liffile_dims, planes, mismatched, status ('identical' | 'MISMATCH' | 'no liffile match' | 'not compared'
         | 'ERROR'), error (the exception text of an ERROR row: a .lif that could not be opened gives one ERROR
         row per series; the other files are still checked; the reason of a 'not compared' row: a FLIM image,
         or a dimension such as M, the tiles of a tile scan, that one Bio-Formats series does not have; of a
         MISMATCH row: what differs).
Method   the comparison is lmproc.verify.second_decode_lif, which `convert` also runs on every .lif series
         (since after 1.1.0): one plane in memory at a time; the image is found by the UniqueID of the catalogue,
         else by the LAS X path and its occurrence among all series of the file, as the catalogue pairs them
         (before, by the image name among the catalogue's series to convert). A tile scan takes one occurrence
         per tile, so a tile is paired with its tile scan ('not compared', dimension M) and not with a later
         image of the same name (up to 1.2.0: KNOWN_ISSUES 32).
Exit code 0 = every series identical; 1 = any other status, or no .lif series to check (prints NOT VERIFIED);
         2 = wrong command line, --out inside the code repository, or a value of IMPROC_IDENTICAL_BYTES other
         than 1, 0 or empty. --identical-bytes is accepted, as on every command line of the toolkit, and
         changes nothing here (no record is embedded in the CSV).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import hashlib
import os
import sys

import numpy as np
import pandas as pd

from lmproc import verify as V
from lmproc.bf import Source, bf_version, ends_after_ctrl_c, not_the_tested_bioformats, start_jvm
from improc import provenance as _prov


COLUMNS = ["file", "path", "series", "name", "match", "liffile_path", "liffile_dims", "planes", "mismatched",
           "status", "error"]


def check_file(path, g, liffile, rows: list, checked: set) -> None:
    """Compare every catalogue series of one .lif (rows of `g`); one row per series is appended to `rows` and its
    series number to `checked`. The comparison is lmproc.verify.second_decode_lif, the function that `convert`
    runs on every .lif series: the liffile image is found by the LAS X UniqueID of the catalogue, else by the
    LAS X path and occurrence among all series of the file (as the catalogue pairs them; a tile scan takes one
    occurrence per tile). A series whose decoding raises gets status 'ERROR' and the others go on."""
    with liffile.LifFile(path) as lf, Source(path) as src:
        for r in g.itertuples():
            checked.add(r.series)
            s = int(r.series)
            try:
                info = src.series_info(s)
                occurrence, n_named = V.lif_series_occurrence(src, s)
                zct, bf = [], []
                for i in range(info["image_count"]):
                    zct.append(tuple(int(v) for v in src.zct(s, i)))
                    bf.append(hashlib.sha256(np.ascontiguousarray(src.read_plane(s, i)).tobytes()).hexdigest())
                uid = getattr(r, "lif_uuid", None)
                rec = V.second_decode_lif(path, info, zct, bf, uid if isinstance(uid, str) else None,
                                          occurrence, lif=lf, n_series=n_named)
            except Exception as e:                       # this series is not verified; the next one is checked
                rows.append(dict(file=os.path.basename(path), path=path, series=r.series,
                                 status="ERROR", error=f"{type(e).__name__}: {e}"[:300]))
                continue
            if rec["status"] == "identical":
                status, error = "identical", ""
            elif rec["status"] == "MISMATCH":
                status, error = "MISMATCH", rec.get("reason", "")
            elif rec.get("match") == "none":
                status, error = "no liffile match", rec.get("reason", "")
            elif rec.get("exception"):
                status, error = "ERROR", rec["exception"]
            else:                                        # FLIM image, tiles or other dimensions: not compared
                status, error = "not compared", rec.get("reason", "")
            rows.append(dict(file=os.path.basename(path), path=path, series=r.series, name=info["name"],
                             match=rec.get("match", "none"), liffile_path=rec.get("liffile_path"),
                             liffile_dims=rec.get("liffile_dims"), planes=rec.get("planes", 0),
                             mismatched=rec.get("n_mismatched", 0), status=status, error=error))


@ends_after_ctrl_c()
def main(argv=None):
    """Exit code: 0 = every series 'identical'; 1 = at least one series MISMATCH, 'no liffile match' or ERROR, or
    no .lif series to check (NOT VERIFIED); 2 = wrong command line (argparse), --out inside the code repository,
    Java, Bio-Formats or liffile not found, or a value of IMPROC_IDENTICAL_BYTES that is not understood."""
    ap = argparse.ArgumentParser(prog="python -m lmproc.tools.crosscheck_lif",
                                 description="Bio-Formats vs liffile plane digests for every .lif series to convert.")
    ap.add_argument("--catalog", required=True, help="<work_dir>/catalog_series.csv")
    ap.add_argument("--out", required=True, help="output CSV")
    _prov.add_identical_bytes_argument(ap, help=_prov.IDENTICAL_BYTES_NO_EFFECT_HELP)
    a = ap.parse_args(argv)
    _prov.show_every_name()
    try:                                                 # the switch of every command line (docs/PROVENANCE.md)
        _prov.identical_bytes_switch(a.identical_bytes)
    except ValueError as e:
        print(f"crosscheck_lif: {e}", file=sys.stderr)
        return 2
    from lmproc.cli import _inside                       # the test the main command applies to its output folders
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if _inside(a.out, repo):
        print(f"crosscheck_lif: --out ({a.out}) is inside the code repository; choose a file outside it",
              file=sys.stderr)
        return 2
    try:
        cat = pd.read_csv(a.catalog, low_memory=False)
    except (OSError, ValueError) as e:                   # not there, or no table (ParserError and UnicodeDecodeError are ValueErrors)
        print(f"crosscheck_lif: cannot read {a.catalog}: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    lifs = cat[(cat.ext == ".lif") & (cat.action == "convert")] if {"ext", "action"} <= set(cat.columns) \
        else cat.iloc[0:0]
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    if lifs.empty:                                       # nothing checked is not 'all identical'
        pd.DataFrame(columns=COLUMNS).to_csv(a.out, index=False)
        print(f"NOT VERIFIED: no .lif series to convert in {a.catalog}; nothing was checked")
        return 1
    try:
        import liffile
        start_jvm("1g")
        other_release = not_the_tested_bioformats(bf_version())
    except Exception as e:                               # no Java, no Bio-Formats, no liffile: nothing was checked
        print(f"crosscheck_lif: {'' if isinstance(e, FileNotFoundError) else type(e).__name__ + ': '}{e}"[:500], file=sys.stderr)
        return 2
    if other_release:
        print(f"crosscheck_lif: WARNING: {other_release}", file=sys.stderr, flush=True)
    rows = []
    for path, g in lifs.groupby("path"):
        checked = set()
        try:
            check_file(path, g, liffile, rows, checked)
        except Exception as e:                           # file not readable: its series are ERROR rows, go on
            for r in g.itertuples():
                if r.series not in checked:
                    rows.append(dict(file=os.path.basename(path), path=path, series=r.series,
                                     status="ERROR", error=f"{type(e).__name__}: {e}"[:300]))
    df = pd.DataFrame(rows)
    df.to_csv(a.out, index=False)
    print(df.to_string())
    n_bad = int((df.status != "identical").sum())
    if n_bad:
        print(f"SEE MISMATCHES: {n_bad} of {len(df)} series not identical (MISMATCH, no liffile match or ERROR); "
              f"see {a.out}")
        return 1
    print("ALL IDENTICAL")
    return 0


if __name__ == "__main__":
    sys.exit(main())
