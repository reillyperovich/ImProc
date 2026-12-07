# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.vem.steps.mrc -- read the header of every MRC volume in the inventory and test completeness.

Purpose
    Reports dimensions, voxel size and whether each .mrc on disk has the byte size its header
    promises. Files that are still being transferred (or were truncated) show
    complete == False and must not be analysed; such a file, or one whose header cannot be read,
    makes the step return 1 (FAILED) after the table is written. Format notes: see emproc.vem.mrc.
    Since 1.1.0, files named .map or .mrcs are read as well when their header carries the "MAP "
    stamp of MRC2014 (before 1.1.0 only .mrc was read). A .map or .mrcs file without the stamp is another
    format: it is listed in mrc_skipped_not_mrc.csv and is not a failure.

Inputs (configuration section `mrc`; the section may be empty: `mrc: {}`)
    inventory_csv   optional; inventory table to read. Default: <work_dir>/inventory/inventory.csv
                    as written by the step `inventory`, which must have been run first.
Outputs (<work_dir>/mrc/)
    mrc_skipped_not_mrc.csv   path of every .map or .mrcs file without the MRC stamp (may be empty)
    mrc_headers.csv   one row per MRC file: path, GiB, modified, nx, ny, nz, mode,
                      voxel_x_nm, voxel_y_nm, voxel_z_nm, ext_header_bytes, has_map_stamp,
                      expected_bytes, actual_bytes, complete (and `error` when a header could
                      not be read)
How to run
    python -m emproc.vem --config <yaml> --steps inventory,mrc
Runtime: scales with the number of MRC files (1024 bytes are read from each).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os

import pandas as pd

from emproc.vem.mrc import read_mrc_header

MRC_EXTENSIONS = (".mrc", ".mrcs", ".map")      # .mrc always; .mrcs and .map only with the "MAP " stamp
HEADER_COLUMNS = ["path", "GiB", "modified", "nx", "ny", "nz", "mode", "voxel_x_nm", "voxel_y_nm", "voxel_z_nm",
                  "ext_header_bytes", "has_map_stamp", "expected_bytes", "actual_bytes", "complete"]


def inventory_table(cfg, section: str) -> pd.DataFrame:
    """Read the inventory table named by `<section>.inventory_csv` (default: the inventory step's output)."""
    path = cfg.get(section, "inventory_csv") or (cfg.work_dir / "inventory" / "inventory.csv")
    if not os.path.isfile(path):
        raise FileNotFoundError(f"inventory table not found: {path} (run the step 'inventory' first, "
                                f"or set {section}.inventory_csv)")
    return pd.read_csv(path)


def run(cfg) -> int:
    """Write mrc_headers.csv. Returns 1 if any volume is incomplete or its header unreadable, else 0.

    Every file is still read and listed: one bad file does not stop the others being recorded."""
    out = cfg.out_dir("mrc")
    inv = inventory_table(cfg, "mrc")
    rows = []
    not_mrc = []
    for _, r in inv[inv.ext.isin(MRC_EXTENSIONS)].iterrows():
        path = os.path.join(r.root, r.reldir, r["name"])
        try:
            hd = read_mrc_header(path)
        except Exception as e:  # keep going; record the failure
            hd = dict(error=str(e))
        # The extension .map is also used by formats that are not MRC. Such a file is told apart by the
        # "MAP " stamp of the MRC2014 header: without it, a .map file is listed as skipped and is not a failure.
        if r.ext != ".mrc" and not hd.get("has_map_stamp"):
            not_mrc.append(path)
            continue
        rows.append(dict(path=path, GiB=round(r.bytes / 2**30, 2), modified=r.modified, **hd))
    pd.DataFrame({"path": not_mrc}).to_csv(out / "mrc_skipped_not_mrc.csv", index=False)
    df = pd.DataFrame(rows) if rows else pd.DataFrame(columns=HEADER_COLUMNS)
    df.to_csv(out / "mrc_headers.csv", index=False)
    if len(df) and "complete" in df:
        show = df.assign(file=df.path.map(lambda p: os.path.basename(p)[-50:]))
        print(show[["file", "GiB", "nx", "ny", "nz", "voxel_x_nm", "voxel_z_nm", "complete"]].to_string(index=False))
        incomplete = int((df.complete != True).sum())  # noqa: E712  (NaN marks an unreadable header)
    else:
        incomplete = len(df)
    print(f"\n{len(df)} MRC files; incomplete or unreadable: {incomplete}"
          + (f"; {len(not_mrc)} file(s) named .map or .mrcs without the MRC stamp skipped (mrc_skipped_not_mrc.csv)"
             if not_mrc else ""))
    print(f"wrote {out / 'mrc_headers.csv'}")
    if incomplete:
        print(f"FAILED: {incomplete} MRC file(s) incomplete or with an unreadable header "
              f"(complete != True in the table)")
        return 1
    return 0
