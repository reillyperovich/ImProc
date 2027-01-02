# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_names_in_any_spelling.py -- accents that are stored in two ways, letters beyond Latin-1 in a .lif, and folders that share one output folder.

macOS can store \u00fc as u and a mark. Both look the same on the screen, and the configuration must fit both (known issue 604). Public data do not hold such names,
so the files are made up.
How to run (repository root, environment-lmproc.yml, without Java)
    python -m unittest discover -s tests/lmproc -p test_names_in_any_spelling.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import json
import os
import sys
import tempfile
import unicodedata
import unittest

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(os.path.dirname(HERE))]
from lmproc import catalog as cat, cli, constructs, dedupe as dd, naming as nm  # noqa: E402
from lmproc.channels import COLOURED_TL  # noqa: E402

ONE, TWO = "Gr\u00fcn", unicodedata.normalize("NFD", "Gr\u00fcn")


class NamesAndZonesThatAreKept(unittest.TestCase):
    def test_no_image_gets_the_name_of_a_device_of_windows(self):
        """Known issue 666: nul.ome.tif cannot be made on Windows."""
        for stem in ("Con-", "(aux)", "nul", "COM1 ", "lpt9", "nul.1"):
            self.assertTrue(nm.no_name(nm.safe(stem)), stem)
            self.assertFalse(nm.no_name(nm.stand_in(stem)), stem)
        self.assertFalse(any(map(nm.no_name, ("control", "con_1", "auxin", "com10", "null_mutant"))))

    def test_the_catalogue_keeps_its_time_zone(self):
        """Known issue 667: a changed zone was named in the methods text although the folders had the days of the former one."""
        series = pd.DataFrame({cat.ZONE: ["Etc/UTC", "Etc/UTC"]})
        self.assertEqual([cat.other_zone(s, {"timezone": z}) for s, z in ((series, "Etc/UTC"), (series, "Asia/Tokyo"), (pd.DataFrame({"a": [1]}), "Asia/Tokyo"))], ["", "Etc/UTC", ""])


class Accents(unittest.TestCase):
    def test_every_comparison_with_the_configuration(self):
        for disk, config in ((ONE, TWO), (TWO, ONE)):
            with self.subTest(disk=disk):
                self.assertEqual(dd.make_excluder((), [config])(f"/a/{disk}"), f"exclude_dir_names:{disk}")
                self.assertTrue(dd.make_excluder([f"/a/{config}"])(f"/a/{disk}/b"))
                self.assertTrue(dd.make_excluder([f"/a/{config}"], mode="prefix")(f"/a/{disk}x"))
                rules = [{"match": f"(?i){config}", "label": "GFP"}, {"match": ".", "label": "control"}]
                self.assertEqual(constructs.match_rules(f"s/{disk} 1.czi", rules)[0], "GFP")
                self.assertEqual(cli._searches(pd.Series([f"/a/{disk}.czi", "/b.czi"]), config).tolist(), [True, False])
                order = dd.canonical_order([("/a/b/x.czi", 0), (f"/a/{disk}/x.czi", 0)], {"prefer": [f"/a/{config}"]})
                self.assertEqual(order[0][0], f"/a/{disk}/x.czi")
                self.assertEqual(dd.rank_of(f"/a/{disk}/x", [config])[0], 0)

    def test_two_folders_on_linux_stay_two(self):
        self.assertNotEqual(dd.norm_parts(f"/a/{ONE}"), dd.norm_parts(f"/a/{TWO}"))


class FoldersAndImages(unittest.TestCase):
    def rows(self, *given):
        out = [dict(action="convert", path=f"/s/{s}/{i}.czi", rel=f"{s}/{i}.czi", ext=".czi", series=0, name_session=s, out_folder=f, naming_status=st, channels="[]")
               for i, (s, f, st) in enumerate(given)]
        return pd.DataFrame(out)

    def said(self, rows, of=cat.say_shared_folders):
        lines = []
        of(rows, lines.append)
        return "".join(lines)

    def test_six_digits_that_are_no_date_stay(self):
        """Known issue 607."""
        for name, want in (("Patient 204531", "Patient_204531"), ("Patient 220831", "Patient"), ("Patient 310822", "Patient"), ("2022-08-22 Patient", "Patient"),
                           ("Patient 990231", "Patient_990231")):
            self.assertEqual(nm.propose_description(name, "Xx"), want)

    def test_two_samples_in_one_folder_are_named(self):
        self.assertIn("F <- L\u00e9a K, Lea K", self.said(self.rows(("L\u00e9a K", "F", "TODO"), ("Lea K", "F", "TODO"))))
        for one, two in (("20220822 GFP", "GFP_2022-08-22"), (ONE, TWO), ("a b", "a_b")):
            self.assertEqual(self.said(self.rows((one, "F", "TODO"), (two, "F", "TODO"))), "", one)
        self.assertEqual(self.said(self.rows(("L\u00e9a K", "F", "CONFIRMED"), ("Lea K", "F", "CONFIRMED"))), "")
        self.assertEqual(self.said(self.rows(("a", "F", "TODO"), ("b", "G", "TODO"))) + self.said(pd.DataFrame()), "")

    def test_a_coloured_channel_with_a_transmitted_name_is_named(self):
        rows = self.rows(("a", "F", "TODO")).assign(channels=json.dumps([{"name": "Phase", "rule": f"x;{COLOURED_TL}"}, {"name": "GFP", "rule": "y"}]))
        self.assertIn("0.czi (Phase)", self.said(rows, cat.say_coloured_transmitted))

    def test_the_name_in_a_lif(self):
        """Known issue 606: Bio-Formats gives A\u00f3dz for the first."""
        for row in (pd.Series({"name": "A\u00f3dz", "lif_name": "\u0141\u00f3dz"}), next(pd.DataFrame([{"name": "A\u00f3dz", "lif_name": "\u0141\u00f3dz"}]).itertuples())):
            self.assertEqual(cat.name_in_the_file(row), "\u0141\u00f3dz")
        for row in (pd.Series({"name": "a"}), pd.Series({"name": "a", "lif_name": float("nan")})):
            self.assertEqual(cat.name_in_the_file(row), "a")


if __name__ == "__main__":
    unittest.main()
