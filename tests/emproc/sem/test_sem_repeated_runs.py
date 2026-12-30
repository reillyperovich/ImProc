# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/sem/test_sem_repeated_runs.py -- steps run again with other settings, other pictures or tables of an earlier version.

Purpose
    Each test repeats a run that ended with exit code 0 and without a word, although its outputs were those of other settings or incomplete
    (known issues 490, 491; those of the other classes stand there).
How to run
    python -m unittest tests.emproc.sem.test_sem_repeated_runs        (synthetic files only)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

try:
    from . import _helpers as H
except ImportError:  # run as a script from this folder
    import _helpers as H  # type: ignore

from emproc.sem import synthetic as synth  # noqa: E402
from emproc.sem.tables import read_csv  # noqa: E402


class Case(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="semproc_test_"))      # rule: nothing is deleted
        self.src, self.work = self.base / "source", self.base / "work"

    def steps(self, steps="all", src=None, **sections):
        """(exit code, everything printed) of one run of the command line."""
        code, out, err = H.run_cli(["--config", str(synth.write_config(self.base / "c.yaml", [src or self.src], self.work, **sections)), "--steps", steps])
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


if __name__ == "__main__":
    unittest.main()
