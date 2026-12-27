# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.readback -- read a TIFF that emproc has written with a second reader (since 1.4.1).

Purpose
    emproc writes its TIFFs with the library tifffile and reads them back with it. A fault that this library makes in
    writing and undoes in reading would pass. This module reads the same file with Pillow, whose TIFF reader (libtiff)
    shares no code with tifffile, so that every TIFF is read back with two readers. The routine that decompresses the
    pixels (Deflate) can be the same library in both (libdeflate, in the conda environment).
Functions
    second_planes(path, dtype)   the planes one after the other as 2-D arrays of the type `dtype`
    second_description(path)     the bytes of ImageDescription (tag 270) of the first plane
    not_read(dtype)              "" or why this type is not read: Pillow is not installed, or has no pixel mode for it
Not read
    Pillow has no mode for some pixel types (float64, uint32, int8 ...). No microscope of the formats that emproc reads
    writes them; where one occurs, the caller says that the second reader could not be used.
Requires: numpy, Pillow (a requirement of the package). Without Pillow (an installation without the dependencies) the
    caller says that the file was not read with a second reader.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import contextlib
import os

import numpy as np

SECOND_READER = "Pillow"
OWN_READER = "open-source reader (emproc session_read)"    # array_route in the manifest of session_read.export_titles
READ_TYPES = ("uint8", "uint16", "int16", "int32", "float32")


def not_read(dtype) -> str:
    """'' when the second reader can be used for this pixel type, else a sentence that says why not."""
    try:
        from PIL import Image  # noqa: F401
    except ImportError:
        return f"not read with a second reader: {SECOND_READER} is not installed"
    if np.dtype(dtype).name not in READ_TYPES:
        return f"not read with {SECOND_READER}: it has no pixel type {np.dtype(dtype)}"
    return ""


@contextlib.contextmanager
def _opened(path):
    """The file, opened with Pillow without its limit on the number of pixels: that is a guard against files made to fill the
    memory, and a scanning electron micrograph can be larger."""
    from PIL import Image

    limit, Image.MAX_IMAGE_PIXELS = Image.MAX_IMAGE_PIXELS, None
    try:
        with Image.open(os.fspath(path), formats=("TIFF",)) as im:
            yield im
    finally:
        Image.MAX_IMAGE_PIXELS = limit


def second_planes(path, dtype):
    """The planes of a TIFF as Pillow reads them. ValueError for a pixel type that it cannot hold (not_read), or when a plane
    has a type that cannot be the one asked for."""
    dtype = np.dtype(dtype)
    if not_read(dtype):
        raise ValueError(not_read(dtype))
    with _opened(path) as im:
        for k in range(getattr(im, "n_frames", 1)):
            im.seek(k)
            plane = np.asarray(im)
            out = plane.astype(dtype)
            if plane.dtype != dtype and not np.array_equal(out, plane):         # Pillow holds int16 as int32
                raise ValueError(f"{SECOND_READER} reads plane {k} as {plane.dtype} with values that {dtype} does not hold")
            yield out


def second_description(path) -> bytes:
    """ImageDescription of the first plane as bytes (b"" if none). Pillow gives the text as Latin-1, one character per byte."""
    with _opened(path) as im:
        text = im.tag_v2.get(270)
    return (text.encode("latin-1") if isinstance(text, str) else bytes(text or b"")).rstrip(b"\x00")
