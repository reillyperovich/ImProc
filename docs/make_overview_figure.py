# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Overview figure (graphical abstract) for the ImProc landing page.

Purpose
    Draws one figure that shows, left to right, which instruments and files ImProc reads,
    which named steps of each arm (lmproc, emproc) process them, and what each arm writes,
    with the guarantees shared by both arms and the steps that are planned but not built.

Inputs
    None. Every label below is copied from the arms' own documentation (lmproc/README.md,
    emproc/vem/README.md, docs/emproc/sem/README.md, the HANDOVER files, docs/INSTRUMENTS.md).
    When a step is added, renamed or removed, edit the lists in section 1 and re-run.

Outputs
    docs/figures/improc_overview.svg and docs/figures/improc_overview.png (300 dpi),
    written under the repository root (``--outdir`` changes the folder).

Run
    python docs/make_overview_figure.py            # from the repository root
    python docs/make_overview_figure.py --outdir <folder>
    Needs only matplotlib (any 3.x). Exit code 1 if any two labels overlap (checked on the
    rendered figure), 0 otherwise.

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import pathlib
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyBboxPatch, Polygon, Rectangle, Circle  # noqa: E402

# ---------------------------------------------------------------------------------------------
# 1. Content (copied from the arms' documentation; keep in step with it)
# ---------------------------------------------------------------------------------------------
LM_PIPELINE = ["catalog", "convert", "render", "analyse", "report"]          # python -m lmproc
LM_QC = ("lmproc.qc  (14 steps)", "validate · intensity metrics and flags · duplicates ·\n"
         "FLIM flags · blinded review sheets · averages · references")
LM_TOOLS = "tools: qa_full_run · crosscheck_lif"
EM_FILES = ["inventory", "mrc", "truez"]                                          # acquisition files
EM_SESSION = ["session-index", "session-read", "export-compare",
              "morpho", "traced", "versions", "mesh"]                             # segmentation session
EM_MACRO = "Dragonfly export macro (macros/emproc)"
SEM_STEPS = ["catalog", "convert", "render", "analyse", "report"]               # python -m emproc.sem
SEM_NOTE = "vendor by signature · SHA-256 and pixel duplicates · annotated / _raw twins · burned-in data bars"
EM_PLANNED = "planned: register · resample · denoise / denoise-eval · segment / evaluate"
# Both items once listed here (integrity manifest, installable package) shipped in 1.0.0.
LM_PLANNED = "every run: SHA-256 manifest of its outputs"

LM_INPUTS = [("Evident IXplore SpinSR", "spinning-disk confocal · cellSens .vsi / .ets"),
             ("Leica Stellaris 8 DIVE", "confocal · multiphoton · FLIM · LAS X .lif"),
             # Only these extensions, with .vsi and .lif above, are converted (lmproc/catalog.py VENDOR_EXT); a file
             # with any other extension is not converted, so "any format Bio-Formats reads" said more than the code does.
             ("other vendor files", ".oif / .oib · .oir · .czi · .nd2 · .lsm · .ims, via Bio-Formats")]
EM_INPUTS = [("Zeiss Crossbeam 350 FIB-SEM", "aligned .mrc volumes · depth-resampling sidecar"),
             ("Dragonfly", ".ORSSession sessions · exports · STL meshes")]
SEM_INPUTS = [("Zeiss Crossbeam 350 · SmartSEM", "single micrographs · TIFF tag 34118 (CZ_SEM)"),
              ("Hitachi SU8700 FE-SEM", "image + [SemImageFile] sidecar")]
LM_OUTPUTS = ["OME-TIFF, lossless: every plane SHA-256 checked\n(tifffile + Bio-Formats); all vendor metadata kept",
              "PNGs with a calibrated scale bar",
              "intensity · spectral · FLIM (fits, phasor) tables + PDFs",
              "run reports + generated methods paragraph"]
EM_OUTPUTS = ["header, slice-spacing and noise tables",
              "decoded images and labels, validated;\nvoxel-for-voxel check against Dragonfly exports",
              "morphometrics: volumes, components,\nmarching-cubes surface areas",
              "traced-slice, version and mesh tables"]
# docs/emproc/sem/WORKFLOW.md: on a calibration mismatch (pixel size x columns against the stored field width,
# above 0.5 %) the default `refuse` passes no pixel size on and draws no scale bar, unless the configuration names
# the value to use (catalog.on_calibration_mismatch). The outputs say so instead of promising both unconditionally.
SEM_OUTPUTS = ["OME-TIFF, lossless: every vendor key; pixel size only\nif the field width agrees or a value is configured;\nread back: pixel SHA-256 and OME structure checked",
               "PNGs with a scale bar from the metadata;\nnone on an unresolved calibration mismatch",
               "image quality: histogram, saturation, noise,\nsharpness, row stripes, drift",
               "report + generated methods paragraph"]
GUARANTEES = ["sources opened read-only", "outputs refused inside the repository",
              "voxel / pixel size from the file, never assumed",
              "offline tests on synthetic data", "pinned environment per arm + lock file"]
COMMANDS = ["python -m lmproc --config <pipeline.yaml> --steps <names>",
            "python -m lmproc.qc <step> --qc <qc folder>",
            "python -m emproc.vem --config <pipeline.yaml> --steps <names>",
            "python -m emproc.sem --config <pipeline.yaml> --steps <names>"]

# ---------------------------------------------------------------------------------------------
# 2. Style: three hues, one per arm, threaded through inputs, steps and outputs (Okabe-Ito based)
# ---------------------------------------------------------------------------------------------
LM = "#0072B2"       # light microscopy (Okabe-Ito blue)
EM = "#A8517F"       # electron microscopy (darkened Okabe-Ito reddish purple; white text >= 4.5:1)
SEM = "#00785A"      # 2D scanning EM (darkened Okabe-Ito bluish green; white text >= 4.5:1)
LM_T, EM_T, SEM_T = "#E3EFF8", "#F5E6EE", "#E0F2EC"   # light tints of the same hues for panels
GREY, DARK = "#6B6B6B", "#222222"
F_BASE, F_SMALL, F_TICK = 9, 8, 7   # three-size ladder (pt) at 250 mm width
W_MM, H_MM = 250, 202   # 202 (was 198): two more output lines in the SEmProc lane (1.2.0)


def box(ax, x, y, w, h, fc, ec="none", lw=0.8, ls="-", r=0.6, z=1):
    """Rounded rectangle in data units (millimetres)."""
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={r}",
                                fc=fc, ec=ec, lw=lw, ls=ls, zorder=z))


def arrow(ax, x0, y0, x1, y1, c=GREY, lw=0.9):
    ax.annotate("", xy=(x1, y1), xytext=(x0, y0),
                arrowprops=dict(arrowstyle="-|>", color=c, lw=lw, mutation_scale=7,
                                shrinkA=0, shrinkB=0), zorder=3)


def text(ax, x, y, s, size=F_SMALL, **kw):
    kw.setdefault("ha", "left"); kw.setdefault("va", "center"); kw.setdefault("color", DARK)
    return ax.text(x, y, s, fontsize=size, zorder=5, **kw)


def icon_lm(ax, x, y, c):
    """Pictogram of a light microscope: objective, excitation cone, specimen."""
    ax.add_patch(Rectangle((x - 1.6, y + 1.2), 3.2, 3.0, fc=c, ec="none", zorder=4))
    ax.add_patch(Polygon([(x - 1.0, y + 1.2), (x + 1.0, y + 1.2), (x + 0.5, y + 0.2),
                          (x - 0.5, y + 0.2)], fc=c, ec="none", zorder=4))
    ax.add_patch(Polygon([(x - 0.5, y + 0.2), (x + 0.5, y + 0.2), (x, y - 1.4)],
                         fc="#56B4E9", ec="none", alpha=0.8, zorder=4))
    ax.add_patch(Rectangle((x - 2.2, y - 2.0), 4.4, 0.6, fc=GREY, ec="none", zorder=4))


def icon_em(ax, x, y, c):
    """Pictogram of a FIB-SEM: vertical electron column, tilted ion column, block face."""
    ax.add_patch(Rectangle((x - 1.6, y + 0.6), 1.6, 3.6, fc=c, ec="none", zorder=4))
    ax.add_patch(Polygon([(x + 0.4, y + 3.9), (x + 1.9, y + 4.6), (x + 1.0, y + 0.9),
                          (x + 0.1, y + 0.9)], fc=GREY, ec="none", zorder=4))
    ax.plot([x - 0.8, x - 0.3], [y + 0.6, y - 1.1], color="#56B4E9", lw=1.0, zorder=4)
    ax.plot([x + 0.55, x - 0.2], [y + 0.9, y - 1.1], color="#E69F00", lw=1.0, zorder=4)
    for k in range(4):
        ax.add_patch(Rectangle((x - 2.2 + 0.0 * k, y - 2.0 + 0.0), 4.4, 0.9, fc="#D9D9D9",
                               ec=GREY, lw=0.4, zorder=3))


def chip(ax, r, x, y, s, fc, h=5.4, pad=1.6, size=F_SMALL):
    """Filled step chip whose width follows the rendered width of its label; returns right edge."""
    t = text(ax, x + pad, y, s, size=size, color="white", weight="bold")
    bb = t.get_window_extent(r).transformed(ax.transData.inverted())
    w = (bb.x1 - bb.x0) + 2 * pad
    box(ax, x, y - h / 2, w, h, fc, r=0.8)
    return x + w


def right_of(ax, r, t):
    return t.get_window_extent(r).transformed(ax.transData.inverted()).x1


def draw(outdir: pathlib.Path) -> int:
    plt.rcParams.update({"font.family": "DejaVu Sans", "svg.fonttype": "path"})
    fig = plt.figure(figsize=(W_MM / 25.4, H_MM / 25.4))
    ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, W_MM); ax.set_ylim(0, H_MM); ax.axis("off")
    r = fig.canvas.get_renderer()
    X_IN, X_ST, X_OUT = 4, 84, 178          # column starts (mm)
    gap = 2.2

    text(ax, 4, H_MM - 6, "ImProc", size=F_BASE + 4, weight="bold")
    text(ax, 30, H_MM - 6, "checked, repeatable processing of light- and electron-microscopy files, "
         "from vendor formats to verified open outputs", size=F_BASE, color=GREY)
    for x, s in [(X_IN, "Instruments and files"), (X_ST, "Named steps"),
                 (X_OUT, "Writes (outside the repository)")]:
        text(ax, x, H_MM - 15, s, size=F_BASE, weight="bold")

    def outputs(items, y0, c):
        yo = y0
        for s in items:
            ax.add_patch(Circle((X_OUT + 1.0, yo), 1.0, fc=c, ec="none", zorder=4))
            n = s.count("\n")
            text(ax, X_OUT + 3.4, yo - n * 1.9, s, size=F_TICK, linespacing=1.2, va="center")
            yo -= 7.5 + n * 4.0

    def inputs(items, y0, icons, c):
        yy = y0
        for (name, sub), ic in zip(items, icons):
            if ic: ic(ax, 9, yy - 0.6, c)
            text(ax, 15, yy + 1.4, name, size=F_SMALL, weight="bold")
            text(ax, 15, yy - 2.6, sub, size=F_TICK, color=GREY)
            yy -= 12

    # ---------------- light-microscopy lane ----------------
    top = H_MM - 19; h1 = 50
    box(ax, 2, top - h1, W_MM - 4, h1, LM_T, r=1.4, z=0)
    t = text(ax, 4, top - 3.4, "lmproc", size=F_BASE + 1, weight="bold", color=LM, family="DejaVu Sans Mono")
    text(ax, right_of(ax, r, t) + 2, top - 3.4, "LmProc · light microscopy", size=F_BASE, weight="bold", color=LM)
    inputs(LM_INPUTS, top - 12, [icon_lm, icon_lm, None], LM)
    y = top - 12
    x = X_ST
    for i, s in enumerate(LM_PIPELINE):
        x2 = chip(ax, r, x, y, s, LM)
        if i < len(LM_PIPELINE) - 1:
            arrow(ax, x2 + 0.2, y, x2 + gap - 0.2, y)
        x = x2 + gap
    x_end = x - gap
    arrow(ax, X_ST - 10, y, X_ST - 1.0, y, c=LM)
    arrow(ax, x_end + 1.0, y, X_OUT - 2.5, y, c=LM)
    # QC sub-package
    qy = y - 9.5
    box(ax, X_ST, qy - 10.8, x_end - X_ST, 10.8, "white", ec=LM, lw=0.9, r=0.8)
    arrow(ax, X_ST + 20, y - 2.8, X_ST + 20, qy + 0.1, c=LM)
    text(ax, X_ST + 1.8, qy - 2.8, LM_QC[0], size=F_SMALL, weight="bold", color=LM, family="DejaVu Sans Mono")
    text(ax, X_ST + 1.8, qy - 7.4, LM_QC[1], size=F_TICK, linespacing=1.2)
    text(ax, X_ST + 1.8, qy - 15.0, LM_TOOLS, size=F_TICK)
    text(ax, X_ST + 1.8, qy - 20.5, LM_PLANNED, size=F_TICK, color=GREY, style="italic")
    text(ax, 4, top - h1 + 4.0, COMMANDS[0] + "      " + COMMANDS[1], size=F_TICK,
         family="DejaVu Sans Mono", color=LM)
    outputs(LM_OUTPUTS, top - 10, LM)

    # ---------------- electron-microscopy lane ----------------
    top2 = top - h1 - 4; h2 = 56
    box(ax, 2, top2 - h2, W_MM - 4, h2, EM_T, r=1.4, z=0)
    t = text(ax, 4, top2 - 3.4, "emproc.vem", size=F_BASE + 1, weight="bold", color=EM, family="DejaVu Sans Mono")
    text(ax, right_of(ax, r, t) + 2, top2 - 3.4, "vEmProc · volume electron microscopy", size=F_BASE, weight="bold", color=EM)
    inputs(EM_INPUTS, top2 - 12, [icon_em, icon_lm_free], EM)
    y1 = top2 - 12
    text(ax, X_ST, y1 + 5.0, "acquisition files", size=F_TICK, color=GREY)
    x = X_ST
    for s in EM_FILES:
        x = chip(ax, r, x, y1, s, EM) + gap
    xe1 = x - gap
    y2 = y1 - 13
    text(ax, X_ST, y2 + 5.0, "segmentation session", size=F_TICK, color=GREY)
    x = X_ST; xe2 = X_ST; row = 0
    for s in EM_SESSION:
        if s == "morpho":
            x = X_ST; row = 1
        x = chip(ax, r, x, y2 - row * 7.6, s, EM) + gap
        xe2 = max(xe2, x - gap)
    arrow(ax, X_ST - 10, y1, X_ST - 1.0, y1, c=EM)
    arrow(ax, X_ST - 10, y2, X_ST - 1.0, y2, c=EM)
    xr = max(xe1, xe2)
    arrow(ax, xe1 + 1.0, y1, X_OUT - 2.5, y1, c=EM)
    arrow(ax, xe2 + 1.0, y2 - 3.8, X_OUT - 2.5, y2 - 3.8, c=EM)
    text(ax, X_ST, y2 - 15.0, EM_MACRO, size=F_TICK)
    t = text(ax, X_ST + 1.6, y2 - 21.0, EM_PLANNED, size=F_TICK, color=GREY, style="italic")
    text(ax, 4, top2 - h2 + 4.0, COMMANDS[2], size=F_TICK, family="DejaVu Sans Mono", color=EM)
    box(ax, X_ST, y2 - 24.0, right_of(ax, r, t) - X_ST + 1.6, 6.0, "none", ec=EM, lw=0.8,
        ls=(0, (3, 2)), r=0.8)
    outputs(EM_OUTPUTS, top2 - 10, EM)

    # ---------------- 2D scanning-EM lane ----------------
    top3 = top2 - h2 - 4; h3 = 52
    box(ax, 2, top3 - h3, W_MM - 4, h3, SEM_T, r=1.4, z=0)
    t = text(ax, 4, top3 - 3.4, "emproc.sem", size=F_BASE + 1, weight="bold", color=SEM, family="DejaVu Sans Mono")
    text(ax, right_of(ax, r, t) + 2, top3 - 3.4, "SEmProc · 2D scanning electron microscopy", size=F_BASE, weight="bold", color=SEM)
    inputs(SEM_INPUTS, top3 - 12, [icon_sem, icon_sem], SEM)
    y = top3 - 12; x = X_ST
    for i, s_ in enumerate(SEM_STEPS):
        x2 = chip(ax, r, x, y, s_, SEM)
        if i < len(SEM_STEPS) - 1:
            arrow(ax, x2 + 0.2, y, x2 + gap - 0.2, y)
        x = x2 + gap
    xs = x - gap
    arrow(ax, X_ST - 10, y, X_ST - 1.0, y, c=SEM)
    arrow(ax, xs + 1.0, y, X_OUT - 2.5, y, c=SEM)
    text(ax, X_ST, y - 7.5, "catalog: " + SEM_NOTE.replace(" · annotated", " ·\nannotated"), size=F_TICK, linespacing=1.2, va="top")
    text(ax, 4, top3 - h3 + 4.0, COMMANDS[3], size=F_TICK, family="DejaVu Sans Mono", color=SEM)
    outputs(SEM_OUTPUTS, top3 - 10, SEM)

    # ---------------- shared guarantees and commands ----------------
    yb = top3 - h3 - 6
    t = text(ax, 4, yb, "All arms:", size=F_SMALL, weight="bold")
    x0 = right_of(ax, r, t) + 2
    text(ax, x0, yb, "  ·  ".join(GUARANTEES[:3]), size=F_TICK)
    text(ax, x0, yb - 4.8, "  ·  ".join(GUARANTEES[3:]), size=F_TICK)
    text(ax, W_MM - 4, 3.0, "Reilly Perovich · ORCID 0009-0002-2767-9060", size=F_TICK, color=GREY, ha="right")

    # ---------------- render, check overlaps, save ----------------
    fig.canvas.draw()
    tb = [(t, t.get_window_extent(r)) for t in fig.findobj(matplotlib.text.Text)
          if t.get_text().strip() and t.get_visible()]
    bad = [(a.get_text()[:30], b.get_text()[:30]) for i, (a, ba) in enumerate(tb)
           for b, bb in tb[i + 1:] if ba.overlaps(bb)]
    outside = [t.get_text()[:30] for t, bt in tb if not (fig.bbox.contains(bt.x0, bt.y0)
               and fig.bbox.contains(bt.x1, bt.y1))]
    outdir.mkdir(parents=True, exist_ok=True)
    fig.savefig(outdir / "improc_overview.svg")
    fig.savefig(outdir / "improc_overview.png", dpi=300)
    plt.close(fig)
    for a, b in bad:
        print(f"label overlap: {a!r} / {b!r}", file=sys.stderr)
    for a in outside:
        print(f"label outside figure: {a!r}", file=sys.stderr)
    return 1 if (bad or outside) else 0


def icon_sem(ax, x, y, c):
    """Pictogram of an SEM: one vertical electron column, beam, flat specimen stub."""
    ax.add_patch(Rectangle((x - 1.0, y + 0.8), 2.0, 3.4, fc=c, ec="none", zorder=4))
    ax.add_patch(Polygon([(x - 1.0, y + 0.8), (x + 1.0, y + 0.8), (x, y - 0.4)], fc=c, ec="none", zorder=4))
    ax.plot([x, x], [y - 0.4, y - 1.4], color="#56B4E9", lw=1.0, zorder=4)
    ax.add_patch(Rectangle((x - 2.2, y - 2.0), 4.4, 0.6, fc=GREY, ec="none", zorder=4))


def icon_lm_free(ax, x, y, c):
    """Pictogram of segmentation software: a volume block with two labelled regions."""
    ax.add_patch(Polygon([(x - 2.0, y - 1.8), (x + 1.2, y - 1.8), (x + 1.2, y + 1.6),
                          (x - 2.0, y + 1.6)], fc="#D9D9D9", ec=GREY, lw=0.4, zorder=4))
    ax.add_patch(Polygon([(x - 2.0, y + 1.6), (x - 0.8, y + 2.8), (x + 2.4, y + 2.8),
                          (x + 1.2, y + 1.6)], fc="#EDEDED", ec=GREY, lw=0.4, zorder=4))
    ax.add_patch(Polygon([(x + 1.2, y - 1.8), (x + 2.4, y - 0.6), (x + 2.4, y + 2.8),
                          (x + 1.2, y + 1.6)], fc="#BDBDBD", ec=GREY, lw=0.4, zorder=4))
    ax.add_patch(Circle((x - 0.7, y + 0.2), 0.8, fc=c, ec="none", zorder=5))
    ax.add_patch(Circle((x + 0.5, y - 0.9), 0.45, fc="#56B4E9", ec="none", zorder=5))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    root = pathlib.Path(__file__).resolve().parents[1]
    ap.add_argument("--outdir", type=pathlib.Path, default=root / "docs" / "figures")
    sys.exit(draw(ap.parse_args().outdir))
