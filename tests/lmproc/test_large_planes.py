# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""LmProc `convert`: a plane is read and projected in parts of a limited size (known issue 330; since the version after 1.4.2).

What is tested (made-up pixels):
  - lmproc.convert.rows_at_once: whole tiles, at most READ_BYTES (one row of tiles at least), and never more than up to 1.4.2;
  - Projector gives the same numbers, bit for bit, for bands of any height as for bands of whole bins, which were asked for up to 1.4.2: random
    sizes, types, colour planes, NaN, time points and factors;
  - rows that are missing between two bands are an error, not a wrong picture;
  - `analyse` counts the values of a colour picture tile by tile, with the same result (known issue 334);
  - a tiled image with Bio-Formats (when it is installed): the same planes and projections with bands of one row of tiles as with those of 1.4.2.

    python -m unittest discover -s tests/lmproc -p test_large_planes.py -v      (repository root, env lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import json
import math
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
import tifffile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)
from lmproc import analysis as an  # noqa: E402
from lmproc import channels as ch  # noqa: E402
from lmproc import convert as cv  # noqa: E402
from test_readback_metadata import RENDER_CFG, series_row  # noqa: E402


def projected(planes, max_px, heights):
    """t0 and tmax of planes[t][z], given to Projector in bands of the heights that heights() returns."""
    h, w = planes[0][0].shape[:2]
    spp = planes[0][0].shape[2] if planes[0][0].ndim == 3 else 1
    p = cv.Projector(dict(size_x=w, size_y=h, rgb_channel_count=spp, size_c=spp, size_t=len(planes)), max_px)
    for t, stack in enumerate(planes):
        for a in stack:
            y = 0
            while y < h:
                n = heights(p.f)
                p.add_band(a[y: y + n], y, 0, t)
                y += n
    return p


class TestRowsAtOnce(unittest.TestCase):
    def test_whole_tiles_of_a_limited_size(self):
        self.assertEqual(cv.rows_at_once(512, 11, 83350 * 3), 1024)                  # 1.4 GB up to 1.4.2, 256 MB now
        self.assertEqual(cv.rows_at_once(512, 11, 1000), math.lcm(512, 11))          # small: as before
        self.assertEqual(cv.rows_at_once(512, 3, 10 ** 9), 512)                      # one row of tiles at least
        rng = np.random.default_rng(1)
        for _ in range(500):
            tile, f, row = 16 * int(rng.integers(1, 65)), int(rng.integers(1, 60)), int(rng.integers(1, 10 ** 7))
            n = cv.rows_at_once(tile, f, row)
            self.assertEqual(n % tile, 0)
            self.assertLessEqual(n, math.lcm(tile, f))
            self.assertTrue(n == tile or n * row <= cv.READ_BYTES)


class TestColourPictureInParts(unittest.TestCase):
    def test_the_tiles_hold_each_value_once(self):
        """Known issue 334: `analyse` counts the values of a colour picture tile by tile, and not in the whole plane. The same counts for random
        sizes, tiles, types and planes; the plane as a whole where it is not stored in tiles."""
        rng = np.random.default_rng(334)
        with tempfile.TemporaryDirectory() as tmp:
            for k in range(60):
                n, h, w = int(rng.integers(1, 4)), int(rng.integers(1, 150)), int(rng.integers(1, 150))
                tile = [None, (16, 16), (32, 64), (64, 16)][k % 4]
                dtype = [np.uint8, np.uint16, np.int16, np.float32][int(rng.integers(4))]
                a = rng.integers(0, 120, (n, h, w, 3)).astype(dtype)
                path = os.path.join(tmp, f"{k}.ome.tif")
                tifffile.imwrite(path, a, photometric="rgb", tile=tile, compression=[None, "zlib"][k // 4 % 2], ome=True, metadata=dict(axes="ZYXS"),
                                 byteorder="<>"[k // 8 % 2])
                st = an.OmeStack(path)
                try:
                    self.assertTrue(st.is_rgb)
                    for z in range(n):
                        parts = list(st.parts(z, 0, 0))
                        self.assertEqual(len(parts), 1 if tile is None else -(-h // tile[0]) * -(-w // tile[1]))
                        self.assertEqual({p.dtype for p in parts}, {st.plane(z, 0, 0).dtype})
                    got = an._rgb_pass(st, 0)["rgb_hists"]
                finally:
                    st.close()
                for s, hist in enumerate(got):
                    whole = an.Hist(a.dtype)
                    whole.add(a[..., s])
                    self.assertEqual((hist.n, hist.stats([1, 50, 99])["percentiles"], hist.highest()),
                                     (whole.n, whole.stats([1, 50, 99])["percentiles"], whole.highest()))


class TestProjectorInParts(unittest.TestCase):
    def test_bands_of_any_height_give_the_same_numbers(self):
        rng, factors = np.random.default_rng(330), set()
        for k in range(400):
            h, w, max_px = int(rng.integers(1, 200)), int(rng.integers(1, 200)), int(rng.integers(3, 90))
            shape, dtype = (h, w) + ((3,) if rng.random() < 0.3 else ()), rng.choice([np.uint8, np.int16, np.uint16, np.int32, np.float32, np.float64])
            planes = [[self.plane(rng, shape, dtype) for _ in range(2)] for _ in range(int(rng.integers(1, 3)))]
            with np.errstate(all="ignore"):
                whole = projected(planes, max_px, lambda f: f * 1000)
                fixed = int(rng.integers(1, 70))
                with mock.patch.object(cv, "PROJECTED_BYTES", int(rng.choice([1, 3000, 40000]))):
                    parts = [projected(planes, max_px, lambda f: fixed), projected(planes, max_px, lambda f: int(rng.integers(1, 60)))]
            factors.add(whole.f)
            for p in parts:
                self.assertEqual(p.t0.tobytes(), whole.t0.tobytes(), (k, shape, dtype, max_px))
                self.assertEqual(None if p.tmax is None else p.tmax.tobytes(), None if whole.tmax is None else whole.tmax.tobytes())
        self.assertGreater(len(factors), 20)

    @staticmethod
    def plane(rng, shape, dtype):
        a = rng.normal(0, 3e4, shape)
        if np.issubdtype(dtype, np.integer):
            return np.clip(a, np.iinfo(dtype).min, np.iinfo(dtype).max).astype(dtype)
        a[rng.random(shape) < 0.02] = np.nan
        return a.astype(dtype)

    def test_the_numbers_are_the_means_of_the_bins(self):
        a = np.random.default_rng(2).integers(0, 65535, (97, 61), dtype=np.uint16)
        p = projected([[a]], 9, lambda f: 10)
        want = a[: p.ny * p.f, : p.nx * p.f].reshape(p.ny, p.f, p.nx, p.f).astype(np.float64).mean(axis=(1, 3))
        np.testing.assert_allclose(p.t0[0], want, rtol=1e-6)

    def test_missing_rows_are_an_error(self):
        p = cv.Projector(dict(size_x=20, size_y=20, rgb_channel_count=1, size_c=1, size_t=1), 7)
        p.add_band(np.zeros((4, 20), np.uint8), 0, 0, 0)
        with self.assertRaises(ValueError):
            p.add_band(np.zeros((4, 20), np.uint8), 5, 0, 0)


class TestConvertInSmallBands(unittest.TestCase):
    def test_the_same_planes_and_projections(self):
        try:
            import tifffile
            from lmproc.bf import Source, start_jvm
            start_jvm()
        except Exception as e:
            self.skipTest(f"Bio-Formats or tifffile is not there: {e}")
        tmp = tempfile.mkdtemp(prefix="lmproc_test_")
        path, data = os.path.join(tmp, "a.ome.tif"), np.random.default_rng(3).integers(0, 65535, (2, 301, 203), dtype=np.uint16)
        tifffile.imwrite(path, data, metadata={"axes": "ZYX", "PhysicalSizeX": 0.5, "PhysicalSizeY": 0.5})
        got = []
        for name, limit in ("as_before", 2 ** 40), ("one_row_of_tiles", 1):
            heights, real = set(), cv._read_plane

            def read(src, s, i, *box):
                heights.add(box[3])
                return real(src, s, i, *box)
            with Source(path) as src, mock.patch.object(cv, "READ_BYTES", limit), mock.patch.object(cv, "_read_plane", read):
                row = series_row(os.path.join(tmp, name), base=name)
                row.update(channels=json.dumps(ch.classify_generic(src.series_info(0))), enrich="{}", path=path)
                rep = cv.convert_series(src, row, {"tiff": dict(zlib_level=1, threads=1, tile=16, tile_above=100, bigtiff_above_gb=3.5),
                                                   "render": {**RENDER_CFG, "max_png_px": 29}}, {}, {"lmproc": "test"})
            self.assertEqual(rep["status"], "ok")
            with np.load(rep["projection"]["file"]) as z:
                got.append((rep["plane_sha256"], tifffile.imread(rep["output"]).tobytes(), int(z["bin"]), z["t0"].tobytes()))
            self.assertEqual(max(heights), 176 if limit > 1 else 16)                  # 11 pixels to one, tiles of 16
        self.assertEqual(got[0], got[1])
        self.assertEqual(got[0][1:3], (data.tobytes(), 11))


if __name__ == "__main__":
    unittest.main()
