# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests that the FLIM documents and report text say what the fitted lifetimes are (changed after 1.1.0, planned as
1.2.0).

Purpose
    The instrument response of the own decay fits is modelled (Gaussian or EMG fitted to the sample decay), not
    measured, and the fitted lifetimes are screening estimates that carry a quality flag. These tests keep that
    statement in lmproc.flim.INTERPRETATION, in the three documents that describe the FLIM analysis, and in the
    three places of analyse_lif_flim that write it (fit caption, fits table notes, summary JSON). No test runs
    analyse_lif_flim end to end (it needs a .lif with FLIM data), so the last check reads the function's source.
Inputs
    the module lmproc.flim and the documents docs/lmproc/FLIM_METHODS.md, lmproc/README.md, README.md
How to run
    python -m unittest discover -s tests/lmproc
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import inspect
import os
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)
from lmproc import flim as F  # noqa: E402


class FlimInterpretation(unittest.TestCase):
    def test_statement(self):
        text = F.INTERPRETATION
        for words in ("screening estimates", "modelled, not measured", "no reference dye", "quality flag"):
            self.assertIn(words, text)

    def test_documents_say_it(self):
        for rel in ("docs/lmproc/FLIM_METHODS.md", "lmproc/README.md", "README.md"):
            with self.subTest(document=rel):
                with open(os.path.join(REPO, rel), encoding="utf-8") as fh:
                    text = " ".join(fh.read().split())            # line breaks do not matter
                self.assertIn("screening estimates", text)
                self.assertRegex(text, r"modelled[^.]*not measured")
                self.assertIn("quality flag", text)

    def test_report_text_carries_it(self):
        src = inspect.getsource(F.analyse_lif_flim)
        self.assertIn("{INTERPRETATION}. Own IRF-reconvolution", src)            # fit caption
        self.assertIn("column 'selected'; {INTERPRETATION}", src)                 # notes of the fits table
        self.assertIn('summary["interpretation"] = INTERPRETATION', src)          # <base>__flim_summary.json


if __name__ == "__main__":
    unittest.main()
