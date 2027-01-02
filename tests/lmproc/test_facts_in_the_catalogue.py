# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_facts_in_the_catalogue.py -- what a file states of its channels and its date reaches the catalogue (UPGRADING, entries 408, 410 and 411).

test_what_the_file_states.py tests the functions. Here `catalog` opens the file with Bio-Formats, so that a call that is missing there is noticed.

What is tested (made-up files)
    test_display_colour     an .ims whose channel is called Ch1-T1 and has the colour green: fluorescence, green; with the name GFP the name decides
    test_date_and_camera    a file with the ending .nd2 and the channels Blue, Green and Red, and what lmproc.nd2_facts says of it: date in the row, role RGB
How to run (repository root, environment-lmproc.yml, with Java)
    python -m unittest discover -s tests/lmproc -p test_facts_in_the_catalogue.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
import pandas as pd
import tifffile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(os.path.dirname(HERE))]
import test_core_failure_reporting as core  # noqa: E402
from lmproc import catalog as cat  # noqa: E402
from lmproc.nd2_facts import AGREES  # noqa: E402


class InTheCatalogue(unittest.TestCase):
    def setUp(self):
        if core.java_missing():
            self.skipTest(core.java_missing())
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = t.name

    def row(self, path):
        name = os.path.basename(path)
        rows, _ = cat.probe_file(pd.Series(dict(path=path, name=name, ext=os.path.splitext(name)[1])), {})
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_display_colour(self):
        import h5py
        from test_second_decoder_ims import ConvertAnIms, text_attr
        for name, colour, want in (("Ch1-T1", "0.000 1.000 0.000", ("FL", "green", "no-rule-matched;display colour of the file #00FF00")), ("Ch1-T1", "1.000 1.000 1.000", ("UNKNOWN", None, "no-rule-matched")),
                                   ("DAPI", "0.000 1.000 0.000", ("FL", "blue", None))):
            with self.subTest(name=name, colour=colour):
                p = os.path.join(self.tmp, "a.ims")
                ConvertAnIms.whole_ims(p, "um", 0.5)
                with h5py.File(p, "r+") as f:
                    f["DataSetInfo/Channel 0"].attrs["Name"], f["DataSetInfo/Channel 0"].attrs["Color"] = text_attr(name), text_attr(colour)
                c, = json.loads(self.row(p)["channels"])
                self.assertEqual((c["role"], c["colour"]), want[:2], c)
                if want[2]:
                    self.assertEqual(c["rule"], want[2])

    def test_date_and_camera(self):
        p = os.path.join(self.tmp, "a.nd2")
        tifffile.imwrite(p, np.arange(3 * 16 * 24, dtype=np.uint16).reshape(3, 16, 24), photometric="minisblack", ome=True,
                         metadata={"axes": "CYX", "Channel": {"Name": ["Blue", "Green", "Red"]}})
        for camera, date, roles in ((True, "2026-04-13T16:49:36.000", {"RGB"}), (False, "", {"UNKNOWN"})):
            facts = {"acquisition_utc": date, "acquisition_local": "", "acquisition_check": AGREES, "colour_camera": camera}
            with self.subTest(camera=camera), mock.patch.object(cat, "nd2_facts", return_value=facts) as asked:
                row = self.row(p)
                asked.assert_called_once_with(p)
                self.assertEqual({c["role"] for c in json.loads(row["channels"])}, roles)
                self.assertEqual(json.loads(row["enrich"] or "{}").get("acquisition_utc", ""), date)


if __name__ == "__main__":
    unittest.main()
