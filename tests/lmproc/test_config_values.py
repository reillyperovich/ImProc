# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""The values of a run configuration (KNOWN_ISSUES 183): a key inside a list, a value of the wrong type, a word that no step
knows, the file named in analysis_config, a file that is not UTF-8, and settings that had no effect are refused with exit
code 2 before anything starts; the template and its examples pass; finished figures that were made with other settings are
named. Synthetic values only; no Java.

    python -m unittest discover -s tests/lmproc -p test_config_values.py -v      (repository root)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import copy
import datetime as dt
import io
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)
from lmproc import analysis as an  # noqa: E402
from lmproc import channels, cli, config_values, constructs, flim, scalebar  # noqa: E402

TEMPLATE = os.path.join(REPO, "config", "lmproc", "pipeline.example.yaml")


class Case(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = t.name
        with open(TEMPLATE, encoding="utf8") as fh:
            self.cfg = yaml.safe_load(fh)
        j = os.path.join
        self.cfg.update(sources=[j(self.tmp, "src")], output_root=j(self.tmp, "out"), work_dir=j(self.tmp, "work"),
                        config_dir=j(self.tmp, "cfg"), timezone="Etc/GMT+8")

    def changed(self, key, value):
        """The filled-in template with one key (dotted; created when it is not there) set to value."""
        c = copy.deepcopy(self.cfg)
        at = c
        *path, last = key.split(".")
        for k in path:
            at = at.setdefault(k, {})
        at[last] = value
        return c

    def refused(self, cfg, *said):
        with self.assertRaises(cli.ConfigError) as e:
            cli.check_config(cfg, REPO)
        for x in said:
            self.assertIn(x, str(e.exception))
        return str(e.exception)

    def main(self, data: bytes):
        p = os.path.join(self.tmp, "pipeline.yaml")
        with open(p, "wb") as fh:
            fh.write(data)
        with contextlib.redirect_stderr(io.StringIO()) as err:
            code = cli.main(["--config", p, "--steps", "report"])
        self.assertFalse(os.path.exists(self.cfg["work_dir"]))
        return code, err.getvalue()


class TestKeysInsideLists(Case):
    def test_misspelt_keys_of_windows_rules_and_ranks(self):
        rule = {"match": "(?i)genex", "label": "GeneX1", "fp_channel": "green"}
        for windows, key in (([{"name": "v2", "strat": "2099-01-01", "end": None, "label": "GeneX2"}], "constructs.windows[0].strat"),
                             ([{"name": "a", "rules": [rule]}, {"name": "b", "rules": [dict(rule, fp_chanel="red")]}],
                              "constructs.windows[1].rules[0].fp_chanel")):
            self.refused(self.changed("constructs.windows", windows), f"'{key}' is not a known key")
        self.refused(self.changed("duplicates.rank_patterns", [{"nam": "x", "regex": "x"}]), "'duplicates.rank_patterns[0].nam'")

    def test_the_example_of_the_template_passes(self):
        """The commented example of constructs, with the comment signs taken away; both ways to write a date."""
        with open(TEMPLATE, encoding="utf8") as fh:
            text = fh.read()
        block = re.search(r"  # primary_label_prefixes: \['GeneX'\]\n(  #.*\n)+", text).group(0)
        c = yaml.safe_load("constructs:\n" + re.sub(r"(?m)^  # ", "  ", block))["constructs"]
        self.assertEqual(len(c["windows"]), 3)
        self.cfg["constructs"].update(c)
        self.cfg["duplicates"]["rank_patterns"] = [{"name": "dated", "regex": r"(?i)/\d{1,2}_20\d{2}"}, "archive"]
        cli.check_config(self.cfg, REPO)
        c["windows"][0]["end"] = c["windows"][1]["start"] = dt.date(2030, 1, 1)      # YAML without quotes
        cli.check_config(self.cfg, REPO)

    def test_dates_words_and_expressions_of_a_window(self):
        def w(**k):
            return self.changed("constructs.windows", [dict({"name": "a", "label": "x"}, **k)])
        self.refused(w(start="1/5/2030"), "windows[0].start", "2030-01-05")
        self.refused(w(start=dt.datetime(2030, 1, 5, 12)), "windows[0].start")
        self.refused(w(start="2030-02-01", end="2030-01-01"), "before it starts")
        self.refused(w(fp_channel="Green"), "windows[0].fp_channel", "green")
        self.refused(w(rules=[{"match": "(", "label": "x"}]), "rules[0].match")
        self.refused(w(rules=[{"match": "x"}]), "rules[0].label")
        self.refused(self.changed("constructs.windows", ["v1"]), "constructs.windows[0]")

    def test_windows_with_a_no_match_label_need_names_of_their_own(self):
        """catalog looks for the no_match_label by the name of the window: the last window with that name gave it."""
        two = [{"start": None, "end": "2030-01-01", "rules": [], "no_match_label": "stain 1"},
               {"start": "2030-01-01", "end": None, "rules": [], "no_match_label": "stain 2"}]
        self.refused(self.changed("constructs.windows", two), "2 windows with the name ''")
        self.refused(self.changed("constructs.windows", [dict(w, name="v") for w in two]), "2 windows with the name 'v'")
        cli.check_config(self.changed("constructs.windows", [dict(w, name=n) for w, n in zip(two, "ab")]), REPO)
        cli.check_config(self.changed("constructs.windows", [dict(w, name="v", no_match_label=None) for w in two]), REPO)

    def test_no_window_below_the_key(self):
        """All windows commented out leaves `windows:` alone, which is null: catalog ended in a TypeError."""
        cfg = self.changed("constructs.windows", None)
        cli.check_config(cfg, REPO)
        none, empty = (constructs.construct_label("s/a.lif", dt.date(2030, 1, 5), dict(cfg["constructs"], windows=w)) for w in (None, []))
        self.assertEqual(none, empty)

    def test_the_colours_of_a_merge(self):
        """With a colour that no channel can have, the merge was missing for every image, and only png_skipped.csv said so."""
        for value in ({"colours": ["gren", "red"]}, {"colours": ["Green", "red"]}, {"colours": []}, {}, None):
            with self.subTest(value=value):
                self.refused(self.changed("render.merges.green_red", value), "'render.merges.green_red")
        self.refused(self.changed("render.merges", None), "'render.merges'")
        cli.check_config(self.changed("render.merges.green_red", {"colours": ["cyan", "yellow"]}), REPO)
        cli.check_config(self.changed("render.merges", {}), REPO)

    def test_the_colours_are_those_of_the_channels(self):
        known = {c for _, _, c in channels.NAME_RULES} | set(channels.LUT_COLOURS.values())
        self.assertEqual(known, set(config_values.COLOURS))


class TestTypesAndWords(Case):
    def test_words(self):
        for key, value in (("undated.action", "Hold"), ("undated.action", None), ("include_classes", ["Raw"]), ("exclude_match", "prefx"),
                           ("duplicates.same_rel_path", "Flag"), ("tiff.compression", "lzw"), ("render.time_mode", "all"),
                           ("render.scale_bar.position", "top-left"), ("analysis.intensity.projection", "z_and_T"),
                           ("analysis.intensity.background.camera.method", "percentile"), ("analysis.flim.fit.source", "PTU"),
                           ("analysis.flim.fit.irf_models", ["gauss"]), ("analysis.flim.fit.criterion", "aci"),
                           ("analysis.flim.phasor.harmonic", 2)):
            with self.subTest(key=key):
                self.refused(self.changed(key, value), f"'{key}'")

    def test_types(self):
        for key, value in (("sources", "/data"), ("sources", []), ("deconvolved_suffixes", "_deconv"), ("deconvolved_suffixes", None),
                           ("deconvolved_suffixes", ["_deconv", ""]), ("exclude_paths", "/data/_temp"), ("exclude_dir_names", [2024]),
                           ("second_decoder", False), ("second_decoder.enabled", "false"), ("second_decoder.enabled", None),
                           ("render", None), ("tiff.zlib_level", "6"), ("jvm_heap", 4), ("analysis", "on"), ("convert", "refuse"),
                           ("analysis.flim.fit.rel_tol", "1e-9"), ("render.fl_percentiles", [99.99, 1]), ("render.tl_percentiles", [0.5]),
                           ("render.scale_bar.allowed_mantissas", []), ("render.scale_bar.allowed_mantissas", [0]),
                           ("render.max_png_px", None), ("render.max_png_px", 0), ("render.max_png_px", 700.5), ("render.scale_bar.bar_rgb", [300, 0, 0]),
                           ("render.scale_bar.outline_rgb", [255, 255]), ("render.scale_bar.font_path", "/no/such/font.ttf"),
                           ("analysis.flim.fit.tau_bounds_ns", [50.0, 0.01]), ("analysis.flim.fit.chi2_red_range", [1.5, 0.8]),
                           ("render.merges.green_red.colours", "green"), ("session_containers", ["("]), ("naming.organisms", {"Ab": "ab"}),
                           ("cs_projection.suffix_regex", "("), ("cs_projection.suffix_regex", None), ("lasx_derived.name_patterns", None)):
            with self.subTest(key=key, value=value):
                self.refused(self.changed(key, value), f"'{key}")

    def test_numbers_of_the_scale_bar(self):
        """Known issue 278: a fraction of 0 gave every image the shortest bar that is allowed, a per cent number was taken as a fraction, and a key
        without a value switched the bars off or ended the picture with a TypeError."""
        for key, value in (("target_fraction", 0), ("target_fraction", 15), ("target_fraction", -0.1), ("max_fraction", 30), ("max_fraction", 0),
                           ("min_px", 0), ("thickness_fraction", 1.2), ("thickness_fraction", -1), ("min_thickness_px", 0), ("margin_fraction", 3),
                           ("min_margin_px", -1), ("outline_fraction", -1), ("label_height_fraction", 3.5), ("min_label_px", 0),
                           ("target_fraction", float("nan")), ("anisotropy_tolerance", -1), ("enabled", None), ("label", None)):
            with self.subTest(key=key, value=value):
                self.refused(self.changed(f"render.scale_bar.{key}", value), f"'render.scale_bar.{key}'")
        for key, value in (("target_fraction", 0.5), ("target_fraction", 1), ("min_margin_px", 0), ("margin_fraction", 0), ("min_px", 1.0), ("target_fraction", None)):
            with self.subTest(key=key, value=value):                      # above max_fraction: the longest bar that is allowed
                cli.check_config(self.changed(f"render.scale_bar.{key}", value), REPO)

    def test_a_scale_bar_key_without_a_value_has_its_default(self):
        for key in scalebar.DEFAULTS:
            with self.subTest(key):
                self.assertEqual(scalebar.settings({"scale_bar": {key: None}}), scalebar.DEFAULTS)

    def test_a_font_without_digits_is_not_used(self):
        import matplotlib
        own = os.path.join(os.path.dirname(matplotlib.__file__), "mpl-data", "fonts", "ttf", "DejaVuSansMono.ttf")
        sb = scalebar.settings({"scale_bar": {"font_path": own}})
        self.assertEqual(scalebar.label_font(sb, 20)[1], "DejaVuSansMono.ttf")
        real = scalebar.has_glyph
        with mock.patch.object(scalebar, "has_glyph", lambda f, ch: real(f, ch) and not (ch == "7" and "Mono" in f.getname()[0])):
            self.assertEqual(scalebar.label_font(sb, 20)[1], "DejaVuSans.ttf")

    def test_values_that_the_steps_know_pass(self):
        for key, value in (("undated.action", "convert"), ("include_classes", ["raw"]), ("include_classes", None), ("exclude_paths", None),
                           ("exclude_paths", [""]), ("exclude_reasons", None), ("analysis", None), ("analysis.flim", None),
                           ("analysis.flim.fit.satellite", True), ("analysis.flim.fit.satellite", "off"), ("render.max_png_px", 4096.0),
                           ("analysis.flim.fit.criterion", "BIC"), ("analysis.flim.phasor.harmonic", 1), ("missing_pixel_note", None),
                           ("naming.organisms", {"Ab": ["ab", 12], "Cd": None}), ("second_decoder.enabled", False)):
            with self.subTest(key=key, value=value):
                cli.check_config(self.changed(key, value), REPO)

    def test_timezone(self):
        self.refused(self.changed("timezone", "Etc/UCT+99"), "'timezone'", "tz database")
        self.refused(self.changed("timezone", None), "'timezone'")
        for key in ("timezone", "sources", "deconvolved_suffixes"):
            c = copy.deepcopy(self.cfg)
            del c[key]
            self.refused(c, f"'{key}' is missing")

    def test_every_word_is_a_key_of_the_template_or_of_the_blocks(self):
        tree = cli.allowed_keys(REPO)
        for key in (*config_values.WORDS, *config_values.LIST_WORDS, *config_values.TEXT_LISTS, *config_values.PATTERN_LISTS, *config_values.RANGES):
            at = tree
            for k in key.split("."):
                self.assertIn(k, at, key)
                at = at[k]
            if key in config_values.WORDS:                                      # the default is one of the words
                self.assertIn(at, config_values.WORDS[key], key)

    def test_exit_code_2_and_nothing_starts(self):
        code, err = self.main(yaml.safe_dump(self.changed("undated.action", "Hold")).encode("utf8"))
        self.assertEqual(code, 2)
        self.assertIn("'undated.action' is 'Hold'; valid values: hold, convert", err)

    def test_other_encodings(self):
        text = yaml.safe_dump(self.changed("missing_pixel_note", "caf\u00e9"), allow_unicode=True)
        for enc in ("cp1252", "utf-16"):
            code, err = self.main(text.encode(enc))
            self.assertEqual(code, 2)
            self.assertIn("save the file with the encoding UTF-8", err)

    def test_other_encodings_in_lmproc_qc(self):
        from lmproc.qc import config as qc
        p = os.path.join(self.tmp, "qc.yaml")
        with open(p, "wb") as fh:
            fh.write("study: caf\u00e9".encode("cp1252"))
        with self.assertRaises(qc.ConfigError) as e:
            qc.load_config(p)
        self.assertIn("UTF-8", str(e.exception))

    def test_the_tools_refuse_an_input_that_they_cannot_read(self):
        from lmproc.tools import crosscheck_lif, qa_full_run
        p = os.path.join(self.tmp, "faulty.yaml")
        for data, said in ((None, "No such file"), ("work_dir: 'é'".encode("cp1252"), "UTF-8"), (b"work_dir: [", "not valid YAML"),
                           (b"sources: []", "no work_dir")):
            if data is not None:
                with open(p, "wb") as fh:
                    fh.write(data)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(qa_full_run.main(["--config", p]), 2)
            self.assertIn(said, err.getvalue())
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(crosscheck_lif.main(["--catalog", os.path.join(self.tmp, "gone.csv"), "--out", os.path.join(self.tmp, "o.csv")]), 2)
        self.assertIn("gone.csv", err.getvalue())


class TestAnalysisConfig(Case):
    def block(self, content, name="my_analysis.yaml"):
        p = os.path.join(self.tmp, name)
        with open(p, "w", encoding="utf8") as fh:
            yaml.safe_dump(content, fh)
        return self.changed("analysis_config", p)

    def test_a_good_file_is_used(self):
        c = self.block({"analysis": {"figure_panel_max_px": 1025, "flim": {"display": {"dpi": 200}}}})
        cli.check_config(c, REPO)
        self.assertEqual(an.settings(c, REPO)["figure_panel_max_px"], 1025)
        cli.check_config(self.changed("analysis_config", "config/lmproc/blocks/analysis.yaml"), REPO)

    def test_a_wrong_path(self):
        c = self.changed("analysis_config", os.path.join(self.tmp, "my_analysis.yaml"))
        self.refused(c, "'analysis_config'", "there is no such file")
        with self.assertRaises(OSError):                     # gone after the run began: not the default parameters
            an.settings(c, REPO)
        self.refused(self.changed("analysis_config", "my_analysis.yaml"), "write the whole path")

    def test_a_slip_no_heading_and_wrong_values(self):
        self.refused(self.block({"analysis": {"figure_panel_max_pix": 1025}}), "'analysis.figure_panel_max_pix' is not a known key")
        self.refused(self.block({"figure_panel_max_px": 1025}), "needs the heading 'analysis:'")
        self.refused(self.block({"analysis": {}, "flim": {}}), "'flim' is not a known key")
        self.refused(self.block({"analysis": {"intensity": {"projection": "zt"}}}), "'analysis.intensity.projection' is 'zt'")
        self.refused(self.block({"analysis": {"output_root": os.path.join(REPO, "x")}}), "inside the code repository")

    def test_a_changed_value_changes_the_hash_of_the_settings_in_the_manifest(self):
        """README.md: "a hash of the settings used". Up to 1.4.0 it was the hash of the file given with --config alone."""
        from improc import provenance as pv
        found = []
        for dpi in (200, 201, 200):
            c = self.block({"analysis": {"flim": {"display": {"dpi": dpi}}}})
            p = os.path.join(self.tmp, "pipeline.yaml")
            with open(p, "w", encoding="utf8") as fh:
                yaml.safe_dump(c, fh)
            with mock.patch.object(cli, "run_steps", return_value={}), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(["--config", p, "--steps", "report"]), 0)
            found.append(pv.run_block())
        self.assertEqual(len({f["config_sha256"] for f in found}), 1)
        one, two, again = (f["settings_sha256"] for f in found)
        self.assertNotEqual(one, two)
        self.assertEqual(one, again)


class TestFlimSettings(Case):
    def test_a_block_without_fit_phasor_and_lasx_is_read(self):
        s = flim.settings({"display": {"tau_percentiles": [5, 95]}, "render": {"fl_percentiles": [1, 99]}})
        self.assertEqual(s["display"]["tau_percentiles"], [5, 95])
        self.assertEqual(flim.settings({"max_ram_gb": 2.0})["max_ram_gb"], 2.0)
        self.assertEqual(flim.settings({"ptu": {"search_dirs": ["/exports"]}})["ptu"]["search_dirs"], ["/exports"])
        self.assertEqual(flim.settings({"render": {"fl_percentiles": [1, 99]}}), flim.DEFAULTS)

    def test_a_block_at_the_place_that_no_step_reads(self):
        self.refused(self.changed("flim", {"fit": {"n_workers": 1}}), "'flim' has no effect at this place")

    def test_another_harmonic_is_refused_by_the_function_too(self):
        with self.assertRaisesRegex(ValueError, "harmonic"):
            flim.analyse_lif_flim("a.lif", "scan", self.tmp, "a", {"phasor": {"harmonic": 2}}, 0.1)


class TestFiguresOfOtherSettings(Case):
    def test_they_are_named_and_not_those_that_differ_without_an_effect(self):
        row = {"out_tif": os.path.join(self.tmp, "s", "tif", "a.ome.tif"), "out_folder": "s", "out_base": "a", "path": "a.lif", "series": 0}
        folder = os.path.join(self.tmp, "s", "analysis")
        os.makedirs(folder)
        now = an.settings({"analysis": {"figure_panel_max_px": 1025, "flim": {"display": {"dpi": 200}}}}, REPO)
        self.assertEqual(an.analysis_dir(row, now), folder)
        cfg = {"render": {"scale_bar": {"enabled": False}}}
        # 1.4.0 with a wrong path in analysis_config, and with a flim block that it did not read: its record says the block
        rec = {"analysis_config": json.loads(json.dumps(dict(an.settings({}, REPO), flim={"display": {"dpi": 200}}, combined_dir="other"))),
               "outputs": ["a__flim_summary.png"]}
        self.assertEqual(an.other_settings(rec, cfg, now, row), ["analysis.figure_panel_max_px"])
        with open(os.path.join(folder, "a__flim_summary.json"), "w", encoding="utf8") as fh:
            json.dump({"flim_config": {**flim.DEFAULTS, "max_ram_gb": 2, "render": {}}}, fh)
        self.assertEqual(an.other_settings(rec, cfg, now, row), ["analysis.figure_panel_max_px", "analysis.flim.display.dpi"])
        rec["analysis_config"]["figure_panel_max_px"] = 1025
        now["flim"] = {}
        self.assertEqual(an.other_settings(rec, cfg, now, row), [])
        self.assertEqual(an.other_settings({}, cfg, now, row), [])
        # known issue 568: a setting changed from or to null was not named
        with open(os.path.join(folder, "a__flim_summary.json"), "w", encoding="utf8") as fh:
            json.dump({"flim_config": {**flim.DEFAULTS, "fit": {**flim.DEFAULTS["fit"], "fit_window_ns": [1, 8]}}}, fh)
        self.assertEqual(an.other_settings(rec, cfg, now, row), ["analysis.flim.fit.fit_window_ns"])
        with open(os.path.join(folder, "a__flim_summary.json"), "w", encoding="utf8") as fh:
            json.dump({"flim_config": flim.DEFAULTS}, fh)
        now["flim"] = {"fit": {"fit_window_ns": [1, 8]}}
        self.assertEqual(an.other_settings(rec, cfg, now, row), ["analysis.flim.fit.fit_window_ns"])


if __name__ == "__main__":
    unittest.main()
