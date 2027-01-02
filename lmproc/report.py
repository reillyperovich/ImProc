# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.report - STEP 4. Tables that document exactly what happened.

Written to <work_dir>/reports/:
    conversion_log.csv        one row per series: status, verification, second decoder, check of the source file, size, time,
                              pixel-size check
    worked_up_images.csv      the final list of processed images (e.g. for a
                              results appendix): folder, image, source, format of
                              the source file (column `instrument`),
                              dimensions, channels, pixel size, date, files; only
                              series whose conversion status is 'ok'
    worked_up_images_not_ok.csv  the same columns for every other series to convert
                              (FAILED_VERIFICATION, NOT_RUN, ...), never presented
                              as processed images
    channel_table.csv         every channel: vendor name, role, colour, rule, and
                              `carries_fusion` (see below)
    display_ranges.csv        every PNG x channel: lo, hi, saturated fraction
    png_skipped.csv           requested PNG variants not made, and why
    missing_pixel_data.csv    .vsi headers without .ets pixel data (+ copy used)
    derived_not_reprocessed.csv  pre-exported/edited TIFFs and LAS X derived
                              series (FLIM-analysis children, '* separated'),
                              each with its parent acquisition (listed only)
    duplicates.csv            content-identical copies (any root, e.g. backups)
                              and identical-path copies on several roots, with
                              the canonical copy that was used
    folder_date_issues.csv    folder-name dates that match none of the images,
                              and every undated series (status NODATE)
    scale_bars.csv            every PNG with a scale bar: um, px, um/px used
    scale_bar_missing.csv     every PNG WITHOUT a bar and the reason
    sessions_status.csv       sessions.csv rows; unconfirmed ones = TODO
    access_denied.csv         source folders that could not be read
    path_too_long.csv         series held because their output paths would be too long
    metadata_corrections.csv  every OME field filled or corrected, per series
    summary.json              counts, bytes, versions (of this run, and of the
                              conversions: versions_of_conversions)
    METHODS_batch_conversion.md  methods paragraph generated from the above; it
                              does not name the microscope (a TODO line asks for it)
"""
from __future__ import annotations

import functools
import json
import os
import re
from collections import Counter

import pandas as pd

from improc.provenance import written_whole

from . import naming as nm
from .catalog import name_in_the_file, other_zone
from .channels import classified_again
from .complete import COMPLETE, INCOMPLETE, NOT_CHECKED, TO_LOOK_AT
from .czi_names import MOVED
from .convert import (LIF_CHECK, SIZES_COMPARED_SINCE, SECOND_DECODE_NOT_RECORDED, STATUS_RECORD_OF_ANOTHER, STATUS_RECORD_UNREADABLE,
                      STATUS_WRONG_PIXEL_SIZE, recorded_bar_size_check, recorded_conversion, second_decode_status, version_of_record)
from .lif_channels import NONE as NO_CONFOCAL_SETTING
from .render import GROUP_SKIP_VARIANT
from .source_change import mark
from .tables import read_sessions, save_table, table_or_warning, with_names
from .verify import SIZE_CHECK_NOT_RECORDED, SIZE_CONFIRMED, SIZE_MISMATCH, SIZE_NONE, SIZE_NOT_COMPARED, SIZE_REPLACED, planes_of_zeros, repeated_planes


# Statuses of the tables for a series without a record, or whose record says "ok" or cannot be used; no record holds them.
# The last is lmproc.convert.STATUS_RECORD_UNREADABLE.
STATUS_OUTPUT_MISSING = "OUTPUT_MISSING"
STATUS_OUTPUT_CHANGED = "OUTPUT_CHANGED"
STATUS_NOT_RUN = "NOT_RUN"
_WHY = {
    STATUS_NOT_RUN: "no record of a conversion: `convert` has not run for this series, was stopped before its end, or ended "
                    "with an error whose record could not be written (run.log names it)",
    STATUS_RECORD_OF_ANOTHER: "the output under this name was made from another source file or series, or from an earlier state "
                              "of this file (run.log names such files), and this one is not converted yet: run convert (after "
                              "catalog, if the file was changed)",
    STATUS_OUTPUT_MISSING: "the record says ok, but the OME-TIFF is not there: run convert (if it ended with an error, run.log "
                           "names it), or put the file back",
    STATUS_OUTPUT_CHANGED: "the record says ok, but the OME-TIFF has another number of bytes than `convert` verified (a copy that was stopped, "
                           "or another file): run convert, or put the file back",
    STATUS_RECORD_UNREADABLE: "conversion.json cannot be read: run convert",
    STATUS_WRONG_PIXEL_SIZE: "an earlier version wrote a wrong pixel size (status_reason names the axis; in X the scale bar is wrong, "
                             "too): run convert (it needs the source file)",
}


def conversion_status(row: dict) -> tuple:
    """(status, record) of a series, as the tables of the run show them: those of the conversion record that names this
    source and series (lmproc.convert.recorded_conversion; None without one); a record "ok" whose OME-TIFF is not there
    gives (OUTPUT_MISSING, {}), and one whose OME-TIFF has another size than the record says (OUTPUT_CHANGED, {}). The bytes
    themselves are not compared here: `convert`, `analyse` and `improc verify` do that."""
    status, rec = recorded_conversion(row)
    if status == "ok" and not os.path.exists(nm.lp(row["out_tif"])):
        return STATUS_OUTPUT_MISSING, {}
    if status == "ok" and rec.get("output_bytes") not in (None, os.path.getsize(nm.lp(row["out_tif"]))):
        return STATUS_OUTPUT_CHANGED, {}
    return status, rec


def _load_reports(series: pd.DataFrame) -> list[dict]:
    """The conversion record of every series to convert, with its catalogue row under "_row". A record is used only for
    the series that it names, and an "ok" only while the OME-TIFF is there (conversion_status): for every other series
    the status says what is wrong and no value of the record gets into a table."""
    out = []
    for r in series[series.action == "convert"].itertuples():
        row = r._asdict()
        status, rec = conversion_status(row)
        status = status or STATUS_NOT_RUN
        out.append({**rec, "status": status, **({"reason": _WHY[status]} if status in _WHY else {}),
                    "_row": row})
    return out


def derived_table(files: pd.DataFrame, series: pd.DataFrame) -> pd.DataFrame:
    """Listed-not-converted images: edited TIFFs (file level) and LAS X
    derived series (series level, with their parent acquisition)."""
    cols = ["kind", "path", "series", "name", "parent_acquisition", "parent_acquisition_date",
            "rule", "size_xyzct", "bytes"]
    rows = [dict(kind="derived_tif", path=r.path, bytes=r.bytes, rule="pre-exported/edited TIFF")
            for r in files[files.file_class == "derived_tif"].itertuples()]
    if not series.empty and "series_class" in series:
        for r in series[series.series_class == "lasx_derived"].itertuples():
            d = r.acq_local_date
            rows.append(dict(kind="lasx_derived", path=r.path, series=r.series, name=name_in_the_file(r),
                             parent_acquisition=r.parent_acquisition,
                             parent_acquisition_date="" if d is None or d != d else str(d),
                             rule=r.derived_rule, bytes="",
                             size_xyzct=f"{r.size_x}x{r.size_y}x{r.size_z}x{r.size_c}x{r.size_t}"))
    return pd.DataFrame(rows, columns=cols)


def duplicates_table(files: pd.DataFrame) -> pd.DataFrame:
    keep = ["path", "bytes", "payload_bytes", "canonical_copy", "content_sha256", "reason", "converted_copy"]
    d = files[files.file_class == "duplicate"]
    return d[[c for c in keep if c in d]]


# Columns of catalog_files.csv and catalog_series.csv (written by lmproc.catalog) that hold text: names, paths,
# identifiers and labels. pandas infers the type of a column from its values, so a column in which EVERY value is
# all digits came back as numbers: session folders all named like 20240315 or 15579371 stopped the report step with
# TypeError (folder_date_issues), and image names 001, 002, ... lost their leading zeros. read_catalog_csv keeps
# these columns as text; numeric columns (series, sizes, bytes, ...) are read as before.
CATALOG_TEXT_COLUMNS = (
    "root", "path", "rel", "name", "stem", "ext", "session", "session_container", "rel_in_session", "file_class",
    "reason", "reader", "canonical_copy", "content_sha256", "duplicate_relation", "converted_copy", "duplicate_of",
    "series_pixel_sha256", "duplicate_check", "catalog_version", "action", "series_class", "derived_rule", "parent_acquisition", "raw_parent",
    "date_source", "date_status", "date_key", "dates_in_name", "acq_local_date", "name_session",
    "name_session_rule", "out_folder", "naming_status", "construct", "construct_source", "construct_window",
    "construct_fp_channel", "out_base", "out_tif", "out_png_dir", "source_stamp")


def read_catalog_csv(path: str) -> pd.DataFrame:
    """Read catalog_files.csv or catalog_series.csv with every column of CATALOG_TEXT_COLUMNS as text (str).

    Empty cells stay missing (NaN), as before; columns that the file does not have are ignored. An image or a session folder can
    be called NA or None, so these names are read as they are (with_names).
    Raises pandas.errors.EmptyDataError for an empty file, like pandas.read_csv."""
    return with_names(pd.read_csv(path, dtype={c: str for c in CATALOG_TEXT_COLUMNS}), path,
                      ("name", "stem", "out_base", "session", "name_session"))


def _is_date(d) -> bool:
    """True for an acquisition date; False for None and NaN (an undated series)."""
    return d is not None and d == d


def folder_date_issues(series: pd.DataFrame) -> pd.DataFrame:
    """(a) dated session folders whose date matches none of their DATED images
    (status FOLDER_DATE_MISMATCH); (b) every undated series that would have
    been converted (status NODATE) - reported, never given an invented date;
    (c) the images of a dated session folder that are filed under the name of
    another folder, the only one named for their day (status
    FILED_UNDER_OTHER_FOLDER, column filed_under; known issue 473).

    With ``undated.action: convert`` undated series keep the action "convert", so a
    session folder can hold dated and undated series together. Only the dated ones
    take part in (a): an undated series has no date that could match or contradict
    the folder name, and it is listed under (b) instead. A folder whose converted
    series are all undated gives no FOLDER_DATE_MISMATCH row."""
    cols = ["status", "session_folder", "date_in_name", "acquisition_dates", "n_series", "path", "series",
            "name", "date_source", "action", "filed_under"]
    if series.empty:
        return pd.DataFrame(columns=cols)
    fdi = []
    conv = series[series.action == "convert"]
    for sess, g in conv.groupby("session"):
        sess = str(sess)                          # a folder name, even when a caller's frame holds it as a number
        named = nm.dates_in_text(sess)
        # str() of each dated value; None/NaN (undated) are left out. Not Series.astype(str):
        # under pandas >= 3 it keeps missing values as float NaN, and sorting NaN with the
        # date strings raised TypeError when undated series were converted.
        acq = sorted({str(d) for d in g.acq_local_date if _is_date(d)})
        if named and acq and not set(map(str, named)) & set(acq):
            fdi.append(dict(status="FOLDER_DATE_MISMATCH", session_folder=sess,
                            date_in_name=";".join(map(str, named)),
                            acquisition_dates=";".join(acq), n_series=len(g)))
    if "name_session_rule" in series:
        other = conv[conv.name_session_rule.astype(str).str.startswith("folder-named-for-date") & (conv.name_session != conv.session)]
        for (sess, there, day), g in other.groupby(["session", "name_session", other.acq_local_date.astype(str)]):
            fdi.append(dict(status="FILED_UNDER_OTHER_FOLDER", session_folder=str(sess), date_in_name=";".join(map(str, nm.dates_in_text(str(sess)))),
                            acquisition_dates=day, n_series=len(g), path=";".join(sorted(set(g.path))), filed_under=str(there)))
    if "date_status" in series:
        und = series[(series.date_status == "NODATE") & ~series.action.astype(str).str.startswith("skip:")]
        for r in und.itertuples():
            fdi.append(dict(status="NODATE", session_folder=str(r.session),
                            date_in_name=";".join(map(str, nm.dates_in_text(str(r.session)))),
                            acquisition_dates="", n_series=1, path=r.path, series=r.series, name=name_in_the_file(r),
                            date_source=r.date_source, action=r.action))
    return pd.DataFrame(fdi, columns=cols)


def _pixel_size_check_columns(chk) -> dict:
    """Columns of conversion_log.csv for the check of the pixel size against the vendor metadata
    (lmproc.verify.check_pixel_size; since after 1.1.0): the outcome, the policy, and per axis (Z after 1.3.1) both values
    and their relative difference. A record written before the check gives 'not recorded' and empty values."""
    if not isinstance(chk, dict):
        return {"pixel_size_check": "not recorded", "pixel_size_policy": "",
                **{f"pixel_size_{ax}_{k}": "" for ax in ("x", "y", "z")
                   for k in ("bioformats_um", "vendor_um", "relative_difference")}}
    out = {"pixel_size_check": chk.get("outcome", ""), "pixel_size_policy": chk.get("policy", "")}
    for ax in ("x", "y", "z"):
        a = (chk.get("axes") or {}).get(ax) or {}
        for k in ("bioformats_um", "vendor_um", "relative_difference"):
            out[f"pixel_size_{ax}_{k}"] = "" if a.get(k) is None else a[k]
    return out


# whether a second reading of the file confirms the pixel size in X, which the scale bar uses, and why not (lmproc.verify.bar_size_check)
SIZE_X_COLUMNS = ("pixel_size_x_check", "pixel_size_x_note")
# the columns of conversion_log.csv and of the worked_up_images tables, for a table without a row
LOG_COLUMNS = ["out_folder", "image", "status", "source", "series", "ome_tiff", "output_MB", "uncompressed_MB",
               "planes_identical_tifffile", "planes_identical_bioformats", "ome_xml_schema_valid", "second_decoder",
               "second_decoder_reason", "source_check", "source_check_note", "original_metadata_annotations", "seconds",
               *_pixel_size_check_columns(None), "status_reason", *SIZE_X_COLUMNS]
WORKED_UP_COLUMNS = ["out_folder", "image", "file_class", "acquisition_date", "date_source", "source_relpath",
                     "source_root", "source_series", "instrument", "construct", "construct_window", "naming_status",
                     "size_xyzct", "dtype", "pixel_size_um", "z_step_um", "channels", "ome_tiff", "status", "n_png"]


def output_now(row: dict, record: dict) -> str:
    """The file of a conversion record where it is now ("" for a record without an output): the record holds the path of
    the day of the conversion, and the archive can be on another drive or system since. What follows .../tif/ is the same."""
    was = str(record.get("output") or "").replace("\\", "/")
    if "/tif/" not in was:
        return was
    return os.path.join(os.path.dirname(row["out_tif"]), *was.rsplit("/tif/", 1)[1].split("/"))


def _second_decoder_note(record: dict) -> str:
    """Why the second decoder did not compare the series or found a difference, and what it noticed in the source."""
    rec = (record.get("verification") or {}).get("second_decoder") or {}
    return "; ".join(str(rec[k]) for k in ("reason", "warning") if rec.get(k))


def source_checks(wd: str, log=print) -> dict:
    """{path: row} of <work_dir>/source_checks.csv: what the last `convert` found for each source file; {} without it."""
    table = table_or_warning(os.path.join(wd, "source_checks.csv"), log)
    return {} if table is None or "path" not in table else {r["path"]: r for r in table.to_dict("records")}


def source_check_of(record: dict, last: dict) -> dict:
    """What the tables and texts say about the source file of an image (lmproc/complete.py): the check in its record, or the last one of the source file (last) when a
    version up to 1.3.0 wrote the record. Of a .czi that ZEN divided into several files, 1.4.0 looked at one file only, so its "complete" is not taken for the image:
    the files that lie there now can be others than those that it was made of."""
    chk = record.get("source_check") or last
    parts = [p for p in record.get("source_used_files_sha256") or {} if p.lower().endswith(".czi")]
    if len(parts) > 1 and version_of_record(record) < SIZES_COMPARED_SINCE and chk.get("outcome") == COMPLETE:
        said = (f"version 1.4.0 or earlier made this image of {len(parts)} files and did not look at each of them; what the last run of convert found in the files that are "
                "there now is in source_checks.csv")
        chk = dict(outcome=NOT_CHECKED, warning=f"{said}. {chk['warning']}" if chk.get("warning") else said)
    now, then = (str(x.get("warning") or "") for x in (last, chk))
    if MOVED in now and MOVED not in then:                       # another point that those versions did not look for
        chk = {**chk, "warning": now if then in now else f"{then}. {now}"}
    return chk


def build_reports(cfg: dict, versions: dict, log=print, replaced: dict | None = None) -> dict:
    """The tables and texts of the step report. replaced: the series whose source file is another one now (source_change.replaced_sources)."""
    wd = cfg["work_dir"]
    rd = os.path.join(wd, "reports")
    os.makedirs(rd, exist_ok=True)
    files = read_catalog_csv(os.path.join(wd, "catalog_files.csv"))
    series = mark(read_catalog_csv(os.path.join(wd, "catalog_series.csv")), replaced or {})
    reps = _load_reports(series)
    checks = source_checks(wd, log)

    conv = series[series.action == "convert"]
    pngs = {d: nm.files_by_base(d, g.out_base, ".png") for d, g in conv.groupby("out_png_dir")}

    log_rows, wu, ch_rows, corr, csn = [], [], [], [], []
    for d in reps:
        r = d["_row"]
        v = d.get("verification", {})
        bfv = v.get("bioformats_readback", {}).get("checks", {})
        chk = source_check_of(d, checks.get(r["path"]) or {})
        log_rows.append(dict(
            out_folder=r["out_folder"], image=r["out_base"], status=d["status"], source=r["path"],
            series=r["series"], ome_tiff=output_now(r, d), output_MB=round(d.get("output_bytes", 0) / 1e6, 2),
            uncompressed_MB=round(d.get("uncompressed_bytes", 0) / 1e6, 2),
            planes_identical_tifffile=str(v.get("checks", {}).get("planes_identical", "")),
            planes_identical_bioformats=str(bfv.get("planes_identical", "")),
            ome_xml_schema_valid=v.get("ome_xml_schema_valid"),
            second_decoder="" if d["status"] in _WHY else second_decode_status(d),
            second_decoder_reason=_second_decoder_note(d),
            source_check=chk.get("outcome", ""),
            source_check_note=". ".join(filter(None, (chk.get("warning") or (chk.get("reason", "") if chk.get("outcome") in (INCOMPLETE, NOT_CHECKED) else ""),
                                                      *([planes_of_zeros(d), repeated_planes(d)] if d["status"] == "ok" else [])))).replace(".. ", ". "),
            original_metadata_annotations=v.get("checks", {}).get("original_metadata_annotations"),
            seconds=d.get("seconds", {}).get("total"),
            **_pixel_size_check_columns(v.get("pixel_size_check")), status_reason=d.get("reason", ""),
            **dict(zip(SIZE_X_COLUMNS, recorded_bar_size_check(r) or ("", "")))))
        chans = json.loads(r["channels"])
        if isinstance(d.get("channels"), list) and len(d["channels"]) == len(chans):
            chans = classified_again(d["channels"], r["channels"])      # as written at conversion (CSMIP names: lmproc/csmip.py), with the role of this version
        if r.get("file_class") == "cs_projection":
            nr = d.get("channel_name_inheritance") or {}
            csn.append(dict(out_folder=r["out_folder"], image=r["out_base"], status=nr.get("status", "not-recorded"),
                            names="; ".join(str(x) for x in nr.get("names") or []),
                            parent=nr.get("parent", ""), parent_series=nr.get("parent_series"),
                            parent_out_base=nr.get("parent_out_base", ""), reason=nr.get("reason", ""),
                            min_equal_fraction=nr.get("min_equal_fraction"),
                            equal_fraction_diag="; ".join(f"{row_[i]:.6f}" for i, row_ in enumerate(nr.get("equal_fraction") or [])
                                                          if i < len(row_))))
        cons = r.get("construct") or ""
        cons = "" if cons != cons else str(cons)
        # the colour that carries the fusion comes from the matched construct
        # rule (dated window); older catalogues without the column -> green.
        # Column carries_fusion: for images whose label is a PRIMARY label (prefix in
        # config constructs.primary_label_prefixes, lmproc.constructs), 'yes (<first word
        # of the label>)' for the FL channel of the rule's fp_channel colour, 'no fusion'
        # for every other FL channel; empty otherwise.
        fp = r.get("construct_fp_channel", "green")
        fp = "green" if fp is None or fp != fp else str(fp)
        prefixes = tuple((cfg.get("constructs") or {}).get("primary_label_prefixes") or ())
        for c in chans:
            is_primary = any(cons.startswith(p) for p in prefixes)
            carries = ("yes (" + cons.split(" ")[0] + ")") if is_primary and fp and c.get("colour") == fp \
                and c.get("role") == "FL" else ("no fusion" if is_primary and c.get("role") == "FL" else "")
            ch_rows.append(dict(image=r["out_base"], out_folder=r["out_folder"], carries_fusion=carries,
                                **{k: c.get(k) for k in ("index", "name", "role", "colour", "rule", "detector", "dye", "gating")}))
        for k, val in (d.get("enriched") or {}).items():
            corr.append(dict(image=r["out_base"], field=k, value=val, out_folder=r["out_folder"]))
        px, pz = catalogue_pixel_size_x(r), r.get("physical_size_z_um")
        written = d.get("physical_size_written") or {}      # what the OME-TIFF holds, also a vendor value (1.2.0 and later)
        px, pz = (written[ax].get("um") if written.get(ax) else v for ax, v in (("x", px), ("z", pz)))
        n_png = len(pngs[r["out_png_dir"]].get(r["out_base"], ()))
        wu.append(dict(
            out_folder=r["out_folder"], image=r["out_base"], file_class=r["file_class"],
            acquisition_date=r["acq_local_date"], date_source=r["date_source"],
            source_relpath=r["rel"], source_root=r["root"], source_series=r["series"],
            instrument=instrument_text(r), construct=r.get("construct", ""),
            construct_window=r.get("construct_window", ""),
            naming_status=r.get("naming_status", ""), size_xyzct=f'{r["size_x"]}x{r["size_y"]}x{r["size_z"]}x{r["size_c"]}x{r["size_t"]}',
            dtype=r["pixel_type"], pixel_size_um=px, z_step_um=pz if pz == pz else "",
            channels="; ".join(f'{c.get("name")} [{c.get("role")}{"/" + c["colour"] if c.get("colour") else ""}]' for c in chans),
            ome_tiff=os.path.relpath(output_now(r, d), cfg["output_root"]) if d.get("output") else "",
            status=d["status"], n_png=n_png))
    # a catalogue in which every series is held or skipped gives tables without a row, with their columns
    log_df = pd.DataFrame(log_rows) if log_rows else pd.DataFrame(columns=LOG_COLUMNS)
    wu_df = (pd.DataFrame(wu) if wu else pd.DataFrame(columns=WORKED_UP_COLUMNS)).sort_values(["out_folder", "image"])
    save_table(log_df, os.path.join(rd, "conversion_log.csv"))
    # processed images = verified conversions only; the other rows keep the same columns in a second table
    save_table(wu_df[wu_df.status == "ok"], os.path.join(rd, "worked_up_images.csv"))
    save_table(wu_df[wu_df.status != "ok"], os.path.join(rd, "worked_up_images_not_ok.csv"))
    save_table(pd.DataFrame(ch_rows), os.path.join(rd, "channel_table.csv"))
    save_table(pd.DataFrame(corr), os.path.join(rd, "metadata_corrections.csv"))
    save_table(pd.DataFrame(csn, columns=["out_folder", "image", "status", "names", "parent", "parent_series", "parent_out_base",
                                          "reason", "min_equal_fraction", "equal_fraction_diag"]), os.path.join(rd, "csmip_channel_names.csv"))

    # file-level lists
    keep = ["path", "bytes", "payload_bytes", "reason", "converted_copy"]
    save_table(files[files.file_class.isin(["header_only", "unreadable"])][["file_class"] + keep], os.path.join(rd, "missing_pixel_data.csv"))
    save_table(derived_table(files, series), os.path.join(rd, "derived_not_reprocessed.csv"))
    save_table(duplicates_table(files), os.path.join(rd, "duplicates.csv"))
    fdi = folder_date_issues(series)
    save_table(fdi, os.path.join(rd, "folder_date_issues.csv"))

    # sessions table with explicit TODO status for rows the owner has not confirmed
    sess_path = os.path.join(cfg["config_dir"], "sessions.csv")
    sess = read_sessions(sess_path) if os.path.exists(sess_path) else pd.DataFrame()
    if not sess.empty:
        sess["status"] = ["CONFIRMED" if o.strip() else "TODO: organism not confirmed by owner"
                          for o in sess.organism_confirmed]
    save_table(sess, os.path.join(rd, "sessions_status.csv"))
    here = sess if sess.empty or "in_current_catalogue" not in sess else sess[sess.in_current_catalogue.astype(str).str.lower() != "false"]     # known issue 665
    n_todo = int((here.status != "CONFIRMED").sum()) if not here.empty else 0

    # PNG manifest pieces written by render step; catalogue lists
    converted = series[series.action == "convert"]
    now = set(zip(converted.out_folder.astype(str), converted.out_base.astype(str)))
    series_of = nm.SeriesOfRows(now)

    @functools.cache
    def of_now(name, folder, path, variant):
        """Not a row of an image that has another folder or name now. A member of a display group that is no image of the catalogue is a row "folder/name"."""
        return (folder, name) in now or (variant == GROUP_SKIP_VARIANT and "/" in name) or bool(series_of(name, folder, path) & now)
    shown = {(str(r.out_folder), str(r.out_base)): set(pngs[r.out_png_dir].get(r.out_base, ())) for r in conv.itertuples()}

    def png_gone(name, folder, png):
        """A row of a PNG that is not there now: `convert` moved it aside, and `render` has not made it again (known issue 460)."""
        return (folder, name) in shown and png not in ("", "nan") and re.split(r"[\\/]", png)[-1] not in shown[folder, name]
    n_rows, tables = {}, {}                        # None: the table cannot be read, so the number is not known
    for name in ("display_ranges.csv", "png_skipped.csv", "scale_bars.csv", "scale_bar_missing.csv",
                 "access_denied.csv", "excluded_paths.csv", "path_too_long.csv"):
        src = os.path.join(wd, name)
        table = table_or_warning(src, log)                                          # 001 stays 001
        if table is not None and "base" in table:
            cells = zip(table["base"], *(table[c] if c in table else [""] * len(table) for c in ("out_folder", "file", "variant")))
            table = table[pd.Series([of_now(*c) for c in cells], index=table.index, dtype=bool)]
            if "png" in table and "out_folder" in table:
                table = table[pd.Series([not png_gone(*map(str, c)) for c in zip(table["base"], table["out_folder"], table["png"])], index=table.index, dtype=bool)]
        n_rows[name] = None if table is None else len(table)
        tables[name] = table
        if table is not None and os.path.exists(src):
            if len(table.columns):
                save_table(table, os.path.join(rd, name))
            else:
                open(os.path.join(rd, name), "w").close()

    ok = log_df[log_df.status == "ok"]             # the sizes of the verified files alone: a refused one is in tif/_failed/
    off = tables["scale_bar_missing.csv"]
    fc = files.file_class.value_counts().to_dict()
    scl = series.series_class.value_counts().to_dict() if "series_class" in series else {}
    summary = {
        "files_found": int(len(files)), "file_classes": {k: int(v) for k, v in fc.items()},
        "series_classes": {k: int(v) for k, v in scl.items()},
        "series_actions": {k: int(v) for k, v in series.action.value_counts().items()},
        "series_nodate": int((fdi.status == "NODATE").sum()) if len(fdi) else 0,
        "series_held_path_too_long": n_rows["path_too_long.csv"],
        "sessions_todo": n_todo,
        "pngs_with_scale_bar": n_rows["scale_bars.csv"],
        "pngs_without_scale_bar": n_rows["scale_bar_missing.csv"],
        "folders_access_denied": n_rows["access_denied.csv"],
        "undated_of_series_converted_ok": int(((wu_df.status == "ok") & wu_df.acquisition_date.isna()).sum()),
        "sources": cfg.get("sources"), "output_root": cfg.get("output_root"),
        "series_converted_ok": int((log_df.status == "ok").sum()),
        # of these, how many an independent second decoder compared ("identical"), and how many it did not
        "second_decode_of_series_converted_ok": {
            k.replace(" ", "_"): int(((log_df.status == "ok") & (log_df.second_decoder == k)).sum())
            for k in ("identical", "not compared", SECOND_DECODE_NOT_RECORDED)},
        # ... and how many come from a source file that was found complete, or can miss planes (lmproc/complete.py)
        "source_check_of_series_converted_ok": {
            (k or "not recorded").replace(" ", "_"): int(((log_df.status == "ok") & (log_df.source_check == k)).sum())
            for k in (COMPLETE, *TO_LOOK_AT, INCOMPLETE, NOT_CHECKED, "")},
        # ... and of how many the data of some planes are damaged in the source file (convert.on_incomplete_source: convert)
        "with_damaged_planes_of_series_converted_ok": int(((log_df.status == "ok") & log_df.second_decoder_reason.astype(str).str.contains("their data are damaged")).sum())
        if "second_decoder_reason" in log_df else 0,
        # ... and from a mosaic of which Bio-Formats draws some channels beside the others (lmproc/czi_names.py, moved_planes)
        "from_mosaics_with_moved_channels_of_series_converted_ok": int(((log_df.status == "ok") & log_df.source_check_note.astype(str).str.contains(MOVED)).sum()),
        # ... and whether a second reading of the file, not by Bio-Formats, confirms the pixel size in X, on which the scale bars rest
        "pixel_size_x_of_series_converted_ok": {k: int(v) for k, v in
                                                log_df[log_df.status == "ok"]["pixel_size_x_check"].value_counts().items() if k},
        "source_formats_of_series_converted_ok": _source_formats(reps),
        "lif_channels_of_series_converted_ok": _lif_channels(reps),
        "series_failed": int((~log_df.status.isin(["ok", STATUS_NOT_RUN])).sum()),
        "series_not_run": int((log_df.status == STATUS_NOT_RUN).sum()),
        "output_folders": sorted(wu_df.out_folder.unique().tolist()),
        "ome_tiff_GB": round(ok.output_MB.sum() / 1e3, 2),
        "uncompressed_GB": round(ok.uncompressed_MB.sum() / 1e3, 2),
        "zlib_levels_of_conversions": _zlib_levels(reps),
        "analysis_of_series_converted_ok": _analyses(reps, cfg, rd, log),
        "display_ranges_of_pngs": _display_ranges(tables["display_ranges.csv"]),
        "pngs_drawn_with_other_channel_colours": _drawn_otherwise(tables["display_ranges.csv"], ch_rows),
        # for the methods paragraph, which says a thing only where it was done (known issue 579)
        "scale_bars_of_pngs": _scale_bars(tables["scale_bars.csv"]),
        "projections_of_time_series": _over_time(tables["display_ranges.csv"]),
        "images_with_cellsens_emission_moved": len({(c["out_folder"], c["image"]) for c in corr if str(c["field"]).endswith(".EmissionWavelength(corrected)")}),
        "images_with_flim_channels": len({(c["out_folder"], c["image"]) for c in ch_rows if c.get("role") == "FLIM_AUX"}),
        "pngs_without_scale_bar_switched_off": 0 if off is None or "reason" not in off else
        int(off["reason"].astype(str).str.contains("disabled in config").sum()),
        "png_files": int(wu_df.n_png.sum()),
        "csmip_channel_names": {k: int(v) for k, v in pd.Series([x["status"] for x in csn], dtype=object).value_counts().items()},
        "versions": versions, "versions_of_conversions": _conversion_versions(reps),
        "config": {k: cfg.get(k) for k in ("timezone", "tiff", "render", "constructs")},
        "timezone_of_the_catalogue": other_zone(series, cfg) or cfg.get("timezone"),
    }
    with written_whole(os.path.join(rd, "summary.json"), []) as tmp, open(tmp, "w", encoding="utf8") as fh:
        json.dump(summary, fh, indent=1, default=str)
    with written_whole(os.path.join(rd, "METHODS_batch_conversion.md"), []) as tmp, open(tmp, "w", encoding="utf8") as fh:
        fh.write(methods_text(summary, cfg))
    if fc.get("unreadable"):
        log(f"  WARNING: {int(fc['unreadable'])} image file(s) could not be read by catalog and no image was made of them in this run (reports/missing_pixel_data.csv says why)")
    log(f"reports -> {rd}")
    return summary


# What the extension of a source file says for certain: the format and its vendor. Files of one format come from many
# microscopes, so no microscope is named here, in the tables or in the methods paragraph (known issue 47).
_FORMAT_NAMES = {".vsi": "Evident/Olympus .vsi", ".oif": "Evident/Olympus .oif", ".oib": "Evident/Olympus .oib",
                 ".oir": "Evident/Olympus .oir", ".lif": "Leica .lif", ".czi": "Zeiss .czi", ".lsm": "Zeiss .lsm",
                 ".nd2": "Nikon .nd2", ".ims": "Imaris .ims"}


def format_name(ext) -> str:
    """Name of the file format of a source file, from its extension; an unknown extension is returned as it is."""
    ext = str(ext).lower()
    return _FORMAT_NAMES.get(ext, ext)


def instrument_text(r) -> str:
    """Text of the column `instrument`, and of the cover of the combined PDF: the microscope is not determined; the format
    of the source file is given."""
    ext = r.get("ext")
    return f"not determined ({format_name(ext if isinstance(ext, str) else os.path.splitext(str(r.get('path')))[1])})"


def catalogue_pixel_size_x(r):
    """The pixel size in X that `catalog` read, or found for a file without one (column `enrich`)."""
    px = r.get("physical_size_x_um")
    enr = json.loads(r["enrich"]) if isinstance(r.get("enrich"), str) else {}
    return px if px == px and px else enr.get("physical_size_x_um")


def _source_formats(rows: list[dict]) -> dict:
    """{extension: number of source files} of the series converted ok (each source file is counted once)."""
    files = {(str(r["_row"]["ext"]).lower(), str(r["_row"]["path"])) for r in rows if r["status"] == "ok"}
    return dict(sorted(Counter(ext for ext, _ in files).items()))


# The versions that made the OME-TIFFs. A report can be written by a later version than the conversions (KNOWN_ISSUES 48).
CONVERSION_VERSIONS = ("lmproc", "git_commit", "bioformats", "jpype", "liffile", "tifffile", "imagecodecs")


def _lif_channels(reps: list[dict]) -> dict:
    """Of the .lif series converted ok: for how many the dyes and wavelengths in the OME-TIFF were compared with the
    confocal setting in the file, and how many an earlier version converted, which did not do so (known issue 101)."""
    of_lif = [d.get(LIF_CHECK) for d in reps if d["status"] == "ok" and str(d["_row"]["path"]).lower().endswith(".lif")]
    return {"compared": sum(bool(x) and x.get("status") != NO_CONFOCAL_SETTING for x in of_lif), "of_an_earlier_version": of_lif.count(None)}


def _conversion_versions(reps: list[dict]) -> dict:
    """{program: {version: number of series}} of the series converted ok, from their conversion records."""
    out = {}
    for k in CONVERSION_VERSIONS:
        n = Counter(str((d.get("versions") or {}).get(k) or "not recorded") for d in reps if d["status"] == "ok")
        out[k] = dict(sorted(n.items()))
    return out


def _zlib_levels(reps: list[dict]) -> dict:
    """{level: number of series} of the series converted ok, from their conversion records: the setting can have been changed since."""
    n = Counter()
    for d in reps:
        if d["status"] == "ok":
            level = re.search(r"level (\d+)", str((d.get("writer") or {}).get("compression")))
            n[level.group(1) if level else "not recorded"] += 1
    return dict(sorted(n.items()))


def _analyses(reps: list[dict], cfg: dict, reports: str, log) -> dict:
    """Of the series converted ok: how many have a complete analysis of the present image ("ok"), how many `analyse` refused, or
    left with a status other than ok ("not_ok"), how many have figures of this image that the next `analyse` makes again, because this
    version or the present settings of `render` draw them otherwise ("made_again"), and how many have none ("none")."""
    from . import analysis as an
    acfg = an.settings(cfg)
    table = table_or_warning(os.path.join(reports, "analysis_skipped.csv"), log)
    refused = set()
    if table is not None and {"kind", "series", "out_folder"} <= set(table):
        whole = table[table["kind"] == "all"]
        refused = set(zip(whole["out_folder"].astype(str), whole["series"].astype(str)))
    n = Counter()
    for d in reps:
        if d["status"] == "ok":
            row = d["_row"]
            status = an.analysis_status(row, acfg)[0]
            n["not_ok" if (str(row["out_folder"]), str(row["out_base"])) in refused else
              "made_again" if status in (an.STATUS_OF_AN_EARLIER_READING, an.STATUS_IN_FALSE_COLOURS, an.STATUS_DRAWN_OTHERWISE) else
              "not_ok" if status not in (None, "ok") else status or "none"] += 1
    return {k: n[k] for k in ("ok", "not_ok", "made_again", "none")}


def _display_ranges(table):
    """How the display ranges of the PNGs were set, from display_ranges.csv (one row per PNG and channel): the number of PNGs with the
    percentiles of the image itself, with the range of a display group (of its reference, or fixed grey values) and of colour cameras;
    and the percentiles that were used, {"fluorescence" or "transmitted light": {"1.0th-99.99th": number of PNGs}}. None when the table
    cannot be read."""
    if table is None:
        return None
    pngs, used = {}, {}
    for r in table.to_dict("records") if "png" in table else []:
        try:
            pct = [float(x) for x in json.loads(str(r.get("percentiles")))]
        except (TypeError, ValueError):           # fixed grey values, or a colour camera
            pct = None
        how = r.get("range_source")               # since 1.2.0
        how = how if isinstance(how, str) and how else "own percentiles" if pct else "colour camera"
        kind = {"own percentiles": "own", "reference": "reference", "fixed": "fixed"}.get(how, "colour_camera")
        pngs.setdefault(kind, set()).add(r["png"])
        if kind == "own" and pct:
            role = "transmitted light" if r.get("role") == "TL" else "fluorescence"
            used.setdefault(role, {}).setdefault(f"{pct[0]}th-{pct[1]}th", set()).add(r["png"])
    return {**{k: len(pngs.get(k, ())) for k in ("own", "reference", "fixed", "colour_camera")},
            "percentiles": {k: {p: len(x) for p, x in v.items()} for k, v in used.items()}}


def _drawn_otherwise(table, channels: list) -> int:
    """The number of PNGs whose channels had another role or colour when they were drawn than the catalogue gives them now: those of an earlier version, when
    `render` was left out after the change (known issue 678). table: display_ranges.csv; channels: the rows of channel_table.csv."""
    if table is None or not {"png", "out_folder", "base", "channel", "role", "colour"} <= set(table):
        return 0
    now = {(str(c["out_folder"]), str(c["image"]), str(c["index"])): c for c in channels}
    other = set()
    for r in table.to_dict("records"):
        c = now.get((str(r["out_folder"]), str(r["base"]), str(r["channel"]).split(".")[0]))
        if str(r["colour"]) == "native" or str(r["role"]) in ("", "nan", "None"):           # a colour picture: it has no role of a channel
            continue
        if c and (str(r["role"]) != str(c["role"]) or str(r["colour"]) not in ("grey", "nan", "", "None", str(c["colour"]))):
            other.add(r["png"])
    return len(other)


def _scale_bars(table):
    """{"fractions": the target_fraction with which the bars of scale_bars.csv were chosen, "lengths_um": their lengths}: the setting can
    have been changed since the PNGs were made. None when the table cannot be read or has not these columns."""
    if table is None or not {"target_fraction", "scale_bar_um"} <= set(table):
        return None
    of = lambda c: sorted({float(x) for x in pd.to_numeric(table[c], errors="coerce").dropna()})
    return {"fractions": of("target_fraction"), "lengths_um": of("scale_bar_um")}


def _over_time(table):
    """{"over_t": number of PNGs of time series that are projections over T, "first": of the first time point}, from the variants in
    display_ranges.csv. None when the table cannot be read."""
    if table is None or not {"png", "variant"} <= set(table):
        return None
    v = table.drop_duplicates("png")["variant"].astype(str)
    return {"over_t": int(v.str.endswith("__Tmax").sum()), "first": int(v.str.endswith("__t0").sum())}


def _range_text(s: dict, r: dict) -> str:
    """How the display ranges were set, for the methods paragraph: from display_ranges.csv and not from the configuration, which can
    have been changed since. "" when that table cannot be read or holds no PNG."""
    d = s.get("display_ranges_of_pngs") or {}
    if "display_ranges_of_pngs" in s and not any(d.get(k) for k in ("own", "reference", "fixed", "colour_camera")):
        return ""
    used = d.get("percentiles") or {}
    pct = {}
    for role, key in (("fluorescence", "fl_percentiles"), ("transmitted light", "tl_percentiles")):
        found = used.get(role) or {f"{r[key][0]}th-{r[key][1]}th": 0}
        pct[role] = " or ".join(p if len(found) == 1 else f"{p} ({n} PNGs)" for p, n in found.items())
    out = []
    if d.get("own") or not any(d.get(k) for k in ("reference", "fixed", "colour_camera")):
        out.append(f"""to the {pct['fluorescence']}
percentile for fluorescence and for channels whose kind is not known, and the {pct['transmitted light']}
percentile for transmitted light""")
    if d.get("reference"):
        out.append(f"in {d['reference']} PNGs to\nthat of the reference image of their display group")
    if d.get("fixed"):
        out.append(f"in {d['fixed']} PNGs to\nthe fixed grey values of their display group")
    if d.get("colour_camera"):
        out.append(f"in {d['colour_camera']} PNGs of\ncolour pictures (of a colour camera, or snapshots of the microscope software) to all grey values that the image can hold")
    return "set " + ", or ".join(out)


def _version_text(found: dict, of_this_run) -> str:
    """The version for the methods paragraph; several versions each with its number of series; without any series
    converted ok, that of this run."""
    if not found:
        return str(of_this_run)
    if len(found) == 1:
        return next(iter(found))
    each = [f"{v} ({n} series)" for v, n in found.items()]
    return ", ".join(each[:-1]) + " and " + each[-1]


def _n(s: dict, key: str) -> str:
    """A number of the summary; None is one that is not known, because its table could not be read."""
    n = s.get(key, 0)
    return "an unknown number of" if n is None else str(n)


def _size_text(s: dict) -> str:
    """The sentence on the second reading of the pixel size; "" for a summary that does not hold the counts."""
    n = s.get("pixel_size_x_of_series_converted_ok") or {}
    said = [f"{n[k]} {words}" for k, words in (
        (SIZE_CONFIRMED, "confirmed"),
        (SIZE_REPLACED, "replaced by the size that the file states, because Bio-Formats gave another one"),
        (SIZE_MISMATCH, "kept although the file states another one (convert.on_pixel_size_mismatch: ome)"),
        (SIZE_NOT_COMPARED, "not confirmed by a second value (the reason for each image is in the column pixel_size_x_note)"),
        (SIZE_CHECK_NOT_RECORDED, "converted by a version without this check"),
        (SIZE_NONE, "without a pixel size")) if n.get(k)]
    return "" if not said else ("The pixel size in X was compared with a second value that was read from the source file, where there was one. "
                                f"Of the {sum(n.values())} OME-TIFFs: " + "; ".join(said) + " (conversion_log.csv). A wrong setting at the "
                                "microscope cannot be found in this way. ")


def methods_text(s: dict, cfg: dict) -> str:
    v = {**s["versions"], **{k: _version_text((s.get("versions_of_conversions") or {}).get(k), s["versions"].get(k))
                             for k in CONVERSION_VERSIONS}}
    fc = s["file_classes"]
    t, r = cfg["tiff"], cfg["render"]
    from .scalebar import settings as _sbs
    sb = _sbs(r)
    drawn = s.get("scale_bars_of_pngs") or {}
    mants, fractions, lengths = sb["allowed_mantissas"], drawn.get("fractions") or [float(sb["target_fraction"])], drawn.get("lengths_um") or []
    # the digits of the setting stand only when the bars that were drawn have them
    ours = all(any(abs(x / (float(m) * 10.0 ** n) - 1) < 1e-6 for m in mants for n in range(-6, 8)) for x in lengths)
    bar_rule = (f"{'/'.join(map(str, mants))} x 10^n um" if ours else "see scale_bars.csv") + ",\nthe value closest to " + " or ".join(f"{100 * x:g}%" for x in fractions)
    n_bars, n_off = s.get("pngs_with_scale_bar", 0), s.get("pngs_without_scale_bar_switched_off") or 0
    off_text = f",\nor drawn while the bars were switched off ({n_off} PNGs)," if n_off else ","
    bar_text = ("TODO: whether the PNGs have a scale bar is not known here, because scale_bars.csv and scale_bar_missing.csv hold no row: "
                "run the step render.") if n_bars == 0 and s.get("pngs_without_scale_bar") == 0 else (
        "No scale bar was drawn on the PNGs (switched off in the settings).") if n_bars == 0 and not sb["enabled"] else (
        f"No PNG has a scale bar; the reasons are listed ({_n(s, 'pngs_without_scale_bar')} PNGs).") if n_bars == 0 else (
        f"""PNGs carry a burned-in scale bar ({_n(s, 'pngs_with_scale_bar')} PNGs), whose length ({bar_rule} of the image width) was computed from the OME
physical pixel size (X) corrected for any display block-averaging; bar length
in um and pixels is recorded per PNG. Images without a calibrated pixel size,
or too small for a bar and its label{off_text} received no bar and are listed with the
reason ({_n(s, 'pngs_without_scale_bar')} PNGs).""")
    todo_line = (f"\nTODO: {s['sessions_todo']} session row(s) have organism/description NOT confirmed by "
                 "the owner (sessions_status.csv); folder names using them are provisional.\n"
                 if s.get("sessions_todo") else "")
    formats = ", ".join(f"{n} {format_name(ext)}" for ext, n in
                        (s.get("source_formats_of_series_converted_ok") or {}).items()) or "none converted"
    n_fail, n_not_run = int(s.get("series_failed") or 0), int(s.get("series_not_run") or 0)
    n_held = int(s.get("series_held_path_too_long") or 0)
    n_undated = int((s.get("series_actions") or {}).get("hold:NODATE") or 0)
    undated_line = (f"\nNOT CONVERTED: {n_undated} series, held because they have no date (folder_date_issues.csv).\n" if n_undated else "")
    done = s.get("analysis_of_series_converted_ok") or {}
    n_bad, n_again = int(done.get("not_ok") or 0), int(done.get("made_again") or 0)
    n_none = int(done.get("none") or 0) if done.get("ok") or n_bad or n_again else 0
    analysis_line = (f"\nNOT ANALYSED: of the {s['series_converted_ok']} verified OME-TIFFs, {n_bad} have an analysis that failed, is not "
                     f"complete or is not of the present image (analysis_skipped.csv, run.log), and {n_none} have none.\n"
                     if n_bad or n_none else "")
    analysis_line += (f"\nTODO: the figures or tables of analyse of {n_again} of the {s['series_converted_ok']} verified OME-TIFFs are of an "
                      "earlier version, or have another display range than render uses now: run the step analyse, which makes them again.\n"
                      if n_again else "")
    held_line = (f"\nNOT CONVERTED: {n_held} series, because their output paths would be too long for Windows "
                 "(path_too_long.csv).\n" if n_held else "")
    fail_line = (f"\nNOT VERIFIED: {n_fail} series failed verification and {n_not_run} series were not run "
                 "(status per series in conversion_log.csv, rows in worked_up_images_not_ok.csv); they are not "
                 f"among the {s['series_converted_ok']} verified OME-TIFFs.\n" if (n_fail or n_not_run) else "")
    src = s.get("source_check_of_series_converted_ok") or {}
    n_look = [int(src.get(k) or 0) for k in ("ends_in_zeros", "not_closed", "incomplete")]
    source_line = (f"\nTODO: {sum(n_look)} of the {s['series_converted_ok']} verified OME-TIFFs come from source files that end in "
                   f"zeros ({n_look[0]}), were not closed by the program that recorded them ({n_look[1]}) or are incomplete "
                   f"or cannot be read as they are ({n_look[2]}). Planes can be missing or wrong in them: compare these files with the originals, or the "
                   "images with the software of the microscope (columns source_check and source_check_note of conversion_log.csv).\n" if any(n_look) else "")
    n_unknown = int(src.get("not_checked") or 0) + int(src.get("not_recorded") or 0)
    source_line += (f"\nNote: whether the source file is complete was not checked for {n_unknown} of the {s['series_converted_ok']} verified OME-TIFFs: ImProc does not "
                    "know the structure of the file, could not read it, or the image is of an earlier version (columns source_check and source_check_note of conversion_log.csv).\n" if n_unknown else "")
    n_damaged = int(s.get("with_damaged_planes_of_series_converted_ok") or 0)
    source_line += (f"\nTODO: of {n_damaged} of the {s['series_converted_ok']} verified OME-TIFFs the data of some planes are damaged in the source file. They were converted all the "
                    "same (convert.on_incomplete_source: convert, or by an earlier version), and the pixels of these planes can be wrong: the verification shows only that they are those "
                    "that Bio-Formats read. The column second_decoder_reason of conversion_log.csv names the planes: leave them out of every measurement, and say so here.\n" if n_damaged else "")
    n_moved = int(s.get("from_mosaics_with_moved_channels_of_series_converted_ok") or 0)
    source_line += (f"\nTODO: {n_moved} of the {s['series_converted_ok']} verified OME-TIFFs come from `.czi` files with a mosaic whose tiles do not begin at the same "
                    "place in all channels, Z positions or time points. Bio-Formats draws them from one corner, so that these planes lie some pixels beside "
                    "each other. The column source_check_note of conversion_log.csv says which ones, and by how many pixels: move them back before channels are "
                    "compared pixel by pixel.\n" if n_moved else "")
    lif = s.get("lif_channels_of_series_converted_ok") or {}
    lif_text = ("" if not lif.get("compared") else """. Dye names
and excitation wavelengths of confocal Leica images, which Bio-Formats can give
to other channels, were taken from the stored setting of each channel, or left
out where the file does not show which channel they belong to""")
    # sentences about files of one format or about one step stand only when there were such files, or the step made something
    kinds = s.get("source_formats_of_series_converted_ok")
    of_lif, of_vsi = (kinds is None or ext in kinds for ext in (".lif", ".vsi"))
    liffile_text = f"""; Leica channel descriptions were additionally
read from the LIF XML with liffile {v.get('liffile')}""" if of_lif else ""
    emission_text = """, and cellSens emission wavelengths, which
Bio-Formats assigned with a one-channel offset when a transmitted-light
channel was present, were re-assigned to the fluorescence channels""" if s.get("images_with_cellsens_emission_moved", of_vsi) else ""
    # these formats state the clock of the microscope's computer, which is not converted to a time zone (catalog, step 1a)
    clock = [format_name(x) for x in (".lsm", ".oib", ".oif") if x in (kinds or ())]
    zone = f"in local time ({s.get('timezone_of_the_catalogue') or cfg['timezone']})"
    day_text = zone if not clock else (f"({zone + ';' if len(kinds) > len(clock) else ''}\nfor {' and '.join(clock)} the day of the\n"
                                       "clock of the microscope's computer, which the file states)").replace("(\n", "(")
    lsm_text = """. The date and time of
Zeiss .lsm images, which Bio-Formats gives 5 hours too late, were corrected""" if ".lsm" in (kinds or ()) else ""
    flim_text = """ FLIM-derived Leica channels (TauContrast, mean arrival
time) were preserved in the OME-TIFFs but excluded from intensity merges.""" if s.get("images_with_flim_channels", of_lif) else ""
    level = _version_text(s.get("zlib_levels_of_conversions") or {}, t.get("zlib_level", 6))
    n_lif = int(lif.get("of_an_earlier_version") or 0)
    lif_line = (f"\nTODO: {n_lif} of the {s['series_converted_ok']} verified OME-TIFFs were made of `.lif` files by version 1.3.1 "
                "or earlier. The dye names and excitation wavelengths inside them can be those of another channel (known "
                "issue 101): convert these files again before you use these values.\n" if n_lif else "")
    n_t = s.get("projections_of_time_series") or {}
    over_t = (f"for images with several time points (T; the steps of a wavelength scan of a .lif and the detector phases of a .czi count as such), {n_t['over_t']} PNGs also over T and {n_t['first']} of the first time point"
              if n_t.get("over_t") and n_t.get("first") else
              "for time series, of the first time point" if n_t.get("first") or not n_t.get("over_t") and r.get("time_mode") == "first" else "and, for time series, also over T")
    made = "" if not s["series_converted_ok"] else f"""Raw light-microscopy files ({formats}) were converted to
OME-TIFF with a scripted, version-controlled pipeline (ImProc `lmproc` {v.get('lmproc')}, git {v.get('git_commit')}).
Files were read with Bio-Formats {v.get('bioformats')} (Linkert et al., 2010)
through JPype {v.get('jpype')}{liffile_text}. Each image series was
written to one OME-TIFF (OME data model 2016-06) by tifffile {v.get('tifffile')}
with lossless Deflate compression (zlib level {level}; imagecodecs
{v.get('imagecodecs')}); pixel values, bit depth and dimensions were not
altered. The vendor metadata returned by Bio-Formats were embedded as OME
OriginalMetadata annotations and also saved as JSON. OME fields left empty by
the reader (channel names, display colours, pixel size, acquisition date) were
filled from the vendor metadata{emission_text}{lif_text}{lsm_text}; every such
change is listed per image. Losslessness was verified for every plane: the
SHA-256 digest of each decoded source plane was compared with the digests of
the same plane read back from the OME-TIFF by two independent readers
(tifffile and Bio-Formats), and the OME-XML was validated against the OME
schema; files failing any check were quarantined. {_size_text(s)}"""
    # known issue 454: the sentence spoke of a date also when no image has one
    n_nodate, n_ok = int(s.get("undated_of_series_converted_ok") or 0), s["series_converted_ok"]
    date_text = "" if n_nodate and n_nodate >= n_ok else f"acquisition date {day_text}, "
    undated_text = f"No date of acquisition is known for {n_nodate} of the {n_ok} images; their folders begin with NODATE.\n" if n_nodate else ""
    filed = f"""No image was converted and verified (ImProc `lmproc` {v.get('lmproc')}, git {v.get('git_commit')}),
so there is no conversion to describe.
""" if not made else f"""Images were filed by
{date_text}organism and the
experiment description taken from the original folder names, or
as they were written in sessions.csv.
{undated_text}"""
    ranges = _range_text(s, r)
    recorded = "Display ranges are recorded for every\nPNG." if ranges else (
        "TODO: the display ranges\nare not known here, because display_ranges.csv cannot be read or holds no row: run the step render.")
    if s.get("pngs_drawn_with_other_channel_colours"):
        recorded = (f"TODO: {s['pngs_drawn_with_other_channel_colours']} PNGs were drawn when\nImProc gave their channels another role or colour (an earlier version, for example):\n"
                    f"run the step render again. {recorded}")
    shown = "No PNG image was rendered.\n" if not s["png_files"] else f"""For display, PNG images (8-bit RGB; Pillow {v.get('pillow')}) were rendered from
maximum-intensity projections over Z ({over_t}) with
a linear display range per channel{' ' + ranges if ranges else ''}; channel colours were assigned by the
name of the channel (for example GFP, green; mCherry, red; Cy5, magenta; DAPI, blue), for
.lif (of LAS X 4 and later), .oif and .oib files also by the dye that the file states for it, or, for a channel without
a known name or dye, by the display colour that is stored in the file; a dye that another format
states beside the channel is not used; a channel with none of these is grey (the column rule of channel_table.csv says which for each channel). {recorded} PNGs were used only for viewing and figure layout; all measurements are
made on the OME-TIFFs.{flim_text}
{bar_text}
"""
    csmip = "" if s.get("csmip_channel_names") == {} else f"""cellSens maximum-intensity
projections exported by the acquisition software (`*_Maximum_Z.vsi`) were
converted losslessly as separate, flagged images (`__CSMIP`) and rendered in
greyscale only because their channel names are not stored. Channel names were
inherited from the projected parent image only when channel count and order
were proven: one verified parent series with the same channel count and XY
size, and every projection channel pixel-identical (>= 99.9 % of pixels) to the
maximum-intensity projection over Z of the parent channel with the same index,
that index being the unique best match; the inheritance is recorded in the
OME provenance annotation and in `csmip_channel_names.csv`
({s.get('csmip_channel_names', {}).get('inherited', 0)} inherited,
{s.get('csmip_channel_names', {}).get('not-inherited', 0)} not inherited with reason). """
    n_derived = s.get("series_classes", {}).get("lasx_derived", 0)
    derived = "" if not n_derived else f"""LAS X analysis
products stored inside `.lif` projects (FLIM-analysis child images and
'separated' images; {n_derived} series)
were listed with their parent acquisition and not converted. """
    copies = """Copies with
identical content (SHA-256 of every pixel-bearing file) were converted once.""" if (cfg.get("duplicates") or {}).get("by_content", True) else ""
    n_unread = int(fc.get("unreadable") or 0)
    unread_text = (f"{n_unread} image {'file was' if n_unread == 1 else 'files were'} left out, because {'it' if n_unread == 1 else 'they'} "
                   "could not be read (missing_pixel_data.csv says why).\n") if n_unread else ""
    tiff_text = (" (ImProc takes every .tif\nfor a picture that was exported before, by its ending; if one is an original recording, say so here)" if fc.get("derived_tif") else "")
    return f"""# Batch conversion of light-microscopy data (generated by lmproc)

{made}Of {s['files_found']} files
found, {fc.get('raw', 0)} raw and {fc.get('deconvolved', 0)} deconvolved
containers yielded {s['series_converted_ok']} verified OME-TIFFs
({s['uncompressed_GB']} GB uncompressed, {s['ome_tiff_GB']} GB on disk);
{fc.get('header_only', 0)} `.vsi` or `.oif` headers lacked pixel data,
{fc.get('duplicate', 0)} were duplicate copies and {fc.get('derived_tif', 0)}
TIFF files were not converted{tiff_text}. {unread_text}{filed}{shown}{csmip}{derived}{copies}

TODO: name the microscope(s). ImProc does not determine which instrument acquired the files; what each file
records is in `meta/<base>.original_metadata.json`.
{fail_line}{held_line}{undated_line}{analysis_line}{source_line}{lif_line}{todo_line}"""
