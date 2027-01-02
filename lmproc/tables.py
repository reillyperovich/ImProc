# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""The tables in <work_dir>/ and <work_dir>/reports/ that a run takes over from the run before.

Some tables keep the rows of images that a run does not make again (--match, --limit): source_checks.csv, display_ranges.csv,
png_skipped.csv, scale_bars.csv, scale_bar_missing.csv and, in reports/, analysis_index.csv, analysis_skipped.csv,
spectral_missing.csv and qa_combined_pdfs.csv. Others hold the SHA-256 of files, which are then not read again:
content_hashes.csv and source_hashes.csv. The new table is listed in the manifest of the run. So a value that was changed
or damaged in the old one would be listed as right from then on, and a table that was cut short could end every later run with
an error (KNOWN_ISSUES 78 and 79).

    set_aside_changed(names, work_dir, log)   before a step reads them: a table that is not as the last run manifest lists it,
                                              or that cannot be read, goes to _superseded/ with a WARNING
    drop_unlisted_rows(name, work_dir, log)   the same for a table to which rows are only added: the rows that the last manifest
                                              lists stay
    earlier_table(path)                       its rows, every cell as the text that it is; no row when it is not there
    table_or_warning(path, log)               the same for `report`, which only reads: None for one that cannot be read
    save_table(table, path)                   writes it whole and notes it for the manifest (improc.provenance.written_whole)

And with_names(table, path, columns) and read_sessions(path): an image or a session folder can be called NA or None, which
pandas gives back as a missing value (KNOWN_ISSUES 82).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import contextlib
import datetime as dt
import os
import re

import pandas as pd

from improc.provenance import MANIFEST_NAME, changed_since_listed, current_run, listed_beginning, long_path, manifest_entries, written_whole

_not_used: set = set()                            # (run id, path) of tables that could not be moved: nothing of them is used


# the tables that a step replaces, "reports/*": every one there. Not those with which a run goes on when they are held:
# source_hashes.csv, content_hashes.csv and earlier_images.csv
_WRITES = {"catalog": ("access_denied.csv", "excluded_paths.csv", "catalog_files.csv", "catalog_series.csv", "derived_not_reprocessed.csv",
                       "missing_pixel_data.csv", "duplicates.csv", "folder_date_issues.csv", "path_too_long.csv"),
           "convert": ("source_checks.csv",),
           "render": ("display_ranges.csv", "png_skipped.csv", "scale_bars.csv", "scale_bar_missing.csv"),
           "analyse": ("reports/analysis_index.csv", "reports/analysis_skipped.csv", "reports/spectral_missing.csv", "reports/qa_combined_pdfs.csv"),
           "report": ("reports/*",)}


def tables_in_use(steps, work_dir: str, config_dir: str | None = None) -> list:
    """The tables of `work_dir` that these steps replace and that another program holds, so that they cannot be replaced: on Windows, a
    table that is open in a spreadsheet program. Asked before anything starts: up to 1.4.1 the run ended with a traceback when it
    came to write the table, sometimes after hours (known issue 288). A file is renamed to its own name, which changes nothing and
    which the system refuses for such a file. sessions.csv of `config_dir`, and the two texts of `report`, are among them (known issue 582)."""
    names = dict.fromkeys(n for s in steps for n in _WRITES.get("analyse" if s == "analyze" else s, ()))
    folder = os.path.join(work_dir, "reports")
    if names.pop("reports/*", 0) is None and os.path.isdir(folder):
        names.update(dict.fromkeys(f"reports/{f}" for f in sorted(os.listdir(folder)) if f.endswith(".csv") or f in ("METHODS_batch_conversion.md", "summary.json")))
    held = []
    if config_dir and "catalog" in steps:
        names["sessions.csv"] = None
    for n in names:
        p = os.path.join(config_dir if n == "sessions.csv" else work_dir, *n.split("/"))
        try:
            if os.path.isfile(p):
                os.rename(p, p)
        except OSError:
            held.append(n)
    return held


def name_unreadable_manifests(folders, log=print) -> None:
    """A WARNING for the last run manifest of each folder that is there and cannot be read. set_aside_changed and the check of the
    conversion records then find nothing to compare with, and up to 1.4.2 only `convert` said so, for the output folder (known issue 294)."""
    for m in dict.fromkeys(os.path.join(os.path.abspath(f), MANIFEST_NAME) for f in folders if f):
        if os.path.lexists(long_path(m)):
            try:
                manifest_entries(m)
            except (OSError, ValueError) as err:   # json.JSONDecodeError and UnicodeDecodeError are ValueErrors
                log(f"WARNING: {m} cannot be read ({type(err).__name__}: {err}). Whether tables, images and conversion records were changed since the last run is "
                    "not known, and they are used as they are")


def set_aside_changed(names, work_dir: str, log=print, then: str = "", readable: bool = True) -> list:
    """Called once by a step, before it reads these tables of `work_dir`. Returns the names of those that must not be used: a
    table with other bytes than the last manifest lists, and one that cannot be read (readable=False: not asked). It is moved
    to `_superseded/`. When it cannot be moved (on Windows, a file that is open in another program) it is not used in this run
    all the same. then: what the user has to know or do, for the message.

    (The tables that a run of 1.3.1 or earlier wrote before it was stopped are among them: nothing shows who wrote them.)"""
    from .convert import move_aside
    paths = {os.path.join(work_dir, n): n for n in names}
    bad = dict.fromkeys(changed_since_listed(paths, work_dir), "is not as the last run manifest lists it")
    for p in paths if readable else ():
        try:
            _read(p)
        except (OSError, ValueError) as err:       # pandas: ParserError and UnicodeDecodeError are ValueErrors
            bad.setdefault(p, f"cannot be read ({type(err).__name__}: {err})")
    for p, why in bad.items():
        try:
            where = f"it is now {move_aside(p)}"
        except OSError as err:
            where = f"it could not be moved to _superseded/ ({type(err).__name__}; is it open in another program?)"
            _not_used.add((current_run()["run_id"], os.path.normcase(p)))
        log(f"WARNING: {paths[p]} {why}: it is not used, {where}" + (f". {then}" if then else ""))
    return [paths[p] for p in bad]


def drop_unlisted_rows(name: str, work_dir: str, log=print) -> None:
    """For a table to which rows are only added, one at a time. A run of 1.3.1 or earlier that was stopped, or this version when
    it is stopped between a row and its note, leaves rows behind those that the last manifest lists. Nothing shows who wrote
    them, so they are not used, and the others stay."""
    from .convert import move_aside
    path = os.path.join(work_dir, name)
    size = listed_beginning(path, work_dir)
    if size is None:
        return
    with open(path, "rb") as fh:
        rows = fh.read(size)
    try:
        where = move_aside(path)
    except OSError:                                # set_aside_changed says it
        return
    with written_whole(path, []) as tmp, open(tmp, "wb") as fh:
        fh.write(rows)
    log(f"{name}: the rows behind those that the last run manifest lists are not used (a run was stopped); the table with them is "
        f"now {where}")


def with_names(table: pd.DataFrame, path: str, columns) -> pd.DataFrame:
    """The table that pandas read from the CSV file, with the names in these columns as they are in the file: a name such as NA or
    None is not missing. An empty cell is missing, as before."""
    names = [c for c in columns if c in table and table[c].isna().any()]
    if names:
        text = pd.read_csv(path, dtype=str, keep_default_na=False, usecols=names)[names]
        table[names] = text.where(text != "", table[names])
    return table


class SessionsTableError(ValueError):
    """sessions.csv cannot be used as it is. The message names the rows and says what to write; nothing is converted before."""


MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def date_of_a_cell(text: str) -> tuple:
    """(the date as YYYY-MM-DD, or "NODATE" or ""; the dates that it can be). A spreadsheet program that saves the table writes
    2030-01-18 in the form of its region, 1/18/2030 or 18/01/2030. Such a date is read when only one reading is a date; of 1/5/2030
    there are two, so the first value is None then, as for a text that is no date (since 1.4.1, KNOWN_ISSUES 184)."""
    t = re.sub(r"[ T]0{1,2}:00(:00(\.0+)?)?$", "", str(text).strip())
    if t == "" or t.upper() == "NODATE":
        return t.upper(), []
    if m := re.fullmatch(r"(\d{4})([-/._ ]?)(\d{1,2})\2(\d{1,2})", t):
        found = [(m[1], m[3], m[4])] if m[2] or len(t) == 8 else []
    elif m := re.fullmatch(r"(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{4})", t):
        found = [(m[3], m[1], m[2]), (m[3], m[2], m[1])]
    elif (m := re.fullmatch(r"(\d{1,2})[-/. ]+([A-Za-z]{3,9})[-/., ]+(\d{4})", t)) and m[2][:3].lower() in MONTHS:
        found = [(m[3], MONTHS.index(m[2][:3].lower()) + 1, m[1])]
    else:
        found = []
    can_be = []
    for ymd in found:
        with contextlib.suppress(ValueError):
            can_be.append(str(dt.date(*map(int, ymd))))
    can_be = list(dict.fromkeys(can_be))
    return (can_be[0] if len(can_be) == 1 else None), can_be


def read_sessions(path: str) -> pd.DataFrame:
    """sessions.csv, every cell as text and an empty one as ''. NA as a confirmed organism or description is empty, as before.
    What a spreadsheet program changes when it saves the table is read: semicolons or tabs between the cells, and dates in another
    form (date_of_a_cell; .attrs["read_as"] holds them). Where a session and date is there twice, because 1.4.0 and earlier added a second
    row beside the one with another date, the confirmed one counts (one_row_each). SessionsTableError for a table that cannot be read, and for a
    date that is none or can be two; up to 1.4.0 what a person had confirmed in such a row was not used, and no message said so."""
    how = f"{path}: "
    try:
        with open(path, encoding="utf-8-sig") as fh:
            first = fh.readline()
        sep = next((s for s in ",;\t" if {"session", "date"} <= {c.strip().strip('"') for c in first.split(s)}), None)
        if sep is None:
            raise SessionsTableError(how + "its first line does not hold the columns session and date. Put them back, or move the "
                                     "file away: catalog then writes a new one, without what was confirmed")
        t = pd.read_csv(path, dtype=str, sep=sep)
        text = pd.read_csv(path, dtype=str, sep=sep, keep_default_na=False, usecols=["session"])["session"]      # with_names
    except UnicodeDecodeError as e:
        raise SessionsTableError(how + "not a text in UTF-8. Save it again as \"CSV UTF-8\"") from e
    except pd.errors.ParserError as e:
        raise SessionsTableError(how + f"cannot be read as a table ({' '.join(str(e).split())})") from e
    t["session"] = text.where(text != "", t["session"])
    t = t.fillna("")
    dates, bad, read_as = [], [], {}
    for n, (session, was) in enumerate(zip(t["session"], t["date"]), 2):        # line 1 holds the names of the columns
        date, can_be = date_of_a_cell(was)
        if date is None:
            bad.append(f"line {n} (session {session}): {was!r}" + (f" can be {' or '.join(can_be)}" if can_be else " is not a date"))
        elif date != was and was:
            read_as.setdefault((session, date), was)
        dates.append(date)
    if bad:
        raise SessionsTableError(how + "write the date as YYYY-MM-DD, as catalog did (a spreadsheet program changes it when it saves "
                                 "the table; format the column as text there). " + "; ".join(bad))
    t["date"] = dates
    t = one_row_each(t, path)
    t.attrs["read_as"] = [f"{was} is {d} ({s})" for (s, d), was in read_as.items()]
    return t


OF_CATALOG = ("session", "date", "organism_proposed", "organism_evidence", "description_proposed", "organism_confirmed", "description_confirmed", "n_series",
              "status", "in_current_catalogue", "catalog_version", "confirmed_up_to_1.4.0")          # the columns of sessions.csv; a person can add others


def one_row_each(t: pd.DataFrame, path: str) -> pd.DataFrame:
    """The table with one row for each session and date: the confirmed one. Also where a person wrote the date by hand as
    YYYY-MM-DD again and the row that 1.4.0 added is still there: the last of the two counted then, confirmed or not. What stands in a column that a
    person added goes into the row that stays. Lines without session and date, for example remarks below the table, all stay."""
    how = f"{path}: "
    confirmed = [c for c in ("organism_confirmed", "description_confirmed") if c in t]
    further = [c for c in t.columns if c not in OF_CATALOG]
    drop, t = [], t.copy()
    for key, rows in t[t.duplicated(["session", "date"], keep=False) & ((t["session"] != "") | (t["date"] != ""))].groupby(["session", "date"]):
        said = {i: tuple(str(r[c]).strip() for c in confirmed) for i, r in rows.iterrows()}
        named = {i: v for i, v in said.items() if any(v)}
        if len(set(named.values())) > 1:
            raise SessionsTableError(how + f"it has {len(named)} different confirmed rows for the session {key[0]} on {key[1]} (lines "
                                     f"{', '.join(str(i + 2) for i in named)}). Keep one of them")
        stays = next(iter(named), rows.index[0])
        for c in further:
            texts = dict.fromkeys(x for x in (str(rows.at[stays, c]).strip(), *(str(x).strip() for x in rows[c])) if x)
            t.at[stays, c] = "; ".join(texts)
        drop += [i for i in rows.index if i != stays]
    return t.drop(index=drop)                     # the index stays: the lines of the file, for a message


def _cell_was(cell: str, name: str) -> bool:
    """Whether a spreadsheet program can have made `cell` out of the folder name `name`: 1/18/2030 of 2030-01-18, 7 of 007. It leaves
    2030_01_18 and 20300118 as they are."""
    if cell.isdigit() and name.isdigit():
        return int(cell) == int(name)
    return not name.isdigit() and "_" not in name and bool(set(date_of_a_cell(cell)[1]) & set(date_of_a_cell(name)[1]))


def with_folder_names(t: pd.DataFrame, path: str, sessions: set) -> tuple:
    """(the table, ["1/18/2030 is 2030-01-18", ...], [confirmed rows to look at]). A spreadsheet program rewrites a session folder that
    is named as a date or a number, and what was confirmed for it belonged to no folder then. No folder can have a / in its name, so
    such a row gets the name of its folder again. Another text (18.01.2030, 7) can be a folder that is not there today: it is only
    named, for the log. sessions: {(session, date)} of the catalogue; the date of the row decides between two folders."""
    known, names, read_as, look = {s for s, _ in sessions}, list(t["session"]), [], []
    confirmed = [c for c in ("organism_confirmed", "description_confirmed") if c in t]
    is_confirmed = [any(str(r[c]).strip() for c in confirmed) for _, r in t.iterrows()]
    done = {(s, d) for s, d, c in zip(t["session"], t["date"], is_confirmed) if c}
    for i, (was, date) in enumerate(zip(t["session"], t["date"])):
        can_be = [] if was in known else sorted({s for s, d in sessions if d == date and _cell_was(str(was), str(s))})
        if len(can_be) == 1 and "/" in was:
            names[i] = can_be[0]
            read_as.append(f"{was} is {can_be[0]}")
        elif can_be and is_confirmed[i] and not all((s, date) in done for s in can_be):
            look.append(f"{was} on {date} (the folder {' or '.join(can_be)}?)")
    return (one_row_each(t.assign(session=names), path) if read_as else t), read_as, look


def _read(path: str) -> pd.DataFrame:
    if not (os.path.exists(path) and os.path.getsize(path) > 2):
        return pd.DataFrame()
    try:
        return pd.read_csv(path, dtype=str, keep_default_na=False)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()


def earlier_table(path: str) -> pd.DataFrame:
    """The table of earlier runs, every cell as the text that it is. Without a row when there is none, or when
    set_aside_changed() found that it must not be used."""
    return pd.DataFrame() if (current_run()["run_id"], os.path.normcase(path)) in _not_used else _read(path)


def table_or_warning(path: str, log=print) -> pd.DataFrame | None:
    try:
        return _read(path)
    except (OSError, ValueError) as err:
        log(f"WARNING: {os.path.basename(path)} cannot be read ({type(err).__name__}: {err}): the reports are made without it")
        return None


def save_table(table: pd.DataFrame, path: str) -> None:
    """Write the table as CSV: under its name it is always whole, and it is noted when it is there."""
    with written_whole(path, []) as tmp:
        table.to_csv(tmp, index=False)
    _not_used.discard((current_run()["run_id"], os.path.normcase(path)))
