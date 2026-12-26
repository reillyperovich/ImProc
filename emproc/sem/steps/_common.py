# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.steps._common -- helpers shared by the SEmProc steps (not a step).

Purpose
    Reading another step's table with a clear error, reading one frame read-only, an error
    collector that writes errors.csv-style tables, and the conventions every step follows:
    rows sorted, paths inside work_dir written relative to work_dir with '/' separators.
Inputs / outputs
    see each function
Parameters
    none
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np

from emproc.sem.tables import file_sha256, read_csv, write_csv

ERROR_COLUMNS = ["step", "file", "id", "severity", "message"]


class StepInputError(RuntimeError):
    """A table another step should have written is missing."""


def need_table(cfg, step: str, name: str) -> list[dict]:
    """Rows of <work_dir>/<step>/<name>; StepInputError naming the step to run first."""
    p = cfg.step_dir(step) / name
    if not p.is_file():
        raise StepInputError(f"{p} not found: run the '{step}' step first")
    return read_csv(p)


def optional_table(cfg, step: str, name: str) -> list[dict] | None:
    """Rows of a table, or None if the step has not been run."""
    p = cfg.step_dir(step) / name
    return read_csv(p) if p.is_file() else None


def read_frame(path: str | os.PathLike) -> np.ndarray:
    """Pixels of the first page of a TIFF, opened read-only."""
    import tifffile

    with tifffile.TiffFile(path) as tif:
        return tif.pages.first.asarray()


def read_converted(cfg, row: dict) -> np.ndarray:
    """Pixels of the OME-TIFF of one row of convert/conversion.csv. A file that does not have the SHA-256 of the row
    (out_sha256) is not the one that convert verified: it is refused, so that no PNG and no measure is made of it."""
    path = cfg.work_dir / row["out_file"]
    want, got = row.get("out_sha256"), file_sha256(path)
    if want and got != want:
        raise ValueError(f"the OME-TIFF is not the file that convert verified (SHA-256 {got}, conversion.csv has {want}): "
                         "run convert, render and analyse again")
    return read_frame(path)


def rel_to(path: Path, root: Path) -> str:
    """Path relative to root with '/' separators (used for every output path in tables)."""
    return Path(os.path.relpath(path, root)).as_posix()


class Errors:
    """Collector of per-item problems; severity error makes the step return 1."""

    def __init__(self, step: str):
        self.step = step
        self.rows: list[dict] = []

    def add(self, file, message: str, severity: str = "error", id_: str = "") -> None:
        self.rows.append({"step": self.step, "file": str(file) if file else "", "id": id_ or "",
                          "severity": severity, "message": message})

    @property
    def failed(self) -> bool:
        return any(r["severity"] == "error" for r in self.rows)

    def write(self, path: Path) -> None:
        rows = sorted(self.rows, key=lambda r: (r["file"], r["id"], r["severity"], r["message"]))
        write_csv(path, rows, ERROR_COLUMNS)
