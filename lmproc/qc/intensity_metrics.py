# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.qc.intensity_metrics -- per-image, per-channel intensity metrics for the intensity flags (step intensity-metrics).

Purpose
    Recompute, from the pixel data of every converted OME-TIFF listed in table 04, the per-image and
    per-fluorescence-channel metrics that intensity-flags needs:
      * raw whole-image statistics (verified against lmproc's <image>__intensity_stats.csv),
      * the lmproc background level (same definition as lmproc.analysis, recomputed here),
      * ONE tissue mask per image, defined from the fluorescence signal of all fluorescence channels,
      * background-subtracted mean / median / p99 / p99.9 inside the mask,
      * saturation fraction (whole image and in mask),
      * all statistics for two pixel populations: 'all_voxels' (every plane) and 'mip'
        (maximum-intensity projection over Z and T; identical to all_voxels for a single plane),
      * channel ratios for every ordered pair of fluorescence channels (ratio of in-mask
        background-subtracted means; median of the pixel-wise ratio inside the mask),
      * exact integer histograms (one bin per grey value), in-mask and whole-frame, stored per item so
        that intensity-flags can pool reference pixels EXACTLY (no pixel sub-sampling anywhere).
Inputs (read-only; see docs/lmproc/qc/INPUT_SCHEMA.md)
    <qc>/04_control_assignment.csv                 items (tif_path, analysis_dir, image_name, assessability)
    <qc>/03_acquisition_settings_per_channel.csv   fluorescence channels (em_class) and exposure
    <qc>/01_sheet_catalogue_reconciliation.csv     raw_rel (raw file of every item; provenance check)
    <analysis_dir>/<image_name>__intensity_stats.csv   lmproc statistics (channel roles, detector class,
                                                   and the values this step is verified against)
    <tif_path>                                     the OME-TIFF written by lmproc convert
Outputs (all inside <out>, default <qc>/intensity)
    per_image_channel_metrics.csv      one row per item x fluorescence channel x population
    per_image_channel_ratios.csv       one row per item x population x ordered channel pair
    per_image_mask.csv                 one row per item: mask definition diagnostics
    verification_vs_intensity_stats.csv  one row per item x channel x population x statistic compared
    verification_summary.json          max absolute deviation per statistic, mismatching items, rows and items that
                                       were not compared (other_status, items_not_compared)
    provenance_collision_items.csv     for every item that was not converted because its output name collided
                                       with a converted item: which raw file the surviving OME-TIFF comes from
    _cache/<item_id>.json, _cache/<item_id>.npz   per-item results + exact in-mask histograms (resumable). The
                                       json records the path, size and modification time of the OME-TIFF and of the
                                       lmproc statistics file, and the name, emission class and exposure time of the
                                       fluorescence channels in table 03; a cache entry is reused only while all of
                                       these are unchanged.
Exit code
    0 every item was processed and every recomputed statistic was compared with lmproc and agreed; 1 an item
    failed, a statistic disagreed (MISMATCH), a row could not be compared ('no lmproc row', 'lmproc value missing',
    'no lmproc statistic'), an item was processed but nothing of it was compared, a converted item has no OME-TIFF,
    or two converted items share one OME-TIFF; 2 wrong command line or an output folder inside the code repository.
Parameters
    --qc DIR (required), --out DIR, --workers N (threads, default 12), --items ID,ID (testing only), --force
    Memory: the planes are read one at a time and never kept (since 1.4.2), each of them three times: for the statistics and
    histograms, then twice for the exact median of the pixel-wise ratios (class ExactMedian). The need depends on the size of a
    plane and the number of channels, times --workers; above 1 GB for one image a line names it before the image is read.
    Processes are not used (process pools can be refused by sandboxed Windows sessions); threads are.
Definitions (full text: INTENSITY_METHODS.md written by intensity-report)
    background   lmproc definition, recomputed: camera / integrating / unknown detectors: the 1st
                 percentile (inverted-CDF, i.e. an actual grey value) of the MIP over Z and T of that
                 channel; photon-counting detectors: constant 0. Deconvolved data: same number, but it
                 is an intensity floor, not a camera offset. Columns *_bgsub_* use this value.
    background_population   the same rule applied to the population analysed: equal to the lmproc
                 background for the MIP population and for single planes; for the all-voxel population
                 of Z stacks / time series the 1st percentile of ALL voxels (the MIP percentile is the
                 maximum of the noise over the planes and over-subtracts all-voxel means). Columns
                 *_popbg_* use this value.
    tissue mask  one 2-D mask per image. S = sum over the classified fluorescence channels of
                 max(MIP_c - background_c, 0); S is smoothed with a Gaussian (sigma = 1 px); the mask is
                 log1p(S_smooth) > Otsu threshold of log1p(S_smooth) (256 bins). For the all-voxel
                 population the 2-D mask is applied to every plane (footprint).
    saturation   value >= the saturation value of the lmproc table (its rule: column saturation_rule).
    The OME-TIFF plane map, the exact-histogram percentile rule and the Otsu implementation follow
    lmproc.analysis so that numbers are comparable.
How to run
    python -m lmproc.qc intensity-metrics --qc <qc folder> --workers 12
    Add --force to recompute cached items, --items <id>,<id> to restrict (testing only).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import time
import traceback
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd
import tifffile
try:
    from scipy import ndimage as ndi
except ModuleNotFoundError as e:         # the core without the extra `qc`: the help is printed, main() refuses the rest
    if (e.name or "").split(".")[0] != "scipy":
        raise
    ndi = None

from improc.provenance import changed_since_listed, note_kept, written_whole

AUTHOR = "Reilly Perovich, ORCID 0009-0002-2767-9060"
RATIO_COLUMNS = ["item_id", "population", "num_channel", "den_channel", "num_name", "den_name", "num_em_class", "den_em_class", "ratio_of_means",
                 "num_mask_bgsub_mean", "den_mask_bgsub_mean", "median_pixel_ratio", "pixel_ratio_valid_fraction", "ratio_of_means_popbg",
                 "num_mask_popbg_mean", "den_mask_popbg_mean", "median_pixel_ratio_popbg", "pixel_ratio_valid_fraction_popbg"]
FL_CLASSES = ("blue", "cyan", "green", "yellow", "red", "farred")
MASK_SIGMA_PX = 1.0          # Gaussian smoothing of the composite before thresholding
MASK_BINS = 256              # histogram bins of log1p(S) for Otsu
MASK_MIN_FRACTION = 0.001    # < 0.1 % of the frame: mask fails (same limit lmproc uses for its Otsu flag)
MASK_MAX_FRACTION = 0.95     # > 95 % of the frame: no background in frame, mask not discriminating
MASK_MIN_ETA = 0.5           # Otsu separability (between-class / total variance); below: weak separation
PCTS_VERIFY = (0.1, 1, 5, 25, 50, 75, 95, 99, 99.9, 99.99)   # lmproc table_percentiles


# ------------------------------------------------------------------------------------------------
# OME-TIFF reader (plane map identical to lmproc.analysis.OmeStack)
# ------------------------------------------------------------------------------------------------
def _strip(tag: str) -> str:
    return tag.split("}", 1)[-1]


class OmeStack:
    """Read-only view of a single-image OME-TIFF: sizes and (z, c, t) -> IFD map."""

    def __init__(self, path: str):
        self.tf = tifffile.TiffFile(path)
        self.pages = self.tf.pages
        xml = self.tf.ome_metadata or ""
        self.xml = xml
        root = ET.fromstring(xml) if xml else None
        img = pix = None
        if root is not None:
            for e in root:
                if _strip(e.tag) == "Image":
                    img = e
                    break
            if img is not None:
                for e in img:
                    if _strip(e.tag) == "Pixels":
                        pix = e
        p0 = self.pages[0]
        self.tiffdata, self.plane_exposure = [], {}
        if pix is None:
            self.sx, self.sy = p0.imagewidth, p0.imagelength
            self.sz, self.sc, self.st = len(self.pages), 1, 1
            self.order, self.sig_bits = "XYZCT", None
        else:
            a = pix.attrib
            self.sx, self.sy = int(a["SizeX"]), int(a["SizeY"])
            self.sz, self.sc, self.st = int(a.get("SizeZ", 1)), int(a.get("SizeC", 1)), int(a.get("SizeT", 1))
            self.order = a.get("DimensionOrder", "XYZCT")
            self.sig_bits = int(a["SignificantBits"]) if a.get("SignificantBits") else None
            for e in pix:
                if _strip(e.tag) == "TiffData":
                    self.tiffdata.append(e.attrib)
        self.spp = p0.samplesperpixel
        self.dtype = p0.dtype.newbyteorder("=")
        self.is_rgb = self.spp > 1
        self.nc = self.sc // self.spp if self.is_rgb and self.sc >= self.spp else (1 if self.is_rgb else self.sc)
        self.map = self._plane_map()

    def _plane_map(self) -> dict:
        m = {}
        per_plane = [d for d in self.tiffdata if "FirstZ" in d or "FirstC" in d or "FirstT" in d]
        if per_plane and all(int(d.get("PlaneCount", 1)) == 1 for d in per_plane):
            for d in per_plane:
                m[(int(d.get("FirstZ", 0)), int(d.get("FirstC", 0)), int(d.get("FirstT", 0)))] = int(d.get("IFD", 0))
            return m
        sizes = {"Z": self.sz, "C": self.nc, "T": self.st}
        dims = [d for d in self.order[2:]]
        n = self.sz * self.nc * self.st
        for i in range(min(n, len(self.pages))):
            r, idx = i, {}
            for d in dims:
                idx[d] = r % sizes[d]
                r //= sizes[d]
            m[(idx["Z"], idx["C"], idx["T"])] = i
        return m

    def plane(self, z: int, c: int, t: int) -> np.ndarray:
        a = self.pages[self.map[(z, c, t)]].asarray()
        return a.astype(a.dtype.newbyteorder("="), copy=False)

    def close(self):
        self.tf.close()


# ------------------------------------------------------------------------------------------------
# exact statistics from one-bin-per-grey-value histograms (lmproc rule)
# ------------------------------------------------------------------------------------------------
def pct_from_counts(v: np.ndarray, c: np.ndarray, p: float) -> float:
    """Inverted-CDF percentile of the values v with integer counts c (lmproc.analysis.Hist.stats)."""
    cdf = np.cumsum(c)
    return float(v[np.searchsorted(cdf, p / 100.0 * cdf[-1] - 1e-9 * cdf[-1], side="left")])


def hist_stats(counts: np.ndarray, pcts=()) -> dict:
    """Exact n / min / max / mean / sd / percentiles from a dense histogram (index = grey value)."""
    nz = np.nonzero(counts)[0]
    if nz.size == 0:
        return {"n": 0}
    c = counts[nz].astype(np.int64)
    vf = nz.astype(np.float64)
    n = int(c.sum())
    mean = float((vf * c).sum() / n)
    var = float(((vf - mean) ** 2 * c).sum() / n)
    out = {"n": n, "min": float(nz[0]), "max": float(nz[-1]), "mean": mean, "sd": math.sqrt(var)}
    for p in pcts:
        out[f"p{p:g}"] = pct_from_counts(nz, c, p)
    return out


def otsu_threshold(img: np.ndarray, float_bins: int = 256) -> float:
    """Otsu threshold as in lmproc.analysis.otsu_threshold (integer: one bin per value)."""
    a = np.asarray(img).ravel()
    a = a[np.isfinite(a)] if a.dtype.kind == "f" else a
    if a.size == 0 or a.min() == a.max():
        return float(a.min()) if a.size else float("nan")
    if a.dtype.kind in "ui":
        lo = int(a.min())
        counts = np.bincount((a.astype(np.int64) - lo))
        centres = np.arange(len(counts), dtype=np.float64) + lo
    else:
        counts, edges = np.histogram(a, bins=float_bins)
        centres = (edges[:-1] + edges[1:]) / 2
    counts = counts.astype(np.float64)
    w1 = np.cumsum(counts)
    w2 = np.cumsum(counts[::-1])[::-1]
    m1 = np.cumsum(counts * centres) / np.maximum(w1, 1e-300)
    m2 = (np.cumsum((counts * centres)[::-1]) / np.maximum(w2[::-1], 1e-300))[::-1]
    var = w1[:-1] * w2[1:] * (m1[:-1] - m2[1:]) ** 2
    return float(centres[:-1][int(np.argmax(var))])


def recorded_saturation(table):
    """The saturation value that lmproc states in <base>__intensity_stats.csv, one for the image; None without one. Taken from
    there because the OME-TIFF does not hold what it can rest on (the bits that a .lif states; KNOWN_ISSUES 100)."""
    if "saturation_value" not in table:
        return None
    values = pd.to_numeric(table["saturation_value"], errors="coerce").dropna()
    return float(values.iloc[0]) if len(values) else None


def saturation_value(dtype, sig_bits):
    full = int(np.iinfo(dtype).max)
    if sig_bits and 0 < sig_bits < np.dtype(dtype).itemsize * 8:
        return float(2 ** sig_bits - 1)
    return float(full)


# ------------------------------------------------------------------------------------------------
# tissue mask
# ------------------------------------------------------------------------------------------------
def tissue_mask(mips: dict, bgs: dict):
    """One mask per image from the fluorescence signal of all classified fluorescence channels.

    mips: {channel: 2-D MIP (over Z and T)}, bgs: {channel: background level}.
    Returns (mask, diagnostics). Rationale: the mask must not depend on which channel is 'expected'
    (the same pixels are then used for every channel and every ratio, in treated and reference images
    alike), and the log scale keeps dim tissue in the mask when one structure is very bright (a
    linear Otsu threshold then selects only the brightest objects)."""
    S = None
    for c, m in mips.items():
        d = np.clip(m.astype(np.float32) - np.float32(bgs[c]), 0, None)
        S = d if S is None else S + d
    Ss = ndi.gaussian_filter(S, MASK_SIGMA_PX, mode="nearest")
    L = np.log1p(Ss)
    diag = {"mask_composite_min": float(Ss.min()), "mask_composite_max": float(Ss.max())}
    if not np.isfinite(L).all() or L.max() == L.min():
        return np.zeros(S.shape, bool), dict(diag, mask_log_threshold=None, mask_threshold_counts=None, mask_eta=None)
    thr = otsu_threshold(L, MASK_BINS)
    mask = L > thr
    tot = float(L.var())
    w1 = float(mask.mean())
    eta = (w1 * (1 - w1) * (float(L[mask].mean()) - float(L[~mask].mean())) ** 2 / tot) if (0 < w1 < 1 and tot > 0) else 0.0
    diag.update(mask_log_threshold=thr, mask_threshold_counts=float(np.expm1(thr)), mask_eta=eta)
    return mask, diag


def mask_flag(frac: float, eta) -> str:
    f = []
    if frac < MASK_MIN_FRACTION:
        f.append(f"mask fails: < {MASK_MIN_FRACTION*100:g} % of the frame")
    if frac > MASK_MAX_FRACTION:
        f.append(f"mask covers > {MASK_MAX_FRACTION*100:g} % of the frame (no background in frame; in-mask statistics are close to whole-frame statistics)")
    if eta is not None and eta < MASK_MIN_ETA:
        f.append(f"weak separation: Otsu eta < {MASK_MIN_ETA:g}")
    if eta is None:
        f.append("mask fails: constant composite")
    return "; ".join(f)


# ------------------------------------------------------------------------------------------------
# counting plane by plane (KNOWN_ISSUES 259): the same numbers as from the whole stack in memory
# ------------------------------------------------------------------------------------------------
BLOCK = 1 << 18              # pixels counted at a time: np.bincount makes 8-byte copies, and small blocks stay in the processor cache
NEED_NAMED = 1e9             # bytes: an image that needs more is named before its work starts


def add_counts(hist: np.ndarray, values: np.ndarray) -> None:
    """Add the grey values to a histogram with one bin per grey value."""
    v = values.ravel()
    for i in range(0, v.size, BLOCK):
        n = np.bincount(v[i:i + BLOCK])
        hist[:n.size] += n


class ExactMedian:
    """np.median of float32 values that are never in memory together. They are given twice, in any order and any parts: `first`
    counts the upper 16 bits of each value, `second` the lower 16 bits of those that share them with a middle value.

    The bits of a float32, read as a whole number, sort like the values (`_order`), so the middle values are found exactly, not
    to the width of a bin. As in np.median, an even number of values gives the float32 mean of the two in the middle."""

    def __init__(self):
        self.n = 0
        self.upper = np.zeros(1 << 16, np.int64)
        self.lower = {}                                      # upper 16 bits of a middle value -> counts of the lower 16 bits

    @staticmethod
    def _order(x: np.ndarray) -> np.ndarray:
        b = x.view(np.uint32)
        return np.where(b >> 31, ~b, b | np.uint32(1 << 31))

    def first(self, x: np.ndarray) -> None:
        self.n += x.size
        self.upper += np.bincount(self._order(x) >> 16, minlength=1 << 16)

    def _ranks(self):
        return (self.n - 1) // 2, self.n // 2                # the same one twice for an odd number of values

    def between(self) -> None:
        """After the last `first`: which upper halves the middle values have."""
        if self.n:
            cdf = np.cumsum(self.upper)
            self.lower = {int(np.searchsorted(cdf, r, side="right")): np.zeros(1 << 16, np.int64) for r in self._ranks()}

    def second(self, x: np.ndarray) -> None:
        o = self._order(x)
        up = o >> 16
        for u, counts in self.lower.items():
            counts += np.bincount(o[up == u] & 0xFFFF, minlength=1 << 16)

    def result(self):
        if not self.n:
            return None
        cdf, mid = np.cumsum(self.upper), []
        for r in self._ranks():
            u = int(np.searchsorted(cdf, r, side="right"))
            if int(self.lower[u].sum()) != int(self.upper[u]):
                raise RuntimeError("the second reading of the planes gave other pixels than the first")
            low = int(np.searchsorted(np.cumsum(self.lower[u]), r - (int(cdf[u - 1]) if u else 0), side="right"))
            o = np.array([u << 16 | low], np.uint32)
            mid.append((o ^ np.uint32(1 << 31) if o[0] >> 31 else ~o).view(np.float32)[0])
        return float(np.median(np.array(mid, np.float32)))


def ratio_values(parts: dict, wanted):
    """The pixel-wise ratios of one part of the pixels, as (number in `wanted`, float32 values). parts: {channel: grey values of the
    same pixels}; wanted: [((channel, background), (channel, background))], numerator first. A pixel counts only where the
    denominator is above its background."""
    size = len(next(iter(parts.values())))
    for i in range(0, size, BLOCK):
        above = {k: parts[k[0]][i:i + BLOCK].astype(np.float32) - np.float32(k[1]) for k in {k for w in wanted for k in w} if k[0] in parts}
        ok = {k: above[k] > 0 for k in {w[1] for w in wanted} if k[0] in parts}
        for j, (num, den) in enumerate(wanted):
            if num[0] not in parts or den[0] not in parts:           # a plane that one of the two channels does not have
                continue
            yield j, above[num][ok[den]] / above[den][ok[den]]


def memory_need(n_pixels: int, n_fl: int, itemsize: int) -> float:
    """Bytes that process_item needs at most for an image, beside those of Python itself: per pixel of one plane, two planes of each
    fluorescence channel (projection, and the values inside the mask) and 24 bytes for the mask. The number of planes does not count."""
    return n_pixels * (2.0 * n_fl * itemsize + 24)


# ------------------------------------------------------------------------------------------------
# one catalogue item
# ------------------------------------------------------------------------------------------------
def source_identity(tif_path: str, stats_csv: str) -> dict:
    """What identifies the inputs of one item: absolute path, size and modification time (ns) of the OME-TIFF and of
    the lmproc statistics file. A cached result is reused only when this is identical (a re-converted or re-assigned
    OME-TIFF, or a rewritten statistics file, is recomputed). A file that does not exist gets size and time None."""
    out = {}
    for key, p in (("tif", tif_path), ("stats_csv", stats_csv)):
        try:
            s = os.stat(p)
            out.update({f"{key}_path": os.path.abspath(p), f"{key}_size": s.st_size, f"{key}_mtime_ns": s.st_mtime_ns})
        except (OSError, TypeError, ValueError):
            out.update({f"{key}_path": str(p), f"{key}_size": None, f"{key}_mtime_ns": None})
    return out


def _cell(v):
    return None if pd.isna(v) else f"{v:.9g}" if isinstance(v, (int, float, np.number)) else str(v)


def table_03(acq_item: pd.DataFrame) -> dict:
    """{channel: [name, emission class, exposure time in s]} of the fluorescence channels of an item in table 03, as text:
    all of that table that the results depend on. An exposure time of 0 is none, as in the results, and one text in that column
    (pandas then reads all of it as text) changes no other channel."""
    def seconds(v):
        n = pd.to_numeric(v, errors="coerce")
        return _cell(v if pd.isna(n) else float(n) or None)
    return {str(int(r.channel)): [_cell(getattr(r, "name", None)), _cell(getattr(r, "em_class", None)), seconds(getattr(r, "exposure_s", None))]
            for r in acq_item.itertuples()}


def of_another_table_03(cached: dict, now: dict, stats_csv: str) -> bool:
    """Whether a cached result was made with other settings of table 03 than `now` (table_03): the emission class or the
    exposure time of a channel was corrected since (KNOWN_ISSUES 117). The cache of 1.3.1 or earlier does not hold them, so
    they are taken from its results. These have no row for an RGB image, nor for a channel that is not in the table of
    `analyse`, and no exposure time when the mask is empty: that alone shows no other setting."""
    if "table_03" in cached:
        return cached["table_03"] != now
    if cached.get("is_rgb"):
        return False
    was = {str(m["channel"]): m for m in cached.get("metrics") or []}
    for c, m in was.items():
        if c not in now or [_cell(m.get("name")), _cell(m.get("em_class"))] != now[c][:2] or (
                "exposure_s" in m and _cell(m["exposure_s"]) != now[c][2]):
            return True
    new = set(now) - set(was)
    return bool(new) and bool(new & set(pd.read_csv(stats_csv)["channel"].map(_channel_key)))


_PERCENTILE, _CONSTANT = re.compile(r"([0-9.]+(?:e-?[0-9]+)?)th percentile"), re.compile(r"constant (-?[0-9.]+(?:e[-+]?[0-9]+)?)")


def background_rule(text, detector_class: str) -> tuple:
    """(constant or None, percentile) by which `analyse` has found the background of a channel, from the column background_method of its table: a camera offset
    that the configuration states, or a percentile of the projection (known issue 642). A table without that column: 0 for photon counting, else the 1st percentile."""
    if m := _CONSTANT.match(str(text)):
        return float(m[1]), 1.0
    if m := _PERCENTILE.match(str(text)):
        return None, float(m[1])
    return (0.0 if detector_class == "photon_counting" else None), 1.0


def absent_planes(tif: str) -> frozenset:
    """{(Z, C, T)} of the planes that the source file does not hold and that `analyse` leaves out, by the conversion record; the OME-TIFF has zeros there."""
    from lmproc.analysis import planes_not_recorded
    from lmproc.convert import recorded_conversion
    record = recorded_conversion(dict(out_tif=tif, out_base=os.path.basename(tif).removesuffix(".ome.tif")))[1]
    return frozenset(planes_not_recorded(record or {})[0])


def _left_out(gone) -> list:
    """The note of a result without the planes of absent_planes()."""
    return [f"{len(gone)} plane(s) are not in the source file and are left out"] if gone else []


def process_item(row: dict, acq_item: pd.DataFrame, cache_dir: str, force: bool = False, changed=()) -> dict:
    """Compute everything for one item; returns a dict that is also written to the cache. A cached result is
    returned only when source_identity() and table_03() of the item are unchanged, and when it was made without the planes that
    are not in the source file (1.4.2 and earlier counted their zeros, KNOWN_ISSUES 700). changed: the files of the cache that are
    not as the last run manifest lists them; an item with one of them is computed again, and so is one whose cache cannot
    be read."""
    iid = row["item_id"]
    cj, cz = os.path.join(cache_dir, iid + ".json"), os.path.join(cache_dir, iid + ".npz")
    stats_csv = os.path.join(row["analysis_dir"], row["image_name"] + "__intensity_stats.csv")
    ident, settings = source_identity(row["tif_path"], stats_csv), table_03(acq_item)
    if not force and os.path.exists(cj) and os.path.exists(cz):
        why = [f"{os.path.basename(p)} is not as the last run manifest lists it" for p in (cj, cz) if p in changed]
        cached = {}
        if not why:
            try:
                with open(cj, encoding="utf8") as fh:
                    cached = dict(json.load(fh))
            except (OSError, ValueError, TypeError) as err:
                why = [f"{os.path.basename(cj)} cannot be read ({type(err).__name__}: {err})"]
        if why:
            print(f"WARNING: {iid}: {'; '.join(why)}: the item is computed again", flush=True)
        elif cached.get("source_identity") == ident and not of_another_table_03(cached, settings, stats_csv) and all(
                v.get("status") == "ok" for v in cached.get("verify") or ()) and set(_left_out(absent_planes(row["tif_path"]))) <= set(
                cached.get("notes") or ()):     # reuse; a difference is looked at again, by the rules of this version
            note_kept(cj, [cz])
            return cached
    from .averages_thumbnails import IMAGE_MEASURED, image_of
    t0 = time.time()
    lm = pd.read_csv(stats_csv)
    res = {"item_id": iid, "tif_path": row["tif_path"], "source_identity": ident, IMAGE_MEASURED: image_of(row["tif_path"]), "table_03": settings, "metrics": [], "ratios": [],
           "verify": [], "mask": {}, "notes": []}
    st = OmeStack(row["tif_path"])
    try:
        res.update(size_z=st.sz, size_t=st.st, size_c=st.nc, size_y=st.sy, size_x=st.sx, dtype=str(st.dtype),
                   is_rgb=bool(st.is_rgb), n_planes=st.sz * st.st)
        sat = recorded_saturation(lm) or saturation_value(st.dtype, st.sig_bits)
        nbin = int(np.iinfo(st.dtype).max) + 1
        npl = st.sz * st.st
        gone = absent_planes(row["tif_path"])
        planes_of = {c: [(t, z) for t in range(st.st) for z in range(st.sz) if (z, c, t) not in gone] for c in range(st.nc)}
        res["notes"] += _left_out(gone)
        em = {int(r.channel): r for r in acq_item.itertuples()}        # classified fluorescence channels
        # ---------------- RGB images: verification of the per-sample statistics only -------------
        if st.is_rgb:
            for c in range(st.nc):
                hs = [np.zeros(nbin, np.int64) for _ in range(st.spp)]
                for t, z in planes_of[c]:
                    a = st.plane(z, c, t)
                    for s in range(st.spp):
                        hs[s] += np.bincount(a[..., s].ravel(), minlength=nbin)
                for s in range(st.spp):
                    key = f"{c}:{'RGB'[s] if s < 3 else 'S' + str(s)}"
                    mine = hist_stats(hs[s], PCTS_VERIFY)
                    mine["median"] = mine.get("p50")
                    mine["n_pixels"] = mine.pop("n")
                    mine["saturated_n"] = int(hs[s][int(sat):].sum())
                    res["verify"] += _compare(iid, key, "all_voxels", mine, lm)
            res["notes"].append("RGB image: no fluorescence channel")
            res["seconds"] = time.time() - t0
            _write_cache(res, {}, cj, cz)
            return res
        # ---------------- one pass per channel: histograms, MIP, verification --------------------
        lm_ch = {}
        for r in lm.itertuples():
            try:
                lm_ch.setdefault(int(r.channel), r)
            except (TypeError, ValueError):
                pass
        # the planes are read one at a time and never kept: a stack does not have to fit into memory (KNOWN_ISSUES 259)
        def plane(z, c, t):
            a = st.plane(z, c, t)
            if a.shape != (st.sy, st.sx) or a.dtype != st.dtype:        # a plane unlike the first one: into its form, or an error
                b = np.empty((st.sy, st.sx), st.dtype)
                b[...] = a
                return b
            return a

        need = memory_need(st.sy * st.sx, sum(c in em and c in lm_ch for c in range(st.nc)), st.dtype.itemsize)
        if need > NEED_NAMED:                   # before the work: a program that the system ends cannot write a message
            print(f"{iid}: {st.sx} x {st.sy} pixels, {st.nc} channel(s): needs up to about {need / 1e9:.1f} GB of memory. If the run ends here without "
                  "a message, use fewer --workers", flush=True)
        mips, bgs, hists = {}, {}, {}
        meta = {}
        for c in range(st.nc):
            lr = lm_ch.get(c)
            role = getattr(lr, "role", None) if lr is not None else None
            if lr is None or not planes_of[c]:  # channel skipped by lmproc (e.g. MeanArrivalTime): not an intensity
                continue
            is_fl = c in em
            h_all, h_mip, mip = np.zeros(nbin, np.int64), np.zeros(nbin, np.int64), None
            for t, z in planes_of[c]:
                a = plane(z, c, t)
                add_counts(h_all, a)
                mip = a.copy() if mip is None else np.maximum(mip, a, out=mip)
            add_counts(h_mip, mip)
            dc = str(getattr(lr, "detector_class", "unknown"))
            # background: lmproc rule, recomputed from the pixels
            p1_mip = float(np.percentile(mip.ravel(), 1.0, method="inverted_cdf"))
            constant, pct = background_rule(getattr(lr, "background_method", ""), dc)
            if constant is not None:
                bg, bg_txt = constant, f"constant {constant} ({dc})"
            else:
                bg = p1_mip if pct == 1 else float(np.percentile(mip.ravel(), pct, method="inverted_cdf"))
                bg_txt = f"{pct}th percentile of the MIP ({dc})"
            if "deconvolved" in str(getattr(lr, "background_method", "")):
                bg_txt += "; deconvolved data: an intensity floor, not a camera offset"
            for pop, hh in (("all_voxels", h_all), ("mip", h_mip)):
                mine = hist_stats(hh, PCTS_VERIFY)
                mine["median"] = mine.get("p50")
                mine["n_pixels"] = mine.pop("n")
                mine["saturated_n"] = int(hh[int(sat):].sum())
                mine["background"] = bg
                mine["mip_p1"] = p1_mip
                res["verify"] += _compare(iid, c, pop, mine, lm)
                meta[(c, pop)] = mine
            # population-consistent background of the all-voxel population: the same rule (1st percentile, or 0 for
            # photon counting) applied to ALL voxels instead of the MIP. Identical to the lmproc background for a
            # single plane; for stacks / time series the lmproc value (a MIP percentile) over-subtracts all-voxel means.
            bg_all = constant if constant is not None else float(meta[(c, "all_voxels")]["p1"] if pct == 1 else hist_stats(h_all, (pct,))[f"p{pct:g}"])
            meta[c] = dict(role=role, detector_class=dc, name=getattr(lr, "name", None), bg=bg, bg_txt=bg_txt, bg_all=bg_all,
                           bg_all_txt=f"constant {constant} ({dc})" if constant is not None else f"{pct}th percentile of all voxels")
            if is_fl:
                mips[c], bgs[c] = mip, bg
                hists[c] = (h_all, h_mip)
        res["n_fl_channels"] = len(mips)
        if not mips:
            res["notes"].append("no classified fluorescence channel (transmitted light only or channels unnamed)")
            res["seconds"] = time.time() - t0
            _write_cache(res, {}, cj, cz)
            return res
        # ---------------- tissue mask (once per image) -------------------------------------------
        mask, mdiag = tissue_mask(mips, bgs)
        nmask = int(mask.sum())
        frac = nmask / mask.size
        res["mask"] = dict(mdiag, mask_n_pixels=nmask, mask_fraction=frac, mask_flag=mask_flag(frac, mdiag.get("mask_eta")),
                           mask_channels=";".join(str(c) for c in sorted(mips)),
                           mask_definition=f"log1p(gaussian(sum_c max(MIP_c - bg_c, 0), sigma={MASK_SIGMA_PX:g} px)) > Otsu ({MASK_BINS} bins)")
        # ---------------- in-mask statistics, exact histograms -----------------------------------
        chs = sorted(mips)

        def in_mask(pop):
            """The grey values inside the mask, {channel: values}, plane by plane: a second (and third) reading of the file."""
            if pop == "mip" or npl == 1:
                yield {c: mips[c][mask] for c in chs}
                return
            for t in range(st.st):
                for z in range(st.sz):
                    if there := [c for c in chs if (z, c, t) not in gone]:
                        yield {c: plane(z, c, t)[mask] for c in there}

        # every ordered pair of fluorescence channels, with the lmproc background and with that of the population
        levels = {(c, pop): (bgs[c], meta[c]["bg_all"] if pop == "all_voxels" else bgs[c]) for c in chs for pop in ("all_voxels", "mip")}
        wanted = {pop: list(dict.fromkeys(((n, levels[n, pop][k]), (d, levels[d, pop][k])) for n in chs for d in chs if n != d for k in (0, 1)))
                  for pop in ("all_voxels", "mip")}
        inside, medians = {}, {}
        for pop in ("all_voxels", "mip"):
            for c in chs:
                inside[c, pop] = np.zeros(nbin, np.int64)
            med = [ExactMedian() for _ in wanted[pop]]
            for parts in in_mask(pop):
                for c in parts:
                    add_counts(inside[c, pop], parts[c])
                for j, x in ratio_values(parts, wanted[pop]):
                    med[j].first(x)
            for m in med:
                m.between()
            if any(m.n for m in med):
                for parts in in_mask(pop):
                    for j, x in ratio_values(parts, wanted[pop]):
                        med[j].second(x)
            medians[pop] = {w: (m.result(), m.n) for w, m in zip(wanted[pop], med)}
        npz = {}
        inmask = {}
        for c in chs:
            for pop, hh in (("all_voxels", hists[c][0]), ("mip", hists[c][1])):
                hm = inside[c, pop]
                s = hist_stats(hm, (50, 99, 99.9))
                bg = bgs[c]
                bgp = meta[c]["bg_all"] if pop == "all_voxels" else bg      # population-consistent background
                w = meta[(c, pop)]
                e = em[c]
                expo = float(e.exposure_s) if pd.notna(e.exposure_s) else None
                m = dict(item_id=iid, channel=c, name=e.name, em_class=e.em_class, role=meta[c]["role"],
                         detector_class=meta[c]["detector_class"], population=pop,
                         size_z=st.sz, size_t=st.st, n_planes=npl, dtype=str(st.dtype),
                         n_pixels=w["n_pixels"], raw_min=w["min"], raw_max=w["max"], raw_mean=w["mean"],
                         raw_median=w["median"], raw_p99=w["p99"], raw_p99_9=w["p99.9"],
                         saturation_value=sat, saturated_n=w["saturated_n"],
                         saturated_fraction=w["saturated_n"] / w["n_pixels"],
                         background=bg, background_method=meta[c]["bg_txt"], background_population=bgp,
                         background_population_method=("same as lmproc background" if (pop == "mip" or npl == 1) else
                                                       meta[c]["bg_all_txt"]),
                         popbg_mean_image=w["mean"] - bgp,
                         bgsub_mean_image=w["mean"] - bg, bgsub_p99_image=w["p99"] - bg, bgsub_p99_9_image=w["p99.9"] - bg,
                         mask_fraction=frac, mask_flag=res["mask"]["mask_flag"], mask_n=s.get("n", 0))
                if s.get("n", 0):
                    nsat = int(hm[int(sat):].sum())
                    m.update(mask_raw_mean=s["mean"], mask_bgsub_mean=s["mean"] - bg, mask_bgsub_median=s["p50"] - bg,
                             mask_bgsub_p99=s["p99"] - bg, mask_bgsub_p99_9=s["p99.9"] - bg, mask_bgsub_sd=s["sd"],
                             mask_saturated_fraction=nsat / s["n"],
                             mask_popbg_mean=s["mean"] - bgp, mask_popbg_median=s["p50"] - bgp,
                             mask_popbg_p99=s["p99"] - bgp, mask_popbg_p99_9=s["p99.9"] - bgp)
                    if expo:
                        m.update(exposure_s=expo, mask_bgsub_mean_cps=(s["mean"] - bg) / expo)
                    else:
                        m.update(exposure_s=None, mask_bgsub_mean_cps=None)
                res["metrics"].append(m)
                nzv = np.nonzero(hm)[0]
                npz[f"c{c}_{pop}_v"] = nzv.astype(np.int32)       # grey values present in the mask
                npz[f"c{c}_{pop}_n"] = hm[nzv]                    # exact pixel counts
                nzw = np.nonzero(hh)[0]                           # whole frame (no mask): sensitivity analysis
                npz[f"c{c}_{pop}_wv"] = nzw.astype(np.int32)
                npz[f"c{c}_{pop}_wn"] = hh[nzw]
                inmask[(c, pop)] = (s.get("n", 0), bg, s.get("mean"), bgp)
        # ---------------- channel ratios: every ordered pair of fluorescence channels ------------
        for pop in ("all_voxels", "mip"):
            for i, a in enumerate(chs):
                for b in chs[i + 1:]:
                    na, bga, ma, bpa = inmask[(a, pop)]
                    nb, bgb, mb, bpb = inmask[(b, pop)]
                    if na == 0:
                        continue
                    if gone and pop == "all_voxels":                 # the pixels of the planes that both channels have
                        na = nb = nmask * len(set(planes_of[a]) & set(planes_of[b])) or 1
                    for num, den, n, mn, md, bn, bd, pn, pd_ in ((a, b, nb, ma, mb, bga, bgb, bpa, bpb),
                                                                 (b, a, na, mb, ma, bgb, bga, bpb, bpa)):
                        (med, k), (medp, kp) = medians[pop][(num, bn), (den, bd)], medians[pop][(num, pn), (den, pd_)]
                        vf, vfp = k / n, kp / n
                        dm, dmp = md - bd, md - pd_
                        res["ratios"].append(dict(item_id=iid, population=pop, num_channel=num, den_channel=den,
                                                  num_name=em[num].name, den_name=em[den].name,
                                                  num_em_class=em[num].em_class, den_em_class=em[den].em_class,
                                                  ratio_of_means=((mn - bn) / dm) if dm > 0 else None,
                                                  num_mask_bgsub_mean=mn - bn, den_mask_bgsub_mean=dm,
                                                  median_pixel_ratio=med, pixel_ratio_valid_fraction=vf,
                                                  ratio_of_means_popbg=((mn - pn) / dmp) if dmp > 0 else None,
                                                  num_mask_popbg_mean=mn - pn, den_mask_popbg_mean=dmp,
                                                  median_pixel_ratio_popbg=medp, pixel_ratio_valid_fraction_popbg=vfp))
        res["seconds"] = time.time() - t0
        _write_cache(res, npz, cj, cz)
        return res
    finally:
        st.close()


_CMP = ("n_pixels", "min", "max", "mean", "median", "sd", "saturated_n", "background", "mip_p1") + tuple(f"p{p:g}" for p in PCTS_VERIFY)


def _channel_key(v) -> str:
    """Channel label as text; a number read as float ('0.0' when the column holds a NaN) equals its integer '0'."""
    s = str(v).strip()
    try:
        f = float(s)
    except ValueError:
        return s                                        # RGB sample keys such as '0:R'
    return str(int(f)) if f.is_integer() else s


def _compare(iid, channel, pop, mine: dict, lm: pd.DataFrame) -> list:
    """Compare my statistics with the lmproc row (same channel, same population). Rows that cannot be compared are
    returned with a status other than 'ok' / 'MISMATCH' ('no lmproc row', 'lmproc value missing', 'no lmproc
    statistic') so that they are counted as not compared."""
    sub = lm[(lm["channel"].map(_channel_key) == _channel_key(channel)) & (lm["population"] == pop)]
    out = []
    if sub.empty:
        if pop == "all_voxels" or not str(channel).count(":"):
            out.append(dict(item_id=iid, channel=str(channel), population=pop, statistic="(row)", mine=None, lmproc=None,
                            abs_dev=None, status="no lmproc row"))
        return out
    r = sub.iloc[0]
    for k in _CMP:
        if k not in mine or k not in r.index:
            continue
        lv = r[k]
        if pd.isna(lv):
            if k in ("background", "mip_p1"):
                continue
            out.append(dict(item_id=iid, channel=str(channel), population=pop, statistic=k, mine=mine[k], lmproc=None,
                            abs_dev=None, status="lmproc value missing"))
            continue
        d = abs(float(mine[k]) - float(lv))
        out.append(dict(item_id=iid, channel=str(channel), population=pop, statistic=k, mine=float(mine[k]),
                        lmproc=float(lv), abs_dev=d, status="ok" if d <= 1e-6 * max(1.0, abs(float(lv))) else "MISMATCH"))
    if not out:                                         # the lmproc row holds none of the statistics compared here
        out.append(dict(item_id=iid, channel=str(channel), population=pop, statistic="(row)", mine=None, lmproc=None,
                        abs_dev=None, status="no lmproc statistic"))
    return out


def _write_cache(res: dict, npz: dict, cj: str, cz: str):
    # same bytes on every platform (improc.provenance.savez); the JSON holds the run time of the item, so the
    # manifest classes it as a run record (docs/PROVENANCE.md)
    from improc.provenance import savez
    savez(cz, compressed=True, **npz)
    with written_whole(cj, [cz]) as tmp, open(tmp, "w", encoding="utf8") as fh:
        json.dump(res, fh)


# ------------------------------------------------------------------------------------------------
# provenance of output-name collisions (an item not converted because its output name was taken)
# ------------------------------------------------------------------------------------------------
def provenance(ca: pd.DataFrame, rec: pd.DataFrame) -> pd.DataFrame:
    """Which raw .vsi does each surviving OME-TIFF of a colliding pair come from? Evidence: the
    conversion JSON 'source', the plane SHA-256 list in that JSON recomputed from the OME-TIFF, the
    raw path inside the OME-XML, and the catalogue raw_rel of both members of the pair."""
    cai, reci = ca.set_index("item_id"), rec.set_index("item_id")
    nc = ca[ca["assessability"].astype(str).str.contains("not converted")]
    rows = []
    norm = lambda s: str(s).replace("/", "\\").lower()
    for twin in nc["item_id"]:
        owners = ca[(ca["tif_path"] == cai.loc[twin, "tif_path"]) & (ca["item_id"] != twin)]["item_id"].tolist()
        for a in owners:
            x = cai.loc[a]
            cjp = os.path.join(os.path.dirname(os.path.dirname(x.tif_path)), "meta", x.image_name + ".conversion.json")
            with open(cjp, encoding="utf8") as fh:
                j = json.load(fh)
            with tifffile.TiffFile(x.tif_path) as tf:
                hs = [hashlib.sha256(np.ascontiguousarray(p.asarray()).tobytes()).hexdigest() for p in tf.pages]
                xml = tf.ome_metadata or ""
            src = j["source"]
            rows.append(dict(item_id=a, colliding_item_not_converted=twin, ome_tiff=x.tif_path, conversion_json_source=src,
                             tif_plane_sha256_equal_conversion_json=(hs == j.get("plane_sha256")), n_planes=len(hs),
                             ome_xml_contains_source_path=norm(src) in norm(xml.replace("\\\\", "\\")),
                             catalogue_raw_rel_item=reci.loc[a, "raw_rel"], catalogue_raw_rel_colliding=reci.loc[twin, "raw_rel"],
                             source_is_item_raw=norm(src).endswith(norm(reci.loc[a, "raw_rel"])),
                             source_is_colliding_raw=norm(src).endswith(norm(reci.loc[twin, "raw_rel"]))))
    return pd.DataFrame(rows, columns=PROV_COLUMNS)      # columns kept when no item collides


PROV_COLUMNS = ["item_id", "colliding_item_not_converted", "ome_tiff", "conversion_json_source", "tif_plane_sha256_equal_conversion_json",
                "n_planes", "ome_xml_contains_source_path", "catalogue_raw_rel_item", "catalogue_raw_rel_colliding", "source_is_item_raw",
                "source_is_colliding_raw"]


# ------------------------------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m lmproc.qc intensity-metrics", allow_abbrev=False, description=__doc__.split("\n")[1])
    ap.add_argument("--qc", required=True, help="QC folder with tables 01, 03, 04")
    ap.add_argument("--out", default=None, help="output folder (default <qc>/intensity)")
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--items", default=None, help="comma-separated item ids (testing only)")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    if ndi is None:
        print("intensity-metrics needs the package scipy: python -m pip install 'improc-microscopy[qc]'", file=sys.stderr)
        return 2
    out = a.out or os.path.join(a.qc, "intensity")
    from lmproc.qc.guards import begin_metrics, refuse_inside_repository
    refuse_inside_repository({"--out" if a.out else "--qc (output <qc>/intensity)": out})
    cache = os.path.join(out, "_cache")
    os.makedirs(cache, exist_ok=True)
    from lmproc.qc.schema import ID_DTYPES                       # item ids are text
    ca = pd.read_csv(os.path.join(a.qc, "04_control_assignment.csv"), dtype=ID_DTYPES)
    acq = pd.read_csv(os.path.join(a.qc, "03_acquisition_settings_per_channel.csv"), dtype=ID_DTYPES)
    rec = pd.read_csv(os.path.join(a.qc, "01_sheet_catalogue_reconciliation.csv"), dtype=ID_DTYPES)
    acq = acq[acq["em_class"].isin(FL_CLASSES)]
    todo = ca[~ca["assessability"].astype(str).str.contains("not converted")].copy()
    if a.items:
        todo = todo[todo["item_id"].isin(a.items.split(","))]
    # explicit checks (not assert: they must also hold under python -O); nothing is computed when one fails
    missing = todo.loc[~todo["tif_path"].map(lambda p: isinstance(p, str) and os.path.exists(p)), "item_id"].tolist()
    if missing:
        print(f"ERROR missing OME-TIFF: tif_path of {len(missing)} converted item(s) of table 04 does not exist: "
              f"{', '.join(map(str, missing[:10]))}{' ...' if len(missing) > 10 else ''}", file=sys.stderr)
        return 1
    shared = todo[todo["tif_path"].duplicated(keep=False)]
    if len(shared):
        print("ERROR two converted items share one OME-TIFF: " + "; ".join(
            f"{p}: {', '.join(map(str, g['item_id']))}" for p, g in shared.groupby("tif_path")), file=sys.stderr)
        return 1
    begin_metrics(out)                                           # until the record of this run is written, no later step uses the tables
    todo["fsize"] = todo["tif_path"].map(os.path.getsize)
    todo = todo.sort_values("fsize", ascending=False)             # big stacks first
    acq_by = {k: v for k, v in acq.groupby("item_id")}
    empty = acq.iloc[0:0]
    changed = set() if a.force else set(changed_since_listed(
        [os.path.join(cache, i + e) for i in todo["item_id"] for e in (".json", ".npz")], a.qc, out))          # run with --out or without
    results, errors = {}, {}
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = {ex.submit(process_item, r, acq_by.get(r["item_id"], empty), cache, a.force, changed): r["item_id"]
                for r in todo.to_dict("records")}
        for n, f in enumerate(as_completed(futs), 1):
            iid = futs[f]
            try:
                results[iid] = f.result()
            except Exception as e:                                   # never hide a failure
                errors[iid] = "".join(traceback.format_exception_only(type(e), e)).strip()
                print(f"ERROR {iid}: {errors[iid]}", flush=True)
            if n % 25 == 0 or n == len(futs):
                print(f"{n}/{len(futs)} items, {time.time() - t0:.0f} s", flush=True)
    # ---------------- assemble tables ---------------------------------------------------------
    order = [i for i in ca["item_id"] if i in results]
    met = pd.DataFrame([m for i in order for m in results[i]["metrics"]])
    rat = pd.DataFrame([m for i in order for m in results[i]["ratios"]])
    if not len(rat):                                 # one fluorescence channel per image: a table without rows, but with its columns
        rat = pd.DataFrame(columns=RATIO_COLUMNS)
    ver = pd.DataFrame([m for i in order for m in results[i]["verify"]],
                       columns=["item_id", "channel", "population", "statistic", "mine", "lmproc", "abs_dev", "status"])   # columns kept when nothing was compared
    msk = pd.DataFrame([dict(item_id=i, size_z=results[i].get("size_z"), size_t=results[i].get("size_t"),
                             n_planes=results[i].get("n_planes"), size_y=results[i].get("size_y"), size_x=results[i].get("size_x"),
                             dtype=results[i].get("dtype"), is_rgb=results[i].get("is_rgb"),
                             n_fl_channels=results[i].get("n_fl_channels", 0), notes="; ".join(results[i].get("notes", [])),
                             **results[i].get("mask", {})) for i in order])
    # run times are a record of the run, not data: they go to a log of their own (a run record in the manifest), so
    # per_image_mask.csv has the same bytes in every run (until 1.1.0 it held a column `seconds`)
    pd.DataFrame([dict(item_id=i, seconds=results[i].get("seconds")) for i in order],
                 columns=["item_id", "seconds"]).to_csv(os.path.join(out, "intensity_metrics_log.csv"), index=False)
    # mask flag text is derived from the stored numbers at assembly time (so the wording can change without recomputation)
    if len(msk) and "mask_fraction" in msk:
        msk["mask_flag"] = [mask_flag(f, None if pd.isna(e) else e) if pd.notna(f) else "" for f, e in zip(msk["mask_fraction"], msk["mask_eta"])]
        met["mask_flag"] = met["item_id"].map(msk.set_index("item_id")["mask_flag"])
    met.to_csv(os.path.join(out, "per_image_channel_metrics.csv"), index=False)
    rat.to_csv(os.path.join(out, "per_image_channel_ratios.csv"), index=False)
    msk.to_csv(os.path.join(out, "per_image_mask.csv"), index=False)
    ver.to_csv(os.path.join(out, "verification_vs_intensity_stats.csv"), index=False)
    prov = provenance(ca, rec)
    prov.to_csv(os.path.join(out, "provenance_collision_items.csv"), index=False)
    cmpd = ver[ver["abs_dev"].notna()]
    summ = dict(author=AUTHOR,   # no creation time and no run time (since 1.2.0): both are records of the run
                n_items_requested=int(len(todo)), n_items_done=int(len(results)), n_errors=len(errors), errors=errors,
                n_items_with_metrics=int(met["item_id"].nunique()) if len(met) else 0,
                n_metric_rows=int(len(met)), n_ratio_rows=int(len(rat)),
                n_comparisons=int(len(cmpd)), n_items_compared=int(cmpd["item_id"].nunique()),
                max_abs_dev_per_statistic={k: float(v) for k, v in cmpd.groupby("statistic")["abs_dev"].max().items()},
                max_abs_dev_overall=float(cmpd["abs_dev"].max()) if len(cmpd) else None,
                n_mismatch=int((ver["status"] == "MISMATCH").sum()),
                mismatch_items=sorted(ver.loc[ver["status"] == "MISMATCH", "item_id"].unique().tolist()),
                other_status=ver.loc[~ver["status"].isin(["ok", "MISMATCH"]), "status"].value_counts().to_dict(),
                other_status_items=sorted(ver.loc[~ver["status"].isin(["ok", "MISMATCH"]), "item_id"].unique()
                                          .tolist()),
                items_not_compared=[i for i in order if i not in set(cmpd["item_id"])])
    print(f"intensity-metrics: {time.time() - t0:.0f} s", flush=True)
    with open(os.path.join(out, "verification_summary.json"), "w", encoding="utf8") as fh:
        json.dump(summ, fh, indent=1)
    print(json.dumps({k: v for k, v in summ.items() if k != "errors"}, indent=1))
    # the step succeeds only when every item was processed and every statistic of it was compared and agreed
    failed = []
    if errors:
        failed.append(f"{len(errors)} item(s) failed: {', '.join(sorted(map(str, errors)))}")
    if summ["n_mismatch"]:
        failed.append(f"{summ['n_mismatch']} statistic(s) differ from lmproc (MISMATCH) in item(s) "
                      f"{', '.join(map(str, summ['mismatch_items']))}: run the step analyse of lmproc for them if they were converted again since, or analysed with 1.4.2 or earlier, then this step")
    if summ["other_status"]:
        failed.append(f"rows not compared with lmproc {summ['other_status']} in item(s) "
                      f"{', '.join(map(str, summ['other_status_items']))}")
    if summ["items_not_compared"]:
        failed.append(f"{len(summ['items_not_compared'])} processed item(s) with no statistic compared: "
                      f"{', '.join(map(str, summ['items_not_compared']))}")
    for f in failed:
        print(f"FAILED: {f} (verification_vs_intensity_stats.csv)", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
