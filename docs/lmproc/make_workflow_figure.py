# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
make_workflow_figure.py -- draw the lmproc workflow schematic (docs/lmproc/figures/workflow.png and .svg).

Purpose
    One row per step: what the step reads, what it does, what it writes. Rows are grouped into the main
    pipeline (python -m lmproc), the run-level tools (python -m lmproc.tools.*) and the second-level
    quality-control subpackage (python -m lmproc.qc). The figure holds no number from any run.
How to run (from the repository root, environment lmproc)
    python docs/lmproc/make_workflow_figure.py
Requires: matplotlib. Output: docs/lmproc/figures/workflow.png (300 dpi) and workflow.svg.
Colours: Okabe and Ito (2008) colour-blind-safe palette; every group is also named by its bracket label, so the
figure does not rely on colour alone.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import re
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

PIPE, TOOLS, QC = "Pipeline", "Tools", "Quality control (lmproc.qc)"
# (group, input, step name, what the step does, output). Text only; no value from any run.
ROWS = [
    (PIPE, "Source folders (vendor files)", "catalog", "classify files; duplicates by content; dates, channels",
     "catalogue; sessions.csv to confirm"),
    (PIPE, "Vendor files + catalogue", "convert", "lossless OME-TIFF; every plane checked by two readers",
     "OME-TIFF, sidecars"),
    (PIPE, "Projections (proj.npz)", "render", "linear PNGs with calibrated scale bar", "PNGs, display tables"),
    (PIPE, "Verified OME-TIFF + vendor XML", "analyse", "intensity, spectral windows, FLIM; combined PDF",
     "figures, CSV, JSON, PDF"),
    (PIPE, "Catalogue + step tables", "report", "what was converted, skipped, corrected", "report tables, methods text"),
    (TOOLS, "Tables of a finished run", "qa_full_run", "series status, scale bars, FLIM fit summary", "QA tables"),
    (TOOLS, ".lif files + catalogue", "crosscheck_lif", "Bio-Formats against liffile, plane by plane",
     "cross-check table"),
    (QC, "QC tables 01, 03, 04", "validate", "files, columns, ids, vocabulary", "printed report"),
    (QC, "OME-TIFFs + intensity stats", "intensity-metrics", "metrics, tissue mask, exact histograms",
     "metric tables, cache"),
    (QC, "OME-TIFFs (table 01)", "dup-hash", "SHA-1 of every pixel array", "duplicate sets"),
    (QC, "Duplicate decisions of the study", "dup-apply", "mark copies, update reference lists",
     "table 04 (original kept)"),
    (QC, "Metrics + table 04", "intensity-flags", "thresholds from references; flags", "flags, leave-one-out"),
    (QC, "Intensity tables", "intensity-report", "consistency checks; methods text", "INTENSITY_METHODS.md"),
    (QC, "lmproc FLIM tables + .lif", "flim-flags", "baseline, shift, published lifetimes", "lifetime flags"),
    (QC, "Flags + tables 01, 03, 04", "review-select", "draw coded sets for blinded review", "review key, render list"),
    (QC, "Render list + OME-TIFFs", "review-sheets", "blinded contact sheets", "sheet PNGs"),
    (QC, "Flags + visual scores", "consolidate", "one row per item with every flag", "treatment flags table"),
    (QC, "Flags + OME-TIFFs", "avg-thumbnails", "small per-channel projections", "thumbnail cache"),
    (QC, "Flags, tables, thumbnails", "avg-build", "averages per date, family, treatment", "PDF + CSV per group"),
    (QC, "Group documents", "avg-summary", "cross-date summary", "summary PDF, tables"),
    (QC, "Cached source texts", "references", "published lifetimes and spectra", "reference tables"),
]
GREY = "#e6e6e6"
COLOURS = {PIPE: "#0072B2", TOOLS: "#D55E00", QC: "#009E73"}   # Okabe-Ito blue, orange, bluish green
BASE, SMALL = 8, 7
COMMANDS = ("python -m lmproc --config <pipeline.yaml> --steps <names> | "
            "python -m lmproc.qc <step> --qc <qc folder>")   # single spaces: SVG collapses runs of spaces
CREDIT = "Reilly Perovich, ORCID 0009-0002-2767-9060"


def box(ax, x, y, w, h, text, face, color="black", weight="normal", size=BASE):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.0,rounding_size=0.03", linewidth=0, facecolor=face))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=size, color=color, fontweight=weight)


def main():
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": BASE, "savefig.dpi": 300,
                         "svg.fonttype": "none"})   # SVG text stays text (searchable, small))
    n = len(ROWS)
    row_h, gap, group_gap = 0.26, 0.085, 0.16          # inches
    # Column widths are measured from the text they must hold, so that no label can spill out of its box.
    probe = plt.figure(figsize=(4, 1))
    rend = probe.canvas.get_renderer()

    def width_in(text, size, weight="normal", family="DejaVu Sans"):
        t = probe.text(0, 0, text, fontsize=size, fontweight=weight, family=family)
        w = t.get_window_extent(rend).width / probe.dpi
        t.remove()
        return w

    pad = 0.10                                         # inches of padding on each side of a boxed label
    heads = ("Reads (never modified)", "Step", "What it does", "Writes (outside the repository)")
    w_in = max([width_in(r[1], BASE) for r in ROWS] + [width_in(heads[0], BASE, "bold")]) + 2 * pad
    w_st = max([width_in(r[2], BASE, "bold") for r in ROWS] + [width_in(heads[1], BASE, "bold")]) + 2 * pad
    w_de = max([width_in(r[3], SMALL) for r in ROWS] + [width_in(heads[2], BASE, "bold")]) + pad
    w_out = max([width_in(r[4], BASE) for r in ROWS] + [width_in(heads[3], BASE, "bold")]) + 2 * pad
    w_cmd = width_in(COMMANDS, SMALL, family="DejaVu Sans Mono")
    plt.close(probe)
    arrow, left = 0.26, 0.34                           # inches: arrow gap, room for the group labels
    x_in = left
    x_st = x_in + w_in + arrow
    x_de = x_st + w_st + 0.06
    x_out = x_de + w_de + arrow
    fig_w = max(x_out + w_out + 0.05, w_cmd + 0.3)
    groups = list(dict.fromkeys(r[0] for r in ROWS))
    top = n * (row_h + gap) + (len(groups) - 1) * group_gap
    fig_h = top + 0.75
    fig = plt.figure(figsize=(fig_w, fig_h))
    ax = fig.add_axes([0, 0, 1, 1])                    # one data unit = one inch
    ax.set_xlim(0, fig_w)
    ax.set_ylim(-0.50, top + 0.25)
    ax.axis("off")
    for label, x, w in zip(heads, (x_in, x_st, x_de, x_out), (w_in, w_st, w_de, w_out)):
        ax.text(x + w / 2, top + 0.06, label, ha="center", va="bottom", fontsize=BASE, fontweight="bold")
    spans = {}
    y = top
    prev = None
    for group, inp, step, what, out in ROWS:
        if prev is not None and group != prev:
            y -= group_gap
        prev = group
        y -= row_h + gap
        yb = y + gap
        spans.setdefault(group, []).append(yb)
        box(ax, x_in, yb, w_in, row_h, inp, GREY)
        box(ax, x_st, yb, w_st, row_h, step, COLOURS[group], color="white", weight="bold")
        ax.text(x_de + 0.04, yb + row_h / 2, what, ha="left", va="center", fontsize=SMALL)
        box(ax, x_out, yb, w_out, row_h, out, GREY)
        for x0, x1 in ((x_in + w_in, x_st), (x_de + w_de, x_out)):
            ax.annotate("", xy=(x1 - 0.03, yb + row_h / 2), xytext=(x0 + 0.03, yb + row_h / 2),
                        arrowprops=dict(arrowstyle="-|>", color="#555555", lw=0.8, shrinkA=0, shrinkB=0))
    for group, ys in spans.items():                    # group brackets on the left
        y0, y1 = min(ys), max(ys) + row_h
        ax.plot([left - 0.08, left - 0.08], [y0, y1], color=COLOURS[group], lw=1.2)
        ax.text(left - 0.20, (y0 + y1) / 2, group, rotation=90, ha="center", va="center", fontsize=BASE)
    ax.text(fig_w / 2, -0.16, COMMANDS, ha="center", va="center", fontsize=SMALL, family="DejaVu Sans Mono")
    ax.text(fig_w / 2, -0.38, CREDIT, ha="center", va="center", fontsize=SMALL, color="#555555")
    out = Path(__file__).resolve().parent / "figures"
    out.mkdir(exist_ok=True)
    fig.savefig(out / "workflow.png", metadata={"Author": CREDIT})
    svg = out / "workflow.svg"
    fig.savefig(svg, metadata={"Date": None, "Creator": CREDIT})
    # matplotlib names only the exact font; add the generic CSS family so that a viewer without DejaVu
    # still draws sans-serif (and monospace for the command line) text.
    text = svg.read_text(encoding="utf-8")
    text = re.sub(r"font-family: 'DejaVu Sans Mono'(?=[;\"])", "font-family: 'DejaVu Sans Mono', monospace", text)
    text = re.sub(r"font-family: 'DejaVu Sans'(?=[;\"])", "font-family: 'DejaVu Sans', sans-serif", text)
    svg.write_text(text, encoding="utf-8")
    return fig


if __name__ == "__main__":
    main()
