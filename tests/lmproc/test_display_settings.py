# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_display_settings.py -- render.max_png_px and render.time_mode do what they say, or say why not.

What is tested (offline, no Java: projection and conversion record are written here)
    * an image that was converted with another render.max_png_px is named in a WARNING; one with the right factor is not;
    * render.time_mode: 'first' renders the first time point only; the PNGs keep their names and say what they show;
    * another value of render.time_mode is refused.
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc -p test_display_settings.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)

import test_display_groups as dg  # noqa: E402
from lmproc import cli  # noqa: E402
from lmproc import render as rd  # noqa: E402
from test_core_failure_reporting import VERSIONS, ns, write_catalog  # noqa: E402


class SizeOfThePngs(dg.Base):
    def test_a_changed_max_png_px_is_said(self):
        row = dg.write_series(self.out, "a", 4000.0)
        path = os.path.join(self.out, dg.FOLDER, "meta", "a.conversion.json")
        with open(path, encoding="utf8") as fh:
            rec = json.load(fh)
        rec["series_info"].update(size_x=64, size_y=48)
        rec["projection"] = {"bin_factor": 1}
        with open(path, "w", encoding="utf8") as fh:
            json.dump(rec, fh)
        wd = os.path.join(self.out, "_pipeline")
        write_catalog(wd, [row])
        for px, said in ((8192, False), (64, False), (63, True)):
            logs, cfg = [], dict(dg.render_cfg(max_png_px=px), output_root=self.out, work_dir=wd)
            self.assertEqual(cli.run_steps(ns(), cfg, wd, ["render"], VERSIONS, logs.append)["render"], 0)
            hit = [x for x in logs if "render.max_png_px" in x]
            self.assertEqual(len(hit), said, (px, logs))
        self.assertIn(f"{dg.FOLDER}/a", hit[0])

    def test_the_factor_that_is_asked_for(self):
        def other(x, y, f, px):
            return rd.averaged_otherwise({"series_info": {"size_x": x, "size_y": y}, "projection": {"bin_factor": f}}, px)
        self.assertEqual([other(100, 50, 2, 50), other(100, 50, 2, 60), other(100, 50, 2, 100), other(100, 50, 1, 60)],
                         [False, False, True, True])
        self.assertFalse(rd.averaged_otherwise({}, 100))                          # nothing recorded: nothing said
        self.assertFalse(rd.averaged_otherwise({"series_info": {"size_x": 9, "size_y": 9}}, None))


class TimeMode(dg.Base):
    def test_first_leaves_out_the_maximum_over_time(self):
        row = dg.write_series(self.out, "a", 4000.0, tmax=True)
        both, _ = self.render(row, dg.render_cfg())
        first, _ = self.render(row, dg.render_cfg(time_mode="first"))
        self.assertEqual([r["variant"] for r in first], [r["variant"] for r in both if r["variant"].endswith("__t0")])
        self.assertEqual({r["projection"] for r in first}, {"MIP over Z, first time point"})
        self.assertTrue([r for r in both if r["variant"].endswith("__Tmax")])

    def test_a_member_of_a_group_whose_reference_has_one_time_point(self):
        rows = self.series(control={"tmax": True})
        cfg = dg.render_cfg(time_mode="first", display_groups={"g": {"members": [dg.S, dg.C], "reference": dg.S}})
        plans = rd.plan_display_groups(cfg["render"]["display_groups"], rows, cfg["render"])
        pngs, skipped = self.render(rows[dg.C], cfg, plans[dg.C])
        self.assertTrue(pngs and all(r["variant"].endswith("__t0") for r in pngs))
        self.assertEqual(skipped, [])

    def test_another_value_is_refused(self):
        from test_cli_strict import filled
        cfg = filled(self.tmp)
        for value, right in (("first", True), ("first_and_max", True), (None, True), ("max", False), (["first"], False)):
            cfg["render"]["time_mode"] = value
            with self.subTest(value=value):
                if right:
                    cli.check_config(cfg, dg.REPO)
                else:
                    with self.assertRaisesRegex(cli.ConfigError, "render.time_mode"):
                        cli.check_config(cfg, dg.REPO)


if __name__ == "__main__":
    unittest.main()
