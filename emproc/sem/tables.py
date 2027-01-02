# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.tables -- deterministic CSV reading and writing for SEmProc tables.

Purpose
    Every table SEmProc writes must be byte-identical between two runs over the same inputs.
    This module fixes the formatting: UTF-8 without BOM, LF line ends, a header row, columns in
    the order given, rows sorted by the caller, floats written with format(v, '.10g'), booleans
    as true/false, None/NaN as an empty cell, quoting only where the csv module needs it.
Inputs
    rows (list of dict), column names
Outputs
    a .csv file; read_csv returns a list of dict of str (no type guessing)
Parameters
    FLOAT_FORMAT = '.10g'
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import csv
import hashlib
import io
import math
import os
from pathlib import Path

FLOAT_FORMAT = ".10g"


def fmt(value) -> str:
    """Text of one cell with the fixed formatting described in the module header."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        if math.isnan(value):
            return ""
        if math.isinf(value):
            return "inf" if value > 0 else "-inf"
        return format(value, FLOAT_FORMAT)
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):     # numpy scalar
        return fmt(value.item())
    return str(value)


def write_csv(path: str | os.PathLike, rows: list[dict], columns: list[str]) -> Path:
    """Write rows (already sorted by the caller) with exactly `columns`; unknown keys are an error."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(columns)
    for row in rows:
        extra = set(row) - set(columns)
        if extra:
            raise KeyError(f"{path.name}: row has columns not in the header: {sorted(extra)}")
        w.writerow([fmt(row.get(c)) for c in columns])
    path.write_bytes(buf.getvalue().encode("utf-8"))
    return path


def read_csv(path: str | os.PathLike) -> list[dict]:
    """Rows of a CSV written by write_csv, as dicts of text. Also of one that a spreadsheet program saved as "CSV UTF-8", with a mark in front."""
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if len(names := reader.fieldnames or []) == 1 and ";" in names[0]:
            raise ValueError(f"{path} has ; between its columns: a spreadsheet program saved it so. Run the step that made it again, and look at tables in a copy")
        return list(reader)


def num(text: str | None) -> float | None:
    """Float of a cell, or None for an empty cell."""
    if text is None or text == "":
        return None
    return float(text)


def file_sha256(path: str | os.PathLike, chunk: int = 1 << 22) -> str:
    """SHA-256 of a file's bytes; the file is opened read-only ('rb')."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def pixel_sha256(array) -> str:
    """SHA-256 of an image's pixels: dtype text, shape and C-order little-endian bytes.

    Defined this way so that the same pixels give the same digest whatever container or byte
    order they were stored in (used for the lossless check of the convert step).
    """
    import numpy as np

    a = np.ascontiguousarray(array)
    a = a.astype(a.dtype.newbyteorder("<"), copy=False)
    h = hashlib.sha256()
    h.update(f"{a.dtype.str}|{'x'.join(str(s) for s in a.shape)}|".encode("ascii"))
    h.update(a.tobytes(order="C"))
    return h.hexdigest()
