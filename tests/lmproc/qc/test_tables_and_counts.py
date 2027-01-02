# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/qc/test_tables_and_counts.py -- the input tables and the counts of the QC steps (synthetic data only, offline).

Covered (known issues 180 to 182; each group fails with 1.4.0)
    * a word typed in another case, with a space or unknown (em_class, series_class, unit_role, channel_map_status, flim, control_tier,
      reference_class, visual_score, action ...) is refused by validate and by every step that reads the column, and so is an
      item id with a space or in another case, and a family or treatment that differs so from the configuration;
    * a reference named twice, or a copy of a reference, is one reference;
    * an image without a date, organism or family is in the counts;
    * the visual score of an image reaches the projection of its duplicate; [] is no recorded excitation line;
    * a study with one fluorescence channel per image gets its flags, and one without a usable reference is told so;
    * a failed check of the measurements, or a check of earlier tables, is not called passed by any later step;
    * a table of ratios without the rows of an image is found;
    * placeholders, and unknown keys and modes of a lifetime rule, are refused;
    * without scipy the help of every step is printed, and the step names the package.
How to run (repository root)
    python -m unittest discover -s tests/lmproc/qc -p test_tables_and_counts.py
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for _p in (str(ROOT), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import qc_synth  # noqa: E402
from lmproc.qc import guards, schema  # noqa: E402
from lmproc.qc.config import ConfigError, load_config  # noqa: E402
from test_qc_failure_reporting import run  # noqa: E402

V1 = "visual_review/visual_review_unblinded.csv"
DUP = "duplicates/duplicate_sets.csv"


class Base(unittest.TestCase):
    """A copy of the synthetic archive with its metrics, made once."""
    @classmethod
    def setUpClass(cls):
        cls.first = tempfile.mkdtemp(prefix="lmproc_qc_tables_")
        cls.addClassCleanup(shutil.rmtree, cls.first, True)
        cls.root, qc = qc_synth.make_archive(cls.first)
        cls.cfg = qc_synth.write_config(cls.first)
        rc, txt = run("intensity-metrics", "--qc", qc, "--workers", "2")
        assert rc == 0, txt
        cls.made = qc

    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="lmproc_qc_tables_")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.qc = os.path.join(self.d, "qc")
        shutil.copytree(self.made, self.qc)

    def table(self, name, **k):
        return pd.read_csv(os.path.join(self.qc, name), dtype=schema.ID_DTYPES, **k)

    def cell(self, name, item, column, value):
        t = self.table(name)
        t[column] = t[column].astype(object)
        t.loc[t.item_id == item, column] = value
        t.to_csv(os.path.join(self.qc, name), index=False)

    def steps(self, *names, rc=0):
        """The text of these steps; each has to end with rc."""
        out = ""
        for n in names:
            opt = ["--config", self.cfg] if n in ("intensity-flags", "intensity-report", "review-select", "avg-build", "avg-summary", "validate") else []
            opt += ["--root", self.root] if n in ("avg-build", "avg-summary") else []
            opt += ["--round", "1", "--out", os.path.join(self.d, "work", "review")] if n == "review-select" else []
            opt += ["--round", "1", "--work", os.path.join(self.d, "work")] if n == "review-sheets" else []
            got, txt = run(n, "--qc", self.qc, *opt)
            self.assertEqual(got, rc, f"{n}: {txt}")
            out += txt
        return out

    def flags(self):
        return self.table("intensity/intensity_flags.csv").set_index("item_id")


class TestTypedWords(Base):
    def test_a_word_in_another_case_is_refused_by_validate_and_by_the_steps(self):
        for table, item, column, word, right, step in (
                (schema.T03, "IT-04", "em_class", "Red", "red", "intensity-metrics"),
                (schema.T03, "IT-04", "em_class", "red ", "red", "intensity-flags"),
                (schema.T03, "IT-04", "em_class", "Far-Red", "farred", "intensity-metrics"),
                (schema.T04, "IT-04", "series_class", "Deconvolved", "deconvolved", "intensity-flags"),
                (schema.T04, "IT-04", "series_class", "deconvoluted", "deconvolved", "intensity-flags"),
                (schema.T04, "IT-04", "unit_role", "Independent observation (raw)", "independent observation", "consolidate"),
                (schema.T04, "IT-04", "channel_map_status", "Resolved", "resolved", "consolidate"),
                (schema.T04, "IT-04", "channel_map_status", "found", "resolved", "consolidate"),
                (schema.T04, "IT-04", "channel_map_status", "unresolved: Treatment", "unresolved: treatment", "intensity-flags"),
                (schema.T04, "IT-04", "assessability", "Not converted", "not converted", "intensity-metrics"),
                (schema.T04, "IT-04", "assessability", "Assessable", "assessable", "flim-flags"),
                (schema.T04, "IT-04", "assessability", "not-assessable: out of focus", "not assessable", "intensity-flags"),
                (schema.T04, "IT-04", "assessability", "not_converted", "not converted", "intensity-metrics"),
                (schema.T04, "IT-04", "expected_colour", "Green", "green", "avg-build"),
                (schema.T04, "IT-04", "flim", "Y", "y", "flim-flags"),
                (schema.T04, "IT-04", "control_tier", "a same date", "tier code", "intensity-flags"),
                (V1, "IT-04", "visual_score", "s", "S", "consolidate"),
                (V1, "IT-04", "visual_score", "S ", "S", "consolidate")):
            with self.subTest(column=column, word=word):
                before = Path(self.qc, table).read_bytes()
                self.cell(table, item, column, word)
                for txt in (self.steps("validate", rc=1), run(step, "--qc", self.qc)):
                    if isinstance(txt, tuple):
                        self.assertEqual(txt[0], 1, txt[1])
                        txt = txt[1]
                    for part in (table, f"column {column}", "IT-04 (row ", repr(word)[1:-1], right):
                        self.assertIn(part, txt)
                Path(self.qc, table).write_bytes(before)

    def test_a_decision_about_a_copy_in_another_case_is_refused(self):
        for word in ("Duplicate", "copy", "duplicate; Relabelled from the kept one", "duplicate; relabeled"):
            pd.DataFrame([dict(dup_set=1, item_id="IT-02", keep_item="IT-01", action=word, basis="x")]).to_csv(os.path.join(self.qc, DUP), index=False)
            before = Path(self.qc, schema.T04).read_bytes()
            rc, txt = run("dup-apply", "--qc", self.qc)
            self.assertEqual(rc, 1, txt)
            self.assertIn("column action", txt)
            self.assertEqual(Path(self.qc, schema.T04).read_bytes(), before)

    def test_an_item_id_with_a_space_or_in_another_case_is_refused(self):
        """'IT-01; IT-02' names ' IT-02': intensity-flags ended in a traceback, and dup-apply left a copy in the list."""
        for column, value, right, step in (("control_items", "IT-01; IT-02", "' IT-02', write 'IT-02'", "intensity-flags"),
                                           ("control_items", "IT-01;it-02", "'it-02', write 'IT-02'", "dup-apply"),
                                           ("parent_item", "IT-04 ", "'IT-04 ', write 'IT-04'", "consolidate")):
            with self.subTest(column=column, value=value):
                before = Path(self.qc, schema.T04).read_bytes()
                self.cell(schema.T04, "IT-05", column, value)
                for txt in (self.steps("validate", rc=1), self.steps(step, rc=1)):
                    self.assertIn(f"column {column}, 1 item id(s)", txt)
                    self.assertIn("IT-05 (row 6): " + right, txt)
                Path(self.qc, schema.T04).write_bytes(before)
        self.cell(schema.T04, "IT-05", "parent_item", "IT-77")                    # not in the table: a warning, as before
        self.assertIn("1 parent_item value(s) are not in the table", self.steps("validate"))

    def test_an_item_id_in_the_other_tables_is_refused_in_the_same_way(self):
        """'IT-04 ' in the table of scores: the bright image was "not supported by eye"; in table 03: it had no channels."""
        pd.DataFrame([dict(dup_set=1, item_id="IT-02 ", keep_item="IT-01", action="duplicate", basis="x"),
                      dict(dup_set=1, item_id="IT-03", keep_item="it-01", action="duplicate", basis="x")]).to_csv(os.path.join(self.qc, DUP), index=False)
        txt = self.steps("dup-apply", rc=1)
        self.assertIn(f"{DUP}: column item_id, 1 item id(s)", txt)
        self.assertIn("IT-03 (row 3): 'it-01', write 'IT-01'", txt)
        os.remove(os.path.join(self.qc, DUP))
        for table, step in ((V1, "consolidate"), (schema.T03, "intensity-metrics")):
            before = Path(self.qc, table).read_bytes()
            self.cell(table, "IT-04", "item_id", "IT-04 ")
            for txt in (self.steps("validate", rc=1), self.steps(step, rc=1)):
                self.assertIn("'IT-04 ', write 'IT-04'", txt)
            Path(self.qc, table).write_bytes(before)

    def test_a_score_of_an_item_that_is_not_in_table_04_is_not_lost(self):
        """KNOWN_ISSUES 476: ids 001, 002 that a spreadsheet saved as 1, 2 in the table of scores: the scores were dropped without a word."""
        for name in (schema.T04, schema.T03, V1, V1.replace("review_", "review_round2_"), "01_sheet_catalogue_reconciliation.csv", *(f"intensity/{n}" for n in ("per_image_channel_metrics.csv", "per_image_channel_ratios.csv", "per_image_mask.csv"))):
            t = self.table(name, keep_default_na=False)
            for c in ("item_id", "control_items"):
                if c in t:
                    t[c] = t[c].str.replace("IT-0", "00")
            t.to_csv(os.path.join(self.qc, name), index=False)
        shutil.rmtree(os.path.join(self.qc, "intensity", "_cache"))
        self.steps("intensity-metrics", "intensity-flags", "intensity-report", "validate", "consolidate")
        self.assertEqual(self.table("treatment_flags.csv").set_index("item_id").visual_score["004"], "S")
        t = self.table(V1)
        t["item_id"] = t.item_id.str.lstrip("0")
        t.to_csv(os.path.join(self.qc, V1), index=False)
        for step in ("validate", "consolidate"):
            self.assertIn(f"{len(t)} score(s) of an item that is not in {schema.T04}, so the score would be lost: 1 (row 2)", self.steps(step, rc=1))
        t.assign(item_id=[None, *("00" + t.item_id[1:])]).to_csv(os.path.join(self.qc, V1), index=False)
        self.assertIn("1 score(s) of an item that is not in 04_control_assignment.csv, so the score would be lost: (empty) (row 2)", self.steps("consolidate", rc=1))

    def test_a_word_of_the_configuration_in_another_case_is_refused(self):
        self.cfg = qc_synth.write_config(self.d, flim=dict(reference_rules={"construct-A": dict(mode="none")}))
        self.cell(schema.T04, "IT-04", "ch_family", "LasX")
        self.assertIn("IT-04 (row 5): 'LasX', write 'LASX'", self.steps("intensity-flags", rc=1))
        self.cell(schema.T04, "IT-04", "treatment", "Construct-A ")
        self.assertIn("'Construct-A ', write 'construct-A'", self.steps("validate", rc=1))
        rc, txt = run("flim-flags", "all", "--qc", self.qc, "--out-dir", os.path.join(self.d, "flim"), "--config", self.cfg)
        self.assertEqual(rc, 1, txt)
        self.assertIn("flim.reference_rules of the configuration", txt)

    def test_a_reference_that_is_not_in_the_table_is_named(self):
        self.cell(schema.T04, "IT-04", "control_items", "IT-01,IT-02")                    # before: a traceback (KeyError)
        r = subprocess.run([sys.executable, "-m", "lmproc.qc", "intensity-flags", "--qc", self.qc, "--config", self.cfg], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("control_items of IT-04 in 04_control_assignment.csv name 'IT-01,IT-02'", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_a_word_for_a_channel_without_fluorescence_is_named(self):
        self.assertNotIn("em_class", self.steps("validate"))
        t = self.table(schema.T03)
        t.loc[(t.item_id == "IT-04") & (t.channel == 1), "em_class"] = "gren"      # the other channel; the expected one has to have a class of fluorescence
        t.to_csv(os.path.join(self.qc, schema.T03), index=False)
        self.assertIn("used as channels without fluorescence: 'gren' (", self.steps("validate"))

    def test_a_reason_without_the_words_not_assessable_is_named(self):
        """The image keeps its flag, because any other text is allowed in the column."""
        self.assertNotIn("assessability:", self.steps("validate"))
        self.cell(schema.T04, "IT-05", "assessability", "not assessable: out of focus")
        self.cell(schema.T04, "IT-04", "assessability", "out of focus")
        said, = [x for x in self.steps("validate").splitlines() if "assessability:" in x]
        self.assertRegex(said, "^WARNING .*1 item.*used by intensity-flags; flim-flags gives them no lifetime flag .*: IT-04 .'out of focus'")
        self.cell(schema.T04, "IT-05", "assessability", "Not assessable: out of focus")       # refused: not named as used
        said = [x for x in self.steps("validate", rc=1).splitlines() if "assessability" in x]
        self.assertEqual([x.split()[0] for x in said if "IT-05" in x], ["ERROR"], said)

    def test_texts_that_have_a_meaning_of_their_own_are_taken(self):
        self.cell(schema.T03, "IT-05", "em_class", "Transmitted")
        self.cell(schema.T04, "IT-05", "series_class", "header_only")
        self.cell(schema.T04, "IT-05", "unit_role", "derived image (vendor projection)")
        self.cell(schema.T04, "IT-05", "channel_map_status", "unresolved: treatment not named")
        self.cell(schema.T04, "IT-04", "channel_map_status", "unresolved: two dyes in one band")
        self.cell(V1, "IT-05", "visual_score", "S?")
        self.assertNotIn("ERROR", self.steps("validate"))

    def test_a_reference_class_outside_the_vocabulary_stops_the_steps_that_use_it(self):
        self.cell(schema.T04, "IT-01", "reference_class", "Negative control")
        self.assertIn("Negative control", self.steps("intensity-flags", rc=1))
        self.assertFalse(os.path.exists(os.path.join(self.qc, "intensity", "intensity_flags.csv")))


class TestReferencesAndCounts(Base):
    def test_a_reference_named_twice_or_a_copy_of_one_is_one_reference(self):
        for lists, copy in (("IT-01;IT-01;IT-02", None), ("IT-01;IT-02;IT-03", "IT-03")):
            self.cell(schema.T04, "IT-04", "control_items", lists)
            if copy:
                self.cell(schema.T04, copy, "parent_item", "IT-02")
                self.cell(schema.T04, copy, "unit_role", "duplicate acquisition of IT-02")
            self.assertIn("control_items", self.steps("validate"))
            self.steps("intensity-flags", "intensity-report")
            f = self.flags().loc["IT-04"]
            self.assertEqual((f.n_control, f.control_items_used), (2, "IT-01;IT-02"))
            self.assertIn("not a statistical limit", f.bound_note)
        self.assertIn("IT-03: the same acquisition as IT-02", self.flags().references_excluded["IT-04"])
        self.cell(schema.T04, "IT-04", "control_items", "IT-01;IT-03")                    # the copy stands for its original
        self.steps("intensity-flags", "intensity-report")
        self.assertEqual(self.flags().control_items_used["IT-04"], "IT-01;IT-03")

    def test_a_copy_stands_for_an_original_that_cannot_be_used(self):
        self.cell(schema.T04, "IT-02", "parent_item", "IT-01")
        self.cell(schema.T04, "IT-02", "unit_role", "duplicate acquisition of IT-01")
        self.cell("intensity/per_image_mask.csv", "IT-01", "mask_fraction", 0.0)
        self.steps("intensity-flags")
        f = self.flags().loc["IT-04"]
        self.assertEqual((f.control_items_used, f.references_excluded), ("IT-02;IT-03", "IT-01: tissue mask failed"))

    def test_an_image_without_a_date_or_family_is_counted(self):
        self.cell(schema.T04, "IT-04", "acq_date", np.nan)
        self.cell(schema.T04, "IT-05", "ch_family", np.nan)
        self.cell(schema.T04, "IT-05", "organism", np.nan)
        self.assertIn("acq_date is empty for 1 item(s)", self.steps("validate"))
        self.steps("intensity-flags", "intensity-report", "consolidate", "avg-thumbnails", "avg-build", "avg-summary")
        by_date = self.table("treatment_flags_summary_by_date.csv")
        self.assertEqual((by_date.n_images.sum(), by_date.n_any_evidence.sum()), (2, 1))
        self.assertIn("(not recorded)", set(by_date.acq_date))
        for name in ("treatment_flag_summary_by_group.csv", "treatment_flag_summary_by_treatment.csv"):
            self.assertEqual(self.table(name).n_images.sum(), 2, name)
        log = pd.read_csv(os.path.join(self.qc, "averages", "avg_build_log.csv"))
        self.assertEqual(log[log.label == "construct-A"].n_images.sum(), 2)

    def test_treatments_that_are_numbers_stay_apart(self):
        """Known issue 284: when every treatment was a number, 01 and 1 were read as one treatment, and their images were counted and averaged together."""
        t = pd.read_csv(os.path.join(self.qc, schema.T04), dtype=str)
        t["treatment"] = t.item_id.map({"IT-04": "01", "IT-05": "1"}).fillna("0")
        t["organism"] = "007"
        t.to_csv(os.path.join(self.qc, schema.T04), index=False)
        self.steps("intensity-flags", "intensity-report", "consolidate", "avg-thumbnails", "avg-build", "avg-summary")
        for name in ("treatment_flags_summary_by_date.csv", "treatment_flag_summary_by_group.csv", "treatment_flag_summary_by_treatment.csv"):
            t = pd.read_csv(os.path.join(self.qc, name), dtype=str)
            t = t[t.treatment != "0"]
            self.assertEqual((sorted(t.treatment), set(t.organism), set(t.n_images)), (["01", "1"], {"007"}, {"1"}), name)
        log = pd.read_csv(os.path.join(self.qc, "averages", "avg_build_log.csv"), dtype=str)
        self.assertEqual(log[log.label.isin(["01", "1"])].groupby("label").n_images.first().to_dict(), {"01": "1", "1": "1"})

    def test_an_image_without_a_session_is_named_by_avg_build(self):
        self.steps("intensity-flags", "intensity-report", "consolidate", "avg-thumbnails")
        self.cell("treatment_flags.csv", "IT-04", "session_folder", np.nan)
        self.assertIn("session_folder of table 04 is empty: IT-04", self.steps("avg-build", rc=1))

    def test_the_score_reaches_the_projection_of_a_duplicate(self):
        for item, parent in (("IT-06", "IT-04"), ("IT-05", "IT-06")):
            self.cell(schema.T04, item, "parent_item", parent)
            self.cell(schema.T04, item, "unit_role", "derived")
        self.table(V1).query("item_id not in ('IT-05', 'IT-06')").to_csv(os.path.join(self.qc, V1), index=False)
        self.steps("intensity-flags", "intensity-report", "consolidate")
        t = self.table("treatment_flags.csv").set_index("item_id").loc["IT-05"]
        self.assertEqual((t.visual_score, t.visual_basis, t.evidence_summary_posthoc),
                         ("S", "inherited from parent acquisition", "intensity and visual evidence"))

    def test_a_circle_of_parents_ends(self):
        from lmproc.qc.consolidate import scored_ancestor
        self.assertIsNone(scored_ancestor("a", {"a": "b", "b": "a"}, set()))
        self.assertEqual(scored_ancestor("a", {"a": "b", "b": "c", "c": np.nan}, {"c"}), "c")

    def test_an_empty_list_of_excitation_lines_is_not_recorded(self):
        for items in (["IT-04"], list(qc_synth.GREEN)):
            for i in items:
                self.cell(schema.T03, i, "excitation", "[]")
            self.steps("intensity-flags", "intensity-report", "consolidate")
            t = self.table("treatment_flags.csv").set_index("item_id").loc["IT-04"]
            self.assertEqual(t.reference_excitation_match, "excitation not recorded")
            self.assertTrue(np.isnan(t.reference_excitation_match_fraction))

    def test_a_study_without_a_usable_reference_is_told_so(self):
        t = self.table(schema.T04)
        t["control_items"] = np.nan
        t.to_csv(os.path.join(self.qc, schema.T04), index=False)
        txt = self.steps("intensity-flags", rc=1)                                 # before: KeyError: 'group_id'
        self.assertIn("no image could be compared with a reference image", txt)
        self.assertNotIn("Traceback", txt)

    def test_one_fluorescence_channel_per_image(self):
        t = self.table(schema.T03)
        t.assign(em_class=t.em_class.replace({"red": "transmitted"})).to_csv(os.path.join(self.qc, schema.T03), index=False)
        self.steps("intensity-metrics", "intensity-flags", "intensity-report", "consolidate")
        f = self.flags()
        self.assertEqual((f.flag["IT-04"], f.flag["IT-05"]), ("above control", "not above control"))
        self.assertIn("ratio not evaluable", f.reason["IT-04"])


class TestChecksThatFailed(Base):
    LATER = ("consolidate", "review-select", "review-sheets", "avg-thumbnails", "avg-build", "avg-summary")

    def test_no_later_step_calls_a_failed_check_passed(self):
        self.steps("intensity-flags", "intensity-report", *self.LATER)
        p = os.path.join(self.qc, "intensity", "verification_summary.json")
        good = Path(p).read_text(encoding="utf8")
        for wrong in (dict(n_mismatch=2), dict(n_errors=1), dict(other_status={"no lmproc row": 3}), dict(n_items_compared=5, items_not_compared=["IT-04"])):
            Path(p).write_text(json.dumps({**json.loads(good), **wrong}), encoding="utf8")
            for step in self.LATER if "n_mismatch" in wrong else self.LATER[:1]:
                txt = self.steps(step, rc=1)                       # the record of intensity-report is that of the good tables
                self.assertIn("refused: the check of the measurements by intensity-metrics failed", txt)
                self.assertNotIn("hard checks passed", txt)
        self.assertIn("WARNING: the check of the measurements", self.steps("intensity-flags"))
        self.steps("intensity-report", rc=1)
        for step in self.LATER:
            self.assertIn("refused: intensity-report hard checks failed", self.steps(step, rc=1))

    def test_a_check_of_earlier_tables_is_not_taken(self):
        self.steps("intensity-flags", "intensity-report", "consolidate")
        self.cell("intensity/intensity_flags.csv", "IT-05", "flag", "above control")
        self.assertIn("refused: intensity_flags.csv changed after intensity-report checked it", self.steps("consolidate", rc=1))
        p = Path(self.qc, "intensity", "qa_checks.json")           # a record of 1.4.0 does not name the tables
        p.write_text(json.dumps({k: v for k, v in json.loads(p.read_text(encoding="utf8")).items() if k != "checked_tables"}), encoding="utf8")
        self.assertIn("does not say which tables were checked", self.steps("consolidate"))

    def test_flags_of_a_table_04_that_was_changed_are_refused(self):
        """KNOWN_ISSUES 477: a reference marked as not assessable after intensity-flags still set the threshold, beside a table that excluded it."""
        self.steps("intensity-flags", "intensity-report", *self.LATER)
        self.cell(schema.T04, "IT-05", "treatment", "construct-B")          # a name decides no flag: consolidate takes the one of now
        t = self.table(schema.T04)
        t.assign(expected_channels=pd.to_numeric(t.expected_channels).astype(float), remark="").to_csv(os.path.join(self.qc, schema.T04), index=False)      # 0 and 0.0
        self.steps("consolidate")
        self.assertEqual(self.table("treatment_flags.csv").set_index("item_id").treatment["IT-05"], "construct-B")
        tables = {n: Path(self.qc, n).read_bytes() for n in (schema.T03, schema.T04)}
        for name, item, column, value, said in ((schema.T04, "IT-03", "assessability", "not assessable: wrong tissue", "IT-03 in table 04, assessability: 'assessable' then, 'not assessable: wrong tissue' now"),
                                                (schema.T04, "IT-04", "control_items", "IT-01;IT-02", "IT-04 in table 04, control_items: 'IT-01;IT-02;IT-03' then, 'IT-01;IT-02' now"),
                                                (schema.T03, "IT-04", "exposure_s", 0.7, "IT-04 channel 0 in table 03, exposure_s: "),
                                                (schema.T04, "IT-05", "item_id", "IT-99", "IT-05 in table 04: gone; IT-99 in table 04: new")):
            self.cell(name, item, column, value)
            for step in self.LATER if column == "assessability" else self.LATER[1:2]:
                txt = self.steps(step, rc=1)
                self.assertIn("that decide the flags were changed after intensity-flags made them: ", txt)
                self.assertIn(said, txt)
            for n, b in tables.items():
                Path(self.qc, n).write_bytes(b)
        self.cell(schema.T04, "IT-03", "assessability", "not assessable: wrong tissue")
        self.steps("intensity-flags", "intensity-report", "consolidate")
        self.assertEqual(self.flags().control_items_used["IT-04"], "IT-01;IT-02")
        os.remove(os.path.join(self.qc, "intensity", "inputs_of_flags.csv"))                                     # flags of an earlier version
        self.assertIn("so it is not known whether tables 03 and 04 were changed after intensity-flags", self.steps("consolidate"))

    def test_a_table_saved_by_a_spreadsheet_is_the_same_table(self):
        """KNOWN_ISSUES 477: FALSE for False and fewer digits are no change; a changed origin of a reference without lifetimes is one."""
        from lmproc.qc import guards
        d = tempfile.mkdtemp(prefix="lmproc_qc_cells_")
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        def write(false="False", exposure="0.0333333333333333", parents=("", "", "X1", "X2"), more=()):
            rows = [dict(item_id=i, flim=f, flim_no_stored_decay=false, parent_item=p, unit_role="crop" if p else "independent observation",
                         reference_class="autofluorescence", assessability="assessable") for i, f, p in zip(("X1", "X2", "R1", "R2"), "nnyy", parents)]
            pd.DataFrame(rows + [dict(item_id=i, flim="n") for i in more]).to_csv(os.path.join(d, schema.T04), index=False)
            pd.DataFrame([dict(item_id=i, channel=0, exposure_s=exposure, em_class="green") for i in ("X1", "X2", "R1", "R2")]).to_csv(os.path.join(d, schema.T03), index=False)
        write()
        for step in guards.DECIDE:
            guards.write_inputs_of_flags(d, step, d)
            write("FALSE", "0.033333333", more=["X9"] if step == "flim-flags" else ())           # a new image that no FLIM image comes from
            self.assertEqual(guards.flags_of_other_tables(d, step, d), (None, None))
            write(exposure="0.034")
            self.assertEqual("exposure_s: '0.0333333' then, '0.034' now" in str(guards.flags_of_other_tables(d, step, d)[0]), step == "intensity-flags")
            write(parents=("", "X1", "X1", "X2"))                                                # R1 and R2 are of one acquisition now
            self.assertIn("X2 in table 04, parent_item: '' then, 'X1' now", guards.flags_of_other_tables(d, step, d)[0])
            write()
        dated = lambda date, name, tier: (pd.DataFrame([dict(item_id="R1", channel=c, acq_date=date, em_class=e, name=n) for c, e, n in ((0, "green", "GFP"), (1, None, name))]).to_csv(
            os.path.join(d, schema.T03), index=False), pd.DataFrame([dict(item_id="R1", flim="y", control_tier=tier)]).to_csv(os.path.join(d, schema.T04), index=False))
        for step in guards.DECIDE:                                                                # the same day, another transmitted-light name, other words behind the tier
            dated("2000-01-13", "Trans", "A: same day")
            guards.write_inputs_of_flags(d, step, d)
            for date in ("1/13/2000", "13.01.2000", "2000-1-13"):
                dated(date, "Brightfield", "A matched")
                self.assertEqual(guards.flags_of_other_tables(d, step, d), (None, None), date)
            dated("2000-01-14", "Trans", "B: same day")
            self.assertIn("then, ", guards.flags_of_other_tables(d, step, d)[0])

    def test_documents_of_flags_that_consolidate_has_not_joined_are_refused(self):
        """KNOWN_ISSUES 577: new intensity flags without a new consolidate gave documents with the old ones."""
        self.steps("intensity-flags", "intensity-report", "consolidate")
        self.steps("avg-thumbnails")
        self.cell(schema.T04, "IT-05", "control_items", "IT-01;IT-02")
        self.steps("intensity-flags", "intensity-report")
        for step in ("avg-thumbnails", "avg-build", "avg-summary"):
            self.assertIn("refused: intensity/intensity_flags.csv changed after consolidate joined them", self.steps(step, rc=1))
        self.steps("consolidate", "avg-thumbnails")
        p = Path(self.qc, "visual_review", "visual_review_unblinded.csv")          # saved again by a spreadsheet: the same cells
        p.write_bytes(p.read_bytes().replace(b"\n", b"\r\n") + b"\r\n")
        self.steps("avg-thumbnails")
        os.remove(os.path.join(self.qc, "inputs_of_consolidate.csv"))              # consolidated by an earlier version
        self.steps("avg-thumbnails")
        self.cell("treatment_flags.csv", "IT-05", "intensity_flag", "of before")
        self.assertIn("refused: intensity/intensity_flags.csv holds other flags than treatment_flags.csv", self.steps("avg-thumbnails", rc=1))

    def test_a_study_without_a_second_round_of_scores(self):
        """A small study can have no image left for it, and consolidate ended with a traceback."""
        self.steps("intensity-flags", "intensity-report")
        folder = os.path.join(self.qc, "visual_review")
        os.remove(os.path.join(folder, "visual_review_round2_unblinded.csv"))
        with open(os.path.join(folder, "visual_review_unblinded.csv"), "a", encoding="utf-8") as fh:
            fh.write(",,,\n,,,\n")                                                  # empty rows of a spreadsheet are no scores
        self.assertIn("note: no second round of scores", self.steps("consolidate"))
        os.remove(os.path.join(folder, "visual_review_unblinded.csv"))
        self.assertIn("refused: ", self.steps("consolidate", rc=1))

    def test_an_image_that_is_not_assessable_is_no_image_without_evidence(self):
        for column, value in (("control_items", ""), ("control_tier", "none")):                    # no reference, and no score that says something
            self.cell(schema.T04, "IT-05", column, value)
        for name in ("visual_review_unblinded.csv", "visual_review_round2_unblinded.csv"):
            if "IT-05" in set(self.table(f"visual_review/{name}").item_id):
                self.cell(f"visual_review/{name}", "IT-05", "visual_score", "U")
        self.steps("intensity-flags", "intensity-report", "consolidate", "avg-thumbnails", "avg-build")
        t = self.table("treatment_flags.csv").set_index("item_id")
        self.assertEqual(t.evidence_summary_posthoc["IT-05"], "not assessable")
        found = [p for p in Path(self.root).rglob("*AVG*.csv")]
        self.assertTrue(found, [str(p) for p in Path(self.root).rglob("*AVG*")])
        said = "\n".join(p.read_text(encoding="utf-8") for p in found)
        self.assertRegex(said, r"signal to reference median,not assessable,")
        self.assertEqual("no evidence (contrast class" in said, bool(t.evidence_summary_posthoc.str.startswith("no evidence").any()))

    def test_a_date_in_the_form_of_a_spreadsheet_is_named(self):
        """KNOWN_ISSUES 578: the / of 1/1/2000 made a folder of the name of a document."""
        self.assertNotIn("acq_date is not written as YYYY-MM-DD", self.steps("validate"))
        self.cell(schema.T04, "IT-05", "acq_date", "1/1/2000")
        self.assertIn("acq_date is not written as YYYY-MM-DD for 1 item(s) (a spreadsheet can write dates in another form): IT-05: 1/1/2000", self.steps("validate"))

    def test_missing_and_repeated_rows_are_found(self):
        self.steps("intensity-flags", "intensity-report")
        for name, change, what in (("per_image_channel_ratios.csv", lambda t: t[t.item_id != "IT-05"], "without a row: IT-05/"),
                                   ("per_image_channel_ratios.csv", lambda t: pd.concat([t, t.iloc[:1]]), "more than one row"),
                                   ("reference_leave_one_out.csv", lambda t: pd.concat([t, t.iloc[:1]]), "repeat a group")):
            p = Path(self.qc, "intensity", name)
            before = p.read_bytes()
            change(pd.read_csv(p)).to_csv(p, index=False)
            guards.write_inputs_of_flags(self.qc, "intensity-flags", str(p.parent))      # so that the report looks at the rows, not only at the change
            rc, txt = run("intensity-report", "--qc", self.qc, "--config", self.cfg)
            self.assertNotEqual(rc, 0, txt)
            self.assertIn(what, txt)
            p.write_bytes(before)


class TestConfiguration(unittest.TestCase):
    def config(self, text):
        d = tempfile.mkdtemp(prefix="lmproc_qc_config_")
        self.addCleanup(shutil.rmtree, d, True)
        p = os.path.join(d, "qc.yaml")
        Path(p).write_text(text, encoding="utf-8")
        return load_config(p)

    def test_placeholders_and_wrong_rules_are_refused(self):
        for text, named in (("averages: {footer_note: '<note>'}", "averages.footer_note"),
                            ("flim: {reference_rules: {'<treatment 1>': {mode: none}}}", "<treatment 1>"),
                            ("flim: {reference_rules: {dye: {mode: direct, exact: '<fluorophore row>'}}}", "dye.exact"),
                            ("flim: {reference_rules: {dye: {mode: direct, exct: x}}}", "dye.exct"),
                            ("flim: {reference_rules: {dye: {mode: dirct, exact: x}}}", "dye.mode"),
                            ("flim: {reference_rules: {dye: {mode: direct}}}", "dye.exact"),
                            ("flim: {reference_rules: {dye: {mode: substitute, exact: x}}}", "dye.prefix"),
                            ("flim: {reference_rules: {dye: {mode: [direct], exact: x}}}", "dye.mode"),
                            ("flim: {reference_rules: {dye: {mode: substitute, prefix: 488}}}", "dye.prefix"),
                            ("flim: {reference_rules: {dye: }}", "dye"),
                            ("flim: {reference_rules: {dye: {mode: none, context_prefix: x}}}", "dye.context_name")):
            with self.assertRaises(ConfigError, msg=text) as e:
                self.config(text)
            self.assertIn(named, str(e.exception))

    def test_right_rules_are_taken(self):
        rules = self.config("flim: {reference_rules: {a: {mode: direct, exact: x, label: 'n < 3'}, b: {mode: substitute, prefix: y}, c: {mode: none}}}")
        self.assertEqual(set(rules["flim"]["reference_rules"]), {"a", "b", "c"})


class TestHelpWithoutScipy(unittest.TestCase):
    def test_help_is_printed_and_the_step_names_the_package(self):
        """docs/INSTALL.md: the core is enough to print the help of every command."""
        code = ("import sys; sys.modules['scipy'] = None\n"            # `import scipy` then ends with ModuleNotFoundError
                "from lmproc.qc.cli import main\nsys.exit(main(sys.argv[1:]))")
        for argv, rc, part in ((["flim-flags", "--help"], 0, "usage:"), (["intensity-metrics", "--help"], 0, "usage:"),
                               (["flim-flags", "selftest"], 2, "improc-microscopy[qc]"), (["intensity-metrics", "--qc", "none"], 2, "improc-microscopy[qc]")):
            r = subprocess.run([sys.executable, "-c", code, *argv], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(r.returncode, rc, r.stderr)
            self.assertIn(part, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
