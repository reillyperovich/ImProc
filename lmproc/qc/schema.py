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
            ("pixel_size_um_xyz", ("review-select", "avg-thumbnails"), "pixel size in um, 'x;y;z' (x and y are compared with the OME-TIFF; an image whose pixels are not square gets no scale bar)"),
            ("raw_rel", ("intensity-metrics",), "raw source file of the item (used to document output-name collisions)"),
        ]),
    T03: dict(
        what="one row per item x channel of the converted image",
        key=None,
        columns=[
            ("item_id", ALL_STEPS, "item of table 04"),
            ("channel", ALL_STEPS, "0-based channel index in the OME-TIFF (integer)"),
            ("name", _INT + ("review-select", "flim-flags"), "channel name"),
            ("em_class", _INT + ("review-select", "flim-flags", "avg-thumbnails"),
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
            ("unit_role", ("intensity-flags", "consolidate"),
             "text starting 'independent observation' for independent acquisitions; anything else is not counted"),
            ("treatment", ("intensity-flags", "flim-flags", "review-select", "consolidate", "avg-build"),
             "treatment label of the item (free text; the FLIM reference rules are keyed on it)"),
            ("reference_class", ("intensity-flags", "intensity-report", "flim-flags", "review-select", "consolidate"),
             "empty for treated items; one of vocabulary.reference_classes for reference images; "
             "vocabulary.positive_control_class for positive controls"),
            ("expected_colour", ("intensity-flags", "consolidate", "avg-build"), "emission class of the expected label (';' if several)"),
            ("expected_channels", ("intensity-flags", "flim-flags", "review-select", "consolidate"),
             "';'-separated channel indices (table 03) that should carry the label; empty for references"),
            ("secondary_channels", ("intensity-flags",), "';'-separated channels in which the label also emits (excluded from ratios)"),
            ("channel_map_status", ("intensity-flags", "review-select", "consolidate"),
             "text starting 'resolved' when the expected channel is known; other prefixes: 'reference', "
             "'no fluorescence channel', 'unresolved: treatment', 'unresolved: channels unnamed', 'expected channel not acquired'"),
            ("fl_classes", ("review-select",), "emission classes of the fluorescence channels (empty = none)"),
            ("flim", ("flim-flags", "review-select", "consolidate"), "'y' for FLIM acquisitions, else 'n'"),
            ("flim_no_stored_decay", ("flim-flags",), "True when a FLIM acquisition has no stored decay histogram"),
            ("assessability", ("intensity-metrics", "intensity-flags", "flim-flags", "review-select", "consolidate", "avg-build"),
             "'assessable', or a reason: text containing 'not converted' (no OME-TIFF) or 'empty' (frame mostly empty)"),
            ("objective", ("review-select",), "objective name"),
            ("control_tier", ("intensity-flags", "flim-flags", "consolidate", "avg-build"),
             "first word = tier code A, B, C, A-, B-, C-, D or none, followed by its description"),
            ("n_control", ("intensity-flags", "dup-apply"), "number of assigned reference items"),
            ("control_items", ("intensity-flags", "intensity-report", "dup-apply"), "';'-separated item ids of the assigned references"),
            ("tif_path", ("intensity-metrics", "review-select", "avg-thumbnails"), "absolute path of the OME-TIFF (read-only)"),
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
ID_DTYPES = {c: str for c in ("item_id", "keep_item", "parent_item", "control_items", "control_items_used",
                              "inherited_from", "colliding_item_not_converted")}

OPTIONAL_04 = ("instrument", "treatment_source", "treatment_rule", "expected_channel_names", "expected_band_nm", "band_check")


def _ids(s) -> list:
    """';'-separated entries of a cell; a number read by pandas (for example 0.0 for '0') is one entry."""
    if isinstance(s, (int, float)) and not isinstance(s, bool):
        return [] if s != s else [str(int(s)) if float(s).is_integer() else str(s)]
    return [x for x in str(s).split(";") if x.strip() and x.strip().lower() != "nan"] if isinstance(s, str) else []


def _examples(series, k=5) -> str:
    v = [str(x) for x in list(series)[:k]]
    return ", ".join(v) + (" ..." if len(series) > k else "")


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
            out.append((lvl, name, f"file missing (needed by: {', '.join(sorted({s for c, u, _ in spec['columns'] for s in u} & set(steps)))})"))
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
        ch = pd.to_numeric(t03["channel"], errors="coerce")
        if ch.isna().any() or (ch % 1 != 0).any():
            out.append(("ERROR", T03, f"channel is not an integer in {int((ch.isna() | (ch % 1 != 0)).sum())} row(s)"))
        d = t03[t03.duplicated(["item_id", "channel"])]
        if len(d):
            out.append(("ERROR", T03, f"item_id + channel repeated in {len(d)} row(s): {_examples(d['item_id'])}"))
        if "em_class" in t03 and not t03["em_class"].isin(FL_CLASSES).any():
            out.append(("WARNING", T03, "no channel has a fluorescence emission class (" + ", ".join(FL_CLASSES) + ")"))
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
    if t04 is not None:
        allowed = set(cfg["vocabulary"]["reference_classes"]) | {cfg["vocabulary"]["positive_control_class"]}
        if "reference_class" in t04:
            rc = t04["reference_class"].dropna()
            bad = rc[~rc.isin(allowed)]
            if len(bad):
                out.append(("ERROR", T04, f"reference_class value(s) not in the configured vocabulary "
                                          f"(vocabulary.reference_classes / positive_control_class): {_examples(sorted(set(bad)))}"))
        if "control_items" in t04:
            refs = {r for s in t04["control_items"] for r in _ids(s)}
            if refs - ids:
                out.append(("ERROR", T04, f"control_items name {len(refs - ids)} unknown item(s): {_examples(sorted(refs - ids))}"))
            if "reference_class" in t04:
                rcl = t04.set_index("item_id")["reference_class"]
                notref = sorted(r for r in refs & ids if not (isinstance(rcl.get(r), str) and rcl.get(r) in cfg["vocabulary"]["reference_classes"]))
                if notref:
                    out.append(("WARNING", T04, f"{len(notref)} item(s) are used in control_items but have no reference class: {_examples(notref)}"))
            if "n_control" in t04:
                n = pd.to_numeric(t04["n_control"], errors="coerce").fillna(0).astype(int)
                m = t04["control_items"].map(lambda s: len(_ids(s)))
                if (n != m).any():
                    out.append(("WARNING", T04, f"n_control differs from the number of control_items in {int((n != m).sum())} row(s)"))
        if "control_tier" in t04:
            code = t04["control_tier"].dropna().astype(str).str.split(" ").str[0]
            bad = code[~code.isin(TIER_CODES)]
            if len(bad):
                out.append(("ERROR", T04, f"control_tier does not start with a tier code ({', '.join(TIER_CODES[:8])}): {_examples(sorted(set(bad)))}"))
        if "parent_item" in t04:
            p = t04["parent_item"].dropna()
            bad = p[~p.isin(ids)]
            if len(bad):
                out.append(("WARNING", T04, f"{len(bad)} parent_item value(s) are not in the table (such items are evaluated on their own): {_examples(bad)}"))
        if "flim" in t04:
            bad = t04["flim"].dropna()[~t04["flim"].dropna().isin(["y", "n"])]
            if len(bad):
                out.append(("ERROR", T04, f"flim must be 'y' or 'n': {_examples(sorted(set(bad.astype(str))))}"))
        if "expected_channels" in t04 and t03 is not None and {"item_id", "channel"} <= set(t03.columns):
            chs = t03.groupby("item_id")["channel"].apply(lambda s: set(pd.to_numeric(s, errors="coerce").dropna().astype(int)))
            bad = []
            for i, s in zip(t04["item_id"], t04["expected_channels"]):
                for e in _ids(s):
                    try:
                        if int(float(e)) not in chs.get(i, set()):
                            bad.append(i)
                    except ValueError:
                        bad.append(i)
            if bad:
                out.append(("ERROR", T04, f"expected_channels not present in {T03} for {len(bad)} item(s): {_examples(sorted(set(bad)))}"))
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
