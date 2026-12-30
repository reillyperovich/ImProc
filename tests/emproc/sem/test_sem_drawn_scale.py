# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/sem/test_sem_drawn_scale.py -- the scale that a Hitachi microscope drew into the picture as a check of the pixel size.

Purpose
    Up to 1.4.1 a picture that was enlarged back to its first raster, or replaced by another one, kept the status ok and got a wrong scale bar
    (known issue 313): text file and frame agree, and only the picture shows it. The tests ask that
      * both kinds of scale (eleven strokes; the black bar of the TM3000) are measured to the pixel;
      * a right picture reads as before, a wrong one is refused with exit code 1, and never "ok";
      * an agreement does not turn "not_checked" into "ok";
      * the choice for single files (catalog.on_calibration_mismatch_of) holds for these only, and a pattern without a file is named.
How to run
    python -m unittest tests.emproc.sem.test_sem_drawn_scale        (synthetic files only)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import unittest

import numpy as np
import tifffile
from PIL import Image

try:
    from . import _helpers as H
    from .test_sem_silent_faults import Case, S4800
except ImportError:  # run as a script from this folder
    import _helpers as H  # type: ignore
    from test_sem_silent_faults import Case, S4800  # type: ignore

from emproc.sem import databar, drawn_scale, synthetic as synth  # noqa: E402
from emproc.sem.config import ConfigError  # noqa: E402
from emproc.sem.tables import read_csv  # noqa: E402

TM3000 = {"InstructName": "TM3000", "DataSize": "1280x1100", "Magnification": "6000", "PixelSize": "21.35"}


def strokes(length_nm=5000.0, size_nm=9.921875, rows=960, cols=1280, right=1252, low=900, dark=None):
    """A picture with eleven white strokes; the first and the last lie `length_nm` apart (5 um = 503.9 px)."""
    frame = np.clip(synth.content(rows=rows, cols=cols, seed=4), 10, 200).astype(np.uint8)
    if dark is not None:
        frame[:] = dark
    n = round(length_nm / size_nm)
    for x in np.rint(np.linspace(right - n, right, 11)).astype(int):
        frame[low:low + 20, x:x + 2] = 255
    return frame, n


def tm3000(length_nm=10000.0, size_nm=21.35):
    """1280 x 960 of picture, and a white bar whose upper edge holds the black scale."""
    frame = np.full((1100, 1280), 255, np.uint8)
    frame[:960] = np.clip(synth.content(rows=960, cols=1280, seed=6), 5, 240)
    n = round(length_nm / size_nm)
    frame[960:975, 1265 - n:1265] = 0
    frame[960, :1265 - n] = 255
    synth_text = np.random.default_rng(1).random((40, 700)) < 0.3
    frame[1000:1040, 40:740][synth_text] = 0
    return frame, n


class Measure(unittest.TestCase):
    def test_strokes_and_block_to_the_pixel(self):
        for make, kind in ((strokes, "strokes"), (tm3000, "block")):
            with self.subTest(kind):
                frame, n = make()
                got = drawn_scale.measure(frame, databar.detect(frame))
                self.assertEqual(got[1], kind)
                self.assertLessEqual(abs(got[0] - n), 1)

    def test_nothing_where_nothing_was_drawn(self):
        for frame in (synth.content(rows=960, cols=1280), np.zeros((960, 1280), np.uint8), np.full((40, 30), 7, np.uint8)):
            self.assertIsNone(drawn_scale.measure(frame, databar.detect(frame)))
        plain = tm3000()[0]
        plain[960:975] = 255                                            # a white bar without the black scale
        self.assertIsNone(drawn_scale.measure(plain, databar.detect(plain)))

    def test_round_lengths(self):
        for pixels, size, near, agrees in ((504, 9.921875, 5, True), (604, 16.6, 10, True), (176, 5.669643, 1, True),   # public ones
                                           (808, 1209.985, 1000, False),                                  # the public one that is 2.2 % off
                                           (504, 9.921875 * 1.1, 5, False), (504, 9.921875 / 1.5, 3, False), (504, 9.921875 * 2, 10, True)):
            _length, got, _off, ok = drawn_scale.check(pixels, size)
            with self.subTest(pixels=pixels, size=size):
                self.assertEqual((round(got, 9), ok), (near, agrees))


class Runs(Case):
    def put(self, name, frame, values, drop=("FOV",)):
        self.src.mkdir(parents=True, exist_ok=True)
        tifffile.imwrite(self.src / name, frame, metadata=None, photometric="minisblack")
        synth.write_sidecar((self.src / name).with_suffix(".txt"), synth.sidecar_text(name, values, drop=drop))

    def rows(self):
        return {r["relpath"]: r for r in read_csv(self.work / "catalog" / "micrographs.csv")}

    def enlarged(self):
        """The middle of a picture, enlarged to the raster of the text file: DataSize, PixelSize and Magnification still agree."""
        frame, _n = strokes()
        cut = Image.fromarray(frame[240:, 320:]).resize((1280, 960), Image.NEAREST)          # 4/3 larger
        return np.asarray(cut)

    def test_an_enlarged_picture_is_refused(self):
        self.put("right.tif", strokes()[0], S4800)
        self.put("enlarged.tif", self.enlarged(), S4800)
        code, text = self.steps()
        self.assertEqual(code, 1, text)
        good, bad = self.rows()["right.tif"], self.rows()["enlarged.tif"]
        self.assertEqual((good["calibration_check"], good["calibration_decision"], good["drawn_scale_check"], good["pixel_size_x_nm"], good["message"]),
                         ("ok", "vendor", "agrees", "9.921875", ""))
        self.assertEqual((bad["calibration_check"], bad["calibration_decision"], bad["drawn_scale_check"], bad["pixel_size_x_nm"]),
                         ("scale_mismatch", "refused_drawn_scale", "contradicts", ""))
        bars = {b["id"]: b for b in read_csv(self.work / "render" / "scale_bars.csv")}
        self.assertTrue(bars[good["id"]]["bar_label"])
        self.assertFalse(bars[bad["id"]]["bar_label"])
        self.assertIn("contradicts the pixel size", bars[bad["id"]]["reason"])
        errors = [e for e in read_csv(self.work / "catalog" / "errors.csv") if e["severity"] == "error"]
        self.assertEqual([e["id"] for e in errors], [bad["id"]])
        self.assertIn("It should be a round length", errors[0]["message"])
        methods = (self.work / "report" / "METHODS_sem.md").read_text(encoding="utf-8")
        self.assertIn("the scale that the microscope had drawn into the picture contradicted the pixel size", methods)

    def test_the_choice_for_single_files(self):
        self.put("a.tif", self.enlarged(), S4800)
        self.put("b.tif", self.enlarged()[::1, ::1] // 2 + self.enlarged() // 128 * 127, S4800)
        code, text = self.steps(catalog={"on_calibration_mismatch_of": {"a.tif": "pixel_size", "typo*.tif": "pixel_size"}})
        a, b = self.rows()["a.tif"], self.rows()["b.tif"]
        self.assertEqual((code, a["calibration_decision"], a["pixel_size_x_nm"]), (1, "pixel_size_accepted", "9.921875"), text)
        self.assertEqual(a["calibration_check"], "scale_mismatch")                           # never "ok"
        self.assertIn("CONTRADICTED by the picture", a["message"])
        self.assertEqual(b["calibration_decision"], "refused_drawn_scale")
        self.assertIn("names no micrograph with: typo*.tif", text)

    def test_field_width_is_no_way_round(self):
        self.put("a.tif", self.enlarged(), {**S4800, "FOV": "12.700000 um"}, drop=())
        code, _text = self.steps("catalog", catalog={"on_calibration_mismatch": "field_width"})
        self.assertEqual((code, self.rows()["a.tif"]["calibration_decision"]), (1, "refused_drawn_scale"))

    def test_an_agreement_confirms_nothing(self):
        """A TM3000 whose magnification is 3.6 % off, as in a public series: still not_checked, with what the picture shows."""
        self.put("t.tif", tm3000(size_nm=16.6)[0], {**TM3000, "PixelSize": "16.60", "Magnification": "8000"})
        code, text = self.steps()
        row = self.rows()["t.tif"]
        self.assertEqual((code, row["calibration_check"], row["drawn_scale_check"], row["pixel_size_x_nm"]), (0, "not_checked", "agrees", "16.6"), text)
        self.assertIn("NOT CHECKED", row["message"])
        self.assertIn("near the round length 10 um; that does not exclude a factor of 2", row["message"])

    def test_settings_that_are_refused(self):
        for value in ("pixel_size", {"a.tif": "yes"}, {"": "refuse"}, [1]):
            with self.subTest(value), self.assertRaises(ConfigError):
                from emproc.sem.config import Config
                Config({"sources": [str(self.src)], "work_dir": str(self.work), "catalog": {"on_calibration_mismatch_of": value}})


if __name__ == "__main__":
    unittest.main()
