# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.qc.duplicates -- find pixel-identical images (dup-hash) and apply the decisions on them (dup-apply).

Purpose
    The same acquisition can sit in two vendor project files (a project saved under a second name keeps the
    earlier series) or twice in one file (a copied series). Counted twice, such an image inflates n; when the
    two copies carry different labels, one image is both a reference and a treated image.
    dup-hash  SHA-1 of the full pixel array of every OME-TIFF of table 01; images with the same hash, shape and
              dtype form a duplicate set.
    dup-apply marks every member of a set whose decision starts with "duplicate" as a non-independent copy of
              keep_item and removes it from every reference list of table 04. The decisions themselves
              (duplicates/duplicate_sets.csv: item_id, keep_item, action, basis) are written by the study
              after dup-hash; this step only applies them.
Inputs
    dup-hash   <qc>/01_sheet_catalogue_reconciliation.csv (item_id, ome_tiff_relpath); OME-TIFFs under --root
    dup-apply  <qc>/duplicates/duplicate_sets.csv; <qc>/04_control_assignment.csv
Outputs
    dup-hash   <qc>/duplicates/pixel_hashes.csv        item_id, pixel_sha1, shape_dtype, status (one row per item)
               <qc>/duplicates/duplicate_sets_raw.csv  one row per member of a set with more than one item
    dup-apply  <qc>/04_control_assignment.csv rewritten. The first run keeps the untouched table as
               04_control_assignment_v1_before_duplicate_resolution.csv and every run starts again from that copy,
               so the step can be repeated.
Rule (dup-apply)
    A member with action starting "duplicate" becomes a copy of keep_item: parent_item = keep_item, unit_role =
    "duplicate acquisition of <keep_item> (identical pixels): inherits parent flag, excluded from averages"; it is
    removed from every control_items list (n_control recomputed). When the action also says "relabelled", the copy
    takes the treatment, reference class, expected-channel and control columns of keep_item (one image cannot be a
    control and a treated image at once). Afterwards re-run intensity-flags, intensity-report and consolidate.
Exit code
    dup-hash   1 when an item of table 01 names an OME-TIFF (ome_tiff_relpath not empty) that is missing or cannot be
               read: such an item has no hash and is therefore absent from duplicate detection; the items are listed.
               Items with an empty ome_tiff_relpath (not converted) keep the status 'missing' and are not a failure.
    dup-apply  1, and no file is changed, when the kept copy of table 04 has fewer rows than table 04, its last row is not
               complete or it was changed after a run manifest listed it, and when table 04 was changed since and this would be
               lost (known issues 77 and 84).
    both       2 when --qc lies inside the code repository (both steps write into it).
    Item ids are read as text (lmproc.qc.schema.ID_DTYPES), so 001 stays 001 and matches 001 inside control_items.
Parameters
    --qc DIR (both), --root DIR (dup-hash: base of ome_tiff_relpath), --threads N (dup-hash, default 8)
How to run
    python -m lmproc.qc dup-hash  --qc <qc folder> --root <processed root> [--threads 8]
    python -m lmproc.qc dup-apply --qc <qc folder>
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import concurrent.futures as cf
import csv
import filecmp
import hashlib
import io
import os
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from improc import provenance as _prov

RELABEL_COLS = ["treatment", "reference_class", "treatment_rule", "expected_colour", "expected_channels", "expected_channel_names",
                "expected_band_nm", "band_check", "secondary_channels", "channel_map_status", "control_tier", "n_control", "control_items"]


def main_hash(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m lmproc.qc dup-hash", description="SHA-1 of the pixel array of every OME-TIFF; duplicate sets.")
    ap.add_argument("--qc", required=True, help="QC folder (reads table 01, writes duplicates/)")
    ap.add_argument("--root", required=True, help="folder that ome_tiff_relpath of table 01 is relative to")
    ap.add_argument("--threads", type=int, default=8)
    a = ap.parse_args(argv)
    import tifffile
    from lmproc.qc.guards import refuse_inside_repository
    from lmproc.qc.schema import ID_DTYPES                       # item ids are text
    refuse_inside_repository({"--qc (output <qc>/duplicates)": a.qc})
    qc = a.qc; out = os.path.join(qc, "duplicates"); os.makedirs(out, exist_ok=True)
    rec = pd.read_csv(os.path.join(qc, "01_sheet_catalogue_reconciliation.csv"), low_memory=False, dtype=ID_DTYPES)

    def h(row):
        i, rel = row
        try:
            p = os.path.join(a.root, rel) if isinstance(rel, str) else ""
            if not p or not os.path.exists(p):
                return i, None, None, "missing"
            x = tifffile.imread(p)
            return i, hashlib.sha1(np.ascontiguousarray(x).tobytes()).hexdigest(), str(x.shape) + str(x.dtype), "ok"
        except Exception as e:
            return i, None, None, repr(e)[:80]
    with cf.ThreadPoolExecutor(a.threads) as ex:
        res = list(ex.map(h, zip(rec["item_id"], rec["ome_tiff_relpath"])))
    hh = pd.DataFrame(res, columns=["item_id", "pixel_sha1", "shape_dtype", "status"])
    hh.to_csv(os.path.join(out, "pixel_hashes.csv"), index=False)
    ok = hh[hh.status == "ok"].merge(rec[["item_id", "ome_tiff_relpath"]], on="item_id")
    ok["dup_n"] = ok.groupby(["pixel_sha1", "shape_dtype"]).item_id.transform("size")
    d = ok[ok.dup_n > 1].copy()
    d["dup_set"] = d.groupby(["pixel_sha1", "shape_dtype"]).ngroup() + 1
    d["same_output_file"] = d.groupby("dup_set").ome_tiff_relpath.transform("nunique").eq(1)   # catalogue rows that point at one file
    d.sort_values(["dup_set", "item_id"]).to_csv(os.path.join(out, "duplicate_sets_raw.csv"), index=False)
    print(hh.status.value_counts().to_dict(), "| duplicate sets:", d.dup_set.nunique(), "| items in sets:", len(d))
    # an item that names an OME-TIFF but has no hash (file missing or unreadable) is absent from duplicate detection
    named = [isinstance(r, str) and bool(r.strip()) for r in rec["ome_tiff_relpath"]]      # same order as hh
    bad = hh[(hh.status != "ok").to_numpy() & np.array(named, dtype=bool)]
    if len(bad):
        print(f"FAILED: {len(bad)} item(s) with an OME-TIFF in table 01 could not be hashed and are absent from "
              "duplicate detection (pixel_hashes.csv): "
              + "; ".join(f"{i}: {s}" for i, s in zip(bad.item_id, bad.status)), file=sys.stderr)
        return 1
    return 0


def rows_of(path) -> tuple:
    """(number of rows below the header, whether the last one is complete) of a CSV file that can be cut anywhere. A last row with
    fewer cells than the header is complete when a line end follows it, outside quotation marks: a spreadsheet program can leave
    out the empty cells at the end of a row. No such file is there: (0, True)."""
    if not os.path.exists(path):
        return 0, True
    csv.field_size_limit(2**31 - 1)                   # a list of reference items can be long
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        text = fh.read()
    rows = [r for r in csv.reader(io.StringIO(text + "#", newline="")) if r]
    ended = rows[-1] == ["#"]                         # the mark is a row of its own only behind a line end outside quotation marks
    rows = [len(r) for r in (rows[:-1] if ended else rows)]
    return max(len(rows) - 1, 0), bool(rows) and (rows[-1] >= rows[0] or ended)


def cut_in_last_cell(copy, table) -> bool:
    """Whether the copy is the beginning of the table and lacks more than the last line end. A copy that was cut inside its last
    cell has as many rows and columns as the whole one."""
    if not os.path.exists(table):
        return False
    with open(copy, "rb") as a, open(table, "rb") as b:
        first, whole = a.read(), b.read()
    return whole.startswith(first) and bool(whole[len(first):].strip(b"\r\n"))


class _WouldBeLost(Exception):
    """Table 04 holds something that the table which is made now does not have."""


def main_apply(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m lmproc.qc dup-apply", description="Apply duplicate decisions to table 04.")
    ap.add_argument("--qc", required=True)
    a = ap.parse_args(argv)
    from lmproc.qc.guards import refuse_inside_repository
    from lmproc.qc.schema import ID_DTYPES                       # item ids are text: 001 stays 001 and matches lists
    refuse_inside_repository({"--qc (table 04 is rewritten)": a.qc})
    p = os.path.join(a.qc, "04_control_assignment.csv"); bak = os.path.join(a.qc, "04_control_assignment_v1_before_duplicate_resolution.csv")

    def stopped(why) -> int:
        print(f"dup-apply: STOPPED, no file was changed: {why}", file=sys.stderr)
        return 1
    if _prov.changed_since_listed([bak], a.qc):                  # what was changed in it would go into table 04
        return stopped(f"{os.path.basename(bak)}, from which table 04 is made, is not as the last run manifest lists it: it was "
                       "changed or damaged. If table 04 is right, move the copy to another folder and run dup-apply again. If you "
                       f"changed the copy yourself, move it to {os.path.basename(p)} and run dup-apply again.")
    if not os.path.exists(bak):
        if not rows_of(p)[1]:
            return stopped(f"the last row of {os.path.basename(p)} has fewer cells than its first line has names, and no line end "
                           "follows it. The table was cut short, or empty cells were left out: add what is missing, or only a line "
                           "end when nothing is, and run dup-apply again.")
        with _prov.written_whole(bak, []) as tmp:
            shutil.copyfile(p, tmp)
    # table 04 is made from the copy: from one that lacks rows (up to 1.3.1 a step that was stopped could leave it cut short, or
    # table 04 was made again since) those rows of table 04 would be lost. A table 04 that is itself cut short has fewer rows.
    rows, whole = rows_of(bak); n = rows_of(p)[0]
    whole = whole and not cut_in_last_cell(bak, p)
    if rows < n or not whole:
        return stopped(f"{os.path.basename(bak)} has {rows} rows" + ("" if whole else ", the last one not complete,")
                       + f" and table 04 has {n}. The copy was cut short when an earlier run was stopped, or table 04 was made "
                       "again since. If table 04 is complete, move the copy to another folder and run dup-apply again.")
    _prov.note_kept(bak)
    ca = pd.read_csv(bak, low_memory=False, dtype=ID_DTYPES)
    ds = pd.read_csv(os.path.join(a.qc, "duplicates", "duplicate_sets.csv"), dtype=ID_DTYPES)
    dup = ds[ds.action.astype(str).str.startswith("duplicate")]; drop = set(dup.item_id); ca = ca.set_index("item_id", drop=False)
    for c in ("parent_item", "unit_role", "treatment_source"):            # text columns may load as float when empty
        if c in ca.columns:
            ca[c] = ca[c].astype(object)
    for _, r in dup.iterrows():
        i, k = r.item_id, r.keep_item
        if "relabelled" in r.action:
            for c in RELABEL_COLS:
                if c in ca.columns:
                    ca.loc[i, c] = ca.loc[k, c]
            ca.loc[i, "treatment_source"] = f"duplicate resolution: identical pixels and timestamp to {k}; label taken from {k} ({r.action}). Basis: {r.basis}"
        ca.loc[i, "parent_item"] = k
        ca.loc[i, "unit_role"] = f"duplicate acquisition of {k} (identical pixels): inherits parent flag, excluded from averages"

    def strip(s):
        if not isinstance(s, str):
            return s
        keep = [x for x in s.split(";") if x and x not in drop]
        return ";".join(keep) if keep else float("nan")
    before = ca.control_items.copy(); ca["control_items"] = ca.control_items.map(strip)
    changed = (before.fillna("") != ca.control_items.fillna(""))
    if changed.any():
        ca.loc[changed, "n_control"] = [len(s.split(";")) if isinstance(s, str) else 0 for s in ca.loc[changed, "control_items"]]
    edited = bool(_prov.changed_since_listed([p], a.qc)) and not filecmp.cmp(bak, p, shallow=False)
    try:
        with _prov.written_whole(p, []) as tmp:
            ca.reset_index(drop=True).to_csv(tmp, index=False)
            if edited and not Path(tmp).read_bytes().startswith(Path(p).read_bytes()):         # one that was only cut short is
                raise _WouldBeLost                                                             # made again
    except _WouldBeLost:
        return stopped(f"{os.path.basename(p)} is not as the last run manifest lists it. It is made from "
                       f"{os.path.basename(bak)}, and what was changed in it would be lost. If table 04 is right (you made it again "
                       "or changed it), move the copy to another folder. If it was damaged, move table 04 to another folder. Then "
                       "run dup-apply again.")
    print("duplicates made non-independent:", sorted(drop), "| control lists shortened:", int(changed.sum()), "| rows:", len(ca))
    return 0
