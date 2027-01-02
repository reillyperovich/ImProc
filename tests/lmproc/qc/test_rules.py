# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/qc/test_rules.py -- decision rules, duplicate resolution, thumbnail down-sampling, bootstrap ratio and page
layout check of lmproc.qc (synthetic data only).

Covered (ported from the tests of the earlier implementation, with neutral item ids and labels)
    * every module of lmproc.qc compiles;
    * consolidate: intensity_evidence, role, evidence summary, excitation-line classes;
    * dup-apply: copies marked, labels taken from the kept copy, control lists shortened, repeatable;
      a duplicate reference removed from control lists; dup-hash finds identical pixel arrays;
    * avg-thumbnails: one integer factor for both axes (aspect ratio kept);
    * avg-build helpers: text helpers, bootstrap ratio of medians, calibrated scale bar, layout check on fixed A4 pages,
      reproducible group seed.
How to run (repository root)
    python -m unittest discover -s tests/lmproc -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import os
import py_compile
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lmproc.qc import consolidate, duplicates, averages_thumbnails  # noqa: E402

try:
    import tifffile  # noqa: F401
    HAVE_TIFF = True
except ImportError:                                  # pragma: no cover
    HAVE_TIFF = False


def quiet(func, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return func(*a, **k)


class TestModulesCompile(unittest.TestCase):
    def test_every_module_compiles(self):
        names = sorted((ROOT / "lmproc" / "qc").glob("*.py"))
        self.assertGreaterEqual(len(names), 15)
        for f in names:
            py_compile.compile(str(f), doraise=True)


class TestConsolidateRules(unittest.TestCase):
    m = consolidate

    def test_intensity_evidence(self):
        ie = self.m.intensity_evidence
        self.assertEqual(ie(NS(intensity_flag="above control", absolute_criteria_met=True)), "above control")
        self.assertEqual(ie(NS(intensity_flag="candidate", absolute_criteria_met=False)), "candidate")
        self.assertEqual(ie(NS(intensity_flag="not assessable", absolute_criteria_met=np.nan)), "not assessable")
        # flag not raised because the channel-ratio criterion failed, although mean and pixel fraction are above
        self.assertEqual(ie(NS(intensity_flag="not above control", absolute_criteria_met="True")), "absolute criteria met, ratio criterion not met")
        self.assertEqual(ie(NS(intensity_flag="not above control", absolute_criteria_met=False)), "none")

    def test_role(self):
        role = self.m.role
        self.assertEqual(role(NS(reference_class="positive control (never used as background)", channel_map_status="resolved")), "positive control")
        self.assertEqual(role(NS(reference_class="negative control", channel_map_status="resolved")), "reference")
        self.assertEqual(role(NS(reference_class=np.nan, channel_map_status="resolved: one channel")), "treated")
        self.assertTrue(role(NS(reference_class=np.nan, channel_map_status="unresolved")).startswith("not evaluable"))

    def test_evidence_summary(self):
        s = self.m.summary
        row = lambda role, ie, v: NS(item_role=role, intensity_evidence=ie, visual_score=v)
        self.assertEqual(s(row("reference", "none", "S")), "reference image")                       # references are never classed
        self.assertEqual(s(row("treated", "above control", "S")), "intensity and visual evidence")
        self.assertEqual(s(row("treated", "absolute criteria met, ratio criterion not met", "S")), "intensity and visual evidence")
        self.assertEqual(s(row("treated", "none", "S")), "visual evidence only")
        self.assertEqual(s(row("treated", "candidate", "S?")), "intensity flag only (not supported by eye)")   # S? is not evidence
        self.assertEqual(s(row("treated", "absolute criteria met, ratio criterion not met", "A")), "no evidence of signal above autofluorescence")
        self.assertEqual(s(row("treated", "not assessable", "U")), "not assessable")
        self.assertEqual(s(row("treated", "not assessable", "A")), "no evidence of signal above autofluorescence")
        self.assertEqual(s(row("positive control", "none", "A")), "no evidence of signal above autofluorescence")

    def test_excitation_lines(self):
        self.assertEqual(self.m.nmset('[{"nm": 1045.0, "pct": 16.6}, {"nm": 920.0, "pct": 1.0}]'), (920, 1045))
        self.assertIsNone(self.m.nmset("not json"))
        ex = self.m.exclass
        self.assertEqual(ex(NS(control_items_used=np.nan, reference_excitation_match_fraction=np.nan)), "no reference used")
        self.assertEqual(ex(NS(control_items_used="IT-1", reference_excitation_match_fraction=np.nan)), "excitation not recorded")
        self.assertEqual(ex(NS(control_items_used="IT-1", reference_excitation_match_fraction=1.0)), "all references share the excitation lines")
        self.assertTrue(ex(NS(control_items_used="IT-1;IT-2", reference_excitation_match_fraction=0.0)).startswith("no reference shares"))
        self.assertEqual(ex(NS(control_items_used="IT-1;IT-2", reference_excitation_match_fraction=0.5)), "some references share the excitation lines")
        part = dict(control_items_used="IT-1;IT-2", references_without_excitation="IT-2")            # known issue 434: up to 1.4.2 "all", or "no reference"
        self.assertEqual(ex(NS(reference_excitation_match_fraction=1.0, **part)), "some references share the excitation lines; not recorded for IT-2")
        self.assertEqual(ex(NS(reference_excitation_match_fraction=0.0, **part)), "no reference with recorded lines shares the excitation lines; not recorded for IT-2")


class TestDuplicateResolution(unittest.TestCase):
    def test_apply_marks_copies_and_shortens_control_lists(self):
        qc = tempfile.mkdtemp()
        os.makedirs(os.path.join(qc, "duplicates"))
        ca = pd.DataFrame({
            "item_id": ["IT-1", "IT-2", "IT-3", "IT-4"], "parent_item": [np.nan] * 4, "unit_role": ["independent observation (raw acquisition)"] * 4,
            "treatment": ["negative control (no fusion)", "construct-A", "construct-A", "unlabelled"], "reference_class": ["negative control", np.nan, np.nan, "untreated tissue"],
            "treatment_source": ["catalogue"] * 4, "treatment_rule": ["r"] * 4, "expected_colour": [np.nan, "green", "green", np.nan], "channel_map_status": [np.nan, "resolved", "resolved", np.nan],
            "control_tier": [np.nan, "A  same date", "A  same date", np.nan], "n_control": [0, 2, 2, 0], "control_items": [np.nan, "IT-1;IT-4", "IT-1;IT-4", np.nan]})
        ca.to_csv(os.path.join(qc, "04_control_assignment.csv"), index=False)
        pd.DataFrame({"dup_set": [1, 1], "item_id": ["IT-1", "IT-2"], "keep_item": ["IT-1", "IT-1"],
                      "action": ["keep", "duplicate; relabelled negative control"], "basis": ["first", "same timestamp"]}).to_csv(os.path.join(qc, "duplicates", "duplicate_sets.csv"), index=False)
        quiet(duplicates.main_apply, ["--qc", qc])
        out = pd.read_csv(os.path.join(qc, "04_control_assignment.csv")).set_index("item_id")
        self.assertTrue(os.path.exists(os.path.join(qc, "04_control_assignment_v1_before_duplicate_resolution.csv")))
        self.assertEqual(out.loc["IT-2", "parent_item"], "IT-1")
        self.assertTrue(out.loc["IT-2", "unit_role"].startswith("duplicate acquisition of IT-1"))
        self.assertEqual(out.loc["IT-2", "treatment"], "negative control (no fusion)")           # relabelled from the kept copy
        self.assertEqual(out.loc["IT-2", "reference_class"], "negative control")
        self.assertEqual(out.loc["IT-3", "control_items"], "IT-1;IT-4")                           # the kept copy stays a reference
        self.assertEqual(int(out.loc["IT-3", "n_control"]), 2)
        with open(os.path.join(qc, "04_control_assignment.csv"), "rb") as fh:
            first = fh.read()
        quiet(duplicates.main_apply, ["--qc", qc])                                                # repeatable: starts from the backup
        with open(os.path.join(qc, "04_control_assignment.csv"), "rb") as fh:
            self.assertEqual(fh.read(), first)

    def test_apply_removes_a_duplicate_reference_from_control_lists(self):
        qc = tempfile.mkdtemp()
        os.makedirs(os.path.join(qc, "duplicates"))
        pd.DataFrame({"item_id": ["IT-1", "IT-2", "IT-3"], "parent_item": [np.nan] * 3, "unit_role": ["independent observation (raw acquisition)"] * 3,
                      "treatment": ["unlabelled", "unlabelled", "construct-B"], "reference_class": ["untreated tissue", "untreated tissue", np.nan], "treatment_source": ["x"] * 3,
                      "control_tier": [np.nan, np.nan, "C  other date"], "n_control": [0, 0, 2], "control_items": [np.nan, np.nan, "IT-1;IT-2"]}).to_csv(os.path.join(qc, "04_control_assignment.csv"), index=False)
        pd.DataFrame({"dup_set": [1, 1], "item_id": ["IT-1", "IT-2"], "keep_item": ["IT-1", "IT-1"], "action": ["keep", "duplicate"], "basis": ["a", "b"]}).to_csv(os.path.join(qc, "duplicates", "duplicate_sets.csv"), index=False)
        quiet(duplicates.main_apply, ["--qc", qc])
        out = pd.read_csv(os.path.join(qc, "04_control_assignment.csv")).set_index("item_id")
        self.assertEqual(out.loc["IT-3", "control_items"], "IT-1")
        self.assertEqual(int(out.loc["IT-3", "n_control"]), 1)

    @unittest.skipUnless(HAVE_TIFF, "tifffile not installed")
    def test_pixel_hash_finds_identical_images(self):
        import tifffile
        root = tempfile.mkdtemp(); qc = os.path.join(root, "qc"); os.makedirs(qc)
        rng = np.random.default_rng(1); a = rng.integers(0, 255, (2, 16, 16), dtype=np.uint8); c = rng.integers(0, 255, (2, 16, 16), dtype=np.uint8)
        for n, arr in (("a.ome.tif", a), ("b.ome.tif", a.copy()), ("c.ome.tif", c)):
            tifffile.imwrite(os.path.join(root, n), arr)
        pd.DataFrame({"item_id": ["IT-1", "IT-2", "IT-3", "IT-4"], "ome_tiff_relpath": ["a.ome.tif", "b.ome.tif", "c.ome.tif", "missing.ome.tif"]}).to_csv(os.path.join(qc, "01_sheet_catalogue_reconciliation.csv"), index=False)
        quiet(duplicates.main_hash, ["--qc", qc, "--root", root, "--threads", "2"])
        hh = pd.read_csv(os.path.join(qc, "duplicates", "pixel_hashes.csv")).set_index("item_id")
        self.assertEqual(hh.loc["IT-1", "pixel_sha1"], hh.loc["IT-2", "pixel_sha1"])
        self.assertNotEqual(hh.loc["IT-1", "pixel_sha1"], hh.loc["IT-3", "pixel_sha1"])
        self.assertEqual(hh.loc["IT-4", "status"], "missing")
        d = pd.read_csv(os.path.join(qc, "duplicates", "duplicate_sets_raw.csv"))
        self.assertEqual(sorted(d.item_id), ["IT-1", "IT-2"])
        self.assertFalse(bool(d.same_output_file.any()))


class TestThumbnails(unittest.TestCase):
    def test_area_mean_keeps_square_pixels(self):
        m = averages_thumbnails
        a = (np.arange(1024 * 1360) % 251).astype(np.float64).reshape(1024, 1360)
        s, f = m.area_mean(a, 256)
        self.assertEqual(f, 4)                              # ONE factor for both axes
        self.assertEqual(s.shape, (256, 340))               # aspect ratio preserved (not 256 x 272)
        self.assertAlmostEqual(float(s.mean()), float(a.mean()), places=3)
        s2, f2 = m.area_mean(np.ones((100, 100)), 256)      # smaller than the target: unchanged
        self.assertEqual((s2.shape, f2), ((100, 100), 1))


class TestGroupBuilderHelpers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from lmproc.qc import averages_build
        cls.m = averages_build
        cls.m.style()
        cls.m.SEED = 12345

    def test_text_helpers(self):
        self.assertEqual(self.m.cfg_txt("1045@16%+920@1%"), "1045 nm at 16 % + 920 nm at 1 %")
        self.assertEqual(self.m.fnum(25.6287), "25.6")
        self.assertEqual(self.m.fnum(2.0972), "2.1")
        self.assertEqual(self.m.slug("stain: dye X ester"), "stain-dye-X-ester")
        self.assertTrue(self.m.b("True") and self.m.b("1") and not self.m.b("nan"))

    def test_bootstrap_ratio(self):
        m = self.m
        m.RNG = np.random.default_rng(1)
        est, lo, hi, how = m.boot_ratio([20, 22, 24, 26], [10, 11, 12, 13])
        self.assertAlmostEqual(est, 23 / 11.5)
        self.assertTrue(lo < est < hi)
        self.assertTrue(how.startswith("bootstrap"))
        est, lo, hi, how = m.boot_ratio([20, 22], [10, 11, 12])                 # fewer than 3 in one set: estimate, no interval
        self.assertTrue(np.isfinite(est) and np.isnan(lo) and "n < 3" in how)
        est, lo, hi, how = m.boot_ratio([5, 6, 7, 8], [0.0, 0.0, 4.0, 5.0, 6.0])  # reference median reaches zero in resamples
        self.assertTrue(np.isfinite(est) and np.isnan(hi) and how.startswith("no interval"))
        self.assertTrue(np.isnan(m.boot_ratio([1, 2, 3], [-1, -2, -3])[0]))     # non-positive reference median: no ratio

    def test_scale_bar_length(self):
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots()
        self.m.scale_bar(ax, 1.7338, 256, 256)               # 256 px x 1.73 um = 444 um wide; 30 % = 133 um -> 100 um bar
        self.assertEqual(ax.texts[0].get_text(), "100 \u00b5m")
        x = ax.lines[0].get_xdata()
        self.assertAlmostEqual(abs(x[1] - x[0]) * 1.7338, 100.0, places=6)      # the drawn bar has the stated length
        fig2, ax2 = plt.subplots(); self.m.scale_bar(ax2, float("nan"), 256, 256)
        self.assertEqual(([t.get_text() for t in ax2.texts], len(ax2.lines)), (["no scale bar"], 0))     # rather than a wrong one
        plt.close(fig); plt.close(fig2)

    def test_layout_check_and_fixed_page(self):
        import matplotlib.pyplot as plt
        from matplotlib.backends.backend_pdf import PdfPages
        m = self.m; d = tempfile.mkdtemp(); path = os.path.join(d, "t.pdf")
        with PdfPages(path) as pdf:
            m.LAYOUT_ISSUES.clear()
            fig = m.newpage("test", 1); fig.text(0.1, 0.5, "inside the page"); m.save(pdf, fig); plt.close(fig)
            self.assertEqual(m.LAYOUT_ISSUES, [])
            fig = m.newpage("test", 2); fig.text(0.9, 0.5, "this line is far too long to fit before the right page edge " * 3); m.save(pdf, fig); plt.close(fig)
            self.assertTrue(any(kind == "outside page" for _, kind, _ in m.LAYOUT_ISSUES))
            m.LAYOUT_ISSUES.clear()
            fig = m.newpage("test", 3); fig.text(0.1, 0.5, "first text block"); fig.text(0.1, 0.5, "second text block on top"); m.save(pdf, fig); plt.close(fig)
            self.assertTrue(any(kind == "text over text" for _, kind, _ in m.LAYOUT_ISSUES))
        with open(path, "rb") as fh:
            raw = fh.read()
        self.assertEqual(raw.count(b"/MediaBox [ 0 0 595.44 841.68 ]"), 3)     # every page is A4, not cropped to its content

    def test_group_seed_is_reproducible(self):
        m = self.m
        import zlib
        seed = [m.SEED, zlib.crc32("s|f|l|False".encode())]
        m.RNG = np.random.default_rng(seed); a = m.boot_ratio([20, 22, 24, 26], [10, 11, 12, 13])
        m.RNG = np.random.default_rng(seed); b = m.boot_ratio([20, 22, 24, 26], [10, 11, 12, 13])
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
