# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""The pixel size that an Olympus FluoView recording (.oif, .oib) states for its images, for lmproc.verify.check_pixel_size.

The main text of the recording has a section for each axis ([Axis 0 Parameters Common] ...) with the positions of its first and its last pixel
or plane, and their number. The step is (EndPosition - StartPosition) / (MaxSize - 1). Bio-Formats uses these positions for Z only. For X and Y
it takes WidthConvertValue and HeightConvertValue of [Reference Image Parameter], which describe the reference image, for every image of the file.
  - The columns and rows of the recording are the first two letters of AxisOrder. In a line scan ("XTC") the rows are times, and in an XZ scan they
    are Z planes; Bio-Formats 8.0.0 gives both the height of a pixel of the reference image. A time has no size here, but the reason.
  - Series 1 holds the reference images (the picture in which the line was drawn), whose size is stated in [Reference Image Parameter] itself.
  - A computer with a decimal comma can write 0,207.0 for 0.207.
  - The file keeps three decimals and cuts the rest: at 60x, zoom 50 and 256 pixels it states 0.016 um for 0.0166 um (KNOWN_ISSUES 149). The
    source of a size below 0.1 um says by how much the true one can be larger.
The entries come with the global metadata of Bio-Formats, which passes the main text on as it is (ASCII; other characters can be lost).

"no_length": {axis: reason} names the axes (also in not_checked) that are no length in this image, or for which the file states none, although
Bio-Formats gives one: no size may be written for them.

Usage:   sizes = oif(path, infos, gmd)   infos: [src.series_info(s) ...], gmd: src.global_metadata() of a lmproc.bf.Source
Output:  a dict for each series: x_um, y_um, z_um (left out when the file states none), source, convention, not_checked and no_length
         {axis: reason}. It never raises.
Credit:  Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import math
import re

UM_PER_UNIT = {"um": 1.0, "\u00b5m": 1.0, "\u03bcm": 1.0, "nm": 1e-3, "mm": 1e3}
NO_LENGTH_UNITS = ("ms", "s", "deg", "ch", "pixel")               # an unknown unit can be a length whose sign was lost on the way
SOURCE = "FluoView main text, [Axis n Parameters Common]: StartPosition, EndPosition, MaxSize"
CONVENTION = "(EndPosition - StartPosition) / (MaxSize - 1): the positions of the first and the last pixel or plane"
REFERENCE_SOURCE = "FluoView main text, [Reference Image Parameter]: WidthConvertValue, HeightConvertValue"
REFERENCE_CONVENTION = "the size of one pixel of the reference image, as the entry stores it"


class NoLength(ValueError):
    """The axis is a time, a wavelength or a single plane, and Bio-Formats gives it a size in micrometres."""


def oif(path, infos, gmd) -> list:
    out = []
    for s, info in enumerate(infos or []):
        reference = s > 0                                          # FV1000Reader: series 0 is the recording, series 1 the reference images
        rec = {"source": REFERENCE_SOURCE, "convention": REFERENCE_CONVENTION} if reference else {"source": SOURCE, "convention": CONVENTION}
        rec.update(not_checked={}, no_length={})
        for ax in "xyz":
            try:
                rec[f"{ax}_um"] = (reference_size if reference else recording_size)(ax, info, gmd)
            except NoLength as e:
                rec["not_checked"][ax] = rec["no_length"][ax] = str(e)
            except ValueError as e:                                # the reasons of this file
                rec["not_checked"][ax] = str(e)
            except Exception as e:
                rec["not_checked"][ax] = f"the entries of the file could not be read: {type(e).__name__}: {e}"[:200]
        if 0 < rec.get("x_um", 1) < 0.1:
            rec["source"] += f"; it keeps three decimals only, so the true size can be up to {0.1 / rec['x_um']:.1f} % larger"
        out.append(rec)
    return out


def recording_size(ax: str, info: dict, gmd: dict) -> float:
    """Micrometres between two columns (x), rows (y) or planes (z) of the recording; ValueError with the reason when there is no such length."""
    order = entry(gmd, "Axis Parameter Common", "AxisOrder")
    if ax == "z":
        letter = "Z"
        if info["size_z"] < 2:
            raise NoLength("a single plane: the file states no distance between planes")
    else:
        letter = order["xy".index(ax)]
        if order[0] != "X":
            raise NoLength(f"this image has no axis X (its axes are {order}, a point scan for example)")
        if letter == "Z":
            raise NoLength("the rows of this image are Z planes (an XZ scan), and Bio-Formats gives them the height of a pixel of the reference image")
    axis = next((f"Axis {i} Parameters Common" for i in range(9) if gmd.get(f"[Axis {i} Parameters Common] AxisCode") == letter), None)
    if axis is None:
        raise ValueError(f"the file has no entries for the axis {letter}")
    unit, n = entry(gmd, axis, "UnitName"), int(entry(gmd, axis, "MaxSize"))
    start, end = number(entry(gmd, axis, "StartPosition")), number(entry(gmd, axis, "EndPosition"))
    if letter not in "XYZ" or unit.lower() in NO_LENGTH_UNITS:
        raise NoLength(f"no length: this is the axis {letter} in {unit}, {n} values from {start:g} to {end:g}")
    if unit not in UM_PER_UNIT:
        raise ValueError(f"the unit {unit!r} of the axis {letter} is not known here")
    if n != info[f"size_{ax}"]:
        raise ValueError(f"the file states {n} for the axis {letter}, and the image has {info[f'size_{ax}']}")
    if n < 2 or start == end:
        raise ValueError(f"the file states no length for the axis {letter}: from {start:g} to {end:g} {unit}, {n} pixel(s)")
    step = abs(end - start) / (n - 1)
    if letter == "Z":                                              # the step that was set; the scan can have stopped before its last plane
        interval = abs(number(gmd.get(f"[{axis}] Interval") or "0"))
        if interval and abs(step - interval) > 0.01 * interval:
            raise ValueError(f"the file states two Z steps: {step:g} {unit} by the positions, {interval:g} {unit} as Interval")
        return step * UM_PER_UNIT[unit]
    # Every file that was measured states the same size in both sections. Sizes that differ in the last decimal (FluoView keeps three), or by
    # one pixel in the whole length, are no reason to refuse an image; it is not known which one is right. A larger difference is an error.
    step, side = step * UM_PER_UNIT[unit], {"X": "Width", "Y": "Height"}[letter]
    other = number(gmd.get(f"[Reference Image Parameter] {side}ConvertValue") or "0")
    if gmd.get(f"[Reference Image Parameter] {side}Unit") == "um" and 1e-9 * step < abs(step - other) < min(0.001 + step / n, 0.02 * step):
        raise ValueError(f"the file states two sizes that are almost equal: {step:g} um by the positions, {other:g} um as {side}ConvertValue")
    return step


def reference_size(ax: str, info: dict, gmd: dict) -> float:
    """The same for the reference images."""
    if ax == "z":
        raise NoLength("a single plane: the file states no distance between planes")
    side, section = {"x": "Width", "y": "Height"}[ax], "Reference Image Parameter"
    unit, n = entry(gmd, section, side + "Unit"), int(entry(gmd, section, "Image" + side))
    if unit not in UM_PER_UNIT:
        raise (NoLength if unit.lower() in NO_LENGTH_UNITS else ValueError)(f"the unit of the size is {unit!r}, which is not known here as a length")
    if n != info[f"size_{ax}"]:
        raise ValueError(f"the file states {n} pixels for the {side.lower()} of the reference image, and the image has {info[f'size_{ax}']}")
    size = number(entry(gmd, section, side + "ConvertValue"))
    if size <= 0:
        raise ValueError(f"the file states no size: {side}ConvertValue is {size:g}")
    return size * UM_PER_UNIT[unit]


def entry(gmd: dict, section: str, key: str) -> str:
    value = str(gmd.get(f"[{section}] {key}") or "").strip().strip('"')
    if not value:
        raise ValueError(f"the file has no entry [{section}] {key}")
    return value


def number(text: str) -> float:
    """0.207; also 0,207 and 0,207.0, which a computer with a decimal comma writes."""
    if re.fullmatch(r"[-+]?\d+,\d+(\.0)?", text):
        text = text.removesuffix(".0").replace(",", ".")
    value = float(text) if re.fullmatch(r"[-+]?[\d.]+([eE][-+]?\d+)?", text) else math.nan
    if not math.isfinite(value):
        raise ValueError(f"the file has {text!r} in the place of a number")
    return value
