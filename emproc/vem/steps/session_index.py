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
    session_index_classes.csv    object_class, distinct_objects (sorted by count, then name), tag, source_session
    session_index_objects.csv    title, spacing_x_nm, spacing_y_nm, spacing_z_nm, nx, ny, nz, objects (how many
                                 objects have this title and grid), tag, source_session (the last three since 1.4.1)
    With --session or --tag on the command line the names end in _<tag> (since 1.4.1).
Method notes
    The index is searched with regular expressions, not parsed, so the step also works on an
    index a strict XML parser rejects.
    Object identifiers look like <hex digits><class name>. Every object of the file has its own in the
    attribute GUID; DISTINCT ones are counted per class. Up to 1.4.2 the identifiers inside <GUID>, <ChildGUID>
    and <ParentGUID> elements were counted: these are references, also to objects that were deleted (<DeleteSet>),
    and many objects have none. Use `session_read` for a catalogue with the number of voxels.
    Geometry: a <title> followed, within 3000 characters and before the next <title>, by an
    <orientationBox> with all six directionNSpacing / directionNSize attributes (metres).
How to run
    python -m emproc.vem --config <yaml> --steps session-index
Runtime: scales with the size of the XML index; the binary records are not touched.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import collections
import html
import math
import re

import pandas as pd

from emproc.vem import caifz
from emproc.vem.caifz import read_caifz_index

# <title>NAME</title> ... <orientationBox direction0Spacing=".." ... direction2Size=".."
_BOX = re.compile(r"<title>([^<]*)</title>(?:(?!<title>).){0,3000}?<orientationBox ([^>]+)>", re.S)
_ATTR = re.compile(r'(direction[012](?:Spacing|Size))="([^"]+)"')
OBJECT_COLUMNS = ["title", "spacing_x_nm", "spacing_y_nm", "spacing_z_nm", "nx", "ny", "nz", "objects"]


def run(cfg) -> int:
    """Write the class and object tables of the session index. Returns 0."""
    out = cfg.out_dir("session_index")
    session = cfg.session_path
    idx = read_caifz_index(session)
    xml = idx["xml"]
    if caifz.damaged_index(session, idx):
        print(f"WARNING: {caifz.damaged_index(session, idx)}")
    # The number of data records is declared in the newer container only (session-read counts them in every file). Up to 1.4.2 a
    # number of XML elements was printed here as "objects with data records", 0 for some files that hold an image (known issue 421).
    declared = re.findall(r'_dataRecordCount="(\d+)"', xml)
    print(f"format version {idx['version']}; XML index {idx['xml_length'] / 2**20:.1f} MiB; file {idx['file_bytes'] / 2**30:.2f} GiB"
          + (f"; data records: {sum(map(int, declared))}" if declared else ""))

    # The attribute GUID is the object's own identifier. The elements <GUID>, <ChildGUID> and <ParentGUID> refer to others, also to
    # deleted ones: up to 1.4.2 these were counted (known issue 421). Not every identifier has 32 digits.
    guids = set(re.findall(r"""\sGUID=["']([0-9A-Fa-f]+)(Cxv\w+)["']""", xml))
    classes = collections.Counter(c for _g, c in guids)
    # Sort by count, then name, so the table is identical on every run (set order is not stable).
    cls = pd.DataFrame(sorted(classes.items(), key=lambda kv: (-kv[1], kv[0])), columns=["object_class", "distinct_objects"])
    end = cfg.table_suffix
    cls.assign(**cfg.session_columns).to_csv(out / f"session_index_classes{end}.csv", index=False)

    rows, no_size, uneven = [], [], []
    found = [(html.unescape(title), attrs) for title, attrs in _BOX.findall(xml)]      # "A &amp; B" is titled "A & B"
    for title, attrs in found:
        a = {k: float(v) for k, v in _ATTR.findall(attrs)}
        if len(a) < 6 or not all(math.isfinite(v) and v > 0 for v in a.values()):
            no_size.append(title)                               # left out of the table without a word up to 1.4.0
            continue
        sp = [a[f"direction{i}Spacing"] for i in range(3)]      # metres
        sz = [a[f"direction{i}Size"] for i in range(3)]         # metres
        if any(abs(s / p - round(s / p)) > 0.01 for s, p in zip(sz, sp)):
            uneven.append(title)                                # nx, ny, nz are rounded (without a word up to 1.4.1)
        rows.append(dict(title=title, spacing_x_nm=round(sp[0] * 1e9, 5), spacing_y_nm=round(sp[1] * 1e9, 5),
                         spacing_z_nm=round(sp[2] * 1e9, 5),
                         nx=round(sz[0] / sp[0]), ny=round(sz[1] / sp[1]), nz=round(sz[2] / sp[2])))
    # Objects of one title on one grid are one row with their number (up to 1.4.0 one row, without a word).
    obj = pd.DataFrame(rows, columns=OBJECT_COLUMNS[:-1])
    obj["objects"] = obj.groupby(OBJECT_COLUMNS[:-1], dropna=False)["title"].transform("size")
    obj = obj.drop_duplicates()
    obj.assign(**cfg.session_columns).to_csv(out / f"session_index_objects{end}.csv", index=False)
    print(f"objects with geometry: {len(rows)} in {len(obj)} rows (unique titles {obj.title.nunique()})")
    if caifz.nothing_to_read(classes):
        print(f"WARNING: {caifz.nothing_to_read(classes)}")
    if len(rows) > len(obj):
        print(f"{len(rows) - len(obj)} object(s) share title and grid with another one: column objects")
    print("The voxel sizes are listed as stored; session-read, morpho and mesh compare them with the second value of the file.")
    if uneven:
        print(f"WARNING: the box of {len(uneven)} object(s) is no whole number of voxels: nx, ny, nz are rounded: "
              + ", ".join(repr(t) for t in uneven[:10]) + (f" and {len(uneven) - 10} more" if len(uneven) > 10 else ""))
    for note in caifz.unequal_size_notes((r["title"], (r["nx"], r["ny"], r["nz"]), [r[f"spacing_{a}_nm"] for a in "xyz"]) for r in rows
                                         if not str(r["title"]).startswith(caifz.UNDO_TITLE_PREFIX)):
        print(f"WARNING: {note}")
    if no_size:
        print(f"WARNING: {len(no_size)} titled object(s) without a usable voxel size or box size are not in the table: "
              + ", ".join(repr(t) for t in no_size[:10]) + (f" and {len(no_size) - 10} more" if len(no_size) > 10 else ""))
    if xml.count("<orientationBox ") != len(found):
        print(f"WARNING: {xml.count('<orientationBox ') - len(found)} box(es) of the index belong to an object with no title, or a "
              "title too far away: not in the table (session-read lists every image, region and label image)")
    if len(obj):
        geo = obj.groupby(["spacing_x_nm", "spacing_y_nm", "spacing_z_nm", "nx", "ny", "nz"])["objects"].sum().reset_index()
        print(geo.sort_values("objects", ascending=False).head(8).to_string(index=False))
    print(f"wrote session_index_classes{end}.csv and session_index_objects{end}.csv in {out}")
    return 0
