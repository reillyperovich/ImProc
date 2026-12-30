# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_negative_values.py -- negative grey values and pixels without a number in the projections, the display range
and the PNG (known issue 137; since 1.4.1).

What is tested (offline, no Java: the projection is made by lmproc.convert.Projector from arrays, and the conversion record is
written here)
    * the projection is the maximum over the planes of any numbers, negative ones too, with and without binning, over Z and over
      T; for unsigned images it has the same bytes as before;
    * a NaN in one plane does not hide the numbers of the others; a pixel that is NaN in all planes stays NaN;
    * percentiles, means and voxel numbers of analyse leave such pixels out;
    * the display range is that of the pixels with a finite number, the PNG shows the ramp, and the pixels without a number are
      counted in the row of display_ranges.csv;
    * a projection of 1.4.0 or earlier that can show negative values as 0 is not taken as done and not drawn; one that cannot
      (an unsigned image, or no pixel at 0) is, so that no archive is converted again without a reason.
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc -p test_negative_values.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
import pandas as pd
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)

from PIL import Image  # noqa: E402

from lmproc import analysis as an  # noqa: E402
from lmproc import cli  # noqa: E402
from lmproc import convert as cv  # noqa: E402
from lmproc import render as rd  # noqa: E402
import test_analysis as ta  # noqa: E402
from test_cli_strict import filled  # noqa: E402
from test_display_groups import FOLDER, render_cfg  # noqa: E402

CHANNEL = [{"index": 0, "name": "GFP", "role": "FL", "colour": "green"}]
Y, X = np.mgrid[0:48, 0:96]
RAMP = (X - 48).astype(np.float32)                                        # -48 to 47


def projector(planes, max_px=2048):
    """Projector fed with planes[t][z] of one channel, in two bands each."""
    t, z, (ny, nx) = len(planes), len(planes[0]), planes[0][0].shape
    p = cv.Projector(dict(size_x=nx, size_y=ny, size_c=1, size_t=t, size_z=z, rgb_channel_count=1), max_px)
    for i, stack in enumerate(planes):
        for a in stack:
            for y0 in (0, ny // 2):
                p.add_band(a[y0:y0 + ny // 2], y0, 0, i)
    return p


class TestTheProjection(unittest.TestCase):
    def test_negative_values_stay(self):
        for dtype in (np.float32, np.float64, np.int16, np.int32, np.int8):
            a = RAMP.astype(dtype)
            with self.subTest(dtype=dtype.__name__):
                p = projector([[a, a - 5], [a + 3, a]])
                np.testing.assert_array_equal(p.t0[0], RAMP)
                np.testing.assert_array_equal(p.tmax[0], RAMP + 3)
        np.testing.assert_array_equal(projector([[RAMP - 100]]).t0[0], RAMP - 100)              # nothing above 0
        np.testing.assert_array_equal(projector([[RAMP]], max_px=48).t0[0], RAMP.reshape(24, 2, 48, 2).mean(axis=(1, 3)))

    def test_unsigned_images_as_before(self):
        rng = np.random.default_rng(1)
        planes = [[rng.integers(0, 4096, (48, 96), dtype=np.uint16) for _ in range(3)] for _ in range(2)]
        p = projector(planes)
        self.assertEqual(p.t0[0].tobytes(), np.max(planes[0], axis=0).astype(np.float32).tobytes())
        self.assertEqual(p.tmax[0].tobytes(), np.max(planes, axis=(0, 1)).astype(np.float32).tobytes())

    def test_nan_hides_no_number(self):
        a, b = RAMP.copy(), RAMP - 7
        a[5, 6] = a[7, 8] = b[7, 8] = np.nan
        p = projector([[a, b]]).t0[0]
        self.assertEqual((p[5, 6], bool(np.isnan(p[7, 8])), int(np.isnan(p).sum())), (6 - 48 - 7, True, 1))


class TestTheNumbersOfAnalyse(unittest.TestCase):
    def test_pixels_without_a_number_do_not_count(self):
        a = RAMP.copy()
        a[0, 0], a[0, 1], a[0, 2] = np.nan, np.inf, -np.inf
        self.assertEqual(an.percentile_exact(a, 1), np.percentile(a[np.isfinite(a)], 1, method="inverted_cdf"))
        self.assertTrue(np.isnan(an.percentile_exact(np.full(4, np.nan), 50)))
        self.assertEqual(an.percentile_exact(np.arange(-5, 6, dtype=np.int16), 0), -5)
        h = an.Hist(np.float32)
        h.add(a)
        s = h.stats([1, 99])
        self.assertEqual((h.n, s["n"], s["min"], s["max"]), (a.size - 3, a.size - 3, -48, 47))


    def test_the_tables_of_an_image_with_pixels_without_a_number(self):
        """Known issue 137: up to 1.4.0 one pixel without a number in a floating-point image left the whole image without a table or figure."""
        a = np.stack([np.stack([RAMP + 100 * t + 10 * z for z in range(3)]) for t in range(2)]).astype(np.float32)      # T Z Y X
        a[0, 0, 3, 4] = a[1, 2, 40, 90] = np.nan                               # in one plane: the others have a number there
        a[:, :, 7, 8] = np.nan                                                 # in every plane
        for data, axes in ((a, "TZYX"), (a[0], "ZYX")):                        # the maximum over Z and T, and over Z
            with self.subTest(axes=axes), tempfile.TemporaryDirectory() as tmp:
                cfg = ta.base_cfg(tmp)
                acfg = an.settings(cfg, ta.REPO)
                acfg["intensity"]["projection"] = "z_and_t"
                row = ta.row_for(tmp, "f", chans=CHANNEL)
                ta.write_ome(row["out_tif"], data, axes, PhysicalSizeX=0.5, PhysicalSizeY=0.5, PhysicalSizeZ=2.0, TimeIncrement=1.0)
                res = an.analyse_series(row, cfg, ta.VERSIONS, acfg)
                self.assertEqual((res["status"], res["errors"]), ("ok", []))

                def table(name):
                    return pd.read_csv(os.path.join(an.analysis_dir(row, acfg), f"f__{name}.csv"))
                stats = table("intensity_stats").set_index("population")
                top = np.fmax.reduce(data.reshape(-1, *RAMP.shape))
                for population, values in (("all_voxels", data), ("mip", top)):
                    values = values[np.isfinite(values)].astype(np.float64)
                    got = stats.loc[population]
                    self.assertEqual((got.n_pixels, got["min"], got["max"]), (values.size, values.min(), values.max()), population)
                    np.testing.assert_allclose((got["mean"], got["sd"]), (values.mean(), values.std()), rtol=1e-6, err_msg=population)
                self.assertEqual(stats.loc["mip"].n_pixels, RAMP.size - 1)     # a number in any plane is not hidden by a NaN
                for name, planes in (("z_profile", data.reshape(-1, 3, *RAMP.shape)[0]), ("t_profile", data)):
                    if name == "z_profile" or axes == "TZYX":
                        got, kept = table(name), [p[np.isfinite(p)].astype(np.float64) for p in planes]
                        self.assertEqual(got.n_pixels.tolist(), [k.size for k in kept], name)
                        np.testing.assert_allclose(got["mean"], [k.mean() for k in kept], rtol=1e-6, err_msg=name)
                        with open(os.path.join(an.analysis_dir(row, acfg), f"f__{name}.json"), encoding="utf8") as fh:
                            side, left_out = json.load(fh), sum(p.size - k.size for p, k in zip(planes, kept))
                        self.assertEqual((side["n_pixels_per_plane"], side["n_pixels_without_a_number"]), (RAMP.size, left_out))        # known issue 285
                        self.assertIn(f"{left_out} pixels of all planes and channels hold no finite number", " ".join(side["notes"]))


    def test_the_mean_in_the_mask_with_an_infinite_pixel(self):
        a = np.random.default_rng(3).normal(100, 10, (80, 120)).astype(np.float32)
        a[20:40, 20:60] += 200
        a[5, 6] = np.inf
        with tempfile.TemporaryDirectory() as tmp:
            cfg, row = ta.base_cfg(tmp), ta.row_for(tmp, "f", chans=CHANNEL)
            ta.write_ome(row["out_tif"], a, "YX", PhysicalSizeX=0.5, PhysicalSizeY=0.5)
            acfg = an.settings(cfg, ta.REPO)
            res = an.analyse_series(row, cfg, ta.VERSIONS, acfg)
            self.assertEqual((res["status"], res["errors"]), ("ok", []))
            got = pd.read_csv(os.path.join(an.analysis_dir(row, acfg), "f__intensity_stats.csv")).set_index("population").loc["mip"]
        signal = a[np.isfinite(a) & (a > got.otsu_threshold)].astype(np.float64)
        self.assertGreaterEqual(signal.size, 790)
        self.assertEqual(got.otsu_mask_n_pixels, signal.size)
        np.testing.assert_allclose((got.mean_in_mask, got.sd_in_mask), (signal.mean(), signal.std()), rtol=1e-3)

    def test_an_image_without_any_number_says_so(self):
        """Up to 1.4.0 the error was ValueError('cannot convert float NaN to integer')."""
        with tempfile.TemporaryDirectory() as tmp:
            cfg, row = ta.base_cfg(tmp), ta.row_for(tmp, "f", chans=CHANNEL)
            ta.write_ome(row["out_tif"], np.where(Y % 2, np.nan, np.inf).astype(np.float32), "YX", PhysicalSizeX=0.5, PhysicalSizeY=0.5)
            with self.assertRaisesRegex(ValueError, "channel 0 has no pixel with a number in it"):      # the run goes on, exit code 1
                an.analyse_series(row, cfg, ta.VERSIONS, an.settings(cfg, ta.REPO))


class TestThePicture(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="lmproc_negative_")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.meta = os.path.join(self.root, FOLDER, "meta")
        os.makedirs(self.meta)
        self.cfg = render_cfg()

    def series(self, base, plane, pixel_type="float", now=True):
        """The projection of `plane` and its record as this version writes them, or (now=False) as 1.4.0 did: from 0 on."""
        p = projector([[plane]])
        if not now:
            p.t0 = np.maximum(np.zeros_like(p.t0), p.t0)
        p.save(os.path.join(self.meta, base + ".proj.npz"), {
            "channels": CHANNEL, "bin": 1, "size_t": 1, "size_z": 1, "physical_size_x_um": 0.25, "physical_size_y_um": 0.25})
        rec = {"status": "ok", "source_series": 0, "source": base + ".ims", "series_info": {"pixel_type": pixel_type},
               "projection": {"values": cv.PROJECTION_VALUES} if now else {}}
        with open(os.path.join(self.meta, base + ".conversion.json"), "w", encoding="utf8") as fh:
            json.dump(rec, fh)
        return dict(series=0, out_base=base, out_folder=FOLDER, path=base + ".ims", name=base, action="convert", construct="",
                    out_tif=os.path.join(self.root, FOLDER, "tif", base + ".ome.tif"),
                    out_png_dir=os.path.join(self.root, FOLDER, "png"), enrich=float("nan"))

    def grey(self, row):
        rows, _ = rd.render_series(row, self.cfg, {"lmproc": "test"})
        hit, = [r for r in rows if r["variant"].endswith("_grey")]
        with Image.open(hit["png"]) as im:
            return np.asarray(im.convert("RGB"))[..., 0].astype(int), hit

    def test_a_ramp_through_zero(self):
        got, row = self.grey(self.series("ramp", RAMP))
        lo, hi = np.percentile(RAMP, [1, 99.99])
        self.assertEqual((row["lo"], row["hi"]), (lo, hi))
        want = (np.clip((RAMP - lo) / (hi - lo), 0, 1) * 255 + 0.5).astype(int)
        self.assertLessEqual(abs(got - want).max(), 1)
        self.assertNotIn("not_finite_px", row)

    def test_nan_and_infinite_pixels(self):
        a = RAMP.copy()
        a[0, 0], a[0, 95], a[1, 0], a[1, 1] = np.nan, np.nan, np.inf, -np.inf
        got, row = self.grey(self.series("holes", a))
        fin = a[np.isfinite(a)]
        self.assertEqual((row["lo"], row["hi"], row["not_finite_px"]), (*np.percentile(fin, [1, 99.99]), 4))
        self.assertEqual([got[0, 0], got[0, 95], got[1, 0], got[1, 1], got[10, 95]], [0, 0, 255, 0, 255])
        self.assertGreater(got[10, 60], got[10, 40])
        got, row = self.grey(self.series("nothing", np.full((48, 96), np.nan, np.float32)))
        self.assertEqual((got.max(), row["lo"], row["hi"], row["not_finite_px"]), (0, 0.0, 1.0, 48 * 96))

    def test_one_value_is_not_taken_for_no_signal(self):
        """Known issue 279: a wholly saturated projection is drawn black, like one that holds nothing; now the run says which it is."""
        nearly = np.full((48, 96), 255, np.uint8)
        nearly[0, :10] = 7                                     # 0.2 % of the pixels, below the first percentile
        some = np.zeros((48, 96), np.uint8)
        some[5, 5] = 9
        rows = []
        for base, plane, value in (("full", np.full((48, 96), 255, np.uint8), 255), ("nearly", nearly, 255), ("empty", np.zeros((48, 96), np.uint8), None),
                                   ("ramp8", np.tile(np.arange(96, dtype=np.uint8), (48, 1)), None), ("spot", some, None)):
            with self.subTest(base):
                rows.append(self.series(base, plane, "uint8"))
                os.makedirs(os.path.dirname(rows[-1]["out_tif"]), exist_ok=True)
                with open(rows[-1]["out_tif"], "wb") as fh:          # `render` looks whether it is there, and does not read it
                    fh.write(b"x")
                got, row = self.grey(rows[-1])
                self.assertEqual(row.get("all_black_value"), value)
                if value:
                    self.assertEqual(got[1:, :].max(), 0)
        cfg = filled(self.root)
        cfg.update(output_root=self.root, work_dir=os.path.join(self.root, "_pipeline"))
        os.makedirs(cfg["work_dir"], exist_ok=True)
        pd.DataFrame(rows).assign(catalog_version="1.4.1", series_class="raw").to_csv(os.path.join(cfg["work_dir"], "catalog_series.csv"), index=False)
        with open(os.path.join(self.root, "c.yaml"), "w", encoding="utf8") as fh:
            yaml.safe_dump(cfg, fh)
        with mock.patch("lmproc.bf.start_jvm"), mock.patch.object(cli, "collect_versions", return_value={"lmproc": "test", "git_commit": "x"}), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["--config", os.path.join(self.root, "c.yaml"), "--steps", "render"]), 0)
        with open(os.path.join(cfg["work_dir"], "run.log"), encoding="utf8") as fh:
            said = [line for line in fh if "drawn all black" in line]
        self.assertEqual(len(said), 1)
        self.assertRegex(said[0], r"WARNING render: 2 channel\(s\) .*full \(.*: 255\), .*nearly \(.*: 255\)$")

    def test_a_projection_of_an_earlier_version(self):
        old = self.series("old", RAMP, now=False)
        with self.assertRaisesRegex(ValueError, "known issue 137.*run convert"):
            rd.render_series(old, self.cfg, {})
        P, _, said = an.load_projection(old, None, "t0")                  # the figures take the OME-TIFF instead
        self.assertIsNone(P)
        self.assertIn("recomputed from OME-TIFF", said)
        for base, plane, kind in (("above", RAMP + 49, "float"), ("unsigned", np.maximum(RAMP, 0), "uint16")):
            with self.subTest(base=base):
                row = self.series(base, plane, kind, now=False)
                self.assertEqual(rd.render_series(row, self.cfg, {})[0][0]["base"], base)
                self.assertIsNotNone(an.load_projection(row, None, "t0")[0])

    def test_convert_makes_it_again(self):
        """resume_state, which decides whether a series is done."""
        for base, plane, now, done in (("old", RAMP, False, False), ("above", RAMP + 49, False, True), ("new", RAMP, True, True)):
            with self.subTest(base=base):
                row = self.series(base, plane, now=now)
                os.makedirs(os.path.dirname(row["out_tif"]), exist_ok=True)
                with open(row["out_tif"], "wb") as fh:
                    fh.write(b"tif")
                with open(cv.record_path(row), encoding="utf8") as fh:
                    rec = json.load(fh)
                rec.update(output_bytes=3, output_sha256=cv.file_sha256(row["out_tif"]))
                with open(cv.record_path(row), "w", encoding="utf8") as fh:
                    json.dump(rec, fh)
                got, why = cv.resume_state(row)
                self.assertEqual((got, why.startswith(cv.RESUME_CUT_AT_ZERO)), (done, not done), why)


if __name__ == "__main__":
    unittest.main()
