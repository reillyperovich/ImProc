# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/qc/test_published_promises_references.py -- three more sentences of the public documents of lmproc.qc that had no test.

Each test gives the sentence word for word, and the document it stands in. The tests hold the program to the sentence: when one of
them fails, the program is to be put right, not the test. The archive is the self-made one of qc_synth.py (no microscope file, no
network, no Java).

What is tested
    a positive control in the list of references    METHODS.md, section 2
    a plotted value that differs from the flag's   METHODS.md, section 8
    the tables that the study wrote                INPUT_SCHEMA.md
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc -p test_published_promises_references.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import hashlib
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for _p in (str(ROOT), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import test_tables_and_counts as tables  # noqa: E402
from lmproc.qc import averages_build  # noqa: E402

T04 = "04_control_assignment.csv"
ALL = ("validate", "intensity-metrics", "dup-hash", "intensity-flags", "intensity-report", "review-select", "review-sheets", "consolidate",
       "avg-thumbnails", "avg-build", "avg-summary")


class TestReferences(tables.Base):
    def test_a_positive_control_named_as_a_reference_stops_the_study(self):
        """METHODS.md, section 2: "Positive controls are evaluated like treated images and are never used as references." The positive
        control IT-06 is written into the references of IT-04: no table of results is made from it, and every step says why."""
        refs = self.table(T04).set_index("item_id").control_items["IT-04"]
        self.assertNotIn("IT-06", refs)
        self.cell(T04, "IT-04", "control_items", refs + ";IT-06")
        self.assertIn("used in control_items but have no reference class: IT-06", self.steps("validate"))
        self.steps("intensity-flags")
        if "IT-06" in self.flags().control_items_used["IT-04"].split(";"):
            self.assertIn("n_positive_controls_used_as_reference", self.steps("intensity-report", rc=1))
            for step in tables.TestChecksThatFailed.LATER:
                said = self.steps(step, rc=1)
                self.assertIn("refused: intensity-report hard checks failed", said)
                self.assertIn("n_positive_controls_used_as_reference", said)
            self.assertFalse(os.path.exists(os.path.join(self.qc, "treatment_flags.csv")))

    def test_a_plotted_value_that_differs_stops_the_averages(self):
        """METHODS.md, section 8: "`verify_against_flags()` stops the step if a plotted value differs from the value the flag was
        computed from". One value in 10,000 off, of a treated image and then of a reference."""
        self.steps("intensity-flags", "intensity-report", "consolidate", "avg-thumbnails")
        real = averages_build.exp_signal
        for item, named in (("IT-04", "IT-04"), ("IT-0", "IT-04, IT-05, IT-06")):       # of one image; of all, and so of the references

            def off(q, *a, **k):
                value, *rest = real(q, *a, **k)
                return (value * 1.0001 if str(q).startswith(item) else value, *rest)
            with mock.patch.object(averages_build, "exp_signal", off):
                said = self.steps("avg-build", rc=1)
            self.assertIn("self-check failed: the plotted signal is not the quantity the flags were computed from: " + named, said)
            self.assertEqual(list(Path(self.d).rglob("*.pdf")) + list(Path(self.root).rglob("*analysis_AVG*/*.pdf")), [])
        self.assertIn("3/3 image values and 3/3 reference maxima equal", self.steps("avg-build"))


class TestInputTables(tables.Base):
    def test_the_steps_never_change_them(self):
        """INPUT_SCHEMA.md: "The steps use them as given and never change them (except `dup-apply`, which applies the study's duplicate
        decisions)." Every file that is there before the first step has the same bytes after the last one, the images included."""
        def digests():
            return {p: hashlib.sha256(p.read_bytes()).hexdigest() for top in (self.qc, self.root) for p in sorted(Path(top).rglob("*")) if p.is_file()}
        made = os.path.join(self.qc, "intensity")                  # what intensity-metrics of setUpClass wrote is no input table
        given = {p: d for p, d in digests().items() if made not in str(p) and not p.name.startswith("improc_manifest")}
        names = {p.name for p in given}
        self.assertLessEqual({"01_sheet_catalogue_reconciliation.csv", "03_acquisition_settings_per_channel.csv", T04, "visual_review_unblinded.csv"}, names)
        self.assertGreaterEqual(sum(n.endswith(".ome.tif") for n in names), 6)
        for step in ALL:
            if step == "dup-hash":
                code, said = tables.run(step, "--qc", self.qc, "--root", self.root)
                self.assertEqual(code, 0, said)
            else:
                self.steps(step)
            now = digests()
            self.assertEqual({str(p): now.get(p) for p in given}, {str(p): d for p, d in given.items()}, step)
        self.assertGreater(len(now), len(given))
        self.assertEqual(len(pd.read_csv(os.path.join(self.qc, "treatment_flags.csv"))), 6)


if __name__ == "__main__":
    unittest.main(verbosity=2)
