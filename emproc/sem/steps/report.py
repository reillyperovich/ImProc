# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.steps.report -- run summary, conversion log, acquisition table and a generated methods paragraph per source folder.

Purpose
    Collect the tables of the other steps into
      report/summary.md            counts per step, conversion log, every error and warning
      report/acquisition_table.csv one row per micrograph: acquisition fields and conversion status
      report/METHODS_sem.md        one generated methods paragraph per source folder (instrument,
                                   accelerating voltage, working distance, detector, vacuum/pressure,
                                   probe current, dwell, averaging, magnification, pixel size as
                                   ranges; "not recorded" where the metadata hold no value, or none that
                                   SEmProc reads; the reasons are in catalog/missing_fields.csv)
      report/run_info.json         the only file with a timestamp: versions, configuration digest,
                                   requested steps, code commit when readable from .git
    Since 1.4.1 the step ends with exit code 1 when the catalogue, the OME-TIFF and the scale bar of a micrograph
    hold different pixel sizes (a step was run again and a later one was not).
    Only catalog is required; tables of steps that were not run are reported as "not run".
Inputs
    the tables of catalog, convert, render, analyse
Outputs
    see above (<work_dir>/report/)
Parameters
    none
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import platform
import sys
from pathlib import Path

from emproc.outputs import unfinished
from emproc.sem import __version__
from emproc.sem.config import REPO_ROOT
from emproc.sem.fields import split_basis, tilt_correction_text
from emproc.sem.steps.catalog import PICTURE_EXT
from emproc.sem.steps._common import CHANGED, FORMER_NAME, former_names, made_by, need_table, optional_table, other_text_file, same_size
from emproc.sem.tables import num, write_csv

VENDOR_NAME = {"zeiss": "Zeiss SmartSEM", "hitachi": "Hitachi"}
ACQ_COLUMNS = ["id", "vendor", "source_index", "folder", "file", "instrument", "serial", "serial_raw", "date", "time",
               "accelerating_voltage_kv", "landing_energy_kv", "working_distance_mm", "detector", "detector_b", "mixing",
               "vacuum_mode", "chamber_pressure_pa", "probe_current_a", "dwell_time_ns", "line_averaging",
               "frame_averaging", "noise_reduction_mode", "averaging_applied", "pixel_time_us", "magnification", "pixel_size_x_nm", "field_width_um",
               "calibration_check", "calibration_decision", "databar_present", "twin_of", "duplicate_of", "catalog_status",
               "conversion_status"]



def _g(v: float) -> str:
    """Whole numbers in full (10000, not 1e+04); others with 4 significant digits."""
    if float(v).is_integer() and abs(v) < 1e12:
        return str(int(v))
    return format(v, ".4g")


def num_range(rows: list[dict], field: str, unit: str, scale: float = 1.0) -> str:
    """'5 kV' or '2-10 kV' over the rows' values; 'not recorded' if none (n missing appended)."""
    vals = [num(r[field]) for r in rows]
    have = [v * scale for v in vals if v is not None]
    if not have:
        return "not recorded"
    lo, hi = min(have), max(have)
    text = f"{_g(lo)} {unit}" if _g(lo) == _g(hi) else f"{_g(lo)}\u2013{_g(hi)} {unit}"
    miss = len(vals) - len(have)
    return text + (f" (not recorded for {miss})" if miss else "")


def in_gas(row: dict) -> bool:
    """True for a micrograph that was recorded in gas, so that the methods text gives its chamber pressure. Hitachi:
    "variable pressure" (SEmProc's word). Zeiss: the vendor's words in the language of the program ("High Vacuum",
    "Hochvakuum", "Vide Elevé"), so another word than "variable" or "extended" counts only with a pressure of 1 Pa or more."""
    mode = (row["vacuum_mode"] or "").lower()
    if not mode or "high" in mode:
        return False
    return "variable" in mode or "extended" in mode or (num(row["chamber_pressure_pa"]) or 0.0) >= 1.0


def dates_missing(rows: list[dict]) -> str:
    """'' or the note on the micrographs without a date, for the methods text."""
    none = [r for r in rows if not r["date"]]
    unread = [r for r in none if any(m.startswith(("format_unknown:Date", "format_unknown:ap_date", "ambiguous:Date"))
                                     for m in (r.get("missing_fields") or "").split(";"))]
    # Hitachi dates are read as month/day/year; one that cannot be so (25/03/2023) puts the others in doubt, too
    odd = len(none) < len(rows) and any("format_unknown:Date" in (r.get("missing_fields") or "").split(";") for r in unread)
    parts = [f"date not read for {len(unread)}"] if unread else []
    parts += [f"date not recorded for {len(none) - len(unread)}"] if len(none) > len(unread) else []
    if any("ambiguous:Date" in (r.get("missing_fields") or "").split(";") for r in unread):           # since 1.5: none of them is read
        return f" ({'; '.join(parts)}; the microscope writes the day first)"
    parts += ["one that is not month/day/year was found: check the order of day and month here"] if odd else []
    return f" ({'; '.join(parts)})" if parts else ""


def refused(row: dict) -> bool:
    """True when the file holds pixel sizes that contradict each other and none of them was used."""
    return str(row.get("calibration_decision")).startswith("refused")


def pixel_size_text(rows: list[dict]) -> str:
    """The pixel sizes of the methods text: a size that was refused is not called 'not recorded'."""
    used = [num(r["pixel_size_x_nm"]) for r in rows]
    have = [v for v in used if v]
    n_ref = sum(refused(r) for r in rows)
    n_none = len(rows) - len(have) - n_ref
    if not have:
        return ("no pixel size used, because the values in the files disagree" if n_ref == len(rows) else
                "the pixel size not recorded" if not n_ref else
                f"no pixel size used (the values in the files disagree for {n_ref}, not recorded for {n_none})")
    lo, hi = _g(min(have)), _g(max(have))
    sizes = lo if lo == hi else f"{lo}\u2013{hi}"
    notes = [f"not used for {n_ref}, where the values in the file disagree"] if n_ref else []
    notes += [f"not recorded for {n_none}"] if n_none else []
    return (f"a pixel size of {sizes} nm" + (f" ({'; '.join(notes)})" if notes else "")
            + ", taken from the vendor metadata (SEmProc reports the instrument calibration and does not verify it against a "
              "calibration specimen)")


def second_signal(rows: list[dict]) -> str:
    """'' or the second detector for the methods text. It took part in the picture only where the header says that signals were
    mixed; a sidecar (Hitachi) names a second signal and does not say whether it was mixed in."""
    mixed = [r for r in rows if r["detector_b"] and r["mixing"] == "true"]
    unknown = [r for r in rows if r["detector_b"] and not r["mixing"]]
    part = "" if len(mixed) == len(rows) else f" in {len(mixed)} of {len(rows)}"
    return ((f"; mixed with the signal of {cat_values(mixed, 'detector_b')}{part}" if mixed else "")
            + (f"; second signal named in the metadata {cat_values(unknown, 'detector_b')} (mixing not recorded)" if unknown else ""))


def scan_text(rows: list[dict]) -> str:
    """Time per pixel, averaging and noise-reduction mode for the methods text. SmartSEM stores a line and a frame count, of which only that
    of the mode took effect, and a "dwell time" that is not the time per pixel (see emproc.sem.fields): up to 1.4.2 the text gave all of them."""
    zeiss = [r for r in rows if r["vendor"] == "zeiss"]
    others = [r for r in rows if r["vendor"] != "zeiss"]
    text = f"; dwell time {num_range(others, 'dwell_time_ns', 'ns')}; averaging not recorded; noise-reduction mode not recorded" if others else ""
    if others and zeiss:
        text = text.replace("; ", f"; for the {len(others)} of another vendor: ", 1)
    if not zeiss:
        return text
    zeiss = [dict(r, pixel_time_us=r.get("pixel_time_us")) for r in zeiss]        # a catalogue of 1.4.2 or earlier has no such column
    kinds = {"line": [], "frame": [], "none": [], "": []}
    for r in zeiss:
        kind, _sep, n = (r.get("averaging_applied") or "").partition(" ")
        kinds[kind].append(dict(r, n=n))
    parts = [f"{kind} averaging of {num_range(kinds[kind], 'n', '').strip()} (mode {cat_values(kinds[kind], 'noise_reduction_mode')})"
             + (f" for {len(kinds[kind])}" if len(kinds[kind]) < len(zeiss) else "") for kind in ("line", "frame") if kinds[kind]]
    if kinds["none"]:
        parts.append(f"no line or frame averaging (mode {cat_values(kinds['none'], 'noise_reduction_mode')})"
                     + (f" for {len(kinds['none'])}" if len(kinds["none"]) < len(zeiss) else ""))
    if kinds[""]:
        parts.append(f"averaging not known (mode {cat_values(kinds[''], 'noise_reduction_mode')})"
                     + (f" for {len(kinds[''])}" if len(kinds[""]) < len(zeiss) else ""))
    times = num_range(zeiss, "pixel_time_us", "µs")          # an upper limit: the fly-back and waiting for the mains are in the line time, and an integration can be unfinished
    busy = [r for r in zeiss if "busy" in (r.get("noise_reduction_mode") or "").lower()]
    if busy:
        parts.append(f"{len(busy)} saved before the integration was complete (mode {cat_values(busy, 'noise_reduction_mode')})")
    return ("" if times == "not recorded" else f"; time per pixel at most {times} (calculated from the stored line or cycle time)") + "; " + "; ".join(parts) + text


def cat_values(rows: list[dict], field: str) -> str:
    """Sorted distinct values, or 'not recorded'."""
    vals = sorted({r[field] for r in rows if r[field]})
    miss = sum(1 for r in rows if not r[field])
    if not vals:
        return "not recorded"
    return ", ".join(vals) + (f" (not recorded for {miss})" if miss else "")


def tolerance_text(rows: list[dict]) -> str:
    """The calibration tolerance of the catalogue rows as a percentage ("0.5 %"); 0.5 % for a catalogue written
    before the setting catalog.calibration_tolerance existed (no column)."""
    vals = sorted({float(r["calibration_tolerance"]) for r in rows if r.get("calibration_tolerance")})
    return " / ".join(f"{format(v * 100, '.6g')} %" for v in vals) if vals else "0.5 %"


def exposures(rows: list[dict], same_pixels: dict[str, str]) -> int:
    """Number of different pictures among the micrograph files: an annotated file and its _raw file (twin_of) are one, and so are files with equal
    pixels (same_pixels: {id: set of duplicates.csv})."""
    root = {r["id"]: r["id"] for r in rows}

    def top(i):
        while root[i] != i:
            i = root[i]
        return i
    first: dict[str, str] = {}
    for r in rows:
        others = [i for i in (r.get("twin_of"), first.setdefault(same_pixels[r["id"]], r["id"]) if r["id"] in same_pixels else None) if i in root]
        for i in others:
            root[top(i)] = top(r["id"])
    return len({top(i) for i in root})


def copies_text(copies: list[dict], where: dict[str, tuple], here: tuple) -> str:
    """The sentence of a paragraph on the files of its folder that are copies of other files, which are described with the first of them only.
    Up to 1.4.2 it was missing, and the ranges of the text left the copies out without a word (known issue 492)."""
    if not copies:
        return ""
    others = sorted({where[f["id"]] for f in copies if f["id"] in where and where[f["id"]] != here})
    n, m = len(copies), sum(where.get(f["id"]) == here for f in copies)
    link = ", or a link to one," if any(f["role"] == "same_file" for f in copies) else ""
    named = "; ".join(f"source {si}, folder `{folder}`" for si, folder in others)
    return (f" Not described here: {n} more micrograph file{'s' if n != 1 else ''} of this folder, {'each ' if n != 1 else ''}a byte-identical copy{link} of a file "
            + ("of this folder." if m == n else f"described with {named}." if not m else f"of this folder ({m}) or described with {named} ({n - m}).")
            + ("" if m == n else " The numbers and ranges above do not include them."))


def not_read_text(n: int) -> str:
    """The sentence on the files of a folder that catalog could not read, copies of them included (known issue 508)."""
    return (f" Not described: {n} file{'s' if n != 1 else ''} of this folder that could not be read as micrographs or were left out (reasons in catalog/errors.csv)." if n else "")


def nameless_text(n: int) -> str:
    """The sentence on pictures beside the described ones that hold no metadata and have no text file (known issue 544)."""
    return (f" {n} further picture file{'s' if n != 1 else ''} of this folder {'have' if n != 1 else 'has'} no metadata of a microscope and no text file, so {'they are' if n != 1 else 'it is'} "
            f"not described; it is not known whether {'they are' if n != 1 else 'it is a'} micrograph{'s' if n != 1 else ''}." if n else "")


def methods_paragraph(rows: list[dict], done: dict[str, set], same_pixels: dict[str, str] | None = None, others: dict[str, str] | None = None,
                      version: str = __version__) -> str:
    """Generated methods text for the micrographs of one folder (see module header). done: ids with status ok of the steps
    convert, render and analyse (empty for a step that was not run); the text states only what was done."""
    known = {s: v for s, v in (others or {}).items() if v != CHANGED}
    vendors = ", ".join(sorted({VENDOR_NAME.get(r["vendor"], r["vendor"]) for r in rows}))
    instruments = sorted({(r["instrument"] or "instrument model not recorded")
                          + (f" (serial {r['serial']})" if r["serial"] else "") for r in rows})
    dates = sorted(r["date"] for r in rows if r["date"])
    when = (f" on {dates[0]}" if dates and dates[0] == dates[-1] else
            f" between {dates[0]} and {dates[-1]}" if dates else "")
    when += dates_missing(rows)
    frames = sorted({f"{r['cols']} x {r['rows']}" for r in rows if r["rows"]})
    n_bar = sum(1 for r in rows if r["databar_present"] == "true")
    n_fw, n_acc, n_ref, n_side, n_scale = (sum(1 for r in rows if r.get("calibration_decision") == d) for d in
                                  ("field_width", "pixel_size_accepted", "refused_mismatch", "refused_sidecars",
                                   "refused_drawn_scale"))
    n_acc_scale = sum(1 for r in rows if r.get("calibration_decision") == "pixel_size_accepted" and r.get("drawn_scale_check") == "contradicts")
    n_acc = sum(1 for r in rows if r.get("calibration_decision") == "pixel_size_accepted" and r.get("calibration_check") == "mismatch")      # both can be so (known issue 542)
    n_unc = sum(1 for r in rows if r.get("pixel_size_x_nm") and r.get("calibration_check") == "not_checked")
    n_ion = sum(1 for r in rows if split_basis(r)[1])           # also one whose size was refused
    decel = [r for r in rows if r["landing_energy_kv"]]
    slowed = sum(r.get("beam_deceleration") == "true" and not r["landing_energy_kv"] for r in rows)
    compensated = sum("ambiguous:TiltCompensation" in (r.get("missing_fields") or "").split(";") for r in rows)
    corrected = [abs(num(r.get("tilt_correction_deg")) or 0.0) for r in rows if tilt_correction_text(r)]
    no_size = [r for r in rows if not r.get("pixel_size_x_nm") and tilt_correction_text({**r, "pixel_size_x_nm": 1})]      # corrected, too (known issue 508)
    corrected = [{"tilt": t if t < 90 else 0.0} for t in corrected]              # 0: no usable angle, and none is stated
    angles = [t for t in corrected if t["tilt"]]
    tilts = [{"tilt": abs(num(r.get("stage_tilt_deg")) or 0.0), "known": bool(r.get("tilt_correction"))} for r in rows      # the direction does not matter
             if not tilt_correction_text(r) and r not in no_size]                    # also without a pixel size: the sentence counts tilted pictures (known issue 493)
    tilted = [t for t in tilts if t["tilt"] >= 1.0]
    unitless = [{"tilt": abs(num(r.get("stage_tilt_stored")) or 0.0), "known": r.get("tilt_correction") == "false"} for r in rows]
    unitless = [t for t in unitless if t["tilt"] >= 1.0]
    gas = [r for r in rows if in_gas(r)]
    n_jpeg = sum("JPEG" in (r.get("source_format") or "") for r in rows)
    n_converted = sum(r["id"] in done["convert"] for r in rows)
    without_bar = " and ".join(what for step, what in (("render", "the rendered valid region"),
                                                       ("analyse", "the image-quality measures"))
                               if any(r["databar_present"] == "true" and r["id"] in done[step] for r in rows))
    n_different = exposures(rows, same_pixels or {})
    p = [f"{len(rows)} micrograph{'s were' if len(rows) != 1 else ' was'} recorded" + (
         f" (files; they hold {n_different} different picture{'s' if n_different != 1 else ''}, because an annotated file and its raw file, or files with equal pixels, "
         "show the same one)" if n_different < len(rows) else "") + f" on {'; '.join(instruments)} "
         f"with {vendors} software {cat_values(rows, 'software_version')}{when}.",
         f"Accelerating voltage {num_range(rows, 'accelerating_voltage_kv', 'kV')}"
         + (f"; landing energy with beam deceleration {num_range(decel, 'landing_energy_kv', 'kV')}"
            + (f" ({len(decel)} of {len(rows)} micrographs)" if len(decel) < len(rows) else "") if decel else "")
         + (f"; beam deceleration on for {slowed} micrograph{'s' if slowed != 1 else ''} (landing energy not known)" if slowed else "")
         + f"; working distance {num_range(rows, 'working_distance_mm', 'mm')}"
         + f"; detector {cat_values(rows, 'detector')}"
         + second_signal(rows)
         + f"; vacuum {cat_values(rows, 'vacuum_mode')}"
         + (f" at a chamber pressure of {num_range(gas, 'chamber_pressure_pa', 'Pa')}"
            + (f" ({len(gas)} of {len(rows)} micrographs)" if len(gas) < len(rows) else "") if gas else "")
         + f"; probe current {num_range(rows, 'probe_current_a', 'nA', 1e9)}"
         + scan_text(rows)
         + f"; magnification {num_range(rows, 'magnification', 'x')}.",
         f"Frames were stored at {', '.join(frames) or 'unknown'} pixels with {pixel_size_text(rows)}."
         + (f" For {n_fw} micrograph{'s' if n_fw != 1 else ''} the header pixel size disagreed with a second value of "
            f"the file by more than {tolerance_text(rows)}, and the pixel size was taken from the field width of the file as stated "
            "in the configuration." if n_fw else "")
         + (f" For {n_acc} micrograph{'s' if n_acc != 1 else ''} the header pixel size disagreed with a second "
            f"value of the file by more than {tolerance_text(rows)} and was used as stated in the configuration." if n_acc else "")
         + (f" {n_ref} micrograph{'s' if n_ref != 1 else ''} had a header pixel size that disagreed with a second "
            f"value of the file by more than {tolerance_text(rows)}; no pixel size was used for them and they carry no scale bar."
            if n_ref else "")
         + (f" For {n_side} micrograph{'s' if n_side != 1 else ''} the sidecars of copies of the image stated different sizes; no "
            "pixel size was used and no scale bar drawn." if n_side else "")
         + (f" For {n_scale} micrograph{'s' if n_scale != 1 else ''} the scale that the microscope had drawn into the picture contradicted the "
            "pixel size; none was used and no scale bar drawn." if n_scale else "")
         + (f" For {n_acc_scale} micrograph{'s' if n_acc_scale != 1 else ''} the scale drawn by the microscope contradicted the pixel size, which was used as stated in the "
            "configuration." if n_acc_scale else "")
         + (f" For {n_unc} micrograph{'s' if n_unc != 1 else ''} nothing in the files confirmed the pixel size, "
            "which was used all the same." if n_unc else "")
         + (f" {n_ion} micrograph{'s were' if n_ion != 1 else ' was'} recorded with the ion beam according to the header, and it is not "
            "known whether the pixel size of the header holds for such an image." if n_ion else "")
         + (f" The stage was tilted by {num_range(tilted, 'tilt', 'degrees')} for {len(tilted)} micrograph{'s' if len(tilted) != 1 else ''}; one pixel size "
            "is used for X and Y, so that lengths along a surface that was tilted with the stage are up to 1/cos(tilt) times as long as they measure in the image"
            + ("." if all(t["known"] for t in tilted) else ", unless the microscope corrected the tilt.") if tilted else "")
         + (f" The files state a stage tilt of {num_range(unitless, 'tilt', '').strip()} without a unit (degrees are likely) for {len(unitless)} micrograph{'s' if len(unitless) != 1 else ''}; "
            "one pixel size is used for X and Y, so that lengths along a surface that was tilted with the stage are longer than they measure in the image"
            + ("." if all(t["known"] for t in unitless) else ", unless the microscope corrected the tilt.") if unitless else "")
         + (f" The text file{'s' if compensated != 1 else ''} of {compensated} micrograph{'s' if compensated != 1 else ''} name{'' if compensated != 1 else 's'} a tilt "
            "compensation; its effect on the scale in Y is not known." if compensated else "")
         + (f" {len(corrected)} micrograph{'s were' if len(corrected) != 1 else ' was'} taken with the tilt correction of the microscope"
            + (f" ({num_range(angles, 'tilt', 'degrees')}" + (f"; the angle of {len(corrected) - len(angles)} is not known" if len(angles) < len(corrected) else "") + ")" if angles else "")
            + "; the pixel size holds in X, and in Y only along a surface that is tilted by the angle of the correction." if corrected else "")
         + (f" {len(no_size)} micrograph{'s' if len(no_size) != 1 else ''} without a pixel size {'were' if len(no_size) != 1 else 'was'} taken with the tilt correction of the "
            "microscope, so that X and Y have one scale only along a surface that is tilted by its angle." if no_size else ""),
         (f"A burned-in information bar was detected in {n_bar} micrograph{'s' if n_bar != 1 else ''}"
          + (f"; its rows were excluded from {without_bar} but kept in the converted files" if without_bar else "") + ". "
          if n_bar else "")
         + (f"{n_jpeg} of the micrographs {'were' if n_jpeg != 1 else 'was'} stored as JPEG before {'they were' if n_jpeg != 1 else 'it was'} converted, so the grey values "
            "are not exactly those of the detector, and noise and sharpness measured from them are those of the compressed picture. " if n_jpeg else "")
         + "Files were catalogued"
         + (f" and {'' if n_converted == len(rows) else f'{n_converted} of them '}converted losslessly to OME-TIFF (pixel "
            f"SHA-256 verified on read-back) ({n_converted} of {len(rows)} converted)" if n_converted else "")
         + f" with SEmProc (emproc.sem {version}, ImProc, Reilly Perovich, "
           "https://orcid.org/0009-0002-2767-9060)."
         + (" Made by another version of it: the files of " + ", ".join(f"{s} ({v})" for s, v in known.items()) + "." if known else "")
         + (f" It is not known which version made the files of {', '.join(s for s in others if s not in known)}." if len(known) < len(others or {}) else "")]
    return " ".join(x.replace("  ", " ") for x in p if x)


def git_commit() -> str | None:
    """Commit of the code repository read from .git (no subprocess); None if not readable."""
    try:
        git = REPO_ROOT / ".git"
        head = (git / "HEAD").read_text(encoding="ascii").strip()
        if not head.startswith("ref:"):
            return head
        ref = head.split(" ", 1)[1]
        p = git / ref
        if p.is_file():
            return p.read_text(encoding="ascii").strip()
        for line in (git / "packed-refs").read_text(encoding="ascii").splitlines():
            if line.endswith(" " + ref):
                return line.split(" ", 1)[0]
    except OSError:
        return None
    return None


def other_run(micro: list[dict], conv, disp, qual) -> list[dict]:
    """Micrographs of which the present catalogue says something else than what an earlier step used, as rows of an error table (since 1.5, known
    issue 464): the rows without the data bar, and the text file. The methods text is made from the catalogue and would describe what was not done."""
    out = []
    tables = [{r["id"]: r for r in rows or [] if r["status"] == "ok"} for rows in (conv, disp, qual)]
    for m in micro:
        c, d, q = (t.get(m["id"]) for t in tables)
        now, said = m.get("valid_rows"), []
        for row, column, what in ((d, "valid_rows", "the picture shows"), (q, "rows_analysed", "the measured values are of")):
            if row and now and row.get(column) and int(num(row[column])) != int(num(now)):
                said.append(f"{what} {row[column]} rows")
        if c and c.get("databar_roi") and (c["databar_roi"] == "true") != (m.get("databar_present") == "true"):
            said.append(f"the OME-TIFF {'names' if c['databar_roi'] == 'true' else 'does not name'} the region of a data bar")
        if said:
            out.append({"severity": "error", "id": m["id"], "file": m["file"], "message": f"another data bar: catalog/micrographs.csv has {now} rows without it, and "
                        f"{' and '.join(said)} (databar.method or the source was changed in between). Run all steps again"})
        if c and other_text_file(c, m):
            out.append({"severity": "error", "id": m["id"], "file": m["file"], "message": "its text file was changed after the conversion: the OME-TIFF holds the former "
                        "metadata, and this report the present ones. Run all steps again"})
    return out


def left_out(micro: list[dict], conv, disp, qual) -> list[dict]:
    """Micrographs that a step which ran before this one has not seen, as rows of an error table (since 1.5, known issue 463): the catalogue names
    them, and the table of the step does not. None for a step that never ran."""
    out, sources = [], {m["id"]: m for m in micro if m["status"] == "ok"}
    expected = set(sources)
    for step, rows, what in (("convert", conv, "an OME-TIFF"), ("render", disp, "a picture"), ("analyse", qual, "measured values")):
        if rows is None:
            continue
        named = {r["id"] for r in rows}
        out += [{"severity": "error", "id": i, "file": sources[i]["file"], "message": f"has not got {what}: the step {step} has not seen this micrograph. "
                 f"Run {step} and the steps after it"} for i in sorted(expected - named)]
        if step == "convert":                         # the later steps go through what was converted
            expected = {r["id"] for r in rows if r["status"] == "ok"} & expected
    return out


def different_sizes(micro: list[dict], conv: list[dict] | None, bars: list[dict] | None, qual: list[dict] | None = None) -> list[dict]:
    """Micrographs whose table, OME-TIFF and scale bar hold different pixel sizes, as rows of an error table: a step
    was run again (other settings, other source) and a later one was not. Since 1.4.1."""
    out = []
    conv_nm = {c["id"]: (num(c.get("physical_size_x_um")) or 0.0) * 1000.0 for c in conv or [] if c["status"] == "ok"}
    bar_nm = {b["id"]: num(b.get("pixel_size_nm")) for b in bars or []}
    known = {m["id"] for m in micro}                 # an OME-TIFF or a picture whose source was changed or removed
    for i in sorted((set(conv_nm) | set(bar_nm)) - known):
        out.append({"severity": "error", "id": i, "file": "", "message": "an OME-TIFF or a picture of an earlier run has no row in "
                    "catalog/micrographs.csv (the source was changed or removed): do not use it. Run all steps again"})
    for i in sorted({q["id"] for q in qual or []} - known - set(conv_nm) - set(bar_nm)):          # since 1.5 (known issue 495)
        out.append({"severity": "error", "id": i, "file": "", "message": "analyse/image_quality.csv has a row of an earlier run for a picture that is not in "
                    "catalog/micrographs.csv (the source was changed or removed): do not use it. Run analyse again"})
    for m in micro:
        px, steps = num(m.get("pixel_size_x_nm")), []
        if m["id"] in conv_nm and not same_size(px, conv_nm[m["id"]]):
            steps.append(f"the OME-TIFF holds {conv_nm[m['id']] or 'none'}")
        if m["id"] in bar_nm and not same_size(px, bar_nm[m["id"]]):
            steps.append(f"the scale bar was drawn with {bar_nm[m['id']] or 'none'}")
        if steps:
            out.append({"severity": "error", "id": m["id"], "file": m["file"],
                        "message": f"different pixel sizes (nm): catalog/micrographs.csv holds {px or 'none'}, "
                                   f"{' and '.join(steps)}. Run all steps again"})
    return out


def run(cfg) -> int:
    """Run the report step (see module header)."""
    micro = need_table(cfg, "catalog", "micrographs.csv")
    files = need_table(cfg, "catalog", "files.csv")
    twins = need_table(cfg, "catalog", "twins.csv")
    dups = need_table(cfg, "catalog", "duplicates.csv")
    tables = {s: optional_table(cfg, s, "errors.csv") for s in ("catalog", "convert", "render", "analyse")}
    conv = optional_table(cfg, "convert", "conversion.csv")
    disp = optional_table(cfg, "render", "display_ranges.csv")
    qual = optional_table(cfg, "analyse", "image_quality.csv")
    tables["catalog"] = [r for r in tables["catalog"] or [] if FORMER_NAME not in r["message"]]        # looked at again below: convert may have run since
    conv_by = {c["id"]: c for c in conv or []}
    stale = different_sizes(micro, conv, optional_table(cfg, "render", "scale_bars.csv"), qual)
    missed = left_out(micro, conv, disp, qual)
    stale += missed + other_run(micro, conv, disp, qual) + former_names(conv, micro, files)
    ran = [s for s, rows in (("convert", conv), ("render", disp), ("analyse", qual)) if rows]
    version = made_by(cfg, "catalog")                 # `report` alone may be of a later version (known issue 544)
    others = {s: v for s in ran if (v := made_by(cfg, s)) != version}
    stale += [{"severity": "error", "id": "", "file": s, "message": (f"the version that made the files of the step {s} is {v}. Run all steps again (--steps all)" if v == CHANGED else
               f"the version that made the catalogue is {version}. Run all steps again (--steps all)") if CHANGED in (v, version) else f"the files of the step {s} were made by another version of emproc.sem ({v}), and the catalogue by "
               f"{version}: numbers of two versions would stand side by side. Run all steps again (--steps all)"} for s, v in others.items()]
    cut = [s for s in ("convert", "render", "analyse") if unfinished(cfg.work_dir / s, s)]     # since 1.5; without catalog there is no report
    said = {s for s, why in getattr(cfg, "failed_steps", []) if why}              # of this run: named below with the error
    tables["report"] = stale + [{"severity": "warning", "id": "", "file": s, "message": f"the last run of the step {s} did not finish: its tables and "
                          "files can be missing, cut short or of an earlier run. Run it again"} for s in cut if s not in said]
    out_dir = cfg.out_dir("report")

    acq = []
    for m in micro:
        row = {k: m.get(k) for k in ACQ_COLUMNS if k in m}
        row["catalog_status"] = m["status"]
        row["conversion_status"] = conv_by[m["id"]]["status"] if m["id"] in conv_by else ("not run" if conv is None else "")
        acq.append(row)
    write_csv(out_dir / "acquisition_table.csv", acq, ACQ_COLUMNS)

    def count(rows, pred):
        return sum(1 for r in rows if pred(r))

    L = [f"# SEmProc run summary", "", f"emproc.sem {__version__}. Tables: catalog/, convert/, render/, analyse/ "
         "under the work folder; this file is generated (do not edit).", "", "## Catalog", "",
         "| quantity | value |", "|---|---|",
         f"| files listed | {len(files)} |",
         f"| Zeiss SmartSEM micrograph files | {count(files, lambda r: r['kind'] == 'zeiss_tiff')} |",
         f"| Hitachi micrograph files | {count(files, lambda r: r['kind'] == 'hitachi_image')} |",
         f"| Zeiss multi-frame TIFFs (skipped) | {count(files, lambda r: r['kind'] == 'zeiss_multiframe')} |",
         f"| unique micrographs (by file SHA-256) | {len(micro)} |",
         f"| duplicate files (byte-identical copies) | {count(files, lambda r: r['role'] == 'duplicate')} |",
         f"| pixel-identical sets of different files | {len({d['set_id'] for d in dups if d['kind'] == 'pixels'})} |",
         f"| Hitachi annotated/_raw pairs (paired / keys differ) | {count(twins, lambda r: r['status'] == 'paired')} / "
         f"{count(twins, lambda r: r['status'] == 'keys_differ')} |",
         f"| stored as JPEG, with loss | {count(micro, lambda r: 'JPEG' in (r.get('source_format') or ''))} |",
         f"| data bars detected | {count(micro, lambda r: r['databar_present'] == 'true')} |",
         f"| no vendor pixel size | {count(micro, lambda r: r['status'] == 'ok' and not r['pixel_size_x_nm'] and not refused(r))} |",
         "| pixel size used, but NOT confirmed by a second reading of the file | "
         f"{count(micro, lambda r: r['status'] == 'ok' and r['pixel_size_x_nm'] and r['calibration_check'] == 'not_checked')} |",
         f"| pixel size and field width disagree (> {tolerance_text(micro)}) | {count(micro, lambda r: r['calibration_check'] == 'mismatch')} |",
         f"| of these, treated as uncalibrated (no scale bar) | {count(micro, lambda r: r.get('calibration_decision') == 'refused_mismatch')} |",
         f"| of these, pixel size taken from the field width | {count(micro, lambda r: r.get('calibration_decision') == 'field_width')} |",
         f"| of these, header pixel size accepted by configuration | {count(micro, lambda r: r.get('calibration_decision') == 'pixel_size_accepted' and r['calibration_check'] == 'mismatch')} |",
         "| sidecars of identical copies state different pixel sizes (no pixel size used, no scale bar) | "
         f"{count(micro, lambda r: r.get('calibration_decision') == 'refused_sidecars')} |",
         "| the scale that the microscope drew into the picture was compared with the pixel size | "
         f"{count(micro, lambda r: r['status'] == 'ok' and r.get('drawn_scale_check'))} |",
         "| the scale that the microscope drew into the picture contradicts the pixel size (no pixel size used, no scale bar) | "
         f"{count(micro, lambda r: r.get('calibration_decision') == 'refused_drawn_scale')} |",
         "| the scale that the microscope drew contradicts the pixel size, which was used all the same by configuration | "
         f"{count(micro, lambda r: r.get('calibration_decision') == 'pixel_size_accepted' and r.get('drawn_scale_check') == 'contradicts')} |",
         f"| micrographs that failed in catalog | {count(micro, lambda r: r['status'] != 'ok')} |", ""]
    for step, rows, what in (("convert", conv, "converted and verified"), ("render", disp, "rendered"),
                             ("analyse", qual, "analysed")):
        L.append(f"- {step}: " + ("not run" if rows is None else
                                  f"{count(rows, lambda r: r['status'] == 'ok')} of {len(rows)} {what}")
                 + (f"; {n} more not seen by this step (below)" if (n := sum(f"the step {step} has" in r["message"] for r in missed)) else "")
                 + (" (the last run did not finish, so this can be of an earlier one)" if step in cut else ""))
    L += ["", "## Conversion log", ""]
    if conv is None:
        L.append("convert was not run.")
    else:
        L += ["| id | rows x cols | dtype | pixel SHA-256 match | physical size match | calibration | status |",
              "|---|---|---|---|---|---|---|"]
        for c in conv:
            L.append(f"| {c['id']} | {c['rows']} x {c['cols']} | {c['dtype']} | {c.get('pixel_match', '')} | "
                     f"{c.get('physical_match', '')} | {c.get('calibration', '')} | {c['status']} |")
    L += ["", "## Errors and warnings", ""]
    any_err = False
    for step, why in getattr(cfg, "failed_steps", []):                 # of this run, before `report`: a step that ended early left no line in errors.csv
        any_err = True
        L.append(f"- {step} [error]: the step ended with FAILED in this run" + (f" and did not finish: {why}. Its tables can be missing, cut short or those of an earlier run" if why else ""))
    for step, rows in tables.items():
        for r in rows or []:
            any_err = True
            L.append(f"- {step} [{r['severity']}] {r['id'] or ''} {r['file']}: {r['message']}")
    if not any_err:
        L.append("none")
    (out_dir / "summary.md").write_bytes(("\n".join(L) + "\n").encode("utf-8"))

    groups: dict[tuple, list[dict]] = {}
    for m in micro:
        if m["status"] == "ok":
            groups.setdefault((int(m["source_index"]), m["folder"]), []).append(m)
    links = {(int(f["source_index"]), Path(f["relpath"]).parent.as_posix()) for f in files if f["role"] == "same_file"}
    copies: dict[tuple, list[dict]] = {}               # a folder that holds nothing but copies gets a paragraph, too
    for f in files:
        if f["role"] in ("duplicate", "same_file"):
            copies.setdefault((int(f["source_index"]), Path(f["relpath"]).parent.as_posix()), []).append(f)
    where = {m["id"]: (int(m["source_index"]), m["folder"]) for m in micro if m["status"] == "ok"}
    nameless: dict[tuple, int] = {}                     # folder -> pictures without metadata of a microscope: perhaps their text file was lost
    failed: dict[tuple, int] = {}                       # folder -> micrograph files that could not be read
    for m in micro:
        if m["status"] != "ok":
            failed[(int(m["source_index"]), m["folder"])] = failed.get((int(m["source_index"]), m["folder"]), 0) + 1
    for f in files:                                     # TIFFs that were to be micrographs and could not be opened or whose header could not be read
        name = Path(f["relpath"])
        if name.name.startswith("._") or f["kind"] == "other" and (f["note"] or "").startswith("left out: ") and name.suffix.lower() not in PICTURE_EXT:
            continue                                    # the companion that macOS writes for each file on some drives; an export (known issue 544)
        if f["kind"] in ("tiff_other", "other") and not f["note"] and name.suffix.lower() in PICTURE_EXT:
            nameless[int(f["source_index"]), name.parent.as_posix()] = nameless.get((int(f["source_index"]), name.parent.as_posix()), 0) + 1
        if (f["kind"] in ("tiff_unreadable", "zeiss_tag_unreadable", "zeiss_multiframe")
                or f["kind"] in ("tiff_other", "other") and (f["note"] or "").startswith(("left out: ", "not read: ", "a TIFF by its first bytes, not read"))):
            place = (int(f["source_index"]), Path(f["relpath"]).parent.as_posix())
            failed[place] = failed.get(place, 0) + 1
    for place, some in list(copies.items()):
        copies[place] = [f for f in some if f["id"] in where]
        if len(copies[place]) < len(some):
            failed[place] = failed.get(place, 0) + len(some) - len(copies[place])
    copies = {place: some for place, some in copies.items() if some}
    same_pixels = {d["id"]: d["set_id"] for d in dups if d["kind"] == "pixels"}
    described = set(groups)
    M = ["# Methods paragraphs (generated by SEmProc; edit a copy, not this file)", "",
         "One paragraph per source folder, generated from the vendor metadata of the micrographs in it. "
         "Ranges are minimum to maximum; 'not recorded' means that the metadata hold no value, or none that SEmProc "
         "reads (catalog/missing_fields.csv gives the reason for each file).", ""]
    done = {step: {r["id"] for r in rows or [] if r["status"] == "ok"}
            for step, rows in (("convert", conv), ("render", disp), ("analyse", qual))}
    for (si, folder), rows in sorted(groups.items()):
        M += [f"## Source {si}, folder `{folder}`", "", methods_paragraph(rows, done, same_pixels, others, version) + copies_text(copies.get((si, folder), []), where, (si, folder))
              + not_read_text(failed.get((si, folder), 0)) + nameless_text(nameless.get((si, folder), 0)), ""]
    for (si, folder), n in sorted((k, len(some)) for k, some in copies.items()):
        if (si, folder) not in described:
            M += [f"## Source {si}, folder `{folder}`", "", (f"The {n} micrograph files here are byte-identical copies of files in other folders" if n != 1 else
                                                             "The micrograph file here is a byte-identical copy of a file in another folder")
                  + (", or links to them" if (si, folder) in links else "") + " (role duplicate" + (" or same_file" if (si, folder) in links else "") + " in catalog/files.csv): nothing was converted a second time."
                  + not_read_text(failed.get((si, folder), 0)), ""]
    for (si, folder), n in sorted(failed.items()):
        if (si, folder) not in described and (si, folder) not in copies:
            M += [f"## Source {si}, folder `{folder}`", "", not_read_text(n).strip(), ""]
    (out_dir / "METHODS_sem.md").write_bytes(("\n".join(M) + "\n").encode("utf-8"))

    import numpy
    import tifffile
    import yaml

    cfg_bytes = Path(cfg.source).read_bytes() if getattr(cfg, "source", None) else b""
    info = {"tool": "emproc.sem", "version": __version__,
            "written_utc": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
            "python": sys.version.split()[0], "platform": platform.platform(), "numpy": numpy.__version__,
            "tifffile": tifffile.__version__, "pyyaml": yaml.__version__, "code_commit": git_commit(),
            "config_file": str(cfg.source) if getattr(cfg, "source", None) else None,
            "config_sha256": hashlib.sha256(cfg_bytes).hexdigest() if cfg_bytes else None,
            "steps_requested": getattr(cfg, "requested_steps", None), "argv": getattr(cfg, "argv", None),
            "sources": [str(s) for s in cfg.sources], "work_dir": str(cfg.work_dir),
            "calibration_tolerance": cfg.get("catalog", "calibration_tolerance"),
            "on_calibration_mismatch": cfg.get("catalog", "on_calibration_mismatch")}
    (out_dir / "run_info.json").write_text(json.dumps(info, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"report: {len(micro)} micrographs, {len(groups)} folder paragraph(s)")
    for r in tables["report"]:
        print(f"report: {r['severity']}: {r['file'] or r['id']}: {r['message']}")
    return 1 if any(r["severity"] == "error" for r in stale) else 0
