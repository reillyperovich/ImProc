# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of the everyday fixes of 1.2.0, on SYNTHETIC data only. Every file, session,
image and item name is invented; no microscope file and no Java are needed.

    python -m unittest discover -s tests/lmproc -p test_everyday_fixes.py -v      (repository root)

Covered:
  1  tile scans: a synthetic 2 x 2 LAS X tile scan (one image with a tile dimension 'M' of 4, listed by the
     Bio-Formats stand-in as four series of one name): all four tiles carry the channel descriptions, tiles 2 to 4
     say so in the channel rule, the LIF identifiers stay with tile 1; unequal channel counts keep the 1.1.0 rule
     text; tile counts that do not add up to the number of series are not used
  2  one name resolver (lmproc.naming.resolve_image): a name with a trailing space matches in the catalogue, in the
     spectral detection windows and in the lifetime track; an occurrence that does not exist is reported as not
     found by both analysis callers (a row of analysis_skipped.csv), never replaced by the last image of the name
  3  files directly in a source folder: each gets its own session name (its stem), two such files do not share an
     output folder
  4  output folders: an output folder inside a source folder, and an analysis.combined_dir with a path separator or
     '..', are refused by the LmProc command line with exit code 2 and nothing written (the vEmProc refusal is
     tested in tests/emproc/vem/test_output_folders.py)
  5  intensity-report fails with a clear message for a missing column, a key mismatch and an empty table in
     thresholds_ratio.csv, per_image_channel_ratios.csv, sensitivity.csv and reference_leave_one_out.csv
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

import pandas as pd
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for _p in (REPO, HERE, os.path.join(HERE, "qc")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from lmproc import analysis as an  # noqa: E402
from lmproc import catalog as cat  # noqa: E402
from lmproc import cli as lcli  # noqa: E402
from lmproc import naming as nm  # noqa: E402
from lmproc import spectral as spx  # noqa: E402

TEMPLATE = os.path.join(REPO, "config", "lmproc", "pipeline.example.yaml")


def channel_xml(n: int) -> ET.Element:
    """A LAS X-like image element with n own ChannelDescription entries (detector names only)."""
    dets = ["Trans PMT", "HyD S 1", "HyD S 2", "HyD S 3", "HyD S 4"]
    x = "<Element Name='img'><Data><Image><ImageDescription><Channels>" + "".join(
        f"<ChannelDescription LUTName='Gray'><ChannelProperty><Key>DetectorName</Key><Value>{dets[i]}</Value>"
        "</ChannelProperty></ChannelDescription>" for i in range(n)) + "</Channels></ImageDescription></Image></Data></Element>"
    return ET.fromstring(x)


class FakeLifImage:
    """Stand-in for liffile.LifImage: what lmproc.catalog.lif_structure, spectral and analysis read."""

    def __init__(self, path, n_chan=2, tiles=1, uuid="", cls="LifImage"):
        self.path, self.name = path, path.split("/")[-1]
        self.dims = ("M", "C", "Y", "X") if tiles > 1 else ("C", "Y", "X")
        self.shape = ((tiles,) if tiles > 1 else ()) + (n_chan, 8, 8)
        self.xml_element = channel_xml(n_chan)
        self.parent_image = None
        self.uuid = uuid
        self.memory_block = types.SimpleNamespace(id=f"MemBlock_{uuid or path}", size=128)
        if cls != "LifImage":
            self.__class__ = type(cls, (FakeLifImage,), {})


def fake_liffile(images):
    """A module standing in for liffile, whose LifFile opens a file holding `images`."""
    class LifFile:
        def __init__(self, path):
            self.images = list(images)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    m = types.ModuleType("liffile")
    m.LifFile = LifFile
    return m


def series_info(s, name, n_chan=2):
    return dict(series=s, name=name, size_x=8, size_y=8, size_z=1, size_c=n_chan, size_t=1, image_count=n_chan,
                rgb_channel_count=1, is_rgb=False, interleaved=False, little_endian=True, dimension_order="XYCZT",
                pixel_type="uint16", bits_per_pixel=16, resolution_count=1, physical_size_x_um=0.5,
                physical_size_y_um=0.5, physical_size_z_um=None, ome_channel_names=[None] * n_chan,
                acquisition_date="2030-01-05T18:00:00")


def fake_source(infos):
    """A stand-in for lmproc.bf.Source listing `infos` as the Bio-Formats series of the file."""
    class Source:
        def __init__(self, path):
            self.series_count = len(infos)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def format_name(self):
            return "Leica Image File Format (stand-in)"

        def used_files(self):
            return ["x.lif"]

        def series_info(self, s):
            return dict(infos[s])

        def global_metadata(self):
            return {}

        def series_metadata(self, s):
            return {}

        def channel_colours(self, s):
            return []
    return Source


def probe(images, infos, cfg=None):
    row = pd.Series(dict(path="x.lif", ext=".lif", name="x.lif"))
    with mock.patch.dict(sys.modules, {"liffile": fake_liffile(images)}), \
            mock.patch.object(cat, "Source", fake_source(infos)):
        rows, _ = cat.probe_file(row, cfg or {})
    return rows


def rules(row):
    return [c["rule"] for c in json.loads(row["channels"])]


# --------------------------------------------------------------------------------------------------------------
class TestNameResolver(unittest.TestCase):
    def test_name_key(self):
        self.assertEqual(nm.name_key("R1 "), "R1")
        self.assertEqual(nm.name_key(" R1 /FLIM"), "R1/FLIM")
        self.assertEqual(nm.name_key(None), "")

    def test_occurrences_tiles_and_not_found(self):
        paths = ["A", "B ", "A", "B"]
        self.assertEqual(nm.resolve_image(paths, "B", 0), (1, 0))      # trailing space ignored
        self.assertEqual(nm.resolve_image(paths, "B", 1), (3, 0))      # second image of that name, file order
        self.assertIsNone(nm.resolve_image(paths, "B", 2))             # never the last image instead
        self.assertIsNone(nm.resolve_image(paths, "C", 0))
        self.assertIsNone(nm.resolve_image(paths, "A", -1))
        spans = [4, 1, 1, 1]                                            # first 'A' is a tile scan of 4 tiles
        self.assertEqual(nm.resolve_image(paths, "A", 3, spans, n_series=5), (0, 3))
        self.assertEqual(nm.resolve_image(paths, "A", 4, spans, n_series=5), (2, 0))
        # tile counts that do not add up to the series of that name are not used: one series per image
        self.assertEqual(nm.resolve_image(paths, "A", 1, spans, n_series=2), (2, 0))
        self.assertIn("occurrence 3 not found", nm.not_found_reason("A", 2, 2))
        unknown = nm.not_found_reason("A", -1, 1, "in t.lif")          # `catalog` could not tell which of them it is
        self.assertTrue("holds several images of the name 'A'" in unknown and "occurrence" not in unknown, unknown)


class TestTileScan(unittest.TestCase):
    def test_two_by_two_tile_scan_all_tiles_carry_channels(self):
        images = [FakeLifImage("TileScan 1", n_chan=2, tiles=4, uuid="u-1")]
        rows = probe(images, [series_info(s, "TileScan 1") for s in range(4)])
        self.assertEqual(len(rows), 4)
        first = [(c["name"], c["role"], c.get("colour")) for c in json.loads(rows[0]["channels"])]
        self.assertEqual([x[0] for x in first], ["Trans PMT", "HyD S 1"])
        for k, r in enumerate(rows):
            chans = json.loads(r["channels"])
            self.assertEqual([(c["name"], c["role"], c.get("colour")) for c in chans], first, k)   # as tile 1
            self.assertEqual((r["lif_entry"], r["lif_tile"]), (0, k))
            self.assertFalse(any("lif-xml-mismatch" in x for x in rules(r)))
        self.assertFalse(any("lif-tile" in x for x in rules(rows[0])))
        self.assertTrue(all(f"lif-tile({k + 1} of 4; channel descriptions of tile 1)" in x
                            for k, r in enumerate(rows[1:], 1) for x in rules(r)))
        self.assertEqual(rows[0]["lif_uuid"], "u-1")                    # identifiers stay with tile 1
        self.assertTrue(all("lif_uuid" not in r for r in rows[1:]))

    def test_unequal_channel_counts_keep_the_old_rule_text(self):
        images = [FakeLifImage("TileScan 1", n_chan=3, tiles=4)]
        rows = probe(images, [series_info(s, "TileScan 1", n_chan=2) for s in range(4)])
        self.assertTrue(all(x.endswith("lif-xml-mismatch(3 descriptions vs 2 channels)") for x in rules(rows[0])))
        for r in rows[1:]:
            self.assertTrue(all(x.endswith("lif-xml-mismatch(0 descriptions vs 2 channels)") for x in rules(r)))
            self.assertNotIn("lif_entry", r)

    def test_tile_scan_followed_by_an_image_of_the_same_name(self):
        images = [FakeLifImage("Scan", tiles=2, uuid="u-a"), FakeLifImage("Scan", uuid="u-b")]
        rows = probe(images, [series_info(s, "Scan") for s in range(3)])
        self.assertEqual([(r["lif_entry"], r["lif_tile"]) for r in rows], [(0, 0), (0, 1), (1, 0)])
        self.assertEqual(rows[2]["lif_uuid"], "u-b")                    # not tile 2 of the scan

    def test_trailing_space_in_the_lasx_name_matches(self):
        rows = probe([FakeLifImage("R1 ", uuid="u-r")], [series_info(0, "R1")])
        self.assertEqual([c["name"] for c in json.loads(rows[0]["channels"])], ["Trans PMT", "HyD S 1"])
        self.assertEqual(rows[0]["lif_uuid"], "u-r")


class TestAnalysisCallers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lmproc_names_")
        with open(TEMPLATE, encoding="utf8") as fh:
            cfg = yaml.safe_load(fh)
        cfg.update(output_root=self.tmp, work_dir=os.path.join(self.tmp, "_pipeline"))
        self.acfg = an.settings(cfg, REPO)
        self.cfg = cfg

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_spectral_trailing_space_and_missing_occurrence(self):
        chans = [dict(index=0, name="Trans PMT", role="TL"), dict(index=1, name="HyD S 1", role="FL")]
        mod = fake_liffile([FakeLifImage("img ")])
        with mock.patch.dict(sys.modules, {"liffile": mod}):
            w = spx.lif_windows("x.lif", "img", 0, chans, self.acfg)
            self.assertEqual(len(w["channels"]), 2)
            self.assertNotIn("not_found", w)
            res = spx.analyse_spectral(dict(path="x.lif", name="img"), None, chans, {}, [], self.tmp, "b",
                                       self.cfg, self.acfg, {}, {}, lif_occurrence=1)
        self.assertEqual(res["index"], [])
        kinds = {r["kind"]: r["reason"] for r in res["skipped"]}
        self.assertIn("occurrence 2 not found", kinds["spectral_windows"])
        self.assertIn("occurrence 2 not found", kinds["emission_profile"])

    def test_flim_trailing_space_and_missing_occurrence(self):
        top = FakeLifImage("img ")
        flim = FakeLifImage("img /FLIM", cls="LifFlimImage")
        mod = fake_liffile([top, flim])
        with mock.patch.dict(sys.modules, {"liffile": mod}):
            self.assertEqual(an.flim_images_of("x.lif", "img", 0), ["img /FLIM"])
            with self.assertRaises(nm.NotFound):
                an.flim_images_of("x.lif", "img", 1)
            res = an.run_flim_hook(dict(path="x.lif", name="img"), self.tmp, "b", self.acfg, 0.5, occurrence=1)
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["index"], [])
        self.assertEqual(res["skipped"][0]["kind"], "flim")
        self.assertIn("occurrence 2 not found", res["skipped"][0]["reason"])


# --------------------------------------------------------------------------------------------------------------
def root_row(stem, series=0):
    return dict(series=series, name="img", size_x=8, size_y=8, size_z=1, size_c=1, size_t=1, channels="[]",
                enrich="{}", action="convert", series_class="", derived_rule="", parent_acquisition="",
                acquisition_date="2030-01-05T18:00:00", path=os.path.join("R", stem + ".lif"), rel=stem + ".lif",
                root="R", session="", session_container="", file_class="raw", stem=stem, ext=".lif", payload_bytes=1)


class TestRootFiles(unittest.TestCase):
    def test_each_root_file_is_its_own_session(self):
        tmp = tempfile.mkdtemp(prefix="lmproc_root_")
        try:
            with open(TEMPLATE, encoding="utf8") as fh:
                cfg = yaml.safe_load(fh)
            cfg.update(timezone="Etc/GMT+8", config_dir=tmp, output_root=os.path.splitdrive(tmp)[0] + os.sep + "o",
                       work_dir=os.path.join(tmp, "wd"))
            s = cat.assign_dates_and_names(pd.DataFrame([root_row("plate_a"), root_row("plate_b")]), cfg)
            self.assertEqual(s.name_session.tolist(), ["plate_a", "plate_b"])
            self.assertTrue(all(x.startswith("own-file") for x in s.name_session_rule))
            self.assertEqual(s.out_folder.tolist(), ["2030_01_05_Xx_plate_a", "2030_01_05_Xx_plate_b"])
            self.assertNotIn("root", "".join(s.out_folder))
            sess = pd.read_csv(os.path.join(tmp, "sessions.csv"), dtype=str)
            self.assertEqual(sorted(sess.session), ["plate_a", "plate_b"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestFoldersNamedByANumber(unittest.TestCase):
    """KNOWN_ISSUES 28: several session folders whose names are numbers shared the output folder ..._images."""

    def folders(self, tmp, rows):
        with open(TEMPLATE, encoding="utf8") as fh:
            cfg = yaml.safe_load(fh)
        cfg.update(timezone="Etc/GMT+8", config_dir=tmp, output_root=os.path.splitdrive(tmp)[0] + os.sep + "o",
                   work_dir=os.path.join(tmp, "wd"))
        cfg.setdefault("undated", {})["action"] = "convert"
        s = cat.assign_dates_and_names(pd.DataFrame(
            [dict(root_row("img", i), session=x, rel=f"{x}/img.lif", path=os.path.join("R", x, "img.lif"), acquisition_date=d)
             for i, (x, d) in enumerate(rows)]), cfg)
        return s.sort_values("series").out_folder.tolist()

    def test_each_has_its_output_folder(self):
        day = "2030-01-05T18:00:00"
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.folders(tmp, [("20453349", None), ("20459999", None), ("2027_09_09", None),
                                                ("20453350", day), ("2030_01_05", day), ("leaf_20453349", day)]),
                             ["NODATE_Xx_20453349", "NODATE_Xx_20459999", "NODATE_Xx_2027_09_09", "2030_01_05_Xx_20453350",
                              "2030_01_05_Xx_images", "2030_01_05_Xx_leaf"])           # a date or a word: as before

    def test_what_an_earlier_version_proposed_stays(self):
        with tempfile.TemporaryDirectory() as tmp:
            pd.DataFrame([dict(session="20453349", date="NODATE", organism_proposed="Xx", description_proposed="images",
                               organism_confirmed="", description_confirmed="")]).to_csv(
                os.path.join(tmp, "sessions.csv"), index=False)
            for _ in range(2):
                self.assertEqual(self.folders(tmp, [("20453349", None), ("20459999", None)]),
                                 ["NODATE_Xx_images", "NODATE_Xx_20459999"])


# --------------------------------------------------------------------------------------------------------------
class TestOutputFolders(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lmproc_outdirs_")
        self.src = os.path.join(self.tmp, "data")
        os.makedirs(self.src)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def lmproc_config(self, **kw):
        with open(TEMPLATE, encoding="utf8") as fh:
            cfg = yaml.safe_load(fh)
        cfg.update(sources=[self.src], output_root=os.path.join(self.tmp, "out"),
                   work_dir=os.path.join(self.tmp, "out", "_pipeline"), config_dir=os.path.join(self.tmp, "cfg"),
                   timezone="Etc/UTC")
        for k, v in kw.items():
            if k == "combined_dir":
                cfg.setdefault("analysis", {})["combined_dir"] = v
            else:
                cfg[k] = v
        p = os.path.join(self.tmp, "pipeline.yaml")
        with open(p, "w", encoding="utf8") as fh:
            yaml.safe_dump(cfg, fh)
        return p, cfg

    def run_lmproc(self, path):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = lcli.main(["--config", path, "--steps", "catalog"])
        return code, err.getvalue()

    def test_valid_layout_passes_the_check(self):
        _, cfg = self.lmproc_config()
        lcli.check_config(cfg, REPO)                       # no ConfigError

    def test_output_inside_a_source_folder_is_refused(self):
        inside = os.path.join(self.src, "results")
        for key in ("output_root", "work_dir", "config_dir"):
            p, _ = self.lmproc_config(**{key: inside})
            code, err = self.run_lmproc(p)
            self.assertEqual(code, 2, key)
            self.assertIn(f"'{key}'", err)
            self.assertIn("inside the source folder", err)
            self.assertFalse(os.path.exists(inside), key)          # nothing written
            self.assertFalse(os.path.exists(os.path.join(self.tmp, "out")), key)

    def test_combined_dir_must_be_a_plain_folder_name(self):
        for bad in ("a/b", "a\\b", "..", ".", os.path.join(self.tmp, "abs"), ""):
            p, _ = self.lmproc_config(combined_dir=bad)
            code, err = self.run_lmproc(p)
            self.assertEqual(code, 2, bad)
            self.assertIn("combined_dir", err)
            self.assertFalse(os.path.exists(os.path.join(self.tmp, "out")), bad)
        self.assertTrue(lcli.plain_folder_name("analysis_ALL"))
        from lmproc import combine
        with self.assertRaises(ValueError):
            combine.combined_dir_of(os.path.join(self.tmp, "s", "analysis"), "../x")


# --------------------------------------------------------------------------------------------------------------
class TestIntensityReportTables(unittest.TestCase):
    """intensity-report on the synthetic QC archive (qc_synth), with one of its four input tables broken."""

    @classmethod
    def setUpClass(cls):
        import qc_synth
        from lmproc.qc import cli as qcli
        cls.qcli = qcli
        cls.base = tempfile.mkdtemp(prefix="lmproc_qc_tables_")
        cls.root, cls.qc = qc_synth.make_archive(cls.base)
        cls.cfg = qc_synth.write_config(cls.base)
        for step in (("intensity-metrics", "--qc", cls.qc, "--workers", "2"),
                     ("intensity-flags", "--qc", cls.qc, "--config", cls.cfg)):
            with contextlib.redirect_stdout(io.StringIO()):
                assert cls.qcli.main(list(step)) == 0, step
        cls.clean = os.path.join(cls.base, "intensity_clean")
        shutil.copytree(os.path.join(cls.qc, "intensity"), cls.clean)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.base, ignore_errors=True)

    def setUp(self):
        out = os.path.join(self.qc, "intensity")
        shutil.rmtree(out, ignore_errors=True)
        shutil.copytree(self.clean, out)
        self.out = out

    def report(self):
        err, buf = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            try:
                code = self.qcli.main(["intensity-report", "--qc", self.qc, "--config", self.cfg])
            except SystemExit as e:                     # the step's own exit, if the dispatcher re-raises it
                code = e.code if isinstance(e.code, int) else 1
        with open(os.path.join(self.out, "qa_checks.json"), encoding="utf8") as fh:
            problems = json.load(fh)["input_table_problems"]
        return code, problems, err.getvalue() + buf.getvalue()

    def edit(self, name, fn):
        from lmproc.qc import guards
        p = os.path.join(self.out, name)
        fn(pd.read_csv(p, dtype=str)).to_csv(p, index=False)
        guards.write_inputs_of_flags(self.qc, "intensity-flags", self.out)      # else the report says only that the table changed after the flags

    def test_clean_tables_pass(self):
        code, problems, text = self.report()
        self.assertEqual(code, 0, text)
        self.assertEqual(problems, {})

    def test_missing_column(self):
        self.edit("thresholds_ratio.csv", lambda d: d.drop(columns=["ctrl_ratio_max"]))
        code, problems, text = self.report()
        self.assertEqual(code, 1)
        self.assertIn("missing column(s) ctrl_ratio_max", problems["thresholds_ratio.csv"][0])
        self.assertIn("thresholds_ratio.csv: missing column(s) ctrl_ratio_max", text)
        self.assertFalse(os.path.exists(os.path.join(self.out, "INTENSITY_METHODS.md")))

    def test_key_mismatch(self):
        self.edit("reference_leave_one_out.csv", lambda d: d.assign(group_id="G9999"))
        self.edit("sensitivity.csv", lambda d: d[d.item_id != d.item_id.iloc[0]])
        self.edit("per_image_channel_ratios.csv", lambda d: d.assign(num_channel="7"))
        code, problems, text = self.report()
        self.assertEqual(code, 1)
        self.assertIn("group_id not in thresholds.csv: G9999", problems["reference_leave_one_out.csv"][0])
        self.assertIn("item_id does not match intensity_flags.csv", problems["sensitivity.csv"][0])
        self.assertIn("not in per_image_channel_metrics.csv", problems["per_image_channel_ratios.csv"][0])

    def test_empty_table(self):
        for name in ("thresholds_ratio.csv", "reference_leave_one_out.csv", "per_image_channel_ratios.csv"):
            self.edit(name, lambda d: d.iloc[0:0])
        with open(os.path.join(self.out, "sensitivity.csv"), "w", encoding="utf8"):
            pass                                          # a file with no header and no rows
        code, problems, text = self.report()
        self.assertEqual(code, 1)
        for name in ("thresholds_ratio.csv", "reference_leave_one_out.csv", "per_image_channel_ratios.csv"):
            self.assertTrue(problems[name][0].startswith("empty table"), (name, problems[name]))
        self.assertEqual(problems["sensitivity.csv"], ["empty file (no header and no rows)"])


if __name__ == "__main__":
    unittest.main()
