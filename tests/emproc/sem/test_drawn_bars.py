# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Scale bars of SEmProc measured in the finished pictures (since 1.4.1).

Purpose
    The other tests compare numbers of the program with each other. This one looks at the result as a reader does: it
    runs the command line, opens each finished PNG, finds the bar in the pixels, reads its label from the pixels, and
    compares
        bar length in pixels x pixel size stored in the OME-TIFF x reduction of the PNG  =  length in the label
    to within half a pixel (a bar has a whole number of pixels). The pixel size of the OME-TIFF must also be the one
    that was written into the synthetic source file. It covers Zeiss and Hitachi files, several frame sizes, sizes
    from 0.05 nm to 40 um per pixel, 8 and 16 bit, an information bar, and PNGs that were reduced.
    Some microscopes draw their own scale into the image, without a bar behind it. The box of ImProc must leave every
    pixel of it as it is, and every other picture must have its bar at the bottom right.
What is not taken from the program
    Nothing of emproc.sem.png, of the tables or of the configuration gives an expected value. The bar is the white
    rectangle in a black box. The label is read with the table GLYPHS of this file, which was made
    by eye from finished pictures. The reduction is the number of source columns over the number of PNG columns.
Inputs
    synthetic files written by emproc/sem/synthetic.py with the values of CASES
How to run
    python -m unittest discover -s tests/emproc -t .
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import io
import math
import re
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

try:
    from . import _helpers as H
except ImportError:  # run as a script from this folder
    import _helpers as H  # type: ignore

from emproc.sem import synthetic as synth  # noqa: E402

# One character of the label: 7 rows of 5 cells, 1 = white. Read by eye in finished pictures, not copied from the program.
GLYPHS = {
    "00000 00000 00000 00000 00000 00000 00000": " ", "00000 00000 00000 00000 00000 01100 01100": ".",
    "00000 00000 10110 11001 10001 10001 10001": "n", "00000 00000 11010 10101 10101 10101 10101": "m",
    "00000 10001 10001 10001 10011 11101 10000": "\u00b5", "00010 00110 01010 10010 11111 00010 00010": "4",
    "00100 01100 00100 00100 00100 00100 01110": "1", "00110 01000 10000 11110 10001 10001 01110": "6",
    "01110 10001 00001 00010 00100 01000 11111": "2", "01110 10001 10001 01110 10001 10001 01110": "8",
    "01110 10001 10001 01111 00001 00010 01100": "9", "01110 10001 10011 10101 11001 10001 01110": "0",
    "11111 00010 00100 00010 00001 10001 01110": "3", "11111 10000 11110 00001 00001 10001 01110": "5",
    "11111 00001 00010 00100 01000 01000 01000": "7",
}
UNIT_NM = {"nm": 1.0, "\u00b5m": 1e3, "mm": 1e6}


def runs(line):
    """(first, last) of every run of True in a 1-D mask."""
    d = np.flatnonzero(np.diff(np.concatenate([[0], line.astype(np.int8), [0]])))
    return [(int(a), int(b) - 1) for a, b in zip(d[::2], d[1::2])]


def find_bar(a):
    """(first column, last column, top row) of the lowest white rectangle that black encloses on all sides, or None."""
    white, black = a == np.iinfo(a.dtype).max, a == 0
    for y in range(a.shape[0] - 2, 0, -1):
        for x0, x1 in reversed(runs(white[y])):
            if x0 < 1 or x1 > a.shape[1] - 2 or not black[y + 1, x0 - 1:x1 + 2].all():
                continue
            top = y
            while top > 0 and white[top, x0:x1 + 1].all() and black[top, x0 - 1] and black[top, x1 + 1]:
                top -= 1
            if y - top >= 2 and black[top, x0 - 1:x1 + 2].all():
                return x0, x1, top + 1
    return None


def read_label(a, right, bar_top):
    """The text above the bar. It ends at the column `right`, the right end of the bar, with an m, whose last leg is
    one cell wide: that gives the size of a cell. Six cells per character, read from right to left."""
    white, black = a == np.iinfo(a.dtype).max, a == 0
    y1 = bar_top - 1
    while not white[y1, right]:
        y1 -= 1
    cell = 1
    while white[y1, right - cell]:
        cell += 1
    text, x1 = "", right
    while x1 - 5 * cell + 1 >= 0:
        block = (slice(y1 - 7 * cell + 1, y1 + 1), slice(x1 - 5 * cell + 1, x1 + 1))
        if not (white[block] | black[block]).all():
            break                                                  # beside the box: image
        cells = white[block].reshape(7, cell, 5, cell)
        assert (cells.all(axis=(1, 3)) | ~cells.any(axis=(1, 3))).all(), "a cell of the label is not of one colour"
        text = GLYPHS["".join(" " * (r > 0) + "".join("01"[int(v)] for v in cells[r, 0, :, 0]) for r in range(7))] + text
        if text.startswith("  "):
            break
        x1 -= 6 * cell
    return text.strip()


def ome_size_nm(path):
    """PhysicalSizeX and PhysicalSizeY of an OME-TIFF in nm, out of its OME-XML text; None when it holds none."""
    import tifffile
    with tifffile.TiffFile(path) as tif:
        xml = tif.ome_metadata
    sizes = [re.search(rf'PhysicalSize{ax}="([^"]+)"', xml) for ax in "XY"]
    if not all(sizes):
        return None
    assert re.findall(r'PhysicalSize[XY]Unit="([^"]+)"', xml) == ["\u00b5m", "\u00b5m"], "unit of the OME-TIFF"
    return tuple(float(s.group(1)) * 1000.0 for s in sizes)


def zeiss(cols, rows, nm, old=False, **kw):
    """A SmartSEM header for a frame of cols x rows pixels of `nm`: all sizes in it follow from these three values."""
    ov = {"AP_IMAGE_PIXEL_SIZE": f"{nm:.10g} nm", "AP_PIXEL_SIZE": f"{nm * cols / 1024:.10g} nm",
          "AP_WIDTH": f"{nm * cols / 1000:.10g} \u00b5m", "AP_HEIGHT": f"{nm * rows / 1000:.10g} \u00b5m",
          "DP_IMAGE_STORE": f"{cols} * {rows}"}
    unnamed = ["0", "0", "0", f"{nm * cols / 1024 * 1e-9:.9e}", "1.0e+02"]
    return "zeiss", cols, rows, nm, dict(tag=synth.czsem_bytes(ov, ("AP_IMAGE_PIXEL_SIZE",) if old else (), unnamed=unnamed)), kw


def hitachi(cols, rows, magnification, **kw):
    """An S-4800 sidecar, which has no field width: 127 mm / magnification is the width of the picture."""
    nm = 127e6 / magnification / cols
    return "hitachi", cols, rows, nm, dict(overrides={"DataSize": f"{cols}x{rows}", "PixelSize": f"{nm:.10g}",
                                                      "Magnification": str(magnification), "FOV": ""}), kw


def after_jpeg(frame, quality):
    """The 8-bit frame as it is after it was saved as a JPEG and opened again."""
    held = io.BytesIO()
    Image.fromarray(frame).save(held, "JPEG", quality=quality)
    return np.asarray(Image.open(held))


# name -> frame, true size of a pixel in nm, header. Columns that 2, 3 and 7 do not divide leave a partial last block.
CASES = {
    "z_1024": zeiss(1024, 768, 10.0), "z_2048": zeiss(2048, 1536, 1.3371), "z_3072": zeiss(3072, 2304, 37.216),
    "z_512_old_header": zeiss(512, 384, 11.65, old=True), "z_2048_old_header": zeiss(2048, 1536, 5.583, old=True),
    "z_1024_information_bar": zeiss(1024, 768, 111.6, zone=64), "z_1024_16_bit": zeiss(1024, 768, 2.791, dtype=np.uint16),
    "z_0.05_nm": zeiss(1024, 768, 0.05), "z_40_um": zeiss(1024, 768, 40000.0), "z_1025_columns": zeiss(1025, 769, 7.443),
    "h_1280": hitachi(1280, 960, 15000), "h_2560": hitachi(2560, 1920, 90000), "h_640": hitachi(640, 480, 2500),
    "h_5120": hitachi(5120, 3840, 300), "h_1280_upright": hitachi(960, 1280, 20000),
    # the scale of the microscope is part of the image: first column and distance of its eleven strokes (fractions of the columns).
    # The magnifications make the strokes 40, 5, 2000, 100, 30, 50, 20 and 1000 um long: catalog refuses a size that gives no round length
    "h_1280_legend": hitachi(1280, 960, 1000, legend=dict()), "h_1280_legend_tall": hitachi(1280, 960, 10033, legend=dict(places=(0.585, 0.0395), tall=True)),
    "h_2560_legend": hitachi(2560, 1920, 22.5425, legend=dict(places=(0.624, 0.0355))), "h_2560_legend_bright": hitachi(2560, 1920, 500.38, legend=dict(places=(0.5822, 0.0394)), bright=True),
    "h_1280_legend_16_bit": hitachi(1280, 960, 1333.5, legend=dict(), dtype=np.uint16), "h_640_legend": hitachi(640, 480, 800.1, legend=dict()),
    # the picture was a JPEG once, as some microscopes write it: its white is not even any more
    "h_1280_legend_jpeg": hitachi(1280, 960, 2000.25, legend=dict(), jpeg=90), "h_2560_legend_jpeg": hitachi(2560, 1920, 50.165, legend=dict(places=(0.585, 0.0395), tall=True), jpeg=90),
    "z_1024_eleven_lines": zeiss(1024, 768, 7.1, lines=True),                  # Zeiss draws no such scale: lines of the specimen
}


class BarsInFinishedPictures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(prefix="semproc_test_"))              # rule: nothing is deleted
        cls.src = cls.base / "source"
        cls.legends = {}                                                       # name -> frame, first row of the legend
        for i, (name, (vendor, cols, rows, _nm, header, kw)) in enumerate(CASES.items()):
            dtype = kw.get("dtype", np.uint8)
            frame = synth.content(rows=rows, cols=cols, seed=i, dtype=dtype)
            if kw.get("zone"):
                frame = synth.add_smartsem_zone(frame, rows - kw["zone"] - 12, kw["zone"])
            if kw.get("bright"):                                               # full white on three strokes and beside them
                frame[int(0.9 * rows):, int(0.75 * cols):int(0.84 * cols)] = np.iinfo(dtype).max
            if "legend" in kw:
                frame, row, _col = synth.add_hitachi_legend(frame, **kw["legend"])
                if kw.get("jpeg"):
                    frame = after_jpeg(frame, kw["jpeg"])
                cls.legends[name] = frame, row
            if kw.get("lines"):
                frame, _row, _col = synth.add_hitachi_legend(frame)
            if vendor == "zeiss":
                synth.write_zeiss(cls.src / f"{name}.tif", frame=frame, **header)
            else:
                synth.write_hitachi(cls.src, name, frame=frame, **header)

    def measure_all(self, work, **render):
        """Run catalog, convert and render, and hold every finished picture against its label. Returns the largest
        difference in pixels and the set of reductions met."""
        from PIL import Image
        from emproc.sem.tables import read_csv
        cfg = synth.write_config(self.base / f"{work}.yaml", [self.src], self.base / work, render=render)
        code, out, err = H.run_cli(["--config", str(cfg), "--steps", "catalog,convert,render"])
        self.assertEqual(code, 0, out + err)
        ids = {Path(r["file"]).stem: r["id"] for r in read_csv(self.base / work / "catalog" / "micrographs.csv")}
        self.assertEqual(set(ids), set(CASES))
        worst, reductions = 0.0, set()
        places = {r["id"]: r["place"] for r in read_csv(self.base / work / "render" / "scale_bars.csv")}
        for name, (_vendor, cols, _rows, nm, _header, _kw) in CASES.items():
            with self.subTest(picture=name, render=render):
                x_nm, y_nm = ome_size_nm(self.base / work / "convert" / "tif" / f"{ids[name]}.ome.tif")
                self.assertLess(abs(x_nm / nm - 1), 1e-8, "pixel size of the OME-TIFF")
                self.assertEqual(x_nm, y_nm)
                with Image.open(self.base / work / "render" / "png" / f"{ids[name]}__valid.png") as im:
                    a = np.array(im)
                a = a if a.dtype == np.uint8 else a.astype(np.uint16)
                bar = find_bar(a)
                self.assertIsNotNone(bar, "no scale bar in the picture")
                label = read_label(a, bar[1], bar[2])
                number, unit = label.split(" ")
                reduction = math.ceil(cols / a.shape[1])
                expected = float(number) * UNIT_NM[unit] / (x_nm * reduction)
                measured = bar[1] - bar[0] + 1
                self.assertLessEqual(abs(measured - expected), 0.5 + 1e-6,
                                     f"{label} is {expected:.2f} pixels, the bar in the picture has {measured}")
                self.assertGreater(measured, 0.05 * a.shape[1])
                high = bar[2] < a.shape[0] / 2
                self.assertEqual(high, name in self.legends, "place of the bar")
                self.assertEqual(places[ids[name]], "top right" if high else "bottom right")
                if high:
                    frame, row = self.legends[name]
                    self.assert_same_from(a, frame, row, reduction)
                worst = max(worst, abs(measured - expected))
                reductions.add(reduction)
        return worst, reductions

    def assert_same_from(self, a, frame, row, k):
        """The PNG `a` from the first row of the legend down is the source frame, averaged over k x k pixels."""
        rows, cols = (n // k for n in frame.shape)                             # whole blocks only
        whole = frame[:rows * k, :cols * k].reshape(rows, k, cols, k).mean(axis=(1, 3))
        self.assertEqual(int(np.abs(a[row // k:rows, :cols] - np.floor(whole + 0.5)[row // k:]).max()), 0,
                         "the scale of the microscope is covered or changed")

    def test_default_settings(self):
        _worst, reductions = self.measure_all("default")
        self.assertEqual(reductions, {1, 2, 3})

    def test_reduced_pictures(self):
        _worst, reductions = self.measure_all("small", max_px=700)
        self.assertTrue({1, 2, 3, 4, 5, 8} <= reductions, reductions)

    def test_other_bar_lengths(self):
        self.measure_all("series", max_px=1100, series=[1, 2.5, 3, 4, 7.5, 6, 8, 9], scale_bar_fraction=[0.2, 0.4])


class NoScaleInTheSpecimen(unittest.TestCase):
    """Lines and noise of the specimen are not taken for a scale that the microscope drew, and they are looked through
    quickly. A line grating took one to two minutes for each picture, and got "top right" with a wrong reason."""

    def none_and_quick(self, frame, what):
        from emproc.sem import databar
        start = time.perf_counter()
        self.assertIsNone(databar.tick_bar(frame), what)
        self.assertLess(time.perf_counter() - start, 10.0, what)               # it takes less than one second

    def test_line_gratings(self):
        for cols, rows, period in ((1280, 960, 8), (1280, 960, 25), (1280, 960, 60), (2560, 1920, 40)):
            for wide in {2, max(2, period // 10), period // 4}:
                frame = np.full((rows, cols), 60, np.uint8)
                frame[:, np.arange(cols) % period < wide] = 255
                self.none_and_quick(frame, (cols, rows, period, wide))

    def test_noise_in_an_over_exposed_picture(self):
        rng = np.random.default_rng(3)
        for white in (0.5, 0.65, 0.75, 0.80, 0.85, 0.95):
            for cols, rows in ((1280, 960), (2560, 1920)):
                frame = np.where(rng.random((rows, cols)) < white, 255, rng.integers(0, 250, (rows, cols))).astype(np.uint8)
                self.none_and_quick(frame, (white, cols))


    def test_a_row_of_short_lines_or_dots_that_goes_on(self):
        for cols, rows, step, wide, high in ((1024, 768, 40, 5, 24), (1280, 960, 30, 6, 12), (1280, 960, 38, 4, 60), (2560, 1920, 70, 10, 30)):
            frame = np.full((rows, cols), 60, np.uint8)
            y = int(0.9 * rows)
            frame[y:y + high, np.arange(cols) % step < wide] = 255
            self.none_and_quick(frame, (cols, rows, step, wide, high))

    def test_fine_lines_in_a_very_large_picture(self):
        frame = np.full((3000, 16000), 60, np.uint8)
        frame[:, ::3] = 255                                                    # 14 million pairs of lines: they took a minute
        self.none_and_quick(frame, "lines of 3 pixels")

    def test_a_strip_without_room_says_so(self):
        from emproc.sem import png
        frame = np.full((60, 1280), 60, np.uint8)
        _img, facts = png.render_valid(frame, None, None, 5.0, 2048, legend=(30, 700))
        self.assertEqual((facts["place"], "drawn over the scale of the microscope: the image is too low" in facts["reason"]), ("bottom right", True))
        _img, facts = png.render_valid(np.full((600, 1280), 60, np.uint8), None, None, 5.0, 2048, legend=(540, 700))
        self.assertEqual((facts["place"], "drawn over" in facts["reason"]), ("top right", False))


class MeasuringItself(unittest.TestCase):
    """The measurement must be able to fail."""

    @staticmethod
    def picture(bar=100, text="m", cell=2):
        a = np.full((200, 400), 90, np.uint8)
        a[120:190, 100:390] = 0
        a[170:178, 380 - bar:380] = 255
        glyph = next(g for g, c in GLYPHS.items() if c == text).split(" ")
        for r, line in enumerate(glyph):
            for c, v in enumerate(line):
                a[150 + r * cell:150 + (r + 1) * cell, 380 - (5 - c) * cell:380 - (4 - c) * cell] = 255 * int(v)
        return a

    def test_length_and_label(self):
        for bar in (40, 99, 100, 101):
            x0, x1, top = find_bar(self.picture(bar))
            self.assertEqual((x1 - x0 + 1, top), (bar, 170))
            self.assertEqual(read_label(self.picture(bar), x1, top), "m")

    def test_no_bar(self):
        self.assertIsNone(find_bar(np.full((200, 400), 90, np.uint8)))
        self.assertIsNone(find_bar(np.full((200, 400), 255, np.uint8)))


if __name__ == "__main__":
    unittest.main()
