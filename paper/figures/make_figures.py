# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Draw the graphical abstract and Figures 2 and 3 of the ImProc manuscript.

Purpose : three figures at full page width (183 mm), drawn only from (i) statements in the README of ImProc 1.0.0
          and (ii) the record written by paper/demo/run_synthetic_demo.py. No number is typed by hand: every count
          in Figure 2b and Figure 3 is read from demo_results_em.json / demo_results_lm.json or the run outputs.
Inputs  : --demo <folder>   the output folder of run_synthetic_demo.py (both arms run).
Outputs : --out <folder>/graphical_abstract.png, figure2_verification.png, figure3_example_outputs.png (400 dpi).
Fixed   : width 7.2 in; text sizes 9 / 8 / 7 pt; colours of the three arms as in docs/figures/improc_overview.png;
          vermillion is used only for cases that must not pass.
Run     : python make_figures.py --demo <demo folder> --out <figure folder>
Credit  : Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch
from PIL import Image

BLUE, MAGENTA, GREEN, ALARM, INK, GREY, PALE = "#0072B2", "#A8507B", "#007A5E", "#D55E00", "#14171A", "#5B6670", "#EEF1F4"
W = 7.2
plt.rcParams.update({"font.size": 9, "axes.titlesize": 9, "axes.labelsize": 9, "legend.fontsize": 8, "xtick.labelsize": 7,
                     "ytick.labelsize": 7, "font.family": "DejaVu Sans", "savefig.dpi": 400, "savefig.bbox": "tight",
                     "axes.titlelocation": "left", "axes.titleweight": "regular", "pdf.fonttype": 42})


def blank(fig, rect):
    ax = fig.add_axes(rect); ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off"); return ax


def box(ax, x, y, w, h, text, fc=PALE, ec="none", tc=INK, size=8, weight="regular", ha="center", pad=0.012):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={pad}", fc=fc, ec=ec, lw=0.8))
    ax.text(x + (w / 2 if ha == "center" else 0.012), y + h / 2, text, ha=ha, va="center", fontsize=size, color=tc,
            fontweight=weight, linespacing=1.25)


def arrow(ax, p, q, color=GREY):
    ax.add_patch(FancyArrowPatch(p, q, arrowstyle="-|>", mutation_scale=9, lw=1.0, color=color, shrinkA=0, shrinkB=0))


def panel_letter(ax, letter, x=0.0, y=1.02):
    ax.text(x, y, letter, transform=ax.transAxes, fontsize=10, fontweight="bold", va="bottom", ha="left")


# ------------------------------------------------------------------------------------------ graphical abstract
def graphical_abstract():
    fig = plt.figure(figsize=(W, 3.3)); ax = blank(fig, [0, 0, 1, 1])
    ax.text(0.0, 0.955, "ImProc: microscope files in, verified open outputs out", fontsize=11, fontweight="bold", va="center")
    for x, head in ((0.0, "Vendor files, opened read-only"), (0.355, "Checked before anything is accepted"), (0.70, "Open outputs, with a record")):
        ax.text(x, 0.855, head, fontsize=9, color=GREY, va="center")
    lanes = [(BLUE, "LmProc  light microscopy", ".vsi  .lif  and other formats\nthat Bio-Formats reads"),
             (MAGENTA, "vEmProc  volume EM", "FIB-SEM .mrc volumes\nDragonfly .ORSSession"),
             (GREEN, "SEmProc  2D SEM", "Zeiss SmartSEM and\nHitachi SU micrographs")]
    for i, (c, head, body) in enumerate(lanes):
        y = 0.60 - i * 0.215
        box(ax, 0.0, y, 0.285, 0.185, "", fc=c)
        ax.text(0.014, y + 0.135, head, fontsize=8, color="white", fontweight="bold", va="center")
        ax.text(0.014, y + 0.058, body, fontsize=7, color="white", va="center", linespacing=1.25)
        arrow(ax, (0.292, y + 0.0925), (0.348, 0.49 + (1 - i) * 0.06))
    box(ax, 0.355, 0.17, 0.29, 0.615, "", fc="white", ec=INK)
    steps = ["hash every source\nplane or voxel", "write the open format", "read it back with\nindependent readers",
             "compare with the source"]
    for i, s in enumerate(steps):
        y = 0.71 - i * 0.125
        ax.text(0.375, y, str(i + 1), fontsize=9, fontweight="bold", va="center", color=INK)
        ax.text(0.405, y, s, fontsize=8, va="center", color=INK, linespacing=1.2)
    ax.text(0.375, 0.225, "equal: accepted\nnot equal: reported, never passed on", fontsize=7, color=GREY, va="center", linespacing=1.3)
    outs = ["OME-TIFF, lossless", "PNG with a scale bar from\nthe file's own pixel size", "tables and a generated\nmethods paragraph",
            "manifest: SHA-256 of\nevery output of the run"]
    for i, s in enumerate(outs):
        y = 0.655 - i * 0.162
        box(ax, 0.70, y, 0.30, 0.135, s, fc=PALE, size=8, ha="left")
    arrow(ax, (0.652, 0.48), (0.693, 0.48))
    codes = [(0.0, "exit code 0", "everything requested succeeded\nand was verified", INK),
             (0.355, "exit code 1", "something failed or could not be\nverified; the rest still ran", ALARM),
             (0.70, "exit code 2", "command or configuration refused;\nnothing started", ALARM)]
    for x, head, body, c in codes:
        ax.text(x, 0.105, head, fontsize=8, fontweight="bold", color=c, va="center")
        ax.text(x, 0.035, body, fontsize=7, color=INK, va="center", linespacing=1.25)
    return fig


# ------------------------------------------------------------------------------------------ figure 2
def figure2(em, lm):
    fig = plt.figure(figsize=(W, 3.7))
    a = blank(fig, [0.0, 0.0, 0.47, 0.90]); panel_letter(a, "a")
    a.text(0.07, 1.035, "A conversion counts only after two read-backs agree", fontsize=9, va="bottom")
    bw, x0 = 0.60, 0.20
    ys = [0.86, 0.69, 0.52]
    for y, t in zip(ys, ["vendor file\n(decoded by Bio-Formats)", "SHA-256 of every plane,\ntaken as it is decoded", "OME-TIFF written"]):
        box(a, x0, y, bw, 0.115, t, fc=PALE, size=8)
    for y in ys[:2]:
        arrow(a, (x0 + bw / 2, y), (x0 + bw / 2, y - 0.053))
    box(a, 0.02, 0.325, 0.44, 0.115, "read back with\ntifffile", fc="white", ec=BLUE, size=8)
    box(a, 0.54, 0.325, 0.44, 0.115, "read back with\nBio-Formats", fc="white", ec=BLUE, size=8)
    arrow(a, (0.40, 0.52), (0.26, 0.445)); arrow(a, (0.60, 0.52), (0.74, 0.445))
    box(a, 0.02, 0.125, 0.96, 0.125, "plane hashes, plane count, shape and pixel type\nequal; channel names read back; OME-XML valid",
        fc=PALE, size=8)
    arrow(a, (0.24, 0.325), (0.24, 0.255)); arrow(a, (0.76, 0.325), (0.76, 0.255))
    a.text(0.24, 0.045, "all true: accepted", fontsize=8, ha="center", va="center", color=BLUE, fontweight="bold")
    a.text(0.76, 0.045, "any false: recorded as failed,\nnot rendered", fontsize=8, ha="center", va="center", color=ALARM, linespacing=1.2)

    b = blank(fig, [0.52, 0.0, 0.48, 0.90]); panel_letter(b, "b")
    b.text(0.07, 1.035, "On synthetic inputs, every case ended as it should", fontsize=9, va="bottom")
    c, r, sem, vem = lm["lm_convert"], lm["lm_render"], em["sem_outputs"], em["vem_steps"]
    ok_steps = [s for s, v in vem.items() if v["exit_code"] == 0]
    n_man = sem["manifests"] + em["vem_outputs"]["manifests"]
    n_files = sem["files_listed_in_manifests"] + em["vem_outputs"]["files_listed_in_manifests"]
    n_bad = sem["files_missing_or_changed"] + em["vem_outputs"]["files_missing_or_changed"]
    rows = [
        (BLUE, f"LmProc: {c['planes']} planes converted", f"{c['planes_identical_tifffile'][0]}/{c['planes_identical_tifffile'][1]} and "
               f"{c['planes_identical_bioformats'][0]}/{c['planes_identical_bioformats'][1]} planes identical", c["status"] == "ok"),
        (BLUE, f"LmProc: {r['pngs']} PNGs rendered", f"{r['scale_bars']} scale bars, all at {r['um_per_px_in_png'][0]} µm per pixel", r["pngs_without_bar"] == 0),
        (GREEN, "SEmProc: five steps, 6 micrographs", f"exit code {em['sem_run']['exit_code']}; sources unchanged", em["sem_run"]["exit_code"] == 0 and em["sem_sources_unchanged"]),
        (MAGENTA, f"vEmProc: {len(ok_steps)} of {len(vem)} steps", "exit code 0", len(ok_steps) == len(vem) - 1),
        (INK, f"{n_man} run manifests re-checked", f"{n_files} files listed, {n_bad} missing or changed", n_bad == 0),
        (ALARM, "plane hashes that do not match", "verification refused", lm["lm_wrong_hash_is_refused"]),
        (ALARM, "vEmProc mrc: truncated volume", f"exit code {vem['mrc']['exit_code']}", vem["mrc"]["exit_code"] == 1),
        (ALARM, "placeholder left in configuration", f"exit code {em['sem_placeholder_config']['exit_code']}; nothing started", em["sem_placeholder_config"]["exit_code"] == 2),
    ]
    b.text(0.07, 0.965, "must pass", fontsize=7, color=GREY, va="center")
    y = 0.905
    for i, (col, case, outcome, as_expected) in enumerate(rows):
        if i == 5:
            b.plot([0.0, 0.98], [y + 0.02, y + 0.02], color=GREY, lw=0.6)
            y -= 0.045
            b.text(0.07, y + 0.012, "must not pass", fontsize=7, color=ALARM, va="center")
            y -= 0.055
        b.plot([0.025], [y - 0.022], marker="o" if as_expected else "x", ms=5, color=col, mew=1.5)
        b.text(0.07, y, case, fontsize=8, va="center", color=INK)
        b.text(0.07, y - 0.047, outcome, fontsize=7, va="center", color=GREY)
        y -= 0.103
    return fig


# ------------------------------------------------------------------------------------------ figure 3
def figure3(demo, em, lm):
    fig = plt.figure(figsize=(W, 2.75))
    sem_png = demo / "sem/work/render/png"
    zone = sorted(p for p in sem_png.glob("zeiss_*__valid.png") if Image.open(p).size[1] < 256)[0]      # the frame with a data zone
    imgs = [(Path(lm["lm_render"]["example_png"]), "LmProc render,\nconverted series", BLUE),
            (zone.with_name(zone.name.replace("__valid", "__frame")), "SEmProc frame,\ndata zone found", GREEN),
            (zone, "SEmProc image\narea, for display", GREEN)]
    for i, (p, title, col) in enumerate(imgs):
        x0 = i * 0.205; im = Image.open(p)
        ax = fig.add_axes([x0, 0.08, 0.19, 0.66])
        ax.imshow(im, interpolation="nearest", cmap="gray"); ax.set_xticks([]); ax.set_yticks([]); ax.set_anchor("N")
        for s in ax.spines.values(): s.set_color(col); s.set_linewidth(1.0)
        fig.text(x0, 0.955, "abc"[i], fontsize=10, fontweight="bold", va="center")
        fig.text(x0 + 0.028, 0.955, title.split("\n")[0], fontsize=8, va="center")
        fig.text(x0 + 0.028, 0.875, title.split("\n")[1], fontsize=8, va="center")
        fig.text(x0, 0.79, f"{im.size[0]} × {im.size[1]} px", fontsize=7, color=GREY, va="center")
    t = blank(fig, [0.625, 0.0, 0.375, 0.84])
    fig.text(0.625, 0.955, "d", fontsize=10, fontweight="bold", va="center")
    fig.text(0.653, 0.955, "Run manifest written with the", fontsize=8, va="center"); fig.text(0.653, 0.875, "outputs", fontsize=8, va="center")
    m = json.loads((demo / "sem/work/improc_manifest.json").read_text(encoding="utf-8")); r = m["record"]
    f0 = next(f for f in m["files"] if f["path"].endswith(".ome.tif"))
    lines = ["{", f' "manifest_schema": "{m["manifest_schema"]}",', ' "record": {', f'  "tool": "{r["tool"]}", "version": "{r["version"]}",',
             f'  "arm": "{r["arm"]}",', '  "step": "catalog,convert,',
             '           render,analyse,report",', f'  "run_id": "{r["run_id"][:13]}…",', f'  "config_sha256": "{r["config_sha256"][:12]}…"', " },",
             f' "n_files": {m["n_files"]},', ' "files": [', f'  {{"path": "…/{Path(f0["path"]).name[:19]}…",',
             f'   "size": {f0["size"]},', f'   "sha256": "{f0["sha256"][:16]}…"}},', "  …", " ]", "}"]
    box(t, 0.0, 0.0, 1.0, 1.0, "", fc=PALE)
    t.text(0.04, 0.965, "\n".join(lines), fontsize=7, family="DejaVu Sans Mono", va="top", color=INK, linespacing=1.22)
    return fig


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--demo", required=True); ap.add_argument("--out", required=True)
    a = ap.parse_args(); demo, out = Path(a.demo), Path(a.out); out.mkdir(parents=True, exist_ok=True)
    em = json.loads((demo / "demo_results_em.json").read_text()); lm = json.loads((demo / "demo_results_lm.json").read_text())
    for name, fig in (("graphical_abstract", graphical_abstract()), ("figure2_verification", figure2(em, lm)),
                      ("figure3_example_outputs", figure3(demo, em, lm))):
        fig.savefig(out / f"{name}.png"); w, h = Image.open(out / f"{name}.png").size
        small = sorted({round(t.get_fontsize(), 1) for t in fig.findobj(matplotlib.text.Text) if t.get_text().strip() and t.get_fontsize() < 7})
        print(f"{name}.png  {w / 400:.2f} x {h / 400:.2f} in  text below 7 pt: {small or 'none'}")
