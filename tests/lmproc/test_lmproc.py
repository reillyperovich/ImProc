# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Unit + end-to-end tests on SYNTHETIC images only (no lab data in git).

    conda activate lmproc
    python -m unittest discover -s tests/lmproc -v      (repository root)

What is tested
  * naming    : date parsing in names, UTC -> local day, organism/description rules
                (vocabulary from configuration; invented organism codes Ab, Cd)
  * channels  : cellSens names, Leica ChannelProperty roles (TL / FL / FLIM_AUX),
                dye-before-LUT colouring
  * convert   : a synthetic 3-channel, 4-slice, 2-timepoint uint16 OME-TIFF is
                converted; the output must verify bit-exactly in tifffile AND
                Bio-Formats, carry the vendor channel names, and be schema-valid
  * verify    : a deliberately wrong plane hash MUST make verification fail
                (the check can fail, i.e. it is not vacuous)
  * render    : additive merge arithmetic and percentile display range
  Tests needing tifffile + Java/Bio-Formats SKIP cleanly when those are absent.
  Undated series, LAS X structure, dated annotation windows, scale bars and duplicate
  detection are tested in tests/lmproc/test_catalog_rules.py.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)

from lmproc import channels as ch  # noqa: E402
from lmproc import naming as nm  # noqa: E402
from lmproc import render as rd  # noqa: E402


class TestNaming(unittest.TestCase):
    def test_dates_in_text(self):
        self.assertEqual(nm.dates_in_text("17_02_2030_SD_Ab_5X"), [dt.date(2030, 2, 17)])
        self.assertIn(dt.date(2030, 3, 6), nm.dates_in_text("FolderGX4_assay_4days_20300306"))
        self.assertEqual(nm.dates_in_text("stained_maps"), [])

    def test_utc_to_local_day(self):
        # 04:52 UTC on 7 Mar 2030 is 20:52 on 6 Mar 2030 at UTC-8 (Etc/GMT+8, POSIX sign convention)
        d = nm.local_date(nm.parse_utc("2030-03-07T04:52:27"), "Etc/GMT+8")
        self.assertEqual(d, dt.date(2030, 3, 6))
        self.assertIsNone(nm.parse_utc(float("nan")))
        for placeholder in ("0001-01-01T00:00:00Z", "0001-01-01T00:00:00", "9999-12-31T23:59:59"):           # one such file ended the catalogue with an OverflowError
            self.assertIsNone(nm.local_date(nm.parse_utc(placeholder), "Etc/GMT+8"))
            self.assertIsNone(nm.parse_local_date(placeholder.rstrip("Z")))

    def test_organism_and_description(self):
        v = nm.vocabulary({"naming": {"organisms": {"Ab": ["ab", "alphaplant", "leaf"], "Cd": ["cd", "betaplant"]},
                                      "description_keep_tokens": ["leaf"]}})
        self.assertEqual(nm.propose_organism("23_03_2030_4dpi_dipAb/x.vsi", v), ("Ab", "tokens:suffix"))
        self.assertEqual(nm.propose_organism("7_10_2030_spinning_betaplant_4day_infil", v)[0], "Cd")
        self.assertEqual(nm.propose_organism("300625_bx53_screening_Ab_Cd", v), ("Mx", "conflict:Ab,Cd"))
        self.assertEqual(nm.propose_organism("2030_03_06_SD_Leaf_Assay/x.vsi", v), ("Ab", "tokens:leaf"))
        self.assertEqual(nm.propose_description("17_02_2030_SD_Ab_5X", "Ab", v), "SD_5X")
        self.assertEqual(nm.propose_description("23_03_2030_4dpi_dipAb", "Ab", v), "4dpi_dip")
        # a keep token is organism evidence but stays in the description
        self.assertEqual(nm.propose_description("2030_03_06_SD_Leaf_Assay", "Ab", v), "SD_Leaf_Assay")
        v2 = nm.vocabulary({"naming": {"organisms": {"Ab": ["ab", "leaf"]}}})
        self.assertEqual(nm.propose_description("2030_03_06_SD_Leaf_Assay", "Ab", v2), "SD_Assay")
        self.assertEqual(nm.folder_name(dt.date(2030, 3, 6), "Ab", "SD_Leaf_Assay_GX4"),
                         "2030_03_06_Ab_SD_Leaf_Assay_GX4")

    def test_default_vocabulary_is_empty(self):
        """No configured vocabulary: no organism is ever proposed (neutral default)."""
        self.assertEqual(nm.propose_organism("2030_03_06_SD_Ab_x/y.vsi"), ("Xx", "no-organism-token"))
        self.assertEqual(nm.propose_organism("2030_03_06_SD_Ab_x/y.vsi", nm.vocabulary({})), ("Xx", "no-organism-token"))
        self.assertEqual(nm.propose_description("2030_03_06_SD_Ab_x", "Xx"), "SD_Ab_x")


class TestChannels(unittest.TestCase):
    def test_vsi_names(self):
        got = [ch.classify_name(n)[:2] for n in ["DIC SD", "Cy5 SD", "mCh SD", "GFP SD", "DAPI SD", "BF SR"]]
        self.assertEqual(got, [("TL", "grey"), ("FL", "magenta"), ("FL", "red"), ("FL", "green"),
                               ("FL", "blue"), ("TL", "grey")])
        self.assertEqual(ch.classify_name("weird")[0], "UNKNOWN")

    def test_lif_roles_and_dye_first(self):
        props = [
            dict(LUTName="Gray", DetectorName="Trans PMT", ChannelType="PhotonIntegration"),
            dict(LUTName="Red", DetectorName="HyD NDD 3", ChannelType="PhotonCounting",
                 DigitalGatingMode="Intensity", DyeName="Leica/Cy5"),
            dict(LUTName="Red", DetectorName="HyD NDD 3", ChannelType="PhotonCounting",
                 DigitalGatingMode="Lifetime Contrast", DyeName="Leica/Cy5"),
            dict(LUTName="Rainbow", Unit="s", DetectorName="HyD NDD 3", ChannelType="MeanArrivalTime",
                 DigitalGatingMode="Lifetime Contrast"),
            dict(LUTName="Cyan", DetectorName="HyD NDD 1", ChannelType="PhotonCounting",
                 DigitalGatingMode="Intensity", DyeName=""),
        ]
        t = ch.classify_lif(props)
        self.assertEqual([x["role"] for x in t], ["TL", "FL", "FLIM_AUX", "FLIM_AUX", "FL"])
        self.assertEqual(t[1]["colour"], "magenta")          # dye Cy5 wins over LUT Red
        self.assertEqual(t[4]["colour"], "cyan")             # no dye -> LUT fallback
        self.assertEqual(t[4]["rule"], "lif:LUT=cyan;no-dye")

    def test_a_dye_that_the_table_does_not_know_is_no_missing_dye(self):
        """Known issue 447."""
        t = ch.classify_lif([dict(LUTName=lut, DetectorName="HyD S 1", ChannelType="PhotonCounting", DyeName="Leica/Zzyx") for lut in ("Red", "Gray")])
        self.assertEqual([(x["role"], x["colour"], x["rule"]) for x in t],
                         [("FL", "red", "lif:LUT=red;dye not in the table: Leica/Zzyx"), ("UNKNOWN", None, "lif:LUT=gray;dye not in the table: Leica/Zzyx")])


class TestRender(unittest.TestCase):
    def test_compose_additive(self):
        a = np.ones((2, 2), np.float32)
        out = rd.compose([(a, "green"), (a * 0.5, "magenta")])
        self.assertEqual(out[0, 0].tolist(), [128, 255, 128])

    def test_compose_of_colours_that_share_a_primary(self):
        """0.25 of each, times 255, plus 0.5: 64; twice that, in the primary that both have: 128, not the brighter of the two. No sum is above 255."""
        a = np.full((2, 2), .25, np.float32)
        for one, other, want in (("cyan", "magenta", [64, 64, 128]), ("yellow", "cyan", [64, 128, 64]), ("yellow", "magenta", [128, 64, 64]), ("grey", "grey", [128] * 3)):
            self.assertEqual(rd.compose([(a, one), (a, other)])[0, 0].tolist(), want, (one, other))
        self.assertEqual(rd.compose([(a * 3, "cyan"), (a * 3, "magenta")])[0, 0].tolist(), [191, 191, 255])

    def test_display_range(self):
        x = np.arange(10001, dtype=np.float32)
        lo, hi = rd.display_range(x, (1, 99))
        self.assertAlmostEqual(lo, 100.0)
        self.assertAlmostEqual(hi, 9900.0)


    def test_projection_of_a_line_scan(self):
        # up to 1.4.0 the projection of an image with fewer rows than the averaging factor had no pixels, and render had an IndexError
        from lmproc.convert import Projector
        for (ny, nx), f, shape in (((1, 200), 1, (1, 200)), ((2, 200), 2, (1, 100)), ((200, 1), 1, (200, 1)), ((8, 200), 4, (2, 50)),
                                   ((40, 200), 4, (10, 50)), ((40, 50), 1, (40, 50))):
            with self.subTest(size=(ny, nx)):
                a = np.arange(ny * nx, dtype=np.uint16).reshape(ny, nx)
                p = Projector(dict(size_x=nx, size_y=ny, rgb_channel_count=1, size_c=1, size_t=1), 50)
                for y in range(0, ny, p.f):
                    p.add_band(a[y:y + p.f], y, 0, 0)
                self.assertEqual((p.f, p.t0[0].shape), (f, shape))
                np.testing.assert_allclose(p.t0[0], a.reshape(shape[0], f, shape[1], f).mean(axis=(1, 3)))

    def test_an_empty_projection_of_an_earlier_version_says_what_to_do(self):
        from test_display_groups import render_cfg, write_series
        with tempfile.TemporaryDirectory() as tmp:
            row = write_series(tmp, "line", 1000.0)
            path = os.path.join(os.path.dirname(row["out_png_dir"]), "meta", "line.proj.npz")
            d = dict(np.load(path))
            np.savez(path, **dict(d, t0=d["t0"][:, :0], bin=np.int32(3)))
            with self.assertRaisesRegex(ValueError, "--force"):
                rd.render_series(row, render_cfg(), {"lmproc": "test"})


def heavy_deps_missing() -> str:
    """Reason string when tifffile / JPype / Java / Bio-Formats are unavailable
    ('' when all are present). Tests that need them SKIP (not error) - audit
    item T-0027 LM-1 - so the pure-Python tests still run on any machine."""
    try:
        import tifffile  # noqa: F401
    except ImportError:
        return "tifffile not installed"
    try:
        import jpype  # noqa: F401
    except ImportError:
        return "JPype not installed"
    try:
        from lmproc.bf import find_bioformats_jar, find_jvm
        find_bioformats_jar()
        jvm = find_jvm()
        if not jvm or not os.path.exists(jvm):
            return "no JVM found"
    except Exception as e:  # noqa: BLE001 - any failure to locate Java = skip
        return f"Bio-Formats/JVM unavailable: {e}"
    return ""


class TestConvertEndToEnd(unittest.TestCase):
    """Synthetic multi-dimensional source -> verified OME-TIFF."""

    @classmethod
    def setUpClass(cls):
        why = heavy_deps_missing()
        if why:
            raise unittest.SkipTest(why)
        import tifffile
        from lmproc.bf import start_jvm
        start_jvm("512m")
        cls.tmp = tempfile.mkdtemp(prefix="lmproc_test_")
        rng = np.random.default_rng(0)
        cls.data = rng.integers(0, 4095, size=(2, 4, 3, 64, 80), dtype=np.uint16)   # T Z C Y X
        cls.src = os.path.join(cls.tmp, "synthetic_source.ome.tif")
        tifffile.imwrite(cls.src, cls.data, metadata={
            "axes": "TZCYX", "PhysicalSizeX": 0.325, "PhysicalSizeY": 0.325, "PhysicalSizeZ": 0.5,
            "Channel": {"Name": ["DIC SD", "mCh SD", "GFP SD"]}})

    @classmethod
    def tearDownClass(cls):
        # rule: nothing is deleted; the temporary folder is left in place
        print("synthetic test files kept in", cls.tmp)

    def _row(self, src):
        info = src.series_info(0)
        chans = ch.classify_generic(info)
        out_tif = os.path.join(self.tmp, "out", "2030_01_01_Ab_test", "tif", "synthetic.ome.tif")
        return info, dict(series=0, channels=json.dumps(chans), enrich=json.dumps({}),
                          out_tif=out_tif, out_base="synthetic", path=self.src,
                          out_png_dir=os.path.join(self.tmp, "out", "2030_01_01_Ab_test", "png"),
                          out_folder="2030_01_01_Ab_test")

    def test_roundtrip_is_lossless_and_verified(self):
        from lmproc.bf import Source
        from lmproc.convert import convert_series
        cfg = {"tiff": {"compression": "zlib", "zlib_level": 6, "threads": 2, "tile": 512,
                        "tile_above": 2048, "bigtiff_above_gb": 3.5},
               "render": {"max_png_px": 8192, "fl_percentiles": [1, 99.99], "tl_percentiles": [0.5, 99.5],
                          "merges": {"green_red": {"colours": ["green", "red"]},
                                     "merge_all": {"colours": ["*", "TL"]}},
                          "single_channels": True}}
        with Source(self.src) as src:
            info, row = self._row(src)
            rep = convert_series(src, row, cfg, {}, {"lmproc": "test"})
        self.assertEqual(rep["status"], "ok", json.dumps(rep["verification"], indent=1)[:2000])
        n = 2 * 4 * 3
        self.assertEqual(rep["verification"]["checks"]["planes_identical"], [n, n])
        self.assertEqual(rep["verification"]["bioformats_readback"]["checks"]["planes_identical"], [n, n])
        self.assertTrue(rep["verification"]["ome_xml_schema_valid"])
        # independent check against the numpy array that generated the source
        import tifffile
        back = tifffile.imread(rep["output"])
        self.assertEqual(int(np.sum(back.reshape(-1).astype(np.int64))), int(np.sum(self.data.astype(np.int64))))
        # projection = max over Z at t=0, per channel
        p = np.load(os.path.join(os.path.dirname(os.path.dirname(rep["output"])), "meta", "synthetic.proj.npz"))
        np.testing.assert_array_equal(p["t0"], self.data[0].max(axis=0).astype(np.float32))
        np.testing.assert_array_equal(p["tmax"], self.data.max(axis=(0, 1)).astype(np.float32))
        # render runs and writes the requested variants
        bars, nobars = [], []
        pngs, skipped = rd.render_series(row, cfg, {"lmproc": "test"}, bars=bars, bars_missing=nobars)
        variants = {x["variant"].split("__")[0] for x in pngs}
        self.assertIn("green_red", variants)
        self.assertIn("merge_all", variants)
        # every PNG carries a scale bar computed from the OME pixel size (0.325 um)
        self.assertEqual(nobars, [])
        self.assertEqual(len(bars), len({x["png"] for x in pngs}))
        self.assertTrue(all(abs(b["um_per_px_png"] - 0.325) < 1e-9 for b in bars))

    def test_verification_can_fail(self):
        from lmproc.bf import Source
        from lmproc.convert import verify_with_tifffile, verify_with_bioformats
        with Source(self.src) as src:
            info = src.series_info(0)
        wrong = ["0" * 64] * info["image_count"]
        self.assertFalse(verify_with_tifffile(self.src, info, wrong, info["size_y"], [])["passed"])
        self.assertFalse(verify_with_bioformats(self.src, info, wrong, info["size_y"], [None] * 3)["passed"])


if __name__ == "__main__":
    unittest.main()
