# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/sem/test_sem_silent_faults.py -- runs that said nothing, or "ok", although something was wrong.

Purpose
    Each test repeats one fault of 1.4.1 (known issues 300 to 304, 314, 325; at the test 318, 319, 385, 386, 388) and asks for a plain word, a refusal or the right number:
    300  catalog.on_calibration_mismatch: field_width took a stored field of view of any length ("12.7 m", the micro sign lost);
    301  calibration_rel_diff read 0 where the magnification confirmed the size, because the size was compared with itself;
    302  after a `catalog` that did not finish, a later step run alone took the tables as they were;
    303  `convert` with a metadata_long.csv that was cut short wrote OME-TIFFs without a part of the vendor keys, status ok;
    304  `render` or `analyse` alone, after a source file was replaced, showed the former picture without a word;
    325  the report of a run in which `render` or `analyse` was stopped by an error said "Errors and warnings: none";
    314  a text file (Hitachi) or a header (Zeiss) that changed after `catalog` was not noticed by `convert`.
How to run
    python -m unittest tests.emproc.sem.test_sem_silent_faults        (synthetic files only)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import tracemalloc
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import tifffile

try:
    from . import _helpers as H
except ImportError:  # run as a script from this folder
    import _helpers as H  # type: ignore

from improc import provenance  # noqa: E402
from emproc.sem import databar, fields, hitachi, png, quality, synthetic as synth  # noqa: E402
from emproc.sem.steps import _common  # noqa: E402
from emproc.sem.tables import read_csv  # noqa: E402

# 1280 x 960, x10000: 127 mm / 10000 = 12.7 um = 1280 x 9.921875 nm (relation of a real S-4800 sidecar)
S4800 = {"DataSize": "1280x960", "PixelSize": "9.921875", "Magnification": "10000", "InstructName": "S-4800"}


def hitachi_fields(cols=1280, rows=960, drop=("FOV",), tolerance=fields.CALIBRATION_TOLERANCE, **overrides):
    """Normalised fields of a made-up Hitachi sidecar."""
    entries, _a = hitachi.parse_sidecar_text(synth.sidecar_text("x.tif", {**S4800, **overrides}, drop=drop))
    return fields.normalise("hitachi", hitachi.entry_map(entries), rows=rows, cols=cols, tolerance=tolerance)[0]


class Case(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="semproc_test_"))      # rule: nothing is deleted
        self.src, self.work = self.base / "source", self.base / "work"

    def steps(self, steps="all", **sections):
        """(exit code, everything printed) of one run of the command line."""
        cfg = H.write_config(self.base / "pipeline.yaml", sections.pop("sources", [self.src]), self.work, **sections)
        code, out, err = H.run_cli(["--config", str(cfg), "--steps", steps])
        return code, out + err


class ColumnsCutOff(Case):
    def test_a_stored_height_alone_does_not_confirm_the_columns(self):
        """Half of the columns are left, and the header holds a field height and no width: it was "ok", and the size in X can be half of the true one."""
        for frame, want in ((synth.content(), "ok"), (synth.content()[:, ::2], "mismatch")):
            synth.write_zeiss(self.src / "s.tif", frame=frame, tag=synth.czsem_bytes(drop=("AP_WIDTH",)))
            self.steps("catalog")
            row, = read_csv(self.work / "catalog" / "micrographs.csv")
            self.assertEqual((row["calibration_check"], bool(row["pixel_size_x_nm"])), (want, want == "ok"), row["calibration_basis"])


class ImpossibleFieldWidth(Case):
    def test_field_width_of_metres_gives_no_size(self):
        """Up to 1.4.1: pixels of 9.9 mm and a scale bar of 2000 mm, with the ordinary warning."""
        v = hitachi_fields(drop=(), FOV="12.7 m")
        v.update(rows=960, cols=1280)
        self.assertEqual(v["calibration_check"], "mismatch")
        text = fields.apply_calibration_policy(v, "field_width")
        self.assertIsNone(v["pixel_size_x_nm"])
        self.assertEqual(v["calibration_decision"], "refused_mismatch")
        self.assertIn("no pixel size of an SEM image", text)

    def test_a_possible_field_width_is_taken_as_before(self):
        v = hitachi_fields(drop=(), FOV="25.4 um")
        v.update(rows=960, cols=1280)
        self.assertIsNone(fields.apply_calibration_policy(v, "field_width"))
        self.assertAlmostEqual(v["pixel_size_x_nm"], 19.84375)


class RealDifference(Case):
    def test_difference_from_the_magnification_is_given(self):
        for size, diff in (("9.921875", 0.0), ("9.96", 9.96 / 9.921875 - 1), ("9.9", 1 - 9.9 / 9.921875)):
            with self.subTest(size=size):
                v = hitachi_fields(PixelSize=size)
                self.assertEqual(v["calibration_check"], "ok")
                self.assertAlmostEqual(v["calibration_rel_diff"], diff, places=9)
                self.assertEqual(v["pixel_size_x_nm"], float(size))        # never derived from the magnification

    def test_a_raised_tolerance_shows_what_it_accepts(self):
        v = hitachi_fields(PixelSize=str(9.921875 * 1.09), tolerance=0.1)
        self.assertEqual(v["calibration_check"], "ok")
        self.assertAlmostEqual(v["calibration_rel_diff"], 0.09, places=6)

    def test_resized_image_is_a_mismatch_as_before(self):
        v = hitachi_fields(cols=640, rows=480)
        v.update(rows=480, cols=640)
        self.assertEqual(v["calibration_check"], "mismatch")
        self.assertIsNone(fields.apply_calibration_policy(v, "field_width"))
        self.assertAlmostEqual(v["pixel_size_x_nm"], 19.84375)


class UnfinishedCatalogue(Case):
    def test_later_steps_refuse_it_until_catalog_has_finished(self):
        synth.write_zeiss(self.src / "a.tif")
        self.assertEqual(self.steps()[0], 0)
        real = _common.write_csv

        def full(path, rows, columns):                                      # the disk is full at the fifth table
            if Path(path).name == "metadata_long.csv":
                Path(path).write_bytes(b"id,vendor,order,section,key,label,value,number,unit\n")
                raise OSError(28, "No space left on device")
            return real(path, rows, columns)
        with mock.patch.object(_common, "write_csv", full):
            self.assertEqual(self.steps("catalog")[0], 1)
        for step in ("convert", "render", "analyse", "report"):
            with self.subTest(step=step):
                code, text = self.steps(step)
                self.assertEqual(code, 1, text)
                self.assertIn("the last run of the step catalog did not finish", text)
        self.assertEqual(self.steps()[0], 0)                                # catalog has finished: all steps run again
        self.assertEqual(self.steps("render")[0], 0)
        self.assertEqual([p.name for p in (self.work / "catalog").iterdir() if p.suffix != ".csv"], [])

    def test_the_mark_is_in_no_manifest(self):
        synth.write_zeiss(self.src / "a.tif")
        with mock.patch.object(_common, "write_csv", side_effect=OSError(28, "No space left on device")):
            self.assertEqual(self.steps("catalog")[0], 1)
        manifest = self.work / "improc_manifest.json"
        self.assertNotIn("unfinished", manifest.read_text(encoding="utf-8") if manifest.is_file() else "")


class StoppedStep(Case):
    def test_the_report_names_a_step_that_did_not_finish(self):
        synth.write_hitachi(self.src, "a_1")
        self.assertEqual(self.steps()[0], 0)
        summary = self.work / "report" / "summary.md"
        self.assertIn("## Errors and warnings\n\nnone", summary.read_text(encoding="utf-8"))
        real = _common.write_csv

        def full(path, rows, columns):
            if Path(path).name in ("display_ranges.csv", "scale_bars.csv"):
                raise OSError(28, "No space left on device")
            return real(path, rows, columns)
        with mock.patch.object(_common, "write_csv", full):
            self.assertEqual(self.steps("catalog,convert,render,report")[0], 1)
        for steps in (None, "report"):                                      # the same run, and the report alone after it
            if steps:
                self.steps(steps)
            text = summary.read_text(encoding="utf-8")
            self.assertIn("the last run of the step render did not finish" if steps else
                          "- render [error]: the step ended with FAILED in this run and did not finish: OSError", text)
            self.assertEqual(text.count("cut short or"), 1)                  # said once
            self.assertIn("- render: 1 of 1 rendered (the last run did not finish, so this can be of an earlier one)", text)
            self.assertNotIn("the last run of the step convert", text)
        self.assertEqual(self.steps("render,report")[0], 0)
        self.assertIn("## Errors and warnings\n\nnone", summary.read_text(encoding="utf-8"))
        self.assertFalse((self.work / "render" / "_unfinished").exists())


class CutMetadata(Case):
    def test_convert_compares_the_number_of_vendor_keys(self):
        synth.write_zeiss(self.src / "a.tif")
        self.assertEqual(self.steps("catalog")[0], 0)
        table = self.work / "catalog" / "metadata_long.csv"
        lines = table.read_bytes().splitlines(keepends=True)
        table.write_bytes(b"".join(lines[:len(lines) // 2]))
        code, text = self.steps("convert")
        self.assertEqual(code, 1, text)
        row, = read_csv(self.work / "convert" / "conversion.csv")
        self.assertEqual(row["status"], "failed")
        self.assertIn("vendor keys", row["message"])


class NamedInTheTexts(Case):
    def test_a_smartsem_picture_with_another_ending_is_named(self):
        """Known issue 386. A TIFF of another kind with another ending stays without a word: many formats are TIFF inside."""
        synth.write_zeiss(self.src / "whole.tif")
        synth.write_zeiss(self.src / "renamed.dat", frame=synth.content(seed=2))
        other = io.BytesIO()
        tifffile.imwrite(other, synth.content(seed=4))
        (self.src / "photo.nef").write_bytes(other.getvalue())
        code, text = self.steps("catalog")
        self.assertEqual(code, 0, text)
        said = [e["file"].rsplit("/", 1)[-1].rsplit("\\", 1)[-1] for e in read_csv(self.work / "catalog" / "errors.csv")]
        self.assertEqual(said, ["renamed.dat"])

    def test_an_empty_or_damaged_picture_is_called_so(self):
        """Up to 1.4.2 both said "image format .tif is not supported (TIFF, JPEG and BMP are)"."""
        for name, content in (("empty", b""), ("damaged", b"\0" * 5000)):
            synth.write_hitachi(self.src, name)
            (self.src / f"{name}.tif").write_bytes(content)
        code, text = self.steps("catalog")
        self.assertEqual(code, 1, text)
        rows = {r["file"].replace("\\", "/").rsplit("/", 1)[-1]: r["message"] for r in read_csv(self.work / "catalog" / "errors.csv") if r["severity"] == "error"}
        self.assertIn("the file is empty", rows["empty.tif"])
        self.assertIn("the first bytes are not those of a TIFF", rows["damaged.tif"])

    def test_one_file_under_several_paths_is_no_duplicate(self):
        """Known issue 401."""
        (self.src / "run1").mkdir(parents=True)
        (self.src / "copies").mkdir()
        first = self.src / "run1" / "a.tif"
        synth.write_zeiss(first)
        os.link(first, self.src / "run1" / "b.tif")                          # two names of one file
        (self.src / "copies" / "c.tif").write_bytes(first.read_bytes())       # a true copy
        os.link(first, self.src / "run1" / "d.tif")
        code, text = self.steps("catalog,report", sources=[str(self.src), str(self.src / "run1")])
        self.assertEqual(code, 0, text)
        self.assertIn("the source folders lie inside each other: 3 file(s)", text)
        roles = {r["relpath"]: r["role"] for r in read_csv(self.work / "catalog" / "files.csv")}
        self.assertEqual(roles, {"copies/c.tif": "representative", "run1/a.tif": "duplicate", "run1/b.tif": "same_file", "run1/d.tif": "same_file"})
        row, = read_csv(self.work / "catalog" / "micrographs.csv")
        self.assertEqual(Path(row["duplicate_of"]), first)
        self.assertIn("in other folders, or links to them (role duplicate or same_file", (self.work / "report" / "METHODS_sem.md").read_text(encoding="utf-8"))

    def test_catalog_alone_names_pictures_with_the_former_pixel_size(self):
        """Known issue 405: after `catalog` alone with another setting, the pictures of the run before kept their bars, and only `report` said so."""
        synth.write_zeiss(self.src / "a.tif", frame=synth.content(480, 640), tag=synth.czsem_bytes({
            "DP_IMAGE_STORE": "640 * 480", "AP_IMAGE_PIXEL_SIZE": "10 nm", "AP_WIDTH": "12.8 \u00b5m", "AP_HEIGHT": "9.6 \u00b5m"}))
        self.assertNotIn("do not fit the catalogue", self.steps("catalog,convert,render", catalog={"on_calibration_mismatch": "pixel_size"})[1])
        code, text = self.steps("catalog", catalog={"on_calibration_mismatch": "field_width"})
        self.assertEqual(code, 0, text)
        self.assertIn("do not fit the catalogue", text)
        self.assertIn("the scale bar was drawn with 10", text)

    def test_large_pictures_need_little_memory_and_give_the_same_numbers(self):
        """Known issue 406: `analyse` needed 42 bytes for each pixel, 34 GB for the largest picture that a SmartSEM can store."""
        rng = np.random.default_rng(3)
        for dtype, scale in ((np.uint8, 1), (np.uint16, 200), (np.int16, 100)):
            a = np.clip(rng.normal(110, 40, (1300, 1100)), 5, 250) * scale          # more rows than one band, clipped at both ends
            a = np.rint(a).astype(dtype)
            f = a.astype(np.float64)
            with self.subTest(str(dtype)):
                tracemalloc.start()
                m = quality.measures(a)
                img, _facts = png.render_valid(a, float(a.min()), float(a.max()), 5.0, 4096)
                bar = databar.detect(a)
                peak = tracemalloc.get_traced_memory()[1]
                tracemalloc.stop()
                if dtype == np.uint8:                                              # 16 bits need counts of 16 MB, much for a picture as small as this
                    self.assertLess(peak, 14 * a.size)
                self.assertFalse(bar["present"])
                self.assertEqual(img.shape, a.shape)
                black, white = quality.clipping_levels(a)
                self.assertEqual((black, white), (int(a.min()), int(a.max())))
                r = (f[:-2, :-2] - 2 * f[:-2, 1:-1] + f[:-2, 2:] - 2 * f[1:-1, :-2] + 4 * f[1:-1, 1:-1] - 2 * f[1:-1, 2:]
                     + f[2:, :-2] - 2 * f[2:, 1:-1] + f[2:, 2:])
                clip = np.lib.stride_tricks.sliding_window_view((a <= black) | (a >= white) | (a == 0), (3, 3)).any((2, 3))
                r = r[~clip]
                self.assertEqual(m["noise_sigma"], quality.MAD_TO_SIGMA * np.median(np.abs(r - np.median(r))) / 6)
                lap = f[:-2, 1:-1] + f[2:, 1:-1] + f[1:-1, :-2] + f[1:-1, 2:] - 4 * f[1:-1, 1:-1]
                for name, value in (("mean", f.mean()), ("std", f.std()), ("sharpness_laplacian_var", lap.var()), ("sharpness_rel", lap.var() / f.var())):
                    self.assertAlmostEqual(m[name] / value, 1, places=12, msg=name)
                blocks = f[:1295, :1099].reshape(185, 7, 157, 7).mean((1, 3))
                np.testing.assert_allclose(png.block_reduce(a, 7)[:185, :157], blocks, rtol=1e-13)

    def test_pictures_with_both_ends_of_the_range(self):
        """The largest differences that a type can hold: the counts of `sharpness` and `noise_sigma` must have room for them."""
        for dtype in (np.uint8, np.int8, np.uint16, np.int16):
            low, high = np.iinfo(dtype).min, np.iinfo(dtype).max
            for a in (np.indices((40, 40)).sum(0) % 2, (np.arange(1600).reshape(40, 40) % 7 == 0)):
                a = np.where(a, high, low).astype(dtype)
                f = a.astype(np.float64)
                lap = f[:-2, 1:-1] + f[2:, 1:-1] + f[1:-1, :-2] + f[1:-1, 2:] - 4 * f[1:-1, 1:-1]
                self.assertAlmostEqual(quality.sharpness(a)[0] / lap.var(), 1, places=12)
                quality.measures(a)

    def test_the_histogram_of_a_float64_picture_is_exact(self):
        """Known issue 385."""
        a = 1 + np.random.default_rng(0).integers(0, 50, (synth.ROWS, synth.COLS)) * 2.0 ** -40
        synth.write_zeiss(self.src / "a.tif", frame=a)
        code, text = self.steps("catalog,convert,analyse")
        self.assertEqual(code, 0, text)
        rows = read_csv(next((self.work / "analyse" / "analysis").glob("*__hist.csv")))
        values, counts = np.unique(a, return_counts=True)
        self.assertEqual([float(r["value"]) for r in rows], values.tolist())
        self.assertEqual([int(r["count"]) for r in rows], counts.tolist())

    def test_the_hash_of_the_settings_holds_the_default_values(self):
        """Known issue 388: a default value that is written out changes nothing."""
        synth.write_zeiss(self.src / "a.tif")
        found = []
        for more in ({}, {"render": {"max_px": 2048}}, {"render": {"max_px": 1024}}):
            self.steps("catalog", **more)
            found.append(json.loads((self.work / "improc_manifest.json").read_text(encoding="utf-8"))["run"]["settings_sha256"])
        self.assertEqual(found[0], found[1])
        self.assertNotEqual(found[0], found[2])

    def test_a_tiff_without_its_ending_is_named(self):
        """Known issue 318."""
        for name in ("a.tif", "b.tif_", "c"):
            synth.write_zeiss(self.src / "x.tif", frame=synth.content(seed=ord(name[0])))
            (self.src / "x.tif").rename(self.src / name)
        (self.src / "notes").write_bytes(b"II, a text")
        code, text = self.steps("catalog")
        self.assertEqual(code, 0, text)
        named = {Path(r["file"]).name for r in read_csv(self.work / "catalog" / "errors.csv") if "TIFF by its first bytes" in r["message"]}
        self.assertEqual(named, {"b.tif_", "c"})
        self.assertEqual(len(read_csv(self.work / "catalog" / "micrographs.csv")), 1)

    def test_the_methods_text_names_a_tilted_stage(self):
        """Known issue 319."""
        for i, tilt in enumerate(("0.0", "-45.0", "54.0", "0.5")):                   # below 1 degree: not named
            synth.write_zeiss(self.src / f"{i}.tif", frame=synth.content(seed=i), tag=synth.czsem_bytes({"AP_STAGE_AT_T": f"{tilt} \u00b0"}))
        self.assertEqual(self.steps()[0], 0)
        text = (self.work / "report" / "METHODS_sem.md").read_text(encoding="utf-8")
        self.assertIn("The stage was tilted by 45\u201354 degrees for 2 micrographs", text)


    def test_a_picture_with_tilt_correction_is_named(self):
        """Known issue 372. The angle is in the header when the correction is off, too."""
        for name, state, angle in (("on", "On", "36.0"), ("german", "Ein", "-36.0"), ("small", "On", "2.0"), ("steep", "On", "120.0"), ("off", "Off", "70.0"), ("aus", "Aus", "36.0")):
            tag = synth.czsem_bytes({"AP_STAGE_AT_T": "54.0 \u00b0", "DP_TILT_CORRECTION": state, "AP_TILT_ANGLE": f"{angle} \u00b0"})
            synth.write_zeiss(self.src / f"{name}.tif", frame=synth.content(seed=len(name)), tag=tag)
        code, console = self.steps()
        self.assertEqual(code, 0, console)
        said = {Path(r["file"]).stem: r["message"] for r in read_csv(self.work / "catalog" / "errors.csv") if "tilt correction" in r["message"]}
        self.assertIn("gives no usable angle", said.pop("steep"))
        self.assertEqual(set(said), {"on", "german"})
        for message in said.values():
            self.assertIn("(36 degrees)", message)
            self.assertIn("are 0.809 times what the pixel size gives", message)          # cos(36 degrees)
        self.assertRegex(console, r"WARNING: 3 image\(s\) taken with tilt correction")
        rows = {Path(r["file"]).stem: r for r in read_csv(self.work / "catalog" / "micrographs.csv")}
        self.assertEqual({n: r["tilt_correction"] for n, r in rows.items()}, {"on": "true", "german": "true", "small": "true", "steep": "true", "off": "false", "aus": "false"})
        text = (self.work / "report" / "METHODS_sem.md").read_text(encoding="utf-8")
        self.assertIn("3 micrographs were taken with the tilt correction of the microscope (36 degrees; the angle of 1 is not known); the pixel size holds in X", text)
        self.assertIn("The stage was tilted by 54 degrees for 3 micrographs", text)
        self.assertNotIn("unless the microscope corrected", text)


class ReplacedSource(Case):
    def test_a_step_run_alone_names_a_source_that_was_replaced(self):
        synth.write_zeiss(self.src / "a.tif")
        synth.write_zeiss(self.src / "b.tif", frame=synth.content(seed=3))
        self.assertEqual(self.steps()[0], 0)
        self.assertNotIn("WARNING", self.steps("render")[1])
        synth.write_zeiss(self.src / "a.tif", frame=synth.content(seed=8))
        for step in ("render", "analyse"):
            with self.subTest(step=step):
                code, text = self.steps(step)
                self.assertIn(f"{step}: WARNING: 1 source file(s) are not the ones that were converted", text)
                self.assertIn("a.tif", text)
                self.assertEqual(code, 0, text)
                self.assertIn("a.tif", (self.work / step / "errors.csv").read_text(encoding="utf-8"))

    def change_text_file(self):
        """The text file gets another pixel size and magnification; the image keeps every byte."""
        path = self.src / "h.txt"
        synth.write_sidecar(path, synth.sidecar_text("h.tif", {**S4800, "PixelSize": "19.84375", "Magnification": "5000"}, drop=("FOV",)))

    def test_a_changed_text_file_is_a_changed_source(self):
        """Known issue 314: only the image was compared, so `convert` alone wrote the pixel size of the former text file, with status ok."""
        synth.write_hitachi(self.src, "h", frame=synth.content(rows=960, cols=1280), overrides={**S4800, "FOV": ""})
        self.assertEqual(self.steps()[0], 0)
        first, = read_csv(self.work / "convert" / "conversion.csv")
        ident = self.identifier()
        self.change_text_file()
        for step in ("render", "analyse"):
            self.assertIn(f"{step}: WARNING: 1 source file(s) are not the ones that were converted", self.steps(step)[1])
        code, text = self.steps("convert")
        row, = read_csv(self.work / "convert" / "conversion.csv")
        self.assertEqual((code, row["status"]), (1, "failed"), text)
        self.assertIn("h.txt changed since catalog", row["message"])
        self.assertEqual(self.steps()[0], 0)                                     # all steps again: the new size, and another conversion
        row, = read_csv(self.work / "convert" / "conversion.csv")
        self.assertEqual((first["physical_size_x_um"], row["physical_size_x_um"]), ("0.009921875", "0.01984375"))
        self.assertNotEqual(self.identifier(), ident)

    def identifier(self):
        path, = (self.work / "convert" / "tif").glob("*.tif")
        return provenance.read_tiff(path)["conversion_id"]

    def test_a_zeiss_header_that_changed_is_a_changed_source(self):
        """The same pixels with another tag: the description named the SHA-256 of a file that was not read."""
        synth.write_zeiss(self.src / "a.tif")
        self.assertEqual(self.steps("catalog")[0], 0)
        synth.write_zeiss(self.src / "a.tif", tag=synth.czsem_bytes({"SV_USER_TEXT": "another text"}))
        code, text = self.steps("convert")
        self.assertEqual(code, 1, text)
        self.assertIn("a.tif changed since catalog", read_csv(self.work / "convert" / "conversion.csv")[0]["message"])

    def test_a_source_that_is_not_there_is_not_called_replaced(self):
        synth.write_zeiss(self.src / "a.tif")
        self.assertEqual(self.steps()[0], 0)
        (self.src / "a.tif").rename(self.base / "away.tif")
        code, text = self.steps("render")
        self.assertEqual(code, 0, text)
        self.assertNotIn("are not the ones that were converted", text)
        self.assertIn("1 source file(s) could not be read", text)


class EarlierOutputs(Case):
    """Known issue 206: outputs of an earlier run stayed under good names after the micrograph had been replaced or could not be read."""

    def names(self):
        out = {}
        for folder in ("convert/tif", "render/png", "analyse/analysis"):
            out[folder] = {p.name.split("__")[0].split(".")[0] for p in (self.work / folder).iterdir() if p.is_file()}
        return out

    def test_they_are_moved_aside_and_the_archive_verifies(self):
        from improc import cli as improc_cli
        import contextlib
        import io
        synth.write_zeiss(self.src / "a.tif")
        synth.write_zeiss(self.src / "b.tif", frame=synth.content(seed=3))
        self.assertEqual(self.steps()[0], 0)
        old = {r["relpath"]: r["id"] for r in read_csv(self.work / "catalog" / "micrographs.csv")}
        for case in ("replaced", "cut short"):
            with self.subTest(case=case):
                if case == "replaced":
                    synth.write_zeiss(self.src / "a.tif", frame=synth.content(seed=8))
                else:
                    whole = (self.src / "a.tif").read_bytes()
                    (self.src / "a.tif").write_bytes(whole[:len(whole) // 2])
                code, text = self.steps()
                self.assertEqual(code, 0 if case == "replaced" else 1, text)
                self.assertIn("they are now in render/png/_superseded/", text)
                good = {r["id"] for r in read_csv(self.work / "convert" / "conversion.csv") if r["status"] == "ok"}
                self.assertNotIn(old["a.tif"], good)
                for folder, ids in self.names().items():
                    self.assertEqual(ids, good, folder)
                out = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                    # since known issue 429 a run with a failed file is no plain OK; the files match in both cases
                    self.assertEqual(improc_cli.main(["verify", str(self.work)]), code, out.getvalue())
                self.assertIn(" 0 data file(s) changed, 0 missing;", out.getvalue())
                self.assertEqual(out.getvalue().rstrip().endswith(": OK"), case == "replaced", out.getvalue())
        aside = [p.name for p in (self.work / "convert" / "tif" / "_superseded").iterdir()]
        self.assertEqual(len(aside), 2)
        self.assertTrue(any(old["a.tif"] in n for n in aside))
        # a copy that is lost, too, is found missing: nothing shows then that the file still exists
        lost, = [p for p in (self.work / "convert" / "tif" / "_superseded").iterdir() if old["a.tif"] in p.name]
        lost.unlink()
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.assertEqual(improc_cli.main(["verify", str(self.work)]), 1)
        self.assertIn(" 1 missing;", out.getvalue())


class VerifyNamesFailedSteps(Case):
    """Known issue 429. SEmProc has one manifest for all steps, so the last run may not name the step that failed before it."""

    def verify(self):
        from improc import cli as improc_cli
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = improc_cli.main(["verify", str(self.work)])
        lines = out.getvalue().splitlines()
        return code, [line.split()[1:3] for line in lines if line.startswith("  STEP ")], lines[-1]

    def test_until_the_step_ran_again_to_its_end(self):
        from emproc.sem.steps import render
        synth.write_zeiss(self.src / "a.tif")
        self.assertEqual(self.steps()[0], 0)
        self.assertEqual(self.verify()[:2], (0, []))
        with mock.patch.object(render, "run", side_effect=OSError("no drive")):
            self.assertEqual(self.steps("catalog,render,report")[0], 1)
        self.assertEqual(self.verify()[:2], (1, [["FAILED", "render"]]))
        self.assertEqual(self.steps("report")[0], 0)                   # a later run of another step: its own manifest says ok
        code, steps, last = self.verify()
        self.assertEqual((code, steps), (1, [["FAILED", "render"]]))
        self.assertNotRegex(last, r"\bOK\b")
        self.assertEqual(self.steps("render")[0], 0)
        code, steps, last = self.verify()
        self.assertEqual((code, steps), (0, []), last)


class MicrographsWithoutConversion(Case):
    """Known issue 463. A micrograph that convert has not seen was missing from every result: "1 of 1", no warning, exit code 0."""

    def test_each_step_and_the_report_name_it(self):
        synth.write_zeiss(self.src / "a.tif")
        self.assertEqual(self.steps()[0], 0)
        synth.write_zeiss(self.src / "b.tif", frame=synth.content(seed=9))
        code, text = self.steps("catalog,render,analyse,report")
        self.assertEqual(code, 1, text)
        self.assertIn("render: 1 of 2 rendered", text)
        self.assertIn("analyse: 1 of 2 analysed", text)
        for step in ("render", "analyse"):
            self.assertIn(f"{step}: ERROR: 1 micrograph(s) of the catalogue are not converted", text)
            row, = [r for r in read_csv(self.work / step / "errors.csv") if r["severity"] == "error"]
            self.assertTrue(row["file"].endswith("b.tif"))
        summary = (self.work / "report" / "summary.md").read_text(encoding="utf-8")
        self.assertIn("- convert: 1 of 1 converted and verified; 1 more not seen by this step (below)", summary)
        self.assertRegex(summary, r"report \[error\] \S+ \S*b\.tif: has not got an OME-TIFF: the step convert has not seen this micrograph")
        self.assertEqual(self.steps()[0], 0)                            # all steps: nothing is left
        self.assertNotIn("not seen", (self.work / "report" / "summary.md").read_text(encoding="utf-8"))

    def test_the_report_names_steps_that_were_not_run_again(self):
        synth.write_zeiss(self.src / "a.tif")
        self.assertEqual(self.steps("catalog,convert,render,report")[0], 0)      # analyse never ran: nothing to say about it
        synth.write_zeiss(self.src / "b.tif", frame=synth.content(seed=9))
        code, text = self.steps("catalog,convert,report")
        self.assertEqual(code, 1, text)
        self.assertIn("the step render has not seen this micrograph", text)
        self.assertNotIn("the step analyse", text)

class CopiesWithOtherTextFiles(Case):
    """Known issue 465. One picture lies in two folders, and the text files name two samples: the first was used, the second named nowhere."""

    def test_the_keys_and_both_files_are_named(self):
        for folder, sample, volt in (("A", "wild type", "5000 Volt"), ("B", "mutant", "15000 Volt")):
            synth.write_hitachi(self.src / folder, "im", overrides={"SampleName": sample, "AcceleratingVoltage": volt})
        code, text = self.steps("catalog")
        self.assertEqual(code, 0, text)                                 # the size is not in doubt
        self.assertIn("WARNING: 1 image(s) with equal copies whose text files say different things", text)
        row, = [r for r in read_csv(self.work / "catalog" / "errors.csv") if "copies of this image" in r["message"]]
        for part in ("differ in 2 key(s)", "SampleName: wild type (", "mutant (", "AcceleratingVoltage: 5000 Volt ("):
            self.assertIn(part, row["message"])
        self.assertEqual(read_csv(self.work / "catalog" / "micrographs.csv")[0]["sample_id"], "wild type")

    def test_a_renamed_copy_is_no_contradiction(self):
        for name in ("im", "copy of im"):
            synth.write_hitachi(self.src, name, overrides={"AcceleratingVoltage": "5000 Volt" if name == "im" else "5000.0 Volt"})
        self.assertNotIn("say different things", self.steps("catalog")[1])
        self.assertEqual(len(read_csv(self.work / "catalog" / "micrographs.csv")), 1)


class ReportOfAnotherRun(Case):
    """Known issue 464. The methods text is made from the present catalogue, and the pictures and OME-TIFFs can be of an earlier one."""

    def test_the_data_bar_was_left_in_the_picture(self):
        synth.write_zeiss(self.src / "a.tif", frame=synth.add_smartsem_zone(synth.content(seed=4), 200, 40))
        self.assertEqual(self.steps(databar={"method": "none"})[0], 0)
        code, text = self.steps("catalog,report", databar={"method": "auto"})
        self.assertEqual(code, 1, text)
        self.assertRegex(text, r"another data bar: catalog/micrographs.csv has 200 rows without it, and the picture shows \d+ rows and the measured values are of \d+ rows")
        code, text = self.steps(databar={"method": "auto"})
        self.assertEqual((code, "another data bar" in text), (0, False), text)

    def test_the_text_file_was_corrected_after_the_conversion(self):
        made = synth.write_hitachi(self.src, "im", overrides={"SampleName": "wrong"})
        self.assertEqual(self.steps()[0], 0)
        synth.write_sidecar(made["sidecar"], synth.sidecar_text("im.tif", {"SampleName": "right"}))
        code, text = self.steps("catalog,render,analyse,report")
        self.assertEqual(code, 1, text)
        for step in ("render", "analyse"):
            self.assertIn(f"{step}: WARNING: the text file of 1 micrograph(s) was changed after the conversion", text)
        self.assertIn("the OME-TIFF holds the former metadata, and this report the present ones", (self.work / "report" / "summary.md").read_text(encoding="utf-8"))
        code, text = self.steps()
        self.assertEqual((code, "after the conversion" in text), (0, False), text)
        table = self.work / "convert" / "conversion.csv"                # a table of an earlier version: nothing is known, nothing is said
        rows = read_csv(table)
        columns = [c for c in rows[0] if c != "sidecar_sha256"]
        _common.write_csv(table, [{c: r[c] for c in columns} for r in rows], columns)
        _common.note_version(table.parent)                               # the version itself is not looked at here
        synth.write_sidecar(made["sidecar"], synth.sidecar_text("im.tif", {"SampleName": "right again"}))
        self.assertEqual(self.steps("catalog,report")[0], 0)


if __name__ == "__main__":
    unittest.main()
