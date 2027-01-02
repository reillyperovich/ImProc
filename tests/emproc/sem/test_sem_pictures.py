# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/sem/test_sem_pictures.py -- Hitachi pictures that are no plain grey TIFF (emproc.sem.pictures), and text files of other forms.

Purpose
    Up to 1.4.1 a micrograph that the microscope software saved as JPEG or BMP, or as a colour TIFF with three equal channels, was a failed item
    (known issue 310). The tests ask that
      * JPEG, BMP and grey colour TIFF are read, with the grey values that are stored, and end in an OME-TIFF with the right size;
      * nothing is made grey that is not: one coloured pixel in the micrograph refuses the image; colours in the data bar do not (known issue 416);
      * a file that is cut short, turned by its Exif entry, or of another kind is refused;
      * the text file of the S-3600N (FileName) is paired, and a pixel size with a decimal comma is read only when the magnification fits.
How to run
    python -m unittest tests.emproc.sem.test_sem_pictures        (synthetic files only)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import io
import os
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import tifffile
from PIL import Image

try:
    from . import _helpers as H  # noqa: F401  (puts the repository on the path)
    from .test_sem_silent_faults import Case, S4800, hitachi_fields
except ImportError:  # run as a script from this folder
    import _helpers as H  # type: ignore  # noqa: F401
    from test_sem_silent_faults import Case, S4800, hitachi_fields  # type: ignore

from emproc.sem import pictures, synthetic as synth  # noqa: E402
from emproc.sem.tables import read_csv  # noqa: E402

FRAME = synth.content(rows=960, cols=1280, seed=3)


class PictureCase(Case):
    def put(self, name, frame=FRAME, sidecar=None, **save):
        """An image with its Hitachi text file."""
        self.src.mkdir(parents=True, exist_ok=True)
        path = self.src / name
        if name.endswith(".tif"):
            tifffile.imwrite(path, frame, metadata=None, **save)
        else:
            Image.fromarray(frame).save(path, **save)
        text = synth.sidecar_text(name, S4800, drop=("FOV",)) if sidecar is None else sidecar
        synth.write_sidecar(path.with_suffix(".txt"), text)
        return path

    def rows(self):
        return {r["relpath"]: r for r in read_csv(self.work / "catalog" / "micrographs.csv")}

    def converted(self, name):
        return tifffile.imread(self.work / "convert" / "tif" / f"{self.rows()[name]['id']}.ome.tif")

    def errors(self):
        return [e["message"] for e in read_csv(self.work / "catalog" / "errors.csv")]


class Pictures(PictureCase):
    def test_bmp_and_grey_colour_tiff_keep_every_value(self):
        rgb = np.stack([FRAME] * 3, axis=-1)
        self.put("grey.bmp")
        self.put("colour.bmp", rgb)
        self.put("contig.tif", np.stack([FRAME[::-1]] * 3, axis=-1), photometric="rgb")
        self.put("planes.tif", np.stack([FRAME[:, ::-1]] * 3), photometric="rgb", planarconfig="separate")
        code, text = self.steps()
        self.assertEqual(code, 0, text)
        want = {"grey.bmp": FRAME, "colour.bmp": FRAME, "contig.tif": FRAME[::-1], "planes.tif": FRAME[:, ::-1]}
        for name, frame in want.items():
            with self.subTest(name):
                row = self.rows()[name]
                self.assertEqual((row["status"], row["calibration_check"], row["pixel_size_x_nm"]), ("ok", "ok", "9.921875"))
                self.assertEqual(row["source_format"], "BMP" if name.endswith("bmp") else "TIFF")
                np.testing.assert_array_equal(self.converted(name), frame)

    def test_bmp_with_a_colour_table_gives_the_grey_that_is_shown(self):
        """The stored numbers are places in the table: a table that runs from white to black would give the negative."""
        im = Image.fromarray(255 - FRAME).convert("P")
        im.putdata((255 - FRAME).ravel().tolist())
        im.putpalette([v for i in range(256) for v in (255 - i,) * 3])
        self.src.mkdir(parents=True)
        im.save(self.src / "t.bmp")
        np.testing.assert_array_equal(pictures.read(self.src / "t.bmp"), FRAME)

    def test_jpeg_is_read_and_named_as_stored_with_loss(self):
        smooth = np.add.outer(np.arange(960) // 8, np.arange(1280) // 12).astype(np.uint8)
        path = self.put("j.jpg", np.stack([smooth] * 3, axis=-1), quality=95)
        code, text = self.steps()
        self.assertEqual(code, 0, text)
        out, row = self.converted("j.jpg"), self.rows()["j.jpg"]
        self.assertEqual((row["source_format"], row["calibration_check"]), ("JPEG", "ok"))
        np.testing.assert_array_equal(out, np.asarray(Image.open(path))[..., 0])          # what the file holds
        self.assertLessEqual(int(np.abs(out.astype(int) - smooth).max()), 3)              # and close to what was saved
        notes = [n["note"] for n in read_csv(self.work / "catalog" / "reader_notes.csv")]
        self.assertTrue(any("stored as JPEG, with loss" in n for n in notes), notes)
        with tifffile.TiffFile(self.work / "convert" / "tif" / f"{row['id']}.ome.tif") as tif:
            self.assertIn("the source is a JPEG, stored with loss", tif.ome_metadata)

    def test_jpeg_is_named_in_the_results_also_inside_a_tiff(self):
        """Known issue 466: only reader_notes.csv said that a JPEG holds other values than the detector gave, and nothing for a TIFF with JPEG inside."""
        with io.BytesIO() as buffer:
            Image.fromarray(FRAME).save(buffer, "JPEG", quality=60)
            with Image.open(buffer) as im:
                stored = np.asarray(im)
        self.put("j.jpg", FRAME, quality=60)
        self.put("plain.tif", FRAME[::-1])
        path = self.put("t.tif", FRAME)
        Image.fromarray(FRAME[:, ::-1]).save(path, compression="jpeg", quality=60)
        code, text = self.steps("all")
        self.assertEqual(code, 0, text)
        self.assertEqual({n: r["source_format"] for n, r in self.rows().items()}, {"j.jpg": "JPEG", "plain.tif": "TIFF", "t.tif": "TIFF with JPEG"})
        np.testing.assert_array_equal(self.converted("j.jpg"), stored)
        notes = [n["note"] for n in read_csv(self.work / "catalog" / "reader_notes.csv")]
        self.assertEqual(sum("stored as JPEG, with loss" in n for n in notes), 2, notes)
        self.assertIn("2 of the micrographs were stored as JPEG before they were converted", (self.work / "report" / "METHODS_sem.md").read_text(encoding="utf-8"))
        self.assertIn("| stored as JPEG, with loss | 2 |", (self.work / "report" / "summary.md").read_text(encoding="utf-8"))

    def test_a_compression_that_can_lose_grey_values_is_named(self):
        """Known issue 466: JPEG 2000 inside a TIFF was read without a word; the tag does not say whether it was made with loss."""
        for name, how in (("two.tif", "jpeg2000"), ("xl.tif", "jpegxl"), ("deflate.tif", "zlib")):
            with self.subTest(how):
                tifffile.imwrite(self.put(name), FRAME, photometric="minisblack", metadata=None, compression=how)
        code, text = self.steps("all")
        self.assertEqual(code, 0, text)
        self.assertEqual(sum("which exists with and without loss" in m for m in self.errors()), 2, self.errors())
        self.assertRegex(text, r"WARNING: 2 TIFF\(s\) stored with a compression that can lose grey values .*two\.tif.*xl\.tif")
        self.assertEqual({r["source_format"] for r in self.rows().values()}, {"TIFF"})
        self.assertNotIn("stored as JPEG before", (self.work / "report" / "METHODS_sem.md").read_text(encoding="utf-8"))

    def test_a_tiff_marked_as_mirrored_is_named(self):
        """Known issue 468: the mark (tag Orientation) was dropped without a word; the stored pixels are converted as before."""
        for value, said in ((1, 0), (2, 1), (6, 1)):
            with self.subTest(value):
                self.put("m.tif", FRAME, extratags=[(274, "H", 1, value, True)])
                code, text = self.steps()
                self.assertEqual(code, 0, text)
                self.assertEqual(sum("marked as turned or mirrored" in m for m in self.errors()), said, self.errors())
                self.assertEqual(text.count("TIFF(s) marked as turned or mirrored"), said, text)
                np.testing.assert_array_equal(self.converted("m.tif"), FRAME)

    def test_every_picture_that_is_left_out_or_damaged_is_named_on_the_screen(self):
        """Known issue 467."""
        self.put("good.tif")
        for name in ("lost1.bmp", "lost2.jpg"):                                   # the text file was lost
            self.put(name).with_suffix(".txt").unlink()
        synth.write_zeiss(self.src / "a.tif")
        os.replace(self.src / "a.tif", self.src / "smartsem.jpg")
        (self.src / "cut.tif").write_bytes(b"II*\0\x08\0")
        with tifffile.TiffWriter(self.src / "stack.tif") as tif:
            for _ in range(2):
                tif.write(FRAME, metadata=None, extratags=[(34118, 2, None, "AP_WD\r\nWD = 5.000 mm\r\n", True)])
        code, text = self.steps()
        self.assertEqual(code, 0, text)
        self.assertRegex(text, r"2 JPEG or BMP file\(s\) are not named by a Hitachi sidecar, so they are not read .*lost1\.bmp.*lost2\.jpg")
        self.assertRegex(text, r"WARNING: 1 TIFF\(s\) left out, because their name does not end in \.tif or \.tiff .*smartsem\.jpg")
        self.assertRegex(text, r"WARNING: 1 TIFF\(s\) left out, because they could not be opened .*cut\.tif")
        self.assertRegex(text, r"WARNING: 1 SmartSEM TIFF\(s\) left out, because they hold more than one image .*stack\.tif")
        self.assertEqual(sum("left out (no OME-TIFF, no picture)" in m for m in self.errors()), 1, self.errors())
        frame = np.maximum(FRAME, 1)                                               # a hole of 64 KiB in a picture
        data = bytearray(self.put("good.tif", frame).read_bytes())
        data[40 * 4096:56 * 4096] = bytes(16 * 4096)
        (self.src / "good.tif").write_bytes(data)
        self.assertRegex(self.steps()[1], r"WARNING: 1 picture\(s\) with a hole of zeros, probably damaged .*good\.tif")

    def test_one_coloured_pixel_refuses_the_image(self):
        rgb = np.stack([FRAME] * 3, axis=-1)
        rgb[5, 7] = (255, 0, 0)
        self.put("mark.bmp", rgb)
        self.put("mark2.tif", rgb, photometric="rgb")
        code, _text = self.steps()
        self.assertEqual((code, {r["status"] for r in self.rows().values()}), (1, {"failed"}))
        self.assertEqual(sum("1 of 1228800 pixels are not grey" in m for m in self.errors()), 2, self.errors())

    def test_colours_in_the_data_bar_alone_are_allowed(self):
        """Known issue 416: a green line and a logo that the microscope software draws into the bar make the whole file a colour image."""
        bar = synth.add_smartsem_zone(FRAME.copy(), first_row=860, height=80)
        first = pictures.databar.detect(bar)["first_row"]
        rgb = np.stack([bar] * 3, axis=-1)
        rgb[900:903, 30:120] = (0, 255, 0)
        rgb[890:910, 1100:1140] = (0, 255, 255)
        notes = []
        out = pictures.grey(rgb, notes)
        np.testing.assert_array_equal(out[:first], FRAME[:first])                         # no pixel of the micrograph changes
        self.assertEqual((int(out[900, 30]), int(out[890, 1100])), (150, 179))            # luminance
        self.assertRegex(" ".join(notes), rf"1070 coloured pixels, all in the data bar \(from row {first}\)")
        self.assertEqual(pictures.databar.detect(out)["first_row"], first)                 # the bar is cut off at the same row

        for name, row, picture in (("one pixel of the micrograph", first - 1, rgb), ("no data bar", 940, np.stack([FRAME] * 3, axis=-1))):
            with self.subTest(name):
                bad = picture.copy()
                bad[row, 500] = (255, 0, 0)
                with self.assertRaisesRegex(ValueError, "not all of them lie in a data bar"):
                    pictures.grey(bad)

    def test_a_hole_of_zeros_is_named(self):
        """Known issue 417: 64 KiB of zeros between good pixels, as an unfinished copy leaves them; the picture was `ok` without a word."""
        frame = np.maximum(FRAME, 1)
        whole = self.put("whole.tif", frame)
        hole = self.put("hole.tif", frame[::-1])
        data = bytearray(hole.read_bytes())
        data[40 * 4096:56 * 4096] = bytes(16 * 4096)
        hole.write_bytes(data)
        self.assertEqual((pictures.zero_hole(whole), pictures.zero_hole(hole)), (None, (40 * 4096, 16 * 4096)))
        deep = self.put("deep.tif", frame.astype(np.uint16))                        # 16 bits: every second byte is zero
        self.assertIsNone(pictures.zero_hole(deep))
        data = bytearray(deep.read_bytes())
        data[40 * 4096:41 * 4096] = bytes(4096)
        deep.write_bytes(data)
        self.assertEqual(pictures.zero_hole(deep), (40 * 4096, 4096))
        deep.unlink()
        deep.with_suffix(".txt").unlink()
        code, text = self.steps()
        self.assertEqual(code, 0, text)
        named = [m for m in self.errors() if "such a hole" in m]
        self.assertEqual(len(named), 1, self.errors())
        self.assertIn("65536 bytes of the file from byte 163840 on are zero", named[0])

    def test_a_picture_whose_end_was_never_written_is_named(self):
        """Known issue 660: half a picture was missing without a word."""
        path = self.put("half.tif", np.maximum(FRAME, 1))
        data = path.read_bytes()
        at = len(data) // 2 // 4096 * 4096
        path.write_bytes(data[:at] + bytes(len(data) - at))
        self.assertEqual(pictures.zero_hole(path), (at, len(data) - at))
        code, text = self.steps()
        self.assertEqual(code, 0, text)
        self.assertEqual(len([m for m in self.errors() if f"from byte {at} on are zero, and they begin at multiples of 4096 bytes" in m]), 1, self.errors())

    def test_black_areas_are_no_holes(self):
        """A black area that ends anywhere, black rows that fall on the blocks, and a file that ends in black."""
        area = np.maximum(FRAME, 1)
        area[100:200] = 0
        blocks = np.full((40, 4096), 9, np.uint8)
        blocks[10:12] = 0
        last = np.maximum(FRAME, 1)
        last[900:] = 0
        for name, frame in (("area.tif", area), ("last.tif", last)):
            with self.subTest(name):
                self.assertIsNone(pictures.zero_hole(self.put(name, frame)))
        half = np.full((40, 8192), 9, np.uint8)
        half[10:20, 4096:] = 0
        for name, frame in (("rows.tif", blocks), ("half.tif", half)):
            with self.subTest(name):
                path = self.src / name
                tifffile.imwrite(path, frame, metadata=None, align=4096)
                with tifffile.TiffFile(path) as tif:
                    self.assertEqual(tif.pages.first.dataoffsets[0] % 4096, 0)
                self.assertIsNone(pictures.zero_hole(path))

    def test_files_that_are_cut_short_turned_or_of_another_kind_are_refused(self):
        exif = Image.Exif()
        exif[pictures.ORIENTATION] = 6
        turned = self.put("turned.jpg", exif=exif.tobytes())
        cut = {}
        for name in ("cut1.jpg", "cut2.bmp"):
            p = self.put(name)
            p.write_bytes(p.read_bytes()[:p.stat().st_size // 2])
            cut[name] = p
        png = self.put("other.png")
        for p, words in ((turned, "turned or mirrored"), *((p, "truncated") for p in cut.values())):
            with self.subTest(p.name), self.assertRaisesRegex((ValueError, OSError), words):
                pictures.read(p)
        code, _text = self.steps()
        self.assertEqual((code, {r["status"] for r in self.rows().values()}, len(self.rows())), (1, {"failed"}, 4))
        self.assertTrue(any("image format .png is not supported" in m for m in self.errors()), (png, self.errors()))

    def test_the_limit_on_the_number_of_pixels_is_that_of_improc(self):
        self.put("big.bmp")
        with mock.patch.object(Image, "MAX_IMAGE_PIXELS", 1000):                          # Pillow alone would refuse it
            self.assertEqual(pictures.read(self.src / "big.bmp").shape, (960, 1280))
            self.assertEqual(Image.MAX_IMAGE_PIXELS, 1000)
        with mock.patch.object(pictures, "MAX_PIXELS", 1000), self.assertRaisesRegex(ValueError, "larger than any micrograph"):
            pictures.read(self.src / "big.bmp")

    def test_filename_in_the_place_of_imagename(self):
        """The S-3600N writes FileName, and no ImageName."""
        self.put("a.bmp", sidecar=synth.sidecar_text("a.bmp", S4800, drop=("FOV",)).replace("ImageName=", "FileName="))
        code, text = self.steps()
        self.assertEqual((code, self.rows()["a.bmp"]["calibration_check"]), (0, "ok"), text)

    def test_tilt_compensation_of_a_hitachi_microscope_is_named(self):
        """Known issue 428: TiltCompensation was "not recorded by the vendor". What a number other than 0 means is not known: no more is said."""
        for i, (name, value) in enumerate((("a.bmp", "45"), ("b.bmp", "0"), ("c.bmp", None))):
            text = synth.sidecar_text(name, S4800, drop=("FOV",))
            self.put(name, synth.content(rows=960, cols=1280, seed=i), text + (f"TiltCompensation={value}\r\n" if value else ""))
        code, screen = self.steps("catalog,report")
        self.assertEqual(code, 0, screen)
        self.assertEqual({k: r["tilt_correction"] for k, r in self.rows().items()}, {"a.bmp": "", "b.bmp": "false", "c.bmp": ""})
        told = [e for e in read_csv(self.work / "catalog" / "errors.csv") if "TiltCompensation=45" in e["message"]]
        self.assertEqual([(Path(e["file"]).name, "Do not rely on the scale in Y" in e["message"]) for e in told], [("a.bmp", True)])
        reasons = [r["reason"] for r in read_csv(self.work / "catalog" / "missing_fields.csv") if r["field"] == "tilt_correction"]
        self.assertEqual(sorted(reasons), ["ambiguous:TiltCompensation", "not_recorded_by_vendor"])
        self.assertIn("The text file of 1 micrograph names a tilt compensation", (self.work / "report" / "METHODS_sem.md").read_text(encoding="utf-8"))

    def test_a_slowed_beam_is_named(self):
        """Known issue 427: DecelerationVoltage stands in the text files of most models and was not looked at."""
        for name, volts in (("a.bmp", "1500 Volt"), ("b.bmp", "0 Volt")):
            text = synth.sidecar_text(name, {**S4800, "DecelerationVoltage": volts}, drop=("FOV",))
            self.put(name, synth.content(rows=960, cols=1280, seed=len(volts)), text)
        code, screen = self.steps("catalog,report")
        self.assertEqual(code, 0, screen)
        told = [m for m in self.errors() if "beam deceleration" in m]
        self.assertEqual(len(told), 1, self.errors())
        self.assertIn("DecelerationVoltage=1500 Volt", told[0])
        self.assertEqual({k: r["landing_energy_kv"] for k, r in self.rows().items()}, {"a.bmp": "", "b.bmp": ""})
        reasons = {r["id"]: r["reason"] for r in read_csv(self.work / "catalog" / "missing_fields.csv") if r["field"] == "landing_energy_kv"}
        self.assertEqual(sorted(reasons.values()), ["ambiguous:DecelerationVoltage", "not_applicable:beam_deceleration_off"])
        self.assertIn("; beam deceleration on for 1 micrograph (landing energy not known)",
                      (self.work / "report" / "METHODS_sem.md").read_text(encoding="utf-8"))

    def test_dates_of_a_microscope_that_writes_the_day_first(self):
        """Known issue 426: 21/01/2015 was left empty, and 06/01/2015 of the same microscope was read as 1 June."""
        def put(name, date, serial):
            text = synth.sidecar_text(name, {**S4800, "Date": date, "SerialNumber": serial}, drop=("FOV",))
            self.put(name, synth.content(rows=960, cols=1280, seed=int(date[:2]) + int(serial[0])), text)
        put("a.bmp", "21/01/2015", "1-01")
        put("b.bmp", "06/01/2015", "1-01")
        put("d.bmp", "03/25/2015", "1-01")                                  # 25 is the day in any order
        put("c.bmp", "06/01/2015", "2-02")                                  # of another microscope: read as before
        code, screen = self.steps("catalog")
        self.assertEqual(code, 0, screen)
        self.assertEqual({k: r["date"] for k, r in self.rows().items()}, {"a.bmp": "", "b.bmp": "", "c.bmp": "2015-06-01", "d.bmp": "2015-03-25"})
        told = [m for m in self.errors() if "day or the month" in m]
        self.assertEqual(len(told), 1, self.errors())
        self.assertIn("Date=06/01/2015", told[0])
        self.assertIn("ambiguous:Date", (self.work / "catalog" / "missing_fields.csv").read_text(encoding="utf-8"))

    def test_a_text_file_of_another_form_gives_the_true_reason(self):
        """Known issue 423: the text of a transmission microscope names its picture, in the key "File name"."""
        text = synth.sidecar_text("a.tif", S4800)
        self.put("a.jpg", sidecar=text.replace("ImageName=", "File name="))
        self.put("b.bmp")
        code, screen = self.steps("catalog")
        self.assertEqual((code, list(self.rows())), (0, ["b.bmp"]), screen)
        told = "\n".join(self.errors())
        self.assertEqual(told.count("a [SemImageFile] text of another form (key 'File name' in the place of ImageName, instrument "), 2, told)
        self.assertNotIn("names another image or none", told)
        self.assertIn("WARNING: 1 image(s) left out, because the text file with their name has a form that is not read", screen)
        self.assertNotIn("names another image", screen)
        self.assertNotIn("without the key ImageName", told)
        notes = {f["relpath"]: f["note"] for f in read_csv(self.work / "catalog" / "files.csv")}
        self.assertTrue(notes["a.txt"].startswith("a [SemImageFile] text of another form"), notes)
        self.assertTrue(notes["a.jpg"].startswith("left out: a.txt, which has its name, is a [SemImageFile] text of another form"), notes)

    def test_a_picture_whose_text_file_names_another_one_is_named(self):
        """JPEG and BMP files were left out without a word, a TIFF with a warning. A copy beside the named image is no loss."""
        self.put("a.jpg", sidecar=synth.sidecar_text("elsewhere.jpg", S4800))
        self.put("b.bmp")
        Image.fromarray(FRAME).save(self.src / "b.jpg")
        code, text = self.steps("catalog")
        self.assertEqual((code, list(self.rows())), (0, ["b.bmp"]), text)
        self.assertEqual([m for m in self.errors() if m.startswith("left out")],
                         ["left out (no OME-TIFF, no picture): the sidecar with its name, a.txt, names another image or none (ImageName), and "
                          "no other sidecar names this one"])
        notes = {f["relpath"]: f["note"] for f in read_csv(self.work / "catalog" / "files.csv")}
        self.assertEqual(notes["b.jpg"], "a copy in another format: its sidecar names b.bmp")


class NamesThatAreNotUtf8(PictureCase):
    """Known issue 311, on Linux: one name with the byte of a Windows code page stopped the whole step with UnicodeEncodeError."""

    def test_the_others_are_read_and_the_file_is_named(self):
        self.put("good.bmp")
        for name in (b"gr\xfcn.tif", b"notes \xb5m.doc"):
            try:
                with open(os.path.join(os.fsencode(self.src), name), "wb") as fh:
                    fh.write(b"x")
            except (OSError, UnicodeDecodeError):
                self.skipTest("this file system holds no name that is not UTF-8")
        code, text = self.steps()
        self.assertEqual((code, self.rows()["good.bmp"]["status"]), (1, "ok"), text)
        errors = [(e["severity"], Path(e["file"]).name) for e in read_csv(self.work / "catalog" / "errors.csv")]
        self.assertEqual(errors, [("error", "gr\\udcfcn.tif"), ("warning", "notes \\udcb5m.doc")])
        self.assertIn("2 file(s) not read, because the name is not UTF-8 text", text)


class DecimalComma(unittest.TestCase):
    """Public TM3000 files hold PixelSize=16,60 (a computer with a decimal comma). Up to 1.4.1: no size, no bar."""

    def test_read_only_where_the_magnification_fits(self):
        tm = {"InstructName": "TM3000", "DataSize": "1280x1100", "Magnification": "8000"}
        for size, over, want in (("16,02", {}, (16.02, "ok")),                             # 164 mm / 8000 / 1280 = 16.016 nm
                                 ("16,60", {}, (16.6, "not_checked")),                     # 3.6 % off: used, with a warning
                                 ("1,602", {}, (None, "not_checked")), ("16,602", {"Magnification": "8"}, (None, "not_checked")),
                                 ("16,02", {"Magnification": "80000"}, (None, "not_checked")),
                                 ("16,02", {"InstructName": "X-1"}, (None, "not_checked")),
                                 ("16,02", {"Magnification": ""}, (None, "not_checked"))):
            with self.subTest(size=size, **over):
                v = hitachi_fields(rows=1100, PixelSize=size, **{**tm, **over})
                self.assertEqual((v["pixel_size_x_nm"], v["calibration_check"]), want)
                if want[0]:
                    self.assertEqual(v["pixel_size_source_key"], "PixelSize (decimal comma)")


if __name__ == "__main__":
    unittest.main()
