# SPDX-License-Identifier: Apache-2.0
"""Tests of lmproc/oif_pixel_size.py: the pixel size that a FluoView recording (.oif, .oib) states. No public file and no network is needed; the last class
writes small .oif files and reads them with Bio-Formats, and is skipped where lmproc is not found.
Usage:   PYTHONPATH=<code of ImProc> python -m unittest test_oif_pixel_size        (in this folder, lmproc environment)
Credit:  Reilly Perovich, https://orcid.org/0009-0002-2767-9060"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lmproc.oif_pixel_size import number, oif

try:
    from lmproc import bf
except ImportError:
    bf = None
UNITS = {"X": "um", "Y": "um", "C": "Ch", "Z": "nm", "T": "ms", "A": "deg", "L": "nm", "P": "mm", "Q": "Unknown"}


def main_text(order, reference=(8, 8, 0.5, 0.5), saved=None, **axes):
    """{section: {key: value}} of a main text. axes: X=(MaxSize, StartPosition, EndPosition, {other entries})"""
    main = {"Acquisition Parameters Common": {"ImageCaputreDate": "'2030-01-01 10:00:00'"},
            "Axis Parameter Common": {"AxisCount": len(order), "AxisOrder": order}}
    for i, (letter, unit) in enumerate(UNITS.items()):
        n, start, end, *more = axes.get(letter, (0, 0.0, 0.0))
        main[f"Axis {i} Parameters Common"] = {"AxisCode": letter, "AxisName": letter, "MaxSize": n, "StartPosition": start, "EndPosition": end,
                                               "UnitName": unit, "PixUnit": unit, **(more[0] if more else {})}
    w, h, dx, dy = reference
    main["Reference Image Parameter"] = {"ImageWidth": w, "ImageHeight": h, "WidthConvertValue": dx, "HeightConvertValue": dy, "WidthUnit": "um",
                                         "HeightUnit": "um", "ImageDepth": 2, "ValidBitCounts": 12}
    main["ProfileSaveInfo"] = saved or {}
    return main


def metadata(main):
    """The global metadata as Bio-Formats gives them."""
    return {f"[{s}] {k}": str(v) for s, kv in main.items() for k, v in kv.items()}


def image(x, y, z=1):
    return {"size_x": x, "size_y": y, "size_z": z}


def stated(order, *images, **kw):
    out = oif("x.oif", list(images), metadata(main_text(order, **kw)))
    json.dumps(out, allow_nan=False)                                   # it goes into a table as JSON
    return out[0] if len(images) == 1 else out


class Stated(unittest.TestCase):
    def same(self, got, **um):
        for ax in "xyz":
            if ax in um:
                self.assertAlmostEqual(got[f"{ax}_um"], um[ax], delta=1e-9 * um[ax])
                self.assertNotIn(ax, got["not_checked"])
            else:
                self.assertNotIn(f"{ax}_um", got)
                self.assertTrue(got["not_checked"][ax])

    def test_plane(self):
        got = stated("XYC", image(1600, 1600), X=(1600, 0.0, 1271.205), Y=(1600, 0.0, 1271.205), C=(4, 1.0, 4.0))
        self.same(got, x=0.795, y=0.795)
        self.assertIn("single plane", got["not_checked"]["z"])
        self.assertIn("Axis n Parameters Common", got["source"])

    def test_x_is_not_y(self):
        self.same(stated("XYC", image(5, 3), X=(5, 0.0, 1.0), Y=(3, 0.0, 1.0)), x=0.25, y=0.5)

    def test_stack_down_up_below_and_across_zero(self):
        for start, end in ((2586340.0, 2582140.0), (0.0, 4200.0), (-1530410.0, -1526210.0), (2100.0, -2100.0)):
            self.same(stated("XYCZ", image(8, 8, 8), X=(8, 0.0, 3.5), Y=(8, 0.0, 3.5), Z=(8, start, end, {"Interval": 600})), x=0.5, y=0.5, z=0.6)

    def test_stack_with_two_steps(self):
        """The positions of a stack of 9 planes, and 5 planes: by the positions 2 um, by Interval 1 um."""
        got = stated("XYCZ", image(8, 8, 5), X=(8, 0.0, 3.5), Y=(8, 0.0, 3.5), Z=(5, 0.0, 8000.0, {"Interval": 1000}))
        self.same(got, x=0.5, y=0.5)
        self.assertIn("two Z steps", got["not_checked"]["z"])

    def test_stack_without_interval(self):
        self.same(stated("XYCZ", image(8, 8, 5), X=(8, 0.0, 3.5), Y=(8, 0.0, 3.5), Z=(5, 0.0, 8000.0)), x=0.5, y=0.5, z=2.0)

    def test_decimal_comma(self):
        for zero, end in (("0.0", "211,761.0"), ("0,0", "211,761")):
            self.same(stated("XYC", image(1024, 1024), X=(1024, zero, end), Y=(1024, zero, end)), x=0.207, y=0.207)

    def test_line_scan_rows_are_times(self):
        """The line has another number of pixels than the reference image, in which it was drawn; the rows are 1.58 ms apart."""
        line, reference = stated("XTC", image(46, 32766), image(128, 128), reference=(128, 128, 0.05, 0.05),
                                 X=(46, 0.0, 2.25), Y=(1, 0.0, 0.0), T=(32766, 0.0, 51770.28))
        self.same(line, x=0.05)
        self.assertIn("axis T in ms", line["no_length"]["y"])
        self.assertIn("single plane", line["no_length"]["z"])
        self.same(reference, x=0.05, y=0.05)
        self.assertIn("Reference Image Parameter", reference["source"])

    def test_line_scan_of_another_pixel_size_than_the_reference_image(self):
        line, reference = stated("XTC", image(5, 100), image(8, 8), X=(5, 0.0, 0.4), Y=(1, 0.0, 0.0), T=(100, 0.0, 99.0))
        self.same(line, x=0.1)
        self.same(reference, x=0.5, y=0.5)

    def test_xz_scan_rows_are_planes(self):
        got = stated("XZC", image(8, 6), X=(8, 0.0, 3.5), Y=(1, 0.0, 0.0), Z=(6, 0.0, 10000.0))
        self.same(got, x=0.5)
        self.assertEqual(set(got["no_length"]), set("yz"))
        self.assertIn("Z planes", got["no_length"]["y"])

    def test_xzt_scan(self):
        self.same(stated("XZCT", image(8, 6), X=(8, 0.0, 3.5), Y=(1, 0.0, 0.0), Z=(6, 9000.0, -1000.0), T=(3, 0.0, 4000.0)), x=0.5)

    def test_rows_are_wavelengths_in_nm(self):
        got = stated("XLC", image(8, 6), X=(8, 0.0, 3.5), Y=(1, 0.0, 0.0), L=(6, 400.0, 450.0))
        self.same(got, x=0.5)
        self.assertIn("axis L in nm", got["not_checked"]["y"])

    def test_spectral_and_time_series(self):
        self.same(stated("XYCL", image(640, 640), X=(640, 0.0, 1270.332), Y=(640, 0.0, 1270.332), L=(21, 430.0, 640.0)), x=1.988, y=1.988)
        self.same(stated("XYCT", image(64, 64), X=(64, 0.0, 4.158), Y=(64, 0.0, 4.158), T=(100, 0.0, 13024.0)), x=0.066, y=0.066)

    def test_point_scan_and_single_line(self):
        got = stated("TC", image(1, 6), X=(1, 0.0, 0.0), Y=(1, 0.0, 0.0), T=(6, 0.0, 10.0))
        self.same(got)
        self.assertEqual(set(got["no_length"]), set("xyz"))
        self.same(stated("XTC", image(1, 6), X=(1, 0.0, 0.0), Y=(1, 0.0, 0.0), T=(6, 0.0, 10.0)))
        self.same(stated("XYC", image(8, 1), X=(8, 0.0, 3.5), Y=(1, 0.0, 0.0)), x=0.5)

    def test_zero_length(self):
        got = stated("XYC", image(8, 8), X=(8, 0.0, 0.0), Y=(8, 0.0, 3.5))
        self.same(got, y=0.5)
        self.assertIn("no length", got["not_checked"]["x"])

    def test_units(self):
        for unit, um in (("nm", 5e-4), ("mm", 500.0), ("\u00b5m", 0.5), ("\u03bcm", 0.5)):
            self.same(stated("XYC", image(8, 8), X=(8, 0.0, 3.5, {"UnitName": unit}), Y=(8, 0.0, 3.5)), x=um, y=0.5)
        for unit, none in (("deg", True), ("ms", True), ("Pixel", True), ("Unknown", False), ("\ufffdm", False)):  # the last: a lost micro sign
            with self.subTest(unit):
                got = stated("XYC", image(8, 8), X=(8, 0.0, 3.5, {"UnitName": unit}), Y=(8, 0.0, 3.5))
                self.same(got, y=0.5)
                self.assertEqual("x" in got["no_length"], none)

    def test_three_decimals(self):
        got = stated("XYC", image(256, 256), X=(256, 0.0, 0.016 * 255), Y=(256, 0.0, 0.016 * 255))
        self.assertIn("can be up to 6.2 % larger", got["source"])
        self.assertNotIn("larger", stated("XYC", image(8, 8), X=(8, 0.0, 3.5), Y=(8, 0.0, 3.5))["source"])

    def test_other_number_of_pixels(self):
        got, reference = stated("XYC", image(8, 7), image(16, 8), X=(8, 0.0, 3.5), Y=(8, 0.0, 3.5))
        self.same(got, x=0.5)
        self.assertIn("8 for the axis Y, and the image has 7", got["not_checked"]["y"])
        self.same(reference, y=0.5)

    def test_two_sizes_that_are_almost_equal(self):
        """The third decimal, or one pixel in the whole length: not checked. More: the size by the positions, so that the check finds it."""
        ref = (512, 512, 0.414, 0.414)
        for end in (0.4143 * 511, 0.414 * 512):
            got = stated("XYC", image(512, 512), reference=ref, X=(512, 0.0, end), Y=(512, 0.0, 211.554))
            self.same(got, y=0.414)
            self.assertIn("almost equal", got["not_checked"]["x"])
        self.same(stated("XYC", image(512, 512), reference=ref, X=(512, 0.0, 0.418 * 511), Y=(512, 0.0, 211.554)), x=0.418, y=0.414)
        got = stated("XYC", image(100, 640), reference=(100, 640, 1.59, 0.11), X=(100, 0.0, 159.0), Y=(640, 0.0, 70.29))
        self.assertIn("almost equal", got["not_checked"]["x"])
        got = stated("XYC", image(512, 512), reference=(512, 512, 0.004, 0.005), X=(512, 0.0, 0.005 * 511), Y=(512, 0.0, 0.005 * 511))
        self.assertAlmostEqual(got["x_um"], 0.005)                     # 0.001 um is 20 % here
        self.assertNotEqual(got["y_um"], 0.11)                         # 0.11000000000000001: a rounding of the computer is no difference

    def test_reference_image_without_size(self):
        _, reference = stated("XTC", image(5, 100), image(8, 8), reference=(8, 8, 0.5, 0.0), X=(5, 0.0, 2.0), T=(100, 0.0, 99.0))
        self.same(reference, x=0.5)
        self.assertIn("HeightConvertValue is 0", reference["not_checked"]["y"])

    def test_never_raises(self):
        good = metadata(main_text("XYC", X=(8, 0.0, 3.5), Y=(8, 0.0, 3.5)))
        self.assertEqual(oif("x.oib", [], good), [])
        self.assertEqual(oif("x.oib", None, None), [])
        for gmd in ({}, None, {"header": "1"}):
            for got in oif("x.oib", [image(8, 8, 3), image(8, 8)], gmd):
                self.same(got)
        for got in oif("x.oib", [None, {}], good):
            self.same({**got, "not_checked": {"z": "-", **got["not_checked"]}})
        for key in ("EndPosition", "StartPosition", "MaxSize", "UnitName", "AxisCode"):
            for bad in ("", "abc", "nan", "inf", "1.2.3", "1,2,3", "1.234,5", None):
                self.same(oif("x.oib", [image(8, 8)], {**good, f"[Axis 0 Parameters Common] {key}": bad})[0], y=0.5)
        self.same(oif("x.oib", [image(8, 8)], {**good, "[Axis Parameter Common] AxisOrder": ""})[0])
        self.same(oif("x.oib", [image(8, 8)], {**good, "[Axis Parameter Common] AxisOrder": "X"})[0], x=0.5)

    def test_number(self):
        for text, value in (("0,207.0", 0.207), ("0,207", 0.207), ("-0,5", -0.5), ("-1530410.0", -1530410.0), ("1E-3", 1e-3), ("0", 0.0)):
            self.assertEqual(number(text), value)


@unittest.skipIf(bf is None, "lmproc is not on PYTHONPATH")
class WithBioFormats(unittest.TestCase):
    """Small .oif files: what Bio-Formats 8.0.0 gives, and that it passes on the entries that oif_pixel_size.oif takes."""

    def read(self, order, planes, reference=None, times=None, **axes):
        """planes: {name: (rows, columns)}; reference: (rows, columns) of a reference image; times: of the time points, in ms.
        -> infos, check of every series; self.times: of every series (the time increment, the times of its planes, what was changed), in s"""
        import numpy as np
        import tifffile
        from lmproc.plane_times import seconds
        from lmproc.verify import check_pixel_size

        def ini(main):
            return b"\xff\xfe" + "".join(f"[{s}]\r\n" + "".join(f'{k}="{v}"\r\n' if isinstance(v, str) else f"{k}={v}\r\n" for k, v in kv.items())
                                         for s, kv in main.items()).encode("utf-16-le")
        with tempfile.TemporaryDirectory() as tmp:
            path, where = os.path.join(tmp, "x.oif"), "x.oif.files\\"
            os.makedirs(path + ".files")
            references = {f"C{c:03d}-R001": reference for c in range(1, axes["C"][0] + 1)} if reference else {}
            files = {**planes, **references}
            for name, shape in files.items():
                tifffile.imwrite(f"{path}.files/s_{name}.tif", np.zeros(shape, "<u2"), photometric="minisblack", metadata=None, byteorder="<")
                at = {name[i]: int(name[i + 1: i + 4]) for i in range(0, len(name.split("-")[0]), 4)}
                pty = {"File Info": {"DataName": f"s_{name}.tif"}}
                pty.update({f"Axis {i} Parameters": {"Number": at.get(c, 1), "AbsPositionUnitName": u,
                                                     "AbsPositionValue": times[at["T"] - 1] if times and c == "T" else 0.0}
                            for i, (c, u) in enumerate(UNITS.items())})
                with open(f"{path}.files/s_{name}.pty", "wb") as fh:
                    fh.write(ini(pty))
            saved = {f"IniFileName{i}": f"{where}s_{n}.pty" for i, n in enumerate(planes)}
            saved["PtyFileNameThumbnail0"] = where + "s_Thumb.pty"
            saved.update({f"PtyFileNameReference{i}": f"{where}s_{n}.pty" for i, n in enumerate(references)})
            main = main_text(order, saved=saved, **axes)
            with open(path, "wb") as fh:
                fh.write(ini(main))
            self.catalogue = self.rows_of(path)
            with bf.Source(path) as src:
                infos, gmd = [src.series_info(s) for s in range(src.series_count)], src.global_metadata()
                self.times = [(src.pixel_facts(s)["time_increment_s"],
                               [seconds(src.meta.getPlaneDeltaT(s, p)) for p in range(src.meta.getPlaneCount(s))],
                               src.times_corrected.get(s, {})) for s in range(src.series_count)]
            one = [{k: v.replace("\\", "/") for k, v in m.items() if k.startswith("[")} for m in (gmd, metadata(main))]    # Bio-Formats writes paths as the system does
            self.assertEqual(*one)
            return infos, [check_pixel_size(i, v, ".oif") for i, v in zip(infos, oif(path, infos, gmd), strict=True)]

    def rows_of(self, path):
        """The rows that `catalog` writes for this file."""
        import pandas as pd
        from lmproc.catalog import probe_file
        return probe_file(pd.Series({"path": path, "name": "x.oif", "ext": ".oif", "stem": "x", "reason": ""}), {})[0]

    def outcomes(self, check):
        return [check["axes"][ax]["outcome"] for ax in "xyz"]

    def test_stack(self):
        _, (check,) = self.read("XYCZ", {f"C001Z{z:03d}": (8, 8) for z in range(1, 6)},
                                X=(8, 0.0, 3.5), Y=(8, 0.0, 3.5), C=(1, 1.0, 1.0), Z=(5, -4000.0, 4000.0))
        self.assertEqual(self.outcomes(check), ["ok", "ok", "ok"])

    def test_line_scan(self):
        infos, (line, reference) = self.read("XTC", {"C001": (6, 5)}, (8, 8), X=(5, 0.0, 2.0), Y=(1, 0.0, 0.0), C=(1, 1.0, 1.0), T=(6, 0.0, 10.0))
        self.assertEqual((infos[0]["size_x"], infos[0]["size_y"], infos[0]["size_t"]), (5, 6, 1))
        self.assertEqual(self.outcomes(line), ["ok", "no_length", "not_checked"])
        self.assertEqual(line["axes"]["y"]["bioformats_um"], 0.5)           # a length for rows that are times
        self.assertEqual(self.outcomes(reference), ["ok", "ok", "not_checked"])
        # the catalogue gives no height to rows that are times (known issue 603), and keeps that of the reference image
        self.assertEqual([(r["physical_size_x_um"], r["physical_size_y_um"]) for r in self.catalogue], [(0.5, None), (0.5, 0.5)])

    def test_time_series(self):
        """The file states the duration of all time points. Bio-Formats divides it by one less (known issue 152); the planes have the right times."""
        def series(times, end):
            n = len(times)
            infos, _ = self.read("XYCT", {f"C001T{t:03d}": (8, 8) for t in range(1, n + 1)}, times=times,
                                 X=(8, 0.0, 3.5), Y=(8, 0.0, 3.5), C=(1, 1.0, 1.0), T=(n, 0.0, end))
            self.assertEqual(infos[0]["size_t"], n)
            return self.times[0]
        got = series([0.0, 130.24, 260.48, 390.72], 4 * 130.24)
        self.assertEqual(got[0], 0.13024)
        self.assertEqual(list(got[2]), ["Pixels.TimeIncrement(corrected)"])
        self.assertIn("0.173653 s -> 0.13024 s", got[2]["Pixels.TimeIncrement(corrected)"])
        self.assertEqual(series([0.0, 500.0], 1000.0)[0], 0.5)                                                # 1 s without the correction
        got = series([0.0, 100.0, 200.0, 900.0], 1200.0)
        self.assertIsNone(got[0])
        self.assertIn("0.4 s: by the times of the planes, the time points are not at equal", got[2]["Pixels.TimeIncrement(removed)"])
        self.assertEqual(got[1], [0.0, 0.1, 0.2, 0.9])                                                        # they stay

    def test_no_time_between_the_time_points_of_one(self):
        self.read("XTC", {"C001": (6, 5), "C002": (6, 5)}, (8, 8), X=(5, 0.0, 2.0), Y=(1, 0.0, 0.0), C=(2, 1.0, 2.0), T=(6, 0.0, 10.0))
        for increment, _, changes in self.times:
            self.assertIsNone(increment)
            self.assertIn("1 s: the image has one time point", changes["Pixels.TimeIncrement(removed)"])
        self.assertEqual(self.times[0][1], [0.0, 0.0])                                                        # the times of the file
        self.assertEqual(self.times[1][1], [None, None])                                                      # of the reference image: 0, 1 before

    def test_line_of_another_pixel_size(self):
        _, (line, reference) = self.read("XTC", {"C001": (6, 5)}, (8, 8), X=(5, 0.0, 0.4), Y=(1, 0.0, 0.0), C=(1, 1.0, 1.0), T=(6, 0.0, 10.0))
        self.assertEqual(self.outcomes(line), ["mismatch", "no_length", "not_checked"])
        self.assertEqual(reference["outcome"], "ok")

    def test_xz_scan(self):
        _, (check,) = self.read("XZC", {"C001": (6, 8)}, X=(8, 0.0, 3.5), Y=(1, 0.0, 0.0), C=(1, 1.0, 1.0), Z=(6, 0.0, 10000.0))
        self.assertEqual(self.outcomes(check), ["ok", "no_length", "not_checked"])
        self.assertEqual(check["axes"]["y"]["bioformats_um"], 0.5)           # the planes are 2 um apart


if __name__ == "__main__":
    unittest.main()
