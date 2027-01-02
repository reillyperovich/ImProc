# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.scalebar - calibrated scale bars burned into every PNG (every PNG gets a
bar, or is listed with the reason it has none).

RULES (all parameters in config `render.scale_bar`)
    calibration  um_per_px(PNG) = OME Pixels.PhysicalSizeX (micrometres, the
                 value written into the OME-TIFF) x the PNG block-averaging
                 factor `bin` (lmproc.convert.Projector). X is used because the
                 bar is horizontal; when X and Y differ by more than
                 `anisotropy_tolerance` (relative) the PNG is still barred with
                 X and the anisotropy is recorded (scale_bars.csv, PNG text).
                 When they differ by more than 1 % (ALONG_X_ONLY), the label
                 reads '5 um (X)' where that fits, and run.log has the name.
    no bar       when the pixel size is absent, not finite, <= 0 or outside
                 `plausible_um_per_px` (e.g. LAS X plot images stored with
                 10000 um 'pixels'), NO bar is drawn and the PNG is listed in
                 scale_bar_missing.csv with the reason. A calibration is never
                 assumed or guessed.
    length       a 'nice' value m x 10^n um (m in `allowed_mantissas`, default
                 1, 2, 5) closest (absolute difference) to `target_fraction` x
                 the image width in um; candidates longer than `max_fraction`
                 of the width or shorter than `min_px` pixels are excluded.
    geometry     bar thickness = max(min_thickness_px, round(thickness_fraction
                 x image height)); margin = max(min_margin_px, round(
                 margin_fraction x image width)); placed bottom-right (or
                 bottom-left, `position`). On an image so flat that bar and
                 label do not fit above this margin, the margin to the lower
                 edge is smaller; on one so tall that the label is wider than
                 the image, thickness and label are those of a square image of
                 its width.
    in the image bar, frame and label lie wholly inside the image, and the
                 pixels of the bar are counted after it is drawn. Where they
                 do not fit (about 20 px high or 40 px wide), or the count is
                 not the intended one, NO bar is drawn and the PNG is listed
                 in scale_bar_missing.csv with the reason (KNOWN_ISSUES 129).
    style        white bar (255,255,255) with a dark outline (`outline_rgb`,
                 width = max(1, round(outline_fraction x thickness))), readable
                 on dark fluorescence and on bright transmitted light. Optional
                 text label 'N um' (with the micro sign) above the bar, white
                 with a dark stroke; font = `font_path` if given and it has
                 the micro sign and the digits, else DejaVu Sans (shipped with matplotlib),
                 else Pillow's bundled font; if no font has the micro sign the
                 label reads 'um' (never a missing-glyph box). The font used is
                 recorded per PNG (scale_bars.csv label_font).
    record       every barred PNG stores ScaleBar_um, ScaleBar_px,
                 ScaleBar_um_per_px, ScaleBar_calibration in its text chunks;
                 lmproc.render writes the same to scale_bars.csv.

The bar is drawn on the 8-bit display copy only. OME-TIFFs are never touched.
"""
from __future__ import annotations

import itertools
import math
import os

import numpy as np

# Defaults are documented in config/pipeline.yaml; they are used only for keys
# missing from an older config so that old configs keep working.
DEFAULTS = {
    "enabled": True,
    "target_fraction": 0.15,
    "allowed_mantissas": [1, 2, 5],
    "max_fraction": 0.30,
    "min_px": 8,
    "thickness_fraction": 0.012,
    "min_thickness_px": 3,
    "margin_fraction": 0.03,
    "min_margin_px": 4,
    "outline_fraction": 0.25,
    "outline_rgb": [20, 20, 20],
    "bar_rgb": [255, 255, 255],
    "position": "bottom-right",
    "label": True,
    "label_height_fraction": 0.035,
    "min_label_px": 10,
    "font_path": None,
    "anisotropy_tolerance": 0.001,
    "plausible_um_per_px": [0.001, 1000.0],
}


def settings(cfg_render: dict) -> dict:
    """Merge render.scale_bar from the config over the documented defaults; a key without a value has its default."""
    return {**DEFAULTS, **{k: v for k, v in ((cfg_render or {}).get("scale_bar") or {}).items() if v is not None}}


def calibration(px_x, px_y, bin_factor: int, sb: dict) -> tuple:
    """
    (um_per_px, record, missing_reason) for a PNG made from a projection
    binned by `bin_factor`. `missing_reason` is '' when a bar can be drawn.
    """
    def _num(v):
        try:
            v = float(v)
        except (TypeError, ValueError):
            return None
        return v if math.isfinite(v) else None
    x, y = _num(px_x), _num(px_y)
    rec = {"physical_size_x_um": x, "physical_size_y_um": y, "bin": int(bin_factor)}
    if x is None:
        return None, rec, "no physical pixel size X in the OME metadata (uncalibrated)"
    if x <= 0:
        return None, rec, f"physical pixel size X = {x} um is not positive"
    lo, hi = sb["plausible_um_per_px"]
    if not (lo <= x <= hi):
        return None, rec, f"physical pixel size X = {x} um outside plausible range {lo}..{hi} um"
    rec["anisotropic"] = bool(y is not None and y > 0 and abs(x - y) / x > sb["anisotropy_tolerance"])
    rec["axis_used"] = "X"
    return x * int(bin_factor), rec, ""


ALONG_X_ONLY = 0.01       # up to here a bar is as right along Y as the rounding to whole pixels makes it along X


def holds_along_x_only(rec: dict) -> bool:
    """True when X and Y of a record of `calibration` differ so much that the bar must not be used for heights."""
    x, y = rec.get("physical_size_x_um"), rec.get("physical_size_y_um")
    return bool(rec.get("anisotropic") and x and y and abs(y / x - 1) > ALONG_X_ONLY)


def nice_length_um(width_px: int, um_per_px: float, sb: dict):
    """Nice bar length (um) closest to target_fraction of the image width."""
    width_um = width_px * um_per_px
    target = sb["target_fraction"] * width_um
    cands = []
    n0 = math.floor(math.log10(target)) if target > 0 else 0
    for n in range(n0 - 2, n0 + 3):
        for m in sb["allowed_mantissas"]:
            L = float(m) * 10.0 ** n
            px = L / um_per_px
            if px > sb["max_fraction"] * width_px or px < sb["min_px"]:
                continue
            cands.append((abs(L - target), L))
    if not cands:
        return None
    return min(cands)[1]


def format_um(L: float) -> str:
    """'50 µm', '0.5 µm', '2 mm' is NOT used: always micrometres, as recorded."""
    s = f"{L:.10f}".rstrip("0").rstrip(".")       # every digit: 2.5 um is not "2 µm" (KNOWN_ISSUES 130)
    return f"{s} \u00b5m"


def geometry(h: int, w: int, length_px: float, sb: dict, side: int | None = None) -> dict:
    """Place and thickness of the bar in an image of h x w pixels; side: the height that its thickness is taken from (h)."""
    t = max(int(sb["min_thickness_px"]), int(round(sb["thickness_fraction"] * (side or h))))
    m = max(int(sb["min_margin_px"]), int(round(sb["margin_fraction"] * w)))
    o = max(1, int(round(sb["outline_fraction"] * t)))
    L = int(round(length_px))
    y1 = h - m                     # bottom edge (exclusive) of the white bar
    y0 = y1 - t
    if sb["position"] == "bottom-left":
        x0 = m
    else:
        x0 = w - m - L
    return dict(x0=x0, x1=x0 + L, y0=y0, y1=y1, thickness=t, margin=m, outline=o, length_px_drawn=L)


def has_glyph(font, ch: str) -> bool:
    """True when `font` draws `ch` itself (not the 'missing glyph' box).
    A missing glyph renders exactly like a private-use code point."""
    a, b = font.getmask(ch), font.getmask("\U0010FFFD")
    return not (a.size == b.size and bytes(a) == bytes(b))


def _font_candidates(sb: dict) -> list:
    """Font files to try, in order: config font_path, then DejaVu Sans shipped
    with matplotlib (has the micro sign), then Pillow's bundled default."""
    out = []
    if sb.get("font_path"):
        out.append(sb["font_path"])
    try:
        import matplotlib
        out.append(os.path.join(os.path.dirname(matplotlib.__file__), "mpl-data", "fonts", "ttf", "DejaVuSans.ttf"))
    except ImportError:
        pass
    return out


def label_font(sb: dict, size: int):
    """(font, name, micro_ok). The first candidate that has the micro sign
    and the digits wins; if none has it the label is written 'um' (recorded), never a box."""
    from PIL import ImageFont
    for path in _font_candidates(sb):
        if path and os.path.isfile(path):
            f = ImageFont.truetype(path, size)
            if all(has_glyph(f, ch) for ch in "\u00b5m.0123456789"):        # a font of symbols: boxes in place of the number
                return f, os.path.basename(path), True
    f = ImageFont.load_default(size=size)
    return f, "Pillow default", has_glyph(f, "\u00b5")


def bar_pixels(a: np.ndarray, g: dict, sb: dict) -> int:
    """Length in pixels of the bar that is really in the picture: the pixels of its colour in a row, counted from the
    middle of the bar to both sides, in the row of its upper and in that of its lower edge (the shorter one counts). A bar
    that is cut by the edge of the picture, or that has the colour of its frame, gives another number than it should."""
    h, w = a.shape[:2]
    lengths = []
    for y in (g["y0"], g["y1"] - 1):
        x = (g["x0"] + g["x1"]) // 2
        if not (0 <= y < h and 0 <= x < w):
            return 0
        other = np.flatnonzero(~(a[y] == np.array(sb["bar_rgb"], a.dtype)).all(-1))     # pixels of another colour
        i = int(np.searchsorted(other, x))
        lengths.append((int(other[i]) if i < len(other) else w) - (int(other[i - 1]) + 1 if i else 0))
    return max(0, min(lengths))


def ink_box(txt: str, f, line: int, bb: tuple) -> tuple:
    """(left, top, right, bottom) of the pixels that a text at (0, 0) with a line of `line` pixels round it really covers;
    bb: what Pillow says (textbbox), which can be some pixels larger."""
    from PIL import Image, ImageDraw
    x, y = 4 - math.floor(bb[0]), 4 - math.floor(bb[1])
    im = Image.new("L", (math.ceil(bb[2]) + x + 4, math.ceil(bb[3]) + y + 4))
    ImageDraw.Draw(im).text((x, y), txt, font=f, fill=255, stroke_width=line, stroke_fill=255)
    b = im.getbbox() or (x, y, x, y)
    return b[0] - x, b[1] - y, b[2] - x, b[3] - y


def burn(arr: np.ndarray, length_um: float, um_per_px: float, sb: dict, x_only: bool = False) -> tuple:
    """
    Return (new uint8 array, geometry record). `arr` is HxW (grey) or HxWx3.
    The bar's white run is exactly round(length_um / um_per_px) pixels long.
    x_only: the pixels are not square; the label says that the bar holds along
    X only, or is as always where the longer label does not fit.
    The record has the key "problem", and the array is `arr`, when bar, frame
    and label cannot lie wholly inside the picture, or the pixels of the
    drawn bar are not as many as they should be.
    """
    from PIL import Image, ImageDraw
    a = arr if arr.ndim == 3 else np.repeat(arr[..., None], 3, axis=2)
    h, w = a.shape[:2]
    im = Image.fromarray(np.ascontiguousarray(a))
    dr = ImageDraw.Draw(im)
    dark, white = tuple(sb["outline_rgb"]), tuple(sb["bar_rgb"])
    f, bb, ink, above = None, (0, 0, 0, 0), (0, 0, 0, 0), 0   # above: rows needed over the bar for its label
    # a tall, narrow image: bar and label as in a square of its width
    for more, side in itertools.product((" (X)", "") if x_only else ("",), dict.fromkeys((h, min(h, w)))):
        g = geometry(h, w, length_um / um_per_px, sb, side)
        o, g["label"] = g["outline"], ""
        if sb.get("label", True):
            size = max(int(sb["min_label_px"]), int(round(sb["label_height_fraction"] * side)))
            f, fname, micro_ok = label_font(sb, size)
            txt = (format_um(length_um) if micro_ok else format_um(length_um).replace("\u00b5m", "um")) + more
            bb = dr.textbbox((0, 0), txt, font=f, stroke_width=o)
            ink = ink_box(txt, f, o, bb)
            above = o + 2 + math.ceil(bb[3] - ink[1])
            g.update(label=txt, label_px=size, label_font=fname)
        # a flat image: down towards the lower edge, as far as the label needs it and the frame of the bar allows
        low = min(max(0, above - g["y0"]), max(0, h - o - g["y1"]))
        g.update(y0=g["y0"] + low, y1=g["y1"] + low)
        if g["y0"] >= above and g["x0"] >= 0 and g["x1"] <= w and ink[2] - ink[0] <= w:
            break
    else:
        return arr, {**g, "problem": f"the image of {w} x {h} pixels is too small for a bar of {g['length_px_drawn']} pixels"
                                     + (f" with the label '{g['label']}'" if g["label"] else "")}
    # outline first (a dark rectangle o px larger on every side), then the bar
    dr.rectangle([g["x0"] - o, g["y0"] - o, g["x1"] - 1 + o, g["y1"] - 1 + o], fill=dark)
    dr.rectangle([g["x0"], g["y0"], g["x1"] - 1, g["y1"] - 1], fill=white)
    counted = bar_pixels(np.asarray(im), g, sb)
    if counted != g["length_px_drawn"]:
        return arr, {**g, "problem": f"the drawn bar is {counted} pixels long and should be {g['length_px_drawn']}"}
    if g["label"]:
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        cx = (g["x0"] + g["x1"]) / 2
        tx = int(round(cx - tw / 2 - bb[0]))
        tx = min(max(tx, 0), w - tw)              # keep the label inside the image: its place, then its ink
        tx = min(max(tx, -ink[0]), w - ink[2])
        ty = int(g["y0"] - o - 2 - th - bb[1])
        dr.text((tx, ty), g["label"], font=f, fill=white, stroke_width=o, stroke_fill=dark)
    # a grey input comes back as RGB (the bar/label are drawn in RGB space)
    return np.asarray(im), g


def bar_for(arr: np.ndarray, px_x, px_y, bin_factor: int, cfg_render: dict) -> tuple:
    """
    Decide and draw. Returns (array, record dict, missing_reason).
    `record` holds everything written to scale_bars.csv / PNG text.
    """
    sb = settings(cfg_render)
    if not sb["enabled"]:
        return arr, {}, "scale bars disabled in config (render.scale_bar.enabled = false)"
    upp, rec, why = calibration(px_x, px_y, bin_factor, sb)
    if why:
        return arr, rec, why
    w = arr.shape[1]
    L = nice_length_um(w, upp, sb)
    if L is None:
        return arr, rec, f"no allowed bar length fits (width {w} px x {upp:.6g} um/px)"
    out, g = burn(arr, L, upp, sb, holds_along_x_only(rec))
    if "problem" in g:
        return arr, rec, g["problem"]
    rec.update(scale_bar_um=L, scale_bar_px=L / upp, scale_bar_px_drawn=g["length_px_drawn"],
               um_per_px_png=upp, bar_thickness_px=g["thickness"], bar_margin_px=g["margin"],
               label=g["label"], label_font=g.get("label_font", ""), position=sb["position"],
               target_fraction=sb["target_fraction"])
    return out, rec, ""
