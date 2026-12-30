# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_unnoticed_values.py -- values of LmProc at which a small change of the code was noticed by no test.

What is tested (offline, no Java; made-up data only). Each test fails when the line that it names is changed:
    * analysis.py: the default percentiles of the table and of the figure; TiffData without FirstZ, FirstC, FirstT or IFD;
      an image that states one significant bit;
    * flim.py: the deviance of a decay with bins of one photon; which bin is a second peak (detect_satellite);
      the starts of a fit at a shorter and at a longer lifetime than the first guess;
    * render.py: the share of saturated pixels of a colour picture;
    * scalebar.py: the dark frame round the bar has one width on all four sides;
    * spectral.py: the exposure time in the table is that of the first plane.
No test, because the result is the same or nearly the same with the change:
    * flim.py, periodic_decay(), the number of pulses that are added one by one: the closed form gives the others, to the last digits;
    * flim.py, fit_decay(), first guess of the background and of the lifetime: 144 made-up decays, also of few photons and of lifetimes
      longer than the laser period, had the same likelihood with and without the change (to 0.1);
    * scalebar.py, holds_along_x_only(), `>` or `>=`: y / x - 1 is a multiple of 2^-53 near 0.01, and the number 0.01 of the program is
      none, so the two are never equal.
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc -p test_unnoticed_values.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import re
import sys
import tempfile
import unittest
from types import SimpleNamespace

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)
sys.path.insert(0, HERE)

import test_colour_camera as camera  # noqa: E402
from lmproc import analysis as an  # noqa: E402
from lmproc import flim, scalebar, spectral  # noqa: E402


class TestIntensity(unittest.TestCase):
    def test_the_default_percentiles_are_those_of_the_document(self):
        with open(os.path.join(REPO, "docs", "lmproc", "ANALYSIS_METHODS.md"), encoding="utf-8") as fh:
            text = " ".join(fh.read().split())
        said = re.search(r"`intensity\.table_percentiles` \(([^)]*)\)", text).group(1)
        self.assertEqual(an.DEFAULTS["intensity"]["table_percentiles"], [float(p) for p in said.split(",")])
        self.assertEqual(an.DEFAULTS["intensity"]["table_percentiles"], [0.1, 1, 5, 25, 50, 75, 95, 99, 99.9, 99.99])
        self.assertEqual(an.DEFAULTS["intensity"]["percentiles"], [1, 50, 99, 99.99])

    def test_what_tiffdata_leaves_out_is_the_first(self):
        """OME: FirstZ, FirstC, FirstT and IFD are 0 when they are not there. The planes lie in another order than DimensionOrder says."""
        import tifffile
        data = ('<TiffData FirstC="0" PlaneCount="1"/>'                                   # no IFD, FirstZ, FirstT: plane 0, 0, 0 on page 0
                '<TiffData FirstZ="1" IFD="1" PlaneCount="1"/>'                           # no FirstC, FirstT
                '<TiffData FirstC="1" IFD="2" PlaneCount="1"/>'                           # no FirstZ, FirstT
                '<TiffData FirstC="1" FirstZ="1" IFD="3" PlaneCount="1"/>')               # no FirstT
        xml = ('<?xml version="1.0" encoding="UTF-8"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06"><Image ID="Image:0"><Pixels ID="Pixels:0" '
               'DimensionOrder="XYCZT" Type="uint8" SizeX="4" SizeY="4" SizeC="2" SizeZ="2" SizeT="1"><Channel ID="Channel:0:0"/><Channel ID="Channel:0:1"/>'
               f'{data}</Pixels></Image></OME>')
        with tempfile.TemporaryDirectory(prefix="lmproc_unnoticed_") as d:
            p = os.path.join(d, "a.ome.tif")
            with tifffile.TiffWriter(p) as tw:
                for k in range(4):
                    tw.write(np.full((4, 4), 10 * k, np.uint8), photometric="minisblack", description=xml if k == 0 else None, metadata=None, contiguous=False)
            st = an.OmeStack(p)
            try:
                self.assertEqual(st.map, {(0, 0, 0): 0, (1, 0, 0): 1, (0, 1, 0): 2, (1, 1, 0): 3})
                self.assertEqual([int(st.plane(z, c, 0)[0, 0]) for z, c in ((0, 0), (1, 0), (0, 1), (1, 1))], [0, 10, 20, 30])
            finally:
                st.tf.close()

    def test_one_significant_bit(self):
        self.assertEqual(an.saturation_value(np.dtype("uint8"), 1), (1.0, "2^1-1 (OME SignificantBits = 1)"))
        self.assertEqual(an.saturation_value(np.dtype("uint8"), None)[0], 255.0)


class TestLifetime(unittest.TestCase):
    def test_the_deviance_counts_bins_of_one_photon(self):
        step, period = 0.25, 12.5
        t = (np.arange(50) + 0.5) * step
        mu = flim.DecayModel(t, step, period, 1).mu(np.array([300.0, 1.5, 2.0, 0.15, 0.6]))
        y = np.random.default_rng(5).poisson(mu).astype(float)
        self.assertGreater((y == 1).sum(), 5)
        self.assertGreater((y == 0).sum(), 5)
        r = flim.fit_decay(y, t * 1e-9, step * 1e-9, period * 1e-9, 1, flim.settings({})["fit"])
        fitted = r["_arrays"]["mu"]
        want = 2 * sum((n * np.log(n / m) if n else 0.0) - (n - m) for n, m in zip(y, fitted))      # a bin without a photon has no logarithm
        self.assertAlmostEqual(r["deviance"], want, delta=1e-9 * abs(want))

    def as_likely_as_the_truth(self, seed, lifetime, photons, peak):
        """A lifetime longer than the laser period and few photons: the search ends in the best curve from some of its starts only. The best fit is at
        least as likely as the curve from which the decay was made."""
        step, period = 12.5 / 128, 12.5
        t = (np.arange(128) + 0.5) * step
        mu = flim.DecayModel(t, step, period, 1).mu(np.array([photons / lifetime, lifetime, peak, 0.12, 1.0]))
        y = np.random.default_rng(seed).poisson(mu).astype(float)
        fit = flim.fit_decay(y, t * 1e-9, step * 1e-9, period * 1e-9, 1, flim.settings({})["fit"])
        self.assertLess(fit["nll"], flim._nll(y, mu))

    def test_the_search_also_starts_at_a_shorter_lifetime(self):
        self.as_likely_as_the_truth(seed=1, lifetime=20.0, photons=2e3, peak=0.2)         # without that start: 31 less likely, 6 ns

    def test_the_search_also_starts_at_a_longer_lifetime(self):
        self.as_likely_as_the_truth(seed=36, lifetime=15.0, photons=3e3, peak=0.3)        # without that start: 53 less likely, 0.01 ns

    def second_peak(self, change):
        """The bin of the second peak that is found, or None, in a flat decay after a main peak with other counts in some bins."""
        y = np.full(64, 100.0)
        y[5] = 10000.0
        for k, n in change.items():
            y[k] = n
        found = flim.detect_satellite(y, np.arange(64) * 0.2, flim.settings({})["fit"])
        return found and round(found["t_ns"] / 0.2)

    def test_a_second_peak_is_the_maximum_of_the_three_bins_on_each_side(self):
        """The main peak is bin 5; bin 13 is the first one that is far enough from it."""
        self.assertEqual(self.second_peak({13: 500}), 13)
        self.assertEqual(self.second_peak({13: 500, 9: 700}), 13)                          # four bins before: does not count
        self.assertIsNone(self.second_peak({13: 500, 11: 700}))                            # two bins before: does

    def test_a_second_peak_rises_over_the_bins_before_it(self):
        """The edge at which a plateau ends is higher than what follows, and no peak."""
        self.assertIsNone(self.second_peak({k: 500 for k in range(6, 41)}))


class TestColourPicture(unittest.TestCase):
    """The share of saturated pixels in display_ranges.csv holds the pixels that have the highest value itself."""
    setUp, draw = camera.TestColourCamera.setUp, camera.TestColourCamera.draw

    def share(self, top, kind, **kw):
        a = np.zeros((10, 10, 3))
        a[0] = top                                                                        # one row of ten is at the top in all three colours
        return self.draw(a, kind, **kw)["rgb"][1]["saturated_fraction"]

    def test_eight_bits(self):
        self.assertAlmostEqual(self.share(255, "uint8"), 0.1)
        self.assertEqual(self.share(254, "uint8"), 0.0)

    def test_more_bits(self):
        self.assertAlmostEqual(self.share(4095, "uint16", ome_bits=12, ext=".oir"), 0.1)
        self.assertEqual(self.share(4094, "uint16", ome_bits=12, ext=".oir"), 0.0)


class TestScaleBar(unittest.TestCase):
    def test_the_frame_has_one_width_on_all_sides(self):
        sb = scalebar.settings({"scale_bar": {"label": False}})
        grey = np.full((400, 600), 128, np.uint8)
        got, g = scalebar.burn(grey, 50.0, 0.5, sb)
        self.assertNotIn("problem", g)
        o = g["outline"]
        self.assertGreater(o, 0)
        changed = np.argwhere((got != 128).any(axis=2))
        self.assertEqual((changed.min(axis=0).tolist(), changed.max(axis=0).tolist()),
                         ([g["y0"] - o, g["x0"] - o], [g["y1"] - 1 + o, g["x1"] - 1 + o]))
        white = np.argwhere((got == np.array(sb["bar_rgb"])).all(axis=2))
        self.assertEqual((white.min(axis=0).tolist(), white.max(axis=0).tolist()), ([g["y0"], g["x0"]], [g["y1"] - 1, g["x1"] - 1]))


class TestExposure(unittest.TestCase):
    def test_the_exposure_time_is_that_of_the_first_plane(self):
        planes = {(z, c, t): dict(exposure_s=0.1 * (1 + c) + z + 10 * t) for z in range(2) for c in range(2) for t in range(2)}
        st = SimpleNamespace(channels=[{}, {}], planes=planes)
        w = spectral.ome_windows(st, [dict(name="a", role="FL"), dict(name="b", role="TL")])
        self.assertEqual([c["exposure_s"] for c in w["channels"]], [0.1, 0.2])


if __name__ == "__main__":
    unittest.main()
