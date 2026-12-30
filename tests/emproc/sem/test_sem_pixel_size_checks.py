# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of the second check of the pixel size in SEmProc, and of what is said when there is none (since 1.4.1).

Purpose
    Up to 1.4.0 a micrograph whose file stores no field width (every sidecar of a Hitachi S-4800, for one) was
    used with calibration_check = not_checked and without a word on the screen or in errors.csv; an image that was
    resized after it was saved then got a wrong scale bar. These tests hold:
    * Hitachi without FOV: PixelSize x DataSize columns = 127 mm / Magnification is the second value; a frame that is
      not the DataSize raster is refused; a magnification that does not fit leaves the size not checked;
    * Zeiss without AP_WIDTH and AP_HEIGHT: the fourth unnamed value of the tag is the second value;
    * Zeiss with only ap_pixel_size: the size belongs to the raster the header names, so a crop or a resize with
      unchanged proportions is refused; without a named raster it is never "ok", and for a number of columns that no
      SmartSEM raster has there is no size;
    * a Zeiss image that the header calls an ion-beam image is never "ok": its header holds the sizes of both beams;
    * a pixel size of zero or below or outside 1 pm to 1 mm is no size, a negative field width confirms nothing;
    * a Hitachi image is read with the sidecar that names it; it fails when the sidecar with its own name names another
      image (renamed files) or when several different ones name it and none has its name, and it gets no size when the
      sidecars of byte-identical copies state different ones;
    * the setting field_width does not write a Y size that the stored height contradicts, nor a size that follows from
      the magnification of a file without a field width;
    * whatever stays unchecked or has no size is a warning in errors.csv, in the column message, on the screen and in
      summary.md, with exit code 0; scale_bars.csv repeats the result of the check;
    * render stops for a micrograph whose table and OME-TIFF hold different sizes (catalog run again, convert not), and
      report ends with exit code 1 when table, OME-TIFF and scale bar do not hold one size;
    * tables of an earlier version, and outputs whose source is gone, are named in a warning or an error;
    * files with the same pixels and different pixel sizes are named.
Inputs
    synthetic files written by emproc/sem/synthetic.py; every expected number is written out, not derived from the
    code under test
How to run
    python -m unittest discover -s tests/emproc -t .
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import shutil
import tempfile
import unittest
from pathlib import Path

try:
    from . import _helpers as H
except ImportError:  # run as a script from this folder
    import _helpers as H  # type: ignore

from emproc.sem import fields, hitachi, synthetic as synth, zeiss  # noqa: E402
from emproc.sem.tables import read_csv, write_csv  # noqa: E402

# Relation of a real S-4800 sidecar: 1280 x 960, x10000, 9.921875 nm: 1280 x 9.921875 nm = 12.7 um = 127 mm / 10000.
S4800 = {"DataSize": "1280x960", "PixelSize": "9.921875", "Magnification": "10000"}
# A SmartSEM header without "Image Pixel Size": 1024 x 768, 10 nm, 10.24 um x 7.68 um.
OLD_ZEISS = {"AP_PIXEL_SIZE": "10.00 nm", "AP_WIDTH": "10.24 µm", "AP_HEIGHT": "7.680 µm", "DP_IMAGE_STORE": "1024 * 768"}


def hitachi_fields(cols, rows, drop=("FOV",), **overrides):
    entries, _a = hitachi.parse_sidecar_text(synth.sidecar_text("x.tif", {**S4800, **overrides}, drop=drop))
    return fields.normalise("hitachi", hitachi.entry_map(entries), rows=rows, cols=cols)


def zeiss_fields(cols, rows, overrides=None, drop=(), unnamed=None):
    path = Path(tempfile.mkdtemp(prefix="semproc_test_")) / "a.tif"          # rule: nothing is deleted
    synth.write_zeiss(path, frame=synth.content(rows=8, cols=8),
                      tag=synth.czsem_bytes(overrides=overrides, drop=drop, unnamed=unnamed))
    z = zeiss.read_zeiss(path)
    values = {f"_unnamed_{i:02d}": u for i, u in enumerate(z["unnamed"])}
    values.update((e["key"], e["raw"]) for e in z["entries"])
    return fields.normalise("zeiss", values, rows=rows, cols=cols)


class ZeissIonImage(unittest.TestCase):
    def test_ion_image_is_never_confirmed(self):
        # A FIB-SEM stores the pixel sizes of both beams in every file; the header says which beam made the image.
        for beam, check in (("SEM", "ok"), ("FIB", "not_checked"), ("", "ok")):
            with self.subTest(beam=beam):
                values = {"ap_image_pixel_size": "10.00 nm", "ap_width": "10.24 µm", "ap_height": "7.680 µm",
                          "dp_image_store": "1024 * 768", "dp_fib_imaging": beam, "ap_fib_pixel_size": "37.30 nm"}
                v, _m = fields.normalise("zeiss", values, rows=768, cols=1024)
                self.assertEqual((v["calibration_check"], v["pixel_size_x_nm"]), (check, 10.0))
                self.assertEqual("ion beam" in (fields.unchecked_text(v) or ""), check == "not_checked")
        # A header that contradicts itself is refused, whatever the beam, and every text names the beam.
        values.update(dp_fib_imaging="FIB", ap_width="5.120 µm", ap_height="3.840 µm")
        for policy, size in (("refuse", None), ("field_width", 5.0), ("pixel_size", 10.0)):
            with self.subTest(policy=policy):
                v, _m = fields.normalise("zeiss", values, rows=768, cols=1024)
                self.assertEqual(v["calibration_check"], "mismatch")
                text = fields.apply_calibration_policy(v, policy) or fields.unchecked_text(v)
                self.assertEqual(v["pixel_size_x_nm"], size)
                self.assertRegex(text, r"[Tt]he header calls this an image of the ion beam \(FIB Imaging = FIB\)")
                self.assertEqual(text.count("ion beam"), 1)


class HitachiWithoutFieldWidth(unittest.TestCase):
    def test_magnification_confirms_the_size(self):
        v, _m = hitachi_fields(1280, 960)
        self.assertEqual((v["calibration_check"], v["pixel_size_x_nm"]), ("ok", 9.921875))
        self.assertEqual(v["calibration_basis"], "PixelSize x DataSize = 127 mm / Magnification")
        self.assertLess(v["calibration_rel_diff"], 1e-9)

    def test_resized_image_is_refused(self):
        for cols, rows in ((640, 480), (2560, 1920), (1000, 960)):                 # halved, doubled, cropped
            with self.subTest(cols=cols):
                v, _m = hitachi_fields(cols, rows)
                self.assertEqual(v["calibration_check"], "mismatch")
                self.assertAlmostEqual(v["pixel_size_field_width_nm"], 12700.0 / cols, places=9)
                text = fields.apply_calibration_policy(v, "refuse")
                self.assertIn("treated as uncalibrated", text)
                self.assertIsNone(v["pixel_size_x_nm"])

    def test_resized_image_is_refused_whatever_the_magnification(self):
        v, _m = hitachi_fields(640, 480, Magnification="7000")
        self.assertEqual((v["calibration_check"], v["calibration_basis"]), ("mismatch", "PixelSize x DataSize"))

    def test_magnification_that_does_not_fit_leaves_it_unchecked(self):
        for text, part in (("5000", "is 0.5 times 127 mm / Magnification"), ("", "no readable Magnification"), ("0", "no readable Magnification"),
                           ("x20000", "the Magnification 'x20000' cannot be read"), ("20000 mm", "the Magnification '20000 mm' cannot be read")):
            with self.subTest(magnification=text):
                v, _m = hitachi_fields(1280, 960, Magnification=text)
                self.assertEqual((v["calibration_check"], v["pixel_size_x_nm"]), ("not_checked", 9.921875))
                self.assertIn(part, v["calibration_basis"])
                self.assertIn("NOT CHECKED", fields.unchecked_text(v))

    def test_photograph_width_of_the_tm3000(self):
        # A real TM3000 sidecar: 1280 x 1100, x200, 640.63 nm; its picture shows 500 um = 781 pixels = 640.2 nm.
        real = {"DataSize": "1280x1100", "PixelSize": "640.63", "Magnification": "200"}
        v, _m = hitachi_fields(1280, 1100, InstructName="TM3000", **real)
        self.assertEqual((v["calibration_check"], v["calibration_basis"]),
                         ("ok", "PixelSize x DataSize = 164 mm / Magnification"))
        v, _m = hitachi_fields(1280, 1100, InstructName="S-4800", **real)
        self.assertEqual((v["calibration_check"], v["calibration_basis"]),
                         ("mismatch", "127 mm / Magnification, the field width of a S-4800"))
        # The three TM3000 of the public files have 162, 164 and 170 mm: a small difference confirms nothing and refutes nothing.
        v, _m = hitachi_fields(1280, 1100, InstructName="TM3000", DataSize="1280x1100", PixelSize="16.60", Magnification="8000")
        self.assertEqual((v["calibration_check"], v["pixel_size_x_nm"]), ("not_checked", 16.6))
        self.assertIn("PixelSize x DataSize is 1.036 times 164 mm / Magnification. It is used all the same", fields.unchecked_text(v))

    def test_a_pixel_size_and_a_magnification_that_contradict_each_other(self):
        for changed in ({"PixelSize": "19.84375"}, {"PixelSize": "9.921875", "Magnification": "20000"}, {"PixelSize": "0.009921875"}):
            with self.subTest(changed=changed):
                v, _m = hitachi_fields(1280, 960, InstructName="S-4800", **changed)
                self.assertEqual(v["calibration_check"], "mismatch")
                self.assertIn("127 mm / Magnification, the field width of a S-4800", fields.apply_calibration_policy(v, "refuse"))
                self.assertIsNone(v["pixel_size_x_nm"])
                # For a model that was not measured it is not known whether the rule holds: named, not refused.
                v, _m = hitachi_fields(1280, 960, InstructName="SU9999", **changed)
                self.assertEqual(v["calibration_check"], "not_checked")
                self.assertIn("a rule not tested for the model SU9999", fields.unchecked_text(v))

    def test_no_pixel_size_is_taken_from_the_magnification(self):
        # No field width is stored: the magnification can contradict the size of the header, and never gives one.
        for policy, size, decision in (("refuse", None, "refused_mismatch"), ("field_width", None, "refused_mismatch"),
                                       ("pixel_size", 9.921875, "pixel_size_accepted")):
            with self.subTest(policy=policy):
                v, _m = hitachi_fields(1280, 960, InstructName="S-4800", Magnification="20000")
                text = fields.apply_calibration_policy(v, policy)
                self.assertEqual((v["pixel_size_x_nm"], v["pixel_size_y_nm"], v["calibration_decision"]), (size, size, decision))
                self.assertEqual(text is None, policy == "pixel_size")
                if text:
                    self.assertIn("The file holds no field width that can be read, and no pixel size is taken from the magnification", text)
        # A cropped or resized frame: both values are stored in the header, and field_width takes the second one.
        v, _m = hitachi_fields(640, 480)
        self.assertIsNone(fields.apply_calibration_policy(v, "field_width"))
        self.assertEqual((v["pixel_size_x_nm"], v["calibration_basis"]), (19.84375, "PixelSize x DataSize = 127 mm / Magnification"))

    def test_other_rows_than_the_header_names(self):
        # The data bar cut off (size right) or the image squeezed (size right for X only): the file does not say which.
        v, _m = hitachi_fields(1280, 800)
        self.assertEqual((v["calibration_check"], v["pixel_size_x_nm"]), ("not_checked", 9.921875))
        self.assertIn("the header names 960 rows and the image has 800: rows were cut off", fields.unchecked_text(v))
        v, _m = hitachi_fields(1280, 959)                               # one row, as some instruments leave out
        self.assertEqual(v["calibration_check"], "ok")

    def test_without_data_size_unchecked(self):
        v, _m = hitachi_fields(1280, 960, drop=("FOV", "DataSize"))
        self.assertEqual((v["calibration_check"], v["calibration_basis"]),
                         ("not_checked", "no readable FOV and no DataSize in the sidecar"))

    def test_stored_field_width_comes_first(self):
        v, _m = hitachi_fields(1280, 960, drop=(), FOV="25.4 \u03bcm")
        self.assertEqual((v["calibration_check"], v["calibration_basis"]), ("mismatch", "stored field width"))


class ZeissWithoutFieldWidth(unittest.TestCase):
    DROP = ("AP_WIDTH", "AP_HEIGHT")

    def test_fourth_unnamed_value_confirms_the_size(self):
        v, _m = zeiss_fields(320, 256, drop=self.DROP)                 # 3.90625 nm x 1024 = 4.000 um = 320 x 12.5 nm
        self.assertEqual((v["calibration_check"], v["calibration_basis"]),
                         ("ok", "fourth unnamed value of the tag x 1024"))

    def test_resized_image_is_refused(self):
        v, _m = zeiss_fields(160, 128, drop=self.DROP)
        self.assertEqual((v["calibration_check"], v["pixel_size_field_width_nm"]), ("mismatch", 25.0))

    def test_no_value_at_all_is_unchecked(self):
        for unnamed in (("0", "0", "0", "0", "0"), ("0", "0"), ("0", "0", "0", "text", "0")):
            with self.subTest(unnamed=unnamed):
                v, _m = zeiss_fields(320, 256, drop=self.DROP, unnamed=unnamed)      # ap_pixel_size is a second value
                self.assertEqual((v["calibration_check"], v["calibration_basis"]), ("ok", "ap_pixel_size x 1024"))
                v, _m = zeiss_fields(320, 256, drop=self.DROP + ("AP_PIXEL_SIZE",), unnamed=unnamed)
                self.assertEqual((v["calibration_check"], v["pixel_size_x_nm"]), ("not_checked", 12.5))
                v, _m = zeiss_fields(160, 128, drop=self.DROP + ("AP_PIXEL_SIZE",), unnamed=unnamed)     # not the raster 320 * 256
                self.assertEqual((v["calibration_check"], v["calibration_basis"]),
                                 ("mismatch", "pixel size x columns of the Store resolution"))


class ZeissFourthValue(unittest.TestCase):
    """Known issues 315 and 316. The numbers are those of two public headers: 1024 columns with "0.9 nm" and 940.0 nm x 705.0 nm, and
    2048 columns whose header holds values without names."""
    FINE = ("0", "0", "0", "9.179739e-010", "4.000064e+005", "6", "2.0e+004", "2.35", "3.6e-010", "2.8e-003", "1", "9.179739e-010")
    ROUNDED = {"AP_IMAGE_PIXEL_SIZE": "0.9 nm", "AP_PIXEL_SIZE": "0.9 nm", "AP_WIDTH": "940.0 nm", "AP_HEIGHT": "705.0 nm",
               "DP_IMAGE_STORE": "1024 * 768"}

    def test_a_size_with_too_few_digits(self):
        v, _m = zeiss_fields(1024, 768, self.ROUNDED, unnamed=self.FINE)       # up to 1.4.1: mismatch, 1.96 %, no size
        self.assertEqual((v["calibration_check"], v["pixel_size_source_key"], v["pixel_size_scaling"]), ("ok", "_unnamed_03", "_unnamed_03 x 1024 / 1024"))
        self.assertAlmostEqual(v["pixel_size_x_nm"], 0.9179739, 9)
        self.assertLess(v["calibration_rel_diff"], 0.0005)
        self.assertIn("ap_image_pixel_size (0.9 nm) is the same with fewer digits", v["calibration_basis"])

    def test_every_other_contradiction_stays_one(self):
        other = lambda n, value: self.FINE[:n] + (value,) + self.FINE[n + 1:]
        for what, cols, rows, change, unnamed in (
                ("0.8 is no rounded 0.918", 1024, 768, {"AP_IMAGE_PIXEL_SIZE": "0.8 nm"}, self.FINE),
                ("0.90 has two digits", 1024, 768, {"AP_IMAGE_PIXEL_SIZE": "0.90 nm"}, self.FINE),
                ("another field width", 1024, 768, {"AP_WIDTH": "960.0 nm"}, self.FINE),
                ("another field height", 1024, 768, {"AP_HEIGHT": "760.0 nm"}, self.FINE),
                ("cropped", 1000, 750, {}, self.FINE),
                ("no raster named", 1024, 768, {"DP_IMAGE_STORE": ""}, self.FINE),
                ("not written twice", 1024, 768, {}, other(11, "1.0e-009")),
                ("no fourth value", 1024, 768, {}, self.FINE[:3])):
            with self.subTest(what):
                v, _m = zeiss_fields(cols, rows, {**self.ROUNDED, **change}, unnamed=unnamed)
                self.assertEqual((v["calibration_check"], v["pixel_size_source_key"]), ("mismatch", "ap_image_pixel_size"))

    def nameless(self, cols, unnamed):
        values = {f"_unnamed_{i:02d}": u for i, u in enumerate(unnamed)}
        return fields.normalise("zeiss", values, rows=cols * 3 // 4, cols=cols)

    def test_a_header_without_names(self):
        line = ("0", "0", "0", "1.835938e-007", "2.0e+003", "6", "1.5e+004", "2.461", "1.2e-010", "1.08e-002", "1", "1.835938e-007")
        v, missing = self.nameless(2048, line)
        self.assertEqual((v["calibration_check"], v["calibration_decision"], v["pixel_size_source_key"]), ("not_checked", "vendor", "_unnamed_03"))
        self.assertAlmostEqual(v["pixel_size_x_nm"], 91.7969, 9)               # the bar in that picture: 20 um on 218 pixels
        self.assertIsNone(v["pixel_size_field_width_nm"])
        self.assertNotIn("pixel_size_x_nm", dict(missing))
        self.assertIn("NOT CHECKED: the header holds values without names", fields.unchecked_text(v))
        for what, cols, unnamed in (("cropped", 2000, line), ("not written twice", 2048, line[:11]), ("zero", 2048, ("0",) * 12),
                                    ("no length of a pixel", 2048, tuple(s.replace("e-007", "e+007") for s in line))):
            with self.subTest(what):
                v, _m = self.nameless(cols, unnamed)
                self.assertEqual((v["pixel_size_x_nm"], v["calibration_decision"]), (None, "missing"))


class ZeissRasterOfTheHeader(unittest.TestCase):
    DROP = ("AP_IMAGE_PIXEL_SIZE",)

    def test_whole_raster_is_ok(self):
        v, _m = zeiss_fields(1024, 768, OLD_ZEISS, self.DROP)
        self.assertEqual((v["calibration_check"], v["pixel_size_x_nm"]), ("ok", 10.0))

    def test_same_proportions_are_no_proof(self):
        # 1.4.0 scaled with the columns of the frame: 800 x 600 got 12.8 nm and "ok", also when it was cut out of
        # the 10 nm image. The header names 1024 columns, so the size of this frame is not known.
        for cols, rows in ((800, 600), (512, 384), (2048, 1536)):
            with self.subTest(cols=cols):
                v, _m = zeiss_fields(cols, rows, OLD_ZEISS, self.DROP)
                self.assertEqual((v["pixel_size_header_nm"], v["calibration_check"]), (10.0, "mismatch"))

    def test_without_a_named_raster_never_ok(self):
        drop = self.DROP + ("DP_IMAGE_STORE",)
        v, _m = zeiss_fields(512, 384, OLD_ZEISS, drop)                 # may be the original or a cut of 1024 x 768
        self.assertEqual((v["calibration_check"], v["pixel_size_x_nm"]), ("not_checked", 20.0))
        self.assertIn("a copy that was cropped or resized would look the same", fields.unchecked_text(v))
        v, missing = zeiss_fields(800, 600, OLD_ZEISS, drop)            # not a raster of the microscope: no size
        self.assertEqual((v["calibration_decision"], v["pixel_size_x_nm"]), ("missing", None))
        self.assertIn(("pixel_size_x_nm", "raster_unknown:ap_pixel_size"), missing)
        v, _m = zeiss_fields(512, 384, {**OLD_ZEISS, "AP_WIDTH": "20.48 µm"}, drop)
        self.assertEqual(v["calibration_check"], "mismatch")            # a contradiction stays one


class NoSize(unittest.TestCase):
    def test_zero_and_negative_are_no_size(self):
        for text in ("0.00 nm", "-12.50 nm", "12.50 m"):
            with self.subTest(value=text):
                v, missing = zeiss_fields(320, 256, {"AP_IMAGE_PIXEL_SIZE": text})
                self.assertIsNone(v["pixel_size_x_nm"])
                self.assertIsNone(v["pixel_size_y_nm"])
                self.assertEqual((v["calibration_check"], v["calibration_decision"]), ("not_checked", "missing"))
                self.assertIn(("pixel_size_x_nm", "out_of_range"), missing)
                self.assertIn("no usable pixel size (the header entry is zero, negative or", fields.unchecked_text(v))

    def test_negative_field_width_confirms_nothing(self):
        # 1.4.0: (px x columns - width) / width is negative for a negative width, so any size read "ok".
        v, _m = zeiss_fields(320, 256, {"AP_IMAGE_PIXEL_SIZE": "25.00 nm", "AP_WIDTH": "-4.000 µm", "AP_HEIGHT": "-3.200 µm"},
                             drop=("AP_PIXEL_SIZE",), unnamed=("0", "0", "0", "0", "0"))
        self.assertEqual(v["calibration_check"], "not_checked")


class Pipeline(unittest.TestCase):
    def run_steps(self, base, src, steps="all"):
        cfg = H.write_config(base / "pipeline.yaml", [src], base / "work")
        code, out, err = H.run_cli(["--config", str(cfg), "--steps", steps])
        return code, out + err

    def micro(self, base):
        return {Path(r["file"]).name: r for r in read_csv(base / "work" / "catalog" / "micrographs.csv")}

    def test_ion_image_in_the_finished_texts(self):
        base = Path(tempfile.mkdtemp(prefix="semproc_test_"))
        src = base / "source"
        extra = [("DP_FIB_IMAGING", "FIB Imaging", "FIB"), ("AP_FIB_PIXEL_SIZE", "FIB Pixel Size", "37.30 nm")]
        synth.write_zeiss(src / "ion.tif", tag=synth.czsem_bytes(extra=extra))
        code, text = self.run_steps(base, src)
        self.assertEqual(code, 0, text)
        self.assertIn("WARNING: the pixel size of 1 image(s) could not be confirmed", text)
        methods = (base / "work" / "report" / "METHODS_sem.md").read_text(encoding="utf-8")
        self.assertIn("For 1 micrograph nothing in the files confirmed the pixel size, which was used all the same. 1 micrograph was "
                      "recorded with the ion beam according to the header, and it is not known whether", methods)

    def test_image_beside_a_sidecar_that_cannot_be_read(self):
        base = Path(tempfile.mkdtemp(prefix="semproc_test_"))
        src = base / "source"
        out = synth.write_hitachi(src, "cut")
        data = Path(out["sidecar"]).read_bytes()
        Path(out["sidecar"]).write_bytes(data[:len(data) // 2 | 1])                   # half a UTF-16 file, odd length
        code, text = self.run_steps(base, src, "catalog")
        self.assertEqual(code, 1, text)
        self.assertNotIn("neither Zeiss SmartSEM files nor", text)
        kinds = {f["relpath"]: (f["kind"], f["note"]) for f in read_csv(base / "work" / "catalog" / "files.csv")}
        self.assertEqual(kinds["cut.tif"], ("tiff_other", "not read: cut.txt, which has its name, could not be read"))

    def test_warnings_reach_the_user(self):
        base = Path(tempfile.mkdtemp(prefix="semproc_test_"))
        src = base / "source"
        synth.write_zeiss(src / "checked.tif")
        synth.write_zeiss(src / "none.tif", frame=synth.content(seed=2),
                          tag=synth.czsem_bytes(drop=("AP_IMAGE_PIXEL_SIZE", "AP_PIXEL_SIZE")))
        out = synth.write_hitachi(src, "unchecked", seed=3)
        synth.write_sidecar(out["sidecar"], synth.sidecar_text("unchecked.tif", {"Magnification": "10000"}, drop=("FOV",)))
        code, text = self.run_steps(base, src)
        self.assertEqual(code, 0, text)                                             # a warning, not an error
        self.assertIn("catalog: pixel size confirmed by a second reading of the file: 1 of 3 image(s)", text)
        self.assertIn("WARNING: the pixel size of 1 image(s) could not be confirmed by a second reading of the file; it is "
                      "used all the same (reasons in catalog/errors.csv): unchecked.tif", text)
        self.assertIn("WARNING: 1 image(s) have no usable pixel size: no scale bar (reasons in catalog/errors.csv): "
                      "none.tif", text)
        micro = self.micro(base)
        self.assertEqual({k: (r["calibration_check"], bool(r["message"])) for k, r in micro.items()},
                         {"checked.tif": ("ok", False), "none.tif": ("not_checked", True), "unchecked.tif": ("not_checked", True)})
        warned = read_csv(base / "work" / "catalog" / "errors.csv")
        self.assertEqual({(Path(r["file"]).name, r["severity"]) for r in warned},
                         {("none.tif", "warning"), ("unchecked.tif", "warning")})
        bars = {r["id"]: r for r in read_csv(base / "work" / "render" / "scale_bars.csv")}
        self.assertEqual({k: (bars[r["id"]]["drawn"], bars[r["id"]]["calibration_check"]) for k, r in micro.items()},
                         {"checked.tif": ("true", "ok"), "none.tif": ("false", "not_checked"),
                          "unchecked.tif": ("true", "not_checked")})
        report = (base / "work" / "report" / "summary.md").read_text(encoding="utf-8")
        self.assertIn("| pixel size used, but NOT confirmed by a second reading of the file | 1 |", report)
        methods = (base / "work" / "report" / "METHODS_sem.md").read_text(encoding="utf-8")
        self.assertIn("For 1 micrograph nothing in the files confirmed the pixel size", methods)

    def test_resized_hitachi_image_gets_no_scale_bar(self):
        base = Path(tempfile.mkdtemp(prefix="semproc_test_"))
        src = base / "source"
        # 320 x 256 pixels, the sidecar of the 640 x 512 original (12.5 nm): the pixels are 25 nm wide.
        out = synth.write_hitachi(src, "half")
        synth.write_sidecar(out["sidecar"], synth.sidecar_text("half.tif", {"DataSize": "640x512"}, drop=("FOV",)))
        code, text = self.run_steps(base, src)
        self.assertEqual(code, 1, text)
        row = self.micro(base)["half.tif"]
        self.assertEqual((row["calibration_decision"], row["pixel_size_x_nm"], row["pixel_size_header_nm"],
                          row["pixel_size_field_width_nm"]), ("refused_mismatch", "", "12.5", "25"))
        bar = read_csv(base / "work" / "render" / "scale_bars.csv")[0]
        self.assertEqual(bar["drawn"], "false")

    def test_render_stops_for_a_size_that_is_not_the_one_of_the_file(self):
        base = Path(tempfile.mkdtemp(prefix="semproc_test_"))
        src = base / "source"
        synth.write_zeiss(src / "a.tif", tag=synth.czsem_bytes(overrides={"AP_WIDTH": "4.100 µm"}))
        code, text = self.run_steps(base, src, "catalog,convert")
        self.assertEqual(code, 1, text)                                              # refused: OME-TIFF without a size
        cfg = H.write_config(base / "pipeline.yaml", [src], base / "work",
                             catalog={"on_calibration_mismatch": "pixel_size"})
        H.run_cli(["--config", str(cfg), "--steps", "catalog"])                      # now 12.5 nm in the table only
        code, out, err = H.run_cli(["--config", str(cfg), "--steps", "render"])
        self.assertEqual(code, 1, out + err)
        failed = read_csv(base / "work" / "render" / "errors.csv")
        self.assertIn("is not the one of the OME-TIFF", failed[0]["message"])
        code, out, err = H.run_cli(["--config", str(cfg), "--steps", "convert,render"])
        self.assertEqual(code, 0, out + err)

    def test_report_names_a_scale_bar_of_an_earlier_run(self):
        base = Path(tempfile.mkdtemp(prefix="semproc_test_"))
        src = base / "source"
        synth.write_zeiss(src / "a.tif", tag=synth.czsem_bytes(overrides={"AP_WIDTH": "8.000 µm", "AP_HEIGHT": "6.400 µm"}))
        outcome = {}
        for policy, steps in (("pixel_size", "all"), ("field_width", "catalog,convert,report"), ("field_width", "all")):
            cfg = H.write_config(base / "pipeline.yaml", [src], base / "work", catalog={"on_calibration_mismatch": policy})
            code, out, err = H.run_cli(["--config", str(cfg), "--steps", steps])
            outcome[policy, steps] = code
            if steps == "catalog,convert,report":                       # table and OME-TIFF 25 nm, bar 12.5 nm
                self.assertIn("catalog/micrographs.csv holds 25.0, the scale bar was drawn with 12.5", out)
                report = (base / "work" / "report" / "summary.md").read_text(encoding="utf-8")
                self.assertIn("- report [error]", report)
        self.assertEqual(list(outcome.values()), [0, 1, 0])

    def test_tables_of_an_earlier_version_are_refused(self):
        base = Path(tempfile.mkdtemp(prefix="semproc_test_"))
        src = base / "source"
        synth.write_zeiss(src / "a.tif")
        code, text = self.run_steps(base, src)
        self.assertNotIn("before 1.4.1", text)
        table = base / "work" / "catalog" / "micrographs.csv"
        rows = read_csv(table)
        columns = [c for c in rows[0] if c != "calibration_basis"]      # as 1.4.0 wrote it
        write_csv(table, [{k: r[k] for k in columns} for r in rows], columns)
        for step in ("convert", "render", "analyse", "report"):
            with self.subTest(step=step):
                code, text = self.run_steps(base, src, step)
                self.assertEqual(code, 1, text)
                self.assertIn("catalog/micrographs.csv was written by a version before 1.4.1", text)
                self.assertIn("run all steps again (--steps all)", text)
                self.assertFalse(any((base / "work" / step).glob("**/*.png")) and "1 of 1 rendered" in text)
        self.assertEqual(self.run_steps(base, src)[0], 0)                # all steps: the table is made again

    def test_width_and_height_that_disagree_name_only_the_setting_that_works(self):
        # 1024 x 700 rows of a picture of 1024 x 768 with the header of the whole one: only pixel_size can hold
        values = zeiss_fields(1024, 700, OLD_ZEISS, drop=("AP_IMAGE_PIXEL_SIZE",))[0]
        text = fields.apply_calibration_policy(dict(values, rows=700), "refuse")
        self.assertIn("field_width cannot be used; pixel_size holds if the image was only cropped", text)
        self.assertNotIn("State which value holds", text)

    def test_sidecars_of_identical_copies_that_disagree_give_no_size(self):
        base = Path(tempfile.mkdtemp(prefix="semproc_test_"))
        src = base / "source"
        out = synth.write_hitachi(src, "a")
        (src / "copy").mkdir()
        shutil.copyfile(out["image"], src / "copy" / "a.tif")
        for px, fov, decision, size, code in (("12.50000", "4.00 \u03bcm", "vendor", "12.5", 0),
                                              ("12.5", "4.0 \u03bcm", "vendor", "12.5", 0),        # the same number
                                              ("25.00000", "8.00 \u03bcm", "refused_sidecars", "", 1)):
            synth.write_sidecar(src / "copy" / "a.txt", synth.sidecar_text("a.tif", {"PixelSize": px, "FOV": fov}))
            got, text = self.run_steps(base, src)
            row = self.micro(base)["a.tif"]
            self.assertEqual((got, row["calibration_decision"], row["pixel_size_x_nm"]), (code, decision, size), text)
            bar = read_csv(base / "work" / "render" / "scale_bars.csv")[0]
            self.assertEqual(bar["drawn"], "true" if size else "false")

    def test_two_sidecars_name_one_image(self):
        other = {"PixelSize": "25.00000", "FOV": "8.00 \u03bcm"}
        for names, status, size in ((("0_first.txt", "a.txt"), "ok", "12.5"),       # a.txt has the name of the image
                                    (("0_first.txt", "z.txt"), "failed", "")):      # none has: 1.4.0 took the first
            with self.subTest(names=names):
                base = Path(tempfile.mkdtemp(prefix="semproc_test_"))
                src = base / "source"
                out = synth.write_hitachi(src, "a")
                out["sidecar"].rename(src / names[1])
                synth.write_sidecar(src / names[0], synth.sidecar_text("a.tif", other))
                code, text = self.run_steps(base, src)
                self.assertEqual(code, 1, text)
                row = self.micro(base)["a.tif"]
                self.assertEqual((row["status"], row["pixel_size_x_nm"]), (status, size))
                self.assertEqual(len(list((base / "work" / "render" / "png").glob("*valid.png"))), 1 if size else 0)

    def test_sidecar_with_another_name_is_named_in_a_warning(self):
        base = Path(tempfile.mkdtemp(prefix="semproc_test_"))
        src = base / "source"
        out = synth.write_hitachi(src, "a")
        out["sidecar"].rename(src / "other.txt")
        code, text = self.run_steps(base, src, "catalog")
        self.assertEqual((code, self.micro(base)["a.tif"]["pixel_size_x_nm"]), (0, "12.5"), text)
        self.assertIn("read with the sidecar other.txt", (base / "work" / "catalog" / "errors.csv").read_text(encoding="utf-8"))

    def test_sidecar_of_another_picture(self):
        # a.tif lost the ImageName of its sidecar a.txt, which names b.tif, a newer picture without a sidecar of its own.
        base = Path(tempfile.mkdtemp(prefix="semproc_test_"))
        src = base / "source"
        synth.write_hitachi(src, "b", seed=3)
        (src / "b.txt").rename(src / "a.txt")
        synth.write_hitachi(src / "x", "a", seed=4)
        shutil.copyfile(src / "x" / "a.tif", src / "a.tif")
        code, text = self.run_steps(base, src, "catalog")
        micro = {k: v for k, v in self.micro(base).items() if v["folder"] == "."}
        self.assertEqual((code, micro["b.tif"]["status"], micro["b.tif"]["pixel_size_x_nm"]), (1, "failed", ""), text)
        self.assertIn("an image with the name of that sidecar lies beside it", micro["b.tif"]["message"])

    def test_same_pixels_with_two_sizes_are_named(self):
        # An edited copy beside the original: only the values of the tag differ.
        base = Path(tempfile.mkdtemp(prefix="semproc_test_"))
        src = base / "source"
        synth.write_zeiss(src / "a.tif")
        half = {"AP_WIDTH": "2.000 \u00b5m", "AP_HEIGHT": "1.600 \u00b5m", "AP_IMAGE_PIXEL_SIZE": "6.250 nm",
                "AP_PIXEL_SIZE": "1.953125 nm"}
        synth.write_zeiss(src / "b.tif", tag=synth.czsem_bytes(overrides=half))
        code, text = self.run_steps(base, src, "catalog")
        self.assertEqual(code, 0, text)
        self.assertIn("WARNING: 2 image(s) whose pixels another file holds with another pixel size (reasons in "
                      "catalog/errors.csv): a.tif, b.tif", text)

    def test_outputs_whose_source_is_gone_are_named(self):
        base = Path(tempfile.mkdtemp(prefix="semproc_test_"))
        src = base / "source"
        synth.write_zeiss(src / "a.tif")
        synth.write_zeiss(src / "b.tif", frame=synth.content(rows=256, cols=320, seed=9))
        self.assertEqual(self.run_steps(base, src)[0], 0)
        (src / "b.tif").rename(base / "b.tif")
        code, text = self.run_steps(base, src, "catalog,report")
        self.assertEqual(code, 1, text)
        self.assertIn("an OME-TIFF or a picture of an earlier run has no row in catalog/micrographs.csv", text)
        code, text = self.run_steps(base, src, "render")
        self.assertEqual(code, 1, text)
        self.assertIn("the OME-TIFF is of an earlier run", (base / "work" / "render" / "errors.csv").read_text(encoding="utf-8"))
        code, text = self.run_steps(base, src)                          # all steps: right again, the old files named
        self.assertEqual(code, 0, text)
        self.assertIn("WARNING", text)

    def test_analyse_measures_the_others_when_one_source_is_gone(self):
        """Exit code 1 of README.md, "the rest still ran": up to 1.4.0 one removed file ended the step analyse with a KeyError."""
        base = Path(tempfile.mkdtemp(prefix="semproc_test_"))
        src = base / "source"
        synth.write_zeiss(src / "a.tif")
        synth.write_zeiss(src / "b.tif", frame=synth.content(rows=256, cols=320, seed=9))
        self.assertEqual(self.run_steps(base, src, "catalog,convert,analyse")[0], 0)
        table = base / "work" / "analyse" / "image_quality.csv"
        ids = {name: r["id"] for name, r in self.micro(base).items()}
        before = {r["id"]: r for r in read_csv(table)}
        for gone, stays in (("b.tif", "a.tif"), ("a.tif", "b.tif")):               # the first and the last row of the table
            with self.subTest(gone=gone):
                (src / gone).rename(base / gone)
                code, text = self.run_steps(base, src, "catalog,analyse")
                (base / gone).rename(src / gone)
                self.assertEqual(code, 1, text)
                rows = {r["id"]: r for r in read_csv(table)}
                self.assertEqual({i: r["status"] for i, r in rows.items()}, {ids[gone]: "failed", ids[stays]: "ok"})
                self.assertEqual(rows[ids[stays]], before[ids[stays]])
                errors = read_csv(base / "work" / "analyse" / "errors.csv")
                self.assertEqual([e["id"] for e in errors if e["severity"] == "error"], [ids[gone]])
                # its histogram of the run before is not one of this run: moved aside and named (known issue 206)
                aside = [e["message"] for e in errors if e["severity"] == "warning"]
                self.assertEqual((len(errors), len(aside)), (2, 1))
                self.assertIn(ids[gone] + "__hist.csv", aside[0])

    def test_image_that_no_sidecar_names_is_left_out_with_a_warning(self):
        # As in a public TM3000 series: the sidecar b.txt was made by copying c.txt and still names c.tif.
        base = Path(tempfile.mkdtemp(prefix="semproc_test_"))
        src = base / "source"
        synth.write_hitachi(src, "b", overrides={"PixelSize": "5.0"}, seed=1)
        synth.write_hitachi(src, "c", overrides={"PixelSize": "12.5"}, seed=2)
        synth.write_sidecar(src / "b.txt", synth.sidecar_text("c.tif", {"PixelSize": "5.0"}))
        code, text = self.run_steps(base, src, "catalog")
        micro = self.micro(base)
        self.assertEqual((code, list(micro), micro["c.tif"]["pixel_size_x_nm"]), (1, ["c.tif"], "12.5"), text)
        self.assertIn("1 image(s) left out, because the sidecar with their name names another image", text)
        errors = (base / "work" / "catalog" / "errors.csv").read_text(encoding="utf-8")
        self.assertIn("left out (no OME-TIFF, no picture): the sidecar with its name, b.txt", errors)

    def test_renamed_files(self):
        # b.tif was called a.tif and the other way round; both sidecars still name the old names (ImageName).
        base = Path(tempfile.mkdtemp(prefix="semproc_test_"))
        src = base / "source"
        a, b = synth.write_hitachi(src, "a"), synth.write_hitachi(src, "b", seed=5)
        synth.write_sidecar(a["sidecar"], synth.sidecar_text("b.tif", {"PixelSize": "62.50000", "FOV": "20.0 \u03bcm"}))
        synth.write_sidecar(b["sidecar"], synth.sidecar_text("a.tif"))
        synth.write_hitachi(src, "c", raw_twin=True, seed=6)                          # an image and its _raw twin pass
        code, text = self.run_steps(base, src, "catalog")
        self.assertEqual(code, 1, text)
        self.assertEqual({k: r["status"] for k, r in self.micro(base).items()},
                         {"a.tif": "failed", "b.tif": "failed", "c.tif": "ok", "c_raw.tif": "ok"})
        self.assertIn("the files were renamed", (base / "work" / "catalog" / "errors.csv").read_text(encoding="utf-8"))

    def test_setting_for_a_mismatch(self):
        cases = {  # (header changes, setting) -> (decision, size in nm, warning that the image was cut or resized)
            "height contradicts": ({"AP_WIDTH": "8.000 µm"}, "field_width", ("refused_mismatch", "", False)),
            "resized, width holds": ({"AP_WIDTH": "8.000 µm", "AP_HEIGHT": "6.400 µm", "DP_IMAGE_STORE": "640 * 512"},
                                     "field_width", ("field_width", "25", True)),
            "cropped, key holds": ({"AP_WIDTH": "8.000 µm", "AP_HEIGHT": "6.400 µm", "DP_IMAGE_STORE": "640 * 512"},
                                   "pixel_size", ("pixel_size_accepted", "12.5", True))}
        for name, (header, policy, expected) in cases.items():
            with self.subTest(case=name):
                base = Path(tempfile.mkdtemp(prefix="semproc_test_"))
                src = base / "source"
                synth.write_zeiss(src / "a.tif", tag=synth.czsem_bytes(overrides=header))
                cfg = H.write_config(base / "pipeline.yaml", [src], base / "work", catalog={"on_calibration_mismatch": policy})
                H.run_cli(["--config", str(cfg), "--steps", "catalog"])
                row = self.micro(base)["a.tif"]
                errors = (base / "work" / "catalog" / "errors.csv").read_text(encoding="utf-8")
                self.assertEqual((row["calibration_decision"], row["pixel_size_x_nm"], "holds only if the image was" in errors),
                                 expected)

    def test_a_size_that_a_setting_chose_is_not_called_confirmed(self):
        base = Path(tempfile.mkdtemp(prefix="semproc_test_"))
        src = base / "source"
        synth.write_zeiss(src / "a.tif", tag=synth.czsem_bytes(overrides={"AP_WIDTH": "8.000 µm", "AP_HEIGHT": "6.400 µm"}))
        cfg = H.write_config(base / "pipeline.yaml", [src], base / "work", catalog={"on_calibration_mismatch": "field_width"})
        code, out, err = H.run_cli(["--config", str(cfg), "--steps", "catalog"])
        self.assertEqual(code, 0, out + err)
        self.assertIn("confirmed by a second reading of the file: 0 of 1 image(s)", out)
        self.assertIn("WARNING: 1 image(s) state pixel sizes that contradict each other; the one chosen with "
                      "catalog.on_calibration_mismatch is used (reasons in catalog/errors.csv): a.tif", out)
        self.assertIn("the header states 12.5 nm, and the field width implies 25 nm: 25 nm is used, as chosen",
                      (base / "work" / "catalog" / "errors.csv").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
