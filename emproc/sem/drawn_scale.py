# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.drawn_scale -- the length of the scale that the microscope drew into the picture, as one more check of the pixel size.

Purpose
    The pixel size and the magnification or field width are words of the text file or the header. The scale in the picture is made of pixels, so it alone changes with
    a picture that was enlarged, made smaller, or replaced by another one under the same name. The microscope makes it a round length: 1, 2, 3, 4
    or 5 times a power of ten. So its number of pixels times the pixel size has to be near one of these.
      * strokes: eleven upright white strokes at equal distances at the lower right (databar.eleven_strokes); from the first to the last.
      * block: the black bar at the upper edge of a light information bar (TM3000); its number of columns.
      * line: a level line with an upright stroke at each end in the information bar of SmartSEM (Zeiss, known issue 380); from the middle of
        the one stroke to the middle of the other. Only when there is exactly one such shape.
    THE CHECK CAN ONLY CONTRADICT. A size that is wrong by a factor between two round lengths (2, 2.5, 5, 10 and others) passes it, and the words
    beside the scale are not read. So an agreement never makes a size "confirmed": it is told as what it is, and catalog keeps calibration_check.
    Measured on 227 public Hitachi pictures (since 1.5): it was found in 219, of eight models; 218 lie within 0.55 % of a round length. One is
    2.2 % off, and its label, read by eye (1.00 mm), says that the pixel size in its text file is wrong by just this. The S-3600N draws small
    squares, whose distances it rounds so much that they are not used (8 pictures).
    Measured on 194 public Zeiss pictures with an information bar: the line was found in 193, and all 193 lie within 0.5 pixels (for each
    1,024 columns of the picture) of a round length.
Inputs
    the frame and the result of databar.detect
Outputs
    measure(frame, bar, vendor) -> (pixels, kind, pixels that it may be off), or None when no such scale is found
    check(pixels, pixel_size_nm, allowed) -> (length in um, nearest round length in um, relative difference, agrees)
    text(...) -> one sentence for the tables
Parameters
    ROUND, TOLERANCE, TOLERANCE_PX, BLOCK_*, LINE_* below
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import collections
import math

import numpy as np

from emproc.sem import databar

ROUND = (1, 2, 3, 4, 5)             # the lengths seen in 624 public pictures, times a power of ten
TOLERANCE = 0.01                    # relative; at least
TOLERANCE_PX = 4                    # the ends of the drawn scale are a few pixels off (0 to 3 seen)
BLOCK_DARK = 0.25                   # black: in the lowest quarter of the grey range
BLOCK_SPAN = (0.10, 0.95)           # columns of the block, of the columns of the picture
BLOCK_ROWS = 4                      # the same block in at least so many rows ...
BLOCK_ABOVE = 3                     # ... from so many rows above the first row of the information bar
BLOCK_END = 0.95                    # it ends right of this part of the columns

LINE_PX = 1.5                       # what the line may be off, for each 1,024 columns (at least once): three times the most seen
LINE_SPAN = (0.02, 0.50)            # its length, of the columns
LINE_INK = 0.25                     # another grey than the background: by a quarter of the grey range
LINE_THICK = 200                    # line and strokes are at most columns / LINE_THICK thick (at least 4)
LINE_HIGH = 0.90                    # the strokes are at most this part of the length high: else it can be a letter


def _line(frame: np.ndarray, bar: dict) -> int | None:
    """Pixels between the strokes at the two ends of the scale of SmartSEM in the information bar, or None unless there is exactly one."""
    if not bar.get("present") or bar.get("first_row") is None:
        return None
    last = bar.get("band_last_row")                      # SmartSEM can leave rows of the picture below the bar: they are not looked at (known issue 420)
    region = frame[bar["first_row"]:None if last is None else last + 1].astype(np.float64)
    values, counts = np.unique(region, return_counts=True)
    if len(values) < 2:
        return None
    ink = np.abs(region - values[counts.argmax()]) > LINE_INK * (values[-1] - values[0])
    rows, cols = ink.shape
    odd, thick = 1 + cols // 1000, max(4, cols // LINE_THICK)           # rounded ends of the strokes, in pixels

    def reach(row, col):
        """First and last row of the upright stroke through this pixel."""
        gaps = np.flatnonzero(~ink[:, col])
        k = np.searchsorted(gaps, row)
        return (gaps[k - 1] + 1 if k else 0), (gaps[k] - 1 if k < len(gaps) else rows - 1)
    found = []                                           # (first column, end, distance of the strokes in each row)
    for row in range(rows):
        edges = np.flatnonzero(np.diff(np.concatenate([[0], ink[row].astype(np.int8), [0]])))
        for x0, x1 in zip(edges[::2], edges[1::2]):
            length = x1 - x0
            if not LINE_SPAN[0] * cols <= length <= LINE_SPAN[1] * cols:
                continue
            (top, end), (top2, end2) = reach(row, x0), reach(row, x1 - 1)
            if (abs(top - top2) > odd or abs(end - end2) > odd or min(row - top, end - row) < 3 + odd
                    or end - top + 1 > LINE_HIGH * length):
                continue
            box = ink[max(top, top2) + odd:min(end, end2) + 1 - odd, x0:x1]
            upright = box.all(axis=0)
            left, right = int(np.argmin(upright)), int(np.argmin(upright[::-1]))
            between = box[:, left:length - right]
            level = between.any(axis=1)
            # A picture that was enlarged has strokes of slightly unequal width and a soft line: it is the one to find.
            if (0 < min(left, right) and max(left, right) <= thick + odd and abs(left - right) <= odd and between.all(axis=1).any()
                    and level.sum() <= thick + odd):
                same = next((f for f in found if abs(f[0] - x0) <= 2 * odd and abs(f[1] - x1) <= 2 * odd), None)
                if same is None:
                    found.append((x0, x1, [length - (left + right) / 2]))
                else:
                    same[2].append(length - (left + right) / 2)
    return round(float(np.median(found[0][2]))) if len(found) == 1 else None


def _block(frame: np.ndarray, bar: dict) -> int | None:
    """Columns of the black block at the upper edge of a light information bar, or None."""
    lo, hi, w = float(frame.min()), float(frame.max()), frame.shape[1]
    if hi <= lo or not bar.get("present") or bar.get("band_value") is None or bar["band_value"] < lo + 0.75 * (hi - lo):
        return None
    band = frame[max(0, bar["first_row"] - BLOCK_ABOVE):]
    seen = collections.Counter()
    for row in band[:max(2 * BLOCK_ROWS, len(band) // 3)] <= lo + BLOCK_DARK * (hi - lo):
        edges = np.flatnonzero(np.diff(np.concatenate([[0], row.astype(np.int8), [0]])))
        first, wide = edges[::2], edges[1::2] - edges[::2]
        if len(wide):
            k = int(wide.argmax())
            if BLOCK_SPAN[0] * w <= wide[k] <= BLOCK_SPAN[1] * w and first[k] + wide[k] >= BLOCK_END * w:
                seen[int(first[k]), int(wide[k])] += 1
    if not seen:
        return None
    (_first, wide), rows = seen.most_common(1)[0]
    return wide if rows >= BLOCK_ROWS else None


def measure(frame: np.ndarray, bar: dict, vendor: str = "hitachi") -> tuple[int, str, float] | None:
    """(pixels, "strokes", "block" or "line", pixels that it may be off) of the drawn scale, or None."""
    if vendor == "zeiss":
        line = _line(frame, bar)
        return None if line is None else (line, "line", LINE_PX * max(1.0, frame.shape[1] / 1024))
    strokes = databar.eleven_strokes(frame)
    if strokes is not None:
        return strokes[2], "strokes", max(TOLERANCE_PX, TOLERANCE * strokes[2])
    block = _block(frame, bar)
    return None if block is None else (block, "block", max(TOLERANCE_PX, TOLERANCE * block))


def check(pixels: int, pixel_size_nm: float, allowed: float | None = None) -> tuple[float, float, float, bool]:
    """(length, nearest round length, relative difference, agrees), lengths in um. allowed: pixels that the length may be off."""
    length = pixels * pixel_size_nm / 1000.0
    power = 10.0 ** math.floor(math.log10(length))
    near = min((m * power * p for m in ROUND for p in (1, 10)), key=lambda r: abs(length - r) / r)
    off = abs(length - near) / near
    allowed = max(TOLERANCE_PX, TOLERANCE * pixels) if allowed is None else allowed
    return length, near, off, off <= allowed / pixels


KINDS = {"strokes": "eleven strokes", "block": "black bar", "line": "line in the information bar"}


def text(pixels: int, kind: str, pixel_size_nm: float, allowed: float | None = None) -> str:
    """What the scale in the picture says about the size."""
    length, near, off, agrees = check(pixels, pixel_size_nm, allowed)
    what = f"the scale that the microscope drew into the picture ({KINDS[kind]}, {pixels} px) is " \
           f"{length:.4g} um long with {pixel_size_nm:g} nm per pixel"
    return what + (f", near the round length {near:g} um" if agrees else
                   f". It should be a round length; the nearest is {near:g} um, {off:.1%} off")
