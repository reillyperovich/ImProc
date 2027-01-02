# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.qc.consolidate -- one row per catalogue item: treatment, references, intensity flag, FLIM flag, visual score
(step consolidate).

Inputs
    <qc>/04_control_assignment.csv                          per-image treatment, expected channel, control tier
    <qc>/03_acquisition_settings_per_channel.csv            excitation lines (reference_excitation_match)
    <qc>/intensity/intensity_flags.csv                      pre-specified intensity rule (intensity-flags)
    <qc>/flim/flim_flags.csv, flim_flags_sensitivity.csv    lifetime flags (flim-flags); files carry "#" comment lines. A study without
                                                            a FLIM image needs none: the missing tables are written without rows
    <qc>/visual_review/visual_review_unblinded.csv          blinded visual scores, round 1
    <qc>/visual_review/visual_review_round2_unblinded.csv   blinded visual scores, round 2 (blind repeats dropped)
    <qc>/visual_review/review_key*_UNBLINDED.csv            the channel that was shown (where the keys are there, since 1.4.1): an
                                                            image scored in another channel than that of its flag is named
                                                            on the error stream and in the column visual_basis; it is also
                                                            said when the scorer could tell the references
Outputs
    <qc>/treatment_flags.csv                 one row per row of table 04
    <qc>/treatment_flags_summary_by_date.csv one row per date x session x channel family x treatment (independent treated images)
Definitions
    reference_excitation_match  whether the reference images used for the intensity flag were excited with the same laser
                              lines as the image (all / some / none) in the channels that were compared: the expected channel
                              and the other channels of the ratios.  "none" makes the intensity comparison uninformative.
    intensity_evidence        'above control' / 'candidate' (the pre-specified flag); 'absolute criteria met, ratio criterion
                              not met' (flag is 'not above control' but mean AND pixel-fraction criteria are met); 'none';
                              'not assessable'.
    item_role                 positive control / reference / treated / not evaluable.
    evidence_summary_posthoc  DEFINED AFTER UNBLINDING, descriptive only.  Visual evidence = blinded score S.
                              S and any intensity evidence -> 'intensity and visual evidence'; S alone -> 'visual evidence only';
                              flag above control/candidate without S -> 'intensity flag only (not supported by eye)';
                              otherwise 'no evidence of signal above autofluorescence' (or 'not assessable'). An image that
                              table 04 marks as not assessable is 'not assessable', whatever its score (since 1.4.1).
    Derived images and duplicate acquisitions (parent_item set) take the visual score of their parent (of the
    nearest parent with a score, where the parent is itself a copy) and are not independent observations.
    An empty date, session, organism, family or treatment is the group '(not recorded)' of the summary by date.
Parameters
    --qc DIR (required)
Exit code
    0 written; 1 intensity-metrics or intensity-report recorded a failed check for <qc>/intensity, or the tables are not those
    that intensity-report checked, or the study has FLIM images and the tables of flim-flags are missing (nothing is written; one line says why); 2 --qc lies inside the code repository. Without <qc>/intensity/qa_checks.json the
    step runs as before and says that the intensity tables were used without those checks. Item ids are read as
    text (lmproc.qc.schema.ID_DTYPES).
How to run
    python -m lmproc.qc consolidate --qc <qc folder>
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse, json, os, sys
import numpy as np, pandas as pd

CREDIT = "Reilly Perovich, ORCID 0009-0002-2767-9060"
def b(x): return str(x).lower() in ("true", "1", "yes")

# ---- decision rules (module level so that tests can call them) ----
def intensity_evidence(r):
    if r.intensity_flag in ("above control", "candidate"): return r.intensity_flag
    if r.intensity_flag == "not assessable": return "not assessable"
    if b(r.absolute_criteria_met): return "absolute criteria met, ratio criterion not met"
    return "none"

NOT_EVALUABLE = "not evaluable (no fluorescence channel, treatment unresolved or not converted)"
def role(r):
    if "not converted" in str(getattr(r, "assessability", "")): return NOT_EVALUABLE            # no image, so no observation (METHODS 1): up to 1.4.2 it was counted
    rc = r.reference_class if isinstance(r.reference_class, str) else ""
    known = getattr(r, "intensity_role", None)                   # intensity-flags compares with the word of the configuration (known issue 625); up to 1.4.2 the beginning of the word decided here
    if known == "positive control" if isinstance(known, str) else rc.startswith("positive"): return "positive control"
    if rc: return "reference"
    if isinstance(r.channel_map_status, str) and r.channel_map_status.startswith("resolved"): return "treated"
    return NOT_EVALUABLE

def summary(r):
    if r.item_role == "reference": return "reference image"
    if r.item_role.startswith("not evaluable"): return "not evaluable"
    if getattr(r, "marked_not_assessable", False): return "not assessable"
    ie, v = r.intensity_evidence, r.visual_score
    q = ie in ("above control", "candidate", "absolute criteria met, ratio criterion not met")
    if v == "S" and q: return "intensity and visual evidence"
    if v == "S": return "visual evidence only"
    if ie in ("above control", "candidate"): return "intensity flag only (not supported by eye)"
    if ie == "not assessable" and v in ("U", "not reviewed"): return "not assessable"
    return "no evidence of signal above autofluorescence"

def nmset(s):
    try: return tuple(sorted({int(round(float(d["nm"]))) for d in json.loads(s)})) or None      # an empty list [] is not recorded (since 1.4.1)
    except Exception: return None

def scored_ancestor(item, parent, scored):
    """The nearest item with a visual score of its own above `item`, up the chain of parent_item, or None: the vendor projection of
    a duplicate takes the score of the image that the duplicate is a copy of, as its intensity flag does (since 1.4.1; up to
    1.4.0 only the first parent was looked at). parent: {item: parent_item}; scored: the items with a score."""
    seen = {item}
    while True:
        item = parent.get(item)
        if not isinstance(item, str) or item in seen or item not in parent: return None
        if item in scored: return item
        seen.add(item)

# the two beginnings of exclass() for an image of which no reference is known to share the laser lines; avg-summary counts by them
NONE_SHARES = ("no reference shares", "no reference with recorded lines shares")
def exclass(r):
    if not isinstance(r.control_items_used, str): return "no reference used"
    f = r.reference_excitation_match_fraction
    if pd.isna(f): return "excitation not recorded"
    unknown = getattr(r, "references_without_excitation", "")         # known issue 434: up to 1.4.2 they were left out without a word
    if unknown: return f"{'some references share' if f else NONE_SHARES[1]} the excitation lines; not recorded for {unknown}"
    if f == 1: return "all references share the excitation lines"
    if f == 0: return f"{NONE_SHARES[0]} the excitation lines: intensity and ratio comparison uninformative"
    return "some references share the excitation lines"


def tables_of_flim(qc, t04):
    """None, or what is missing: a study without a FLIM image needs no flim-flags (since 1.4.1; before, a traceback). Its tables are then
    written without rows, for this step and for the averaged documents. An image that got its `flim = y` later has no row in them, and no flag."""
    missing = [n for n in ("flim_flags.csv", "flim_flags_sensitivity.csv") if not os.path.exists(os.path.join(qc, "flim", n))]
    images = list(t04.loc[t04["flim"] == "y", "item_id"]) if "flim" in t04 else []
    if images:
        if missing:
            return (f"consolidate: {' and '.join(missing)} missing in {os.path.join(qc, 'flim')}, and table 04 has {len(images)} FLIM image(s): "
                    "run flim-flags all, reference and sensitivity first. Nothing was written")
        from lmproc.qc.schema import ID_DTYPES
        have = set(pd.read_csv(os.path.join(qc, "flim", "flim_flags.csv"), comment="#", low_memory=False, dtype=ID_DTYPES).item_id)
        without = [i for i in images if i not in have]
        return (f"consolidate: flim_flags.csv has no row for {len(without)} of the {len(images)} FLIM image(s) of table 04 ({', '.join(without[:12])}"
                f"{', ...' if len(without) > 12 else ''}): run flim-flags all, reference and sensitivity again. Nothing was written") if without else None
    from lmproc.qc.lifetime import write_empty_tables
    new = write_empty_tables(os.path.join(qc, "flim"), keep=True)
    if new: print(f"no FLIM image in table 04 (column flim): {len(new)} table(s) without rows written to {os.path.join(qc, 'flim')}")
    return None

def new_round_helps(qc) -> bool:
    """Whether an image that had the grey middle panel in round 1 has a control scale now, a reference or another one: only then can new
    sheets hide the references better. An image of tier D has the grey panel in every round."""
    from lmproc.qc.review_select import compared_references
    from lmproc.qc.schema import ID_DTYPES
    key = pd.read_csv(os.path.join(qc, "visual_review", "review_key_UNBLINDED.csv"), low_memory=False, dtype=ID_DTYPES)
    grey = key[key.signal_units.isna() | key.ctrl_pooled_p99_9.isna()]; ref = grey.why.astype(str).str.startswith("reference")
    now = compared_references(os.path.join(qc, "intensity", "thresholds.csv"))
    fl = pd.read_csv(os.path.join(qc, "intensity", "intensity_flags.csv"), low_memory=False, dtype=ID_DTYPES)
    scale = set(fl.item_id[fl.signal_units.notna() & fl.ctrl_pooled_p99_9.notna()])
    return any(pd.notna(now[i][3]) for i in grey.item_id[ref] if i in now) or bool(set(grey.item_id[~ref]) & scale)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m lmproc.qc consolidate", allow_abbrev=False, description="One row per catalogue item with every flag.")
    ap.add_argument("--qc", required=True, help="QC folder"); QC = ap.parse_args(argv).qc
    from lmproc.qc.guards import intensity_hard_checks, other_images, refuse_inside_repository
    from lmproc.qc.schema import ID_DTYPES, marked_not_assessable, with_groups          # item ids are text
    refuse_inside_repository({"--qc (output treatment_flags*.csv)": QC})
    refusal, note = intensity_hard_checks(os.path.join(QC, "intensity"))
    refusal = refusal or other_images(QC, os.path.join(QC, "intensity"))
    if refusal:
        print(refusal, file=sys.stderr); return 1
    print(note)
    from lmproc.qc.guards import joined_tables
    CA = pd.read_csv(os.path.join(QC, "04_control_assignment.csv"), low_memory=False, dtype=ID_DTYPES)
    IF = pd.read_csv(os.path.join(QC, "intensity", "intensity_flags.csv"), low_memory=False, dtype=ID_DTYPES)
    refusal = tables_of_flim(QC, CA)
    if not refusal and "flim" in CA and (CA["flim"] == "y").any():
        from lmproc.qc.guards import flags_of_other_tables
        refusal, note = flags_of_other_tables(QC, "flim-flags", os.path.join(QC, "flim"))
        if note: print(note)
    if refusal:
        print(refusal, file=sys.stderr); return 1
    joined = joined_tables(QC)                                   # as they are now, with the tables without rows that tables_of_flim writes
    FF = pd.read_csv(os.path.join(QC, "flim", "flim_flags.csv"), comment="#", low_memory=False, dtype=ID_DTYPES)
    FS = pd.read_csv(os.path.join(QC, "flim", "flim_flags_sensitivity.csv"), comment="#", low_memory=False,
                     dtype=ID_DTYPES)
    dc = [c for c in FS.columns if "differ" in c.lower()][0]          # flag_differs_between_settings
    prov = set(FS.loc[FS[dc].map(b), "item_id"])                     # FLIM class depends on settings tuned on these data
    if not os.path.exists(first := os.path.join(QC, "visual_review", "visual_review_unblinded.csv")):
        print(f"refused: {first} is missing: score the blinded sheets of review-sheets first (docs/lmproc/qc/INPUT_SCHEMA.md)", file=sys.stderr); return 1
    V1 = pd.read_csv(first, low_memory=False, dtype=ID_DTYPES).dropna(how="all")[["item_id", "code", "visual_score", "visual_note"]].assign(visual_round=1)
    second = os.path.join(QC, "visual_review", "visual_review_round2_unblinded.csv")
    if os.path.exists(second):
        V2 = pd.read_csv(second, low_memory=False, dtype=ID_DTYPES).dropna(how="all")
    else:                                                        # a small study can have no image left for it (review-select --round 2 says so)
        print(f"note: no second round of scores ({second} is not there): the scores of the first round are used")
        V2 = pd.DataFrame(columns=["item_id", "code", "visual_score", "visual_note", "why"], dtype=str)
    V2 = V2[~V2.why.str.startswith("blind repeat")][["item_id", "code", "visual_score", "visual_note"]].assign(visual_round=2)
    VV = pd.concat([V1, V2], ignore_index=True)
    if twice := list(VV.item_id[VV.item_id.duplicated()].unique()):                     # up to 1.4.2 an AssertionError without a word (known issue 655)
        both = [i for i in twice if i in set(V1.item_id) & set(V2.item_id)]
        print(f"refused: {len(twice)} image(s) have more than one visual score: {', '.join(map(str, twice[:12]))}{', ...' if len(twice) > 12 else ''}. "
              + ("They are in the scores of round 1 and of round 2: round 1 was drawn again after round 2. Run review-select and review-sheets for round 2 again and have its images scored"
                 if both else "Leave one row for each image in the table of scores") + ". Nothing was written", file=sys.stderr); return 1
    icol = ["item_id", "item_role", "channels_compared", "flag", "stability", "reason", "inherited_from", "own_flag", "tier", "flag_cap", "n_control", "control_items_used", "signal_units", "c1_mean_above_ctrl",
            "c2_pixel_fraction_above_ctrl", "absolute_criteria_met", "c3_ratio_above_ctrl", "c1_fold_over_ctrl_max", "ratio_n_above_ctrl", "ratio_n_other_channels_tested",
            "alt_without_ratio", "alt_ratio_any", "independent_observation"]
    T = CA.merge(IF[[c for c in icol if c in IF]].rename(columns={"item_role": "intensity_role", "flag": "intensity_flag", "stability": "intensity_stability", "reason": "intensity_reason", "tier": "intensity_tier", "n_control": "n_control_used"}), on="item_id", validate="one_to_one")
    fl_extra = [c for c in FF.columns if c in ("flag_reason", "part_a_class", "fluorophore_consistency", "fluorophore_reference", "reference_used", "fluorophore_class")]
    T = T.merge(FF[["item_id", "flim_flag"] + fl_extra].rename(columns={"flag_reason": "flim_flag_reason", "part_a_class": "flim_shift_class"}), on="item_id", how="left", validate="one_to_one")
    T["flim_flag_provisional"] = np.where(T.item_id.isin(prov), "provisional: class depends on analysis settings tuned on these data", np.where(T.flim_flag.notna(), "no", ""))
    T = T.merge(VV.rename(columns={"code": "visual_code"}), on="item_id", how="left", validate="one_to_one")
    T["visual_basis"] = np.where(T.visual_score.notna(), "own image, blinded", "")
    from lmproc.qc.steps import SCORE_AGAIN
    from lmproc.qc.review_select import image_scored, references_could_be_told, shown_in_another_channel
    replaced, said = image_scored(QC, CA)              # the score of an image that is no longer there says nothing about the one that is (known issue 622)
    m_ = T.item_id.isin(replaced); T.loc[m_, ["visual_score", "visual_note"]] = None
    T.loc[m_, "visual_basis"] = "not used: the image was replaced or converted from another file after it was shown to the scorer: to be scored again"
    other = {i: c for i, c in shown_in_another_channel(QC, IF).items() if i in set(VV.item_id) - set(replaced)}
    for i, (shown, right) in other.items():
        of = "the flag is of" if IF.expected_channel[IF.item_id == i].notna().any() else "the label is expected in"
        T.loc[T.item_id == i, "visual_basis"] = f"own image, blinded, but channel {shown} was shown and {of} channel {right}: to be scored again"
    par = T.set_index("item_id")[["visual_score", "visual_note"]]
    parent, scored = dict(zip(T.item_id, T.parent_item)), set(T.item_id[T.visual_score.notna()])
    from_ = T.item_id.map(lambda i: None if i in scored else scored_ancestor(i, parent, scored)); m_ = from_.notna()
    m_ &= ~T.item_id.isin(replaced)
    T.loc[m_, "visual_score"] = from_[m_].map(par.visual_score); T.loc[m_, "visual_note"] = from_[m_].map(par.visual_note)
    T.loc[m_ & T.visual_score.notna(), "visual_basis"] = "inherited from parent acquisition"
    T.loc[m_ & T.visual_score.notna() & from_.isin(other), "visual_basis"] = "inherited from parent acquisition, which was scored in another channel than that of its flag, or than the expected one when it has no flag"
    T["visual_score"] = T.visual_score.fillna("not reviewed")

    T["intensity_evidence"] = T.apply(intensity_evidence, axis=1)
    T["item_role"] = T.apply(role, axis=1)
    marked = set(CA.item_id[CA.assessability.map(marked_not_assessable).notna()]) if "assessability" in CA else set()
    T["marked_not_assessable"] = T.item_id.isin(marked) | T.inherited_from.isin(marked)
    T["evidence_summary_posthoc"] = T.apply(summary, axis=1)
    # ---- do the references share the excitation lines of the image? ----
    # Channel ratios and absolute intensities depend on the excitation wavelength (decisive for multiphoton data, where the
    # line is tuned per experiment).  An image whose references were all excited at other wavelengths has no valid intensity
    # comparison: its flag "not above control" is then uninformative, not a negative result.
    ST = pd.read_csv(os.path.join(QC, "03_acquisition_settings_per_channel.csv"), low_memory=False, dtype=ID_DTYPES)
    ST["ex_nm"] = ST.excitation.map(lambda s: nmset(s) if isinstance(s, str) else None)
    acq_ex = ST.dropna(subset=["ex_nm"]).groupby("item_id").ex_nm.agg(lambda s: tuple(sorted(set(x for t in s for x in t))))   # all lines of the acquisition
    ch_ex = {(i, int(c)): e for i, c, e in zip(ST.item_id, pd.to_numeric(ST.channel, errors="coerce"), ST.ex_nm) if c == c and e is not None}
    def same_lines(r):
        """{reference: True, False or None (not recorded)}: whether it was excited with the same lines as the image in the channels that were compared, which are
        the expected channel and the other channels of the ratios. Up to 1.4.2 all lines of the two acquisitions were compared, so that a further
        stain in the image, which no criterion used, made a matched comparison "uninformative" (known issue 628)."""
        refs = r.control_items_used.split(";"); src = r.inherited_from if isinstance(r.inherited_from, str) else r.item_id
        try: pairs = json.loads(r.channels_compared)
        except (TypeError, ValueError, AttributeError): pairs = {}
        if not pairs: return {c: None if acq_ex.get(c) is None or acq_ex.get(src) is None else acq_ex[c] == acq_ex[src] for c in refs}      # flags of an earlier version
        out = {}
        for c in refs:
            two = [(ch_ex.get((src, int(own))), ch_ex.get((c, int(of[c])))) for own, of in pairs.items() if c in of]
            out[c] = None if any(None in t for t in two) else all(x == y for x, y in two)
        return out
    def exfrac(r):
        if not isinstance(r.control_items_used, str): return np.nan
        known = [v for v in same_lines(r).values() if v is not None]
        return float(np.mean(known)) if known else np.nan
    T["excitation_lines_nm"] = T.item_id.map(lambda i: "+".join(str(x) for x in acq_ex.get(i)) if acq_ex.get(i) is not None else "")
    T["reference_excitation_match_fraction"] = T.apply(exfrac, axis=1)
    T["references_without_excitation"] = [";".join(c for c, v in same_lines(r).items() if v is None) if isinstance(r.control_items_used, str) else "" for r in T.itertuples()]
    T["reference_excitation_match"] = T.apply(exclass, axis=1)
    T["evidence_summary_note"] = "descriptive synthesis defined after unblinding; intensity_flag (pre-specified rule), absolute_criteria_met and visual_score are the primary columns"
    T["credit"] = CREDIT
    out_cols = ["item_id", "acq_date", "session_folder", "image_name", "organism", "instrument", "ch_family", "series_class", "unit_role", "independent_observation", "parent_item", "item_role", "treatment", "reference_class", "treatment_source",
                "expected_colour", "expected_channels", "expected_channel_names", "expected_band_nm", "channel_map_status", "assessability", "control_tier", "intensity_tier", "n_control_used", "control_items_used",
                "intensity_flag", "intensity_stability", "intensity_reason", "own_flag", "inherited_from", "flag_cap", "signal_units", "c1_mean_above_ctrl", "c2_pixel_fraction_above_ctrl", "absolute_criteria_met", "c3_ratio_above_ctrl",
                "c1_fold_over_ctrl_max", "ratio_n_above_ctrl", "ratio_n_other_channels_tested", "alt_without_ratio", "alt_ratio_any", "intensity_evidence", "excitation_lines_nm", "reference_excitation_match", "reference_excitation_match_fraction",
                "flim", "flim_flag", "flim_flag_reason", "flim_shift_class", "fluorophore_reference", "fluorophore_consistency", "flim_flag_provisional",
                "visual_score", "visual_note", "visual_basis", "visual_round", "visual_code", "evidence_summary_posthoc", "evidence_summary_note", "credit"]
    TF = T[[c for c in out_cols if c in T.columns]].sort_values("item_id").reset_index(drop=True)
    assert len(TF) == len(CA) and TF.item_id.is_unique
    TF.to_csv(os.path.join(QC, "treatment_flags.csv"), index=False)

    # ---- per-date summary of the independent treated images ----
    chk = pd.read_csv(os.path.join(QC, "treatment_flags.csv"), low_memory=False, dtype=ID_DTYPES)
    io = chk[chk.independent_observation.map(b)]; tr = io[io.item_role == "treated"].copy()
    short = {"intensity and visual evidence": "intensity+visual", "visual evidence only": "visual only", "intensity flag only (not supported by eye)": "intensity only",
             "no evidence of signal above autofluorescence": "no evidence", "not assessable": "not assessable"}
    tr["ev"] = tr.evidence_summary_posthoc.map(short); key = ["acq_date", "session_folder", "organism", "ch_family", "treatment"]
    tr = with_groups(tr, key)                                    # an image without a date, organism ... is counted too (since 1.4.1)
    bd = tr.pivot_table(index=key, columns="ev", values="item_id", aggfunc="count", fill_value=0).reset_index()
    for c in short.values():
        if c not in bd: bd[c] = 0
    bd["n_images"] = bd[list(short.values())].sum(axis=1); bd["n_any_evidence"] = bd[["intensity+visual", "visual only", "intensity only"]].sum(axis=1)
    tiers = tr.groupby(key).control_tier.agg(lambda x: "; ".join(sorted({(str(t)[:2].strip() if not str(t).startswith("none") else "none") for t in x.dropna()})) or "none").rename("control_tiers").reset_index()
    bd = bd.merge(tiers, on=key)[key + ["n_images", "intensity+visual", "visual only", "intensity only", "no evidence", "not assessable", "n_any_evidence", "control_tiers"]]
    bd.to_csv(os.path.join(QC, "treatment_flags_summary_by_date.csv"), index=False)
    from lmproc.qc.guards import write_joined_tables
    write_joined_tables(QC, joined)                              # after the tables: when one could not be written, the later steps see that the old ones are out of date (known issue 626)
    print("treatment_flags.csv rows", len(chk), "| roles:", chk.item_role.str.slice(0, 22).value_counts().to_dict())
    print("independent treated:", len(tr), tr.evidence_summary_posthoc.value_counts().to_dict())
    if other:
        print(f"WARNING: {len(other)} image(s) were scored by eye in another channel than the one that their flag rests on, or than the expected one when they have no flag (column visual_basis; review-select of 1.4.0 or earlier "
              "showed the green channel, or the first of several expected channels). "
              + f"{SCORE_AGAIN}: " + ", ".join(sorted(other)), file=sys.stderr)
    if replaced:
        print(f"WARNING: the scores by eye of {len(replaced)} image(s) are not used, because the image was replaced or converted from another file after it was shown to the scorer: "
              f"{', '.join(sorted(replaced))}. {SCORE_AGAIN}", file=sys.stderr)
    for t in said: print(t, file=sys.stderr if t.startswith("WARNING") else sys.stdout)
    told = references_could_be_told(QC)
    if told:
        print(f"WARNING: round 1 of the visual review was not fully blind: {told} had a grey middle panel (no control scale), so the scorer could tell references and other images apart. "
              + ("Say so with the scores, or run review-select and review-sheets again and have them scored again" if new_round_helps(QC) else
                 "Say so with the scores. New sheets would have the same grey panels (known issue 178)"), file=sys.stderr)
    print("summary groups:", len(bd), "| with any evidence:", int((bd.n_any_evidence > 0).sum()))
    return 0

if __name__ == "__main__":
    sys.exit(main())
