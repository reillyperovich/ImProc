# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""What was confirmed in sessions.csv up to 1.4.0 goes with the images, now that Zeiss .lsm images have another day.

Up to 1.4.0 the time of an .lsm was 5 hours late and was taken as UTC (KNOWN_ISSUES 164), so many images stood in sessions.csv under the day before or
after. A person confirmed the names of a row for the images that stood there. Since 1.4.1 some of them stand in another row, together with images that had
other names, or beside images that ImProc 1.4.0 never saw.

THE RULE: no image is CONFIRMED with a name that was confirmed for other images. Where that is not certain, the row is opened: nothing is confirmed in it any
more, and run.log and the table say what its images had. To confirm such a row again costs a minute; a wrong name that says CONFIRMED does harm.

carry_the_names decides it for each row that has images of a session with .lsm images, in every run of `catalog`, from two things:

    what each image had     The first run after 1.4.0 reads it once from the catalogue that 1.4.0 left (catalog_series.csv) and from sessions.csv, and keeps it in
                            IMAGES_FILE for the images that are not there in this run. An image is recognized by the name of its file, its number in the file
                            and its time of acquisition (without a time: by its place, and an .oib or .oif also by its day), so another file at the same place is another image, and one whose
                            folder was renamed or moved is known again. One that was made of another image is known at its place too when it had no
                            time then or has none now.
    what the row says       The column BEFORE_COLUMN names what the images of the row had. A person who confirmed the row since then has seen it.

A row of 1.4.0 (no version in VERSION_COLUMN) or a row that is not there yet is confirmed only when all its images had the same names, none of them had
been in a run of 1.4.1 before (its names can be others since), none has come from another folder, and the row is not one of images that are not known (of
another configuration with the same table). A row of 1.4.1 stays as it is when each of its images had the names of the row, or was new after the first run and
1.4.0 would not have put it into a row with other names, or the row says what the image had (names or nothing); else it is opened, once. An image that a person
moves to another folder after a run of 1.4.1 found it counts as new there. When IMAGES_FILE is gone or changed, an image that was not in this row in the last
run opens it too, unless the row says already that this is not known. When the catalogue is one of 1.4.0 and a row of the session has a version, 1.4.0 was used
again, another configuration has the same table, or the first run was stopped before it wrote the list: what the images had is not certain then (NOT_KNOWN).
The rows of that catalogue that have no image now count as rows of 1.4.0 again.
A run that finds no image at all replaces the catalogue too: it writes the list before that (catalog.keep_the_images). As long as neither the catalogue of before
nor the run has an .lsm, there is nothing to compare: the rows of 1.4.0 keep no version, and the first .lsm in a session opens them.

Nothing that a person wrote goes without a word: a row that goes leaves its names in BEFORE_COLUMN and the text of further columns in the new row (joined with
"; "), and the caller keeps a copy of the table and logs the rows that got other names or were opened.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import datetime as dt
import os
from collections import defaultdict
from typing import NamedTuple

import pandas as pd

from .naming import parse_utc
from .plane_times import LSM_LATE
from .tables import _read

CONFIRMED = ("organism_confirmed", "description_confirmed")
VERSION_COLUMN = "catalog_version"               # of sessions.csv, since 1.4.1: the version whose run last used the row; empty: 1.4.0 or earlier
BEFORE_COLUMN = "confirmed_up_to_1.4.0"          # of sessions.csv: what the images of the row had, with the days of their rows
IMAGES_FILE = "lsm_names_up_to_1.4.0.csv"        # beside sessions.csv: one line for each image of a session with .lsm images, and for each row without one
IMAGES_COLUMNS = ["path", "rel", "series", "acquisition_time", "session_before", "date_before", *CONFIRMED, "session_now", "date_now", "catalogue_of"]
BY_CATALOG = ("organism_proposed", "description_proposed", "n_series", "status")      # cells of sessions.csv that a person leaves empty in a row of their own
NOTHING, NOT_KNOWN = ("", ""), ("(not known)", "")
SAME_TIME = dt.timedelta(seconds=2)              # up to 1.4.0 the time of an .lsm lost its fraction of a second


class Image(NamedTuple):
    """An image that is converted, as the catalogue of now has it."""
    rel: str                                     # its path in the source folder
    series: str
    time: dt.datetime | None                     # true_times
    now: tuple                                   # (session, date): its row
    late: tuple                                  # the row that 1.4.0 would give it, calculated
    lsm: bool                                    # an .lsm, or made of one
    made: bool = False                           # of another image: deconvolved, or a projection


class Line(NamedTuple):
    """What an image had up to 1.4.0: a line of IMAGES_FILE. Without rel: a row of sessions.csv whose images 1.4.0 had not found in its last run."""
    path: str
    rel: str
    series: str
    time: dt.datetime | None
    before: tuple                                # its row up to 1.4.0
    names: tuple                                 # what was confirmed there; NOT_KNOWN: the table is not as 1.4.0 had read it
    now: tuple | None                            # its row in the last run of this version that found it
    stamp: str                                   # Last.stamp of the catalogue of 1.4.0


class Last(NamedTuple):
    """The catalogue that the last run left."""
    images: list                                 # Line without names, for each image that had a row in sessions.csv
    lsm: set                                     # the sessions with images that are an .lsm or were made of one
    old: bool                                    # written by 1.4.0 or earlier
    stamp: str                                   # when the file was written: it is compared once


class Carried(NamedTuple):
    table: pd.DataFrame
    ours: set                                    # the rows that count as rows of 1.4.1
    moved: dict                                  # {(session, date): what its images had} of the rows that got their names from another one
    open: dict                                   # the same of the rows that have no confirmed names now
    changed: bool                                # names, or text in further columns, are not where they were
    seen: pd.DataFrame | None                    # the new IMAGES_FILE; None: as it was
    not_compared: set = frozenset()              # rows of 1.4.0 that keep no version: there was no .lsm yet, neither now nor in the catalogue of before


def true_times(t: pd.DataFrame, late: bool) -> list:
    """The time of acquisition of each row of a catalogue; what has none gets that of the image that it was made of. late: a catalogue of 1.4.0 or earlier."""
    def time(path, text):
        d = parse_utc(text)
        return d - LSM_LATE if d and late and path.lower().endswith(".lsm") else d
    parents = t.raw_parent if "raw_parent" in t else [""] * len(t)
    # the time of a .vsi that holds its pixels itself stands in acq_utc only
    dates = [x if parse_utc(x) else utc for x, utc in zip(t.acquisition_date, t.acq_utc)] if "acq_utc" in t else list(t.acquisition_date)
    of_path = {p: (time(p, x), m) for p, x, m in zip(t.path, dates, parents)}
    out = []
    for p, x in zip(t.path, dates):
        d, seen = time(p, x), set()
        while d is None and p in of_path and p not in seen:
            seen.add(p)
            p = of_path[p][1]
            d = of_path.get(p, (None,))[0]
        out.append(d)
    return out


def last_catalogue(path: str) -> Last | None:
    """catalog_series.csv of the last run; None without one, or when it cannot be read."""
    try:
        t, stamp = _read(path), dt.datetime.fromtimestamp(os.stat(path).st_mtime, dt.timezone.utc).isoformat()
    except (OSError, ValueError):
        return None
    if not {"path", "rel", "series", "action", "acquisition_date", "name_session", "date_key"} <= set(t.columns):
        return None
    old = VERSION_COLUMN not in t or not (t[VERSION_COLUMN] != "").any()
    t = t.assign(time=true_times(t, old))
    t = t[t.action.isin(["convert", "hold:PATH_TOO_LONG"])]                       # those that had a row in sessions.csv
    rows = list(zip(t.name_session, t.date_key))
    made_of = t.raw_parent if "raw_parent" in t else [""] * len(t)
    return Last([Line(p, r, n, None if pd.isna(d) else d, row, NOTHING, None, stamp) for p, r, n, d, row in zip(t.path, t.rel, t.series, t.time, rows)],
                {row[0] for row, p, m in zip(rows, t.path, made_of) if p.lower().endswith(".lsm") or m.lower().endswith(".lsm")}, old, stamp)


def _key(x, add=0) -> tuple:
    """Equal for the same image: the name of the file, the number in it, and the time in steps of 4 seconds (add: the next step). Without a time: the path."""
    return (os.path.basename(x.rel), x.series, int(x.time.timestamp()) // 4 + add) if x.time else (x.rel, x.series, None)


def read_images(path: str, log=print) -> list | None:
    """IMAGES_FILE; [] without one, None when it is not as it was written (a spreadsheet program changes the days when it saves a table)."""
    if not os.path.exists(path):
        return []
    try:
        t = _read(path)
        if not set(IMAGES_COLUMNS) <= set(t.columns):
            raise ValueError("columns are missing")
        t = t[IMAGES_COLUMNS]
        if not (t.date_before.str.fullmatch(r"\d{4}-\d\d-\d\d|NODATE") & t.date_now.str.fullmatch(r"\d{4}-\d\d-\d\d|NODATE|")).all():
            raise ValueError("a day is not written as YYYY-MM-DD")
        return [Line(p, rel, n, parse_utc(time), (s, d), (o, x), (s2, d2) if d2 else None, stamp) for p, rel, n, time, s, d, o, x, s2, d2, stamp in t.itertuples(index=False)]
    except (OSError, ValueError) as err:
        log(f"WARNING: {path} cannot be read ({err}): which names an image had up to 1.4.0 is not known for the images that come back. Put the file back as it was; "
            "without it, a row of sessions.csv has no confirmed names any more when another image comes into it")
        return None


def together(texts) -> str:
    """The texts, joined with "; ", each once: a row that is still there gives its text in every run."""
    out = ""
    for x in texts:
        if x and f"; {x}; " not in f"; {out}; ":
            out = f"{out}; {x}" if out else x
    return out


def carry_the_names(t: pd.DataFrame, images: list, last: Last | None, lines: list | None, own_columns) -> Carried:
    """t: sessions.csv as read_sessions gives it. images: those that are converted. lines: read_images. own_columns: the columns of t that `catalog`
    writes anew."""
    at = dict(zip(zip(t["session"], t["date"]), t.index))
    was, lines = lines, list(lines or ())

    def cell(row, column):
        return str(t.at[at[row], column]).strip() if row in at and column in t else ""

    def names(row):
        return tuple(cell(row, c) for c in CONFIRMED)

    # --- the rows that count as rows of 1.4.1. All others are rows of 1.4.0, or not certain
    marked = {r for r in at if cell(r, VERSION_COLUMN)}
    first = last is not None and last.old and not (marked and last.stamp in {x.stamp for x in lines})      # with a mark: a run that stopped before its catalogue
    rows_of = defaultdict(set)
    for x in last.images if first else ():
        rows_of[x.before[0]].add(x.before)
    ours = {r for r in at if r[0] not in rows_of and (r in marked or marked and not first and not any(cell(r, c) for c in BY_CATALOG))}      # or a person added it
    old = set(at) - ours - marked
    concerned = ({row[0] for i in images if i.lsm for row in (i.now, i.late)} | {row[0] for x in lines if x.rel for row in (x.before, x.now or x.before)}
                 | (last.lsm if first else set()) | {r[0] for r in at if cell(r, BEFORE_COLUMN)})      # the last: also when a run stopped before it wrote the list
    if not concerned:                                                             # an .lsm that comes later finds rows of 1.4.0: nothing says what it had there
        return Carried(t, ours | marked, {}, {}, False, None, old)
    blind = was is None or (not was and not first and any(cell(r, BEFORE_COLUMN) for r in at))

    # --- what each image had
    if first:
        there = defaultdict(set)
        for r in at:
            there[r[0]].add(r)
        as_it_was = {s for s in rows_of if rows_of[s] <= there[s] and not there[s] & marked
                     and all(cell(r, "in_current_catalogue").lower() == "false" for r in there[s] - rows_of[s])}
        new = [x._replace(names=names(x.before) if x.before[0] in as_it_was else NOT_KNOWN) for x in last.images if x.before[0] in concerned]
        again = {(x.rel, x.series, x.time) for x in new if x.names != NOT_KNOWN} | {x[1:6] for x in new}
        lines = [x for x in lines if (x.rel, x.series, x.time) not in again and x[1:6] not in again] + new
    kept = {(x.before, x.names) for x in lines}
    lines += [Line("", "", "", None, r, names(r), None, last.stamp if first else "") for r in at if r[1] and r in old and any(names(r)) and (r, names(r)) not in kept]
    of_file, of_row, known = defaultdict(list), defaultdict(dict), {(x.before, x.names) for x in lines if x.rel}
    for k, x in enumerate(lines):
        for add in (-1, 0, 1) if x.rel and x.time else (0,) if x.rel else ():
            of_file[_key(x, add)].append(k)
        if x.rel and x.time:
            of_file[x.rel, x.series, None].append(k)                              # for one that was made of another image
        if any(x.names):
            of_row[x.before][x.names] = None

    def can_be(i, x):
        """Whether an image can be the one of a line of its name or of its place."""
        if i.time and x.time:
            return abs(x.time - i.time) <= SAME_TIME
        if i.made:                                                                # it has the time of its raw image, which can be away now or have been away then
            return True
        # known by its place alone. An .oib or .oif has a day of its own without a time, so one of another day is another image; the others have none, or that of their file, which can change
        return not x.time and (x.before[1] == i.now[1] or not i.rel.lower().endswith((".oib", ".oif")))

    lines_of = {}                                                                 # those of its path when there are such, else those of its copies or of its earlier folder
    for i in images:
        at_its_place = of_file.get((i.rel, i.series, None), ()) if i.made else ()
        found = [k for k in dict.fromkeys([*of_file.get(_key(i), ()), *at_its_place]) if can_be(i, lines[k])]
        lines_of[i] = [k for k in found if lines[k].rel == i.rel] or found
    in_last_run = {(x.rel, x.series, x.before) for x in last.images} if blind and last is not None and not last.old else set()

    def told(h):                                                                  # not for a new image of a day whose row of before is gone
        return any(h[1]) and (not h[2] or h[0] in old)

    # --- each row of today
    def piece(row, n, now, calculated=False):
        text = " ".join(filter(None, n)).replace(";", ",") or "nothing"
        return (("row of " if calculated else "") + (f"{row[0]} on " if row[0] != now[0] else "") + f"{row[1]}: {text.strip('()') if n == NOT_KNOWN else text}").strip()

    def says(text, row, n, calculated, now):                                      # what is said of a day is not said of an image that is in the list
        return any(f"; {piece(row, n, now, c)}; " in f"; {text}; " for c in {False, calculated})

    here, used = defaultdict(list), set()
    for i in images:
        here[i.now].append(i)
    further = [c for c in t.columns if c not in (*own_columns, *CONFIRMED, BEFORE_COLUMN, VERSION_COLUMN)]
    rewritten, moved, open_, changed = {}, {}, {}, False
    for now, members in here.items():
        found = [(i, lines_of[i]) for i in members]
        if now[0] not in concerned and not any(i.late[0] in concerned or ks for i, ks in found):
            continue
        own, text = names(now), cell(now, BEFORE_COLUMN)
        had, new = {}, False                                                      # {(row, names, calculated)}: what the images of this row had
        for i, ks in found:
            used.update(ks)
            compared = [lines[k] for k in ks if not lines[k].now or lines[k].rel == i.rel]         # not one that a person moved since a run of 1.4.1 found it
            new |= not compared or any(x.now or x.rel != i.rel for x in compared)
            for x in compared:
                if now not in ours or any(x.names) or not x.now or x.now[0] != now[0]:
                    had[x.before, x.names, False] = None
                if x.before in old and any(names(x.before)) and not (now in ours and x.now and any(own)):      # a person can have changed the row since
                    had[x.before, names(x.before), False] = None
            if not any(x.rel == i.rel for x in compared):                       # one that was moved since 1.4.0 counts as new in the next run: said now, not then
                had.update({(i.late, n, True): None for n in of_row.get(i.late, ())})
                if not compared and blind and now in ours and (i.rel, i.series, now) not in in_last_run:
                    had[i.late, NOT_KNOWN, True] = None
        unsaid = [h for h in had if not says(text, *h, now)]
        if now in ours:
            result = own if all(n == own for _, n, _ in unsaid) else NOTHING
            warn = any(own) if result != own else not any(own) and any(map(told, unsaid))
        else:
            all_names = {n for _, n, _ in had}
            one = next(iter(all_names)) if len(all_names) == 1 and not new else NOTHING
            result = one if one != NOT_KNOWN and (own == one or own == NOTHING and now not in old or (now, own) in known) else NOTHING
            warn = not any(result) and (any(own) or any(map(told, had)))
        pieces = [piece(*h[:2], now, h[2]) for h in unsaid if any(h[1]) or warn]
        if warn and any(own) and own not in {n for _, n, _ in had}:
            pieces.append(f"this row: {' '.join(filter(None, own))}" if now not in old else piece(now, own, now))
        if warn and any(not ks for _, ks in found) and not any(calculated for *_, calculated in had):
            pieces.append("new images: nothing")
        text = "; ".join(filter(None, [text, *dict.fromkeys(pieces)]))
        if warn:
            open_[now] = text
        elif result != own and any(result):
            moved[now] = text
        before = [r for r in dict.fromkeys(r for r, _, calculated in had if not calculated) if r in old and r != now]
        notes = {c: together(cell(r, c) for r in [now, *before]) for c in further}
        changed |= (any(own) and result != own) or any(cell(now, c) != x for c, x in notes.items())
        rewritten[now] = dict(zip(CONFIRMED, result)) | notes | {BEFORE_COLUMN: text}
    if BEFORE_COLUMN not in t and not any(x[BEFORE_COLUMN] for x in rewritten.values()):      # an archive that 1.4.0 never saw
        for x in rewritten.values():
            del x[BEFORE_COLUMN]
    for ks in lines_of.values():
        used.update(ks)
    waiting = {x.before for k, x in enumerate(lines) if x.rel and k not in used}
    gone = {x.before for x in lines if x.rel} & old - set(here) - waiting
    changed |= any(any(names(r)) or any(cell(r, c) for c in further) for r in gone)
    today = {k: i.now for own in (False, True) for i, ks in lines_of.items() for k in ks      # a copy in another folder does not take its place, also while it is away
             if (lines[k].rel == i.rel) is own and (own or not lines[k].now)}
    lines = [x._replace(now=today.get(k, x.now)) for k, x in enumerate(lines)]
    table = t.drop(index=[at[r] for r in gone])
    rows = {r: table.loc[at[r]].to_dict() if r in at else dict.fromkeys(table.columns, "") | dict(zip(("session", "date"), r)) for r in rewritten}
    if rows:
        table = pd.concat([table.drop(index=[at[r] for r in rows if r in at]), pd.DataFrame([rows[r] | x for r, x in rewritten.items()])], ignore_index=True).fillna("")
    seen = None if blind or lines == was else pd.DataFrame(
        [(x.path, x.rel, x.series, x.time.isoformat() if x.time else "", *x.before, *x.names, *(x.now or NOTHING), x.stamp) for x in lines], columns=IMAGES_COLUMNS)
    if first:                                                                     # 1.4.0 was used once more: a person can have confirmed a row for its images. Those
        marked -= {x.before for x in last.images}                                 # that have no image now wait as rows of 1.4.0
    return Carried(table, ours | marked, moved, open_, changed, seen)
