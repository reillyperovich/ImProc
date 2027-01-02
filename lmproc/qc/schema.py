# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.qc.schema -- the input tables of the QC steps, and a validator for them.

Purpose
    The QC steps do not decide what an image is: a study states, in three tables it builds itself, which
    item shows which treatment, which channel should carry the label, which reference images an item is
    compared with, and how each channel was acquired. This module documents those tables column by column
    (the same text is in docs/lmproc/qc/INPUT_SCHEMA.md) and checks a QC folder before any step runs:
    missing files or columns, duplicate item ids, references to items that do not exist, channel indices
    that are not in the acquisition table, unknown reference classes or tier codes, unreadable excitation
    records. Every problem is reported with the table, the column and up to five example rows.
Inputs (all inside the QC folder, --qc)
    01_sheet_catalogue_reconciliation.csv   one row per catalogue item
    03_acquisition_settings_per_channel.csv one row per item x channel
    04_control_assignment.csv               one row per catalogue item: treatment, expected channel, references
    duplicates/duplicate_sets.csv           (dup-apply) decisions on pixel-identical images
    visual_review/*.csv                     (review-select round 2, consolidate) blinded scores
Outputs
    Printed report; exit code 0 = no error (warnings allowed), 1 = at least one error, 2 = bad command line.
Parameters
    --qc DIR        QC folder
    --steps LIST    only check what these steps read (comma-separated step names; default: every step)
    --config YAML   reference-class vocabulary (vocabulary.reference_classes, vocabulary.positive_control_class)
How to run
    python -m lmproc.qc validate --qc <qc folder> [--steps intensity-flags,consolidate] [--config <yaml>]
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

FL_CLASSES = ("blue", "cyan", "green", "yellow", "red", "farred")      # emission classes of fluorescence channels
TIER_CODES = ("A", "B", "C", "A-", "B-", "C-", "D", "none", "none:")    # first word of control_tier
ALL_STEPS = ("dup-hash", "dup-apply", "intensity-metrics", "intensity-flags", "intensity-report", "flim-flags",
             "review-select", "review-sheets", "consolidate", "avg-thumbnails", "avg-build", "avg-summary")

# (column, steps that read it, meaning). A column is required when one of the checked steps reads it.
T01 = "01_sheet_catalogue_reconciliation.csv"
T03 = "03_acquisition_settings_per_channel.csv"
T04 = "04_control_assignment.csv"
_INT = ("intensity-metrics", "intensity-flags", "intensity-report")
TABLES = {
    T01: dict(
        what="one row per catalogue item (the converted image and where it came from)",
        key="item_id",
        columns=[
            ("item_id", ALL_STEPS, "unique identifier of the catalogue item (any text without ';')"),
            ("ome_tiff_relpath", ("dup-hash",), "path of the OME-TIFF relative to --root of dup-hash; empty when not converted"),
            ("pixel_size_um_xyz", ("review-select", "avg-thumbnails", "avg-build", "avg-summary"), "pixel size in um, 'x;y;z' (x and y are compared with the OME-TIFF; an image whose pixels are not square gets no scale bar)"),
            ("raw_rel", ("intensity-metrics",), "raw source file of the item (used to document output-name collisions)"),
        ]),
    T03: dict(
        what="one row per item x channel of the converted image",
        key=None,
        columns=[
            ("item_id", ALL_STEPS, "item of table 04"),
            ("channel", ALL_STEPS, "0-based channel index in the OME-TIFF (integer)"),
            ("name", _INT + ("review-select", "flim-flags"), "channel name"),
            ("em_class", _INT + ("review-select", "flim-flags", "avg-thumbnails", "avg-build", "avg-summary"),
             "emission class: blue, cyan, green, yellow, red or farred for fluorescence channels; any other text "
             "(for example transmitted) marks a channel without fluorescence"),
            ("exposure_s", _INT + ("review-select",), "exposure time in s (camera systems); empty when not recorded"),
            ("sig_strict", ("intensity-flags",), "settings signature used for 'settings matched' (equal text = matched): "
             "excitation line(s) and power, detector, gain, exposure, emission band, objective"),
            ("sig_relaxed", ("intensity-flags",), "signature of channel and objective only (tiers A-, B-, C-)"),
            ("excitation", ("consolidate", "flim-flags"), "JSON list of excitation lines, [{\"nm\": 488.0, \"pct\": 6.0}, ...]"),
            ("detector", ("flim-flags",), "detector name (FLIM: 'HyD NDD 1' .. 'HyD NDD 3')"),
            ("acq_date", ("flim-flags",), "acquisition date (YYYY-MM-DD)"),
            ("band_begin_nm", ("flim-flags",), "emission band start in nm"),
            ("band_end_nm", ("flim-flags",), "emission band end in nm"),
            ("band_confidence", ("flim-flags",), "how the band was obtained (free text)"),
            ("gain", ("flim-flags",), "detector gain"),
            ("objective", ("flim-flags",), "objective name"),
            ("Zoom", ("flim-flags",), "scan zoom (Leica)"),
            ("PixelDwellTime", ("flim-flags",), "pixel dwell time in s (Leica)"),
            ("FrameAverage", ("flim-flags",), "frame average (Leica)"),
            ("Line_Accumulation", ("flim-flags",), "line accumulation (Leica)"),
        ]),
    T04: dict(
        what="one row per catalogue item: treatment, expected channel and the reference images it is compared with",
        key="item_id",
        columns=[
            ("item_id", ALL_STEPS, "item identifier (same set as table 01)"),
            ("acq_date", ("intensity-flags", "consolidate", "avg-build", "avg-summary"), "acquisition date (YYYY-MM-DD)"),
            ("session_folder", ("intensity-flags", "consolidate", "flim-flags", "review-select", "avg-build"),
             "imaging session (one folder of the processed archive); 'same date' means same session"),
            ("image_name", ("intensity-metrics", "intensity-flags", "flim-flags", "avg-build"),
             "base name of the lmproc outputs of the item (<analysis_dir>/<image_name>__*.csv)"),
            ("organism", ("intensity-flags", "consolidate", "avg-build", "avg-summary"), "organism code (free text)"),
            ("ch_family", ("intensity-flags", "consolidate", "review-select", "avg-build"),
             "acquisition family (for example LASX, SpinSR_SD, SpinSR_SR, widefield_filterset, RGB)"),
            ("series_class", ("intensity-flags",), "raw, cs_projection (vendor maximum projection) or deconvolved"),
            ("parent_item", ("intensity-flags", "intensity-report", "consolidate"),
             "item this one is derived from or a copy of (empty for independent acquisitions)"),
            ("unit_role", ("intensity-flags", "consolidate", "flim-flags"),
             "text starting 'independent observation' for independent acquisitions; anything else is not counted"),
            ("treatment", ("intensity-flags", "flim-flags", "review-select", "consolidate", "avg-build"),
             "treatment label of the item (free text; the FLIM reference rules are keyed on it)"),
            ("reference_class", ("intensity-flags", "intensity-report", "flim-flags", "review-select", "consolidate"),
             "empty for treated items; one of vocabulary.reference_classes for reference images; "
             "vocabulary.positive_control_class for positive controls"),
            ("expected_colour", ("intensity-flags", "consolidate", "avg-build"), "emission class of the expected label (';' if several)"),
            ("expected_channels", ("intensity-flags", "intensity-report", "flim-flags", "review-select", "consolidate"),
             "';'-separated channel indices (table 03) that should carry the label; empty for references"),
            ("secondary_channels", ("intensity-flags",), "';'-separated channels in which the label also emits (excluded from ratios)"),
            ("channel_map_status", ("intensity-flags", "review-select", "consolidate"),
             "text starting 'resolved' when the expected channel is known; other prefixes: 'reference', "
             "'no fluorescence channel', 'unresolved: treatment', 'unresolved: channels unnamed', 'expected channel not acquired'"),
            ("fl_classes", ("review-select",), "emission classes of the fluorescence channels (empty = none)"),
            ("flim", ("flim-flags", "review-select", "consolidate"), "'y' for FLIM acquisitions, else 'n'"),
            ("flim_no_stored_decay", ("flim-flags",), "True when a FLIM acquisition has no stored decay histogram"),
            ("assessability", ("intensity-metrics", "intensity-flags", "intensity-report", "flim-flags", "review-select", "consolidate", "avg-build"),
             "'assessable', or a reason: 'not assessable: <reason>' (the image gets no flag and is no reference), or text containing "
             "'not converted' (no OME-TIFF) or 'empty' (frame mostly empty)"),
            ("objective", ("review-select",), "objective name"),
            ("control_tier", ("intensity-flags", "flim-flags", "review-select", "consolidate", "avg-build"),
             "first word = tier code A, B, C, A-, B-, C-, D or none, followed by its description"),
            ("n_control", ("intensity-flags", "dup-apply"), "number of assigned reference items"),
            ("control_items", ("intensity-flags", "intensity-report", "dup-apply"), "';'-separated item ids of the assigned references"),
            ("tif_path", ("intensity-metrics", "review-select", "avg-thumbnails", "avg-build", "avg-summary"), "absolute path of the OME-TIFF (read-only)"),
            ("analysis_dir", ("intensity-metrics", "flim-flags"), "folder with the lmproc per-item tables of the item"),
        ]),
    "duplicates/duplicate_sets.csv": dict(
        what="decision per member of a set of pixel-identical images (written by the study after dup-hash)",
        key="item_id",
        columns=[
            ("item_id", ("dup-apply", "avg-summary"), "member of the set"),
            ("dup_set", ("avg-summary",), "set number (from duplicate_sets_raw.csv)"),
            ("keep_item", ("dup-apply",), "member that stays the independent acquisition"),
            ("action", ("dup-apply", "avg-summary"), "'keep', 'duplicate' or 'duplicate; relabelled ...' (copy takes the labels of keep_item)"),
            ("basis", ("dup-apply",), "why (free text, written into treatment_source)"),
        ]),
    "visual_review/visual_review_unblinded.csv": dict(
        what="round-1 blinded scores joined to the unblinded key", key="item_id",
        columns=[(c, ("consolidate",), d) for c, d in (("item_id", "item"), ("code", "blind code"),
                 ("visual_score", "S, S?, A, N or U"), ("visual_note", "one-line note of the scorer"))]),
    "visual_review/visual_review_round2_unblinded.csv": dict(
        what="round-2 blinded scores joined to the unblinded key", key=None,
        columns=[(c, ("consolidate",), d) for c, d in (("item_id", "item"), ("code", "blind code"), ("visual_score", "score"),
                 ("visual_note", "note"), ("why", "selection reason; 'blind repeat ...' rows are dropped"))]),
    "visual_review/visual_scores_blind.csv": dict(
        what="round-1 scores by code only (typed by the scorer before unblinding)", key="code",
        columns=[("code", ("review-select",), "blind code"), ("visual_score", ("review-select",), "score")]),
}

# Columns that hold item ids (alone or ';'-separated). item_id is text (any text without ';'), so every QC table is
# read with these columns as text: a numeric-looking id such as 001 then keeps its leading zeros and equals the same
# id inside a ';'-separated list. Columns absent from a table are ignored by pandas.read_csv.
# So are the names by which images are grouped or their files are found: when every treatment of a table is a number, pandas read 01 and 1
# as one treatment (known issue 284).
ID_DTYPES = {c: str for c in ("item_id", "keep_item", "parent_item", "control_items", "control_items_used",
                              "inherited_from", "colliding_item_not_converted", "treatment", "organism", "session_folder", "session", "image_name")}

NOT_RECORDED = "(not recorded)"          # the group of the images whose date, session, organism, family or treatment is not given


def with_groups(t, columns=("acq_date", "session_folder", "organism", "ch_family", "treatment")):
    """The table with NOT_RECORDED in the empty cells of the columns by which images are counted. pandas leaves rows with an empty
    key out of every count: up to 1.4.0 such an image was missing from the summaries without a message."""
    return t.assign(**{c: t[c].astype(object).where(t[c].notna(), NOT_RECORDED) for c in columns if c in t})


def marked_not_assessable(assessability):
    """The reason that the study gives in table 04 when it says that an image cannot be used ('not assessable: out of focus', or a text
    with 'empty'), else None. Up to 1.4.0 the intensity flags did not look for the words 'not assessable'."""
    s = " ".join(str(assessability).split())
    if "not converted" in s or not ("not assessable" in s or "empty" in s):
        return None
    return (s[len("not assessable"):].lstrip(": ") if s.startswith("not assessable") else s) or "no reason given"


def copies_of_items(t04) -> set:
    """The items of table 04 that are a copy of another item of the table or derived from one (unit_role does not start with
    'independent observation', and parent_item is in the table). They are no references of their own."""
    if not {"unit_role", "parent_item"} <= set(t04.columns):
        return set()
    return set(t04.loc[~t04["unit_role"].astype(str).str.startswith("independent observation") & t04["parent_item"].isin(set(t04["item_id"])), "item_id"])


def same_acquisition(assigned, parent: dict, copies: set) -> dict:
    """{reference: the other one} for each reference of a list that is a copy of another one of this list, or derived from it, or that
    comes from the same acquisition: it is no further reference. A copy whose original is not in the list stands for it and
    stays. parent: {item: parent_item}; copies: copies_of_items()."""
    def root(i):
        seen = {i}
        while isinstance(parent.get(i), str) and parent[i] in parent and parent[i] not in seen:
            i = parent[i]
            seen.add(i)
        return i
    first, out = {}, {}
    for c in sorted(dict.fromkeys(assigned), key=lambda c: c in copies):                # the independent ones first
        r = root(c)
        if c in copies and r in first:
            out[c] = first[r]
        first.setdefault(r, c)
    return out


OPTIONAL_04 = ("instrument", "treatment_source", "treatment_rule", "expected_channel_names", "expected_band_nm", "band_check")


def _ids(s) -> list:
    """';'-separated entries of a cell; a number read by pandas (for example 0.0 for '0') is one entry."""
    if isinstance(s, (int, float)) and not isinstance(s, bool):
        return [] if s != s else [str(int(s)) if float(s).is_integer() else str(s)]
    return [x for x in str(s).split(";") if x.strip() and x.strip().lower() != "nan"] if isinstance(s, str) else []


def _examples(series, k=5) -> str:
    v = [str(x) for x in list(series)[:k]]
    return ", ".join(v) + (" ..." if len(series) > k else "")


# ---- words typed by hand -----------------------------------------------------------------------------------------
# The steps compare these words exactly. Up to 1.4.0 'Red' in place of 'red', 'S ' in place of 'S' or 'Duplicate' in
# place of 'duplicate' was taken for another word without a message, and flags and counts changed. Since 1.4.1 such a
# cell is refused, by validate and by every step that reads the column (refuse_words). It is not corrected silently:
# the table is a statement of the study.
_CHANNEL_STATUS = ("resolved", "reference", "no fluorescence channel", "unresolved: treatment",
                   "unresolved: channels unnamed", "expected channel not acquired")
SCORES = ("S", "S?", "A", "N", "U")


def _plain(s: str) -> str:
    """The word without case, spaces, hyphens and underscores: 'Far-red ' and 'farred' are the same word."""
    return "".join(ch for ch in s.lower() if ch not in " \t\r\n\xa0-_")


def _one_of(words):
    """The cell has to be one of the words."""
    def test(s):
        if s in words:
            return None
        near = [w for w in words if _plain(w) == _plain(s)]
        return f"write '{near[0]}'" if near else "known: " + ", ".join(words)
    return test


def _series_class(s):
    """The catalogue of lmproc has further classes (header_only, lasx_derived ...), which are used like raw images. A text about
    a deconvolution or a projection that is not one of the two words would be used like a raw image too: that is refused."""
    why = _near_word(("raw", "cs_projection", "deconvolved"))(s)
    if why is None and s not in ("cs_projection", "deconvolved"):
        why = next((f"write '{w}'" for part, w in (("deconv", "deconvolved"), ("projection", "cs_projection")) if part in s.lower()), None)
    return why


def _near_word(words):
    """Any other text is allowed (it has a meaning of its own), but not one of the words in another case or spelling."""
    def test(s):
        near = [w for w in words if _plain(w) == _plain(s)]
        return f"write '{near[0]}'" if near and s not in words else None
    return test


def _starts(words, closed):
    """The cell has to start with one of the words. closed: another text is not allowed."""
    def test(s):
        if s.startswith(tuple(words)):
            return None
        near = [w for w in words if _plain(s).startswith(_plain(w))]
        return f"it has to start with '{near[0]}'" if near else "it has to start with one of: " + ", ".join(words) if closed else None
    return test


NOT_USABLE = ("not converted", "not assessable", "empty")          # the words in the column assessability of an image that cannot be used


def _contains(words, alone):
    """The steps look for these words inside the text; the same word in another case would not be found. alone: a word that
    has to be the whole cell."""
    def test(s):
        if s != alone and _plain(s) == _plain(alone):
            return f"write '{alone}'"
        near = [w for w in words if w not in s and _plain(w) in _plain(s)]
        return f"write '{near[0]}'" if near else None
    return test


def _action(s):
    why = _starts(("keep", "duplicate"), True)(s)
    if why is None and s.startswith("duplicate") and "relabel" in s.lower() and "relabelled" not in s:
        why = "write 'relabelled'"
    return why


def _channel_status(s):
    """'unresolved: ' and any other reason is a statement of its own (no expected channel); any other text is not allowed."""
    why = _starts(_CHANNEL_STATUS, True)(s)
    return None if why and why.startswith("it has to start with one of") and s.startswith("unresolved: ") else why


_SCORE_TABLES = ("visual_review/visual_review_unblinded.csv", "visual_review/visual_review_round2_unblinded.csv",
                 "visual_review/visual_scores_blind.csv")
# (table, column, test): the test gives None, or what to write
WORDS = [
    (T03, "em_class", _near_word(FL_CLASSES)),
    (T04, "series_class", _series_class),
    (T04, "unit_role", _starts(("independent observation",), False)),
    (T04, "channel_map_status", _channel_status),
    (T04, "assessability", _contains(NOT_USABLE, "assessable")),
    (T04, "expected_colour", lambda s: next((w for w in map(_near_word(FL_CLASSES), s.split(";")) if w), None)),
    (T04, "control_tier", lambda s: None if s.split(" ")[0] in TIER_CODES else
     f"it does not start with a tier code ({', '.join(TIER_CODES[:8])})"),
    (T04, "flim", _one_of(("y", "n"))),
    ("duplicates/duplicate_sets.csv", "action", _action),
] + [(t, "visual_score", _one_of(SCORES)) for t in _SCORE_TABLES]


# item ids typed by hand: 'IT-01; IT-02' names ' IT-02', which no step finds. Up to 1.4.0 dup-apply left such a copy in the list of
# references, intensity-flags ended in a traceback, and an image with such a parent_item was evaluated on its own; an image whose id
# stood so in a table of scores was "not reviewed", and one in table 03 had no channels
_ID_COLUMNS = [(T04, "control_items"), (T04, "parent_item"), (T03, "item_id"), (_SCORE_TABLES[0], "item_id"), (_SCORE_TABLES[1], "item_id"),
               ("duplicates/duplicate_sets.csv", "item_id"), ("duplicates/duplicate_sets.csv", "keep_item")]


def _read_by(name, col, steps) -> bool:
    """Does one of the steps read this column?"""
    return any(c == col and set(u) & set(steps) for c, u, _ in TABLES[name]["columns"])


def word_problems(tabs: dict, steps) -> list:
    """[(table, message)] for every cell of WORDS that a step of `steps` reads and that holds a word the steps would take for
    something else. The message names the column, the item (or code) with the line of the file, and the word. Empty cells are
    not looked at. tabs: {table name: DataFrame}."""
    out = []
    for name, col, test in WORDS:
        df = tabs.get(name)
        if df is None or col not in df.columns or not _read_by(name, col, steps):
            continue
        key = next((c for c in ("item_id", "code") if c in df.columns), None)
        bad = []
        for n, (v, row) in enumerate(zip(df[col], df[key] if key else df.index), start=2):     # line 1 is the header
            why = test(str(v)) if v == v and v is not None and str(v) != "" else None
            if why:
                bad.append(f"{row} (row {n}): '{v}', {why}")
        if bad:
            out.append((name, f"column {col}, {len(bad)} cell(s) with a word that is not known: {_examples(bad)}"))
    t04 = tabs.get(T04)
    items = set(t04["item_id"].dropna().astype(str)) if t04 is not None and "item_id" in t04 else set()
    # an item id is the name of files (<intensity>/_cache/<item>.json, averages/_thumbs/<item>.npz): IT-01 and it-01 are one file on Windows and macOS, and the
    # second image got the numbers of the first (known issue 636)
    same = {}
    for i in items:
        same.setdefault(i.lower(), []).append(i)
    if bad := [" = ".join(sorted(v)) for v in same.values() if len(v) > 1]:
        out.append((T04, f"column item_id, {len(bad)} set(s) of ids that differ only in capital letters, which are one file on Windows and macOS: {_examples(sorted(bad))}"))
    if bad := sorted(repr(i) for i in items if re.search(r"[/\\\x00-\x1f]", i) or i in (".", "..")):
        out.append((T04, f"column item_id, {len(bad)} id(s) that cannot be the name of a file (/, \\ or a line break): {_examples(bad)}"))
    near = {i.strip().lower(): i for i in items}
    for name, col in _ID_COLUMNS if items else ():
        df = tabs.get(name)
        if df is None or not {col, "item_id"} <= set(df.columns) or not _read_by(name, col, steps):
            continue
        bad = [f"{i} (row {n}): '{x}', write '{near[x.strip().lower()]}'" for n, (v, i) in enumerate(zip(df[col], df["item_id"]), start=2)
               for x in _ids(v) if x not in items and x.strip().lower() in near]
        if bad:
            out.append((name, f"column {col}, {len(bad)} item id(s) typed in another way than in item_id of {T04}: {_examples(bad)}"))
    # a score that belongs to no item (001 that a spreadsheet saved as 1) was dropped by consolidate without a word: the image was "not reviewed"
    # and lost its evidence (known issue 476)
    for name in _SCORE_TABLES if items else ():
        df = tabs.get(name)
        if df is None or "item_id" not in df.columns or not _read_by(name, "item_id", steps):
            continue
        bad = [f"{'(empty)' if i != i else i} (row {n})" for n, (i, empty) in enumerate(zip(df["item_id"], df.isna().all(axis=1)), start=2)
               if not empty and (i != i) or i == i and (str(i) not in items and str(i).strip().lower() not in near)]
        if bad:
            out.append((name, f"column item_id, {len(bad)} score(s) of an item that is not in {T04}, so the score would be lost: {_examples(bad)}. "
                              "Correct the id (a spreadsheet can save 001 as 1), or delete the row when the item was taken out of the study"))
    return out


def unknown_classes(t04, cfg) -> list:
    """The values of reference_class that are not in the vocabulary of the configuration."""
    allowed = set(cfg["vocabulary"]["reference_classes"]) | {cfg["vocabulary"]["positive_control_class"]}
    rc = t04["reference_class"].dropna()
    return sorted({str(v) for v in rc[~rc.isin(allowed)]})


def config_words(t04, cfg, steps) -> list:
    """Messages for the cells of table 04 that differ only in case or spaces from a word of the configuration with which a step compares
    them: such a family got exposure-normalised thresholds that the configuration rules out, and such a treatment had no lifetime rule."""
    plain = lambda s: " ".join(s.split()).lower()
    out = []
    for col, words, key, step in (("ch_family", cfg["intensity"]["families_without_exposure_normalisation"], "intensity.families_without_exposure_normalisation", "intensity-flags"),
                                  ("treatment", cfg["flim"]["reference_rules"], "flim.reference_rules", "flim-flags")):
        if step not in steps or not {col, "item_id"} <= set(t04.columns):
            continue
        known = [w for w in (words or ()) if isinstance(w, str)]
        near = {plain(w): w for w in known}
        bad = [f"{i} (row {n}): '{v}', write '{near[plain(v)]}'" for n, (v, i) in enumerate(zip(t04[col], t04["item_id"]), start=2)
               if isinstance(v, str) and v not in known and plain(v) in near]
        if bad:
            out.append(f"column {col}, {len(bad)} cell(s) typed in another way than in {key} of the configuration: {_examples(bad)}")
    return out


# the steps that compare reference_class with the vocabulary of --config (the others only ask whether the cell is empty)
VOCABULARY_STEPS = ("intensity-flags", "intensity-report", "flim-flags", "review-select")


def refuse_words(qc: str, step: str, config=None) -> list:
    """The problems of word_problems() in the tables of a QC folder that `step` reads, as lines. Called by python -m lmproc.qc
    before a step starts, because validate is a step of its own that may not have been run. A table that is missing or cannot
    be read is left to the step."""
    import pandas as pd
    from lmproc.qc.config import load_config
    tabs = {}
    for name in dict.fromkeys(n for n, col in [w[:2] for w in WORDS] + _ID_COLUMNS + [(T04, "item_id")] if _read_by(n, col, (step,))):
        try:
            tabs[name] = pd.read_csv(os.path.join(qc, name), low_memory=False, dtype=ID_DTYPES)
        except Exception:                                       # the step reports it in its own words
            continue
    out = [f"{t}: {m}" for t, m in word_problems(tabs, (step,))]
    if step in VOCABULARY_STEPS and T04 in tabs:
        out += [f"{T04}: {m}" for m in config_words(tabs[T04], load_config(config), (step,))]
    if step in VOCABULARY_STEPS and "reference_class" in tabs.get(T04, ()):
        bad = unknown_classes(tabs[T04], load_config(config))
        if bad:
            out.append(f"{T04}: reference_class value(s) not in the configured vocabulary (vocabulary.reference_classes / "
                       f"positive_control_class): {_examples(bad)}")
    return out


def validate(qc: str, steps=None, cfg=None) -> list:
    """Check the QC folder. Returns a list of (level, table, message), level 'ERROR' or 'WARNING'."""
    import pandas as pd
    from lmproc.qc.config import load_config
    cfg = cfg or load_config(None)
    steps = tuple(steps) if steps else ALL_STEPS
    unknown = [s for s in steps if s not in ALL_STEPS]
    out = [("ERROR", "-", f"unknown step name(s): {', '.join(unknown)}")] if unknown else []
    if not os.path.isdir(qc):
        return out + [("ERROR", "-", f"QC folder not found: {qc}")]
    tabs = {}
    for name, spec in TABLES.items():
        need = [c for c, used, _ in spec["columns"] if set(used) & set(steps)]
        if not need:
            continue
        p = os.path.join(qc, name)
        if not os.path.exists(p):
            lvl = "ERROR" if name in (T01, T03, T04) else "WARNING"
            out.append((lvl, name, f"file missing (needed by: {', '.join(sorted({s for c, u, _ in spec['columns'] for s in u} & set(steps)))}"
                                   + (" when dup-hash finds identical images" if name.startswith("duplicates/") else "") + ")"))
            continue
        try:
            df = pd.read_csv(p, low_memory=False, dtype=ID_DTYPES)          # ids as text (see ID_DTYPES)
        except Exception as e:                                  # unreadable table: say why
            out.append(("ERROR", name, f"cannot be read as CSV: {type(e).__name__}: {e}"))
            continue
        tabs[name] = df
        miss = [c for c in need if c not in df.columns]
        if miss:
            out.append(("ERROR", name, f"missing column(s): {', '.join(miss)}"))
        k = spec.get("key")
        if k and k in df.columns:
            d = df[k][df[k].duplicated()]
            if len(d):
                out.append(("ERROR", name, f"{k} is not unique ({len(d)} repeated): {_examples(d)}"))
            if df[k].isna().any():
                out.append(("ERROR", name, f"{k} is empty in {int(df[k].isna().sum())} row(s)"))
    t01, t03, t04 = tabs.get(T01), tabs.get(T03), tabs.get(T04)
    ids = set(t04["item_id"]) if t04 is not None and "item_id" in t04 else set()
    if odd := sorted(i for i in ids if isinstance(i, str) and re.search(r'[<>:"|?*]|[. ]$', i)):
        out.append(("WARNING", T04, f"{len(odd)} item id(s) hold a sign that the name of a file cannot hold on Windows (< > : \" | ? *, or a full stop or space at the end): {_examples(odd)}"))
    if t01 is not None and t04 is not None and "item_id" in t01:
        a, b = set(t01["item_id"]), ids
        if b - a:
            out.append(("ERROR", T04, f"{len(b - a)} item(s) not in {T01}: {_examples(sorted(b - a))}"))
        if a - b:
            out.append(("WARNING", T01, f"{len(a - b)} item(s) not in {T04} (not evaluated): {_examples(sorted(a - b))}"))
    if t03 is not None and {"item_id", "channel"} <= set(t03.columns):
        if ids:
            bad = t03[~t03["item_id"].isin(ids)]
            if len(bad):
                out.append(("ERROR", T03, f"{bad['item_id'].nunique()} item(s) not in {T04}: {_examples(bad['item_id'].unique())}"))
        if {"sig_strict", "exposure_s"} <= set(t03.columns) and "intensity-flags" in steps:       # equal text is taken as equal settings (known issue 638)
            e = pd.to_numeric(t03["exposure_s"], errors="coerce"); g = e.where(e > 0).groupby(t03["sig_strict"])
            bad = [f"{s} ({a:g} to {b:g} s)" for s, a, b in zip(g.min().index, g.min(), g.max()) if b > 1.01 * a]
            if bad:
                out.append(("WARNING", T03, f"{len(bad)} text(s) in sig_strict stand for channels with different exposure_s, and intensity-flags compares such channels as "
                                            f"'settings matched', in grey values: {_examples(bad)}"))
        ch = pd.to_numeric(t03["channel"], errors="coerce")
        if ch.isna().any() or (ch % 1 != 0).any():
            out.append(("ERROR", T03, f"channel is not an integer in {int((ch.isna() | (ch % 1 != 0)).sum())} row(s)"))
        d = t03[t03.duplicated(["item_id", "channel"])]
        if len(d):
            out.append(("ERROR", T03, f"item_id + channel repeated in {len(d)} row(s): {_examples(d['item_id'])}"))
        if "em_class" in t03 and not t03["em_class"].isin(FL_CLASSES).any():
            out.append(("WARNING", T03, "no channel has a fluorescence emission class (" + ", ".join(FL_CLASSES) + ")"))
        if "em_class" in t03:                     # any text is allowed there, so that 'gren' cannot be refused: it is named
            other = t03["em_class"].dropna().astype(str)
            other = other[~other.isin(FL_CLASSES + ("transmitted", "none"))].value_counts()
            if len(other):
                out.append(("WARNING", T03, "em_class: channels with these words are used as channels without fluorescence: "
                                            + _examples([f"'{w}' ({n} channel(s))" for w, n in other.items()], 12)))
        if "excitation" in t03:
            def _ok(s):
                if not isinstance(s, str):
                    return True
                try:
                    return all("nm" in d for d in json.loads(s))
                except Exception:
                    return False
            bad = t03[~t03["excitation"].map(_ok)]
            if len(bad):
                out.append(("WARNING", T03, f"excitation is not a JSON list of {{\"nm\": ...}} in {len(bad)} row(s) "
                                            f"(treated as not recorded): {_examples(bad['item_id'])}"))
            if "flim-flags" in steps and t04 is not None and {"item_id", "flim"} <= set(t04.columns):
                bad = t03[t03["excitation"].isna() & t03["item_id"].isin(t04.loc[t04["flim"] == "y", "item_id"])]
                if "em_class" in t03:                # a transmitted-light channel has no lifetime
                    bad = bad[bad["em_class"].isin(FL_CLASSES)]
                if len(bad):
                    out.append(("WARNING", T03, f"excitation is empty in {len(bad)} row(s) of FLIM images "
                                                f"(the lifetimes of such a channel are not assessable): {_examples(bad['item_id'].unique())}"))
    out += [("ERROR", t, m) for t, m in word_problems(tabs, steps)]
    if t04 is not None:
        out += [("ERROR", T04, m) for m in config_words(t04, cfg, steps)]
        if "reference_class" in t04:
            bad = unknown_classes(t04, cfg)
            if bad:
                out.append(("ERROR", T04, f"reference_class value(s) not in the configured vocabulary "
                                          f"(vocabulary.reference_classes / positive_control_class): {_examples(bad)}"))
        if "control_items" in t04:
            refs = {r for s in t04["control_items"] for r in _ids(s)}
            if refs - ids:
                out.append(("ERROR", T04, f"control_items name {len(refs - ids)} unknown item(s): {_examples(sorted(refs - ids))}"))
            if "reference_class" in t04:
                rcl = t04.set_index("item_id")["reference_class"]
                notref = sorted(r for r in refs & ids if not (isinstance(rcl.get(r), str) and rcl.get(r) in cfg["vocabulary"]["reference_classes"]))
                if notref:
                    out.append(("WARNING", T04, f"{len(notref)} item(s) are used in control_items but have no reference class: {_examples(notref)}"))
            twice = [i for i, s in zip(t04["item_id"], t04["control_items"]) if len(set(_ids(s))) < len(_ids(s))]
            if twice:
                out.append(("WARNING", T04, f"control_items name a reference more than once for {len(twice)} item(s) (it is used once): {_examples(twice)}"))
            copies = copies_of_items(t04)
            if copies:                               # deconvolved images are derived ones and are compared with each other
                raw = t04[t04["series_class"] != "deconvolved"] if "series_class" in t04 else t04
                parent = dict(zip(t04["item_id"], t04["parent_item"]))
                again = {c: o for s in raw["control_items"] for c, o in same_acquisition(_ids(s), parent, copies).items()}
                if again:
                    out.append(("WARNING", T04, f"control_items name {len(again)} copy or derived image beside the item that it comes from (used once): "
                                                + _examples([f"{c} of {o}" for c, o in sorted(again.items())])))
            if "n_control" in t04:
                n = pd.to_numeric(t04["n_control"], errors="coerce").fillna(0).astype(int)
                m = t04["control_items"].map(lambda s: len(_ids(s)))
                if (n != m).any():
                    out.append(("WARNING", T04, f"n_control differs from the number of control_items in {int((n != m).sum())} row(s)"))
        empty = {c: list(t04.loc[t04[c].isna(), "item_id"]) for c in ("acq_date", "session_folder", "organism", "ch_family", "treatment")
                 if c in t04 and {"consolidate", "avg-build", "avg-summary"} & set(steps)}
        for c, items in empty.items():
            if items:
                out.append(("WARNING", T04, f"{c} is empty for {len(items)} item(s) (counted in a group '{NOT_RECORDED}'): {_examples(items)}"))
        if "acq_date" in t04 and {"consolidate", "avg-build", "avg-summary"} & set(steps):
            other = t04.loc[~t04["acq_date"].astype(str).str.fullmatch(r"\d{4}-\d{2}-\d{2}") & t04["acq_date"].notna()]
            if len(other):                           # it is part of the names of the documents (known issue 578)
                out.append(("WARNING", T04,
                            f"acq_date is not written as YYYY-MM-DD for {len(other)} item(s) (a spreadsheet can write dates in another form): "
                            + _examples([f"{i}: {d}" for i, d in zip(other["item_id"], other["acq_date"])])))
        if "parent_item" in t04:
            p = t04["parent_item"].dropna()
            bad = p[~p.isin(ids)]
            if len(bad):
                out.append(("WARNING", T04, f"{len(bad)} parent_item value(s) are not in the table (such items are evaluated on their own): {_examples(bad)}"))
        if {"unit_role", "parent_item"} <= set(t04.columns) and {"intensity-flags", "consolidate"} & set(steps):
            alone = t04[~t04["unit_role"].astype(str).str.startswith("independent observation") & t04["parent_item"].isna()]
            if len(alone):
                out.append(("WARNING", T04, f"{len(alone)} item(s) are not counted (unit_role does not start with 'independent observation') "
                                            f"and have no parent_item: {_examples(alone['item_id'])}"))
        if "expected_channels" in t04 and t03 is not None and {"item_id", "channel"} <= set(t03.columns):
            chs = t03.groupby("item_id")["channel"].apply(lambda s: set(pd.to_numeric(s, errors="coerce").dropna().astype(int)))
            em = {(i, int(c)): k for i, c, k in zip(t03["item_id"], pd.to_numeric(t03["channel"], errors="coerce").fillna(-1), t03["em_class"])} if "em_class" in t03 else {}
            bad, dark = [], []
            # an item with one of these words is not compared, whatever its expected channel is
            idle = set(t04.loc[t04["channel_map_status"].astype(str).str.startswith(_CHANNEL_STATUS[1:]), "item_id"]) if "channel_map_status" in t04 else set()
            if "assessability" in t04:               # nor is one that was not converted or that the study marked
                idle |= set(t04.loc[t04["assessability"].map(lambda s: "not converted" in str(s) or marked_not_assessable(s) is not None), "item_id"])
            if "control_items" in t04:               # nor one without a reference
                idle |= set(t04.loc[t04["control_items"].isna(), "item_id"])
            if "control_tier" in t04:                # nor one of tier "none", or without a tier (pre_reason of intensity-flags)
                idle |= set(t04.loc[t04["control_tier"].fillna("none").astype(str).str.split(" ").str[0].str.rstrip(":").isin(("", "none")), "item_id"])
            for i, s in zip(t04["item_id"], t04["expected_channels"]):
                for e in _ids(s):
                    try:
                        if int(float(e)) not in chs.get(i, set()):
                            bad.append(i)
                        elif em and i not in idle and em[i, int(float(e))] not in FL_CLASSES:
                            dark.append(f"{i} (channel {int(float(e))}, em_class {em[i, int(float(e))]})")
                    except ValueError:
                        bad.append(i)
            if bad:
                out.append(("ERROR", T04, f"expected_channels not present in {T03} for {len(bad)} item(s): {_examples(sorted(set(bad)))}"))
            if dark:                                 # up to 1.4.0 intensity-flags ended in a traceback (KeyError: 0)
                out.append(("ERROR", T04, f"expected_channels name a channel that is not a fluorescence channel in {T03} for {len(dark)} item(s): {_examples(dark)}"))
        if "assessability" in t04 and _read_by(T04, "assessability", steps):      # any text is allowed there, so a reason without the words is named
            t = t04["assessability"].dropna().astype(str)
            t = t[~t.map(lambda s: _plain(s) == "assessable" or any(_plain(w) in _plain(s) for w in NOT_USABLE))]      # one that is refused has its ERROR
            if len(t):
                out.append(("WARNING", T04, f"assessability: {len(t)} item(s) with another text than 'assessable' or 'not assessable: <reason>' are used by "
                                            "intensity-flags; flim-flags gives them no lifetime flag and leaves them out of the baselines, and review-select "
                                            f"draws none of them as a reference: {_examples([f'{t04.item_id[n]} ({s!r})' for n, s in t.items()])}"))
        if "tif_path" in t04 and "intensity-metrics" in steps and "assessability" in t04:
            conv = t04[~t04["assessability"].astype(str).str.contains("not converted")]
            miss = conv[~conv["tif_path"].map(lambda p: isinstance(p, str) and os.path.exists(p))]
            if len(miss):
                out.append(("WARNING", T04, f"tif_path does not exist for {len(miss)} converted item(s) (intensity-metrics stops on them): {_examples(miss['item_id'])}"))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m lmproc.qc validate", allow_abbrev=False, description="Check the input tables of a QC folder.")
    ap.add_argument("--qc", required=True, help="QC folder with tables 01, 03, 04")
    ap.add_argument("--steps", default=None, help="comma-separated step names (default: every step)")
    ap.add_argument("--config", default=None, help="YAML configuration (reference-class vocabulary)")
    a = ap.parse_args(argv)
    from lmproc.qc.config import ConfigError, load_config
    try:
        cfg = load_config(a.config)
    except ConfigError as e:
        print(f"configuration error: {e}", file=sys.stderr)
        return 2
    steps = [s.strip().replace("_", "-") for s in a.steps.split(",")] if a.steps else None
    res = validate(a.qc, steps, cfg)
    for lvl, tab, msg in res:
        print(f"{lvl:7} {tab}: {msg}")
    n_err = sum(1 for r in res if r[0] == "ERROR")
    print(f"{n_err} error(s), {len(res) - n_err} warning(s) in {a.qc}")
    return 1 if n_err else 0


if __name__ == "__main__":
    sys.exit(main())
