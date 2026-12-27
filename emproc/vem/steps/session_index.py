# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.vem.steps.session_index -- list what a Dragonfly session contains without opening Dragonfly.

Purpose
    Reads only the XML object index at the start of a .ORSSession / .ORSObject (CAIFZ
    container; see emproc.vem.caifz.read_caifz_index) and reports
      * the object classes present and the number of distinct objects of each,
      * every object title (the names given to ROIs and datasets),
      * the voxel spacing and box size (in voxels) of each titled object that carries an
        orientationBox.
    The voxel data are NOT decoded here; use the step `session_read` for that.

Inputs (configuration)
    session.path          the session file (or --session on the command line)
    session_index         section with no keys; write `session_index: {}` to enable the step
Outputs (<work_dir>/session_index/)
    session_index_classes.csv    object_class, distinct_objects (sorted by count, then name)
    session_index_objects.csv    title, spacing_x_nm, spacing_y_nm, spacing_z_nm, nx, ny, nz
Method notes
    The index is searched with regular expressions, not parsed, so the step also works on an
    index a strict XML parser rejects.
    Object identifiers look like <32 hex digits><class name> inside <GUID>, <ChildGUID> or
    <ParentGUID> elements; DISTINCT identifiers are counted per class. The class name is
    matched as "Cxv" followed by letters only, so a class whose name holds another character
    (for example the underscore in CxvVolume_ROI) is not counted in the class table. Use
    `session_read` for a complete catalogue of channels, ROIs and multi-ROIs.
    Geometry: a <title> followed, within 3000 characters and before the next <title>, by an
    <orientationBox> with all six directionNSpacing / directionNSize attributes (metres).
How to run
    python -m emproc.vem --config <yaml> --steps session-index
Runtime: scales with the size of the XML index; the binary records are not touched.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import collections
import math
import re

import pandas as pd

from emproc.vem.caifz import read_caifz_index

# <title>NAME</title> ... <orientationBox direction0Spacing=".." ... direction2Size=".."
_BOX = re.compile(r"<title>([^<]{1,200})</title>(?:(?!<title>).){0,3000}?<orientationBox ([^>]+)>", re.S)
_ATTR = re.compile(r'(direction[012](?:Spacing|Size))="([^"]+)"')
OBJECT_COLUMNS = ["title", "spacing_x_nm", "spacing_y_nm", "spacing_z_nm", "nx", "ny", "nz"]


def run(cfg) -> int:
    """Write the class and object tables of the session index. Returns 0."""
    out = cfg.out_dir("session_index")
    session = cfg.session_path
    idx = read_caifz_index(session)
    xml = idx["xml"]
    print(f"format version {idx['version']}; XML index {idx['xml_length'] / 2**20:.1f} MiB; "
          f"file {idx['file_bytes'] / 2**30:.2f} GiB; data records referenced: {xml.count('<RecordOffset')}")

    # Count DISTINCT identifiers per class (see Method notes for what the pattern does not match).
    guids = set(re.findall(r"<(?:GUID|ChildGUID|ParentGUID)>([0-9A-F]{32})(Cxv[A-Za-z]+)</", xml))
    classes = collections.Counter(c for _g, c in guids)
    # Sort by count, then name, so the table is identical on every run (set order is not stable).
    cls = pd.DataFrame(sorted(classes.items(), key=lambda kv: (-kv[1], kv[0])), columns=["object_class", "distinct_objects"])
    cls.to_csv(out / "session_index_classes.csv", index=False)

    rows, no_size = [], []
    found = _BOX.findall(xml)
    for title, attrs in found:
        a = {k: float(v) for k, v in _ATTR.findall(attrs)}
        if len(a) < 6 or not all(math.isfinite(v) and v > 0 for v in a.values()):
            no_size.append(title)                               # left out of the table without a word up to 1.4.0
            continue
        sp = [a[f"direction{i}Spacing"] for i in range(3)]      # metres
        sz = [a[f"direction{i}Size"] for i in range(3)]         # metres
        rows.append(dict(title=title, spacing_x_nm=round(sp[0] * 1e9, 5), spacing_y_nm=round(sp[1] * 1e9, 5),
                         spacing_z_nm=round(sp[2] * 1e9, 5),
                         nx=round(sz[0] / sp[0]), ny=round(sz[1] / sp[1]), nz=round(sz[2] / sp[2])))
    obj = pd.DataFrame(rows, columns=OBJECT_COLUMNS).drop_duplicates()
    obj.to_csv(out / "session_index_objects.csv", index=False)
    print(f"titled objects with geometry: {len(obj)} (unique titles {obj.title.nunique()})")
    print("The voxel sizes are listed as stored; session-read, morpho and mesh compare them with the second value of the file.")
    if no_size:
        print(f"WARNING: {len(no_size)} titled object(s) without a usable voxel size or box size are not in the table: "
              + ", ".join(repr(t) for t in no_size[:10]) + (f" and {len(no_size) - 10} more" if len(no_size) > 10 else ""))
    if xml.count("<orientationBox ") != len(found):
        print(f"WARNING: {xml.count('<orientationBox ') - len(found)} box(es) of the index belong to an object with no title, a "
              "title of more than 200 characters, or a title too far away: not in the table (session-read lists every object)")
    if len(obj):
        geo = obj.groupby(["spacing_x_nm", "spacing_y_nm", "spacing_z_nm", "nx", "ny", "nz"]).size().rename("objects").reset_index()
        print(geo.sort_values("objects", ascending=False).head(8).to_string(index=False))
    print(f"wrote session_index_classes.csv and session_index_objects.csv in {out}")
    return 0
