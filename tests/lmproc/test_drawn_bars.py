# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_drawn_bars.py -- every scale bar is measured in the FINISHED picture, not in the code that draws it.

What is measured, in the pixels of the files that a user gets
    render    the PNGs of render_series, over a grid of image shapes, reductions and pixel sizes; and every kind of PNG: channels,
              merged pictures, time points, colour pictures
    analyse   the intensity figure (PNG and PDF) of analyse_series; the maps of FLIM images that LAS X calculated with and
              without binning
    lmproc.qc the contact sheets of both review rounds, and the averages PDF
How, without a function or a number of lmproc
    Each made-up image holds a RULER: a bright rectangle whose length in micrometres is known, because the test chose the
    pixel size. Bar and ruler are found by their pixels in the finished picture; the bar is then
    (its pixels / the pixels of the ruler) x the length of the ruler long, and that has to be the number in its label. The
    label is read by laying texts drawn here over the picture (find_label), and in the figures of analyse digit by digit, as an
    eye reads it (read_label): there matplotlib shrinks the picture after the label was drawn. What a table or a side file says
    of the bar is compared last.
    So a wrong pixel size, a factor of a reduction that was forgotten, a squeezed picture, a bar that is cut by the edge and a
    rounded label and a digit that lost a stroke all fail here (KNOWN_ISSUES 129, 130, 131, 149, 237).
How to run (repository root; no Java, no network)
    python -m unittest discover -s tests/lmproc -p "test_drawn_bars.py" -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import functools
import io
import json
import math
import os
import shutil
import struct
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for _p in (HERE, REPO):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import lif_files  # noqa: E402
import pandas as pd  # noqa: E402
import yaml  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

WHITE, DARK = (255, 255, 255), (20, 20, 20)
FOLDER = "2030_01_01_Ab_bars"


# ---------------------------------------------------------------------------
# measuring, from the pixels only
# ---------------------------------------------------------------------------
def runs(row):
    """(start, end) of each run of True in a row."""
    d = np.flatnonzero(np.diff(np.concatenate(([0], np.asarray(row, np.int8), [0]))))
    return list(zip(d[::2].tolist(), d[1::2].tolist()))


def find_bar(rgb):
    """(x0, x1, y0, y1) of the widest white rectangle with a dark frame on all four sides; None when there is none that is
    wholly in the picture."""
    white, dark = (rgb == WHITE).all(-1), (rgb == DARK).all(-1)
    h, w = white.shape
    best = None
    for y in range(1, h - 1):
        for a, b in runs(white[y]):
            if b - a < 5 or a == 0 or b == w or not dark[y - 1, a - 1:b + 1].all():
                continue
            y1 = y
            while y1 < h and white[y1, a:b].all() and dark[y1, a - 1] and dark[y1, b]:
                y1 += 1
            if y1 > y and y1 < h and dark[y1, a - 1:b + 1].all() and (best is None or b - a > best[1] - best[0]):
                best = a, b, y, y1
    return best


@functools.lru_cache(maxsize=None)
def drawn_text(text, size, line):
    """(letters, letters with a line of `line` pixels round them), 0 to 1, of a text in DejaVu Sans, as Pillow draws it."""
    import matplotlib
    font = ImageFont.truetype(os.path.join(os.path.dirname(matplotlib.__file__), "mpl-data", "fonts", "ttf", "DejaVuSans.ttf"), size)
    x0, y0, x1, y1 = ImageDraw.Draw(Image.new("L", (1, 1))).textbbox((0, 0), text, font=font, stroke_width=line)
    out = []
    for w in (0, line):
        im = Image.new("L", (math.ceil(x1 - x0), math.ceil(y1 - y0)))
        ImageDraw.Draw(im).text((-x0, -y0), text, font=font, fill=255, stroke_width=w, stroke_fill=255)
        out.append(np.asarray(im, float) / 255)
    ink = np.flatnonzero(out[1].any(0))                              # without the empty columns at both sides: a label may end at the edge
    return [x[:, ink[0]:ink[-1] + 1] for x in out]


NUMBERS = [f"{m * 10.0 ** n:.6f}".rstrip("0").rstrip(".") for n in range(-3, 5) for m in (1, 2, 2.5, 3, 5)]


def find_label(rgb, bar, size, reach=(4, None), more=""):
    """The number (um) of the label that stands above the bar, WHOLLY in the picture; None when no text fits its pixels. size:
    height of the letters in pixels. reach: how many rows and columns from its usual place, centred above the bar, it may be.
    more: words that have to stand behind the unit."""
    h, w = rgb.shape[:2]
    x0, x1, y0, _ = bar
    line = 1
    while y0 - 1 - line >= 0 and (rgb[y0 - 1 - line, x0:x1] == DARK).all():
        line += 1                                                    # the frame of the bar is as wide as the line round the letters
    hits = []
    for number in NUMBERS:
        letters, both = drawn_text(f"{number} \u00b5m{more}", size, line)
        th, tw = both.shape
        if tw > w:
            continue
        full = both > 0.996
        want = DARK[0] + (WHITE[0] - DARK[0]) * letters
        middle = min(max(round((x0 + x1) / 2 - tw / 2), 0), w - tw)       # over the bar, moved into the picture
        side = reach[1] or size // 6 + 1
        for ty in range(max(0, y0 - line - th - reach[0]), max(0, y0 - line - th + 1) + 1):
            for tx in sorted({min(max(middle + d, 0), w - tw) for d in range(-side, side + 1)}):
                part = rgb[ty:ty + th, tx:tx + tw].astype(float)
                if part.shape[:2] == full.shape and np.abs(part - want[..., None])[full].mean() < 6:
                    hits.append((int(full.sum()), float(number)))
    return max(hits)[1] if hits else None


def box_of(ink):
    """The part of a picture that holds its ink (over half of the brightest), brought to 24 x 36 pixels."""
    on = ink > ink.max() / 2
    rows, cols = np.flatnonzero(on.any(1)), np.flatnonzero(on.any(0))
    part = ink[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
    return np.asarray(Image.fromarray((part / part.max() * 255).astype(np.uint8)).resize((24, 36), Image.BOX if len(part) > 36 else Image.BILINEAR), float)


def read_label(rgb, bar):
    """The digits of the label above the bar (first column, last column + 1, first row) of a finished figure, read as an eye
    reads them: the line of white letters above the bar is cut at its gaps, everything before the widest gap is the number, and
    each digit is the one of 0 to 9 that it is most like. A 5 that lost its left stroke is read as a 3. "": no letters."""
    x0, x1, y0 = bar
    ink = rgb[:, max(0, (x0 + x1) // 2 - 55):x1 + 14].astype(float).mean(-1)          # not the page beside the panel
    y1 = y0 - 1
    while y1 > y0 - 14 and not (ink[y1 - 1] > 128).any():
        y1 -= 1
    y = y1
    while y > 0 and (ink[y - 1] > 128).any():
        y -= 1
    letters = runs((ink[y:y1] > 128).any(0)) if y1 - y >= 5 else []
    gaps = [b[0] - a[1] for a, b in zip(letters, letters[1:])]
    said = ""
    for a, b in letters[:gaps.index(max(gaps)) + 1] if gaps else []:
        seen, like = box_of(ink[y:y1, a:b]), {}
        for d in "0123456789":
            want = box_of(drawn_text(d, 60, 1)[0] * 255)
            if seen.std() > 0 and (b - a > (y1 - y) / 3 or d == "1"):
                like[d] = np.corrcoef(want.ravel(), seen.ravel())[0, 1]
        said += max(like, key=like.get) if like else "?"
    return said


def longest_run(mask):
    """Length of the longest run of True in any row of a mask."""
    return max((b - a for row in mask if row.any() for a, b in runs(row)), default=0)


def place_of_bar(rgb):
    """(first column, last column + 1, first row) of the white bar in the dark field of a finished figure: the longest white
    run, up to 12 rows high, that is dark along its whole length above and below and at both ends."""
    white, dark = rgb.min(-1) >= 235, rgb.max(-1) <= 60
    best = None
    for y in range(2, white.shape[0] - 14):
        for a, b in runs(white[y]):
            if b - a < 20 or a < 2 or b + 2 > white.shape[1] or not dark[y - 2:y, a:b].all(1).any() or not (dark[y, a - 2] and dark[y, b + 1]):
                continue
            if dark[y + 1:y + 14, a:b].all(1).any() and (best is None or b - a > best[1] - best[0]):
                best = a, b, y
    return best


def is_ruler(rgb):
    """The pixels of the ruler: neither the black field, nor white (bar, label, the brightest corner)."""
    return (rgb.max(-1) > 60) & (rgb.min(-1) < 200)


def measure_png(rgb):
    """(pixels of the bar, pixels of the ruler, the bar) of a picture without a border; None without a whole bar."""
    bar = find_bar(rgb)
    return None if bar is None else (bar[1] - bar[0], longest_run(is_ruler(rgb[:max(1, bar[2] - 1)])), bar)


def measure_figure(rgb):
    """[(pixels of the bar or 0, pixels of the ruler)] of the image panels of a figure. A panel: a large connected dark
    region (the field of the made-up image) with its bounding box, and a ruler of about 0.4 of its width (a phasor plot has
    none); matplotlib enlarges or reduces it, so edges are a pixel or two soft.
    The bar: the lowest white run in it that is dark at both ends."""
    from scipy import ndimage
    rgb = rgb.astype(int)
    found, _ = ndimage.label(rgb.max(-1) <= 22)
    out = []
    for i, where in enumerate(ndimage.find_objects(found), 1):
        part = rgb[where]
        h, w = part.shape[:2]
        if w < 100 or h < 12 or (found[where] == i).mean() < 0.25 or not is_ruler(part).any():
            continue
        ruler = longest_run(is_ruler(part)[:max(2, int(0.45 * h))])
        if not 0.3 * w < ruler < 0.5 * w:
            continue
        white, bar = part.min(-1) >= 235, 0
        for y in range(h - 1, int(0.4 * h), -1):
            long = [b - a for a, b in runs(white[y]) if b - a >= 8 and 0 < a and b < w]
            if long:
                y = max(0, y - 1)                      # one row up: not the soft edge
                bar = longest_run(white[y:y + 1])
                break
        out.append((bar, ruler))
    return out


# ---------------------------------------------------------------------------
# made-up images
# ---------------------------------------------------------------------------
def ruler_image(h, w, step=1):
    """(image, length of its ruler in pixels): a dark field; the ruler, 120 bright and about 0.4 of the width long, in the upper
    part; a corner of 250, which sets the top of the display range. The ruler starts and ends at a multiple of `step`."""
    a = np.zeros((h, w), np.uint16)
    n, x0 = max(step, int(0.4 * w) // step * step), int(0.05 * w) // step * step
    a[:max(1, h // 5), x0:x0 + n] = 120
    corner = max(1, w // 40)
    a[h - max(1, h // 4):, :corner] = 250
    return a, n


def config(folder):
    with open(os.path.join(REPO, "config", "lmproc", "pipeline.example.yaml"), encoding="utf8") as fh:
        cfg = yaml.safe_load(fh)
    cfg.update(output_root=folder, work_dir=os.path.join(folder, "_pipeline"))
    return cfg


def row_of(folder, base, path="raw/a.vsi", h=0, w=0):
    session = os.path.join(folder, FOLDER)
    for d in ("tif", "meta", "png"):
        os.makedirs(os.path.join(session, d), exist_ok=True)
    chans = [dict(index=0, name="GFP", role="FL", colour="green")]
    return dict(out_tif=os.path.join(session, "tif", base + ".ome.tif"), out_png_dir=os.path.join(session, "png"), out_base=base,
                out_folder=FOLDER, path=path, series=0, name=base, channels=json.dumps(chans), series_class="raw", action="convert",
                enrich=float("nan"), construct="", size_x=w, size_y=h, catalog_version="1.4.1")


def write_ome(path, data, axes, px, py=None):
    import tifffile
    size = {"PhysicalSizeX": px, "PhysicalSizeXUnit": "\u00b5m", "PhysicalSizeY": py or px, "PhysicalSizeYUnit": "\u00b5m"} if px else {}
    tifffile.imwrite(path, data, ome=True, photometric="minisblack", metadata={"axes": axes, **size})


class InAFolder(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="lmproc_bars_")
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)

    def right(self, label, bar_px, ruler_px, ruler_um, soft, what):
        """The bar is as long as its label says, to half a pixel of the image and `soft` pixels of the measurement."""
        self.assertIsNotNone(label, f"{what}: the label cannot be read, or is cut")
        self.assertGreater(ruler_px, 0, what)
        shows = bar_px / ruler_px * ruler_um
        self.assertLessEqual(abs(shows - label), (0.501 + soft) * ruler_um / ruler_px + 1e-9,
                             f"{what}: the label says {label:g} um, the bar of {bar_px} px shows {shows:.4g} um")

    def analysed(self, row):
        from lmproc import analysis
        cfg = config(self.d)
        cfg.setdefault("analysis", {}).setdefault("flim", {})["fit"] = {"models": [1], "tail_models": [1], "irf_models": ["gaussian"], "n_workers": 1}
        acfg = analysis.settings(cfg, REPO)
        with contextlib.redirect_stdout(io.StringIO()):
            res = analysis.analyse_series(row, cfg, {"lmproc": "test", "git_commit": "test", "git_tree_lmproc": "test"}, acfg)
        self.assertEqual(res["errors"], [])
        return analysis.analysis_dir(row, acfg), acfg


# ---------------------------------------------------------------------------
# render
# ---------------------------------------------------------------------------
class TestRenderedPng(InAFolder):
    LONGEST = 1000                                    # render.max_png_px here: a longer image is reduced by a whole number
    # heights and widths of the images
    SHAPES = [(1, 512), (4, 512), (16, 512), (18, 512), (20, 1000), (24, 512), (40, 512), (64, 4096), (120, 9000), (512, 512), (768, 1024),
              (40, 40), (64, 64), (512, 40), (1000, 60), (1500, 128), (2048, 200), (4100, 300), (4097, 4099), (30, 30), (2500, 6000)]
    SIZES = [0.0123, 0.1, 0.65, 7.7]

    def pictures(self, shapes, sizes, y_by_x=1, **scale_bar):
        """Render an image of each shape and pixel size in X (in Y: y_by_x times that): (what, PNG, its row in scale_bars.csv or None, reason, ruler in um)."""
        from lmproc import render
        from lmproc.convert import Projector
        cfg = config(self.d)
        cfg["render"]["scale_bar"].update(scale_bar)
        cfg["render"]["max_png_px"] = self.LONGEST
        for (h, w), px in ((shape, px) for shape in shapes for px in sizes):
            f = math.ceil(max(h, w) / self.LONGEST)
            a, n = ruler_image(h, w, f)
            r = row_of(self.d, f"i{h}x{w}_{px:g}")
            info = dict(size_x=w, size_y=h, rgb_channel_count=1, size_c=1, size_t=1)
            proj = Projector(info, self.LONGEST)
            proj.add_band(a, 0, 0, 0)
            meta = os.path.join(self.d, FOLDER, "meta", r["out_base"])
            proj.save(meta + ".proj.npz", dict(channels=json.loads(r["channels"]), bin=proj.f, size_t=1, size_z=1, physical_size_x_um=px,
                                               physical_size_y_um=px * y_by_x, physical_size_x_source="bioformats"))
            os.makedirs(os.path.dirname(r["out_tif"]), exist_ok=True)
            open(r["out_tif"], "wb").close()                      # `render` asks whether it is there, and reads the projection only
            with open(meta + ".conversion.json", "w", encoding="utf8") as fh:
                json.dump({"status": "ok", "series_info": {"pixel_type": "uint16"}}, fh)
            bars, missing = [], []
            pngs, _ = render.render_series(r, cfg, {"lmproc": "test", "git_commit": "test"}, bars=bars, bars_missing=missing)
            grey = [p for p in pngs if p["variant"].endswith("grey")]
            self.assertEqual(len(grey), 1)
            name = os.path.basename(grey[0]["png"]) if "png" in grey[0] else None
            path = next(os.path.join(r["out_png_dir"], x) for x in os.listdir(r["out_png_dir"]) if x.startswith(r["out_base"] + "__") and "grey" in x)
            with Image.open(path) as im:
                rgb, text = np.asarray(im.convert("RGB")), dict(im.text)
            named = lambda rows: [x for x in rows if os.path.basename(str(x["png"])) == os.path.basename(path)]      # noqa: E731
            yield f"{w} x {h} px of {px} um", rgb, text, named(bars), named(missing), n * px, name

    def check(self, pictures):
        n_bars = 0
        for what, rgb, text, bars, missing, ruler_um, _ in pictures:
            with self.subTest(what):
                got = measure_png(rgb)
                if got is None:                        # no whole bar in the picture: nothing may say that there is one
                    self.assertEqual(bars, [], f"{what}: a bar is recorded and none is in the picture")
                    self.assertTrue(len(missing) == 1 and missing[0]["reason"], what)
                    self.assertEqual(text["ScaleBar"], "none", what)
                    continue
                n_bars += 1
                bar_px, ruler_px, bar = got
                h, w = rgb.shape[:2]
                label = next((v for v in (find_label(rgb, bar, max(10, round(0.035 * side))) for side in dict.fromkeys((h, min(h, w))))
                              if v is not None), None)
                self.right(label, bar_px, ruler_px, ruler_um, 0, what)
                self.assertEqual((len(bars), missing), (1, []), what)
                self.assertAlmostEqual(float(bars[0]["scale_bar_um"]), label, places=9)
                self.assertEqual(int(bars[0]["scale_bar_px_drawn"]), bar_px)
        return n_bars

    def test_the_bar_is_as_long_as_its_label_says(self):
        self.assertGreaterEqual(self.check(self.pictures(self.SHAPES, self.SIZES)), 56)

    def test_merged_and_colour_pictures_and_time_points(self):
        """Every PNG of an image has the bar: each channel in grey and in its colour, the merged pictures, the first time point and the maximum
        over time, and the picture of a colour camera."""
        from lmproc import render
        from lmproc.convert import Projector
        channels = [dict(index=k, name=name, role=role, colour=colour) for k, (name, role, colour) in
                    enumerate((("GFP", "FL", "green"), ("mCherry", "FL", "red"), ("TL", "TL", "grey")))]
        cfg, seen, um = config(self.d), set(), 0.21
        cfg["render"]["max_png_px"] = self.LONGEST
        for (h, w), chans, times in (((512, 512), channels, 2), ((900, 2600), channels, 2), ((900, 2600), channels, 1),
                                     ((900, 2600), [dict(index=0, name="RGB", role="RGB", colour="native")], 1)):
            colour = len(chans) == 1
            a, n = ruler_image(h, w, math.ceil(max(h, w) / self.LONGEST))
            r = dict(row_of(self.d, f"i{h}x{w}_{len(chans)}_{times}"), channels=json.dumps(chans), size_c=len(chans), size_t=times)
            proj = Projector(dict(size_x=w, size_y=h, rgb_channel_count=3 if colour else 1, size_c=3 if colour else len(chans), size_t=times), self.LONGEST)
            for c in range(len(chans)):
                for t in range(times):
                    proj.add_band(np.repeat(a[..., None], 3, -1).astype(np.uint8) if colour else a, 0, c, t)
            meta = os.path.join(self.d, FOLDER, "meta", r["out_base"])
            proj.save(meta + ".proj.npz", dict(channels=chans, bin=proj.f, size_t=times, size_z=1, physical_size_x_um=um, physical_size_y_um=um,
                                               physical_size_x_source="bioformats"))
            with open(meta + ".conversion.json", "w", encoding="utf8") as fh:
                json.dump({"status": "ok", "series_info": {"pixel_type": "uint8" if colour else "uint16"}}, fh)
            bars, missing = [], []
            render.render_series(r, cfg, {"lmproc": "test", "git_commit": "test"}, bars=bars, bars_missing=missing)
            files = {x for x in os.listdir(r["out_png_dir"]) if x.startswith(r["out_base"] + "__")}
            self.assertEqual((missing, {os.path.basename(x["png"]) for x in bars}, len(bars)), ([], files, len(files)))
            for x in bars:
                with self.subTest(x["png"]), Image.open(x["png"]) as im:
                    rgb = np.asarray(im.convert("RGB"))
                    bar_px, ruler_px, bar = measure_png(rgb)
                    self.right(find_label(rgb, bar, max(10, round(0.035 * rgb.shape[0]))), bar_px, ruler_px, n * um, 0, x["png"])
                    self.assertEqual(int(x["scale_bar_px_drawn"]), bar_px)
                    seen.add(x["variant"])
        self.assertTrue(seen >= {"rgb", "merge_noTL", "merge_noTL__t0", "merge_noTL__Tmax", "merge_all__Tmax", "green_red", "ch02_TL_grey__Tmax", "ch00_GFP_green__t0"}, sorted(seen))

    def test_an_image_with_room_for_a_bar_has_one(self):
        shapes = [(18, 512), (20, 1000), (40, 40), (64, 64), (1000, 60), (4096, 300)]
        self.assertEqual(self.check(self.pictures(shapes, [0.1])), len(shapes))

    def test_the_label_has_every_digit(self):
        """render.scale_bar.allowed_mantissas: 2.5 um was labelled "2 um" (KNOWN_ISSUES 130)."""
        seen = [self.check(self.pictures([(512, 512)], [px], allowed_mantissas=[2.5])) for px in (0.0325, 0.325, 3.25)]
        self.assertEqual(seen, [1, 1, 1])

    def test_a_bar_that_holds_along_x_only_says_so(self):
        """Pixels that are not square: the ruler lies along X, so the bar is right, and "(X)" stands behind its unit."""
        for y_by_x in (0.3, 1, 1.008, 5):               # 1.008: a height read with the bar is as right as the rounding of the bar
            for what, rgb, _, bars, missing, ruler_um, _ in self.pictures([(512, 512), (40, 512), (2500, 6000)], [0.1], y_by_x=y_by_x):
                with self.subTest(what, y_by_x=y_by_x):
                    bar_px, ruler_px, bar = measure_png(rgb)
                    size = max(10, round(0.035 * rgb.shape[0]))
                    label, along_x = find_label(rgb, bar, size), find_label(rgb, bar, size, more=" (X)")
                    self.assertEqual((label is None, along_x is None), (y_by_x in (0.3, 5), y_by_x not in (0.3, 5)))
                    self.right(label or along_x, bar_px, ruler_px, ruler_um, 0, what)
                    self.assertEqual((float(bars[0]["scale_bar_um"]), missing), (label or along_x, []))
        for what, rgb, _, bars, _, ruler_um, _ in self.pictures([(40, 40)], [0.1], y_by_x=5):      # no room for the longer label
            bar_px, ruler_px, bar = measure_png(rgb)
            self.right(find_label(rgb, bar, 10), bar_px, ruler_px, ruler_um, 0, what)
            self.assertTrue(bars[0]["anisotropic"], what)

    def test_the_log_names_the_images_whose_bar_holds_along_x_only(self):
        """`python -m lmproc --steps render` on two finished conversions: one warning, with the name of the one image."""
        from lmproc import cli
        from test_cli_strict import filled
        for y_by_x, shape in ((1, (64, 256)), (5, (64, 300))):
            list(self.pictures([shape], [0.1], y_by_x=y_by_x))
        cfg = filled(self.d)
        cfg.update(output_root=self.d, work_dir=os.path.join(self.d, "_pipeline"))
        os.makedirs(cfg["work_dir"], exist_ok=True)
        pd.DataFrame([row_of(self.d, base) for base in ("i64x256_0.1", "i64x300_0.1")]).to_csv(os.path.join(cfg["work_dir"], "catalog_series.csv"), index=False)
        with open(os.path.join(self.d, "c.yaml"), "w", encoding="utf8") as fh:
            yaml.safe_dump(cfg, fh)
        with mock.patch("lmproc.bf.start_jvm"), mock.patch.object(cli, "collect_versions", return_value={"lmproc": "test", "git_commit": "x"}), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["--config", os.path.join(self.d, "c.yaml"), "--steps", "render"]), 0)
        with open(os.path.join(cfg["work_dir"], "run.log"), encoding="utf8") as fh:
            said = [line for line in fh if "along X only" in line]
        self.assertEqual(len(said), 1)
        self.assertIn("the scale bar of 1 image(s) holds along X only", said[0])
        self.assertTrue("i64x300_0.1" in said[0] and "i64x256_0.1" not in said[0], said[0])

    def test_a_bar_that_cannot_be_seen_is_not_claimed(self):
        """A bar in the colour of its frame: the pixels that are counted after the drawing are not the intended ones."""
        for what, _, text, bars, missing, _, _ in self.pictures([(512, 512)], [0.1], bar_rgb=[20, 20, 20]):
            self.assertEqual((bars, text["ScaleBar"]), ([], "none"), what)
            self.assertIn("the drawn bar is", missing[0]["reason"])


# analyse
# ---------------------------------------------------------------------------
def pdf_images(path):
    """The largest picture that is embedded in each page of a PDF (matplotlib brings it to the size of the page), or None."""
    import pypdf
    found = [[np.asarray(x.image.convert("RGB")) for x in page.images] for page in pypdf.PdfReader(path).pages]
    return [max(x, key=lambda a: a.size) if x else None for x in found]


STEP, PERIOD, RATE = 9.696969697e-11, 12.5e-9, 80e6      # of a time-correlated acquisition, in s and Hz


def write_flim_lif(path, series, maps, series_um, map_um, raw=None, raw_um=None, stated=True):
    """A .lif with one image and a FLIM acquisition under it, as LAS X nests them. series, maps: (rows, columns) of the image
    and of the maps that LAS X calculated; *_um: their pixel sizes; raw, raw_um: the same of the acquisition (that of the
    image); stated: False writes a field of 1 m into every map, as LAS X does in maps of a fit. The maps hold the ruler."""
    decay = np.random.default_rng(1).poisson(3 + 2e5 / 20 * np.exp(-np.maximum((np.arange(128) + 0.5) * STEP - 1.6e-9, 0) / 2.6e-9)
                                             * ((np.arange(128) + 0.5) * STEP > 1.6e-9))
    phase = 2 * math.pi * RATE * (np.arange(128) + 0.5) * STEP
    g, s = ((decay * f(phase)).sum() / decay.sum() for f in (np.cos, np.sin))
    photons, _ = ruler_image(*maps, 6)
    photons = photons.astype(float)

    def dims(rows, columns, um, size):
        field = [(n - 1) * um * 1e-6 for n in (columns, rows)] if um else [1, 1]
        return "".join(f'<DimensionDescription DimID="{d}" NumberOfElements="{n}" Origin="0" Length="{f:.10g}" Unit="m" BitInc="0" '
                       f'BytesInc="{b}" />' for d, n, f, b in ((1, columns, field[0], size), (2, rows, field[1], size * columns)))

    name, image, pixels = lif_files.image("scan", ("Green",), lif_files.setting({2: ("Leica/ALEXA 488", "Green")}, {488: 5}),
                                          xy=series[::-1], pixels=ruler_image(*series, 6)[0])
    start, end = image.index("<Dimensions>") + len("<Dimensions>"), image.index("</Dimensions>")
    image = image[:start] + dims(*series, series_um, 2) + image[end:]
    blocks, kids = [("MemBlock_0", pixels), ("MemBlock_1", b"")], ""
    for k, (kind, a) in enumerate((("Phasor Intensity", photons), ("FlimMeanDecayTime 1 ch1", photons * 0 + 2.6e-9),
                                   ("FlimDecayTime 1 ch1", photons * 0 + 2.6e-9), ("FlimAmplitude 1 ch1", photons / 3),
                                   ("ChiSquare 1 ch1", photons / 100 + 0.1), ("Fast Flim", photons * 0 + 3e-9),
                                   ("Phasor Real", photons * 0 + g), ("Phasor Imaginary", photons * 0 + s)), 2):
        kids += (f'<Element Name="{kind}" Visibility="1" CopyOption="1" UniqueID="00000000-0000-0000-0000-0000000001{k:02d}"><Data>'
                 f'<Image TextDescription=""><ImageDescription><Channels><ChannelDescription DataType="1" ChannelTag="0" '
                 f'Resolution="32" NameOfMeasuredQuantity="" Min="0" Max="1" Unit="" LUTName="Gray" IsLUTInverted="0" BytesInc="0" '
                 f'BitInc="0"/></Channels><Dimensions>{dims(*maps, map_um if stated else None, 4)}</Dimensions></ImageDescription>'
                 f'</Image></Data><Memory Size="{a.size * 4}" MemoryBlockID="MemBlock_{k}" /><Children /></Element>')
        blocks.append((f"MemBlock_{k}", a.astype("<f4").tobytes()))
    rows, columns = raw or series
    size = (raw_um or series_um) * 1e-6
    flim = (f'<Element Name="FLIM" Visibility="1" CopyOption="1" UniqueID="00000000-0000-0000-0000-000000000099"><Data>'
            f'<SingleMoleculeDetection IsImage="true"><Dataset><RawData><Format>LMSRAW</Format><LaserPulseFrequency>{RATE}'
            f'</LaserPulseFrequency><ClockPeriod>{STEP}</ClockPeriod><VoxelSizeX>{size:.10g}</VoxelSizeX><VoxelSizeY>{size:.10g}'
            f'</VoxelSizeY><VoxelSizeZ>0</VoxelSizeZ><Dimensions><Dimension><DimensionIdentifier>X</DimensionIdentifier><Size>{columns}'
            f'</Size></Dimension><Dimension><DimensionIdentifier>Y</DimensionIdentifier><Size>{rows}</Size></Dimension></Dimensions>'
            f'<Sequence><SequenceItem><Detectors><Detectors><Name>HyD 1</Name><Identifier>2</Identifier></Detectors></Detectors>'
            f'</SequenceItem></Sequence></RawData><FlimData><LifetimeDecays><NumberChannels>1</NumberChannels><LifetimeDecays><Channel>0'
            f'</Channel><StackPlaneIndex>-1</StackPlaneIndex><RawDataStartTime>{STEP / 2}</RawDataStartTime><RawDataTimeStep>{STEP}'
            f'</RawDataTimeStep><Period>{PERIOD}</Period><RawDataFrequency>{" ".join(map(str, decay))}</RawDataFrequency></LifetimeDecays>'
            f'</LifetimeDecays></FlimData></Dataset></SingleMoleculeDetection></Data><Memory Size="0" MemoryBlockID="MemBlock_1" />'
            f'<Children>{kids}</Children></Element>')
    head = (f'<LMSDataContainerHeader Version="2"><Element Name="test.lif" Visibility="1" CopyOption="1" UniqueID="0"><Memory Size="0" '
            f'MemoryBlockID="MemBlock_x" /><Children><Element Name="{name}" Visibility="1" CopyOption="1" '
            f'UniqueID="00000000-0000-0000-0000-000000000001">{image}<Memory Size="{len(pixels)}" MemoryBlockID="MemBlock_0" /><Children>'
            f'{flim}</Children></Element></Children></Element></LMSDataContainerHeader>')
    with open(path, "wb") as fh:
        text = head.encode("utf-16-le")
        fh.write(struct.pack("<IIBI", 0x70, len(text) + 5, 0x2A, len(text) // 2) + text)
        for block, data in [("MemBlock_x", b""), *blocks]:
            text = block.encode("utf-16-le")
            fh.write(struct.pack("<IIBQBI", 0x70, len(text) + 14, 0x2A, len(data), 0x2A, len(text) // 2) + text + data)


class TestAnalysedFigures(InAFolder):
    def test_intensity_panels(self):
        for h, w, px in ((512, 512, 0.1), (16, 512, 0.1), (100, 2600, 0.33), (700, 1500, 0.65), (1000, 150, 0.1)):
            with self.subTest(f"{w} x {h}"):
                a, n = ruler_image(h, w, 6)
                r = row_of(self.d, f"a{h}x{w}", h=h, w=w)
                write_ome(r["out_tif"], a[None], "CYX", px)
                folder, _ = self.analysed(r)
                stem = os.path.join(folder, f"{r['out_base']}__ch00_intensity")
                with open(stem + ".json", encoding="utf8") as fh:
                    said = json.load(fh)["display"]
                with Image.open(stem + ".png") as im:
                    pictures = [np.asarray(im.convert("RGB")), pdf_images(stem + ".pdf")[0]]
                label = (said["scale_bar"] or {}).get("scale_bar_um")
                f = math.ceil(max(h, w) / 1024)                    # the panel has at most 1024 pixels on its longer side
                if h == 16:
                    self.assertIsNone(label)
                    self.assertIn("too small for a bar", said["scale_bar_missing_reason"])
                    continue
                for kind, rgb in zip(("PNG", "PDF"), pictures):
                    got = measure_figure(rgb)
                    self.assertEqual(len(got), 1, kind)
                    enlarged = got[0][1] / (n / f)                 # pixels of the picture for a pixel of the panel
                    self.right(label, *got[0], n * px, 2 / enlarged, f"{w} x {h}, {kind}")

    def test_labels_of_flat_images_can_be_read(self):
        """The figure shows a picture that is larger than its place without some of its rows and columns. The label has to be
        there for the reader of the finished figure: 50 um must not look like 30 um (known issue 237)."""
        for h, w, px, words in ((486, 1178, 0.33, "50"), (1024, 5118, 0.35, "200"), (1024, 5118, 0.65, "500"), (260, 1024, 0.35, "50"),
                                (301, 9001, 0.1, None), (2000, 100, 0.1, None), (2048, 2048, 0.1, "20")):
            with self.subTest(f"{w} x {h}, {px} um"):
                a, _ = ruler_image(h, w)
                r = row_of(self.d, f"f{h}x{w}_{px}", h=h, w=w)
                write_ome(r["out_tif"], a[None], "CYX", px)
                folder, _ = self.analysed(r)
                stem = os.path.join(folder, f"{r['out_base']}__ch00_intensity")
                with open(stem + ".json", encoding="utf8") as fh:
                    said = json.load(fh)["display"]
                if words is None:
                    self.assertIn("too small for a bar", said["scale_bar_missing_reason"])
                    continue
                self.assertEqual(said["scale_bar"]["scale_bar_um"], float(words))
                with Image.open(stem + ".png") as im:
                    for kind, rgb in (("PNG", np.asarray(im.convert("RGB"))), ("PDF", pdf_images(stem + ".pdf")[0])):
                        self.assertEqual(read_label(rgb, place_of_bar(rgb)), words, kind)

    def test_words_of_a_panel_without_a_bar(self):
        """"no scale bar" can be read in the finished figure: on a bright image, beside a narrow and below a flat one."""
        for h, w, px in ((300, 300, None), (1, 512, 0.1), (20, 1024, None), (2000, 40, 0.1), (1500, 1, 0.1)):
            with self.subTest(f"{w} x {h}"):
                a = np.full((h, w), 250, np.uint16)
                a[:h // 2 or 1, :w // 2 or 1] = 100
                r = row_of(self.d, f"n{h}x{w}", h=h, w=w)
                write_ome(r["out_tif"], a[None], "CYX", px)
                folder, _ = self.analysed(r)
                stem = os.path.join(folder, f"{r['out_base']}__ch00_intensity")
                with Image.open(stem + ".png") as im:
                    grey = np.asarray(im.convert("L"), float)
                self.assertGreater(self.best_match(grey, "no scale bar"), 0.7)

    def test_a_line_longer_than_the_panel_is_shown(self):
        """An image of 2,048 x 1 pixels is not binned to nothing, and the maps of a FLIM image of 4,096 x 3 pixels are made."""
        a = np.full((1, 2048), 200, np.uint16)
        a[:, :1024] = 20
        r = row_of(self.d, "line", h=1, w=2048)
        write_ome(r["out_tif"], a[None], "CYX", 0.1)
        folder, _ = self.analysed(r)
        with open(os.path.join(folder, "line__ch00_intensity.json"), encoding="utf8") as fh:
            said = json.load(fh)["display"]
        self.assertEqual(said["figure_bin"], 1)
        self.assertIn("2048 x 1 pixels is too small for a bar", said["scale_bar_missing_reason"])
        for kind, (label, note, _) in self.maps("thin", series=(3, 4096), maps=(3, 4096), series_um=0.2, map_um=0.2).items():
            self.assertFalse(label, kind)
            self.assertIn("the image of 1365 x 1 pixels is too small for a bar", note, kind)               # binned by 3, not by 4

    @staticmethod
    def best_match(grey, words, size=25):
        """Largest correlation of the drawn words (6 points at 300 dpi = 25 pixels) with any place of the left part of a picture:
        as black letters on the page, or as the dark line of 3 pixels round white letters on an image."""
        from scipy.signal import fftconvolve
        letters, both = drawn_text(words, size, 3)
        field, one, best = grey[:, :max(700, letters.shape[1] + 1)] / 255, np.ones_like(both), 0.0
        spread = fftconvolve(field ** 2, one, "valid") - fftconvolve(field, one, "valid") ** 2 / one.size
        for ink in (letters, both - letters):
            t = ink.mean() - ink                                       # dark ink
            cross = fftconvolve(field, t[::-1, ::-1], "valid")
            best = max(best, float((cross / np.sqrt(np.maximum(spread, 1.0) * (t ** 2).sum())).max()))
        return best

    def maps(self, name, y_by_x=1, **lif):
        """{kind of figure: (label or None, note, [(pixels of the bar, pixels of the ruler)])} of the FLIM maps, PNG at 300 dpi."""
        path = os.path.join(self.d, name + ".lif")
        write_flim_lif(path, **lif)
        r = row_of(self.d, name, path, *lif["series"])
        r["name"] = "scan"
        write_ome(r["out_tif"], ruler_image(*lif["series"], 6)[0][None], "CYX", lif["series_um"], lif["series_um"] * y_by_x)
        self.folder, _ = self.analysed(r)
        out = {}
        for kind in ("lasx_meantau", "lasx_components", "lasx_fitqc", "fastflim", "phasor"):
            stem = os.path.join(self.folder, f"{name}__flim_{kind}_ch1")
            with open(stem + ".json", encoding="utf8") as fh:
                said = json.load(fh)
            with Image.open(stem + ".png") as im:
                out[kind] = said["scale_bar_um"], said["notes"], measure_figure(np.asarray(im.convert("RGB")))
        return out

    def test_figures_of_pixels_that_are_not_square(self):
        """The image and the FLIM maps: "(X)" stands behind the unit in every panel. The labels are read before matplotlib brings
        the panel to the size of the figure, because its letters cannot be compared pixel by pixel afterwards."""
        import matplotlib.axes
        real, panels = matplotlib.axes.Axes.imshow, []
        for y_by_x in (5, 1):
            panels.clear()
            with mock.patch.object(matplotlib.axes.Axes, "imshow", lambda ax, x, *a, **k: panels.append(np.asarray(x)) or real(ax, x, *a, **k)):
                self.maps(f"y{y_by_x}", series=(240, 300), maps=(240, 300), series_um=0.2, map_um=0.2, y_by_x=y_by_x)
            seen = [(x, find_bar(x)) for x in panels if x.ndim == 3 and x.dtype == np.uint8]
            words = [find_label(x, bar, 10, more=" (X)") for x, bar in seen if bar]
            self.assertGreaterEqual(len(words), 6)
            self.assertEqual({w is not None for w in words}, {y_by_x == 5})

    def test_flim_maps_have_the_size_of_their_own_pixels(self):
        """LAS X can calculate a FLIM image with binning: 64 x 64 map pixels for an image of 128 x 128 (KNOWN_ISSUES 149)."""
        for name, series, maps, f in (("same", (240, 300), (240, 300), 1), ("binned2", (480, 600), (240, 300), 2), ("binned3", (601, 902), (200, 300), 3)):
            with self.subTest(name):
                n = ruler_image(*maps, 6)[1]
                for kind, (label, _, panels) in self.maps(name, series=series, maps=maps, series_um=0.2, map_um=0.2 * f).items():
                    self.assertGreaterEqual(len(panels), 1, kind)
                    for bar, ruler in panels:
                        # The bar is a whole number of pixels of the map (33 for 33.3 of 0.6 um), and the figure shows such a pixel with
                        # `enlarged` pixels: half of one, and one pixel of the figure for the reading. How the edges fall depends on the
                        # settings of matplotlib, which other tests in the same process change: alone, this test read 92 of 337, not of 336.
                        enlarged = ruler / n
                        self.right(label, bar, ruler, n * 0.2 * f, 0.501 * enlarged + 1 - 0.501, f"{name} {kind}")

    def test_the_combined_pdf(self):
        """The bars on the pages of <base>__analysis_ALL.pdf, the file that is printed: of the image and of the FLIM maps."""
        from lmproc import combine
        said = self.maps("all", series=(480, 600), maps=(240, 300), series_um=0.2, map_um=0.4)
        with open(os.path.join(self.folder, "all__ch00_intensity.json"), encoding="utf8") as fh:
            image = json.load(fh)["display"]["scale_bar"]["scale_bar_um"]
        with contextlib.redirect_stdout(io.StringIO()):
            made = combine.combine_item(self.folder, "all")
        self.assertEqual(made["status"], "ok", made)
        pages = [x for x in pdf_images(os.path.join(combine.combined_dir_of(self.folder), "all__analysis_ALL.pdf")) if x is not None]
        figures = {"ch00_intensity": (image, 600, 0.2), **{f"flim_{k}_ch1": (v[0], 300, 0.4) for k, v in said.items()}}
        for figure, (label, width, um) in figures.items():
            with self.subTest(figure):
                own = pdf_images(os.path.join(self.folder, f"all__{figure}.pdf"))[0]
                page = next((x for x in pages if np.array_equal(x, own)), None)
                self.assertIsNotNone(page, "the figure is not in the combined PDF")
                panels = measure_figure(page)
                self.assertGreaterEqual(len(panels), 1)
                n = int(0.4 * width) // 6 * 6                          # the ruler (ruler_image)
                for bar, ruler in panels:
                    self.right(label, bar, ruler, n * um, 2.5 / (ruler / n), figure)

    def test_several_flim_images_of_a_series(self):
        """Each has files of its own: up to 1.4.0 those of the last one replaced the others (KNOWN_ISSUES 153)."""
        from lmproc import analysis
        self.assertEqual(analysis.flim_stems("a", ["x/FLIM"]), ["a"])
        self.assertEqual(analysis.flim_stems("a", ["x/FLIM Compressed", "x/FLIM Compressed Crop", "x/b/FLIM Compressed"]),
                         ["a__FLIM_Compressed", "a__FLIM_Compressed_Crop", "a__FLIM_Compressed_2"])
        self.assertEqual(analysis.flim_stems("a", ["x/Flim", "x/FLIM", "x/flim_2"]), ["a__Flim", "a__FLIM_2", "a__flim_2_2"])   # capitals: one file on Windows and macOS
        seen = []
        one = lambda path, image, folder, stem, cfg, um, **_: seen.append((image, stem)) or [dict(file=stem + ".png", kind="k")]      # noqa: E731
        with mock.patch("lmproc.flim.analyse_lif_flim", one), mock.patch.object(analysis, "flim_images_of", lambda *_: ["x/A", "x/B", "x/A"]):
            res = analysis.run_flim_hook(dict(path="x.lif", name="x"), self.d, "s", {}, 0.2, log=lambda *_: None)
        self.assertEqual(seen, [("x/A", "s__A"), ("x/B", "s__B")])
        self.assertEqual([(r["series"], r["file"]) for r in res["index"]], [("s", "s__A.png"), ("s", "s__B.png")])
        self.assertIn("same name", res["errors"][0])
        record = {"status": "ok", "inputs": {"stated_bits": None}, "outputs": ["f__flim_phasor.png"] * 2}
        r = row_of(self.d, "f", os.path.join(self.d, "f.lif"), 512, 512)
        self.assertTrue(analysis.of_an_earlier_reading(r, analysis.settings(config(self.d), REPO), record))

    def test_a_flim_map_of_unknown_pixel_size_has_no_bar(self):
        cases = dict(not_stated=dict(series=(480, 600), maps=(240, 300), series_um=0.2, map_um=0.4, stated=False),
                     another_factor=dict(series=(480, 600), maps=(240, 400), series_um=0.2, map_um=0.3),
                     another_size=dict(series=(240, 300), maps=(240, 300), series_um=0.2, map_um=0.25, raw_um=0.25))
        for name, lif in cases.items():
            with self.subTest(name):
                for kind, (label, note, panels) in self.maps(name, **lif).items():
                    self.assertIsNone(label, kind)
                    self.assertGreaterEqual(len(panels), 1, kind)
                    self.assertEqual([b for b, ruler in panels if b > ruler / 10], [], kind)          # (letters are shorter)
                    self.assertIn("NO SCALE BAR", note, kind)
                    self.assertIn("the map has", note, kind)


class TestFiguresOfEarlierVersions(InAFolder):
    """`analyse` makes figures again whose bar 1.4.0 or earlier can have drawn outside the picture, or too long."""

    def test_which_figures_are_made_again(self):
        from lmproc import analysis
        acfg = analysis.settings(config(self.d), REPO)
        for h, w, again in ((512, 512, False), (100, 512, True), (300, 2000, True), (2000, 300, True), (300, 1700, False)):
            r = row_of(self.d, f"e{h}x{w}", h=h, w=w)
            for x in (0.1, None):
                record = {"status": "ok", "inputs": {"pixel_size_um": {"x": x, "y": x}, "stated_bits": None}, "outputs": []}
                self.assertEqual(analysis.of_an_earlier_reading(r, acfg, record), again and x is not None, (h, w, x))
                self.assertFalse(analysis.of_an_earlier_reading(r, acfg, dict(record, scale_bars_counted=True)))
        r = row_of(self.d, "f", os.path.join(self.d, "f.lif"), 512, 512)
        folder = analysis.analysis_dir(r, acfg)
        os.makedirs(folder)
        for bar, again in ((None, False), (5.0, True)):
            with open(os.path.join(folder, "f__flim_fastflim_ch1.json"), "w", encoding="utf8") as fh:
                json.dump({"scale_bar_um": bar}, fh)
            record = {"status": "ok", "inputs": {"pixel_size_um": {"x": 0.1}, "stated_bits": None}, "outputs": ["f__flim_fastflim_ch1.png"]}
            self.assertEqual(analysis.of_an_earlier_reading(r, acfg, record), again)
            self.assertFalse(analysis.of_an_earlier_reading(r, acfg, dict(record, scale_bars_counted=True)))


    def test_figures_whose_label_lost_strokes_are_made_again(self):
        """An upgrade kept them, although a new run draws another label (known issue 237). Not only very flat images: 1,388 x 1,040 is a camera."""
        from lmproc import analysis
        acfg = analysis.settings(config(self.d), REPO)
        for h, w, total, label, again in ((1024, 1536, 2, "50", True), (1040, 1388, 2, "50", True), (500, 616, 1, "50", True), (486, 1178, 2, "50", True),
                                          (852, 504, 1, "50", False), (2048, 2048, 2, "50", False), (1024, 1024, 1, "50", False), (512, 512, 1, "50", False),
                                          (1024, 1536, 2, None, False)):
            with self.subTest(f"{w} x {h}, {label}"):
                r = row_of(self.d, f"s{h}x{w}{label}", h=h, w=w)
                folder = analysis.analysis_dir(r, acfg)
                os.makedirs(folder, exist_ok=True)
                name = f"{r['out_base']}__ch00_intensity"
                with open(os.path.join(folder, name + ".json"), "w", encoding="utf8") as fh:
                    json.dump({"display": {"display_bin_total": total, "scale_bar": {"label": label} if label else {}}}, fh)
                record = {"status": "ok", "inputs": {"pixel_size_um": {"x": 0.1}, "stated_bits": None}, "outputs": [name + ".png", name + ".pdf"]}
                self.assertEqual(analysis.of_an_earlier_reading(r, acfg, record), again)
                self.assertFalse(analysis.of_an_earlier_reading(r, acfg, dict(record, scale_bars_counted=True)))
        self.assertIn("237", analysis.why_an_earlier_reading({"software": {"lmproc": "1.4.0"}}))
        r = row_of(self.d, "whole", "raw/a.oib", h=520, w=694)                         # through the step: the panel has the room that the rule takes
        write_ome(r["out_tif"], ruler_image(520, 694)[0][None], "CYX", 0.1)
        rooms, draw = [], analysis._display_panel
        with mock.patch.object(analysis, "_display_panel", lambda *a: rooms.append(a[-1]) or draw(*a)):
            folder, _ = self.analysed(r)
        self.assertEqual([tuple(int(n) for n in room) for room in rooms], [analysis.INTENSITY_ROOM])
        path = os.path.join(folder, "whole__analysis.json")
        with open(path, encoding="utf8") as fh:
            record = json.load(fh)
        self.assertEqual(analysis.analysis_status(r, acfg)[0], "ok")
        del record["scale_bars_counted"]                                   # as 1.4.0 wrote it
        with open(path, "w", encoding="utf8") as fh:
            json.dump(record, fh)
        self.assertEqual(analysis.analysis_status(r, acfg)[0], analysis.STATUS_OF_AN_EARLIER_READING)


# ---------------------------------------------------------------------------
# lmproc.qc
# ---------------------------------------------------------------------------
class TestQcPictures(InAFolder):
    CASES = dict(square=(512, 512, 0.1, None), wide=(300, 900, 0.1, None), tall=(900, 300, 0.33, None), small_field=(400, 400, 0.002, None),
                 long_label=(600, 600, 11.3, None), large_field=(500, 500, 230.0, None), from_the_file=(512, 512, 0.1, ""),
                 other_table=(512, 512, 0.1, "100.0"), not_square=(512, 512, 0.1, None), not_in_the_file=(512, 512, 352.777, None),
                 line_scan=(4000, 40, 0.05, None), one_row=(1, 512, 0.1, None))

    def sheet(self, number, panel):
        """{case: (status, um that the log states, the first panel of its row)} of a round of contact sheets."""
        from lmproc.qc import cli
        rows = []
        for case, (h, w, um, table) in self.CASES.items():
            tif = os.path.join(self.d, f"{case}.ome.tif")
            a, _ = ruler_image(h, w, 6)
            write_ome(tif, np.stack([a, a]), "CYX", None if case == "not_in_the_file" else um, um * 2 if case == "not_square" else None)
            rows.append(dict(code=f"W{len(rows):03d}", item_id=case, tif_path=tif, display_channel=0, fl_channels='[[0, "green"], [1, "red"]]',
                             um_per_px=str(um) if table is None else table, ctrl_pooled_p99_9=np.nan, signal_units="", population_item=""))
        os.makedirs(os.path.join(self.d, "review"), exist_ok=True)
        os.makedirs(os.path.join(self.d, "qc", "intensity"), exist_ok=True)
        rows, second = pd.DataFrame(rows), "" if number == 1 else "_round2"                    # as review-select writes them: the key names the images
        rows[["code", "item_id", "tif_path"]].to_csv(os.path.join(self.d, "review", f"review_key{second}_UNBLINDED.csv"), index=False)
        rows.drop(columns=["item_id", "tif_path"]).to_csv(os.path.join(self.d, "review", f"render_list{second}.csv"), index=False)
        pd.DataFrame(columns=["item_id", "channel", "raw_max", "population", "background", "exposure_s"]).to_csv(
            os.path.join(self.d, "qc", "intensity", "per_image_channel_metrics.csv"), index=False)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            cli.main(["review-sheets", "--round", str(number), "--work", self.d] + (["--qc", os.path.join(self.d, "qc")] if number == 1 else []))
        log = pd.read_csv(os.path.join(self.d, "review", "render_log.csv" if number == 1 else "render_log_round2.csv"))
        log = log.set_index(log.code.map(dict(zip(rows.code, rows.item_id))))
        folder = os.path.join(self.d, "review", "sheets" if number == 1 else "sheets2")
        strips = []
        for x in sorted(os.listdir(folder)):
            with Image.open(os.path.join(folder, x)) as im:
                sheet = np.asarray(im.convert("RGB"))
            strips += [sheet[y + 2:y + 2 + panel, 70:70 + panel] for y in range(24, sheet.shape[0] - panel, panel + 4)]
        return {case: (log.status[case], log.scale_bar_um[case], strips[i]) for i, case in enumerate(self.CASES)}

    def test_contact_sheets(self):
        for number, panel in ((1, 300), (2, 280)):
            for case, (status, said, rgb) in self.sheet(number, panel).items():
                with self.subTest(f"round {number}: {case}"):
                    h, w, um, _ = self.CASES[case]
                    if case in ("other_table", "not_square", "not_in_the_file"):
                        self.assertTrue(status.startswith("scale bar missing"), status)
                        self.assertIsNone(find_bar(rgb))
                        continue
                    self.assertEqual(status, "ok")
                    bar_px, ruler_px, bar = measure_png(rgb)
                    n = ruler_image(h, w, 6)[1]
                    thin = case in ("line_scan", "one_row")               # a third of the panel is given to the short side: the bar is right along X only
                    label = find_label(rgb, bar, 12, (8, 40), " (X)" if thin else "")
                    self.right(label, bar_px, ruler_px, n * um, 1.0 * bar_px / ruler_px, case)
                    self.assertAlmostEqual(said, label, places=9)
                    if thin:
                        self.assertGreaterEqual(min(is_ruler(rgb[:panel // 2]).any(0).sum(), is_ruler(rgb[:panel // 2]).any(1).sum()), 20, "too thin to be seen")
                        continue
                    rows = sum(longest_run(row[None]) > ruler_px / 2 for row in is_ruler(rgb[:panel // 2]))
                    # one factor for both directions: the ruler is h // 5 rows high
                    self.assertLessEqual(abs(rows / ruler_px - h // 5 / n), 3 / ruler_px)

    def test_narrow_images_on_the_sheets(self):
        """The width of a reduced image is a whole number of pixels: the bar lies along X and has to be right for that width. The bright field
        is as wide as the image here, so its width in the finished sheet is known to the pixel."""
        from lmproc.qc.review_sheets import _fonts, _panel, _scale_bar
        for panel in (300, 280):
            for h, w, um in ((4000, 40, 0.05), (1364, 49, 0.3), (981, 67, 0.1), (512, 4, 0.1), (1222, 55, 0.1), (2048, 300, 0.1), (900, 110, 0.65), (32766, 46, 0.05)):
                with self.subTest(f"{w} x {h}, panel {panel}"):
                    a = np.zeros((h, w), np.uint8)
                    a[:h // 2] = 120
                    im = _panel(Image.fromarray(a), panel).convert("RGB")
                    said = _scale_bar(im, um, w, h, _fonts()[1])
                    bar_px, columns, bar = measure_png(np.asarray(im))
                    self.assertGreaterEqual(columns, panel // 10)
                    thin = round(w * panel / h) < panel // 10
                    self.assertEqual(find_label(np.asarray(im), bar, 12, (8, 40), " (X)" if thin else ""), said)
                    self.assertLessEqual(abs(bar_px - said / (um * w / columns)), 0.5 + 1e-9)

    def test_flat_and_narrow_pictures_of_the_averages(self):
        """Bar and label of avg-build and avg-summary where they do not fit into the picture, in the pixels of a page of the size that is
        written: the picture is red, so the bar (white in it, black below it) is measured against its width."""
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from lmproc.qc.averages_build import scale_bar
        for h, w, um in ((1, 512, 0.1), (8, 512, 0.1), (10, 512, 0.1), (32, 512, 0.65), (100, 1000, 0.1), (359, 1348, 0.32), (512, 9000, 0.1), (300, 2400, 0.1),
                         (3000, 130, 0.1), (2048, 256, 0.65), (256, 256, 0.004), (256, 341, 0.0011), (32766, 46, 0.05), (256, 256, float("nan")), (1, 512, float("nan"))):
            with self.subTest(f"{w} x {h}, {um} um"):
                fig = plt.figure(figsize=(8.27, 11.69), dpi=400)
                try:
                    ax = fig.add_axes([0.3, 0.4, 0.23, 0.1786])
                    ax.imshow(np.full((h, w, 3), (200, 0, 0), np.uint8), interpolation="nearest")
                    why = scale_bar(ax, um, w, h)
                    ax.set_axis_off()
                    fig.canvas.draw()
                    rgb = np.asarray(fig.canvas.buffer_rgba())[..., :3].astype(int)
                    text, = ax.texts
                    place, page = text.get_window_extent(), ax.get_window_extent()
                    if not np.isfinite(um) or h == 32766:
                        self.assertEqual((text.get_text(), len(ax.lines)), ("no scale bar", 0))
                        self.assertTrue(why)
                    else:
                        self.assertEqual(why, "")
                        black, white = rgb.max(-1) < 40, rgb.min(-1) > 215
                        first, last = int(np.floor(page.x0)), int(np.ceil(page.x1))
                        y0, y1 = fig.bbox.height - page.y1, fig.bbox.height - page.y0       # rows of the picture on the page
                        inside = white[int(np.ceil(y0)):int(y1), first + 1:last - 1]
                        bar = longest_run(inside) if inside.size and longest_run(inside) > 8 else longest_run(black[int(y1):int(y1) + 60])
                        self.assertLessEqual(abs(bar / page.width * w * um - float(text.get_text().split()[0])), 2.5 / page.width * w * um)
                    in_the_picture = place.y0 >= page.y0 and place.y1 <= page.y1 and place.x0 >= page.x0 and place.x1 <= page.x1
                    self.assertTrue(in_the_picture or place.y1 < page.y0, "the text lies on the edge of the picture")
                    self.assertEqual(matplotlib.colors.to_hex(text.get_color()), "#ffffff" if in_the_picture else "#000000")
                    if ax.lines:                                                # the letters do not lie on the bar
                        y = float(ax.lines[0].get_transform().transform(ax.lines[0].get_xydata())[0, 1])
                        self.assertFalse(place.y0 - 1 < y < place.y1 + 1)
                finally:
                    plt.close(fig)

    def test_bar_of_the_averages(self):
        """The bar of avg-build and avg-summary, in the pixels of a page drawn by matplotlib."""
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from lmproc.qc.averages_build import scale_bar
        for h, w, um in ((256, 256, 1.7338), (200, 256, 0.004), (256, 100, 0.65)):
            a, n = ruler_image(h, w, 6)
            fig, ax = plt.subplots(figsize=(6, 6), dpi=200)
            try:
                ax.imshow(a, cmap="gray", vmin=0, vmax=250, interpolation="nearest")
                scale_bar(ax, um, w, h)
                ax.set_axis_off()
                fig.canvas.draw()
                rgb = np.asarray(fig.canvas.buffer_rgba())[..., :3]
                label = float(ax.texts[0].get_text().split()[0])
            finally:
                plt.close(fig)
            (bar, ruler), = measure_figure(rgb)
            self.right(label, bar, ruler, n * um, 2 / (ruler / n), f"{w} x {h}")
        for um in (float("nan"), 0.0, -1.0):
            fig, ax = plt.subplots()
            scale_bar(ax, um, 256, 256)
            self.assertEqual(([t.get_text() for t in ax.texts], len(ax.lines)), (["no scale bar"], 0))
            plt.close(fig)


if __name__ == "__main__":
    unittest.main(verbosity=2)
