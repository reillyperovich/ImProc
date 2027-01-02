# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.qc.averages_build -- averaged analysis per sampling date x organism x instrument family x treatment, and per
reference class (step avg-build).

Purpose
    One PDF (A4 portrait, fixed pages) and one long-format CSV per group: cover with counts by evidence class,
    references and tier; representative images with calibrated scale bars; expected-channel signal and channel
    ratios against the references; pixel-intensity distributions; emission and Z profiles; lifetimes (FLIM only);
    images with evidence by class against the reference autofluorescence; item table.
Inputs (read-only)
    <qc>/treatment_flags.csv, <qc>/intensity/*.csv and <qc>/intensity/_cache/*.npz, <qc>/flim/*.csv (comment lines '#'),
    <qc>/averages/_thumbs/*.npz (avg-thumbnails), and the per-item lmproc tables
    <root>/<session_folder>/analysis/<image_name>__emission_profile.csv, __z_profile.csv, __flim_fit_chN.csv
Outputs
    <root>/<session_folder>/analysis_AVG/<date>__<family>__<treatment>__analysis_AVG.pdf and .csv (since 1.4.1 with a CRC-32 of the
    whole group after the treatment where several groups of the session would get the same name)
    <qc>/averages/avg_build_log.csv (all groups). Nothing else is written.
Rules built in (see docs/lmproc/qc/METHODS.md)
  * unit = independent raw acquisition; derived images (projections, deconvolved copies) never enter an average;
  * references = the reference images actually used for the group's items by the intensity flags (control_items_used);
  * one channel per document: the expected channel that the flags rest on. Where an image has several expected channels it is
    the one that gave its flag; an image whose flag rests on another channel than most of its group is named on the cover and
    has no value on the signal pages (since 1.4.1); references are read in the channel and in the voxel population in which
    the flags compared them; the document of a reference class describes the channel in which the flags compared it most often;
  * absolute intensity is compared only where the flags did so for every image (tier A, B or C, and a reference of the same
    kind, plane or stack); otherwise the panels say that only channel ratios / lifetimes are comparable;
  * an image without an exposure time has no value in counts per second; channel ratios are corrected for the exposure times
    where they are known, and are called raw grey values where not (since 1.4.1);
  * 'flagged' = any evidence, always shown by class: intensity + visual, visual only, intensity only; evidence classes
    are defined after unblinding and are descriptive;
  * FLIM values are pulse-resolved re-fits of whole-image decays; the pooled decay is the bin-wise sum over acquisitions
    with one excitation configuration.
  The figure style is fixed in STYLE_RC, so the output does not depend on any external style helper. Random numbers
  (jitter, bootstrap) are re-seeded per group from averages.seed and the group title, so a group gives the same
  document whether it is built alone or in the full run. Before any document is built, verify_against_flags() checks
  that every image value and reference maximum equals the value the intensity flag was computed from; the step stops if
  they differ. The values of each document are checked once more before it is written.
Parameters
    --qc DIR, --root DIR (folder that holds the session folders) and --config YAML (averages.seed is required);
    --group SESSION FAMILY LABEL (one group only), --reference (with --group: LABEL is a reference class)
Exit code
    0 every group was built (or skipped because it has no assessable independent image); 1 a group failed (an
    'ERROR: ...' row of avg_build_log.csv; the groups are listed), the self-check against the flags failed, or
    intensity-report recorded failed hard checks for <qc>/intensity (nothing is built); 2 configuration error or
    --qc / --root inside the code repository. Without <qc>/intensity/qa_checks.json the step runs and says so.
How to run
    python -m lmproc.qc avg-build --qc <qc folder> --root <processed root> --config <yaml>
    python -m lmproc.qc avg-build --qc <qc> --root <root> --config <yaml> --group "<session folder>" "<family>" "<treatment>"
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os, sys, re, glob, hashlib, json, time, zlib, argparse, traceback, warnings
import numpy as np, pandas as pd
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from improc import provenance as _prov   # disclosed provenance record in metadata (docs/PROVENANCE.md)
from lmproc.qc.earlier_sizes import thumbnail_size
warnings.filterwarnings("ignore")
# QC folder and the folder that holds the session folders: set by set_paths() (command line --qc, --root)
ROOT = None; QC = None
CREDIT = "Reilly Perovich, ORCID 0009-0002-2767-9060 (https://orcid.org/0009-0002-2767-9060)"
NOT_ASSESSABLE = "not assessable"          # as in treatment_flags.csv: such an image says nothing, also not "no evidence"
EV = ["intensity and visual evidence", "visual evidence only", "intensity flag only (not supported by eye)"]
EVC = {EV[0]: "#0072B2", EV[1]: "#E69F00", EV[2]: "#CC79A7", "none": "#555555", NOT_ASSESSABLE: "#56B4E9", "ref": "#9A9A9A"}   # CVD-safe, no red/green pair
# merge pseudo-colours: no red/green pair (red band is drawn magenta, far-red grey)
MERGE = {"blue": (0.15, 0.35, 1), "cyan": (0, 0.9, 0.9), "green": (0, 1, 0), "yellow": (1, 0.9, 0), "red": (1, 0, 1), "farred": (0.55, 0.55, 0.55)}
MERGE_NAME = {"blue": "blue", "cyan": "cyan", "green": "green", "yellow": "yellow", "red": "magenta", "farred": "grey"}
SEED = None                                # averages.seed (required); set by configure()
RNG = np.random.default_rng(0)             # re-seeded at the start of every build() from SEED and the group title
# Figure style (matplotlib rcParams that differ from the defaults).  Recorded from the session in which the layout was
# tuned and checked, so that a plain `python avg_02_build.py` reproduces the same pages.
STYLE_RC = {"axes.labelsize": 8.0, "axes.linewidth": 0.6, "axes.spines.right": False, "axes.spines.top": False, "axes.titlelocation": "left",
            "axes.titlesize": 8.0, "figure.dpi": 200.0, "font.size": 8.0, "legend.fontsize": 7.0, "legend.frameon": False, "lines.linewidth": 1.2,
            "patch.linewidth": 0.6, "pdf.fonttype": 42, "ps.fonttype": 42, "savefig.bbox": "tight", "savefig.dpi": 300.0, "xtick.labelsize": 6.0,
            "xtick.major.size": 3.0, "xtick.major.width": 0.6, "ytick.labelsize": 6.0, "ytick.major.size": 3.0, "ytick.major.width": 0.6}

def style():
    """Apply the fixed figure style (defaults first, so nothing from the calling session leaks in)."""
    matplotlib.rcdefaults(); matplotlib.use("Agg"); plt.rcParams.update(STYLE_RC)

def b(x): return str(x).lower() in ("true", "1", "yes")
def slug(s): return re.sub(r"[^A-Za-z0-9]+", "-", str(s)).strip("-")[:48]
def rd(p, **k):
    """Read a QC table; item-id columns are text (lmproc.qc.schema.ID_DTYPES), so 001 stays 001."""
    from lmproc.qc.schema import ID_DTYPES
    return pd.read_csv(p, low_memory=False, **{"dtype": ID_DTYPES, **k})

class Data:
    def __init__(s):
        s.tf = rd(os.path.join(QC, "treatment_flags.csv"))
        s.ifl = rd(os.path.join(QC, "intensity", "intensity_flags.csv")).set_index("item_id")
        s.met = rd(os.path.join(QC, "intensity", "per_image_channel_metrics.csv")); s.met["channel"] = s.met.channel.astype(str)
        s.rat = rd(os.path.join(QC, "intensity", "per_image_channel_ratios.csv"))
        s.pl = rd(os.path.join(QC, "flim", "flim_pulse_resolved_per_line.csv"), comment="#")
        s.fe = rd(os.path.join(QC, "flim", "flim_evidence_per_channel.csv"), comment="#")
        p = os.path.join(QC, "intensity", "thresholds.csv")      # the channel in which each reference was compared, per comparison group
        t = pd.read_csv(p, low_memory=False, dtype={"reference_expected_channels": str}) if os.path.exists(p) else pd.DataFrame(columns=["group_id", "reference_expected_channels"])
        s.refch = {g: {i: c for i, _, c in (x.rpartition(":ch") for x in str(v).split(";"))} for g, v in zip(t.group_id, t.reference_expected_channels)}
        from lmproc.qc.schema import with_groups                   # an image without a family or treatment has a group too (since 1.4.1)
        p = os.path.join(QC, "03_acquisition_settings_per_channel.csv")            # settings signature per image and channel
        t = rd(p) if os.path.exists(p) else pd.DataFrame(columns=["item_id", "channel", "sig_strict"])
        s.sig = {(i, str(int(c))): str(v) for i, c, v in zip(t.item_id, pd.to_numeric(t.channel, errors="coerce"), t.sig_strict) if pd.notna(c) and pd.notna(v)} if "sig_strict" in t else {}
        s.ind = with_groups(s.tf[s.tf.independent_observation.map(b)], ("ch_family", "treatment"))
        s.ind = s.ind.assign(doc_date=[str(v) if pd.notna(v) else "date-not-recorded" for v in s.ind.acq_date], doc_organism=[str(v) if pd.notna(v) else "(not recorded)" for v in s.ind.organism])
D = None

def footer(fig, title, page):
    fig.text(0.5, 0.012, f"{CREDIT}  |  averaged analysis: {title}  |  page {page}" + (f"  |  {FOOTER_NOTE}" if FOOTER_NOTE else ""), ha="center", va="bottom", fontsize=5.5, color="#555555")

# display names and report notes: set by configure() from the averages section of the configuration
ORG_NAME = {}
FAM_NAME = {}
CHI2_OK = (0.8, 1.5)     # flim.chi2_ok
REP_RATE_MHZ, MINOR_PULSE = 80.0, 0.10      # flim.rep_rate_mhz, flim.minor_pulse_fraction
VISUAL_NOTE = "Visual scores are blinded scores on down-sampled renders (S = clear structured signal), not an expert annotation."
FLIM_PAGE_NOTE = ""
FOOTER_NOTE = "unpublished data"
def cfg_txt(c):
    """Excitation configuration '<nm>@<pct>%+<nm>@<pct>%' -> '<nm> nm at <pct> % + <nm> nm at <pct> %' (laser lines and
    recorded power settings), for example 1045@16% + 920@1% -> '1045 nm at 16 % + 920 nm at 1 %'."""
    return " + ".join(re.sub(r"^(\d+)@([\d.]+)%$", r"\1 nm at \2 %", s_) for s_ in str(c).split("+"))

def instruments(g):
    """'    Instrument: ...' of the rows of a group: only what the optional column instrument of table 04 says."""
    v = sorted(set(g.instrument.dropna().astype(str))) if "instrument" in g else []
    return f"    Instrument: {'; '.join(v)}" if v else ""

def emission_points(*tables):
    """The channels of the emission page with the point at which each is drawn (`bc`, nm) and its name (`point`). Centres are rounded to 10 nm, so
    that a band of 524 nm and one of 525 nm in two images are one point. Where an image has two channels in one such step (two laser lines with
    one band, bands that overlap), every channel of that step has a point of its own, by its name and band, and by its number where name and band
    are the same: up to 1.4.2 they were averaged, and counted as if they were images (known issue 482)."""
    t = [d.dropna(subset=["band_centre_nm"]).assign(bc=lambda q: q.band_centre_nm.round(-1)) if len(d) else d for d in tables]
    t = [d.astype({"name": str}) if len(d) else d for d in t]
    a = pd.concat([d for d in t if len(d)])
    more = lambda *c: {tuple(r) for d in t if len(d) for r in d.loc[d.duplicated(["item_id", *c], keep=False), list(c)].values}     # in one image
    twice, alike = {bc for bc, in more("bc")}, more("name", "band_centre_nm")
    own = lambda q: f"band centre {q.band_centre_nm:g} nm, channel {q['name']}" + (f" (number {q.channel})" if (q["name"], q.band_centre_nm) in alike else "")
    names = sorted({(q.bc, q.band_centre_nm, own(q)) for _, q in a[a.bc.isin(twice)].iterrows()})
    at = {}
    for bc in twice:                                                  # side by side around the step, 8 nm for all of them
        here = [n for b_, _, n in names if b_ == bc]
        at.update({n: bc + 8 * (k / max(len(here) - 1, 1) - 0.5) for k, n in enumerate(here)})
    out = []
    for d in t:
        if len(d):
            point = [own(q) if q.bc in twice else f"band centre {q.bc:.0f} nm" for _, q in d.iterrows()]
            d = d.assign(point=point, bc=[at.get(p, v) for p, v in zip(point, d.bc)]).sort_values(["bc", "point"], kind="stable")
        out.append(d)
    return out

def poor_fits(items=None):
    """'k of n decay fits ...' counted from the FLIM table (one fit per acquisition and detector), of `items` or of all; "" when
    there is no fit or the table does not hold the reduced chi-square."""
    p = D.pl if items is None else D.pl[D.pl.item_id.isin(items)]
    if p.empty or "chi2_red" not in p: return ""
    c = p.drop_duplicates(["item_id", "flim_channel"]).chi2_red.astype(float); c = c[c.notna()]
    return f"{int((~c.between(*CHI2_OK)).sum())} of {len(c)} decay fits have a reduced chi-square outside {CHI2_OK[0]:g} to {CHI2_OK[1]:g} (poor fit)" if len(c) else ""

def scored_in_another_channel(g):
    """A sentence on the images whose visual score was made on another channel than that of the flag (column visual_basis of
    consolidate); "" when there are none."""
    i = g.item_id[g.visual_basis.astype(str).str.contains("was shown and", regex=False)] if "visual_basis" in g else []          # not of an image that was replaced (known issue 649)
    no_flag = " (without a flag: than the expected one)" if len(i) and g.visual_basis.astype(str).str.contains("the label is expected in").any() else ""
    gone = g.item_id[g.visual_basis.astype(str).str.startswith("not used: the image was replaced")] if "visual_basis" in g else []
    return " ".join([f"The visual score of {len(i)} image(s) was made on another channel than that of the flag{no_flag} and has to be made again: {', '.join(i)}."] * bool(len(i))
                    + [f"{len(gone)} image(s) have no visual score, because the image was replaced after it was scored: {', '.join(gone)}."] * bool(len(gone)))

def fnum(x):
    """Number for running text: one decimal from 10 to 1000, whole numbers from 1000 on, below 10 three significant figures."""
    return f"{x:.0f}" if abs(x) >= 1000 else f"{x:.1f}" if abs(x) >= 10 else f"{x:.3g}"

def span(v): return f"{fnum(np.min(v))} to {fnum(np.max(v))}"

PNG_DIR = None       # set to a folder to also write every page as a 200-dpi PNG preview (used for review only)
LAYOUT_ISSUES = []   # filled by save(); one entry per detected problem (page title, kind, text snippet)

def save(pdf, fig):
    """Write one page and record layout problems (text outside the page, page-level text overlapping other
    page-level text or an axes).  The check is geometric and does not replace looking at the page."""
    try:
        fig.canvas.draw(); rend = fig.canvas.get_renderer(); W, H = fig.bbox.width, fig.bbox.height
        tb = [(t, t.get_window_extent(rend)) for t in fig.texts if t.get_text().strip()]
        ab = [(a, a.get_tightbbox(rend)) for a in fig.axes if a.axison]
        pg = fig.texts[-1].get_text()[-40:] if fig.texts else ""
        for t, bb in tb:
            if bb.x0 < -1 or bb.y0 < -1 or bb.x1 > W + 1 or bb.y1 > H + 1: LAYOUT_ISSUES.append((pg, "outside page", t.get_text()[:60].replace("\n", " | ")))
            for a, b2 in ab:
                if b2 is not None and bb.overlaps(b2) and min(bb.x1, b2.x1) - max(bb.x0, b2.x0) > 2 and min(bb.y1, b2.y1) - max(bb.y0, b2.y0) > 2: LAYOUT_ISSUES.append((pg, "text over axes", t.get_text()[:60].replace("\n", " | ")))
        for i_ in range(len(tb)):
            for j_ in range(i_ + 1, len(tb)):
                b1, b2 = tb[i_][1], tb[j_][1]
                if min(b1.x1, b2.x1) - max(b1.x0, b2.x0) > 2 and min(b1.y1, b2.y1) - max(b1.y0, b2.y0) > 2: LAYOUT_ISSUES.append((pg, "text over text", tb[i_][0].get_text()[:40].replace("\n", " | ") + "  <->  " + tb[j_][0].get_text()[:40].replace("\n", " | ")))
        for a, b2 in ab:
            if b2 is not None and (b2.x0 < -1 or b2.y0 < -1 or b2.x1 > W + 1 or b2.y1 > H + 1): LAYOUT_ISSUES.append((pg, "axes content outside page", (a.get_title(loc="left") or a.get_ylabel())[:50]))
        for a in fig.axes:
            lg = a.get_legend()
            if lg is not None:
                lb = lg.get_window_extent(rend)
                for t, bb in tb:
                    if min(bb.x1, lb.x1) - max(bb.x0, lb.x0) > 2 and min(bb.y1, lb.y1) - max(bb.y0, lb.y0) > 2: LAYOUT_ISSUES.append((pg, "legend over page text", t.get_text()[:50]))
                ab_ = a.get_window_extent(rend)
                if lb.x0 < ab_.x0 - 2 and lb.y1 > ab_.y0 and lb.y0 < ab_.y1: LAYOUT_ISSUES.append((pg, "legend crosses the left axis", a.get_title(loc="left")[:50]))
                for t_ in (a.title, a._left_title, a._right_title):
                    if t_.get_text().strip():
                        b1 = t_.get_window_extent(rend)
                        if min(b1.x1, lb.x1) - max(b1.x0, lb.x0) > 2 and min(b1.y1, lb.y1) - max(b1.y0, lb.y0) > 2: LAYOUT_ISSUES.append((pg, "legend over title", t_.get_text()[:50]))
        for i_ in range(len(ab)):
            for j_ in range(i_ + 1, len(ab)):
                b1, b2 = ab[i_][1], ab[j_][1]
                if b1 is not None and b2 is not None and min(b1.x1, b2.x1) - max(b1.x0, b2.x0) > 2 and min(b1.y1, b2.y1) - max(b1.y0, b2.y0) > 2: LAYOUT_ISSUES.append((pg, "axes over axes", f"axes {i_} and {j_}"))
    except Exception as e: LAYOUT_ISSUES.append(("", "layout check failed", repr(e)[:80]))
    # Fixed A4 page.  The figure style sets savefig.bbox = "tight", which would crop every page to its content and vary
    # the page size; bbox_inches=None does not override that default, so the rc value is switched for the two calls.
    with plt.rc_context({"savefig.bbox": "standard"}):
        pdf.savefig(fig)
        if PNG_DIR:
            os.makedirs(PNG_DIR, exist_ok=True); _png = os.path.join(PNG_DIR, f"{len(os.listdir(PNG_DIR)) + 1:03d}.png"); fig.savefig(_png, dpi=200); _prov.embed_png(_png, "lmproc", "qc.avg-build")   # 200 dpi: text metrics at low dpi are hinted and wider than in the PDF

def newpage(title, page, h=11.69):
    fig = plt.figure(figsize=(8.27, h)); footer(fig, title, page); return fig

def flag_channel(item):
    """Index (text) of the channel that the intensity flag of an image rests on: of several expected channels the one that gave
    the flag. None without a flag, and for a flag taken over from a parent image, whose channels can have other indices."""
    if item not in D.ifl.index: return None
    r = D.ifl.loc[item]
    return str(int(float(r.expected_channel))) if pd.notna(r.expected_channel) and pd.isna(r.inherited_from) else None

def exposure(item, channel):
    """Exposure time (s) of one channel (index, text) of an image; NaN when it is not recorded or not above 0."""
    v = D.met.exposure_s[(D.met.item_id == item) & (D.met.channel == str(channel))].dropna().astype(float)
    return float(v.iloc[0]) if len(v) and v.iloc[0] > 0 else np.nan

def compared(images):
    """{reference: [(channel index as text or None, voxel population), ...]}: how the intensity flags of `images` compared each of
    their references, one entry per image."""
    out = {}
    for i in images:
        r = D.ifl.loc[i]
        for q in [q for q in str(r.control_items_used).split(";") if q.strip()] if pd.notna(r.control_items_used) else []:
            out.setdefault(q, []).append((D.refch.get(r.group_id, {}).get(q), r.population_reference if isinstance(r.population_reference, str) else "mip"))
    return out

def chance_sentence(flags, before="") -> list:
    """[one sentence] on the images with the flag 'candidate', when there are any: how often an image without label gets it by chance. The channel ratio,
    and with one or two references the mean too, is compared with the highest reference, which one more image of the same kind exceeds in 1 of n + 1 cases.
    flags: rows of intensity_flags.csv (known issue 635)."""
    c = flags[flags.flag.eq("candidate")]; n = pd.to_numeric(c.n_control, errors="coerce").dropna().astype(int)
    if not len(n): return []
    few, many = n.min(), n.max(); share = f"1 of {few + 1}" + (f" (with {few} reference{'s' if few > 1 else ''}) to 1 of {many + 1} (with {many})" if many > few else "")
    return [f"{before}{len(c)} image(s) are 'candidate'. An image without any label becomes 'candidate' by chance in up to about 1 of n + 1 comparisons with n references, here {share}: "
            "'candidate' is a reason to look, not evidence."]

def most(v):
    """The most frequent entry of a list; of several the first one."""
    return max(dict.fromkeys(v), key=v.count)

def analysis_file(item, ending):
    """Path of a table that LmProc wrote for an image; None when it does not exist, or when table 04 gives no session_folder (then
    nobody can say where it is)."""
    r = D.tf[D.tf.item_id == item].iloc[0]
    if pd.isna(r.session_folder): return None
    p = os.path.join(ROOT, r.session_folder, "analysis", r.image_name + ending)
    return p if os.path.exists(p) else None

def exp_signal(item, units_cps, em_class=None, name=None, pop=None, channel=None):
    """in-mask mean above the population-consistent background of one channel of one image (grey values, or per second
    of exposure when units_cps; NaN when the exposure time is not recorded), for the voxel population `pop` ('mip' or 'all_voxels'). The channel is `channel` (index,
    text), or, when that is None, the one of the emission class and name."""
    m = D.met[D.met.item_id == item]
    if channel is not None: m = m[m.channel == channel]
    else:
        if em_class is not None: m = m[m.em_class == em_class]
        if name is not None and (m.name == name).any(): m = m[m.name == name]
    if pop is not None and (m.population == pop).any(): m = m[m.population == pop]
    if m.empty: return np.nan, None, None
    r = m.iloc[0]
    # mask_popbg_mean = in-mask mean minus the background of the SAME voxel population (the quantity the intensity flags use);
    # mask_bgsub_mean subtracts the projection background also from all-voxel means and is wrong for that population.
    v = r.mask_popbg_mean / exposure(item, r.channel) if units_cps else r.mask_popbg_mean      # a grey value is never given as counts per second
    return float(v), str(r.channel), r.population

def ccdf(item, ch, pop, grid):
    p = os.path.join(QC, "intensity", "_cache", item + ".npz")
    if not os.path.exists(p): return None
    kv, kn = f"c{ch}_{pop}_v", f"c{ch}_{pop}_n"
    with np.load(p, allow_pickle=True) as npz: z = {k: npz[k] for k in (kv, kn) if k in npz}
    if kv not in z: return None
    m = D.met[(D.met.item_id == item) & (D.met.channel == str(ch)) & (D.met.population == pop)]
    if m.empty: return None
    v = z[kv].astype(float) - float(m.background_population.iloc[0]); n = z[kn].astype(float)   # background of the same voxel population
    o = np.argsort(v); v, n = v[o], n[o]; tail = np.cumsum(n[::-1])[::-1] / n.sum()
    idx = np.searchsorted(v, grid, side="right"); return np.where(idx < len(v), tail[np.minimum(idx, len(v) - 1)], 0.0)

def boot_ratio(a, r):
    a, r = np.asarray(a, float), np.asarray(r, float); a, r = a[np.isfinite(a)], r[np.isfinite(r)]
    if len(a) == 0 or len(r) == 0 or np.median(r) <= 0: return np.nan, np.nan, np.nan, "no data"
    est = np.median(a) / np.median(r)
    if len(a) < 3 or len(r) < 3: return est, np.nan, np.nan, "n < 3 in one set: no interval"
    num = np.array([np.median(RNG.choice(a, len(a))) for _ in range(4000)]); den = np.array([np.median(RNG.choice(r, len(r))) for _ in range(4000)])
    if (den <= 0.05 * np.median(r)).mean() > 0.025:      # reference median collapses toward zero in resamples: the ratio has no usable upper bound
        return est, np.nan, np.nan, "no interval: reference signal too close to zero for a stable ratio"
    bs = num / np.maximum(den, 1e-9)
    return est, float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5)), "bootstrap over images, 4000 resamples"

def thumb(item):
    p = os.path.join(QC, "averages", "_thumbs", item + ".npz")
    if not os.path.exists(p): return None
    try:
        with np.load(p, allow_pickle=True) as f: z = dict(f)       # closed here: an open one keeps Windows from moving the folder
    except Exception as e:                                         # named: up to 1.4.2 avg-summary ended in a Python error (known issue 483)
        raise ValueError(f"the picture {p} cannot be read ({type(e).__name__}): delete it and run avg-thumbnails again") from e
    fl = np.array([str(c) in MERGE for c in z["classes"]], bool)  # one of 1.4.0 or earlier can hold a transmitted-light channel
    if not fl.any(): return None
    return {**z, "chs": z["chs"][fl], "classes": z["classes"][fl], "ch_keys": z["ch_keys"][fl]}

def scale_bar(ax, um_per_px, w, h=None) -> str:
    """Calibrated scale bar, bottom right.  um_per_px is the pixel size of the DISPLAYED array (after down-sampling);
    w, h are its width and height in pixels.  Bar length = largest round value up to 30 % of the image width, or up to the width on a page where that is too short to be seen.  Where bar and label do not
    fit into the picture (a flat or a narrow one), they stand below it, in black.  Returns "", or why there is no bar: the panel says
    "no scale bar" then."""
    h = w if h is None else h
    from matplotlib.patheffects import withStroke
    from matplotlib.transforms import ScaledTranslation
    from lmproc.qc.guards import bar_length
    line = [withStroke(linewidth=1.5, foreground="k")]      # dark, round white letters and bar: to be seen on a bright image
    ax.set_aspect("equal"); ax.set_xlim(-0.5, w - 0.5); ax.set_ylim(h - 0.5, -0.5); ax.apply_aspect()
    page = ax.get_window_extent(); pt = ax.figure.dpi / 72; one = page.width / w        # one: a pixel of the picture, in those of the page
    def below(x, points): return dict(transform=ax.transData + ScaledTranslation(0, -points / 72, ax.figure.dpi_scale_trans), clip_on=False), x, h - 0.5
    def outside(t): e = t.get_window_extent(); return e.x0 < page.x0 or e.x1 > page.x1 or e.y0 < page.y0 or e.y1 > page.y1
    def no_bar(why):
        t = ax.text(0.98, 0.03, "no scale bar", color="w", ha="right", va="bottom", fontsize=6, transform=ax.transAxes, path_effects=line)
        if outside(t):
            t.remove(); k, x, y = below((w - 1) / 2, 2); ax.text(x, y, "no scale bar", color="k", ha="center", va="top", fontsize=6, **k)
        return why
    if not (np.isfinite(um_per_px) and um_per_px > 0): return no_bar("no usable pixel size")
    try:
        L = bar_length(w * um_per_px)
        if L / um_per_px * one < 6 * pt: L = bar_length(w * um_per_px / 0.3)               # a narrow picture: up to its whole width
    except ValueError as e: return no_bar(str(e))
    px = L / um_per_px; name = f"{L:g} \u00b5m"
    if px * one < 3 * pt: return no_bar(f"the picture of {w} x {h} pixels is too narrow on the page for a bar")
    right, low = w - max(8, 3 * pt / one), h - max(10, 4 * pt / one); text_low = low - max(6, 2.5 * pt / one)      # at least so many points on the page
    t = ax.text(right - px / 2, text_low, name, color="w", ha="center", va="bottom", fontsize=6, path_effects=line)
    over = t.get_window_extent().transformed(ax.transData.inverted()).x1 - (w - 1.5)      # a label that is wider than its bar can
    if over > 0: t.set_x(t.get_position()[0] - over)                                       # reach over the edge: moved to the left
    if not outside(t) and right - px >= 0:
        ax.plot([right - px, right], [low, low], color="w", lw=2, solid_capstyle="butt", path_effects=[withStroke(linewidth=3, foreground="k")])
    else:
        t.remove(); k, x, y = below((w - 1) / 2, 3)
        ax.plot([x - px / 2, x + px / 2], [y, y], color="k", lw=2, solid_capstyle="butt", **k)
        k, x, y = below(x, 5); ax.text(x, y, name, color="k", ha="center", va="top", fontsize=6, **k)
    ax.set_xlim(-0.5, w - 0.5); ax.set_ylim(h - 0.5, -0.5)
    return ""

NO_BAR = {}              # {item: why its pictures in these documents have no scale bar}

def bars(axes, item, z, w, h):
    """scale_bar() on both pictures of an image; an image without one goes to NO_BAR."""
    from lmproc.qc.earlier_sizes import thumbnail_without_size
    um = thumbnail_size(z)
    for ax in axes:
        why = scale_bar(ax, um, w, h)
        if why: NO_BAR[item] = why if np.isfinite(um) else thumbnail_without_size(z)

def say_no_bar():
    """One line that names the images without a scale bar, and why."""
    if NO_BAR: print(f"{len(NO_BAR)} image(s) have no scale bar in these documents: " + "; ".join(f"{i}: {why}" for i, why in NO_BAR.items()))

def with_a_code(session, plain) -> list:
    """The documents of an earlier run that have the name `plain` and a code, also in other capitals, and that are of no group now ("dye 20300118"
    is a group of its own: its document has no code)."""
    d = os.path.join(ROOT, session, "analysis_AVG"); coded = re.compile(re.escape(plain.removesuffix("__analysis_AVG")) + "-[0-9a-f]{8}__analysis_AVG[.]pdf", re.I)
    a = all_groups(); now = {f.lower() + ".pdf" for f in a.file[a.session_folder == session]}
    return [os.path.join(session, "analysis_AVG", f) for f in (sorted(os.listdir(d)) if os.path.isdir(d) else []) if coded.fullmatch(f) and f.lower() not in now]

def images_of(session, family, label, is_ref=False, acq_date=None, organism=None, file=None, positive=None):
    """The assessable independent images of a group, rows of treatment_flags.csv. Positive controls are selected by reference class like references, but
    analysed like a treated group (signal against the references, evidence classes): whether the positive control shows signal is the question for that
    group. positive: whether the group is one; None: when a positive control has `label` as its reference class. Up to 1.4.2 the beginning of the
    name decided, so that a class with another name was described as references, and a treatment "positive control ..." had no document (known issue 625)."""
    if positive is None: positive = not is_ref and bool(((D.ind.item_role == "positive control") & (D.ind.reference_class == label)).any())
    col = "reference_class" if (is_ref or positive) else "treatment"
    g = D.ind[(D.ind.session_folder == session) & (D.ind.ch_family == family) & (D.ind[col] == label)]
    g = g[g.item_role == ("positive control" if positive else "treated")] if positive or not is_ref else g
    from lmproc.qc.schema import marked_not_assessable           # the same rule as in the flags; an empty frame is no value either (since 1.4.1)
    g = g[~g.assessability.astype(str).str.contains("^not assessable|not converted") & g.assessability.map(marked_not_assessable).isna()]
    if acq_date is not None: g = g[g.doc_date == acq_date]
    if organism is not None: g = g[g.doc_organism == organism]
    return g.assign(positive=positive)

def made_of(q) -> str:
    """SHA-256 of what the tables say about the images of a group of all_groups() and about their references: the rows of treatment_flags.csv and of
    intensity_flags.csv, and for references also the flags that used them. avg-summary compares it with that in avg_build_log.csv: up to 1.4.2 it
    joined the numbers of documents of before to the counts of now when avg-build was left out (known issue 621). Also what the thumbnails were made from, with
    the pixel size of the scale bar (known issue 647). group_id is a running number, which moves when a new session comes before the others: in its place stand
    the reference channels of the group (known issue 651)."""
    from lmproc.qc.averages_thumbnails import thumbnail_source
    g = images_of(*q); items = list(g.item_id)
    used = D.ifl.control_items_used.reindex(items) if not q[3] else ()
    refs = {r for s_ in used if isinstance(s_, str) for r in s_.split(";")}
    with_ = D.ifl[D.ifl.control_items_used.map(lambda s_: isinstance(s_, str) and not set(items).isdisjoint(s_.split(";")))] if q[3] else D.ifl[:0]
    channels = lambda t: t.assign(group_id=[json.dumps(D.refch.get(v, {}), sort_keys=True) for v in t.group_id]) if "group_id" in t else t
    with_ = channels(with_)[[c for c in ("group_id", "control_items_used", "population_reference", "inherited_from") if c in with_]]
    parts = [D.tf[D.tf.item_id.isin([*items, *refs])].sort_values("item_id"), channels(D.ifl[D.ifl.index.isin([*items, *refs])]).reset_index().sort_values("item_id"), with_.reset_index().sort_values("item_id")]
    cells = [[[c, re.sub(r"^(-?[0-9]+)[.]0$", r"\1", str(v))] for c, v in zip(t.columns, row) if pd.notna(v)] for t in parts for row in t.itertuples(index=False, name=None)]
    pictures = [[i, thumbnail_source(os.path.join(QC, "averages", "_thumbs", i + ".npz"))] for i in sorted({*items, *refs})]
    return hashlib.sha256(json.dumps([items, cells, pictures]).encode()).hexdigest()

def build(session, family, label, is_ref=False, acq_date=None, organism=None, file=None, positive=None):
    """One document (PDF and CSV). acq_date, organism, file (the name without its ending) and positive as all_groups() gives them; acq_date
    and organism can be left out when the images of the group have one date and one organism."""
    global D
    if D is None: D = Data()
    if SEED is None: raise RuntimeError("averages.seed is not set (configure() with a configuration that gives it)")
    style()
    global RNG
    RNG = np.random.default_rng([SEED, zlib.crc32(f"{session}|{family}|{label}|{is_ref}".encode())])   # same document alone or in a full run
    g = images_of(session, family, label, is_ref, acq_date, organism, file, positive)
    if g.empty: return None
    positive = bool(g.positive.iloc[0])
    if len(g[["doc_date", "doc_organism"]].drop_duplicates()) > 1: raise ValueError("the images are of several sampling dates or organisms: one document each (all_groups)")
    date = str(next(iter(g.acq_date.dropna()), "date-not-recorded")); org = next(iter(g.organism.dropna()), "(not recorded)")
    title = f"{label} | {date} | {org} | {family}"
    outdir = os.path.join(ROOT, session, "analysis_AVG"); os.makedirs(outdir, exist_ok=True)
    plain = f"{date}__{slug(family)}__{slug(label)}__analysis_AVG"; base = os.path.join(outdir, file or plain)
    own_name = file == plain                                    # without a code: `plain` is another thing further down
    if file and file != plain and os.path.exists(os.path.join(outdir, plain + ".pdf")): LEFT.append(os.path.join(session, "analysis_AVG", plain + ".pdf"))
    was = plain.replace("date-not-recorded", "nan", 1)          # the name that 1.4.0 gave to a document without a date
    if was != plain and os.path.exists(os.path.join(outdir, was + ".pdf")): LEFT_UNDATED.append(os.path.join(session, "analysis_AVG", was + ".pdf"))
    rows = []                                                   # long-format CSV rows
    def rec(q, ch, stat, val, n, note=""): rows.append(dict(group=title, quantity=q, channel=ch, statistic=stat, value=val, n_images=n, note=note))
    items = g.item_id.tolist()
    ifl = D.ifl.reindex(items)
    em = None if is_ref else str(g.expected_colour.dropna().iloc[0]).split(";")[0] if g.expected_colour.notna().any() else None
    ename = None if is_ref else (ifl.expected_channel_name.dropna().iloc[0] if ifl.expected_channel_name.notna().any() else None)
    # The document describes ONE channel: the one that the flags of the group rest on. With several expected channels per image
    # the flags can rest on different ones: then it is the most frequent, and an image whose flag is of another channel
    # is named on the cover and has no value on the signal pages (its signal cannot be compared with that of the others).
    fch = {i: None if is_ref else flag_channel(i) for i in items}
    cls_ = {i: next(iter(D.met[(D.met.item_id == i) & (D.met.channel == c)].em_class), None) for i, c in fch.items() if c is not None}
    cls_ = {i: k for i, k in cls_.items() if k is not None}
    other = []
    if cls_:
        em = pd.Series(list(cls_.values())).value_counts(sort=False).idxmax()
        other = [i for i in items if i in cls_ and cls_[i] != em]
        nm_ = ifl.expected_channel_name[[i for i in items if cls_.get(i) == em]].dropna()
        # An image with two expected channels of one emission class: the class does not tell which of them the flag rests on, the name does.
        want_ = {i: [str(int(float(c))) for c in str(e).split(";") if c.strip()] for i, e in zip(g.item_id, g.expected_channels) if pd.notna(e)}
        two = [i for i in nm_.index if D.met[(D.met.item_id == i) & D.met.channel.isin(want_.get(i, [])) & (D.met.em_class == em)].channel.nunique() > 1]
        ename = nm_.value_counts(sort=False).idxmax() if two else nm_.iloc[0] if len(nm_) else ename
        other = [i for i in items if i in other or (i in two and nm_[i] != ename)]
    # how the flags compared each reference: channel and voxel population, one entry per image
    pairs = compared(D.ifl.index[D.ifl.inherited_from.isna()] if is_ref else [i for i in items if i not in other])
    ref_txt = ""
    if is_ref:                                                  # reference groups: the channel in which the flags compared them most often (else green, else the first)
        of_ = D.met.drop_duplicates(["item_id", "channel"]).set_index(["item_id", "channel"]).em_class
        pairs = {i: [(c, p) for c, p in pairs.get(i, []) if (i, c) in of_.index] for i in items}
        n_ = pd.Series([of_[i, c] for i in items for c, _ in pairs[i]], dtype=object).value_counts(sort=False)
        cl = D.met[D.met.item_id.isin(items)].em_class.value_counts(); em = max(n_.index, key=lambda k: (n_[k], k == "green")) if len(n_) else "green" if "green" in cl.index else (cl.index[0] if len(cl) else None)
        pairs = {i: [(c, p) for c, p in v if of_[i, c] == em] for i, v in pairs.items()}
        fch = {i: most(v)[0] if v else None for i, v in pairs.items()}
        ref_txt = "    (the intensity flags compared these references in: " + ", ".join(f"{k} {n_[k]} x" for k in sorted(n_.index, key=lambda k: -n_[k])) + ")" if len(n_) else "    (no intensity flag compared these references)"
    refs = [] if is_ref else sorted({r for s_ in ifl.control_items_used.dropna().astype(str) for r in s_.split(";") if r.strip()})
    tiers = g.control_tier.fillna("none").astype(str).str.slice(0, 2).str.strip().replace({"no": "none"}).value_counts().to_dict()
    # absolute values are compared only where the flags did so for every image: tier A, B or C, a reference of the same kind (plane or
    # stack) and the same channel settings (flag_cap 'above control')
    tier_ok = len(tiers) > 0 and all(t in ("A", "B", "C") for t in tiers); not_abs = [i for i in items if ifl.flag_cap.get(i) != "above control"]
    absolute_ok = (not is_ref) and tier_ok and not not_abs
    kind_ = [i for i in not_abs if str(ifl.like_for_like_geometry.get(i)).lower() == "false"]
    why_not = "settings differ or no reference" if not tier_ok else f"the intensity flags of {len(not_abs)} of {len(items)} images rest on no absolute comparison" + (f"; {len(kind_)} of them have no reference of the same kind, single plane or stack" if kind_ else "")
    differ = "settings differ" if not tier_ok else "not every image was compared in absolute values"
    units_cps = (not is_ref) and ifl.signal_units.astype(str).str.startswith("counts per").any()
    unit_txt = "counts per second, exposure-normalised" if units_cps else "grey values"; unit_ax = "counts per second" if units_cps else "grey values"
    ev = {i: (e if e in EV else NOT_ASSESSABLE if e in (NOT_ASSESSABLE, "not evaluable") else "none") for i, e in zip(g.item_id, g.evidence_summary_posthoc)}
    # excitation lines of the group and of its references (multiphoton lines are tuned per experiment; intensities and
    # channel ratios are comparable only between images excited with the same lines)
    exl = D.tf.set_index("item_id").excitation_lines_nm.fillna("").astype(str) if "excitation_lines_nm" in D.tf.columns else pd.Series(dtype=str)
    def exfmt(lst):
        c_ = pd.Series([exl.get(i, "") or "not recorded" for i in lst]).value_counts()
        return "; ".join(f"{k_.replace('+', ' + ')} nm ({v_} image{'s' if v_ != 1 else ''})" if k_ != "not recorded" else f"not recorded ({v_})" for k_, v_ in c_.items())
    gx_ = {exl.get(i, "") for i in items} - {""}; n_exm = sum(1 for i in refs if exl.get(i, "") in gx_)
    ex_note = ""
    if not is_ref and refs and gx_:
        ex_note = f"Excitation lines: this group {exfmt(items)}; references {exfmt(refs)}. {n_exm} of {len(refs)} references were excited with the lines of this group."
        if n_exm == 0: ex_note += " NO reference shares the excitation of this group: intensities and channel ratios are not comparable, so the intensity comparison is uninformative in either direction (it neither supports nor excludes signal)."
        elif n_exm < len(refs): ex_note += " References excited at other lines are shown for orientation only."
    ipop = {i: most(pairs[i])[1] if pairs.get(i) else "mip" for i in items} if is_ref else {i: p if isinstance(p, str) else "mip" for i, p in ifl.population_item.items()}
    sig = {i: (np.nan, None, None) if i in other else exp_signal(i, units_cps, em, ename, ipop[i], fch[i]) for i in items}
    # each reference is read in the channel and in the voxel population in which the flags of the group compared it (projections for
    # stacks); one that they compared in two ways is read as for most images, and the cover names it
    rpop_ = ifl.population_reference.dropna(); as_ = {q: most(pairs[q]) if q in pairs else (None, rpop_.mode().iloc[0] if len(rpop_) else "mip") for q in refs}
    rch = {q: c for q, (c, _) in as_.items()}
    rsig = {q: exp_signal(q, units_cps, em, ename, p, c) for q, (c, p) in as_.items()}
    # the brightness of reference images can be compared only when all have one signature of settings and one exposure time
    same_set = is_ref and len({(D.sig.get((i, v[1])), str(exposure(i, v[1]))) for i, v in sig.items() if v[1] is not None}) <= 1
    set_note = "; the settings or exposure times of these images differ, so their brightness is not comparable" if is_ref and not same_set else ""
    # single planes and stacks: the flags compared each with references of its own kind, the medians of this document pool both
    pooled_kinds = (not is_ref) and ifl.population_reference.dropna().nunique() > 1
    two_ways = [q for q in refs if any(not np.isclose(exp_signal(q, units_cps, em, ename, p, c)[0], rsig[q][0], rtol=1e-6, equal_nan=True) for c, p in set(pairs.get(q, [])))]
    no_exp = [i for i, v in {**rsig, **sig}.items() if units_cps and v[1] is not None and not np.isfinite(exposure(i, v[1]))]
    wrong = [] if is_ref else not_as_compared(ifl, [i for i in items if i not in other], sig, rsig, units_cps, two_ways)
    if wrong: raise RuntimeError("the plotted signal is not the quantity the flags were computed from: " + ", ".join(wrong))
    # channel ratio: expected channel over each other fluorescence channel, both per second of exposure as in criterion c3 of the flags.
    # An image without one of the two exposure times has no such value, and the cover names it. Raw grey values, and said so, only
    # where no image of the group, or none of the references, has both times.
    def ratios(lst, sg):
        out = {}
        for i in lst:
            ch = sg[i][1]
            if ch is None: continue
            r = D.rat[(D.rat.item_id == i) & (D.rat.num_channel.astype(str) == ch) & (D.rat.population == sg[i][2])]
            for den, val, dc in zip(r.den_em_class, r.ratio_of_means_popbg, r.den_channel): out.setdefault(den, []).append((i, val, exposure(i, dc) / exposure(i, ch)))
        return out
    rg, rr = ratios(items, sig), ratios(refs, rsig); dens = [d for d in ("blue", "cyan", "green", "yellow", "red", "farred") if d in rg]
    timed = lambda x: any(np.isfinite(f) for _, _, f in x)
    raw_ = [d for d in dens if not timed(rg[d]) or (rr.get(d) and not timed(rr[d]))]
    no_ratio = {i: [d for d in dens if d not in raw_ and any(i == j and np.isfinite(v) and not np.isfinite(f) for r_ in (rg, rr) for j, v, f in r_.get(d, []))] for i in items + refs}
    no_ratio = {i: d for i, d in no_ratio.items() if d}
    rg, rr = ({d: [(i, v if d in raw_ else v * f) for i, v, f in x_] for d, x_ in r_.items()} for r_ in (rg, rr))
    comparable = "only channel ratios and lifetimes are comparable" if not raw_ else ("only lifetimes are comparable" if len(raw_) == len(dens) else "only lifetimes and the channel ratios corrected for the exposure times are comparable") + " (raw channel ratios are not: exposure times are not recorded)"
    page = 0
    with PdfPages(base + ".pdf", metadata=_prov.pdf_metadata()) as pdf:   # no creation date (same bytes with --identical-bytes)
        # ---------------- page 1: cover ----------------
        page += 1; fig = newpage(title, page)
        y = 0.95; fig.text(0.07, y, "Averaged analysis" + (" (reference images)" if is_ref else " (positive control)" if positive else ""), fontsize=13, weight="bold"); y -= 0.035
        lines = [f"Group: {label}" + (f"  [{'; '.join(sorted(set(g.treatment.astype(str))))}]" if (is_ref or positive) else ""), f"Sampling date: {date}    Session: {session}", f"Organism: {ORG_NAME.get(org, org)}    Acquisition family: {FAM_NAME.get(family, family)}" + instruments(g),
                 f"Independent acquisitions averaged: n = {len(g)} (derived projections and deconvolved copies are excluded)",
                 f"Channel described: {ename or em or 'not defined'}" + (ref_txt if is_ref else f"    (expected emission class: {em})")]
        if not is_ref:
            lines += [f"Evidence classes (defined after unblinding): " + "; ".join(f"{k.split(' (')[0]} = {sum(1 for v in ev.values() if v == k)}" for k in EV) + f"; no evidence = {sum(1 for v in ev.values() if v == 'none')}; not assessable = {sum(1 for v in ev.values() if v == NOT_ASSESSABLE)}",
                      "Control tier of the images in this group: " + ", ".join(f"{k_} ({v_} image{'s' if v_ != 1 else ''})" for k_, v_ in tiers.items()) + ".  Tier definitions: " + "; ".join(sorted(set(str(t_).strip() for t_ in g.control_tier.dropna()))),
                      f"Reference images used: n = {len(refs)}" + (f" ({', '.join(refs[:10])}{' ... full list in treatment_flags.csv, column control_items_used' if len(refs) > 10 else ''})" if refs else " (none: no reference with usable settings)"),
                      "Absolute intensity comparison with references: " + ("permitted (tiers A, B or C: matched settings)" if absolute_ok else f"NOT permitted for all images ({why_not}): {comparable}"),
                      f"Intensity unit on the comparison pages: in-mask background-subtracted mean, {unit_txt}"] + ([ex_note] if ex_note else [])
        if other: lines.append(f"Several expected channels: the pages with signal describe {ename or em}, the channel of {len(cls_) - len(other)} of the {len(cls_)} flags of this group. The flag of {len(other)} image(s) rests on another channel, so they have no value there: "
                               + "; ".join(f"{i} ({ifl.expected_channel_name.get(i)}, {ifl.flag.get(i)})" for i in other) + ".")
        if no_exp: lines.append(f"No exposure time is recorded for {len(no_exp)} image(s), so they have no value in counts per second: {', '.join(no_exp)}.")
        if no_ratio: lines.append(f"Channel ratios that are not given for {len(no_ratio)} image(s), because an exposure time is not recorded: " + "; ".join(f"{i} ({em} / {', '.join(d)})" for i, d in no_ratio.items()) + ".")
        if pooled_kinds: lines.append("This group holds single planes and stacks. The flags compared each image with references of its own kind; the medians and ratios here pool both kinds, so they are descriptive only.")
        if two_ways: lines.append(f"The flags of this group compared {len(two_ways)} reference(s) in two ways (channel, or all voxels and maximum projection); the value used for most images is shown: {', '.join(two_ways)}.")
        if scored_in_another_channel(g): lines.append(scored_in_another_channel(g))
        nfl = int(g.flim.astype(str).eq("y").sum()); lines.append(f"FLIM acquisitions in the group: {nfl}")
        # result block: what the pages that follow show, in three lines
        gv_ = np.array([sig[i][0] for i in items], float); gv_ = gv_[np.isfinite(gv_)]; rv_ = np.array([rsig[i][0] for i in refs], float) if refs else np.array([]); rv_ = rv_[np.isfinite(rv_)]
        res_ = ["", "Result"]
        if is_ref:
            res_.append(f"  - Reference group: {len(gv_)} images with a measured signal" + (f"; median {ename or em} in-mask signal {fnum(np.median(gv_))} {unit_txt} (range {span(gv_)}){set_note}." if len(gv_) else "."))
        else:
            n_ev = sum(1 for v in ev.values() if v in EV); n_s = int(g.visual_score.astype(str).eq("S").sum())
            res_.append(f"  - {n_ev} of {len(items)} images carry evidence of signal {'above the reference autofluorescence' if refs else 'by the blinded visual score alone, because no reference image could be used'} ({n_s} with a clear structured signal by blinded visual score).")
            if len(gv_) and len(rv_):
                res_.append(f"  - Median {ename or em} in-mask signal: {fnum(np.median(gv_))} {unit_txt} (range {span(gv_)}) in this group against {fnum(np.median(rv_))} (range {span(rv_)}) in the references (ratio {np.median(gv_) / np.median(rv_):.3g}; "
                            + ("single planes and stacks are pooled, so the ratio is descriptive only" if absolute_ok and pooled_kinds else "matched settings" if absolute_ok else f"{differ}, so the ratio is descriptive only") + f"; the mean signal of {int((gv_ > rv_.max()).sum())} of {len(gv_)} images lies above the highest reference mean; the flag also requires the bright-pixel fraction criterion, and from three references on a mean above their 95 % prediction limit, not only above the highest; the channel ratios count as well).")
            if nfl:
                fc_ = g.flim_flag.dropna().astype(str).value_counts()
                res_.append("  - FLIM: " + "; ".join(f"{v_} x {k_}" for k_, v_ in fc_.items()) + ".")
        lines += res_
        lines += ["", "How to read this document", "  - Every statistic is over images (one acquisition = one unit); n is printed on each panel. Images of one session are not independent biological replicates: the tables do not say which animal, plant or culture and which field each image is from.",
                  "  - 'No evidence' means the image is not distinguishable from the available references; it does not show that the treatment failed.",
                  *chance_sentence(ifl, "  - "),
                  "  - " + VISUAL_NOTE] + (["  - FLIM values come from whole-image decays re-fitted per excitation pulse" + (f"; {poor_fits(items)}" if poor_fits(items) else "") + ". Treated and reference values are comparable with each other; absolute lifetimes carry the caveat of the fit."] if len(D.pl[D.pl.item_id.isin(items)]) else []) + [
                  "", f"Credit: {CREDIT}",
                  "Source tables: <qc>/treatment_flags.csv, intensity/, flim/, references/.  Generated by python -m lmproc.qc avg-build."]
        import textwrap as _tw
        for ln in lines:   # explicit wrapping: matplotlib's wrap=True does not move the following lines down
            ind = "    " if ln.startswith("  ") else ""; wl = _tw.wrap(ln, 118, subsequent_indent=ind + "  ") or [""]
            fig.text(0.07, y, "\n".join(wl), fontsize=8 if not ind else 7.5, va="top", linespacing=1.25, weight="bold" if ln in ("Result", "How to read this document") else "normal"); y -= 0.0152 * len(wl) + 0.0068
        save(pdf, fig); plt.close(fig)
        # ---------------- page 2: representative images ----------------
        order = sorted(items, key=lambda i: sig[i][0] if np.isfinite(sig[i][0]) else -1)   # ascending expected-channel signal
        flagged = [i for i in order if ev[i] in EV]; plain = [i for i in order if ev[i] not in EV]
        pick = flagged[-4:] + ([plain[0], plain[len(plain) // 2], plain[-1]] if len(plain) >= 3 else plain)
        pick = list(dict.fromkeys(pick))[:6]; rpick = refs[:2]
        shown = [(i, "group") for i in pick] + [(i, "reference") for i in rpick]
        th = {i: thumb(i) for i, _ in shown}; shown = [(i, k) for i, k in shown if th[i] is not None]
        if shown:
            page += 1; fig = newpage(title, page); n = len(shown); axs = fig.subplots(4, 4, gridspec_kw=dict(left=0.05, right=0.97, top=0.885, bottom=0.05, wspace=0.03, hspace=0.16)).ravel()
            def chan(z, want, i):
                cl, ks, c = [str(c) for c in z["classes"]], [str(int(c)) for c in z["ch_keys"]], fch.get(i) or rch.get(i)
                if c in ks and cl[ks.index(c)] == want: return ks.index(c)      # the channel of the signal pages, also when two have one class
                return cl.index(want) if want in cl else None
            vals = []
            for i, _ in shown:
                z = th[i]; c = chan(z, em, i)
                if c is not None: vals.append(z["chs"][c])
            lo = float(np.min([np.percentile(v, 1) for v in vals])) if vals else 0; hi = float(np.max([np.percentile(v, 99.9) for v in vals])) if vals else 1
            for k, (i, kind) in enumerate(shown[:8]):
                z = th[i]; c = chan(z, em, i); a1, a2 = axs[2 * k], axs[2 * k + 1]; Hh, Ww = z["chs"].shape[-2:]
                if c is not None: a1.imshow(np.clip((z["chs"][c] - lo) / max(hi - lo, 1e-9), 0, 1), cmap="gray", vmin=0, vmax=1)
                rgb = np.zeros((Hh, Ww, 3), np.float32)
                for j, kcl in enumerate([str(x) for x in z["classes"]]):
                    x = z["chs"][j]; l2 = np.percentile(x, 1); h2 = max(np.percentile(x, 99.9), l2 + 1); x = np.clip((x - l2) / (h2 - l2), 0, 1)
                    for q in range(3): rgb[..., q] += x * MERGE.get(kcl, (1, 1, 1))[q] / max(1.0, len(z["classes"]) / 2.0)   # more than two channels: scale down so the sum does not saturate to white
                a2.imshow(np.clip(rgb, 0, 1)); bars((a1, a2) if c is not None else (a2,), i, z, Ww, Hh)
                tag = "reference image" if kind == "reference" else (ev[i].split(" (")[0] if ev[i] in EV + [NOT_ASSESSABLE] else "no evidence")
                if i in other: tag += f" ({ifl.expected_channel_name.get(i)})"
                a1.set_title(f"{i}  {tag}", fontsize=6.5, loc="left", pad=2); a2.set_title("merge, each channel auto-scaled", fontsize=6, loc="left", pad=2)
            for a in axs: a.set_xticks([]); a.set_yticks([]); [s_.set_visible(False) for s_ in a.spines.values()]
            for a in axs[2 * len(shown[:8]):]: a.set_visible(False)
            fig.text(0.05, 0.955, "Representative images", fontsize=11, weight="bold")
            cap = (f"Left of each pair: {ename or em} channel, maximum projection, ONE grey scale for all panels on this page ({lo:.0f} to {hi:.0f} raw grey values), so brightness is comparable"
                   + (". " if absolute_ok or same_set else " only between images with the same settings. ") + "Right: merge of all fluorescence channels, each auto-scaled (not comparable between panels); " + ", ".join(f"{'far-red' if k_ == 'farred' else k_} band = {MERGE_NAME.get(k_, 'white')}" for k_ in sorted({str(x) for i_, _k in shown[:8] for x in th[i_]["classes"]}, key=lambda q_: list(MERGE).index(q_) if q_ in MERGE else 99)) + ". "
                   "Group images: evidence-class images first, then lowest, median and highest signal. Scale bars are calibrated from the OME pixel size.")
            fig.text(0.05, 0.935, "\n".join(_tw.wrap(cap, 150)), fontsize=7, va="top", linespacing=1.2)
            save(pdf, fig); plt.close(fig)
        # ---------------- page 3: intensity ----------------
        page += 1; fig = newpage(title, page); fig.text(0.07, 0.955, f"Signal in the expected channel ({ename or em})", fontsize=11, weight="bold")
        ax1 = fig.add_axes([0.10, 0.60, 0.36, 0.28]); ax2 = fig.add_axes([0.58, 0.60, 0.36, 0.28]); ax3 = fig.add_axes([0.10, 0.20, 0.84, 0.30])
        xs = RNG.uniform(-0.12, 0.12, len(items)); gv = np.array([sig[i][0] for i in items])
        for i, x, v in zip(items, xs, gv):
            if np.isfinite(v): ax1.plot(x, v, "o", ms=4, color=EVC.get(ev[i], EVC["none"]), mec="k", mew=0.3)
        rv = np.array([rsig[i][0] for i in refs]) if refs else np.array([])
        if len(rv): ax1.plot(1 + RNG.uniform(-0.12, 0.12, len(rv)), rv, "o", ms=4, mfc=EVC["ref"] if absolute_ok else "none", mec=EVC["ref"], mew=0.8)
        for x0, v in ((0, gv), (1, rv)):
            v = v[np.isfinite(v)]
            if len(v): ax1.plot([x0 - 0.22, x0 + 0.22], [np.median(v)] * 2, color="k", lw=1)
        ax1.set_xticks([0, 1]); ax1.set_xticklabels([f"this group\nn = {int(np.isfinite(gv).sum())}", f"references\nn = {int(np.isfinite(rv).sum()) if len(rv) else 0}"]); ax1.set_xlim(-0.5, 1.5)
        pos = np.concatenate([gv[np.isfinite(gv)], rv[np.isfinite(rv)]]) if len(rv) else gv[np.isfinite(gv)]
        if len(pos) and (pos > 0).all() and pos.max() / max(pos.min(), 1e-9) > 20: ax1.set_yscale("log")
        ax1.set_ylabel(f"in-mask signal above background\n({unit_ax})"); ax1.margins(y=0.08)
        ax1.set_title("Per-image signal; bar = median" + ("" if absolute_ok or same_set else "\n(settings or exposure times differ)" if is_ref else "\nopen circles: references " + ("with different settings,\nnot comparable" if not tier_ok else "that are not comparable\nwith every image") + " in absolute terms"), loc="left")
        note_ = unit_txt + set_note + ("; single planes and stacks pooled, descriptive only" if pooled_kinds else "")
        for k_, v in (("group", gv), ("references", rv)):
            v = v[np.isfinite(v)]
            if len(v):
                rec("expected-channel in-mask signal", ename or em, f"{k_} median", float(np.median(v)), len(v), note_); rec("expected-channel in-mask signal", ename or em, f"{k_} mean", float(np.mean(v)), len(v), note_)
                rec("expected-channel in-mask signal", ename or em, f"{k_} minimum", float(np.min(v)), len(v), note_); rec("expected-channel in-mask signal", ename or em, f"{k_} maximum", float(np.max(v)), len(v), note_)
                rec("expected-channel in-mask signal", ename or em, f"{k_} SD", float(np.std(v, ddof=1)) if len(v) > 1 else np.nan, len(v), note_)
                if len(v) >= 3:
                    bs = [np.mean(RNG.choice(v, len(v))) for _ in range(4000)]; rec("expected-channel in-mask signal", ename or em, f"{k_} mean 95% bootstrap CI low", float(np.percentile(bs, 2.5)), len(v), note_); rec("expected-channel in-mask signal", ename or em, f"{k_} mean 95% bootstrap CI high", float(np.percentile(bs, 97.5)), len(v), note_)
        for k, d in enumerate(dens):
            for i, v in rg[d]:
                if np.isfinite(v) and v > 0: ax2.plot(k - 0.18 + RNG.uniform(-0.07, 0.07), v, "o", ms=3.5, color=EVC.get(ev[i], EVC["none"]), mec="k", mew=0.3)
            for i, v in rr.get(d, []):
                if np.isfinite(v) and v > 0: ax2.plot(k + 0.18 + RNG.uniform(-0.07, 0.07), v, "o", ms=3.5, color=EVC["ref"], mec="none")
            rnote = "raw grey values: exposure times not known" if d in raw_ else "corrected for the exposure times"
            a_ = [v for _, v in rg[d] if np.isfinite(v)]; r_ = [v for _, v in rr.get(d, []) if np.isfinite(v)]
            if a_: rec("channel ratio expected/other", f"{em}/{d}", "group median", float(np.median(a_)), len(a_), rnote)
            if r_: rec("channel ratio expected/other", f"{em}/{d}", "references median", float(np.median(r_)), len(r_), rnote)
        if dens:
            ax2.set_xticks(range(len(dens))); ax2.set_xticklabels([f"{em} /\n{d}".replace("farred", "far-red") + ("\n(raw)" if d in raw_ and len(raw_) < len(dens) else "") for d in dens]); ax2.set_yscale("log"); ax2.set_ylabel("ratio of in-mask means (log scale)"); import matplotlib.ticker as _mt; ax2.yaxis.set_major_formatter(_mt.FuncFormatter(lambda v, _p: f"{v:g}")); ax2.yaxis.set_minor_formatter(_mt.FuncFormatter(lambda v, _p: f"{v:g}" if round(v / 10 ** np.floor(np.log10(v))) in (2, 5) else "")); ax2.set_xlim(-0.6, len(dens) - 0.4); ax2.margins(y=0.08)
            ax2.set_title("Channel ratios: left dots = this group,\nright grey dots = references" + ("\n(raw) = " if 0 < len(raw_) < len(dens) else "\n") + ("raw grey values, exposure times not known" if raw_ else "corrected for the exposure times"), loc="left")
        else: ax2.set_axis_off(); ax2.text(0, 0.5, "No other fluorescence channel:\nno channel ratio", fontsize=8)
        # averaged survival curves of in-mask pixel values
        allmax = np.nanmax([D.met[(D.met.item_id.isin(items + refs)) & (D.met.em_class == em)].mask_popbg_p99_9.max(), 10]); grid = np.logspace(0, np.log10(max(allmax * 3, 10)), 120)
        def curves(lst, sg, at=grid):
            cs = []
            for i in lst:
                ch, pop = sg[i][1], sg[i][2]
                if ch is None: continue
                c = ccdf(i, ch, pop, at)
                if c is not None: cs.append(c)
            return np.array(cs)
        cg, cr = curves(items, sig), curves(refs, rsig)
        for c in cr: ax3.plot(grid, np.clip(c, 1e-7, 1), color=EVC["ref"], lw=0.5, alpha=0.6)
        for c in cg: ax3.plot(grid, np.clip(c, 1e-7, 1), color="#0072B2", lw=0.5, alpha=0.45)
        if len(cr): ax3.plot(grid, np.clip(cr.mean(0), 1e-7, 1), color="#444444", lw=2, label=f"references, mean of {len(cr)} images")
        if len(cg): ax3.plot(grid, np.clip(cg.mean(0), 1e-7, 1), color="#0072B2", lw=2, label=f"this group, mean of {len(cg)} images")
        ax3.set_xscale("log"); ax3.set_yscale("log"); ax3.set_ylim(1e-6, 1.5); ax3.set_xlabel("grey value above background (raw units; exposure NOT normalised on this panel)"); ax3.set_ylabel("fraction of tissue-mask pixels above")
        ax3.set_title("Averaged pixel-intensity distribution (thin lines: single images; thick: mean over images)" + ("" if absolute_ok or same_set else "  [settings differ: shape only]" if is_ref else f"  [{'settings differ between sets' if not tier_ok else 'sets not comparable'}: shape only]"), loc="left"); ax3.legend(loc="lower left")
        if len(cg):
            above = 10, 100, 1000          # counted at x itself, not at the nearest point of the drawn curve (known issue 433)
            for name, c in ("group mean", curves(items, sig, above)), ("references mean", curves(refs, rsig, above)):
                for q, share in zip(above, c.mean(0) if len(c) else ()): rec("fraction of mask pixels above background + x", f"x = {q}", name, float(share), len(c))
        fig.text(0.07, 0.112, "\n".join(_tw.wrap("Dot colours: blue = intensity + visual evidence, orange = visual only, pink = intensity only, dark grey = no evidence, light blue = not assessable, light grey = reference images.", 140)),
                 fontsize=7, va="top", linespacing=1.25)
        if ex_note: fig.text(0.07, 0.078, "\n".join(_tw.wrap(ex_note, 150)), fontsize=6.5, va="top", color="#333333", linespacing=1.25)
        save(pdf, fig); plt.close(fig)
        # ---------------- page 4: emission profile and Z profile ----------------
        def emis(lst):
            fr = []
            for i in lst:
                p = analysis_file(i, "__emission_profile.csv")
                if p:
                    d = rd(p); d["item_id"] = i; fr.append(d[["item_id", "channel", "name", "band_centre_nm", "band_begin_nm", "band_end_nm", "normalised_mean"]])
            return pd.concat(fr) if fr else pd.DataFrame()
        eg, er = emis(items), emis(refs)
        def zprof(lst, sg):
            out = []                                             # an image whose planes are all at or below its background has no profile (known issue 576)
            for i in lst:
                p = analysis_file(i, "__z_profile.csv")
                if p and sg[i][1] is not None:
                    d = rd(p); d = d[d.channel.astype(str) == sg[i][1]]
                    if len(d) > 2:
                        v = (d["mean"] - d.background).values.astype(float); zz = d.z_um.values.astype(float)
                        if v.max() > 0: out.append((i, zz - zz[int(np.argmax(v))], v / v.max()))
                        else: dark.append(i)
            return out
        dark = []
        zg, zr = zprof(items, sig), zprof(refs, rsig)
        nowhere = D.tf.item_id[D.tf.item_id.isin(refs) & D.tf.session_folder.isna()].tolist()      # table 04 does not say where their tables are
        if len(eg) or zg or dark:
            page += 1; fig = newpage(title, page); fig.text(0.07, 0.955, "Coarse emission profile and Z profile", fontsize=11, weight="bold")
            ax = fig.add_axes([0.10, 0.58, 0.84, 0.30])
            if len(eg) and eg.band_centre_nm.notna().any():
                er, eg = emission_points(er, eg)
                for d, c, lab in ((er, "#444444", "references"), (eg, "#0072B2", "this group")):
                    if not len(d): continue
                    s_ = d.groupby("point", sort=False).agg(bc=("bc", "first"), mean=("normalised_mean", "mean"), std=("normalised_mean", "std"), count=("normalised_mean", "count")).reset_index()
                    off = 3 if lab == "this group" else -3; dd = d
                    ax.plot(dd.bc + off + RNG.uniform(-1.2, 1.2, len(dd)), dd.normalised_mean, "o", ms=2.8, color=c, alpha=0.45, mec="none")   # one dot per image and band
                    nn = (str(int(s_["count"].min())) if s_["count"].min() == s_["count"].max() else f"{int(s_['count'].min())} to {int(s_['count'].max())}")
                    ax.plot(s_.bc + off, s_["mean"], "_", ms=16, mew=2, color=c, label=f"{lab}: dots = single images, bar = mean (n per band = {nn})")
                    for _, q in s_.iterrows(): rec("emission profile, signal normalised to brightest channel", q.point, f"{lab} mean", float(q["mean"]), int(q["count"])); rec("emission profile, signal normalised to brightest channel", q.point, f"{lab} SD", float(q["std"]) if np.isfinite(q["std"]) else np.nan, int(q["count"]))
                ax.set_xlabel("detection band centre (nm, rounded to 10 nm; one point per acquired channel, bands differ in width; series offset by 3 nm for legibility)"); ax.set_ylabel("in-mask signal, normalised to the\nbrightest channel of each image"); ax.legend(loc="upper left", bbox_to_anchor=(0.0, -0.16), ncol=1, frameon=False); ax.margins(0.06)
                ax.set_ylim(bottom=0); ax.set_title("Channel emission profile (raw grey values, not corrected for exposure times; one value per detection band, bands are not joined)", loc="left")
            else: ax.set_axis_off(); ax.text(0, 0.5, "No emission profile of these images (no __emission_profile.csv with a detection band; analysis_skipped.csv of the analysis says why).", fontsize=8)
            ax = fig.add_axes([0.10, 0.16, 0.84, 0.30])
            if zg:
                for i, zz, v in zr: ax.plot(zz, v, color=EVC["ref"], lw=0.7, alpha=0.8)
                for i, zz, v in zg: ax.plot(zz, v, color=EVC.get(ev[i], "#0072B2") if ev[i] in EV else "#0072B2", lw=0.8, alpha=0.8)
                ax.set_xlabel("Z relative to the brightest plane (\u00b5m)"); ax.set_ylabel(f"{ename or em} plane mean above background,\nnormalised to its maximum"); ax.margins(0.05)
                ax.set_title(f"Z profiles of single stacks: this group n = {len(zg)} (coloured), references n = {len(zr)} (grey)", loc="left"); rec("z profile", ename or em, "stacks in group", len(zg), len(zg))
            else: ax.set_axis_off(); fig.text(0.10, 0.44, "No stack of three or more planes in this group: no Z profile." if not set(dark) & set(items) else "No Z profile of this group (the reason is below).", fontsize=8, va="top")
            left = [f"{len(nowhere)} reference(s) are not on this page, because table 04 gives no session_folder for them: {', '.join(nowhere)}."] if nowhere else []
            if dark: left.append(f"No Z profile of {len(dark)} stack(s), because no plane mean is above the background of the image: {', '.join(dark)}.")
            if left: fig.text(0.07, 0.09, "\n".join(_tw.wrap(" ".join(left), 150)), fontsize=7, va="top")
            save(pdf, fig); plt.close(fig)
        # ---------------- page 5: FLIM ----------------
        fl = D.pl[D.pl.item_id.isin(items)]
        if len(fl):
            page += 1; fig = newpage(title, page); fig.text(0.07, 0.955, "Fluorescence lifetime (whole-image decays, pulse-resolved re-fit)", fontsize=11, weight="bold")
            base_ = D.pl[D.pl.is_baseline_reference.map(b)] if not is_ref else D.pl.iloc[0:0]
            if "assessability" in base_: base_ = base_[base_.assessability == "assessable"]       # those that flim-flags takes: one that table 04 excludes is no baseline (known issue 479)
            # Baseline = untreated/unstained acquisitions of the SAME date and SAME excitation configuration (the grouping used for
            # the FLIM flags).  Only when no such acquisition exists are other baselines shown, and the page says so.
            conf_ = lambda d: d.acq_date.astype(str) + "|" + d.excitation_config.astype(str).where(d.acq_date.notna() & d.excitation_config.notna() & (d.excitation_config != "unknown"), d.item_id)      # a date or an excitation that is not recorded is like no other
            same_ = base_[conf_(base_).isin(set(conf_(fl)))]; alone = fl.item_id[~conf_(fl).isin(set(conf_(base_)))].nunique()
            base_scope = "same date and excitation configuration" + (f"; {alone} of the {fl.item_id.nunique()} acquisitions of this group have no such baseline" if alone else "") if len(same_) else "OTHER dates or excitations (no untreated acquisition with the date and the excitation of this group; shown for orientation only)"
            if len(same_): base_ = same_
            pulse_ = lambda d: d.assign(key=[f"{b_} nm, " + (f"{int(v)}-nm pulse" if pd.notna(v) else "excitation not recorded") for b_, v in zip(d.band, d.line_nm)])
            fl, base_ = pulse_(fl), pulse_(base_)
            keys = [k_ for k_ in sorted(fl.key.unique()) if fl[(fl.key == k_) & fl.usable.map(b)].tau_int_ns.notna().any() or base_[(base_.key == k_) & base_.usable.map(b)].tau_int_ns.notna().any()]; ax = fig.add_axes([0.10, 0.62, 0.84, 0.24])
            for k, key in enumerate(keys):
                for d, x0, c in ((fl[fl.key == key], k - 0.17, "#0072B2"), (base_[base_.key == key], k + 0.17, EVC["ref"])):
                    d = d[d.usable.map(b)]
                    for _, q in d.iterrows(): ax.plot(x0 + RNG.uniform(-0.06, 0.06), q.tau_int_ns, "o", ms=3.5, mfc="none" if b(q.minor_pulse) else c, mec=c, mew=0.7)
                    v = d[~d.minor_pulse.map(b)].tau_int_ns.dropna()
                    if len(v):
                        ax.plot([x0 - 0.1, x0 + 0.1], [v.median()] * 2, color="k", lw=1); lab = "group" if c == "#0072B2" else "baseline"
                        rec("FLIM intensity-weighted mean lifetime (ns), pulse-resolved fit", key, f"{lab} median", float(v.median()), len(v)); rec("FLIM intensity-weighted mean lifetime (ns), pulse-resolved fit", key, f"{lab} mean", float(v.mean()), len(v)); rec("FLIM intensity-weighted mean lifetime (ns), pulse-resolved fit", key, f"{lab} SD", float(v.std(ddof=1)) if len(v) > 1 else np.nan, len(v))
            ax.set_xticks(range(len(keys))); ax.set_xticklabels([k.replace(", ", "\n") for k in keys]); ax.set_ylabel("intensity-weighted mean lifetime (ns)"); ax.set_xlim(-0.6, max(len(keys), 1) - 0.4); ax.margins(y=0.1)
            if not keys: ax.set_yticks([]); ax.text(0.5, 0.5, "No usable lifetime in this group (the reason is in the column caveat of flim/flim_pulse_resolved_per_line.csv)", fontsize=8, ha="center", transform=ax.transAxes)
            ax.set_title(f"One value per acquisition, detection band and excitation pulse. Blue = this group, grey = untreated/unstained baseline:\n{base_scope}.\nOpen circles = minor pulse (< {100 * MINOR_PULSE:g} % of photons); bar = median of major-pulse values.", loc="left")
            axp = fig.add_axes([0.10, 0.20, 0.36, 0.32]); th_ = np.linspace(0, np.pi, 200); axp.plot(0.5 + 0.5 * np.cos(th_), 0.5 * np.sin(th_), color="#777777", lw=0.8)
            bb = base_[base_.usable.map(b) & ~base_.minor_pulse.map(b)]; gg = fl[fl.usable.map(b) & ~fl.minor_pulse.map(b)]
            axp.plot(bb.g, bb.s, "o", ms=3, color=EVC["ref"], mec="none", label=f"baseline: {len(bb)} band-pulse values, {bb.item_id.nunique()} acquisitions"); axp.plot(gg.g, gg.s, "o", ms=3.5, color="#0072B2", mec="k", mew=0.3, label=f"this group: {len(gg)} band-pulse values, {gg.item_id.nunique()} acquisitions")
            for tau in (0.5, 1, 2, 4):
                w = 2 * np.pi * REP_RATE_MHZ / 1000 * tau; axp.plot(1 / (1 + w * w), w / (1 + w * w), "+", color="k", ms=5); axp.annotate(f"{tau} ns", (1 / (1 + w * w), w / (1 + w * w)), textcoords="offset points", xytext=(3, 4), fontsize=6)
            axp.set_xlim(0, 1.02); axp.set_ylim(0, 0.6); axp.set_aspect("equal"); axp.set_xlabel("g"); axp.set_ylabel("s"); pass; axp.set_title(f"Phasor of the fitted decays at {REP_RATE_MHZ:g} MHz (major pulses)\nblue = this group: {len(gg)} band-pulse values, {gg.item_id.nunique()} acquisitions\ngrey = baseline: {len(bb)} band-pulse values, {bb.item_id.nunique()} acquisitions", loc="left")
            # pooled decay of the expected detector, modal excitation configuration, with refit
            axd = fig.add_axes([0.58, 0.20, 0.36, 0.32]); note = ""
            fe = D.fe[D.fe.item_id.isin(items)]; exp_fe = fe[fe.is_expected_channel.map(b)] if not is_ref and fe.is_expected_channel.map(b).any() else fe
            if len(exp_fe):
                cfg = exp_fe.excitation_config.value_counts().index[0]; det_ = exp_fe.detector.value_counts().index[0]; band = exp_fe[exp_fe.detector == det_].band.iloc[0]
                def pooled(ids_, cfg_):
                    """Sum of the stored decay histograms over acquisitions, on the time bins common to all of them
                    (stored histograms differ by one trimmed bin between files, so bins are matched by time, not by row)."""
                    ser = []
                    for i in ids_:
                        chn = D.fe.flim_channel[(D.fe.item_id == i) & (D.fe.excitation_config == cfg_) & (D.fe.detector == det_)]      # its number can differ between images (known issue 574)
                        if not len(chn): continue
                        p = analysis_file(i, f"__flim_fit_ch{int(chn.iloc[0])}.csv")
                        if p:
                            d = rd(p); ser.append(pd.Series(d.counts.values.astype(float), index=np.round(d.t_ns.values.astype(float), 3)))
                    if not ser: return None, None, 0
                    m_ = pd.concat(ser, axis=1, join="inner").sort_index()
                    return m_.index.values.astype(float), m_.sum(axis=1).values, len(ser)
                t, tot, n = pooled(items, cfg); bids = base_.item_id.unique().tolist() if not is_ref else []
                tb, totb, nb = pooled(bids, cfg) if bids else (None, None, 0)
                if tot is not None: axd.semilogy(t, np.clip(tot / tot.max(), 1e-5, None), color="#0072B2", lw=1.2)
                if totb is not None: axd.semilogy(tb, np.clip(totb / totb.max(), 1e-5, None), color="#444444", lw=1.0)
                axd.set_xlabel(f"time in the {1000 / REP_RATE_MHZ:.4g}-ns period (ns)"); axd.set_ylabel("photons per bin, peak = 1")
                axd.set_title(f"Pooled decay, {band} nm band\nexcitation {cfg_txt(cfg)}\nblue = this group, {n} of {len(items)} acquisitions summed"
                              + (f"\ngrey = baseline, {nb} acquisitions summed" if totb is not None else "\nno baseline acquisition with this excitation"), loc="left")
                # No model is fitted to the pooled decay.  A re-fit of the bin-wise sum with lifetime.fit_two_pulse_channel()
                # was tried during development and gave a reduced chi-square far above 1 (the model does not describe the
                # summed histogram), so only the curves are drawn as a descriptive overlay.
            else: axd.set_axis_off()
            fig.text(0.07, 0.125, "The pooled decay is a descriptive overlay only (photons summed bin by bin on common time bins; no model is fitted to the sum).\nThe per-acquisition values in the upper panel are the result."
                     + ("\n" + FLIM_PAGE_NOTE if FLIM_PAGE_NOTE else ""), fontsize=6.5, va="top")
            save(pdf, fig); plt.close(fig)
        # ---------------- page 6: evidence classes versus references ----------------
        if not is_ref:
            page += 1; fig = newpage(title, page); fig.text(0.07, 0.955, "Images with evidence, by class, against the reference autofluorescence", fontsize=11, weight="bold")
            y = 0.915; rvv = rv[np.isfinite(rv)] if len(rv) else np.array([])
            head = (f"References: n = {len(rvv)} images" + (f", median {ename or em} signal {fnum(np.median(rvv))} {unit_txt}" if len(rvv) else "") + ".  Control tier of the images in this group: "
                    + ", ".join(f"{k_} ({v_} image{'s' if v_ != 1 else ''})" for k_, v_ in tiers.items()) + ".  "
                    + ("Each image may be compared in absolute values with references of its own kind; the ratios below pool single planes and stacks and are descriptive only." if absolute_ok and pooled_kinds else "Absolute comparison permitted." if absolute_ok else ("Settings differ for some or all images" if not tier_ok else "Not every image was compared in absolute values by the flags") + ": the ratio to the reference median is descriptive, not a calibrated fold change.") + ("  " + ex_note if ex_note else ""))
            hl = _tw.wrap(head, 118); fig.text(0.07, y, "\n".join(hl), fontsize=7.5, va="top", linespacing=1.25); y -= 0.0145 * len(hl) + 0.012
            # strip plot: expected-channel signal of every image, by evidence class, next to the references
            cats = [("ref", "references", rvv)] + [(c_, c_.split(" (")[0].replace(" evidence", "").replace("intensity flag only", "intensity only"), np.array([sig[i][0] for i in items if ev[i] == c_])) for c_ in EV + ["none"] + [NOT_ASSESSABLE] * (NOT_ASSESSABLE in ev.values())]
            cats = [(k_, ("no evidence" if k_ == "none" else n_), v_[np.isfinite(v_)]) for k_, n_, v_ in cats]
            if any(len(v_) for _, _, v_ in cats):
                axs_ = fig.add_axes([0.10, y - 0.215, 0.62, 0.185])
                for x_, (k_, n_, v_) in enumerate(cats):
                    if len(v_): axs_.plot(x_ + RNG.uniform(-0.13, 0.13, len(v_)), v_, "o", ms=4, color=EVC[k_], mec="k" if k_ != "ref" else EVC["ref"], mew=0.3 if k_ != "ref" else 0.8, mfc=EVC[k_] if (absolute_ok or k_ != "ref") else "none")
                    if len(v_) >= 2: axs_.plot([x_ - 0.22, x_ + 0.22], [np.median(v_)] * 2, color="k", lw=1)
                if len(rvv): axs_.axhline(rvv.max(), color="#555555", lw=0.7, ls="--"); axs_.annotate("reference maximum", (len(cats) - 0.45, rvv.max()), fontsize=6, va="bottom", ha="right", color="#555555")
                axs_.set_xticks(range(len(cats))); axs_.set_xticklabels([f"{n_}\n(n = {len(v_)})" for _, n_, v_ in cats]); axs_.set_xlim(-0.6, len(cats) - 0.4)
                axs_.set_ylabel(f"{ename or em}\nin-mask signal ({unit_ax})"); axs_.set_ylim(bottom=0); axs_.margins(y=0.12)
                axs_.set_title("One dot per image; bar = median (n >= 2)" + ("" if absolute_ok else "; open grey = references " + ("acquired with other settings" if not tier_ok else "not comparable with every image")), loc="left")
                y -= 0.27
            any_ev = False
            for cls in EV + ["none", NOT_ASSESSABLE]:
                ids_ = [i for i in items if ev[i] == cls]
                if cls in ("none", NOT_ASSESSABLE) and not ids_: continue
                v = np.array([sig[i][0] for i in ids_]); est, lo_, hi_, how = boot_ratio(v, rvv) if len(ids_) else (np.nan, np.nan, np.nan, "")
                name = "Not assessable (their signal is shown, and says nothing about the treatment)" if cls == NOT_ASSESSABLE else cls if cls != "none" else "No evidence (shown for contrast; not a flagged class)"
                need_ = 0.055 + (0.03 + 0.044 * min(len(ids_), 3) + (0.016 if len(ids_) > 3 else 0.0) if ids_ else 0.0)   # height of this class block
                if y - need_ < 0.125:                 # would run into the footnote: continue on a new page
                    save(pdf, fig); plt.close(fig); page += 1; fig = newpage(title, page)
                    fig.text(0.07, 0.955, "Images with evidence, by class, against the reference autofluorescence (continued)", fontsize=11, weight="bold"); y = 0.915
                fig.text(0.07, y, f"{name}: n = {len(ids_)}", fontsize=9, weight="bold", color=EVC.get(cls, "k"), va="top"); y -= 0.022
                if ids_:
                    nv = int(np.isfinite(v).sum())
                    any_ev = any_ev or cls in EV
                    txt = f"no signal given: the flags of these images rest on another channel than {ename or em}" if not np.isfinite(v).any() and set(ids_) <= set(other) else "no signal given: no value in the unit of this page for these images (see the cover page)" if not np.isfinite(v).any() else f"median signal {fnum(np.nanmedian(v))} {unit_txt}{'' if nv == len(v) else f' ({nv} of {len(v)} images have a value)'}; ratio of medians to references = {est:.3g}" + (f" (95 % interval {lo_:.3g} to {hi_:.3g}; {how})" if np.isfinite(lo_) else f" ({how})")
                    tl_ = _tw.wrap(txt, 120); fig.text(0.09, y, "\n".join(tl_), fontsize=7.5, va="top", linespacing=1.25); y -= 0.0135 * len(tl_) + 0.0065
                    cl_ = cls if cls != "none" else "no evidence (contrast class, not flagged)"; rec("ratio of median expected-channel signal to reference median", cl_, "estimate", est, nv, how + ("; single planes and stacks pooled, descriptive only" if pooled_kinds else "")); rec("ratio of median expected-channel signal to reference median", cl_, "95% CI low", lo_, nv); rec("ratio of median expected-channel signal to reference median", cl_, "95% CI high", hi_, nv)
                    if True:   # item lines for every class, including the contrast class, so the reason is visible
                        for i in ids_[:3]:
                            r = g[g.item_id == i].iloc[0]; fo = D.ifl.c1_fold_over_ctrl_max.get(i)
                            fig.text(0.09, y, (f"{i}  intensity: {r.intensity_flag}; mean = {fo:.3g} x the maximum of its own matched references (n = {int(D.ifl.n_control.get(i)) if pd.notna(D.ifl.n_control.get(i)) else 0})" if pd.notna(fo) else f"{i}  intensity: {r.intensity_flag}") + f"; both absolute criteria met: {'yes' if str(r.absolute_criteria_met).lower() == 'true' else 'not computed' if r.intensity_flag == NOT_ASSESSABLE else 'no'}", fontsize=6.5, va="top"); y -= 0.014
                            fig.text(0.11, y, f"visual {r.visual_score}: {str(r.visual_note)[:130]}", fontsize=6.5, va="top", color="#444444"); y -= 0.013
                            if isinstance(r.flim_flag, str): fig.text(0.11, y, f"FLIM: {r.flim_flag[:150]}", fontsize=6.5, va="top", color="#444444"); y -= 0.013
                            y -= 0.004
                        if len(ids_) > 3: fig.text(0.09, y, f"... and {len(ids_) - 3} more (listed in the item table on the last page and in treatment_flags.csv)", fontsize=6.5, va="top"); y -= 0.016
                else: fig.text(0.09, y, "no image in this class", fontsize=7.5, va="top", color="#555555"); y -= 0.02
                y -= 0.012
            foot_ = ("Class definitions (assigned after unblinding, post hoc). Intensity evidence: the pre-specified flag is 'above control' or 'candidate', or both absolute criteria (the mean above the limit of the matched references: their 95 % prediction limit from three on, the highest of them with fewer; the pixel fraction above that of every one) are met while the channel-ratio criterion is not. "
                     "Visual evidence: blinded score S (clear structured signal). The 'intensity' entry on each item line is the pre-specified flag, so an image can read 'not above control' and still sit in an intensity class. "
                     "The flag compares each image with its own geometry- and settings-matched reference subset (treatment_flags.csv, column control_items_used), which can be smaller than the full reference set plotted above; "
                     "an image can lie above the plotted reference maximum without meeting the criteria, and the reverse.")
            fig.text(0.07, 0.115, "\n".join(_tw.wrap(foot_, 150)), fontsize=6.5, va="top", color="#333333", linespacing=1.25)
            if not any_ev: fig.text(0.07, y, "No image of this group has intensity or visual evidence above the available references.\nThis is not evidence that the treatment failed: see the control tier and the limits on the cover page.", fontsize=8.5, va="top", weight="bold")
            save(pdf, fig); plt.close(fig)
        # ---------------- last page(s): item table ----------------
        CODE = {EV[0]: "I+V", EV[1]: "V", EV[2]: "I"}
        def table_head(fig):
            fig.text(0.07, 0.955, "Images in this group", fontsize=11, weight="bold")
            leg_ = ("class: I+V = intensity and visual evidence, V = visual evidence only, I = intensity flag only, - = no evidence, not assessable or reference image.  tier = control tier (defined on the cover page).  "
                    "n ref = matched reference images used for the intensity flag.  visual = blinded score (S clear structured signal, S? possible, A autofluorescence-like, N none, U unassessable).")
            fig.text(0.07, 0.937, "\n".join(_tw.wrap(leg_, 140)), fontsize=6.5, va="top", linespacing=1.25)
            fig.text(0.07, 0.905, f"{'item':8} {'class':5} {'tier':5} {'n ref':5} {'intensity flag':20} {'visual':6} image name", fontsize=6, family="monospace", va="top", weight="bold")
            return 0.892
        page += 1; fig = newpage(title, page); y = table_head(fig)
        for _, r in g.sort_values("item_id").iterrows():
            if y < 0.06:   # continue on a new page instead of dropping rows
                save(pdf, fig); plt.close(fig); page += 1; fig = newpage(title, page); y = table_head(fig)
            nr = D.ifl.n_control.get(r.item_id); t_ = str(r.control_tier)[:2].strip() if isinstance(r.control_tier, str) else "-"
            fig.text(0.07, y, f"{r.item_id:8} {CODE.get(ev.get(r.item_id), '-'):5} {t_:5} {('' if pd.isna(nr) else str(int(nr))):5} {str(r.intensity_flag)[:20]:20} {(str(r.visual_score) if pd.notna(r.visual_score) else '-')[:6]:6} {str(r.image_name)[:90]}", fontsize=6, family="monospace", va="top"); y -= 0.0125
            if isinstance(r.flim_flag, str):
                fig.text(0.07, y, f"{'':8} FLIM: {r.flim_flag[:125]}", fontsize=6, family="monospace", va="top", color="#444444"); y -= 0.0125
        save(pdf, fig); plt.close(fig)
    _prov.embed_pdf(base + ".pdf", "lmproc", "qc.avg-build")   # incremental update, pages untouched
    out = pd.DataFrame(rows); out["credit"] = CREDIT; out.to_csv(base + ".csv", index=False)
    if own_name: LEFT_CODED.extend(with_a_code(session, file))      # only now: the new document is there
    return dict(pdf=base + ".pdf", csv=base + ".csv", n=len(g), pages=page, refs=len(refs), absolute_ok=absolute_ok, flim=int(len(D.pl[D.pl.item_id.isin(items)]) > 0))

def not_as_compared(ifl, items, sig, rsig, units_cps, two_ways):
    """The images of a document whose plotted value, or the largest plotted value of their references, is not the one from which
    the intensity flag was computed (a flag in grey values is compared in grey values). References that the flags compared in two
    ways, and images without an exposure time, are named on the cover."""
    out = []
    for i in items:
        r = ifl.loc[i]
        if pd.isna(r.item_mask_bgsub_mean) or pd.notna(r.inherited_from): continue
        grey = units_cps and not str(r.signal_units).startswith("counts per")
        val = lambda q, s: s[0] * exposure(q, s[1]) if grey else s[0]
        rs = [q for q in str(r.control_items_used).split(";") if q.strip()]; rv = [val(q, rsig[q]) for q in rs]
        if np.isfinite(sig[i][0]) and not np.isclose(val(i, sig[i]), r.item_mask_bgsub_mean, rtol=1e-6): out.append(i)
        elif np.isfinite(rv).all() and not set(rs) & set(two_ways) and not np.isclose(max(rv), r.ctrl_max_mask_bgsub_mean, rtol=1e-6): out.append(i)
    return out

LEFT = []                # documents of an earlier run whose name now belongs to several groups
LEFT_CODED = []          # documents of an earlier run with a code in the name, which the group does not have any more
LEFT_OTHER = []          # documents in the folders of these sessions that are of no group of these tables, and of none of the other lists
LEFT_SKIPPED = []        # documents of an earlier run of groups that have no assessable image now
LEFT_UNDATED = []        # documents of 1.4.0 or earlier of images without a date (nan__...); they are called date-not-recorded__... now
UNEQUAL = []             # items of which verify_against_flags() found another value than the flag was computed from

def verify_against_flags():
    """Self-check: the per-image signal and the reference maximum that this script reads must equal the values the
    intensity flags were computed from (intensity_flags.csv: item_mask_bgsub_mean, ctrl_max_mask_bgsub_mean).
    build() compares the values of each document with them once more (not_as_compared).
    Returns (n items checked, n item values equal, n reference maxima equal)."""
    global D
    if D is None: D = Data()
    UNEQUAL.clear()
    I = D.ifl[D.ifl.item_mask_bgsub_mean.notna() & D.ifl.inherited_from.isna()]; n = ok_v = ok_r = 0
    for item, r in I.iterrows():
        cps = str(r.signal_units).startswith("counts per"); t = D.tf[D.tf.item_id == item].iloc[0]
        em = str(t.expected_colour).split(";")[0] if isinstance(t.expected_colour, str) else None
        nm = r.expected_channel_name.split(";")[0] if isinstance(r.expected_channel_name, str) else None
        v = exp_signal(item, cps, em, nm, r.population_item if isinstance(r.population_item, str) else "mip", flag_channel(item))[0]
        rs = [exp_signal(q, cps, em, nm, r.population_reference if isinstance(r.population_reference, str) else "mip", D.refch.get(r.group_id, {}).get(q))[0] for q in str(r.control_items_used).split(";")] if isinstance(r.control_items_used, str) else []
        a, b_ = bool(np.isclose(v, r.item_mask_bgsub_mean, rtol=1e-6)), bool(rs and np.isclose(np.nanmax(rs), r.ctrl_max_mask_bgsub_mean, rtol=1e-6))
        n += 1; ok_v += a; ok_r += b_
        if not (a and b_): UNEQUAL.append(item)
    return n, ok_v, ok_r

def all_groups():
    global D
    if D is None: D = Data()
    def of(roles, label, is_ref):                 # one group per sampling date and organism, as METHODS.md says (up to 1.4.0 the first of each was named)
        k = ["session_folder", "ch_family", label, "doc_date", "doc_organism"]
        return D.ind[D.ind.item_role.isin(roles)].groupby(k).size().reset_index()[k].set_axis(["session_folder", "ch_family", "label", "acq_date", "organism"], axis=1).assign(is_ref=is_ref)
    a = pd.concat([of(["treated"], "treatment", False).assign(positive=False), of(["reference"], "reference_class", True).assign(positive=False),
                   of(["positive control"], "reference_class", False).assign(positive=True)], ignore_index=True)      # positive controls take the comparison pages
    # The name of the document. Groups of one session folder that would get the same one (names that differ only in signs, in letters
    # that a file name does not keep, after 48 characters or in capital letters; two organisms) each get a CRC-32 of the whole group.
    # A date that a spreadsheet wrote with / would be a folder (known issue 578); validate names it.
    n = a.acq_date.astype(str).str.replace(r'[\\/:*?"<>|\s]+', "-", regex=True) + "__" + a.ch_family.map(slug) + "__" + a.label.map(slug)
    same = (a.session_folder.astype(str) + "/" + n).str.lower().duplicated(keep=False)
    k = ["ch_family", "label", "acq_date", "organism", "is_ref"]; twice = a.duplicated(["session_folder", *k], keep=False) & a.positive      # a treatment with the name of the class
    crc = ["-%08x" % zlib.crc32("|".join([*map(str, q), *["positive control"] * t]).encode()) for q, t in zip(a[k].itertuples(index=False), twice)]
    a["file"] = [f"{x}{c if s else ''}__analysis_AVG" for x, c, s in zip(n, crc, same)]
    return a[["session_folder", "ch_family", "label", "is_ref", "acq_date", "organism", "file", "positive"]]

def row_of(q, r=None) -> dict:
    """The row of avg_build_log.csv of a group of all_groups(), with the result of build()."""
    row = dict(session=q.session_folder, family=q.ch_family, label=q.label, is_ref=bool(q.is_ref), sampling_date=getattr(q, "acq_date", ""), group_organism=getattr(q, "organism", ""),
               positive_control=bool(getattr(q, "positive", False)))
    if r: row.update(status="ok", n_images=r["n"], n_references=r["refs"], pages=r["pages"], absolute_ok=r["absolute_ok"], flim=r["flim"], layout_issues=len(LAYOUT_ISSUES),
                     layout_detail=" || ".join(f"{a_}: {b_}" for _, a_, b_ in LAYOUT_ISSUES[:6]), pdf=os.path.relpath(r["pdf"], ROOT), csv=os.path.relpath(r["csv"], ROOT))
    return row

LOG_KEY = ["session", "family", "label", "is_ref", "sampling_date", "group_organism", "positive_control"]

def key_of(cells) -> tuple:
    """The cells LOG_KEY of a group, the same for a log that a spreadsheet program saved: FALSE for False, 1/31/2000 for 2000-01-31 (known issue 653). The
    names stay as they are: two that Python reads as one number are two groups (known issue 659)."""
    from lmproc.qc.guards import plain
    return tuple("" if pd.isna(v) else plain(v, "acq_date") if c == "sampling_date" else plain(v, c) if c in ("is_ref", "positive_control") else str(v).strip() for c, v in zip(LOG_KEY, cells))

def log_again(rows) -> None:
    """Put the rows of the groups that avg-build --group built in the place of theirs in avg_build_log.csv, when a whole run has written one."""
    p = os.path.join(QC, "averages", "avg_build_log.csv")
    if not rows or not os.path.exists(p): return
    L = pd.read_csv(p, dtype=object)
    if not {*LOG_KEY, "made_of"} <= set(L): return                          # of an earlier version: avg-summary asks for a whole run
    new = pd.DataFrame(rows).assign(credit=CREDIT); of = lambda t: [key_of(r) for r in t[LOG_KEY].itertuples(index=False, name=None)]
    L = L[[k not in set(of(new)) for k in of(L)]]
    pd.concat([L, new.astype(object)], ignore_index=True).to_csv(p, index=False)

def documents_left_out() -> str:
    """Why the documents of avg-build are not of the tables as they are now, as a text that begins with "refused", or "" (known issue 621)."""
    global D
    if D is None: D = Data()
    p = os.path.join(QC, "averages", "avg_build_log.csv")
    if not os.path.exists(p): return f"refused: {p} is missing: run avg-build first"
    L = pd.read_csv(p, dtype=object)
    if "made_of" not in L or not set(LOG_KEY) <= set(L):
        print("note: avg_build_log.csv was written by 1.4.2 or earlier, so it cannot be seen whether the documents are of these tables"); return ""
    of = lambda t: " / ".join(key_of(t)); L = L[L.session != "(not recorded)"]
    was = {of(k): v for *k, v in L[[*LOG_KEY, "made_of"]].itertuples(index=False, name=None)}     # a group that was not built (ERROR) has none: it is named elsewhere
    now = {of([row_of(q)[c] for c in LOG_KEY]): made_of(q) for q in all_groups().itertuples(index=False)}
    short = lambda k: " / ".join(k.split(" / ")[:3])
    say = [f"{what}: {'; '.join(short(k) for k in v[:6])}{'; ...' if len(v) > 6 else ''}" for what, v in
           (("changed", [k for k in now if isinstance(was.get(k), str) and was[k] != now[k]]), ("without a document", [k for k in now if k not in was]), ("no longer there", [k for k, v in was.items() if k not in now and isinstance(v, str)])) if v]
    return f"refused: the documents of avg-build are of tables of before, for these groups: {' | '.join(say)}. Run avg-build again" if say else ""

def run_all(log_path=None):
    """Build every group, write the log (one row per group) and return it as a DataFrame."""
    log_path = log_path or os.path.join(QC, "averages", "avg_build_log.csv"); log = []
    groups = all_groups()
    lost = [] if D is None else D.ind[D.ind.session_folder.isna() & D.ind.item_role.isin(["treated", "reference", "positive control"])]
    if len(lost):        # their documents have no folder to go to: up to 1.4.0 these images were left out without a message
        log.append(dict(session="(not recorded)", family="", label="", is_ref=False, seconds=0.0,
                        status="ERROR: session_folder of table 04 is empty: " + ", ".join(lost.item_id.astype(str))[:300]))
        pd.DataFrame(log).assign(credit=CREDIT).to_csv(log_path, index=False)
    for q in groups.itertuples(index=False):
        t0 = time.time(); LAYOUT_ISSUES.clear(); before = dict(NO_BAR); NO_BAR.clear(); row = row_of(q)
        try:
            r = build(*q)
            if r is None:
                row.update(status="skipped: no assessable independent image")
                plain = f"{q.acq_date}__{slug(q.ch_family)}__{slug(q.label)}__analysis_AVG"      # its name now, without the code, and in 1.4.0 without a date
                if q.file == plain: LEFT_SKIPPED.extend(with_a_code(q.session_folder, plain))
                for name in dict.fromkeys((q.file, plain, plain.replace("date-not-recorded", "nan", 1))):
                    was = os.path.join(q.session_folder, "analysis_AVG", name + ".pdf")
                    if os.path.exists(os.path.join(ROOT, was)): LEFT_SKIPPED.append(was)
            else: row = row_of(q, r)
            if D is not None: row["made_of"] = made_of(q)
        except Exception as e: row.update(status="ERROR: " + repr(e)[:200], trace=traceback.format_exc()[-600:])
        row["seconds"] = round(time.time() - t0, 1); log.append(row)
        if NO_BAR: row["no_scale_bar"] = "; ".join(f"{i}: {why}" for i, why in NO_BAR.items())
        NO_BAR.update(before)
        pd.DataFrame(log).assign(credit=CREDIT).to_csv(log_path, index=False)
    # a treatment, date or organism that was corrected gives the document another name, and the one of the old name stays (known issue 480)
    ours = {os.path.normcase(os.path.join(str(s_), "analysis_AVG", f"{f}.pdf")) for s_, f in zip(groups.session_folder, groups.get("file", ()))}
    told = {os.path.normcase(p) for p in LEFT + LEFT_CODED + LEFT_UNDATED + LEFT_SKIPPED}
    for session in sorted({str(s_) for s_ in D.tf.session_folder.dropna()}) if D is not None else ():
        for p in sorted(glob.glob(os.path.join(glob.escape(os.path.join(ROOT, session)), "analysis_AVG", "*__analysis_AVG.pdf"))):
            p = os.path.relpath(p, ROOT)
            if os.path.normcase(p) not in ours | told: LEFT_OTHER.append(p)
    return pd.DataFrame(log)

def configure(cfg: dict) -> None:
    """Seed, display names and report notes from the configuration (section averages of lmproc.qc.config)."""
    global SEED, ORG_NAME, FAM_NAME, CHI2_OK, REP_RATE_MHZ, MINOR_PULSE, VISUAL_NOTE, FLIM_PAGE_NOTE, FOOTER_NOTE
    a = cfg["averages"]
    SEED = None if a["seed"] is None else int(a["seed"])
    ORG_NAME = {str(k): v for k, v in a["organism_names"].items()}; FAM_NAME = dict(a["family_names"]); CHI2_OK = tuple(cfg["flim"]["chi2_ok"]); REP_RATE_MHZ, MINOR_PULSE = float(cfg["flim"]["rep_rate_mhz"]), float(cfg["flim"]["minor_pulse_fraction"])
    VISUAL_NOTE = a["visual_score_note"]; FLIM_PAGE_NOTE = a["flim_page_note"] or ""; FOOTER_NOTE = a["footer_note"] or ""


def set_paths(qc: str, root: str) -> None:
    """QC folder and the folder that holds the session folders (outputs go to <root>/<session>/analysis_AVG)."""
    global QC, ROOT, D
    QC, ROOT, D = qc, root, None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m lmproc.qc avg-build", allow_abbrev=False, description="Averaged analysis per sampling date x instrument family x treatment.")
    ap.add_argument("--qc", required=True, help="QC folder")
    ap.add_argument("--root", required=True, help="folder that holds the session folders (lmproc analysis/ tables; analysis_AVG/ is written there)")
    ap.add_argument("--config", default=None, help="YAML configuration (averages.seed is required)")
    ap.add_argument("--group", nargs=3, metavar=("SESSION", "FAMILY", "LABEL"), help="build one group only")
    ap.add_argument("--reference", action="store_true", help="with --group: LABEL is a reference class, not a treatment")
    a = ap.parse_args(argv)
    from lmproc.qc.config import load_config, require
    cfg = load_config(a.config); require(cfg, "averages.seed"); configure(cfg)
    from lmproc.qc.guards import intensity_hard_checks, refuse_inside_repository
    refuse_inside_repository({"--qc (output <qc>/averages)": a.qc,
                              "--root (output <root>/<session>/analysis_AVG)": a.root})
    refusal, note = intensity_hard_checks(os.path.join(a.qc, "intensity"))
    if refusal:
        print(refusal, file=sys.stderr); return 1
    print(note)
    from lmproc.qc.averages_thumbnails import steps_left_out
    from lmproc.qc.guards import consolidate_left_out
    if why := consolidate_left_out(a.qc) or steps_left_out(a.qc):
        print(why, file=sys.stderr); return 1
    set_paths(a.qc, a.root)
    n, okv, okr = verify_against_flags(); print(f"self-check against intensity_flags.csv: {okv}/{n} image values and {okr}/{n} reference maxima equal")
    if okv != n or okr != n: sys.exit("self-check failed: the plotted signal is not the quantity the flags were computed from: " + ", ".join(UNEQUAL))
    if D is not None: print("the documents name the acquisition families (averages.family_names): " + "; ".join(f"{f} = {FAM_NAME.get(f, f)}" for f in sorted(D.ind.ch_family.dropna().astype(str).unique())))
    LEFT.clear(); LEFT_CODED.clear(); LEFT_UNDATED.clear(); LEFT_SKIPPED.clear(); LEFT_OTHER.clear(); NO_BAR.clear()
    if a.group:
        built = []
        for q in [q for q in all_groups().itertuples(index=False) if (str(q[0]), str(q[1]), str(q[2]), bool(q[3])) == (*a.group, a.reference)] or [(*a.group, a.reference)]:      # one document per sampling date and organism
            LAYOUT_ISSUES.clear(); t0 = time.time(); r = build(*q); print(r, "| layout issues:", LAYOUT_ISSUES)
            if r and len(q) > 4: built.append(dict(row_of(q, r), made_of=made_of(q), seconds=round(time.time() - t0, 1)))
        log_again(built)
    L = None if a.group else run_all()
    if LEFT: print("NOTE: documents of an earlier run whose name belongs to several groups (the new ones have a code in the name). Delete them, and the .csv beside each: " + "; ".join(dict.fromkeys(LEFT)))
    if LEFT_CODED: print("NOTE: documents whose name ends in a code of eight characters, and that are of no group of these tables: of an earlier run in which several groups had the same name, or of a "
                         "treatment whose own name ends like that. Look at the title on their first page, and delete those of the earlier run and the .csv beside each: " + "; ".join(dict.fromkeys(LEFT_CODED)))
    if LEFT_UNDATED: print("NOTE: documents of 1.4.0 or earlier whose name begins with nan__ (now date-not-recorded__). Their numbers and scale bars can be wrong ones. Delete them, and the .csv beside each: " + "; ".join(dict.fromkeys(LEFT_UNDATED)))
    if LEFT_SKIPPED: print("NOTE: documents of an earlier run of groups without an assessable image now. Delete them, and the .csv beside each: " + "; ".join(dict.fromkeys(LEFT_SKIPPED)))
    if LEFT_OTHER: print("NOTE: documents that are of no group of these tables: of an earlier run, before a treatment, date, organism or family was corrected, or of another study with the same --root. "
                         "Delete those of the earlier run, and the .csv beside each: " + "; ".join(LEFT_OTHER))
    say_no_bar()
    if L is not None:
        print(len(L), "groups |", L.status.str.slice(0, 12).value_counts().to_dict(), "| groups with layout issues:", int((L.get("layout_issues", pd.Series(dtype=float)).fillna(0) > 0).sum()))
        bad = L[L.status.astype(str).str.startswith("ERROR")] if len(L) else L
        if len(bad):
            print(f"FAILED: {len(bad)} group(s) not built (avg_build_log.csv): " + "; ".join(
                f"{r.session} / {r.family} / {r.label}: {r.status}" for r in bad.itertuples()), file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
