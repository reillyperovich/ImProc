# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.qc.review_sheets -- blinded visual-review contact sheets, rounds 1 and 2 (step review-sheets).

Purpose
    Render the coded images drawn by review-select. No item id, treatment, flag or date is printed, so scoring
    is blind; reference images are mixed in and are not distinguishable by layout: review-select gives them the channel and
    the control scale of the images that they were compared with. Where that is not possible it says so.
    Round 1: 6 coded items per sheet, 3 panels each:
      1. displayed channel, auto-scaled (p1 .. max(p99.9, p1 + 10 robust SD)), grey, with calibrated scale bar;
      2. the same channel on the CONTROL scale: background-subtracted, black = 0, white >= 2 x pooled reference p99.9
         (only where an absolute threshold exists; otherwise the panel says so);
      3. additive merge of all fluorescence channels (blue, cyan, green, yellow, red, far-red = magenta), each auto-scaled.
      Panels are area-averaged to 300 px. An image that would be less than 30 px wide or high then (a line scan) is stretched to 100 px
      in that direction; its scale bar holds along X only and says so: "(X)".
    Round 2: 8 coded items per sheet, 2 panels each: (1) displayed channel auto-scaled with calibrated scale bar;
      (2) additive merge of all fluorescence channels. Panels are area-averaged to 280 px.
    Z stacks and time series are shown as maximum-intensity projections.
Inputs
    round 1: <work>/review/render_list.csv (code, display_channel, fl_channels, um_per_px, population_item, signal_units,
             ctrl_pooled_p99_9), <work>/review/review_key_UNBLINDED.csv (item_id and tif_path of each code) and
             <qc>/intensity/per_image_channel_metrics.csv (background, exposure)
    round 2: <work>/review/render_list_round2.csv (code, display_channel, fl_channels, um_per_px) and
             <work>/review/review_key_round2_UNBLINDED.csv (item_id and tif_path of each code)
    A render list of 1.4.0 or earlier is refused: it can name the wrong channel. review-select with the same seed gives the
    same codes again.
Outputs
    round 1: <work>/review/sheets/sheet_NN.png, <work>/review/render_log.csv
    round 2: <work>/review/sheets2/sheet_NN.png, <work>/review/render_log_round2.csv
    The logs name the codes only, not the items (since 1.4.1); the UNBLINDED key joins them. The scorer needs the folder of the
    sheets and nothing else.
Exit code
    0 every coded item was rendered with its calibrated scale bar; 1 an item could not be rendered ('ERROR ...') or
    its scale bar could not be drawn ('scale bar missing: <reason>', for example an unknown pixel size): such rows of
    the render log are not 'ok' and are counted as errors; an image has other pixels than intensity-metrics measured (since the version after 1.4.2), or the render list was refused; with --qc also when the
    intensity tables failed their checks (lmproc.qc.guards, since 1.4.1: nothing is rendered); 2 --work inside the code repository.
Parameters
    --round 1|2, --work DIR (folder that holds review/, as written by review-select --out <work>/review),
    --qc DIR (round 1)
How to run
    python -m lmproc.qc review-sheets --round 1 --work <work folder> --qc <qc folder>
    python -m lmproc.qc review-sheets --round 2 --work <work folder>
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import json
import os
import re
import sys
import time

import numpy as np
import pandas as pd
from lmproc.qc.guards import bar_length, pixel_size_for_bar
from improc import provenance as _prov   # disclosed provenance record in metadata (docs/PROVENANCE.md)


def _fonts():
    from PIL import ImageFont
    from matplotlib import font_manager
    return (ImageFont.truetype(font_manager.findfont("DejaVu Sans"), 15), ImageFont.truetype(font_manager.findfont("DejaVu Sans"), 12))


def _reduced(w, h, P):
    """(columns, rows, thin) of an image of w x h pixels in a panel of P x P: ONE factor for both directions. An image that would be
    narrower than a tenth of the panel then (a line scan of 46 x 32,766 pixels) could not be seen: its short side gets a third of the
    panel. thin: such an image, whose bar holds along X only (the label says so)."""
    k = P / max(w, h); n = [max(1, round(v * k)) for v in (w, h)]; thin = min(n) < P // 10
    if thin: n[n.index(min(n))] = P // 3
    return n[0], n[1], thin


def _panel(im, P):
    """The image in a P x P panel, as large as _reduced() says (the rest of the panel stays black)."""
    from PIL import Image
    out = Image.new(im.mode, (P, P)); out.paste(im.resize(_reduced(*im.size, P)[:2], Image.BOX), (0, 0)); return out


def _scale_bar(panel, px_um, w, h, font) -> float:
    """Draw a bar and its label in the lower right corner of a square panel that _panel() made from an image of w x h pixels of
    px_um, white with a dark line round them, and return the length in um. The bar lies along X, so the columns of the reduced image
    give its scale. ValueError when no round length suits (guards.bar_length)."""
    from PIL import ImageDraw
    P = panel.size[0]; columns, _, thin = _reduced(w, h, P); um = px_um * w / columns      # um per pixel of the panel along X
    bar_um = bar_length(P * um); n = int(round(bar_um / um)); text = f"{bar_um:g} \u00b5m" + (" (X)" if thin else "")
    d = ImageDraw.Draw(panel); dark, white = (20, 20, 20), (255, 255, 255)
    d.rectangle([P - 13 - n, P - 17, P - 12, P - 10], fill=dark); d.rectangle([P - 12 - n, P - 16, P - 13, P - 11], fill=white)
    x = min(P - 12 - n, P - 3 - int(np.ceil(d.textlength(text, font=font))))      # a long label starts left of its bar: not cut
    d.text((x, P - 34), text, font=font, fill=white, stroke_width=1, stroke_fill=dark)
    return bar_um


def _render_list(WS: str, name: str, key: str):
    """The render list of review-select with the item and the image of each code, which stand in the UNBLINDED key only.
    SystemExit for a list of 1.4.0 or earlier (it holds item_id itself, and can name the wrong channel) and when an image
    cannot be found."""
    from lmproc.qc.schema import ID_DTYPES                       # item ids are text
    rl = pd.read_csv(os.path.join(WS, "review", name), dtype=ID_DTYPES)
    if "item_id" in rl: raise SystemExit(f"{name} was written by review-select of 1.4.0 or earlier, which could choose the wrong channel: run review-select again (the same seed gives the same codes)")
    p = os.path.join(WS, "review", key)
    if not os.path.exists(p): raise SystemExit(f"{key} is not beside {name}: it says which image belongs to a code")
    k = pd.read_csv(p, low_memory=False, dtype=ID_DTYPES)
    rl = rl.merge(k[["code", "item_id", "tif_path"] + [c for c in ("image_sha256",) if c in k]], on="code", how="left", validate="one_to_one")
    if rl.item_id.isna().any(): raise SystemExit(f"{name} and {key} are of two draws: no image for " + ", ".join(rl.code[rl.item_id.isna()].astype(str)))
    return rl


def _blind(e, r) -> str:
    """The text of an error for the log, without the item and the name of its file: the log stands beside the sheets."""
    t = f"{type(e).__name__}: {e}"
    for x in (str(r.tif_path), os.path.basename(str(r.tif_path)), str(r.tif_path).encode("unicode_escape").decode()): t = t.replace(x, "<image of this code>") if x else t
    return t


def _replaced(r) -> str:
    """A text when the image is another one than when its code was drawn (the SHA-256 in the key), or "" (known issue 622)."""
    from lmproc.qc.averages_thumbnails import image_of
    was = getattr(r, "image_sha256", None); now = image_of(r.tif_path) if isinstance(was, str) and not was.startswith("measured:") else ""
    return "another image than the one that review-select drew: run review-select again" if now and now != was else ""


def _shown(r) -> int:
    """The channel to show; a list without one (-1) must not give the last channel of the image."""
    if int(r.display_channel) < 0: raise ValueError("table 03 names no fluorescence channel for this image")
    return int(r.display_channel)


def _not_measured(m, mip) -> str:
    """How the lowest, highest and mean value of the projection differ from those in per_image_channel_metrics.csv, or "". m: the rows of this image and
    channel. The image was then converted again, or replaced, after it was measured: its control scale and its flags are those of the earlier pixels."""
    m = m[m.population == "mip"]
    if not len(m): return ""
    was, now = [float(m[k].iloc[0]) for k in ("raw_min", "raw_max", "raw_mean")], [float(mip.min()), float(mip.max()), float(mip.mean(dtype=np.float64))]
    if was[:2] == now[:2] and abs(was[2] - now[2]) <= 1e-9 * max(1.0, abs(was[2])): return ""
    return "min, max, mean " + ", ".join(f"{x:.6g}" for x in now) + " now, " + ", ".join(f"{x:.6g}" for x in was) + " in the table"


def render_round1(WS: str, QC: str) -> list:
    """Round-1 sheets from <WS>/review/render_list.csv; returns the render log (list of dicts)."""
    import tifffile
    from PIL import Image, ImageDraw
    if not os.path.isdir(QC):
        raise SystemExit(f"QC folder not found: {QC}")
    font, fsm = _fonts()
    P = 300; PER_SHEET = 6
    COL = {"blue": (0.2, 0.4, 1), "cyan": (0, 1, 1), "green": (0, 1, 0), "yellow": (1, 1, 0), "red": (1, 0, 0), "farred": (1, 0, 1)}
    from lmproc.qc.schema import ID_DTYPES                       # item ids are text
    rl = _render_list(WS, "render_list.csv", "review_key_UNBLINDED.csv")
    met = pd.read_csv(os.path.join(QC, "intensity", "per_image_channel_metrics.csv"), low_memory=False, dtype=ID_DTYPES)
    met["channel"] = met["channel"].astype(str)
    def cyx_mip(path):
        """Return (C, Y, X) array: max projection over every axis other than C, Y, X."""
        with tifffile.TiffFile(path) as tf:
            s = tf.series[0]; a = s.asarray(); ax = s.axes
        for i in reversed(range(len(ax))):
            if ax[i] not in "CYX": a = a.max(axis=i)
        ax = "".join(c for c in ax if c in "CYX")
        if "C" not in ax: a = a[None]; ax = "C" + ax
        return np.transpose(a, [ax.index(c) for c in "CYX"])
    def robust(a):
        lo = float(np.percentile(a, 1)); med = float(np.median(a)); below = a[a <= med]
        sd = 1.4826 * float(np.median(np.abs(below - np.median(below)))) if below.size else 0.0
        hi = max(float(np.percentile(a, 99.9)), lo + 10 * max(sd, 1e-6), lo + 1)
        return lo, hi
    def small(a01):
        im = Image.fromarray((np.clip(a01, 0, 1) * 255).astype(np.uint8)); return _panel(im, P)
    os.makedirs(os.path.join(WS, "review", "sheets"), exist_ok=True)
    log = []; strips = []
    for r in rl.itertuples():
        t0 = time.time(); rec = dict(code=r.code, status="ok")
        try:
            a = cyx_mip(r.tif_path); C, H, W = a.shape; c = _shown(r)
            fl = json.loads(r.fl_channels)
            m = met[(met.item_id == r.item_id) & (met.channel == str(c))]
            rec["raw_max_matches_metrics"] = bool(len(m) and float(m.raw_max.max()) == float(a[c].max()))
            if len(m) and (other := _not_measured(m, a[c])): rec["status"] = "not the image that intensity-metrics measured: " + other
            elif other := _replaced(r): rec["status"] = other
            ch = a[c].astype(np.float32); lo, hi = robust(ch)
            p1 = small((ch - lo) / (hi - lo)).convert("RGB")
            # panel 2: control scale
            T = r.ctrl_pooled_p99_9; p2 = Image.new("RGB", (P, P), (40, 40, 40)); d2 = ImageDraw.Draw(p2)
            if isinstance(r.signal_units, str) and pd.notna(T) and len(m):
                mm = m[m.population == r.population_item] if (m.population == r.population_item).any() else m
                bg = float(mm.background.iloc[0]); Tc = float(T)
                if r.signal_units.startswith("counts per"):
                    ex = float(mm.exposure_s.iloc[0]); Tc = Tc * ex
                if np.isfinite(Tc) and Tc > 0:
                    p2 = small((ch - bg) / (2 * Tc)).convert("RGB"); rec["control_scale_T_counts"] = Tc; rec["frac_px_above_T"] = float(((ch - bg) > Tc).mean())
                else: d2.text((10, 140), "no control scale", font=fsm, fill=(200, 200, 200))
            else: d2.text((10, 140), "no absolute control scale", font=fsm, fill=(200, 200, 200))
            # panel 3: merge
            rgb = np.zeros((H, W, 3), np.float32)
            for ci, k in fl:
                x = a[int(ci)].astype(np.float32); l2, h2 = robust(x); x = np.clip((x - l2) / (h2 - l2), 0, 1)
                for j in range(3): rgb[..., j] += x * COL[k][j]
            p3 = _panel(Image.fromarray((np.clip(rgb, 0, 1) * 255).astype(np.uint8)), P)
            # scale bar on panel 1
            try:
                rec["scale_bar_um"] = _scale_bar(p1, pixel_size_for_bar(r.tif_path, r.um_per_px), W, H, fsm)
            except Exception as e:              # no calibrated scale bar: the row must not stay 'ok'
                rec["scale_bar_um"] = None; rec["status"] = ("" if rec["status"] == "ok" else rec["status"] + "; ") + f"scale bar missing: {_blind(e, r)[:120]}"
                ImageDraw.Draw(p1).text((P - 90, P - 20), "no scale bar", font=fsm, fill=(255, 255, 255), stroke_width=1, stroke_fill=(20, 20, 20))
            strip = Image.new("RGB", (3 * P + 70, P + 4), (0, 0, 0)); ds = ImageDraw.Draw(strip)
            ds.text((6, 8), r.code, font=font, fill=(255, 255, 0))
            for j, pim in enumerate((p1, p2, p3)): strip.paste(pim, (70 + j * P, 2))
            strips.append(strip)
        except Exception as e:
            rec["status"] = "ERROR " + _blind(e, r)[:140]
            strip = Image.new("RGB", (3 * P + 70, P + 4), (60, 0, 0)); ImageDraw.Draw(strip).text((6, 8), r.code + " render error", font=font, fill=(255, 255, 0)); strips.append(strip)
        rec["seconds"] = round(time.time() - t0, 1); log.append(rec)
        if len(strips) == PER_SHEET or r.Index == len(rl) - 1:
            n = (r.Index // PER_SHEET) + 1
            sheet = Image.new("RGB", (3 * P + 70, 24 + len(strips) * (P + 4)), (0, 0, 0)); d = ImageDraw.Draw(sheet)
            d.text((70, 4), "channel, auto-scaled", font=fsm, fill=(255, 255, 255)); d.text((70 + P, 4), "control scale (white >= 2x ref p99.9)", font=fsm, fill=(255, 255, 255)); d.text((70 + 2 * P, 4), "merge of fluorescence channels", font=fsm, fill=(255, 255, 255))
            for j, s_ in enumerate(strips): sheet.paste(s_, (0, 24 + j * (P + 4)))
            sheet.save(os.path.join(WS, "review", "sheets", f"sheet_{n:02d}.png")); strips = []
            _prov.embed_png(os.path.join(WS, "review", "sheets", f"sheet_{n:02d}.png"), "lmproc", "qc.review-sheets")
        pd.DataFrame(log).to_csv(os.path.join(WS, "review", "render_log.csv"), index=False)
    _print_result(log, os.path.join(WS, "review", "sheets"), PER_SHEET)
    return log


def _print_result(log, folder, per_sheet):
    """How many rows were drawn, and each reason for one that was not, or not whole, with its number of rows. Then the sheets in
    `folder` that are not of this run: an earlier draw had more images, and its last sheets are still there."""
    from collections import Counter
    bad = Counter(x["status"] for x in log if x["status"] != "ok")
    print("rendered", len(log), "errors", sum(bad.values()))
    for why, n in bad.most_common(5): print(f"  {n} x {why}")
    if len(bad) > 5: print(f"  and {len(bad) - 5} other reason(s): see the render log in review/")
    ours = {f"sheet_{n:02d}.png" for n in range(1, -(-len(log) // per_sheet) + 1)}
    old = sorted(f for f in os.listdir(folder) if re.fullmatch(r"sheet_\d{2,}\.png", f) and f not in ours)
    if old: print(f"NOTE: {len(old)} sheet(s) of an earlier run in {folder} do not belong to this one. Their codes mean other images, and their scale bars can be wrong ones. Delete them: " + ", ".join(old))


def render_round2(WS: str) -> list:
    """Round-2 sheets from <WS>/review/render_list_round2.csv; returns the render log (list of dicts)."""
    import tifffile
    from PIL import Image, ImageDraw
    font, fsm = _fonts()
    P = 280; PER_SHEET = 8
    COL = {"blue": (0.2, 0.4, 1), "cyan": (0, 1, 1), "green": (0, 1, 0), "yellow": (1, 1, 0), "red": (1, 0, 0), "farred": (1, 0, 1)}
    rl = _render_list(WS, "render_list_round2.csv", "review_key_round2_UNBLINDED.csv")
    def cyx_mip(path):
        with tifffile.TiffFile(path) as tf:
            s = tf.series[0]; a = s.asarray(); ax = s.axes
        for i in reversed(range(len(ax))):
            if ax[i] not in "CYX": a = a.max(axis=i)
        ax = "".join(c for c in ax if c in "CYX")
        if "C" not in ax: a = a[None]; ax = "C" + ax
        return np.transpose(a, [ax.index(c) for c in "CYX"])
    def robust(a):
        lo = float(np.percentile(a, 1)); med = float(np.median(a)); below = a[a <= med]
        sd = 1.4826 * float(np.median(np.abs(below - np.median(below)))) if below.size else 0.0
        return lo, max(float(np.percentile(a, 99.9)), lo + 10 * max(sd, 1e-6), lo + 1)
    def small(a01): return _panel(Image.fromarray((np.clip(a01, 0, 1) * 255).astype(np.uint8)), P)
    out = os.path.join(WS, "review", "sheets2"); os.makedirs(out, exist_ok=True)
    log = []; strips = []
    for r in rl.itertuples():
        t0 = time.time(); rec = dict(code=r.code, status="ok")
        try:
            a = cyx_mip(r.tif_path); C, H, W = a.shape; c = _shown(r); fl = json.loads(r.fl_channels)
            if other := _replaced(r): rec["status"] = other
            ch = a[c].astype(np.float32); lo, hi = robust(ch); p1 = small((ch - lo) / (hi - lo)).convert("RGB")
            rgb = np.zeros((H, W, 3), np.float32)
            for ci, k in fl:
                x = a[int(ci)].astype(np.float32); l2, h2 = robust(x); x = np.clip((x - l2) / (h2 - l2), 0, 1)
                for j in range(3): rgb[..., j] += x * COL[k][j]
            p3 = _panel(Image.fromarray((np.clip(rgb, 0, 1) * 255).astype(np.uint8)), P)
            try:
                rec["scale_bar_um"] = _scale_bar(p1, pixel_size_for_bar(r.tif_path, r.um_per_px), W, H, fsm)
            except Exception as e:              # no calibrated scale bar: the row must not stay 'ok'
                rec["scale_bar_um"] = None; rec["status"] = f"scale bar missing: {_blind(e, r)[:120]}"
                ImageDraw.Draw(p1).text((P - 90, P - 20), "no scale bar", font=fsm, fill=(255, 255, 255), stroke_width=1, stroke_fill=(20, 20, 20))
            strip = Image.new("RGB", (2 * P + 70, P + 4), (0, 0, 0)); ImageDraw.Draw(strip).text((6, 8), r.code, font=font, fill=(255, 255, 0))
            strip.paste(p1, (70, 2)); strip.paste(p3, (70 + P, 2)); strips.append(strip)
        except Exception as e:
            rec["status"] = "ERROR " + _blind(e, r)[:140]
            strip = Image.new("RGB", (2 * P + 70, P + 4), (60, 0, 0)); ImageDraw.Draw(strip).text((6, 8), r.code + " error", font=font, fill=(255, 255, 0)); strips.append(strip)
        rec["seconds"] = round(time.time() - t0, 1); log.append(rec)
        if len(strips) == PER_SHEET or r.Index == len(rl) - 1:
            n = (r.Index // PER_SHEET) + 1
            sheet = Image.new("RGB", (2 * P + 70, 24 + len(strips) * (P + 4)), (0, 0, 0)); d = ImageDraw.Draw(sheet)
            d.text((70, 4), "channel, auto-scaled", font=fsm, fill=(255, 255, 255)); d.text((70 + P, 4), "merge of fluorescence channels", font=fsm, fill=(255, 255, 255))
            for j, s_ in enumerate(strips): sheet.paste(s_, (0, 24 + j * (P + 4)))
            sheet.save(os.path.join(out, f"sheet_{n:02d}.png")); strips = []
            _prov.embed_png(os.path.join(out, f"sheet_{n:02d}.png"), "lmproc", "qc.review-sheets")
        pd.DataFrame(log).to_csv(os.path.join(WS, "review", "render_log_round2.csv"), index=False)
    _print_result(log, out, PER_SHEET)
    return log


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m lmproc.qc review-sheets", allow_abbrev=False, description="Blinded visual-review contact sheets.")
    ap.add_argument("--round", type=int, choices=(1, 2), required=True)
    ap.add_argument("--work", required=True, help="folder that holds review/ (render_list*.csv from review-select)")
    ap.add_argument("--qc", default=None, help="QC folder (round 1: intensity/per_image_channel_metrics.csv)")
    ap.add_argument("--work-dir", action="append", default=[], help="work_dir of the lmproc run (catalog_series.csv), when it is not in output_root")
    a = ap.parse_args(argv)
    from lmproc.qc import earlier_sizes
    earlier_sizes.WORK_DIRS[:] = a.work_dir
    from lmproc.qc.guards import intensity_hard_checks, refuse_inside_repository
    refuse_inside_repository({"--work (output <work>/review/sheets*)": a.work})
    if a.round == 1 and not a.qc:
        ap.error("--qc is required for round 1")
    if a.qc:                                   # the grey scale of round 1 comes from the intensity tables
        refusal, note = intensity_hard_checks(os.path.join(a.qc, "intensity"))
        if refusal:
            print(refusal, file=sys.stderr); return 1
        print(note)
    if a.round == 1:
        log = render_round1(a.work, a.qc)
    else:
        log = render_round2(a.work)
    return 1 if any(x["status"] != "ok" for x in log) else 0


if __name__ == "__main__":
    sys.exit(main())
