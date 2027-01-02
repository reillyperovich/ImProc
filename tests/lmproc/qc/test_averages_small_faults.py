# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Purpose : a test for one line of lmproc/qc/averages_build.py in which a small fault changed no result of the tests before: the line and
            the label "reference maximum" in the plot of the evidence classes. The test was seen to pass on the code as it is and to fail
            with the fault that its comment names.
Inputs  : none; the small study of test_averages_build is made up there.
Outputs : none outside a temporary folder.
Run     : cd tests/lmproc && PYTHONPATH=../..:.:qc python -m unittest test_averages_small_faults
Credit  : Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

HERE = Path(__file__).resolve().parent
for _p in (str(HERE.parents[2]), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import test_averages_build as tb  # noqa: E402
from lmproc.qc import averages_build as B  # noqa: E402


class ReferenceMaximum(tb.TestAveragedDocuments):
    def test_the_line_stands_at_the_brightest_reference(self):
        # fault: axhline(rvv.max(), ...) and annotate("reference maximum", (..., rvv.max()), ...) -> rvv.min() in both
        m = pd.read_csv(os.path.join(self.qc, "intensity", "per_image_channel_metrics.csv"))
        m = m[m.channel == 1].set_index(["item_id", "population"]).mask_popbg_mean
        right = [m[i, "all_voxels"] for i in tb.PLANES] + [m[i, "mip"] for i in tb.STACKS]     # as the flags compared them
        self.assertGreater(max(right), 1.01 * min(right))
        lines, labels, real = [], [], B.save

        def save(pdf, fig):
            for ax in fig.axes:
                if any(a.get_text() == "reference maximum" for a in ax.texts):
                    labels.extend(float(a.xy[1]) for a in ax.texts if a.get_text() == "reference maximum")
                    lines.extend(float(ln.get_ydata()[0]) for ln in ax.lines if ln.get_linestyle() == "--")
            real(pdf, fig)
        with mock.patch.object(B, "save", save):
            rc, said, _ = self.one(self.qc, "mixed")
        self.assertEqual(rc, 0, said)
        self.assertEqual((len(lines), len(labels)), (1, 1))
        self.assertAlmostEqual(lines[0], max(right), places=6)
        self.assertAlmostEqual(labels[0], max(right), places=6)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite([ReferenceMaximum("test_the_line_stands_at_the_brightest_reference")])


if __name__ == "__main__":
    unittest.main()
