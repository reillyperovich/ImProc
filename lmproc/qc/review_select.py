# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.qc.review_select -- draw the coded image sets for the blinded visual review, rounds 1 and 2 (step review-select).

Purpose
    An independent check of the intensity rule on the images themselves. Each selected image receives a random
    code; codes are assigned after shuffling, so a code says nothing about the image.
    Round 1 (seed review.seed_round1): every independent acquisition flagged 'above control' or 'candidate', every
      'borderline' image, every positive control, every treated FLIM acquisition, one random stable
      'not above control' treated image per (session, treatment) capped at review.round1_max_not_above, and
      review.round1_n_references random usable reference images (blinded negatives).
    Round 2 (seed review.seed_round2): every remaining treated independent acquisition with a resolved channel map
      (frames that are mostly empty excluded), review.round2_n_references further random reference images, and
      blind repeats of round 1 (review.round2_n_repeats_per_score scored S and as many scored A).
      Round 2 needs the round-1 scores (<qc>/visual_review/visual_scores_blind.csv) and the round-1 key
      (<qc>/visual_review/review_key_UNBLINDED.csv). Where fewer images have a score than are to be repeated, all of them
      are repeated and the step says how many there were (since 1.4.1). Only treated images are repeated. References that round 1
      had are not taken again, so a study with few of them has none in round 2: a WARNING says so (known issue 481).
    Channel shown: the channel that the intensity flag of the image rests on (its expected channel). A reference image is
    shown in the channel in which the intensity flags compared it, on the same control scale, so that its row looks like that
    of a treated image; one that no treated image was compared with is shown in green, else red, else its first fluorescence
    channel (since 1.4.1). Channels without fluorescence (em_class of table 03) are never shown and are not in the merge.
    With --check the output is compared with the stored key in <qc>/visual_review/ (code, item, reason, channel).
Inputs
    --flags       intensity_flags.csv to draw from (default <qc>/intensity/intensity_flags.csv)
    --assignment  control-assignment table (default <qc>/04_control_assignment.csv)
    <qc>/03_acquisition_settings_per_channel.csv, <qc>/01_sheet_catalogue_reconciliation.csv,
    thresholds.csv beside --flags (channel and control scale of the reference images)
Outputs
    <out>/review_key_UNBLINDED.csv, <out>/render_list.csv                       (--round 1)
    <out>/review_key_round2_UNBLINDED.csv, <out>/render_list_round2.csv         (--round 2)
    The UNBLINDED keys must not be opened by the scorer before the scores are saved. The render lists hold the codes and how
    each image is drawn, not the items (since 1.4.1; before, they named the item and its file); review-sheets finds the image
    of a code in the key.
Parameters
    --qc DIR, --round 1|2, --out DIR (all required); --config YAML (review seeds are required; vocabulary);
    --flags, --assignment, --check
Exit code
    0 written (and identical to the stored key with --check); 1 --check found a difference, or intensity-report
    recorded failed hard checks in the folder of --flags (qa_checks.json; nothing is drawn), or no image is left to draw;
    2 configuration error or
    --out inside the code repository. Without qa_checks.json the step runs and says so. Item ids are read as text.
How to run
    python -m lmproc.qc review-select --qc <qc folder> --round 1 --out <work folder>/review --config <yaml> [--check]
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os, re, sys, json, hashlib, argparse
import numpy as np, pandas as pd

# values of reference_class that mark reference images, and the sampling parameters: set by configure()
REF_CLASSES = ["negative control", "untreated tissue", "unstained, same session"]
P = dict(seed_round1=None, seed_round2=None, round1_max_not_above=40, round1_n_references=30, round2_n_references=20,
         round2_n_repeats_per_score=5, round2_repeat_random_state=1)


def configure(cfg: dict) -> None:
    """Reference classes and review parameters from the configuration (lmproc.qc.config)."""
    global REF_CLASSES
    REF_CLASSES = list(cfg["vocabulary"]["reference_classes"])
    P.update(cfg["review"])
REF_SCALE = {}                      # compared_references(), set by main()
CA_COLS = ["item_id", "ch_family", "control_tier", "expected_channels", "fl_classes", "tif_path", "flim", "channel_map_status", "objective", "assessability"]


def load(qc, flags, assignment):
    from lmproc.qc.schema import FL_CLASSES, ID_DTYPES           # item ids are text
    IF = pd.read_csv(flags, low_memory=False, dtype=ID_DTYPES)
    CA = pd.read_csv(assignment, low_memory=False, dtype=ID_DTYPES)
    for c in ("acq_date", "session_folder", "image_name", "organism", "treatment"):       # names, as table 04 has them now: they decide no flag (known issue 631)
        if c in IF and c in CA: IF[c] = IF.item_id.map(CA.set_index("item_id")[c])
    D = IF.merge(CA[CA_COLS], on="item_id", validate="one_to_one")
    ind = D[D.independent_observation.astype(str).str.lower().isin(["true", "1", "yes"])].copy()
    SET = pd.read_csv(os.path.join(qc, "03_acquisition_settings_per_channel.csv"), low_memory=False, dtype=ID_DTYPES)
    SET = SET[SET.em_class.isin(FL_CLASSES)]                     # a transmitted-light channel is not shown and not in the merge
    chs = {k: d.sort_values("channel")[["channel", "em_class", "name", "exposure_s"]].values.tolist() for k, d in SET.groupby("item_id")}
    um = pd.read_csv(os.path.join(qc, "01_sheet_catalogue_reconciliation.csv"), dtype=ID_DTYPES).set_index("item_id").pixel_size_um_xyz
    return D, ind, chs, um


def compared_references(thresholds) -> dict:
    """item id of a reference image -> (channel, voxel population, unit, pooled p99.9) of the first comparison of the intensity
    flags that used it, one with a control scale before one without. From thresholds.csv beside the flags; {} without that file."""
    if not os.path.exists(thresholds): return {}
    t = pd.read_csv(thresholds, low_memory=False, dtype={"reference_items": str, "reference_expected_channels": str})
    out = {}
    for scale in (True, False):
        for g in t.itertuples():
            unit = str(g.signal_units).split(" above background")[0]          # 'counts' or 'counts per second', as in intensity_flags.csv
            if (unit.startswith("counts") and pd.notna(g.c2_ctrl_pooled_p99_9)) != scale: continue
            for x in str(g.reference_expected_channels).split(";"):           # 'item id:chN'
                i, _, c = x.rpartition(":ch")
                if i: out.setdefault(i, (int(c), g.population_reference, unit if scale else np.nan, g.c2_ctrl_pooled_p99_9 if scale else np.nan))
    return out


def display_channel(r, chs):
    """The channel of the intensity flag (the expected channel; of several, the one that gave the flag and the control scale);
    without a flag the first expected channel; for references that were not compared the green channel, else red, else the
    first fluorescence channel. Numbers are read as numbers: pandas gives 1.0 for a column of single channels."""
    for v in (getattr(r, "expected_channel", None), r.expected_channels):
        if pd.notna(v) and str(v).strip(): return int(float(str(v).split(";")[0]))
    c = chs.get(r.item_id, [])
    for want in ("green", "red"):
        for ch, k, n, e in c:
            if k == want: return int(ch)
    return int(c[0][0]) if c else -1


def shown_in_another_channel(qc, IF) -> dict:
    """item id -> (channel shown, channel of the flag) of the images that the stored keys of the review (<qc>/visual_review) say were
    shown in another channel than the one that their flag rests on, or than their expected channels in the key when they have no flag (no
    usable reference): until 1.4.0 the green channel was shown for a label in another channel. Such a visual score says nothing about the label.
    Of an image that is "not assessable" because one of several expected channels could not be judged, each channel that was compared is a right one: up to
    1.4.2 the flag, and the picture, were of the other channel (known issue 701).
    A reference without a flag is left out: it is shown in the channel in which it was compared, whatever its own row of table 04 says."""
    from lmproc.qc.schema import ID_DTYPES
    flag = IF[IF.inherited_from.isna() & IF.expected_channel.notna()].set_index("item_id").expected_channel; out = {}
    unsure = IF[IF.item_id.isin(flag.index) & (IF.flag == "not assessable")] if {"flag", "per_expected_channel_flags"} <= set(IF) else IF[:0]
    compared = {i: re.findall(r"(?:^|; )ch(\d+) ", str(f)) for i, f in zip(unsure.item_id, unsure.get("per_expected_channel_flags", []))}
    for name in ("review_key_UNBLINDED.csv", "review_key_round2_UNBLINDED.csv"):
        p = os.path.join(qc, "visual_review", name)
        if not os.path.exists(p): continue
        key = pd.read_csv(p, low_memory=False, dtype=ID_DTYPES)
        if not {"item_id", "display_channel"} <= set(key): continue
        if "why" in key: key = key[~key.why.astype(str).str.startswith("blind repeat")]      # their scores are not used by consolidate
        none = pd.Series(index=key.index, dtype=object)
        for i, c, e, w in zip(key.item_id, key.display_channel, key.get("expected_channels", none), key.get("why", none)):
            own = [] if pd.isna(e) or str(w).startswith("reference") else [x for x in str(e).split(";") if x.strip()]
            want = [flag[i], *compared.get(i, ())] if i in flag.index else own
            if want and pd.notna(c) and int(float(c)) not in [int(float(w)) for w in want]: out[i] = (int(float(c)), int(float(want[0])))
    return out


def draws(qc):
    """(round, stored key, scores joined to it) of each round whose two tables are in <qc>/visual_review."""
    from lmproc.qc.schema import ID_DTYPES
    vr = os.path.join(qc, "visual_review")
    for n, k, s in ((1, "review_key_UNBLINDED.csv", "visual_review_unblinded.csv"), (2, "review_key_round2_UNBLINDED.csv", "visual_review_round2_unblinded.csv")):
        if os.path.exists(os.path.join(vr, k)) and os.path.exists(os.path.join(vr, s)):
            key, scores = (pd.read_csv(os.path.join(vr, t), low_memory=False, dtype=ID_DTYPES).dropna(how="all") for t in (k, s))
            if {"code", "item_id"} <= set(key) & set(scores): yield n, key, scores


def two_draws(key, scores) -> str:
    """"" when the scores name for each code the image that the key names; otherwise a text with the codes. The codes of every draw are V001, V002 ..., so
    a score joined to the key of another draw belongs to another image (known issue 634)."""
    of = set(zip(key.code.astype(str), key.item_id))             # pairs: key and scores can both hold two draws, when those of new images were added (known issue 654)
    bad = [str(c) for c, i in zip(scores.code, scores.item_id) if (str(c), i) not in of]
    return f"{len(bad)} of {len(scores)} codes name another image in the key than in the scores ({', '.join(bad[:8])}{', ...' if len(bad) > 8 else ''}): the two are of different draws" if bad else ""


def image_ids(qc, tif_of) -> dict:
    """{item: what identifies its image}: the SHA-256 of its planes by the conversion record; without one "measured:" and for each channel
    that intensity-metrics found its number and the beginning of the SHA-256 of its lowest, highest and mean value; "" without both. Compare two with another_image(). tif_of: {item: OME-TIFF}."""
    from lmproc.qc.averages_thumbnails import image_of
    from lmproc.qc.schema import ID_DTYPES
    p, measured = os.path.join(qc, "intensity", "per_image_channel_metrics.csv"), {}
    if os.path.exists(p):
        m = pd.read_csv(p, low_memory=False, dtype=ID_DTYPES); m = m[m.population == "mip"]
        for i, g in m.groupby("item_id"):
            rows = sorted((str(c), hashlib.sha256(json.dumps([f"{float(v):.9g}" for v in x]).encode()).hexdigest()[:16]) for c, *x in zip(g.channel, g.raw_min, g.raw_max, g.raw_mean))
            measured[i] = "measured:" + ";".join(f"{c}={sha}" for c, sha in rows)
    return {i: image_of(t) or measured.get(i, "") for i, t in tif_of.items()}


def another_image(was, now) -> bool:
    """Whether two texts of image_ids() are of two images. Only two of the same kind can be compared, and of two "measured:" the channels that both have: a channel that
    got another class in table 03 is measured, or no longer, and the image is the same (known issue 650)."""
    if not (isinstance(was, str) and isinstance(now, str) and was and now) or was.startswith("measured:") != now.startswith("measured:"): return False
    if not was.startswith("measured:"): return was != now
    a, b = (dict(p.split("=", 1) for p in t[len("measured:"):].split(";") if "=" in p) for t in (was, now))
    return any(a[c] != b[c] for c in set(a) & set(b))


def image_scored(qc, CA) -> tuple:
    """(items whose image was replaced, or converted again from another file, after it was shown to the scorer; messages). Compared is the SHA-256 that
    review-select wrote into the key with that of the image of table 04 (known issue 622)."""
    now = image_ids(qc, dict(zip(CA.item_id, CA.tif_path))); replaced, say = set(), []
    for n, key, scores in draws(qc):
        if other := two_draws(key, scores):
            say.append(f"WARNING: round {n} of the visual review: {other}. Put the key with which the scores were joined into visual_review/")
        elif "image_sha256" not in key:
            say.append(f"note: the key of round {n} does not say which images were shown (it was written by 1.4.2 or earlier), so an image that was replaced after the review is not noticed")
        else:
            shown = dict(zip(zip(key.code.astype(str), key.item_id), key.image_sha256))
            replaced |= {i for c, i in zip(scores.code.astype(str), scores.item_id) if another_image(shown.get((c, i)), now.get(i, ""))}
    return replaced, say


def middle_panel_tells(ref, grey) -> bool:
    """True when only references, or only other images, have the grey field in the middle of the row, or have a picture there: the
    scorer can then tell what these rows are."""
    return bool(ref.any() and (~ref).any() and (grey[ref].any() != grey[~ref].any() or grey[ref].all() != grey[~ref].all()))


def references_could_be_told(qc) -> str:
    """'k of n reference images and ...' when the stored key of round 1 says so (until 1.4.0 no reference had a control scale), else ""."""
    p = os.path.join(qc, "visual_review", "review_key_UNBLINDED.csv")
    if not os.path.exists(p): return ""
    key = pd.read_csv(p, low_memory=False)
    if not {"why", "signal_units", "ctrl_pooled_p99_9"} <= set(key): return ""
    ref, grey = key.why.astype(str).str.startswith("reference"), key.signal_units.isna() | key.ctrl_pooled_p99_9.isna()
    return f"{int((grey & ref).sum())} of {int(ref.sum())} reference images and {int((grey & ~ref).sum())} of {int((~ref).sum())} other images" if middle_panel_tells(ref, grey) else ""


def finish(qc, key, chs, um):
    if key.empty: raise SystemExit("no image is left to draw for this round: nothing was written")
    key["display_channel"] = key.apply(lambda r: display_channel(r, chs), axis=1)
    ref = key.reference_class.fillna("").isin(REF_CLASSES) & key.item_id.isin(REF_SCALE)      # as they were compared: compared_references()
    for n, c in enumerate(("display_channel", "population_item", "signal_units", "ctrl_pooled_p99_9")):
        key[c] = [REF_SCALE[i][n] if y else v for i, y, v in zip(key.item_id, ref, key[c])]
    key["fl_channels"] = key.item_id.map(lambda i: json.dumps([[int(c), k] for c, k, n, e in chs.get(i, [])]))
    key["um_per_px"] = key.item_id.map(um)
    key["image_sha256"] = key.item_id.map(image_ids(qc, dict(zip(key.item_id, key.tif_path))))             # consolidate sees by it that an image was replaced after the review (known issue 622)
    return key


def usable_refs(ind):
    return ind[ind.reference_class.fillna("").isin(REF_CLASSES) & (ind.assessability == "assessable") & ind.fl_classes.notna()]


def round1(qc, D, ind, chs, um):
    rng = np.random.default_rng(P["seed_round1"]); sel = {}
    def add(ids, why):
        for i in ids: sel.setdefault(i, []).append(why)
    add(ind[ind.flag == "above control"].item_id, "above control")
    add(ind[ind.flag == "candidate"].item_id, "candidate")
    add(ind[ind.stability == "borderline"].item_id, "borderline")
    add(ind[ind.item_role == "positive control"].item_id, "positive control")      # by the role of the flags: the words are the study's own (known issue 625)
    ft = ind[(ind.flim == "y") & (ind.reference_class.fillna("") == "") & ind.channel_map_status.str.startswith("resolved")]
    add(ft.item_id, "FLIM treated")
    # stratified random sample of stable 'not above control' treated images: one per (session, treatment), capped at 40
    na = ind[(ind.flag == "not above control") & (ind.stability != "borderline") & (ind.reference_class.fillna("") == "") & ~ind.item_id.isin(sel)]
    pick = [g.item_id.iloc[rng.integers(len(g))] for _, g in na.groupby(["session_folder", "treatment"])]
    add(list(rng.permutation(pick))[:P["round1_max_not_above"]], "random not-above-control")
    add(list(rng.permutation(usable_refs(ind).item_id.values))[:P["round1_n_references"]], "reference (blinded negative)")
    key = pd.DataFrame({"item_id": list(sel), "why": ["; ".join(v) for v in sel.values()]}).merge(D, on="item_id", validate="one_to_one")
    key = key.sample(frac=1, random_state=P["seed_round1"]).reset_index(drop=True); key.insert(0, "code", [f"V{i + 1:03d}" for i in range(len(key))])
    return finish(qc, key, chs, um)


def round2(qc, D, ind, chs, um, key1, scores1):
    rng = np.random.default_rng(P["seed_round2"])
    U = key1.merge(scores1, on="code", validate="one_to_one")
    U["role"] = np.select([U.item_role == "positive control", U.reference_class.fillna("") != ""], ["positive control", "reference (negative)"], default="treated")
    rem = ind[(ind.reference_class.fillna("") == "") & ind.channel_map_status.fillna("").str.startswith("resolved") & ~ind.item_id.isin(U.item_id)
              & (ind.assessability != "not assessable: frame mostly empty")]
    sel = {i: "remaining treated" for i in rem.item_id}
    refs = usable_refs(ind); refs = refs[~refs.item_id.isin(U.item_id)]
    for i in list(rng.permutation(refs.item_id.values))[:P["round2_n_references"]]: sel[i] = "reference (blinded negative)"
    if (k := min(len(refs), P["round2_n_references"])) < P["round2_n_references"]:       # said since known issue 481
        print(f"round 2: {k} reference(s) are mixed in, not {P['round2_n_references']} (review.round2_n_references): round 1 had the others")
    if not k and len(rem): print("WARNING: no reference is mixed into round 2, because round 1 had all of them. Every image of round 2 is a treated one, and a scorer who knows this is "
                                 "not blind to it: say so with the scores", file=sys.stderr)
    nr, rs = P["round2_n_repeats_per_score"], P["round2_repeat_random_state"]
    rep = []
    for score in ("S", "A"):
        u = U[(U.role == "treated") & (U.visual_score == score)]; k = min(nr, len(u)); rep.append(u.sample(k, random_state=rs))
        if k < nr: print(f"round 2: {k} blind repeat(s) of treated images scored {score}, not {nr} (review.round2_n_repeats_per_score): round 1 has no more of them (references and positive controls are not repeated)")
    rep = pd.concat(rep)
    key = pd.DataFrame({"item_id": list(sel), "why": list(sel.values())})
    key = pd.concat([key, pd.DataFrame({"item_id": rep.item_id.values, "why": "blind repeat of round 1 (" + rep.code.values + ", " + rep.visual_score.values + ")"})], ignore_index=True)
    key = key.merge(D, on="item_id", validate="many_to_one").sample(frac=1, random_state=P["seed_round2"]).reset_index(drop=True)
    key.insert(0, "code", [f"W{i + 1:03d}" for i in range(len(key))])
    return finish(qc, key, chs, um)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m lmproc.qc review-select", allow_abbrev=False, description=__doc__.split("\n")[1])
    ap.add_argument("--qc", required=True); ap.add_argument("--round", type=int, choices=(1, 2), required=True)
    ap.add_argument("--out", required=True); ap.add_argument("--flags"); ap.add_argument("--assignment")
    ap.add_argument("--check", action="store_true", help="compare code, item and reason with the stored key in <qc>/visual_review")
    ap.add_argument("--config", default=None, help="YAML configuration (review seeds are required)")
    a = ap.parse_args(argv)
    from lmproc.qc.config import load_config, require
    cfg = load_config(a.config)
    require(cfg, f"review.seed_round{a.round}")
    configure(cfg)
    flags = a.flags or os.path.join(a.qc, "intensity", "intensity_flags.csv"); assignment = a.assignment or os.path.join(a.qc, "04_control_assignment.csv")
    from lmproc.qc.guards import intensity_hard_checks, other_images, refuse_inside_repository
    from lmproc.qc.schema import ID_DTYPES                       # item ids are text
    refuse_inside_repository({"--out": a.out})
    refusal, note = intensity_hard_checks(os.path.dirname(os.path.abspath(flags)))   # folder the flags come from
    refusal = refusal or other_images(a.qc, os.path.dirname(os.path.abspath(flags)))
    if refusal:
        print(refusal, file=sys.stderr); return 1
    print(note)
    global REF_SCALE
    thresholds = os.path.join(os.path.dirname(os.path.abspath(flags)), "thresholds.csv")
    if not os.path.exists(thresholds): print("WARNING: thresholds.csv is not beside the flags: the reference images cannot be shown in the channel and on the scale in which they were compared", file=sys.stderr)
    D, ind, chs, um = load(a.qc, flags, assignment); REF_SCALE = compared_references(thresholds); os.makedirs(a.out, exist_ok=True); vr = os.path.join(a.qc, "visual_review")
    if a.round == 1:
        key = round1(a.qc, D, ind, chs, um); kname, rname, stored = "review_key_UNBLINDED.csv", "render_list.csv", "review_key_UNBLINDED.csv"
        rcols = ["code", "display_channel", "fl_channels", "um_per_px", "population_item", "signal_units", "ctrl_pooled_p99_9"]
    else:
        k1 = pd.read_csv(os.path.join(vr, "review_key_UNBLINDED.csv"), low_memory=False, dtype=ID_DTYPES); s1 = pd.read_csv(os.path.join(vr, "visual_scores_blind.csv"))
        for n, key, scores in draws(a.qc):
            if n == 1 and (other := two_draws(key, scores)):     # scores by code would go to other images (known issue 634)
                print(f"review-select: refused: {other}. Put the key with which the scores of round 1 were joined into {vr}", file=sys.stderr); return 1
        key = round2(a.qc, D, ind, chs, um, k1, s1); kname, rname, stored = "review_key_round2_UNBLINDED.csv", "render_list_round2.csv", "review_key_round2_UNBLINDED.csv"
        rcols = ["code", "display_channel", "fl_channels", "um_per_px"]
    key.to_csv(os.path.join(a.out, kname), index=False); key[rcols].to_csv(os.path.join(a.out, rname), index=False)
    print(f"round {a.round}: {len(key)} coded images -> {os.path.join(a.out, kname)}")
    if a.round == 1:                                   # a grey middle panel on one side only tells the scorer what the row is
        ref = key.reference_class.fillna("").isin(REF_CLASSES); grey = key.signal_units.isna() | key.ctrl_pooled_p99_9.isna()
        if grey.any():
            print(f"no control scale (grey middle panel): {int((grey & ref).sum())} of {int(ref.sum())} reference images, {int((grey & ~ref).sum())} of {int((~ref).sum())} other images")
            if middle_panel_tells(ref, grey):
                print("WARNING: only reference images, or only other images, have the grey panel or have a picture in its place, so a scorer can tell what "
                      "these rows are: say so with the scores", file=sys.stderr)
    if a.check:
        ref = pd.read_csv(os.path.join(vr, stored), low_memory=False, dtype=ID_DTYPES)
        same = len(ref) == len(key) and all((ref[c].astype(str).values == key[c].astype(str).values).all() for c in ("code", "item_id", "why", "display_channel"))
        print("identical to the stored key (code, item, reason, displayed channel):", same)
        return 0 if same else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
