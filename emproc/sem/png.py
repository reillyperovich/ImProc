# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.png -- deterministic PNG writing, display scaling and a 1-2-5 scale bar.

Purpose
    * write_png: greyscale PNG (8- or 16-bit) written by this module (zlib level 6, no text or
      time chunks), so the bytes depend only on the pixels. The render step then adds the ImProc
      provenance record as one iTXt chunk (improc.provenance.embed_png): with the run id and start time by
      default, the same in every run with --identical-bytes.
    * choose_bar: the scale-bar length L = s x 10^k (s from the series, default 1, 2, 5) that is the
      largest value not above max_fraction x the displayed field width; in_range tells whether it is
      also >= min_fraction (always true for the 1-2-5 series and fractions 0.10-0.25).
    * render_valid: the valid region (rows above the data bar) at its stored grey levels (an 8- or
      16-bit region keeps its values and bit depth: no display stretch), optional integer block-mean
      reduction so that the longer side is <= max_px (means rounded half up), and the scale bar drawn
      bottom right (bar and label at the dtype's maximum on a box at 0) with a built-in 5 x 7 bitmap
      font (no font files, identical on every machine). Where the microscope drew its own scale into the image
      there (databar.tick_bar) and the box would lie on it, the same box goes to the top right (since 1.4.1);
      facts["place"] says where it is. Only a region of another dtype (float, for
      example), which has no stored grey scale a PNG can hold, is mapped linearly to 8 bits between
      two recorded grey values (lo, hi); the facts say which mapping was used.
    The bar length in pixels is round(L / displayed pixel size); the length the drawn bar really
    represents and its relative rounding error are returned for scale_bars.csv.
Inputs
    numpy 2-D arrays, pixel size in nm, display limits (used only for a region that is not 8- or 16-bit)
Outputs
    PNG files; dict of scale-bar facts
Parameters
    max_px, scale_bar_fraction (min, max), series; ZLIB_LEVEL = 6
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import math
import struct
import zlib
from decimal import Decimal

import numpy as np

ZLIB_LEVEL = 6

_GLYPHS = {
    "0": [" ### ", "#   #", "#  ##", "# # #", "##  #", "#   #", " ### "],
    "1": ["  #  ", " ##  ", "  #  ", "  #  ", "  #  ", "  #  ", " ### "],
    "2": [" ### ", "#   #", "    #", "   # ", "  #  ", " #   ", "#####"],
    "3": ["#####", "   # ", "  #  ", "   # ", "    #", "#   #", " ### "],
    "4": ["   # ", "  ## ", " # # ", "#  # ", "#####", "   # ", "   # "],
    "5": ["#####", "#    ", "#### ", "    #", "    #", "#   #", " ### "],
    "6": ["  ## ", " #   ", "#    ", "#### ", "#   #", "#   #", " ### "],
    "7": ["#####", "    #", "   # ", "  #  ", " #   ", " #   ", " #   "],
    "8": [" ### ", "#   #", "#   #", " ### ", "#   #", "#   #", " ### "],
    "9": [" ### ", "#   #", "#   #", " ####", "    #", "   # ", " ##  "],
    ".": ["     ", "     ", "     ", "     ", "     ", " ##  ", " ##  "],
    " ": ["     "] * 7,
    "n": ["     ", "     ", "# ## ", "##  #", "#   #", "#   #", "#   #"],
    "m": ["     ", "     ", "## # ", "# # #", "# # #", "# # #", "# # #"],
    "\u00b5": ["     ", "#   #", "#   #", "#   #", "#  ##", "### #", "#    "],
}


def write_png(path, img: np.ndarray) -> None:
    """Write a 2-D uint8 or uint16 array as a greyscale PNG (deterministic bytes)."""
    if img.ndim != 2 or img.dtype not in (np.uint8, np.uint16):
        raise ValueError("write_png needs a 2-D uint8 or uint16 array")
    h, w = img.shape
    depth = 8 if img.dtype == np.uint8 else 16
    data = np.ascontiguousarray(img.astype(">u2") if depth == 16 else img)
    raw = b"".join(b"\x00" + data[r].tobytes() for r in range(h))

    def chunk(kind: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))

    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, 0, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, ZLIB_LEVEL)) + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(png)


def text_mask(text: str, scale: int) -> np.ndarray:
    """Boolean mask of `text` drawn with the 5 x 7 font, each font pixel scale x scale."""
    cells = []
    for ch in text:
        g = _GLYPHS.get(ch)
        if g is None:
            raise ValueError(f"no glyph for {ch!r}")
        cells.append(np.array([[c == "#" for c in row] for row in g], dtype=bool))
        cells.append(np.zeros((7, 1), dtype=bool))
    m = np.concatenate(cells[:-1], axis=1) if cells else np.zeros((7, 0), dtype=bool)
    return np.kron(m, np.ones((scale, scale), dtype=bool))


def choose_bar(field_width_nm: float, fractions=(0.10, 0.25), series=(1, 2, 5)) -> tuple[float, bool]:
    """(bar length in nm, in_range) for a displayed field width in nm (see module header)."""
    fmin, fmax = fractions
    limit = field_width_nm * fmax
    k = math.floor(math.log10(limit)) + 1
    best = None
    for kk in range(k, k - 4, -1):
        for s in sorted(series, reverse=True):
            v = float(Decimal(str(s)).scaleb(kk))
            if v <= limit * (1 + 1e-12):
                best = v if best is None else max(best, v)
        if best is not None:
            break
    return best, best >= field_width_nm * fmin * (1 - 1e-12)


def bar_label(length_nm: float) -> str:
    """'200 nm', '5 µm', '1 mm' (shortest exact decimal)."""
    for unit, f in (("mm", Decimal("1e6")), ("\u00b5m", Decimal("1e3")), ("nm", Decimal(1))):
        v = Decimal(repr(length_nm)) / f
        if v >= 1 or unit == "nm":
            t = format(v.normalize(), "f")
            return f"{t} {unit}"
    raise AssertionError


def block_reduce(a: np.ndarray, k: int) -> np.ndarray:
    """Mean over k x k blocks; the last partial row/column blocks average the pixels they have."""
    if k <= 1:
        return a.astype(np.float64)
    band = max(1, 512 // k) * k                             # whole blocks; for the memory only, each block is computed by itself (since 1.5)
    if a.shape[0] > band:
        return np.concatenate([block_reduce(a[r:r + band], k) for r in range(0, a.shape[0], band)])
    r = np.add.reduceat(a.astype(np.float64), np.arange(0, a.shape[0], k), axis=0)
    r = np.add.reduceat(r, np.arange(0, a.shape[1], k), axis=1)
    nr = np.diff(np.append(np.arange(0, a.shape[0], k), a.shape[0]))
    nc = np.diff(np.append(np.arange(0, a.shape[1], k), a.shape[1]))
    return r / np.outer(nr, nc)


def to_uint8(a: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """Linear map of [lo, hi] to 0..255 (round half up, clipped)."""
    span = hi - lo if hi > lo else 1.0
    return np.clip(np.floor((a.astype(np.float64) - lo) / span * 255.0 + 0.5), 0, 255).astype(np.uint8)


STORED_DTYPES = (np.uint8, np.uint16)
MAPPING_STORED = "stored grey levels"
MAPPING_LINEAR = "linear between display_low and display_high"


def to_stored(a: np.ndarray, dtype) -> np.ndarray:
    """Values of a (block means) back in an 8- or 16-bit dtype: round half up, clipped to its range."""
    mx = np.iinfo(dtype).max
    return np.clip(np.floor(a.astype(np.float64) + 0.5), 0, mx).astype(dtype)


def render_valid(region: np.ndarray, lo: float | None, hi: float | None, px_nm: float | None, max_px: int,
                 fractions=(0.10, 0.25), series=(1, 2, 5), legend: tuple[int, int] | None = None) -> tuple[np.ndarray, dict]:
    """Image of the valid region with a scale bar; returns (image, facts).

    legend: (first row, first column) of a legend that the microscope drew into the lower right of the region, in pixels of
    the region (databar.tick_bar), or None. The box of the scale bar is not drawn over it, unless the image is too low;
    facts["reason"] says so then.

    An 8- or 16-bit region keeps its stored grey levels and bit depth (lo and hi are not used); a region of
    any other dtype is mapped linearly to 8 bits between lo and hi. facts["mapping"] says which.
    """
    k = max(1, math.ceil(max(region.shape) / max_px))
    if region.dtype in STORED_DTYPES:
        img, mapping = region.copy() if k == 1 else to_stored(block_reduce(region, k), region.dtype), MAPPING_STORED
    else:
        if lo is None or hi is None:
            raise ValueError(f"a {region.dtype} region needs display limits lo and hi")
        img, mapping = to_uint8(block_reduce(region, k), lo, hi), MAPPING_LINEAR
    white = int(np.iinfo(img.dtype).max)
    h, w = img.shape
    facts = {"downsample": k, "mapping": mapping, "display_pixel_size_nm": None, "field_width_display_um": None,
             "bar_length_nm": None, "bar_label": "", "bar_px": None, "bar_fraction": None,
             "bar_drawn_length_nm": None, "bar_rel_error": None, "in_range": None, "drawn": False, "place": "", "reason": ""}
    if px_nm is None or px_nm <= 0:
        facts["reason"] = "no pixel size in the vendor metadata: no scale bar drawn"
        return img, facts
    dpx = px_nm * k
    width_nm = w * dpx
    L, in_range = choose_bar(width_nm, fractions, series)
    bar_px = int(round(L / dpx))
    # the field of the picture is the field of its source columns: the last reduced column may stand for fewer than k
    facts.update(display_pixel_size_nm=dpx, field_width_display_um=region.shape[1] * px_nm / 1000.0, bar_length_nm=L,
                 bar_label=bar_label(L), bar_px=bar_px, bar_fraction=L / width_nm,
                 bar_drawn_length_nm=bar_px * dpx, bar_rel_error=(bar_px * dpx - L) / L, in_range=in_range)
    s = max(1, int(round(min(h, w) / 400)))
    if w > 2 * h:                                      # a wide, low picture is shown at its width: a label for that, of 1/14 of the rows at most
        s = max(s, min(int(round(w / 640)), h // 200))
    label = text_mask(facts["bar_label"], s)
    thick = max(2, int(round(min(h, w) * 0.012)))      # up to 1.4.1 of h: on a very upright picture the bar was thicker than long
    pad, margin = 2 * s, max(4, int(round(0.02 * w)))
    box_w = max(bar_px, label.shape[1]) + 2 * pad
    box_h = label.shape[0] + thick + 3 * pad
    if bar_px < 1 or box_w + margin > w or box_h + margin > h:
        facts["reason"] = "scale bar does not fit in the image: not drawn"
        return img, facts
    y0, x0 = h - margin - box_h, w - margin - box_w
    facts["place"] = "bottom right"
    if legend is not None and y0 + box_h > legend[0] // k and x0 + box_w > legend[1] // k and margin + box_h <= legend[0] // k:
        y0, facts["place"] = margin, "top right"
    on_legend = legend is not None and y0 + box_h > legend[0] // k and x0 + box_w > legend[1] // k
    img[y0:y0 + box_h, x0:x0 + box_w] = 0
    ty, tx = y0 + pad, x0 + box_w - pad - label.shape[1]
    img[ty:ty + label.shape[0], tx:tx + label.shape[1]][label] = white
    by, bx = ty + label.shape[0] + pad, x0 + box_w - pad - bar_px
    img[by:by + thick, bx:bx + bar_px] = white
    facts["drawn"] = True
    if not in_range:
        facts["reason"] = "no series value inside scale_bar_fraction; the largest value below the maximum is used"
    if facts["place"] == "top right":
        facts["reason"] += (("; " if facts["reason"] else "")
                            + "drawn at the top right: the scale of the microscope is part of the image at the bottom right")
    if on_legend:
        facts["reason"] += (("; " if facts["reason"] else "")
                            + "drawn over the scale of the microscope: the image is too low for the bar at the top right")
    if abs(facts["bar_rel_error"]) > 0.01:
        facts["reason"] += (("; " if facts["reason"] else "")
                            + f"the bar is {bar_px} whole pixels: {abs(facts['bar_rel_error']) * 100:.1f} % "
                            f"{'longer' if facts['bar_rel_error'] > 0 else 'shorter'} than its label says")
    return img, facts
