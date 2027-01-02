# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/sem/test_sem_repeated_runs.py -- steps run again with other settings, other pictures or tables of an earlier version.

Purpose
    Each test repeats a run that ended with exit code 0 and without a word, although its outputs were those of other settings or incomplete
    (known issues 490 to 496; which one stands at each class).
How to run
    python -m unittest tests.emproc.sem.test_sem_repeated_runs        (synthetic files only)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest import mock
from pathlib import Path

try:
    from . import _helpers as H
except ImportError:  # run as a script from this folder
    import _helpers as H  # type: ignore

import numpy as np  # noqa: E402

from emproc.outputs import begin, unfinished  # noqa: E402
from emproc.sem import synthetic as synth  # noqa: E402
from emproc.sem.tables import read_csv  # noqa: E402


class Case(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="semproc_test_"))      # rule: nothing is deleted
        self.src, self.work = self.base / "source", self.base / "work"

    def steps(self, steps="all", src=None, more=(), **sections):
        """(exit code, everything printed) of one run of the command line."""
        code, out, err = H.run_cli(["--config", str(synth.write_config(self.base / "c.yaml", [src or self.src, *more], self.work, **sections)), "--steps", steps])
        return code, out + err

    def text(self, name):
        return (self.work / name).read_text(encoding="utf-8")


class CatalogueOfOtherSettings(Case):
    """Known issues 490 and 491: a later step took the catalogue as it was."""

    def refused(self, *words, **sections):
        """Every later step refuses the catalogue, says why, and leaves the outputs as they are."""
        before = H.all_bytes(self.work)
        for step in ("convert", "render", "analyse", "report"):
            code, text = self.steps(step, **sections)
            self.assertEqual(code, 1, text)
            for word in (*words, "run all steps again (--steps all)"):
                self.assertIn(word, text)
        after = H.all_bytes(self.work)
        self.assertEqual({k: v for k, v in after.items() if k in before}, before)

    def test_a_changed_setting_is_not_passed_over(self):
        # the header says 5 nm and the field width 10 nm: refused, and then the setting that the message asks for is given
        synth.write_zeiss(self.src / "a.tif", tag=synth.czsem_bytes({"AP_IMAGE_PIXEL_SIZE": "5 nm", "AP_PIXEL_SIZE": "5 nm"}))
        self.assertEqual(self.steps()[0], 1)
        self.refused('catalog.on_calibration_mismatch was "refuse", is "pixel_size"', catalog={"on_calibration_mismatch": "pixel_size"})
        code, text = self.steps(catalog={"on_calibration_mismatch": "pixel_size"})
        self.assertEqual(code, 0, text)
        self.assertEqual(read_csv(self.work / "render" / "scale_bars.csv")[0]["pixel_size_nm"], "5")
        self.assertEqual(json.loads(self.text("report/run_info.json"))["on_calibration_mismatch"], "pixel_size")

    def test_pictures_of_another_source_folder_are_not_shown(self):
        synth.write_zeiss(self.src / "a.tif")
        synth.write_zeiss(self.base / "other" / "b.tif", frame=synth.content(seed=3))
        self.assertEqual(self.steps()[0], 0)
        self.refused("sources was", src=self.base / "other")

    def test_a_refused_step_does_not_mark_the_outputs_as_unfinished(self):
        """Known issue 505: the refusal changes nothing, and a delivery of the former run is as good as before."""
        synth.write_zeiss(self.src / "a.tif")
        self.assertEqual(self.steps()[0], 0)
        self.assertEqual(self.steps("render,analyse", exclude_globs=["old/*"])[0], 1)
        self.assertEqual([str(p) for p in self.work.rglob("*") if p.parent.name == "_unfinished" or p.name == "render.txt"], [])
        code, text = self.steps("report")
        self.assertEqual((code, "did not finish" in text + self.text("report/summary.md")), (0, False), text)
        begin(self.work / "render", "render")                             # a mark that was there before stays
        self.assertEqual(self.steps("render", exclude_globs=["old/*"])[0], 1)
        self.assertTrue(unfinished(self.work / "render", "render"))

    def test_the_same_settings_written_in_another_way_are_the_same(self):
        synth.write_zeiss(self.src / "a.tif")
        self.assertEqual(self.steps(exclude_globs=["old/*", "tmp/*"])[0], 0)
        code, text = self.steps("render,report", exclude_globs=["tmp/*", "old/*", "tmp/*"])
        self.assertEqual(code, 0, text)
        link = self.base / "link"
        try:
            link.symlink_to(self.src, target_is_directory=True)
        except OSError:
            self.skipTest("this system makes no links")
        code, text = self.steps("render,report", src=link, exclude_globs=["old/*", "tmp/*"])
        self.assertEqual(code, 0, text)
        self.assertEqual(self.steps(src=link)[0], 0)
        synth.write_zeiss(self.base / "day 2" / "a.tif", frame=synth.content(seed=5))
        link.unlink()
        link.symlink_to(self.base / "day 2", target_is_directory=True)     # the same path, and another folder
        for src in (link, self.base / "day 2"):
            code, text = self.steps("report", src=src)
            self.assertEqual((code, "sources was" in text), (1, True), text)

    def test_settings_of_the_later_steps_can_change(self):
        synth.write_zeiss(self.src / "a.tif")
        self.assertEqual(self.steps()[0], 0)
        code, text = self.steps("render,analyse,report", render={"max_px": 200})
        self.assertEqual(code, 0, text)

    def test_a_catalogue_of_1_4_is_made_again(self):
        synth.write_zeiss(self.src / "a.tif")
        self.assertEqual(self.steps()[0], 0)
        (self.work / "catalog" / "settings.csv").rename(self.base / "settings.csv")        # 1.4.2 and earlier wrote none
        self.refused("written by a version before 1.5, which checked the pixel sizes less closely")
        self.assertEqual(self.steps()[0], 0)
        # 1.4.2 used after 1.5 in one folder leaves settings.csv and made_by.csv and writes other tables (known issue 619)
        table = self.work / "catalog" / "micrographs.csv"
        table.write_bytes(table.read_bytes().replace(b",ok,", b",okay,"))
        self.refused("written by a version before 1.5, which checked the pixel sizes less closely")
        self.assertEqual(self.steps()[0], 0)
        table = self.work / "analyse" / "image_quality.csv"
        table.write_bytes(table.read_bytes().replace(b",ok,", b",okay,"))
        code, text = self.steps("report")
        self.assertEqual(code, 1, text)
        self.assertIn("analyse: the version that made the files of the step analyse is not known: its table was changed after it was written", text)

    def test_an_empty_source_folder_moves_nothing(self):
        """Known issue 677: the mount point of a disk that is not connected is an empty folder, and the outputs of that disk went to _superseded/ with exit code 0."""
        disk = self.base / "disk"
        disk.mkdir()
        synth.write_zeiss(self.src / "a.tif")
        synth.write_hitachi(disk, "b")
        sources = {"more": [disk]}
        outputs = lambda: sorted(p.relative_to(self.work).as_posix() for d in ("convert/tif", "render/png", "analyse/analysis") for p in (self.work / d).iterdir() if p.is_file())
        code, text = self.steps(**sources)
        before = outputs()
        self.assertEqual((code, len(before) >= 8), (0, True), (text, before))
        scandir = os.scandir
        def closed(path="."):                                                # a share that does not answer, or a folder without permission
            if os.path.normcase(os.fspath(path)) == os.path.normcase(str(disk)):
                raise PermissionError(13, "Permission denied", str(disk))
            return scandir(path)
        with mock.patch("os.scandir", closed):
            code, text = self.steps(**sources)
        self.assertEqual((code, outputs()), (1, before), text)
        for p in list(disk.iterdir()):
            p.rename(self.base / p.name)
        code, text = self.steps(**sources)
        self.assertEqual((code, outputs()), (1, before), text)
        self.assertIn(f"catalog: ERROR: {disk}: this source folder holds no file", text)
        self.assertIn("convert: WARNING: 1 OME-TIFFs in convert/tif are of an earlier run", text)
        (disk / "other.txt").write_text("the file was taken out", encoding="utf-8")        # a disk that is there
        code, text = self.steps(**sources)
        self.assertEqual((code, len(outputs()) < len(before)), (0, True), text)

    def test_a_table_saved_by_a_spreadsheet_program_is_read(self):
        """"CSV UTF-8" puts a mark in front of the first column name: KeyError 'id' up to 1.4.2 (known issue 682)."""
        synth.write_zeiss(self.src / "a.tif")
        self.assertEqual(self.steps()[0], 0)
        table = self.work / "convert" / "conversion.csv"
        table.write_bytes(b"\xef\xbb\xbf" + table.read_bytes())
        code, text = self.steps("render,report")
        self.assertEqual(code, 0, text)

    def test_a_pattern_that_leaves_nothing_out_is_named(self):
        """Known issue 663."""
        (self.src / "old").mkdir(parents=True)
        for name in ("a.tif", "old/b.tif"):
            synth.write_zeiss(self.src / name)
        for pattern, named in (("old/*", False), ("Old/*", True), ("old\\*", True)):
            with self.subTest(pattern):
                code, text = self.steps("catalog", exclude_globs=[pattern])
                self.assertEqual((code, "fit no file, so they leave nothing out" in text), (0, named), text)


class WhatTheMethodsTextCounts(Case):
    """Known issues 492 and 493."""

    def methods(self):
        return self.text("report/METHODS_sem.md")

    def test_copies_in_a_folder_with_other_pictures(self):
        far = {"AP_ACTUALKV": "20.00 kV"}
        synth.write_zeiss(self.src / "1_overview" / "o.tif", frame=synth.content(seed=1), tag=synth.czsem_bytes(far))
        synth.write_zeiss(self.src / "2_sample" / "a.tif", frame=synth.content(seed=2))
        (self.src / "2_sample" / "o.tif").write_bytes((self.src / "1_overview" / "o.tif").read_bytes())
        (self.src / "2_sample" / "a2.tif").write_bytes((self.src / "2_sample" / "a.tif").read_bytes())
        code, text = self.steps()
        self.assertEqual(code, 0, text)
        first, second = self.methods().split("## Source")[1:]
        self.assertNotIn("Not described here", first)
        self.assertIn("Not described here: 2 more micrograph files of this folder, each a byte-identical copy of a file of this folder (1) or described with source 0, folder "
                      "`1_overview` (1). The numbers and ranges above do not include them.", second)

    def test_two_files_of_one_exposure(self):
        synth.write_hitachi(self.src, "a", raw_twin=True, overlay=30)
        synth.write_hitachi(self.src, "b", raw_twin=True, overlay=30, seed=3)
        synth.write_zeiss(self.src / "z.tif")
        synth.write_zeiss(self.src / "z2.tif", tag=synth.czsem_bytes({"AP_TIME": "12:00:01"}))          # equal pixels, another header
        synth.write_zeiss(self.src / "y.tif", frame=synth.content(seed=9))
        self.assertEqual(self.steps()[0], 0)
        self.assertIn("7 micrographs were recorded (files; they hold 4 different pictures, because", self.methods())
        for name in ("a.tif", "a.txt", "b.tif", "b.txt", "z2.tif"):
            (self.src / name).rename(self.base / name)
        self.assertEqual(self.steps()[0], 0)
        self.assertRegex(self.methods(), r"\d micrographs were recorded on ")

    def test_beam_deceleration_without_a_landing_energy(self):
        for i, (name, on) in enumerate((("on.tif", "On"), ("off.tif", "Off"))):
            synth.write_zeiss(self.src / name, frame=synth.content(seed=i), tag=synth.czsem_bytes({"DP_STAGE_BIAS_HIGH": on}, drop=("AP_LANDING_ENERGY",)))
        code, text = self.steps()
        self.assertEqual(code, 0, text)
        self.assertIn("beam deceleration on for 1 micrograph (landing energy not known)", self.methods())
        self.assertIn("WARNING: 1 image(s) taken with beam deceleration, without a landing energy in the header (reasons in catalog/errors.csv): on.tif", text)

    def test_tilted_pictures_without_a_pixel_size_are_counted(self):
        nothing = dict.fromkeys(("AP_IMAGE_PIXEL_SIZE", "AP_PIXEL_SIZE"), "")
        for i, changed in enumerate(({}, nothing, nothing)):
            synth.write_zeiss(self.src / f"{i}.tif", frame=synth.content(seed=i), tag=synth.czsem_bytes({"AP_STAGE_AT_T": "54.0 \u00b0", **changed}))
        self.steps()
        self.assertIn("The stage was tilted by 54 degrees for 3 micrographs", self.methods())

    def test_a_hitachi_picture_without_tilt_compensation(self):
        for name, stored, unless in (("a", "0", False), ("b", "", True)):
            with self.subTest(name):
                src = self.base / name
                made = synth.write_hitachi(src, name, overrides={"StagePositionT": "45"})
                synth.write_sidecar(made["sidecar"], synth.sidecar_text(f"{name}.tif", {"StagePositionT": "45"}) + (f"TiltCompensation={stored}\r\n" if stored else ""))
                self.assertEqual(self.steps(src=src)[0], 0)
                self.assertIn("The files state a stage tilt of 45 without a unit", self.methods())
                self.assertEqual("unless the microscope corrected the tilt" in self.methods(), unless)

    def test_the_words_high_and_low_for_the_vacuum(self):
        synth.write_hitachi(self.src, "low", vacuum="Low")
        synth.write_hitachi(self.src, "high", vacuum="High", seed=2)
        self.assertEqual(self.steps()[0], 0)
        rows = {Path(r["relpath"]).stem: (r["vacuum_mode"], r["chamber_pressure_pa"]) for r in read_csv(self.work / "catalog" / "micrographs.csv")}
        self.assertEqual(rows, {"low": ("low vacuum", ""), "high": ("high vacuum", "")})
        self.assertIn("vacuum high vacuum, low vacuum;", self.methods())

    def test_the_vacuum_of_a_tabletop_microscope(self):
        """Known issue 508: these models have no high vacuum, and "1" is no pressure of theirs."""
        for i, (word, model, expected) in enumerate((("High", "TM3000", ("setting High (pressure not recorded)", "")), ("1", "TM4000", ("setting 1 (pressure not recorded)", "")),
                                                     ("30", "TM4000", ("variable pressure", "30")), ("High", "S-3600N", ("high vacuum", "")), ("1", "S-3400", ("variable pressure", "1")),
                                                     ("", "TM3000", ("", "")), ("0", "TM3000", ("setting 0 (pressure not recorded)", "")), ("", "S-3400", ("high vacuum", "")))):
            with self.subTest(word=word, model=model):
                src = self.base / str(i)
                synth.write_hitachi(src, "a", vacuum=word, overrides={"InstructName": model})
                self.steps(src=src)                             # the made-up size does not fit the photo width of these models: another matter
                row, = read_csv(self.work / "catalog" / "micrographs.csv")
                self.assertEqual((row["vacuum_mode"], row["chamber_pressure_pa"]), expected)
                self.assertEqual("chamber pressure of" in self.methods(), bool(expected[1]))

    def test_a_tilt_correction_without_a_pixel_size(self):
        """Known issue 508: the text said that lengths along the surface are longer than they measure, which the correction had put right."""
        nothing = dict.fromkeys(("AP_IMAGE_PIXEL_SIZE", "AP_PIXEL_SIZE"), "")
        synth.write_zeiss(self.src / "a.tif", tag=synth.czsem_bytes({"AP_STAGE_AT_T": "54.0 \u00b0", "DP_TILT_CORRECTION": "On", "AP_TILT_ANGLE": "54.0 \u00b0", **nothing}))
        self.steps()
        self.assertNotIn("as long as they measure", self.methods())
        self.assertIn("1 micrograph without a pixel size was taken with the tilt correction of the microscope", self.methods())

    def test_a_copy_of_a_picture_that_could_not_be_read(self):
        """Known issue 508: the text of folder b sent the reader to a paragraph of folder a that did not exist."""
        synth.write_zeiss(self.src / "a" / "x.tif")
        data = bytearray((self.src / "a" / "x.tif").read_bytes())
        del data[len(data) // 2:]
        for folder in ("a", "b"):
            (self.src / folder).mkdir(exist_ok=True)
            (self.src / folder / "x.tif").write_bytes(data)
        synth.write_zeiss(self.src / "b" / "good.tif", frame=synth.content(seed=2))
        code, text = self.steps()
        self.assertEqual(code, 1, text)
        self.assertNotIn("described with", self.methods())
        self.assertEqual(self.methods().count("Not described: 1 file of this folder that could not be read"), 2, self.methods())
        (self.src / "c").mkdir()
        (self.src / "c" / "zero.tif").write_bytes(b"")                           # no micrograph at all in this folder
        self.steps()
        self.assertEqual(self.methods().count("Not described: 1 file of this folder that could not be read"), 3, self.methods())

    def test_a_rounded_cycle_time_gives_an_upper_limit(self):
        from emproc.sem.fields import scan_facts
        keys = {"dp_noise_reduction": "Pixel Avg.", "ap_frame_time": "1.9 Mins"}
        self.assertAlmostEqual(scan_facts(keys, None, None, (1000, 1000))[1], 1.95 * 60)
        self.assertAlmostEqual(scan_facts({**keys, "ap_line_time": "115 ms"}, None, None, (1000, 1000))[1], 115.0)      # the line time is exact enough


class LeftOutOrLeftOver(Case):
    """Known issues 494 (convert failed), 495 (tables of an earlier run) and 496 (pictures that are taken for one another)."""

    def three(self):
        for i in range(3):
            synth.write_zeiss(self.src / f"p{i}.tif", frame=synth.content(seed=i))

    def test_a_step_after_a_failed_conversion_names_the_picture(self):
        self.three()
        self.assertEqual(self.steps("catalog")[0], 0)
        synth.write_zeiss(self.src / "p2.tif", frame=synth.content(seed=7))                # changed after catalog: convert refuses it
        self.assertEqual(self.steps("convert")[0], 1)
        for step, done in (("render", "rendered"), ("analyse", "analysed")):
            code, text = self.steps(step)
            self.assertEqual(code, 1, text)
            self.assertIn(f"{step}: 2 of 3 {done}", text)
            self.assertIn("convert failed for 1 micrograph(s), so this step left them out (reasons in convert/errors.csv): p2.tif", text)
        code, text = self.steps()
        self.assertEqual((code, "3 of 3 rendered" in text), (0, True), text)

    def test_measured_values_of_a_removed_picture(self):
        self.three()
        self.assertEqual(self.steps()[0], 0)
        (self.src / "p1.tif").rename(self.base / "p1.tif")
        code, text = self.steps("catalog,convert,render,report")
        self.assertEqual(code, 1, text)
        self.assertIn("analyse/image_quality.csv has a row of an earlier run for a picture that is not in catalog/micrographs.csv", self.text("report/summary.md"))
        self.assertEqual(self.steps("analyse,report")[0], 0)

    def test_names_exchanged_after_the_conversion(self):
        """Known issue 504: conversion.csv kept the former names, so that each of the two samples stood at the other's identifier."""
        for i, name in enumerate(("WT", "KO", "third"), start=1):
            synth.write_zeiss(self.src / f"{name}.tif", frame=synth.content(seed=i))
        self.assertEqual(self.steps()[0], 0)
        (self.src / "WT.tif").rename(self.src / "x")
        (self.src / "KO.tif").rename(self.src / "WT.tif")
        (self.src / "x").rename(self.src / "KO.tif")
        for steps in ("catalog,report", "catalog,render,analyse,report", "report"):
            with self.subTest(steps=steps):
                code, text = self.steps(steps)
                self.assertEqual(code, 1, text)
                self.assertEqual("catalog: WARNING: convert/conversion.csv lists 2 micrograph(s) under a former file name" in text, "catalog" in steps, text)
                self.assertEqual(self.text("report/summary.md").count("two samples can be exchanged in that table"), 2)
        for step in ("convert", "render", "analyse", "report"):              # one by one, after catalog
            code, text = self.steps(step)
        self.assertEqual((code, "former" in text + self.text("report/summary.md")), (0, False), text)
        names = {r["id"]: r["file"] for r in read_csv(self.work / "catalog" / "micrographs.csv")}
        self.assertEqual({r["id"]: r["source_file"] for r in read_csv(self.work / "convert" / "conversion.csv")}, names)

    def test_a_new_name_is_a_warning_and_a_further_copy_is_none(self):
        synth.write_zeiss(self.src / "b" / "a.tif")
        self.assertEqual(self.steps()[0], 0)
        (self.src / "a").mkdir()
        (self.src / "a" / "best.tif").write_bytes((self.src / "b" / "a.tif").read_bytes())      # sorts first, and the former name still holds the picture
        code, text = self.steps("catalog,report")
        self.assertEqual((code, "former" in text + self.text("report/summary.md")), (0, False), text)
        (self.src / "b" / "a.tif").rename(self.src / "b" / "leaf 3.tif")
        code, text = self.steps("catalog,report")
        self.assertEqual(code, 0, text)
        self.assertIn("under its former name", self.text("report/summary.md"))

    def test_the_data_bar_that_the_ome_tiff_names(self):
        synth.write_zeiss(self.src / "a.tif", frame=synth.add_smartsem_zone(synth.content(seed=4), 200, 40))
        self.assertEqual(self.steps(databar={"method": "none"})[0], 0)
        code, text = self.steps("catalog,render,analyse,report")
        self.assertEqual(code, 1, text)
        self.assertIn("the OME-TIFF does not name the region of a data bar", text)
        self.assertEqual(self.steps()[0], 0)

    def test_a_picture_of_the_same_name_in_another_format(self):
        from PIL import Image
        noise = np.random.default_rng(1).integers(0, 255, (60, 80), np.uint8)
        frame = np.asarray(Image.fromarray(noise).resize((320, 240), Image.BICUBIC))
        synth.write_hitachi(self.src, "a", frame=frame)
        Image.fromarray(frame).save(self.src / "a.jpg", quality=60)                        # a copy: named, without a warning
        code, text = self.steps()
        self.assertEqual((code, "grey values are not" in text or "left out (" in text), (0, False), text)
        for other in (frame[::-1], frame[:200]):
            Image.fromarray(other).save(self.src / "a.jpg", quality=90)
            code, text = self.steps()
            self.assertEqual(code, 0, text)
            self.assertIn("a.jpg", text)
            self.assertIn("left out (no OME-TIFF, no picture): it", self.text("report/summary.md"))

    def test_a_picture_taken_for_a_copy_is_named(self):
        """Known issue 508: two recordings of one place are as alike as a picture and its JPEG, so the choice is shown."""
        from PIL import Image
        frame = synth.content(seed=1)
        synth.write_hitachi(self.src, "a", frame=frame)
        Image.fromarray(frame).save(self.src / "a.jpg", quality=90)
        code, text = self.steps()
        self.assertEqual(code, 0, text)
        self.assertRegex(text, r"catalog: 1 picture\(s\) left out as copies in another format .*: a\.jpg")

    def test_a_pair_whose_annotated_file_was_also_copied_to_an_earlier_folder(self):
        """Known issue 508: only the folder of the first copy was looked at, and the pair was lost."""
        synth.write_hitachi(self.src / "session", "leaf", raw_twin=True, band=40)
        (self.src / "best").mkdir()
        for name in ("leaf.tif", "leaf.txt"):
            (self.src / "best" / name).write_bytes((self.src / "session" / name).read_bytes())
        self.assertEqual(self.steps()[0], 0)
        pair, = read_csv(self.work / "catalog" / "twins.csv")
        self.assertEqual((pair["status"], Path(pair["annotated_file"]).parent.name, Path(pair["raw_file"]).name), ("paired", "session", "leaf_raw.tif"))
        for name in ("leaf_raw.tif", "leaf_raw.txt"):                           # the whole pair copied: still one pair
            (self.src / "best" / name).write_bytes((self.src / "session" / name).read_bytes())
        self.assertEqual(self.steps()[0], 0)
        self.assertEqual(len(read_csv(self.work / "catalog" / "twins.csv")), 1)

    def test_a_file_under_both_names_is_no_pair(self):
        made = synth.write_hitachi(self.src, "leaf", band=40)
        for end in (".tif", ".txt"):
            (self.src / f"leaf_raw{end}").write_bytes(made["image" if end == ".tif" else "sidecar"].read_bytes())
        self.steps()
        self.assertEqual(read_csv(self.work / "catalog" / "twins.csv"), [])

    def test_a_twin_with_another_outcome_counts(self):
        """Known issue 508: the verdict of the tool depended on which of the two files has the smaller identifier."""
        from emproc.sem.tools import calibration_agreement as tool
        def row(rid, twin, field):
            return {"id": rid, "sha256": rid, "twin_of": twin, "status": "ok", "field": field}
        for ids in (("a", "b"), ("b", "a")):
            rows = [row(ids[0], ids[1], "mismatch"), row(ids[1], ids[0], "ok")]
            with mock.patch.object(tool, "measure_row", lambda r, _t, _w: {"outcome": r["field"]}):
                self.assertEqual([r["in_summary"] for r in tool.measure([("c", rows)], 0.005)], [True, True])
                rows[0]["field"] = "ok"
                self.assertEqual(sum(r["in_summary"] for r in tool.measure([("c", rows)], 0.005)), 1)

    def test_equal_pixels_under_two_samples(self):
        for sample in ("wild type", "mutant"):
            synth.write_zeiss(self.src / sample / "a.tif", tag=synth.czsem_bytes({"SV_SAMPLE_ID": sample}))
        code, text = self.steps()
        self.assertEqual(code, 0, text)
        self.assertIn("2 files hold equal pixels under different samples in their metadata (mutant, wild type)", self.text("report/summary.md"))
        self.assertIn("2 image(s) whose pixels another file holds under another sample name", text)


class FifthReading(Case):
    """Known issue 542."""

    def test_files_of_another_version_are_named(self):
        synth.write_zeiss(self.src / "a.tif")
        self.assertEqual(self.steps()[0], 0)
        self.assertNotIn("another version", self.text("report/METHODS_sem.md"))
        (self.work / "convert" / "made_by.csv").unlink()                           # as a version before 1.5 left it
        (self.work / "render" / "made_by.csv").write_text("tool,version\nemproc.sem,1.4.9\n", encoding="utf-8")
        code, text = self.steps("catalog,report")
        self.assertEqual(code, 1, text)
        self.assertIn("the files of the step convert were made by another version of emproc.sem (before 1.5)", text)
        self.assertIn("Made by another version of it: the files of convert (before 1.5), render (1.4.9).", self.text("report/METHODS_sem.md"))
        self.assertEqual(self.steps()[0], 0)
        self.assertNotIn("another version", self.text("report/METHODS_sem.md"))

    def test_pictures_that_were_left_out_are_counted_in_the_text(self):
        synth.write_hitachi(self.src / "A", "good")
        for folder, name in (("A", "renamed"), ("B", "only")):
            made = synth.write_hitachi(self.src / folder, name, seed=4)
            made["image"].rename(made["image"].with_name(f"{name}_2.tif"))
            made["image"].with_name(f"{name}_2.txt").write_bytes(made["sidecar"].read_bytes())
        self.steps()
        out = [f["note"] for f in read_csv(self.work / "catalog" / "files.csv") if f["note"].startswith("left out")]
        self.assertEqual(len(out), 2, out)
        self.assertEqual(self.text("report/METHODS_sem.md").count("Not described: 1 file of this folder that could not be read as micrographs or were left out"), 2)

    def test_only_pictures_that_are_missing_are_counted(self):
        """Known issue 544: PNG exports and the companion files of macOS counted, and pictures whose text file was lost did not."""
        from PIL import Image
        for i in range(4):
            made = synth.write_hitachi(self.src, f"c{i}", seed=i)
            if i > 1:
                made["sidecar"].unlink()                                            # lost
                continue
            with Image.open(made["image"]) as im:
                im.save(made["image"].with_suffix(".png"))
            made["image"].with_name("._" + made["image"].name).write_bytes(b"\0\5\x16\7\0\2\0\0" + b"\0" * 4088)
        self.assertEqual(self.steps()[0], 0)
        text = self.text("report/METHODS_sem.md")
        self.assertIn("2 micrographs were recorded", text)
        self.assertNotIn("Not described:", text)
        self.assertIn("2 further picture files of this folder have no metadata of a microscope and no text file, so they are not described", text)

    def test_a_table_that_was_saved_again_is_of_no_known_version(self):
        """Known issue 682: the methods text said that another version had made it; and one with ; ended with KeyError('id')."""
        synth.write_zeiss(self.src / "a.tif")
        self.assertEqual(self.steps()[0], 0)
        table = self.work / "convert" / "conversion.csv"
        made = table.read_text(encoding="utf-8")
        table.write_text(made.replace("true", "TRUE"), encoding="utf-8")
        self.steps("report")
        self.assertNotIn("another version", self.text("report/METHODS_sem.md"))
        self.assertIn("It is not known which version made the files of convert.", self.text("report/METHODS_sem.md"))
        table.write_text(made.replace(",", ";"), encoding="utf-8-sig")
        code, text = self.steps("report")
        self.assertEqual((code, "has ; between its columns" in text), (1, True), text)

    def test_the_version_of_the_catalogue_is_compared_and_named(self):
        synth.write_zeiss(self.src / "a.tif")
        self.assertEqual(self.steps()[0], 0)
        for step in ("catalog", "convert", "render", "analyse"):                      # all of one other version: nothing is mixed
            (self.work / step / "made_by.csv").write_text("tool,version\nemproc.sem,1.5.7\n", encoding="utf-8")
        code, text = self.steps("report")
        self.assertEqual((code, "another version" in text), (0, False), text)
        self.assertIn("with SEmProc (emproc.sem 1.5.7, ", self.text("report/METHODS_sem.md"))
        code, text = self.steps("convert,render,analyse,report")                       # the catalogue stays that of 1.5.7
        self.assertEqual((code, "the catalogue by 1.5.7" in text), (1, True), text)

    def test_a_size_that_contradicts_the_field_width_and_the_drawn_scale(self):
        frame, _r, _c = synth.add_hitachi_legend(synth.content(960, 1280), places=(0.62, 0.03125))       # 400 pixels are 5 um at 12.5 nm
        big = np.repeat(np.repeat(frame, 3, 0), 3, 1)[::2, ::2]                                          # enlarged 1.5 times
        synth.write_hitachi(self.src, "a", frame=big, overrides={"DataSize": "1280x960", "PixelSize": "12.5", "FOV": "16.00 um", "Magnification": "7937"})
        for policy, exit_code in (("refuse", 1), ("pixel_size", 0)):
            code, text = self.steps(catalog={"on_calibration_mismatch": policy})
            self.assertEqual(code, exit_code, text)
            self.assertRegex(self.text("report/summary.md"), r"pixel size and field width disagree .*\| 1 \|")
        self.assertIn("contradicted the pixel size", self.text("report/METHODS_sem.md"))
        self.assertRegex(self.text("report/summary.md"), r"header pixel size accepted by configuration \| 1 \|")

    def test_a_copy_with_mixed_up_text_files_does_not_take_the_right_one_with_it(self):
        for seed, name in ((0, "cell_1"), (5, "cell_2")):
            synth.write_hitachi(self.src / "original", name, seed=seed)
        (self.src / "figures").mkdir()                                              # sorts before `original`
        for a, b in (("cell_1", "cell_2"), ("cell_2", "cell_1")):
            (self.src / "figures" / f"{a}.tif").write_bytes((self.src / "original" / f"{a}.tif").read_bytes())
            (self.src / "figures" / f"{a}.txt").write_bytes((self.src / "original" / f"{b}.txt").read_bytes())
        code, text = self.steps()
        self.assertEqual(code, 0, text)
        self.assertEqual([(r["folder"], r["status"]) for r in read_csv(self.work / "catalog" / "micrographs.csv")], [("original", "ok")] * 2)
        said = [r for r in read_csv(self.work / "catalog" / "errors.csv") if "which is read in its place" in r["message"]]
        self.assertEqual((len(said), {r["severity"] for r in said}), (2, {"warning"}))

    def test_the_order_of_the_encodings_changes_nothing(self):
        synth.write_hitachi(self.src, "a")
        self.assertEqual(self.steps(catalog={"sidecar_encodings": ["utf-16", "utf-8", "cp1252"]})[0], 0)
        self.assertEqual(self.steps("report", catalog={"sidecar_encodings": ["utf-8", "utf-16", "cp1252"]})[0], 0)
        self.assertEqual(self.steps("report", catalog={"sidecar_encodings": ["utf-8", "utf-16"]})[0], 1)

    def test_a_region_of_a_bar_that_the_catalogue_no_longer_has(self):
        synth.write_hitachi(self.src, "a", band=40)
        self.assertEqual(self.steps()[0], 0)
        self.assertEqual(read_csv(self.work / "catalog" / "micrographs.csv")[0]["databar_present"], "true")
        code, text = self.steps("catalog,render,analyse,report", databar={"method": "none"})
        self.assertEqual((code, "names the region of a data bar" in text), (1, True), text)


if __name__ == "__main__":
    unittest.main()
