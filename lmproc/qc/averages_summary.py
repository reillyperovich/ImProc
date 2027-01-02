# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.qc.averages_summary -- cross-date summary report and workflow model of the QC flags (step avg-summary).

Inputs
    <qc>/treatment_flags.csv                      one row per catalogue item (consolidate)
    <qc>/averages/avg_build_log.csv + the per-group *_analysis_AVG.csv files under --root (avg-build)
    <qc>/intensity/reference_leave_one_out_summary.csv,
    <qc>/duplicates/duplicate_sets_raw.csv, pixel_hashes.csv (dup-hash) and duplicate_sets.csv (the decisions; not needed without a set),
    reference_lifetimes.csv (--references; default <qc>/references/reference_lifetimes.csv if present, else the table
    shipped in lmproc/qc/references/), <qc>/averages/_thumbs/<item>.npz
Outputs
    <qc>/treatment_flag_summary.pdf               report (A4), every number computed here from the tables above
    <qc>/treatment_flag_summary_by_treatment.csv  counts per organism x treatment
    <qc>/treatment_flag_summary_by_group.csv      counts, tiers, excitation match per group
    <qc>/treatment_flag_summary_ratios.csv        ratio of the group median to the reference median per group and class
    <qc>/treatment_flag_workflow_model.png        the workflow-model page as an image
Parameters
    --qc DIR, --root DIR and --config YAML (averages.seed is required: jitter of page 7; summary.* notes and open items;
    averages.organism_names, summary.organism_short_names for labels), --references CSV
How to run (after avg-build)
    python -m lmproc.qc avg-summary --qc <qc folder> --root <processed root> --config <yaml>
Exit code
    0 written; 1 written, but avg_build_log.csv holds a group with status ERROR (named on page 1, at the top of the
    index page and on stderr). Groups skipped by avg-build (no assessable independent image) are named the same way
    and do not change the exit code.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os, re, sys, textwrap as tw
import numpy as np, pandas as pd
import matplotlib; matplotlib.use("Agg")
import matplotlib.ticker
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.patches import FancyBboxPatch

import argparse
from improc import provenance as _prov   # disclosed provenance record in metadata (docs/PROVENANCE.md)
from lmproc.qc import averages_build as B          # page helpers, colours, fixed style
from lmproc.qc.consolidate import NONE_SHARES
save, newpage, thumb, EV, EVC, MERGE, CREDIT = B.save, B.newpage, B.thumb, B.EV, B.EVC, B.MERGE, B.CREDIT
ISSUES = B.LAYOUT_ISSUES
b = lambda x: str(x).lower() in ("true", "1", "yes")
SHORT = {EV[0]: "intensity + visual", EV[1]: "visual only", EV[2]: "intensity only", "no evidence of signal above autofluorescence": "no evidence", "not assessable": "not assessable"}
COL = {"intensity + visual": EVC[EV[0]], "visual only": EVC[EV[1]], "intensity only": EVC[EV[2]], "no evidence": "#BDBDBD", "not assessable": "#FFFFFF"}
ORDER = list(COL)
TITLE = "cross-date summary"
QC = ROOT = AVG = REFS = None                        # set by main()
CFG = None
ORGN, OSHORT = {}, {}                                # organism code -> name / short label (configuration)
PACKAGED_REFERENCES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "references", "reference_lifetimes.csv")

def para(fig, x, y, text, width=112, fs=8, gap=0.008, **kw):
    """Wrapped paragraph; returns the y position below it (explicit wrapping keeps following text clear)."""
    lines = []
    for part in str(text).split("\n"): lines += tw.wrap(part, width, subsequent_indent=kw.pop("indent", "")) or [""]
    fig.text(x, y, "\n".join(lines), fontsize=fs, va="top", linespacing=1.25, **kw)
    return y - len(lines) * fs * 1.2 * 1.25 / 72 / 11.69 - gap      # line height = font size x 1.2 (ascent + descent) x line spacing

def copies_sentence(qc, tf, dup) -> tuple:
    """(the sentence on identical images, how many images are not counted as copies). The sets are those that dup-hash has found; a set is
    not decided when more than one of its images is counted and duplicate_sets.csv does not name all of them."""
    from lmproc.qc.schema import ID_DTYPES
    counted, known = set(tf.item_id[tf.independent_observation.map(b)]), set(tf.item_id)
    named = dup[dup.action.notna()]; act = dict(zip(named.item_id, named.action.astype(str))); copy = [i for i, a in act.items() if a.startswith("duplicate") and i in known]
    left_out, still = [i for i in copy if i not in counted], [i for i in copy if i in counted]
    raw, hashes = (os.path.join(qc, "duplicates", n) for n in ("duplicate_sets_raw.csv", "pixel_hashes.csv"))
    if os.path.exists(raw):
        sets = pd.read_csv(raw, dtype=ID_DTYPES).groupby("dup_set").item_id.agg(list)
        n = int((pd.read_csv(hashes, dtype=ID_DTYPES).status == "ok").sum()) if os.path.exists(hashes) else 0
        t = f"the pixel hashes of {n or 'the'} images show {len(sets) or 'no'} set{'' if len(sets) == 1 else 's'} of identical images"
        separate = [(any(i not in act for i in s), [i for i in s if i in counted and i not in copy]) for s in sets]
        open_ = [s for unnamed, s in separate if unnamed and len(s) > 1]; ids = [i for s in open_ for i in s]
        if open_: t += (f"; {len(open_)} of them not decided in duplicate_sets.csv, so these images are counted as separate observations: "
                        + ", ".join(ids[:12]) + (f" and {len(ids) - 12} more" if len(ids) > 12 else ""))
    else:
        t = "dup-hash was not run (duplicates/duplicate_sets_raw.csv is missing), so identical images that nobody has named are counted as separate observations"
        if len(dup): t += f"; duplicate_sets.csv decides {dup.dup_set.nunique()} set(s)"
    if left_out:
        t += f". {len(left_out)} image(s) are treated as copies and are not counted ({', '.join(left_out)})"
        rel = sum("relabelled" in act[i] for i in left_out)
        if rel: t += f"; {rel} of them carried a label different from the kept copy and took its label"
    # rows that table 04 itself marks as copies, without a decision in duplicate_sets.csv: up to 1.4.2 "0 copies, not counted" (known issue 483)
    marked = [i for i in tf.item_id[tf.unit_role.astype(str).str.startswith("duplicate")] if i not in counted and i not in left_out] if "unit_role" in tf else []
    if marked: t += f". {len(marked)} image(s) are marked as copies in table 04 and are not counted ({', '.join(marked[:12])}{f' and {len(marked) - 12} more' if len(marked) > 12 else ''})"
    if still: t += f". {len(still)} image(s) are decided to be copies, but are still counted ({', '.join(still)}): run dup-apply and the steps after it again"
    return f"Data integrity: {t}.", len(left_out) + len(marked)

def median_fold(t) -> str:
    """'the image mean is a median ... times the reference maximum' for the images of `t` that have such a value; an image of tier D has none."""
    v = t.c1_fold_over_ctrl_max.dropna()
    if not len(v): return "none of them could be compared with its references in absolute values (they rest on the channel ratio)"
    return f"the image mean is a median {v.median():.2f} times the reference maximum" + (f" for the {len(v)} that could be compared in absolute values" if len(v) < len(t) else "")

def flim_counts(fl, c, unused=None) -> dict:
    """unused: whether each is a reference that is in no baseline (flim_flag_reason). Number of acquisitions per kind of lifetime flag; together they are all of them. c: the section flim of the configuration."""
    ref_ = fl.str.startswith("reference image"); out_ = ref_ & (False if unused is None else unused)
    sub_, away = fl == c["class_substitute"], fl == c["class_substitute_away"]
    out = {"Untreated baselines": ref_ & ~out_, "consistent with the fluorophore": fl.str.startswith("lifetime consistent"),
           "consistent with a substitute reference range": sub_, "not distinguishable from autofluorescence": fl.str.startswith("not distinguishable"),
           "shifted, not toward the reference": away | fl.str.startswith("lifetime shifted"), "pending": fl.str.startswith("pending"),
           "not assessable": fl.str.startswith("not assessable")}
    if out_.any(): out["references in no baseline"] = out_
    return {k: int(v.sum()) for k, v in out.items()}

def build_report():
    B.style()
    if B.D is None: B.D = B.Data()                     # the channel of the flag, the FLIM fits
    from lmproc.qc.lifetime import NOT_IN_BASELINE
    from lmproc.qc.schema import ID_DTYPES, with_groups          # item ids are text
    tf = pd.read_csv(os.path.join(QC, "treatment_flags.csv"), low_memory=False, dtype=ID_DTYPES)
    for c_ in tf.columns:                              # text columns that are empty throughout (e.g. no FLIM) load as float
        if tf[c_].isna().all():
            tf[c_] = tf[c_].astype(object)
    io = with_groups(tf[tf.independent_observation.map(b)])        # an image without a date, organism ... is counted too (since 1.4.1)
    tr = io[io.item_role == "treated"].copy(); pc = io[io.item_role == "positive control"]; rf = io[io.item_role == "reference"]
    tr["ev"] = tr.evidence_summary_posthoc.map(SHORT)
    L_all = pd.read_csv(os.path.join(AVG, "avg_build_log.csv")); L = L_all[L_all.status == "ok"]
    # groups avg-build did not build are named in the report (page 1 and the index) and on the console; an ERROR
    # row makes this step return 1 (main), so an incomplete set of documents is never summarised without a word
    if "sampling_date" not in L:                       # a log of 1.4.0 or earlier: one document per session folder, family and treatment
        k_ = tf[["session_folder", "acq_date", "organism"]].drop_duplicates("session_folder").set_index("session_folder")
        L = L.assign(sampling_date=L.session.map(k_.acq_date), group_organism=L.session.map(k_.organism))
    not_built = L_all[L_all.status != "ok"]
    n_err = int(not_built.status.astype(str).str.startswith("ERROR").sum()); n_skip = len(not_built) - n_err
    from lmproc.qc.duplicates import decisions
    dup, missing = decisions(QC)
    if missing: print(f"avg-summary: WARNING: {missing}. The report says that such images are counted as separate observations", file=sys.stderr)
    copies_text, n_copies = copies_sentence(QC, tf, dup)
    loo = pd.read_csv(os.path.join(QC, "intensity", "reference_leave_one_out_summary.csv"), dtype=ID_DTYPES)
    rl = pd.read_csv(REFS, comment="#")
    n_ev = tr.ev.value_counts().reindex(ORDER, fill_value=0)
    # ---------- tables ----------
    bt = tr.pivot_table(index=["organism", "treatment"], columns="ev", values="item_id", aggfunc="count", fill_value=0).reindex(columns=ORDER, fill_value=0)
    bt["n_images"] = bt.sum(axis=1); seen = (tr.visual_score == "S") & (tr.ev != "not assessable"); bt["n_visual_S"] = tr[seen].groupby(["organism", "treatment"]).size().reindex(bt.index, fill_value=0)
    bt["n_sessions"] = tr.groupby(["organism", "treatment"]).session_folder.nunique()
    bt.reset_index().assign(credit=CREDIT).to_csv(os.path.join(QC, "treatment_flag_summary_by_treatment.csv"), index=False)
    key = ["acq_date", "session_folder", "organism", "ch_family", "treatment"]
    bg = tr.pivot_table(index=key, columns="ev", values="item_id", aggfunc="count", fill_value=0).reindex(columns=ORDER, fill_value=0)
    bg["n_images"] = bg.sum(axis=1)
    bg["control_tiers"] = tr.groupby(key).control_tier.agg(lambda x: "/".join(sorted({(str(t)[:2].strip() if not str(t).startswith("none") else "none") for t in x.dropna()})) or "none")
    bg["refs_same_excitation"] = tr.groupby(key).reference_excitation_match.agg(lambda x: "all" if x.str.startswith("all").all() else "none" if x.str.startswith(NONE_SHARES).all() else "no refs" if x.str.startswith("no reference used").all() else "not recorded" if x.str.startswith("excitation not recorded").all() else "mixed")
    # ratio of the group median to the reference median, read from the per-group CSV (written by avg_02_build.py)
    rat = []
    for q in L[~L.is_ref.map(b)].itertuples():
        c = pd.read_csv(os.path.join(ROOT, q.csv)); m = c[c.quantity.str.startswith("ratio of median expected-channel signal")]
        gm = c[(c.quantity == "expected-channel in-mask signal") & c.statistic.isin(["group median", "references median"])].set_index("statistic").value
        for cls, d in m.groupby("channel"):
            s = d.set_index("statistic").value
            rat.append(dict(sampling_date=q.sampling_date, organism=q.group_organism, session_folder=q.session, ch_family=q.family, label=q.label, evidence_class=cls, ratio_to_reference_median=s.get("estimate"), ci_low=s.get("95% CI low"), ci_high=s.get("95% CI high"),
                            n_images=int(d.n_images.iloc[0]), n_references=q.n_references, absolute_ok=b(q.absolute_ok), group_median=gm.get("group median"), references_median=gm.get("references median")))
    rat = pd.DataFrame(rat)
    bg = bg.reset_index(); bg.assign(credit=CREDIT).to_csv(os.path.join(QC, "treatment_flag_summary_by_group.csv"), index=False)
    rat.assign(credit=CREDIT).to_csv(os.path.join(QC, "treatment_flag_summary_ratios.csv"), index=False)

    # Under a temporary name first: a run that ended in an error left a report with the first pages in place of the last whole one (known issue 483)
    with _prov.written_whole(os.path.join(QC, "treatment_flag_summary.pdf")) as tmp, PdfPages(tmp, metadata=_prov.pdf_metadata()) as pdf:   # no creation date
        page = 0
        # ================= page 1: what was asked, what was found =================
        page += 1; fig = newpage(TITLE, page); y = 0.95
        fig.text(0.07, y, "Did the treatment show?\nFlags and averaged analyses of the processed microscopy archive", fontsize=12, weight="bold", va="top", linespacing=1.3); y -= 0.055
        y = para(fig, 0.07, y, f"Credit: {CREDIT}." + (f"  {B.FOOTER_NOTE[:1].upper() + B.FOOTER_NOTE[1:]}." if B.FOOTER_NOTE else "") + f"  Source: lmproc-processed archive, {tf.session_folder.nunique()} sessions, {len(tf)} catalogue rows, "
                 f"{len(io)} independent acquisitions ({len(tr)} treated, {len(pc)} positive controls, {len(rf)} untreated or negative-control references, {len(io) - len(tr) - len(pc) - len(rf)} not evaluable).", fs=7.5)
        y -= 0.006; fig.text(0.07, y, "Question", fontsize=9.5, weight="bold", va="top"); y -= 0.022
        y = para(fig, 0.07, y, "For every image: is the channel expected for its treatment (stain or fluorescent-protein fusion) above what untreated tissue gives in that channel, and, for FLIM acquisitions, "
                 "does the lifetime match the fluorophore? Then, per treatment and sampling date, how do the images with evidence compare with the reference autofluorescence?")
        y -= 0.006; fig.text(0.07, y, "Answer", fontsize=9.5, weight="bold", va="top"); y -= 0.022
        sup = tr[seen].groupby(["organism", "treatment"]).size(); tot = tr.groupby(["organism", "treatment"]).size()
        orgn = ORGN
        y = para(fig, 0.08, y, f"- {int(n_ev['intensity + visual'] + n_ev['visual only'])} of {len(tr)} treated images show a clear, structured signal in the expected channel by blinded visual score "
                 f"({int(n_ev['intensity + visual'])} of them also meet intensity criteria against their references). A further {int(n_ev['intensity only'])} images are flagged by intensity alone and have no visual score S; "
                 f"{int(n_ev['no evidence'])} show no evidence above autofluorescence; {int(n_ev['not assessable'])} could not be assessed.", indent="  ")
        y = para(fig, 0.08, y, "- Visually supported signal occurs in: " + "; ".join(f"{orgn.get(o, o)} {t} ({int(v)} of {int(tot[(o, t)])})" for (o, t), v in sup.sort_values(ascending=False).items()) + "." if len(sup) else
                 "- No treated image has a visually supported signal.", indent="  ")
        ffl = io.flim_flag.dropna().astype(str); unused = io.flim_flag_reason[ffl.index].astype(str).str.startswith(NOT_IN_BASELINE) if "flim_flag_reason" in io else None
        nob = flim_counts(ffl, CFG["flim"], unused).get("references in no baseline", 0); ft = ffl[~ffl.str.startswith("reference image")]
        y = para(fig, 0.08, y, "- FLIM: no acquisition." if not len(ffl) else f"- FLIM ({len(ffl)} acquisitions, {int(ffl.str.startswith('reference image').sum()) - nob} of them untreated baselines{f', and {nob} untreated references that are in no baseline' if nob else ''}): "
                 f"{int(ft.str.startswith('lifetime consistent').sum())} treated acquisition(s) with a lifetime consistent with the fluorophore"
                 + "".join(f"; {v} x {k}" for k, v in ft[~ft.str.startswith("lifetime consistent")].str.replace(r" \(parent dye.*", "", regex=True).value_counts().items()) + ".", indent="  ")
        y -= 0.006; fig.text(0.07, y, "How far the answer can be trusted", fontsize=9.5, weight="bold", va="top"); y -= 0.022
        again = B.scored_in_another_channel(tf)
        if again: y = para(fig, 0.08, y, "- " + again, indent="  ")
        ex_none = tr.reference_excitation_match.str.startswith(NONE_SHARES); pcx = pc.reference_excitation_match.str.startswith(NONE_SHARES)
        y = para(fig, 0.08, y, "- 'No evidence' means not distinguishable from the available references. It is not evidence that a treatment or stain failed: weak or sparse expression below autofluorescence cannot be excluded.", indent="  ")
        no_line = lambda t: t.reference_excitation_match.astype(str).str.startswith("excitation not recorded")
        flagged = tr.intensity_flag.isin(["above control", "candidate"])
        y = para(fig, 0.08, y, f"- {int(ex_none.sum())} treated images and {int(pcx.sum())} of {len(pc)} positive controls have no reference image that is known to be excited at the same laser lines. For them the intensity comparison is "
                 f"uninformative in either direction; their class rests on the blinded visual review (and FLIM where acquired). {int((flagged & tr.reference_excitation_match.str.contains('references share')).sum())} of {int(flagged.sum())} intensity-flagged images have references excited at the same laser lines."
                 + (f" For {int(no_line(tr).sum())} treated images and {int(no_line(pc).sum())} of {len(pc)} positive controls no laser line is recorded, of the image or of its references, so this is not known." if no_line(tr).any() or no_line(pc).any() else ""), indent="  ")
        pc_i = int(pc.intensity_flag.isin(["above control", "candidate"]).sum()); pc_s = int((pc.visual_score == "S").sum())
        if len(pc):
            y = para(fig, 0.08, y, f"- Positive controls ({'; '.join(sorted(set(pc.treatment.astype(str).str.replace('positive control: ', ''))))}, {'; '.join(sorted(set(pc.acq_date.astype(str))))}, {'; '.join(orgn.get(o, o) for o in sorted(set(pc.organism.astype(str))))}): "
                     f"{pc_i} of {len(pc)} flagged by intensity, {pc_s} of {len(pc)} scored as clear signal."
                     + (" The analysis therefore has no demonstrated sensitivity for these controls under those settings." if pc_i == 0 and pc_s == 0 else ""), indent="  ")
        else:
            y = para(fig, 0.08, y, "- No positive control among the independent acquisitions: the sensitivity of the method is not established.", indent="  ")
        r0 = loo[loo.subset == "all groups"].iloc[0]
        sq_g = rf[rf.visual_score == "S?"].groupby("organism").size(); sq_ = ("all in " + orgn.get(sq_g.index[0], sq_g.index[0])) if len(sq_g) == 1 else ", ".join(str(v) + " in " + orgn.get(o, o) for o, v in sq_g.items())
        y = para(fig, 0.08, y, f"- References against each other: treating each reference image in turn as if it were treated gave 'above control' in {int(r0.n_above_control)} and 'candidate' in {int(r0.n_candidate)} of {int(r0.n_tests_evaluable)} "
                 f"evaluable comparisons ({int(r0.n_reference_images)} reference images). This is no specificity: the images tested are those that set the limits, and of two references one is always the brighter. Blinded visual review scored {int((rf.visual_score == 'S').sum())} of {int((rf.visual_score != 'not reviewed').sum())} reviewed references as clear signal "
                 f"({int((rf.visual_score == 'S?').sum())} as 'possible'{', ' + sq_ if len(sq_g) else ''}).", indent="  ")
        for t_ in B.chance_sentence(B.D.ifl.reindex(tr.item_id)): y = para(fig, 0.08, y, "- " + t_, indent="  ")
        y = para(fig, 0.08, y, "- " + CFG["summary"]["visual_score_note"], indent="  ")
        y = para(fig, 0.08, y, "- " + copies_text, indent="  ")
        y = para(fig, 0.08, y, "- Images of one session are not independent biological replicates (the tables do not say which animal, plant or culture and which field each image is from); all n are images.", indent="  ")
        if len(not_built):
            y = para(fig, 0.08, y, f"- Averaged analyses NOT built: {n_err} group(s) with an avg-build error and {n_skip} skipped (no assessable independent image), "
                     "listed at the top of the index page; they are missing from the counts of page 2 and from the index.", indent="  ")
        para(fig, 0.07, 0.085, "Pages: 2 workflow model; 3 evidence by treatment; then evidence by sampling date (one page per organism), example images, signal relative to the reference maximum, lifetime references and FLIM, open items, and the index of the averaged-analysis PDFs (one per treatment x date x instrument group, in <session>/analysis_AVG/).", fs=7)
        save(pdf, fig); plt.close(fig)

        # ================= page 2: graphical model =================
        page += 1; fig = newpage(TITLE, page); fig.text(0.07, 0.955, "Workflow model: from catalogue row to evidence class", fontsize=11, weight="bold")
        ax = fig.add_axes([0.05, 0.08, 0.90, 0.84]); ax.set_xlim(0, 100); ax.set_ylim(0, 100); ax.set_axis_off()
        def box(x, y_, w, h, head, body, fc="#F2F2F2", ec="#444444"):
            ax.add_patch(FancyBboxPatch((x, y_), w, h, boxstyle="round,pad=0.3,rounding_size=1.2", fc=fc, ec=ec, lw=0.9))
            ax.text(x + 1.2, y_ + h - 1.2, head, fontsize=8, weight="bold", va="top")
            ax.text(x + 1.2, y_ + h - 4.4, "\n".join(sum([tw.wrap(p_, int(w * 1.5)) or [""] for p_ in body.split("\n")], [])), fontsize=6.6, va="top", linespacing=1.25)
        def arrow(x0, y0, x1, y1): ax.annotate("", xy=(x1, y1), xytext=(x0, y0), arrowprops=dict(arrowstyle="-|>", color="#444444", lw=1.0, shrinkA=0, shrinkB=0))
        vs = tr.visual_score.value_counts(); marked_s = int(((tr.visual_score == "S") & (tr.ev == "not assessable")).sum()); fl_ = tr.intensity_flag.value_counts()
        # row 1: what each image is and what it is compared with (sequential)
        box(2, 83, 30, 15, "1  Catalogue", f"Input tables built by the study from the lmproc catalogue: {len(tf)} rows, {tf.session_folder.nunique()} sessions.\nUnit: independent raw acquisition (n = {len(io)}). Projections, deconvolved copies and pixel-identical duplicates inherit from their parent.")
        box(35, 83, 30, 15, "2  Treatment per image", f"From table 04 (treatment and reference class, decided by the study).\n{len(tr)} treated, {len(pc)} positive controls, {len(rf)} references (untreated, unstained or negative control).")
        box(68, 83, 30, 15, "3  Channel and references", "Emission class of the fluorophore gives the expected channel.\nReference tier: A same date, negative control; B same date, untreated; C other date, matched settings; D settings differ (ratios only).")
        arrow(32.6, 90.5, 34.6, 90.5); arrow(65.6, 90.5, 67.6, 90.5)
        # step 3 feeds three independent lines of evidence
        ax.plot([83, 83], [82.6, 80], color="#444444", lw=1.0); ax.plot([17, 83], [80, 80], color="#444444", lw=1.0)
        for x_ in (17, 50, 83): arrow(x_, 80, x_, 77.5)
        box(2, 56, 30, 21, "4a  Intensity rule (pre-specified)", "In the tissue mask, after background subtraction: (i) mean above the 95 % prediction limit of the matched references (with 1 or 2: above each, 'candidate' at most), AND (ii) bright-pixel fraction above every reference, AND (iii) ratio to every other channel above the references.\n"
            f"Treated images: above control {int(fl_.get('above control', 0))}, candidate {int(fl_.get('candidate', 0))}, not above {int(fl_.get('not above control', 0))}, not assessable {int(fl_.get('not assessable', 0))}.", fc="#E8F1F8")
        box(35, 56, 30, 21, "4b  Blinded visual review", f"{int((~tr.visual_score.isin(['not reviewed'])).sum())} of {len(tr)} treated images, with blinded references and positive controls, on the reference grey scale; scored without the treatment label.\n"
            f"S clear structured signal {int(vs.get('S', 0))}; S? possible {int(vs.get('S?', 0))}; A autofluorescence-like {int(vs.get('A', 0))}; N none {int(vs.get('N', 0))}; U unassessable {int(vs.get('U', 0))}. Only S counts as evidence."
            + (f" {marked_s} of the S images are marked as not assessable in table 04 and do not count." if marked_s else ""), fc="#FBF1DD")
        box(68, 56, 30, 21, "4c  Lifetime (FLIM only)", f"{len(ffl)} acquisitions. Decay re-fitted per pulse; compared with the untreated baseline of the same date and excitation where there is one, else of another date, and with a published lifetime where one exists.\n"
            + "; ".join(f"{k} {v}" for k, v in flim_counts(ffl, CFG["flim"], unused).items()) + ".", fc="#F6E8F0")
        for x_, xt in ((17, 30), (50, 50), (83, 70)): arrow(x_, 55.6, xt, 50.6)
        box(8, 30, 84, 20, "5  Evidence class per image (defined after unblinding)",
            "Intensity evidence = flag above control or candidate, or criteria (i) and (ii) met without (iii). Visual evidence = score S. The pre-specified flag stays the primary column.")
        # stacked bar of the evidence classes inside box 5 (bar length proportional to the number of treated images)
        x0, wid, yb, hb = 11.0, 78.0, 33.0, 4.2; cum = 0.0
        for c in ORDER:
            n_ = int(n_ev[c]); w_ = wid * n_ / max(len(tr), 1)
            ax.add_patch(plt.Rectangle((x0 + cum, yb), w_, hb, fc=COL[c], ec="#444444", lw=0.5))
            if w_ > 3: ax.text(x0 + cum + w_ / 2, yb + hb / 2, str(n_), ha="center", va="center", fontsize=6.5, color="w" if c in ("intensity + visual",) else "k")
            cum += w_
        for k_, c in enumerate(ORDER):      # legend: five entries on a fixed grid inside the box
            xl = x0 + k_ * 15.8
            ax.add_patch(plt.Rectangle((xl, 39.3), 1.6, 1.6, fc=COL[c], ec="#444444", lw=0.5)); ax.text(xl + 2.2, 40.1, f"{c}: {int(n_ev[c])}", fontsize=6.3, va="center")
        arrow(50, 29.6, 50, 26.6)
        box(8, 12, 84, 14, "6  Averaged analysis per treatment x sampling date x instrument", f"{len(L)} documents ({int((~L.is_ref.map(b)).sum())} treated or positive-control groups, {int(L.is_ref.map(b).sum())} reference groups): representative images with scale bars, "
            "expected-channel signal and channel ratios against the references, pixel-intensity distributions, emission and Z profiles, lifetimes, and the images with evidence set against the reference autofluorescence, by class.")
        box(2, 0.5, 96, 8.5, "Validity checks carried with every result", ("pixel-hash duplicate scan" if os.path.exists(os.path.join(QC, "duplicates", "duplicate_sets_raw.csv")) else "NO pixel-hash duplicate scan") + f" ({n_copies} copies, not counted)  |  excitation lines of image versus references ({int(ex_none.sum())} treated images without a matched reference)  |  leave-one-out of the references  |  positive controls  |  stability under alternative definitions", fc="#FFFFFF")
        save(pdf, fig)
        with plt.rc_context({"savefig.bbox": "standard"}): fig.savefig(os.path.join(QC, "treatment_flag_workflow_model.png"), dpi=200)
        _prov.embed_png(os.path.join(QC, "treatment_flag_workflow_model.png"), "lmproc", "qc.avg-summary")
        plt.close(fig)

        # ================= page 3: evidence by organism and treatment =================
        page += 1; fig = newpage(TITLE, page); fig.text(0.07, 0.955, "Evidence class by organism and treatment (independent treated images)", fontsize=11, weight="bold")
        d = bt.reset_index(); d["lab"] = d.organism.map(lambda o: OSHORT.get(o, str(o))) + "  |  " + d.treatment.astype(str)
        d = d.sort_values(["organism", "n_images"], ascending=[False, True]).reset_index(drop=True)
        ax = fig.add_axes([0.40, 0.42, 0.50, 0.47]); left = np.zeros(len(d))
        for c in ORDER:
            ax.barh(range(len(d)), d[c], left=left, color=COL[c], edgecolor="#444444", lw=0.4, label=c); left += d[c].values
        for k, r in d.iterrows(): ax.text(r.n_images + 1.5, k, f"n = {int(r.n_images)}; clear signal {int(r.n_visual_S)}; {int(r.n_sessions)} session{'s' if r.n_sessions != 1 else ''}", va="center", fontsize=6)
        ax.set_yticks(range(len(d))); ax.set_yticklabels(d.lab); ax.set_xlabel("independent treated images"); ax.set_xlim(0, d.n_images.max() * 1.45); ax.set_ylim(-0.7, len(d) - 0.3)
        ax.legend(loc="upper center", bbox_to_anchor=(0.3, -0.09), ncol=3, frameon=False)
        y = 0.30; ic_ = tr[tr.ev == "intensity only"]
        y = para(fig, 0.07, y, "Reading: bar length = number of images; colours = evidence class. 'clear signal' = blinded visual score S. Counts are images, pooled over sessions; the per-date breakdown follows on the next pages. "
                 + (f"The {len(ic_)} intensity-only flags rest on {int(ic_.n_control_used.min())} to {int(ic_.n_control_used.max())} reference images each (median {ic_.n_control_used.median():g}); "
                    f"{int(ic_.control_tier.astype(str).str.startswith('C').sum())} of them use references from another date; {median_fold(ic_)}. None has the visual score S." if len(ic_) else ""), fs=7.5)
        save(pdf, fig); plt.close(fig)

        # ================= pages 4-5: evidence by sampling date =================
        for org in sorted(bg.organism.dropna().astype(str).unique()):
            oname = ORGN.get(org, org)
            d = bg[bg.organism == org].sort_values(["acq_date", "ch_family", "treatment"], ascending=[False, False, False]).reset_index(drop=True)
            if d.empty: continue
            page += 1; fig = newpage(TITLE, page); fig.text(0.07, 0.955, f"Evidence class by sampling date: {oname}", fontsize=11, weight="bold")
            h = min(0.78, 0.02 * len(d) + 0.04); ax = fig.add_axes([0.47, 0.895 - h, 0.30, h]); left = np.zeros(len(d))
            for c in ORDER:
                ax.barh(range(len(d)), d[c], left=left, color=COL[c], edgecolor="#444444", lw=0.3, label=c); left += d[c].values
            fam = CFG["averages"]["family_short_names"]
            ax.set_yticks(range(len(d))); ax.set_yticklabels([f"{r.acq_date}  {fam.get(r.ch_family, r.ch_family)}  {r.treatment}" for r in d.itertuples()], fontsize=6)
            for k, r in d.iterrows(): ax.text(left[k] + 0.6, k, f"n {int(r.n_images)} | tier {r.control_tiers} | same-excitation refs: {r.refs_same_excitation}", va="center", fontsize=5.5)
            ax.set_xlim(0, max(left) * 1.02 + 1); ax.set_ylim(-0.7, len(d) - 0.3); ax.set_xlabel("independent treated images"); ax.spines["right"].set_visible(False); ax.xaxis.set_major_locator(matplotlib.ticker.MaxNLocator(integer=True))
            ax.legend(loc="upper left", bbox_to_anchor=(-1.2, -0.05 * 0.8 / h), ncol=5, frameon=False, fontsize=6)
            para(fig, 0.07, 0.935, "One row per sampling date x instrument x treatment. Right of each bar: n, control tier (A same date negative control ... D settings differ) and whether the references share the excitation lines.", width=150, fs=6.5)
            save(pdf, fig); plt.close(fig)

        # ================= page 6: example images =================
        page += 1; fig = newpage(TITLE, page); fig.text(0.05, 0.955, "Example images for each evidence class", fontsize=11, weight="bold")
        drawn = {i for i in tr.item_id if thumb(i) is not None}                      # read once
        def pick(mask, by="c1_fold_over_ctrl_max", how="max"):
            d = tr[mask & tr.item_id.isin(drawn)]
            if d.empty: return None
            d = d.sort_values(by, na_position="first"); return d.iloc[-1] if how == "max" else d.iloc[len(d) // 2]
        orgs = sorted(tr.organism.dropna().astype(str).unique()); per = []
        for cls in ("intensity + visual", "visual only", "intensity only", "no evidence"):
            per.append([(cls, r) for r in (pick((tr.ev == cls) & (tr.organism.astype(str) == o), how="max" if cls in ("intensity + visual", "visual only") else "median") for o in orgs) if r is not None])
        ex = []
        for k_ in range(max([len(p_) for p_ in per] + [0])):           # one image per class first, then the other organisms
            for p_ in per:
                if k_ < len(p_) and len(ex) < 6: ex.append(p_[k_])
        axs = fig.subplots(3, 4, gridspec_kw=dict(left=0.05, right=0.97, top=0.865, bottom=0.20, wspace=0.03, hspace=0.30)).ravel()
        for k, (cls, r) in enumerate(ex):
            z = thumb(r.item_id); cl = [str(c) for c in z["classes"]]; want = str(r.expected_colour).split(";")[0]; ci = cl.index(want) if want in cl else 0
            fc, ks = B.flag_channel(r.item_id), [str(int(c)) for c in z["ch_keys"]]                  # the channel of the flag, where there is one
            if fc in ks: ci = ks.index(fc)
            want = cl[ci]
            a1, a2 = axs[2 * k], axs[2 * k + 1]; x = z["chs"][ci]; lo, hi = np.percentile(x, 1), max(np.percentile(x, 99.9), np.percentile(x, 1) + 1)
            a1.imshow(np.clip((x - lo) / (hi - lo), 0, 1), cmap="gray", vmin=0, vmax=1); Hh, Ww = x.shape; rgb = np.zeros((Hh, Ww, 3), np.float32)
            for j, kc in enumerate(cl):
                v = z["chs"][j]; l2 = np.percentile(v, 1); h2 = max(np.percentile(v, 99.9), l2 + 1); v = np.clip((v - l2) / (h2 - l2), 0, 1)
                for q in range(3): rgb[..., q] += v * MERGE.get(kc, (1, 1, 1))[q] / max(1.0, len(cl) / 2.0)
            a2.imshow(np.clip(rgb, 0, 1)); B.bars((a1, a2), r.item_id, z, Ww, Hh)
            a1.set_title(f"{r.item_id}  {cls}\n{r.organism} {r.treatment.replace('stain: ', '')[:34]}\n{r.acq_date}; {want.replace('farred', 'far-red')} channel", fontsize=6, loc="left", pad=2, linespacing=1.2)
            a2.set_title("merge of all fluorescence channels", fontsize=6, loc="left", pad=2)
        for a in axs: a.set_xticks([]); a.set_yticks([]); [s_.set_visible(False) for s_ in a.spines.values()]
        for a in axs[2 * len(ex):]: a.set_visible(False)
        para(fig, 0.05, 0.925, "Left of each pair: expected channel, maximum projection. Every panel is scaled to its own 1st to 99.9th percentile, so brightness is NOT comparable between panels (comparable scales are used in the per-group documents). "
             "Right: merge (red band = magenta, far-red = grey). Chosen by rule, one image per class and organism, up to six: for the two classes with visual evidence the image with the highest fold over the reference maximum; for 'intensity only' and 'no evidence' the median image of the class. Scale bars from the OME pixel size.", width=150, fs=6.5)
        para(fig, 0.05, 0.17, "Notes from the blinded review for these images:  " + "   ".join(f"{r.item_id}: {str(r.visual_score)} - {str(r.visual_note)[:140]}." for _, r in ex), width=150, fs=6.5)
        save(pdf, fig); plt.close(fig)

        # ================= page 7: signal relative to references =================
        page += 1; fig = newpage(TITLE, page); fig.text(0.07, 0.955, "Expected-channel signal relative to the reference maximum, per image", fontsize=11, weight="bold")
        d = tr[tr.c1_fold_over_ctrl_max.notna()].copy(); d["lab"] = d.organism.map(lambda o: OSHORT.get(o, str(o))) + "  |  " + d.treatment.astype(str)
        labs = sorted(d.lab.unique(), key=lambda l: (l.split("|")[0], -len(d[d.lab == l])), reverse=True)
        XMIN, XMAX = 0.2, 300.0; ax = fig.add_axes([0.36, 0.90 - (0.028 * len(labs) + 0.05), 0.42, 0.028 * len(labs) + 0.05]); rng = np.random.default_rng(B.SEED); n_over = 0
        for k, l in enumerate(labs):
            q = d[d.lab == l]
            for c in ORDER:
                v = q[q.ev == c].c1_fold_over_ctrl_max.values
                if not len(v): continue
                n_over += int(((v > XMAX) | (v < XMIN)).sum()); vv = np.clip(v, XMIN, XMAX)
                ax.scatter(vv, k + rng.uniform(-0.25, 0.25, len(vv)), s=14, color=COL[c], edgecolor="k" if c != "not assessable" else "#444444", lw=0.3, zorder=3 if c != "no evidence" else 2, marker="o")
            ax.text(XMAX * 1.25, k, f"n = {len(q)}; above 1: {int((q.c1_fold_over_ctrl_max > 1).sum())}", va="center", fontsize=6, clip_on=False)
        ax.axvline(1, color="#555555", lw=0.8, ls="--"); ax.set_xscale("log"); ax.set_xlim(XMIN, XMAX * 1.08); ax.set_yticks(range(len(labs))); ax.set_yticklabels(labs, fontsize=6.5); ax.set_ylim(-0.7, len(labs) - 0.3)
        ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _p: f"{v:g}")); ax.xaxis.set_minor_formatter(matplotlib.ticker.FuncFormatter(lambda v, _p: f"{v:g}" if round(v / 10 ** np.floor(np.log10(v))) in (2, 5) else ""))
        ax.set_xlabel("image mean / maximum of its own matched reference means (log scale)")
        hd = [plt.Line2D([], [], marker="o", ls="none", ms=5, mfc=COL[c], mec="k", mew=0.3, label=c) for c in ORDER if (d.ev == c).any()]
        if hd: ax.legend(handles=hd, loc="upper left", bbox_to_anchor=(-0.65, -0.10 * 0.5 / ax.get_position().height), ncol=len(hd), frameon=False, fontsize=6.5)
        ybot = ax.get_position().y0 - 0.085
        ybot = para(fig, 0.07, ybot, f"One dot per image, coloured by evidence class. The ratio is the quantity of criterion (i): the in-mask mean of the expected channel divided by the highest mean among the image's own geometry- and settings-matched "
             f"references. Criterion (i) is another comparison: from three references on the mean has to lie above their 95 % prediction limit (c1_limit), which can be above or, with many references, below the highest of them; with one or two references the limit is the highest mean. The ratio exists only where the control tier permits an absolute comparison ({len(d)} of {len(tr)} treated images). Dashed line = equal to the highest reference. "
             + (f"Axis limited to {XMIN:g} to {XMAX:g}; {n_over} values outside it are drawn at the limit. " if n_over else "") +
             "So a ratio above 1 alone does not flag an image, and the rule also requires the bright-pixel fraction and the channel ratios.", fs=7.5)
        for t_ in map(str, CFG["summary"]["highlight_treatments"]):
            hx = tr[(tr.treatment == t_) & (tr.ev == "intensity only")]; hx_s = hx[(hx.intensity_flag == "above control") & (hx.intensity_stability == "stable")]
            if len(hx):
                ybot = para(fig, 0.07, ybot, f"Intensity-only flags of {t_}: {len(hx)} images, {len(hx_s)} of them 'above control' and stable under the alternative definitions"
                            + (f" (median {hx_s.c1_fold_over_ctrl_max.median():.1f} times the reference maximum)" if hx_s.c1_fold_over_ctrl_max.notna().any() else "") + f"; {int((hx.visual_score == 'S?').sum())} of them were scored 'possible' by eye. "
                            "The visual rubric counts only clearly structured signal; a label that distributes diffusely can meet the intensity rule and still be scored 'possible'.", fs=7.5)
        save(pdf, fig); plt.close(fig)

        # ================= page 8: lifetimes =================
        page += 1; fig = newpage(TITLE, page); fig.text(0.07, 0.955, "Fluorescence lifetime: what could be tested", fontsize=11, weight="bold"); y = 0.915
        y = para(fig, 0.07, y, f"Published lifetimes ({os.path.basename(REFS)}; every value is traceable to its DOI and location in the source):")
        fig.text(0.07, y, f"{'fluorophore':44} {'tau (ns)':10} {'range (ns)':14} {'DOI'}", fontsize=6.3, family="monospace", va="top", weight="bold"); y -= 0.013
        for _, r in rl.iterrows():
            rng = f"{r.tau_low_ns:g} - {r.tau_high_ns:g}" if pd.notna(r.tau_low_ns) else "-"
            nm_ = str(r.fluorophore).split(";")[0]; nm_ += ")" * (nm_.count("(") - nm_.count(")"))
            fig.text(0.07, y, f"{nm_[:44]:44} {str(r.tau_ns) if pd.notna(r.tau_ns) else 'shape only':10} {rng:14} {str(r.doi) if pd.notna(r.doi) else 'none found'}", fontsize=6.3, family="monospace", va="top"); y -= 0.0122
        y -= 0.012
        if CFG["summary"]["lifetime_note"]:
            y = para(fig, 0.07, y, CFG["summary"]["lifetime_note"])
        y -= 0.008; fig.text(0.07, y, "FLIM flags by group", fontsize=9, weight="bold", va="top"); y -= 0.024
        fd = io[io.flim_flag.notna()].groupby(["acq_date", "treatment", "flim_flag"]).size().reset_index(name="n")
        for _, r in fd.iterrows():
            if y < 0.17:                               # room for the paragraph below; up to 1.4.2 the lines after the 43rd ran off the page (known issue 483)
                save(pdf, fig); plt.close(fig); page += 1; fig = newpage(TITLE, page); fig.text(0.07, 0.955, "FLIM flags by group, continued", fontsize=9, weight="bold", va="top"); y = 0.93
            fig.text(0.07, y, f"{r.acq_date}  {str(r.treatment).split(' (')[0][:42]:42} {int(r.n):3d} x {str(r.flim_flag).split(' (')[0][:74]}", fontsize=6.3, family="monospace", va="top"); y -= 0.0122
        y -= 0.012
        if fd.empty: fig.text(0.07, y, "none: no FLIM acquisition", fontsize=6.3, family="monospace", va="top"); y -= 0.0122
        prov = io[io.flim_flag_provisional.astype(str).str.startswith("provisional")]
        para(fig, 0.07, y, f"Limits: lifetimes are from whole-image decay histograms, not per pixel, so a small labelled structure is diluted by tissue autofluorescence. The pulse-resolved fit settings are fixed analysis choices; "
             f"{len(prov)} acquisitions change class under the alternative settings (flim-flags sensitivity) and are marked provisional ({', '.join(prov.item_id.astype(str)) or 'none'})." + (f" {B.poor_fits()}. Only the relative comparison with the baseline is used." if B.poor_fits() else ""))
        save(pdf, fig); plt.close(fig)

        # ================= page 9: open items =================
        page += 1; fig = newpage(TITLE, page); fig.text(0.07, 0.955, "Open items and what would strengthen the result", fontsize=11, weight="bold"); y = 0.915
        ne = tf[tf.item_role.str.startswith("not evaluable")]
        items = [f"Not evaluable: {len(ne)} catalogue rows have no fluorescence channel, an unresolved treatment or no converted image" + (" (largest groups: " + "; ".join(f"{k_.split(' (')[0]}, {v_}" for k_, v_ in ne.treatment.fillna("(not recorded)").astype(str).value_counts().head(4).items()) + ")" if len(ne) else "") + "."] \
                + list(CFG["summary"]["open_items"])
        for k, t in enumerate(items, 1): y = para(fig, 0.08, y, f"{k}. {t}", indent="   ", gap=0.012)
        save(pdf, fig); plt.close(fig)

        # ================= index of the per-group documents =================
        Ls = L.sort_values(["sampling_date", "session", "group_organism", "is_ref", "label"])
        def head(fig):
            fig.text(0.07, 0.955, "Index of the averaged-analysis documents", fontsize=11, weight="bold")
            fig.text(0.07, 0.93, f"{'n':>3} {'refs':>4} {'pages':>5}  file in <session>\\analysis_AVG\\", fontsize=5.6, family="monospace", va="top", weight="bold"); return 0.915
        page += 1; fig = newpage(TITLE, page); y = head(fig); last = None
        for r in not_built.itertuples():
            if y < 0.06: save(pdf, fig); plt.close(fig); page += 1; fig = newpage(TITLE, page); y = head(fig)
            fig.text(0.07, y, f"NOT BUILT  {r.session} / {r.family} / {r.label}: {str(r.status)[:110]}", fontsize=5.6,
                     family="monospace", va="top", color="#B00020" if str(r.status).startswith("ERROR") else "k"); y -= 0.0108
        if len(not_built): y -= 0.006
        for r in Ls.itertuples():
            if y < 0.06: save(pdf, fig); plt.close(fig); page += 1; fig = newpage(TITLE, page); y = head(fig); last = None
            if (r.sampling_date, r.group_organism, r.session) != last:
                y -= 0.004; fig.text(0.07, y, f"{r.sampling_date}  {r.group_organism}  {r.session}", fontsize=6, family="monospace", va="top", weight="bold"); y -= 0.0115; last = (r.sampling_date, r.group_organism, r.session)
            fig.text(0.07, y, f"{int(r.n_images):3d} {int(r.n_references):4d} {int(r.pages):5d}  {os.path.basename(r.pdf)}", fontsize=5.6, family="monospace", va="top"); y -= 0.0108
        save(pdf, fig); plt.close(fig)
    _prov.embed_pdf(os.path.join(QC, "treatment_flag_summary.pdf"), "lmproc", "qc.avg-summary")
    B.say_no_bar()
    print("pages:", page, "| layout issues:", len(ISSUES)); [print("  ", i) for i in ISSUES[:20]]
    if len(not_built):
        print(f"averaged analyses not built: {n_err} with an avg-build error, {n_skip} skipped (named on page 1 and the index page)")
    return dict(pdf=os.path.join(QC, "treatment_flag_summary.pdf"), pages=page, issues=list(ISSUES), by_treatment=bt, by_group=bg, ratios=rat,
                not_built=not_built)

def main(argv=None) -> int:
    global QC, ROOT, AVG, REFS, CFG, ORGN, OSHORT
    ap = argparse.ArgumentParser(prog="python -m lmproc.qc avg-summary", allow_abbrev=False, description="Cross-date summary report of the QC flags.")
    ap.add_argument("--qc", required=True, help="QC folder")
    ap.add_argument("--root", required=True, help="folder that holds the session folders (paths in avg_build_log.csv are relative to it)")
    ap.add_argument("--config", default=None, help="YAML configuration (averages.seed is required)")
    ap.add_argument("--references", default=None, help="reference_lifetimes.csv (default: <qc>/references/ if present, else the shipped table)")
    a = ap.parse_args(argv)
    from lmproc.qc.config import load_config, require
    CFG = load_config(a.config); require(CFG, "averages.seed"); B.configure(CFG)
    from lmproc.qc.guards import intensity_hard_checks, refuse_inside_repository
    refuse_inside_repository({"--qc (output of the summary report and tables)": a.qc})
    refusal, note = intensity_hard_checks(os.path.join(a.qc, "intensity"))
    if refusal:
        print(refusal, file=sys.stderr); return 1
    print(note)
    from lmproc.qc.averages_thumbnails import steps_left_out
    from lmproc.qc.guards import consolidate_left_out
    if why := consolidate_left_out(a.qc) or steps_left_out(a.qc):
        print(why, file=sys.stderr); return 1
    B.set_paths(a.qc, a.root)
    QC, ROOT = a.qc, a.root; AVG = os.path.join(QC, "averages")
    REFS = a.references or (os.path.join(QC, "references", "reference_lifetimes.csv") if os.path.exists(os.path.join(QC, "references", "reference_lifetimes.csv")) else PACKAGED_REFERENCES)
    ORGN, OSHORT = ({str(k): v for k, v in names.items()} for names in (CFG["averages"]["organism_names"], CFG["summary"]["organism_short_names"]))
    if why := B.documents_left_out():
        print(f"avg-summary: {why}", file=sys.stderr); return 1
    res = build_report()
    err = res["not_built"][res["not_built"].status.astype(str).str.startswith("ERROR")]
    if len(err):
        print(f"FAILED: the summary covers an incomplete set: {len(err)} group(s) were not built by avg-build "
              "(avg_build_log.csv; named in the report): " + "; ".join(f"{r.session} / {r.family} / {r.label}: {r.status}"
                                                                      for r in err.itertuples()), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
