# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.tools.calibration_agreement -- how far the header pixel size and the stored field width disagree.

Purpose
    The measurement behind two choices of the SEmProc calibration cross-check (emproc.sem.fields): the scaling of
    SmartSEM "Pixel Size" (ap_pixel_size) by 1024 / columns where
    "Image Pixel Size" (ap_image_pixel_size) is absent, and the tolerance of 0.5 % (CALIBRATION_TOLERANCE, the
    default of catalog.calibration_tolerance). For every micrograph of one or more catalogues it compares the
    pixel size of the header (pixel_size_header_nm, after the scaling) with the pixel size that the stored field
    width implies (field width / columns; without a stored width, field height / rows), with the formula of
    emproc.sem.fields.normalise for micrographs that store a field width or height. For the others this table says
    not_checked, also where the catalogue compared the size with another value of the file (column calibration_basis). Nothing is read but the table micrographs.csv: no image, no header. Run
    `python -m emproc.sem --config <run config> --steps catalog` first.

What the scaled value and the tolerance rest on (stated here, in docs/emproc/sem/WORKFLOW.md and in emproc/sem/fields.py)
    398 public SmartSEM headers of 41 named instruments (frames of 512 to 3072 columns): the stored field width divided
    by the fourth unnamed value of the tag is 1023.6 to 1024.4. One public micrograph has ap_pixel_size only (512
    columns, 5.825 nm, field width 5.965 um): 5.825 nm x 1024 / 512 = 11.65 nm = 5.965 um / 512 within 0.01 %. In 816
    readable public micrographs the values of a file that agree differ by at most 0.13 %, and those of the four refused
    files by 0.97 % or more, so the default tolerance of 0.5 % lies between the two groups.

How to run (repository root, conda env emproc or lmproc; standard library only)
    python -m emproc.sem.tools.calibration_agreement --catalog <work_dir>/catalog/micrographs.csv [--catalog ...]
        --out <folder outside the repository> [--tolerance 0.005] [--tolerances 0.0001,0.001,0.005,0.01,0.05]

Outputs (in --out; an earlier output of the same name is moved to _superseded/<UTC time>__<name>, never
    overwritten)
    calibration_agreement.csv           one row per micrograph: catalogue number, id, file, family, instrument,
                                        rows, columns, the header pixel size and its key, whether it was scaled
                                        (and the value as stored), the field width and height, the pixel size
                                        each implies, the relative difference to each and the larger of the two,
                                        the same without the scaling, the outcome at --tolerance, and whether the
                                        row is counted in the summary. It names the files: keep it with the data.
    calibration_agreement_summary.json  per family, key, scaling and column count: micrographs, micrographs
                                        compared, outcome counts at --tolerance, the largest relative difference,
                                        for each tolerance of --tolerances the number above it, and for scaled
                                        groups how many would be within --tolerance without the scaling. No path,
                                        file name, id, instrument, serial number or value of a pixel size or a
                                        field width.
    printed                             the summary, one line per group, and a closing verdict. Written so that a
                                        run on data that must stay private can be reported by its printed lines
                                        alone.
    Family = the column vendor of micrographs.csv (zeiss: SmartSEM TIFF; hitachi: SU-series sidecar). The model in
    the column instrument is kept in the table only. A micrograph that occurs again (same SHA-256 in another
    catalogue, or the second file of a paired Hitachi twin with the same outcome) is listed but
    counted once in the summary.
Exit code 0 = every micrograph compared is within --tolerance; 1 = at least one is not (MISMATCH), or no micrograph
    was compared (NOT VERIFIED: nothing was measured); 2 = wrong command line, a catalogue that cannot be read,
    lacks a column or holds a number that is not one, --out inside the code repository, or a value of
    IMPROC_IDENTICAL_BYTES other than 1, 0 or empty. --identical-bytes is accepted, as on every command line of the
    toolkit, and changes nothing here (no record is embedded in the tables).
Parameters
    DEFAULT_TOLERANCES = (1e-4, 1e-3, 5e-3, 1e-2, 5e-2): reported, never deciding.
    --tolerance defaults to emproc.sem.fields.CALIBRATION_TOLERANCE (0.005 = 0.5 %).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
import os
import re
import sys
from pathlib import Path

from emproc.sem import fields
from improc import provenance as _prov
from emproc.sem.config import REPO_ROOT
from emproc.sem.tables import write_csv

DEFAULT_TOLERANCES = (1e-4, 1e-3, 5e-3, 1e-2, 5e-2)
# Columns every catalogue must hold (micrographs.csv of SEmProc after 1.1.0: pixel_size_scaling is new there).
NEEDED = ("id", "vendor", "file", "sha256", "rows", "cols", "status", "pixel_size_source_key",
          "pixel_size_header_nm", "pixel_size_scaling", "field_width_um", "field_height_um")
# "ap_pixel_size x 1024 / 512" -> (1024, 512): the factor applied by emproc.sem.fields.normalise.
_SCALING = re.compile(r"^\s*\S+\s+x\s+(\d+)\s*/\s*(\d+)\s*$")
OUTCOMES = ("ok", "mismatch", "not_checked", "not_read")
SCALING_RESTS_ON = ("the scaling of ap_pixel_size by 1024 / columns rests on 398 public SmartSEM headers; the tolerance of 0.5 % lies "
                    "between the files that agree (up to 0.13 %) and those that do not (from 0.97 %) in 816 public micrographs")
COLUMNS = [
    "catalogue", "id", "file", "family", "instrument", "rows", "cols", "pixel_size_source_key", "scaled",
    "pixel_size_scaling", "pixel_size_header_nm", "pixel_size_as_stored_nm", "field_width_um", "field_height_um",
    "pixel_size_field_width_nm", "pixel_size_field_height_nm", "relative_difference_width",
    "relative_difference_height", "relative_difference", "relative_difference_unscaled", "tolerance", "outcome",
    "reason", "catalogue_calibration_check", "in_summary", "not_in_summary_because",
]


class InputError(ValueError):
    """A catalogue that this tool cannot use (exit code 2)."""


def _num(row: dict, col: str, where: str) -> float | None:
    """A numeric cell as float, None when empty; text that is not a number is an InputError."""
    text = (row.get(col) or "").strip()
    if not text:
        return None
    try:
        v = float(text)
    except ValueError:
        raise InputError(f"{where}: column {col} holds {text!r}, which is not a number") from None
    return None if math.isnan(v) else v


def _rel(value: float | None, reference: float | None) -> float | None:
    """|value - reference| / reference, or None when either is missing or the reference is not positive."""
    if value is None or reference is None or not reference > 0:
        return None
    return abs(value - reference) / reference


def _max(*values):
    present = [v for v in values if v is not None]
    return max(present) if present else None


def measure_row(row: dict, tolerance: float, where: str) -> dict:
    """The comparison for one row of micrographs.csv (see the module header). Raises InputError."""
    rows_, cols = _num(row, "rows", where), _num(row, "cols", where)
    header = _num(row, "pixel_size_header_nm", where)
    width, height = _num(row, "field_width_um", where), _num(row, "field_height_um", where)
    scaling = (row.get("pixel_size_scaling") or "").strip()
    stored = None
    if scaling:
        m = _SCALING.match(scaling)
        if not m or int(m.group(2)) == 0:
            raise InputError(f"{where}: column pixel_size_scaling holds {scaling!r}, which is not "
                             "'<key> x <raster> / <columns>'")
        stored = header * int(m.group(2)) / int(m.group(1)) if header is not None else None
    px_w = width * 1000.0 / cols if width and cols else None
    px_h = height * 1000.0 / rows_ if height and rows_ else None
    rel_w, rel_h = _rel(header, px_w), _rel(header, px_h)
    rel = _max(rel_w, rel_h)
    rel_unscaled = _max(_rel(stored, px_w), _rel(stored, px_h)) if scaling else None
    status = (row.get("status") or "").strip()
    if status != "ok":
        outcome, reason = "not_read", f"catalogue status {status or '(empty)'}"
    elif header is None:
        outcome, reason = "not_checked", "no header pixel size"
    elif rel is None:
        outcome, reason = "not_checked", "no stored field width or height"
    else:
        outcome = "mismatch" if rel > tolerance else "ok"           # the rule of emproc.sem.fields.normalise for a stored width or height
        reason = ""
    return {
        "id": row.get("id", ""), "file": row.get("file", ""), "family": (row.get("vendor") or "").strip(),
        "instrument": row.get("instrument", ""), "rows": int(rows_) if rows_ is not None else None,
        "cols": int(cols) if cols is not None else None,
        "pixel_size_source_key": (row.get("pixel_size_source_key") or "").strip(), "scaled": bool(scaling),
        "pixel_size_scaling": scaling, "pixel_size_header_nm": header, "pixel_size_as_stored_nm": stored,
        "field_width_um": width, "field_height_um": height, "pixel_size_field_width_nm": px_w,
        "pixel_size_field_height_nm": px_h, "relative_difference_width": rel_w, "relative_difference_height": rel_h,
        "relative_difference": rel, "relative_difference_unscaled": rel_unscaled, "tolerance": tolerance,
        "outcome": outcome, "reason": reason,
        "catalogue_calibration_check": row.get("calibration_check", ""),
    }


def measure(catalogues: list[tuple[str, list[dict]]], tolerance: float) -> list[dict]:
    """One result per row of every catalogue, in catalogue order, with in_summary set (see the module header)."""
    out, seen_sha = [], set()
    for n, (label, rows) in enumerate(catalogues, start=1):
        ids = {r.get("id") for r in rows}
        measured = [measure_row(row, tolerance, f"{label}, line {i}") for i, row in enumerate(rows, start=2)]      # line 1 is the header
        outcome_of = {row.get("id"): res["outcome"] for row, res in zip(rows, measured)}
        for row, res in zip(rows, measured):
            res = {"catalogue": n, **res}
            sha, twin = (row.get("sha256") or "").strip(), (row.get("twin_of") or "").strip()
            because = ""
            if sha and sha in seen_sha:
                because = "same file as an earlier row"
            elif twin and twin in ids and twin < (row.get("id") or "") and outcome_of.get(twin) == res["outcome"]:      # a cropped twin counts (known issue 508)
                because = f"paired twin of {twin}"
            if sha:
                seen_sha.add(sha)
            res["in_summary"], res["not_in_summary_because"] = not because, because
            out.append(res)
    return out


def _group_key(r: dict) -> tuple:
    return (r["family"] or "(none)", r["pixel_size_source_key"] or "(none)", r["scaled"],
            r["cols"] if r["cols"] is not None else -1)


def summarise(results: list[dict], tolerance: float, tolerances) -> list[dict]:
    """Per family, key, scaling and column count: counts and the largest relative difference only."""
    groups: dict[tuple, list[dict]] = {}
    for r in results:
        if r["in_summary"]:
            groups.setdefault(_group_key(r), []).append(r)
    out = []
    for key in sorted(groups):
        g = groups[key]
        comp = [r for r in g if r["outcome"] in ("ok", "mismatch")]
        entry = {
            "family": key[0], "pixel_size_source_key": key[1], "scaled": key[2],
            "columns": key[3] if key[3] >= 0 else None,
            "micrographs": len(g), "compared": len(comp),
            "outcomes": {o: sum(1 for r in g if r["outcome"] == o) for o in OUTCOMES
                         if any(r["outcome"] == o for r in g)},
            "tolerance": tolerance,
            "largest_relative_difference": max((r["relative_difference"] for r in comp), default=None),
            "above": {f"{t:g}": sum(1 for r in comp if r["relative_difference"] > t) for t in tolerances},
        }
        if key[2]:
            entry["within_tolerance_without_scaling"] = sum(
                1 for r in comp if r["relative_difference_unscaled"] is not None
                and r["relative_difference_unscaled"] <= tolerance)
        out.append(entry)
    return out


def summary_line(s: dict) -> str:
    """One printed line of the summary: no file name, no id and no pixel size or field width."""
    cols = f"{s['columns']} columns" if s["columns"] is not None else "columns unknown"
    line = (f"{s['family']} | {s['pixel_size_source_key']} | {'scaled' if s['scaled'] else 'as stored'} | {cols} | "
            f"micrographs {s['micrographs']} | compared {s['compared']} | at {s['tolerance']:g}: "
            + ", ".join(f"{k} {v}" for k, v in s["outcomes"].items()))
    if s["compared"]:
        line += (f" | largest relative difference {s['largest_relative_difference']:.3g} | above "
                 + "; ".join(f"{t}: {n}" for t, n in s["above"].items()))
    if s["scaled"] and s["compared"]:
        line += (f" | within {s['tolerance']:g} without the scaling: {s['within_tolerance_without_scaling']} of "
                 f"{s['compared']}")
    return line


def move_aside(path: Path) -> Path | None:
    """Rule: no file is ever deleted. An existing file that would be replaced is moved to
    <folder>/_superseded/<UTC time>__<name>."""
    if not path.exists():
        return None
    folder = path.parent / "_superseded"
    folder.mkdir(parents=True, exist_ok=True)
    dst = folder / (dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + "__" + path.name)
    os.replace(path, dst)
    return dst


def _inside(child: Path, parent: Path) -> bool:
    return child == parent or parent in child.parents


def _tolerance(text: str) -> float:
    v = float(text)
    if not 0 < v < 1:
        raise ValueError("a tolerance is a fraction between 0 and 1 (0.005 = 0.5 %)")
    return v


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="python -m emproc.sem.tools.calibration_agreement",
        description="Relative difference of the header pixel size and the pixel size implied by the stored field "
                    "width, per micrograph of a SEmProc catalogue (no image is read).")
    ap.add_argument("--catalog", required=True, action="append",
                    help="<work_dir>/catalog/micrographs.csv (repeatable)")
    ap.add_argument("--out", required=True, help="output folder, outside the repository")
    ap.add_argument("--tolerance", default=f"{fields.CALIBRATION_TOLERANCE:g}",
                    help="relative tolerance that decides the outcome and the exit code (default %(default)s, "
                         "the default of catalog.calibration_tolerance)")
    ap.add_argument("--tolerances", default=",".join(f"{t:g}" for t in DEFAULT_TOLERANCES),
                    help="comma-separated relative tolerances to report counts for (default %(default)s)")
    _prov.add_identical_bytes_argument(ap, help=_prov.IDENTICAL_BYTES_NO_EFFECT_HELP)
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:                              # argparse: 0 for --help, 2 for a wrong command line
        return int(e.code or 0)
    name = "calibration_agreement"
    _prov.show_every_name()
    try:                                                 # the switch of every command line (docs/PROVENANCE.md)
        _prov.identical_bytes_switch(a.identical_bytes)
    except ValueError as e:
        print(f"{name}: {e}", file=sys.stderr)
        return 2
    out = Path(a.out).resolve()
    if _inside(out, REPO_ROOT):                           # the rule SEmProc applies to its work_dir
        print(f"{name}: --out ({a.out}) is inside the code repository; choose a folder outside it", file=sys.stderr)
        return 2
    try:
        tolerance = _tolerance(a.tolerance)
        tolerances = sorted({_tolerance(t) for t in a.tolerances.split(",") if t.strip()})
        if not tolerances:
            raise ValueError("no tolerance given")
    except ValueError as e:
        print(f"{name}: --tolerance/--tolerances: {e}", file=sys.stderr)
        return 2
    catalogues = []
    for c in a.catalog:
        try:
            with open(c, "r", encoding="utf-8", newline="") as fh:
                reader = csv.DictReader(fh)
                rows, header = list(reader), list(reader.fieldnames or [])
        except (OSError, UnicodeDecodeError, csv.Error) as e:
            print(f"{name}: cannot read {c}: {type(e).__name__}: {e}", file=sys.stderr)
            return 2
        missing = [k for k in NEEDED if k not in header]
        if missing:
            print(f"{name}: {c} lacks the column(s) {', '.join(missing)}"
                  + (" (a catalogue written before the scaling of ap_pixel_size: run catalog again)"
                     if "pixel_size_scaling" in missing else ""), file=sys.stderr)
            return 2
        catalogues.append((c, rows))
    try:
        results = measure(catalogues, tolerance)
    except InputError as e:
        print(f"{name}: {e}", file=sys.stderr)
        return 2
    summary = summarise(results, tolerance, tolerances)
    out.mkdir(parents=True, exist_ok=True)
    csv_path, js_path = out / f"{name}.csv", out / f"{name}_summary.json"
    for p in (csv_path, js_path):
        move_aside(p)
    write_csv(csv_path, results, COLUMNS)
    js_path.write_text(json.dumps({"tool": "emproc.sem.tools.calibration_agreement", "tolerance": tolerance,
                                   "tolerances": tolerances, "catalogues": len(catalogues),
                                   "scaled_value_rests_on": SCALING_RESTS_ON, "groups": summary},
                                  indent=1) + "\n", encoding="utf-8")
    for s in summary:
        print(summary_line(s))
    counted = [r for r in results if r["in_summary"]]
    print(f"counted once: {len(results) - len(counted)} of {len(results)} rows (same file or paired twin)")
    # The verdict counts each micrograph once, as the summary does (a copy has the same values; a paired twin is left out only with the same outcome).
    compared = [r for r in counted if r["outcome"] in ("ok", "mismatch")]
    n_bad = sum(1 for r in compared if r["outcome"] == "mismatch")
    if not compared:
        print("NOT VERIFIED: no micrograph has a header pixel size and a stored field width or height; "
              "nothing was measured")
        return 1
    if n_bad:
        print(f"MISMATCH: {n_bad} of {len(compared)} micrographs compared differ by more than {tolerance:g} "
              "(details stay in the per-micrograph table of --out)")
        return 1
    print(f"AGREE: all {len(compared)} micrographs compared are within {tolerance:g}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
