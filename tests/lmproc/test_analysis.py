# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests for STEP 'analyse' (lmproc/analysis.py, lmproc/spectral.py, the CLI
step) on SYNTHETIC data with known ground truth only.

    conda activate lmproc
    python -m unittest discover -s tests/lmproc -p test_analysis.py -v   # this file (repository root)
    python -m unittest discover -s tests/lmproc -v                       # every lmproc test

Covered
  A  exact statistics: percentiles = numpy 'inverted_cdf' (uint16, int16,
     float32), mean, SD; saturation value from SignificantBits / dtype
  B  Otsu threshold: bimodal separation; equals skimage.threshold_otsu on
     integer input when scikit-image is installed
  C  z-stack OME-TIFF (tifffile writer, single TiffData + DimensionOrder):
     n voxels, min/max, saturated fraction, z-profile means and z in um,
     background = 1st percentile of the MIP (camera rule), mean above
     background in the Otsu mask, calibrated scale bar (length/um_per_px)
  D  time series: time from Plane DeltaT, bleaching ratio last/first
  E  uncalibrated image: no scale bar, reason in analysis_index notes; its panel is grey, as that of an image with a bar
  F  RGB (colour camera): histograms only, no image panel
  G  spectral: LIF XML band lookup (Spectro and Spectro_RLD, master-only
     flag for sequence > 0), laser lines; cellSens light-path band accepted
     only when validated, ambiguous -> missing; emission profile means
  H  FLIM hook: module missing -> 'flim: not available'; a provided
     analyse_lif_flim is called with the documented arguments
  I  CLI run_analyse: index/skipped tables, resume (skip), --force keeps
     the previous outputs in _superseded/, every image panel has a bar or reason
  J  figure metadata: Author = Reilly Perovich ORCID in PDF and PNG
None of these tests needs Java.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import contextlib
import copy
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)

from lmproc import analysis as an  # noqa: E402
from lmproc import spectral as spx  # noqa: E402

VERSIONS = {"lmproc": "test", "git_commit": None, "git_tree_lmproc": "test"}


def base_cfg(tmp):
    import yaml
    with open(os.path.join(REPO, "config", "lmproc", "pipeline.example.yaml"), encoding="utf8") as fh:
        cfg = yaml.safe_load(fh)
    cfg.update(output_root=tmp, work_dir=os.path.join(tmp, "_pipeline"))
    return cfg


def write_ome(path, data, axes, photometric=None, **md):
    import tifffile
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tifffile.imwrite(path, data, ome=True, photometric=photometric, metadata={"axes": axes, **md})


def row_for(tmp, base, path="raw/img.vsi", chans=None, folder="2030_01_01_Ab_test", **kw):
    out_tif = os.path.join(tmp, folder, "tif", base + ".ome.tif")
    r = dict(out_tif=out_tif, out_base=base, out_folder=folder, path=path, series=0, name=base,
             channels=json.dumps(chans or []), series_class="raw", action="convert")
    r.update(kw)
    return r


class TestStats(unittest.TestCase):
    def test_percentiles_exact(self):
        rng = np.random.default_rng(1)
        for dt_, a in ((np.uint16, rng.integers(0, 4096, 50_001).astype(np.uint16)),
                       (np.int16, rng.integers(-300, 300, 10_007).astype(np.int16)),
                       (np.float32, rng.normal(10, 3, 9_999).astype(np.float32))):
            h = an.Hist(dt_)
            h.add(a[:5000])
            h.add(a[5000:])
            pc = [0.1, 1, 25, 50, 99, 99.99]
            s = h.stats(pc)
            self.assertEqual(s["n"], a.size)
            for p in pc:
                self.assertAlmostEqual(s["percentiles"][p], float(np.percentile(a, p, method="inverted_cdf")),
                                       places=4, msg=f"{dt_} P{p}")
            self.assertAlmostEqual(s["mean"], float(a.astype(np.float64).mean()), places=3)
            self.assertAlmostEqual(s["sd"], float(a.astype(np.float64).std()), places=3)

    def test_the_highest_value_of_all_planes(self):
        """The highest value of an image of several planes, wherever the plane that holds it stands; it decides what counts as saturated."""
        for dtype in (np.uint8, np.int16, np.uint32, np.float32):
            for order in ((3, 200, 7), (200, 3, 7), (3, 7, 200)):
                with self.subTest(dtype=dtype, order=order):
                    h = an.Hist(dtype)
                    self.assertIsNone(h.highest())
                    for v in order:
                        h.add(np.array([[0, v], [1, 2]], dtype))
                    self.assertEqual(h.highest(), 200)

    def test_saturation_value(self):
        self.assertEqual(an.saturation_value(np.uint16, 12)[0], 4095.0)
        self.assertEqual(an.saturation_value(np.uint16, None)[0], 65535.0)
        self.assertEqual(an.saturation_value(np.uint8, 8)[0], 255.0)
        self.assertIsNone(an.saturation_value(np.float32, None)[0])

    def test_otsu(self):
        rng = np.random.default_rng(2)
        a = np.concatenate([rng.normal(100, 5, 5000), rng.normal(1000, 20, 1000)]).astype(np.uint16)
        t = an.otsu_threshold(a)
        # every empty bin between the modes gives the same partition; like
        # skimage, the first maximising bin (top of the lower mode) is returned
        self.assertEqual(int((a > t).sum()), 1000)
        try:
            from skimage.filters import threshold_otsu
        except ImportError:
            self.skipTest("scikit-image not installed")
        img = a.reshape(60, 100)
        self.assertEqual(t, float(threshold_otsu(img)))


class TestIntensity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cfg = base_cfg(self.tmp)
        self.acfg = an.settings(self.cfg, REPO)

    def _zstack(self):
        Z, Y, X = 4, 64, 80
        d = np.zeros((Z, 2, Y, X), np.uint16)
        for z in range(Z):
            d[z, 0] = 100 + 10 * z                     # background rises 10 counts per plane
            d[z, 0, 10:30, 10:40] = 1000               # bright object (600 px)
            d[z, 1] = 50
        d[0, 0, 0, :5] = 4095                          # 5 saturated voxels (12-bit)
        base = "zs"
        r = row_for(self.tmp, base, chans=[dict(index=0, name="GFP", role="FL", colour="green"),
                                           dict(index=1, name="mCh", role="FL", colour="red")])
        write_ome(r["out_tif"], d, "ZCYX", PhysicalSizeX=0.5, PhysicalSizeY=0.5, PhysicalSizeZ=2.0,
                  SignificantBits=12, Channel={"Name": ["GFP", "mCh"]})
        return r, d

    def test_places_of_a_mosaic_without_a_tile_are_named(self):
        """Known issue 562: they were counted as measured pixels, without a word."""
        r, _ = self._zstack()
        for facts, want in (({}, None), ({"pixels_in_no_block": 512}, 512)):
            said = []
            with mock.patch("lmproc.convert.recorded_conversion", return_value=("ok", {"verification": {"second_decoder": facts}})):
                res = an.analyse_series(r, self.cfg, VERSIONS, self.acfg, log=said.append)
            table = pd.read_csv(os.path.join(an.analysis_dir(r, self.acfg), "zs__intensity_stats.csv"))
            self.assertEqual(table[an.NO_TILE].tolist() if an.NO_TILE in table else None, want and [want] * len(table))
            text = "512 of the 5,120 pixels of a plane (10 %)"
            self.assertEqual([text in x for x in said if "WARNING" in x and "no tile" in x], [True] if want else [])
            self.assertEqual([text in x["reason"] for x in res["skipped"] if "without a tile" in x["kind"]], [True] if want else [])

    def _with_gone(self, r, facts, said=None):
        """analyse_series of a series whose conversion record has these facts of the second decoder; (result, statistics by channel and population)."""
        zct = [[z, c, t] for t in range(int(r["size_t"])) for c in range(int(r["size_c"])) for z in range(int(r["size_z"]))]
        with mock.patch("lmproc.convert.recorded_conversion", return_value=("ok", {"plane_zct": zct, "verification": {"second_decoder": facts}})):
            res = an.analyse_series(r, self.cfg, VERSIONS, self.acfg, log=(said if said is not None else []).append)
        table = pd.read_csv(os.path.join(an.analysis_dir(r, self.acfg), f"{r['out_base']}__intensity_stats.csv"))
        return res, table.set_index(["channel", "population"])

    def test_planes_that_are_not_in_the_file_are_not_measured(self):
        """Known issue 613: Bio-Formats gives zeros for them, and they lowered every mean."""
        r, d = self._zstack()
        r.update(size_z=d.shape[0], size_c=2, size_t=1)
        d[1, 0], d[2, 0] = 0, 0
        write_ome(r["out_tif"], d, "ZCYX", PhysicalSizeX=0.5, PhysicalSizeY=0.5, PhysicalSizeZ=2.0, SignificantBits=12, Channel={"Name": ["GFP", "mCh"]})
        said, there = [], [z for z in range(d.shape[0]) if z not in (1, 2)]
        res, table = self._with_gone(r, {"planes_not_recorded": 2, "planes_not_recorded_list": [1, 2]}, said)
        row = table.loc[(0, "all_voxels")]
        self.assertAlmostEqual(row["mean"], d[there, 0].mean())
        self.assertEqual((row["n_pixels"], row["size_z"], table[an.PLANES_LEFT_OUT].to_dict()), (d[there, 0].size, d.shape[0], {(0, "all_voxels"): 2, (0, "mip"): 2, (1, "all_voxels"): 0, (1, "mip"): 0}))
        self.assertAlmostEqual(table.loc[(1, "all_voxels"), "mean"], d[:, 1].mean())
        prof = pd.read_csv(os.path.join(an.analysis_dir(r, self.acfg), "zs__z_profile.csv")).query("channel == 0").set_index("z_index")
        self.assertEqual((prof["mean"].isna().tolist(), prof.n_pixels.tolist()[1:3]), ([z in (1, 2) for z in range(d.shape[0])], [0, 0]))
        self.assertEqual(len([x for x in said if x.startswith("WARNING analyse") and f"2 of the {2 * d.shape[0]} planes are not in the source file" in x]), 1, said)
        self.assertEqual([s["kind"] for s in res["skipped"] if "not in the source file" in s["reason"]], ["intensity: planes that are not in the file"])
        # a record of 1.4.2 and earlier has the number alone: counted as before, and said
        said = []
        _, table = self._with_gone(r, {"planes_not_recorded": 2}, said)
        self.assertAlmostEqual(table.loc[(0, "all_voxels"), "mean"], d[:, 0].mean())
        self.assertTrue(any("count them as measured" in x and "Convert it again" in x for x in said), said)
        # a channel without any plane has no numbers
        res, table = self._with_gone(r, {"planes_not_recorded": d.shape[0], "planes_not_recorded_list": list(range(d.shape[0]))})
        self.assertEqual(sorted({c for c, _ in table.index}), [1])
        self.assertIn("none of the planes of this channel is in the source file", [s["reason"] for s in res["skipped"]])

    def test_no_bleaching_ratio_of_a_plane_that_is_not_there(self):
        """Known issue 613: a series that was stopped had the ratio 0."""
        d = np.full((4, 1, 32, 32), 200, np.uint16)
        d[3] = 0
        r = row_for(self.tmp, "ts", chans=[dict(index=0, name="GFP", role="FL", colour="green")])
        r.update(size_z=1, size_c=1, size_t=4)
        write_ome(r["out_tif"], d, "TCYX", PhysicalSizeX=0.5, PhysicalSizeY=0.5, TimeIncrement=1.0, TimeIncrementUnit="s")
        stem = os.path.join(an.analysis_dir(r, self.acfg), "ts__t_profile")
        for gone, ratio in (([], 0.0), ([3], None), ([1], 0.0)):
            with self.subTest(gone=gone):
                self._with_gone(r, {"planes_not_recorded": len(gone), "planes_not_recorded_list": gone})
                got = pd.read_csv(stem + ".csv")
                self.assertEqual([None if np.isnan(x) else x for x in got.bleach_ratio_last_first_raw], [ratio] * 4)
                with open(stem + ".json", encoding="utf-8") as fh:
                    self.assertEqual(any("no bleaching ratio, because planes of the first or the last" in n for n in json.load(fh)["notes"]), ratio is None)

    def test_the_offset_of_the_camera_is_not_taken_from_a_deconvolved_image(self):
        """Known issue 614: the ratio was -0.04 for 0.6."""
        d = (np.array([50, 40, 30], np.uint16)[:, None, None, None] + np.zeros((3, 1, 32, 32), np.uint16))
        acfg = copy.deepcopy(self.acfg)
        for name in acfg["intensity"]["background"]:
            acfg["intensity"]["background"][name] = {"method": "constant", "value": 20}
        for kind, ratio, text in (("raw", 1 / 3, "constant 20"), ("deconvolved", None, "percentile of the MIP")):
            with self.subTest(kind):
                r = row_for(self.tmp, kind, chans=[dict(index=0, name="GFP", role="FL", colour="green")])
                r["series_class"] = kind
                write_ome(r["out_tif"], d, "TCYX", PhysicalSizeX=0.5, PhysicalSizeY=0.5, TimeIncrement=1.0, TimeIncrementUnit="s")
                an.analyse_series(r, self.cfg, VERSIONS, acfg)
                got = pd.read_csv(os.path.join(an.analysis_dir(r, acfg), f"{kind}__t_profile.csv")).iloc[0]
                self.assertAlmostEqual(got.bleach_ratio_last_first_raw, 0.6)
                self.assertEqual(None if np.isnan(got.bleach_ratio_last_first_bg_subtracted) else round(got.bleach_ratio_last_first_bg_subtracted, 6), ratio and round(ratio, 6))
                self.assertIn(text, pd.read_csv(os.path.join(an.analysis_dir(r, acfg), f"{kind}__intensity_stats.csv")).background_method[0])

    def test_the_excitation_of_an_earlier_version_is_read_again(self):
        """Known issue 569: tables with the best wavelength of the dye as the light stayed without a word."""
        folder = an.analysis_dir(row_for(self.tmp, "x"), self.acfg)
        os.makedirs(folder, exist_ok=True)
        bits = {"inputs": {an.STATED_BITS: 16}, an.SCALE_BARS_COUNTED: True}
        for ext, laser, again in ((".czi", "OME ExcitationWavelength", True), (".oir", "OME ExcitationWavelength", True), (".oir", "laser of the channel in the .oir", False),
                                  (".oib", "OME ExcitationWavelength", False)):
            pd.DataFrame([dict(record="detection_band", laser=None), dict(record="excitation_line", laser=laser)]).to_csv(os.path.join(folder, "x__spectral_windows.csv"), index=False)
            self.assertEqual(an.of_an_earlier_reading(row_for(self.tmp, "x", "raw/x" + ext), self.acfg, bits), again, (ext, laser))

    def test_the_histogram_does_not_go_through_its_legend(self):
        """The legend stands below the axis and its title, and the colour bar gives its two values in full (known issue 441)."""
        r, _ = self._zstack()
        real, seen = an.save_figure, []

        def measure(fig, stem, *a, **k):
            if stem.endswith("_intensity"):
                fig.canvas.draw()
                _, bar, hist = fig.axes
                box = hist.get_legend().get_window_extent()
                seen.append(([t.get_text() for t in bar.get_yticklabels()], box.overlaps(hist.bbox), box.overlaps(hist.xaxis.label.get_window_extent())))
            return real(fig, stem, *a, **k)
        with mock.patch.object(an, "save_figure", side_effect=measure), \
                mock.patch.object(an, "_display_panel", side_effect=lambda *a, _r=an._display_panel, **k: (_r(*a, **k)[0], {**_r(*a, **k)[1], "lo": 10324, "hi": 10325})):
            an.analyse_series(r, self.cfg, VERSIONS, self.acfg)
        self.assertEqual(seen, [(["10324", "10325"], False, False)] * 2)

    def test_two_channels_of_one_colour_can_be_told_apart(self):
        """Two lines of a profile had the same colour, line and marker (known issue 441)."""
        r, _ = self._zstack()
        r["channels"] = [dict(c, colour="green") for c in r["channels"]] if isinstance(r["channels"], list) else \
            json.dumps([dict(c, colour="green") for c in json.loads(r["channels"])])
        real, seen = an.save_figure, []

        def measure(fig, stem, *a, **k):
            if stem.endswith("_z_profile"):
                fig.canvas.draw()
                one, two = fig.axes
                seen.append(([(li.get_color(), li.get_linestyle(), li.get_markerfacecolor()) for li in one.lines], two.yaxis.label.get_window_extent().overlaps(one.bbox),
                             one.get_legend().get_window_extent().overlaps(one.bbox)))
            return real(fig, stem, *a, **k)
        with mock.patch.object(an, "save_figure", side_effect=measure):
            an.analyse_series(r, self.cfg, VERSIONS, self.acfg)
        green = an.OKABE_ITO["green"]
        self.assertEqual(seen, [([(green, "-", green), (green, "--", "white")], False, False)])

    def test_without_a_saturation_value_nothing_is_counted(self):
        """Known issue 446: an image of decimal numbers had `saturated_n` 0, as if it had been examined."""
        for dtype in (np.float32, np.uint16):
            h = an.Hist(np.dtype(dtype))
            h.add(np.arange(12, dtype=dtype).reshape(3, 4))
            self.assertEqual((h.count_ge(None), h.count_ge(10)), (None, 2))

    def test_zstack(self):
        r, d = self._zstack()
        res = an.analyse_series(r, self.cfg, VERSIONS, self.acfg)
        out = an.analysis_dir(r, self.acfg)
        st = pd.read_csv(os.path.join(out, "zs__intensity_stats.csv"))
        a0 = st[(st.channel == 0) & (st.population == "all_voxels")].iloc[0]
        self.assertEqual(a0.n_pixels, d[:, 0].size)
        self.assertEqual(a0["max"], 4095)
        self.assertEqual(a0.saturated_n, 5)
        self.assertAlmostEqual(a0.saturated_fraction, 5 / d[:, 0].size)
        self.assertEqual(a0.saturation_value, 4095)
        m0 = st[(st.channel == 0) & (st.population == "mip")].iloc[0]
        # MIP background = 130 (last plane) everywhere outside the object; P1 = 130
        self.assertEqual(m0.background, 130)
        self.assertEqual(m0.otsu_mask_n_pixels, 600 + 5)         # object + saturated voxels (z=0 row)
        exp = (600 * 1000 + 5 * 4095) / 605 - 130
        self.assertAlmostEqual(m0.mean_above_background_in_mask, exp, places=6)
        zp = pd.read_csv(os.path.join(out, "zs__z_profile.csv"))
        z0 = zp[zp.channel == 0].sort_values("z_index")
        np.testing.assert_allclose(z0.z_um, [0, 2, 4, 6])
        np.testing.assert_allclose(z0["mean"], [d[z, 0].mean() for z in range(4)])
        idx = pd.DataFrame(res["index"])
        img = idx[idx.kind == "intensity"]
        self.assertEqual(len(img), 2)
        self.assertTrue((img.scale_bar_um.astype(float) > 0).all())
        with open(os.path.join(out, "zs__ch00_intensity.json"), encoding="utf8") as fh:
            side = json.load(fh)
        sb = side["display"]["scale_bar"]
        # 80 px wide x 0.5 um = 40 um; 15 % target = 6 um -> nice length 5 um = 10 px
        self.assertEqual(sb["scale_bar_um"], 5.0)
        self.assertAlmostEqual(sb["scale_bar_px"], 10.0)
        self.assertEqual(side["nonlinear_adjustment"], "none")
        for k in ("zs__ch00_intensity.pdf", "zs__ch00_intensity.png", "zs__ch00_intensity.csv",
                  "zs__z_profile.png", "zs__z_profile.pdf", "zs__spectral_windows.png", "zs__analysis.json"):
            self.assertTrue(os.path.exists(os.path.join(out, k)), k)

    def test_metadata_author(self):
        r, _ = self._zstack()
        an.analyse_series(r, self.cfg, VERSIONS, self.acfg)
        out = an.analysis_dir(r, self.acfg)
        from PIL import Image
        with Image.open(os.path.join(out, "zs__ch00_intensity.png")) as im:
            author = im.info.get("Author", "")
        self.assertIn("Reilly Perovich", author)
        self.assertIn("0009-0002-2767-9060", author)
        with open(os.path.join(out, "zs__ch00_intensity.pdf"), "rb") as fh:
            pdf = fh.read()
        self.assertIn(b"Reilly Perovich", pdf)

    def test_timeseries(self):
        T = 5
        d = np.zeros((T, 1, 32, 32), np.uint16)
        for t in range(T):
            d[t, 0] = 200 * (0.8 ** t)                 # bleaching: ratio 0.8^4
        r = row_for(self.tmp, "ts", chans=[dict(index=0, name="GFP", role="FL", colour="green")])
        write_ome(r["out_tif"], d, "TCYX", PhysicalSizeX=1.0, PhysicalSizeY=1.0,
                  Plane={"DeltaT": [2.0 * t for t in range(T)]})
        an.analyse_series(r, self.cfg, VERSIONS, self.acfg)
        tp = pd.read_csv(os.path.join(an.analysis_dir(r, self.acfg), "ts__t_profile.csv"))
        np.testing.assert_allclose(tp.time_s, [0, 2, 4, 6, 8])
        m = [float(np.floor(200 * 0.8 ** t)) for t in range(T)]     # uint16 truncation
        np.testing.assert_allclose(tp["mean"], m)
        self.assertAlmostEqual(tp.bleach_ratio_last_first_raw.iloc[0], m[-1] / m[0])

    def test_bleaching_ratio_of_a_weak_signal(self):
        """Known issue 394. Offset 100, read noise 5, an object of 50 on a fifth of the picture that bleaches to 0.60 in 50 time points."""
        rng = np.random.default_rng(7)
        T, s = 50, np.zeros((64, 80))
        s[:13] = 50
        d = np.stack([rng.normal(100 + s * (1 - .4 * t / (T - 1)), 5) for t in range(T)])[:, None].round().clip(0).astype(np.uint16)
        for how, want in (({}, None), ({"method": "constant", "value": 100}, .6)):
            r = row_for(self.tmp, "weak", chans=[dict(index=0, name="GFP", role="FL", colour="green")])
            write_ome(r["out_tif"], d, "TCYX", PhysicalSizeX=1.0, PhysicalSizeY=1.0, TimeIncrement=2.0)
            cfg = base_cfg(self.tmp)
            acfg = an.settings(cfg, REPO)
            for dc in ("camera", "unknown", "integrating"):
                acfg["intensity"]["background"][dc].update(how)
            an.analyse_series(r, cfg, VERSIONS, acfg)
            stem = os.path.join(an.analysis_dir(r, acfg), "weak__t_profile")
            got = pd.read_csv(stem + ".csv").bleach_ratio_last_first_bg_subtracted.iloc[0]
            with open(stem + ".json", encoding="utf-8") as fh:
                notes = " ".join(json.load(fh)["notes"])
            if want is None:                                  # up to 1.4.2 -0.32 with such an image, and no word about it
                self.assertTrue(np.isnan(got))
                self.assertIn("not a stated camera offset", notes)
            else:
                self.assertAlmostEqual(got, want, delta=.03)
                self.assertNotIn("not a stated", notes)

    def test_a_unit_that_is_no_length(self):
        """Its number was taken for micrometres, and the figure had a scale bar where `render` draws none."""
        with tempfile.TemporaryDirectory() as tmp:
            for unit, um, step, seconds in (("pixel", None, "reference frame", None), ("nm", 0.00025, "ms", 0.002),
                                            ("\u00c5", 0.000025, "d", 172800.0)):
                path = os.path.join(tmp, "a.ome.tif")
                write_ome(path, np.zeros((2, 8, 8), np.uint16), "TYX", PhysicalSizeX=0.25, PhysicalSizeXUnit=unit,
                          PhysicalSizeY=0.25, PhysicalSizeYUnit=unit, TimeIncrement=2, TimeIncrementUnit=step)
                st = an.OmeStack(path)
                st.close()
                self.assertEqual((st.px_z, st.time_increment_s), (None, seconds), unit)
                for px in (st.px_x, st.px_y):
                    self.assertEqual(px and round(px, 12), um, unit)

    def test_uncalibrated(self):
        d = (np.arange(40 * 50).reshape(1, 40, 50) % 300).astype(np.uint16)
        r = row_for(self.tmp, "nocal", chans=[dict(index=0, name="GFP", role="FL", colour="green")])
        write_ome(r["out_tif"], d, "CYX")
        res = an.analyse_series(r, self.cfg, VERSIONS, self.acfg)
        img = [x for x in res["index"] if x["kind"] == "intensity"]
        self.assertEqual(len(img), 1)
        self.assertEqual(img[0]["scale_bar_um"], "")
        self.assertIn("no scale bar", img[0]["notes"])
        self.assertIn("uncalibrated", img[0]["notes"])

    def test_the_panel_is_grey_with_and_without_a_scale_bar(self):
        """Known issue 139: without a bar it was drawn in the colours of matplotlib, stretched to its own lowest and highest value.
        Such a figure of an earlier version is made again; one with a bar is not."""
        from PIL import Image
        plane = np.tile(np.arange(100, 164, dtype=np.uint16), (64, 1))
        for base, size, bar in (("with", dict(PhysicalSizeX=0.5, PhysicalSizeXUnit="\u00b5m", PhysicalSizeY=0.5, PhysicalSizeYUnit="\u00b5m"), True),
                                ("without", {}, False)):
            with self.subTest(base=base):
                r = row_for(self.tmp, base, "raw/img.ims", chans=[dict(index=0, name="GFP", role="FL", colour="green")])
                write_ome(r["out_tif"], plane[None], "CYX", **size)
                an.analyse_series(r, self.cfg, VERSIONS, self.acfg)
                stem = os.path.join(an.analysis_dir(r, self.acfg), base + "__ch00_intensity")
                with Image.open(stem + ".png") as im:
                    rgb = np.asarray(im.convert("RGB")).astype(int)
                panel = rgb[:, :rgb.shape[1] // 3]
                self.assertLessEqual((panel.max(axis=2) - panel.min(axis=2)).max(), 2)
                self.assertGreater(len(np.unique(panel[panel.shape[0] // 2])), 30)      # the ramp of the image is there
                self.assertEqual(an.analysis_status(r, self.acfg)[0], "ok")
                with open(stem + ".json", encoding="utf8") as fh:
                    side = json.load(fh)
                self.assertEqual(side["display"].pop("colours"), "gray")
                with open(stem + ".json", "w", encoding="utf8") as fh:                  # as 1.4.0 wrote it
                    json.dump(side, fh)
                self.assertEqual(an.analysis_status(r, self.acfg)[0], "ok" if bar else an.STATUS_IN_FALSE_COLOURS)
                self.assertEqual(an.already_analysed(r, self.acfg), bar)
                if not bar:
                    self.assertIn("known issue 139", an.why_again(r, self.acfg))

    def test_rgb(self):
        rng = np.random.default_rng(3)
        d = rng.integers(0, 256, (30, 40, 3)).astype(np.uint8)
        r = row_for(self.tmp, "bf", chans=[dict(index=0, name="RGB", role="RGB", colour=None)])
        write_ome(r["out_tif"], d, "YXS", photometric="rgb", PhysicalSizeX=1.0, PhysicalSizeY=1.0)
        res = an.analyse_series(r, self.cfg, VERSIONS, self.acfg)
        kinds = {x["kind"] for x in res["index"]}
        self.assertIn("rgb_histogram", kinds)
        self.assertNotIn("intensity", kinds)
        st = pd.read_csv(os.path.join(an.analysis_dir(r, self.acfg), "bf__intensity_stats.csv"))
        self.assertEqual(st.n_pixels.tolist(), [1200, 1200, 1200])
        self.assertAlmostEqual(st[st.name == "G"]["mean"].iloc[0], float(d[..., 1].mean()))

    def test_three_channels_of_a_colour_camera_are_one_picture(self):
        """Known issue 456, entry 411: the red, green and blue channels of a colour camera were three fluorescence channels. They give one
        colour histogram, each colour from its own channel, also when the file holds them as blue, green, red."""
        d = np.random.default_rng(4).integers(0, 200, (3, 30, 40)).astype(np.uint16)
        d += np.array([0, 300, 700], np.uint16)[:, None, None]
        for base, names in (("rgb3", ("Red", "Green", "Blue")), ("bgr3", ("Blue", "Green", "Red"))):
            with self.subTest(base=base):
                r = row_for(self.tmp, base, "raw/img.nd2", chans=[dict(index=i, name=n, role="RGB", colour=None) for i, n in enumerate(names)])
                write_ome(r["out_tif"], d, "CYX", PhysicalSizeX=1.0, PhysicalSizeY=1.0)
                kinds = [x["kind"] for x in an.analyse_series(r, self.cfg, VERSIONS, self.acfg)["index"]]
                self.assertEqual(kinds.count("rgb_histogram"), 1, kinds)
                self.assertNotIn("intensity", kinds)
                st = pd.read_csv(os.path.join(an.analysis_dir(r, self.acfg), base + "__intensity_stats.csv"))
                self.assertEqual(st["name"].tolist(), ["R", "G", "B"])
                np.testing.assert_allclose(st["mean"], [d[names.index(n)].mean() for n in ("Red", "Green", "Blue")])

    def test_figures_of_a_channel_that_has_another_colour_now(self):
        """Entry 410: the file can give the display colour. Figures drawn with the colour or the role that the channel had before are not
        called up to date, and the message names the channel."""
        d = np.random.default_rng(5).integers(0, 4000, (1, 64, 64)).astype(np.uint16)
        r = row_for(self.tmp, "recoloured", "raw/img.nd2", chans=[dict(index=0, name="Ch1", role="FL", colour="green")])
        write_ome(r["out_tif"], d, "CYX", PhysicalSizeX=1.0, PhysicalSizeY=1.0)
        acfg = an.settings(self.cfg, REPO)
        self.assertTrue(acfg.get("_render"))
        an.analyse_series(r, self.cfg, VERSIONS, acfg)
        said = lambda row: " ".join(str(x) for x in an.analysis_status(row, acfg))
        self.assertNotIn(" now", said(r))
        for role, colour in (("FL", "blue"), ("TL", "green")):
            other = dict(r, channels=json.dumps([dict(index=0, name="Ch1", role=role, colour=colour)]))
            self.assertIn(f"Ch1 is {role} {colour} now", said(other))

    def test_rgb_of_more_than_8_bits(self):
        """Up to 1.4.0 the bins grew in width with the grey value above 1024 grey values, and the curve with them. It gives pixels per
        grey value now. Figures of an earlier version without this are made again; those of an 8-bit image are right and stay."""
        import matplotlib.axes
        rng = np.random.default_rng(0)
        for base, dtype, top in (("wide", np.uint16, 16384), ("narrow", np.uint8, 256)):
            with self.subTest(base=base), mock.patch.object(matplotlib.axes.Axes, "step", autospec=True,
                                                            side_effect=matplotlib.axes.Axes.step) as step:
                r = row_for(self.tmp, base, "raw/img.czi", chans=[dict(index=0, name="RGB", role="RGB", colour=None)])
                write_ome(r["out_tif"], rng.integers(0, top, (300, 400, 3)).astype(dtype), "YXS", photometric="rgb",
                          PhysicalSizeX=1.0, PhysicalSizeY=1.0)
                an.analyse_series(r, self.cfg, VERSIONS, self.acfg)
                stem = os.path.join(an.analysis_dir(r, self.acfg), base + "__rgb_histogram")
                table = pd.read_csv(stem + ".csv")
                self.assertEqual(table["count"].sum(), 3 * 300 * 400)
                x, y = step.call_args_list[0].args[1:3]
                np.testing.assert_allclose(y, table[table["sample"] == "R"]["drawn"])
                self.assertAlmostEqual(y[x > 0.9 * top].mean() / y[(x > 0.03 * top) & (x < 0.1 * top)].mean(), 1, delta=0.15)
                with open(stem + ".json", encoding="utf8") as fh:
                    side = json.load(fh)
                self.assertEqual(side.pop("histogram_binning")["R"], "equal" if base == "wide" else "linear")
                self.assertEqual(an.analysis_status(r, self.acfg)[0], "ok")
                with open(stem + ".json", "w", encoding="utf8") as fh:             # as 1.4.0 wrote it
                    json.dump(side, fh)
                if base == "wide":
                    pd.DataFrame(dict(sample="R", bin_lo=[0, 1, 64], bin_hi=[0, 63, 16383], count=[1, 9, 90])).to_csv(stem + ".csv", index=False)
                self.assertEqual(an.analysis_status(r, self.acfg)[0], an.STATUS_DRAWN_OTHERWISE if base == "wide" else "ok")
                self.assertEqual(an.already_analysed(r, self.acfg), base == "narrow")
        self.assertIn("rise with the width of the bins", an.why_again(row_for(self.tmp, "wide", "raw/img.czi"), self.acfg))


def lif_xml():
    """Minimal LAS X-like image element: Trans PMT, HyD S 2 (internal band),
    HyD NDD 1 (Spectro_RLD band), sequence 1 with a detector whose band is only
    in the master setting."""
    x = """<Element Name="img"><Data><Image>
      <ImageDescription><Channels>
        <ChannelDescription><ChannelProperty><Key>DetectorName</Key><Value>Trans PMT</Value></ChannelProperty>
           <ChannelProperty><Key>SequentialSettingIndex</Key><Value>0</Value></ChannelProperty></ChannelDescription>
        <ChannelDescription><ChannelProperty><Key>DetectorName</Key><Value>HyD S 2</Value></ChannelProperty>
           <ChannelProperty><Key>DyeName</Key><Value>Leica/mStayGold</Value></ChannelProperty>
           <ChannelProperty><Key>ChannelType</Key><Value>PhotonCounting</Value></ChannelProperty>
           <ChannelProperty><Key>SequentialSettingIndex</Key><Value>0</Value></ChannelProperty></ChannelDescription>
        <ChannelDescription><ChannelProperty><Key>DetectorName</Key><Value>HyD NDD 1</Value></ChannelProperty>
           <ChannelProperty><Key>SequentialSettingIndex</Key><Value>1</Value></ChannelProperty></ChannelDescription>
      </Channels></ImageDescription>
      <Attachment Name="HardwareSetting">
        <ATLConfocalSettingDefinition ObjectiveName="25x">
          <Spectro><MultiBand Channel="2" LeftWorld="499" RightWorld="530"/></Spectro>
          <Spectro_RLD><MultiBand Channel="1000" LeftWorld="465.4" RightWorld="545.3"/></Spectro_RLD>
          <AotfList><Aotf><LaserLineSetting LaserLine="488" IntensityDev="6"/>
                          <LaserLineSetting LaserLine="561" IntensityDev="0"/></Aotf></AotfList>
          <DetectorList><Detector Name="Trans PMT" Channel="100" ScanType="TLD" Type="PMT"/>
                        <Detector Name="HyD S 2" Channel="2" ScanType="Internal" Type="HyD" Gain="2.5"
                                  AcquisitionModeName="PhotonCounting"/>
                        <Detector Name="HyD NDD 1" Channel="1000" ScanType="RLD" Type="HyD" Gain="10"/></DetectorList>
        </ATLConfocalSettingDefinition>
        <LDM_Block_Sequential><LDM_Block_Sequential_List>
          <ATLConfocalSettingDefinition><AotfList><Aotf><LaserLineSetting LaserLine="488" IntensityDev="6"/></Aotf></AotfList>
            <DetectorList><Detector Name="Trans PMT" Channel="100" ScanType="TLD"/>
                          <Detector Name="HyD S 2" Channel="2" ScanType="Internal" Gain="2.5"/></DetectorList>
          </ATLConfocalSettingDefinition>
          <ATLConfocalSettingDefinition><AotfList><Aotf><LaserLineSetting LaserLine="920" IntensityDev="9"/></Aotf></AotfList>
            <DetectorList><Detector Name="HyD NDD 1" Channel="1000" ScanType="RLD" Gain="10"/></DetectorList>
          </ATLConfocalSettingDefinition>
        </LDM_Block_Sequential_List></LDM_Block_Sequential>
      </Attachment></Image></Data></Element>"""
    return ET.fromstring(x)


class FakeLif:
    def __init__(self, xe, path="img"):
        self.images = [types.SimpleNamespace(path=path, xml_element=xe, parent_image=None)]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TestOmeStack(unittest.TestCase):
    def test_every_unit_of_length_and_time(self):
        """2 of each unit, in micrometres and in seconds; the values are written out, not taken from the module."""
        lengths = {"pm": 2e-6, "\u00c5": 2e-4, "nm": 2e-3, "\u00b5m": 2, "mm": 2e3, "cm": 2e4, "dm": 2e5, "m": 2e6}
        times = {"ps": 2e-12, "ns": 2e-9, "\u00b5s": 2e-6, "ms": 2e-3, "s": 2, "min": 120, "h": 7200, "d": 172800}
        with tempfile.TemporaryDirectory() as tmp:
            for (length, um), (time, s) in zip(lengths.items(), times.items()):
                with self.subTest(length=length, time=time):
                    path = os.path.join(tmp, "a.ome.tif")
                    write_ome(path, np.zeros((2, 8, 8), np.uint16), "TYX", PhysicalSizeX=2, PhysicalSizeXUnit=length, PhysicalSizeY=2, PhysicalSizeYUnit=length,
                              TimeIncrement=2, TimeIncrementUnit=time)
                    with contextlib.closing(an.OmeStack(path)) as st:
                        np.testing.assert_allclose((st.px_x, st.px_y, st.time_increment_s), (um, um, s), rtol=1e-12)

    def test_planes_in_another_order_than_the_pages(self):
        """One TiffData for each plane says which page it is; the pages of this file stand the other way round."""
        import tifffile
        planes = [(z, c) for z in range(3) for c in range(2)]
        xml = ('<?xml version="1.0" encoding="UTF-8"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06"><Image ID="Image:0"><Pixels ID="Pixels:0" '
               'DimensionOrder="XYCZT" Type="uint16" SizeX="8" SizeY="8" SizeZ="3" SizeC="2" SizeT="1"><Channel ID="Channel:0:0" SamplesPerPixel="1"/>'
               '<Channel ID="Channel:0:1" SamplesPerPixel="1"/>%s</Pixels></Image></OME>')
        with tempfile.TemporaryDirectory() as tmp:
            for count in (' PlaneCount="1"', ""):                      # 1 is also what a TiffData without the number means
                with self.subTest(count=count):
                    path = os.path.join(tmp, "a.ome.tif")
                    entries = "".join(f'<TiffData IFD="{5 - k}" FirstZ="{z}" FirstC="{c}" FirstT="0"{count}/>' for k, (z, c) in enumerate(planes))
                    pages = np.array([np.full((8, 8), 10 * z + c, np.uint16) for z, c in reversed(planes)])
                    tifffile.imwrite(path, pages, description=xml % entries, metadata=None, photometric="minisblack")
                    with contextlib.closing(an.OmeStack(path)) as st:
                        self.assertEqual([int(st.plane(z, c, 0)[0, 0]) for z, c in planes], [10 * z + c for z, c in planes])


class TestWavelengths(unittest.TestCase):
    def test_wavelengths_in_nanometres_whatever_their_unit(self):
        """Excitation 488 nm and emission 525 nm, written in each unit; without a unit OME means nm; without a value there is none."""
        with tempfile.TemporaryDirectory() as tmp:
            for k, (unit, times) in enumerate(((None, 1), ("nm", 1), ("\u00b5m", 1e-3), ("\u00c5", 10), ("m", 1e-9))):
                with self.subTest(unit=unit):
                    path = os.path.join(tmp, f"{k}.ome.tif")
                    channel = dict(ExcitationWavelength=[488 * times] * 2, EmissionWavelength=[525 * times] * 2)
                    if unit:
                        channel.update(ExcitationWavelengthUnit=[unit] * 2, EmissionWavelengthUnit=[unit] * 2)
                    write_ome(path, np.zeros((2, 8, 8), np.uint16), "CYX", Channel=channel)
                    with contextlib.closing(an.OmeStack(path)) as s:
                        got = [(c["excitation_nm"], c["emission_nm"]) for c in s.channels]
                    self.assertEqual(len(got), 2)
                    np.testing.assert_allclose(got, [(488, 525)] * 2, rtol=1e-9)
            path = os.path.join(tmp, "none.ome.tif")
            write_ome(path, np.zeros((2, 8, 8), np.uint16), "CYX")
            with contextlib.closing(an.OmeStack(path)) as s:
                self.assertEqual([(c["excitation_nm"], c["emission_nm"]) for c in s.channels], [(None, None)] * 2)


class TestSpectral(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cfg = base_cfg(self.tmp)
        self.acfg = an.settings(self.cfg, REPO)

    def test_a_wavelength_scan_has_no_single_band(self):
        """Known issue 565: the last of 29 windows stood in the table as the exact band of the channel."""
        import liffile
        lif = FakeLif(lif_xml())
        lif.images[0].dims, lif.images[0].sizes = ("\u03bb", "Y", "X"), {"\u03bb": 29, "Y": 4, "X": 4}
        with mock.patch.object(liffile, "LifFile", lambda p: lif):
            w = spx.lif_windows("fake.lif", "img", 0, [dict(index=0, name="Trans PMT", role="TL"), dict(index=1, name="HyD S 2", role="FL")], self.acfg)
        self.assertEqual([(c["band_begin_nm"], c["band_confidence"]) for c in w["channels"]], [(None, "not_applicable"), (None, "missing")])
        self.assertIn("a wavelength scan of 29 steps", [m for m in w["missing"] if m["field"] == "detection_band"][0]["reason"])
        self.assertTrue(w["lasers"])
        lif.images[0].dims, lif.images[0].sizes = ("\u039b", "Y", "X"), {"\u039b": 29, "Y": 4, "X": 4}          # the excitation was scanned: known issue 594
        with mock.patch.object(liffile, "LifFile", lambda p: lif):
            w = spx.lif_windows("fake.lif", "img", 0, [dict(index=0, name="Trans PMT", role="TL"), dict(index=1, name="HyD S 2", role="FL")], self.acfg)
        self.assertEqual((w["lasers"], w["channels"][1]["excitation"], w["channels"][1]["band_confidence"]), ([], "[]", "master_setting_only"))
        self.assertEqual([m["reason"][:32] for m in w["missing"] if m["field"] == "excitation"], ["an excitation scan of 29 steps: "])

    def test_lif_bands(self):
        import liffile
        xe = lif_xml()
        orig = liffile.LifFile
        liffile.LifFile = lambda p: FakeLif(xe)
        try:
            chans = [dict(index=0, name="Trans PMT", role="TL"), dict(index=1, name="HyD S 2", role="FL", colour="green"),
                     dict(index=2, name="HyD NDD 1", role="FL", colour="red")]
            w = spx.lif_windows("fake.lif", "img", 0, chans, self.acfg)
        finally:
            liffile.LifFile = orig
        c = {r["channel"]: r for r in w["channels"]}
        self.assertEqual(c[0]["band_confidence"], "not_applicable")
        self.assertEqual((c[1]["band_begin_nm"], c[1]["band_end_nm"]), (499.0, 530.0))
        self.assertEqual(c[1]["dye"], "Leica/mStayGold")
        # multi-sequence acquisition: LAS X stores Spectro only in the master
        # setting, so EVERY band is flagged (also for sequence 0)
        self.assertEqual(c[1]["band_confidence"], "master_setting_only")
        self.assertEqual((c[2]["band_begin_nm"], c[2]["band_end_nm"]), (465.4, 545.3))
        self.assertEqual(c[2]["band_confidence"], "master_setting_only")       # sequence 1 has no Spectro
        self.assertEqual(json.loads(c[1]["excitation"]), [dict(nm=488.0, pct=6.0)])   # 561 at 0 % is off
        self.assertEqual(json.loads(c[2]["excitation"]), [dict(nm=920.0, pct=9.0)])
        self.assertEqual(w["missing"], [])

    def _cellsens(self, names, wl):
        r = row_for(self.tmp, "cs", chans=[dict(index=0, name="GFP SD", role="FL", colour="green"),
                                           dict(index=1, name="mCh SD", role="FL", colour="red")])
        md = os.path.join(self.tmp, r["out_folder"], "meta")
        os.makedirs(md, exist_ok=True)
        om = {f"Microscope Objective Name #{k + 1:02d}": v for k, v in enumerate(names)}
        with open(os.path.join(md, "cs.original_metadata.json"), "w") as fh:
            json.dump({"global": {}, "series": om}, fh)
        st = types.SimpleNamespace(channels=[dict(emission_nm=wl[0]), dict(emission_nm=wl[1])], planes={})
        return spx.cellsens_windows(r, st, json.loads(r["channels"]), self.acfg)

    def test_cellsens_validated(self):
        names = ["UPLSAPO 40x", "Glass", "BF", "B525/50", "B525/50", "D405/488/561/640",
                 "Glass", "BF", "B617/73", "B525/50", "D405/488/561/640"]
        w = self._cellsens(names, [508.0, 610.0])
        b = [(r["band_begin_nm"], r["band_end_nm"]) for r in w["channels"]]
        self.assertEqual(b, [(500.0, 550.0), (580.5, 653.5)])
        self.assertTrue(all(r["band_confidence"] == "inferred_validated" for r in w["channels"]))
        self.assertEqual([m["field"] for m in w["missing"]], ["excitation", "excitation"])

    def test_cellsens_not_validated(self):
        names = ["UPLSAPO 40x", "Glass", "BF", "B525/50", "B525/50", "D405/488/561/640",
                 "Glass", "BF", "B617/73", "B525/50", "D405/488/561/640"]
        w = self._cellsens(names, [700.0, None])          # 700 nm in no band; no wavelength
        self.assertTrue(all(r["band_begin_nm"] is None for r in w["channels"]))
        reasons = [m["reason"] for m in w["missing"] if m["field"] == "detection_band"]
        self.assertEqual(len(reasons), 2)
        self.assertIn("0 distinct band-passes", reasons[0])
        self.assertIn("no OME EmissionWavelength", reasons[1])

    def test_emission_profile(self):
        Y, X = 40, 40
        mip = {0: np.full((Y, X), 10, np.uint16), 1: np.full((Y, X), 20, np.uint16)}
        mip[0][5:15, 5:25] = 110          # object: 200 px; ch0 = bg 10 + 100, ch1 = bg 20 + 50
        mip[1][5:15, 5:25] = 70
        per_ch = {c: {"mip": m} for c, m in mip.items()}
        stats = [dict(channel=0, population="mip", background=10.0), dict(channel=1, population="mip", background=20.0)]
        win = {"channels": [dict(channel=0, name="a", role="FL", colour="green", dye="", band_begin_nm=500.0,
                                 band_end_nm=550.0, band_confidence="exact", detector="D1", excitation="[]"),
                            dict(channel=1, name="b", role="FL", colour="red", dye="", band_begin_nm=600.0,
                                 band_end_nm=650.0, band_confidence="exact", detector="D2", excitation="[]")],
               "lasers": [], "meta": {}, "missing": []}
        out = os.path.join(self.tmp, "ep")
        os.makedirs(out)
        r, why = spx.emission_profile("ep", None, win, per_ch, stats, out, self.acfg, VERSIONS, {})
        self.assertEqual(why, "")
        df = pd.read_csv(os.path.join(out, "ep__emission_profile.csv"))
        self.assertEqual(df.n_mask_pixels.tolist(), [200, 200])
        np.testing.assert_allclose(df.mean_bg_subtracted, [100, 50])
        np.testing.assert_allclose(df.sd, [0, 0])
        np.testing.assert_allclose(df.normalised_mean, [1.0, 0.5])
        np.testing.assert_allclose(df.band_centre_nm, [525, 625])
        self.assertFalse(df.directly_comparable.any())               # different detectors
        self.assertIn("detector", df.comparability_note.iloc[0])
        # a long name ran over the next point and into the second panel (known issue 441): the names are in the legend, beside the panels
        win["channels"][0]["dye"], real, seen = "DAPI (dsDNA bound), a long name of a dye", an.save_figure, []

        def measure(fig, *a, **k):
            fig.canvas.draw()
            one, two = fig.axes
            seen.append(([x.get_text() for x in one.texts], [x.get_text() for x in two.get_legend().get_texts()], two.get_legend().get_window_extent().overlaps(two.bbox)))
            return real(fig, *a, **k)
        with mock.patch.object(an, "save_figure", side_effect=measure):
            spx.emission_profile("ep", None, win, per_ch, stats, out, self.acfg, VERSIONS, {})
        self.assertEqual(seen, [(["ch00", "ch01"], ["ch00 DAPI (dsDNA bound), a long name of a dye", "ch01"], False)])
        light = '[{"nm": 488.0, "pct": 5.0}]'                        # known issue 435: what the file does not state is not "the same"
        for excitation, exposure, said in ((light, 0.1, "same detector settings and excitation"), ("[]", 0.1, "does not state the excitation setting"),
                                           (light, None, "does not state the gain or the exposure time")):
            for w in win["channels"]:
                w.update(detector="D", excitation=excitation, exposure_s=exposure)
            r, _ = spx.emission_profile("ep", None, win, per_ch, stats, out, self.acfg, VERSIONS, {})
            df = pd.read_csv(os.path.join(out, "ep__emission_profile.csv"))
            self.assertIn(said, df.comparability_note[0])
            self.assertEqual((df.directly_comparable.all(), "not known" in r["notes"]), (said.startswith("same"), not said.startswith("same")))


class TestFlimHook(unittest.TestCase):
    def test_missing_and_present(self):
        tmp = tempfile.mkdtemp()
        orig = an.flim_images_of
        an.flim_images_of = lambda p, n, o=0: ["img/FLIM"]
        saved = sys.modules.pop("lmproc.flim", None)
        try:
            import lmproc
            had = hasattr(lmproc, "flim")
            if had:
                saved_attr = lmproc.flim
                delattr(lmproc, "flim")
            sys.modules["lmproc.flim"] = None                       # import -> ImportError
            res = an.run_flim_hook(dict(path="x.lif", name="img"), tmp, "b", {"flim": {}}, 0.5)
            self.assertEqual(res["skipped"][0]["reason"], "flim: not available")
            calls = []
            fake = types.ModuleType("lmproc.flim")

            def analyse_lif_flim(lif_path, image_path, out_dir, base, cfg, um_per_px):
                calls.append((lif_path, image_path, out_dir, base, cfg, um_per_px))
                return [dict(file="f.png", kind="flim_phasor", channel=1, scale_bar_um=20, notes="ok")]
            fake.analyse_lif_flim = analyse_lif_flim
            sys.modules["lmproc.flim"] = fake
            lmproc.flim = fake
            res = an.run_flim_hook(dict(path="x.lif", name="img"), tmp, "b", {"flim": {"k": 1}}, 0.5)
            self.assertEqual(calls, [("x.lif", "img/FLIM", tmp, "b", {"k": 1}, 0.5)])
            self.assertEqual(res["index"][0]["kind"], "flim_phasor")
            self.assertEqual(res["index"][0]["scale_bar_um"], 20)
        finally:
            an.flim_images_of = orig
            sys.modules.pop("lmproc.flim", None)
            import lmproc
            if hasattr(lmproc, "flim"):
                delattr(lmproc, "flim")
            if saved is not None:
                sys.modules["lmproc.flim"] = saved


    def test_skipped_records_routed(self):
        """A flim.py record carrying 'skipped' (no decay histogram) goes to
        analysis_skipped (with its reason), not to the figure index."""
        tmp = tempfile.mkdtemp()
        orig = an.flim_images_of
        an.flim_images_of = lambda p, n, o=0: ["img_4/FLIM"]
        saved = sys.modules.pop("lmproc.flim", None)
        import lmproc
        try:
            fake = types.ModuleType("lmproc.flim")
            why = "no own decay fit / phasor: LAS X stored no decay histogram (FlimData/LifetimeDecays is empty)"

            def analyse_lif_flim(lif_path, image_path, out_dir, base, cfg, um_per_px):
                return [dict(file="b__flim_summary.json", kind="flim_summary", channel="", scale_bar_um="", notes="ok"),
                        dict(file="", kind="flim_decay_fit+phasor", channel=2, scale_bar_um="", skipped=why, notes=why)]
            fake.analyse_lif_flim = analyse_lif_flim
            sys.modules["lmproc.flim"] = fake
            lmproc.flim = fake
            res = an.run_flim_hook(dict(path="x.lif", name="img_4"), tmp, "b", {"flim": {}}, 0.5)
            self.assertEqual([r["kind"] for r in res["index"]], ["flim_summary"])
            self.assertEqual(len(res["skipped"]), 1)
            sk = res["skipped"][0]
            self.assertEqual((sk["series"], sk["kind"], sk["channel"]), ("b", "flim_decay_fit+phasor", 2))
            self.assertEqual(sk["reason"], why)
            self.assertEqual(sk["flim_image"], "img_4/FLIM")
        finally:
            an.flim_images_of = orig
            sys.modules.pop("lmproc.flim", None)
            if hasattr(lmproc, "flim"):
                delattr(lmproc, "flim")
            if saved is not None:
                sys.modules["lmproc.flim"] = saved


class TestCliAnalyse(unittest.TestCase):
    def test_run_resume_force(self):
        from lmproc import cli
        tmp = tempfile.mkdtemp()
        cfg = base_cfg(tmp)
        wd = cfg["work_dir"]
        os.makedirs(wd)
        d = np.zeros((3, 1, 32, 48), np.uint16) + 100
        d[:, 0, 8:16, 8:24] = 900
        r1 = row_for(tmp, "a1", chans=[dict(index=0, name="GFP", role="FL", colour="green")])
        write_ome(r1["out_tif"], d, "ZCYX", PhysicalSizeX=0.25, PhysicalSizeY=0.25, PhysicalSizeZ=1.0)
        md = os.path.join(tmp, r1["out_folder"], "meta")
        os.makedirs(md, exist_ok=True)
        with open(os.path.join(md, "a1.conversion.json"), "w") as fh:
            json.dump({"status": "ok", "plane_sha256": ["x", "y", "z"]}, fh)
        r2 = row_for(tmp, "a2_not_converted")
        series = pd.DataFrame([r1, r2])
        logs = []
        ns = argparse.Namespace(force=False, match=None, limit=None)
        cli.run_analyse(ns, cfg, wd, series, series, VERSIONS, logs.append)
        idx = pd.read_csv(os.path.join(wd, "reports", "analysis_index.csv"))
        sk = pd.read_csv(os.path.join(wd, "reports", "analysis_skipped.csv"))
        self.assertIn("not converted", sk[sk.series == "a2_not_converted"].reason.iloc[0])
        img = idx[idx.kind == "intensity"]
        # QA rule: every image panel has a scale bar length or a stated reason
        self.assertTrue(all((str(b) not in ("", "nan")) or ("no scale bar" in str(n))
                            for b, n in zip(img.scale_bar_um, img.notes)))
        self.assertIn("z_profile", set(idx.kind))
        # resume: second run analyses nothing, index rows are kept
        logs.clear()
        cli.run_analyse(ns, cfg, wd, series, series, VERSIONS, logs.append)
        self.assertIn("already analysed 1", logs[-1])
        # the names of its figures come from the record: a listing of the folder for each image takes longer the more images it holds
        acfg = an.settings(cfg, REPO)
        with mock.patch.object(an.glob, "glob", side_effect=AssertionError("the folder was listed")):
            status, record, _ = an.analysis_status(r1, acfg)
            self.assertEqual((status, len(an.panel_sides(r1, acfg, record))), ("ok", 1))
        self.assertEqual(an.panel_sides(r1, acfg, {}), an.panel_sides(r1, acfg, record))            # a record without a list
        idx2 = pd.read_csv(os.path.join(wd, "reports", "analysis_index.csv"))
        self.assertEqual(len(idx2), len(idx))
        # --force: re-analysed, previous outputs moved to _superseded (never deleted)
        ns.force = True
        cli.run_analyse(ns, cfg, wd, series, series, VERSIONS, logs.append)
        out = an.analysis_dir(r1, an.settings(cfg, REPO))
        sup = os.path.join(out, "_superseded")
        self.assertTrue(os.path.isdir(sup) and any(f.endswith("a1__ch00_intensity.png") for f in os.listdir(sup)))


    def test_the_reason_names_the_version_that_wrote_the_record(self):
        for version, named in (("1.3.1", True), ("1.2.0", True), (None, True), ("1.4.0", False)):
            said = an.why_an_earlier_reading({"software": {"lmproc": version}} if version else {})
            self.assertEqual("1.3.1 or earlier" in said, named, version)
            self.assertIn("scale bar", said)

    def test_a_changed_setting_is_said(self):
        """KNOWN_ISSUES 122: figures that are there keep the settings that they were made with. One WARNING names the series and the settings;
        without a change, and for settings that change no figure of the image, there is none."""
        import copy
        from lmproc import cli
        tmp = tempfile.mkdtemp()
        cfg = base_cfg(tmp)
        r = row_for(tmp, "a1", "raw/img.ims", chans=[dict(index=0, name="GFP", role="FL", colour="green")])
        write_ome(r["out_tif"], np.arange(32 * 48, dtype=np.uint16).reshape(1, 32, 48), "CYX", PhysicalSizeX=0.25, PhysicalSizeY=0.25)
        md = os.path.join(tmp, r["out_folder"], "meta")
        os.makedirs(md, exist_ok=True)
        with open(os.path.join(md, "a1.conversion.json"), "w") as fh:
            json.dump({"status": "ok", "plane_sha256": ["x"]}, fh)
        series, ns = pd.DataFrame([r]), argparse.Namespace(force=False, match=None, limit=None)

        def warned(change=None, force=False):
            now, logs = copy.deepcopy(cfg), []
            for path, value in (change or {}).items():
                *parents, last = path.split(".")
                d = now
                for k in parents:
                    d = d.setdefault(k, {})
                d[last] = value
            ns.force = force
            cli.run_analyse(ns, now, now["work_dir"], series, series, VERSIONS, logs.append)
            return [x for x in logs if "other settings" in x]
        self.assertEqual(warned(), [])
        self.assertEqual(warned(), [])
        percentile = {"analysis.intensity.background.unknown": {"method": "mip_percentile", "percentile": 50}}
        for change, names in ((percentile, "analysis.intensity.background.unknown.percentile"),
                              ({"render.scale_bar": {"enabled": False}}, "render.scale_bar.enabled")):
            with self.subTest(names=names):
                said = warned(change)
                self.assertEqual(len(said), 1)
                self.assertIn(f"({names}): {r['out_folder']}/a1.", said[0])
        # the figures are made again for another display range, so that their panels are like the PNGs: nothing to say (known issue 185)
        self.assertEqual(warned({"render.fl_percentiles": (20, 80)}), [])
        self.assertEqual(an.analysis_record(r, an.settings(cfg))["render_display"]["fl_percentiles"], [20, 80])
        self.assertEqual(warned(), [])
        self.assertEqual(warned({"analysis.flim": {"max_ram_gb": 2, "fit": {"n_workers": 1, "n_starts": 3}, "phasor": {"median_size": 5}},
                                 "analysis.combined_dir": "all_pdfs", "render.fl_percentiles": (1, 99.99)}), [])       # no FLIM figure
        self.assertEqual(warned(percentile, force=True), [])
        self.assertEqual(warned(percentile), [])
        self.assertEqual(len(warned()), 1)
        # a record of 1.4.0 holds only whether its panels have a scale bar; one of 1.3.1 not even that
        acfg = an.settings(cfg)
        rec = an.analysis_record(r, acfg)
        del rec["render_display"]["scale_bar"]
        off = {**cfg, "render": {**cfg.get("render", {}), "scale_bar": {"enabled": False}}}
        self.assertNotIn("render.scale_bar.enabled", an.other_settings(rec, cfg, acfg))
        self.assertIn("render.scale_bar.enabled", an.other_settings(rec, off, acfg))
        del rec["index"]
        self.assertNotIn("render.scale_bar.enabled", an.other_settings(rec, off, acfg))


class TestSelectTodo(unittest.TestCase):
    def test_match_and_match_base(self):
        """--match filters on source path, --match-base on out_base (both regex, case-insensitive)."""
        from lmproc import cli
        todo = pd.DataFrame(dict(path=["a/2030_01_01_Project.lif"] * 3 + ["b/x_Maximum_Z.vsi"],
                                 out_base=["P__s342_img_4", "P__s425_img_5", "P__s00_img_1", "x__CSMIP"]))
        self.assertEqual(len(cli.select_todo(todo, None, None)), 4)
        self.assertEqual(len(cli.select_todo(todo, r"project\.lif$", None)), 3)
        got = cli.select_todo(todo, r"PROJECT\.lif$", r"_s(342|425)_img_[45]$")
        self.assertEqual(got.out_base.tolist(), ["P__s342_img_4", "P__s425_img_5"])
        self.assertEqual(len(cli.select_todo(todo, None, "csmip")), 1)

    def test_group_in_regex_gives_no_warning(self):
        """A group in --match or --match-base, such as '(a|b)', selects the same rows as before and prints no pandas
        UserWarning ("has match groups"), which Series.str.contains gave for every such expression."""
        import warnings
        from lmproc import cli
        todo = pd.DataFrame(dict(path=["a/2030_01_01_Project.lif"] * 3 + ["b/x_Maximum_Z.vsi"],
                                 out_base=["P__s342_img_4", "P__s425_img_5", "P__s00_img_1", "x__CSMIP"]))
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            a = cli.select_todo(todo, r"(project|maximum)", None)
            b = cli.select_todo(todo, r"(?:PROJECT)\.lif$", r"_s(342|425)_img_([45])$")
            c = cli.select_todo(todo, r"(nothing)", None)
        self.assertEqual([str(w.message) for w in caught], [])
        self.assertEqual(len(a), 4)
        self.assertEqual(b.out_base.tolist(), ["P__s342_img_4", "P__s425_img_5"])
        self.assertTrue(c.empty)
        # all-digit base names (read as text by lmproc.report.read_catalog_csv) and an empty selection
        digits = pd.DataFrame(dict(path=["c/20301201/1.vsi", "c/20301201/2.vsi"], out_base=["20301201", "1234"]))
        self.assertEqual(cli.select_todo(digits, None, r"^(2030)").out_base.tolist(), ["20301201"])
        self.assertTrue(cli.select_todo(todo.iloc[:0], "x", "y").empty)


class ColoursOfTheSpectralWindows(unittest.TestCase):
    def test_only_a_flim_channel_takes_the_colour_of_its_detector(self):
        """A channel without a colour is grey, as in its PNG, also when the camera recorded a red one, or when no detector is recorded."""
        for detector in ("camera 1", None):
            with self.subTest(detector=detector), tempfile.TemporaryDirectory() as tmp:
                rows = [dict(channel=k, name=name, role=role, colour=colour, detector=detector, band_begin_nm=500 + 50 * k, band_end_nm=540 + 50 * k,
                             band_confidence="exact") for k, (name, role, colour) in
                        enumerate((("GFP trans-Golgi", "UNKNOWN", None), ("mCherry", "FL", "red"), ("Lifetime Contrast", "FLIM_AUX", None)))]
                acfg = an.settings(base_cfg(tmp), REPO)
                with mock.patch.object(an, "chan_colour", side_effect=an.chan_colour) as seen:
                    spx.windows_figure("a", dict(channels=rows, lasers=[], meta=dict(source="x"), missing=[]), tmp, acfg, VERSIONS, {})
                self.assertEqual([c.args[0]["colour"] for c in seen.call_args_list][:3], [None, "red", "red"])

    def test_no_text_of_the_figure_covers_another(self):
        """The title covered the names of the lasers, and a line of two sequences had two names on one place (known issue 441)."""
        rows = [dict(channel=k, name=f"c{k}", role="FL", colour="red", band_begin_nm=500 + 50 * k, band_end_nm=530 + 50 * k, band_confidence="exact") for k in range(3)]

        def laser(nm, sequence=0, pct=5.0):
            return dict(wavelength_nm=nm, sequence=sequence, intensity_percent=pct)
        for lasers, n in (([], 1), ([laser(405), laser(488), laser(561.0), laser(638)], 5), ([laser(488, 0), laser(488.00000000000006, 1, 2.0), laser(561, 1)], 3),
                          ([laser(485), laser(488), laser(490), laser(910)], 5), ([laser(910)], 2)):
            texts = []

            def measure(fig, *a, **k):
                fig.canvas.draw()
                ax = fig.axes[0]
                texts.extend((t.get_text(), t.get_window_extent()) for t in [ax._left_title, *ax.texts] if " nm" in t.get_text() and "\u2013" not in t.get_text()
                             or t is ax._left_title)
                return ["a.pdf", "a.png"]
            with self.subTest(lasers=lasers), tempfile.TemporaryDirectory() as tmp, mock.patch.object(an, "save_figure", side_effect=measure):
                spx.windows_figure("a", dict(channels=rows, lasers=lasers, meta=dict(source="x", n_sequences=2), missing=[]), tmp, an.settings(base_cfg(tmp), REPO), VERSIONS, {})
                self.assertEqual(len(texts), n, [t for t, _ in texts])
                for i, (one, a) in enumerate(texts):
                    for two, b in texts[:i]:
                        self.assertFalse(a.overlaps(b), (one, two))
                if n == 3:
                    self.assertIn("488 nm (5 %) seq 0, (2 %) seq 1", [t for t, _ in texts])


    def test_what_was_not_read_is_not_called_absent(self):
        """The figure said that a band is not in the metadata and an excitation not recorded; the .czi and the older .lif state both (known issue 442)."""
        for n in (1, 2, 4):
            rows = [dict(channel=k, name=f"c{k}", role="FL", colour="red", band_begin_nm=None, band_end_nm=None, band_confidence="missing") for k in range(n)]
            texts = []

            def measure(fig, *a, **k):
                fig.canvas.draw()
                ax = fig.axes[0]
                texts.extend((t.get_text(), t.get_window_extent()) for t in [ax._left_title, ax.xaxis.label, *ax.texts])
                return ["a.pdf", "a.png"]
            with self.subTest(channels=n), tempfile.TemporaryDirectory() as tmp, mock.patch.object(an, "save_figure", side_effect=measure):
                spx.windows_figure("a", dict(channels=rows, lasers=[], meta=dict(source="x"), missing=[]), tmp, an.settings(base_cfg(tmp), REPO), VERSIONS, {})
                self.assertEqual([t for t, _ in texts][2:], ["band not read: see spectral_missing.csv"] * n + ["Excitation wavelengths not read: see spectral_missing.csv."])
                for i, (one, a) in enumerate(texts):
                    for two, b in texts[:i]:
                        self.assertFalse(a.overlaps(b), (one, two))
        st = mock.Mock(channels=[{}, dict(emission_nm=520.0)], planes={})
        reasons = [m["reason"] for m in spx.ome_windows(st, [dict(name="a", role="FL"), dict(name="b", role="FL")])["missing"] if m["field"] == "detection_band"]
        self.assertEqual(len(reasons), 2)
        for r in reasons:
            self.assertTrue(r.endswith("the bands that a file of this format can state are not read for this table"), r)

    def test_the_excitation_of_a_czi_is_the_light_and_not_the_best_wavelength_of_the_dye(self):
        """Known issue 475: ZEN writes 353 nm (the dye) where a laser of 405 nm or a lamp of 385 nm was used, and the figure drew 353 nm as recorded at acquisition."""
        from test_czi_names import write_czi

        def source(*nm):
            return "<LightSourcesSettings>" + "".join(f"<LightSourceSettings><Wavelength>{x}</Wavelength></LightSourceSettings>" for x in nm) + "</LightSourcesSettings>"
        lamp = "<IlluminationWavelength><SinglePeak>385</SinglePeak><Ranges>370-400</Ranges></IlluminationWavelength>"
        channels = [("353", source("405.00000000000006")), ("653", source(640, 405)), ("353", source("n/a") + lamp), ("493", ""), ("", source(488)), ("", "")]
        xml = "".join(f"<Channel Id='Channel:{k}'>{f'<ExcitationWavelength>{ex}</ExcitationWavelength>' if ex else ''}{light}</Channel>" for k, (ex, light) in enumerate(channels))
        st = mock.Mock(channels=[dict(excitation_nm=float(ex)) if ex else {} for ex, _ in channels], planes={})
        chans = [dict(name=f"c{k}", role="FL") for k in range(len(channels))]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.czi")
            write_czi(path, [(np.zeros((4, 4), np.uint16), {"C": k}) for k in range(len(channels))], info=f"<Image><Dimensions><Channels>{xml}</Channels></Dimensions></Image>")
            win = spx.detection_windows(dict(path=path), st, chans, {})
            self.assertEqual([[x["nm"] for x in json.loads(c["excitation"])] for c in win["channels"]], [[405.0], [405.0, 640.0], [385.0], [], [488.0], []])
            self.assertEqual([c["vendor_excitation_nm"] for c in win["channels"]], [353.0, 653.0, 353.0, 493.0, None, None])
            self.assertEqual([(x["wavelength_nm"], x["sequence"], x["laser"]) for x in win["lasers"]],
                             [(405.0, 0, "czi LightSourceSettings"), (405.0, 1, "czi LightSourceSettings"), (640.0, 1, "czi LightSourceSettings"),
                              (385.0, 2, "czi IlluminationWavelength (370-400 nm)"), (488.0, 4, "czi LightSourceSettings")])
            self.assertEqual({m["channel"]: m["reason"] for m in win["missing"] if m["field"] == "excitation"},
                             {3: "LmProc finds no light source of the channel in the source file; its ExcitationWavelength (493 nm) can be the best wavelength of the dye and is not shown as the light",
                              5: "LmProc finds no light source of the channel in the source file"})
            for bad, why in ((dict(path=os.path.join(tmp, "gone.czi")), "cannot be read"), (dict(path=path), "names 6 channel(s) and the image has 1")):
                win = spx.detection_windows(bad, st, chans[:1], {})
                self.assertEqual(win["lasers"], [])
                self.assertIn(why, [m["reason"] for m in win["missing"] if m["field"] == "excitation"][0])
        win = spx.detection_windows(dict(path="a.nd2"), st, chans[:1], {})                 # the other formats are as before
        self.assertEqual([(x["wavelength_nm"], x["laser"]) for x in win["lasers"]], [(353.0, "OME ExcitationWavelength")])


if __name__ == "__main__":
    unittest.main()
