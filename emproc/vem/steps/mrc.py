# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.vem.steps.mrc -- read the header of every MRC volume in the inventory and test completeness.

Purpose
    Reports dimensions, voxel mode, byte order, voxel size and whether each .mrc on disk has the
    byte size its header promises. Files that are still being transferred (or were truncated) show
    complete == False and must not be analysed; such a file, or one whose header cannot be read,
    makes the step return 1 (FAILED) after the table is written. Format notes: see emproc.vem.mrc.
    Since 1.1.0, files named .map or .mrcs are read as well when their header carries the "MAP "
    stamp of MRC2014 (before 1.1.0 only .mrc was read), and since 1.5 .rec, .st, .ali and .preali (IMOD) with this
    stamp or that of IMOD. Such a file without a stamp is another format: it is listed in mrc_skipped_not_mrc.csv and
    is not a failure.
    Changed after 1.1.0 (unreleased, planned as 1.2.0):
      * the byte order is taken from the machine stamp (bytes 212-215) and big-endian files are read
        as big-endian; a file whose byte order cannot be found is refused (unreadable header, exit 1);
      * a volume whose voxel mode is not read (modes read: 0, 1, 2, 6; see emproc.vem.mrc) makes the
        step return 1 with a line naming the mode (mode_supported == False in the table);
      * optional cross-check with the independent library mrcfile (mrc.crosscheck: true).

Inputs (configuration section `mrc`; the section may be empty: `mrc: {}`)
    inventory_csv   optional; inventory table to read. Default: <work_dir>/inventory/inventory.csv
                    as written by the step `inventory`, which must have been run first.
    crosscheck      optional, default false. true: read the header and the voxels of every complete
                    volume of a supported mode again with the library mrcfile and compare them with
                    this reader (mrc_crosscheck.csv). A field that differs, or a file mrcfile cannot
                    open, makes the step return 1. When mrcfile is not installed the cross-check is
                    recorded as "not run" (one row per file) and does not change the return value.
Outputs (<work_dir>/mrc/)
    mrc_skipped_not_mrc.csv   path of every file with one of the other endings and no stamp (may be empty)
    mrc_headers.csv   one row per MRC file: path, GiB, modified, nx, ny, nz, mode,
                      voxel_x_nm, voxel_y_nm, voxel_z_nm, ext_header_bytes, has_map_stamp,
                      expected_bytes, actual_bytes, complete, byte_order, byte_order_source,
                      machine_stamp, mode_supported, voxel_mode, voxel_size_note (and `error` when a
                      header could not be read). voxel_size_note (since 1.4.1) says why a voxel size is
                      missing or doubtful: none stored, 1 Angstrom on every axis, an image stack, axes in
                      another order. A WARNING line names the files (at most 10 each); the exit code stays.
                      zero_slices_at_end (since 1.4.1): how many slices at the end hold only zeros, as in a
                      copy that was stopped after its full size was reserved; a WARNING, the exit code stays.
                      second_pixel_size_nm (since 1.5): X of the first image in an extended header FEI1 or FEI2; where it
                      is more than 1 % from the voxel size, voxel_size_note says so.
    mrc_crosscheck.csv only with crosscheck: true; path, field, improc, second_reader, result
                      (agree, DIFFER, ERROR, not run, not compared), note. Without crosscheck: true a table of an
                      earlier run is moved to _superseded/ (since 1.4.1): it describes the volumes as they were then
How to run
    python -m emproc.vem --config <yaml> --steps inventory,mrc
Runtime: scales with the number of MRC files (the header and the last slice are read from each). With crosscheck: true
    every voxel of every compared volume is read twice (once per reader).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import datetime as dt
import os

import pandas as pd

from emproc.vem import mrc as reader
from emproc.outputs import unfinished
from emproc.vem.steps import NOT_VERIFIED, UnfinishedInventory, move_aside

# .mrc always; the others only with the "MAP " stamp or, since 1.5, the stamp of the program IMOD, which gives volumes the ending .rec and tilt
# series .st, .ali and .preali
MRC_EXTENSIONS = (".mrc", ".mrcs", ".map", ".rec", *reader.TILT_SERIES)
HEADER_COLUMNS = ["path", "GiB", "modified", "nx", "ny", "nz", "mode", "voxel_x_nm", "voxel_y_nm", "voxel_z_nm",
                  "ext_header_bytes", "has_map_stamp", "expected_bytes", "actual_bytes", "complete",
                  "byte_order", "byte_order_source", "machine_stamp", "mode_supported", "voxel_mode", "voxel_size_note",
                  "zero_slices_at_end", "second_pixel_size_nm"]


def inventory_table(cfg, section: str) -> pd.DataFrame:
    """Read the inventory table named by `<section>.inventory_csv` (default: the inventory step's output)."""
    path = cfg.get(section, "inventory_csv") or (cfg.work_dir / "inventory" / "inventory.csv")
    if not os.path.isfile(path):
        raise FileNotFoundError(f"inventory table not found: {path} (run the step 'inventory' first, "
                                f"or set {section}.inventory_csv)")
    if unfinished(os.path.dirname(path), "inventory"):      # up to 1.4.1 the table of the run before was read (known issue 305)
        raise UnfinishedInventory(f"the last run of the step inventory did not finish, so {path} can be missing files, cut short or of an "
                                  "earlier run: run inventory again first")
    # A folder can be called 20260101 or NA: names are text, and only an empty size is a missing value (since 1.4.1).
    return pd.read_csv(path, dtype={c: str for c in ("root", "reldir", "name", "ext", "modified")}, keep_default_na=False,
                       na_values={"bytes": [""], "copies_same_name_size": [""]})


def imod(path: str) -> bool:
    """reader.has_imod_stamp, False for a file that cannot be opened."""
    try:
        return reader.has_imod_stamp(path)
    except OSError:
        return False


def crosscheck(paths: list[str]) -> list[dict]:
    """Rows of mrc_crosscheck.csv for the volumes in `paths` (complete, supported mode)."""
    second = reader.second_reader()
    rows = []
    for path in paths:
        if second is None:
            rows.append(dict(path=path, field="(file)", improc="", second_reader="", result="not run",
                             note=f"the library {reader.SECOND_READER} is not installed"))
        else:
            rows.extend(reader.crosscheck_mrc(path, second))
    return rows


def run(cfg) -> int:
    """Write mrc_headers.csv (and mrc_crosscheck.csv with crosscheck: true).

    Returns 1 if any volume is incomplete, its header unreadable, its voxel mode not read, or (with
    crosscheck: true) the second reader differs or cannot open it; else NOT_VERIFIED when
    the inventory lists no MRC file (since 1.5), else 0.
    Every file is still read and listed: one bad file does not stop the others being recorded."""
    out = cfg.out_dir("mrc")
    inv = inventory_table(cfg, "mrc")
    rows = []
    not_mrc = []
    changed = []
    for _, r in inv[inv.ext.isin(MRC_EXTENSIONS)].iterrows():
        path = os.path.join(r.root, r.reldir, r["name"])
        size, modified = r.bytes, r.modified
        try:                                                    # of the file that is read now, not of the one that the inventory saw (known issue 487)
            st = os.stat(path)
            size, modified = st.st_size, dt.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
        except OSError:
            pass                                                # said below: it cannot be read
        if size != r.bytes:
            changed.append(path)
        try:
            hd = reader.read_mrc_header(path)
            if hd["complete"] and hd["mode_supported"]:
                hd["zero_slices_at_end"] = reader.zero_slices_at_end(path)
        except Exception as e:  # keep going; record the failure
            hd = dict(error=str(e))
            try:
                hd["has_map_stamp"] = reader.has_map_stamp(path)   # a stamped .map stays an MRC file that failed
            except OSError:
                pass
        # The extension .map is also used by formats that are not MRC. Such a file is told apart by the
        # "MAP " stamp of the MRC2014 header: without it, a .map file is listed as skipped and is not a failure.
        if r.ext != ".mrc" and not hd.get("has_map_stamp") and not imod(path):
            not_mrc.append(path)
            continue
        rows.append(dict(path=path, GiB=round(size / 2**30, 2), modified=modified, **hd))
    pd.DataFrame({"path": not_mrc}).to_csv(out / "mrc_skipped_not_mrc.csv", index=False)
    df = pd.DataFrame(rows, columns=HEADER_COLUMNS + (["error"] if any("error" in x for x in rows) else []))
    df.to_csv(out / "mrc_headers.csv", index=False)
    errors = df["error"].notna() if "error" in df else pd.Series(False, index=df.index)
    incomplete = int(((df.complete == False) | errors).sum())  # noqa: E712  (complete is None for a mode of unknown size)
    unsupported = int(((df.mode_supported == False) & ~errors).sum())  # noqa: E712
    if len(df):
        show = df.assign(file=df.path.map(lambda p: os.path.basename(p)[-50:]))
        print(show[["file", "GiB", "nx", "ny", "nz", "mode", "byte_order", "voxel_x_nm", "voxel_y_nm", "voxel_z_nm",
                    "complete"]].to_string(index=False))
    print(f"\n{len(df)} MRC files; incomplete or unreadable: {incomplete}; voxel mode not read: {unsupported}"
          + (f"; {len(not_mrc)} file(s) without the stamp of an MRC file skipped, by their endings of another format (mrc_skipped_not_mrc.csv)"
             if not_mrc else ""))
    print(f"wrote {out / 'mrc_headers.csv'}")
    if not len(df):                               # up to 1.4.1: "0 field(s) agree" and ok (known issue 308)
        print("NOT VERIFIED: the inventory lists no MRC file, so nothing was read: check inventory.roots")
    if len(df):
        # An MRC file holds its voxel size once; nothing in it can confirm the value.
        n = int((df.second_pixel_size_nm.notna() & ~df.voxel_size_note.fillna("").str.contains("contradict|holds another pixel size|no voxel size stored for X")).sum())
        print("The voxel sizes are those of the file headers and are not confirmed: the header holds them once."
              + (f" In {n} file(s) the extended header of the microscope holds the same pixel size in X and Y; Z has no second value." if n else ""))
        for path in df.path[df.voxel_mode == reader.UNFIT_MINIMUM]:
            print(f"WARNING: {path}: {reader.UNFIT_MINIMUM}. If the program that wrote it writes signed bytes, the grey values here are wrong.")
        noted = df[df.voxel_size_note.fillna("") != ""]
        for note, group in noted.groupby("voxel_size_note"):
            names = [os.path.basename(p) for p in group.path]
            print(f"WARNING: voxel size of {len(names)} file(s): {note}: {', '.join(names[:10])}"
                  + (f" and {len(names) - 10} more (mrc_headers.csv)" if len(names) > 10 else ""))
    for _, r in df[df.zero_slices_at_end.fillna(0) > 0].iterrows():
        print(f"WARNING: {r.path}: the last {int(r.zero_slices_at_end)} of {int(r.nz)} slices hold only zeros: the size of the file is "
              "right, but its copy may have been stopped. Compare it with the original")
    if changed:
        print(f"WARNING: {len(changed)} file(s) have another size than when the step inventory ran, so files can have been added as well, and those are not in this "
              f"table. Run inventory again: {', '.join(os.path.basename(p) for p in changed[:10])}" + (f" and {len(changed) - 10} more" if len(changed) > 10 else ""))
    failed = 0
    for _, r in df[errors].iterrows():
        print(f"  {r.path}: {r.error}")
    for _, r in df[(df.complete == False) & ~errors].iterrows():  # noqa: E712
        print(f"  {r.path}: {int(r.actual_bytes)} bytes, the header promises {int(r.expected_bytes)}")
    if incomplete:
        print(f"FAILED: {incomplete} MRC file(s) incomplete or with an unreadable header "
              f"(complete == False, or `error` filled in, in the table)")
        failed = 1
    if unsupported:
        for _, r in df[(df.mode_supported == False) & ~errors].iterrows():  # noqa: E712
            print(f"  {r.path}: voxel mode {int(r['mode'])} ({r.voxel_mode})")
        print(f"FAILED: {unsupported} MRC file(s) with a voxel mode that is not read "
              f"(mode_supported == False in the table; modes read: {reader.MODES_READ_TEXT})")
        failed = 1
    if cfg.get("mrc", "crosscheck", False):
        ok = df[(df.complete == True) & (df.mode_supported == True) & ~errors]  # noqa: E712
        cc = pd.DataFrame(crosscheck(list(ok.path)), columns=reader.CROSSCHECK_COLUMNS)
        skipped = [p for p in df.path if p not in set(ok.path)]
        cc = pd.concat([cc, pd.DataFrame([dict(path=p, field="(file)", improc="", second_reader="", result="not compared",
                                               note="incomplete, unreadable or voxel mode not read (mrc_headers.csv)")
                                          for p in skipped], columns=reader.CROSSCHECK_COLUMNS)], ignore_index=True)
        cc.to_csv(out / "mrc_crosscheck.csv", index=False)
        bad = cc[cc.result.isin(["DIFFER", "ERROR"])]
        print(f"cross-check with {reader.SECOND_READER}: {int((cc.result == 'agree').sum())} field(s) agree, "
              f"{int((cc.result == 'DIFFER').sum())} differ, {int((cc.result == 'ERROR').sum())} file(s) not opened, "
              f"{int((cc.result == 'not run').sum())} file(s) not run, {len(skipped)} file(s) not compared")
        print(f"{reader.SECOND_READER} reads the same header: agreement shows that the header was read right, not that the "
              "voxel size in it is right")
        print(f"wrote {out / 'mrc_crosscheck.csv'}")
        if (cc.result == "not run").any():
            print(f"cross-check NOT RUN: the library {reader.SECOND_READER} is not installed; "
                  f"nothing was compared (this does not change the exit code)")
        if len(bad):
            for _, r in bad.iterrows():
                print(f"  {os.path.basename(r.path)}: {r.field}: ImProc {r.improc} vs {reader.SECOND_READER} "
                      f"{r.second_reader}")
            print(f"FAILED: the second reader differs on {bad.path.nunique()} MRC file(s) (mrc_crosscheck.csv)")
            failed = 1
    elif aside := move_aside(out / "mrc_crosscheck.csv"):
        # A table of an earlier run beside new headers would confirm volumes that can have changed since (up to 1.4.0 it stayed).
        print(f"mrc_crosscheck.csv of an earlier run does not belong to these headers: it is now {aside} "
              "(mrc.crosscheck: true makes a new one)")
    return failed or (0 if len(df) else NOT_VERIFIED)
