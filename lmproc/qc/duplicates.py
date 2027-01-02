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
    dup-apply  <qc>/duplicates/duplicate_sets.csv (not needed when dup-hash found no identical images); <qc>/04_control_assignment.csv
Outputs
    dup-hash   <qc>/duplicates/pixel_hashes.csv        item_id, pixel_sha1, shape_dtype, status (one row per item)
               <qc>/duplicates/duplicate_sets_raw.csv  one row per member of a set with more than one item
    dup-apply  <qc>/04_control_assignment.csv rewritten. The first run keeps the untouched table as
               04_control_assignment_v1_before_duplicate_resolution.csv and every run starts again from that copy,
               so the step can be repeated, also with other decisions. What was changed in table 04 since is not in the
               copy: the step stops then and says what to do.
Rule (dup-apply)
    A member with action starting "duplicate" becomes a copy of keep_item: parent_item = keep_item, unit_role =
    "duplicate acquisition of <keep_item> (identical pixels): inherits parent flag, excluded from averages". In every
    control_items list keep_item takes its place when it is a reference of the same class and not in the list yet; otherwise
    the copy is taken out (n_control recomputed; each change is printed). When the action also says "relabelled", the copy
    takes the treatment, reference class, expected-channel and control columns of keep_item (one image cannot be a
    control and a treated image at once). Afterwards re-run intensity-flags, intensity-report and consolidate.
Exit code
    dup-hash   1 when an item of table 01 names an OME-TIFF (ome_tiff_relpath not empty) that is missing or cannot be
               read: such an item has no hash and is therefore absent from duplicate detection; the items are listed.
               Items with an empty ome_tiff_relpath (not converted) keep the status 'missing' and are not a failure.
    dup-apply  1, and no file is changed, when the kept copy of table 04 was cut short or changed (known issues 77 and 79), when
               there is no copy yet and the last row of table 04 has too few cells and no line end, when table 04 has something that
               would be lost or is changed during the run (84), and when a decision takes its labels from an item that is not in it. 1 also when
               pixel_hashes.csv says that an item and its keep_item have other pixels, or when two items are duplicates of each other (620).
               1 also when duplicate_sets.csv is missing and dup-hash was not run or found identical images.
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
from decimal import Decimal, InvalidOperation
from pathlib import Path

import numpy as np
import pandas as pd

from improc import provenance as _prov

RELABEL_COLS = ["treatment", "reference_class", "treatment_rule", "expected_colour", "expected_channels", "expected_channel_names",
                "expected_band_nm", "band_check", "secondary_channels", "channel_map_status", "control_tier", "n_control", "control_items"]


def main_hash(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m lmproc.qc dup-hash", allow_abbrev=False, description="SHA-1 of the pixel array of every OME-TIFF; duplicate sets.")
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
_ROLE = re.escape(ROLE).replace(re.escape("{k}"), "(.*)")


def kept_of(item, copies):
    """The image at the end of the chain item -> keep_item -> its keep_item ..., or None when the chain comes back to an image that it had."""
    seen = set()
    while item in copies:
        if item in seen: return None
        seen.add(item); item = copies[item]
    return item


def against_the_hashes(ds: pd.DataFrame, qc) -> tuple:
    """(what in the decisions `ds` cannot be true, sets of identical images without a decision, decisions that nothing confirms), each a list of texts.
    Two images are identical only when dup-hash found the same pixels in both. Up to 1.4.2 a decision was carried out without a look at that: after a wrong
    file was replaced, or with another item typed for keep_item, an image lost its own treatment and flag and was not counted (known issue 620)."""
    from lmproc.qc.schema import ID_DTYPES
    dup = ds[ds.action.astype(str).str.startswith("duplicate")]
    copies = dict(zip(dup.item_id, dup.keep_item))
    wrong = list(dict.fromkeys(f"{i} is a duplicate of itself" if i == copies[i] else " and ".join(sorted((i, copies[i]))) + " are duplicates of each other, so none of them would be counted" for i in copies if kept_of(i, copies) is None))
    hashes, raw = (os.path.join(qc, "duplicates", n) for n in ("pixel_hashes.csv", "duplicate_sets_raw.csv"))
    have, open_, unknown = {}, [], []
    if os.path.exists(hashes):
        t = pd.read_csv(hashes, dtype={**ID_DTYPES, "pixel_sha1": str, "shape_dtype": str}).reindex(columns=["item_id", "pixel_sha1", "shape_dtype", "status"])
        have = {i: (h, s) for i, h, s, ok in zip(t.item_id, t.pixel_sha1, t.shape_dtype, t.status) if ok == "ok"}
    for i, k in copies.items():
        if i in have and k in have:
            if have[i] != have[k]:
                wrong.append(f"the pixels of {i} are not those of {k}")
        elif i != k:
            unknown.append(f"{i} of {k}")
    if os.path.exists(raw):
        named = set(ds.item_id[ds.action.notna()])
        for _, s in pd.read_csv(raw, dtype=ID_DTYPES).groupby("dup_set").item_id:
            if len(s) < 2 or set(s) <= named: continue
            if not set(s) & set(copies): open_.append(" = ".join(s))
            elif new := [i for i in s if i not in named and i not in copies.values()]:       # one more beside a pair that was decided (known issue 652)
                open_.append(f"{', '.join(new)} (identical to {', '.join(i for i in s if i not in new)})")
    return wrong, open_, unknown


def resolved(ca: pd.DataFrame, ds: pd.DataFrame, told: list = None) -> tuple:
    """(table 04 with the decisions `ds` applied, the items that they mark, how many reference lists changed). ca: table 04 before them. A decision on an
    item that is not in it marks nothing. A copy in a list of references is replaced by the image that it is a copy of, when that is a reference of
    the same class: up to 1.4.2 it was only taken out, and the list had one reference less than images (known issue 632). told: gets one text for each change."""
    dup = ds[ds.action.astype(str).str.startswith("duplicate")]
    drop, kept = set(dup.item_id), dict(zip(dup.item_id, dup.keep_item))
    classes = dict(zip(ca.item_id, ca.reference_class)) if "reference_class" in ca else {}          # before a copy takes the labels of its original
    ca = ca.set_index("item_id", drop=False)
    for c in ("parent_item", "unit_role", "treatment_source"):            # text columns may load as float when empty
        if c in ca.columns:
            ca[c] = ca[c].astype(object)
    marked = [i for i in dup.item_id if i in ca.index]
    def steps_to_end(item):                                               # a copy of a copy takes the labels after that one has got them, in any order of rows (known issue 656)
        n, seen = 0, set()
        while item in kept and item not in seen: seen.add(item); item = kept[item]; n += 1
        return n
    for _, r in sorted(dup[dup.item_id.isin(marked)].iterrows(), key=lambda q: steps_to_end(q[1].item_id)):
        i, k = r.item_id, r.keep_item
        if "relabelled" in r.action:
            for c in RELABEL_COLS:
                if c in ca.columns:
                    ca.loc[i, c] = ca.loc[k, c]
            ca.loc[i, "treatment_source"] = (f"duplicate resolution: identical pixels to {k}; label taken from "
                                             f"{k} ({r.action}). Basis: {r.basis}")
        ca.loc[i, "parent_item"] = k
        ca.loc[i, "unit_role"] = ROLE.format(k=k)

    def strip(item, s):
        if not isinstance(s, str):
            return s
        named, keep = [x for x in s.split(";") if x], []
        for x in named:
            k = kept_of(x, kept)
            if x not in drop:
                keep.append(x)
            elif k != item and k not in named and k not in keep and k not in drop and isinstance(classes.get(k), str) and classes.get(k) == classes.get(x):
                keep.append(k)
                said.append(f"{item}: {k} in place of its copy {x}")
            else:
                said.append(f"{item}: {x} taken out" + (f" ({k} is no reference of its class)" if k not in named and k not in keep and k != item else ""))
        return ";".join(keep) if keep else float("nan")
    said = told if told is not None else []
    before = ca.control_items.copy(); ca["control_items"] = [strip(i, s) for i, s in zip(ca.index, ca.control_items)]
    changed = (before.astype(object).fillna("") != ca.control_items.astype(object).fillna(""))       # a column without any text is one of numbers
    if changed.any():
        ca.loc[changed, "n_control"] = [len(s.split(";")) if isinstance(s, str) else 0 for s in ca.loc[changed, "control_items"]]
    return ca.reset_index(drop=True), marked, int(changed.sum())


def without_empty_rows(t: pd.DataFrame) -> pd.DataFrame:
    """Table 04 without the rows that dup-apply added up to 1.3.1 for a decision on an item that is not in it: no item_id, and
    nothing in the columns that dup-apply does not fill."""
    if "unit_role" not in t or "item_id" not in t:
        return t
    others = [c for c in t if c not in ("parent_item", "unit_role", "treatment_source", *RELABEL_COLS)]
    filled = (t[others].notna() & t[others].astype(str).ne("")).any(axis=1)
    return t[filled | ~t.unit_role.astype(str).str.fullmatch(_ROLE)].reset_index(drop=True)


def same_cell(a: str, b: str, number: bool) -> bool:
    """Whether the cell `a` of table 04 says the same as `b`, however a program has written it: TRUE for True, another kind of line
    break; in a column of numbers 0 for 0.0, a fraction with 15 digits, as spreadsheet programs save it, and a long whole number in
    the very form in which 1.3.1 could write it, as a float. Any other number that is near to this float is another one."""
    if a.replace("\r\n", "\n") == b.replace("\r\n", "\n") or (a.lower() == b.lower() and a.lower() in ("true", "false")):
        return True
    try:
        x, y = (Decimal(c) if number else Decimal("NaN") for c in (a, b))
        if x != y and number and a.lower() == repr(float(y)):
            return True
        return x == y or ((x % 1 != 0 or y % 1 != 0) and number and f"{float(x):.15g}" == f"{float(y):.15g}")
    except (InvalidOperation, OverflowError):                             # not a number
        return False


def differences(a: pd.DataFrame, b: pd.DataFrame, numbers=()) -> tuple:
    """(how many cells of table 04 `a` are not in `b`, both read as text; which ones, in words). numbers: columns of numbers."""
    n, words = 0, []
    for what, x, y, size in (("column", list(a), list(b), len(a)), ("row", list(a.item_id), list(b.item_id), len(a.columns))):
        there, wanted = set(y), set(x)
        only = [f"{what} {i or 'without an item_id'}" for i in x if i not in there] + [f"no {what} {i}" for i in y if i not in wanted]
        n += len(only) * size
        words += only[:4] + ([f"{len(only) - 4} more"] if len(only) > 4 else [])
        if x != y and not only:
            n, words = n + size, [*words, f"the order or number of the {what}s"]
    if list(a.item_id) != list(b.item_id):                                # the items of both, when each has one row
        there = set(b.item_id)
        both = [i for i in a.item_id if i in there] if a.item_id.is_unique and b.item_id.is_unique else []
        a, b = (t.set_index("item_id").loc[both].reset_index() for t in (a, b))
    for c in [c for c in a if c in b]:
        items = [i or "a row without an item_id" for i, u, v in zip(a.item_id, a[c], b[c]) if u != v and not same_cell(u, v, c in numbers)]
        n += len(items)
        words += [f"{c} of {', '.join(items)}" if len(items) < 4 else f"{c} of {len(items)} items"] if items else []
    return n, ", ".join(words)


def listed_by_dup_apply(table, copy, qc) -> bool:
    """Whether table 04 has the bytes that the last manifest of dup-apply lists, and a manifest lists the copy (main_apply has asked
    whether that is unchanged). Other steps can list table 04 too, when it was changed while they ran."""
    path, bak = (os.path.normcase(os.path.abspath(p)) for p in (table, copy))
    entry = _prov._listed_as_files(qc, of_step="qc.dup-apply").get(path)
    return bool(entry) and bak in _prov._listed_as_files(qc) and _prov.check_entry(table, entry)["status"] == "same"


def without_decisions(t: pd.DataFrame, marked: set) -> pd.DataFrame:
    """Table 04, read as text, without what a decision can set. marked: the items that are marked as a duplicate."""
    t = t.drop(columns=[c for c in ("parent_item", "unit_role", "treatment_source", "control_items", "n_control") if c in t])
    t.loc[t.item_id.isin(marked), [c for c in RELABEL_COLS if c in t]] = ""
    return t


def would_be_lost(table, copy, new: pd.DataFrame, qc) -> str | None:
    """What table 04 has that would be lost, in words, or None. `new` is the table that dup-apply makes from the copy now. Table 04 has
    to be the same as this or as the copy, cell by cell. When it is as dup-apply made it, the decisions can be others now: only what
    a decision cannot set is compared."""
    from lmproc.qc.schema import ID_DTYPES
    text = io.StringIO(new.to_csv(index=False))
    if not rows_of(table)[1]:                                             # only cut short, within a row: it is made again
        cut = Path(table).read_bytes().replace(b"\r\n", b"\n")
        if any(whole.replace(b"\r\n", b"\n").startswith(cut) for whole in (text.getvalue().encode(), Path(copy).read_bytes())):
            return None
    try:
        now, was, new = (without_empty_rows(pd.read_csv(f, dtype=str).fillna("")) for f in (table, copy, text))
    except ValueError as e:
        return f"it cannot be read as a CSV file with commas, in UTF-8 ({type(e).__name__}: {' '.join(str(e).split())})"
    if "item_id" not in now:
        return "it has no column item_id"
    numbers = [c for c, kind in pd.read_csv(copy, low_memory=False).dtypes.items() if kind.kind in "iuf" and c not in ID_DTYPES]
    if listed_by_dup_apply(table, copy, qc):
        marked = {i for t in (now, new) if "unit_role" in t for i in t.item_id[t.unit_role.str.fullmatch(_ROLE)]}
        return differences(without_decisions(now, marked), without_decisions(new, marked), numbers)[1] or None
    return min((differences(now, t, numbers) for t in (new, was)), key=lambda d: d[0])[1] or None


DECISION_COLS = ["item_id", "dup_set", "keep_item", "action", "basis"]


def decisions(qc) -> tuple:
    """(the decisions of the study, "") or, when duplicates/duplicate_sets.csv is missing, (a table without rows, a sentence that says
    which file to write; "" when dup-hash has found no identical images, because there is nothing to decide then)."""
    from lmproc.qc.schema import ID_DTYPES
    p, raw = (os.path.join(qc, "duplicates", n) for n in ("duplicate_sets.csv", "duplicate_sets_raw.csv"))
    if os.path.exists(p):
        return pd.read_csv(p, dtype=ID_DTYPES), ""
    none = pd.DataFrame(columns=DECISION_COLS)
    if not os.path.exists(raw):
        return none, "duplicates/duplicate_sets.csv is missing, and dup-hash was not run: run dup-hash first"
    n = pd.read_csv(raw, dtype=ID_DTYPES).dup_set.nunique()
    return none, (f"duplicates/duplicate_sets.csv is missing, and dup-hash found {n} set(s) of identical images (duplicate_sets_raw.csv): write that file, "
                  f"with the columns {', '.join(DECISION_COLS)} and one row for each image of a set") if n else ""


def main_apply(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m lmproc.qc dup-apply", allow_abbrev=False, description="Apply duplicate decisions to table 04.")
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
    at_first = _prov.file_sha256(p) if os.path.exists(p) else None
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
    first = without_empty_rows(pd.read_csv(bak if again else p, low_memory=False, dtype=ID_DTYPES))
    ds, missing = decisions(a.qc)
    if missing:                                                  # up to 1.4.0 a traceback (FileNotFoundError)
        return stopped(missing)
    dup = ds[ds.action.astype(str).str.startswith("duplicate")]
    ids = set(first.item_id)
    unknown = [f"{r.item_id} from {r.keep_item}" for r in dup.itertuples()
               if "relabelled" in r.action and r.item_id in ids and r.keep_item not in ids]
    if unknown:
        return stopped("duplicate_sets.csv takes labels from an item that is not in table 04: " + ", ".join(unknown))
    wrong, open_, unconfirmed = against_the_hashes(ds, a.qc)
    if wrong:
        return stopped("duplicate_sets.csv holds decisions that cannot be right: " + "; ".join(wrong) + ". Compared with duplicates/pixel_hashes.csv of the last "
                       "dup-hash: correct duplicate_sets.csv, or run dup-hash again if an image was replaced since")
    told = []
    ca, marked, shorter = resolved(first, ds, told)
    lost = would_be_lost(p, bak, ca, a.qc) if again and os.path.exists(p) else None
    if lost:                                                     # up to 1.3.1 it was lost without a message (known issue 84)
        name, kept = os.path.basename(p), os.path.basename(bak)
        return stopped(
            f"{name} is made from {kept}, the copy of the first run, and something in it is not in this copy and would be lost: "
            f"{lost}.\n  If you changed {name}: make the change in the copy too, and move the copy to {name}. But what a decision "
            "sets (parent_item, unit_role, treatment_source, the labels of a relabelled item, a duplicate in control_items and with it "
            f"n_control) is changed in duplicates/duplicate_sets.csv.\n  If {name} is a new one, without decisions: move the copy to another "
            f"folder.\n  If you changed nothing in it, or it is damaged: move {name} to another folder.\n  Then run dup-apply again.")
    if (_prov.file_sha256(p) if os.path.exists(p) else None) != at_first:                    # saved after it was read here
        return stopped(f"{os.path.basename(p)} was changed by something else while this run went on. Run dup-apply again.")
    for what, found in (("not in table 04, so not marked", [str(i) for i in dup.item_id if i not in ids]),
                        ("marked as a duplicate of an item that is not in table 04",
                         [f"{r.item_id} (of {r.keep_item})" for r in dup.itertuples() if r.item_id in ids and r.keep_item not in ids]),
                        ("marked by an earlier dup-apply already, which stays when the decision is taken out of duplicate_sets.csv",
                         [] if again or "unit_role" not in first else
                         list(first.item_id[first.unit_role.astype(str).str.fullmatch(_ROLE)])),
                        ("identical images without a decision in duplicate_sets.csv, so each is counted on its own", open_)):
        if found:
            print(f"dup-apply: WARNING: {what}: {', '.join(found)}", file=sys.stderr)
    if not again:
        with _prov.written_whole(bak, []) as tmp:
            shutil.copyfile(p, tmp)
    _prov.note_kept(bak)
    with _prov.written_whole(p, []) as tmp:
        ca.to_csv(tmp, index=False)
    print("duplicates made non-independent:", sorted(set(marked)), "| control lists changed:", shorter, "| rows:", len(ca))
    if unconfirmed:
        print(f"note: no pixel hash of both images in duplicates/pixel_hashes.csv, so dup-hash does not confirm {len(unconfirmed)} decision(s): {'; '.join(unconfirmed[:12])}")
    for t in told[:40]:
        print("  control_items of", t)
    if len(told) > 40:
        print(f"  and {len(told) - 40} more")
    return 0
