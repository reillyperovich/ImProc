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

import hashlib
import json
import math
import os
from pathlib import Path

import numpy as np

from emproc.sem import __version__, pictures
from emproc.sem.fields import names_text, old_catalogue_text
from emproc.sem.steps import StepInputError
from emproc.sem.tables import file_sha256, read_csv, write_csv
from emproc.outputs import move_aside, unfinished

MADE_BY = "made_by.csv"
MAIN_TABLE = {"catalog": "micrographs.csv", "convert": "conversion.csv", "render": "display_ranges.csv", "analyse": "image_quality.csv"}
NOT_KNOWN = "before 1.5"                         # made_by: there is no made_by.csv
CHANGED = "not known: its table was changed after it was written, for example saved again in a spreadsheet program, or a version before 1.5 wrote it"   # not the table of made_by.csv
ERROR_COLUMNS = ["step", "file", "id", "severity", "message"]


def need_table(cfg, step: str, name: str) -> list[dict]:
    """Rows of <work_dir>/<step>/<name>; StepInputError naming the step to run first, also for a catalogue of a version before
    1.4.1 (since 1.4.1): that version used pixel sizes that nothing confirmed, without a word; and for one whose last run did not finish
    (since 1.5)."""
    p = cfg.step_dir(step) / name
    if step == "catalog" and unfinished(p.parent, "catalog"):
        raise StepInputError("the last run of the step catalog did not finish: its tables can be missing, cut short or those of an earlier "
                             "run, so nothing is made from them. Run all steps again (--steps all)")
    if not p.is_file():
        raise StepInputError(f"{p} not found: run the '{step}' step first")
    rows = read_csv(p)
    if (step, name) == ("catalog", "micrographs.csv"):
        old = old_catalogue_text(rows)
        if old:                                   # its pixel sizes may be wrong ones: no picture, no OME-TIFF, no report
            raise StepInputError(old)
        other = other_settings(cfg, None if made_by(cfg, "catalog") in (NOT_KNOWN, CHANGED) else optional_table(cfg, "catalog", "settings.csv"))
        if other:
            raise StepInputError(other)
    return rows


# Raised by one when a version checks the pixel sizes or reads the metadata in another way, so that a catalogue of the version before is made again.
CATALOGUE_FORM = 1


def catalogue_settings(cfg) -> list[dict]:
    """Rows of catalog/settings.csv: the settings with which the catalogue is made, as text that can be compared."""
    values = {"catalogue_form": CATALOGUE_FORM, "sources": [os.path.realpath(s) for s in cfg.sources], "exclude_globs": cfg.exclude_globs}
    values.update({f"{section}.{key}": v for section in ("catalog", "databar") for key, v in sorted(cfg.sections[section].items())})
    return [{"setting": k, "value": json.dumps(v, ensure_ascii=False)} for k, v in values.items()]


def other_settings(cfg, rows: list[dict] | None) -> str:
    """'' or the refusal of a catalogue that was made with other settings than those of this run, or by a version before 1.5, which did not write
    them down (known issues 490, 491). Up to 1.4.2 a later step used it without a word: a changed setting had no effect, and with another source folder
    the pictures were those of the former one, while report/run_info.json named the present settings."""
    if rows is None:
        return ("the catalogue was written by a version before 1.5, which checked the pixel sizes less closely, or it was changed after it was written (saved again in a spreadsheet "
                "program, for example). Nothing is made from it: run all steps "
                "again (--steps all), with the source files in their place")
    was, now = ({r["setting"]: r["value"] for r in some} for some in (rows, catalogue_settings(cfg)))
    if was.get("catalogue_form") != now["catalogue_form"]:
        return ("the catalogue was written by another version of SEmProc, which checked the pixel sizes in another way. Nothing is made from it: run all "
                "steps again (--steps all), with the source files in their place")
    changed = [k for k in now if was.get(k) != now[k] and _alike(k, was.get(k)) != _alike(k, now[k])]
    if not changed:
        return ""
    return ("the catalogue was made with other settings than this run has, and they take effect in the step catalog only: "
            + "; ".join(f"{k} was {was.get(k, 'not written down')}, is {now[k]}" for k in changed) + ". Nothing is made from it: run all steps again (--steps all)")


def fingerprint(table: Path) -> str:
    """SHA-256 of the rows of a table. Without the SHA-256 of the OME-TIFFs, which hold the time of the run."""
    rows = [{k: v for k, v in r.items() if k != "out_sha256"} for r in read_csv(table)]
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode("utf-8", "surrogatepass")).hexdigest()


def note_version(folder) -> None:
    """Write down which version made the files of a step; the methods text names it (known issue 542). With the fingerprint of the main table of the step: a version
    before 1.5 that runs later in the same folder writes other tables and leaves this file (known issue 619)."""
    table = MAIN_TABLE[Path(folder).name]
    write_csv(Path(folder) / MADE_BY, [{"tool": "emproc.sem", "version": __version__, "table": table, "sha256": fingerprint(Path(folder) / table)}],
              ["tool", "version", "table", "sha256"])


def made_by(cfg, step: str) -> str:
    """The version that made the files of a step."""
    rows = optional_table(cfg, step, MADE_BY)
    if not rows:
        return NOT_KNOWN
    table = cfg.step_dir(step) / MAIN_TABLE[step]
    return rows[0]["version"] if not rows[0].get("sha256") or table.is_file() and fingerprint(table) == rows[0]["sha256"] else CHANGED


def _alike(key: str, value: str | None):
    """A setting in a form in which two ways to write the same thing are equal: the order of the patterns of exclude_globs and of the
    encodings (the encoding follows from the bytes of a file, known issue 542), and, on Windows,
    capital letters in the path of a source folder (known issue 505). A link was followed when the catalogue was made: it can lead elsewhere now. Another place of the same files is not found out here: catalog must read them."""
    if value is None or key not in ("sources", "exclude_globs", "catalog.sidecar_encodings"):
        return value
    values = json.loads(value)
    return sorted({str(v).lower() for v in values} if key != "exclude_globs" else set(values)) if key != "sources" else [os.path.normcase(s) for s in values]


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


def read_frame(path: str | os.PathLike, notes: list | None = None) -> np.ndarray:
    """Grey values of a TIFF (first page), JPEG or BMP, opened read-only (emproc.sem.pictures)."""
    return pictures.read(path, notes)


def read_converted(cfg, row: dict) -> np.ndarray:
    """Pixels of the OME-TIFF of one row of convert/conversion.csv. A file that does not have the SHA-256 of the row
    (out_sha256) is not the one that convert verified: it is refused, so that no PNG and no measure is made of it."""
    path = cfg.work_dir / row["out_file"]
    want, got = row.get("out_sha256"), file_sha256(path)
    if want and got != want:
        raise ValueError(f"the OME-TIFF is not the file that convert verified (SHA-256 {got}, conversion.csv has {want}): "
                         "run convert, render and analyse again")
    return read_frame(path)


NO_FILE = ("this source folder holds no file. Is it the place of a disk that is not connected? Connect it and run again, or take the folder out of sources. Until then the files "
           "that earlier runs made stay where they are")


NOT_READABLE = "folder not readable"
OF_THE_SYSTEM = ("System Volume Information", "$RECYCLE.BIN", "lost+found", ".Trashes", ".Spotlight-V100", ".fseventsd")          # on every drive, closed to users, and without images


def set_aside_earlier(cfg, errors, folder: Path, pattern: str, written: set, what: str, table: str) -> None:
    """Move the files of `folder` that this run did not write to _superseded/ (nothing is deleted): they are of an earlier run, whose source
    file was changed, moved or refused since, and their pixel size may be a wrong one. Up to 1.4.1 they stayed under their names with a
    WARNING (known issue 206). One that is open in another program stays, and is an error. When a source folder held no file, or a folder could not be read, the disk of these files can be
    away for a day, and nothing is moved (known issue 677)."""
    moved, held = [], []
    if any(str(r.get("message")).startswith((NO_FILE, NOT_READABLE)) and Path(str(r.get("file"))).name not in OF_THE_SYSTEM for r in optional_table(cfg, "catalog", "errors.csv") or []):
        left = sorted(p.name for p in folder.glob(pattern) if p.name not in written)
        if left:
            text = (f"{len(left)} {what} in {folder.parent.name}/{folder.name} are of an earlier run and have no row with status ok in {table}. They stay, because a source folder holds no "
                    "file now, or a folder could not be read (catalog/errors.csv): " + names_text([{"file": n} for n in left], len(left)))
            errors.add(folder, text, "warning")
            print(f"{folder.parent.name}: WARNING: {text}")
        return
    for p in sorted(folder.glob(pattern)):
        if p.name in written:
            continue
        try:
            move_aside(p)
            moved.append({"file": p.name})
        except OSError as err:
            held.append({"file": p.name})
            errors.add(p, f"{p.name} is of an earlier run and could not be moved to _superseded/ ({type(err).__name__}): do not use it")
    where = f"{folder.parent.name}/{folder.name}"
    for some, text, severity in ((moved, f"{len(moved)} {what} in {where} are of an earlier run and were not made again: they are now in "
                                         f"{where}/_superseded/. Their pixel size was not checked", "warning"),
                                 (held, f"{len(held)} {what} in {where} are of an earlier run and could not be moved away: do not use them", "")):
        if some:
            text += f". They have no row with status ok in {table}. When their source files are on a disk that is not connected, connect it and run again: "
            if severity:
                errors.add(folder, text + names_text(some, len(some)), severity)
            print(f"{folder.parent.name}: WARNING: {text}{names_text(some)}")


def changed_sources(m: dict) -> list[str]:
    """Names of the files of one micrograph (the image, and the text file of a Hitachi image) that are not the ones that catalog read.
    OSError when one cannot be read. A catalogue of 1.4.1 has no SHA-256 of the text file: only the image is compared."""
    pairs = [(m["file"], m["sha256"]), (m.get("sidecar_file"), m.get("sidecar_sha256"))]
    return [os.path.basename(f) for f, sha in pairs if f and sha and file_sha256(f) != sha]


def other_text_file(c: dict, m: dict) -> bool:
    """True when the text file of a Hitachi image is not the one that convert read: the OME-TIFF holds the former keys, for example another sample
    name, and the tables of the catalogue the present ones (known issue 464). Not known for a conversion.csv of 1.4.2 or earlier."""
    return bool(c.get("sidecar_sha256") and m.get("sidecar_sha256") and c["sidecar_sha256"] != m["sidecar_sha256"])


FORMER_NAME = "convert/conversion.csv lists this micrograph under its former name"


def former_names(conv: list[dict] | None, micro, files: list[dict]) -> list[dict]:
    """Rows of an error table for the micrographs that convert/conversion.csv lists under a name that the picture has no more, because files were
    renamed, moved or exchanged after the conversion and convert was not run again. The identifier goes with the content, so the pictures are right;
    but two files that had exchanged their names stood under each other's sample in that table (up to 1.4.2 without a word, known issue 504)."""
    now, owner, out = {}, {f["file"]: f["id"] for f in files if f.get("id")}, []
    for f in files:
        now.setdefault(f.get("id"), set()).add(f["file"])
    by_id = {m["id"]: m for m in micro}
    for c in conv or []:
        m, was = by_id.get(c["id"]), c.get("source_file")
        if not m or not was or c["status"] != "ok" or was in now.get(c["id"], ()):
            continue
        taken = owner.get(was)
        out.append({"severity": "error" if taken else "warning", "id": m["id"], "file": m["file"], "message":
                    f"{FORMER_NAME} {was}"
                    + (f", which is now the name of another one ({taken}): two samples can be exchanged in that table" if taken else "")
                    + ". Run all steps again"})
    return out


def warn_replaced_sources(cfg, errors, conv: list[dict], micro: dict[str, dict]) -> None:
    """For a step that runs without convert: name the converted images whose source file is another one now, because what the step makes shows
    the former image. A source that cannot be read (a drive that is not connected) is no fault: one line. Since 1.5."""
    if "convert" in getattr(cfg, "requested_steps", ()):
        return                                              # convert has compared them in this run
    replaced, unread, corrected = [], [], []
    for c in conv:
        m = micro.get(c["id"])
        if c["status"] != "ok" or not m:
            continue
        if other_text_file(c, m):
            corrected.append(m)
            errors.add(m["file"], "its text file was changed after the conversion: the OME-TIFF holds the former metadata, and the tables of the catalogue the "
                       "present ones. Run all steps again", "warning", id_=m["id"])
        try:
            same = not changed_sources(m)
        except OSError:
            unread.append(m)
            continue
        if not same:
            replaced.append(m)
            errors.add(m["file"], "the source file (or its text file) is not the one that was converted: this step used the former one. Run all steps again",
                       "warning", id_=m["id"])
    if replaced:
        print(f"{errors.step}: WARNING: {len(replaced)} source file(s) are not the ones that were converted; this step used the former images. "
              f"Run all steps again (names in {errors.step}/errors.csv): {names_text(replaced)}")
    if corrected:
        print(f"{errors.step}: WARNING: the text file of {len(corrected)} micrograph(s) was changed after the conversion, so the OME-TIFF holds the former "
              f"metadata. Run all steps again (names in {errors.step}/errors.csv): {names_text(corrected)}")
    if unread:
        print(f"{errors.step}: {len(unread)} source file(s) could not be read, so it was not checked whether they are still the ones that were "
              f"converted: {names_text(unread)}")


def not_converted(cfg, errors, conv: list[dict], micro: dict[str, dict]) -> int:
    """Number of micrographs of the catalogue that conversion.csv does not name: they were added after convert had run, or convert was
    stopped. Each is an error, because the step makes nothing of them; up to 1.4.2 it left them out without a word (known issue 463). So are those
    that convert could not convert in an earlier run (known issue 494)."""
    if "convert" not in getattr(cfg, "requested_steps", ()):          # else convert has named them in this run
        failed = [micro[c["id"]] for c in conv if c["status"] != "ok" and c["id"] in micro]
        for m in failed:
            errors.add(m["file"], "not converted: convert failed for this micrograph (reason in convert/errors.csv), so this step made nothing of it", id_=m["id"])
        if failed:
            print(f"{errors.step}: ERROR: convert failed for {len(failed)} micrograph(s), so this step left them out (reasons in convert/errors.csv): "
                  f"{names_text(failed)}")
    else:
        failed = []
    known = {c["id"] for c in conv}
    new = [m for i, m in micro.items() if m["status"] == "ok" and i not in known]
    for m in new:
        errors.add(m["file"], "not converted: convert has not seen this micrograph. Run convert and the steps after it", id_=m["id"])
    if new:
        print(f"{errors.step}: ERROR: {len(new)} micrograph(s) of the catalogue are not converted, so this step left them out. Run convert and the steps "
              f"after it: {names_text(new)}")
    return len(new) + len(failed)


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
