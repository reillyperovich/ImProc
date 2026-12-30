# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_channel_names.py -- channel names that hold a fluorophore and also a word for transmitted light.

What is tested (offline, no Java, synthetic images)
    * the role by the name: a name that can be both is UNKNOWN; names of transmitted light and of fluorescence keep their role;
    * the PNGs of an image that 1.4.0 converted with the role TL for such a name: grey only, in no merge.
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc -p test_channel_names.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)

import test_display_groups as dg  # noqa: E402
from lmproc import channels as ch  # noqa: E402


class Names(unittest.TestCase):
    def roles(self, names):
        return {n: ch.classify_name(n)[:2] for n in names}

    def test_a_name_that_can_be_both_is_unknown(self):
        names = ["GFP trans-Golgi", "PH-GFP", "Phase mCherry", "TL DAPI", "GFP Trans"]
        self.assertEqual(self.roles(names), dict.fromkeys(names, ("UNKNOWN", None)))
        self.assertIn("gfp", ch.classify_name("PH-GFP")[2])                # the rule names both patterns

    def test_ph_of_acidity_is_no_phase_contrast(self):
        self.assertEqual(self.roles(["pH-sensor", "pH 7.4 GFP"]), {"pH-sensor": ("UNKNOWN", None), "pH 7.4 GFP": ("FL", "green")})

    def test_names_of_one_meaning_keep_their_role(self):
        tl = ["DIC", "DIC SD", "BF", "BF_Mono", "TL", "TL Brightfield", "Trans", "Trans PMT", "GFP Trans PMT", "Transmitted Light", "Phase",
              "Phase Contrast", "PH", "Ph2", "ph1"]
        self.assertEqual(self.roles(tl), dict.fromkeys(tl, ("TL", "grey")))
        self.assertEqual(ch.classify_name("DIC SD")[2], f"name~/{ch.NAME_RULES[0][0]}/")
        self.assertEqual(self.roles(["GFP SD", "mCherry", "Cy5"]),
                         {"GFP SD": ("FL", "green"), "mCherry": ("FL", "red"), "Cy5": ("FL", "magenta")})

    def test_the_names_that_zen_gives_to_alexa_dyes(self):
        """Known issue 286: such a channel was drawn in grey only and was in no merge."""
        for colour, numbers in (("green", (488,)), ("red", (546, 555, 568, 594)), ("magenta", (633, 647, 660)), ("blue", (405,))):
            names = [form.format(n) for n in numbers for form in ("AF{}", "AF {}", "af-{}", "AF{}-T1", "Track_AF{}", "AlexaFluor{}", "Alexa Fluor {}")]
            self.assertEqual(self.roles(names), dict.fromkeys(names, ("FL", colour)))
        names = ["AF", "AF350", "leaf488", "decaf 647"]
        self.assertEqual(self.roles(names), dict.fromkeys(names, ("UNKNOWN", None)))


class EarlierConversion(dg.Base):
    def test_a_name_that_no_rule_knew_is_in_the_merge_without_a_new_conversion(self):
        chans = [dict(index=0, name="AF488", role="UNKNOWN", colour=None, rule="no-rule-matched"),
                 dict(index=1, name="AF594", role="UNKNOWN", colour=None, rule="no-rule-matched;name-from-vendor"),
                 dict(index=2, name="xyz", role="UNKNOWN", colour=None, rule="no-rule-matched")]
        pngs, _ = self.render(dg.write_series(self.out, "a", 4000.0, channels=chans), dg.render_cfg())
        self.assertEqual({(r["name"], r["role"]) for r in pngs}, {("AF488", "FL"), ("AF594", "FL"), ("xyz", "UNKNOWN")})
        self.assertEqual({r["name"] for r in pngs if r["variant"] == "merge_noTL"}, {"AF488", "AF594"})

    def test_the_pngs_of_an_archive_of_1_4_0(self):
        tl = f"name~/{ch.NAME_RULES[0][0]}/"
        chans = [dict(index=0, name="GFP trans-Golgi", role="TL", colour="grey", rule=tl),
                 dict(index=1, name="mCherry", role="FL", colour="red", rule="name~/x/"),
                 dict(index=2, name="DIC", role="TL", colour="grey", rule=tl)]
        row = dg.write_series(self.out, "a", 4000.0, channels=chans)
        pngs, _ = self.render(row, dg.render_cfg())
        roles = {(r["name"], r["role"]) for r in pngs}
        self.assertEqual(roles, {("GFP trans-Golgi", "UNKNOWN"), ("mCherry", "FL"), ("DIC", "TL")})
        self.assertEqual({r["variant"] for r in pngs if r["name"] == "GFP trans-Golgi"}, {"ch00_GFP_trans-Golgi_grey"})
        self.assertEqual({r["name"] for r in pngs if r["variant"] == "merge_all"}, {"mCherry", "DIC"})


if __name__ == "__main__":
    unittest.main()
