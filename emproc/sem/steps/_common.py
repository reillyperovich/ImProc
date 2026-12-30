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

import math
import os
from pathlib import Path

import numpy as np

from emproc.sem.fields import names_text, old_catalogue_text
from emproc.sem.steps import StepInputError
from emproc.sem.tables import file_sha256, read_csv, write_csv

ERROR_COLUMNS = ["step", "file", "id", "severity", "message"]


def need_table(cfg, step: str, name: str) -> list[dict]:
    """Rows of <work_dir>/<step>/<name>; StepInputError naming the step to run first, also for a catalogue of a version before
    1.4.1 (since 1.4.1): that version used pixel sizes that nothing confirmed, without a word."""
    p = cfg.step_dir(step) / name
    if not p.is_file():
        raise StepInputError(f"{p} not found: run the '{step}' step first")
    rows = read_csv(p)
    if (step, name) == ("catalog", "micrographs.csv"):
        old = old_catalogue_text(rows)
        if old:                                   # its pixel sizes may be wrong ones: no picture, no OME-TIFF, no report
            raise StepInputError(old)
    return rows


def catalogue_row(micro: dict[str, dict], rid: str) -> dict:
    """The row of catalog/micrographs.csv for one OME-TIFF; ValueError when it is of an earlier run."""
    if rid not in micro:
        raise ValueError("the OME-TIFF is of an earlier run: catalog/micrographs.csv has no row for it (the source was changed or "
                         "removed). Run all steps again")
    return micro[rid]


def optional_table(cfg, step: str, name: str) -> list[dict] | None:
    """Rows of a table, or None if the step has not been run."""
    p = cfg.step_dir(step) / name
    return read_csv(p) if p.is_file() else None


def same_size(a_nm: float | None, b_nm: float | None) -> bool:
    """True when two pixel sizes of the tables are the same (0 and None: no size), whatever the rounding of a cell."""
    if not a_nm or not b_nm:
        return not a_nm and not b_nm
    return math.isclose(a_nm, b_nm, rel_tol=1e-8)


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


def warn_earlier_files(errors, folder: Path, pattern: str, written: set, what: str, table: str) -> None:
    """Name the files of `folder` that this run did not write (nothing is deleted): they are of an earlier run, whose
    source file was changed, moved or refused since, and their pixel size may be a wrong one. Since 1.4.1."""
    old = [{"file": p.name} for p in sorted(folder.glob(pattern)) if p.name not in written]
    if old:
        text = (f"{len(old)} {what} in {folder.parent.name}/{folder.name} are of an earlier run and were not made again. "
                f"Their pixel size was not checked: do not use them. They have no row with status ok in {table}: ")
        errors.add(folder, text + names_text(old, len(old)), "warning")        # the table names all (up to 1.4.1 ten of them), the screen ten
        print(f"{folder.parent.name}: WARNING: {text}{names_text(old)}")


def stamp(path: Path) -> tuple | None:
    """What shows whether a file was written since: None when it is not there."""
    try:
        s = path.stat()
    except OSError:
        return None
    return s.st_mtime_ns, s.st_size, s.st_ino


def remove_begun(errors, begun: dict, source: str, rid: str) -> bool:
    """Removes the files that this run began to write, cut short (full disk) or not verified: they do not stay under their names. begun: {path:
    its stamp() before}. A file that was never opened, because an earlier run's is write-protected or open in another program, stays. False: one could not
    be removed."""
    gone = True
    for path, before in begun.items():
        if stamp(path) == before:
            continue
        try:
            path.unlink(missing_ok=True)
            if before is not None:
                errors.add(source, f"{path.name} of an earlier run was removed: this run had begun to write it again and could not finish this image. "
                                   "Run this step again", "warning", id_=rid)
        except OSError as why:                  # open in another program (Windows), or the folder allows no change
            errors.add(source, f"{path.name} could not be removed ({type(why).__name__}): do not use it", id_=rid)
            gone = False
    return gone


def write_tables(errors, out_dir: Path, tables: list) -> None:
    """Write errors.csv, then the other tables of a step, (name, rows, columns). errors.csv is the first, because it names what must not be used, and a
    table that cannot be written (open in another program, full disk) ends the step: up to 1.4.1 errors.csv was the last one and stayed that of the
    earlier run. When errors.csv itself cannot be written, the others are written all the same before the step ends with that error."""
    held = None
    try:
        errors.write(out_dir / "errors.csv")
    except OSError as err:
        held = err
    for name, rows, columns in tables:
        write_csv(out_dir / name, rows, columns)
    if held is not None:
        raise held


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
