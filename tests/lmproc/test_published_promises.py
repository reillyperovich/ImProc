# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_published_promises.py -- sentences of the public documents of LmProc that had no test of their own.

Each test gives the sentence word for word, and the document it stands in, in its docstring. The tests hold the program to
the sentence: when one of them fails, the program is to be put right, not the test.

What is tested (all files are made here; no microscope file, no network)
    TestIntensityFigures      ANALYSIS_METHODS.md: the image panel is linear and grey (a panel without a scale bar:
                              test_analysis.py); one bin for each grey value while the values of an image span at most 1024
                              (images that span more are not tested here)
    TestStoredLifetimeMaps    FLIM_METHODS.md, sections 1 and 2: the unit of each map of LAS X is compared with the file; the
                              results of LAS X are named as such and kept out of the fits of lmproc; the photon limit of the
                              map statistics; maps with several planes in Z have the lifetime of the planes, not its sum
    TestSettingsOfTheAnalysis KNOWN_ISSUES 122: `--steps analyse --force` after a change under `analysis:`
    TestTheDisplayCopy        WORKFLOW.md 3.3: `render` leaves the OME-TIFF, the projection and the records as they are
    TestTwoRunsAtOnce         KNOWN_ISSUES 80: a conversion that is overtaken by one of a second run gives no wrong image
    TestAnalyseThatEnds       KNOWN_ISSUES 123: a process that ends at a figure, without a message
    TestVendorKeysAndAnnotation  lmproc/README.md and WORKFLOW.md 3.1: every key of Bio-Formats is stored; the sample annotation
                              changes no pixel, role or colour. Needs Java and Bio-Formats, and is skipped without them.
    TestNoNetworkConnection   README.md: no command but two uses the network, also when the XML of an image names an address. Needs Java.
    TestSmallColourImages     WORKFLOW.md 3.1: a small colour image is converted like any other (known issue 194). Needs Java too.
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc -p test_published_promises.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import datetime as dt
import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

import numpy as np
import pandas as pd
import tifffile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)
sys.path.insert(0, HERE)
from lmproc import analysis as an  # noqa: E402
from lmproc import flim as F  # noqa: E402
import lif_files as lif  # noqa: E402
import test_analysis as ta  # noqa: E402
import test_core_failure_reporting as core  # noqa: E402
import test_names_and_leftovers as tn  # noqa: E402


def digests(*folders):
    """{path: SHA-256} of every file below these folders."""
    return {p: hashlib.sha256(core.read_bytes(p)).hexdigest() for top in folders for d, _, names in os.walk(top)
            for p in (os.path.join(d, n) for n in names)}


def load_json(path):
    with open(path, encoding="utf8") as fh:
        return json.load(fh)


class TestIntensityFigures(unittest.TestCase):
    def analyse(self, data, base="x", **md):
        """The figure of a single-channel image: (the image panel as it is drawn, RGB; its side file; its table)."""
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        cfg = ta.base_cfg(os.path.realpath(d.name))
        acfg = an.settings(cfg, REPO)
        row = ta.row_for(cfg["output_root"], base, chans=[dict(index=0, name="GFP", role="FL", colour="green")])
        ta.write_ome(row["out_tif"], data[None], "CYX", **md)
        drawn = []

        def keep(fig, stem, *more, _save=an.save_figure):
            if stem.endswith("_intensity"):
                panel, = fig.axes[0].images
                drawn.append(panel.to_rgba(panel.get_array(), bytes=True)[..., :3].astype(int))
            return _save(fig, stem, *more)
        with mock.patch.object(an, "save_figure", keep):
            an.analyse_series(row, cfg, ta.VERSIONS, acfg)
        stem = os.path.join(an.analysis_dir(row, acfg), base + "__ch00_intensity")
        return drawn[0], load_json(stem + ".json"), pd.read_csv(stem + ".csv")

    def test_the_image_panel_is_linear_and_grey(self):
        """ANALYSIS_METHODS.md: "No non-linear adjustment was applied". A staircase of 20 grey levels: each step of the panel has
        the grey that a straight line between the two ends of the display range gives."""
        steps = np.linspace(100, 4000, 20).round().astype(np.uint16)
        panel, side, _ = self.analyse(np.repeat(np.repeat(steps[None], 60, 0), 8, 1), PhysicalSizeX=0.25, PhysicalSizeY=0.25,
                                      SignificantBits=12)
        self.assertIsNotNone(side["display"]["scale_bar"])                      # drawn in the lower part of the panel
        lo, hi = side["display"]["lo"], side["display"]["hi"]
        self.assertLessEqual((lo, 3900), (150, hi))
        want = np.clip((steps - lo) / (hi - lo), 0, 1) * 255
        for y in (5, 20):
            got = panel[y, 4::8]
            self.assertEqual(got.shape, (20, 3))
            self.assertTrue((got == got[:, :1]).all(), got.tolist())            # grey
            self.assertLessEqual(np.abs(got[:, 0] - want).max(), 1.0, (got[:, 0].tolist(), want.round(1).tolist()))

    def test_one_bin_for_each_grey_value(self):
        """ANALYSIS_METHODS.md: "integer histograms are summed into equal integer-width bins so that at most
        `intensity.histogram_max_bins` (1024) bins are drawn". Here for images whose values span at most 1024."""
        rng = np.random.default_rng(1)
        for dtype, low, high in ((np.uint8, 0, 256), (np.uint16, 30000, 31024), (np.int16, -500, 524)):
            with self.subTest(dtype=dtype.__name__):
                data = rng.integers(low, high, (60, 80)).astype(dtype)
                data[0, :2] = low, high - 1
                _, _, table = self.analyse(data, PhysicalSizeX=0.25, PhysicalSizeY=0.25)
                bins = table[table.marker == "histogram"]
                values, counts = np.unique(data, return_counts=True)
                self.assertEqual(set(bins.bin_hi - bins.bin_lo + 1), {1})
                self.assertEqual((len(bins), bins["count"].sum()), (high - low, data.size))
                found = bins.set_index("bin_lo")["count"]
                self.assertEqual(found[found > 0].to_dict(), dict(zip(values.astype(float), counts)))


# ---------------------------------------------------------------------------------------------- lifetime maps of LAS X
FREQ, STEP, BINS = 80e6, 97e-12, 128
TAU, LASX_TAU = 2.4, 7.5                                 # ns: the stored decay, and what the maps and the fit of LAS X say


class Map:
    """One map that LAS X stored below a FLIM image: 16-bit floating point, (channel, y, x), in ns for the times."""

    def __init__(self, name, values, factor, uuid):
        attachment = f'<Attachment Name="F16" FactorF32ToF16="{factor!r}" />' if factor else ""
        self.xml_element = ET.fromstring(f"<Element><Data><Image>{attachment}</Image></Data></Element>")
        self.name, self.path, self.uuid, self.a = name, "scan/FLIM/" + name, uuid, np.asarray(values, "f2")[None]
        self.dims = ("C", "Z", "Y", "X") if self.a.ndim == 4 else ("C", "Y", "X")
        self.shape, self.dtype, self.nbytes = self.a.shape, self.a.dtype, self.a.nbytes

    def asarray(self, out=None):
        return self.a.copy()


class TestStoredLifetimeMaps(unittest.TestCase):
    """analyse_lif_flim on a stand-in for a .lif: one detector, its stored decay of 2.4 ns, and maps and a fit of LAS X that
    say 7.5 ns, so that no value of the one can pass for a value of the other."""
    HALF = np.repeat([[LASX_TAU, 4.0]], 24, 1).reshape(1, 48) * np.ones((32, 1))             # ns; left 7.5, right 4.0

    def run_flim(self, photons=None, factor=1e9, highest=LASX_TAU, mean=(LASX_TAU + 4.0) / 2, times=None, more=(), phasor=False, pulses=FREQ, counts=None):
        """factor: what the file states for its 16-bit times; highest, mean: the statistics in its XML, in ns; times: the maps, in ns;
        more: names of further maps with the values of `times`; phasor: the two maps of the phasor, with that of the stored decay in each pixel,
        or the values of the two; counts: the stored decay, in place of the made one of 2.4 ns."""
        times = self.HALF if times is None else times
        import liffile
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        rng = np.random.default_rng(0)
        t = 1.6e-9 + rng.normal(0, 8e-11, 300_000) + rng.exponential(TAU * 1e-9, 300_000)
        counts = np.histogram(t % (1 / FREQ), BINS, (0, BINS * STEP))[0] if counts is None else counts
        decay = (f"<LifetimeDecays><NumberChannels>1</NumberChannels><LifetimeDecays><Channel>0</Channel><StackPlaneIndex>-1"
                 f"</StackPlaneIndex><RawDataStartTime>{STEP / 2}</RawDataStartTime><RawDataTimeStep>{STEP}</RawDataTimeStep><Period>"
                 f"{1 / FREQ}</Period><RawDataFrequency>{' '.join(map(str, counts))}</RawDataFrequency></LifetimeDecays></LifetimeDecays>")
        stats = (f"<Images><Images><UniqueIdentifier>u1</UniqueIdentifier><Identifier>FlimMeanDecayTime</Identifier><Channels><Minimum>"
                 f"4e-09</Minimum><Maximum>{highest * 1e-9}</Maximum></Channels></Images><Images><UniqueIdentifier>FlimAmplitude 1 ch1</UniqueIdentifier>"
                 f"<Identifier>FlimAmplitude</Identifier><Channels><Minimum>4e-09</Minimum><Maximum>{highest * 1e-9}</Maximum></Channels></Images></Images><FastFlimImage><UniqueIdentifier>u2"
                 f"</UniqueIdentifier><Channels><Mean>{mean * 1e-9}</Mean></Channels></FastFlimImage>")
        xml = ET.fromstring(f"<Element><Data><SingleMoleculeDetection><Dataset><FlimData>{decay}{stats}</FlimData></Dataset>"
                            f"</SingleMoleculeDetection></Data></Element>")

        class Acquisition(liffile.LifFlimImage):
            def __init__(self):                                 # no file behind it
                pass
            path, name, xml_element, tcspc_resolution = "scan/FLIM", "FLIM", xml, STEP
            sizes = {"Y": self.HALF.shape[0], "X": self.HALF.shape[1]}
            attrs = {"RawData": {"LaserPulseFrequency": pulses, "Format": "LMSRAW", "VoxelSizeX": 1e-7, "Sequence": {
                "SequenceItem": {"Detectors": {"Detectors": {"Name": "HyD 1", "Identifier": "1"}}}}}}
        photons = np.full(self.HALF.shape, 200.0) if photons is None else photons
        raw = Acquisition()
        maps = [Map("Phasor Intensity", photons, None, "u0"), Map("FlimMeanDecayTime 1 ch1", times, factor, "u1"),
                Map("Fast Flim", times, factor, "u2"), *(Map(name, times, factor, name) for name in more)]
        if phasor:
            turn = np.exp(2j * np.pi * FREQ * (np.arange(BINS) + 0.5) * STEP)
            point = (counts * turn).sum() / counts.sum()
            real, imaginary = (np.full(times.shape, v) for v in (point.real, point.imag)) if phasor is True else phasor
            maps += [Map("Phasor Real", real, None, "u3"), Map("Phasor Imaginary", imaginary, None, "u4")]
        children = {id(m.xml_element) for m in maps}
        source = os.path.join(d.name, "a.lif")
        open(source, "wb").close()
        fit = {"fit": {"n_workers": 1, "models": [1], "tail_models": [1], "irf_models": ["gaussian"]}}
        with mock.patch.object(F, "_open_lif", return_value=mock.Mock(images=[raw, *maps], xml_element=xml)), \
                mock.patch.object(F, "_image_tree", return_value=({}, lambda e: raw if id(e) in children else None)):
            self.records = F.analyse_lif_flim(source, "scan/FLIM", d.name, "a", {"flim": fit}, 0.1)
        return os.path.join(d.name, "a__flim_")

    @staticmethod
    def statistics(stem):
        return pd.read_csv(stem + "lasx_mapstats.csv").set_index("map")

    def test_the_unit_of_a_map_is_compared_with_the_file(self):
        """FLIM_METHODS.md, section 1: "Units are verified, not assumed.", with the result in `lasx_mapstats.csv` and in the
        side files. One file is right; in one the factor of the 16-bit values is wrong by 1000; one states other statistics."""
        both = ("FlimMeanDecayTime", "Fast Flim")
        for name, given, status in (("right", {}, "verified"), ("factor", dict(factor=1e12), "mismatch"),
                                    ("statistics", dict(highest=2 * LASX_TAU, mean=LASX_TAU), "mismatch")):
            with self.subTest(name):
                stem = self.run_flim(**given)
                self.assertEqual(self.statistics(stem).unit_check.loc[list(both)].tolist(), [status] * 2)
                for figure in ("lasx_meantau_ch1", "fastflim_ch1"):
                    side = load_json(f"{stem}{figure}.json")
                    self.assertEqual(side["parameters"]["unit_check"]["status"], status)
                    self.assertIn(f"unit check {status}", side["notes"])

    def test_no_phasor_without_a_pulse_frequency(self):
        """Known issue 276: with a pulse frequency of 0 in the file the lifetimes of the phasor were `inf`, and nothing said why."""
        for pulses in (0.0, FREQ):
            with self.subTest(pulses=pulses):
                stem = self.run_flim(phasor=True, pulses=pulses)
                skipped = [r["skipped"] for r in self.records if r.get("skipped")]
                self.assertEqual((os.path.exists(stem + "phasor.csv"), len(skipped)), (pulses > 0, int(not pulses)))
                self.assertTrue(os.path.exists(stem + "fits.csv"))                                  # the fit needs the period only
                if skipped:
                    self.assertIn("the file gives the pulse frequency as 0 Hz", skipped[0])

    def test_pixels_with_few_photons_do_not_count(self):
        """FLIM_METHODS.md, section 2: "Map statistics and histograms use pixels with at least `lasx.min_photons_per_pixel` photons".
        Maps of one plane; the right half, of 4.0 ns, has one photon less than the limit."""
        limit = F.settings({})["lasx"]["min_photons_per_pixel"]
        photons = np.full(self.HALF.shape, 200.0)
        for below, mean, pixels in ((limit - 1, LASX_TAU, 32 * 24), (limit, (200 * LASX_TAU + limit * 4.0) / (200 + limit), 32 * 48)):
            with self.subTest(photons=below):
                photons[:, 24:] = below
                stem = self.run_flim(photons)
                table = self.statistics(stem)
                for name, figure in (("FlimMeanDecayTime", "lasx_meantau_ch1"), ("Fast Flim", "fastflim_ch1")):
                    self.assertAlmostEqual(table.photon_weighted_mean[name], mean, places=2)
                    self.assertEqual((table.n_pixels[name], table.n_photons[name]), (pixels, photons[photons >= limit].sum()))
                    drawn = pd.read_csv(f"{stem}{figure}.csv")
                    self.assertAlmostEqual(drawn.photon_weighted_count.sum(), photons[photons >= limit].sum(), places=3)

    def test_maps_with_several_planes_in_z(self):
        """FLIM_METHODS.md, sections 1 and 2, for a FLIM z-stack (known issue 144: the lifetimes of the planes were added). Five equal
        planes have the lifetimes of one; planes of different times and photons have the mean weighted by the photons."""
        flat = np.full(self.HALF.shape, 200.0)
        two = np.stack([np.full(self.HALF.shape, 4.0), np.full(self.HALF.shape, LASX_TAU)])
        for name, times, photons, mean in (("equal", np.stack([self.HALF] * 5), np.stack([flat] * 5), (LASX_TAU + 4.0) / 2),
                                           ("two", two, np.stack([3 * flat, flat]), (3 * 4.0 + LASX_TAU) / 4)):
            with self.subTest(name):
                stem = self.run_flim(photons, times=times, mean=mean, more=("FlimDecayTime 1 ch1", "FlimAmplitude 1 ch1", "ChiSquare ch1", "ChiSquare 1 ch1"), phasor=True)
                table = self.statistics(stem)
                for kind, figure in (("FlimMeanDecayTime", "lasx_meantau_ch1"), ("Fast Flim", "fastflim_ch1")):
                    self.assertAlmostEqual(table.photon_weighted_mean[kind], mean, places=2)
                    self.assertEqual(table.n_photons[kind], photons.sum())
                    self.assertEqual(table.unit_check[kind], "verified")
                    self.assertIn(f"{len(times)} Z planes", load_json(f"{stem}{figure}.json")["notes"])
                self.assertEqual(table.unit_check["FlimAmplitude 1"], "verified")                    # not the sum over Z (known issue 254)
                for figure in ("lasx_tauhist_ch1", "lasx_fitqc_ch1", "phasor_ch1"):              # each figure from these maps
                    self.assertIn(f"{len(times)} Z planes", load_json(f"{stem}{figure}.json")["notes"])

    def test_how_the_planes_of_a_map_are_put_together(self):
        """_child_plane: a plane in which LAS X did not fit the pixel (0) does not count; photons and amplitudes are added."""
        times = np.stack([np.full((4, 6), 2.0), np.full((4, 6), 4.0)])
        times[1, 0] = 0                                                              # not fitted in the second plane
        times[:, 1] = 0                                                              # nor in any
        photons = np.stack([np.full((4, 6), 30.0), np.full((4, 6), 10.0)])
        photons[:, 2] = 0
        tau, count = Map("FlimMeanDecayTime 1 ch1", times, 1.0, "u"), Map("Phasor Intensity", photons, None, "p")
        got = F._child_plane(tau, 0, 1.0, count)
        np.testing.assert_allclose(got[:, 0], [2.0, np.nan, 3.0, 2.5])               # 3.0: no photons, the plain mean
        np.testing.assert_allclose(F._child_plane(tau, 0, 1.0)[3], 3.0)              # no image of the photons
        np.testing.assert_allclose(F._child_plane(tau, 0, 1.0, Map("Intensity", photons[0], None, "i"))[3], 3.0)       # of one plane only
        np.testing.assert_allclose(F._child_plane(count, 0, 1.0, count)[:, 0], [40, 40, 0, 40])
        np.testing.assert_allclose(F._child_plane(Map("FlimAmplitude 1 ch1", times, 1.0, "a"), 0, 1.0, count)[3], 6.0)
        np.testing.assert_allclose(F._child_range(tau, 0, 1.0), [2.0, 4.0])
        self.assertEqual((F.n_planes(tau), F.n_planes(Map("Intensity", photons[0], None, "i"))), (2, 1))

    def test_the_results_of_las_x_are_named_as_such(self):
        """FLIM_METHODS.md, section 2: "These are reported as LAS X results, never as lmproc fits." """
        texts = {}

        def keep(writer, fig, kind, *more, _figure=F._Writer.figure, **k):
            from matplotlib.text import Text
            texts[kind] = " | ".join(t.get_text() for t in fig.findobj(Text) if t.get_text())
            return _figure(writer, fig, kind, *more, **k)
        with mock.patch.object(F._Writer, "figure", keep):
            stem = self.run_flim()
        # the fits of lmproc hold the lifetime of the decay, and nothing of the maps
        fits = pd.read_csv(stem + "fits.csv")
        taus = fits[[c for c in fits.columns if c.startswith("tau") and c.endswith("_ns")]].select_dtypes("number").stack()
        self.assertTrue(len(taus))
        self.assertFalse(((taus - LASX_TAU).abs() < 0.5).any(), taus.tolist())
        fitted = load_json(stem + "summary.json")["channels"]["0"]["fit"]["tau1_ns"]
        self.assertAlmostEqual(fitted, TAU, delta=0.1)
        # what holds the lifetimes of LAS X says so: in the figure, in its side file, and in the name of the table
        self.assertIn("LAS X mean decay time", texts["lasx_meantau_ch1"])
        self.assertIn("LAS X fit result, not refitted", load_json(stem + "lasx_meantau_ch1.json")["notes"])
        self.assertIn("mean arrival time, not a fitted lifetime", texts["fastflim_ch1"])
        self.assertRegex(load_json(stem + "fastflim_ch1.json")["notes"], "^LAS X 'Fast Flim'.*NOT a fitted lifetime")
        holds = {os.path.basename(p) for p in digests(os.path.dirname(stem)) if p.endswith(".csv")
                 and ((pd.read_csv(p).select_dtypes("number") - LASX_TAU).abs() < 1e-6).any(axis=None)}
        self.assertEqual({n for n in holds if not n.startswith(("a__flim_lasx_", "a__flim_fastflim_"))}, set())
        self.assertIn("a__flim_lasx_mapstats.csv", holds)


class TestSettingsOfTheAnalysis(unittest.TestCase):
    setUp, image, step = (getattr(tn.TestEarlierFigures, k) for k in ("setUp", "image", "step"))

    def test_force_after_a_changed_setting(self):
        """KNOWN_ISSUES 122: "after a change under `analysis:`, run `--steps analyse --force`". Every figure and table is then of
        the new setting."""
        row = self.image(2)
        self.step(row)
        out = an.analysis_dir(row, an.settings(self.cfg))
        self.cfg.setdefault("analysis", {}).setdefault("intensity", {}).update(
            percentiles=[2, 60], table_percentiles=[2, 50, 60], background={"camera": {"method": "constant", "value": 7}})
        want = an.settings(self.cfg)["intensity"]

        def of_the_new_setting():
            sides = [load_json(os.path.join(out, f"x__ch0{c}_intensity.json"))["analysis_config"]["intensity"] for c in (0, 1)]
            table = pd.read_csv(os.path.join(out, "x__intensity_stats.csv"))
            marks = [set(pd.read_csv(os.path.join(out, f"x__ch0{c}_intensity.csv")).marker) for c in (0, 1)]
            return ([s["percentiles"] == want["percentiles"] and s["background"] == want["background"] for s in sides],
                    "p60" in table.columns, [{"P2", "P60"} <= m and "P99" not in m for m in marks])
        _, logs, _ = self.step(row)
        self.assertTrue([x for x in logs if "already analysed 1" in x], logs)         # as the entry says
        self.assertEqual(of_the_new_setting(), ([False] * 2, False, [False] * 2))
        failed, logs, pdfs = self.step(row, force=True)
        self.assertEqual((failed["analyse"], failed["combine"], pdfs.status), (0, 0, "ok"), logs)
        self.assertEqual(of_the_new_setting(), ([True] * 2, True, [True] * 2))


class TestTheDisplayCopy(unittest.TestCase):
    class Source(core.FakeVendorSource):
        """Large enough for a scale bar."""
        DATA = np.random.default_rng(4).integers(0, 255, size=(2, 160, 200), dtype=np.uint8)

        def series_info(self, s):
            return dict(super().series_info(s), size_x=200, size_y=160)

    def test_render_changes_only_png_files(self):
        """WORKFLOW.md, section 3.3: "The bar exists only in the 8-bit display copy." The OME-TIFF, the projection and the records
        keep their bytes, and no pixel of the OME-TIFF is that of a bar."""
        from lmproc import render as rd
        with tempfile.TemporaryDirectory() as tmp:
            row = core.two_channel_row(tmp)
            row["channels"] = json.dumps([dict(index=0, name="a", role="FL", colour="green"), dict(index=1, name="b", role="TL", colour="grey")])
            with core.bioformats_replaced() as cv:
                self.assertEqual(cv.convert_series(self.Source(), row, core.CONVERT_CFG, {}, core.VERSIONS)["status"], "ok")
            session = os.path.dirname(os.path.dirname(row["out_tif"]))
            before = digests(session)
            cfg = {"render": dict(core.RENDER_CFG, scale_bar={}, label_display_range=False)}
            bars, missing = [], []
            pngs, _ = rd.render_series(row, cfg, core.VERSIONS, bars=bars, bars_missing=missing)
            self.assertEqual((len(bars), missing), (len({p["png"] for p in pngs}), []))       # each picture has its bar
            after = digests(session)
            self.assertEqual({p: after.pop(p, None) for p in before}, before)
            self.assertEqual({os.path.dirname(p) for p in after}, {row["out_png_dir"]})
            self.assertTrue(all(p.endswith(".png") for p in after), sorted(after))
            np.testing.assert_array_equal(tifffile.imread(row["out_tif"]), self.Source.DATA)


class TestTwoRunsAtOnce(unittest.TestCase):
    def test_a_conversion_that_is_overtaken_gives_no_wrong_image(self):
        """KNOWN_ISSUES 80, on two runs at the same time in one output folder: "No wrong image is known to come from it". A second
        run converts the same series, from a source with other pixels, while the first one stands at each of its parts in turn. What is
        then under the good name is a whole image, that of the record beside it; or there is no record that says "ok"."""
        from lmproc import convert as cv
        first, second = core.FakeVendorSource.DATA, 255 - core.FakeVendorSource.DATA
        real, points = cv.set_step, []

        def one(tmp, stop):
            """The first run; at its part number `stop` the whole of the second one."""
            row, seen = core.two_channel_row(tmp), []

            def step(name):
                seen.append(name)
                if len(seen) == stop + 1:
                    with mock.patch.object(cv, "set_step", real), mock.patch.object(core.FakeVendorSource, "DATA", second):
                        self.assertEqual(cv.convert_series(core.FakeVendorSource(), row, core.CONVERT_CFG, {}, core.VERSIONS)["status"], "ok")
                real(name)
            said = ""
            with core.bioformats_replaced(), mock.patch.object(cv, "set_step", step):
                try:
                    cv.convert_series(core.FakeVendorSource(), row, core.CONVERT_CFG, {}, core.VERSIONS)
                except Exception as e:                                    # a loud failure is no wrong image
                    said = f"{type(e).__name__}: {e}"
            return row, seen, said
        with tempfile.TemporaryDirectory() as tmp:
            points = one(tmp, 99)[1]
        self.assertGreater(len(points), 3)
        for stop, name in enumerate(points):
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                row, _, said = one(tmp, stop)
                record = cv.record_path(row)
                if not os.path.exists(record) or load_json(record)["status"] != "ok":
                    self.assertTrue(said)
                    continue
                got, record = tifffile.imread(row["out_tif"]), load_json(record)
                self.assertTrue(np.array_equal(got, first) or np.array_equal(got, second), "a mixture of two images")
                self.assertEqual(record["output_sha256"], hashlib.sha256(core.read_bytes(row["out_tif"])).hexdigest())
                self.assertEqual(record["plane_sha256"], [hashlib.sha256(p.tobytes()).hexdigest() for p in got])


class TestAnalyseThatEnds(unittest.TestCase):
    CHILD = """
import json, os, sys
sys.path[:0] = [{here!r}, {repo!r}]
import test_core_failure_reporting as core
from matplotlib.figure import Figure
from lmproc import analysis, cli
with open({state!r}, encoding="utf8") as fh:
    cfg = json.load(fh)
left = [{figures}]
real = analysis.save_figure
def save(*a, **k):
    if not left[0]:
        os._exit(77)                    # as when a library ends the process: nothing is closed, nothing is said
    left[0] -= 1
    return real(*a, **k)
analysis.save_figure = save
cli.run_steps(core.ns(), cfg, cfg["work_dir"], ["analyse"], core.VERSIONS, lambda *x, at=None: None)
"""

    def folder(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        return os.path.realpath(d.name)

    def archive(self, tmp):
        """Two converted images, and the configuration."""
        cfg, rows = ta.base_cfg(tmp), []
        for k, base in enumerate(("a", "b")):
            row = ta.row_for(tmp, base, chans=[dict(index=0, name="GFP", role="FL", colour="green")])
            ta.write_ome(row["out_tif"], np.random.default_rng(k).integers(50, 900, (3, 1, 32, 48)).astype(np.uint16), "ZCYX",
                         PhysicalSizeX=0.25, PhysicalSizeY=0.25, PhysicalSizeZ=1.0)
            os.makedirs(os.path.join(tmp, row["out_folder"], "meta"), exist_ok=True)
            core.write_record(row, status="ok", plane_sha256=[f"{base}{i}" for i in range(3)], channels=json.loads(row["channels"]),
                              physical_size_written={ax: dict(um=0.25, source="bioformats") for ax in "xy"})
            rows.append(row)
        core.write_catalog(cfg["work_dir"], rows)
        return cfg, rows

    def analyse(self, cfg):
        from lmproc import cli
        logs = []
        failed = cli.run_steps(core.ns(), cfg, cfg["work_dir"], ["analyse"], core.VERSIONS, lambda *x, at=None: logs.append(" ".join(map(str, x))))
        self.assertEqual((failed["analyse"], failed["combine"]), (0, 0), logs)
        return logs

    def test_the_next_run_goes_on(self):
        """KNOWN_ISSUES 123, on a process that Windows ends at a figure without a message: "No output is wrong, and the next run goes
        on where this one ended." Ended at the first figure, and at the first one of the second image."""
        whole = self.folder()
        cfg, rows = self.archive(whole)
        self.analyse(cfg)

        def tables(tmp):
            d = os.path.join(tmp, rows[0]["out_folder"], "analysis")
            return {n: core.read_bytes(os.path.join(d, n)) for n in os.listdir(d) if n.endswith(".csv")}
        want = tables(whole)
        per_image = len([n for n in os.listdir(os.path.join(whole, rows[0]["out_folder"], "analysis")) if n.startswith("a__") and n.endswith(".png")])
        for figures, done in ((0, 0), (per_image, 1)):
            with self.subTest(figures=figures):
                tmp = self.folder()
                cfg, rows = self.archive(tmp)
                images = digests(os.path.join(tmp, rows[0]["out_folder"]))
                state = os.path.join(self.folder(), "cfg.json")
                with open(state, "w", encoding="utf8") as fh:
                    json.dump(cfg, fh, default=str)
                r = subprocess.run([sys.executable, "-c", self.CHILD.format(here=HERE, repo=REPO, state=state, figures=figures)],
                                   capture_output=True, text=True, timeout=300, cwd=REPO)
                self.assertEqual((r.returncode, r.stdout), (77, ""), r.stderr)
                there = digests(os.path.join(tmp, rows[0]["out_folder"]))
                self.assertEqual({p: there.get(p) for p in images}, images)                  # the converted images
                status = [an.analysis_status(row, an.settings(cfg))[0] == "ok" for row in rows]
                self.assertEqual(status, [True, False][:1] * done + [False] * (2 - done))
                self.assertTrue([x for x in self.analyse(cfg) if f"already analysed {done}" in x])
                self.assertEqual(tables(tmp), want)


class TestVendorKeysAndAnnotation(unittest.TestCase):
    """catalog, convert and render on a self-made .lif with Bio-Formats."""

    @classmethod
    def setUpClass(cls):
        why = core.java_missing()
        if why:
            raise unittest.SkipTest(why)
        from lmproc.bf import start_jvm
        start_jvm()

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = os.path.realpath(d.name)
        self.lif = os.path.join(self.tmp, "src", "2030_01_01_test", "a.lif")
        for folder in (os.path.dirname(self.lif), os.path.join(self.tmp, "cfg")):
            os.makedirs(folder)
        # recorded at noon (UTC) on 1 June 2030, as LAS X writes it: tenths of a microsecond since 1601, hexadecimal
        when = int((dt.datetime(2030, 6, 1, 12) - dt.datetime(1601, 1, 1)).total_seconds()) * 10 ** 7
        stamp = f'<TimeStampList NumberOfTimeStamps="1">{when:x}</TimeStampList></Image>'
        lif.write_lif(self.lif, [(name, xml.replace("</Image>", stamp), pixels) for name, xml, pixels in
                                 (lif.sequential("leaf line_1"), lif.sequential("leaf control", bits=12))])

    def convert(self, out, **constructs):
        """The rows of the catalogue after catalog, convert and render into this folder."""
        from improc import provenance as pv
        from lmproc import cli
        cfg = ta.base_cfg(os.path.join(self.tmp, out))
        cfg.update(sources=[os.path.join(self.tmp, "src")], config_dir=os.path.join(self.tmp, "cfg"), timezone="Etc/UTC")
        cfg["constructs"].update(constructs)
        logs = []
        with mock.patch.dict(os.environ, {"IMPROC_IDENTICAL_BYTES": "1"}):
            pv.start_run(None)
            failed = cli.run_steps(core.ns(), cfg, cfg["work_dir"], ["catalog", "convert", "render"], core.VERSIONS,
                                   lambda *x, at=None: logs.append(" ".join(map(str, x))))
        self.assertFalse([k for k, v in failed.items() if v], logs)
        rows = pd.read_csv(os.path.join(cfg["work_dir"], "catalog_series.csv")).to_dict("records")
        self.assertEqual(len(rows), 2)
        return rows

    def test_every_key_of_bio_formats_is_stored(self):
        """lmproc/README.md: "every vendor key/value that Bio-Formats returns is stored as OME `OriginalMetadata` and in
        `<base>.original_metadata.json`". Compared with what the reader of Bio-Formats itself gives, without LmProc."""
        from loci.formats import ImageReader, MetadataTools
        rows, given = self.convert("out"), {}
        reader = ImageReader()
        reader.setOriginalMetadataPopulated(True)
        reader.setMetadataStore(MetadataTools.createOMEXMLMetadata())
        reader.setId(self.lif)
        try:
            overall = {str(k): str(v) for k, v in dict(reader.getGlobalMetadata()).items()}
            for s in range(reader.getSeriesCount()):
                reader.setSeries(s)
                given[s] = {str(k): str(v) for k, v in dict(reader.getSeriesMetadata()).items()}
        finally:
            reader.close()
        for row in rows:
            of_series = given[int(row["series"])]
            self.assertGreater(len(of_series), 50)
            meta = os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "meta", row["out_base"])
            self.assertEqual(load_json(meta + ".original_metadata.json"), {"global": overall, "series": of_series})
            with tifffile.TiffFile(row["out_tif"]) as tf:
                ome = ET.fromstring(tf.ome_metadata)
            stored = {}
            for e in ome.iter():
                if e.tag.endswith("}OriginalMetadata") or e.tag == "OriginalMetadata":
                    found = {c.tag.rpartition("}")[2]: c.text or "" for c in e}
                    stored.setdefault(found["Key"], set()).add(found["Value"])
            for key, value in {**overall, **of_series}.items():
                values = {v for k, vs in stored.items() if k == key or k.endswith(" " + key) for v in vs}
                self.assertIn(value, values, key)

    def test_the_annotation_changes_no_pixel_role_or_colour(self):
        """WORKFLOW.md, section 3.1: "The annotation never changes pixels, roles or colours." """
        import re
        from PIL import Image
        without = self.convert("without")
        rules = [dict(match="(?i)line_1", label="GeneX1-FP2 (vector 2)", fp_channel="red"), dict(match="(?i)control", label="control", fp_channel="")]
        with_it = self.convert("with", primary_label_prefixes=["GeneX"],
                               windows=[dict(name="all", start=None, end=None, rules=rules)])
        labels = [str(r["construct"]) for r in with_it]
        self.assertEqual(sorted(labels), ["GeneX1-FP2 (vector 2)", "control"], "the rules did not match")
        for a, b in zip(without, with_it):
            self.assertNotEqual(str(a["construct"]), str(b["construct"]))
            self.assertEqual(json.loads(a["channels"]), json.loads(b["channels"]))              # name, role, colour, dye
            with tifffile.TiffFile(a["out_tif"]) as ta_, tifffile.TiffFile(b["out_tif"]) as tb:
                np.testing.assert_array_equal(ta_.asarray(), tb.asarray())
                tags = [re.findall(r"<Channel .*?>", t.ome_metadata) for t in (ta_, tb)]
            self.assertEqual(*tags)
            self.assertEqual(len(tags[0]), 3)
            names = sorted(n for n in os.listdir(a["out_png_dir"]) if n.endswith(".png"))
            self.assertGreater(len(names), 3)
            self.assertEqual(names, sorted(n for n in os.listdir(b["out_png_dir"]) if n.endswith(".png")))
            for n in names:
                with Image.open(os.path.join(a["out_png_dir"], n)) as pa, Image.open(os.path.join(b["out_png_dir"], n)) as pb:
                    np.testing.assert_array_equal(np.asarray(pa), np.asarray(pb), n)


def colour_snapshot(name, rgb):
    """An 8-bit colour image for lif_files.write_lif, stored as LAS X does: blue, green, red, and rows filled up to 4 bytes."""
    h, w, _ = rgb.shape
    row = -(-3 * w // 4) * 4
    sizes = "".join(f'<DimensionDescription DimID="{d}" NumberOfElements="{n}" Origin="0" Length="{(n - 1) * 1e-6:g}" Unit="m" BitInc="0" '
                    f'BytesInc="{b}" />' for d, n, b in ((1, w, 3), (2, h, row)))
    chans = "".join(f'<ChannelDescription DataType="0" ChannelTag="{t}" Resolution="8" NameOfMeasuredQuantity="" Min="0" Max="255" Unit="" '
                    f'LUTName="{lut}" IsLUTInverted="0" BytesInc="{b}" BitInc="0" />' for b, (t, lut) in enumerate(((3, "Blue"), (2, "Green"), (1, "Red"))))
    data = np.zeros((h, row), "u1")
    data[:, : 3 * w] = rgb[:, :, ::-1].reshape(h, 3 * w)
    return name, (f'<Data><Image TextDescription=""><ImageDescription><Channels>{chans}</Channels><Dimensions>{sizes}</Dimensions>'
                  "</ImageDescription></Image></Data>"), data.tobytes()


class TestNoNetworkConnection(unittest.TestCase):
    """Up to 1.4.0 the XML parser of Bio-Formats asked for the address that a <!DOCTYPE> in the XML of an image named."""

    def test_the_xml_of_an_image_names_an_address(self):
        """README.md: "Every other command makes no network connection"."""
        why = core.java_missing()
        if why:
            self.skipTest(why)
        from lmproc.bf import start_jvm
        start_jvm()
        from loci.formats import ImageReader
        asked = []
        with tempfile.TemporaryDirectory() as tmp, socket.create_server(("127.0.0.1", 0)) as server:

            def listen():
                while True:
                    try:
                        c, _ = server.accept()
                    except OSError:                     # the test has ended
                        return
                    asked.append(kind)                  # the connection counts: a client of ftp says nothing before the server does
                    with contextlib.suppress(OSError):
                        c.sendall(b"HTTP/1.0 200 OK\r\nContent-Length: 0\r\n\r\n" if kind == "http" else b"421 closed\r\n")
                    c.close()

            kind = ""
            threading.Thread(target=listen, daemon=True).start()
            for kind in ("http", "https", "ftp", "jar:ftp"):
                path = os.path.join(tmp, kind.replace(":", "_") + ".ome.tif")
                tifffile.imwrite(path, np.zeros((2, 64, 80), np.uint16), metadata={"axes": "CYX"}, ome=True)
                xml = tifffile.tiffcomment(path)
                begin = xml.index("<OME")
                address = f"{kind}://127.0.0.1:{server.getsockname()[1]}/ome.dtd" + ("!/ome.dtd" if kind.startswith("jar") else "")
                tifffile.tiffcomment(path, (xml[:begin] + f'<!DOCTYPE OME SYSTEM "{address}">' + xml[begin:]).encode("utf8"))
                for _ in range(2):
                    reader = ImageReader()
                    try:
                        reader.setId(path)
                    except Exception:                   # that such a file is refused is no fault
                        pass
                    finally:
                        reader.close()
        self.assertEqual(asked, [])

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no named pipes on this system")
    def test_no_file_that_the_xml_names_is_opened(self):
        """Known issue 197: file://computer/folder is a shared folder on Windows, and no setting of Java stops its opening. Bio-Formats 9.0.0 asks for nothing outside
        the XML (8.0.0 did). A named pipe stands in the place of the file: that somebody opens it can be seen."""
        why = core.java_missing()
        if why:
            self.skipTest(why)
        from lmproc.bf import start_jvm
        start_jvm()
        from jpype import JClass
        from loci.common.xml import XMLTools
        from loci.formats import ImageReader

        def image(xml, path):
            tifffile.tiffcomment(path, xml.encode("utf8"))
            reader = ImageReader()
            try:
                reader.setId(path)
            finally:
                reader.close()
        with tempfile.TemporaryDirectory() as tmp:
            tif, pipe = os.path.join(tmp, "a.ome.tif"), os.path.join(tmp, "pipe")
            tifffile.imwrite(tif, np.zeros((2, 64, 80), np.uint16), metadata={"axes": "CYX"}, ome=True)
            xml = tifffile.tiffcomment(tif)
            begin = xml.index("<OME")
            for kind in (f'<!DOCTYPE OME SYSTEM "file://{pipe}">', f'<!DOCTYPE OME [<!ENTITY e SYSTEM "file://{pipe}">]>', f'<!DOCTYPE OME [<!ENTITY % e SYSTEM "file://{pipe}"> %e;]>'):
                text = xml[:begin] + kind + xml[begin:].replace("</OME>", "&e;</OME>" if "ENTITY e" in kind else "</OME>")
                for name, read in (("an image", lambda: image(text, tif)), ("DOM", lambda: XMLTools.parseDOM(text)),
                                   ("SAX", lambda: XMLTools.parseXML(text, JClass("org.xml.sax.helpers.DefaultHandler")()))):
                    with self.subTest(name, kind=kind[:30]):
                        os.mkfifo(pipe)
                        opened, done = [], threading.Event()

                        def wait():                                # the opening ends when somebody opens the pipe to read: a parser, or the line below
                            while not done.is_set():
                                with open(pipe, "wb"):
                                    opened.append(1)
                        t = threading.Thread(target=wait, daemon=True)
                        t.start()
                        with contextlib.suppress(Exception):       # that such a file is refused is no fault
                            read()
                        by_a_parser = bool(opened)
                        done.set()
                        while t.is_alive():
                            os.close(os.open(pipe, os.O_RDONLY | os.O_NONBLOCK))
                            t.join(0.05)
                        os.unlink(pipe)
                        self.assertFalse(by_a_parser)

    def test_java_looks_up_no_name_of_a_computer(self):
        """The same sentence: a name in such an address would be asked for at the name server of the network."""
        why = core.java_missing()
        if why:
            self.skipTest(why)
        from lmproc.bf import start_jvm
        start_jvm()
        from java.net import InetAddress, UnknownHostException
        with self.assertRaises(UnknownHostException) as no:             # a name that no computer can have
            InetAddress.getByName("improc.invalid")
        self.assertIn("hosts file", str(no.exception))                  # Java looked into the empty list, and nowhere else


class TestSmallColourImages(unittest.TestCase):
    """Up to 1.4.0 such an image was taken for the overview of a cellSens file and left out, with exit code 0 and no word."""

    def test_they_are_converted_like_any_other(self):
        """WORKFLOW.md 3.1: "In every other format, and for the images of a `.czi`, a small colour image is converted like any other"."""
        why = core.java_missing()
        if why:
            self.skipTest(why)
        from lmproc import cli
        from lmproc.bf import start_jvm
        start_jvm()
        rgb = [np.random.default_rng(k).integers(0, 256, (48, w, 3), dtype="u1") for k, w in enumerate((64, 70))]
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            for folder in ("src", "cfg"):
                os.makedirs(os.path.join(tmp, folder))
            lif.write_lif(os.path.join(tmp, "src", "slides.lif"), [colour_snapshot("HE stain", rgb[0]), lif.sequential("DAPI")])
            lif.write_lif(os.path.join(tmp, "src", "alone.lif"), [colour_snapshot("HE alone", rgb[1])])                   # a file of such images only
            cfg = ta.base_cfg(os.path.join(tmp, "out"))
            cfg.update(sources=[os.path.join(tmp, "src")], config_dir=os.path.join(tmp, "cfg"), timezone="Etc/UTC", undated={"action": "convert"})
            logs = []
            failed = cli.run_steps(core.ns(), cfg, cfg["work_dir"], ["catalog", "convert"], core.VERSIONS, lambda *x, at=None: logs.append(" ".join(map(str, x))))
            self.assertFalse([k for k, v in failed.items() if v], logs)
            rows = pd.read_csv(os.path.join(cfg["work_dir"], "catalog_series.csv")).set_index("name")
            self.assertEqual(dict(rows.action), {"HE stain": "convert", "DAPI": "convert", "HE alone": "convert"})
            for name, pixels in zip(("HE stain", "HE alone"), rgb):
                self.assertTrue(np.array_equal(tifffile.imread(rows.out_tif[name]), pixels), name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
