# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.vem.steps.export_compare -- voxel-for-voxel check of the open-source session reader against a
TIFF export made inside Dragonfly.

What this step can and cannot show
    The reference is the folder written by macros/emproc/dragonfly_export_session.py, which a
    person must run inside Dragonfly. Until the configuration points to such a folder, this
    step prints what is missing and returns NOT_VERIFIED (shown as NOT VERIFIED, exit code 1):
    a check that compared nothing is never reported as a success.
    The same file layout is written by the step `session_read` (export_titles), into
    <work_dir>/session_read/export_<tag>/.
    Comparing the reader with its own export only tests this step's plumbing: it cannot show
    that the reader is right.

Purpose
    For every object listed as "exported" in export_manifest.csv:
      1. find the same object in the session (by GUID; else by class + title + grid if unique),
      2. decode it with emproc.vem.caifz (channel -> volume; ROI -> 0/1; multi-ROI -> label image),
      3. load the TIFF and compare shape and every voxel, and for a multi-ROI the names of the labels
         (column label_names of the manifest; since 1.5).
    If an object differs, simple explanations are tested and named in the `diagnosis` column:
      channel   a flip along z, y or x; Dragonfly having applied ValueSlope / ValueOffset
      labels    a flip along z, y or x; same foreground but different label numbers
    Runtime-only objects: Dragonfly can return objects that it creates when it loads a session
    and that are not stored in the session file (seen with Dragonfly 2027.1: a channel titled
    "volume_roi_channel <multi-ROI title>" for a multi-ROI). An exported object that has no match
    in the session AND is marked not representable (is_representable False in the manifest) is
    listed with result "runtime-only (not compared)" and does not fail the step. Any other object
    without a match, and every object whose voxels differ, fails it.
    Export failures: an object the macro could not export (manifest status "ERROR", with the
    exception text in the column `error`) is listed with result "export failed (not compared)"
    and the macro's error as diagnosis. Such an object was never compared, so while any exist
    the step does not report the reader as verified: it returns NOT_VERIFIED (exit code 1)
    even when every exported object is identical.
    Also listed on the console: every object that is not identical (with its diagnosis), and
    session objects absent from the manifest (e.g. objects Dragonfly did not return).

Inputs (configuration)
    session.path                 the session the export was made from (or --session)
    export_compare.export_dir    folder holding export_manifest.csv and the TIFF files
    export_compare.tag           optional suffix of the output table (default "dragonfly_export")
Outputs (<work_dir>/export_compare/)
    reader_vs_export_<tag>.csv   one row per compared object: kind, title, guid, matched_by,
                                 shape_export, shape_reader, dtype_export, dtype_reader, voxels,
                                 voxels_different, identical, diagnosis, result
                                 (result: identical | different | not matched |
                                 runtime-only (not compared) | export failed (not compared) |
                                 written by this reader (not compared): files of session_read.export_titles, since 1.4.1 |
                                 not in the export (not compared): objects of the session without a file, since 1.5),
                                 tag, source_session (the session that was read; since 1.4.1)
                                 With --session or --tag on the command line the name ends in _<tag> of the
                                 session too (since 1.4.1; before, a second session replaced the table of the first)
Return value
    0  at least one object was compared, every compared object is voxel-identical and no
       object failed to export
    1  at least one object differs, or could not be matched and is not runtime-only
    NOT_VERIFIED (3)  no export manifest, nothing in it could be compared, or at least one
       object has manifest status ERROR (and none differs)
How to run
    python -m emproc.vem --config <yaml> --steps export-compare
Runtime: every exported object is decoded and its TIFF read once. Memory: about 2 x the decoded
    volume of the largest object while it is compared.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from emproc import readback
from emproc.vem import caifz
from emproc.vem.steps import NOT_VERIFIED

KIND_CLASS = {"channel": caifz.CLASS_CHANNEL, "roi": caifz.CLASS_ROI, "multiroi": caifz.CLASS_MULTIROI}
FLIPS = {"flip z": (0,), "flip y": (1,), "flip x": (2,), "flip z+y": (0, 1), "flip y+x": (1, 2), "flip z+x": (0, 2),
         "flip z+y+x": (0, 1, 2)}
MANIFEST_NAME = "export_manifest.csv"
RESULT_COLUMNS = ["kind", "title", "guid", "matched_by", "shape_export", "shape_reader", "dtype_export",
                  "dtype_reader", "voxels", "voxels_different", "identical", "diagnosis", "result"]
RUNTIME_ONLY = "runtime-only (not compared)"
EXPORT_FAILED = "export failed (not compared)"
OWN_EXPORT = "written by this reader (not compared)"
NOT_EXPORTED = "not in the export (not compared)"


def is_false(text) -> bool:
    """True for a manifest cell that says False (the macro writes Python's True / False)."""
    return str(text).strip().lower() in ("false", "0", "no")


def norm_guid(text: str) -> str:
    """32 upper-case hex digits of a GUID, whatever punctuation or class suffix surrounds them."""
    m = re.match(r"[0-9A-Fa-f]{32}", re.sub(r"[-{}\s]", "", str(text)))
    return m.group(0).upper() if m else ""


def decode(session, records, entry, kind):
    """Decode one object to the dense (z, y, x) array the export holds."""
    nx, ny, nz = entry["geom"]["n"]
    if kind == "channel":
        return caifz.read_caifz_channel(session, records, entry)
    if kind == "roi":
        return caifz.runs_to_volume(*caifz.read_caifz_roi_runs(session, records, entry), 1, (nz, ny, nx))
    b, e, lab = caifz.read_caifz_multiroi_runs(session, records, entry)
    return caifz.runs_to_volume(b, e, lab, (nz, ny, nx))


def diagnose(kind, exported, reader, entry) -> str:
    """Name the first simple transformation of the reader's array that reproduces the export."""
    holes = exported.dtype.kind == "f"                      # NaN equals NaN here
    for name, axes in FLIPS.items():
        if np.array_equal(exported, np.flip(reader, axis=axes), equal_nan=holes):
            return name
    if kind == "channel":
        slope = float(entry["obj"].findtext("ValueSlope") or 1.0)
        offset = float(entry["obj"].findtext("ValueOffset") or 0.0)
        scaled = reader.astype(np.float64) * slope + offset
        whole = exported.dtype.kind in "iub"            # rounding to whole numbers costs up to 0.5, to 32-bit floats next to nothing
        if np.allclose(exported.astype(np.float64), scaled, rtol=0 if whole else 1e-5, atol=0.5 if whole else 0, equal_nan=True):
            return f"export == reader * ValueSlope ({slope:.6g}) + ValueOffset ({offset:.6g}) within " + ("0.5" if whole else "1e-5 of the value")
        return "unexplained"
    if np.array_equal(exported != 0, reader != 0):
        return "same foreground, different label numbers"
    return "unexplained"


def names_differ(text: str, names: dict[int, str]) -> tuple[str, int]:
    """(the labels that Dragonfly and the session give different names, or ''; number of labels whose two names were compared). text: label_names of the
    manifest, a JSON object {label: name}. A label without a name on one side is not compared: Dragonfly may show a name of its own for it."""
    try:
        said = {int(k): str(v).strip() for k, v in json.loads(text or "{}").items()}
    except (ValueError, AttributeError):
        return "", 0
    both = [k for k in sorted(said) if said[k] and (names.get(k) or "").strip()]
    other = [k for k in both if said[k] != names[k].strip()]
    return "; ".join(f"label {k} is {said[k]!r} in the export and {names[k]!r} in the session" for k in other[:5]) + (
        f"; and {len(other) - 5} more" if len(other) > 5 else ""), len(both)


def tiff_spacing(path) -> list[float] | None:
    """The voxel size (x, y, z) in nm that the macro wrote into the TIFF itself, or None when it holds none. The manifest is rewritten by every
    run of the macro, and up to 1.4.2 a second run left the file as it was (known issue 484)."""
    import tifffile

    try:
        with tifffile.TiffFile(path) as tif:
            told = json.loads(tif.pages.first.description)
        return [float(told[f"spacing_{a}"]) * 1e9 for a in "xyz"]
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def run(cfg) -> int:
    """Compare the export with the reader; see the module header for the return value."""
    session = cfg.session_path
    exp = Path(cfg.require("export_compare", "export_dir"))
    tag = cfg.get("export_compare", "tag", "dragonfly_export")
    manifest = exp / MANIFEST_NAME
    if not manifest.is_file():
        print("NOTHING COMPARED, so the reader is NOT VERIFIED. No export manifest found at:", manifest)
        print("Run macros/emproc/dragonfly_export_session.py inside Dragonfly (see macros/emproc/README.md;\n"
              "from an installed package: python -m improc templates dragonfly-macro --out <folder>),\n"
              "then set export_compare.export_dir in the configuration to the folder it wrote.")
        return NOT_VERIFIED
    import tifffile

    man = pd.read_csv(manifest, dtype=str, keep_default_na=False)      # a title can be "NA"
    # "skipped (file exists)": the macro was run again into the same folder and left the file of its first run as it was. Up to
    # 1.4.0 these files were passed over, and the step ended ok with the objects of the last run only.
    exported = man[man.status.isin(["exported", "skipped (file exists)"])]
    export_errors = man[man.status == "ERROR"]          # objects the macro failed to export: listed, never compared
    print(f"manifest: {len(man)} objects listed, {len(exported)} with a file; statuses {man.status.value_counts().to_dict()}")
    _idx, records, all_objs = caifz.load_session(session)
    objs = [o for o in all_objs if o["cls"] in KIND_CLASS.values() and not caifz.geometry_error(o)]
    print("\n".join(caifz.voxel_size_lines([o for o in all_objs if o["cls"] in KIND_CLASS.values()])))
    by_guid = {o["guid"]: o for o in objs}

    rows, used = [], set()
    for _, r in exported.iterrows():
        row = dict(kind=r.kind, title=r.title, guid=r.guid, matched_by="", shape_export="", shape_reader="",
                   dtype_export="", dtype_reader="", voxels="", voxels_different="", identical=False, diagnosis="",
                   result="")
        if r.get("array_route", "") == readback.OWN_READER:     # up to 1.4.0 "identical", and the step ended ok
            rows.append(dict(row, result=OWN_EXPORT, diagnosis="written by session-read (session_read.export_titles), not by "
                             "Dragonfly: comparing the reader with itself verifies nothing"))
            continue
        entry = by_guid.get(norm_guid(r.guid))
        if entry is not None and entry["cls"] == KIND_CLASS.get(r.kind):
            row["matched_by"] = "guid"
        else:
            cand = [o for o in objs if o["cls"] == KIND_CLASS.get(r.kind) and o["title"] == r.title
                    and [str(n) for n in o["geom"]["n"]] == [r.nx, r.ny, r.nz]]
            entry = cand[0] if len(cand) == 1 else None
            row["matched_by"] = "class+title+grid" if entry is not None else f"NOT MATCHED ({len(cand)} candidates)"
        if entry is None:
            if is_false(r.get("is_representable", "")):
                row["diagnosis"] = ("runtime-only: marked not representable by Dragonfly and not stored in the "
                                    "session file")
                row["result"] = RUNTIME_ONLY
            else:
                row["diagnosis"] = "object not found in the session"
                row["result"] = "not matched"
            rows.append(row)
            print(f"  {r.kind:<8s} {r.title[:50]:<50s} {row['result'].upper()}: {row['diagnosis']}")
            continue
        used.add(entry["guid"])
        reader = decode(session, records, entry, r.kind)
        try:
            tif = tifffile.imread(exp / r.output_file)
        except Exception as err:                        # cut short when Dragonfly was stopped, or gone: this object fails
            row.update(diagnosis=f"the exported file cannot be read: {type(err).__name__}: {err}"[:300], result="different")
            rows.append(row)
            print(f"  {r.kind:<8s} {r.title[:50]:<50s} DIFFERENT: {row['diagnosis']}")
            continue
        row.update(shape_export="x".join(map(str, tif.shape)), shape_reader="x".join(map(str, reader.shape)),
                   dtype_export=str(tif.dtype), dtype_reader=str(reader.dtype), voxels=int(reader.size))
        if tif.size != reader.size:
            row["diagnosis"] = "different number of voxels"
            row["result"] = "different"
            rows.append(row)
            print(f"  {r.kind:<8s} {r.title[:50]:<50s} DIFFERENT: {row['diagnosis']}")
            continue
        # Since 1.4.1 the order of the axes and the voxel size are compared too: an export with x and y swapped, or with
        # other proportions of the voxel in its manifest, was "identical" before. The macro assumes that Dragonfly returns
        # metres; a common factor on all axes may be another unit, so it is a warning and not a difference.
        sizes = [float(v) * 1e9 if v else None for v in (r.get("spacing_x"), r.get("spacing_y"), r.get("spacing_z"))]
        wrong = ""
        if [n for n in tif.shape if n > 1] != [n for n in reader.shape if n > 1]:
            wrong = f"axes in another order: {row['shape_export']} in the export, {row['shape_reader']} in the session"
        elif None not in sizes:
            ratio = np.array(sizes) / np.array(entry["geom"]["spacing_nm"])
            if entry["geom"]["n"][2] == 1:                  # one slice: what the macro writes as its thickness is not known
                ratio = ratio[:2]
            text = (f"voxel size of the export {[float(f'{v:.6g}') for v in sizes]} nm, of the session "
                    f"{[float(f'{v:.6g}') for v in entry['geom']['spacing_nm']]} nm")
            if not np.allclose(ratio, ratio[0], rtol=1e-6, atol=0) or not ratio[0] > 0:
                wrong = text
            elif not np.isclose(ratio[0], 1, rtol=1e-6, atol=0):
                print(f"  WARNING: {r.title!r}: {text}, the same factor on every axis: another unit, or another size")
        inside = tiff_spacing(exp / r.output_file)
        if not wrong and inside and None not in sizes and not np.allclose(inside, sizes, rtol=1e-6, atol=0):
            wrong = (f"the TIFF says {[float(f'{v:.6g}') for v in inside]} nm and the manifest {[float(f'{v:.6g}') for v in sizes]} nm for a voxel: the file is of an "
                     "earlier run of the macro, before the size was changed in Dragonfly. Delete it and run the macro again")
        if wrong:
            row.update(diagnosis=wrong, result="different")
            rows.append(row)
            print(f"  {r.kind:<8s} {r.title[:50]:<50s} DIFFERENT: {wrong}")
            continue
        tif = tif.reshape(reader.shape)                 # a single-slice TIFF is read back as 2-D
        if r.kind == "roi":
            tif = (tif != 0).astype(np.uint8)
        differ = tif != reader
        if differ.any() and tif.dtype.kind == reader.dtype.kind == "f":
            differ &= ~(np.isnan(tif) & np.isnan(reader))       # "no value" in both is no difference
        ndiff = int(np.count_nonzero(differ))
        row.update(voxels_different=ndiff, identical=ndiff == 0)
        row["diagnosis"] = "identical" if ndiff == 0 else diagnose(r.kind, tif, reader, entry)
        row["result"] = "identical" if ndiff == 0 else "different"
        if r.kind == "multiroi":                        # since 1.5: with exchanged names every volume would stand under a wrong class
            other, n_names = names_differ(r.get("label_names", ""), caifz.read_caifz_label_names(session, records, entry))
            if other:
                row.update(result="different", diagnosis=(f"the names of the labels differ: {other}" + ("; the voxels are identical" if ndiff == 0 else f"; {row['diagnosis']}"))[:1000])
                rows.append(row)
                print(f"  {r.kind:<8s} {r.title[:50]:<50s} DIFFERENT: {row['diagnosis']}")
                continue
            print(f"  {r.kind:<8s} {r.title[:50]:<50s} {n_names} label name(s) compared, the same")
        rows.append(row)
        print(f"  {r.kind:<8s} {r.title[:50]:<50s} {'IDENTICAL' if ndiff == 0 else f'{ndiff} voxels differ; ' + row['diagnosis']}")
    for _, r in export_errors.iterrows():
        rows.append(dict(kind=r.kind, title=r.title, guid=r.guid, matched_by="", shape_export="", shape_reader="",
                         dtype_export="", dtype_reader="", voxels="", voxels_different="", identical=False,
                         diagnosis="export failed in Dragonfly: "
                                   + (r.get("error", "") or "no error text in the manifest"),
                         result=EXPORT_FAILED))
        print(f"  {r.kind:<8s} {r.title[:50]:<50s} EXPORT FAILED: {r.get('error', '')}")

    # Objects of the session that no file was compared with: one row each since 1.5; before, only the first ten were named, on the screen.
    status = {norm_guid(r.guid): r.status for _, r in man.iterrows()}
    listed = {norm_guid(r["guid"]) for r in rows}
    absent = [o for o in objs if o["guid"] not in used]
    kind_of = {c: k for k, c in KIND_CLASS.items()}
    for o in absent:
        if o["guid"] not in listed:
            why = f"status in the manifest: {status[o['guid']]}" if o["guid"] in status else "no row in the manifest"
            rows.append(dict.fromkeys(RESULT_COLUMNS, "") | dict(
                kind=kind_of[o["cls"]], title=o["title"], guid=o["guid"], shape_reader="x".join(map(str, o["geom"]["n"][::-1])), identical=False,
                diagnosis=why + ("; hidden undo buffer" if caifz.is_undo_buffer(o) else ""), result=NOT_EXPORTED))

    out = pd.DataFrame(rows, columns=RESULT_COLUMNS)
    out_dir = cfg.out_dir("export_compare")
    out.assign(**cfg.session_columns).to_csv(out_dir / f"reader_vs_export_{tag}{cfg.table_suffix}.csv", index=False)
    counts = out.result.value_counts().to_dict() if len(out) else {}
    n_ok, n_runtime = counts.get("identical", 0), counts.get(RUNTIME_ONLY, 0)
    n_export_failed, n_own = counts.get(EXPORT_FAILED, 0), counts.get(OWN_EXPORT, 0)
    n_compared = n_ok + counts.get("different", 0)
    n_bad = len(out) - n_ok - n_runtime - n_export_failed - n_own - counts.get(NOT_EXPORTED, 0)
    print(f"compared {n_compared} exported objects: {n_ok} voxel-identical, {n_compared - n_ok} not; "
          f"not matched in the session: {counts.get('not matched', 0)}; runtime-only, not compared: {n_runtime}; "
          f"export failed, not compared: {n_export_failed}" + (f"; written by this reader itself, not compared: {n_own}" if n_own else ""))
    for _, b in out[~out.result.isin(["identical", RUNTIME_ONLY, EXPORT_FAILED, OWN_EXPORT, NOT_EXPORTED])].iterrows():
        print(f"    NOT IDENTICAL  {b.kind}  {b.title!r}  matched_by={b.matched_by}  diagnosis: {b.diagnosis}")
    print(f"session objects (channels, ROIs, multi-ROIs) not in the export: {len(absent)} of {len(objs)}")
    for o in absent[:10]:
        print(f"    {o['cls']}  {o['title']!r}  representable={o['obj'].attrib.get('isRepresentable')}")
    seen = [o for o in absent if not caifz.is_undo_buffer(o) and not is_false(o["obj"].attrib.get("isRepresentable"))]
    if seen:
        print(f"WARNING: {len(seen)} object(s) of the session were not compared with an export, so the reader is not verified for them: "
              f"result '{NOT_EXPORTED}' in the table")
    print("wrote", out_dir / f"reader_vs_export_{tag}{cfg.table_suffix}.csv")
    if n_bad:
        return 1
    if n_export_failed:
        print(f"NOT VERIFIED: {n_export_failed} object(s) failed to export (manifest status ERROR) and were not "
              f"compared, so the reader is NOT VERIFIED for them; see the result column of the table.")
        return NOT_VERIFIED
    if n_compared == 0:
        print("NOTHING COMPARED: no exported object could be compared, so the reader is NOT VERIFIED.")
        return NOT_VERIFIED
    return 0
