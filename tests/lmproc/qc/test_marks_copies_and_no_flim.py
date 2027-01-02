# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/qc/test_marks_copies_and_no_flim.py -- images that the study marks as not assessable, copies in the summary, studies without
a FLIM image, and messages in place of Python errors.

Covered
    * 'not assessable: <reason>' in table 04: no flag, no evidence class, no threshold; the reason is in the tables;
    * the summary counts independent FLIM acquisitions only, and says of identical images what dup-hash has found;
    * a study without a FLIM image, without a file of decisions on duplicates, without per-pixel lifetimes or stored decays;
    * texts of flim-flags at another repetition rate; the advice of consolidate on a further round of the visual review.
Synthetic data only. How to run (repository root)
    python -m unittest discover -s tests/lmproc/qc -p test_marks_copies_and_no_flim.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import glob
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for _p in (str(ROOT), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import qc_synth  # noqa: E402
import test_published_promises_qc as promises  # noqa: E402
import test_tables_and_counts as tables  # noqa: E402
from lmproc.qc import consolidate, lifetime, schema  # noqa: E402
from lmproc.qc.config import load_config  # noqa: E402
from test_qc_failure_reporting import flim_archive, run  # noqa: E402
from test_review_and_averages import pdf_text  # noqa: E402

FOCUS = "not assessable: out of focus"
EXCITATION = json.dumps([{"nm": 920.0, "pct": 5.0}])
RAW = "duplicates/duplicate_sets_raw.csv"


class TestMarkedAsNotAssessable(tables.Base):
    def test_no_flag_no_evidence_and_no_threshold(self):
        self.steps("intensity-flags")
        before = self.flags()
        for i in ("IT-04", "IT-03"):                                   # a bright treated image, and the reference with the highest mean
            self.cell(schema.T04, i, "assessability", FOCUS)
        self.cell(schema.T04, "IT-06", "parent_item", "IT-04")         # an image derived from the first one
        self.cell(schema.T04, "IT-06", "unit_role", "derived")
        self.steps("intensity-flags", "intensity-report", "consolidate")
        f, t = self.flags(), self.table("treatment_flags.csv").set_index("item_id")
        self.assertEqual((before.flag["IT-04"], f.flag["IT-04"], f.flag["IT-06"]), ("above control", "not assessable", "not assessable"))
        self.assertIn("out of focus", f.reason["IT-04"])
        self.assertIn("out of focus", f.reason["IT-06"])
        self.assertEqual((before.control_items_used["IT-05"], f.control_items_used["IT-05"]), ("IT-01;IT-02;IT-03", "IT-01;IT-02"))
        self.assertLess(f.ctrl_max_mask_bgsub_mean["IT-05"], before.ctrl_max_mask_bgsub_mean["IT-05"])
        self.assertIn("IT-03: not assessable according to table 04 (out of focus)", f.references_excluded["IT-05"])
        self.assertNotIn("IT-03", set(self.table("intensity/reference_leave_one_out.csv").reference_item))
        self.assertEqual(t.visual_score["IT-04"], "S")                 # the score stays in its column
        self.assertEqual((t.evidence_summary_posthoc["IT-04"], t.evidence_summary_posthoc["IT-06"]), ("not assessable",) * 2)

    def test_an_image_derived_from_a_marked_one_is_no_reference(self):
        self.cell(schema.T04, "IT-03", "assessability", FOCUS)
        self.cell(schema.T04, "IT-02", "parent_item", "IT-03")
        self.cell(schema.T04, "IT-02", "unit_role", "derived")
        self.steps("intensity-flags")
        self.assertEqual(self.flags().control_items_used["IT-05"], "IT-01")

    def test_an_image_derived_from_another_one_can_be_marked_itself(self):
        """The hard check of intensity-report, that a derived image has the flag of its parent, does not hold for one that is marked."""
        self.cell(schema.T04, "IT-06", "parent_item", "IT-04")
        self.cell(schema.T04, "IT-06", "unit_role", "derived")
        for both in (False, True):
            for i in ("IT-06", "IT-04") if both else ("IT-06",):
                self.cell(schema.T04, i, "assessability", "not assessable: frame mostly empty")
            self.steps("intensity-flags", "intensity-report", "consolidate")
            self.assertEqual(self.flags().flag[["IT-04", "IT-06"]].tolist(), ["not assessable" if both else "above control", "not assessable"])

    def test_the_reason_is_read_from_the_text(self):
        for text, reason in ((FOCUS, "out of focus"), ("not assessable", "no reason given"), ("not assessable: frame mostly empty", "frame mostly empty"),
                             ("assessable", None), ("not assessable: not converted (x)", None), (np.nan, None)):
            self.assertEqual(schema.marked_not_assessable(text), reason, text)


class TestMessages(tables.Base):
    def test_an_expected_channel_without_fluorescence_is_named(self):
        t = self.table(schema.T03)
        t.loc[(t.item_id == "IT-04") & (t.channel == 0), "em_class"] = "transmitted"
        t.to_csv(os.path.join(self.qc, schema.T03), index=False)
        self.assertIn("IT-04 (channel 0, em_class transmitted)", self.steps("validate", rc=1))
        self.assertIn("Run intensity-metrics, intensity-flags", self.steps("intensity-flags", rc=1))      # known issue 644
        self.steps("intensity-metrics")
        txt = self.steps("intensity-flags", rc=1)                      # up to 1.4.0 KeyError: 0
        self.assertIn("expected_channels of IT-04", txt)
        self.assertNotIn("Traceback", txt)
        for column, value in (("assessability", FOCUS), ("control_items", np.nan), ("control_tier", "none: no control was imaged"), ("control_tier", np.nan)):      # never compared: nothing to correct
            kept = self.table(schema.T04)
            self.cell(schema.T04, "IT-04", column, value)
            self.steps("validate", "intensity-flags")
            kept.to_csv(os.path.join(self.qc, schema.T04), index=False)

    def test_an_empty_excitation_of_a_flim_image_is_named(self):
        self.cell(schema.T03, "IT-04", "excitation", np.nan)
        self.assertNotIn("excitation is empty", self.steps("validate"))
        self.cell(schema.T04, "IT-04", "flim", "y")
        self.assertIn("excitation is empty in 2 row(s) of FLIM images", self.steps("validate"))
        t = self.table(schema.T03)                                     # a transmitted-light channel has no lifetime
        t.loc[(t.item_id == "IT-04") & (t.channel == 0), "em_class"] = "transmitted"
        t.to_csv(os.path.join(self.qc, schema.T03), index=False)
        self.cell(schema.T04, "IT-04", "expected_channels", "1")
        self.assertIn("excitation is empty in 1 row(s) of FLIM images", self.steps("validate"))

    def test_no_tier_is_none_in_the_summary_by_date(self):
        self.cell(schema.T04, "IT-05", "control_tier", "none: no reference")
        self.cell(schema.T04, "IT-05", "treatment", "construct-B")
        self.steps("intensity-flags", "intensity-report", "consolidate")
        t = pd.read_csv(os.path.join(self.qc, "treatment_flags_summary_by_date.csv"), keep_default_na=False)
        self.assertEqual(dict(zip(t.treatment, t.control_tiers)), {"construct-A": "A", "construct-B": "none"})

    def test_a_projection_says_that_its_score_is_of_another_channel(self):
        for item, parent in (("IT-06", "IT-04"), ("IT-05", "IT-06")):   # IT-04, a copy of it, and the projection of the copy
            self.cell(schema.T04, item, "parent_item", parent)
            self.cell(schema.T04, item, "unit_role", "derived")
        self.table(tables.V1).query("item_id not in ('IT-05', 'IT-06')").to_csv(os.path.join(self.qc, tables.V1), index=False)
        pd.DataFrame([dict(item_id="IT-04", display_channel=1)]).to_csv(os.path.join(self.qc, "visual_review", "review_key_UNBLINDED.csv"), index=False)
        self.steps("intensity-flags", "intensity-report", "consolidate")
        t = self.table("treatment_flags.csv").set_index("item_id").visual_basis
        self.assertIn("scored in another channel", t["IT-06"])
        self.assertEqual(t["IT-05"], t["IT-06"])

    def test_a_further_round_is_advised_only_where_it_helps(self):
        self.steps("intensity-flags", "intensity-report")
        key = os.path.join(self.qc, "visual_review", "review_key_UNBLINDED.csv")
        # the key of 1.4.0; an image whose tier was corrected after round 1; an image of tier D
        for grey, helps in (("reference", True), ("candidate", True), ("candidate", False)):
            if not helps:
                self.cell(schema.T04, "IT-04", "control_tier", "D other date")
                self.steps("intensity-flags", "intensity-report")
            pd.DataFrame([dict(item_id=i, why=w, signal_units="counts", ctrl_pooled_p99_9=np.nan if w == grey else 9.0, display_channel=0)
                          for i, w in (("IT-01", "reference"), ("IT-02", "reference"), ("IT-04", "candidate"), ("IT-05", "random"))]).to_csv(key, index=False)
            txt = self.steps("consolidate")
            self.assertIn("was not fully blind", txt)
            self.assertEqual(("scored again" in txt, "known issue 178" in txt), (helps, not helps), txt)

    def test_review_sheets_prints_why_an_image_is_not_drawn(self):
        self.steps("intensity-flags", "intensity-report", "review-select")
        p = os.path.join(self.d, "work", "review", "render_list.csv")
        pd.read_csv(p).assign(fl_channels="[]", display_channel=-1).to_csv(p, index=False)
        txt = self.steps("review-sheets", rc=1)
        self.assertIn("6 x ERROR ValueError: table 03 names no fluorescence channel for this image", txt)

    def test_duplicates_without_a_file_of_decisions(self):
        p04 = os.path.join(self.qc, schema.T04)
        first = Path(p04).read_bytes()
        os.remove(os.path.join(self.qc, tables.DUP))
        txt = self.steps("dup-apply", rc=1)                            # up to 1.4.0 FileNotFoundError
        self.assertIn("run dup-hash first", txt)
        pd.DataFrame([dict(item_id=i, dup_set=1) for i in ("IT-01", "IT-02")]).to_csv(os.path.join(self.qc, RAW), index=False)
        txt = self.steps("dup-apply", rc=1)
        self.assertIn("found 1 set(s) of identical images", txt)
        self.assertIn("item_id, dup_set, keep_item, action, basis", txt)
        self.assertNotIn("Traceback", txt)
        self.assertEqual(Path(p04).read_bytes(), first)
        pd.DataFrame(columns=["item_id", "dup_set"]).to_csv(os.path.join(self.qc, RAW), index=False)
        self.steps("dup-apply")


class TestCountsAndSentences(tables.Base):
    """KNOWN_ISSUES 483: sentences and counts of the summary that did not hold."""
    def setUp(self):
        super().setUp()
        self.addCleanup(shutil.rmtree, os.path.join(self.root, "S1", "analysis_AVG"), True)

    def summary(self, *before):
        self.steps(*before, "avg-thumbnails", "avg-build", "avg-summary")
        return pdf_text(os.path.join(self.qc, "treatment_flag_summary.pdf"))

    def test_an_image_that_was_not_converted_is_no_observation(self):
        self.cell(schema.T04, "IT-05", "assessability", "not assessable: not converted")
        self.steps("intensity-metrics", "intensity-flags", "intensity-report")
        self.table(tables.V1).query("item_id != 'IT-05'").to_csv(os.path.join(self.qc, tables.V1), index=False)
        self.assertIn("(1 treated, 1 positive controls, 3 untreated or negative-control references, 1 not evaluable)", self.summary("consolidate"))
        self.assertEqual(self.table("treatment_flags_summary_by_date.csv").n_images.tolist(), [1])

    def test_no_laser_line_no_absolute_value_and_copies_of_table_04(self):
        t = self.table(schema.T03)
        t.assign(excitation="[]").to_csv(os.path.join(self.qc, schema.T03), index=False)
        for column, value in (("parent_item", "IT-02"), ("unit_role", "duplicate acquisition of IT-02")):
            self.cell(schema.T04, "IT-03", column, value)
        self.steps("intensity-flags", "intensity-report", "consolidate")
        self.cell("treatment_flags.csv", "IT-04", "evidence_summary_posthoc", "intensity flag only (not supported by eye)")
        self.cell("treatment_flags.csv", "IT-04", "c1_fold_over_ctrl_max", np.nan)
        text = self.summary()
        self.assertIn("For 2 treated images and 1 of 1 positive controls no laser line is recorded", text)
        self.assertEqual(set(self.table("treatment_flag_summary_by_group.csv").refs_same_excitation), {"not recorded"})
        self.assertIn("none of them could be compared with its references in absolute values", text)
        self.assertNotIn(" nan ", text)
        self.assertIn("1 image(s) are marked as copies in table 04 and are not counted (IT-03)", text)
        self.assertIn("(1 copies, not counted)", text)

    def test_a_long_table_of_lifetime_flags_goes_on_on_the_next_page(self):
        self.steps("intensity-flags", "intensity-report", "consolidate", "avg-thumbnails", "avg-build")
        t = self.table("treatment_flags.csv")
        one = t[t.item_id == "IT-05"].iloc[0].to_dict()
        many = pd.DataFrame([dict(one, item_id=f"X{k}", treatment=f"dye-{k:02d}-", flim_flag="not assessable") for k in range(70)])
        pd.concat([t, many]).to_csv(os.path.join(self.qc, "treatment_flags.csv"), index=False)
        with mock.patch("lmproc.qc.averages_build.documents_left_out", return_value=""):      # these 70 groups have no document
            self.steps("avg-summary")
        text = pdf_text(os.path.join(self.qc, "treatment_flag_summary.pdf")).split("FLIM flags by group", 1)[1]
        self.assertEqual([k for k in range(70) if f"dye-{k:02d}- 1 x not assessable" not in text], [])
        self.assertIn("FLIM flags by group, continued", text)
        self.assertIn("Limits: lifetimes are from whole-image decay histograms", text)

    def test_a_damaged_picture_leaves_the_last_report(self):
        self.summary("intensity-flags", "intensity-report", "consolidate")
        pdf = os.path.join(self.qc, "treatment_flag_summary.pdf")
        with open(pdf, "rb") as fh:
            before = fh.read()
        with open(os.path.join(self.qc, "averages", "_thumbs", "IT-04.npz"), "wb") as fh:
            fh.write(b"x")
        with self.assertRaisesRegex(ValueError, r"IT-04\.npz cannot be read \(.*\): delete it and run avg-thumbnails again"):
            from lmproc.qc import averages_build
            averages_build.set_paths(self.qc, self.root)
            self.addCleanup(averages_build.set_paths, None, None)
            averages_build.thumb("IT-04")
        self.assertNotEqual(run("avg-summary", "--qc", self.qc, "--root", self.root, "--config", self.cfg)[0], 0)
        with open(pdf, "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_no_reference_is_not_called_the_reference_autofluorescence(self):
        for i in ("IT-04", "IT-05"):
            self.cell(schema.T04, i, "control_items", np.nan)
            self.cell(schema.T04, i, "control_tier", "none no reference")
        self.summary("intensity-flags", "intensity-report", "consolidate")
        text = pdf_text([p for p in glob.glob(os.path.join(self.root, "S1", "analysis_AVG", "*construct-A*.pdf"))][0])
        self.assertIn("of 2 images carry evidence of signal by the blinded visual score alone, because no reference image could be used", text)
        self.assertNotIn("evidence of signal above the reference autofluorescence", text)


class TestStudyWithoutFlim(tables.Base):
    """The tables of flim-flags are not there, no image has the score S, and no file holds decisions on duplicates."""
    def setUp(self):
        super().setUp()
        shutil.rmtree(os.path.join(self.qc, "flim"))
        os.remove(os.path.join(self.qc, tables.DUP))
        self.table(tables.V1).assign(visual_score="N").to_csv(os.path.join(self.qc, tables.V1), index=False)
        self.addCleanup(shutil.rmtree, os.path.join(self.root, "S1", "analysis_AVG"), True)

    def summary(self):
        txt = self.steps("consolidate", "avg-summary")
        return pdf_text(os.path.join(self.qc, "treatment_flag_summary.pdf")), txt

    def test_every_step_runs_and_the_summary_counts_what_is_there(self):
        self.steps("intensity-flags", "intensity-report")
        txt = self.steps("consolidate")
        self.assertIn("no FLIM image in table 04", txt)
        self.steps("avg-thumbnails", "avg-build")
        text, txt = self.summary()
        self.assertNotIn("no FLIM image in table 04", txt)             # the tables are there now
        self.assertIn("dup-hash was not run", text)
        self.assertIn("dup-hash was not run", txt)
        self.assertNotIn("a pixel hash", text)
        self.assertIn("No treated image has a visually supported signal.", text)
        self.assertIn("FLIM: no acquisition.", text)
        self.assertIn("(0 as 'possible').", text)
        for wrong in ("in: .", "; .", ", )", "(largest groups: )", "()"):
            self.assertNotIn(wrong, text)

        with self.subTest("a set that nobody has decided"):
            pd.DataFrame([dict(item_id=i, status="ok") for i in qc_synth.GREEN]).to_csv(os.path.join(self.qc, "duplicates", "pixel_hashes.csv"), index=False)
            pd.DataFrame([dict(item_id=i, dup_set=1) for i in ("IT-01", "IT-02")]).to_csv(os.path.join(self.qc, RAW), index=False)
            for header_only in (False, True):
                if header_only:
                    pd.DataFrame(columns=["item_id", "dup_set", "keep_item", "action", "basis"]).to_csv(os.path.join(self.qc, tables.DUP), index=False)
                text, _ = self.summary()
                self.assertIn("the pixel hashes of 6 images show 1 set of identical images; 1 of them not decided in duplicate_sets.csv, so these images are counted as separate observations: IT-01, IT-02", text)

        with self.subTest("copies are not counted as FLIM acquisitions"):
            pd.DataFrame([dict(item_id="IT-02", dup_set=1, keep_item="IT-01", action="duplicate", basis="pixel hash"),
                          dict(item_id="IT-05", dup_set=2, keep_item="IT-04", action="duplicate", basis="pixel hash")]).to_csv(os.path.join(self.qc, tables.DUP), index=False)
            pd.DataFrame([dict(item_id=i, dup_set=s) for i, s in (("IT-01", 1), ("IT-02", 1), ("IT-04", 2), ("IT-05", 2))]).to_csv(os.path.join(self.qc, RAW), index=False)
            text, _ = self.summary()
            pd.DataFrame([dict(item_id=i, status="ok", shape_dtype="(2, 64, 64) uint16", pixel_sha1=h) for i, h in zip(qc_synth.GREEN, "aabccd")]).to_csv(
                os.path.join(self.qc, "duplicates", "pixel_hashes.csv"), index=False)
            self.assertIn("2 image(s) are decided to be copies, but are still counted (IT-02, IT-05): run dup-apply", text)
            flim = dict(zip(("IT-01", "IT-02", "IT-04", "IT-05"), [lifetime.FLAG_REFERENCE] * 2 + [lifetime.FLAG_CONSISTENT] * 2))
            for i in flim:
                self.cell(schema.T04, i, "flim", "y")
            pd.DataFrame([dict(item_id=i, flim_flag=f, flag_reason="", part_a_class="") for i, f in flim.items()]).to_csv(os.path.join(self.qc, "flim", "flim_flags.csv"), index=False)
            pd.DataFrame([dict(item_id=i, flag_differs_between_settings=False) for i in flim]).to_csv(os.path.join(self.qc, "flim", "flim_flags_sensitivity.csv"), index=False)
            self.steps("dup-apply", "intensity-flags", "intensity-report", "consolidate", "avg-thumbnails", "avg-build")
            text, _ = self.summary()
            self.assertIn("FLIM (2 acquisitions, 1 of them untreated baselines): 1 treated acquisition(s) with a lifetime consistent with the fluorophore.", text)
            self.assertIn("2 acquisitions. Decay re-fitted", text)
            self.assertIn("1 x lifetime consistent with fluorophore", text)
            self.assertNotIn("2 x lifetime consistent", text)
            self.assertIn("2 image(s) are treated as copies and are not counted (IT-02, IT-05)", text)
            self.assertIn("consistent with a substitute reference range 0", text)
            self.assertNotIn("not decided", text)

    def test_flim_flags_writes_tables_without_rows(self):
        out = os.path.join(self.qc, "flim")
        for step in ("all", "sensitivity"):
            rc, txt = run("flim-flags", step, "--qc", self.qc, "--out-dir", out, "--config", self.cfg)
            self.assertEqual(rc, 0, txt)                               # up to 1.4.0 KeyError: 'item_id'
            self.assertIn("no FLIM image in table 04", txt)
        t = pd.read_csv(os.path.join(out, "flim_flags.csv"), comment="#")
        self.assertEqual(len(t), 0)
        self.assertLessEqual({"item_id", "flim_flag", "flag_reason", "part_a_class", "fluorophore_consistency"}, set(t.columns))
        self.steps("intensity-flags", "intensity-report", "consolidate")

    def test_a_study_with_flim_images_is_told_to_run_flim_flags(self):
        self.steps("intensity-flags", "intensity-report")
        self.cell(schema.T04, "IT-04", "flim", "y")
        txt = self.steps("consolidate", rc=1)
        self.assertIn("1 FLIM image(s): run flim-flags all", txt)
        self.assertNotIn("Traceback", txt)
        self.assertFalse(os.path.exists(os.path.join(self.qc, "treatment_flags.csv")))

    def test_an_image_that_got_its_lifetime_later_is_not_left_without_a_flag(self):
        """The tables without rows, which an earlier `consolidate` or `flim-flags` wrote for a study without FLIM, hid it: exit code 0, and no line said so."""
        out = os.path.join(self.qc, "flim")
        for step in ("all", "sensitivity"):
            run("flim-flags", step, "--qc", self.qc, "--out-dir", out, "--config", self.cfg)
        self.steps("intensity-flags", "intensity-report", "consolidate")
        os.remove(os.path.join(self.qc, "treatment_flags.csv"))
        self.cell(schema.T04, "IT-04", "flim", "y")
        self.assertIn("flim_flags.csv has no row for 1 of the 1 FLIM image(s) of table 04 (IT-04): run flim-flags all", self.steps("consolidate", rc=1))
        self.assertFalse(os.path.exists(os.path.join(self.qc, "treatment_flags.csv")))


class TestLifetimeTablesWithoutValues(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="lmproc_flim_none_")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.cfg = qc_synth.write_config(self.d)
        self.qc, self.out = flim_archive(self.d, EXCITATION, lif_summary=False)

    def step(self, name):
        rc, txt = run("flim-flags", name, "--qc", self.qc, "--out-dir", self.out, "--config", self.cfg)
        self.assertEqual(rc, 0, txt)
        self.assertNotIn("Traceback", txt)

    def test_no_acquisition_with_a_value_per_pixel(self):
        self.step("evidence")                                          # up to 1.4.0 KeyError: 'flim_channel'
        self.step("evidence")                                          # and then EmptyDataError in every later run
        with open(os.path.join(self.out, "_cache_perpixel_phasor_spread.csv"), "w", encoding="utf-8") as fh:
            fh.write("# a cache without a table, as 1.4.0 left it\n\n")
        os.remove(os.path.join(self.out, "improc_manifest.json"))
        self.step("evidence")

    def test_no_acquisition_with_a_stored_decay(self):
        os.remove(os.path.join(self.out, "_cache_two_pulse_fits.csv"))
        os.remove(os.path.join(self.d, "analysis", "img_F-01__flim_fit_ch1.csv"))
        for _ in range(2):
            self.step("all")
            f = pd.read_csv(os.path.join(self.out, "flim_flags.csv"), comment="#")
            self.assertEqual(f.flim_flag.tolist(), ["not assessable"])
            self.assertIn("no stored decay", f.flag_reason[0])
        flags = os.path.join(self.out, "flim_flags.csv")
        filled, t04 = Path(flags).read_bytes(), os.path.join(self.qc, schema.T04)
        rc, txt = run("flim-flags", "flags", "--qc", self.qc, "--out-dir", self.out)       # without the configuration, which sets the rules of the references
        self.assertEqual((rc, "flim.rng_seed" in txt, Path(flags).read_bytes()), (2, True, filled), txt)
        t = pd.read_csv(t04, dtype=str)                                # the column was emptied by mistake: the lifetimes of the earlier run stay
        t.assign(flim="n").to_csv(t04, index=False)
        rc, txt = run("flim-flags", "flags", "--qc", self.qc, "--out-dir", self.out, "--config", self.cfg)
        self.assertEqual((rc, Path(flags).read_bytes()), (1, filled), txt)
        self.assertIn("table 04 has no row with flim = y now", txt)
        os.remove(flags)                                               # one of the others is enough, also when a spreadsheet program wrote it
        others = {p: p.read_bytes() for p in Path(self.out).glob("flim_*.csv")}
        rc, txt = run("flim-flags", "flags", "--qc", self.qc, "--out-dir", self.out, "--config", self.cfg)
        self.assertEqual((rc, "flim_evidence_per_channel.csv" in txt, os.path.exists(flags), {p: p.read_bytes() for p in others}), (1, True, False, others), txt)
        for p in others:
            os.remove(p)
        Path(flags).write_bytes("item_id\nBl\u00e4tter\n".encode("cp1252"))
        rc, txt = run("flim-flags", "flags", "--qc", self.qc, "--out-dir", self.out, "--config", self.cfg)
        self.assertEqual((rc, "(flim_flags.csv)" in txt), (1, True), txt)


class TestTextsOfTheLifetimeTables(unittest.TestCase):
    """The archive of test_published_promises_qc.py: three references of about 1 ns and one treated acquisition of 3 ns."""
    def archive(self, **flim):
        case = promises.TestLifetimes("test_a_group_of_fewer_than_three_references_is_not_used")
        self.addCleanup(case.doCleanups)
        self.addCleanup(lifetime.configure, load_config(None))
        write = qc_synth.write_config
        with mock.patch.object(qc_synth, "write_config", lambda d: write(d, flim)):
            return case.archive(4)

    def again(self, out, step="all"):
        d = os.path.dirname(out)
        rc, txt = run("flim-flags", step, "--qc", os.path.join(d, "qc"), "--out-dir", out, "--config", os.path.join(d, "qc_test.yaml"))
        self.assertEqual(rc, 0, txt)
        return pd.read_csv(os.path.join(out, "flim_flags.csv"), comment="#").set_index("item_id").loc["F-01"]

    def test_the_repetition_rate_of_the_configuration(self):
        out = self.archive(rep_rate_mhz=40.0)
        g = pd.read_csv(os.path.join(out, "flim_baseline_groups.csv"), comment="#").phasor_definition.dropna()
        self.assertTrue(g.str.contains("at 40 MHz").any())
        self.assertFalse(g.str.contains("80 MHz").any())
        text = pdf_text(os.path.join(out, "flim_two_pulse_fit_qc.pdf"))
        self.assertIn("time in the 25 ns pulse period", text)
        self.assertNotIn("12.5 ns", text)
        fit = pd.read_csv(os.path.join(out, "_cache_two_pulse_fits.csv"), comment="#").to_dict("records")
        with mock.patch.object(lifetime, "fit_all_decays", lambda decays: [{k: v for k, v in r.items() if k != "p2_inputs_sha256"} for r in fit]):
            self.again(out, "sensitivity")
        with open(os.path.join(out, "flim_flags_sensitivity.csv"), encoding="utf-8") as fh:
            head = fh.readline()
        self.assertIn("lifetime upper bound 25 ns instead of 12.5 ns", head)
        self.assertIn("flag__taumax_25", pd.read_csv(os.path.join(out, "flim_flags_sensitivity.csv"), comment="#"))

    def test_a_baseline_of_another_date_and_an_unknown_line(self):
        out = self.archive()
        p = os.path.join(os.path.dirname(out), "qc", schema.T03)
        t = pd.read_csv(p)
        t.assign(acq_date=t.acq_date.where(t.item_id != "F-01", "2000-02-02")).to_csv(p, index=False)
        f = self.again(out)
        self.assertEqual(f.baseline_date_relation, "other date(s) only")
        self.assertIn("weaker evidence than a baseline of the same date", f.comparison_strength)
        self.assertNotIn("candidate", f.comparison_strength)           # the lifetime flags have no such level
        p = os.path.join(os.path.dirname(out), "qc", schema.T04)
        t = pd.read_csv(p)
        t.assign(assessability=t.assessability.where(t.item_id != "F-01", FOCUS)).to_csv(p, index=False)
        f = self.again(out)
        self.assertEqual((f.flim_flag, f.flag_reason.count("not assessable")), ("not assessable", 1), f.flag_reason)
        self.assertIn("out of focus", f.flag_reason)

    def test_the_counts_of_the_summary_are_all_acquisitions(self):
        from lmproc.qc.averages_summary import flim_counts
        c = load_config(None)["flim"]
        flags = pd.Series([lifetime.FLAG_REFERENCE, lifetime.FLAG_CONSISTENT, c["class_substitute"], c["class_substitute_away"], lifetime.FLAG_SHIFTED_AWAY,
                           lifetime.FLAG_PENDING, lifetime.NO_REF, lifetime.FLAG_NOT_ASSESSABLE, lifetime.FLAG_NOT_DISTINGUISHABLE])
        self.assertEqual(list(flim_counts(flags, c).values()), [1, 1, 1, 1, 2, 1, 2])
        n = flim_counts(pd.Series([lifetime.FLAG_REFERENCE] * 3), c, pd.Series([False, True, True]))
        self.assertEqual((n["Untreated baselines"], n["references in no baseline"]), (1, 2))

    def test_the_channel_of_a_detector_is_read_from_its_name(self):
        """KNOWN_ISSUES 574: with NDD 1 switched off, FLIM channel 1 is that of NDD 2."""
        of = lifetime.channel_of_detectors
        ndd = [f"HyD NDD {k}" for k in (1, 2, 3)]
        usual = dict(zip(ndd, (1, 2, 3)))
        self.assertEqual(of(None), usual)                                                       # nothing says which one it is
        self.assertEqual(of({"channels": {"0": {"detector": "HyD S 1"}}}, None), {d: k + 1 for d, k in usual.items()})      # none of the three is in the file
        self.assertEqual(of({"channels": {"0": {"detector": "HyD NDD 4"}, "1": {"detector": ndd[0]}}}), {ndd[0]: 2, ndd[1]: 3, ndd[2]: 4})
        self.assertEqual(of({"channels": {"0": {"detector": None}, "1": {}}}), usual)
        self.assertEqual(of({"channels": {str(k): {"detector": d} for k, d in enumerate(ndd)}}), usual)
        off = {ndd[0]: 3, ndd[1]: 1, ndd[2]: 2}
        self.assertEqual(of({"channels": {"0": {"detector": ndd[1]}, "1": {"detector": ndd[2]}}}), off)
        self.assertEqual(of({}, pd.DataFrame({"channel": [1, 1, 2], "detector": [ndd[1], ndd[1], ndd[2]]}), None), off)

    def test_another_pulse_rate_or_bin_width_is_refused(self):
        """KNOWN_ISSUES 575: the photons of a pulse are computed with the bin width of the configuration."""
        out = self.archive()
        d = os.path.dirname(out)
        for item in ("R-0", "F-01"):
            with open(os.path.join(d, "analysis", f"img_{item}__flim_summary.json"), "w", encoding="utf-8") as fh:
                json.dump({"frequency_hz": 80.0e6, "tcspc_resolution_s": 9.697e-11 if item == "R-0" else 1.9394e-10, "channels": {}}, fh)
        before = Path(out, "flim_evidence_per_channel.csv").read_bytes()
        rc, txt = run("flim-flags", "evidence", "--qc", os.path.join(d, "qc"), "--out-dir", out, "--config", os.path.join(d, "qc_test.yaml"))
        self.assertEqual(rc, 1, txt)
        self.assertIn("1 FLIM image(s) have another pulse rate or bin width than the configuration", txt)
        self.assertIn("F-01 (0.19394 ns in the file, flim.tcspc_bin_ns is 0.09697)", txt)
        self.assertEqual(Path(out, "flim_evidence_per_channel.csv").read_bytes(), before)
        p = os.path.join(d, "qc", schema.T04)                                   # an image that is marked does not stop the study
        t4 = pd.read_csv(p)
        t4.assign(assessability=t4.assessability.where(t4.item_id != "F-01", FOCUS)).to_csv(p, index=False)
        rc, txt = run("flim-flags", "evidence", "--qc", os.path.join(d, "qc"), "--out-dir", out, "--config", os.path.join(d, "qc_test.yaml"))
        self.assertEqual(rc, 0, txt)
        self.assertIn("WARNING: F-01 has another pulse rate or bin width", txt)
        self.assertEqual(lifetime.other_time_axis({"frequency_hz": 19.505e6, "tcspc_resolution_s": None}), "19.505 MHz in the file, flim.rep_rate_mhz is 80")

    def test_two_lines_beside_1045_nm_are_not_one(self):
        """KNOWN_ISSUES 578: 488 and 561 nm were reported as a single line of 488 nm."""
        read = lambda *nm: lifetime.parse_excitation(json.dumps([dict(nm=x, pct=5.0) for x in nm]))
        self.assertEqual([read(*x)["lines"] for x in ((1045, 920), (488,), (488, 561), (1045, 488, 561))], ["1045+920", "488", "unknown", "unknown"])
        self.assertEqual(read(488, 561)["several"], "488 nm and 561 nm")
        self.assertNotEqual(read(488, 561)["config"], read(405, 640)["config"])                 # images of other lasers are no group
        off = lifetime.parse_excitation(json.dumps([dict(nm=920, pct=5), dict(nm=1100, pct=0), dict(nm=1045, pct=0.0)]))
        self.assertEqual((off["lines"], off["config"], "several" in off), ("920", "920@5.0%", False))   # a laser at 0 % was off

    def test_a_reference_with_a_number_as_id_is_a_member(self):
        """Its id was read back as 101 or 101.0, so the only member of a baseline was called 'not used'."""
        out = self.archive()
        qc = os.path.join(os.path.dirname(out), "qc")
        t4 = pd.read_csv(os.path.join(qc, schema.T04))
        ref = t4.item_id[t4.flim.eq("y") & t4.item_id.ne("F-01")].iloc[1]
        for name in (schema.T03, schema.T04):
            x = pd.read_csv(os.path.join(qc, name))
            x.assign(item_id=x.item_id.replace(ref, "0101")).to_csv(os.path.join(qc, name), index=False)
        self.again(out)
        groups = os.path.join(out, "flim_baseline_groups.csv")
        t = lifetime.read_csv(groups, dtype=str)
        t.reindex([0]).assign(members="0101").to_csv(groups, index=False)       # as when no baseline has a second member
        self.again(out, "flags")
        f = pd.read_csv(os.path.join(out, "flim_flags.csv"), comment="#", dtype={"item_id": str}).set_index("item_id")
        self.assertIn("member of the autofluorescence baseline", f.flag_reason["0101"])

    def test_a_reference_without_a_date_and_one_that_is_excluded_are_in_no_baseline(self):
        """KNOWN_ISSUES 483: they were called members, one missing date ended in a TypeError, and four references without a date were 'n < 3'."""
        out = self.archive()
        qc = os.path.join(os.path.dirname(out), "qc")
        t3, t4 = (pd.read_csv(os.path.join(qc, n)) for n in (schema.T03, schema.T04))
        refs = t4.item_id[t4.flim.eq("y") & t4.item_id.ne("F-01")].tolist()
        for undated, reason in ((refs[:1], "n < 3 usable acquisitions; 1 more have no acquisition date in table 03"), (refs, f"n < 3 usable acquisitions; {len(refs)} more have")):
            t3.assign(acq_date=t3.acq_date.where(~t3.item_id.isin(undated))).to_csv(os.path.join(qc, schema.T03), index=False)
            f = self.again(out)
            if len(refs) - len(undated) < 3:
                self.assertEqual(f.flim_flag, "not assessable")
                self.assertIn(reason, f.flag_reason)
            t = pd.read_csv(os.path.join(out, "flim_flags.csv"), comment="#").set_index("item_id")
            self.assertTrue(t.flag_reason[undated].str.startswith(lifetime.NOT_IN_BASELINE + ": no usable value, or no date").all(), t.flag_reason[undated].tolist())
        t3.to_csv(os.path.join(qc, schema.T03), index=False)
        t4.assign(assessability=t4.assessability.where(t4.item_id != refs[0], FOCUS)).to_csv(os.path.join(qc, schema.T04), index=False)
        self.again(out)
        t = pd.read_csv(os.path.join(out, "flim_flags.csv"), comment="#").set_index("item_id")
        self.assertEqual(t.flag_reason[refs[0]], f"{lifetime.NOT_IN_BASELINE}: {FOCUS}")
        self.assertIn("member of the autofluorescence baseline", t.flag_reason[refs[1]])


class TestDecisionsOnCopies(unittest.TestCase):
    def test_when_a_set_is_decided(self):
        from lmproc.qc.averages_summary import copies_sentence
        qc = tempfile.mkdtemp(prefix="lmproc_qc_copies_")
        self.addCleanup(shutil.rmtree, qc, True)
        os.makedirs(os.path.join(qc, "duplicates"))
        pd.DataFrame([dict(item_id=i, dup_set=1) for i in "ABC"]).to_csv(os.path.join(qc, RAW), index=False)
        for actions, open_ in (({}, True), ({"A": "keep", "B": "duplicate"}, True), ({"B": "duplicate"}, True), ({"B": "duplicate", "C": "duplicate"}, False),
                               ({"A": "keep", "B": "duplicate; relabelled", "C": "duplicate"}, False), ({i: "keep" for i in "ABC"}, False)):
            dup = pd.DataFrame([dict(item_id=i, dup_set=1, action=a) for i, a in actions.items()], columns=["item_id", "dup_set", "action"])
            tf = pd.DataFrame([dict(item_id=i, independent_observation=not actions.get(i, "").startswith("duplicate")) for i in "ABC"])
            text, n = copies_sentence(qc, tf, dup)
            self.assertEqual("not decided" in text, open_, (actions, text))
            self.assertEqual(n, sum(a.startswith("duplicate") for a in actions.values()))
            self.assertEqual("took its label" in text, "duplicate; relabelled" in actions.values())


if __name__ == "__main__":
    unittest.main()
