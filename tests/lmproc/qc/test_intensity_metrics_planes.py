# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
`lmproc.qc intensity-metrics` reads the planes one at a time (known issue 259; since 1.4.2): the numbers are those that the
whole stack in memory gives, to the last digit, and a stack does not have to fit into memory. No Java, made-up images.
    python -m unittest tests.lmproc.qc.test_intensity_metrics_planes -v        (environment lmproc, repository root)
The same comparison with the code of an earlier version, on as many random images as wanted: tools/compare_intensity_metrics.py.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import os
import tempfile
import tracemalloc
import unittest
from unittest import mock

import numpy as np
import pandas as pd
import tifffile

from lmproc.qc import intensity_metrics as im


def median_of(x, parts=3):
    """ExactMedian of x, given in several parts, in another order the second time."""
    m, x = im.ExactMedian(), np.asarray(x, np.float32)
    for p in np.array_split(x, parts):
        m.first(p)
    m.between()
    for p in reversed(np.array_split(x, parts)):
        m.second(p)
    return m.result()


def item(folder, data, detectors=None):
    """Write data (C, Z, Y, X) as an OME-TIFF with its table of `analyse`; returns what process_item takes."""
    tif = os.path.join(folder, "x.ome.tif")
    tifffile.imwrite(tif, data, ome=True, photometric="minisblack", metadata={"axes": "CZYX"})
    n = len(data)
    pd.DataFrame([dict(channel=c, name=f"ch{c}", role="FL", detector_class=(detectors or ["camera"] * n)[c], population=p, mean=0.0,
                       background_method="1st percentile") for c in range(n) for p in ("all_voxels", "mip")]
                 ).to_csv(os.path.join(folder, "x__intensity_stats.csv"), index=False)
    acq = pd.DataFrame([dict(item_id="i1", channel=c, name=f"ch{c}", em_class=im.FL_CLASSES[c], exposure_s=0.1) for c in range(n)])
    return dict(item_id="i1", tif_path=tif, analysis_dir=folder, image_name="x"), acq, folder


class TestExactMedian(unittest.TestCase):
    def test_equal_to_numpy(self):
        rng = np.random.default_rng(259)
        for i in range(300):
            n = int(rng.integers(1, 400))
            x = rng.integers(-300, 3000, n).astype(np.float32) / rng.integers(1, [2, 5, 4000][i % 3], n).astype(np.float32)
            with self.subTest(i=i):
                self.assertEqual(median_of(x), float(np.median(x)))

    def test_two_middle_values_far_apart(self):
        for x in ([-3, 5], [0, 0, 7, 7], [-2.5, -2.5, 1e-5, 65535], [1, np.nextafter(np.float32(1), 2)], [0.5, 0.5], [-7]):
            with self.subTest(x=x):
                self.assertEqual(median_of(x), float(np.median(np.array(x, np.float32))))

    def test_no_value_and_another_second_reading(self):
        self.assertIsNone(median_of([]))
        m = im.ExactMedian()
        m.first(np.array([1, 2, 3], np.float32))
        m.between()
        m.second(np.array([1, 9, 3], np.float32))
        with self.assertRaisesRegex(RuntimeError, "other pixels"):
            m.result()


class TestNumbersOfTheWholeStack(unittest.TestCase):
    def test_masked_values_and_ratios(self):
        rng = np.random.default_rng(3)
        for detectors in (["camera"] * 3, ["photon_counting", "camera", "integrating"]):
            data = rng.poisson(100, (3, 7, 60, 50))
            data[:, :, :40, 10:] += rng.integers(100, 900, (3, 7, 1, 1))
            data = data.astype(np.uint16)
            # a small block: the parts of a plane are put together, too
            with tempfile.TemporaryDirectory() as d, mock.patch.object(im, "BLOCK", 700):
                res = im.process_item(*item(d, data, detectors), force=True)
            mips = {c: data[c].max(axis=0) for c in range(3)}
            bg = {c: 0.0 if detectors[c] == "photon_counting" else float(np.percentile(mips[c], 1, method="inverted_cdf")) for c in range(3)}
            bg_all = {c: 0.0 if detectors[c] == "photon_counting" else float(np.percentile(data[c], 1, method="inverted_cdf")) for c in range(3)}
            mask, _ = im.tissue_mask(mips, bg)
            self.assertGreater(mask.sum(), 0)
            pixels = {(c, "all_voxels"): data[c][:, mask].ravel() for c in range(3)} | {(c, "mip"): mips[c][mask] for c in range(3)}
            for m in res["metrics"]:
                x = pixels[m["channel"], m["population"]]
                self.assertEqual((m["mask_n"], m["mask_bgsub_median"]),
                                 (x.size, float(np.percentile(x, 50, method="inverted_cdf")) - bg[m["channel"]]))
                self.assertAlmostEqual(m["mask_raw_mean"], x.mean(), places=9)
            self.assertEqual(len(res["ratios"]), 12)
            for r in res["ratios"]:
                for end, level in (("", bg), ("_popbg", bg_all if r["population"] == "all_voxels" else bg)):
                    n, d_ = (pixels[r[k], r["population"]].astype(np.float32) - np.float32(level[r[k]]) for k in ("num_channel", "den_channel"))
                    ok = d_ > 0
                    self.assertEqual(r["median_pixel_ratio" + end], float(np.median(n[ok] / d_[ok])))
                    self.assertEqual(r["pixel_ratio_valid_fraction" + end], int(ok.sum()) / ok.size)

    def test_memory_does_not_grow_with_the_number_of_planes(self):
        """Peak of the arrays, as tracemalloc counts them: far below the size of one channel, and the same for 4 times the planes."""
        peaks = []
        for nz in (20, 80):
            data = np.random.default_rng(1).poisson(100, (2, nz, 512, 512)).astype(np.uint16)
            data[:, :, :400] += 500
            with tempfile.TemporaryDirectory() as d:
                args, size = item(d, data), data[0].nbytes
                del data
                im.process_item(*args, force=True)                # what is loaded once is not counted
                tracemalloc.start()
                try:
                    im.process_item(*args, force=True)
                    peaks.append(tracemalloc.get_traced_memory()[1])
                finally:
                    tracemalloc.stop()
        self.assertLess(peaks[1], size / 2)
        self.assertLess(peaks[1], 1.2 * peaks[0])

    def test_a_large_image_is_named_before_the_work(self):
        data = np.arange(2 * 3 * 8 * 9, dtype=np.uint16).reshape(2, 3, 8, 9)
        with tempfile.TemporaryDirectory() as d:
            for limit, said in ((im.NEED_NAMED, False), (1, True)):
                with mock.patch.object(im, "NEED_NAMED", limit), contextlib.redirect_stdout(io.StringIO()) as out:
                    im.process_item(*item(d, data), force=True)
                self.assertEqual("i1: 9 x 8 pixels, 2 channel(s): needs up to about" in out.getvalue(), said)


if __name__ == "__main__":
    unittest.main()
