# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Draw Figures 2, 3 and 4 of the ImProc manuscript from the records of the three evidence scripts.

Purpose : Figure 2  the verification scheme and what it noticed in the fault-injection test;
          Figure 3  the demonstration on public vendor files: every check per item, one rendered image, one
                    lifetime decay with its fit, and the pixel-size cross-check of the scanning electron micrographs;
          Figure 4  what verification costs in run time, and the comparison with an unverified conversion.
          No number is typed by hand: every count, time and label value is read from the JSON records or from the
          tables that the pipeline itself wrote.
Inputs  : --record <folder> holding  demo/open_data_results_lm.json, demo/open_data_results_em.json and the run
          outputs under demo/lm/run1/out (run_open_data_demo.py), faults/fault_injection_results.json
          (run_fault_injection.py) and timing/timing_results.json (run_timing.py).
Outputs : --out <folder>/figure2_verification_and_faults, figure3_open_data, figure4_cost  (each .png at 400 dpi and .pdf)
          and figure_numbers.json, the values printed in the figures, for checking the text against them.
Fixed   : width 7.2 in (183 mm); text 9 / 8 / 7 pt; arm colours as in docs/figures/improc_overview.png; vermillion
          only for what was flagged or not noticed. The only image shown is a render of the acquisition that its
          authors released under CC BY 4.0 (see paper/demo/open_data_sources.json).
          --record-before <folder> (optional): the record of the same runs on the earlier release; the two metadata
          rows of Figure 2b then show both releases in split cells where they differ.
Run     : python paper/figures/make_evidence_figures.py --record <record folder> [--record-before <record of 1.0.0>] --out <figure folder OUTSIDE the clone>
Credit  : Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Rectangle
from PIL import Image

BLUE, MAGENTA, GREEN, ALARM, INK, GREY, PALE = "#0072B2", "#A8507B", "#007A5E", "#D55E00", "#14171A", "#5B6670", "#EEF1F4"
W = 7.2
plt.rcParams.update({"font.size": 9, "axes.titlesize": 9, "axes.labelsize": 8, "legend.fontsize": 7, "xtick.labelsize": 7,
                     "ytick.labelsize": 7, "font.family": "DejaVu Sans", "savefig.dpi": 400, "savefig.bbox": "tight",
                     "axes.titlelocation": "left", "axes.titleweight": "regular", "pdf.fonttype": 42, "ps.fonttype": 42,
                     "axes.spines.top": False, "axes.spines.right": False, "axes.linewidth": 0.6,
                     "xtick.direction": "out", "ytick.direction": "out", "legend.frameon": False})
NUMBERS = {}


def blank(fig, rect):
    ax = fig.add_axes(rect)
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    return ax


def box(ax, x, y, w, h, text, fc=PALE, ec="none", tc=INK, size=8, weight="regular"):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.012", fc=fc, ec=ec, lw=0.8))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=size, color=tc, fontweight=weight, linespacing=1.25)


def arrow(ax, p, q, color=GREY):
    ax.add_patch(FancyArrowPatch(p, q, arrowstyle="-|>", mutation_scale=8, lw=0.9, color=color, shrinkA=0, shrinkB=0))


def letter(ax, s, x=0.0, y=1.0):
    ax.text(x, y, s, transform=ax.transAxes, fontsize=10, fontweight="bold", va="bottom", ha="left")


def save(fig, out, name):
    fig.savefig(out / f"{name}.png")
    fig.savefig(out / f"{name}.pdf")
    plt.close(fig)


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


# ---------------------------------------------------------------------------------------------------- figure 2
FAULT_ROWS = [
    ("controls: the read-back must accept these", None),
    ("byte-identical copy", "control_copy"),
    ("same pixels, no compression", "control_recompressed"),
    ("pixel values changed", None),
    ("one bit of one pixel flipped", "bit_flip"),
    ("one plane raised by 1", "plus_one"),
    ("two planes exchanged", "plane_swap"),
    ("last plane removed", "plane_drop"),
    ("lowest bit of every pixel cleared", "lsb_zeroed"),
    ("passed through JPEG, quality 90", "jpeg_q90"),
    ("bytes of the file changed", None),
    ("file cut short", "truncate"),
    ("one bit flipped anywhere in file", "byte_flip"),
    ("metadata changed, pixels untouched", None),
    ("pixel size doubled in OME-XML", "pixel_size_x2"),
    ("channel renamed in OME-XML", "channel_renamed"),
]
SPLIT_ROWS = ("pixel_size_x2", "channel_renamed")           # rows drawn as "earlier release | this release" where they differ
FAULT_COLS = [("decoded by\nboth readers\nwithout error", "opened_without_error_by_both_readers", GREY),
              ("rejected:\nread-back,\ntifffile", "rejected_by_tifffile_readback", BLUE),
              ("rejected:\nread-back,\nBio-Formats", "rejected_by_bioformats_readback", BLUE),
              ("rejected:\neither\nread-back", "rejected_by_either_readback", BLUE),
              ("file hash\ndiffers from\nmanifest", "file_hash_differs_from_manifest", INK)]


def figure2(faults, out, before=None):
    """before: the summary of the same test on the earlier release; where a metadata row differs, the cell is split."""
    fig = plt.figure(figsize=(W, 4.5))
    a = blank(fig, [0.0, 0.03, 0.275, 0.90])
    letter(a, "a")
    a.text(0.13, 1.0, "The conversion check", fontsize=9, va="bottom")
    x0, bw = 0.12, 0.76
    ys = [0.855, 0.70, 0.545]
    for y, t in zip(ys, ["vendor file\n(decoded by Bio-Formats)", "SHA-256 of every plane,\ntaken as it is decoded", "OME-TIFF written"]):
        box(a, x0, y, bw, 0.105, t)
    for y in ys[:2]:
        arrow(a, (x0 + bw / 2, y), (x0 + bw / 2, y - 0.048))
    box(a, 0.0, 0.365, 0.47, 0.105, "read back with\ntifffile", fc="white", ec=BLUE)
    box(a, 0.53, 0.365, 0.47, 0.105, "read back with\nBio-Formats", fc="white", ec=BLUE)
    arrow(a, (0.40, 0.545), (0.25, 0.475))
    arrow(a, (0.60, 0.545), (0.75, 0.475))
    box(a, 0.0, 0.118, 1.0, 0.195, "plane hashes, plane count,\nshape and pixel type equal;\nchannel names and pixel sizes\nread back as written;\nOME-XML valid", size=7)
    arrow(a, (0.235, 0.365), (0.235, 0.318))
    arrow(a, (0.765, 0.365), (0.765, 0.318))
    a.text(0.235, 0.048, "all true:\naccepted", fontsize=8, ha="center", va="center", color=BLUE, fontweight="bold", linespacing=1.2)
    a.text(0.765, 0.048, "any false: recorded\nas failed, exit code 1", fontsize=8, ha="center", va="center", color=ALARM, linespacing=1.2)

    b = blank(fig, [0.305, 0.03, 0.695, 0.90])
    letter(b, "b")
    b.text(0.04, 1.0, "Which check noticed each injected fault (copies noticed / copies made)", fontsize=9, va="bottom")
    fig.text(0.305, 0.0, "vermillion outline: a check that did not notice every damaged copy"
             + ("        split cell: version 1.0.0 | version 1.1.0" if before else ""), fontsize=7, color=ALARM, va="bottom")
    s = faults["summary"]
    n_rows = len(FAULT_ROWS)
    head_h, lab_w = 0.15, 0.335
    row_h = (1 - head_h) / n_rows
    col_w = (1 - lab_w) / len(FAULT_COLS)
    for j, (name, _key, colr) in enumerate(FAULT_COLS):
        b.text(lab_w + (j + 0.5) * col_w, 1 - head_h / 2, name, fontsize=7, ha="center", va="center", color=colr, linespacing=1.15)
    for i, (label, key) in enumerate(FAULT_ROWS):
        y = 1 - head_h - (i + 1) * row_h
        if key is None:
            b.text(0.0, y + row_h * 0.38, label, fontsize=7, color=GREY, va="center", style="italic")
            b.plot([0, 1], [y + row_h * 0.02, y + row_h * 0.02], color="#C9D0D6", lw=0.5)
            continue
        b.text(0.012, y + row_h / 2, label, fontsize=7, va="center", color=INK)
        n = s[key]["trials"]
        NUMBERS[f"fault_{key}"] = {k: s[key][k] for _n, k, _c in FAULT_COLS} | {"trials": n, "series": s[key]["series"]}
        for j, (_name, k, colr) in enumerate(FAULT_COLS):
            v = s[key][k]
            frac = v / n if n else 0.0
            old = before[key][k] if before and key in SPLIT_ROWS and before[key]["trials"] == n else v
            if old != v:                                       # the earlier release on the left, this release on the right
                xl, half = lab_w + j * col_w + 0.006, (col_w - 0.012) / 2
                b.add_patch(Rectangle((xl, y + row_h * 0.09), half, row_h * 0.82, fc="white", ec=ALARM, lw=1.1))
                b.text(xl + half / 2, y + row_h / 2, f"{old}/{n}", fontsize=7, ha="center", va="center", color=ALARM, fontweight="bold")
                b.add_patch(Rectangle((xl + half, y + row_h * 0.09), half, row_h * 0.82,
                                      fc=matplotlib.colors.to_rgba(colr, 0.12 + 0.88 * frac), ec="#B5BDC4", lw=0.4))
                b.text(xl + 1.5 * half, y + row_h / 2, f"{v}/{n}", fontsize=7, ha="center", va="center", color="white" if frac > 0.55 else INK)
                NUMBERS[f"fault_{key}"][f"before_{k}"] = old
                continue
            missed = k != "opened_without_error_by_both_readers" and not key.startswith("control") and v < n
            fc = matplotlib.colors.to_rgba(colr, 0.12 + 0.88 * frac) if v else "white"
            b.add_patch(Rectangle((lab_w + j * col_w + 0.006, y + row_h * 0.09), col_w - 0.012, row_h * 0.82, fc=fc,
                                  ec=ALARM if missed else "#B5BDC4", lw=1.1 if missed else 0.4))
            b.text(lab_w + (j + 0.5) * col_w, y + row_h / 2, f"{v}/{n}", fontsize=7, ha="center", va="center",
                   color="white" if frac > 0.55 else (ALARM if missed else INK), fontweight="bold" if missed else "regular")
    save(fig, out, "figure2_verification_and_faults")


# ---------------------------------------------------------------------------------------------------- figure 3
def mark(ax, x, y, state, text=""):
    """One cell of the check matrix: passed (filled), flagged (open diamond, vermillion) or not applicable (dash)."""
    if state == "pass":
        ax.plot([x], [y], marker="o", ms=5.2, color=INK, mec="none")
    elif state == "flag":
        ax.plot([x], [y], marker="D", ms=4.6, mfc="white", mec=ALARM, mew=1.2)
    else:
        ax.plot([x - 0.012, x + 0.012], [y, y], color="#AEB6BD", lw=0.9)
    if text:
        ax.text(x + 0.022, y, text, fontsize=7, va="center", ha="left", color=ALARM if state == "flag" else GREY)


def short(name, keep=22):
    """A file name without its extension, with its middle left out when it is longer than keep characters."""
    stem = Path(name).stem
    return stem if len(stem) <= keep else stem[: keep // 2] + "…" + stem[-(keep - keep // 2 - 1):]


def header_nm(m):
    """Pixel size of the header key of a micrograph (records of 1.0.0 hold it as the value used)."""
    return m.get("pixel_size_header_nm") or m["pixel_size_used_nm"]


def figure3(lm, em, run, out):
    fig = plt.figure(figsize=(W, 6.9))
    # ---- a: every check per item
    a = blank(fig, [0.0, 0.455, 1.0, 0.515])
    letter(a, "a")
    a.text(0.03, 1.0, "Public vendor files: outcome of every check, per item", fontsize=9, va="bottom")
    cols = ["read-back,\ntifffile", "read-back,\nBio-Formats", "OME-XML\nvalid", "second\ndecoder", "third-party\nreference\nplanes",
            "pixel size\ncross-check", "same pixels\nin second run"]
    lab_w, head_h = 0.335, 0.15
    col_w = (1 - lab_w) / len(cols)
    for j, c in enumerate(cols):
        a.text(lab_w + (j + 0.36) * col_w, 1 - head_h / 2, c, fontsize=7, ha="center", va="center", color=INK, linespacing=1.15)
    second = {(s["source_file"], s["image"]): s for s in lm["second_decoder_liffile"]}
    refs = {}
    for r in lm["reference_planes"]:
        if r.get("image"):
            k = (r["reference"].split("/")[0] + ".lif", r["image"])
            refs.setdefault(k, []).append(bool(r["equal"]))
    rows = []
    for s in lm["series"]:
        k = (s["source_file"], s["image"])
        t, bfr = s["planes_identical_tifffile"], s["planes_identical_bioformats"]
        rf = refs.get(k)
        rows.append((BLUE, f"{short(s['source_file'], 16)} · {s['image']}", [
            ("pass" if s["passed_tifffile"] else "flag", f"{t[0]}/{t[1]}"), ("pass" if s["passed_bioformats"] else "flag", f"{bfr[0]}/{bfr[1]}"),
            ("pass" if s["ome_xml_schema_valid"] else "flag", ""), ("pass" if second[k]["equal"] else "flag", f"{second[k]['frames_with_equal_hash']}/{second[k]['frames']}"),
            (("pass" if all(rf) else "flag"), f"{sum(rf)}/{len(rf)}") if rf else ("na", ""), ("na", ""), ("pass", "")]))
    rep_ok = lm["repeat"]["series_with_equal_plane_hashes"] == lm["repeat"]["series"]
    if not rep_ok:
        raise SystemExit("the second run did not give the same plane hashes for every series: draw this figure by hand")
    for m in em["sem_micrographs"]:
        ratio = header_nm(m) / m["pixel_size_from_field_width_nm"]
        okpx = abs(ratio - 1) <= 0.005
        note = f"×{ratio:.2f}"                               # refused (1.1.0) or flagged (1.0.0): panel d says which
        rows.append((GREEN, f"{short(m['file'], 30)} · {m['instrument']}", [
            ("pass" if m["pixel_match"] == "true" else "flag", ""), ("na", ""), ("na", ""),
            ("pass" if m["second_decoder_pillow_equal"] else "flag", ""), ("na", ""),
            ("pass" if okpx else "flag", "" if okpx else note), ("pass" if em["sem_repeat"]["equal_pixel_hash"] == em["sem_repeat"]["micrographs"] else "flag", "")]))
    for m in em["vem_mrc"]:
        agree = abs(m["voxel_x_nm"] - m["voxel_x_nm_by_hand"]) / m["voxel_x_nm_by_hand"] < 1e-3 and m["ext_header_bytes"] == m["ext_header_bytes_by_hand"]
        rows.append((MAGENTA, f"{m['file']} · header only", [("na", ""), ("na", ""), ("na", ""), ("pass" if agree else "flag", ""), ("na", ""), ("na", ""), ("na", "")]))
    row_h = (1 - head_h) / len(rows)
    for i, (colr, label, cells) in enumerate(rows):
        y = 1 - head_h - (i + 0.5) * row_h
        if i % 2 == 0:
            a.add_patch(Rectangle((0, y - row_h / 2), 1, row_h, fc="#F6F8F9", ec="none"))
        a.add_patch(Rectangle((0.0, y - row_h * 0.32), 0.006, row_h * 0.64, fc=colr, ec="none"))
        a.text(0.014, y, label, fontsize=7, va="center", color=INK)
        for j, (state, text) in enumerate(cells):
            mark(a, lab_w + (j + 0.14) * col_w, y, state, text)
    NUMBERS["fig3a_rows"] = [{"label": r[1], "cells": r[2]} for r in rows]
    # legend of the three marks, under the matrix
    lg = blank(fig, [0.0, 0.425, 1.0, 0.025])
    for x, st, tx in ((0.02, "pass", "passed"), (0.13, "flag", "not passed: flagged or refused by the pipeline"), (0.50, "na", "does not apply to this item")):
        mark(lg, x, 0.5, st)
        lg.text(x + 0.02, 0.5, tx, fontsize=7, va="center", color=GREY)
    for x, colr, tx in ((0.74, BLUE, "LmProc"), (0.83, GREEN, "SEmProc"), (0.93, MAGENTA, "vEmProc")):
        lg.add_patch(Rectangle((x, 0.1), 0.006, 0.8, fc=colr, ec="none"))
        lg.text(x + 0.012, 0.5, tx, fontsize=7, va="center", color=GREY)

    # ---- b: one render, as the pipeline wrote it (CC BY 4.0 acquisition)
    png = sorted(run.glob("*flim_testdata/png/*_green.png"))[0]
    b = fig.add_axes([0.0, 0.035, 0.30, 0.335])
    b.imshow(Image.open(png))
    b.set_xticks([])
    b.set_yticks([])
    for sp in b.spines.values():
        sp.set_visible(False)
    letter(b, "b", y=1.03)
    b.text(0.09, 1.03, "Render with its scale bar", transform=b.transAxes, fontsize=9, va="bottom")
    bar = [r for r in read_csv(run / "_pipeline/scale_bars.csv") if Path(r["png"]).name == png.name][0]
    NUMBERS["fig3b"] = {"png": png.name, "scale_bar_um": float(bar["scale_bar_um"]), "um_per_px": float(bar["um_per_px_png"])}
    fig.text(0.0, 0.004, f"bar {float(bar['scale_bar_um']):g} µm at {float(bar['um_per_px_png']):.4f} µm per pixel, from the file\n"
             "data: Urbanska & García-Arcos (2023), CC BY 4.0", fontsize=7, color=GREY, va="bottom", linespacing=1.3)

    # ---- c: whole-image decay with the selected fit and its quality flag, from the pipeline's own tables
    fit = read_csv(sorted(run.glob("*flim_testdata/analysis/*__flim_fit_ch1.csv"))[0])
    fits = read_csv(sorted(run.glob("*flim_testdata/analysis/*__flim_fits.csv"))[0])
    sel = [r for r in fits if r["selected"] == "True" and r["fit_type"] == "reconvolution"][0]
    t = np.array([float(r["t_ns"]) for r in fit])
    cnt = np.array([float(r["counts"]) for r in fit])
    mod = np.array([float(r["model_selected"]) if r["model_selected"] else np.nan for r in fit])
    resid = np.array([float(r["weighted_residual_selected"]) if r["weighted_residual_selected"] else np.nan for r in fit])
    c = fig.add_axes([0.40, 0.155, 0.275, 0.215])
    c.semilogy(t, cnt, ".", ms=2.2, color=GREY, label="photons per bin")
    c.semilogy(t, mod, "-", lw=1.0, color=BLUE, label="selected model")
    c.set_ylabel("photons per bin")
    c.set_xticklabels([])
    c.margins(x=0.02)
    c.legend(loc="upper right", handlelength=1.2)
    letter(c, "c", x=-0.26, y=1.05)
    c.text(-0.13, 1.05, "Lifetime decay, fit and quality flag", transform=c.transAxes, fontsize=9, va="bottom")
    c2 = fig.add_axes([0.40, 0.06, 0.275, 0.08])
    c2.plot(t, resid, "-", lw=0.6, color=BLUE)
    c2.axhline(0, color=GREY, lw=0.5)
    c2.set_xlabel("time after pulse (ns)")
    c2.set_ylabel("weighted\nresidual", fontsize=7)
    c2.margins(x=0.02)
    chi = float(sel["chi2_red"])
    NUMBERS["fig3c"] = {"model": sel["model"], "chi2_red": chi, "quality": sel["quality"], "tau_amp_ns": float(sel["tau_amp_ns"]),
                        "n_photons": float(sel["n_photons"]), "candidates": len(fits),
                        "candidates_flagged_poor": sum(r["quality"].startswith("poor") for r in fits)}
    c.text(0.10, 0.10, f"reduced χ² {chi:.1f}:\nflagged “poor”", transform=c.transAxes, fontsize=7, color=ALARM, va="bottom", linespacing=1.2)

    # ---- d: pixel size used against the pixel size implied by the stored field width (SEmProc)
    d = fig.add_axes([0.775, 0.06, 0.225, 0.31])
    ms = em["sem_micrographs"]
    ratios = [header_nm(m) / m["pixel_size_from_field_width_nm"] for m in ms]
    d.axvspan(0.995, 1.005, color="#C9D0D6", lw=0)
    d.axvline(1.0, color=GREY, lw=0.6)
    for i, (m, r) in enumerate(zip(ms, ratios)):
        ok = abs(r - 1) <= 0.005
        d.plot([r], [i], marker="o" if ok else "D", ms=6, mfc=INK if ok else "white", mec=INK if ok else ALARM, mew=1.2)
        refused = m.get("calibration_decision") == "refused_mismatch"
        fate = "refused: no bar,\nexit code 1" if refused else ("used" if ok or m.get("calibration_decision") else "flagged, still used")
        d.text(r + (0.03 if r < 0.9 else -0.03), i + 0.17, f"{m['cols']} px wide\n{header_nm(m):g} nm in header\n{m['pixel_size_from_field_width_nm']:.4g} nm from width\n{fate}",
               fontsize=7, color=INK if ok else ALARM, ha="left" if r < 0.9 else "right", va="bottom", linespacing=1.2)
    d.set_ylim(-0.6, len(ms) + 0.25)
    d.set_xlim(0.40, 1.10)
    d.set_yticks([])
    d.spines["left"].set_visible(False)
    d.set_xlabel("pixel size in header ÷ pixel size\nfrom stored field width")
    letter(d, "d", x=-0.08, y=1.03)
    d.text(0.07, 1.03, "Pixel-size cross-check", transform=d.transAxes, fontsize=9, va="bottom")
    NUMBERS["fig3d"] = [{"file": m["file"], "ratio": r, "calibration_decision": m.get("calibration_decision")} for m, r in zip(ms, ratios)]
    save(fig, out, "figure3_open_data")


# ---------------------------------------------------------------------------------------------------- figure 4
def figure4(timing, out):
    fig = plt.figure(figsize=(W, 2.9))
    a = fig.add_axes([0.075, 0.17, 0.40, 0.67])
    sizes = sorted({r["planes"] for r in timing["scaling"]})
    parts = [("seconds_decode_hash_write", "decode, hash, write", GREY), ("seconds_readback_tifffile", "read-back, tifffile", "#56B4E9"),
             ("seconds_readback_bioformats", "read-back, Bio-Formats", BLUE), ("seconds_other", "metadata, validation, other", "#C9D0D6")]
    NUMBERS["fig4a"] = []
    for i, p in enumerate(sizes):
        rs = [dict(r) for r in timing["scaling"] if r["planes"] == p]
        for r in rs:                                       # what is left of the measured total after the three timed parts
            r["seconds_other"] = r["seconds_total"] - r["seconds_decode_hash_write"] - r["seconds_readback_tifffile"] - r["seconds_readback_bioformats"]
        bottom = 0.0
        med = {k: float(np.median([r[k] for r in rs])) for k, _l, _c in parts}
        for k, lab, colr in parts:
            a.bar(i, med[k], 0.55, bottom=bottom, color=colr, label=lab if i == 0 else None, lw=0)
            bottom += med[k]
        tot = [r["seconds_total"] for r in rs]
        a.plot(np.full(len(tot), i) + np.linspace(-0.12, 0.12, len(tot)), tot, "o", ms=3, mfc="white", mec=INK, mew=0.7, zorder=5,
               label="total of each run" if i == 0 else None)
        mb = rs[0]["uncompressed_MB"]
        total = float(np.median(tot))
        share = float(np.median([(r["seconds_readback_tifffile"] + r["seconds_readback_bioformats"]) / r["seconds_total"] for r in rs]))
        a.text(i, max(tot) * 1.03 + 0.3, f"{mb / total:.0f} MB/s\nread-back {share:.0%}", ha="center", va="bottom", fontsize=7, color=INK, linespacing=1.2)
        NUMBERS["fig4a"].append({"planes": p, "uncompressed_MB": mb, "median_seconds": med, "median_total_seconds": total, "MB_per_s": mb / total,
                                 "readback_share": share, "repeats": len(rs), "all_ok": all(r["status"] == "ok" for r in rs)})
    a.set_xticks(range(len(sizes)))
    a.set_xticklabels([f"{[r for r in timing['scaling'] if r['planes'] == p][0]['uncompressed_MB']:.0f} MB\n{p} planes" for p in sizes])
    a.set_ylabel("seconds")
    a.set_xlabel("synthetic 16-bit stack, uncompressed size")
    a.set_ylim(0, a.get_ylim()[1] * 1.25)
    a.legend(loc="upper left", handlelength=1.0)
    letter(a, "a", x=-0.17, y=1.04)
    a.text(-0.06, 1.04, "Run time of a verified conversion", transform=a.transAxes, fontsize=9, va="bottom")

    b = fig.add_axes([0.585, 0.17, 0.41, 0.67])
    rows = sorted(timing["bfconvert"], key=lambda r: r["uncompressed_MB"])
    x = np.arange(len(rows))
    for xi, r in zip(x, rows):
        b.plot([xi, xi], [r["seconds_bfconvert_with_jvm_start"], r["seconds_lmproc_convert"]], color="#C9D0D6", lw=0.8, zorder=1)
    b.plot(x, [r["seconds_bfconvert_with_jvm_start"] for r in rows], "s", ms=4.5, color=GREY, label="bfconvert, no read-back (own JVM start)")
    b.plot(x, [r["seconds_lmproc_convert"] for r in rows], "o", ms=4.5, color=BLUE, label="LmProc, two read-backs (shared JVM)")
    b.set_xticks(x)
    b.set_xticklabels([f"{r['uncompressed_MB']:.1f}" if r["uncompressed_MB"] < 10 else f"{r['uncompressed_MB']:.0f}" for r in rows])
    b.set_xlabel("public Leica series, uncompressed size (MB)")
    b.set_ylabel("seconds per series")
    b.set_ylim(0, max(max(r["seconds_bfconvert_with_jvm_start"], r["seconds_lmproc_convert"]) for r in rows) * 1.45)
    b.legend(loc="upper left", handlelength=1.0)
    eq = sum(bool(r["planes_equal_to_lmproc_hashes"]) for r in rows)
    b.text(0.04, 0.50, f"same pixels from both converters:\n{eq} of {len(rows)} series, {sum(r['planes'] for r in rows if r['planes_equal_to_lmproc_hashes'])} planes",
           transform=b.transAxes, fontsize=7, ha="left", va="bottom", color=INK, linespacing=1.2)
    letter(b, "b", x=-0.15, y=1.04)
    b.text(-0.04, 1.04, "Against a conversion without read-back", transform=b.transAxes, fontsize=9, va="bottom")
    NUMBERS["fig4b"] = {"series": len(rows), "series_equal": eq, "planes_equal": sum(r["planes"] for r in rows if r["planes_equal_to_lmproc_hashes"]),
                        "sum_seconds_bfconvert": sum(r["seconds_bfconvert_with_jvm_start"] for r in rows),
                        "sum_seconds_lmproc": sum(r["seconds_lmproc_convert"] for r in rows),
                        "sum_seconds_lmproc_decode_hash_write": sum(r["seconds_lmproc_decode_hash_write"] for r in rows),
                        "bfconvert_exit_codes": sorted({r["exit_code"] for r in rows})}
    save(fig, out, "figure4_cost")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--record", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--record-before", default=None,
                    help="record folder of the same runs on the earlier release; Figure 2 then shows both for the metadata rows")
    a = ap.parse_args(argv)
    rec, out = Path(a.record).resolve(), Path(a.out).resolve()
    here = Path(__file__).resolve().parents[2]
    if out == here or here in out.parents:
        raise SystemExit("refused: --out must be outside the clone")
    out.mkdir(parents=True, exist_ok=True)
    load = lambda p: json.loads((rec / p).read_text(encoding="utf-8"))            # noqa: E731
    before = None
    if a.record_before:
        before = json.loads((Path(a.record_before).resolve() / "faults/fault_injection_results.json").read_text(encoding="utf-8"))["summary"]
    figure2(load("faults/fault_injection_results.json"), out, before)
    figure3(load("demo/open_data_results_lm.json"), load("demo/open_data_results_em.json"), rec / "demo/lm/run1/out", out)
    figure4(load("timing/timing_results.json"), out)
    (out / "figure_numbers.json").write_text(json.dumps(NUMBERS, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"wrote three figures and figure_numbers.json to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
