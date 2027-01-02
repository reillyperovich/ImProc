# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.analysis - STEP 'analyse': per-micrograph intensity analysis figures,
tables and sidecars, written next to the converted data.

    python -m lmproc --config <run config> --steps analyse [--match RE] [--limit N] [--force]

INPUT (per converted series; nothing else is read)
    <session>/tif/<base>.ome.tif        the verified lossless OME-TIFF (pixels,
                                        OME-XML: sizes, pixel sizes, plane map,
                                        DeltaT, SignificantBits, channel names)
    <session>/meta/<base>.conversion.json  status, source SHA-256, plane SHA-256
    <session>/meta/<base>.proj.npz      the projection lmproc render used (for
                                        identical display ranges; recomputed
                                        from the OME-TIFF when absent)
    catalogue row (catalog_series.csv)  source path + series, channel roles,
                                        colours, dyes, detector mode
    Vendor metadata (spectral.py): LIF XML (liffile, read-only),
                                        <base>.original_metadata.json (cellSens)

OUTPUT  <analysis root>/<session folder>/analysis/<base>__<kind>.{png,pdf,csv,json}
    kind = chNN_intensity   MIP panel + raw-count histogram, one per channel
           intensity_stats  one CSV row per channel x population (all voxels / MIP)
           z_profile        mean and 99th percentile vs z (um), z-stacks only
           t_profile        mean vs time (s) + bleaching ratio, time series only
           rgb_histogram    colour-camera (BX53) images: R, G, B histograms only
           spectral_windows / emission_profile   see lmproc/spectral.py
           FLIM products    lmproc/flim.py (separate track), raw LifFlimImage only
    <work_dir>/reports/analysis_index.csv    every figure: series, file, kind,
                                             channel, scale_bar_um, notes
    <work_dir>/reports/analysis_skipped.csv  every series/channel/kind not made + reason
    <work_dir>/reports/spectral_missing.csv  every spectral field absent from metadata

DEFINITIONS (all parameters in config/lmproc/blocks/analysis.yaml, copied into every sidecar)
    populations   'all_voxels' = every pixel of every plane of the channel
                  (all Z and T) at full resolution; 'mip' = the per-channel
                  maximum-intensity projection over Z (and T for time series,
                  analysis.intensity.projection) at full resolution.
    percentiles   exact, numpy method 'inverted_cdf' (smallest value v with
                  CDF(v) >= p), computed from exact integer histograms.
    saturation    2**bits - 1, bits = OME Pixels SignificantBits (vendor bit
                  depth) if present, else the storage dtype; float data: none.
                  Of a .lif, .czi and .vsi the bits that the file states, which
                  Bio-Formats does not pass on (bits_of_the_file).
                  saturated fraction = fraction of voxels >= saturation value.
    background    per detector class (camera | photon_counting | integrating |
                  unknown): 'mip_percentile' (p-th percentile of the MIP, e.g.
                  sCMOS camera offset) or 'constant' (photon counting: 0). The
                  1st percentile of the MIP is ALWAYS reported as well.
    Otsu mask     Otsu (1979) threshold on the channel MIP (exact integer
                  histogram; 256 bins for float data); mask = MIP > threshold.
                  'mean above background' = mean(MIP[mask]) - background.
    display       linear; lo/hi = render.fl_percentiles / tl_percentiles of the
                  SAME projection lmproc render used (identical to the PNG
                  ranges); greyscale; block-averaged to <= figure_panel_max_px
                  for the figure only; calibrated scale bar via
                  lmproc.scalebar (no calibration -> no bar, reason listed).
    No pixel is altered in any output; nothing non-linear is applied.

Credit: Reilly Perovich (ORCID 0009-0002-2767-9060).
"""
from __future__ import annotations

import functools
import glob
import hashlib
import json
import math
import os
import re
import struct
import xml.etree.ElementTree as ET

import numpy as np

from improc import provenance as _prov   # disclosed provenance record in metadata (docs/PROVENANCE.md)

AUTHOR = "Reilly Perovich, ORCID 0009-0002-2767-9060"
ORCID_URL = "https://orcid.org/0009-0002-2767-9060"

# ---------------------------------------------------------------------------
# configuration
# ---------------------------------------------------------------------------
# Documented in config/lmproc/blocks/analysis.yaml; used only for keys missing from
# an older config so that old configs keep working.
DEFAULTS = {
    "output_root": None,              # null = the session folders of output_root
    "combined_dir": "analysis_ALL",   # lmproc/combine.py: <session>/<combined_dir>/<base>__analysis_ALL.pdf
    "figure_panel_max_px": 1024,
    "intensity": {
        "projection": "z_and_t",      # MIP over Z (t=0) 'z_t0' or over Z and T 'z_and_t'
        "percentiles": [1, 50, 99, 99.99],
        "table_percentiles": [0.1, 1, 5, 25, 50, 75, 95, 99, 99.9, 99.99],
        "histogram_max_bins": 1024,
        "float_bins": 256,
        "background": {
            "camera": {"method": "mip_percentile", "percentile": 1.0},
            "photon_counting": {"method": "constant", "value": 0.0},
            "integrating": {"method": "mip_percentile", "percentile": 1.0},
            "unknown": {"method": "mip_percentile", "percentile": 1.0},
        },
        "skip_channel_types": ["MeanArrivalTime"],
        "z_profile_percentile": 99.0,
        "otsu_min_mask_fraction": 0.001,
    },
    "spectral": {
        "axis_nm": [350, 800],
        "min_channels_for_profile": 2,
        "laser_min_intensity_percent": 0.0,   # a LIF laser line is 'on' when IntensityDev > this
        "cellsens_band_regex": r"^B(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)$",
        "cellsens_dichroic_regex": r"^D\d+(?:/\d+)+",
    },
    "flim": {},
}


def _deep_merge(a: dict, b: dict) -> dict:
    out = dict(a)
    for k, v in (b or {}).items():
        out[k] = _deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


# Block file shipped with this repository, and the relative path used by earlier
# versions of this package (still accepted in `analysis_config`, mapped to the new one
# when no file exists at the old place).
BLOCK_FILE = os.path.join("config", "lmproc", "blocks", "analysis.yaml")
LEGACY_BLOCK_FILES = {"config/blocks/analysis.yaml": BLOCK_FILE}


def settings(cfg: dict, repo: str | None = None) -> dict:
    """analysis settings = DEFAULTS <- config/lmproc/blocks/analysis.yaml <- cfg['analysis'].
    The block file is cfg['analysis_config'] (relative to the repo) or
    config/lmproc/blocks/analysis.yaml. `repo` = the repository root
    (default: the folder above this package). When the repository has no
    config/lmproc/blocks/analysis.yaml (an installed package), the default block
    file is the copy installed with the package (improc.resources); any other
    block file named in cfg['analysis_config'] is never replaced by it."""
    import yaml
    a = dict(DEFAULTS)
    p = block_file(cfg, repo)
    if os.path.exists(p) or cfg.get("analysis_config"):      # a file that was named and is gone is an error, not the defaults
        with open(p, encoding="utf8") as fh:
            a = _deep_merge(a, (yaml.safe_load(fh) or {}).get("analysis") or {})
        a["_block_file"] = p
    if cfg.get("work_dir"):                       # the table of `convert`, for inputs_can_be_read
        a["_source_hashes"] = os.path.join(cfg["work_dir"], "source_hashes.csv")
        a["_catalogue"] = os.path.join(cfg["work_dir"], "catalog_series.csv")
    if cfg.get("render"):                         # the image panels have the display range of the PNGs (group_range)
        a["_render"] = cfg["render"]
    return _deep_merge(a, cfg.get("analysis") or {})


def block_file(cfg: dict, repo: str | None = None) -> str:
    """The path of the block file that settings() reads; it need not exist."""
    repo = repo or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = cfg.get("analysis_config") or BLOCK_FILE
    if not os.path.isabs(p):
        legacy = LEGACY_BLOCK_FILES.get(str(p).replace("\\", "/"))
        if legacy and not os.path.exists(os.path.join(repo, p)):
            p = legacy
        rel = p
        p = os.path.join(repo, p)
        if not os.path.exists(p) and os.path.normcase(os.path.normpath(rel)) == os.path.normcase(BLOCK_FILE):
            from improc import resources as _rs
            q = _rs.candidates(BLOCK_FILE.replace(os.sep, "/"))[1]
            if os.path.exists(q):
                p = q
    return p


# ---------------------------------------------------------------------------
# figure style (figure-style rules: open frame, 3-size ladder, Type-42 fonts,
# 300-dpi PNG + vector PDF, colour-blind-safe Okabe-Ito palette)
# ---------------------------------------------------------------------------
FIGURE_DPI = 300
STYLE_RC = {
    "font.family": "sans-serif", "font.sans-serif": ["DejaVu Sans"],
    "font.size": 8, "axes.labelsize": 8, "axes.titlesize": 8, "legend.fontsize": 7,
    "xtick.labelsize": 6, "ytick.labelsize": 6, "axes.linewidth": 0.6,
    "xtick.direction": "out", "ytick.direction": "out", "xtick.major.size": 3, "ytick.major.size": 3,
    "xtick.major.width": 0.6, "ytick.major.width": 0.6, "axes.spines.top": False,
    "axes.spines.right": False, "axes.grid": False, "legend.frameon": False,
    "figure.dpi": 100, "savefig.dpi": FIGURE_DPI, "axes.titleweight": "normal", "axes.titlelocation": "left",
    "lines.linewidth": 1.2, "patch.linewidth": 0.6, "pdf.fonttype": 42, "ps.fonttype": 42,
    "image.interpolation": "nearest",
}
# Okabe & Ito (2008) colour-blind-safe palette, bound to lmproc channel colours
OKABE_ITO = {"green": "#009E73", "red": "#D55E00", "magenta": "#CC79A7", "blue": "#0072B2",
             "cyan": "#56B4E9", "yellow": "#E69F00", "grey": "#000000", None: "#000000"}
ALARM = "#D55E00"           # saturation line (alarm hue; never a data series colour in that panel)
NEUTRAL = "#555555"


def chan_colour(ch: dict, k: int = 0) -> str:
    seq = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00", "#000000", "#F0E442"]
    c = ch.get("colour")
    return OKABE_ITO[c] if c in OKABE_ITO and c is not None else seq[k % len(seq)]


def line_look(colour: str, drawn: list) -> dict:
    """How a line of a figure is drawn. A second line of the same colour (two channels of one dye) is dashed with open markers, so that the legend tells them apart
    (known issue 441). drawn: the colours of the lines before it; the colour is added."""
    n = drawn.count(colour)
    drawn.append(colour)
    return dict(color=colour, ls=("-", "--", ":", "-.")[n % 4], markerfacecolor=colour if n == 0 else "white", markeredgewidth=0.6)


def style():
    """The settings of matplotlib for a figure: those of the package and STYLE_RC, never those of the computer. A matplotlibrc of the user or the institute
    (MATPLOTLIBRC) changed the letters and, by other fonts or line widths, the size of the figures (known issue 588)."""
    import matplotlib.style
    return matplotlib.style.context(["default", STYLE_RC])


# ---------------------------------------------------------------------------
# writing (rule: never overwrite - an existing file is moved aside)
# ---------------------------------------------------------------------------
def _aside(path: str):
    from .convert import move_aside
    move_aside(path)


def save_figure(fig, stem: str, title: str, description: str, versions: dict) -> list:
    """stem + '.pdf' (vector) and '.png' (300 dpi). Author/ORCID in metadata."""
    sw = f"lmproc {versions.get('lmproc')} (git {versions.get('git_commit')}, tree {versions.get('git_tree_lmproc')})"
    out = []
    for ext in (".pdf", ".png"):
        p = stem + ext
        _aside(p)
        if ext == ".pdf":
            md = _prov.pdf_metadata({"Author": AUTHOR, "Title": title, "Subject": description[:2000], "Creator": sw,
                                     "Keywords": ORCID_URL})   # no creation date: same bytes in every run
        else:
            md = {"Author": AUTHOR, "Title": title, "Description": description[:2000], "Software": sw,
                  "Source": ORCID_URL}
        with _prov.written_whole(p) as tmp:        # a run that is stopped leaves no part of a figure (known issue 277)
            fig.savefig(tmp, format=ext[1:], metadata=md, dpi=FIGURE_DPI, bbox_inches="tight")
            (_prov.embed_pdf if ext == ".pdf" else _prov.embed_png)(tmp, "lmproc", "analyse", name=p)   # metadata only
        out.append(p)
    return out


def write_csv(df, path: str):
    _aside(path)
    with _prov.written_whole(path) as tmp:
        df.to_csv(tmp, index=False)
    return path


def write_json(obj, path: str, finished=None):
    from .convert import write_json_atomic
    _aside(path)
    write_json_atomic(path, obj, finished, indent=1, default=_json_default)          # a run that is stopped leaves no part of it
    return path


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf8")).hexdigest()


# ---------------------------------------------------------------------------
# OME-TIFF access (tifffile; independent of Bio-Formats)
# ---------------------------------------------------------------------------
def _strip(tag: str) -> str:
    return tag.split("}")[-1]


def _f(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


_LEN_UM = {"um": 1.0, "\u00b5m": 1.0, "\u03bcm": 1.0, "nm": 1e-3, "mm": 1e3, "cm": 1e4, "m": 1e6, "pm": 1e-6, "\u00c5": 1e-4,
           "dm": 1e5}
_TIME_S = {"s": 1.0, "ms": 1e-3, "\u00b5s": 1e-6, "\u03bcs": 1e-6, "us": 1e-6, "ns": 1e-9, "ps": 1e-12, "min": 60.0,
           "h": 3600.0, "d": 86400.0}


def _in_unit(value, unit: str, table: dict):
    """A length in micrometres (_LEN_UM) or a time in seconds (_TIME_S). None without a value, and for a unit that is not in
    the table ("pixel", "reference frame"): such a number is no length, and there is no scale bar (as in `render`)."""
    v = _f(value)
    return None if v is None or unit not in table else v * table[unit]


class OmeStack:
    """Read-only view of a single-image OME-TIFF: sizes, calibration, plane map."""

    def __init__(self, path: str):
        import tifffile
        self.path = path
        self.tf = tifffile.TiffFile(path)
        self.pages = self.tf.pages
        xml = self.tf.ome_metadata or ""
        self.ome_xml_bytes = len(xml)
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
        if pix is None:                           # plain TIFF: one channel, pages = planes
            self.sx, self.sy = p0.imagewidth, p0.imagelength
            self.sz, self.sc, self.st = len(self.pages), 1, 1
            self.order = "XYZCT"
            self.px_x = self.px_y = self.px_z = None
            self.sig_bits = None
            self.channels = [{"index": 0, "name": None}]
            self.planes = {}
            self.tiffdata = []
            self.time_increment_s = None
            self.image_name = os.path.basename(path)
        else:
            a = pix.attrib
            self.image_name = img.get("Name")
            self.sx, self.sy = int(a["SizeX"]), int(a["SizeY"])
            self.sz, self.sc, self.st = int(a.get("SizeZ", 1)), int(a.get("SizeC", 1)), int(a.get("SizeT", 1))
            self.order = a.get("DimensionOrder", "XYZCT")
            self.px_x, self.px_y, self.px_z = (_in_unit(a.get(f"PhysicalSize{ax}"), a.get(f"PhysicalSize{ax}Unit") or "\u00b5m",
                                                        _LEN_UM) for ax in "XYZ")
            self.sig_bits = int(a["SignificantBits"]) if a.get("SignificantBits") else None
            self.time_increment_s = _in_unit(a.get("TimeIncrement"), a.get("TimeIncrementUnit", "s"), _TIME_S)
            self.channels, self.planes, self.tiffdata = [], {}, []
            detectors = {d.get("ID"): d.get("Type") for d in root.iter() if _strip(d.tag) == "Detector"}
            for e in pix:
                t = _strip(e.tag)
                if t == "Channel":
                    ex = _f(e.get("ExcitationWavelength"))
                    em = _f(e.get("EmissionWavelength"))
                    self.channels.append({
                        "index": len(self.channels), "name": e.get("Name"),
                        "samples_per_pixel": int(e.get("SamplesPerPixel", 1)),
                        "excitation_nm": None if ex is None else ex * _LEN_UM.get(e.get("ExcitationWavelengthUnit", "nm"), 1e-3) * 1e3,
                        "emission_nm": None if em is None else em * _LEN_UM.get(e.get("EmissionWavelengthUnit", "nm"), 1e-3) * 1e3,
                        "fluor": e.get("Fluor"), "illumination": e.get("IlluminationType"),
                        "acquisition_mode": e.get("AcquisitionMode"), "contrast": e.get("ContrastMethod"),
                        "pinhole": e.get("PinholeSize") is not None,
                        "detector_type": detectors.get(next((d.get("ID") for d in e if _strip(d.tag) == "DetectorSettings"), None))})
                elif t == "Plane":
                    k = (int(e.get("TheZ", 0)), int(e.get("TheC", 0)), int(e.get("TheT", 0)))
                    self.planes[k] = {"delta_t_s": _in_unit(e.get("DeltaT"), e.get("DeltaTUnit", "s"), _TIME_S),
                                      "position_z": _f(e.get("PositionZ")),
                                      "exposure_s": _in_unit(e.get("ExposureTime"), e.get("ExposureTimeUnit", "s"), _TIME_S)}
                elif t == "TiffData":
                    self.tiffdata.append(e.attrib)
        self.spp = p0.samplesperpixel
        self.dtype = p0.dtype.newbyteorder("=")
        self.is_rgb = self.spp > 1
        self.nc = self.sc // self.spp if self.is_rgb and self.sc >= self.spp else (1 if self.is_rgb else self.sc)
        self.map = self._plane_map()

    def _plane_map(self) -> dict:
        """(z, c, t) -> IFD index. Per-plane TiffData (lmproc writes one per
        IFD) wins; otherwise the IFDs follow DimensionOrder (OME rule)."""
        m = {}
        per_plane = [d for d in self.tiffdata if "FirstZ" in d or "FirstC" in d or "FirstT" in d]
        if per_plane and all(int(d.get("PlaneCount", 1)) == 1 for d in per_plane):
            for d in per_plane:
                m[(int(d.get("FirstZ", 0)), int(d.get("FirstC", 0)), int(d.get("FirstT", 0)))] = int(d.get("IFD", 0))
            return m
        nc = self.nc
        sizes = {"Z": self.sz, "C": nc, "T": self.st}
        dims = [d for d in self.order[2:]]          # e.g. 'ZCT' (first varies fastest)
        n = self.sz * nc * self.st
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

    def parts(self, z: int, c: int, t: int):
        """The same plane in parts, for what needs each value and not its place: the tiles, [y, x, sample], of a colour picture that is stored in
        tiles; else the plane in one piece. A colour photo of a whole slide does not fit into the memory (known issue 334)."""
        page = self.pages[self.map[(z, c, t)]]
        page = getattr(page, "aspage", lambda: page)()       # a frame has no positions of its own
        if not (page.is_tiled and page.samplesperpixel > 1 and page.planarconfig == 1 and page.shape == (self.sy, self.sx, page.samplesperpixel)):
            yield self.plane(z, c, t)
            return
        for data, (*_, y, x, _), _ in page.segments(maxworkers=1, buffersize=1 << 26):      # one after the other: with more, many are held at once
            h, w = min(page.tilelength, self.sy - y), min(page.tilewidth, self.sx - x)
            a = np.zeros((h, w, page.samplesperpixel), self.dtype) + page.nodata if data is None else data[0, :h, :w]
            yield a.astype(self.dtype, copy=False)

    def close(self):
        self.tf.close()


# ---------------------------------------------------------------------------
# exact statistics from integer histograms
# ---------------------------------------------------------------------------
COUNT_AT_ONCE = 1 << 22        # values counted at a time: np.bincount copies what it is given to 8 bytes per value


def count_values(a: np.ndarray, lowest: int = 0) -> np.ndarray:
    """How often each whole number from `lowest` up to the highest one in the integer array `a` occurs: np.bincount(a - lowest), counted in parts.
    In one piece, a colour photo of 1.2e9 pixels needed 8 bytes for each value on top of itself, and the system ended the run (KNOWN_ISSUES 272)."""
    flat, counts = np.asarray(a).reshape(-1), np.zeros(0, np.int64)
    for i in range(0, flat.size, COUNT_AT_ONCE):
        c = np.bincount(flat[i:i + COUNT_AT_ONCE].astype(np.int64) - lowest)
        if len(c) > len(counts):
            counts = np.pad(counts, (0, len(c) - len(counts)))
        counts[:len(c)] += c
    return counts


class Hist:
    """Exact value histogram of one channel. Integer data: one bin per integer
    value (offset for signed types). Float data: values are kept and binned
    at the end (float_bins) - percentiles stay exact."""

    def __init__(self, dtype):
        self.dtype = np.dtype(dtype)
        # exact one-bin-per-value histograms for <= 16-bit integers; wider
        # integer types (32-bit) keep the values like float data (no 4e9-bin array)
        self.is_int = np.issubdtype(self.dtype, np.integer) and self.dtype.itemsize <= 2
        self.counts = None
        self.offset = int(np.iinfo(self.dtype).min) if self.is_int else 0
        self.vals = []
        self.n = 0

    def add(self, a: np.ndarray):
        a = np.asarray(a)
        self.n += finite(a).size if a.dtype.kind == "f" else a.size
        if self.is_int:
            c = count_values(a, self.offset)
            if self.counts is None:
                self.counts = c
            else:
                if len(c) > len(self.counts):
                    self.counts = np.pad(self.counts, (0, len(c) - len(self.counts)))
                self.counts[: len(c)] += c
        else:
            self.vals.append(a.ravel().astype(np.float64))

    def _arr(self):
        return np.concatenate(self.vals) if self.vals else np.zeros(0)

    def values_counts(self):
        """(values, counts) of the non-empty integer bins."""
        nz = np.nonzero(self.counts)[0]
        return nz + self.offset, self.counts[nz]

    def highest(self):
        """The highest value; None without values."""
        if self.n == 0:
            return None
        return float(self.values_counts()[0][-1]) if self.is_int else float(max(a.max() for a in self.vals if a.size))

    def stats(self, pcts) -> dict:
        if self.n == 0:
            return {"n": 0}
        if self.is_int:
            v, c = self.values_counts()
            vf = v.astype(np.float64)
            mean = float((vf * c).sum() / c.sum())
            var = float(((vf - mean) ** 2 * c).sum() / c.sum())
            cdf = np.cumsum(c)
            pv = {p: float(v[np.searchsorted(cdf, p / 100.0 * cdf[-1] - 1e-9 * cdf[-1], side="left")])
                  for p in pcts}
            return {"n": int(c.sum()), "min": float(v[0]), "max": float(v[-1]), "mean": mean,
                    "sd": math.sqrt(var), "median": pv.get(50) if 50 in pv else percentile_counts(v, c, 50),
                    "percentiles": pv}
        a = self._arr()
        a = a[np.isfinite(a)]
        pv = {p: float(np.percentile(a, p, method="inverted_cdf")) for p in pcts} if a.size else {}
        return {"n": int(a.size), "min": float(a.min()) if a.size else None, "max": float(a.max()) if a.size else None,
                "mean": float(a.mean()) if a.size else None, "sd": float(a.std()) if a.size else None,
                "median": float(np.percentile(a, 50, method="inverted_cdf")) if a.size else None,
                "percentiles": pv}

    def count_ge(self, thr):
        """How many values are `thr` or more; None without `thr`: nothing was counted, which is not 0 (known issue 446)."""
        if thr is None:
            return None
        if self.is_int:
            i = int(math.ceil(thr)) - self.offset
            return int(self.counts[max(i, 0):].sum()) if self.counts is not None and i < len(self.counts) else 0
        a = self._arr()
        return int((a >= thr).sum())

    def plot_bins(self, max_bins: int, float_bins: int):
        """(lo, hi, counts, mode) of the PLOTTED bins (inclusive integer edges).
        Integer data spanning <= max_bins values: one bin per value ('linear').
        Wider integer ranges (e.g. 16-bit camera data): at most max_bins bins of one
        whole-number width, the smallest that is enough, from the lowest value on ('equal').
        Up to 1.4.0 these bins grew geometrically ('log'), against ANALYSIS_METHODS.md, and
        integers of 32 bits had float_bins bins of a width that is no whole number.
        Float data: float_bins equal bins."""
        if np.issubdtype(self.dtype, np.integer):
            v, c = self.values_counts() if self.is_int else np.unique(self._arr(), return_counts=True)
            lo, hi = int(v[0]), int(v[-1])
            width = -(-(hi - lo + 1) // int(max_bins))
            n = -(-(hi - lo + 1) // width)
            first = lo + width * np.arange(n, dtype=np.float64)
            cnt = np.bincount(((v - lo) // width).astype(np.int64), weights=c, minlength=n)
            return first, first + width - 1, cnt.astype(np.int64), "linear" if width == 1 else "equal"
        a = self._arr()
        a = a[np.isfinite(a)]
        cnt, e = np.histogram(a, bins=float_bins)
        return e[:-1], e[1:], cnt, "float"


def bin_words(lo_e, hi_e, mode: str) -> str:
    """The bins of a drawn histogram (Hist.plot_bins), for the label of its axis."""
    return {"linear": "one bin per value", "float": "equal bins"}.get(mode) or f"equal bins of {hi_e[0] - lo_e[0] + 1:g} values"


def percentile_counts(v, c, p) -> float:
    cdf = np.cumsum(c)
    return float(v[np.searchsorted(cdf, p / 100.0 * cdf[-1] - 1e-9 * cdf[-1], side="left")])


def finite(a: np.ndarray) -> np.ndarray:
    """The pixels that have a finite number, in one row: all of an integer image; without NaN and infinite ones of a float image."""
    a = np.asarray(a).ravel()
    return a[np.isfinite(a)] if a.dtype.kind == "f" else a


def percentile_exact(a: np.ndarray, p) -> float:
    a = finite(a)
    return float(np.percentile(a, p, method="inverted_cdf")) if a.size else float("nan")


def otsu_threshold(img: np.ndarray, float_bins: int = 256) -> float:
    """Otsu (1979) threshold maximising the between-class variance. Integer
    images use one bin per integer value (same result as
    skimage.filters.threshold_otsu on integer input); float images use
    float_bins bins (bin centres). Foreground = img > threshold."""
    a = finite(img)
    if a.size == 0 or a.min() == a.max():
        return float(a.min()) if a.size else float("nan")
    if a.dtype.kind in "ui" and a.dtype.itemsize > 2:
        # only the values that are there: one bin for every value between them can be 4e9 bins. The threshold is the same, because
        # the variance does not change between two values that are there, and argmax takes the first
        centres, counts = np.unique(a, return_counts=True)
        centres = centres.astype(np.float64)
    elif a.dtype.kind in "ui":
        lo = int(a.min())
        counts = count_values(a, lo)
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


NO_MASK = "no Otsu mask: all pixels have one value (or none has a finite number)"


def otsu_flag(n_mask: int, n_pixels: int, min_fraction: float) -> str:
    """The column otsu_flag: "" for a mask that is large enough, NO_MASK for an image of one value (since 1.4.1: it has no
    outlier), else that a few bright pixels can have set the threshold."""
    if n_mask == 0:
        return NO_MASK
    return (f"mask < {min_fraction * 100:g} % of pixels: threshold dominated by a few bright outliers; mask statistics not "
            "representative") if n_mask < min_fraction * n_pixels else ""


def saturation_value(dtype, sig_bits, stated=None, highest=None, where="the file"):
    """(saturation value, the rule in words). stated: the bits that the file states for its values (bits_of_the_file), one
    number, or a text that says why there is none; where: the field; highest: the highest value of the image, which shows when
    they are not the limit (a computed image, a sum)."""
    dtype = np.dtype(dtype)
    if not np.issubdtype(dtype, np.integer):
        return None, "float data: no saturation value"
    full = int(np.iinfo(dtype).max)
    if isinstance(stated, str):
        value, rule = saturation_value(dtype, sig_bits)
        return value, f"{rule}; {stated}" if value == full else rule      # else Bio-Formats passes the bits on
    if stated and 0 < stated < min(sig_bits or 999, dtype.itemsize * 8):
        if highest is None or highest <= 2 ** stated - 1:
            return float(2 ** stated - 1), f"2^{stated}-1 ({where} = {stated})"
        value, rule = saturation_value(dtype, sig_bits)
        return value, f"{rule}; {where} = {stated}, but the image holds {highest:g}"
    if sig_bits and 0 < sig_bits < dtype.itemsize * 8:
        return float(2 ** sig_bits - 1), f"2^{sig_bits}-1 (OME SignificantBits = {sig_bits})"
    return float(full), f"dtype {dtype} maximum" + (f" (SignificantBits = {sig_bits})" if sig_bits else "")


POINT_DETECTORS = ("PMT", "Photodiode", "AvalanchePhotodiode", "APD", "LifetimeImaging", "CorrelationSpectroscopy", "FTIR", "Spectroscopy")       # OME Detector Type
SCANNING_MODES = ("LaserScanningConfocalMicroscopy", "MultiPhotonMicroscopy", "SecondHarmonicGenerationImaging", "FluorescenceLifetime", "SpectralImaging",
                  "FluorescenceCorrelationSpectroscopy", "STED", "NearFieldScanningOpticalMicroscopy")                                              # OME AcquisitionMode
SCANNING_FLAGS = ("laserScanConfocal", "pmt", "gaasp", "multiphoton", "nonDescannedDetector", "transmitDetector", "virtualFilter")


def modality_not_noted(row: dict) -> bool:
    """Whether the catalogue row of a .nd2 was written by a version that did not note how the image was recorded (1.4.2 or earlier)."""
    return file_type(row) == ".nd2" and "modality" not in (_json_cell(row.get("enrich"), {}) or {})


def not_a_camera(row: dict, stated: list) -> bool:
    """Whether the file states of any channel that it was scanned point by point, or that its detector is no camera: then no offset of a camera is in the
    values of the image (known issue 671). stated: the channels in the OME-TIFF (OmeStack.channels). A .nd2 says it in its own metadata only, which `catalog`
    notes (nd2_facts: "modality"); one that says nothing is not taken for a picture of a camera. A catalogue of 1.4.2 or earlier has no note: such an image
    counts as before, as that of a camera (modality_not_noted)."""
    if file_type(row) == ".nd2":
        if modality_not_noted(row):
            return False
        flags = _json_cell(row.get("enrich"), {}).get("modality") or []
        return not flags or any(set(f) & set(SCANNING_FLAGS) for f in flags)
    return any(c.get("detector_type") in POINT_DETECTORS or c.get("acquisition_mode") in SCANNING_MODES or c.get("pinhole") and not c.get("acquisition_mode") for c in stated)


def detector_class(row: dict, ch: dict, stated: list = ()) -> str:
    """camera | photon_counting | integrating | unknown (selects the
    background rule). From the catalogue channel record, the source type and what the file states of its channels (not_a_camera)."""
    ct = (ch.get("channel_type") or "").lower()
    if ct == "photoncounting":
        return "photon_counting"
    if ct == "photonintegration":
        return "integrating"
    ext = os.path.splitext(str(row.get("path", "")))[1].lower()
    if ext in (".vsi", ".nd2", ".czi") and ch.get("role") != "RGB" and not not_a_camera(row, stated):
        return "camera"
    return "unknown"


def block_mean(a: np.ndarray, f: int) -> np.ndarray:
    if f <= 1:
        return a
    h, w = (a.shape[0] // f) * f, (a.shape[1] // f) * f
    b = a[:h, :w].astype(np.float32)
    return b.reshape(h // f, f, w // f, f, *a.shape[2:]).mean(axis=(1, 3))


# ---------------------------------------------------------------------------
# per-series driver
# ---------------------------------------------------------------------------
def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _json_cell(v, default):
    if isinstance(v, str) and v.strip():
        try:
            return json.loads(v)
        except ValueError:
            return default
    return v if isinstance(v, (list, dict)) else default


def analysis_dir(row: dict, acfg: dict) -> str:
    root = acfg.get("output_root")
    if root:
        return os.path.join(root, str(row["out_folder"]), "analysis")
    return os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "analysis")


def former_folders(row: dict, acfg: dict, indexed: list) -> list:
    """The folders, other than the present one, in which an analysis of this series lies: the one beside its OME-TIFF, which is the default,
    and those of its rows in analysis_index.csv (`indexed`). After a change of analysis.output_root the figures there stay as they are, and
    no later run looks at them (known issue 283)."""
    now, beside = analysis_dir(row, acfg), analysis_dir(row, {})
    others = dict.fromkeys([beside, *(os.path.dirname(x["file"]) for x in indexed if isinstance(x.get("file"), str) and x["file"])])
    here = {os.path.normcase(os.path.realpath(now))}
    return [d for d in others if d and os.path.normcase(os.path.realpath(d)) not in here and os.path.isfile(os.path.join(d, f"{row['out_base']}__analysis.json"))]


def meta_dir_of(row: dict) -> str:
    return os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "meta")


# what the run says of figures that stay although of_an_earlier_reading (cli.py, tools/qa_full_run.py)
KEPT = ("a saturation value, laser lines or lifetimes that are not, or may not be, those of the source file (made by version 1.3.1 or "
        "earlier, or while the saved metadata could not be read; known issues 100, 102, 108 and 109), or, on a very flat, narrow or "
        "small image, a scale bar that may lie outside the picture, on a wide image a label of the bar that may have lost strokes of its digits, "
        "on a FLIM map a bar that may be too long, or the figures of one of several FLIM images alone (version 1.4.0 or earlier, known issues "
        "129, 237, 149 and 153), or, for a .czi or .oir, an excitation line that is no light of the microscope (version 1.4.2 or earlier, known issues 475 and 560)")
# why such an image is not analysed again (inputs_can_be_read), and what to do
KEPT_WHY = {".lif": ("the .lif is not there, cannot be opened, is damaged or is not the file that was converted; or its decays were "
                     "fitted from a PTU export that cannot be found or read (the package ptufile reads it), or their table is open in "
                     "another program",
                     "Put the .lif that was converted, or the export, back and run the step analyse again. When another .lif replaced "
                     "it on purpose, run all steps. To fit the decays that LAS X stored in place of an export, set flim.fit.source to "
                     "lasx_stored_decay"),
            ".vsi": ("the metadata that convert saved (<base>.original_metadata.json) cannot be read",
                     'With the source file in its place, run --steps catalog,convert --match "[.]vsi$" --force, then the other '
                     "steps")}
STATED_BITS = "stated_bits"     # key of "inputs" in <base>__analysis.json: bits_of_the_file, None when none are stated
BITS_NOT_KNOWN = "the bits that the source file states are not known: its saved metadata could not be read"
# formats that state the bits of their values where Bio-Formats does not pass them on (KNOWN_ISSUES 100 and 592), and the field
STATES_BITS = {".lif": "Resolution in the .lif", ".czi": "ComponentBitCount in the .czi",
               ".vsi": "Camera Actual Bit Depth in the .vsi", ".nd2": "uiBpcSignificant in the .nd2",
               ".ims": "Resolution in the .ims", ".oif": "ValidBitCounts of the reference image in the .oif",
               ".oib": "ValidBitCounts of the reference image in the .oib"}
_BIT_KEYS = {".czi": r"Information\|Image\|(Channel\|)?ComponentBitCount( #\d+)?",
             ".vsi": r"(Microscope )?Camera Actual Bit Depth( #\d+)?", ".nd2": r"uiBpcSignificant( #\d+)?",
             ".ims": "Resolution", ".oif": r"\[Reference Image Parameter\] ValidBitCounts",
             ".oib": r"\[Reference Image Parameter\] ValidBitCounts"}


def file_type(row: dict) -> str:
    return os.path.splitext(str(row.get("path", "")))[1].lower()


def camera_bits(metadata: dict, ext: str) -> list:
    """The bits per value that a .czi (ComponentBitCount of the image and of its channels), a .vsi (of the camera), an .nd2, an
    .ims or the reference image of an .oif or .oib states, from the original metadata that `convert` saves: the different numbers, [] when none is stated. Bio-Formats writes
    SignificantBits without those of a .czi and a .vsi: 16 for an image of 12 or 14 bits. For an .nd2 it takes them, but not
    from a TIFF file of the same program with the ending .nd2. An .ims has the number only when Imaris took it over from a .lif:
    it then stands beside BytesInc and BitInc, the other fields of a channel of a .lif, and Bio-Formats keeps the one of the last
    channel. A "Resolution" without these two can be a length, and is not taken."""
    if ext == ".ims" and not any({"Resolution", "BytesInc", "BitInc"} <= set(metadata.get(where) or {}) for where in ("global", "series")):
        return []
    found = [v for where in ("global", "series") for k, v in (metadata.get(where) or {}).items()
             if re.fullmatch(_BIT_KEYS[ext], k)]
    return sorted({int(b) for b in map(_num, found) if b})


def bits_of_the_file(row: dict, n_channels: int):
    """The bits per value that the source file of this series states (.lif: lif_channels.stated_bits; else camera_bits; for an
    .oif and .oib only of the reference image, which follows the image itself: Bio-Formats passes those of the image on), from
    the original metadata that `convert` saved beside the OME-TIFF, in every version: one number, None when it states none, or
    a text when the channels differ. Raises OSError or ValueError when the saved metadata cannot be read."""
    from .lif_channels import stated_bits
    with open(os.path.join(meta_dir_of(row), row["out_base"] + ".original_metadata.json"), encoding="utf8") as fh:
        metadata = json.load(fh)
    if not isinstance(metadata, dict):
        raise ValueError("no JSON object")
    ext = file_type(row)
    if ext in (".oif", ".oib") and not _num(row.get("series")):
        return None
    bits = camera_bits(metadata, ext) if ext in _BIT_KEYS else stated_bits(metadata, n_channels)
    if len(bits) > 1:
        return f"{STATES_BITS[ext]} differs between the channels ({', '.join(map(str, bits))})"
    return bits[0] if bits else None


@functools.lru_cache(maxsize=256)
def _lif_dims(path: str, size: int, changed: int) -> list:
    """[(path in LAS X, tiles, names of the dimensions)] of the images of a .lif; [] when it cannot be read."""
    from .verify import _open_lif, lif_tiles
    try:
        with _open_lif(path) as lif:
            return [(im.path, lif_tiles(im), "".join(im.dims)) for im in lif.images]
    except Exception:                             # whatever its reader raises, or the reader is not installed
        return []


def phases_of_czi(row: dict) -> str:
    """time_axis_is_no_time for a .czi: its phases (axis H), from the list of its blocks, or, when the file is not there, from the metadata that
    `convert` saved, in every version."""
    from .czi_names import phases_and_times
    points = int(_num(row.get("size_t")) or 1)
    try:
        n, times = phases_and_times(str(row["path"]), points)
    except (ValueError, struct.error):                                       # the list cannot be read
        return ""
    except OSError:
        try:
            with open(os.path.join(meta_dir_of(row), row["out_base"] + ".original_metadata.json"), encoding="utf8") as fh:
                stated = json.load(fh)["global"]
            n, times = (int(_num(stated.get(f"Information|Image|Size{axis}")) or 1) for axis in "HT")
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return ""
        n, times = 1 if times == points else n, times > 1                    # a calculated image can state the phases that it was made of
    return f"the {n} phases (axis H)" + (" and the time points" if times else "") if n > 1 else ""


def time_axis_is_no_time(row: dict, occurrence: int = 0) -> str:
    """What the time points (T) of the OME-TIFF are, when they are no time points; else "". Since 1.4.1.

    Bio-Formats has five dimensions, and counts another one of a .lif as time points: the wavelengths of a wavelength scan (XY-lambda),
    or the lines of an XTY scan (verify.lif_axes_as_bioformats). `convert` records the dimensions of the image (since 1.2.0, when liffile
    found it); else they are read from the .lif, when it is there. Of a .czi it counts the phases as time points (phases_of_czi)."""
    from . import naming as nm
    from .convert import recorded_conversion
    from .verify import lif_axes_as_bioformats
    if file_type(row) == ".czi":
        return phases_of_czi(row)
    if file_type(row) != ".lif":
        return ""
    dims = ((recorded_conversion(row)[1].get("verification") or {}).get("second_decoder") or {}).get("liffile_dims")
    if not dims:
        try:
            st = os.stat(str(row["path"]))
        except OSError:
            return ""
        images = _lif_dims(str(row["path"]), st.st_size, st.st_mtime_ns)
        hit = nm.resolve_image([p for p, _, _ in images], str(row.get("name")), occurrence, [n for _, n, _ in images])
        dims = images[hit[0]][2] if hit else ""
    # H, the arrival times of the photons of a raw FLIM image, is no dimension of what Bio-Formats gives
    other = [d for d, to in lif_axes_as_bioformats(tuple(dims)).items() if to == "T" and d in dims and d != "H"]
    if not other:
        return ""
    return " and ".join(["the wavelengths" if any(d in "\u03bb\u039b" for d in other) else f"the steps of the dimension {', '.join(other)}",
                         *(["the time points"] if "T" in dims and "T" not in lif_axes_as_bioformats(tuple(dims)) else [])])


def _table_of(row: dict, acfg: dict, kind: str):
    """The table <base>__<kind>.csv of an analysed image; without rows and columns when it is damaged, None when it is not there or
    cannot be opened: another program can hold it for a moment, and nothing is known of it then."""
    import pandas as pd
    path = os.path.join(analysis_dir(row, acfg), f"{row['out_base']}__{kind}.csv")
    try:
        return pd.read_csv(path)
    except OSError:
        return None
    except ValueError:                            # also an empty table
        return pd.DataFrame()


SCALE_BARS_COUNTED = "scale_bars_counted"      # key of <base>__analysis.json: scalebar.burn counted the pixels of each bar


def shape_of_concern(row: dict) -> bool:
    """Whether 1.4.0 or earlier could draw the scale bar of this image, or its label, outside the picture (KNOWN_ISSUES 129):
    it is less than 128 pixels high or wide, or one side is more than 6 times the other."""
    short, long = sorted(_f(row.get(k)) or 0 for k in ("size_x", "size_y"))
    return 0 < short and (short < 128 or long > 6 * short)


def has_flim_bar(row: dict, acfg: dict, record: dict) -> bool:
    """Whether a FLIM map of this record has a scale bar. Up to 1.4.0 it was too long on a map with fewer pixels than the
    image (KNOWN_ISSUES 149), and nothing beside the figure says how many pixels the map has."""
    folder = analysis_dir(row, acfg)
    return any(side_file(folder, f).get("scale_bar_um") for f in listed_outputs(record) or [] if "__flim_" in f and f.endswith(".png"))


def label_lost_strokes(row: dict, acfg: dict, record: dict) -> bool:
    """Whether 1.4.0 or earlier drew the label of the scale bar in an intensity figure with letters so small that the figure left out strokes
    of them (KNOWN_ISSUES 237). They were label_height_fraction of the rows of the panel high, and at least min_label_px; the values of these
    settings are not in the record, so the defaults are taken. Without a label nothing was lost."""
    from . import scalebar
    folder, sb = analysis_dir(row, acfg), scalebar.settings({})
    for f in listed_outputs(record) or []:
        if not (f.endswith(".png") and "__ch" in f and f.endswith("_intensity.png")):
            continue
        shown = side_file(folder, f).get("display") or {}
        if (shown.get("scale_bar") or {}).get("label"):
            rows, cols = (max(1, int(_f(row.get(k)) or 1) // int(shown.get("display_bin_total") or 1)) for k in ("size_y", "size_x"))
            if readable_label_px((rows, cols), INTENSITY_ROOM) > max(sb["min_label_px"], round(sb["label_height_fraction"] * rows)):
                return True
    return False


def _light_of_the_metadata(row: dict, acfg: dict) -> bool:
    """Whether the table of an image has an excitation line of its OME metadata, which 1.4.2 and earlier took for a .czi and an .oir too, although
    it can be the best wavelength of the dye or the edge of a detection band (known issues 475, 560 and 569)."""
    table = _table_of(row, acfg, "spectral_windows")
    return table is not None and "laser" in table and bool((table["laser"] == "OME ExcitationWavelength").any())


def of_an_earlier_reading(row: dict, acfg: dict, record: dict) -> bool:
    """Whether 1.3.1 or earlier analysed this image with a saturation value of the storage type although the file states fewer
    bits and no value of the image is above them (KNOWN_ISSUES 100), or gave the laser lines of the first sequence of a .lif
    to every channel (KNOWN_ISSUES 102), or fitted the decays of a FLIM image, where it could take the decay of a region for
    that of the whole image and either of two solutions with one curve (KNOWN_ISSUES 108 and 109; its table lacks a column);
    also when the table has to say that the bits are not known or differ between the channels, and when the saved metadata
    could not be read then (BITS_NOT_KNOWN) and can be now. Or whether 1.4.0 or earlier drew its scale bars and can have drawn
    them, or their labels, outside the pictures (KNOWN_ISSUES 129), or labels that lost strokes in the figure (237), or too long bars on
    the maps of LAS X (149), or replaced the files of one FLIM image by those of another (153). Or whether 1.4.2 or earlier took the
    excitation of a .czi or .oir from the OME metadata (_light_of_the_metadata), or gave the second FLIM image of a name the lifetimes of the first
    (KNOWN_ISSUES 591), or counted planes that are not in the file (672). record: <base>__analysis.json."""
    inputs = record.get("inputs") or {}
    listed = listed_outputs(record) or []
    if SCALE_BARS_COUNTED not in record and (len(set(listed)) < len(listed) or                      # see flim_stems
                                             _f((inputs.get("pixel_size_um") or {}).get("x")) and shape_of_concern(row) or
                                             label_lost_strokes(row, acfg, record) or
                                             file_type(row) == ".lif" and has_flim_bar(row, acfg, record)):
        return True
    fits = _table_of(row, acfg, "flim_fits") if file_type(row) == ".lif" else None
    if fits is not None and "other_solution" not in fits:
        return True
    if _read_otherwise_up_to_142(row, acfg, record):
        return True
    if file_type(row) not in STATES_BITS or inputs.get(STATED_BITS, BITS_NOT_KNOWN) != BITS_NOT_KNOWN:
        return False
    import pandas as pd
    try:
        bits = bits_of_the_file(row, len(inputs.get("channel_names") or _json_cell(row.get("channels"), [])))
    except (OSError, ValueError):                 # gone or damaged
        bits = BITS_NOT_KNOWN
    if STATED_BITS in inputs:
        return bits != BITS_NOT_KNOWN
    spectral, stats = ({} if t is None else t for t in (_table_of(row, acfg, k) for k in ("spectral_windows", "intensity_stats")))
    if file_type(row) == ".lif" and "detector" in spectral and spectral["detector"].isna().all():
        meta = side_file(analysis_dir(row, acfg), f"{row['out_base']}__spectral_windows.png").get("metadata") or {}
        if (meta.get("n_sequences") or 1) > 1:
            return True
    value, highest = (pd.to_numeric(stats[c], errors="coerce").max() if c in stats else np.nan for c in ("saturation_value", "max"))
    if isinstance(bits, str):
        return value in STORAGE_LIMITS
    # "not": a table that has lost its values (NaN) shows nothing, and its figures have the wrong value too
    return bits is not None and bits < 16 and not value <= max(255, 2 ** bits - 1) and not highest > 2 ** bits - 1


def _read_otherwise_up_to_142(row: dict, acfg: dict, record: dict) -> str:
    """What version 1.4.2 or earlier took from the wrong place for the figures of this image; "" for nothing."""
    from .convert import recorded_conversion
    if _version_of(record) < (1, 5) and _table_of(row, acfg, "intensity_stats") is not None and planes_not_recorded(recorded_conversion(row)[1])[0]:
        return "counted planes that are not in the source file as measured (known issue 672)"
    if file_type(row) == ".lif" and (_f(row.get("lif_entry")) or 0) >= 1 and _table_of(row, acfg, "flim_fits") is not None and _of_the_first_of_its_name(row, acfg):
        return "can have given this FLIM image the lifetimes of another image of the same name (known issue 591)"
    if file_type(row) in (".czi", ".oir") and _light_of_the_metadata(row, acfg):
        return "took the best wavelength of a dye, or another value of the OME metadata, for the laser line (known issue 475)"
    return ""


def _of_the_first_of_its_name(row: dict, acfg: dict) -> bool:
    """Whether the lifetimes of this image, which is not the first of its name in the .lif, can be those of the first: its summary does not say which one was read."""
    from . import flim
    try:
        with open(os.path.join(analysis_dir(row, acfg), f"{row['out_base']}__flim_summary.json"), encoding="utf8") as fh:
            return flim.IMAGE_PLACE not in json.load(fh)
    except (OSError, ValueError, TypeError):      # gone or damaged: other rules look at that
        return False


# the saturation values of whole numbers of 16 and 32 bits when nothing smaller is known
STORAGE_LIMITS = [float(np.iinfo(t).max) for t in (np.uint16, np.int16, np.uint32, np.int32)]


@functools.lru_cache(maxsize=256)
def _lif_can_be_read(path: str, size: int, changed: int) -> bool:
    """An OSError passes, and is not kept: a file that another program holds open can be read a moment later."""
    from . import complete
    from .verify import _open_lif
    try:
        if complete.check(path)["outcome"] == complete.INCOMPLETE:
            return False
        with _open_lif(path) as lif:
            return len(lif.images) > 0
    except OSError:
        raise
    except Exception:                             # damaged: whatever its reader raises
        return False


@functools.lru_cache(maxsize=256)
def _digest(path: str, size: int, changed: int) -> str:
    from .dedupe import file_sha256
    return file_sha256(path)


@functools.lru_cache(maxsize=4)
def _known_hashes(table: str, size: int, changed: int) -> dict:
    from .dedupe import hash_rows
    return hash_rows(table, ("mtime", float))


def kept_texts(rows: list) -> list:
    """For the images that keep the tables of an earlier version, (number, text for run.log) for each type of file."""
    out = []
    for ext, (why, what) in KEPT_WHY.items():
        names = [str(r["out_base"]) for r in rows if file_type(r) == ext]
        if names:
            out.append((len(names), f"{KEPT}, because {why}: {', '.join(names[:20])}{', ...' if len(names) > 20 else ''}. {what}"))
    return out


def fitted_from_an_export(row: dict, acfg: dict) -> bool:
    """Whether decays in <base>__flim_fits.csv are those of a PTU export, and the settings still allow one."""
    fits = _table_of(row, acfg, "flim_fits") if file_type(row) == ".lif" else None
    if fits is None or "decay_source" not in fits:
        return False
    from . import flim
    return (fits["decay_source"].astype(str).str.startswith(flim.OF_A_PTU_EXPORT).any()
            and flim.settings(acfg.get("flim") or {})["fit"]["source"] != "lasx_stored_decay")


def planes_apart_not_done(acfg: dict) -> bool:
    """Whether the configuration asks for one decay per plane, which no step makes (known issue 364)."""
    from . import flim
    fit = flim.settings(acfg.get("flim") or {})["fit"]
    return fit["z_mode"] == "per_z" and fit["source"] != "lasx_stored_decay"


def _export_can_be_read(row: dict, acfg: dict) -> bool:
    """Whether the PTU export is there from which the decays in <base>__flim_fits.csv were fitted; True when it was none, False when
    that table cannot be opened. Without the export `analyse` fits the decay that LAS X stored, and makes no phasor of each pixel."""
    from . import flim
    base = os.path.join(analysis_dir(row, acfg), str(row["out_base"]))
    if _table_of(row, acfg, "flim_fits") is None:
        return not os.path.exists(base + "__flim_fits.csv")
    if not fitted_from_an_export(row, acfg):
        return True
    fc = flim.settings(acfg.get("flim") or {})
    try:
        with open(base + "__flim_summary.json", encoding="utf8") as fh:
            image_path = flim.image_of_a_summary(json.load(fh))
    except FileNotFoundError:
        return True                               # as for every image of which a file is gone: it is analysed again
    except OSError:
        return False
    except (ValueError, KeyError, TypeError):     # damaged: as if it were gone
        return True
    try:
        export = flim.find_ptu_export(str(row["path"]), image_path, fc)
        if export is None:
            return False
        flim.PtuHistogramSource(export).ptu.close()
        return True
    except Exception:                             # whatever its reader raises, or the reader is not installed
        return False


def inputs_can_be_read(row: dict, acfg: dict) -> bool:
    """Whether an image that of_an_earlier_reading names can be analysed again without a loss.
    .lif: analyse reads the laser lines from the source file. It has to be there, whole, and the one that was converted:
    another file can lie under its path, with images of the same names. As in `convert`, a file is read for this only when
    source_hashes.csv does not know it. The same for a PTU export from which its decays were fitted.
    .vsi: the detection bands are in the metadata that `convert` saved, so these have to be there.
    Other formats: always; everything is in the OME-TIFF and beside it."""
    from .convert import source_state
    ext = file_type(row)
    if ext == ".vsi":
        try:
            bits_of_the_file(row, 1)
        except (OSError, ValueError):
            return False
    if ext != ".lif":
        return True

    def stamp(path):
        st = os.stat(path)
        return path, st.st_size, st.st_mtime_ns
    path = str(row["path"])
    try:
        known = _known_hashes(*stamp(acfg["_source_hashes"]))
    except (OSError, KeyError):
        known = {}
    try:
        with open(path, "rb"):
            pass
        if not _lif_can_be_read(*stamp(path)):
            return False
    except OSError:
        return False
    return source_state(row, lambda *key: known.get(key), lambda p: _digest(*stamp(p)))[0] != "changed" and _export_can_be_read(row, acfg)


def input_identity(row: dict) -> dict:
    """What an analysis is derived from: OME-TIFF bytes + the plane SHA-256
    list recorded (and verified) at conversion, the pixel size and the channel
    names written there, source file SHA-256 and an
    id = sha256('<source path>::<series>')."""
    from .convert import recorded_conversion
    rp = os.path.join(meta_dir_of(row), row["out_base"] + ".conversion.json")
    status, conv = recorded_conversion(row)
    ph = conv.get("plane_sha256") or []
    px, chans = conv.get("physical_size_written") or {}, conv.get("channels") or []
    return {
        "ome_tiff": row["out_tif"],
        "ome_tiff_bytes": os.path.getsize(row["out_tif"]) if os.path.exists(row["out_tif"]) else None,
        "conversion_json": rp if conv else None,
        "conversion_status": status,
        "plane_sha256_digest": sha256_text("".join(ph)) if ph else None,
        "n_planes_hashed": len(ph),
        "pixel_size_um": {ax: v.get("um") if isinstance(v, dict) else v for ax, v in px.items()} if px else None,
        "channel_names": [c.get("name") for c in chans] if chans else None,
        "source": row.get("path"), "source_series": int(row.get("series", 0)),
        "source_series_id_sha256": sha256_text(f"{row.get('path')}::{int(row.get('series', 0))}"),
        "source_sha256": conv.get("source_used_files_sha256") or {},
    }


# what analysis_status, and so lmproc.combine and lmproc.tools.qa_full_run, say of figures that were made from an earlier
# conversion, or with a reading of the .lif that is corrected since; of a record with "ok" of which a figure or table is
# gone; and of a record that is no JSON
STATUS_OF_ANOTHER_CONVERSION = "ANALYSIS_OF_ANOTHER_CONVERSION"
STATUS_OF_A_CHANGED_FILE = "ANALYSIS_OF_A_CHANGED_FILE"
STATUS_OF_AN_EARLIER_READING = "ANALYSIS_OF_AN_EARLIER_READING"
STATUS_IN_FALSE_COLOURS = "ANALYSIS_PANEL_IN_FALSE_COLOURS"
STATUS_DRAWN_OTHERWISE = "ANALYSIS_DRAWN_OTHERWISE"
STATUS_FILES_MISSING = "ANALYSIS_FILES_MISSING"
STATUS_UNREADABLE = "UNREADABLE"


def _same_size(a, b) -> bool:
    a, b = _f(a), _f(b)
    return a == b if a is None or b is None else math.isclose(a, b, rel_tol=1e-6)


def of_another_lif(row: dict, was: dict, now: dict) -> bool:
    """Whether the present conversion of a series of a .lif was made from another state of that file than its figures (`was`,
    `now`: the inputs of an analysis, input_identity), by the SHA-256, wherever the file lies. `analyse` reads the laser
    lines, the decays and the maps of LAS X from it, and a new fit in LAS X changes them but not the planes (KNOWN_ISSUES
    115). What is not known on one side shows nothing."""
    files, files_now = ({v for v in (x.get("source_sha256") or {}).values() if v} for x in (was, now))
    return file_type(row) == ".lif" and bool(files and files_now) and files != files_now


def of_another_conversion(row: dict, record: dict) -> bool:
    """True when <base>__analysis.json says that its figures were made from other planes than those of the conversion
    record of this series now, or with another pixel size (their scale bars) or other channel names: the source was
    replaced, the name was given to another image, or a setting of `convert` was changed, and `analyse` has not run
    since; or from another state of its .lif (of_another_lif). What one of the two does not hold (up to 1.3.1 the names; the
    pixel size is then taken from the side files of the figures, analysis_record) shows nothing. Nor does the size in Y or Z
    of an image with one row or one Z plane: no figure uses it, and up to 1.3.1 the side files hold a wrong one where its
    unit was not known (Z of a .lsm with one plane: 1e-4 fm)."""
    was, now = (record.get("inputs") if isinstance(record, dict) else None) or {}, input_identity(row)
    px, px_now = was.get("pixel_size_um") or {}, now["pixel_size_um"] or {}
    px = {ax: v for ax, v in px.items() if ax == "x" or _f(row.get(f"size_{ax}")) != 1}
    return of_another_lif(row, was, now) or any(was.get(k) and now[k] and was[k] != now[k] for k in ("plane_sha256_digest", "channel_names")) or \
        any(not _same_size(px[ax], px_now[ax]) for ax in px if ax in px_now)


def waits_for_its_lif(row: dict, acfg: dict) -> bool:
    """Whether a .lif that was saved again (of_another_lif) is the only reason to analyse an image again, and that cannot be done
    without a loss now (inputs_can_be_read): its figures would go, and none with the present laser lines and lifetimes come."""
    status, record, _ = analysis_status(row, acfg)
    if status != STATUS_OF_ANOTHER_CONVERSION or not of_another_lif(row, record["inputs"], input_identity(row)):
        return False
    rest = {k: v for k, v in record["inputs"].items() if k != "source_sha256"}
    return not of_another_conversion(row, {**record, "inputs": rest}) and not inputs_can_be_read(row, acfg)


def listed_outputs(record: dict):
    """The names of the files that <base>__analysis.json lists; None when it holds no list."""
    try:
        return [os.path.basename(str(f).replace("\\", "/")) for f in record["outputs"]]
    except (KeyError, TypeError):
        return None


BESIDE = "files_beside"          # key of <base>__analysis.json (since 1.5.0): beside_the_outputs


def beside_the_outputs(names, outputs) -> list:
    """The files that `analyse` wrote for a series and that "outputs" does not list: the tables and the side files (.json) beside its figures. A
    PDF of a listed PNG is not among them (missing_files asks for it)."""
    listed = {os.path.basename(str(f).replace("\\", "/")) for f in outputs}
    pdfs = {os.path.splitext(f)[0] + ".pdf" for f in listed if f.lower().endswith(".png")}
    return sorted(set(names) - listed - pdfs)


def bases_beside(row: dict) -> list:
    """The base names of the conversion records in the folder of this series (and its own): a file <base>__* belongs to
    the longest of them that fits, so that those of X__DECON are not taken for files of X."""
    meta, end = meta_dir_of(row), ".conversion.json"
    found = [f[:-len(end)] for f in os.listdir(meta) if f.endswith(end)] if os.path.isdir(meta) else []
    return [*found, str(row["out_base"])]


def side_file(folder: str, figure: str) -> dict:
    """The content of the side file <figure>.json; {} when there is none that can be read."""
    try:
        with open(os.path.join(folder, os.path.splitext(figure)[0] + ".json"), encoding="utf8") as fh:
            side = json.load(fh)
    except (OSError, ValueError):
        return {}
    return side if isinstance(side, dict) else {}


def own_files(row: dict, acfg: dict, record: dict, begin: str, end: str, ext: str) -> list:
    """The names <base><begin>*<end><ext> in the analysis folder of a series, in order. They are taken from the list in its record: to look for
    them in the folder takes longer the more images it holds, for each of these images. Only a record without a list needs that."""
    folder, base = analysis_dir(row, acfg), str(row["out_base"])
    listed = listed_outputs(record)
    if not listed:
        return sorted(map(os.path.basename, glob.glob(os.path.join(glob.escape(os.path.join(folder, base))) + f"{begin}*{end}{ext}")))
    stems = {os.path.splitext(f)[0] for f in listed}
    return [s + ext for s in sorted(stems) if s.startswith(base + begin) and s.endswith(end) and os.path.exists(os.path.join(folder, s + ext))]


PANEL_COLOURS = "gray"             # of the image panels; in their side files since 1.4.1 ("display": {"colours": ...})


def in_false_colours(row: dict, acfg: dict, record: dict) -> bool:
    """Whether 1.4.0 or earlier drew an image panel of this series without a scale bar: it is in colours from purple to yellow, on
    its own lowest and highest value, under the words "linear greyscale" (known issue 139)."""
    for side in panel_sides(row, acfg, record):
        shown = side.get("display")
        if isinstance(shown, dict) and shown.get("scale_bar_missing_reason") and "colours" not in shown:
            return True
    return False


def render_display(render) -> dict:
    """The settings of `render` from which the image panels take their display range; <base>__analysis.json holds them."""
    return {k: (render or {}).get(k) for k in ("fl_percentiles", "tl_percentiles")}


def panel_percentiles(render, role) -> list:
    """The percentiles from which the image panel of a channel of this role takes its display range, also when `render` states none."""
    key, else_ = ("tl_percentiles", [0.5, 99.5]) if role == "TL" else ("fl_percentiles", [1.0, 99.99])
    return list((render or {}).get(key) or else_)


def group_range(row: dict, acfg: dict, chans: list, c: int, n_t: int) -> dict:
    """The display range that `render` gives channel c of a member of a display group (render.display_groups): lo, hi, percentiles,
    display_group, range_source, range_reference. Without lo and hi, and with range_own_because, when `render` makes no PNG of this
    member on the range of its group. {} for a series in no group. Up to 1.4.0 the panel always had its own percentiles, against
    ANALYSIS_METHODS.md, and did not say so (known issue 185)."""
    from . import render as rnd
    render = acfg.get("_render") or {}
    groups = render.get("display_groups") or {}
    if not any(rnd.member_id(row) in (g.get("members") or []) for g in groups.values()):
        return {}
    if "_display_plans" not in acfg:              # once per run: it reads the projection of each reference
        from .report import read_catalog_csv
        try:
            series = read_catalog_csv(acfg["_catalogue"])
            rows = {rnd.member_id(x): x for x in series[series.action == "convert"].to_dict("records")}
        except (KeyError, OSError, ValueError):
            rows = {}
        acfg["_display_plans"] = rnd.plan_display_groups(groups, rows, render)
    plan = acfg["_display_plans"][rnd.member_id(row)]
    out = dict(display_group=plan["group"], range_source=rnd.RANGE_OWN, range_reference="")
    why = plan["skip"] or rnd._member_problem(plan, chans, ("t0", "tmax") if n_t > 1 else ("t0",), rnd.pixel_type(row))
    slot = rnd._slots(chans).get(c)
    if why or slot is None:                       # None: `render` draws no picture of such a channel
        return dict(out, range_own_because=why or "render gives this channel no display range")
    if slot[0] in plan["fixed"]:
        lo, hi = plan["fixed"][slot[0]]
        return dict(out, lo=lo, hi=hi, percentiles=None, range_source=rnd.RANGE_FIXED)
    lo, hi, pct = plan["ranges"]["tmax" if n_t > 1 and acfg["intensity"]["projection"] == "z_and_t" else "t0"][slot]
    return dict(out, lo=lo, hi=hi, percentiles=pct, range_source=rnd.RANGE_REFERENCE, range_reference=plan["reference"])


def panel_sides(row: dict, acfg: dict, record: dict) -> list:
    """The contents of the side files of the intensity figures of a series, one per channel."""
    folder = analysis_dir(row, acfg)
    return [side_file(folder, f) for f in own_files(row, acfg, record, "__ch", "_intensity", ".json")]


def panels_of_another_range(row: dict, acfg: dict, record: dict) -> str:
    """Why the image panels do not show the display range that `render` uses now, in words: its percentiles were changed, or the range
    of the display group (or 1.4.0 or earlier did not look at the group); or they do not name the group of the image as it is now,
    also when `render` refuses the image. Else ""."""
    other, name = "the display range of its image panels is not the one that render uses now", ""
    from .channels import classified_again
    from .convert import recorded_conversion
    if not acfg.get("_render"):
        return ""
    was, sides, rule = record.get("render_display"), panel_sides(row, acfg, record), render_display(acfg["_render"])
    if sides and isinstance(was, dict) and {k: was.get(k) for k in rule} != rule:
        return other
    chans = classified_again(recorded_conversion(row)[1].get("channels") or _json_cell(row.get("channels"), []), row.get("channels"))
    for side in sides:
        shown, c = side.get("display") or {}, side.get("channel")
        drawn = side.get("channel_record")        # since 1.5 the file can give the colour, and the colours of a camera are one picture
        if isinstance(drawn, dict) and isinstance(c, int) and c < len(chans) and [drawn.get(k) for k in ("role", "colour")] != [chans[c].get(k) for k in ("role", "colour")]:
            return f"{chans[c].get('name') or 'a channel without a name'} is {' '.join(filter(None, (chans[c].get('role'), chans[c].get('colour'))))} now"
        if isinstance(c, int) and c < len(chans) and shown.get("percentiles") and \
                list(shown["percentiles"]) != panel_percentiles(acfg["_render"], chans[c].get("role")):
            return other                          # 1.4.0 took the channel for transmitted light by its name (known issue 167)
        now = group_range(row, acfg, chans, c, int(_f(row.get("size_t")) or 1)) if isinstance(c, int) and c < len(chans) else {}
        if "lo" in now and not (_same_size(now["lo"], shown.get("lo")) and _same_size(now["hi"], shown.get("hi"))) or \
                "lo" not in now and shown.get("range_source") in ("reference", "fixed"):
            return other
        if shown.get("display_group") != now.get("display_group"):
            name = "its image panels do not name the display group that it is in now" if now else \
                "its image panels name a display group that it is not in now"
    return name


def bins_that_grow(row: dict, acfg: dict, record: dict) -> bool:
    """Whether an intensity figure of 1.4.0 or earlier has bins whose width grows with the grey value. The figure is right and says so,
    but ANALYSIS_METHODS.md describes bins of one width (known issue 185): the run names it, and --force draws it again."""
    return any(side.get("histogram_binning") == "log" for side in panel_sides(row, acfg, record))


def drawn_otherwise(row: dict, acfg: dict, record: dict) -> str:
    """Why a figure of this record is wrong, shows another display range than the PNGs (known issue 185), or lifetimes of another PTU export, in
    words; else ""."""
    out = []
    if any("__t_profile." in f for f in listed_outputs(record) or []):
        entry = _f(row.get("lif_entry"))
        no_time = time_axis_is_no_time(row, int(entry) if entry else 0)
        if no_time:
            out.append(f"its time profile and bleaching ratio are along {no_time} of the {file_type(row)}, which are no time course")
    for name in own_files(row, acfg, record, "__rgb_histogram", "", ".csv"):
        kind = name[len(str(row["out_base"])) + 2:-4]
        table = _table_of(row, acfg, kind)
        if table is not None and {"bin_lo", "bin_hi"} <= set(table) and "histogram_binning" not in side_file(
                analysis_dir(row, acfg), f"{row['out_base']}__{kind}.png"):
            width = table["bin_hi"] - table["bin_lo"] + 1
            if width.max() > 1.5 * width.min():
                out.append("the curves of its colour histogram rise with the width of the bins")
                break
    if any(side.get("histogram_binning") == "float" and side.get("saturation_value") is not None for side in panel_sides(row, acfg, record)):
        out.append("the histogram of its 32-bit whole numbers has bins that are not whole numbers wide")
    if panels := panels_of_another_range(row, acfg, record):
        out.append(panels)
    if export := another_export(row, acfg, record):
        out.append(export)
    return "; ".join(out)


def another_export(row: dict, acfg: dict, record: dict) -> str:
    """Whether a PTU export was put into its folder or replaced after the lifetimes of this record were fitted (known issue 357), or could not be
    read and the package for it is there now, in words; else "".
    An export that is gone changes nothing (fitted_from_an_export), and an analysis of an earlier version does not say which one was there."""
    from . import flim
    for f in listed_outputs(record) or []:
        if not f.endswith("__flim_summary.json"):
            continue
        summary = side_file(analysis_dir(row, acfg), f)
        if flim.EXPORT_USED not in summary:
            continue
        was = summary[flim.EXPORT_USED]
        try:
            now = flim.export_there(str(row["path"]), flim.image_of_a_summary(summary), flim.settings(acfg.get("flim") or {}), was)
        except (OSError, KeyError):                   # it cannot be read at this moment
            continue
        if now and now["sha256"] != (was or {}).get("sha256"):
            return f"the PTU export {now['name']} was " + ("replaced" if was else "put into its folder") + " after its lifetimes were fitted"
        failed = (was or {}).get("not_used")           # known issue 458
        if now and failed and flim.ptufile_version() not in ("", failed["ptufile"]):
            return f"the PTU export {now['name']} could not be used ({failed['reason']}), and ptufile {flim.ptufile_version()} is installed now"
    return ""


def scale_bar_of(folder: str, figure: str):
    """What the side file of an image panel says of its scale bar: a dict with physical_size_x_um, physical_size_y_um and
    scale_bar_um, {} for a panel without a bar. None for a figure without a panel or side file."""
    try:
        return side_file(folder, figure)["display"]["scale_bar"] or {}
    except (KeyError, TypeError):
        return None


def analysis_record(row: dict, acfg: dict) -> dict:
    """The content of <base>__analysis.json. A record of 1.3.1 or before does not hold the pixel size (inputs:
    pixel_size_um): it is taken from the side file of the first figure that gives it, X, Y and Z."""
    folder = analysis_dir(row, acfg)
    with open(os.path.join(folder, row["out_base"] + "__analysis.json"), encoding="utf8") as fh:
        rec = json.load(fh)
    if isinstance(rec.get("inputs"), dict) and "pixel_size_um" not in rec["inputs"]:
        for f in listed_outputs(rec) or []:
            px = side_file(folder, f).get("pixel_size_um") if f.lower().endswith(".png") else None
            if isinstance(px, dict):
                rec["inputs"]["pixel_size_um"] = px
                break
    return rec


def missing_files(row: dict, acfg: dict, record: dict) -> list:
    """The files that <base>__analysis.json lists (outputs and, since 1.5.0, BESIDE) and that are not in the analysis folder, or are empty
    (0 bytes, as a copy that was stopped leaves them). A figure is listed as its PNG and is there only with its PDF, which the combined PDF is made of."""
    folder = analysis_dir(row, acfg)
    listed = [f for f in listed_outputs(record) or [] if f]
    pdfs = [os.path.splitext(f)[0] + ".pdf" for f in listed if f.lower().endswith(".png")]
    beside = [os.path.basename(str(f)) for f in record.get(BESIDE) or []]
    return [f for f in dict.fromkeys(listed + pdfs + beside)
            if not os.path.exists(os.path.join(folder, f)) or not os.path.getsize(os.path.join(folder, f))]


def analysis_status(row: dict, acfg: dict) -> tuple:
    """(status, record, detail) of the analysis of this series as it is now: (None, {}, "") without
    <base>__analysis.json; STATUS_UNREADABLE when it is no JSON (cut short); else the status that it holds, and instead of
    "ok" STATUS_OF_ANOTHER_CONVERSION (of_another_conversion), STATUS_OF_A_CHANGED_FILE (can_show_a_changed_file),
    STATUS_OF_AN_EARLIER_READING (of_an_earlier_reading), STATUS_IN_FALSE_COLOURS (in_false_colours), STATUS_DRAWN_OTHERWISE (drawn_otherwise; `detail` says why) or
    STATUS_FILES_MISSING (missing_files; `detail` names them). A
    record that cannot be opened or used is STATUS_UNREADABLE too: one series never ends the step."""
    if not os.path.exists(os.path.join(analysis_dir(row, acfg), row["out_base"] + "__analysis.json")):
        return None, {}, ""
    try:
        rec = analysis_record(row, acfg)
        status = rec.get("status")
        if status == "ok" and of_another_conversion(row, rec):
            return STATUS_OF_ANOTHER_CONVERSION, rec, ""
        if status == "ok" and can_show_a_changed_file(row, rec):
            return STATUS_OF_A_CHANGED_FILE, rec, ""
        if status == "ok" and of_an_earlier_reading(row, acfg, rec) and inputs_can_be_read(row, acfg):
            return STATUS_OF_AN_EARLIER_READING, rec, ""     # else its tables stay, and KEPT_WHY is said
        if status == "ok" and in_false_colours(row, acfg, rec) and inputs_can_be_read(row, acfg):
            return STATUS_IN_FALSE_COLOURS, rec, ""
        why = drawn_otherwise(row, acfg, rec) if status == "ok" else ""
        if why and inputs_can_be_read(row, acfg):
            return STATUS_DRAWN_OTHERWISE, rec, why       # else they stay, and the run names them (cli.run_analyse)
        gone = missing_files(row, acfg, rec) if status == "ok" else []
    except (OSError, ValueError, TypeError, AttributeError):
        return STATUS_UNREADABLE, {}, ""
    return (STATUS_FILES_MISSING if gone else status), rec, ", ".join(gone)


def _version_of(record: dict) -> tuple:
    """The version of lmproc that wrote <base>__analysis.json, as up to three numbers; () when it does not say."""
    return tuple(int(n) for n in re.findall(r"\d+", str((record.get("software") or {}).get("lmproc")))[:3])


def why_an_earlier_reading(record: dict, row: dict | None = None, acfg: dict | None = None) -> str:
    """What the version that wrote this record can have read or drawn wrongly (of_an_earlier_reading), in words."""
    drew = ("could draw the scale bar of a flat, narrow or small image outside the picture, or its label in the intensity figure with digits that "
            "lost strokes (50 looks like 30), or the bar of a FLIM map too long (known issues 129, 237 and 149), or kept only the last of several FLIM images (153)")
    version = _version_of(record)
    if version > (1, 4, 0):
        return (f"version {'.'.join(map(str, version))} " + (row is not None and _read_otherwise_up_to_142(row, acfg, record) or "read another value of its source file")
                + "; or its table of the FLIM fits is damaged" * (row is None))
    if version >= (1, 4):
        return "version 1.4.0 " + drew + "; or its table of the FLIM fits is damaged"
    return ("version 1.3.1 or earlier did not read the bits or the laser lines that its source file states, or fitted its FLIM decays (known issues 100, "
            "102, 108 and 109), or " + drew + "; or its table of these fits is damaged")


def why_again(row: dict, acfg: dict) -> str:
    """Why the figures of a series are made again without --force, for run.log. "" for one that has none."""
    from .convert import converted_again
    status, record, detail = analysis_status(row, acfg)
    if status == STATUS_OF_AN_EARLIER_READING and (record.get("inputs") or {}).get(STATED_BITS) == BITS_NOT_KNOWN:
        return "the bits that its source file states could not be read then (its saved metadata was gone or damaged)"
    since = "convert has made again" if status == STATUS_OF_A_CHANGED_FILE and converted_again(row) else "was replaced"
    if status is None:
        try:
            left = product_files(row, acfg)
        except OSError:                           # the folder cannot be listed: analyse_series names the error
            left = []
        return "its figures have no record (a run was stopped, or ended with an error)" if left else ""
    if status == STATUS_OF_ANOTHER_CONVERSION and of_another_lif(row, record["inputs"], input_identity(row)):
        return "its .lif was changed since (laser lines, lifetimes and maps of LAS X are read from it)"
    return {STATUS_OF_ANOTHER_CONVERSION: "the planes, the pixel size or a channel name of its figures are not those of its "
                                          "conversion",
            STATUS_OF_A_CHANGED_FILE: f"its figures can be those of a changed OME-TIFF that {since} since (version 1.3.1 or "
                                      "earlier)",
            STATUS_OF_AN_EARLIER_READING: why_an_earlier_reading(record, row, acfg),
            STATUS_IN_FALSE_COLOURS: "version 1.4.0 or earlier drew its image panel, which has no scale bar, in false colours and not in "
                                     "grey (known issue 139)",
            STATUS_DRAWN_OTHERWISE: f"{detail} (known issue 185, 242 or 357, or a setting of render was changed)",
            STATUS_FILES_MISSING: f"files that its record lists are gone: {detail}",
            STATUS_UNREADABLE: "its record cannot be read",
            "ok": "its OME-TIFF is not the file that was analysed"}.get(status, f"its last analysis has the status {status}")


# settings that change no figure: memory, worker processes and output folders
NOT_IN_A_FIGURE = {"analysis.output_root", "analysis.combined_dir", "analysis.flim.max_ram_gb", "analysis.flim.fit.n_workers"}


def shown_settings(cfg: dict) -> dict:
    """The settings under `render:` that the image panels use, for the records."""
    from . import scalebar
    return {**render_display(cfg.get("render")), "scale_bar": scalebar.settings(cfg.get("render") or {})}


def other_settings(record: dict, cfg: dict, acfg: dict, row: dict | None = None) -> list:
    """The settings that have another value now than when the figures of <base>__analysis.json (`record`) were made (KNOWN_ISSUES 122).
    Only what both hold is compared: a setting that an earlier version did not have, or did not record, shows nothing. FLIM settings
    count for an image with FLIM figures, those of the image panels for one with panels. With `row` (the row of the catalogue) the FLIM
    settings are those that <base>__flim_summary.json holds, which were used; the record repeats what the configuration said, and up to
    1.4.0 a flim block without fit, phasor and lasx left the default values in force (KNOWN_ISSUES 183)."""
    from . import flim

    def flat(d, name):
        return {k: v for key, x in d.items() for k, v in flat(x, f"{name}.{key}").items()} if isinstance(d, dict) else {name: d}

    def values(analysis, shown, used=None):
        fc = _deep_merge(flim.settings({}), used) if isinstance(used, dict) else flim.settings(analysis.get("flim") or {})
        fc["ptu"]["search_dirs"] = bool(fc["ptu"]["search_dirs"])          # the exports can have been moved with the archive
        return flat(json.loads(json.dumps({"analysis": {**analysis, "flim": fc}, "render": shown}, default=str)), "")
    index = record.get("index") or []
    shown = dict(record.get("render_display") or {})
    if "scale_bar" not in shown and index:                                 # 1.4.0: only whether the panels have a bar
        off = any("scale bars disabled" in str(x.get("notes")) for x in index)
        shown["scale_bar"] = {"enabled": not off} if off or any(x.get("scale_bar_um") for x in index) else {}
    used = side_file(analysis_dir(row, acfg), f"{row['out_base']}__flim_summary.png").get("flim_config") if row and file_type(row) == ".lif" else None
    was = values(record.get("analysis_config") or {}, shown, used)
    now = values({k: v for k, v in acfg.items() if not k.startswith("_")}, shown_settings(cfg))
    made = listed_outputs(record) or []
    unused = tuple(start for start, used in ((".analysis.flim.", any("__flim_" in f for f in made)),
                                             (".render.", any(f.endswith("_intensity.png") for f in made))) if not used)
    return [k[1:] for k in was if k in now and was[k] != now[k]
            and k[1:] not in NOT_IN_A_FIGURE and not k.startswith(unused)]


def was_compared(record: dict) -> bool:
    """Whether `analyse` compared the OME-TIFF with its conversion record before it made these figures (since 1.3.1).
    record: <base>__analysis.json."""
    return bool((record.get("inputs") or {}).get("ome_tiff_compared"))


def can_show_a_changed_file(row: dict, record: dict) -> bool:
    """Whether figures that are "ok" can be those of an OME-TIFF that was changed after `convert`: 1.3.1 and earlier did not
    compare the file before they analysed it, and kept its figures when the right file was there again (KNOWN_ISSUES 86).
    Known when `analyse` found the changed file beside them (note_changed_file); possible when `convert` made the file again.
    record: <base>__analysis.json."""
    from .convert import converted_again, recorded_conversion, recorded_sha256
    if was_compared(record):
        return False
    return bool((record.get("inputs") or {}).get("ome_tiff_changed")) or (
        bool(recorded_sha256(recorded_conversion(row)[1])) and converted_again(row))


def made_without_comparison(row: dict, acfg: dict) -> bool:
    """Whether the series has figures with the status "ok" that were made by a version that did not compare the OME-TIFF."""
    try:
        rec = analysis_record(row, acfg)
        return rec.get("status") == "ok" and not was_compared(rec)
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def note_changed_file(row: dict, acfg: dict, *roots) -> bool:
    """Write into <base>__analysis.json that `analyse` found a changed OME-TIFF beside figures that were made without a
    comparison ("ome_tiff_changed"): the combined PDF and qa_full_run then do not take them as "ok", and the figures are
    made again once the right file is there, however it came back. A record that is itself not the file that the last run
    manifest in `roots` (the output folders) lists is moved to _superseded/ instead, with the same effect: written again, it
    would be listed as right (False)."""
    path = os.path.join(analysis_dir(row, acfg), row["out_base"] + "__analysis.json")
    if _prov.changed_since_listed([path], *(r for r in roots if r)):
        _aside(path)
        return False
    with open(path, encoding="utf8") as fh:
        rec = json.load(fh)
    if not rec["inputs"].get("ome_tiff_changed"):
        rec["inputs"]["ome_tiff_changed"] = True
        write_json(rec, path, finished=[])
    return True


def already_analysed(row: dict, acfg: dict) -> bool:
    """True when <base>__analysis.json says "ok" for the image that is there now, and every file that it lists is there
    (analysis_status)."""
    try:
        status, j, _ = analysis_status(row, acfg)
        if status != "ok":
            return False
        was, now = j.get("inputs", {}), input_identity(row)
        return all(was.get(k) == now[k] for k in ("plane_sha256_digest", "ome_tiff_bytes"))
    except Exception:
        return False


def recorded_rows(record: dict, folder: str):
    """(index, skipped, spectral_missing): the rows of the tables in reports/ as <base>__analysis.json holds them (after
    1.3.1), so that a run that was stopped before it wrote the tables leaves none out. The files are given in `folder`,
    the present analysis folder. None for a record of 1.3.1 or before, which has no such rows."""
    if "index" not in record or "spectral_missing" not in record:
        return None
    return in_folder(record["index"], folder), record.get("skipped") or [], record["spectral_missing"]


def indexed_rows(record: dict, index: list, folder: str):
    """As recorded_rows, for a record of 1.3.1 or before: `index` holds the rows of this series in analysis_index.csv; []
    for spectral_missing.csv (missing_fields). None when a listed file has no row in the index, or one with another scale bar
    than its side file: a row of an earlier image, when `analyse` was stopped before it wrote the table."""
    rows = {(os.path.basename(str(r["file"]).replace("\\", "/")), r.get("kind"), r.get("channel")): r
            for r in index if r.get("file")}      # 1.3.1 could hold a row twice (a name of digits)
    listed = set(listed_outputs(record) or [])
    mine = [r for (name, *_), r in rows.items() if name in listed]
    if listed - {name for name, *_ in rows}:
        return None
    for r in in_folder(mine, folder):
        bar = scale_bar_of(folder, os.path.basename(r["file"])) if r["file"].lower().endswith(".png") else None
        if bar is not None and not _same_size(bar.get("scale_bar_um"), r.get("scale_bar_um")):
            return None
    return in_folder(mine, folder), record.get("skipped") or [], []


def missing_fields(record: dict, folder: str):
    """The rows of a series in spectral_missing.csv from the side file of its diagram of the detection windows, which holds them
    in every version. Without a diagram the record says why in its row for analysis_skipped.csv: a colour-camera image has no
    detection windows and no such rows, and an image that was not found in its .lif file has one row, with this reason. None
    when the rows are not known."""
    base = str(record.get("series"))
    fields = side_file(folder, base + "__spectral_windows.png").get("missing")
    source = (record.get("inputs") or {}).get("source")
    why = {str(s.get("kind")): s.get("reason") for s in record.get("skipped") or []}
    if fields is None and "spectral" in why:
        fields = []
    elif fields is None and why.get("spectral_windows", "no channel records") != "no channel records":
        fields = [dict(channel="", field="all", reason=why["spectral_windows"])]
    return [dict(series=base, source=source, **m) for m in fields] if isinstance(fields, list) else None


def in_folder(index: list, folder: str) -> list:
    """Rows of analysis_index.csv with every file given in `folder`: the archive can have been moved since."""
    return [dict(r, file=os.path.join(folder, os.path.basename(str(r["file"]).replace("\\", "/")))) if r.get("file") else r
            for r in index]


PRODUCT_EXTS = (".png", ".pdf", ".csv", ".json")       # what one figure or table of the analysis is written as


def products_among(names, row: dict) -> list:
    """Those of the file names that are figures and tables of this series, of a kind that `analyse` makes. A file
    <base>__<something else> was put there by somebody (lmproc.combine.is_product) and is not one of them."""
    from .combine import is_product, names_beside
    from .naming import owner_of
    base = str(row["out_base"])
    beside = names_beside(names, base)
    mine = [f for f in sorted(names) if f.startswith(base + "__") and f.lower().endswith(PRODUCT_EXTS)
            and is_product(os.path.splitext(f)[0][len(base) + 2:], beside)]
    bases = bases_beside(row) if mine else []
    return [f for f in mine if owner_of(f, bases) == base]


def product_files(row: dict, acfg: dict) -> list:
    """The names of the figures and tables of this series that lie in its analysis folder (products_among)."""
    from .naming import lp
    folder = analysis_dir(row, acfg)
    return products_among(os.listdir(lp(folder)), row) if os.path.isdir(lp(folder)) else []


def note_absent_products(row: dict, acfg: dict, made=(), combined: bool = False, aside: dict | None = None) -> None:
    """For a series whose analysis is complete (or, with `combined`, one that is not verified and has none): the figures
    and tables of it that lie in `_superseded/` alone are noted for the manifest of this run. A run that was stopped can
    have moved them, and wrote no manifest that says so (improc.provenance.note_absent). made: the outputs of the present
    analysis; a file of one of these figures that is not there was lost and not moved, so it is not noted. `combined`: its
    record and its combined PDF too. aside: what was read of these folders before in this run (folder ->
    lmproc.convert.superseded_names); a folder can hold thousands of files."""
    from .combine import ALL_SUFFIX, DEFAULT_COMBINED_DIR, combined_dir_of
    from .convert import note_absent, superseded_names
    from .naming import lp
    folder, base = analysis_dir(row, acfg), str(row["out_base"])
    aside = {} if aside is None else aside

    def names(d):
        return aside[d] if d in aside else aside.setdefault(d, superseded_names(d))
    stems = {os.path.splitext(os.path.basename(str(f)))[0] for f in made}
    mine = [(folder, f, names(folder)[f]) for f in products_among(names(folder), row) if os.path.splitext(f)[0] not in stems]
    if combined:
        d = combined_dir_of(folder, acfg.get("combined_dir") or DEFAULT_COMBINED_DIR)
        mine += [(at, f, names(at)[f]) for at, f in ((folder, base + "__analysis.json"), (d, base + ALL_SUFFIX))
                 if f in names(at)]
    for at, f, to in mine:
        if not os.path.lexists(lp(os.path.join(at, f))):
            note_absent(os.path.join(at, f), to)


def note_kept_products(row: dict, acfg: dict, there: dict) -> None:
    """For a series that is already analysed: its record, and its figures and tables, are noted for the manifest of this run,
    for the case that no manifest lists them (improc.provenance.note_kept). there: the names in these folders, each folder
    read once, at the end of the run (folder -> names)."""
    from .naming import lp
    folder = analysis_dir(row, acfg)

    def files():
        names = there[folder] if folder in there else there.setdefault(folder, os.listdir(lp(folder)))
        return [os.path.join(folder, f) for f in products_among(names, row)]
    _prov.note_kept(os.path.join(folder, row["out_base"] + "__analysis.json"), files)


def set_aside_products(row: dict, acfg: dict, combined: bool = False) -> tuple:
    """Move what an earlier run made for this series to `_superseded/` (nothing is deleted): the record
    <base>__analysis.json; then its figures and tables (product_files), whether the record lists them or not (1.3.1 or
    before left the figures of a channel that was gone, and no record lists them); with `combined` the combined PDF too.
    The new run writes its own files under the same names, but a figure of a channel that the image no longer has would
    stay beside them as a current one, and after an error the earlier "ok" would stay too (KNOWN_ISSUES 60). The record
    goes first, and when it cannot be moved nothing is: a run that is stopped in between leaves figures without a record,
    which the next `analyse` makes again, never an "ok" without its figures. Returns (number moved, [names that could not
    be moved])."""
    from .combine import ALL_SUFFIX, DEFAULT_COMBINED_DIR, combined_dir_of
    from .convert import move_aside
    folder, base = analysis_dir(row, acfg), row["out_base"]
    paths = [os.path.join(folder, f) for f in product_files(row, acfg)]
    paths.sort(key=lambda p: p.endswith("__flim_summary.json"))      # last: it says that the others are of a FLIM image (lmproc.combine.is_product), also after a run that was stopped here
    if combined:
        paths.append(os.path.join(combined_dir_of(folder, acfg.get("combined_dir") or DEFAULT_COMBINED_DIR),
                                  base + ALL_SUFFIX))
    record = base + "__analysis.json"
    try:
        n = int(move_aside(os.path.join(folder, record)) is not None)
    except OSError:                               # on Windows, a file that another program holds open
        return 0, [record, *([os.path.basename(p) for p in paths if os.path.exists(p)] if combined else [])]
    held = []
    for p in paths:
        name = os.path.basename(p)
        if name.endswith("__flim_summary.json") and any(f.startswith(name[:-len("summary.json")]) for f in held):
            continue                              # it stays with the file of this FLIM image that could not be moved: the next run knows that one by it
        try:
            n += move_aside(p) is not None
        except OSError:
            held.append(os.path.basename(p))
    return n, held


def write_failure(row: dict, acfg: dict, error: str, versions: dict) -> None:
    """<base>__analysis.json of a series whose analysis ended with an error: status "FAILED", so that no combined PDF is
    made of the files that were written before the error, and the next run analyses the series again. It lists the
    figures and tables of the series that lie there now (product_files)."""
    out_dir, base = analysis_dir(row, acfg), row["out_base"]
    os.makedirs(out_dir, exist_ok=True)
    there = product_files(row, acfg)
    write_json(dict(status="FAILED", series=base, out_folder=row.get("out_folder"), errors=[error], n_outputs=len(there),
                    outputs=[os.path.join(out_dir, f) for f in there], software=versions),
               os.path.join(out_dir, base + "__analysis.json"))


def load_projection(row: dict, st: OmeStack, mode: str):
    """(P [C,y,x(,s)], bin, source text). The projection lmproc render used
    (proj.npz: t0 = MIP over Z at t=0, tmax = over Z and T) so display ranges
    are identical to the PNGs; recomputed from the OME-TIFF if absent or damaged (a file whose SHA-256 convert recorded, since
    after 1.3.1, is compared before, and refused when it was changed)."""
    from .convert import projection_cut_at_zero, recorded_conversion
    p = os.path.join(meta_dir_of(row), row["out_base"] + ".proj.npz")
    if os.path.exists(p):
        try:
            with np.load(p) as d:
                if projection_cut_at_zero(recorded_conversion(row)[1], d):
                    return None, 1, "recomputed from OME-TIFF (proj.npz of 1.4.0 or earlier shows negative values as 0)"
                key = "tmax" if (mode == "z_and_t" and "tmax" in d.files) else "t0"
                return d[key], int(d["bin"]), f"{os.path.basename(p)}[{key}]"
        except Exception as e:                    # damaged: whatever its reader raises
            return None, 1, f"recomputed from OME-TIFF (proj.npz cannot be read: {type(e).__name__})"
    return None, 1, "recomputed from OME-TIFF (no proj.npz)"


def analyse_series(row: dict, cfg: dict, versions: dict, acfg: dict | None = None,
                   lif_occurrence: int = 0, log=print, compared: bool = False) -> dict:
    """All analysis products of one converted series. Returns
    {'index': [...], 'skipped': [...], 'spectral_missing': [...], 'status': ..., 'errors': [...]}.
    status is 'ok' when every track ran, including tracks that skipped by design (no such data, not
    applicable); it is 'partial' when the spectral track raised, the LIF structure could not be read, the FLIM
    module was unavailable or a FLIM image raised. 'errors' lists those failures; they are also rows of
    'skipped'. <base>__analysis.json records the same status, so a 'partial' series is analysed again on the
    next run (already_analysed requires 'ok'). compared: the caller found that the OME-TIFF has the size and the
    SHA-256 of its conversion record (convert.output_changed); the record says so ("ome_tiff_compared")."""
    from . import scalebar as sbar
    from . import spectral as spx
    import pandas as pd

    acfg = acfg or settings(cfg)
    icfg = acfg["intensity"]
    base = row["out_base"]
    out_dir = analysis_dir(row, acfg)
    os.makedirs(out_dir, exist_ok=True)
    held = set_aside_products(row, acfg)[1]
    if held:                                      # as when a file cannot be replaced: the series fails, nothing is mixed
        raise OSError(f"files of an earlier analysis could not be moved to _superseded/ (open in another program?): "
                      f"{', '.join(held)}"[:400])
    idx, skipped, missing = [], [], []
    errors = []                                   # track failures: the series is not 'ok' (see docstring)
    chans = _json_cell(row.get("channels"), [])
    from .channels import classified_again, colour_samples
    from .convert import recorded_conversion
    _cc = recorded_conversion(row)[1].get("channels")      # channels as written at conversion (e.g. CSMIP names
    if isinstance(_cc, list) and len(_cc) == len(chans):   # inherited by lmproc/csmip.py)
        chans = classified_again(_cc, chans)
    ident = dict(input_identity(row), ome_tiff_compared=compared)
    unread = ""
    if file_type(row) in STATES_BITS:             # since after 1.3.1 (of_an_earlier_reading)
        try:
            ident[STATED_BITS] = bits_of_the_file(row, len(chans))
        except (OSError, ValueError) as e:
            ident[STATED_BITS], unread = BITS_NOT_KNOWN, f"{base}.original_metadata.json: {type(e).__name__}"
    # no creation time in the side files (since 1.2.0): they are data outputs, identical between runs; the time of
    # the run is in the run manifest (improc_manifest.json, "run")
    common_side = {"author": AUTHOR, "orcid": ORCID_URL, "inputs": ident,
                   "software": versions, "lmproc_git_tree": versions.get("git_tree_lmproc"),
                   "analysis_config": {k: v for k, v in acfg.items() if not k.startswith("_")},
                   "analysis_config_file": acfg.get("_block_file"),
                   "render_display": shown_settings(cfg)}

    st = OmeStack(row["out_tif"])
    try:
        no_tile = pixels_of_no_tile(recorded_conversion(row)[1])
        if no_tile:                               # known issue 562
            share = f"{no_tile:,} of the {st.sy * st.sx:,} pixels of a plane ({100 * no_tile / (st.sy * st.sx):.2g} %)"
            why = (f"no tile of the mosaic covers {share}. Bio-Formats fills these places with one value, and the statistics, histograms and the "
                   "background count them as measured")
            log(f"WARNING analyse {row['out_folder']}/{base}: {why}. See {NO_TILE} in its intensity_stats.csv")
            skipped.append(dict(series=base, kind="intensity: places without a tile", channel="", reason=why))
        gone, gone_text = planes_not_recorded(recorded_conversion(row)[1])
        if gone_text:                             # known issue 613
            log(f"WARNING analyse {row['out_folder']}/{base}: {gone_text}")
            skipped.append(dict(series=base, kind="intensity: planes that are not in the file", channel="", reason=gone_text))
        nC = st.nc
        if len(chans) < nC:                       # catalogue without channel table: neutral records
            chans = chans + [{"index": c, "name": (st.channels[c]["name"] if c < len(st.channels) else None),
                              "role": "UNKNOWN", "colour": None} for c in range(len(chans), nC)]
        px, py, pz = st.px_x, st.px_y, st.px_z
        P, pbin, psrc = load_projection(row, st, icfg["projection"])
        timeseries, zstack = st.st > 1, st.sz > 1
        stats_rows = []

        # ---------------- one pass over the planes, per channel ---------------
        per_ch = {}
        for c in range(nC):
            ch = chans[c]
            if st.is_rgb or ch.get("role") == "RGB":
                if rgb := None if st.is_rgb else colour_samples(chans):          # three channels of one colour picture, as one (known issue 456)
                    per_ch[0] = {"rgb_hists": [h for k in rgb for h in _rgb_pass(st, k, gone)["rgb_hists"]]}
                    break
                per_ch[c] = _rgb_pass(st, c, gone)
                continue
            if (ch.get("channel_type") or "") in icfg["skip_channel_types"]:
                skipped.append(dict(series=base, kind="intensity", channel=c,
                                    reason=f"channel type {ch.get('channel_type')} (unit {ch.get('unit', 's')}) is "
                                           "not an intensity; analysed by the FLIM track"))
                continue
            if gone and all((z, c, t) in gone for z in range(st.sz) for t in range(st.st)):
                skipped.append(dict(series=base, kind="intensity", channel=c, reason="none of the planes of this channel is in the source file"))
                continue
            h = Hist(st.dtype)
            mip0 = mipall = None
            zprof, tprof = [], []
            for t in range(st.st):
                tsum, tn = 0.0, 0
                for z in range(st.sz):
                    if (z, c, t) in gone:         # zeros in the OME-TIFF that nobody measured
                        if t == 0:
                            zprof.append(dict(z_index=z, mean=float("nan"), p_hi=float("nan"), n_pixels=0))
                        continue
                    a = st.plane(z, c, t)
                    h.add(a)
                    af = finite(a).astype(np.float64)
                    s_ = float(af.sum())
                    tsum += s_
                    tn += af.size
                    if t == 0:
                        zprof.append(dict(z_index=z, mean=s_ / af.size if af.size else float("nan"),
                                          p_hi=percentile_exact(a, icfg["z_profile_percentile"]), n_pixels=af.size))
                        mip0 = a.copy() if mip0 is None else np.fmax(mip0, a)      # fmax: a NaN hides no number
                    mipall = a.copy() if mipall is None else np.fmax(mipall, a)
                dtv = [st.planes.get((z, c, t), {}).get("delta_t_s") for z in range(st.sz)]
                dtv = [v for v in dtv if v is not None]
                tprof.append(dict(t_index=t, mean=tsum / tn if tn else float("nan"), n_pixels=tn,
                                  time_s=min(dtv) if dtv else (t * st.time_increment_s if st.time_increment_s else None),
                                  from_increment=not dtv, planes_missing=sum((z, c, t) in gone for z in range(st.sz))))
            mip0 = np.zeros_like(mipall) if mip0 is None else mip0          # no plane of the first time point is in the file
            mip = mipall if (icfg["projection"] == "z_and_t" and timeseries) else mip0
            per_ch[c] = dict(hist=h, mip=mip, zprof=zprof, tprof=tprof)

        highest = [h.highest() for d in per_ch.values() for h in d.get("rgb_hists") or [d["hist"]] if h.n]
        sat, sat_rule = saturation_value(st.dtype, st.sig_bits, ident.get(STATED_BITS), max(highest, default=None),
                                         STATES_BITS.get(file_type(row)))
        if unread and sat in STORAGE_LIMITS:
            log(f"WARNING analyse {row['out_folder']}/{base}: {BITS_NOT_KNOWN} ({unread}). An image of 12 or 14 bits can show too "
                f"few saturated voxels. With the source file in its place, run --steps catalog,convert --match "
                f"\"[.]{file_type(row)[1:]}$\" --force, then the other steps")

        # ---------------- RGB images: histograms only -------------------------
        if st.is_rgb or (chans and chans[0].get("role") == "RGB"):
            res = _rgb_figure(row, st, per_ch, out_dir, base, acfg, versions, common_side, sat, sat_rule)
            idx += res["index"]
            stats_rows += res["stats"]
            skipped.append(dict(series=base, kind="spectral", channel="",
                                reason="colour picture (RGB; of a colour camera, or a snapshot of the microscope software): no fluorescence detection bands"))
        else:
            for c in sorted(per_ch):
                ch = chans[c]
                d = per_ch[c]
                dc = detector_class(row, ch, st.channels)
                bgc = icfg["background"].get(dc, icfg["background"]["unknown"])
                mip = d["mip"]
                p1_mip = percentile_exact(mip, 1.0)
                deconvolved = row.get("series_class") == "deconvolved" or str(row.get("parent_is_decon")) == "True"
                no_offset = ""
                if deconvolved and bgc["method"] == "constant" and float(bgc["value"]):          # the offset of the camera is not in them any more (known issue 614); the 0 of photon counting stays
                    bgc = {"method": "percentile", "percentile": icfg["background"]["unknown"].get("percentile", 1.0)}
                    no_offset = ": the stated offset of the camera is not taken for it"
                if bgc["method"] == "constant" and dc == "camera" and modality_not_noted(row):               # known issue 671
                    log(f"WARNING analyse {row['out_folder']}/{base} ch{c}: {bgc['value']} is taken off as the offset of a camera, but the catalogue does not say whether a camera "
                        "or a laser scanning microscope made this .nd2, because an earlier version wrote it: run all steps once, then --steps analyse,report --force (UPGRADING.md, entry 451)")
                if bgc["method"] == "constant":
                    bg, bg_txt = float(bgc["value"]), f"constant {bgc['value']} ({dc})"
                else:
                    bg = percentile_exact(mip, bgc["percentile"])
                    bg_txt = f"{bgc['percentile']}th percentile of the MIP ({dc})"
                if deconvolved:
                    bg_txt += "; deconvolved data: an intensity floor, not a camera offset" + no_offset
                thr = otsu_threshold(mip, icfg["float_bins"])
                mask = (mip > thr) & np.isfinite(mip)        # an infinite value is above every threshold, and no number
                nmask = int(mask.sum())
                mv = mip[mask].astype(np.float64) if nmask else np.zeros(0)
                pcts = sorted(set(icfg["table_percentiles"]) | set(icfg["percentiles"]))
                s_all = d["hist"].stats(pcts)
                if not s_all["n"]:
                    raise ValueError(f"channel {c} has no pixel with a number in it (all are NaN or infinite), so the image is not analysed")
                hm = Hist(mip.dtype)
                hm.add(mip)
                s_mip = hm.stats(pcts)
                for pop, s_, hh in (("all_voxels", s_all, d["hist"]), ("mip", s_mip, hm)):
                    r = dict(series=base, channel=c, name=ch.get("name"), role=ch.get("role"), colour=ch.get("colour"),
                             dye=ch.get("dye", ""), detector=ch.get("detector", ""), detector_class=dc,
                             population=pop, n_pixels=s_["n"], min=s_.get("min"), max=s_.get("max"),
                             mean=s_.get("mean"), median=s_.get("median"), sd=s_.get("sd"),
                             saturation_value=sat, saturation_rule=sat_rule,
                             saturated_n=hh.count_ge(sat), saturated_fraction=(hh.count_ge(sat) / s_["n"]) if s_["n"] and sat is not None else None,
                             background=bg, background_method=bg_txt, mip_p1=p1_mip,
                             otsu_threshold=thr, otsu_mask_n_pixels=nmask,
                             otsu_mask_fraction=nmask / mip.size,
                             otsu_flag=otsu_flag(nmask, mip.size, icfg["otsu_min_mask_fraction"]),
                             mean_in_mask=float(mv.mean()) if nmask else None,
                             sd_in_mask=float(mv.std()) if nmask else None,
                             mean_above_background_in_mask=(float(mv.mean()) - bg) if nmask else None,
                             projection=("MIP over Z and T" if (icfg["projection"] == "z_and_t" and timeseries) else
                                         ("MIP over Z (t=0)" if zstack else "single plane")),
                             size_z=st.sz, size_t=st.st, dtype=str(st.dtype),
                             series_class=row.get("series_class", ""))
                    for p, v in s_.get("percentiles", {}).items():
                        r[f"p{p:g}"] = v
                    stats_rows.append(r)
                fig_res = _intensity_figure(row, st, c, chans, d, P, pbin, psrc, mip, cfg, acfg, versions,
                                            common_side, sat, sat_rule, bg, bg_txt, thr, nmask, s_all, out_dir, base)
                idx += fig_res["index"]
                if fig_res.get("bar_missing"):
                    pass
            # z / t profiles (all analysed channels in one figure)
            if zstack:
                idx += _profile_figure("z", row, st, chans, per_ch, out_dir, base, acfg, versions, common_side, stats_rows)
            no_time = time_axis_is_no_time(row, lif_occurrence) if timeseries else ""
            if no_time:                           # known issues 185 and 242: it was drawn as a time course, with a bleaching ratio
                skipped.append(dict(series=base, kind="t_profile", channel="",
                                    reason=f"no time course: the time points (T) of the OME-TIFF are {no_time} of the {file_type(row)}, which "
                                           "Bio-Formats counts as time points; no bleaching ratio"))
                log(f"analyse {row['out_folder']}/{base}: no time profile, because the time points (T) of its OME-TIFF are {no_time} "
                    f"of the {file_type(row)}")
            elif timeseries:
                idx += _profile_figure("t", row, st, chans, per_ch, out_dir, base, acfg, versions, common_side, stats_rows)

        if stats_rows:
            if no_tile:
                stats_rows = [{**r, NO_TILE: no_tile} for r in stats_rows]
            if gone:
                stats_rows = [{**r, PLANES_LEFT_OUT: sum(str(c) == str(r["channel"]).split(":")[0] for _, c, _ in gone)} for r in stats_rows]
            fp = os.path.join(out_dir, f"{base}__intensity_stats.csv")
            write_csv(pd.DataFrame(stats_rows), fp)
            idx.append(dict(series=base, file=fp, kind="intensity_stats", channel="all", scale_bar_um="",
                            notes="table only (no image panel)"))

        # ---------------- spectral ---------------------------------------------
        if not (st.is_rgb or (chans and chans[0].get("role") == "RGB")):
            try:
                sres = spx.analyse_spectral(row, st, chans, per_ch, stats_rows, out_dir, base, cfg, acfg, versions,
                                            common_side, lif_occurrence=lif_occurrence)
                idx += sres["index"]
                skipped += sres["skipped"]
                missing += sres["missing"]
            except Exception as e:
                skipped.append(dict(series=base, kind="spectral", channel="", reason=f"ERROR {e!r}"[:400]))
                errors.append(f"spectral: {e!r}"[:400])

        # ---------------- FLIM (separate track) ---------------------------------
        if str(row.get("path", "")).lower().endswith(".lif"):
            fres = run_flim_hook(row, out_dir, base, acfg, px, lif_occurrence, log=log, size_yx=(st.sy, st.sx),
                                 render=cfg.get("render"), um_per_px_y=st.px_y)
            idx += fres["index"]
            skipped += fres["skipped"]
            errors += fres.get("errors", [])
    finally:
        st.close()

    note_absent_products(row, acfg, made=[r["file"] for r in idx])
    status = "partial" if errors else "ok"
    made = product_files(row, acfg)               # all of this run: those of an earlier one were moved away at the start
    summ = dict(common_side, status=status, series=base, out_folder=row.get("out_folder"), **{SCALE_BARS_COUNTED: True},
                n_outputs=len(idx), outputs=[r["file"] for r in idx],
                **{BESIDE: beside_the_outputs(made, [r["file"] for r in idx])}, skipped=skipped, errors=errors,
                index=idx, spectral_missing=missing)       # the rows of the tables in reports/ (recorded_rows)
    write_json(summ, os.path.join(out_dir, f"{base}__analysis.json"),      # the next run takes the series as done from here on
               finished=[os.path.join(out_dir, f) for f in made])
    return {"index": idx, "skipped": skipped, "spectral_missing": missing, "status": status, "errors": errors}


# ---------------------------------------------------------------------------
# FLIM hook (lmproc.flim is implemented by the FLIM track)
# ---------------------------------------------------------------------------
def flim_images_of(lif_path: str, name: str, occurrence: int = 0) -> list:
    """Paths of the raw TCSPC images (liffile LifFlimImage) that ARE or lie
    BELOW the LIF image `name` (k-th image of that path; names compared without
    leading and trailing spaces, lmproc.naming.resolve_image). Raises
    lmproc.naming.NotFound when that image does not exist: it is never replaced
    by another image of the same name. LAS X stores the
    raw FLIM data of acquisition 'X' as child element 'X/FLIM'; Bio-Formats
    exposes only 'X'. Each path knows which of the raw images with this path it is
    (lmproc.flim.RawImage). Nesting is decided on the XML tree itself (the FLIM
    Element is a descendant of X's Element; lmproc.catalog.xml_image_parents,
    the same rule the catalogue uses), NOT on liffile's parent_image:
    liffile 2026.2.16 resolves the parent by a case-insensitive path lookup, so
    'a_1/FLIM' can be attributed to a differently-cased image 'A_1'."""
    import liffile
    from . import naming as nm
    from .catalog import xml_image_parents        # exact, case-sensitive XML nesting
    from .flim import RawImage
    out = []
    with liffile.LifFile(lif_path) as lf:
        images = list(lf.images)
        paths = [im.path for im in images]
        hit = nm.resolve_image(paths, name, occurrence)
        if hit is None:
            n_same = len(nm.images_named(paths, name))
            raise nm.NotFound(nm.not_found_reason(name, occurrence, n_same, os.path.basename(lif_path)))
        me = images[hit[0]]
        parents = xml_image_parents(images, getattr(lf, "xml_element", None))
        for im in images:
            if type(im).__name__ != "LifFlimImage":
                continue
            node = im                                # walk up the exact nesting
            while node is not None and node is not me:
                node = parents.get(id(node))
            if node is me:
                twins = [x for x in images if type(x).__name__ == "LifFlimImage" and x.path == im.path]
                out.append(RawImage(im.path, next(k for k, x in enumerate(twins) if x is im), len(twins)))
    return out


def flim_stems(base: str, images: list) -> list:
    """The start of the file names of each raw FLIM image of a series: <base>, and <base>__<name of the FLIM image> when there are
    several. Up to 1.4.0 all had <base>, so that the last one replaced the figures and tables of the others (KNOWN_ISSUES 153). Names that differ in
    capitals only are one name on Windows and macOS, so they count as equal here (since the version after 1.4.2)."""
    from . import naming as nm
    if len(images) == 1:
        return [base]
    out = []
    for p in images:
        name = f"{base}__{nm.safe(str(p).rsplit('/', 1)[-1], 40) or 'FLIM'}"
        out.append(next(x for x in (name, *(f"{name}_{k}" for k in range(2, len(images) + 2))) if x.lower() not in [y.lower() for y in out]))
    return out


def run_flim_hook(row, out_dir, base, acfg, um_per_px, occurrence=0, log=print, size_yx=None, render=None, um_per_px_y=None) -> dict:
    """FLIM track of one .lif series: {'index', 'skipped', 'errors'}. 'errors' holds the failures that make the
    series not 'ok' (LIF structure unreadable, FLIM module unavailable, a FLIM image that raised); products that
    lmproc.flim reports as not makeable (record with 'skipped') and a series without FLIM data are not errors."""
    from . import naming as nm
    idx, skipped = [], []
    try:
        imgs = flim_images_of(row["path"], str(row.get("name")), occurrence)
    except nm.NotFound as e:                      # the image itself is not in the .lif: reported, not guessed
        return {"index": [], "skipped": [dict(series=base, kind="flim", channel="", reason=str(e)[:400])],
                "errors": []}
    except Exception as e:
        reason = f"LIF structure not readable: {e!r}"[:300]
        return {"index": [], "skipped": [dict(series=base, kind="flim", channel="", reason=reason)],
                "errors": [f"flim: {reason}"]}
    if not imgs:
        return {"index": [], "skipped": [], "errors": []}           # not a FLIM acquisition
    try:
        from . import flim as _flim
        fn = getattr(_flim, "analyse_lif_flim")
    except (ImportError, AttributeError) as e:
        for p in imgs:
            skipped.append(dict(series=base, kind="flim", channel="", reason="flim: not available",
                                detail=f"{type(e).__name__}: {e}"[:200], flim_image=p))
        return {"index": [], "skipped": skipped,
                "errors": [f"flim: not available ({type(e).__name__}: {e})"[:300]]}
    errors = []
    for i, (p, stem) in enumerate(zip(imgs, flim_stems(base, imgs))):
        try:
            if (p, getattr(p, "place", 0)) in [(q, getattr(q, "place", 0)) for q in imgs[:i]]:          # nothing says which of the two is meant
                raise ValueError("two raw FLIM images of this series have the same name: only the first is analysed")
            if len(imgs) > 1:                     # the real one replaces it at the end: the files of an analysis that stops before that are known by it (lmproc.combine.is_product)
                os.makedirs(out_dir, exist_ok=True)
                write_json(dict(status="begun", flim_image=p), os.path.join(out_dir, stem + "__flim_summary.json"))
            res = fn(row["path"], p, out_dir, stem, {**({"render": render} if render else {}), **(acfg.get("flim") or {})}, um_per_px,
                     **({} if size_yx is None else {"size_yx": size_yx}), **({} if um_per_px_y is None else {"um_per_px_y": um_per_px_y}))
            if isinstance(res, dict):
                res = res.get("index") or res.get("outputs") or [res]
            for r in (res or []):
                if isinstance(r, dict) and r.get("skipped"):
                    # a product flim.py could not make: record the reason, write no index row
                    skipped.append(dict(series=base, kind=r.get("kind", "flim"), channel=r.get("channel", ""),
                                        reason=str(r["skipped"])[:400], flim_image=p))
                elif isinstance(r, dict):
                    for text in r.get("warnings", ()):
                        log(f"WARNING analyse {base}: {text}")
                    idx.append(dict(series=base, file=r.get("file", ""), kind=r.get("kind", "flim"),
                                    channel=r.get("channel", ""), scale_bar_um=r.get("scale_bar_um", ""),
                                    notes=r.get("notes", f"FLIM image {p}")))
                else:
                    idx.append(dict(series=base, file=str(r), kind="flim", channel="", scale_bar_um="",
                                    notes=f"FLIM image {p}"))
        except Exception as e:
            skipped.append(dict(series=base, kind="flim", channel="", reason=f"flim ERROR {e!r}"[:400], flim_image=p))
            errors.append(f"flim {p}: {e!r}"[:400])
            log(f"analyse: FLIM {base} {p}: {e!r}"[:300])
    return {"index": idx, "skipped": skipped, "errors": errors}


# ---------------------------------------------------------------------------
# figures
# ---------------------------------------------------------------------------
INTENSITY_ROOM = (559, 739)     # columns and rows that the image panel of the intensity figure has room for (_intensity_figure; a test compares them)


def readable_label_px(shape, room) -> int:
    """Height in pixels that the letters of a scale bar need in a picture of `shape` (rows, columns) that the figure shows in
    a place of `room` (columns, rows). Matplotlib leaves out rows and columns of a picture that is larger than its place, and
    with them whole strokes of small letters, so that "50" looks like "30" (known issue 237). 0: nothing is left out.
    A stroke of DejaVu Sans is 1/12 of the height of its letters wide: 12 / scale keeps one column of each, and 6 pixels more
    are for its soft edges (measured with every number that a label can have, at scales from 0.4 to 0.95)."""
    scale = min(room[0] / shape[1], room[1] / shape[0])
    return 0 if scale >= 1 else math.ceil(12 / scale + 6)


def _display_panel(Pc, mip_full, pbin, ch, cfg, acfg, px, py, group=None, room=None):
    """8-bit grey display of the channel projection with the SAME linear range
    as lmproc render (group: group_range, for a member of a display group),
    block-averaged for the figure, calibrated scale bar whose label can be read
    in a place of `room` (columns, rows) pixels of the figure."""
    from . import render as rnd
    from . import scalebar as sbar
    rc = cfg.get("render", {})
    src = Pc if Pc is not None else mip_full.astype(np.float32)
    binf = pbin if Pc is not None else 1
    pct = panel_percentiles(rc, ch.get("role"))
    lo, hi = rnd.display_range(src, pct)
    how = {"lo": lo, "hi": hi, "percentiles": list(pct), **(group or {})}
    lo, hi = how["lo"], how["hi"]
    v = rnd.scale(src, lo, hi)
    f2 = max(1, min(*v.shape[:2], math.ceil(max(v.shape[:2]) / int(acfg.get("figure_panel_max_px", 1024)))))       # a line stays a line
    v2 = block_mean(v, f2)
    arr = (np.clip(v2, 0, 1) * 255 + 0.5).astype(np.uint8)
    least = readable_label_px(arr.shape, room) if room else 0
    sb = sbar.settings(rc)
    if least > sb["min_label_px"]:
        rc = {**rc, "scale_bar": {**sb, "min_label_px": least}}
    arr, rec, why = sbar.bar_for(arr, px, py, binf * f2, rc)
    return arr, dict(how, display_bin_total=binf * f2, proj_bin=binf,
                     figure_bin=f2, scale_bar=rec, scale_bar_missing_reason=why, colours=PANEL_COLOURS)


def _no_bar_words(fig, ax, words):
    """The words in the lower left corner of an image panel, white with a dark line round the letters, so that they can be read
    on a bright image. A panel that is too narrow for them has them at its left side, one that is too flat below it, in black."""
    from matplotlib.patheffects import withStroke
    box = ax.get_window_extent().transformed(fig.dpi_scale_trans.inverted())                                     # in inches
    narrow, flat = box.width < 0.055 * len(words), box.height < 0.12
    ax.annotate(words, (0.0, 0.0), xycoords="axes fraction", xytext=(-3 if narrow else 1.5, -3 if flat else 1.5), textcoords="offset points",
                color="k" if narrow or flat else "w", fontsize=6, ha="right" if narrow else "left", va="top" if flat else "bottom",
                path_effects=[] if narrow or flat else [withStroke(linewidth=1.5, foreground="k")])


def _intensity_figure(row, st, c, chans, d, P, pbin, psrc, mip, cfg, acfg, versions, common_side, sat, sat_rule,
                      bg, bg_txt, thr, nmask, s_all, out_dir, base):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.cm import ScalarMappable
    from matplotlib.colors import Normalize
    import pandas as pd
    icfg, ch = acfg["intensity"], chans[c]
    Pc = P[c] if (P is not None and c < P.shape[0]) else None
    group = group_range(row, acfg, chans, c, st.st)
    range_txt = "" if not group else f"display range of group {group['display_group']}" if "lo" in group else "own display range, not that of its group"
    h = d["hist"]
    lo_e, hi_e, cnt, w = h.plot_bins(icfg["histogram_max_bins"], icfg["float_bins"])
    stem = os.path.join(out_dir, f"{base}__ch{c:02d}_intensity")
    label = f"ch{c:02d} {ch.get('name') or 'unnamed'}"
    dye = ch.get("dye") or ""
    with style():
        fig = plt.figure(figsize=(7.4, 3.2))
        gs = fig.add_gridspec(1, 4, width_ratios=[1, 0.045, 0.62, 1.3], wspace=0.05)
        a0, acb, a1 = fig.add_subplot(gs[0]), fig.add_subplot(gs[1]), fig.add_subplot(gs[3])
        place = a0.get_position().transformed(fig.transFigure).transformed(fig.dpi_scale_trans.inverted())       # in inches
        arr, disp = _display_panel(Pc, mip, pbin, ch, cfg, acfg, st.px_x, st.px_y, group, (place.width * FIGURE_DPI, place.height * FIGURE_DPI))
        # a panel without a scale bar has one value per pixel: without these words matplotlib draws it in its own colours, stretched
        # to the lowest and highest value of the panel (known issue 139)
        a0.imshow(arr, interpolation="nearest", cmap=PANEL_COLOURS, vmin=0, vmax=255)
        a0.set_xticks([]), a0.set_yticks([])
        for s in a0.spines.values():
            s.set_visible(False)
        proj_txt = "MIP over Z and T" if (icfg["projection"] == "z_and_t" and st.st > 1) else \
            ("MIP over Z" if st.sz > 1 else "single plane")
        if row.get("series_class") == "cs_projection" and st.sz == 1:
            proj_txt = "single plane (cellSens max-Z export)"
        a0.set_title(f"{label}\n{proj_txt}, linear greyscale" + (f"\n{range_txt[:44]}" if group else ""), loc="left")
        sm = ScalarMappable(norm=Normalize(disp["lo"], disp["hi"]), cmap="gray")
        cb = fig.colorbar(sm, cax=acb)
        cb.set_label("Display range (raw counts)")
        fig.canvas.draw()                          # colour bar = image height
        pos = a0.get_position()
        acb.set_position([pos.x1 + 0.012, pos.y0, 0.018, pos.height])
        cb.set_ticks([disp["lo"], disp["hi"]], labels=[f"{disp[k]:.10g}" for k in ("lo", "hi")])          # 10324, and not 4 with "+1.032e4" above
        if disp["scale_bar_missing_reason"]:
            _no_bar_words(fig, a0, "no scale bar" + ("" if st.px_x else ": uncalibrated"))
        width = (hi_e - lo_e + 1) if w != "float" else (hi_e - lo_e)
        dens = cnt / width                         # voxels per grey value
        ybot = dens[dens > 0].min() * 0.5 if (dens > 0).any() else 0.1
        a1.stairs(np.where(dens > 0, dens, ybot), np.append(lo_e, hi_e[-1] + (1 if w != "float" else 0)),
                  color="#000000", lw=0.7)       # neutral line: the alarm hue is reserved for saturation
        a1.set_yscale("log")
        a1.set_ylim(bottom=ybot)
        if w == "equal":
            a1.set_xscale("symlog", linthresh=10, linscale=0.4)
        a1.set_xlabel(f"Pixel value (raw counts, {st.dtype}; {bin_words(lo_e, hi_e, w)})")
        a1.set_ylabel("Voxels per grey value (all Z, T)")
        styles = {1: (0, (1, 1)), 50: "-", 99: (0, (4, 2)), 99.99: (0, (6, 1, 1, 1))}
        for p in icfg["percentiles"]:
            v = s_all["percentiles"].get(p)
            if v is not None:
                a1.axvline(v, color=NEUTRAL, lw=0.7, ls=styles.get(p, ":"), label=f"P{p:g} = {v:g}")
        if sat is not None:
            nsat = h.count_ge(sat)
            satf = nsat / h.n if h.n else 0
            a1.axvline(sat, color=ALARM, lw=0.9, ls="--",
                       label=f"saturation {sat:g}: {nsat} voxels ({satf * 100:.2g} %)")
        # below the axis: inside the panel, the curve and the lines went through the numbers (known issue 441)
        a1.legend(loc="upper center", bbox_to_anchor=(0.5, 0.0), borderaxespad=4.6, fontsize=6, handlelength=2.2, ncol=2)
        a1.set_title(f"Raw-count histogram\nn = {h.n:,} voxels".replace(",", " "), loc="left")
        a1.margins(x=0.02)
        desc = (f"{base} channel {c} ({ch.get('name')}; role {ch.get('role')}; dye '{dye}'). Left: {proj_txt}, "
                f"linear display {disp['lo']:g}-{disp['hi']:g} counts ({range_txt + ', ' if group else ''}"
                + (f"render percentiles {disp['percentiles']}" if disp["percentiles"] else "fixed grey values") + "), "
                f"block-averaged x{disp['figure_bin']} for display. Right: histogram of all {h.n} voxels. "
                f"Background {bg:g} ({bg_txt}); Otsu threshold {thr:g} on the MIP, {nmask} mask pixels.")
        files = save_figure(fig, stem, f"{base} {label} intensity", desc, versions)
        plt.close(fig)
    # CSV of every plotted value
    df = pd.DataFrame(dict(bin_lo=lo_e, bin_hi=hi_e, count=cnt,
                           voxels_per_grey_value=cnt / ((hi_e - lo_e + 1) if w != "float" else (hi_e - lo_e))))
    lines = [dict(bin_lo=None, bin_hi=None, count=None, marker=f"P{p:g}", value=s_all["percentiles"].get(p))
             for p in icfg["percentiles"]]
    if sat is not None:
        lines.append(dict(marker="saturation", value=sat))
    lines.append(dict(marker="display_lo", value=disp["lo"]))
    lines.append(dict(marker="display_hi", value=disp["hi"]))
    df = pd.concat([df.assign(marker="histogram", value=None), pd.DataFrame(lines)], ignore_index=True)
    csvp = write_csv(df, stem + ".csv")
    sb = disp["scale_bar"] or {}
    side = dict(common_side, figure=files, csv=csvp, kind="intensity", channel=c, channel_record=ch,
                projection_source=psrc, display=disp, saturation_value=sat, saturation_rule=sat_rule,
                background=bg, background_method=bg_txt, otsu_threshold=thr, otsu_mask_n_pixels=nmask,
                n_voxels=h.n, histogram_binning=w, percentile_method="inverted_cdf (exact)",
                display_percentile_method="linear" if disp["percentiles"] else "",      # render.display_range: between two values
                pixel_size_um={"x": st.px_x, "y": st.px_y, "z": st.px_z},
                nonlinear_adjustment="none")
    write_json(side, stem + ".json")
    note = "" if not disp["scale_bar_missing_reason"] else f"no scale bar: {disp['scale_bar_missing_reason']}"
    if otsu_flag(nmask, mip.size, acfg["intensity"]["otsu_min_mask_fraction"]):
        note = "; ".join(x for x in (note, f"QA: Otsu mask only {nmask} px (outlier-dominated)" if nmask else f"QA: {NO_MASK}") if x)
    return {"index": [dict(series=base, file=files[1], kind="intensity", channel=c,
                           scale_bar_um=sb.get("scale_bar_um", ""), notes=note or "image panel + histogram")],
            "bar_missing": bool(disp["scale_bar_missing_reason"])}


def _profile_figure(axis, row, st, chans, per_ch, out_dir, base, acfg, versions, common_side, stats_rows):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import pandas as pd
    icfg = acfg["intensity"]
    bgs = {r["channel"]: r["background"] for r in stats_rows if r["population"] == "mip"}
    # Known issue 394: a background estimated from the maximum over all times and planes lies above the offset of the camera, and a weak signal
    # minus such a value is wrong by as much as the signal. Only a stated value (method constant) gives a background-subtracted ratio.
    stated = {r["channel"] for r in stats_rows if r["population"] == "mip" and str(r["background_method"]).startswith("constant")}
    rows, notes = [], []
    if axis == "z":
        calib = st.px_z is not None and st.px_z > 0
        xlab = "z position (\u00b5m, from first plane)" if calib else "z plane index (uncalibrated: no PhysicalSizeZ)"
        if not calib:
            notes.append("no PhysicalSizeZ in OME: plotted against plane index")
    else:
        calib = all(r["time_s"] is not None for d in per_ch.values() for r in d.get("tprof", []))
        xlab = "Time (s, OME Plane DeltaT of the first plane of each time point)" if calib else "Time point index (uncalibrated)"
        steps = {r["from_increment"] for d in per_ch.values() for r in d.get("tprof", [])}
        if not calib:
            notes.append("no DeltaT/TimeIncrement in OME: plotted against time point index")
        elif steps == {True}:
            xlab = "Time (s, time point index x OME TimeIncrement)"
            notes.append("no DeltaT in OME: time = time point index x TimeIncrement")
        elif True in steps:
            xlab = "Time (s, OME Plane DeltaT, or time point index x TimeIncrement)"
            notes.append("DeltaT is missing at some time points: there time = time point index x TimeIncrement")
    with style():
        ncol = 2 if axis == "z" else 1
        fig, axs = plt.subplots(1, ncol, figsize=(3.4 * ncol + 0.4, 2.8), squeeze=False, gridspec_kw=dict(wspace=0.34))
        axs, drawn = axs[0], []
        for k, c in enumerate(sorted(per_ch)):
            d = per_ch[c]
            ch = chans[c]
            if "zprof" not in d:
                continue
            lab = f"ch{c:02d} {ch.get('name') or 'unnamed'}"
            look = line_look(chan_colour(ch, k), drawn)
            if axis == "z":
                pr = d["zprof"]
                x = [r["z_index"] * (st.px_z if calib else 1) for r in pr]
                axs[0].plot(x, [r["mean"] for r in pr], marker="o", ms=2, lw=1, **look, label=lab)
                axs[1].plot(x, [r["p_hi"] for r in pr], marker="o", ms=2, lw=1, **look, label=lab)
                for xi, r in zip(x, pr):
                    rows.append(dict(series=base, channel=c, name=ch.get("name"), z_index=r["z_index"],
                                     z_um=xi if calib else None, mean=r["mean"],
                                     **{f"p{icfg['z_profile_percentile']:g}": r["p_hi"]},
                                     background=bgs.get(c), n_pixels=r["n_pixels"]))
            else:
                pr = d["tprof"]
                x = [r["time_s"] if calib else r["t_index"] for r in pr]
                m = [r["mean"] for r in pr]
                b = bgs.get(c) or 0.0
                whole = not pr[0].get("planes_missing") and not pr[-1].get("planes_missing")
                ratio_raw = m[-1] / m[0] if m[0] and whole else None
                ratio_bg = (m[-1] - b) / (m[0] - b) if c in stated and (m[0] - b) > 0 and whole else None
                if not whole:
                    notes.append(f"ch{c:02d}: no bleaching ratio, because planes of the first or the last time point are not in the source file")
                elif c in stated and ratio_bg is None:
                    notes.append(f"ch{c:02d}: no background-subtracted bleaching ratio, because the first mean ({m[0]:.4g}) is not above the stated camera offset ({b:g})")
                if c not in stated:
                    notes.append(f"ch{c:02d}: no background-subtracted bleaching ratio, because the background is an estimate and not a stated camera offset "
                                 "(intensity.background: method constant)")
                axs[0].plot(x, m, marker="o", ms=2, lw=1, **look,
                            label=lab + ("" if ratio_raw is None else f": last/first = {ratio_raw:.3g} (raw, with the camera offset)" if ratio_bg is None else
                                         f": last/first = {ratio_raw:.3g} (raw), {ratio_bg:.3g} (bg-sub.)"))
                for xi, r in zip(x, pr):
                    rows.append(dict(series=base, channel=c, name=ch.get("name"), t_index=r["t_index"],
                                     time_s=r["time_s"], mean=r["mean"], background=b, n_pixels=r["n_pixels"],
                                     bleach_ratio_last_first_raw=ratio_raw,
                                     bleach_ratio_last_first_bg_subtracted=ratio_bg))
        if axis == "z":
            axs[0].set_ylabel("Mean pixel value per plane (raw counts)")
            axs[1].set_ylabel(f"{icfg['z_profile_percentile']:g}th percentile per plane (raw counts)")
            axs[0].set_title("Mean intensity through the stack (t = 0)")
            axs[1].set_title(f"{icfg['z_profile_percentile']:g}th percentile through the stack (t = 0)")
        else:
            axs[0].set_ylabel("Mean pixel value per time point (raw counts, all Z)")
            axs[0].set_title("Intensity over time (bleaching ratio = last / first)")
        for a in axs:
            a.set_xlabel(xlab)
            a.margins(0.04)
        axs[0].legend(loc="upper left", bbox_to_anchor=(0.0, 0.0), borderaxespad=4.6, fontsize=6, ncol=1 if axis == "t" else 1 + (len(axs[0].lines) > 4))   # not on the lines
        n_pix = st.sx * st.sy
        n_gone = n_pix * sum((r["n_pixels"] == 0 and math.isnan(r["mean"])) if axis == "z" else r.get("planes_missing", 0) for d in per_ch.values() for r in d.get(f"{axis}prof", ()))
        if n_gone:
            notes.append("planes that are not in the source file are left out")
        n_not = sum(n_pix * (1 if axis == "z" else st.sz) - r["n_pixels"] for r in rows) - n_gone       # NaN and infinite ones have no part in a mean
        if n_not:
            notes.append(f"{n_not} pixels of all planes and channels hold no finite number and are left out (column n_pixels of the table)")
        desc = (f"{base}: {'z' if axis == 'z' else 't'}-profile per channel, n = {n_pix} pixels per plane. "
                + " ".join(notes))
        stem = os.path.join(out_dir, f"{base}__{axis}_profile")
        files = save_figure(fig, stem, f"{base} {axis}-profile", desc, versions)
        plt.close(fig)
    csvp = write_csv(pd.DataFrame(rows), stem + ".csv")
    write_json(dict(common_side, figure=files, csv=csvp, kind=f"{axis}_profile", calibrated_axis=calib,
                    notes=notes, pixel_size_z_um=st.px_z, time_increment_s=st.time_increment_s,
                    percentile_method="inverted_cdf (exact)", n_pixels_per_plane=n_pix, **({"n_pixels_without_a_number": n_not} if n_not else {})),
               stem + ".json")
    return [dict(series=base, file=files[1], kind=f"{axis}_profile", channel="all", scale_bar_um="",
                 notes="line plot (no image panel)" + ("; " + "; ".join(notes) if notes else ""))]


PLANES_LEFT_OUT = "planes_not_in_the_file"        # column of <base>__intensity_stats.csv, only for an image with such planes


def planes_not_recorded(record: dict) -> tuple:
    """({(Z, C, T)} of the planes that the source file does not hold, or holds in part only, what to say of them). Bio-Formats gives zeros for what is missing, and up
    to 1.4.2 the statistics counted them as measured (known issues 613, 672 and 673). `convert` notes which planes they are (second_decode, verify.second_decode_ims). Where the
    record has their number only (1.4.2 or earlier), or the second decoder was off and `catalog` counted the planes of a .czi, they are the planes of zeros, when there are
    just as many; the number of a .czi is that of all images of the file, so it shows them only when the file has one image. Where neither shows which planes they are, nothing is
    left out, and the text says so. A channel of which no plane is there as a whole keeps the planes that are there in part. record: <base>.conversion.json."""
    from .czi_names import NEVER_RECORDED
    from .verify import planes_of_zeros, zero_planes
    facts, zct = (record.get("verification") or {}).get("second_decoder") or {}, record.get("plane_zct") or []
    def listed(key):
        v = facts.get(key)
        return v if isinstance(v, list) and all(isinstance(i, int) and 0 <= i < len(zct) for i in v) else None
    n, absent, part = int(facts.get("planes_not_recorded") or 0), listed("planes_not_recorded_list"), listed("planes_incomplete_list") or []
    if not facts.get("planes") and not n:                 # not compared: what the source file says of itself
        said = re.search(f"of the ([0-9,]+) planes that its channels, Z positions and time points make: {re.escape(NEVER_RECORDED)} ([0-9,]+)", str((record.get("source_check") or {}).get("warning")))
        of_all, lacking = (int(x.replace(",", "")) for x in said.groups()) if said else (0, 0)
        if of_all == len(zct):                            # the file has this image only
            n = lacking
        elif lacking and zero_planes(record):
            return frozenset(), (f"{lacking:,} planes of the images of this .czi are not in it, and {len(zero_planes(record)):,} of the {len(zct):,} planes of this image hold only zeros. "
                                 "The source was not compared with a second decoder, so which of them are missing is not known, and they count as measured")
    if n and absent is None:
        zeros = zero_planes(record)
        absent = zeros if len(zeros) == n else None
    if n and absent is None:
        return frozenset(), (f"{n:,} planes are not in the source file. Bio-Formats fills them with zeros, and the statistics, histograms and profiles count them as measured, because its "
                             "conversion did not note which ones they are (an earlier version, or second_decoder.enabled: false). Convert it again (--steps catalog,convert,render --force), then analyse")
    whole = {zct[i][1] for i in range(len(zct)) if i not in {*(absent or []), *part}}                  # the channels with a plane that is there as a whole
    kept = [i for i in part if zct[i][1] not in whole]
    part = [i for i in part if zct[i][1] in whole]
    gone, text = sorted(set(absent or []) | set(part)), []
    if kept:
        text.append(f"{len(kept):,} of the {len(zct):,} planes, of channel {', '.join(map(str, sorted({zct[i][1] for i in kept})))} (counted from 0), are only partly in the source file, and the "
                    "OME-TIFF has zeros for the rest (white in a colour picture). No plane of the channel is there as a whole, so they stay in the statistics, and these places count as measured")
    if gone:
        text.append(f"{len(gone):,} of the {len(zct):,} planes are not in the source file" + (f", {len(part):,} of them in part" if part else "")
                    + f", and the OME-TIFF has zeros there. They are left out of the statistics, histograms, profiles and bleaching ratios ({PLANES_LEFT_OUT} in intensity_stats.csv)")
    elif facts.get("planes_incomplete") and listed("planes_incomplete_list") is None:
        text.append(f"{int(facts['planes_incomplete']):,} planes are only partly in the source file, and the OME-TIFF has zeros for the rest, which count as measured, because an earlier "
                    "version converted the image. Convert it again (--steps catalog,convert,render --force), then analyse")
    elif not facts.get("planes") and planes_of_zeros(record):
        text.append(f"{planes_of_zeros(record)}. The source was not compared with a second decoder, so which of the two it is is not known, and they count as measured")
    return frozenset(tuple(int(v) for v in zct[i]) for i in gone), ". ".join(text)


NO_TILE = "pixels_in_no_tile_per_plane"          # column of <base>__intensity_stats.csv, only for a mosaic with such places


def pixels_of_no_tile(record: dict) -> int:
    """The pixels of a plane (the most of any plane) that no tile of a mosaic covers, as the second decoder of `convert` counted them; 0 when it
    found none or did not compare the image. record: <base>.conversion.json."""
    facts = (record.get("verification") or {}).get("second_decoder") or {}
    return int(facts.get("pixels_in_no_block") or 0)


def _rgb_pass(st: OmeStack, c: int, gone: frozenset = frozenset()) -> dict:
    """gone: the planes that are not in the source file (planes_not_recorded). When nothing is left, they are counted: a histogram needs a pixel."""
    hs = [Hist(st.dtype) for _ in range(st.spp)]
    if all((z, c, t) in gone for t in range(st.st) for z in range(st.sz)):
        gone = frozenset()
    for t in range(st.st):
        for z in range(st.sz):
            if (z, c, t) in gone:
                continue
            for a in st.parts(z, c, t):
                for s in range(st.spp):
                    hs[s].add(a[..., s] if a.ndim == 3 else a)
    return {"rgb_hists": hs}


def _rgb_figure(row, st, per_ch, out_dir, base, acfg, versions, common_side, sat, sat_rule):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import pandas as pd
    icfg = acfg["intensity"]
    idx, srows, bins = [], [], {}
    names = ["R", "G", "B"]
    cols = {"R": "#D55E00", "G": "#009E73", "B": "#0072B2"}
    for c, d in per_ch.items():
        hs = d.get("rgb_hists")
        if not hs:
            continue
        rows = []                                 # of this colour channel only: each has a figure and a table of its own
        stem = os.path.join(out_dir, f"{base}__rgb_histogram" + (f"_c{c}" if len(per_ch) > 1 else ""))
        bins = [h.plot_bins(icfg["histogram_max_bins"], icfg["float_bins"]) for h in hs]
        binning = {names[s] if s < 3 else f"S{s}": b[3] for s, b in enumerate(bins)}
        # the three samples can have bins of different widths, so what is drawn is divided by the width (up to 1.4.0 it was not, and
        # the bins of one sample had different widths too: the curve rose with the width of its bins)
        wide = "equal" in binning.values()
        with style():
            fig, ax = plt.subplots(figsize=(3.6, 2.6))
            for s, h in enumerate(hs):
                lo_e, hi_e, cnt, w = bins[s]
                nm_ = names[s] if s < 3 else f"S{s}"
                drawn = cnt / (hi_e - lo_e + 1) if wide else cnt
                ax.step((lo_e + hi_e) / 2, drawn, where="mid", color=cols.get(nm_, NEUTRAL), lw=0.9, label=nm_)
                for a_, b_, n_, y_ in zip(lo_e, hi_e, cnt, drawn):
                    rows.append(dict(sample=nm_, bin_lo=a_, bin_hi=b_, count=int(n_), drawn=y_, saturation_value=sat))
                s_ = h.stats(icfg["table_percentiles"])
                r = dict(series=base, channel=f"{c}:{nm_}", name=nm_, role="RGB", population="all_voxels",
                         n_pixels=s_["n"], min=s_["min"], max=s_["max"], mean=s_["mean"], median=s_["median"],
                         sd=s_["sd"], saturation_value=sat, saturation_rule=sat_rule, saturated_n=h.count_ge(sat),
                         saturated_fraction=None if sat is None else h.count_ge(sat) / s_["n"])
                for p, v in s_["percentiles"].items():
                    r[f"p{p:g}"] = v
                srows.append(r)
            if sat is not None:
                ax.axvline(sat, color=NEUTRAL, ls="--", lw=0.8, label=f"saturation {sat:g}")
            ax.set_yscale("log")
            ax.set_ylim(bottom=0.8 if not wide else 0.8 / max(b[1][0] - b[0][0] + 1 for b in bins))
            ax.set_xlabel(f"Pixel value (raw, {st.dtype} per colour sample{'; equal bins' if wide else ''})")
            ax.set_ylabel("Pixels per grey value" if wide else "Pixels per bin")
            ax.set_title(f"Colour-camera histograms, n = {hs[0].n} pixels per sample", loc="left")
            ax.legend(fontsize=6)
            files = save_figure(fig, stem, f"{base} RGB histograms",
                                f"{base}: histograms of the R, G and B samples (native values).", versions)
            plt.close(fig)
        csvp = write_csv(pd.DataFrame(rows), stem + ".csv")
        write_json(dict(common_side, figure=files, csv=csvp, kind="rgb_histogram", histogram_binning=binning), stem + ".json")
        idx.append(dict(series=base, file=files[1], kind="rgb_histogram", channel=c, scale_bar_um="",
                        notes="histograms only (owner rule for RGB brightfield); no image panel"))
    return {"index": idx, "stats": srows}
