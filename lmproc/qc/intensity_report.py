# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.qc.intensity_report -- consistency checks of the intensity tables and INTENSITY_METHODS.md (step intensity-report).

Purpose
    1. Consistency checks of the tables written by intensity-metrics and intensity-flags
       (hard failures stop the step with exit code 1; the results are written to qa_checks.json). Among the hard
       checks: no mismatch with lmproc, no row of the lmproc statistics left uncompared (verification_rows_not_compared
       empty) and every item processed by intensity-metrics compared (verification_n_items_compared equal to
       verification_n_items_done). consolidate, review-select, avg-thumbnails and avg-build refuse to run on tables
       whose qa_checks.json lists a failed hard check.
       The four tables that the report reads without using their values (thresholds_ratio.csv,
       per_image_channel_ratios.csv, sensitivity.csv, reference_leave_one_out.csv) are checked too (hard check
       input_table_problems, check_input_tables): the file can be read, its required columns are present, its row
       keys match the tables it is derived from, and it is not empty where those tables say it holds rows.
    2. Write INTENSITY_METHODS.md: definitions, formulas, limits, and a results section whose every
       number is read back from the output files at run time (no number is typed by hand).
    3. Copy the three modules next to the outputs so the folder is self-contained.
Inputs
    <qc>/04_control_assignment.csv; every table of <out> written by intensity-metrics and intensity-flags
Outputs (in <out>, default <qc>/intensity)
    qa_checks.json, INTENSITY_METHODS.md, report_key_numbers.json, copies of intensity_metrics.py,
    intensity_flags.py, intensity_report.py
Parameters
    --qc DIR (required), --out DIR, --config YAML (vocabulary.reference_classes)
How to run (after intensity-metrics and intensity-flags)
    python -m lmproc.qc intensity-report --qc <qc folder> [--config <yaml>]
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys

import pandas as pd

AUTHOR = "Reilly Perovich, ORCID 0009-0002-2767-9060 (https://orcid.org/0009-0002-2767-9060)"
FLAGS = ["above control", "candidate", "not above control", "not assessable"]


def md_table(df: pd.DataFrame, floatfmt: str = "{:.3g}") -> str:
    """Minimal GitHub-markdown table (no external dependency)."""
    def cell(v):
        if isinstance(v, float):
            return "" if pd.isna(v) else floatfmt.format(v)
        return "" if v is None else str(v).replace("|", "/")
    head = "| " + " | ".join(str(c) for c in df.columns) + " |"
    sep = "|" + "|".join("---" for _ in df.columns) + "|"
    body = ["| " + " | ".join(cell(v) for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join([head, sep] + body)


def crosstab(df, row, col=("flag", FLAGS)):
    c, order = col
    t = pd.crosstab(df[row].fillna("(none)"), df[c]).reindex(columns=order, fill_value=0)
    t["total"] = t.sum(axis=1)
    return t.reset_index()


# Required columns of the four tables that intensity-report reads without using their values (check_input_tables).
INPUT_TABLE_COLUMNS = {
    "thresholds_ratio.csv": ["group_id", "expected_channel_name", "other_channel_name", "n_control", "comparison_level",
                             "ratio_units", "ctrl_ratio_min", "ctrl_ratio_max", "reference_items"],
    "per_image_channel_ratios.csv": ["item_id", "population", "num_channel", "den_channel", "ratio_of_means",
                                     "median_pixel_ratio"],
    "sensitivity.csv": ["item_id", "alternative", "applicable", "flag_primary", "flag_alternative", "changed"],
    "reference_leave_one_out.csv": ["group_id", "reference_item", "n_other_references", "loo_flag"],
}


def _read_table(path: str):
    """(DataFrame, problem): the table with every column as text (item ids such as '001' stay text), or an empty
    DataFrame and the reason it could not be read."""
    if not os.path.exists(path):
        return pd.DataFrame(), "file missing"
    try:
        return pd.read_csv(path, dtype=str), ""
    except pd.errors.EmptyDataError:
        return pd.DataFrame(), "empty file (no header and no rows)"
    except (pd.errors.ParserError, UnicodeDecodeError, ValueError) as e:
        return pd.DataFrame(), f"not readable as a table: {type(e).__name__}: {e}"[:300]


def _keys(df: pd.DataFrame, cols) -> set:
    return set(map(tuple, df[list(cols)].astype(str).itertuples(index=False, name=None))) if len(df) else set()


def check_input_tables(out: str, ca: pd.DataFrame, fl: pd.DataFrame, thr: pd.DataFrame, met: pd.DataFrame) -> tuple:
    """Check thresholds_ratio.csv, per_image_channel_ratios.csv, sensitivity.csv and reference_leave_one_out.csv in
    `out` against the tables they are derived from. Returns ({table name: DataFrame}, {table name: [problem, ...]});
    a table without problems is absent from the second mapping. Problems are worded for the user:
      * the file is missing, empty or not readable; a required column (INPUT_TABLE_COLUMNS) is missing;
      * empty table although the tables it is derived from say it holds rows;
      * row keys that do not match: group_id not in thresholds.csv, a group whose number of rows differs from
        c3_n_other_channels (thresholds_ratio) or whose reference images differ from reference_items
        (reference_leave_one_out), an (item_id, population, channel) absent from per_image_channel_metrics.csv,
        an item_id absent from intensity_flags.csv or the catalogue, items with different sets of alternatives."""
    tabs, probs = {}, {}
    thr_txt, _ = _read_table(os.path.join(out, "thresholds.csv"))      # group ids and reference items as text
    if len(thr_txt) == len(thr):
        thr = thr_txt
    for name, cols in INPUT_TABLE_COLUMNS.items():
        df, why = _read_table(os.path.join(out, name))
        tabs[name] = df
        p = [why] if why else []
        miss = [c for c in cols if c not in df.columns]
        if miss and not why:
            p.append(f"missing column(s) {', '.join(miss)}")
        probs[name] = p
    ok = {n: not probs[n] for n in probs}
    gids = set(thr["group_id"].astype(str)) if "group_id" in thr else set()

    # thresholds_ratio.csv: one row per group x expected channel x other channel used by criterion c3
    tr = tabs["thresholds_ratio.csv"]
    if ok["thresholds_ratio.csv"]:
        want = (dict(zip(thr["group_id"].astype(str), pd.to_numeric(thr["c3_n_other_channels"], errors="coerce")
                         .fillna(0).astype(int))) if {"group_id", "c3_n_other_channels"} <= set(thr.columns) else None)
        if not len(tr) and want and sum(want.values()) > 0:
            probs["thresholds_ratio.csv"].append(f"empty table, but thresholds.csv names {sum(want.values())} "
                                                 "reference ratio range(s) (c3_n_other_channels)")
        elif len(tr):
            bad = sorted(set(tr["group_id"].astype(str)) - gids)
            if bad:
                probs["thresholds_ratio.csv"].append(f"group_id not in thresholds.csv: {', '.join(bad[:10])}")
            if want is not None:
                have = tr["group_id"].astype(str).value_counts().to_dict()
                diff = sorted(g for g in want if have.get(g, 0) != want[g])
                if diff:
                    probs["thresholds_ratio.csv"].append(
                        "rows per group differ from c3_n_other_channels of thresholds.csv: "
                        + ", ".join(f"{g} ({have.get(g, 0)} vs {want[g]})" for g in diff[:10]))

    # per_image_channel_ratios.csv: ordered pairs of channels of per_image_channel_metrics.csv
    rat = tabs["per_image_channel_ratios.csv"]
    if ok["per_image_channel_ratios.csv"] and {"item_id", "population", "channel"} <= set(met.columns):
        mk = _keys(met, ["item_id", "population", "channel"])
        if not len(rat):
            m = met
            if "mask_n" in m:
                m = m[pd.to_numeric(m["mask_n"], errors="coerce").fillna(0) > 0]
            n2 = int((m.groupby(["item_id", "population"])["channel"].nunique() >= 2).sum()) if len(m) else 0
            if n2:
                probs["per_image_channel_ratios.csv"].append(
                    f"empty table, but per_image_channel_metrics.csv holds {n2} (item, population) with two or more "
                    "channels whose mask is not empty")
        else:
            bad = sorted(k for c in ("num_channel", "den_channel")
                         for k in _keys(rat, ["item_id", "population", c]) - mk)
            if bad:
                probs["per_image_channel_ratios.csv"].append(
                    "(item_id, population, channel) not in per_image_channel_metrics.csv: "
                    + ", ".join("/".join(k) for k in bad[:10]))
            # and every ordered pair of two channels with a mask has its row, once (since 1.4.1): without it the image was
            # flagged as if it had no other channel
            m = met[pd.to_numeric(met["mask_n"], errors="coerce").fillna(0) > 0] if "mask_n" in met else met
            want = {(str(i), str(p), str(a), str(b)) for (i, p), c in m.groupby(["item_id", "population"])["channel"]
                    for a in c for b in c if a != b}
            pair = ["item_id", "population", "num_channel", "den_channel"]
            lack = sorted(want - _keys(rat, pair))
            if lack:
                probs["per_image_channel_ratios.csv"].append(
                    f"{len(lack)} pair(s) of channels of per_image_channel_metrics.csv without a row: " + ", ".join("/".join(k) for k in lack[:10]))
            if rat.duplicated(pair).any():
                probs["per_image_channel_ratios.csv"].append(f"{int(rat.duplicated(pair).sum())} pair(s) of channels with more than one row")

    # sensitivity.csv: one row per item of intensity_flags.csv x alternative definition
    sn = tabs["sensitivity.csv"]
    if ok["sensitivity.csv"] and "item_id" in fl:
        items = set(fl["item_id"].astype(str))
        if not len(sn):
            if items:
                probs["sensitivity.csv"].append(f"empty table, but intensity_flags.csv holds {len(items)} item(s)")
        else:
            have = set(sn["item_id"].astype(str))
            if have != items:
                extra, lack = sorted(have - items), sorted(items - have)
                probs["sensitivity.csv"].append(
                    "item_id does not match intensity_flags.csv"
                    + (f"; not in intensity_flags.csv: {', '.join(extra[:10])}" if extra else "")
                    + (f"; without rows: {', '.join(lack[:10])}" if lack else ""))
            per = sn.groupby(sn["item_id"].astype(str))["alternative"].apply(lambda v: tuple(sorted(map(str, v))))
            if per.nunique() > 1 or sn.duplicated(["item_id", "alternative"]).any():
                probs["sensitivity.csv"].append("items do not carry the same alternative definitions once each")

    # reference_leave_one_out.csv: one row per group x reference image of that group
    lo = tabs["reference_leave_one_out.csv"]
    if ok["reference_leave_one_out.csv"]:
        if not len(lo):
            if gids:
                probs["reference_leave_one_out.csv"].append(
                    f"empty table, but thresholds.csv holds {len(gids)} comparison group(s)")
        else:
            bad = sorted(set(lo["group_id"].astype(str)) - gids)
            if bad:
                probs["reference_leave_one_out.csv"].append(f"group_id not in thresholds.csv: {', '.join(bad[:10])}")
            again = [c for c in ("group_id", "reference_item", "expected_channel_name") if c in lo]
            if lo.duplicated(again).any():
                probs["reference_leave_one_out.csv"].append(f"{int(lo.duplicated(again).sum())} row(s) that repeat a group and reference image")
            if thr["group_id"].duplicated().any():
                probs["reference_leave_one_out.csv"].append("group_id of thresholds.csv is not unique")
            cat = set(ca["item_id"].astype(str)) if "item_id" in ca else set()
            unk = sorted(set(lo["reference_item"].astype(str)) - cat)
            if unk:
                probs["reference_leave_one_out.csv"].append(
                    f"reference_item not in the catalogue (04_control_assignment.csv): {', '.join(unk[:10])}")
            if "reference_items" in thr:
                refs = {str(g): set(str(v).split(";")) if pd.notna(v) else set()
                        for g, v in zip(thr["group_id"], thr["reference_items"])}
                got = lo.groupby(lo["group_id"].astype(str))["reference_item"].apply(lambda v: set(map(str, v)))
                diff = sorted(g for g in refs if got.get(g, set()) != refs[g])
                if diff:
                    probs["reference_leave_one_out.csv"].append(
                        "reference images differ from reference_items of thresholds.csv for group(s) "
                        + ", ".join(diff[:10]))
    return tabs, {k: v for k, v in probs.items() if v}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m lmproc.qc intensity-report", allow_abbrev=False, description="Checks of the intensity tables and INTENSITY_METHODS.md.")
    ap.add_argument("--qc", required=True, help="QC folder with table 04")
    ap.add_argument("--out", default=None, help="folder of the intensity tables (default <qc>/intensity)")
    ap.add_argument("--config", default=None, help="YAML configuration (lmproc.qc.config)")
    a = ap.parse_args(argv)
    from lmproc.qc.config import load_config
    cfg = load_config(a.config)
    out = a.out or os.path.join(a.qc, "intensity")
    from lmproc.qc.guards import refuse_inside_repository
    refuse_inside_repository({"--out" if a.out else "--qc (output <qc>/intensity)": out})
    from lmproc.qc.schema import ID_DTYPES                       # item ids are text
    rd = lambda f, **k: pd.read_csv(os.path.join(out, f), **{"dtype": ID_DTYPES, **k})
    ca = pd.read_csv(os.path.join(a.qc, "04_control_assignment.csv"), dtype=ID_DTYPES)
    fl, thr = rd("intensity_flags.csv"), rd("thresholds.csv")
    met, msk = rd("per_image_channel_metrics.csv"), rd("per_image_mask.csv")
    ssum, lsum = rd("sensitivity_summary.csv"), rd("reference_leave_one_out_summary.csv")
    from lmproc.qc.guards import NOT_FINISHED, flags_of_other_tables, metrics_not_verified, other_images
    why = f"refused: {NOT_FINISHED}" if metrics_not_verified(out) == NOT_FINISHED else other_images(a.qc, out) or flags_of_other_tables(a.qc, "intensity-flags", out)[0]
    if why:                                         # the flags are those of an image or a table before this one (known issue 623)
        print(f"intensity-report: {why}", file=sys.stderr)
        return 1
    for c in ("acq_date", "session_folder", "image_name", "organism", "treatment"):       # names, as table 04 has them now: they decide no flag
        if c in fl and c in ca:
            fl[c] = fl["item_id"].map(ca.set_index("item_id")[c])
    # thresholds_ratio, per_image_channel_ratios, sensitivity, reference_leave_one_out: checked, not used below
    _, table_problems = check_input_tables(out, ca, fl, thr, met)
    oc, prov = rd("operating_characteristics_by_definition.csv"), rd("provenance_collision_items.csv")
    with open(os.path.join(out, "verification_summary.json"), encoding="utf8") as fh:
        vs = json.load(fh)
    fli = fl.set_index("item_id")

    # ------------------------------------------------------------------------------------------
    # 1. consistency checks
    # ------------------------------------------------------------------------------------------
    qa = {}
    qa["flags_rows"] = int(len(fl))
    qa["flags_item_ids_equal_catalogue"] = bool(set(fl["item_id"]) == set(ca["item_id"]) and fl["item_id"].is_unique)
    qa["flag_values_valid"] = bool(fl["flag"].isin(FLAGS).all())
    qa["n_above_control_outside_tiers_ABC"] = int(((fl["flag"] == "above control") & ~fl["tier"].isin(["A", "B", "C"])).sum())
    qa["n_above_control_with_cap_candidate"] = int(((fl["flag"] == "above control") & (fl["flag_cap"] != "above control")).sum())
    inh = fl[fl["inherited_from"].notna()]
    qa["n_inherited"] = int(len(inh))
    qa["n_inherited_flag_differs_from_parent"] = int(sum(fli.loc[r.inherited_from, "flag"] != r.flag for r in inh.itertuples()))
    from lmproc.qc.schema import marked_not_assessable
    der = ca[ca["parent_item"].isin(ca["item_id"]) & ca["assessability"].map(marked_not_assessable).isna()      # one that table 04 marks itself has its own flag,
             & ~ca["assessability"].astype(str).str.contains("not converted")]                                  # and so has one that was not converted (known issue 629)
    qa["n_derived_with_parent_in_catalogue"] = int(len(der))
    qa["n_derived_with_parent_not_inheriting"] = int((~der["item_id"].isin(inh["item_id"])).sum())
    refs_used = set(i for s in fl["control_items_used"].dropna() for i in str(s).split(";") if i)
    ref_classes = tuple(cfg["vocabulary"]["reference_classes"])
    qa["n_distinct_reference_images_used"] = len(refs_used)
    qa["n_used_references_not_of_reference_class"] = int((~ca.set_index("item_id").loc[sorted(refs_used), "reference_class"].isin(ref_classes)).sum())
    assigned = {r.item_id: set(str(r.control_items).split(";")) if pd.notna(r.control_items) else set() for r in ca.itertuples()}
    qa["n_items_using_reference_not_assigned"] = int(sum(
        not set(str(r.control_items_used).split(";")) <= assigned[r.inherited_from if pd.notna(r.inherited_from) else r.item_id]
        for r in fl[fl["control_items_used"].notna()].itertuples()))
    qa["n_positive_controls_used_as_reference"] = int(ca.set_index("item_id").loc[sorted(refs_used), "reference_class"].eq(cfg["vocabulary"]["positive_control_class"]).sum())
    qa["n_items_metrics"] = int(met["item_id"].nunique())
    qa["n_items_converted"] = int((~ca["assessability"].astype(str).str.contains("not converted")).sum())
    qa["n_items_in_mask_table"] = int(len(msk))
    qa["verification_max_abs_dev"] = vs["max_abs_dev_overall"]
    qa["verification_n_mismatch"] = vs["n_mismatch"]
    qa["step1_errors"] = vs["n_errors"]
    # rows of the lmproc statistics that were never compared, and processed items of which nothing was compared
    qa["verification_rows_not_compared"] = vs.get("other_status")
    qa["verification_n_items_done"] = vs.get("n_items_done")
    qa["verification_n_items_compared"] = vs.get("n_items_compared")
    qa["n_assessed_with_n_control_lt3"] = int((fl.loc[fl["flag"] != "not assessable", "n_control"] < 3).sum())
    qa["n_assessed_without_bound_note"] = int(fl.loc[fl["flag"] != "not assessable", "bound_note"].isna().sum())
    qa["input_table_problems"] = table_problems
    for name_, ps in table_problems.items():
        print(f"intensity-report: {name_}: " + "; ".join(ps), file=sys.stderr)
    hard = dict(flags_rows=len(ca), flags_item_ids_equal_catalogue=True, flag_values_valid=True, n_above_control_outside_tiers_ABC=0,
                n_above_control_with_cap_candidate=0, n_inherited_flag_differs_from_parent=0, n_derived_with_parent_not_inheriting=0,
                n_used_references_not_of_reference_class=0, n_items_using_reference_not_assigned=0,
                n_positive_controls_used_as_reference=0, n_items_in_mask_table=qa["n_items_converted"],
                verification_n_mismatch=0, step1_errors=0, n_assessed_without_bound_note=0,
                verification_rows_not_compared={}, verification_n_items_compared=qa["verification_n_items_done"],
                input_table_problems={})
    failed = {k: (qa[k], v) for k, v in hard.items() if qa[k] != v}
    from improc.provenance import file_sha256
    from lmproc.qc.guards import CHECKED_TABLES
    qa["checked_tables"] = {n: file_sha256(os.path.join(out, n)) for n in CHECKED_TABLES}     # the later steps compare them (since 1.4.1)
    qa["hard_checks_failed"] = {k: list(map(str, v)) for k, v in failed.items()}
    with open(os.path.join(out, "qa_checks.json"), "w", encoding="utf8") as fh:
        json.dump(qa, fh, indent=1, default=str)
    print(json.dumps(qa, indent=1, default=str))
    if failed:
        raise SystemExit(f"QA FAILED: {failed}")

    # ------------------------------------------------------------------------------------------
    # 2. numbers for the results section (all read back from the files)
    # ------------------------------------------------------------------------------------------
    fc = fl["flag"].value_counts().reindex(FLAGS, fill_value=0)
    ind = fl[fl["independent_observation"]]
    fci = ind["flag"].value_counts().reindex(FLAGS, fill_value=0)
    pos = fl[fl["item_role"] == "positive control"]
    posc = pos["flag"].value_counts().reindex(FLAGS, fill_value=0)
    m2 = msk[msk["n_fl_channels"] > 0]
    mflag = m2["mask_flag"].astype(object).fillna("(no flag)").value_counts().rename_axis("mask flag").reset_index(name="n images")
    na = fl[fl["flag"] == "not assessable"].copy()
    na["reason_class"] = (na["reason"].str.replace(r"^inherited from parent [^:]+: ", "", regex=True)
                          .str.replace(r"\(none: .*\)", "", regex=True).str.replace(r"no usable reference \(.*", "no usable reference", regex=True)
                          .str.slice(0, 140))
    na_t = na["reason_class"].value_counts().rename_axis("reason").reset_index(name="n items")
    ev_t = (fl[fl["flag"] != "not assessable"].assign(reason=lambda d: d["reason"].str.replace(r"^inherited from parent [^:]+: ", "", regex=True))
            .groupby(["flag", "reason"]).size().reset_index(name="n items"))
    absmet_ratio_not = int(fl["reason"].astype(str).str.contains("ratio within the reference range; absolute criteria met").sum())
    excl = (fl["references_excluded"].dropna().astype(str).str.split("; ").explode().str.replace(r"^[^:;]+: ", "", regex=True)
            .str.replace(r" \(.*\)", "", regex=True).value_counts().rename_axis("exclusion").reset_index(name="n item x reference exclusions"))
    stab = pd.crosstab(fl["flag"], fl["stability"]).reindex(FLAGS).reset_index()
    stab_e = pd.crosstab(fl["flag"], fl["stability_extended"]).reindex(FLAGS).reset_index()
    tiers = thr.groupby(["tier", "flag_cap", "signal_units"]).agg(n_groups=("group_id", "size"), n_groups_n_control_lt3=("n_control", lambda s: int((s < 3).sum())),
                                                                 n_control_min=("n_control", "min"), n_control_median=("n_control", "median"),
                                                                 n_control_max=("n_control", "max"), n_items=("n_items_in_group", "sum")).reset_index()
    cls = fl[fl["comparison_class"].notna()].groupby(["comparison_class", "like_for_like_geometry"]).size().reset_index(name="n items")
    ver_stat = pd.DataFrame([dict(statistic=k, max_abs_deviation=v) for k, v in vs["max_abs_dev_per_statistic"].items()])
    n_sat_items = int(fl["notes"].astype(str).str.contains("saturated")[fl["flag"] != "not assessable"].sum())
    multi = met[met["n_planes"] > 1].drop_duplicates("item_id")
    n_orphan = int((ca["parent_item"].notna() & ~ca["parent_item"].isin(ca["item_id"])).sum())
    n_multi = int(ca["expected_channels"].astype(str).str.contains(";").sum())
    # the verification sentence of the methods text is written from these counts, never stronger than they are
    not_compared_txt = ", ".join(f"{k}: {v}" for k, v in (vs.get("other_status") or {}).items()) or "none"
    key = dict(n_catalogue=len(ca), n_converted=qa["n_items_converted"], n_with_fl=qa["n_items_metrics"],
               flag_counts=fc.to_dict(), flag_counts_independent=fci.to_dict(), positive_controls=posc.to_dict(),
               n_groups=len(thr), n_groups_lt3=int((thr["n_control"] < 3).sum()), absolute_met_ratio_not=absmet_ratio_not)

    # ------------------------------------------------------------------------------------------
    # 3. INTENSITY_METHODS.md
    # ------------------------------------------------------------------------------------------
    T = []
    w = T.append
    w(f"""# Intensity flags: does the treatment channel carry signal above the autofluorescence of the assigned reference images?

**Credit:** {AUTHOR}.
**Generated by** `python -m lmproc.qc intensity-report` (every number in section 9 is read back from the output files at run time; the time of the run is in `improc_manifest.json`).
**Steps:** intensity-metrics (metrics), intensity-flags (thresholds, flags, sensitivity), intensity-report (checks, this document).

This document describes what was computed and how. It does not interpret biology: a flag states only whether the pixel
data of the expected channel exceed the assigned reference images under the stated rules.

## 1. How to re-run

Conda environment `lmproc` (python 3.12; numpy, pandas, scipy, tifffile), from the ImProc repository root. Threads only (process pools can be refused in sandboxed sessions).

```
python -m lmproc.qc intensity-metrics --qc <qc folder> --workers 11   # {vs['n_items_done']} OME-TIFFs; run times per item in intensity_metrics_log.csv; resumable (_cache); --force recomputes
python -m lmproc.qc intensity-flags   --qc <qc folder> --config <yaml>
python -m lmproc.qc intensity-report  --qc <qc folder> --config <yaml>   # checks + this document
```

Inputs (read-only): `04_control_assignment.csv`, `03_acquisition_settings_per_channel.csv`, `01_sheet_catalogue_reconciliation.csv` (input tables,
see docs/lmproc/qc/INPUT_SCHEMA.md of ImProc), the lmproc `<image>__intensity_stats.csv` of every item, and the OME-TIFFs. Raw data and existing lmproc
outputs are never modified; all outputs are new files in `<qc>/intensity`. Memory: every worker reads one plane at a time.

## 2. Output files

| file | content |
|---|---|
| `per_image_channel_metrics.csv` | one row per item x fluorescence channel x population (`all_voxels`, `mip`) |
| `per_image_channel_ratios.csv` | one row per item x population x ordered pair of fluorescence channels |
| `per_image_mask.csv` | one row per converted item: tissue-mask diagnostics |
| `verification_vs_intensity_stats.csv`, `verification_summary.json` | comparison of the recomputed raw statistics with lmproc |
| `provenance_collision_items.csv` | items not converted because of an output-name collision: which raw file the surviving OME-TIFF comes from |
| `thresholds.csv` | one row per comparison group x expected channel: tier, n_control, reference items, every threshold |
| `thresholds_ratio.csv` | one row per comparison group x expected channel x other channel: reference ratio range |
| `intensity_flags.csv` | exactly one row per catalogue item ({len(fl)} rows) |
| `sensitivity.csv`, `sensitivity_summary.csv` | flag of every item under every alternative definition |
| `reference_leave_one_out.csv`, `reference_leave_one_out_summary.csv` | each reference image tested against the other references of its group |
| `operating_characteristics_by_definition.csv` | per definition: leave-one-out outcome, positive controls flagged, treated items per class |
| `flag_counts.json`, `qa_checks.json` | counts read back from `intensity_flags.csv`; consistency checks |
| `_cache/<item>.json`, `_cache/<item>.npz` | per-item results and exact integer histograms (in mask and whole frame) |

Main columns of `intensity_flags.csv`: `flag`; `stability` (four required alternative families) and `stability_extended` (plus four
extra alternatives); `reason`; `tier`, `flag_cap` (highest class the tier permits), `comparison_class`, `like_for_like_geometry`;
`n_control_assigned`, `n_control` (references actually used), `control_items_used`, `references_excluded`, `bound_note`; `group_id`
(key into `thresholds.csv`); `expected_channel`, `expected_channel_name`, `per_expected_channel_flags`; `population_item`,
`population_reference`, `signal_units`; criterion c1: `item_mask_bgsub_mean`, `ctrl_max_mask_bgsub_mean`, `c1_fold_over_ctrl_max`, `c1_limit` with
`c1_limit_kind` and `c1_fold_over_limit`, `c1_mean_above_ctrl` (above this limit), `c1_probability_by_chance`; criterion c2: `ctrl_pooled_p99_9`, `item_fraction_above_p99_9`, `ctrl_max_fraction_above_p99_9`,
`c2_pixel_fraction_above_ctrl`; `absolute_criteria_met`; criterion c3: `ratio_n_other_channels_tested`, `ratio_n_above_ctrl`,
`ratio_min_fold_over_ctrl_max`, `ratio_max_fold_over_ctrl_max`, `ratio_comparison_level`, `ratio_n_control_min`, `ratio_detail`,
`c3_ratio_above_ctrl`; `inherited_from`, `own_flag` (what a derived image would get on its own); `alt_*` (flag under each
alternative, or "not applicable"); `alternatives_changing_flag`; `loo_*` (reference images: leave-one-out tests and outcomes);
`mask_fraction`, `mask_flag`, `phase1_assessability`, `notes`, `credit`. In `signal_units` "counts" means grey values above background.

## 3. Step 1: per-image, per-channel metrics

**Scope.** {qa['n_items_converted']} of {len(ca)} catalogue items have an OME-TIFF and were all processed ({vs['n_errors']} errors); the {len(ca) - qa['n_items_converted']} remaining items were not
converted and are flagged "not assessable". No image and no pixel was sub-sampled: every plane of
every channel was read; all percentiles come from one-bin-per-grey-value integer histograms (data are uint8 or uint16).
{qa['n_items_metrics']} items have at least one classified fluorescence channel (`em_class` blue, cyan, green, yellow, red, farred in input
table 03); {qa['n_items_converted'] - qa['n_items_metrics']} have none (RGB brightfield, transmitted light only, or unnamed channels). Transmitted-light, RGB and FLIM auxiliary
channels get no metrics; their raw statistics were still recomputed for the verification, except for a channel without a row in the lmproc
statistics file (such as the FLIM image of mean arrival times).

**Populations.** `all_voxels` = every pixel of every Z plane and time point; `mip` = maximum-intensity projection over Z and T (the
projection lmproc uses). For a single plane both are identical. {len(multi)} items with fluorescence channels have more than one plane.

**Background (lmproc definition, recomputed and verified).** Camera, integrating and unknown detectors: the 1st percentile
(inverted-CDF, i.e. an actual grey value) of the MIP over Z and T of that channel. Photon-counting detectors: constant 0. For
deconvolved data lmproc notes that the same number is an intensity floor, not a camera offset. The detector class is taken from
the lmproc statistics file. Columns `*_bgsub_*` use this value.
*Population-consistent background.* The lmproc value is a MIP percentile. For the all-voxel population of Z stacks and time series it
over-subtracts (the MIP holds the maximum of the noise over the planes), which makes all-voxel means of dim channels negative.
The column `background_population` therefore applies the same rule to the population analysed: equal to the lmproc background for
the `mip` population and for single planes, and the 1st percentile of all voxels (0 for photon counting) for the `all_voxels`
population of multi-plane images. Columns `*_popbg_*` use it. The flagging step uses the population-consistent background; for the
`mip` population and single planes this is exactly the lmproc background.

**Tissue mask (one per image).** S = sum over the classified fluorescence channels of max(MIP_c - background_c, 0); S is smoothed with a
Gaussian (sigma = 1 pixel); mask = log(1 + S) > Otsu threshold of log(1 + S) (256 bins). For the all-voxel population the 2-D mask
is applied to every plane. Justification: (a) the mask is defined once per image from all fluorescence channels, not from the expected
channel, so the same pixels are used for every channel and every ratio, in treated and reference images alike; (b) the logarithm keeps
dim tissue in the mask when one structure is very bright (a linear Otsu threshold then selects only the brightest objects; lmproc flags
its own per-channel linear Otsu mask as below 0.1 % of the frame for part of the channels); (c) light smoothing suppresses single-pixel shot noise in
low-count photon-counting data. Limits: the mask is a signal mask, not an anatomical segmentation. Where tissue fills the frame it
selects the brighter part of the tissue; it depends on all channels, including the expected one. Whole-frame statistics
(`bgsub_mean_image`, `bgsub_p99_image`, `bgsub_p99_9_image`) are reported beside the in-mask ones, and the sensitivity analysis repeats
the flagging without any mask. Mask diagnostics: `mask_fraction`, `mask_eta` (Otsu separability), `mask_flag` ("mask fails: < 0.1 % of
the frame", "mask fails: constant composite", "mask covers > 95 % of the frame", "weak separation: Otsu eta < 0.5").
A mask below 0.1 % of the frame is treated as failed
(image not assessable, never used as reference).

**Per channel and population.** Raw n, min, max, mean, median, p99, p99.9; saturation value (that of the lmproc table: the highest value
that the stated bits allow) and saturated fraction (value >= saturation value) for the whole frame and inside the mask; in-mask background-subtracted mean, median, p99,
p99.9 and SD; whole-frame background-subtracted mean, p99, p99.9; exposure time and in-mask counts per second where the exposure is
recorded (camera systems).

**Channel ratios.** For every ordered pair of fluorescence channels of an image and both populations: ratio of the in-mask
background-subtracted means, and the median over mask pixels of the pixel-wise ratio (num - bg_num) / (den - bg_den), using only pixels
whose denominator is positive (`pixel_ratio_valid_fraction` gives their share). A ratio of means is empty when the denominator mean is
not positive. Both background definitions are given (`*_popbg` columns).

**Verification against lmproc.** {vs['n_items_compared']} of the {vs['n_items_done']} items processed were compared with their
`__intensity_stats.csv`, (item, channel, population) row by row; rows that could not be compared: {not_compared_txt}.
{vs['n_comparisons']} comparisons (n_pixels, min, max, mean, median, sd, saturated_n, background, mip_p1, and the
percentiles 0.1 to 99.99). Maximum absolute deviation {vs['max_abs_dev_overall']}; mismatches: {vs['n_mismatch']}.

**Provenance of output-name collisions** ({len(prov)} items). Each OME-TIFF listed here shares its sanitised output name with a second raw acquisition
that was not converted. The conversion JSON `source`, the plane SHA-256 list of that JSON recomputed from the OME-TIFF, and
the raw path stored in the OME-XML were compared; the table shows for each item whether they agree:

{md_table(prov[['item_id', 'colliding_item_not_converted', 'conversion_json_source', 'tif_plane_sha256_equal_conversion_json', 'ome_xml_contains_source_path', 'source_is_item_raw', 'source_is_colliding_raw']])}

## 4. Step 2: comparison sets

**References.** Only the `control_items` assigned in input table 04 are used, and only for the item they were assigned to. A reference that is named
twice is used once. A copy of another usable reference, or an image derived from it, is not used (`references_excluded`; not for deconvolved images). Positive-control
images are never references. A reference is dropped for a comparison when (a) table 04 says that it is not assessable, or its tissue mask failed, (b) it is saturated in the
matched channel in at least 0.1 % of the pixels analysed (its p99.9 is then the saturation value), or (c) it is raw and the item is
deconvolved (or the reverse). `n_control_assigned` is the number in table 04; `n_control` is the number actually used and is printed beside
every threshold.

**Like with like.** Each image has a comparison class: `plane` (raw, one Z plane; time series are pooled frames), `stack` (raw, Z > 1),
`projection` (cellSens maximum Z projection of a raw stack), `deconvolved` (deconvolved stack, or a projection of one).

| item | references used | population |
|---|---|---|
| plane | reference planes | all voxels (= the plane; all frames of a time series) |
| stack | reference stacks | MIP (alternative: all voxels) |
| projection | reference stacks | the projection versus the MIP of the reference stacks |
| deconvolved | deconvolved references only | never compared with raw |

When no assigned reference has the required geometry (a stack item with only plane references, or the reverse), no absolute criterion
is evaluated; only the channel ratio is compared, on the 2-D MIP image of both sides (a plane is its own MIP), and the flag can be at
most "candidate". Number of Z planes, zoom, pixel size and binning are not part of the settings signature (limits, section 10).

**Channel matching.** The expected channel of the item is located in each reference by input table 03: by an equal `sig_strict`, else by an equal
`sig_relaxed`, else by the emission class. The order is the same in every tier, and other channels are matched in the same way. In tiers A, B
and C an absolute criterion needs the expected channel matched by `sig_strict` in every reference; without that only the ratio is compared.

## 5. Step 2: criteria

Let E be the expected channel, x the in-mask background-subtracted value.

* **c1 (image level).** mean_mask(x_E) of the item > upper bound of the per-image mean_mask(x_E) of the references. Primary bound, from 3 references
  on: the one-sided 95 % prediction limit for one further image, exp(m + t(0.95, n - 1) s sqrt(1 + 1/n)), with the mean m and the standard deviation s of
  ln mean_mask(x_E) over the n references (column `c1_limit`). With fewer references, or when a reference mean is not above 0: the control maximum, and the flag is at most "candidate".
* **c2 (pixel level).** T = p99.9 of the pooled in-mask pixels of all references (exact, from summed histograms; every reference pixel has
  equal weight). f = fraction of mask pixels with x_E > T. Criterion: f(item) > largest f of any single reference image.
* **absolute evidence** = c1 AND c2.
* **c3 (ratio).** For each other fluorescence channel O of the item (excluding the other expected channels and the table-04
  `secondary_channels`, in which the same fluorophore also emits): R = mean_mask(x_E) / mean_mask(x_O). Criterion: R(item) > R of every
  reference (fold = R(item) / max R(reference) > 1) for EVERY evaluable other channel. Where the exposure times of both channels are
  recorded on both sides the ratio is formed from counts per second (identical to the raw ratio when exposures are equal; when they differ,
  the reference gets the shorter of the two exposures for E and the longer for O, the largest ratio that it allows; a ratio at or below that of the
  references with their own exposures is not met, and one between the two is not decided; c1 and c2 in counts per second likewise). Comparison
  level of a pair: "matched" (both channels strictly matched), "exposure-normalised", or "raw, settings differ". Where the
  absolute criteria are permitted in tiers A, B, C, pairs at the level "raw, settings differ" are not used. A pair is not evaluable when the item's denominator mean is not positive; a reference
  does not contribute to a pair when its ratio is not positive or its other channel is saturated. When the other channel of the item itself is
  saturated (at least 0.1 % of the pixels analysed), its ratio is an upper limit: at or below the references it counts as not met; above them the pair
  is not evaluable, the flag is at most "candidate", and the column `notes` names the channel.

**What each tier permits.**

| tier | absolute criteria | ratio | highest flag |
|---|---|---|---|
| A, B, C (settings matched) with like-for-like geometry | yes, in counts above background | yes | above control |
| A, B, C where the `sig_strict` of the expected channel differs in a reference | no | yes | candidate |
| A-, B-, C- (same channel and objective, settings differ) | only on camera systems with recorded exposure on both sides: counts per second above background, labelled "exposure-normalised" | yes | candidate |
| D (settings differ) | no | yes | candidate |
| any tier without a like-for-like reference geometry | no | yes (MIP image) | candidate |

**Decision.**

| ratio c3 | absolute evidence | flag |
|---|---|---|
| evaluated, not met | any | not above control |
| met | met, settings matched | above control |
| met | met on exposure-normalised signal | candidate |
| met | not met, or not permitted | candidate (evidence only from ratio) |
| not evaluable | met, settings matched | above control (noted) |
| not evaluable | met on exposure-normalised signal | candidate |
| not evaluable | not met | not above control |
| not evaluable | not permitted | not assessable |
| not decided (exposures differ, see c3) | any | not assessable, with the factor in `reason` |
| not evaluable | not decided (exposures differ) | not assessable, with the factor in `reason` |

An image whose absolute criteria are met but whose ratio is inside the reference range is "not above control" under the primary
definition; the column `absolute_criteria_met` and the alternative `alt_without_ratio` identify these images, and they are marked
"borderline". With several expected channels ({n_multi} items) each is evaluated and the item takes the highest class;
when none is "above control" or "candidate" and one could not be judged because it is saturated or its exposure differs, the item is
"not assessable".

**n_control.** With 3 references or more, 5 % of the images without label meet c1 by chance in one expected channel (column `c1_probability_by_chance`: 0.05;
with several expected channels that of at least one of them, for two 0.0975 when they vary independently). This holds for every n when
the image means of unlabelled tissue are log-normal; when one image in ten scatters three times as widely it is 5 to 6 %, and when one in ten is three times as
bright it is 8 %. It is the mean over many studies: all images of one study share their references, so with 3 references 1 study in 12 has more than 20 %. It holds for
images of the same kind as the references. When all references come from one specimen or day and the image from another, it is 10 to 16 % if specimens differ as
much as images of one specimen do, and more references do not help: take them from several. Few references give a high limit, so a weak label is missed more often, but no
more false ones are called. With 1 or 2 references the bound is the control maximum, which an unlabelled image exceeds with probability 1/(n + 1) (0.5, 0.33),
and the flag is at most "candidate". The ratio (c3) of an unlabelled image is above that of its n references in about 1 of n + 1 cases with any n, and the image is "candidate" then. A study can ask for more references with `intensity.min_references_above_control` (default 3). `bound_note` and
`c1_limit_kind` state for every assessed item which bound was used. c2 and c3 use the control maximum. Up to version 1.4.2 c1 did too, with any number of references;
`alt_bound_control_maximum` gives the flag under that bound.

**Derived images.** A cellSens projection or deconvolved copy whose parent is in the catalogue inherits the flag of its parent
(`inherited_from`); its own evaluation is kept in `own_flag` for information. Derived images are never counted as observations
(`independent_observation` = False).

**Not assessable (reason given).** Not converted; no fluorescence channel; empty frame, or another reason in the column `assessability` (table 04); failed tissue mask; treatment
unresolved; channels unnamed; reference image (no expected fluorophore channel; its leave-one-out result is in the `loo_*` columns);
expected channel not acquired; no reference; no deconvolved reference; saturated reference; no criterion evaluable.

## 6. Leave-one-out check of the reference images

For every comparison group, each reference image is evaluated against the remaining references of the group with exactly the rules of
the group (same tier, expected channel, population, units). A group with one reference cannot be tested. The share of reference images
flagged is NOT a false-positive rate, because the images tested are those that set the limits. Exactly one of n references has the highest mean, so with 2 references criterion c1
is met by one of them whatever the images show. With 3 or more the prediction limit of the other references is used, and about 1 in 20 meets c1 when the means are
log-normal; clearly more says that they are not, or that the references are not of one kind. The check shows which reference stands out. The rate of false flags is found with
images without label that no `control_items` names, entered in table 04 as treated images; for c1 alone 5 % are expected (section 5, n_control).

## 7. Positive controls

Images of the class "positive control (never used as background)" are evaluated like treated images and never used as references.
The number flagged is the sensitivity benchmark (section 9).

## 8. Step 3: alternative definitions

| name | change from the primary definition | applicable to | family |
|---|---|---|---|
| `alt_bound_log_mean3sd` | upper bound = exp(mean + 3 SD of ln x) instead of the prediction limit (c1) and the control maximum (c2, c3), for c1, c2 (fractions, when all > 0) and c3 | n_control >= 3 (with fewer the bound stays the control maximum) | required |
| `alt_pixel_p99` | pooled reference p99 instead of p99.9 in c2 | items with an absolute criterion | required |
| `alt_without_ratio` | c3 not used: flag from the absolute criteria alone | items with both absolute and ratio criteria | required |
| `alt_all_voxels` | all-voxel population instead of the MIP | stacks with like-for-like references | required |
| `alt_bound_control_maximum` | the bound of c1 is the control maximum instead of the prediction limit (the rule up to 1.4.2) | items with an absolute criterion and n_control >= 3 | extra |
| `alt_ratio_any` | c3 met when the ratio exceeds the references for ANY other channel instead of every one | items with more than one other channel | extra |
| `alt_whole_frame` | no tissue mask: whole-frame mean, whole-frame pixels, whole-frame ratio | all assessed items | extra |
| `alt_ratio_pixel_median` | c3 on the median pixel-wise ratio instead of the ratio of means | items with a ratio criterion | extra |

`stability` = "borderline" when the flag changes under any applicable required alternative, "stable" when it does not, "not tested"
when no required alternative applies. `stability_extended` also uses the four extra alternatives. An alternative under which an item
cannot be evaluated makes no statement and is not counted as a change. Derived images take the stability of their parent.

## 9. Results (read back from the output files)

**Flags, all {len(fl)} catalogue items:** {', '.join(f'{k}: {int(v)}' for k, v in fc.items())}.
**Independent observations only ({len(ind)} items):** {', '.join(f'{k}: {int(v)}' for k, v in fci.items())}.
Items inheriting the flag of a parent: {qa['n_inherited']}. Comparison groups: {len(thr)}, of which {int((thr['n_control'] < 3).sum())} have n_control < 3;
{qa['n_assessed_with_n_control_lt3']} of the {int((fl['flag'] != 'not assessable').sum())} assessed items rest on fewer than 3 reference images.
Images with absolute criteria met but ratio inside the reference range (flag "not above control"): {absmet_ratio_not}.
Assessed items whose expected channel contains saturated pixels (signal is a lower bound): {n_sat_items}.

**Positive controls ({len(pos)} images):** {', '.join(f'{k}: {int(v)}' for k, v in posc.items())}.

Flags by treatment:

{md_table(crosstab(fl, 'treatment'))}

Flags by control tier (tier of the evaluation used; "(none)" = no tier):

{md_table(crosstab(fl, 'tier'))}

Evidence pattern of the assessed items:

{md_table(ev_t)}

Reasons for "not assessable":

{md_table(na_t)}

Comparison groups by tier:

{md_table(tiers)}

Comparison class of the evaluated items:

{md_table(cls)}

Reference exclusions (item x reference):

{md_table(excl) if len(excl) else 'none'}

Tissue mask flags ({len(m2)} images with fluorescence channels; mask fraction median {m2['mask_fraction'].median():.3f}, 5th percentile {m2['mask_fraction'].quantile(0.05):.3f}, 95th percentile {m2['mask_fraction'].quantile(0.95):.3f}):

{md_table(mflag)}

Leave-one-out of the reference images (rates over evaluable tests):

{md_table(lsum.drop(columns=[c for c in ('rate_c1', 'rate_c2', 'rate_c3') if c in lsum]))}

Stability (required alternatives):

{md_table(stab)}

Stability (required and extra alternatives):

{md_table(stab_e)}

Flag changes per alternative:

{md_table(ssum)}

Operating characteristics of each definition (leave-one-out of the references, which is no false-positive rate, section 6; positive controls = sensitivity side):

{md_table(oc.drop(columns=['required_family']).set_index('definition').T.reset_index().rename(columns={'index': 'quantity'}))}

Verification against lmproc, maximum absolute deviation per statistic:

{md_table(ver_stat)}

## 10. Limits

1. **Settings that a file does not record.** Some formats, for example the `.vsi` files of cellSens, do not record laser power and camera
   gain. For such images "settings matched" means same channel name, objective, bit depth and exposure time only. Exposure normalisation (counts per
   second) assumes a linear camera response and equal illumination power and gain; for the absolute criteria it is used only in
   tiers A-, B-, C- and yields at most "candidate" (the channel ratios use it in every tier, section 5).
   The camera noise does not grow with the exposure, so noise alone gives more counts per second in a shorter exposure. The signal of a reference is therefore divided
   by the shorter of the two exposures: an item is above it only when it is above in counts and in counts per second. A label weaker than the factor between the exposures cannot be shown: such items are "not assessable".
2. **Small reference sets.** A group can have very few reference images (section 9). With one or two references no image is "above control". The prediction
   limit of three references is high (about 3 times their mean when images differ by 30 %), so a weak label stays unseen: "not above control" is then no proof of absence.
3. **Tier D and other unmatched comparisons.** Ratios formed under different laser power, gain or detection bands are dominated by the
   settings. With heterogeneous reference sets the reference ratio range is wide and the "every other channel" rule rarely passes
   (see the positive controls and `alt_ratio_any`).
4. **Tissue mask.** Signal-based, not anatomical (section 3). Field content (how much tissue, which tissue) differs between images and is not controlled.
5. **Geometry.** Number of Z planes, Z range, zoom, pixel size and binning are not part of the signatures of table 03. A MIP grows with the
   number of planes; all-voxel means fall with out-of-focus planes. Stack-with-stack comparisons do not correct for different depths.
6. **Background.** The lmproc background is an image percentile, not a measured dark level; in a frame without empty background it is
   tissue signal, and the background-subtracted signal is then under-estimated. For deconvolved data it is an intensity floor.
7. **Saturation.** An item saturated in its expected channel (0.1 % of the pixels or more) is still evaluated, but its signal and its ratios are lower limits: they can be above the references,
   never "not above" them, and it is "not assessable" where such a criterion would decide the flag. A saturated reference is excluded;
   a saturated other channel of an item: section 5, c3.
8. **8-bit photon-counting data.** Grey values are few; ties at the pooled p99.9 can make the largest reference fraction above it small.
9. **Ratios.** Other channels are not guaranteed to be free of the treatment's signal (bleed-through) beyond the table-04 `secondary_channels`;
   a second fluorophore or stain in another channel changes the ratio in either direction.
10. **Time series** (Z = 1, T > 1) are treated as planes with all frames pooled; bleaching and movement are not modelled.
11. **Inheritance** follows `parent_item` only; {n_orphan} derived images whose parent is not in the catalogue are evaluated on their own.

## 11. Choices that need confirmation by the person responsible for the data

* c1 uses the in-mask mean (image-level signal). Sparse signal in few cells moves the mean little; it is then visible only in c2.
* c3 requires the ratio to exceed the references for every evaluable other channel (primary). The alternative "any other channel" is
  delivered per item (`alt_ratio_any`) with its leave-one-out count and its positive-control count (section 9).
* Absolute evidence without ratio support is "not above control" plus "borderline", following the pre-specified rule
  ("exceeds both and its channel ratio departs from the control ratio").
* Reference images receive the flag "not assessable" (no expected channel) with their leave-one-out result in separate columns.
""")
    with open(os.path.join(out, "INTENSITY_METHODS.md"), "w", encoding="utf8") as fh:
        fh.write("\n".join(T))
    here = os.path.dirname(os.path.abspath(__file__))
    for f in ("intensity_metrics.py", "intensity_flags.py", "intensity_report.py"):
        src = os.path.join(here, f)
        if os.path.exists(src) and os.path.abspath(src) != os.path.abspath(os.path.join(out, f)):
            shutil.copyfile(src, os.path.join(out, f))              # with the time of now, so that the manifest lists it
    with open(os.path.join(out, "report_key_numbers.json"), "w", encoding="utf8") as fh:
        json.dump(key, fh, indent=1, default=str)
    print("wrote INTENSITY_METHODS.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
