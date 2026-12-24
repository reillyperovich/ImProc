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
               so the step can be repeated, also with other decisions. What was changed in table 04 since is not in the
               copy: the step stops then and says what to do.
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
    dup-apply  1, and no file is changed, when the kept copy of table 04 was cut short or changed (known issues 77 and 79),
               when table 04 has something that is in neither the copy nor the table that is made from it (84), and when a
               decision takes its labels from an item that is not in table 04.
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
import hashlib
import io
import os
import re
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
    out the empty cells at the end of a row."""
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


ROLE = "duplicate acquisition of {k} (identical pixels): inherits parent flag, excluded from averages"
SOURCE = "duplicate resolution: identical pixels and timestamp to {k}; label taken from {k} ({action}). Basis: {basis}"
_ROLE = re.compile(re.escape(ROLE).replace(re.escape("{k}"), "(.+)"))
_SOURCE = re.compile(re.escape(SOURCE).replace(re.escape("{k}"), "(.+?)", 1).replace(re.escape("{k}"), r"\1")
                     .replace(re.escape("{action}"), "(.*)").replace(re.escape("{basis}"), "(.*)"), re.DOTALL)


def resolved(ca: pd.DataFrame, ds: pd.DataFrame) -> tuple:
    """(table 04 with the decisions `ds` applied, the items that they mark, how many reference lists became shorter). ca: table 04
    before them. A decision on an item that is not in it marks nothing."""
    dup = ds[ds.action.astype(str).str.startswith("duplicate")]
    drop = set(dup.item_id)
    ca = ca.set_index("item_id", drop=False)
    for c in ("parent_item", "unit_role", "treatment_source"):            # text columns may load as float when empty
        if c in ca.columns:
            ca[c] = ca[c].astype(object)
    marked = [i for i in dup.item_id if i in ca.index]
    for _, r in dup[dup.item_id.isin(marked)].iterrows():
        i, k = r.item_id, r.keep_item
        if "relabelled" in r.action:
            for c in RELABEL_COLS:
                if c in ca.columns:
                    ca.loc[i, c] = ca.loc[k, c]
            ca.loc[i, "treatment_source"] = SOURCE.format(k=k, action=r.action, basis=r.basis)
        ca.loc[i, "parent_item"] = k
        ca.loc[i, "unit_role"] = ROLE.format(k=k)

    def strip(s):
        if not isinstance(s, str):
            return s
        keep = [x for x in s.split(";") if x and x not in drop]
        return ";".join(keep) if keep else float("nan")
    before = ca.control_items.copy(); ca["control_items"] = ca.control_items.map(strip)
    changed = (before.fillna("") != ca.control_items.fillna(""))
    if changed.any():
        ca.loc[changed, "n_control"] = [len(s.split(";")) if isinstance(s, str) else 0 for s in ca.loc[changed, "control_items"]]
    return ca.reset_index(drop=True), marked, int(changed.sum())


def cells(source) -> pd.DataFrame:
    """Table 04 (a path, or a table as `resolved` gives it), every cell as text and a missing one as "". Without the rows that
    dup-apply added up to 1.3.1 for a decision on an item that is not in table 04: they have no item_id."""
    source = io.StringIO(source.to_csv(index=False)) if isinstance(source, pd.DataFrame) else source
    t = pd.read_csv(source, dtype=str).fillna("").replace({"TRUE": "True", "FALSE": "False"})        # as Excel saves them
    if "unit_role" in t and "item_id" in t:
        t = t[(t.item_id != "") | ~t.unit_role.str.fullmatch(_ROLE.pattern)]
    return t.reset_index(drop=True)


def decisions_in(t: pd.DataFrame) -> pd.DataFrame:
    """The decisions that an earlier dup-apply has noted in the rows of table 04 (cells)."""
    out = []
    for r in t.to_dict("records") if "unit_role" in t else ():
        role, source = _ROLE.fullmatch(r["unit_role"]), _SOURCE.fullmatch(r.get("treatment_source", ""))
        if role:
            new_label = source and source[1] == role[1]
            out.append(dict(item_id=r["item_id"], keep_item=role[1], action=source[2] if new_label else "duplicate",
                            basis=source[3] if new_label else ""))
    return pd.DataFrame(out, columns=["item_id", "keep_item", "action", "basis"])


def in_each_order(noted: pd.DataFrame, listed) -> list:
    """The noted decisions as they can have been applied: in the order of the items `listed`, and with the kept item of each before
    or after it. The order matters when a kept item takes its own label from a third one."""
    keep = dict(zip(noted.item_id, noted.keep_item))

    def depth(i):
        n = 0
        while i in keep and n <= len(keep):
            i, n = keep[i], n + 1
        return n
    place = {i: n for n, i in enumerate(listed)}
    first = noted.assign(n=[depth(i) for i in noted.item_id]).sort_values("n", kind="stable").drop(columns="n")
    return [noted.assign(n=[place.get(i, len(place)) for i in noted.item_id]).sort_values("n", kind="stable"), first, first.iloc[::-1]]


def differences(a: pd.DataFrame, b: pd.DataFrame) -> list:
    """What differs between two tables (cells), in words; []: nothing. Numbers are compared as numbers, but for ids: a
    spreadsheet program saves 0.0 as 0."""
    from lmproc.qc.schema import ID_DTYPES
    if list(a.columns) != list(b.columns):
        return ["its columns"]
    if list(a.item_id) != list(b.item_id):
        return ["its rows"]
    out = []
    for c in a.columns:
        ne = (a[c] != b[c]).to_numpy(copy=True)
        if ne.any() and c not in ID_DTYPES:
            x, y = (pd.to_numeric(t[c], errors="coerce").to_numpy(dtype=float) for t in (a, b))
            ne &= ~np.isclose(x, y, rtol=1e-12, atol=0)
        out += [f"{c} of {i}" for i in a.item_id[ne]]
    return out


def would_be_lost(table, copy, first: pd.DataFrame, ds: pd.DataFrame) -> str | None:
    """What table 04 has that is neither in the copy (first: as it is read) nor in a table that dup-apply makes from it, and what
    to do about it; None: nothing. Up to 1.3.1 it was lost without a message (KNOWN_ISSUES 84)."""
    name, kept = os.path.basename(table), os.path.basename(copy)
    raw, new = Path(table).read_bytes().replace(b"\r\n", b"\n"), resolved(first, ds)[0]
    if not rows_of(table)[1]:                                             # only cut short, within a row: it is made again
        for whole in (new.to_csv(index=False).encode(), Path(copy).read_bytes()):
            if whole.replace(b"\r\n", b"\n").startswith(raw):
                return None
    other = f"If it was damaged, move {name} to another folder. Then run dup-apply again."
    try:
        now = cells(table)
        now.item_id                                                       # noqa: B018 (a table without this column)
    except (ValueError, AttributeError) as e:
        return f"{name} cannot be read ({type(e).__name__}: {e}). {other}"
    noted = decisions_in(now)
    if not differences(now, cells(first)) or not differences(now, cells(new)):
        return None
    try:
        lost = min((differences(now, cells(resolved(first, d)[0])) for d in in_each_order(noted, ds.item_id)), key=len)
    except KeyError:                                                      # labels of an item that the copy does not have
        lost = ["its rows"]
    if not lost:                                                          # as dup-apply made it, with other decisions
        return None
    what = ", ".join(lost[:4]) + (f" and {len(lost) - 4} more" if len(lost) > 4 else "")
    if len(noted):
        return (f"{name} was changed after dup-apply had made it ({what}), and this would be lost: it is made from {kept}, the "
                f"table before the decisions. To keep the change, make it in the copy too and move the copy to {name}. {other}")
    return (f"{name} was changed or made again after {kept} was kept ({what}), and this would be lost: it is made from this copy. "
            f"If table 04 is right, move the copy to another folder. {other}")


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
    again = os.path.exists(bak)                                  # table 04 is made from the copy that the first run kept
    if _prov.changed_since_listed([bak], a.qc):                  # what was changed in it would go into table 04
        return stopped(f"{os.path.basename(bak)}, from which table 04 is made, is not as the last run manifest lists it: it was "
                       "changed or damaged. If table 04 is right, move the copy to another folder and run dup-apply again. If you "
                       f"changed the copy yourself, move it to {os.path.basename(p)} and run dup-apply again.")
    if not again and not rows_of(p)[1]:
        return stopped(f"the last row of {os.path.basename(p)} has fewer cells than its first line has names, and no line end "
                       "follows it. The table was cut short, or empty cells were left out: add what is missing, or only a line "
                       "end when nothing is, and run dup-apply again.")
    # up to 1.3.1 a step that was stopped could leave the copy cut short: rows of table 04 would be lost
    if again and (not rows_of(bak)[1] or cut_in_last_cell(bak, p)):
        return stopped(f"{os.path.basename(bak)} is not complete. It was cut short when an earlier run was stopped, or table 04 was "
                       "made again since. If table 04 is complete, move the copy to another folder and run dup-apply again.")
    # everything is read and computed before a file is written: a run that ends with an error here leaves no copy
    first = pd.read_csv(bak if again else p, low_memory=False, dtype=ID_DTYPES)
    ds = pd.read_csv(os.path.join(a.qc, "duplicates", "duplicate_sets.csv"), dtype=ID_DTYPES)
    dup = ds[ds.action.astype(str).str.startswith("duplicate")]
    ids = set(first.item_id)
    unknown = [f"{r.item_id} from {r.keep_item}" for r in dup.itertuples()
               if "relabelled" in r.action and r.item_id in ids and r.keep_item not in ids]
    if unknown:
        return stopped("duplicate_sets.csv takes labels from an item that is not in table 04: " + ", ".join(unknown))
    if again and os.path.exists(p):
        lost = would_be_lost(p, bak, first, ds)
        if lost:
            return stopped(lost)
    ca, marked, shorter = resolved(first, ds)
    for what, found in (("not in table 04, so not marked", [str(i) for i in dup.item_id if i not in ids]),
                        ("marked as a duplicate of an item that is not in table 04",
                         [f"{r.item_id} (of {r.keep_item})" for r in dup.itertuples() if r.item_id in ids and r.keep_item not in ids]),
                        ("marked by an earlier dup-apply already, which stays when the decision is taken out of duplicate_sets.csv",
                         [] if again else list(decisions_in(cells(p)).item_id))):
        if found:
            print(f"dup-apply: WARNING: {what}: {', '.join(found)}", file=sys.stderr)
    if not again:
        with _prov.written_whole(bak, []) as tmp:
            shutil.copyfile(p, tmp)
    _prov.note_kept(bak)
    with _prov.written_whole(p, []) as tmp:
        ca.to_csv(tmp, index=False)
    print("duplicates made non-independent:", sorted(set(marked)), "| control lists shortened:", shorter, "| rows:", len(ca))
    return 0
