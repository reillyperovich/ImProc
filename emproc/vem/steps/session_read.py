# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.vem.steps.session_read -- read a Dragonfly session with open-source Python only, list what it
contains and validate the decoding. Dragonfly is not needed and is never started.

Purpose
    1. Index the CAIFZ container (emproc.vem.caifz.index_caifz_records) and assign every binary
       record to the XML element that owns it.
    2. Decode every image channel (CxvChannel), ROI (CxvVolume_ROI) and multi-ROI
       (CxvLabeledMultiROI). ROIs and multi-ROIs are decoded to run tables; nothing is kept in
       memory longer than needed and NO voxel data are written unless an export is requested.
    3. Report validation evidence (see "Checks"). The format is described in emproc.vem.caifz.
    4. Optionally export chosen objects to TIFF under work_dir, in exactly the file layout that
       the Dragonfly export macro produces, so both can be compared by the step
       `export_compare`. Every exported file is read back with two readers (since 1.4.1).

Checks (written to reader_validation_<tag>.csv; kind = "hard", "control" or "not applicable")
    hard     structural facts that must hold or the decoding is wrong: the record walk ends at
             the last byte of the file; number of records == sum of _dataRecordCount in the XML;
             every array object has record length == <size> * item size; every channel record
             has the bytes of nx*ny*nz voxels; every ROI / multi-ROI passes the run-table checks of
             emproc.vem.caifz (for multi-ROIs these include: live runs sum to the XML attribute
             TotalLabelSize); since 1.5 the label of every run is the one of the lists that the file keeps for
             each label. Any failed hard check makes the step return 1.
             If the record walk itself fails (for example on a truncated file) that is recorded
             as a failed hard check, the tables are still written, and the step returns 1.
    control  evidence for the voxel layout (x fastest, then y, then z), each with a deliberately
             wrong layout (x and y swapped) as the control:
               channel:   correlation between neighbouring voxels along y collapses when swapped;
               ROI:       mean image grey level inside minus outside the ROI;
               multi-ROI: fraction of image variance explained by the labels (eta squared).
             And, where the session stores volumes measured for the labels of a multi-ROI (since 1.5): each must be the
             number of decoded voxels times the voxel volume. This tests the voxel size and the labels. It fails when all volumes
             differ by one factor. When single labels differ it is not applicable, with a WARNING: they were edited after the
             measurement, or are read wrongly.
             Controls are reported with a heuristic verdict (assumed layout at least 3x stronger
             than the swapped one, or correlation at least 0.2 higher). They need nx != ny.
             A control fails when the swapped layout fits better. It decides nothing, and is written as not
             applicable, when the assumed one fits better but not clearly (since 1.4.1), and when the swapped one is
             better by no more than chance: image nearly as high as wide, region without contrast, plain noise (since 1.5);
             for a region, chance is measured: its contrast at all other places of the plane.
             What a failed control does is set by session_read.controls:
               enforce (default since 1.2.0)  the step returns 1 after the tables are written;
               report                          the control is written and counted, and the return
                                               value is not changed (the behaviour of 1.1.0: the
                                               verdict depends on image content).
             With export_titles also (since 1.4.1): every title is found, and every file read back with
             tifffile and with Pillow holds the voxels that were decoded. Where Pillow cannot be used (not
             installed, or no such pixel type), the row says so.
    not applicable  a control that cannot be computed (a constant image has no correlation; an image with
             nx == ny cannot tell x and y apart; no image on the grid of the labels; a region that fills its
             slices has no outside); recorded as such with the reason, counted neither as passed nor as failed.
             A session on which no control at all could be made, or none was decisive, gets a WARNING (since 1.4.1), and the step
             ends as NOT DECIDED, exit code 1, unless session_read.controls is report (since 1.5).
    NOT covered here: agreement with what Dragonfly itself exports (orientation conventions,
             ValueSlope / ValueOffset). That needs the export made by the macro; see the step
             `export_compare`.

Inputs (configuration)
    session.path, session.tag     the session file and the short name used in output file
                                  names (or --session / --tag on the command line)
    session_read.label_controls   optional, default 3: number of largest ROIs used for the ROI
                                  control
    session_read.controls         optional, default enforce: enforce = a failed control makes the
                                  step return 1; report = it is written and counted only (1.1.0)
    session_read.export_titles    optional; object titles (exact match) to export as TIFF +
                                  export_manifest.csv into <work_dir>/session_read/export_<tag>/
    session_read.macro_file       optional; path of the Dragonfly export macro whose TIFF
                                  writer is reused. Default: macros/emproc/
                                  dragonfly_export_session.py of the repository, else
                                  the copy installed with the package (improc.resources).
Outputs (<work_dir>/session_read/)
    session_objects_<tag>.csv     one row per channel, ROI and multi-ROI label: cls, title, guid,
                                  nx, ny, nz, spacing_x/y/z_nm, representable, label, name, runs,
                                  voxels, z_first, z_last (0-based slices); a label with a name and without
                                  voxels has a row with 0 voxels (since 1.5)
    reader_validation_<tag>.csv   check, kind, value, expected, passed, note
    export_<tag>/                 only with export_titles: one TIFF per object + export_manifest.csv;
                                  TIFFs of an earlier run go to its _superseded/ (since 1.5)
How to run
    python -m emproc.vem --config <yaml> --steps session-read
    python -m emproc.vem --config <yaml> --steps session-read --session <other.ORSSession> --tag other
Runtime: every channel, ROI and multi-ROI is decoded once, so time scales with the decoded size
    of the session. Memory: one decoded image channel per distinct grid is kept for the
    controls, plus about 3 bytes per voxel while a label volume is painted.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import csv
import importlib.util
import json
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd

from emproc import readback
from emproc.outputs import move_aside
from emproc.vem import caifz
from emproc.vem.steps import NOT_DECIDED
from improc import provenance as _prov   # embedding outcome of exported TIFFs (docs/PROVENANCE.md)

ARRAY_ITEM_BYTES = {"CxvArrayDouble": 8, "CxvArrayUnsignedLong": 4, "CxvArrayFloat": 4, "CxvArrayBool": 1}
OBJECT_COLUMNS = ["cls", "title", "guid", "nx", "ny", "nz", "spacing_x_nm", "spacing_y_nm", "spacing_z_nm",
                  "representable", "label", "name", "runs", "voxels", "z_first", "z_last"]
# When a layout control decides nothing (see `control` in run). A wrong order is far beyond these limits: a neighbour correlation of 0.5 to 1
# against about 0, a region of several tenths of the standard deviation against about 0.
CHANCE_SD = 4.0                # standard errors that the value of a wrong order stays within: of a correlation 1 / sqrt(pixels), of a region chance_contrast()
ALIKE_CORRELATION = 0.02       # correlations of both orders that are so near say nothing
CHANCE_CONTRAST = 0.05         # inside minus outside, as a share of the standard deviation of the image; its square for the explained variance
ALIKE = 0.10                   # relative, for the two controls with labels
LEFT_BY_LINES = 1 / 3            # of the value of the swapped order: less than this is left when whole rows and columns made it
HIDDEN = 1.5                    # times the limit of chance: a wrong order that the image as it is does not show must stand out more
SECOND_LOOK = 32                # slices at most in the look without lines and edges, which is slow
LINE_OUTSIDE = 0.1              # share of a line that must lie outside a region for a median without the region
STRIPS = 2.0                    # times the borders of the other order: the regions fall into strips
MOST_TOGETHER = 100            # regions that are judged together when one alone does not decide
CHECK_COLUMNS = ["check", "kind", "value", "expected", "passed", "note"]
EXPORT_KINDS = {caifz.CLASS_CHANNEL: "channel", caifz.CLASS_ROI: "roi", caifz.CLASS_MULTIROI: "multiroi"}


def ncorr(a: np.ndarray, b: np.ndarray) -> float:
    """Pearson correlation computed with element-wise operations only (no BLAS call)."""
    a = a.astype(np.float64).ravel()
    b = b.astype(np.float64).ravel()
    a -= a.mean()
    b -= b.mean()
    den = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / den) if den > 0 else float("nan")


def label_table(begin: np.ndarray, end: np.ndarray, label: np.ndarray) -> list[tuple[int, int, int, int, int]]:
    """(label, runs, voxels, first voxel, last voxel) of every label, in the order of the numbers. The runs are sorted once; up to 1.4.2 all
    of them were searched once per label, which took minutes for an image of some thousand labels."""
    if not len(begin):
        return []
    order = np.argsort(label, kind="stable")
    numbers, starts = np.unique(label[order], return_index=True)
    b, e = begin[order], end[order]
    return list(zip(*(a.tolist() for a in (numbers, np.diff(np.append(starts, len(b))), np.add.reduceat(e - b + 1, starts),
                                           np.minimum.reduceat(b, starts), np.maximum.reduceat(e, starts)))))


def eta_squared(image: np.ndarray, labels: np.ndarray) -> float:
    """Fraction of the image variance explained by a label image (0 = none, 1 = all)."""
    top = int(labels.max()) + 1
    n, s = np.zeros(top, dtype=np.int64), np.zeros(top)
    for lab, val in zip(labels, image):                  # slice by slice since 1.5: the whole image in 64 bits took 8 bytes per voxel, twice
        n += np.bincount(lab.ravel(), minlength=top)
        s += np.bincount(lab.ravel(), weights=val.ravel(), minlength=top)
    keep = n > 0
    grand = s.sum() / n.sum()
    between = float((n[keep] * (s[keep] / n[keep] - grand) ** 2).sum())
    total = sum(float(((val.astype(np.float64) - grand) ** 2).sum()) for val in image)
    return between / total if total > 0 else float("nan")


def contrast(image: np.ndarray, begin: np.ndarray, end: np.ndarray, swapped: bool, most: int | None = None) -> tuple[float, float] | None:
    """(mean grey value inside minus outside of a region, standard deviation of its middle slice), over the slices that the region reaches.
    swapped: its runs are laid out as if x and y were exchanged. None when nothing is inside or nothing outside. Works in the box around the
    region, slice by slice (since 1.5; before, several copies of the whole image were held)."""
    nz, ny, nx = image.shape
    box, (z0, y0, x0) = caifz.runs_in_box(begin, end, (ny, nx, nz) if swapped else (nx, ny, nz))
    if swapped:
        box, y0, x0 = box.transpose(0, 2, 1), x0, y0
    slices = [z for z in range(len(box)) if box[z].any()]
    if most:                                             # evenly spread ones, for the second look of a layout control
        slices = slices[::max(1, -(-len(slices) // most))]
    inside = total = 0.0
    n_in = 0
    for z in slices:
        whole = image[z0 + z]
        inside += float(whole[y0:y0 + box.shape[1], x0:x0 + box.shape[2]][box[z]].sum(dtype=np.float64))
        total += float(whole.sum(dtype=np.float64))
        n_in += int(np.count_nonzero(box[z]))
    n_out = len(slices) * ny * nx - n_in
    if not n_in or not n_out:                            # no difference, and no failure (since 1.4.1)
        return None
    return inside / n_in - (total - inside) / n_out, float(image[z0 + slices[len(slices) // 2]].std())


def chance_contrast(image: np.ndarray, begin: np.ndarray, end: np.ndarray, side: int = 256, most: int = 32) -> float:
    """The contrast that the outline of a region, laid out with x and y exchanged, has by chance in this image: the standard deviation of its
    contrast over all places in the plane to which it can be shifted. The texture of the image and the size of the region enter by themselves. The
    grey levels inside and outside are first set to one mean, so that a region that does stand out does not count as chance. Known
    issue 507: up to 1.4.2 no such limit, then a fixed share of the standard deviation, which small regions pass by luck.
    Calculated on at most `most` slices, reduced to at most `side` columns; in an image of even texture fewer slices give a larger value."""
    nz, ny, nx = image.shape
    box, (z0, x0, y0) = caifz.runs_in_box(begin, end, (ny, nx, nz))
    box = box.transpose(0, 2, 1)
    slices = [z for z in range(len(box)) if box[z].any()]
    slices = slices[::max(1, -(-len(slices) // most))]
    k = max(1, -(-max(ny, nx) // side))
    rows, cols = -(-ny // k), -(-nx // k)

    def reduced(plane):                                  # sums of k x k pixels
        full = np.zeros((rows * k, cols * k))
        full[:ny, :nx] = plane
        return full.reshape(rows, k, cols, k).sum(axis=(1, 3))
    grey, mask = [], []
    for z in slices:
        inside = np.zeros((ny, nx))
        inside[y0:y0 + box.shape[1], x0:x0 + box.shape[2]] = box[z]
        plane = image[z0 + z].astype(np.float64)
        within = inside > 0
        for part in (within, ~within):
            if part.any():
                plane[part] -= plane[part].mean()
        grey.append(reduced(plane) / k ** 2)                 # their mean: the sum of the products below is then one over pixels
        mask.append(reduced(inside))
    summed = sum(np.fft.irfft2(np.conj(np.fft.rfft2(m)) * np.fft.rfft2(g), s=(rows, cols)) for g, m in zip(grey, mask))
    n_in = sum(m.sum() for m in mask)
    return float(summed.std()) * (1 / n_in + 1 / max(1.0, len(slices) * ny * nx - n_in))


class Levelled:
    """An image without what whole rows and whole columns have in common: each slice minus the median of each row, then of each column. A bright edge
    of resin, the black padding of an aligned stack, shading and scan lines go; cells and texture stay. In the wrong order of x and y a row of the
    image becomes a column, so such lines and edges can make that order look better by themselves (known issue 541). Slice by slice, when it is asked for."""

    def __init__(self, image, begin=None, end=None):
        """begin, end: the runs of a region. As it lies with x and y exchanged, it does not count in the medians of lines that also have an outside: a
        large region would else be taken for a line itself."""
        self.image, self.shape, self.box = image, image.shape, None
        if begin is not None:
            nz, ny, nx = image.shape
            box, (self.z0, self.x0, self.y0) = caifz.runs_in_box(begin, end, (ny, nx, nz))
            self.box = box.transpose(0, 2, 1)

    def __getitem__(self, z):                              # IndexError after the last slice ends a loop over the slices
        plane = self.image[z].astype(np.float64)
        inside = np.zeros(plane.shape, dtype=bool)
        if self.box is not None and 0 <= z - self.z0 < len(self.box):
            inside[self.y0:self.y0 + self.box.shape[1], self.x0:self.x0 + self.box.shape[2]] = self.box[z - self.z0]
        for axis in (1, 0):
            use = ~(inside & (np.count_nonzero(~inside, axis=axis, keepdims=True) >= LINE_OUTSIDE * plane.shape[axis]))
            if use.all():
                plane -= np.median(plane, axis=axis, keepdims=True)
            else:
                plane -= np.nanmedian(np.where(use, plane, np.nan), axis=axis, keepdims=True)
        return plane


class Unpadded:
    """An image with its padding at the mean grey value of the rest, slice by slice: whole rows and whole columns of one value that reach a side of the image, as
    an aligned stack has them (one in the middle is a flat region, such as empty resin). Such a padding is no texture, but it raises what noise gives by chance to many times the texture (known issue 675)."""

    def __init__(self, image):
        self.image, self.shape = image, image.shape

    @staticmethod
    def padding(plane):
        rows, columns = (np.logical_and.accumulate(flat) | np.logical_and.accumulate(flat[::-1])[::-1] for flat in (np.ptp(plane, axis=1) == 0, np.ptp(plane, axis=0) == 0))
        return rows[:, None] | columns[None, :]

    def __getitem__(self, z):
        plane = self.image[z].astype(np.float64)
        pad = self.padding(plane)
        if pad.any() and not pad.all():
            plane[pad] = plane[~pad].mean()
        return plane


def without_padding(image: np.ndarray, begin: np.ndarray, end: np.ndarray, most: int = 32) -> tuple:
    """(image for the control of this region, whether its padding was replaced): Unpadded, but the image as it is when more than half of the region, or of what is
    around it, would be padding. Then the flat layer is what the region shows: platinum or vacuum above a sample, for example. Looked at on at most `most` slices."""
    nz, ny, nx = image.shape
    box, (z0, y0, x0) = caifz.runs_in_box(begin, end, (nx, ny, nz))
    slices = [z for z in range(len(box)) if box[z].any()]
    n = np.zeros((2, 2), dtype=np.int64)                 # [outside, inside][not padding, padding]
    for z in slices[::max(1, -(-len(slices) // most))]:
        pad, inside = Unpadded.padding(image[z0 + z]), np.zeros((ny, nx), dtype=bool)
        inside[y0:y0 + box.shape[1], x0:x0 + box.shape[2]] = box[z]
        n += [[np.count_nonzero(~inside & ~pad), np.count_nonzero(~inside & pad)], [np.count_nonzero(inside & ~pad), np.count_nonzero(inside & pad)]]
    replace = bool(n[:, 1].any()) and not (n[:, 1] > n[:, 0]).any()
    return (Unpadded(image) if replace else image), replace


def borders(plane: np.ndarray) -> np.ndarray:
    """Neighbouring pixels in a plane that differ: their number, and the same as lines across the whole plane (one level border is 1, however wide it is)."""
    down, across = np.count_nonzero(plane[1:] != plane[:-1]), np.count_nonzero(plane[:, 1:] != plane[:, :-1])
    return np.array([down + across, down / plane.shape[1] + across / plane.shape[0]], dtype=float)


def shape_of_region(shape, begin, end, most: int = 32) -> tuple[float, float]:
    """Borders of a region in the assumed order of x and y over those in the exchanged one. Read in the wrong order, a region falls into thin strips and
    has many more borders, whatever the grey values are (known issue 545). Far below 1: the assumed order is right; far above 1: the exchanged one. Two
    ways to count, the smaller ratio first: a level layer in a wide image, or small regions, mislead one of them, but not both."""
    nz, ny, nx = shape
    total = [np.zeros(2), np.zeros(2)]
    for swapped in (False, True):
        box, (_z0, y0, x0) = caifz.runs_in_box(begin, end, (ny, nx, nz) if swapped else (nx, ny, nz))
        slices = [z for z in range(len(box)) if box[z].any()]
        for z in slices[::max(1, -(-len(slices) // most))]:
            plane = np.zeros((nx, ny) if swapped else (ny, nx), dtype=bool)      # not the box alone: the border of the image is none of the region
            plane[y0:y0 + box.shape[1], x0:x0 + box.shape[2]] = box[z]
            total[swapped] += borders(plane)
    return ratios(*total)


def ratios(assumed: np.ndarray, swapped: np.ndarray) -> tuple[float, float]:
    """(smaller, larger) ratio of the two counts of borders(); 1, 1 when there is no border."""
    if not assumed.any() or not swapped.any():
        return 1.0, 1.0
    return float((assumed / swapped).min()), float((assumed / swapped).max())


def joined(runs: list[tuple[np.ndarray, np.ndarray]]) -> tuple[np.ndarray, np.ndarray]:
    """The runs of several regions as those of one region: sorted, and joined where regions overlap or touch."""
    begin, end = (np.concatenate([r[i] for r in runs]).astype(np.int64) for i in (0, 1))
    order = np.argsort(begin, kind="stable")
    begin, end = begin[order], np.maximum.accumulate(end[order])
    new = np.flatnonzero(np.r_[True, begin[1:] > end[:-1] + 1])
    return begin[new], end[np.r_[new[1:] - 1, len(end) - 1]]


def say_order_not_confirmed(cfg) -> None:
    """One WARNING of a later step (morpho, traced, mesh) when the last session-read of this session did not end well: shapes, areas and numbers of objects rest on
    the order of x and y that it tests (known issue 664). Silent when session-read was not run: its documents say that it comes first."""
    try:
        table = pd.read_csv(Path(cfg.work_dir) / "session_read" / f"reader_validation_{cfg.session_tag}.csv")
        order = table[table["check"].astype(str).str.contains("vs swapped") & (table["kind"] == "control")]
        failed = table[~table["passed"].astype(str).str.lower().eq("true")]
    except (OSError, ValueError, KeyError):
        return
    if len(failed) or not len(order):
        why = (f"{len(failed)} check(s) of session-read failed ({str(failed['check'].iloc[0])[:120]})" if len(failed) else
               "no control of session-read showed that the order of x and y is right")
        print(f"WARNING: {why}. The results of this step rest on the order of x and y and can be wrong; look at reader_validation_{cfg.session_tag}.csv first")


def load_macro(cfg):
    """Import the Dragonfly export macro as a module, to reuse its TIFF writer (one file layout).
    Default: macros/emproc/dragonfly_export_session.py of the repository, else the copy installed with the
    package (improc.resources)."""
    from improc import resources as _rs
    rel = "macros/emproc/dragonfly_export_session.py"
    macro = cfg.get("session_read", "macro_file") or _rs.find(rel) or _rs.candidates(rel)[0]
    if not Path(macro).is_file():
        raise FileNotFoundError(f"export macro not found: {macro} (set session_read.macro_file)")
    spec = importlib.util.spec_from_file_location("dragonfly_export_session", macro)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def readback_error(path, arr: np.ndarray) -> str:
    """'' when two readers (tifffile, which wrote the file, and Pillow, emproc.readback) read back every voxel of `arr`, else
    what is wrong. Slice by slice, so that a large volume is not held twice."""
    import tifffile

    def pages():
        with tifffile.TiffFile(path) as tif:
            for page in tif.pages:
                yield page.asarray()

    readers = {"tifffile": pages}
    if not readback.not_read(arr.dtype):
        readers[readback.SECOND_READER] = lambda: readback.second_planes(path, arr.dtype)
    for name, planes in readers.items():
        try:
            n = 0
            for n, plane in enumerate(planes(), start=1):
                if n > len(arr) or plane.dtype != arr.dtype or not np.array_equal(plane, arr[n - 1], equal_nan=arr.dtype.kind == "f"):
                    return f"slice {n - 1} read back with {name} is not the slice that was written"
            if n != len(arr):
                return f"{name} reads {n} slices, {len(arr)} were written"
        except Exception as err:
            return f"{name} cannot read the file back: {type(err).__name__}: {err}"[:200]
    return ""


def set_aside_earlier(exp: Path, written: set) -> list[str]:
    """Move the TIFFs of the export folder that this run did not write to its _superseded/ (known issue 329): they are of another choice of
    objects or of an earlier state of the session, and their voxel size may be another one. Returns those that could not be moved."""
    moved, held = [], []
    for p in sorted(exp.glob("*.tif")):
        if p.name in written:
            continue
        try:
            move_aside(p)
            moved.append(p.name)
        except OSError as err:                       # open in another program
            held.append(p.name)
            print(f"FAILED: {p} is of an earlier run and could not be moved away ({type(err).__name__}): do not use it")
    if moved:
        print(f"WARNING: {len(moved)} TIFF(s) in {exp} are of an earlier run and were not made again: they are now in its folder _superseded/: "
              + ", ".join(moved[:10]) + (f" and {len(moved) - 10} more" if len(moved) > 10 else ""))
    return held


def export_objects(cfg, session, records, objs, export_dir, titles) -> tuple[list, list, list]:
    """Write the chosen objects as TIFF + manifest in the layout of the Dragonfly export macro, and read every file back with
    two readers (since 1.4.1). Returns (titles that no object has, what was wrong with a file, files read back with tifffile only)."""
    mod = load_macro(cfg)
    exp = Path(export_dir)
    exp.mkdir(parents=True, exist_ok=True)
    man, damaged, once, written = [], [], [], set()

    def export(i, o, row):
        """One object: its row of the manifest is filled in, its file written and read back."""
        nx, ny, nz = o["geom"]["n"]
        kind = EXPORT_KINDS[o["cls"]]
        if kind == "channel":
            arr = caifz.read_caifz_channel(session, records, o)
            row.update(dragonfly_data_type=o["obj"].findtext("DataType"), value_slope=o["obj"].findtext("ValueSlope"),
                       value_offset=o["obj"].findtext("ValueOffset"))      # not applied to the voxels
        elif kind == "roi":
            arr = caifz.runs_to_volume(*caifz.read_caifz_roi_runs(session, records, o), 1, (nz, ny, nx))
        else:
            b, e, lab = caifz.read_caifz_multiroi_runs(session, records, o)
            arr = caifz.runs_to_volume(b, e, lab, (nz, ny, nx))
            names = caifz.read_caifz_label_names(session, records, o)
            row.update(label_names=json.dumps(names), label_numbers=json.dumps(sorted(names)))
        sp = [v * 1e-9 for v in o["geom"]["spacing_nm"]]
        name = f"{kind}_{i:03d}_{mod.safe_name(o['title'])}_{o['guid'][:8]}.tif"
        row.update(kind=kind, index=i, title=o["title"], guid=o["guid"] + o["cls"], class_name=o["cls"],
                   nx=nx, ny=ny, nz=nz, nt=1, spacing_x=sp[0], spacing_y=sp[1], spacing_z=sp[2],
                   spacing_unit_assumed="metre", dtype=str(arr.dtype), output_file=name, status="exported",
                   array_route=readback.OWN_READER,
                   nonzero_voxels_in_array=int(np.count_nonzero(arr)))
        row["file_bytes"] = mod.write_tiff(str(exp / name), arr, sp, dict(kind=kind, title=o["title"], guid=o["guid"]),
                                           kind != "channel")
        written.add(name)
        # The export layout keeps a JSON ImageDescription (that of the export macro), which cannot carry the ImProc
        # record safely: embed_tiff leaves the file unchanged and logs the skip, which the run manifest shows in its
        # `embedded` field (docs/PROVENANCE.md). The file is covered by the manifest.
        _prov.embed_tiff(exp / name, "vem", "session-read")
        wrong = readback_error(exp / name, arr)
        if wrong:
            row.update(status="ERROR", error=wrong)
            damaged.append(f"{name}: {wrong}")
            print(f"FAILED: {kind} '{o['title']}' -> {exp / name}: {wrong}")
        else:
            why = readback.not_read(arr.dtype)
            once.extend([f"{name}: {why}"] if why else [])
            print(f"exported {kind} '{o['title']}' -> {exp / name} (read back with tifffile"
                  + (f": identical; {why})" if why else " and Pillow: identical)"))

    for i, o in enumerate(o for o in objs if o["cls"] in EXPORT_KINDS and o["title"] in titles):
        row = dict.fromkeys(mod.MANIFEST_COLUMNS, "")
        row.update(kind=EXPORT_KINDS[o["cls"]], index=i, title=o["title"], guid=o["guid"] + o["cls"], class_name=o["cls"])
        man.append(row)
        try:
            export(i, o, row)
        except Exception as err:            # a file that is open in another program: up to 1.4.1 the export stopped here, and the manifest
            why = f"{type(err).__name__}: {err}"        # and the other files stayed those of the run before (known issue 306)
            row.update(status="ERROR", error=why)
            damaged.append(f"{row['output_file'] or o['title']}: {why}")
            print(f"FAILED: {row['kind']} '{o['title']}': not exported: {why}")
    held = set_aside_earlier(exp, written)
    damaged.extend(f"{name}: of an earlier run, and could not be moved away" for name in held)
    with open(exp / mod.MANIFEST_NAME, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=mod.MANIFEST_COLUMNS)
        w.writeheader()
        w.writerows(man)
    missing = sorted(set(titles) - {r["title"] for r in man})
    if missing:
        print("titles not found in the session:", missing)
    return missing, damaged, once


def run(cfg) -> int:
    """Decode the session, write the object catalogue and the validation table.

    Returns 1 if any hard check failed, or a control failed under session_read.controls: enforce
    (the default); else 0.
    """
    session, tag = cfg.session_path, cfg.session_tag
    out_dir = cfg.out_dir("session_read")
    n_controls = cfg.get("session_read", "label_controls", 3)
    controls_mode = cfg.get("session_read", "controls", "enforce")
    checks: list[dict] = []
    by_shape = False                                       # the shape of a region or label image spoke for the assumed order
    rows: list[dict] = []

    def check(name, kind, value, expected, passed, note=""):
        checks.append(dict(check=name, kind=kind, value=value, expected=expected, passed=bool(passed), note=note))
        print(f"  [{'ok ' if passed else 'FAIL'}] ({kind}) {name}: {value} (expected {expected}) {note}")

    def control(name, assumed, swapped, text, expected, passed, note="", chance=0.0, alike=0.0, levelled=None, shape=None):
        """A layout control: it fails when the swapped order fits better than the assumed one. An assumed order that fits
        better, but by less than expected, decides nothing and is no failure (since 1.4.1): a region in the middle of the
        volume lies partly on itself after x and y are exchanged, so its swapped value is not near zero. Nor does a swapped order decide
        that fits better by no more than `alike` (an image nearly as high as wide) or that is itself within `chance`, what noise alone
        gives (since 1.5): which of the two is larger is then a matter of luck. `levelled`, a function, gives (assumed, swapped, chance, alike) of the
        image without its lines and edges (class Levelled): a control does not fail when most of the value of the swapped order goes with them
        and the swapped order is no better there; it does fail when only they hide that the swapped order is better (known issue 541). `shape`, a function, gives the borders of the regions in the assumed order over
        those in the swapped one: a control that has not passed fails when they fall into strips in the assumed order, whatever the grey values (known issue 545)."""
        nonlocal by_shape
        def swapped_is_better(assumed, swapped, chance, alike):
            return abs(swapped) > max(chance, abs(assumed) + alike)

        met, passed = bool(passed), bool(passed) and abs(assumed) > chance          # not a value that noise alone gives beside a smaller one (known issue 661)
        better, by_lines = swapped_is_better(assumed, swapped, chance, alike), False
        if not passed and abs(swapped) > abs(assumed) and levelled is not None:
            flat = levelled()
            if better:                                      # a large region in a small image keeps its contrast, and is no matter of lines
                by_lines = not swapped_is_better(*flat) and abs(flat[1]) < LEFT_BY_LINES * abs(swapped)
            else:                                           # an edge or shading also hides a wrong order
                better = swapped_is_better(*flat) and abs(flat[1]) > HIDDEN * flat[2]
        least, largest = shape() if shape is not None else (1.0, 1.0)       # also of a control that has passed: that can be luck (known issue 661)
        by_shape = by_shape or largest < 1 / STRIPS
        if least > STRIPS:
            check(name, "control", text.format(assumed, swapped), expected, False, f"{note + ': ' if note else ''}read in the assumed order of x and y it falls into "
                  f"strips: {least:.3g} times the borders of the swapped order")
        elif by_lines:
            check(name, "not applicable", text.format(assumed, swapped), "n/a", True, f"{note + ': ' if note else ''}not decisive: the swapped order fits "
                  "better only because whole rows or columns of the image differ (an edge, shading or scan lines); without them it does not")
        elif better and not passed and largest < 1 / STRIPS:              # known issue 662: padding on two sides of an aligned stack
            check(name, "not applicable", text.format(assumed, swapped), "n/a", True, f"{note + ': ' if note else ''}not decisive: the grey values fit the swapped order "
                  f"better, but read in that order the outlines fall into strips ({1 / largest:.3g} times the borders of the assumed order)")
        elif passed or better:
            check(name, "control", text.format(assumed, swapped), expected, passed, note)
        else:
            check(name, "not applicable", text.format(assumed, swapped), "n/a", True,
                  f"{note + ': ' if note else ''}not decisive ({expected} was asked for"
                  + (f", and more than {chance:.3g}, which this image gives by chance" if met else "") + "), and the swapped order does not fit better"
                  + ("" if abs(swapped) <= abs(assumed) else f" by more than chance (up to {max(chance, abs(assumed) + alike):.3g})"))

    def write_tables(undecided_order: bool = False) -> int:
        pd.DataFrame(rows, columns=OBJECT_COLUMNS).assign(**cfg.session_columns).to_csv(out_dir / f"session_objects_{tag}.csv", index=False)
        pd.DataFrame(checks, columns=CHECK_COLUMNS).assign(**cfg.session_columns).to_csv(out_dir / f"reader_validation_{tag}.csv", index=False)
        hard = [c for c in checks if c["kind"] == "hard"]
        control = [c for c in checks if c["kind"] == "control"]
        print(f"hard checks {sum(c['passed'] for c in hard)}/{len(hard)} passed; "
              f"controls {sum(c['passed'] for c in control)}/{len(control)} passed; "
              f"controls not applicable: {sum(c['kind'] == 'not applicable' for c in checks)}")
        print(f"wrote {out_dir / f'session_objects_{tag}.csv'} and {out_dir / f'reader_validation_{tag}.csv'}")
        failed_controls = [c for c in control if not c["passed"]]
        if failed_controls and controls_mode == "enforce":
            print(f"FAILED: {len(failed_controls)} layout control(s) failed (session_read.controls: enforce; "
                  f"set it to report to keep the exit code, as 1.1.0 did)")
        elif failed_controls:
            print(f"{len(failed_controls)} layout control(s) failed; reported only (session_read.controls: report)")
        if not all(c["passed"] for c in hard):
            return 1
        if failed_controls and controls_mode == "enforce":
            return 1
        if undecided_order and controls_mode == "enforce":       # nothing is wrong, and nothing shows that it is right (UPGRADING, entry 369)
            print("NOT DECIDED: compare an object with an export made in Dragonfly (step export-compare), then set session_read.controls: report to let this step end with ok")
            return NOT_DECIDED
        return 0

    def stopped() -> int:
        """The tables of a session whose objects cannot be read: a row says that nothing after the last check was tested."""
        check("all checks after this one", "not applicable", "not made", "n/a", True,
              "the records could not be assigned to objects: no image, region or label image was decoded or tested")
        return write_tables()

    # ------------------------------------------------------------------ container
    t0 = time.time()
    idx = caifz.read_caifz_index(session)
    if caifz.damaged_index(session, idx):                 # since 1.5
        print(f"WARNING: {caifz.damaged_index(session, idx)}")
        check("the index is whole text", "not applicable", idx["bad_text"], "n/a", True, "byte sequences that are no UTF-8: probably a damaged copy")
    root = caifz.parse_caifz_xml(idx["xml"])
    print(f"session: {session}\nformat version {idx['version']}, application {root.attrib.get('Version')}, "
          f"saved {root.attrib.get('SaveDate')}, {idx['file_bytes'] / 2**30:.2f} GiB")
    try:
        records = caifz.index_caifz_records(session)     # raises if the walk does not end at the last byte
    except (ValueError, EOFError) as err:
        check("record walk ends at end of file", "hard", type(err).__name__, idx["file_bytes"], False, str(err)[:200])
        return stopped()
    older = idx["version"] in caifz.OLDER_CONTAINERS.values()
    if older:                                            # the XML gives the place of each record (since 1.5)
        try:
            declared, reason = len(caifz.record_slots_by_offset(root, records)), ""
        except ValueError as err:
            declared, reason = "another set", str(err)[:300]
    else:
        declared, reason = sum(int(v) for v in re.findall(r'_dataRecordCount="(\d+)"', idx["xml"])), ""
    print(f"indexed {len(records)} records in {time.time() - t0:.1f} s")
    end = records[-1]["end"] if records else 0
    check(f"record walk ends at {'the index' if older else 'end of file'}", "hard", end, idx["records"][1], end == idx["records"][1])
    check("records == records whose place the index gives" if older else "records == sum of _dataRecordCount", "hard", len(records),
          declared, len(records) == declared, reason)
    if len(records) != declared:
        return stopped()                                 # records cannot be assigned to objects
    objs = caifz.caifz_objects(root, records)
    print("\n".join(caifz.voxel_size_lines([o for o in objs if o["cls"] in EXPORT_KINDS]) + caifz.large_grid_lines(objs)))
    if caifz.nothing_to_read(o["cls"] for o in objs):    # since 1.5: the step ended ok with an empty table and no reason
        print(f"WARNING: {caifz.nothing_to_read(o['cls'] for o in objs)}: nothing was decoded")
        check("the file holds an image, a ROI or a multi-ROI", "not applicable", "none", "n/a", True, caifz.nothing_to_read(o["cls"] for o in objs))
    for note in caifz.unequal_sizes(objs):
        print(f"WARNING: {note}")
        check("objects of one grid have one voxel size", "not applicable", "different sizes", "n/a", True, note)
    for note in caifz.intensity_scales(objs):            # since 1.5
        print(f"WARNING: {note}")
        check("images without an intensity scale of their own", "not applicable", "slope or offset", "n/a", True, note)
    # An object whose voxel grid cannot be used is left out, and a failed check unless it is a hidden undo buffer; the others
    # are read (since 1.4.1).
    bad = [caifz.geometry_error(o) for o in objs if caifz.geometry_error(o) and not caifz.is_undo_buffer(o)]
    if bad:
        check("objects with a voxel grid that can be used", "hard", len(objs) - len(bad), len(objs), False, "; ".join(bad)[:400])
    objs = [o for o in objs if not caifz.geometry_error(o)]

    n_arr = n_bad = 0
    for o in objs:
        isz = ARRAY_ITEM_BYTES.get(o["cls"])
        size = o["obj"].findtext("size")
        if isz and size is not None and ("(self)", 0) in o["rec"]:
            n_arr += 1
            n_bad += records[o["rec"][("(self)", 0)]]["raw_len"] != int(size) * isz
    check("array objects with record length == size * item size", "hard", n_arr - n_bad, n_arr, n_bad == 0)

    # ------------------------------------------------------------------ channels
    channels = [o for o in objs if o["cls"] == caifz.CLASS_CHANNEL]
    images: dict[tuple, np.ndarray] = {}              # grid -> decoded image, kept for the label controls
    image_title: dict[tuple, str] = {}                # the first image of each grid is used, and the rows name it
    for o in channels:
        nx, ny, nz = o["geom"]["n"]
        base = dict(cls=o["cls"], title=o["title"], guid=o["guid"], nx=nx, ny=ny, nz=nz,
                    spacing_x_nm=o["geom"]["spacing_nm"][0], spacing_y_nm=o["geom"]["spacing_nm"][1],
                    spacing_z_nm=o["geom"]["spacing_nm"][2], representable=o["obj"].attrib.get("isRepresentable"))
        try:
            img = caifz.read_caifz_channel(session, records, o)
        except Exception as err:
            check(f"channel '{o['title']}' decodes", "hard", type(err).__name__, "array (nz, ny, nx)", False, str(err)[:120])
            continue
        check(f"channel '{o['title']}' {nx}x{ny}x{nz} shape", "hard", "x".join(map(str, img.shape[::-1])),
              f"{nx}x{ny}x{nz}", img.shape == (nz, ny, nx))
        rows.append(dict(base, label=None, name=None, runs=None, voxels=int(img.size), z_first=0, z_last=nz - 1))
        s = img[nz // 2]
        cx, cy = ncorr(s[:, 1:], s[:, :-1]), ncorr(s[1:], s[:-1])
        note = f"x {cx:.3f}, y {cy:.3f}" + (f", z {ncorr(img[nz // 2], img[nz // 2 - 1]):.3f}" if nz > 1 else "")
        if not np.isfinite(cy):
            # a constant slice has no defined correlation: the control cannot be applied, which is
            # neither a pass nor a failure
            check(f"channel '{o['title']}' y-neighbour correlation vs swapped layout", "not applicable",
                  "undefined", "n/a", True, f"slice {nz // 2}: min {s.min():.6g}, max {s.max():.6g}")
        elif nx == ny:
            check(f"channel '{o['title']}' y-neighbour correlation vs swapped layout", "not applicable", "nx == ny", "n/a", True,
                  "the layout was not tested on this image: with as many columns as rows this control cannot tell x and y apart")
        else:
            alt = img.reshape(nz, nx, ny)[nz // 2]     # control: x and y swapped
            c_slow = ncorr(alt[1:], alt[:-1])

            def without_lines(s=s, chance=CHANCE_SD / np.sqrt(s.size)):
                flat = Levelled(s[None])[0]
                turned = flat.reshape(nx, ny)
                both = [ncorr(a[1:], a[:-1]) for a in (flat, turned)]
                return *(v if np.isfinite(v) else 0.0 for v in both), chance, ALIKE_CORRELATION
            control(f"channel '{o['title']}' y-neighbour correlation vs swapped layout", cy, c_slow, "{:.3f} vs {:.3f}",
                    "assumed >= swapped + 0.2", cy >= c_slow + 0.2, note, chance=CHANCE_SD / np.sqrt(s.size), alike=ALIKE_CORRELATION,
                    levelled=without_lines)
        if nz > 1 and (nx, ny, nz) not in images:
            images[(nx, ny, nz)], image_title[(nx, ny, nz)] = img, o["title"]

    # ------------------------------------------------------------------ ROIs and multi-ROIs
    t0 = time.time()
    rois = [o for o in objs if o["cls"] == caifz.CLASS_ROI]
    multis = [o for o in objs if o["cls"] == caifz.CLASS_MULTIROI]
    roi_fail, multi_fail, n_empty = [], [], 0
    roi_sizes, measured, listed, no_lists = [], [], [], []
    for o in rois + multis:
        nx, ny, nz = o["geom"]["n"]
        sl = nx * ny
        base = dict(cls=o["cls"], title=o["title"], guid=o["guid"], nx=nx, ny=ny, nz=nz,
                    spacing_x_nm=o["geom"]["spacing_nm"][0], spacing_y_nm=o["geom"]["spacing_nm"][1],
                    spacing_z_nm=o["geom"]["spacing_nm"][2], representable=o["obj"].attrib.get("isRepresentable"))
        try:
            if o["cls"] == caifz.CLASS_ROI:
                b, e = caifz.read_caifz_roi_runs(session, records, o)
                vox = int((e - b + 1).sum())
                rows.append(dict(base, label=int(o["obj"].findtext("Label") or 0), name=None, runs=int(b.size), voxels=vox,
                                 z_first=int(b[0] // sl) if b.size else None, z_last=int(e[-1] // sl) if b.size else None))
                roi_sizes.append((vox, o))
            else:
                b, e, lab = caifz.read_caifz_multiroi_runs(session, records, o)
                names = caifz.read_caifz_label_names(session, records, o)
                ln = e - b + 1
                if b.size == 0:
                    n_empty += 1
                    rows.append(dict(base, label=None, name="(empty)", runs=0, voxels=0, z_first=None, z_last=None))
                elif (second := caifz.label_lists(session, records, o, b, lab)) is None:
                    no_lists.append(o["title"])
                else:
                    listed.append((o["title"], b.size, *second))
                stored = caifz.stored_label_volumes(session, records, o) if b.size and not caifz.is_undo_buffer(o) else None
                if stored is not None:
                    measured.append((o["title"], *caifz.compare_label_volumes(stored, caifz.voxels_per_label(lab, ln, stored),
                                                                              o["geom"]["spacing_nm"])))
                for v, runs, voxels, first, last in label_table(b, e, lab):
                    rows.append(dict(base, label=v, name=names.get(v), runs=runs, voxels=voxels, z_first=first // sl, z_last=last // sl))
                for v in sorted(set(names) - set(np.unique(lab).tolist())):       # a class that nobody has painted (known issue 389)
                    rows.append(dict(base, label=v, name=names[v], runs=0, voxels=0, z_first=None, z_last=None))
        except Exception as err:
            (roi_fail if o["cls"] == caifz.CLASS_ROI else multi_fail).append(f"{o['title']}: {type(err).__name__}: {err}")
    for line in caifz.own_grid_lines([o for o in rois + multis if not caifz.is_undo_buffer(o)], objs):
        print(line)
    print(f"decoded {len(rois)} ROIs and {len(multis)} multi-ROIs in {time.time() - t0:.1f} s")
    check("ROIs passing the run-table checks", "hard", len(rois) - len(roi_fail), len(rois), not roi_fail, "; ".join(roi_fail)[:200])
    check("multi-ROIs passing the tree / TotalLabelSize checks", "hard", len(multis) - len(multi_fail), len(multis),
          not multi_fail, (f"{n_empty} empty; " if n_empty else "") + "; ".join(multi_fail)[:200])

    # The label of each run, against the list of runs that the session keeps for each label (since 1.5)
    if listed:
        wrong = [f"{title}: {what}" for title, _n, _good, what in listed if what]
        check("labels of the runs against the list of runs of each label", "hard", f"{sum(x[2] for x in listed)} of {sum(x[1] for x in listed)} runs",
              "all runs", not wrong, f"{len(listed)} multi-ROIs" + (": " + "; ".join(wrong)[:300] if wrong else ""))
    if no_lists:
        check("labels of the runs against the list of runs of each label" + (" (others)" if listed else ""), "not applicable", "not made", "n/a", True,
              f"{len(no_lists)} multi-ROI(s) without such lists: {', '.join(map(repr, no_lists[:5]))}")

    # ------------------------------------------------------------------ volumes of the labels that the session stores
    for title, verdict, equal, n, factor in measured:
        name, value = f"multi-ROI '{title}' volumes of its labels as the session stores them", f"{equal} of {n} labels"
        if verdict == "changed":
            check(name, "not applicable", value, "n/a", True, caifz.CHANGED_LABELS + (caifz.ONE_FACTOR.format(factor) if abs(factor - 1) > 1e-6 else ""))
            print(f"WARNING: the volumes that the session stores for multi-ROI '{title}' are those of the decoded voxels for {equal} of {n} labels only")
        else:
            check(name, "control", value, f"{n} of {n} labels", verdict == "equal", "voxels x voxel volume" if verdict == "equal" else
                  f"the stored volumes are {factor:.6g} times those of the decoded voxels: the voxel size was another one when they were measured, "
                  "or it is read wrongly")

    # ------------------------------------------------------------------ label layout controls
    wanted, tried, undecided, first_label = n_controls, 0, False, len(checks)

    def inside_minus_outside(what, grid, b, e, note):
        """One control: the contrast of a region in the assumed and in the exchanged order. False when it has no inside or no outside."""
        nonlocal undecided

        def measured_on(img, most=None):
            """(assumed, swapped, chance, alike) on this image, or None."""
            both = [contrast(img, b, e, swapped, most) for swapped in (False, True)]
            if None in both:
                return None
            return both[0][0], both[1][0], max(CHANCE_CONTRAST * both[1][1], CHANCE_SD * chance_contrast(img, b, e)), ALIKE * abs(both[0][0])
        image, replaced = without_padding(images[grid], b, e)                # padding is no texture (known issue 675)
        found = measured_on(image)
        if found is None:
            return False
        *diffs, chance, alike = found
        control(f"{what} grey level inside minus outside, assumed vs swapped", *diffs, "{:+.2f} vs {:+.2f}",
                "|assumed| >= 3 x |swapped|", abs(diffs[0]) >= 3 * abs(diffs[1]) and diffs[0] != 0, f"{note}, in image '{image_title[grid]}'" + (", its padding set to the mean grey value" if replaced else ""),
                chance=chance, alike=alike, levelled=lambda: measured_on(Levelled(image, b, e), SECOND_LOOK),
                shape=lambda: shape_of_region(images[grid].shape, b, e))
        undecided = undecided or checks[-1]["kind"] != "control"
        return True

    by_size = sorted(roi_sizes, key=lambda t: -t[0])
    for vox, o in by_size:
        if n_controls <= 0:
            break
        nx, ny, nz = o["geom"]["n"]
        img = images.get((nx, ny, nz))
        if img is None or nx == ny or caifz.is_undo_buffer(o):
            continue
        b, e = caifz.read_caifz_roi_runs(session, records, o)
        if not inside_minus_outside(f"ROI '{o['title']}'", (nx, ny, nz), b, e, f"{vox} voxels"):
            check(f"ROI '{o['title']}' grey level inside minus outside, assumed vs swapped", "not applicable", "undefined", "n/a",
                  True, f"{vox} voxels: the ROI is empty or fills its slices, so there is no inside or no outside")
            continue
        n_controls -= 1
        tried += 1
        grid = (nx, ny, nz)
    if tried and undecided:       # one of many like cells does not stand out from the others when it is read in the wrong order; all of them together do
        same = [o for vox, o in by_size if vox and tuple(o["geom"]["n"]) == grid and not caifz.is_undo_buffer(o)][:MOST_TOGETHER]
        if len(same) > 1:
            inside_minus_outside(f"{len(same)} ROIs together:", grid, *joined([caifz.read_caifz_roi_runs(session, records, o) for o in same]), "as one region")
    square = "an image with as many columns as rows cannot tell x and y apart"
    if wanted <= 0:
        check("ROIs: grey level inside minus outside, assumed vs swapped", "not applicable", "not made", "n/a", True, "session_read.label_controls is 0")
    elif not tried:
        check("ROIs: grey level inside minus outside, assumed vs swapped", "not applicable", "not made", "n/a", True,
              f"no ROI on the grid of an image channel of two or more slices with nx != ny ({square})")
    full = [o for o in multis if int(o["obj"].attrib["TotalLabelSize"]) == int(np.prod(o["geom"]["n"]))
            and tuple(o["geom"]["n"]) in images and o["geom"]["n"][0] != o["geom"]["n"][1]
            and not caifz.is_undo_buffer(o)]
    if full:
        o = full[-1]                                   # the last full-coverage multi-ROI stored in the file
        nx, ny, nz = o["geom"]["n"]
        b, e, lab = caifz.read_caifz_multiroi_runs(session, records, o)
        img = images[(nx, ny, nz)]

        def explained(img, step=1):
            eta = [eta_squared(img, caifz.runs_to_volume(b, e, lab, (nz, ny, nx))[::step]),
                   eta_squared(img, caifz.runs_to_volume(b, e, lab, (nz, nx, ny)).transpose(0, 2, 1)[::step])]
            return *eta, CHANCE_CONTRAST ** 2, ALIKE * eta[0]
        *eta, chance, alike = explained(img)
        def shape_of_labels():
            step = -(-nz // SECOND_LOOK)
            one, other = (sum(map(borders, caifz.runs_to_volume(b, e, lab, grid)[::step])) for grid in ((nz, ny, nx), (nz, nx, ny)))
            return ratios(one, other)
        control(f"multi-ROI '{o['title']}' image variance explained by labels, assumed vs swapped", *eta, "{:.4f} vs {:.4f}",
                "assumed >= 3 x swapped", eta[0] >= 3 * eta[1], chance=chance, alike=alike, levelled=lambda: explained(Levelled(img[::-(-nz // SECOND_LOOK)]), -(-nz // SECOND_LOOK)),
                shape=shape_of_labels)
    else:
        check("multi-ROIs: image variance explained by labels, assumed vs swapped", "not applicable", "not made", "n/a", True,
              f"no multi-ROI that labels every voxel of an image channel of two or more slices with nx != ny ({square})")
    if by_shape and not any(c["kind"] == "control" and "vs swapped" in c["check"] for c in checks):        # known issue 675
        check("outlines of the regions and labels, borders assumed vs swapped", "control", "less than half", f"assumed < swapped / {STRIPS:g}", True,
              "no grey values were decisive; read in the exchanged order the outlines fall into strips. That the image is read in the right order was not tested")
        print("WARNING: no grey values were decisive on this session: that x and y are read in the right order was tested on the outlines of the regions only, not on the image")
    undecided_order = bool(channels or rois or multis) and not any(c["kind"] == "control" and "vs swapped" in c["check"] for c in checks)    # not the control of the stored volumes
    if undecided_order:
        print("WARNING: no layout control could be made on this session, or none was decisive (rows 'not applicable' of the validation table say why): "
              "that x and y are read in the right order was not tested on it")
    elif any(not caifz.is_undo_buffer(o) for o in rois + multis) and not by_shape and not any(c["kind"] == "control" for c in checks[first_label:]):       # known issue 544
        print("WARNING: no layout control of a region or label image was decisive (rows 'not applicable' of the validation table say why), or none could be made: that x and y of the "
              "regions are read in the right order was tested on the image only")
    elif not by_shape and not any(c["kind"] == "control" and c["check"].startswith("channel") and "vs swapped" in c["check"] for c in checks):
        print("WARNING: no control of an image by itself was decisive on this session: that x and y are read in the right order was tested only by how the regions or labels fit the image, "
              "which a session with both exchanged passes, too")

    # ------------------------------------------------------------------ optional local export
    titles = cfg.get("session_read", "export_titles", [])
    if not titles and any((out_dir / f"export_{tag}").glob("*.tif")):
        print(f"WARNING: the folder export_{tag} is of an earlier run: this one exports nothing (session_read.export_titles is not set), and it was "
              "not checked whether the TIFFs still belong to the session")
    if titles:
        missing, damaged, once = export_objects(cfg, session, records, objs, out_dir / f"export_{tag}", titles)
        n = len(set(titles))                       # a mistyped title was printed only up to 1.4.0, and the step ended ok
        check("export_titles found in the session", "hard", n - len(missing), n, not missing,
              "not found: " + ", ".join(repr(t) for t in missing)[:300] if missing else "")
        check("exported TIFFs read back with two readers (tifffile, Pillow)", "hard",
              f"{len(damaged)} damaged" if damaged else "identical", "identical", not damaged, "; ".join(damaged + once)[:300])

    # ------------------------------------------------------------------ tables
    print(f"objects: {len(channels)} channels, {len(rois)} ROIs, {len(multis)} multi-ROIs")
    return write_tables(undecided_order)
