# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.qc.intensity_flags -- thresholds from the assigned reference images, intensity flags, leave-one-out and
alternative definitions (step intensity-flags).

Purpose
    Step 2  Derive thresholds from the ASSIGNED reference images only (04_control_assignment.csv,
            column control_items) and only as the control tier permits; flag every catalogue item
            'above control' | 'candidate' | 'not above control' | 'not assessable'; leave-one-out
            check of the reference images against each other (no false-positive rate, known issue 392).
    Step 3  Repeat the flagging under alternative definitions and mark each item stable/borderline.
Inputs
    <qc>/04_control_assignment.csv, <qc>/03_acquisition_settings_per_channel.csv   (input tables)
    <out>/per_image_channel_metrics.csv, per_image_channel_ratios.csv, per_image_mask.csv,
    <out>/_cache/<item_id>.npz                                (intensity-metrics)
Outputs (in <out>, default <qc>/intensity)
    thresholds.csv                 one row per comparison group x expected channel
    thresholds_ratio.csv           one row per comparison group x expected channel x other channel
    intensity_flags.csv            exactly one row per catalogue item
    sensitivity.csv                one row per item x alternative definition
    sensitivity_summary.csv        per alternative: n applicable, n changed, transitions
    operating_characteristics_by_definition.csv   per definition: leave-one-out flags of the
                                   reference images, positive controls flagged, treated items per class
    reference_leave_one_out.csv    one row per comparison group x reference image
    reference_leave_one_out_summary.csv
    flag_counts.json               counts read back from intensity_flags.csv
Parameters
    --qc DIR (required), --out DIR, --config YAML: vocabulary.reference_classes and positive_control_class
    (which reference_class values are references / positive controls), intensity.min_references_above_control
    (fewer references: at most 'candidate'; default 3), intensity.families_without_exposure_
    normalisation (channel families whose absolute signal is never exposure-normalised).
How to run
    python -m lmproc.qc intensity-flags --qc <qc folder> [--config <yaml>]

RULES IMPLEMENTED (full text: INTENSITY_METHODS.md)
    like with like   comparison class of an image: 'plane' (raw, one Z plane; time series are pooled
                     frames), 'stack' (raw, Z > 1), 'projection' (cellSens maximum Z projection of a raw
                     stack), 'deconvolved' (deconvolved stack or projection of one).
                     plane      <-> reference planes                       population all_voxels
                     stack      <-> reference stacks                       population mip (alt: all_voxels)
                     projection <-> reference stacks, their MIP statistics population mip
                     deconvolved<-> deconvolved references only (never raw)
    criteria         c1  in-mask background-subtracted MEAN of the expected channel > upper bound of the
                         reference per-image means (primary: 95 % prediction limit of the logarithms from 3
                         references on, see prediction_limit(); with fewer the control maximum, and at most 'candidate')
                     c2  fraction of mask pixels above the pooled reference p99.9 > the largest such
                         fraction in any single reference image
                     c3  ratio expected / other channel (ratio of in-mask background-subtracted means)
                         above the reference ratio for EVERY evaluable other fluorescence channel
                     absolute evidence = c1 AND c2
    tiers            A, B, C     absolute (counts) + ratio            -> at most 'above control'
                     A-, B-, C-  exposure-normalised absolute (counts per second; camera systems with
                                 known exposure on both sides only) + ratio  -> at most 'candidate'
                                 (a reference is divided by the shorter of the two exposures, see shorter())
                     D           ratio only                           -> at most 'candidate'
                     no like-for-like reference geometry: ratio only (MIP image on both sides) -> at most 'candidate'
    references       the images of control_items, each once; of a reference and its copy, or an image derived from it, only the
                     reference is used (since 1.4.1; not so for deconvolved items, whose references are always derived ones)
    decision         ratio evaluated and not met                      -> 'not above control'
                     ratio met, matched absolute met                  -> 'above control'
                     ratio met, otherwise                             -> 'candidate'
                     ratio above the references, but the other channel of the image is saturated: that ratio is not used,
                                                                      -> at most 'candidate' (after 1.4.2)
                     ratio not evaluable: matched absolute met        -> 'above control'
                                          normalised absolute met     -> 'candidate'
                                          absolute not met            -> 'not above control'
                     nothing evaluable                                -> 'not assessable'
                     the expected channel of the image is saturated, and the ratio (without a ratio: the absolute criteria) is not
                     above the references: it is a lower limit        -> 'not assessable' (after 1.4.2)
                     exposures differ, and the ratio (without a ratio: the absolute criteria) is above the references by less than
                     the factor between the exposures                 -> 'not assessable' (after 1.4.2)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import time
from collections import OrderedDict

import numpy as np
import pandas as pd

AUTHOR = "Reilly Perovich, ORCID 0009-0002-2767-9060"
FL_CLASSES = ("blue", "cyan", "green", "yellow", "red", "farred")
# vocabulary of table 04 and photon-counting families: set from the configuration by configure()
REF_CLASSES = ("negative control", "untreated tissue", "unstained, same session")
POS_CLASS = "positive control (never used as background)"
NO_CPS_FAMILIES = ("LASX",)
MIN_REFERENCES = 3           # fewest references for 'above control' (intensity.min_references_above_control)
LIMIT_FROM = 3               # fewest references for which criterion c1 uses the prediction limit; with fewer: the control maximum
LIMIT_CONFIDENCE = 0.95      # one-sided: 1 - the share of unlabelled images that lie above the limit by chance
SAT_LIMIT = 0.001            # >= 0.1 % of mask pixels saturated: p99.9 is the saturation value -> image unusable as reference
MASK_MIN_FRACTION = 0.001    # tissue mask smaller than 0.1 % of the frame: mask failed
MATCHED, RELAXED = ("A", "B", "C"), ("A-", "B-", "C-")
# columns of thresholds_ratio.csv, for a study without any ratio (one fluorescence channel per image)
THR_RATIO_COLUMNS = ["group_id", "tier", "expected_channel_name", "other_channel_name", "other_em_class", "n_control", "comparison_level",
                     "ratio_units", "ctrl_ratio_min", "ctrl_ratio_max", "reference_items", "example_item"]
LIMIT_NAMES = {"prediction": "95 % prediction limit", "max": "control maximum", "logsd": "mean + 3 SD of the logarithms"}      # column c1_limit_kind
RANK = {"above control": 3, "candidate": 2, "not above control": 1, "not assessable": 0}

# alternative definitions (step 3). 'required' = the four families named in the task.
PRIMARY = dict(bound="prediction", pixel_pct="p99.9", ratio="all", pop="primary", mask=True, ratio_stat="ratio_of_means")
ALTS = OrderedDict([
    ("alt_bound_log_mean3sd", dict(PRIMARY, bound="logsd")),      # limit of c1, maxima of c2 and c3 -> exp(mean + 3 SD of ln x)
    ("alt_pixel_p99",         dict(PRIMARY, pixel_pct="p99")),    # pooled p99.9 -> pooled p99
    ("alt_without_ratio",     dict(PRIMARY, ratio="off")),        # absolute criteria only
    ("alt_all_voxels",        dict(PRIMARY, pop="all_voxels")),   # stacks: MIP -> all voxels
    ("alt_ratio_any",         dict(PRIMARY, ratio="any")),        # extra: any other channel instead of every
    ("alt_bound_control_maximum", dict(PRIMARY, bound="max")),    # extra: limit of c1 = the control maximum (the rule up to 1.4.2)
    ("alt_whole_frame",       dict(PRIMARY, mask=False)),         # extra: no tissue mask
    ("alt_ratio_pixel_median", dict(PRIMARY, ratio_stat="median_ratio")),  # extra: median pixel-wise ratio in mask
])
REQUIRED_ALTS = ("alt_bound_log_mean3sd", "alt_pixel_p99", "alt_without_ratio", "alt_all_voxels")


# ------------------------------------------------------------------------------------------------
# data access
# ------------------------------------------------------------------------------------------------
class Data:
    def __init__(self, qc: str, out: str):
        from lmproc.qc.schema import ID_DTYPES, copies_of_items  # item ids are text: 001 stays 001 and matches lists
        self.ca = pd.read_csv(os.path.join(qc, "04_control_assignment.csv"), dtype=ID_DTYPES)
        acq = pd.read_csv(os.path.join(qc, "03_acquisition_settings_per_channel.csv"), dtype=ID_DTYPES)
        self.acq = acq[acq["em_class"].isin(FL_CLASSES)].copy()
        self.acq["channel"] = self.acq["channel"].astype(int)
        self.acq_by = {k: v.set_index("channel") for k, v in self.acq.groupby("item_id")}
        met = pd.read_csv(os.path.join(out, "per_image_channel_metrics.csv"), dtype=ID_DTYPES)
        self.met = {(r.item_id, int(r.channel), r.population): r for r in met.itertuples()}
        self.met_items = set(met["item_id"])
        self.decon = set(met.loc[met["background_method"].astype(str).str.contains("deconvolved"), "item_id"])
        rat = pd.read_csv(os.path.join(out, "per_image_channel_ratios.csv"), dtype=ID_DTYPES)
        self.rat = {(r.item_id, r.population, int(r.num_channel), int(r.den_channel)): r for r in rat.itertuples()}
        self.mask = pd.read_csv(os.path.join(out, "per_image_mask.csv"), dtype=ID_DTYPES).set_index("item_id")
        self.cache = os.path.join(out, "_cache")
        self._npz = {}
        self.pool_cache = {}
        self.cai = self.ca.set_index("item_id")
        self.copies = copies_of_items(self.ca)
        self.parent = dict(zip(self.ca["item_id"], self.ca["parent_item"]))
        self.ca["tier"] = self.ca["control_tier"].fillna("").map(lambda s: s.split(" ")[0].rstrip(":") if s else "")

    def hist(self, iid: str, c: int, pop: str, masked: bool = True):
        """(grey values, counts) of channel c inside the tissue mask (or of the whole frame)."""
        if iid not in self._npz:
            with np.load(os.path.join(self.cache, iid + ".npz")) as z:
                self._npz[iid] = {k: z[k] for k in z.files}
        d = self._npz[iid]
        sfx = ("v", "n") if masked else ("wv", "wn")
        return d[f"c{c}_{pop}_{sfx[0]}"].astype(np.float64), d[f"c{c}_{pop}_{sfx[1]}"].astype(np.int64)

    def comp_class(self, iid: str) -> str:
        r = self.cai.loc[iid]
        if r["series_class"] == "deconvolved" or iid in self.decon:
            return "deconvolved"
        if r["series_class"] == "cs_projection":
            return "projection"
        if iid in self.mask.index and self.mask.loc[iid, "size_z"] > 1:
            return "stack"
        return "plane"


def match_channel(d: Data, ref: str, row) -> tuple:
    """Channel of reference image `ref` that corresponds to the item channel `row` (an acq row).
    Returns (channel index, level) with level strict > relaxed > class; (None, None) if absent or
    ambiguous."""
    a = d.acq_by.get(ref)
    if a is None:
        return None, None
    for key, lvl in (("sig_strict", "strict"), ("sig_relaxed", "relaxed")):
        m = a.index[a[key] == row[key]]
        if len(m) == 1:
            return int(m[0]), lvl
    m = a.index[a["em_class"] == row["em_class"]]
    if len(m) == 1:
        return int(m[0]), "class"
    if len(m) > 1:
        m2 = a.index[(a["em_class"] == row["em_class"]) & (a["name"] == row["name"])]
        if len(m2) == 1:
            return int(m2[0]), "class"
    return None, None


def pooled_percentile(vals: list, cnts: list, p: float) -> float:
    """Exact inverted-CDF percentile of pooled pixels given per-image (values, counts)."""
    v = np.concatenate(vals)
    c = np.concatenate(cnts)
    o = np.argsort(v, kind="stable")
    v, c = v[o], c[o]
    cdf = np.cumsum(c)
    return float(v[np.searchsorted(cdf, p / 100.0 * cdf[-1] - 1e-9 * cdf[-1], side="left")])


def frac_above(v, c, thr) -> float:
    n = c.sum()
    return float(c[v > thr].sum() / n) if n else float("nan")


def prediction_limit(x: list, confidence: float = LIMIT_CONFIDENCE):
    """One-sided prediction limit for ONE further image of the same kind: exp(m + t(confidence, n - 1) * s * sqrt(1 + 1/n)), with the mean m and the standard
    deviation s (n - 1) of ln x over the n references. When the means of images without label are log-normal, 5 % of such images lie above it, for every n.
    The control maximum is exceeded by 1/(n + 1) of them instead: 25 % with 3 references (known issue 391). None: fewer than 2 values, or one <= 0."""
    from scipy.stats import t
    if len(x) < 2 or min(x) <= 0:
        return None
    lx = np.log(x)
    return float(np.exp(lx.mean() + t.ppf(confidence, len(x) - 1) * lx.std(ddof=1) * np.sqrt(1 + 1 / len(x))))


def upper_bound(x: list, kind: str):
    """Upper bound of the reference values. 'max': the control maximum. 'logsd': exp(mean + 3 SD of
    ln x), needs n >= 3 positive values, otherwise not computable (None). 'prediction': prediction_limit()."""
    x = [float(v) for v in x if v is not None and np.isfinite(v)]
    if not x:
        return None
    if kind == "max":
        return max(x)
    if kind == "prediction":
        return prediction_limit(x)
    if len(x) < 3 or min(x) <= 0:
        return None
    lx = np.log(x)
    return float(np.exp(lx.mean() + 3 * lx.std(ddof=1)))


# ------------------------------------------------------------------------------------------------
# one observation = one image seen through the channel template of a comparison group
# ------------------------------------------------------------------------------------------------
def observation(d: Data, iid: str, pop: str, E: int, E_level: str, others: dict, masked: bool) -> dict:
    """Collect signal, exposure, saturation and ratios of image iid. others = {key: (channel, level)}."""
    m = d.met.get((iid, E, pop))
    if m is None or not (m.mask_n > 0):
        return None
    a = d.acq_by[iid]
    expo = lambda c: float(a.loc[c, "exposure_s"]) if pd.notna(a.loc[c, "exposure_s"]) else None
    # background: population-consistent (equals the lmproc background for the MIP population and single planes;
    # 1st percentile of all voxels for the all-voxel population of stacks / time series)
    o = dict(item_id=iid, pop=pop, E=E, E_level=E_level, exp_E=expo(E), masked=masked,
             mean=float(m.mask_popbg_mean) if masked else float(m.popbg_mean_image), bg=float(m.background_population),
             sat=float(m.mask_saturated_fraction) if masked else float(m.saturated_fraction),
             mask_fraction=float(m.mask_fraction), others={})
    for k, (c, lvl) in others.items():
        if c is None:
            continue
        mo = d.met.get((iid, c, pop))
        if mo is None:
            continue
        if masked:
            r = d.rat.get((iid, pop, E, c))
            rom = None if r is None or pd.isna(r.ratio_of_means_popbg) else float(r.ratio_of_means_popbg)
            med = None if r is None or pd.isna(r.median_pixel_ratio_popbg) else float(r.median_pixel_ratio_popbg)
            den = float(mo.mask_popbg_mean)
        else:
            den = float(mo.popbg_mean_image)
            rom = (o["mean"] / den) if den > 0 else None
            med = None
        o["others"][k] = dict(channel=c, level=lvl, exp=expo(c), ratio=rom, median_ratio=med, den=den,
                              sat=float(mo.mask_saturated_fraction) if masked else float(mo.saturated_fraction))
    return o


def shorter(a: float, b: float) -> float:
    """Exposure by which the counts of a reference (b) are divided when they are compared with those of an image (a): the shorter of the two (known issue 393).

    The counts above the background hold light, which grows with the exposure t, and a part that does not: the background is a low percentile, so
    the camera noise alone gives about 2.3 SD of it. S = L t + N, in which L and N of an image are not known apart. An image without label, exposed for a, can
    then show at most S(b) * max(1, a / b) counts, or S(b) / min(a, b) per second of a. An image above that is above its reference in counts AND in counts
    per second. Up to 1.4.2 the counts were divided by b: with a < b the noise alone exceeded the references. An image between the two bounds is not decided,
    see evaluate()."""
    return min(a, b)


def evaluate(d: Data, tgt: dict, refs: list, mode: str, opt: dict, matched_tier: bool, n: int = None) -> dict:
    """Criteria c1-c3 of `tgt` against the references `refs`, see _evaluate(). With different exposures there are two bounds: a criterion is met above the
    higher one (shorter()), not met at or below the lower one (each reference per second of its own exposure), and between them it is not decided: None, and
    ev['undecided'] has its name and the factor between the bounds. A label weaker than this factor cannot be told from the part of the counts that does not
    grow with the exposure, and an image that holds one must not be called 'not above control'. A maximum of the references grows with each of them, a
    prediction limit does not: a dark reference that is divided by less lowers their spread, and the limit with it. The bound that is meant to be the higher
    one can then be the lower one, so c1 has to lie above both, and c1_bound is the larger of the two (known issue 637)."""
    ev = _evaluate(d, tgt, refs, mode, opt, matched_tier, n=n)
    ev["undecided"] = {}
    if ev["factor_abs"] > 1 or any(p["factor"] > 1 for p in ev["pairs"]):
        low = _evaluate(d, tgt, refs, mode, opt, matched_tier, own=True, n=n)
        crossed = ev.get("c1_bound") is not None and low.get("c1_bound") is not None and low["c1_bound"] > ev["c1_bound"]
        if crossed:
            ev.update(c1_bound=low["c1_bound"], c1_kind=low["c1_kind"], c1_fold_limit=ev["signal"] / low["c1_bound"] if low["c1_bound"] > 0 else None)
            if ev["c1"] and not ev["signal"] > low["c1_bound"]:
                ev["c1"] = None
                ev["undecided"]["c1"] = ev["factor_abs"]
        for k in ("c1", "c2", "abs_ok", "c3"):
            if ev[k] is False and low[k] is not False:
                ev[k] = None
                ev["undecided"][k] = max(p["factor"] for p in ev["pairs"]) if k == "c3" else ev["factor_abs"]
        if crossed and ev["abs_ok"] is not None:          # from the two criteria as they are now
            ev["abs_ok"] = both_met(ev["c1"], ev["c2"])
            if ev["abs_ok"] is None:
                ev["undecided"]["abs_ok"] = ev["factor_abs"]
    return ev


def both_met(a, b):
    """a AND b of two criteria, each True, False or None (not decided): False as soon as one is not met, whatever the other is."""
    return False if a is False or b is False else None if a is None or b is None else True


def _evaluate(d: Data, tgt: dict, refs: list, mode: str, opt: dict, matched_tier: bool, own: bool = False, n: int = None) -> dict:
    """Apply criteria c1-c3 to target observation `tgt` against reference observations `refs`.
    mode: 'counts' (settings matched), 'cps' (exposure-normalised), None (no absolute criterion).
    own: with different exposures, divide each reference by its own (the lower bound of evaluate()).
    n: references of the group, when one of them is left out of `refs` and tested (leave-one-out): the kind of limit is that of the group."""
    ev = dict(n_ref=len(refs), mode=mode, c1_kind=None, c1=None, c2=None, c3=None, abs_ok=None, factor_abs=1.0)
    # Expected channel of THIS image saturated (known issue 624, the mirror of 395): the detector cut its signal off, so its mean and its ratios are lower
    # limits of the true ones. Above the references: stays so. Not above them: says nothing, and the criterion is not decided.
    cut = tgt.get("sat", 0) if tgt.get("sat", 0) >= SAT_LIMIT else None
    ev["expected_saturated"] = {}                         # the criteria that are not decided for this reason: {criterion: share of saturated pixels}
    # ---------------- absolute criteria ---------------------------------------------------------
    if mode in ("counts", "cps") and refs:
        sc = (lambda o: 1.0) if mode == "counts" else (lambda o: 1.0 / (o["exp_E"] if o is tgt or own else shorter(tgt["exp_E"], o["exp_E"])))
        if mode == "cps":
            ev["factor_abs"] = max(r["exp_E"] / shorter(tgt["exp_E"], r["exp_E"]) for r in refs)
        ref_means = [r["mean"] * sc(r) for r in refs]
        kind = opt["bound"]
        ub = None if kind == "prediction" and (n or len(refs)) < LIMIT_FROM else upper_bound(ref_means, kind)
        if ub is None:                                    # not computable (too few references, or a mean <= 0): control maximum
            kind, ub = "max", upper_bound(ref_means, "max")
        tm = tgt["mean"] * sc(tgt)
        ev.update(signal=tm, ctrl_means_min=min(ref_means), ctrl_means_max=max(ref_means), c1_bound=ub, c1_kind=kind,
                  c1=None if ub is None else bool(tm > ub), c1_fold=None if not max(ref_means) > 0 else tm / max(ref_means),
                  c1_fold_limit=None if not ub or ub <= 0 else tm / ub)
        pct = 99.9 if opt["pixel_pct"] == "p99.9" else 99.0
        ck = (tuple((r["item_id"], r["E"], r["pop"], r["masked"]) for r in refs), mode, pct, tuple(sc(r) for r in refs))
        if ck not in d.pool_cache:                        # pooled reference pixels: computed once per reference set
            hv, hc = [], []
            for r in refs:
                v, c = d.hist(r["item_id"], r["E"], r["pop"], r["masked"])
                hv.append((v - r["bg"]) * sc(r))
                hc.append(c)
            thr_ = pooled_percentile(hv, hc, pct)
            d.pool_cache[ck] = (thr_, [frac_above(v, c, thr_) for v, c in zip(hv, hc)], int(sum(c.sum() for c in hc)))
        thr, rf, npool = d.pool_cache[ck]
        ev["n_pooled_reference_pixels"] = npool
        v, c = d.hist(tgt["item_id"], tgt["E"], tgt["pop"], tgt["masked"])
        tf = frac_above((v - tgt["bg"]) * sc(tgt), c, thr)
        fb = max(rf)
        if opt["bound"] == "logsd":                       # log-scale bound on the fractions when all are > 0
            fb2 = upper_bound(rf, "logsd")
            fb = fb2 if fb2 is not None else fb          # not computable (n < 3 or a zero fraction): control maximum
        ev.update(pixel_threshold=thr, frac_above=tf, ctrl_max_frac=max(rf), c2_bound=fb,
                  c2=None if fb is None else bool(tf > fb))
        if cut and ev["c1"] is False:
            ev["c1"] = None
            ev["expected_saturated"]["c1"] = cut
        if cut and ev["c2"] is False and (v.max() - tgt["bg"]) * sc(tgt) <= thr:      # below the threshold only because they were cut off; above it they are counted
            ev["c2"] = None
            ev["expected_saturated"]["c2"] = cut
        if ub is not None and fb is not None:
            ev["abs_ok"] = both_met(ev["c1"], ev["c2"])
            if ev["abs_ok"] is None:
                ev["expected_saturated"]["abs_ok"] = cut
    # ---------------- ratio criterion -----------------------------------------------------------
    pairs = []
    rs = "ratio" if (opt.get("ratio_stat", "ratio_of_means") == "ratio_of_means" or not tgt["masked"]) else "median_ratio"
    for k, to in tgt["others"].items():
        if to[rs] is None:                                # target denominator <= 0: pair not evaluable
            continue
        folds, lvls, nused, used, factor = [], [], 0, [], 1.0
        for r in refs:
            ro = r["others"].get(k)
            if ro is None or ro[rs] is None or ro[rs] <= 0 or ro["sat"] >= SAT_LIMIT:
                continue
            strict = (r["E_level"] == "strict" and ro["level"] == "strict" and tgt["E_level"] == "strict" and to["level"] == "strict")
            known = all(x is not None and x > 0 for x in (tgt["exp_E"], to["exp"], r["exp_E"], ro["exp"]))
            if known:                                     # counts-per-second ratio on both sides
                tr = to[rs] * to["exp"] / tgt["exp_E"]
                f = max(to["exp"], ro["exp"]) / ro["exp"] * r["exp_E"] / shorter(tgt["exp_E"], r["exp_E"])
                rr = ro[rs] * ro["exp"] / r["exp_E"] * (1 if own else f)                         # times f: the largest ratio that this reference allows
                factor = max(factor, f)
                lvl = "matched" if strict else "exposure-normalised"
            else:
                tr, rr = to[rs], ro[rs]
                lvl = "matched" if strict else "raw, settings differ"
            if matched_tier and lvl == "raw, settings differ":
                continue                                  # not comparable at tier A/B/C quality
            folds.append(tr / rr)
            lvls.append(lvl)
            used.append((r["item_id"], rr, tr, "counts per second" if known else "counts", ro["channel"]))
            nused += 1
        if not nused:
            continue
        fold = min(folds)                                 # target ratio / largest reference ratio
        if opt["bound"] == "logsd" and nused >= 3 and min(folds) > 0:
            # target ratio / exp(mean + 3 SD of ln reference ratio); with n < 3 the control maximum is kept
            fold = 1.0 / upper_bound([1.0 / f for f in folds], "logsd")
        lv = "raw, settings differ" if "raw, settings differ" in lvls else ("exposure-normalised" if "exposure-normalised" in lvls else "matched")
        pairs.append(dict(other=k, other_channel=to["channel"], n_ref=nused, fold=fold, level=lv, factor=factor,
                          ref_items=[u[0] for u in used], ref_channels=[u[4] for u in used], ref_ratio_min=min(u[1] for u in used), ref_ratio_max=max(u[1] for u in used),
                          target_ratio=used[int(np.argmin(folds))][2], ratio_units="/".join(sorted(set(u[3] for u in used))),
                          above=None if fold is None else bool(fold > 1)))
        # other channel of THIS image saturated (known issue 395): its mean is too low, so the ratio is an upper limit of the true one. Not above the
        # references: stays so. Above them: says nothing, and the pair is not evaluable, as it is for a reference with such a channel.
        if to["sat"] >= SAT_LIMIT and pairs[-1]["above"]:
            pairs[-1].update(above=None, saturated=to["sat"])
        elif cut and pairs[-1]["above"] is False:         # a lower limit that is not above the references (with both channels saturated: neither)
            pairs[-1].update(above=None, expected_saturated=cut)
    ev["pairs"] = pairs
    evalp = [p for p in pairs if p["above"] is not None]
    if evalp and opt["ratio"] != "off":
        n_above = sum(p["above"] for p in evalp)
        ev.update(ratio_n_tested=len(evalp), ratio_n_above=n_above, ratio_min_fold=min(p["fold"] for p in evalp),
                  ratio_max_fold=max(p["fold"] for p in evalp), ratio_n_ref_min=min(p["n_ref"] for p in evalp),
                  ratio_level=("raw, settings differ" if any(p["level"] == "raw, settings differ" for p in evalp) else
                               "exposure-normalised" if any(p["level"] == "exposure-normalised" for p in evalp) else "matched"),
                  c3=bool(n_above == len(evalp)) if opt["ratio"] == "all" else bool(n_above >= 1))
    if opt["ratio"] != "off" and any(p.get("expected_saturated") for p in pairs) and not (opt["ratio"] == "any" and ev["c3"]):
        ev["c3"] = None                                   # one ratio is open, and every one has to be above the references
        ev["expected_saturated"]["c3"] = cut
    return ev


def decide(ev: dict, cap: str, opt: dict = PRIMARY, n: int = None) -> tuple:
    """Flag and basis from the evidence. cap = 'above control' (matched tiers) or 'candidate'. Where the ratio to another channel cannot be told
    because that channel is saturated in the image, 'above control' is not given: a criterion that could have refused it is missing.
    n: references of the group, when `ev` was made without one of them (leave-one-out)."""
    flag, basis = _decide(ev, cap)
    if flag == "above control" and opt["ratio"] != "off" and any(p.get("saturated") for p in ev.get("pairs", [])):
        return "candidate", basis.replace("; ratio not evaluable", "") + "; ratio not evaluable against a saturated channel of this image"
    if flag == "above control" and (n or ev["n_ref"]) < MIN_REFERENCES:
        return "candidate", f"{basis}; only {n or ev['n_ref']} reference image(s), {MIN_REFERENCES} are asked for (intensity.min_references_above_control)"
    if flag == "above control" and opt["bound"] == "prediction" and ev["c1_kind"] == "max":     # the 5 % hold for the limit only
        return "candidate", f"{basis}; no prediction limit can be computed (a reference without signal above its background), so the image was compared with the control maximum"
    return flag, basis


def by_chance(n: int) -> float:
    """Probability that an image without label is brighter than the brightest of n references of the same kind (criterion c1): of n + 1 exchangeable
    images each is equally often the brightest. Needs no assumption on the distribution. With the prediction limit it is 1 - LIMIT_CONFIDENCE for every n."""
    return 1 / (n + 1)


def c1_by_chance(per_channel: list):
    """Probability that an image without label meets c1 in at least one of its expected channels: 1 - (1 - p1)(1 - p2) ... An image takes the highest flag
    of its expected channels, so two channels give it two chances (known issue 630): 5 % in one, 9.75 % in two. This is so when the channels vary
    independently of each other; when they vary together it is less, and never less than in one channel. None: c1 was tested in no channel."""
    p = [1 - LIMIT_CONFIDENCE if r["ev"]["c1_kind"] == "prediction" else by_chance(r["n_used"]) for r in per_channel if r.get("ev") and r["ev"].get("c1_bound") is not None]
    return round(1 - math.prod(1 - x for x in p), 4) if p else None


def _decide(ev: dict, cap: str) -> tuple:
    a, r, mode, open_, cut = ev["abs_ok"], ev["c3"], ev["mode"], ev.get("undecided", {}), ev.get("expected_saturated", {})
    if "c3" in cut or (r is None and "abs_ok" in cut):           # the criterion that would settle the flag needs the signal that the detector cut off (known issue 624)
        return "not assessable", (f"the expected channel of the image is saturated in {(cut.get('c3') or cut['abs_ok']) * 100:.3g} % of the pixels of the tissue mask, so its signal is a lower limit: "
                                  f"the {'ratio' if 'c3' in cut else 'signal'} that could be measured is not above the references, the true one may be")
    if "c3" in open_ or (r is None and "abs_ok" in open_):       # the criterion that would settle the flag lies between its two bounds (known issue 393)
        return "not assessable", (f"the exposure differs from that of a reference by a factor of {open_.get('c3') or open_['abs_ok']:.3g} (both channels of a ratio together), "
                                  "and the image is above the references by less than this factor: only a stronger label could be shown")
    if a is None and r is None:
        return "not assessable", "no criterion evaluable"
    top_abs = (cap == "above control" and mode == "counts")
    if r is False:
        return "not above control", "ratio within the reference range" + ("; absolute criteria met" if a else "")
    if r is True:
        if a is True and top_abs:
            return "above control", "absolute criteria (c1, c2) and ratio (c3) met"
        if a is True:
            return "candidate", f"ratio met; absolute criteria met on {'exposure-normalised signal' if mode == 'cps' else 'signal'} (unmatched settings)"
        if a is False:
            return "candidate", "evidence only from ratio (absolute criteria not met)"
        if "abs_ok" in cut:
            return "candidate", "evidence only from ratio (absolute criteria not decided: the expected channel of the image is saturated, so its signal is a lower limit)"
        return "candidate", "evidence only from ratio (no absolute threshold permitted or possible)"
    # ratio not evaluable
    if a is True:
        return ("above control", "absolute criteria met; ratio not evaluable") if top_abs else \
               ("candidate", "exposure-normalised absolute criteria met; ratio not evaluable")
    return "not above control", "absolute criteria not met; ratio not evaluable"


# ------------------------------------------------------------------------------------------------
# comparison set of one item x expected channel
# ------------------------------------------------------------------------------------------------
def pops_for(cls: str, ref_cls: str, opt: dict, like: bool) -> tuple:
    """(item population, reference population)."""
    if not like:                                           # geometry differs: ratio only, 2-D MIP image on both sides
        return "mip", "mip"                                # (a single plane is its own MIP; background = p1 of that image)
    if cls == "plane":
        return "all_voxels", "all_voxels"
    if cls in ("stack", "deconvolved"):
        p = "all_voxels" if opt["pop"] == "all_voxels" else "mip"
        return p, p
    return "mip", "mip"                                   # projection vs MIP of reference stacks


def marked_by_the_study(d: Data, iid: str):
    """The reason when table 04 says that image iid, or for a copy or derived image one that it comes from, is not assessable
    (since 1.4.1), else None."""
    from lmproc.qc.schema import marked_not_assessable
    seen = set()
    while isinstance(iid, str) and iid in d.cai.index and iid not in seen:
        why = marked_not_assessable(d.cai.loc[iid, "assessability"])
        if why or iid not in d.copies:
            return why
        seen.add(iid)
        iid = d.parent.get(iid)
    return None


def build(d: Data, x, E: int, opt: dict, loo: bool = False) -> dict:
    """Assemble target + reference observations for item row x and expected channel E, evaluate,
    decide. With loo=True also evaluates every reference against the remaining references."""
    iid, tier = x.item_id, x.tier
    cls = d.comp_class(iid)
    a = d.acq_by[iid]
    exp_all = [int(float(e)) for e in str(x.expected_channels).split(";")]
    sec = [int(float(e)) for e in str(x.secondary_channels).split(";")] if pd.notna(x.secondary_channels) else []
    if E not in a.index:                        # up to 1.4.0 a traceback (KeyError)
        raise SystemExit(f"intensity-flags: expected_channels of {iid} in 04_control_assignment.csv name channel {E}, which is not a fluorescence channel "
                         "in 03_acquisition_settings_per_channel.csv (column em_class); nothing was written")
    Erow = a.loc[E]
    other_rows = {int(c): a.loc[c] for c in a.index if c not in exp_all and c not in sec}
    assigned = list(dict.fromkeys(c for c in str(x.control_items).split(";") if c))      # one named twice is one image (since 1.4.1)
    unknown = [c for c in assigned if c not in d.cai.index]
    if unknown:                                 # up to 1.4.0 a traceback (KeyError)
        raise SystemExit(f"intensity-flags: control_items of {iid} in 04_control_assignment.csv name '{unknown[0]}', which is no item_id of that table "
                         "(ids are separated by ';'); nothing was written")
    out = dict(item_id=iid, E=E, E_name=Erow["name"], tier=tier, comp_class=cls, n_assigned=len(assigned),
               excluded=[], notes=[])
    want = {"plane": "plane", "stack": "stack", "projection": "stack", "deconvolved": "deconvolved"}[cls]
    usable = []
    for c in assigned:
        rc = d.comp_class(c)
        if (rc == "deconvolved") != (cls == "deconvolved"):
            out["excluded"].append(f"{c}: deconvolved versus raw")
            continue
        why = marked_by_the_study(d, c)
        if why:                                 # up to 1.4.0 such a reference set the threshold all the same
            out["excluded"].append(f"{c}: not assessable according to table 04 ({why.replace(';', ',')})")
            continue
        if c not in d.mask.index or not (d.mask.loc[c, "mask_fraction"] >= MASK_MIN_FRACTION):
            out["excluded"].append(f"{c}: tissue mask failed")
            continue
        usable.append((c, rc))
    if cls != "deconvolved":                    # a copy of another usable reference, or an image derived from it, is no further reference
        from lmproc.qc.schema import same_acquisition              # (since 1.4.1); deconvolved images are always derived ones and are compared with each other
        again = same_acquisition([c for c, _ in usable], d.parent, d.copies)
        out["excluded"] += [f"{c}: the same acquisition as {o}" for c, o in again.items()]
        usable = [(c, rc) for c, rc in usable if c not in again]
    like_refs = [c for c, rc in usable if rc == want]
    like = len(like_refs) > 0
    out["n_like"] = len(like_refs)
    if not like:
        like_refs = [c for c, rc in usable]
        if like_refs:
            out["notes"].append(f"no reference with like-for-like geometry ({cls} versus {'/'.join(sorted(set(rc for _, rc in usable)))}): ratio only")
    ipop, rpop = pops_for(cls, want, opt, like)
    masked = opt["mask"]
    # target
    others_t = {k: (k, "strict") for k in other_rows}
    tgt = observation(d, iid, ipop, E, "strict", others_t, masked)
    if tgt is None:
        out.update(flag="not assessable", basis="expected channel has no in-mask pixels", ev=None, refs=[])
        return out
    refs = []
    for c in like_refs:
        Ec, lvl = match_channel(d, c, Erow)
        if Ec is None:
            out["excluded"].append(f"{c}: expected channel not matched")
            continue
        oth = {k: match_channel(d, c, row) for k, row in other_rows.items()}
        ro = observation(d, c, rpop, Ec, lvl, oth, masked)
        if ro is None:
            out["excluded"].append(f"{c}: no in-mask pixels")
            continue
        if ro["sat"] >= SAT_LIMIT:
            out["excluded"].append(f"{c}: reference saturated in the expected channel ({ro['sat']*100:.2f} % of pixels)")
            continue
        refs.append(ro)
    # which absolute mode does the tier permit?
    mode = None
    if like and refs:
        if tier in MATCHED:
            if all(r["E_level"] == "strict" for r in refs):
                mode = "counts"
            else:
                out["notes"].append("tier A/B/C but expected channel not strictly matched in every reference: no absolute criterion")
        elif tier in RELAXED:
            if tgt["exp_E"] and all(r["exp_E"] for r in refs) and str(x.ch_family) not in NO_CPS_FAMILIES:
                mode = "cps"
            else:
                out["notes"].append("relaxed tier without known exposure on both sides: ratio only")
    cap = "above control" if (tier in MATCHED and like and mode == "counts") else "candidate"
    out.update(ipop=ipop, rpop=rpop, mode=mode, cap=cap, like=like, refs=[r["item_id"] for r in refs],
               ref_E={r["item_id"]: r["E"] for r in refs}, n_used=len(refs), tgt=tgt)
    if not refs:
        sat = any("saturated" in e for e in out["excluded"])
        out.update(flag="not assessable", ev=None,
                   basis="saturated reference" if sat else "no usable reference (" + "; ".join(out["excluded"])[:300] + ")")
        return out
    ev = evaluate(d, tgt, refs, mode, opt, matched_tier=(cap == "above control"))
    out["ev"] = ev
    out["flag"], out["basis"] = decide(ev, cap, opt)
    out["notes"] += [f"other channel {d.acq_by[iid].loc[p['other_channel'], 'name']} saturated in {p['saturated'] * 100:.3g} % of the pixels: the ratio to it is an upper limit and is not used"
                     for p in ev["pairs"] if p.get("saturated")]
    if out["flag"] == "not assessable" and not ev["undecided"] and not ev["expected_saturated"]:
        why_abs = ("tier D (settings differ)" if tier == "D" else "no reference with like-for-like geometry" if not like
                   else "exposure not known on both sides" if tier in RELAXED else "no absolute criterion")
        why_ratio = ("the expected channel is the only fluorescence channel of the image" if not other_rows else
                     "no other fluorescence channel is usable in both image and references (unmatched, saturated or without signal)")
        out["basis"] = f"no criterion evaluable: no absolute threshold permitted ({why_abs}) and ratio not evaluable ({why_ratio})"
    if loo:
        out["loo"] = []
        for i, r in enumerate(refs):
            rest = refs[:i] + refs[i + 1:]
            if not rest:
                out["loo"].append(dict(ref=r["item_id"], n_other=0, flag="not assessable", basis="single reference: leave-one-out impossible", ev=None))
                continue
            e2 = evaluate(d, r, rest, mode, opt, matched_tier=(cap == "above control"), n=len(refs))
            f2, b2 = decide(e2, cap, opt, n=len(refs))
            out["loo"].append(dict(ref=r["item_id"], n_other=len(rest), flag=f2, basis=b2, ev=e2))
    return out


def tier_text(t: str) -> str:
    return {"A": "A same date, negative control, settings matched", "B": "B same date, untreated/unstained, settings matched",
            "C": "C other date, settings matched", "A-": "A- same date, same channel+objective, settings differ",
            "B-": "B- same date, untreated/unstained, same channel+objective, settings differ",
            "C-": "C- other date, same channel+objective only", "D": "D settings differ: ratio only",
            "none": "none: no reference", "": ""}.get(t, t)


def bound_note(n: int, kind: str = "prediction") -> str:
    """Text of the column bound_note. kind: c1_kind of the evaluation; None when there was no absolute criterion."""
    if kind == "prediction":
        return (f"bound of c1 = {LIMIT_CONFIDENCE:.0%} prediction limit from the logarithms of n = {n} reference images: {1 - LIMIT_CONFIDENCE:.0%} of unlabelled images exceed it "
                "by chance when image means are log-normal; c2 and c3: control maximum")
    chance = f"an unlabelled image exceeds it by chance with probability 1/{n + 1}"
    if n < 3:
        return f"bound = control maximum of n = {n} reference image(s): a control maximum, not a statistical limit; {chance}"
    return f"bound = control maximum of n = {n} reference images (empirical maximum; no distributional limit claimed); {chance}"


# ------------------------------------------------------------------------------------------------
def pre_reason(d: Data, x) -> str | None:
    """Reasons that make an item not assessable before any pixel comparison."""
    s, cms = str(x.assessability), str(x.channel_map_status)
    if "not converted" in s:
        return not_converted_reason(s)
    if cms.startswith("no fluorescence channel"):
        return cms
    if "empty" in s:
        return "empty frame (Phase 1: frame mostly empty)"
    from lmproc.qc.schema import marked_not_assessable
    if marked_not_assessable(s):
        return f"not assessable according to table 04: {marked_not_assessable(s)}"
    if cms.startswith("unresolved: treatment"):
        return "treatment unresolved (treatment or fluorophore not named)"
    if cms.startswith("unresolved: channels unnamed"):
        return "channels unnamed, no usable parent: expected channel cannot be identified"
    if cms.startswith("reference"):
        return "reference image: no expected fluorophore channel (see reference_leave_one_out.csv)"
    if cms.startswith("expected channel not acquired"):
        return "expected channel not acquired"
    if pd.isna(x.expected_channels):
        return f"no expected channel ({cms})"
    if x.tier in ("", "none"):
        return "no reference (" + (str(x.control_tier) if pd.notna(x.control_tier) else "no control tier assigned") + ")"
    if pd.isna(x.control_items):
        return "no reference (no control items assigned)"
    if x.item_id not in d.met_items:
        return "no fluorescence metrics computed for this item"
    if x.item_id in d.mask.index and not (d.mask.loc[x.item_id, "mask_fraction"] >= MASK_MIN_FRACTION):
        return "tissue mask failed (< 0.1 % of the frame): empty frame"
    return None


def not_converted_reason(assessability: str) -> str:
    """Reason text of an item without OME-TIFF: the assessability text of table 04 without a leading
    'not assessable:' (for example 'not converted (output-name collision)')."""
    t = str(assessability).strip()
    if t.lower().startswith("not assessable:"):
        t = t.split(":", 1)[1].strip()
    return t if t.startswith("not converted") else "not converted"


def mask_item_ids(texts: pd.Series, ids) -> pd.Series:
    """Replace every item id inside the texts by its prefix with the trailing digits replaced by 'x'
    (for example 'AB-0012' -> 'AB-x'), so that reasons that differ only in the item named are counted together."""
    ids = sorted({str(i) for i in ids if isinstance(i, str) and i}, key=len, reverse=True)
    if not ids:
        return texts
    rx = re.compile("|".join(re.escape(i) for i in ids))
    return texts.map(lambda t: rx.sub(lambda m: re.sub(r"\d+$", "x", m.group(0)), t) if isinstance(t, str) else t)


def configure(cfg: dict) -> None:
    """Set the vocabulary and the photon-counting families from the configuration (lmproc.qc.config)."""
    global REF_CLASSES, POS_CLASS, NO_CPS_FAMILIES, MIN_REFERENCES
    REF_CLASSES = tuple(cfg["vocabulary"]["reference_classes"])
    POS_CLASS = cfg["vocabulary"]["positive_control_class"]
    NO_CPS_FAMILIES = tuple(cfg["intensity"]["families_without_exposure_normalisation"])
    MIN_REFERENCES = cfg["intensity"]["min_references_above_control"]


def flag_item(d: Data, x, opt: dict, loo: bool = False) -> dict:
    """Own evaluation of one item (no inheritance): best flag over its expected channels."""
    pr = pre_reason(d, x)
    if pr:
        return dict(flag="not assessable", reason=pr, best=None, per_channel=[])
    res = [build(d, x, int(float(e)), opt, loo=loo) for e in str(x.expected_channels).split(";")]
    # a channel that could not be judged, because it is saturated or its exposure differs, can hold a label: it goes before one that is "not above control"
    # (known issue 643). A channel that is above the references goes before both.
    open_ = lambda r: r["flag"] == "not assessable" and bool((r.get("ev") or {}).get("undecided") or (r.get("ev") or {}).get("expected_saturated"))
    best = max(res, key=lambda r: (1.5 if open_(r) else RANK[r["flag"]], (r.get("ev") or {}).get("c1_fold") or 0))
    if best["flag"] == "not assessable":
        b = best["basis"]
        if d.comp_class(x.item_id) == "deconvolved" and any("deconvolved versus raw" in e for e in best["excluded"]):
            b = "no deconvolved reference (deconvolved data are never compared with raw references)"
        if len(res) > 1 and open_(best):
            b = f"channel {best['E']}: {b}"
        return dict(flag="not assessable", reason=b, best=best, per_channel=res)
    return dict(flag=best["flag"], reason=best["basis"], best=best, per_channel=res)


def applicable(alt: str, best: dict) -> bool:
    """Is an alternative definition meaningful for this item?"""
    if best is None or best.get("ev") is None:
        return False
    if alt in ("alt_bound_log_mean3sd",):
        return best["n_used"] >= 3
    if alt == "alt_bound_control_maximum":
        return best["mode"] is not None and best["n_used"] >= LIMIT_FROM
    if alt == "alt_pixel_p99":
        return best["mode"] is not None
    if alt == "alt_without_ratio":
        return best["mode"] is not None and best["ev"].get("c3") is not None
    if alt == "alt_all_voxels":
        return best["comp_class"] in ("stack", "deconvolved") and best["like"]
    if alt == "alt_ratio_any":
        return (best["ev"].get("ratio_n_tested") or 0) > 1
    if alt == "alt_ratio_pixel_median":
        return best["ev"].get("c3") is not None
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m lmproc.qc intensity-flags", allow_abbrev=False, description=__doc__.split("\n")[1])
    ap.add_argument("--qc", required=True, help="QC folder with tables 03 and 04")
    ap.add_argument("--out", default=None, help="output folder (default <qc>/intensity)")
    ap.add_argument("--config", default=None, help="YAML configuration (lmproc.qc.config)")
    a = ap.parse_args(argv)
    from lmproc.qc.config import load_config
    configure(load_config(a.config))
    out = a.out or os.path.join(a.qc, "intensity")
    from lmproc.qc.guards import refuse_inside_repository
    from lmproc.qc.schema import ID_DTYPES, marked_not_assessable                       # item ids are text
    refuse_inside_repository({"--out" if a.out else "--qc (output <qc>/intensity)": out})
    from lmproc.qc.guards import NOT_FINISHED, metrics_not_verified, other_images
    wrong = metrics_not_verified(out)
    if wrong:                                       # the flags can be looked at; intensity-report and every later step refuse them
        print(f"intensity-flags: {'refused' if wrong == NOT_FINISHED else 'WARNING: the check of the measurements by intensity-metrics failed'}: {wrong}", file=sys.stderr)
        if wrong == NOT_FINISHED:
            return 1
    if why := other_images(a.qc, out):
        print(f"intensity-flags: {why}", file=sys.stderr)
        return 1
    d = Data(a.qc, out)
    ca = d.ca
    t0 = time.time()
    # ---------------- primary flags + leave-one-out -----------------------------------------------
    own = {x.item_id: flag_item(d, x, PRIMARY) for x in ca.itertuples()}
    alt = {k: {x.item_id: flag_item(d, x, o) for x in ca.itertuples()} for k, o in ALTS.items()}
    print(f"evaluated {len(own)} items under {1 + len(ALTS)} definitions, {time.time() - t0:.0f} s", flush=True)

    # ---------------- comparison groups, thresholds ----------------------------------------------
    groups, thr_rows, thr_ratio_rows, loo_rows = {}, [], [], []
    group_example = {}
    item_group = {}
    for x in ca.itertuples():
        for r in own[x.item_id]["per_channel"]:
            if r.get("ev") is None:
                continue
            a_ = d.acq_by[x.item_id]
            key = (r["tier"], r["comp_class"], tuple(r["refs"]), r["mode"], r["rpop"],
                   str(a_.loc[r["E"], "sig_relaxed"] if r["tier"] != "D" else a_.loc[r["E"], "em_class"]),
                   tuple(sorted(str(a_.loc[p["other_channel"], "sig_strict"]) for p in r["ev"]["pairs"])),
                   str(a_.loc[r["E"], "sig_strict"]), r["tgt"]["exp_E"] if r["mode"] == "cps" else None,   # the thresholds depend on the exposure of the image
                   tuple(sorted(r["ref_E"].items())))
            if key not in groups:
                gid = f"G{len(groups) + 1:04d}"
                groups[key] = gid
                ev = r["ev"]
                refs = r["refs"]
                # reference-only quantities (independent of the item)
                tgt = r["tgt"]
                ref_obs_means = None
                row = dict(group_id=gid, tier=r["tier"], tier_text=tier_text(r["tier"]), comparison_class=r["comp_class"],
                           like_for_like_geometry=r["like"], population_reference=r["rpop"], population_item=r["ipop"],
                           expected_channel_name=r["E_name"], expected_em_class=a_.loc[r["E"], "em_class"],
                           signal_units={"counts": "counts above background (settings matched)",
                                         "cps": "counts per second above background (exposure-normalised; settings differ)",
                                         None: "none (no absolute threshold: ratio only)"}[r["mode"]],
                           flag_cap=r["cap"], n_control_assigned=r["n_assigned"], n_control_like_geometry=r["n_like"],
                           n_control=r["n_used"], reference_items=";".join(refs),
                           reference_expected_channels=";".join(f"{k}:ch{v}" for k, v in r["ref_E"].items()),
                           c1_ctrl_max_mask_mean=ev.get("ctrl_means_max"), c1_ctrl_min_mask_mean=ev.get("ctrl_means_min"),
                           c1_limit=ev.get("c1_bound"), c1_limit_kind=LIMIT_NAMES.get(ev.get("c1_kind")),
                           c2_ctrl_pooled_p99_9=ev.get("pixel_threshold"), c2_ctrl_max_fraction_above_p99_9=ev.get("ctrl_max_frac"),
                           c2_n_pooled_reference_pixels=ev.get("n_pooled_reference_pixels"),
                           bound_note=bound_note(r["n_used"], ev.get("c1_kind")), references_excluded="; ".join(r["excluded"]),
                           example_item=x.item_id)
                # alternative thresholds of the same group (from the same item evaluated under the alternatives)
                for an in ("alt_bound_log_mean3sd", "alt_pixel_p99", "alt_all_voxels", "alt_whole_frame"):
                    ra = next((q for q in alt[an][x.item_id]["per_channel"] if q["E"] == r["E"]), None)
                    ea = (ra or {}).get("ev") or {}
                    if an == "alt_bound_log_mean3sd":
                        row["alt_c1_log_mean3sd_mask_mean"] = ea.get("c1_bound")
                        row["alt_c2_log_mean3sd_fraction"] = ea.get("c2_bound") if r["n_used"] >= 3 else None
                    elif an == "alt_pixel_p99":
                        row["alt_c2_ctrl_pooled_p99"] = ea.get("pixel_threshold")
                        row["alt_c2_ctrl_max_fraction_above_p99"] = ea.get("ctrl_max_frac")
                    elif an == "alt_all_voxels":
                        ok = r["comp_class"] in ("stack", "deconvolved") and r["like"]
                        row["alt_all_voxels_c1_ctrl_max_mask_mean"] = ea.get("ctrl_means_max") if ok else None
                        row["alt_all_voxels_c2_ctrl_pooled_p99_9"] = ea.get("pixel_threshold") if ok else None
                    else:
                        row["alt_whole_frame_c1_ctrl_max_mean"] = ea.get("ctrl_means_max")
                        row["alt_whole_frame_c2_ctrl_pooled_p99_9"] = ea.get("pixel_threshold")
                # reference ratio range per other channel (values and units exactly as used in criterion c3)
                rr = []
                for p in ev["pairs"]:
                    k = p["other"]
                    thr_ratio_rows.append(dict(group_id=gid, tier=r["tier"], expected_channel_name=r["E_name"],
                                               other_channel_name=a_.loc[k, "name"], other_em_class=a_.loc[k, "em_class"],
                                               n_control=p["n_ref"], comparison_level=p["level"], ratio_units=p["ratio_units"],
                                               ctrl_ratio_min=p["ref_ratio_min"], ctrl_ratio_max=p["ref_ratio_max"],
                                               reference_items=";".join(p["ref_items"]), example_item=x.item_id))
                    rr.append(f"{a_.loc[k, 'name']}: ctrl max {p['ref_ratio_max']:.4g} [{p['ratio_units']}] (n={p['n_ref']}, {p['level']})")
                row["c3_ctrl_ratio_max_by_other_channel"] = " | ".join(rr)
                row["c3_n_other_channels"] = len(ev["pairs"])
                thr_rows.append(row)
                rl = build(d, x, r["E"], PRIMARY, loo=True)   # leave-one-out, once per comparison group
                group_example[gid] = (x, r["E"], r["cap"])
                for l in rl.get("loo", []):
                    e2 = l["ev"] or {}
                    loo_rows.append(dict(group_id=gid, tier=r["tier"], comparison_class=r["comp_class"], expected_channel_name=r["E_name"],
                                         reference_item=l["ref"], reference_class=d.cai.loc[l["ref"], "reference_class"],
                                         n_other_references=l["n_other"], flag_cap=r["cap"], loo_flag=l["flag"], loo_basis=l["basis"],
                                         c1_mean_above=e2.get("c1"), c1_fold=e2.get("c1_fold"), c2_pixel_fraction_above=e2.get("c2"),
                                         frac_above=e2.get("frac_above"), ctrl_max_frac=e2.get("ctrl_max_frac"),
                                         c3_ratio_above=e2.get("c3"), ratio_n_tested=e2.get("ratio_n_tested"),
                                         ratio_n_above=e2.get("ratio_n_above"), ratio_min_fold=e2.get("ratio_min_fold")))
            item_group[(x.item_id, r["E"])] = groups[key]
    if not thr_rows:                                # up to 1.4.0 a traceback (KeyError: 'group_id')
        why = next((f" (for example {i}: {o['reason']})" for i, o in own.items() if not str(o["reason"]).startswith("reference image")), "")
        print("intensity-flags: no image could be compared with a reference image, and nothing was written (tables of an earlier run stay as they are): "
              f"name the references in control_items of 04_control_assignment.csv, and check that they can be used{why}", file=sys.stderr)
        return 1
    thr = pd.DataFrame(thr_rows)
    grp_n_items = pd.Series(list(item_group.values())).value_counts()
    thr["n_items_in_group"] = thr["group_id"].map(grp_n_items)
    thr.to_csv(os.path.join(out, "thresholds.csv"), index=False)
    pd.DataFrame(thr_ratio_rows, columns=None if thr_ratio_rows else THR_RATIO_COLUMNS).to_csv(os.path.join(out, "thresholds_ratio.csv"), index=False)
    loo = pd.DataFrame(loo_rows)
    loo.to_csv(os.path.join(out, "reference_leave_one_out.csv"), index=False)
    ev_loo = loo[loo["n_other_references"] > 0]
    lsum = []
    for name, sub in [("all groups", ev_loo)] + [(f"tier {t}", s) for t, s in ev_loo.groupby("tier")] + \
                     [("absolute thresholds permitted (cap above control)", ev_loo[ev_loo["flag_cap"] == "above control"]),
                      ("cap candidate", ev_loo[ev_loo["flag_cap"] == "candidate"]),
                      ("n_other_references >= 2", ev_loo[ev_loo["n_other_references"] >= 2])]:
        n = len(sub)
        nev = int((sub["loo_flag"] != "not assessable").sum())
        lsum.append(dict(subset=name, n_tests=n, n_tests_evaluable=nev, n_reference_images=sub["reference_item"].nunique(),
                         n_above_control=int((sub["loo_flag"] == "above control").sum()),
                         n_candidate=int((sub["loo_flag"] == "candidate").sum()),
                         n_not_above=int((sub["loo_flag"] == "not above control").sum()),
                         n_not_evaluable=n - nev,
                         rate_above_control=((sub["loo_flag"] == "above control").sum() / nev) if nev else None,
                         rate_candidate=((sub["loo_flag"] == "candidate").sum() / nev) if nev else None,
                         rate_c1=sub["c1_mean_above"].astype(float).mean(), rate_c2=sub["c2_pixel_fraction_above"].astype(float).mean(),
                         rate_c3=sub["c3_ratio_above"].astype(float).mean()))
    pd.DataFrame(lsum).to_csv(os.path.join(out, "reference_leave_one_out_summary.csv"), index=False)

    # ---------------- item table with inheritance -------------------------------------------------
    def resolved(src: dict, iid: str):
        """Flag of item iid after inheritance from parent_item (when the parent is in the catalogue)."""
        x = d.cai.loc[iid]
        if "not converted" in str(x["assessability"]) or marked_not_assessable(x["assessability"]):
            return src[iid]["flag"], None
        root, seen = iid, {iid}
        while True:                                       # follow the parent chain to the raw acquisition
            p = d.cai.loc[root, "parent_item"]
            if not (isinstance(p, str) and p in src) or p in seen:
                break
            root = p
            seen.add(p)
        return (src[root]["flag"], root) if root != iid else (src[iid]["flag"], None)

    rows, sens = [], []
    for x in ca.itertuples():
        iid = x.item_id
        o = own[iid]
        flag, parent = resolved(own, iid)
        src = own[parent] if parent else o
        b = src["best"]
        ev = (b or {}).get("ev") or {}
        role = ("positive control" if x.reference_class == POS_CLASS else "reference" if x.reference_class in REF_CLASSES
                else "treated")
        alt_flags, changed_req, changed_ext, n_app, n_app_req = {}, [], [], 0, 0
        src_id = parent or iid
        for an in ALTS:
            app = applicable(an, src["best"])
            af = resolved(alt[an], iid)[0] if app else None
            if app and af == "not assessable" and flag != "not assessable":
                app = False                               # alternative not evaluable for this item: no statement
            alt_flags[an] = af if app else "not applicable"
            ch = bool(app and af != flag)
            n_app += int(app)
            n_app_req += int(app and an in REQUIRED_ALTS)
            if ch:
                (changed_req if an in REQUIRED_ALTS else changed_ext).append(f"{an} -> {af}")
            sens.append(dict(item_id=iid, alternative=an, required_family=an in REQUIRED_ALTS, applicable=app,
                             flag_primary=flag, flag_alternative=af if app else None, changed=ch,
                             evaluated_on=src_id, inherited=bool(parent)))
        if flag == "not assessable":
            stab = stab_ext = "not applicable (not assessable)"
        else:
            stab = "borderline" if changed_req else ("stable" if n_app_req else "not tested (no required alternative applicable)")
            stab_ext = "borderline" if (changed_req or changed_ext) else ("stable" if n_app else "not tested (no alternative applicable)")
        reason = src["reason"]
        if parent:
            reason = f"inherited from parent {parent}: {reason}"
        sat_note = ""
        tgt = (b or {}).get("tgt")
        if tgt and tgt["sat"] > 0:
            sat_note = f"expected channel saturated in {tgt['sat']*100:.3g} % of {'mask' if tgt['masked'] else 'frame'} pixels (signal is a lower bound)"
        mrow = d.mask.loc[iid] if iid in d.mask.index else None
        rows.append(dict(
            item_id=iid, acq_date=x.acq_date, session_folder=x.session_folder, image_name=x.image_name, organism=x.organism,
            treatment=x.treatment, reference_class=x.reference_class, item_role=role, series_class=x.series_class,
            unit_role=x.unit_role, independent_observation=str(x.unit_role).startswith("independent observation"),
            flag=flag, stability=stab, stability_extended=stab_ext, reason=reason,
            inherited_from=parent, own_flag=o["flag"] if parent else None,
            tier=(b or {}).get("tier", x.tier), tier_text=tier_text((b or {}).get("tier", x.tier)),
            flag_cap=(b or {}).get("cap"), comparison_class=(b or {}).get("comp_class"),
            like_for_like_geometry=(b or {}).get("like"), group_id=item_group.get((src_id, (b or {}).get("E"))),
            n_control_assigned=int(x.n_control) if pd.notna(x.n_control) else 0, n_control=(b or {}).get("n_used"),
            control_items_used=";".join((b or {}).get("refs", [])), references_excluded="; ".join((b or {}).get("excluded", [])),
            bound_note=bound_note(b["n_used"], ev.get("c1_kind")) if b and b.get("ev") else None,
            expected_channel=(b or {}).get("E"), expected_channel_name=(b or {}).get("E_name"), expected_colour=x.expected_colour,
            n_expected_channels=len(src["per_channel"]),
            per_expected_channel_flags="; ".join(f"ch{r['E']} {r['E_name']}: {r['flag']}" for r in src["per_channel"]),
            population_item=(b or {}).get("ipop"), population_reference=(b or {}).get("rpop"),
            signal_units={"counts": "counts", "cps": "counts per second (exposure-normalised)", None: None}[(b or {}).get("mode")],
            c1_probability_by_chance=c1_by_chance(src["per_channel"]) if b and ev.get("c1") is not None else None,
            item_mask_bgsub_mean=ev.get("signal"), ctrl_max_mask_bgsub_mean=ev.get("ctrl_means_max"), c1_fold_over_ctrl_max=ev.get("c1_fold"),
            c1_limit=ev.get("c1_bound"), c1_limit_kind=LIMIT_NAMES.get(ev.get("c1_kind")), c1_fold_over_limit=ev.get("c1_fold_limit"),
            c1_mean_above_ctrl=ev.get("c1"),
            ctrl_pooled_p99_9=ev.get("pixel_threshold"), item_fraction_above_p99_9=ev.get("frac_above"),
            ctrl_max_fraction_above_p99_9=ev.get("ctrl_max_frac"), c2_pixel_fraction_above_ctrl=ev.get("c2"),
            absolute_criteria_met=ev.get("abs_ok"),
            ratio_n_other_channels_tested=ev.get("ratio_n_tested"), ratio_n_above_ctrl=ev.get("ratio_n_above"),
            ratio_min_fold_over_ctrl_max=ev.get("ratio_min_fold"), ratio_max_fold_over_ctrl_max=ev.get("ratio_max_fold"),
            ratio_comparison_level=ev.get("ratio_level"), ratio_n_control_min=ev.get("ratio_n_ref_min"),
            ratio_detail=" | ".join(f"{d.acq_by[src_id].loc[p['other_channel'], 'name']}: fold {p['fold']:.3g} (n={p['n_ref']}, {p['level']})"
                                    for p in ev.get("pairs", []) if p["fold"] is not None),
            c3_ratio_above_ctrl=ev.get("c3"),
            # {channel of the image: {reference: its channel}} of the expected channel and of each ratio: consolidate compares their laser lines
            channels_compared=json.dumps({str(b["E"]): b["ref_E"], **{str(p["other_channel"]): dict(zip(p["ref_items"], p["ref_channels"])) for p in ev["pairs"]}})
                              if b and ev else None,
            notes="; ".join([n for n in ((b or {}).get("notes", []) + [sat_note]) if n]),
            mask_fraction=None if mrow is None else mrow.get("mask_fraction"),
            mask_flag=None if mrow is None else mrow.get("mask_flag"), phase1_assessability=x.assessability,
            **alt_flags, n_alternatives_applicable=n_app, n_required_alternatives_applicable=n_app_req,
            alternatives_changing_flag="; ".join(changed_req + changed_ext),
            credit=AUTHOR))
    fl = pd.DataFrame(rows)
    if len(ev_loo):                                       # leave-one-out result of each reference image (all its groups)
        g = ev_loo.groupby("reference_item")["loo_flag"]
        fl["loo_n_tests"] = fl["item_id"].map(g.size())
        fl["loo_n_above_control"] = fl["item_id"].map(g.apply(lambda v: int((v == "above control").sum())))
        fl["loo_n_candidate"] = fl["item_id"].map(g.apply(lambda v: int((v == "candidate").sum())))
    assert len(fl) == len(ca) == fl["item_id"].nunique()
    fl.to_csv(os.path.join(out, "intensity_flags.csv"), index=False)
    from lmproc.qc.guards import write_inputs_of_flags
    write_inputs_of_flags(a.qc, "intensity-flags", out)                  # so that a later step sees that table 03 or 04 was changed (known issue 477)
    sens = pd.DataFrame(sens)
    sens.to_csv(os.path.join(out, "sensitivity.csv"), index=False)
    ss = []
    for an, sub in sens.groupby("alternative", sort=False):
        ap_ = sub[sub["applicable"]]
        tr = (ap_.loc[ap_["changed"], "flag_primary"] + " -> " + ap_.loc[ap_["changed"], "flag_alternative"]).value_counts().to_dict()
        ss.append(dict(alternative=an, required_family=an in REQUIRED_ALTS, n_items_applicable=len(ap_), n_items_changed=int(ap_["changed"].sum()),
                       n_independent_applicable=int((~ap_["inherited"]).sum()), n_independent_changed=int((ap_["changed"] & ~ap_["inherited"]).sum()),
                       transitions=json.dumps(tr)))
    pd.DataFrame(ss).to_csv(os.path.join(out, "sensitivity_summary.csv"), index=False)

    # ---------------- operating characteristics of every definition -------------------------------
    # leave-one-out of the reference images (no false-positive rate, known issue 392); sensitivity side: positive controls
    oc = []
    for name, o in [("primary", PRIMARY)] + list(ALTS.items()):
        tests = []
        for gid, (x, E, cap) in group_example.items():
            for l in build(d, x, E, o, loo=True).get("loo", []):
                if l["n_other"] > 0:
                    tests.append((cap, l["n_other"], l["flag"]))
        t = pd.DataFrame(tests, columns=["cap", "n_other", "flag"])
        srcf = own if name == "primary" else alt[name]
        res = {i: resolved(srcf, i)[0] for i in ca["item_id"]}
        posi = ca.loc[ca["reference_class"] == POS_CLASS, "item_id"]
        trt = ca.loc[ca["reference_class"].isna(), "item_id"]
        oc.append(dict(definition=name, required_family=name in REQUIRED_ALTS or name == "primary",
                       loo_n_tests=len(t), loo_n_above_control=int((t["flag"] == "above control").sum()),
                       loo_n_candidate=int((t["flag"] == "candidate").sum()),
                       loo_n_not_evaluable=int((t["flag"] == "not assessable").sum()),
                       loo_abs_tier_n_tests=int((t["cap"] == "above control").sum()),
                       loo_abs_tier_n_above_control=int(((t["cap"] == "above control") & (t["flag"] == "above control")).sum()),
                       loo_abs_tier_n_candidate=int(((t["cap"] == "above control") & (t["flag"] == "candidate")).sum()),
                       loo_abs_tier_ge2_n_tests=int(((t["cap"] == "above control") & (t["n_other"] >= 2)).sum()),
                       loo_abs_tier_ge2_n_above_control=int(((t["cap"] == "above control") & (t["n_other"] >= 2) & (t["flag"] == "above control")).sum()),
                       positive_controls_n=len(posi),
                       positive_controls_above_control=sum(res[i] == "above control" for i in posi),
                       positive_controls_candidate=sum(res[i] == "candidate" for i in posi),
                       treated_items_n=len(trt), treated_above_control=sum(res[i] == "above control" for i in trt),
                       treated_candidate=sum(res[i] == "candidate" for i in trt),
                       treated_not_above_control=sum(res[i] == "not above control" for i in trt),
                       treated_not_assessable=sum(res[i] == "not assessable" for i in trt)))
    pd.DataFrame(oc).to_csv(os.path.join(out, "operating_characteristics_by_definition.csv"), index=False)

    # ---------------- counts, READ BACK from the written file ------------------------------------
    rb = pd.read_csv(os.path.join(out, "intensity_flags.csv"), dtype=ID_DTYPES)
    pos = rb[rb["item_role"] == "positive control"]
    counts = dict(author=AUTHOR, n_rows=int(len(rb)),   # no creation time (since 1.2.0): it is in the run manifest
                  flag_counts=rb["flag"].value_counts().to_dict(),
                  flag_counts_independent_observations=rb[rb["independent_observation"]]["flag"].value_counts().to_dict(),
                  flag_by_treatment={t: s["flag"].value_counts().to_dict() for t, s in rb.groupby("treatment")},
                  flag_by_tier={str(t): s["flag"].value_counts().to_dict() for t, s in rb.fillna({"tier": "(none)"}).groupby("tier")},
                  not_assessable_reasons=mask_item_ids(rb[rb["flag"] == "not assessable"]["reason"], ca["item_id"]).str.slice(0, 90).value_counts().to_dict(),
                  stability=rb["stability"].value_counts().to_dict(), stability_extended=rb["stability_extended"].value_counts().to_dict(),
                  stability_by_flag={f: s["stability"].value_counts().to_dict() for f, s in rb.groupby("flag")},
                  positive_controls=dict(n=int(len(pos)), flags=pos["flag"].value_counts().to_dict(),
                                         by_tier={str(t): s["flag"].value_counts().to_dict() for t, s in pos.groupby("tier")}),
                  n_inherited=int(rb["inherited_from"].notna().sum()), n_groups=int(len(thr)),
                  n_groups_n_control_lt3=int((thr["n_control"] < 3).sum()),
                  leave_one_out=pd.read_csv(os.path.join(out, "reference_leave_one_out_summary.csv"), dtype=ID_DTYPES).to_dict("records"))
    with open(os.path.join(out, "flag_counts.json"), "w", encoding="utf8") as fh:
        json.dump(counts, fh, indent=1, default=str)
    print(json.dumps({k: counts[k] for k in ("n_rows", "flag_counts", "stability", "positive_controls", "n_groups")}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
