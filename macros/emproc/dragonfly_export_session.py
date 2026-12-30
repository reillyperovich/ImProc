# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
dragonfly_export_session.py -- export every image channel, ROI and multi-ROI of the session
that is currently loaded in Dragonfly to TIFF, with a manifest CSV.

STATUS: RUN INSIDE ONE DRAGONFLY VERSION (2027.1.0.2243, bundled Python 3.14.3), ON ONE REAL SESSION.
    2026-12-06, an unchanged copy of this file except OUTPUT_DIR and SKIP_TITLE_PREFIXES: 120
    objects exported, 0 errors, 0 voxel-count mismatches; the step export-compare
    found every exported object that is stored in the session voxel-identical to the reader.
    Other Dragonfly versions are untested. The calls into the Dragonfly object model (section 3)
    were written from the method signatures and docstrings in the method database that ships
    with Dragonfly and from the way Dragonfly's bundled Python code calls the same methods (see
    "API grounding" below); method names can differ between versions.
    Also run outside Dragonfly, in ordinary Python on synthetic data (unit tests in
    tests/emproc/vem/test_macro.py):
      * the plain-Python half (TIFF writing, manifest; section 2), through the step
        `session_read` of vEmProc, package emproc.vem (export_titles), which imports this
        file and reuses write_tiff(): arrays were written and read back voxel-identical;
      * the control flow of section 3 against a STAND-IN object model that offers the same
        method names, including the fallback route and the exec(...) entry point.
    Those tests exercise this file's own logic only; they say nothing about what Dragonfly's
    real methods return. If anything fails, follow "How to report errors" in the README next
    to this file.

Purpose
    Produce the reference export against which the open-source session reader (emproc.vem.caifz)
    is checked voxel for voxel by the step `export_compare` of the vEmProc command line (python -m emproc.vem).

Inputs
    The session must already be loaded in Dragonfly (File > Load Session). The macro only
    READS objects. It creates no object in the session unless the fallback route is needed
    (see _labels_as_array), and that temporary channel is deleted again.

Outputs (all inside OUTPUT_DIR; use a local disk when the data are unpublished)
    <kind>_<index>_<title>_<guid8>.tif   one file per object
        channel   stored voxel values, dtype as stored (ValueSlope / ValueOffset NOT applied)
        roi       uint8, 1 inside the ROI and 0 elsewhere
        multiroi  integer label image, 0 = unlabelled, label numbers as in Dragonfly
      Array axis order is (z, y, x). X/Y voxel size is written to the TIFF resolution tags
      (pixels per centimetre); the full geometry (x, y, z spacing as returned by Dragonfly,
      ASSUMED metres) is in the ImageDescription tag as JSON and in the manifest.
    export_manifest.csv   one row per object: kind, title, GUID, class, grid size, spacing,
                          dtype, label numbers / names / sizes, voxel-count self-check,
                          output file, status, error text
    export_log.txt        what happened, including full Python tracebacks of any failure

Parameters (edit the block "USER SETTINGS" below)
    OUTPUT_DIR                 folder to write into; "" opens a folder-chooser dialog
    EXPORT_CHANNELS / EXPORT_ROIS / EXPORT_MULTIROIS
    INCLUDE_NON_REPRESENTABLE  True (default) also exports objects Dragonfly marks as not
                               representable. In sessions read with the open-source reader
                               these were the hidden undo buffers AND the label frames of the
                               Segmentation Wizard; the latter are annotation and must not be
                               lost. False lists such objects as "skipped".
                               Whether Dragonfly returns such objects at all is NOT KNOWN.
    SKIP_TITLE_PREFIXES        () exports everything; ("undoROI",) leaves out the undo buffers
    TITLE_MUST_CONTAIN         "" exports everything; otherwise only titles containing this text,
                               or any one of several texts if a tuple is given
    COMPRESS_LABELS            True writes ROI / multi-ROI TIFFs with lossless zlib compression
    SKIP_EXISTING              True leaves a file untouched when the manifest of the run before has the same object with the
                               same grid, voxel size, voxel count of every label and names, and an image also the same values
                               (safe to re-run); any other file is written again
                               (since 1.5; before, every existing file was left, also with a former voxel size).
                               Whatever this says, a file that holds an object under a former name goes to _superseded/

How to run
    See the README next to this file (step by step, with what to send back if it fails).

Runtime and size: measured once: 120 objects of a session with a grid of about 0.66 billion
    voxels took about 1 h 50 min and 1.78 GiB; each label image on the full grid took about
    4.5 minutes, during which the Dragonfly window does not repaint. Before compression an object needs
    nx * ny * nz bytes times the bytes per voxel of its data type.

API grounding (Dragonfly object model; source: the method database "method_finder.db" in the
    folder ModelContextProviders/object_model_method_finder_server of a Dragonfly installation,
    tables `methods` and `usages`)
    Managed.getAllInstances() [classmethod] / Managed.getAllInstancesOf(pProgId)
        "Gathers all existing objects of the specified class."  Dragonfly's own code calls
        ors.Channel.getAllInstances() (OrsImageProcessing/imageprocessinghelperclass.py).
    Managed.getTitle(), Managed.getGUID(), Managed.getClassName(), Managed.getIsRepresentable()
    StructuredGrid.getXSize() / getYSize() / getZSize() / getTSize()      ("expressed in pixels")
    StructuredGrid.getXSpacing() / getYSpacing() / getZSpacing()
        The unit is not stated in the docstrings. ASSUMED metres, because the session XML stores
        spacings in metres. The macro writes the raw numbers.
    Channel.getNDArray(timestep)      numpy array; Dragonfly's code indexes it [z, y, x]
        (OrsHelpers/cellposehelper.py: getNDArray()[0, :, :]; OrsHelpers/distancemaphelper.py
        passes dx=(getZSpacing(), getYSpacing(), getXSpacing()) with it). Channel has no
        getAsNDArray in the database.
    Channel.getDataType(), Channel.getTypeDescription(), Channel.getSlope(), Channel.getOffset()
    ROI.getAsNDArray(timestep), MultiROI.getAsNDArray(timestep)   "Get a numpy nd array representation"
        Only the signatures were found, no call on a ROI / multi-ROI in Dragonfly's own code,
        so a fallback is provided:
    StructuredGrid.getAsChannel(inOutStructuredGrid, IProgress)
        "If the source structured grid is a Volume ROI the channel output data type is UNSIGNED
        CHAR. A value of 1 is written where a label exist ... 0 otherwise"; for a MultiROI the
        data type follows the number of labels. Then Channel.getNDArray(0); the temporary
        channel is removed with deleteObject() (used that way in Dragonfly's own code).
    ROI.getTotalVoxelCount(), ROI.getLabel()
    MultiROI.getLabelCount(), MultiROI.getLabelName(label), MultiROI.getLabelSize(pLabel),
    MultiROI.getTotalVoxelCount()
    tifffile is present in Dragonfly's bundled Python (Python_env/Lib/site-packages/tifffile).
    These names can differ between Dragonfly versions; an AttributeError naming a method is the
    expected symptom.

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import csv
import json
import os
import re
import time
import traceback

import numpy as np
import tifffile

# ============================================================================ USER SETTINGS
OUTPUT_DIR = r""                    # a folder on a local disk; "" = ask with a dialog
EXPORT_CHANNELS = True
EXPORT_ROIS = True
EXPORT_MULTIROIS = True
INCLUDE_NON_REPRESENTABLE = True
SKIP_TITLE_PREFIXES = ()            # e.g. ("undoROI",) to leave out Dragonfly's undo buffers
TITLE_MUST_CONTAIN = ""
COMPRESS_LABELS = True
SKIP_EXISTING = True
# ============================================================================

MANIFEST_NAME = "export_manifest.csv"
LOG_NAME = "export_log.txt"
MANIFEST_COLUMNS = [
    "kind", "index", "title", "guid", "class_name", "is_representable",
    "nx", "ny", "nz", "nt", "spacing_x", "spacing_y", "spacing_z", "spacing_unit_assumed",
    "dtype", "dragonfly_data_type", "dragonfly_type_description", "value_slope", "value_offset",
    "roi_label", "label_count", "label_numbers", "label_names", "label_sizes_dragonfly",
    "total_voxel_count_dragonfly", "nonzero_voxels_in_array", "label_sizes_in_array",
    "counts_match", "array_route", "output_file", "file_bytes", "seconds", "status", "error",
]


# ---------------------------------------------------------------------------- 1. small helpers
def safe_name(title: str, limit: int = 60) -> str:
    """File-system safe version of an object title."""
    return re.sub(r"[^A-Za-z0-9._-]+", "_", title or "untitled").strip("_")[:limit] or "untitled"


class Log:
    """Append-only text log that is also echoed to the console."""

    def __init__(self, path):
        self.path = path

    def __call__(self, text):
        line = time.strftime("%Y-%m-%d %H:%M:%S ") + str(text)
        print(line)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")


# ---------------------------------------------------------------------------- 2. TIFF + manifest (plain Python)
def write_tiff(path, array, spacing_xyz, extra_metadata, compress):
    """Write a (z, y, x) array as TIFF and return the number of bytes written.

    spacing_xyz are the values returned by Dragonfly (ASSUMED metres). X/Y go to the standard
    resolution tags as pixels per centimetre; everything, including Z, goes to the
    ImageDescription tag as JSON so that no reader has to guess.
    BigTIFF is used when the array is larger than about 3.9 GB (classic TIFF limit is 4 GB).
    """
    sx, sy, sz = (float(v) for v in spacing_xyz)
    description = json.dumps(dict(axes="ZYX", shape=[int(n) for n in array.shape], dtype=str(array.dtype),
                                  spacing_x=sx, spacing_y=sy, spacing_z=sz, spacing_unit_assumed="metre",
                                  **extra_metadata))
    options = dict(bigtiff=array.nbytes > 3_900_000_000, photometric="minisblack",
                   description=description, metadata=None)
    if sx > 0 and sy > 0:
        options.update(resolution=(0.01 / sx, 0.01 / sy), resolutionunit="CENTIMETER")
    # Under another name until it is whole: a file cut short by a full disk, or because Dragonfly was closed, would be left
    # as it is by the next run (SKIP_EXISTING).
    part = path + ".part"
    try:
        try:
            tifffile.imwrite(part, array, **(dict(options, compression="zlib") if compress else options))
        except Exception:                       # compression codec unavailable: fall back to uncompressed
            if not compress:
                raise
            tifffile.imwrite(part, array, **options)
        os.replace(part, path)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return os.path.getsize(path)


def set_former_names_aside(out_dir, rows, log):
    """Move the TIFFs of an earlier run that hold an object of this run under another name to _superseded/, and return their number. The name holds
    the place of the object in the list and its title, and both change when an object is loaded, removed or renamed: the former file, perhaps with a
    former voxel size, stayed beside the new one up to 1.4.2 (known issue 497). Files without a row are named and left."""
    now = {r["output_file"] for r in rows if r["output_file"]}
    here = {(r["kind"], str(r["guid"])[:8]) for r in rows if r["status"] in ("exported", "skipped (file exists)")}
    moved, others = [], []
    for name in sorted(os.listdir(out_dir)):
        made = re.fullmatch(r"(channel|roi|multiroi)_\d{3,}_.*_([^_]{1,8})\.tif", name)
        if not made or name in now:
            continue
        if (made[1], made[2]) not in here:
            others.append(name)
            continue
        aside = os.path.join(out_dir, "_superseded", time.strftime("%Y%m%dT%H%M%S__") + name)
        os.makedirs(os.path.dirname(aside), exist_ok=True)
        try:
            os.replace(os.path.join(out_dir, name), aside)
            moved.append(name)
        except OSError as err:                      # open in another program
            log(f"WARNING: {name} is of an earlier run and could not be moved to _superseded/ ({err}): do not use it")
    if moved:
        log(f"{len(moved)} file(s) of an earlier run hold objects of this run under another name; they are now in _superseded/: {', '.join(moved)}")
    if others:
        log(f"WARNING: {len(others)} TIFF(s) in the folder are in no row of {MANIFEST_NAME}: this run could not tell that they hold an object as it is now. Look what they are before you use them: {', '.join(others)}")
    return len(moved)


def write_manifest(path, rows):
    """Write the manifest CSV (rewritten after every object so that a crash loses nothing)."""
    with open(path + ".part", "w", newline="", encoding="utf-8") as fh:       # the former one stays whole until the new one is
        writer = csv.DictWriter(fh, fieldnames=MANIFEST_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    os.replace(path + ".part", path)


def read_manifest(path):
    """{(kind, guid): row} of the run before in the same folder, {} if there is none or it cannot be read."""
    limit = csv.field_size_limit(2 ** 31 - 1)    # a cell holds the names of all labels, with some thousand labels more than the 131072 characters
    try:                                         # that Python reads: the manifest then counted as missing (known issue 506)
        with open(path, newline="", encoding="utf-8") as fh:
            return {(r["kind"], r["guid"]): r for r in csv.DictReader(fh)}
    except (OSError, KeyError, ValueError, csv.Error):
        return {}
    finally:
        csv.field_size_limit(limit)


SAME_GRID = ("title", "output_file", "nx", "ny", "nz", "nt", "spacing_x", "spacing_y", "spacing_z")
CHECKED = ("dtype", "array_route", "file_bytes")            # empty in a manifest whose counts were lost by a second run before 1.5


def same_values(path, array):
    """True when the TIFF at `path` holds exactly this (z, y, x) array; read plane by plane, so that a large image is not in memory twice."""
    try:
        with tifffile.TiffFile(path) as tif:
            if len(tif.pages) != len(array):
                return False
            for page, plane in zip(tif.pages, array):
                stored = page.asarray()
                if (stored.dtype, stored.shape) != (plane.dtype, plane.shape) or stored.tobytes() != plane.tobytes():      # bytes: NaN equals NaN
                    return False
        return True
    except Exception:                           # not a whole TIFF: it is written again
        return False


def still_valid(before, row, path, obj):
    """True when the file at `path` was written for this object as it is now: the run before says so, and the size on disk is the one it wrote.
    The values of an image are compared with those in the file. Of a label image only the sizes are, so that an
    interrupted export is resumed quickly: a change that keeps the number of voxels of every label, such as an object that was moved, is not seen."""
    if not before or before["status"] not in ("exported", "skipped (file exists)") or not all(before.get(k) for k in CHECKED):
        return False
    if before["file_bytes"] != str(os.path.getsize(path)) or any(before[k] != ("" if row[k] is None else str(row[k])) for k in SAME_GRID):
        return False
    if row["kind"] == "channel":
        return (before["value_slope"], before["value_offset"]) == (str(obj.getSlope()), str(obj.getOffset())) \
            and same_values(path, _as_zyx(obj.getNDArray(0), row))
    if before["total_voxel_count_dragonfly"] != str(obj.getTotalVoxelCount()):
        return False
    if row["kind"] != "multiroi":
        return True
    numbers = json.loads(before["label_numbers"])
    return (before["label_count"] == str(obj.getLabelCount())
            and json.loads(before["label_names"]) == {str(n): obj.getLabelName(n) for n in numbers}
            and json.loads(before["label_sizes_dragonfly"]) == {str(n): int(obj.getLabelSize(n)) for n in numbers})


def take_over(before, row):
    """Fill the row of a file that is left as it is with the counts and names of the run that wrote it."""
    row.update({k: v for k, v in before.items() if k in row and row[k] == "" and k != "error"})
    row["counts_match"] = {"True": True, "False": False}.get(row["counts_match"], "")
    row["status"] = "skipped (file exists)"


def keep_other_part(before, row, out_dir, obj):
    """For an object that the settings of this run leave out: when an earlier run exported it into the same folder and it has not changed since,
    its row stays in the manifest, and this returns True. So does the row of an error. Up to 1.4.2 an export in parts deleted the rows of the parts before (known issue 506)."""
    if (before or {}).get("status") == "ERROR":                # the export as a whole is not complete, whatever this part does
        row.update(status="ERROR", error=before["error"])
        return True
    name = (before or {}).get("output_file")
    path = os.path.join(out_dir, name or "")
    if not name or not os.path.isfile(path) or not still_valid(before, dict(row, output_file=name), path, obj):
        return False
    row["output_file"] = name
    take_over(before, row)
    return True


# ---------------------------------------------------------------------------- 3. Dragonfly object model (run inside version 2027.1.0.2243 only)
def _load_object_model():
    """Return Dragonfly's `ors` module (ORSModel.ors). Only available inside Dragonfly."""
    try:
        from ORSModel import ors
        return ors
    except Exception:
        import ORSModel
        return ORSModel.ors


def _common_fields(obj):
    """Title, identifier and grid of any structured-grid object."""
    return dict(title=obj.getTitle(), guid=obj.getGUID(), class_name=obj.getClassName(),
                is_representable=bool(obj.getIsRepresentable()),
                nx=obj.getXSize(), ny=obj.getYSize(), nz=obj.getZSize(), nt=obj.getTSize(),
                spacing_x=obj.getXSpacing(), spacing_y=obj.getYSpacing(), spacing_z=obj.getZSpacing(),
                spacing_unit_assumed="metre")


def _as_zyx(array, row):
    """Check that an array returned by Dragonfly is (z, y, x) for the object's grid."""
    array = np.asarray(array)
    expected = (row["nz"], row["ny"], row["nx"])
    if array.shape != expected:
        raise ValueError(f"array shape {array.shape} is not (nz, ny, nx) = {expected}")
    return array


def _labels_as_array(obj, row, log):
    """ROI or MultiROI -> numpy label array, first by getAsNDArray(0), else through a temporary channel."""
    try:
        array = _as_zyx(obj.getAsNDArray(0), row)
        row["array_route"] = "getAsNDArray"
        return array
    except Exception:
        log("   getAsNDArray(0) failed, trying getAsChannel; traceback follows\n" + traceback.format_exc())
    temp = obj.getAsChannel(None, None)
    try:
        array = np.array(_as_zyx(temp.getNDArray(0), row), copy=True)
        row["array_route"] = "getAsChannel+getNDArray"
        return array
    finally:
        temp.deleteObject()


def export_channel(obj, row, path, log):
    """Image channel: stored values, unchanged."""
    row.update(dragonfly_data_type=obj.getDataType(), dragonfly_type_description=obj.getTypeDescription(),
               value_slope=obj.getSlope(), value_offset=obj.getOffset())
    array = _as_zyx(obj.getNDArray(0), row)
    row.update(dtype=str(array.dtype), array_route="getNDArray")
    row["file_bytes"] = write_tiff(path, array, (row["spacing_x"], row["spacing_y"], row["spacing_z"]),
                                   dict(kind="channel", title=row["title"], guid=row["guid"],
                                        value_slope=row["value_slope"], value_offset=row["value_offset"]), False)


def export_roi(obj, row, path, log):
    """ROI: 0/1 mask, with Dragonfly's voxel count as a self-check."""
    row.update(roi_label=obj.getLabel(), total_voxel_count_dragonfly=obj.getTotalVoxelCount())
    array = (_labels_as_array(obj, row, log) != 0).astype(np.uint8)
    row.update(dtype=str(array.dtype), nonzero_voxels_in_array=int(np.count_nonzero(array)))
    row["counts_match"] = row["nonzero_voxels_in_array"] == row["total_voxel_count_dragonfly"]
    row["file_bytes"] = write_tiff(path, array, (row["spacing_x"], row["spacing_y"], row["spacing_z"]),
                                   dict(kind="roi", title=row["title"], guid=row["guid"]), COMPRESS_LABELS)


def export_multiroi(obj, row, path, log):
    """Multi-ROI: label image, with Dragonfly's per-label sizes as a self-check."""
    count = obj.getLabelCount()
    row.update(label_count=count, total_voxel_count_dragonfly=obj.getTotalVoxelCount())
    array = _labels_as_array(obj, row, log)
    if not np.issubdtype(array.dtype, np.integer):
        raise ValueError(f"label array has non-integer dtype {array.dtype}")
    values, counts = np.unique(array, return_counts=True)
    in_array = {int(v): int(c) for v, c in zip(values, counts) if v != 0}
    # Label numbers: 1..LabelCount (0 = unlabelled). In sessions read with the open-source
    # reader every multi-ROI used only numbers in that range. Numbers found in the exported
    # array are added as well, so nothing depends on that being general.
    numbers = sorted(set(range(1, count + 1)) | set(in_array))
    names = {n: obj.getLabelName(n) for n in numbers}
    sizes = {n: int(obj.getLabelSize(n)) for n in numbers}
    row.update(label_numbers=json.dumps(numbers), label_names=json.dumps(names),
               label_sizes_dragonfly=json.dumps(sizes))
    row.update(dtype=str(array.dtype), nonzero_voxels_in_array=int(sum(in_array.values())),
               label_sizes_in_array=json.dumps(in_array))
    row["counts_match"] = (row["nonzero_voxels_in_array"] == row["total_voxel_count_dragonfly"]
                           and all(in_array.get(n, 0) == sizes[n] for n in numbers))
    row["file_bytes"] = write_tiff(path, array, (row["spacing_x"], row["spacing_y"], row["spacing_z"]),
                                   dict(kind="multiroi", title=row["title"], guid=row["guid"], label_names=names),
                                   COMPRESS_LABELS)


def choose_output_dir():
    """OUTPUT_DIR, or a folder chosen in a dialog when OUTPUT_DIR is empty."""
    if OUTPUT_DIR:
        return OUTPUT_DIR
    from PyQt6.QtWidgets import QFileDialog      # Dragonfly's object model is built on PyQt6
    folder = QFileDialog.getExistingDirectory(None, "Choose the folder for the exported TIFF files")
    if not folder:
        raise RuntimeError("No output folder chosen. Set OUTPUT_DIR at the top of the macro and run again.")
    return folder


def run():
    """Export every object of the loaded session; returns the manifest rows."""
    ors = _load_object_model()
    out_dir = choose_output_dir()
    os.makedirs(out_dir, exist_ok=True)
    log = Log(os.path.join(out_dir, LOG_NAME))
    log(f"export started; output folder {out_dir}; numpy {np.__version__}; tifffile {tifffile.__version__}")
    jobs = [(EXPORT_CHANNELS, "channel", ors.Channel, export_channel), (EXPORT_ROIS, "roi", ors.ROI, export_roi),
            (EXPORT_MULTIROIS, "multiroi", ors.MultiROI, export_multiroi)]
    manifest = os.path.join(out_dir, MANIFEST_NAME)
    earlier = read_manifest(manifest)            # of the run before: its counts are kept for the files that are left as they are
    rows = []
    for wanted, kind, cls, exporter in jobs:
        if not wanted and not any(k == kind for k, _guid in earlier):
            continue
        objects = list(cls.getAllInstances())
        if wanted:
            log(f"{kind}: {len(objects)} object(s) found")
        for index, obj in enumerate(objects):
            row = dict.fromkeys(MANIFEST_COLUMNS, "")
            row.update(kind=kind, index=index)
            started = time.time()
            try:
                row.update(_common_fields(obj))
                if not wanted:                                             # only what an earlier part of the export wrote
                    if not keep_other_part(earlier.get((kind, str(row["guid"]))), row, out_dir, obj):
                        continue
                elif not row["is_representable"] and not INCLUDE_NON_REPRESENTABLE:
                    row["status"] = "skipped (not representable)"
                elif SKIP_TITLE_PREFIXES and (row["title"] or "").startswith(tuple(SKIP_TITLE_PREFIXES)):
                    row["status"] = "skipped (title prefix)"
                elif TITLE_MUST_CONTAIN and not any(
                        t in (row["title"] or "")
                        for t in ((TITLE_MUST_CONTAIN,) if isinstance(TITLE_MUST_CONTAIN, str) else TITLE_MUST_CONTAIN)):
                    row["status"] = "skipped (title filter)"
                elif row["nt"] != 1:
                    row["status"] = "skipped (time series, not handled)"
                else:
                    name = f"{kind}_{index:03d}_{safe_name(row['title'])}_{row['guid'][:8]}.tif"
                    path = os.path.join(out_dir, name)
                    row["output_file"] = name
                    before = earlier.get((kind, str(row["guid"])))
                    if SKIP_EXISTING and os.path.exists(path) and still_valid(before, row, path, obj):
                        take_over(before, row)
                    else:
                        if SKIP_EXISTING and os.path.exists(path):
                            log(f"   {name}: written again, because the manifest does not say that the file holds the object as it is now")
                        exporter(obj, row, path, log)
                        row["status"] = "exported"
                if row["status"].startswith(("skipped (title ", "skipped (not representable")):
                    keep_other_part(earlier.get((kind, str(row["guid"]))), row, out_dir, obj)
            except Exception as err:
                if not wanted:
                    continue
                row["status"] = "ERROR"
                row["error"] = f"{type(err).__name__}: {err}"
                log(f"ERROR on {kind} #{index} ({row.get('title')!r}); traceback follows\n" + traceback.format_exc())
            row["seconds"] = round(time.time() - started, 1)
            rows.append(row)
            done = {(r["kind"], str(r["guid"])) for r in rows}             # rewritten after every object; what this run has not reached keeps its former row
            write_manifest(manifest, rows + [r for k, r in earlier.items() if k not in done])
            log(f"   {kind} #{index} {row.get('title')!r}: {row['status']}"
                + (f", counts_match={row['counts_match']}" if row.get("counts_match") != "" else ""))
    write_manifest(manifest, rows)                                         # the objects of this session only
    set_former_names_aside(out_dir, rows, log)
    n_err = sum(r["status"] == "ERROR" for r in rows)
    n_kept = sum(r["status"] == "skipped (file exists)" for r in rows)
    n_exp = sum(r["status"] == "exported" for r in rows)
    n_bad = sum(r.get("counts_match") is False for r in rows)
    log(f"export finished: {n_exp} exported, {n_err} error(s), {n_bad} voxel-count mismatch(es), "
        + (f"{n_kept} file(s) of an earlier run left as they are, " if n_kept else "") +
        f"{len(rows)} object(s) listed in {MANIFEST_NAME}")
    return rows


# The export starts only when the file is executed with __name__ == "__main__". The command in
# the README passes that name explicitly:
#     exec(open(path, encoding="utf-8").read(), {"__name__": "__main__"})
# What __name__ is in Dragonfly's console by default is NOT KNOWN, hence the explicit dictionary.
# Importing the file from ordinary Python (for tests) does not start the export.
if __name__ == "__main__":
    run()
