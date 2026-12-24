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

import os

import pandas as pd

from improc.provenance import changed_since_listed, current_run, listed_beginning, written_whole

_not_used: set = set()                            # (run id, path) of tables that could not be moved: nothing of them is used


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


def read_sessions(path: str) -> pd.DataFrame:
    """sessions.csv, every cell as text and an empty one as ''. NA as a confirmed organism or description is empty, as before."""
    return with_names(pd.read_csv(path, dtype=str), path, ("session",)).fillna("")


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
