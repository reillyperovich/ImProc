# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.drawn_scale -- the length of the scale that a Hitachi microscope drew into the picture, as one more check of the pixel size.

Purpose
    The pixel size and the magnification are both words of the text file. The scale in the picture is made of pixels, so it alone changes with
    a picture that was enlarged, made smaller, or replaced by another one under the same name. The microscope makes it a round length: 1, 2, 3, 4
    or 5 times a power of ten. So its number of pixels times the pixel size has to be near one of these.
      * strokes: eleven upright white strokes at equal distances at the lower right (databar.eleven_strokes); from the first to the last.
      * block: the black bar at the upper edge of a light information bar (TM3000); its number of columns.
    THE CHECK CAN ONLY CONTRADICT. A size that is wrong by a factor between two round lengths (2, 2.5, 5, 10 and others) passes it, and the words
    beside the scale are not read. So an agreement never makes a size "confirmed": it is told as what it is, and catalog keeps calibration_check.
    Measured on 227 public Hitachi pictures (since 1.5): it was found in 219, of eight models; 218 lie within 0.55 % of a round length. One is
    2.2 % off, and its label, read by eye (1.00 mm), says that the pixel size in its text file is wrong by just this. The S-3600N draws small
    squares, whose distances it rounds so much that they are not used (8 pictures).
Inputs
    the frame and the result of databar.detect
Outputs
    measure(frame, bar) -> (pixels, kind), or None when no such scale is found
    check(pixels, pixel_size_nm) -> (length in um, nearest round length in um, relative difference, agrees)
    text(...) -> one sentence for the tables
Parameters
    ROUND, TOLERANCE, TOLERANCE_PX, BLOCK_* below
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


def measure(frame: np.ndarray, bar: dict) -> tuple[int, str] | None:
    """(pixels, "strokes" or "block") of the drawn scale, or None."""
    strokes = databar.eleven_strokes(frame)
    if strokes is not None:
        return strokes[2], "strokes"
    block = _block(frame, bar)
    return None if block is None else (block, "block")


def check(pixels: int, pixel_size_nm: float) -> tuple[float, float, float, bool]:
    """(length, nearest round length, relative difference, agrees), lengths in um."""
    length = pixels * pixel_size_nm / 1000.0
    power = 10.0 ** math.floor(math.log10(length))
    near = min((m * power * p for m in ROUND for p in (1, 10)), key=lambda r: abs(length - r) / r)
    off = abs(length - near) / near
    return length, near, off, off <= max(TOLERANCE, TOLERANCE_PX / pixels)


def text(pixels: int, kind: str, pixel_size_nm: float) -> str:
    """What the scale in the picture says about the size."""
    length, near, off, agrees = check(pixels, pixel_size_nm)
    what = f"the scale that the microscope drew into the picture ({'eleven strokes' if kind == 'strokes' else 'black bar'}, {pixels} px) is " \
           f"{length:.4g} um long with {pixel_size_nm:g} nm per pixel"
    return what + (f", near the round length {near:g} um" if agrees else
                   f". It should be a round length; the nearest is {near:g} um, {off:.1%} off")
