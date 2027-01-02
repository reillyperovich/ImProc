# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.pictures -- the grey values of one source image: TIFF, JPEG or BMP.

Purpose
    The Hitachi software saves a micrograph as TIFF, JPEG or BMP, with the same text file beside it. Up to 1.4.1 only TIFF was read. The
    kind is taken from the first bytes of the file, never from its name.
      * TIFF: first page, with tifffile.
      * JPEG and BMP: with Pillow. A JPEG that is cut short is an error. A JPEG is stored with loss, so its grey values are close to, but not,
        those of the detector; a BMP holds them exactly.
      * Colour (three or four channels, or a BMP with a colour table): taken as grey only when red, green and blue are equal in EVERY pixel;
        then no value changes. One coloured pixel in the micrograph (an annotation, a false-colour picture) refuses the image: grey values
        made from colours would be numbers that no detector gave. A fourth channel must be the same everywhere (opaque).
      * Exception (known issue 416): the microscope software can draw a data bar with coloured lines or a coloured logo, and then saves the whole
        picture in colour. Coloured pixels are allowed when every one of them lies in the rows of an opaque data bar that databar.detect finds.
        They get their luminance; no pixel of the micrograph changes, and a note says how many they are and where.
Inputs
    path of an image file (opened read-only)
Outputs
    kind(path) -> "TIFF", "JPEG", "BMP" or ""
    read(path, notes=None) -> 2-D array (or what a TIFF holds, when it is neither 2-D nor colour: the caller refuses it); texts for
    catalog/reader_notes.csv are appended to `notes`
    zero_hole(path) -> a part of the file that was probably never written (known issue 417)
Parameters
    BLOCK        zero_hole: see there
    MAX_PIXELS   largest image that Pillow is asked to decode (its own limit is a guard against files made to fill the memory)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import os

import numpy as np

from . import databar

MAX_PIXELS = 20_000 * 20_000
BLOCK = 4096                                             # bytes that a disk writes at once (NTFS, ext4, APFS)
ORIENTATION = 0x0112                                     # Exif tag: the picture is to be shown turned or mirrored


def kind(path: str | os.PathLike) -> str:
    """"TIFF", "JPEG" or "BMP" by the first bytes of the file, "" for anything else."""
    with open(path, "rb") as fh:
        head = fh.read(4)
    if head[:4] in (b"II*\0", b"MM\0*", b"II+\0", b"MM\0+"):
        return "TIFF"
    if head[:3] == b"\xff\xd8\xff":
        return "JPEG"
    return "BMP" if head[:2] == b"BM" else ""


def _bar_in_grey(frame: np.ndarray, coloured: np.ndarray) -> tuple[np.ndarray, int] | None:
    """(grey frame, first row of the data bar) when all coloured pixels lie in the rows of an opaque data bar; None otherwise."""
    rows = np.flatnonzero(coloured.any(axis=1))
    if frame.dtype != np.uint8 or rows[0] < frame.shape[0] // 2:                # quick answer for a picture in false colours
        return None
    out = frame[..., 0].copy()
    out[coloured] = np.rint(frame[coloured][:, :3] @ np.array([0.299, 0.587, 0.114])).astype(np.uint8)
    bar = databar.detect(out)
    if not bar["present"] or bar["kind"] not in ("opaque_band", "framed_panel") or rows[0] < bar["first_row"]:
        return None
    return out, int(bar["first_row"])


def grey(frame: np.ndarray, notes: list | None = None) -> np.ndarray:
    """The one channel of a colour image (rows, columns, 3 or 4) whose channels are equal in every pixel of the micrograph; ValueError otherwise."""
    red, green, blue = frame[..., 0], frame[..., 1], frame[..., 2]
    coloured = (red != green) | (green != blue)
    count, note = int(np.count_nonzero(coloured)), None
    if count:
        found = _bar_in_grey(frame, coloured)
        if found is None:
            raise ValueError(f"a colour image: {count} of {red.size} pixels are not grey, and not all of them lie in a data bar. Only micrographs "
                             "with grey values are read; use the file as the microscope software wrote it, without coloured marks")
        red, first = found
        note = (f"stored as a colour image: {count} coloured pixels, all in the data bar (from row {first}), were turned into grey; red, green and "
                "blue are equal in every pixel of the micrograph, whose values do not change")
    if frame.shape[2] == 4 and (frame[..., 3] != frame.flat[3]).any():
        raise ValueError("an image with a transparency that differs between its pixels: only plain grey images are read")
    if notes is not None:
        notes.append(note or "stored as a colour image whose red, green and blue are equal in every pixel: one of them is used, no value changes")
    return np.ascontiguousarray(red)


def zero_hole(path: str | os.PathLike) -> tuple[int, int] | None:
    """(first byte, number of bytes) of the first part of the file that a stopped copy or a bad part of a disk has left as zeros; None without one.

    A disk is written in blocks. So a part is reported only when it begins and ends at a multiple of BLOCK bytes and the values beside it are not
    zero (a value has two bytes in a picture of 16 bits, and one of them is often zero). Black areas of a picture do not end at such places: no such
    part in 2,831 public pictures. Left out because a picture can hold them: black rows whose ends fall on
    the blocks, and a part that comes again one row further on (a black half of rows that are whole blocks long). Zeros up to the end of the file are
    reported as well when they begin at such a place inside a row of the picture (since 1.5, known issue 660): a copy that was stopped ends so. A black
    data bar begins with a row."""
    row = start = 0
    width = 1                                                               # bytes of one value
    if kind(path) == "TIFF":
        import tifffile

        with tifffile.TiffFile(path) as tif:
            page = tif.pages.first
            if page.compression == 1 and page.dataoffsets:
                width = max(1, page.bitspersample // 8)
                row = page.imagewidth * width * (page.samplesperpixel if page.planarconfig == 1 else 1)
                start = page.dataoffsets[0]
    data = np.fromfile(path, np.uint8)
    n = data.size // BLOCK
    empty = ~data[:n * BLOCK].reshape(n, BLOCK).any(axis=1)
    ends = np.flatnonzero(np.diff(np.concatenate([[False], empty, [False]]).astype(np.int8))) * BLOCK
    holes = {(int(a), int(b - a)) for a, b in zip(ends[::2], ends[1::2]) if a and data[a - width:a].any() and data[b:b + width].any()}
    if row:
        holes = {(a, size) for a, size in holes if ((a - start) % row or size % row) and not {(a - row, size), (a + row, size)} & holes}
    filled = np.flatnonzero(data[n * BLOCK:]) if data.size % BLOCK else np.zeros(0)
    if not holes and n and empty[-1] and not filled.size:
        a = int(ends[-2])                                                   # the last blocks are empty, and the rest behind them
        if a and data[a - width:a].any() and not (row and (a - start) % row == 0):
            holes = {(a, int(data.size - a))}
    return min(holes, default=None)


LOSSY = {6, 7, 33007, 34892}                        # values of the TIFF tag Compression: JPEG in its old and new form, and two private ones
# JPEG 2000 (4 numbers), JPEG XR (2), JPEG XL (2), WebP (2) and LERC exist with and without loss; the tag does not say which it is
PERHAPS_LOSSY = {33003, 33004, 33005, 34712, 22610, 34934, 50002, 52546, 34927, 50001, 34887}
JPEG_IN_TIFF = "TIFF with JPEG"                     # source_format of such a file


def tiff_facts(path) -> tuple[bool, int, str]:
    """(whether the first page is stored as JPEG, with loss; its Orientation, 1 where the tag is absent; the name of a compression
    that exists with and without loss, or "")."""
    import tifffile

    with tifffile.TiffFile(path) as tif:
        page = tif.pages.first
        turned = page.tags.valueof(ORIENTATION, 1)
        perhaps = getattr(page.compression, "name", str(page.compression)) if int(page.compression) in PERHAPS_LOSSY else ""
        return int(page.compression) in LOSSY, int(turned) if isinstance(turned, int) else 1, perhaps


def _read_tiff(path, notes):
    import tifffile

    with tifffile.TiffFile(path) as tif:
        page = tif.pages.first
        if int(page.compression) in LOSSY and notes is not None:
            notes.append(WITH_LOSS)
        frame = page.asarray()
        if page.photometric != tifffile.PHOTOMETRIC.RGB or frame.ndim != 3:
            return frame
        if page.planarconfig == tifffile.PLANARCONFIG.SEPARATE:
            frame = np.moveaxis(frame, 0, -1)
        return grey(frame, notes) if frame.shape[2] in (3, 4) else frame


WITH_LOSS = "stored as JPEG, with loss: the grey values are close to those of the detector, not equal to them"


def _read_with_pillow(path, what: str, notes):
    try:
        from PIL import Image
    except ImportError:
        raise ValueError(f"a {what} image is read with the package Pillow, which is not installed") from None

    with open(path, "rb") as fh:
        limit, Image.MAX_IMAGE_PIXELS = Image.MAX_IMAGE_PIXELS, None        # the size is checked here, before any pixel is decoded
        try:
            try:
                im = Image.open(fh, formats=(what,))
            except OSError:                         # with UnidentifiedImageError; its text names an object of Python
                raise ValueError(f"the file begins as a {what} image but its header cannot be read: it is damaged") from None
            if im.width * im.height > MAX_PIXELS:
                raise ValueError(f"a {what} image of {im.width} x {im.height} pixels: larger than any micrograph, not read")
            if what == "JPEG" and im.getexif().get(ORIENTATION, 1) not in (0, 1):
                raise ValueError("a JPEG that is marked as turned or mirrored (Exif orientation): it was changed after it was saved. Use the file as "
                                 "the microscope software wrote it")
            if im.mode == "P":
                im = im.convert("RGBA" if "transparency" in im.info else "RGB")      # the colours that a viewer shows
            elif im.mode == "1":
                im = im.convert("L")
            frame = np.array(im)                        # a file that is cut short: OSError
        finally:
            Image.MAX_IMAGE_PIXELS = limit
    if what == "JPEG" and notes is not None:
        notes.append(WITH_LOSS)
    if frame.ndim == 3 and im.mode not in ("RGB", "RGBA"):
        raise ValueError(f"a {what} image with the colours {im.mode}: only grey images are read")
    return grey(frame, notes) if frame.ndim == 3 else frame


def read(path: str | os.PathLike, notes: list | None = None) -> np.ndarray:
    """Grey values of the image (see module header)."""
    what = kind(path)
    if what in ("JPEG", "BMP"):
        return _read_with_pillow(path, what, notes)
    return _read_tiff(path, notes)                      # also what is none of the three: tifffile says why it cannot be read
