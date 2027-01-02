# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_published_promises_analysis.py -- sentences about the step `analyse` that had no test of their own.

Each test gives the sentence word for word, and the document it stands in, in its docstring. The tests hold the program to
the sentence: when one of them fails, the program is to be put right, not the test.

What is tested (all files are made here; no microscope file, no network, no Java)
    TestQualityFlags          FLIM_METHODS.md, "What the results are": the quality flag of every own fit. χ²_red and the flag
                              are computed here, from a model of the decay that shares nothing with lmproc.flim
    TestPulseFrequency        FLIM_METHODS.md, section 1: pulse frequency, bin width and number of bins come from the file; a file that
                              does not state them gives no lifetime
    TestImagesOfOneName       ANALYSIS_METHODS.md, section 4: an image that does not exist is never replaced by another of the same name
    TestTableOfEachFigure     ANALYSIS_METHODS.md, section 2: every curve, histogram, marker and error bar that is drawn is in a CSV
Not tested here: the image panels; the phasor plot; in the figure of a decay, the curve of the fit that LAS X stored.
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc -p test_published_promises_analysis.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import json
import os
import re
import struct
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)
sys.path.insert(0, HERE)
from improc import provenance  # noqa: E402
from lmproc import analysis as an  # noqa: E402
from lmproc import flim as F  # noqa: E402
import lif_files as lif  # noqa: E402
import test_analysis as ta  # noqa: E402
import test_core_failure_reporting as core  # noqa: E402
import test_published_promises as tp  # noqa: E402

FAST = {"n_workers": 1, "models": [1], "tail_models": [1], "irf_models": ["gaussian"], "satellite": "off"}


# ------------------------------------------------------------------------------------------------ decays, without lmproc.flim
def expected(t, step, period, parts, t0, sigma=0.0, irf_tail=0.0, background=0.0):
    """Photons expected in each bin (centres t, all times in ns) for the sum of a*exp(-x/tau) over parts [(a, tau)], excited by a train of
    pulses, each a Gaussian (sigma) with an exponential tail (irf_tail). The integral of the periodic decay over a bin is exact; the shape
    of the pulse is an average over many sharp pulses, not the closed formula that lmproc.flim uses."""
    edges = np.append(t - step / 2, t[-1] + step / 2)[:, None]
    z = np.linspace(-7, 7, 401) if sigma else np.zeros(1)
    late = -irf_tail * np.log1p(-(np.arange(200) + 0.5) / 200) if irf_tail else np.zeros(1)
    start = (t0 + sigma * z[:, None] + late).ravel()
    weight = np.repeat(np.exp(-z ** 2 / 2), late.size)
    x = edges - start
    total = np.full(len(t), float(background))
    for a, tau in parts:
        whole = np.floor(x / period) * tau - tau * np.expm1(-np.mod(x, period) / tau) / -np.expm1(-period / tau)
        total += a * np.diff(whole @ weight / weight.sum())
    return total


def decay(photons, parts, step=tp.STEP * 1e9, bins=tp.BINS, period=1e9 / tp.FREQ, seed=5, t0=1.6, sigma=0.08, background=5.0):
    """Counted photons (Poisson) of such a decay; seed None: the expected number itself, rounded. parts: [(fraction of photons, tau)]."""
    t = (np.arange(bins) + 0.5) * step
    mu = expected(t, step, period, [(photons * f / tau, tau) for f, tau in parts], t0, sigma, background=background)
    return np.rint(mu).astype(int) if seed is None else np.random.default_rng(seed).poisson(mu)


def flim_image(decays, step, frequency, clock, period):
    """The element of a raw FLIM image below a confocal image, as LAS X writes it, cut to what liffile and LmProc read: one detector and one
    stored decay for each of decays. step, clock and period in ns, frequency in Hz; None: the file does not state it."""
    def tag(name, value):
        return "" if value is None else f"<{name}>{value!r}</{name}>"
    seconds = [None if v is None else v * 1e-9 for v in (clock, period)]
    size = "".join(f"<Dimension><DimensionIdentifier>{d}</DimensionIdentifier><Size>{n}</Size></Dimension>" for d, n in (("X", 24), ("Y", 16)))
    detectors = "".join(f"<Detectors><Name>HyD {k + 1}</Name><Identifier>{k + 1}</Identifier></Detectors>" for k in range(len(decays)))
    stored = "".join(
        f"<LifetimeDecays><Channel>{c}</Channel><StackPlaneIndex>-1</StackPlaneIndex>{tag('RawDataStartTime', step * 0.5e-9)}"
        f"{tag('RawDataTimeStep', step * 1e-9)}{tag('Period', seconds[1])}<RawDataFrequency>{' '.join(map(str, y))}</RawDataFrequency>"
        "</LifetimeDecays>" for c, y in enumerate(decays))
    return (f'<Element Name="FLIM" Visibility="1" CopyOption="1" UniqueID="flim"><Data><SingleMoleculeDetection IsImage="true"><Dataset><RawData>'
            f"<Format>LMSRAW</Format>{tag('LaserPulseFrequency', frequency)}{tag('ClockPeriod', seconds[0])}<VoxelSizeX>1e-07</VoxelSizeX>"
            f"<VoxelSizeY>1e-07</VoxelSizeY><Dimensions>{size}</Dimensions><Sequence><SequenceItem><Detectors>{detectors}</Detectors>"
            f"</SequenceItem></Sequence></RawData><FlimData><LifetimeDecays><NumberChannels>{len(decays)}</NumberChannels>{stored}"
            f'</LifetimeDecays></FlimData></Dataset></SingleMoleculeDetection></Data><Memory Size="0" MemoryBlockID="MemBlock_f" /></Element>')


def write_lif(path, images, below):
    """lif_files.write_lif, with the element below[k] below image k."""
    lif.write_lif(path, images)
    data = core.read_bytes(path)
    end = 13 + 2 * struct.unpack("<IIBI", data[:13])[3]
    text = data[13:end].decode("utf-16-le")
    for k, element in below.items():
        block = f'MemoryBlockID="MemBlock_{k}" /><Children '
        assert text.count(block + "/>") == 1
        text = text.replace(block + "/>", block.rstrip() + f">{element}</Children>")
    head = text.encode("utf-16-le")
    with open(path, "wb") as fh:
        fh.write(struct.pack("<IIBI", 0x70, len(head) + 5, 0x2A, len(head) // 2) + head + data[end:])


class Drawn:
    """Keeps every figure that is saved while it is active: {path without its ending: the figure}."""

    def __enter__(self):
        from matplotlib.figure import Figure
        real, self.figures, whole, final = Figure.savefig, {}, provenance.written_whole, {}

        @contextlib.contextmanager
        def named(path, *a):                       # a figure is written under another name first (known issue 277)
            with whole(path, *a) as tmp:
                final[str(tmp)] = str(path)
                yield tmp

        def keep(fig, path, *a, **k):
            self.figures.setdefault(os.path.splitext(final.get(str(path), str(path)))[0], fig)
            return real(fig, path, *a, **k)
        self.patches = [mock.patch.object(Figure, "savefig", keep), mock.patch.object(provenance, "written_whole", named)]
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *a):
        for p in self.patches:
            p.stop()

    def of(self, ending):
        found, = [fig for stem, fig in self.figures.items() if stem.endswith(ending)]
        return found


class FolderCase(unittest.TestCase):
    def folder(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        return os.path.realpath(d.name)

    def analyse_flim(self, decays, step=tp.STEP * 1e9, frequency=tp.FREQ, clock=tp.STEP * 1e9, period=1e9 / tp.FREQ, log=lambda *x: None, **fit):
        """The lifetime track of `analyse` on a .lif with one raw FLIM image: (what it returns, start of the file names)."""
        d = self.folder()
        path = os.path.join(d, "a.lif")
        write_lif(path, [lif.image("scan", ("Green",), lif.setting({2: ("", "Green")}, {488: 5}))],
                  {0: flim_image(decays, step, frequency, clock, period)})
        self.assertEqual(an.flim_images_of(path, "scan"), ["scan/FLIM"])
        found = an.run_flim_hook(dict(path=path, name="scan"), d, "a", {"flim": {"fit": {**FAST, **fit}}}, 0.1, log=log)
        return found, os.path.join(d, "a__flim_")


# ------------------------------------------------------------------------------------------------ 1. the flag of every fit
class TestQualityFlags(FolderCase):
    # as FLIM_METHODS.md gives them (sections 3 and 8), not as the program has them
    MIN_PHOTONS, CHI2 = 10_000, (0.8, 1.5)
    BOUNDS = {"tau1_ns": (0.01, 50.0), "sigma_ns": (0.005, 1.0), "tauirf_ns": (0.003, 2.0)}
    NEAR = 0.01
    STEP, PERIOD = tp.STEP * 1e9, 1e9 / tp.FREQ
    DECAYS = {"good": decay(300_000, [(1, 2.5)]), "two lifetimes": decay(300_000, [(0.4, 0.4), (0.6, 4.0)]),
              "few photons": decay(4_000, [(1, 2.5)], background=1.0), "no noise": decay(300_000, [(1, 2.5)], seed=None)}

    def test_a_refused_model_that_fits_better_is_named(self):
        """FLIM_METHODS.md, section 3 (known issue 438): in the log, the table and the summary, and the quality is poor."""
        for z, named in ((1e6, True), (2.0, False)):
            with self.subTest(min_amplitude_z=z):
                lines = []
                _, stem = self.analyse_flim([self.DECAYS["two lifetimes"]], log=lines.append, models=[1, 2], min_amplitude_z=z)
                t = pd.read_csv(stem + "fits.csv").query("fit_type == 'reconvolution'")
                t = t[t.selected.astype(str) == "True"].iloc[0]
                self.assertEqual((t.n_exp, "BUT a model that the validity rules refuse fits clearly better: Gaussian IRF, 2-exp" in t.selection_reason), (1, True) if named else (2, False))
                self.assertEqual("a refused model fits clearly better" in t.quality, named)
                self.assertEqual([x[:20] for x in lines if "can be wrong" in x], ["WARNING analyse a: t"] * named)

    def own_chi2(self, r, counts):
        """chi2_red of one row of the table of the fits, from its parameters and the model of this file."""
        t = (np.arange(len(counts)) + 0.5) * self.STEP
        tail = r.fit_type == "tail"
        emg = r.irf_model == "emg"
        y, t = counts[-int(r.n_bins):], t[-int(r.n_bins):]
        mu = expected(t, self.STEP, self.PERIOD, [(r.a1, r.tau1_ns)], r.t0_ns, 0.0 if tail else r.sigma_ns, r.tauirf_ns if emg else 0.0,
                      r.b_per_bin)
        return float(((y - mu) ** 2 / mu).sum() / (len(y) - (3 if tail else 6 if emg else 5)))

    def own_flag(self, r, counts):
        """The reasons for which FLIM_METHODS.md calls this fit poor; none: ok."""
        photons, chi2 = counts[-int(r.n_bins):].sum(), self.own_chi2(r, counts)
        self.assertAlmostEqual(r.chi2_red / chi2, 1, delta=0.01)
        self.assertFalse(any(abs(chi2 / limit - 1) < 0.02 for limit in self.CHI2), chi2)          # no matter of rounding
        return {n for n, poor in (("photons", photons < self.MIN_PHOTONS), ("chi2_red", not self.CHI2[0] <= chi2 <= self.CHI2[1])) if poor}

    @staticmethod
    def reasons(quality):
        if quality == "ok":
            return set()
        assert quality.startswith("poor: "), quality
        return {"not converged" if part == "not converged" else part.split()[0] for part in quality[len("poor: "):].split("; ")}

    def test_every_own_fit_has_its_flag(self):
        """FLIM_METHODS.md: "Every own fit carries a **quality flag** (`quality` in `<base>__flim_fits.csv` and in the figure: `ok`, or
        `poor` with the reasons: too few photons, χ²_red outside `fit.chi2_red_range`, not converged, a lifetime at the end of its allowed range); poor fits are reported, not hidden".
        One lifetime is fitted to decays with one, with two, with few photons and without noise (χ²_red near 0). Section 3: a candidate
        with a τ, σ or τ_IRF within 1 % of a bound is not valid, `at bound: tauirf_ns`; here the exponential tail of a Gaussian pulse."""
        with Drawn() as drawn:
            found, stem = self.analyse_flim(list(self.DECAYS.values()), irf_models=["gaussian", "emg"])
        self.assertEqual((found["skipped"], found["errors"]), ([], []))
        fits = pd.read_csv(stem + "fits.csv", keep_default_na=False, na_values=[""])
        self.assertEqual(len(fits), 3 * len(self.DECAYS))                         # two pulse shapes and a tail fit each: none is hidden
        self.assertTrue(fits.converged.all())
        flags = {}
        for r in fits.itertuples():
            name = list(self.DECAYS)[r.channel - 1]
            with self.subTest(name, fit=r.model):
                want = self.own_flag(r, self.DECAYS[name])
                self.assertEqual(self.reasons(r.quality), want)
                flags[name, r.model] = want
                near = {p for p, (lo, hi) in self.BOUNDS.items() if (p != "sigma_ns" or r.fit_type != "tail")
                        and (p != "tauirf_ns" or r.irf_model == "emg") and not lo * (1 + self.NEAR) < getattr(r, p) < hi * (1 - self.NEAR)}
                self.assertEqual(set(r.at_bound.split(";")) if isinstance(r.at_bound, str) else set(), near)
                self.assertEqual(r.valid, not near)
                if near:
                    self.assertIn("at bound: " + r.at_bound, r.invalid_reason)
                    self.assertFalse(r.selected)
        of = {name: flags[name, "Gaussian IRF, 1-exp"] for name in self.DECAYS}
        self.assertEqual(of, {"good": set(), "two lifetimes": {"chi2_red"}, "few photons": {"photons"}, "no noise": {"chi2_red"}})
        good = fits[(fits.channel == 1) & (fits.model == "EMG IRF, 1-exp")].iloc[0]
        self.assertEqual((good.at_bound, good.valid), ("tauirf_ns", False))
        # and in the figure and its side file
        for k, name in enumerate(self.DECAYS, 1):
            row = fits[(fits.channel == k) & fits.selected].iloc[0]
            words = " ".join(ax.get_title(loc=side) for ax in drawn.of(f"_fit_ch{k}").axes for side in ("left", "right"))
            self.assertEqual("[POOR FIT]" in words, bool(flags[name, row.model]), (name, words))
            self.assertIn(f"quality: {row.quality}; ", tp.load_json(f"{stem}fit_ch{k}.json")["notes"])

    def test_a_search_that_does_not_end_is_named(self):
        """FLIM_METHODS.md: "`poor` with the reasons: ... not converged", and section 3: "A candidate is *valid* if it converged". Every
        search is stopped after one step, for the decay that gives a good fit otherwise."""
        import scipy.optimize
        real = scipy.optimize.minimize

        def one_step(*a, options, **k):
            return real(*a, options={**options, "maxiter": 1}, **k)
        with mock.patch.object(scipy.optimize, "minimize", one_step):
            _, stem = self.analyse_flim([self.DECAYS["two lifetimes"]], max_iter=1, models=[2], tail_models=[2])
        stopped = pd.read_csv(stem + "fits.csv")
        self.assertEqual(stopped.fit_type.tolist(), ["reconvolution", "tail"])
        _, stem = self.analyse_flim([self.DECAYS["two lifetimes"]], models=[2], tail_models=[2])
        ended = pd.read_csv(stem + "fits.csv")
        t = (np.arange(tp.BINS) + 0.5) * self.STEP

        def nll(r):                                                                # lower: a better fit
            mu = expected(t, self.STEP, self.PERIOD, [(r.a1, r.tau1_ns), (r.a2, r.tau2_ns)], r.t0_ns, r.sigma_ns, 0.0, r.b_per_bin)
            return float((mu - self.DECAYS["two lifetimes"] * np.log(mu)).sum())
        self.assertGreater(nll(stopped.iloc[0]) - nll(ended.iloc[0]), 10)          # it did stop before the end
        for r in stopped.itertuples():
            self.assertIn("not converged", self.reasons(r.quality), r.quality)
            self.assertEqual((r.converged, r.valid), (False, False))
        self.assertEqual((ended.quality.tolist(), ended.converged.tolist()), (["ok"] * 2, [True] * 2))


# ------------------------------------------------------------------------------------------------ 2. the pulse frequency
class TestPulseFrequency(FolderCase):
    def test_another_laser_and_another_clock(self):
        """FLIM_METHODS.md, section 1: "Pulse frequency, TCSPC bin width (`ClockPeriod`) and the number of bins are read from each file, never
        assumed." Lasers of 40, 60 and 20 MHz, with bins of their own; also for a decay that LAS X stored without its `Period`."""
        for mhz, step, bins, tau, stated in ((40, 0.16, 156, 6.0, True), (60, 0.13, 128, 5.0, False), (20, 0.39, 128, 9.0, True)):
            with self.subTest(mhz=mhz, period_beside_the_decay=stated):
                period = 1000 / mhz
                y = decay(300_000, [(1, tau)], step, bins, period)
                found, stem = self.analyse_flim([y], step, mhz * 1e6, step, period if stated else None)
                self.assertEqual((found["skipped"], found["errors"]), ([], []))
                fits, phasor = (pd.read_csv(f"{stem}{kind}.csv") for kind in ("fits", "phasor"))
                self.assertEqual(fits.fit_type.tolist(), ["reconvolution", "tail"])
                got = [*fits.tau1_ns, phasor.tau_phase_ns[0], phasor.tau_modulation_ns[0]]
                np.testing.assert_allclose(got, tau, rtol=0.02)
                np.testing.assert_allclose(fits.bin_width_ns, step)
                self.assertEqual(fits.quality.tolist(), ["ok"] * 2)
                self.assertEqual((fits.n_bins[0], fits.n_photons[0]), (bins, y.sum()))
                summary = tp.load_json(stem + "summary.json")
                np.testing.assert_allclose([summary["frequency_hz"], summary["tcspc_resolution_s"]], [mhz * 1e6, step * 1e-9])
                listed, = F.find_flim_acquisitions(os.path.join(os.path.dirname(stem), "a.lif"))
                np.testing.assert_allclose([listed["frequency_mhz"], listed["tcspc_resolution_s"], listed["number_bins_in_period"]],
                                           [mhz, step * 1e-9, bins])
                # what 80 MHz (12.5 ns) would give: a poor fit, and another lifetime. In 25 ns are two such periods, so there the slope
                # and with it the lifetime of the fit stay, and only the flag above and the phasor show it
                t = (np.arange(bins) + 0.5) * step * 1e-9
                wrong = F.fit_decay(y, t, step * 1e-9, 12.5e-9, 1, F.settings({"flim": {"fit": FAST}})["fit"])
                self.assertGreater(wrong["chi2_red"], 100)
                if mhz != 40:
                    self.assertGreater(abs(wrong["tau1_ns"] / tau - 1), 0.2)

    def test_a_step_of_the_search_that_is_no_number(self):
        """The L-BFGS-B of SciPy can step to a value that is no number (seen on one test machine). The fit goes on from its other starts and
        gives the same lifetime; up to 1.4.0 it ended with "array must not contain infs or NaNs"."""
        import scipy.optimize
        real, left = scipy.optimize.minimize, []

        def minimize(fun, v0, **k):
            if k["method"] == "L-BFGS-B" and not left:
                left.append(fun(np.full_like(v0, np.nan)))
                return scipy.optimize.OptimizeResult(x=np.full_like(v0, np.nan), fun=np.nan)
            return real(fun, v0, **k)
        y, step, fc = decay(300_000, [(1, 2.5)]), tp.STEP, F.settings({"flim": {"fit": FAST}})["fit"]
        t = (np.arange(tp.BINS) + 0.5) * step
        with mock.patch.object(scipy.optimize, "minimize", minimize):
            got = F.fit_decay(y, t, step, 1 / tp.FREQ, 1, fc)
        self.assertEqual(left, [np.inf])
        np.testing.assert_allclose(got["tau1_ns"], F.fit_decay(y, t, step, 1 / tp.FREQ, 1, fc)["tau1_ns"], rtol=1e-4)
        # a curve that is no number: a pulse late in a decay of several periods, with a short lifetime (seen on Windows, with a wrong period)
        with mock.patch.object(scipy.optimize, "minimize", lambda fun, v0, **k: left.append(fun(np.array([-99.0, 1e9 * t[-1], v0[2]]))) or real(fun, v0, **k)):
            F.fit_decay(y, t, step, t[-1] / 9, 1, fc)
        self.assertEqual(set(left[1:]), {np.inf})
        with mock.patch.object(scipy.optimize, "minimize", lambda fun, v0, **k: scipy.optimize.OptimizeResult(x=v0 * np.nan, fun=np.nan)):
            with self.assertRaisesRegex(ValueError, "no finite value from any start"):
                F.fit_decay(y, t, step, 1 / tp.FREQ, 1, fc)

    def test_a_file_that_does_not_state_them(self):
        """The same sentence, "never assumed": without the frequency or the bin width in the file there is no lifetime, and a row that names
        what is missing. The decay is one of 80 MHz, so that an assumed value would look right."""
        y = decay(300_000, [(1, 2.5)])
        step, period = tp.STEP * 1e9, 1e9 / tp.FREQ
        for missing, given in (("LaserPulseFrequency", dict(frequency=None)), ("LaserPulseFrequency", dict(frequency=None, period=None)),
                               ("ClockPeriod", dict(clock=None))):
            with self.subTest(missing, **given):
                found, stem = self.analyse_flim([y], step, **{**dict(frequency=tp.FREQ, clock=step, period=period), **given})
                self.assertEqual(found["index"], [])
                row, = found["skipped"]
                self.assertIn(missing, row["reason"])
                self.assertEqual(len(found["errors"]), 1)                          # the series is not recorded as `ok`
                self.assertEqual(os.listdir(os.path.dirname(stem)), ["a.lif"])


# ------------------------------------------------------------------------------------------------ 3. images of one name
class TestImagesOfOneName(FolderCase):
    # detectors of lif_files.setting: number k has the band from 400 + 50 k to 440 + 50 k nm
    IMAGES = [dict(name="scan", detectors=(1, 2), lines={405: 2, 488: 5}, tau=2.0),
              dict(name="scan ", detectors=(3, 4), lines={561: 3, 633: 4}, tau=4.0),              # the same name for LmProc (section 4)
              dict(name="twin", detectors=(1, 3), lines={405: 7}, tau=2.0), dict(name="twin", detectors=(2, 4), lines={633: 7}, tau=4.0)]
    ROWS = [("first", "scan", 0), ("second", "scan", 1), ("third", "scan", 2),
            ("twin_a", "twin", -1), ("twin_b", "twin", -1)]      # one path: `catalog` cannot tell them apart and writes -1 (test_lif_channels.py)

    def test_an_occurrence_that_does_not_exist_gets_no_values(self):
        """ANALYSIS_METHODS.md, section 4: "An image or occurrence that does not exist is never replaced by another image of the same name: the
        series gets rows of kind `spectral_windows` and `emission_profile` in `analysis_skipped.csv` (and `flim` for the lifetime track) whose
        reason names the image, the occurrence and how many images of that name the file holds." """
        from lmproc import cli
        tmp = self.folder()
        path = os.path.join(tmp, "a.lif")
        write_lif(path, [lif.image(i["name"], ("Blue", "Green"), lif.setting({k: ("", "Blue") for k in i["detectors"]}, i["lines"]),
                                   properties=[dict(DetectorName=lif.NAMES[k - 1]) for k in i["detectors"]]) for i in self.IMAGES],
                  {k: flim_image([decay(300_000, [(1, i["tau"])])], tp.STEP * 1e9, tp.FREQ, tp.STEP * 1e9, 1e9 / tp.FREQ)
                   for k, i in enumerate(self.IMAGES)})
        cfg, rows = ta.base_cfg(tmp), []
        cfg.setdefault("analysis", {})["flim"] = {"fit": FAST}
        chans = [dict(index=c, name=f"dye {c}", role="FL", colour="green") for c in (0, 1)]
        for series, (base, name, entry) in enumerate(self.ROWS):
            row = ta.row_for(tmp, base, path, chans, name=name, series=series, lif_entry=entry)
            ta.write_ome(row["out_tif"], np.random.default_rng(series).integers(50, 900, (2, 16, 24)).astype(np.uint16), "CYX",
                         PhysicalSizeX=0.1, PhysicalSizeY=0.1)
            os.makedirs(os.path.join(tmp, row["out_folder"], "meta"), exist_ok=True)
            core.write_record(row, status="ok", plane_sha256=[base] * 2, channels=chans)
            rows.append(row)
        core.write_catalog(cfg["work_dir"], rows)
        logs = []
        cli.run_steps(core.ns(), cfg, cfg["work_dir"], ["analyse"], core.VERSIONS, lambda *x, at=None: logs.append(" ".join(map(str, x))))
        skipped = pd.read_csv(os.path.join(cfg["work_dir"], "reports", "analysis_skipped.csv"))
        out = os.path.join(tmp, rows[0]["out_folder"], "analysis")
        kinds = ("spectral_windows", "emission_profile", "flim")
        for (base, name, _), image in zip(self.ROWS, self.IMAGES[:2] + [None] * 3):
            with self.subTest(base):
                self.assertTrue(os.path.exists(os.path.join(out, f"{base}__intensity_stats.csv")), logs)                  # analysed
                reasons = skipped[skipped.series == base].set_index("kind").reason
                if image is None:
                    self.assertEqual([n for n in os.listdir(out) if n.startswith(tuple(f"{base}__{k}" for k in kinds))], [])
                    self.assertEqual(sorted(reasons.index), sorted(kinds))
                    for text in reasons:
                        self.assertRegex(text, r"'scan' occurrence 3 not found .*file holds 2 image\(s\) of that name" if name == "scan"
                                         else "several images of the name 'twin', and liffile finds only [12] of them")
                    continue
                self.assertEqual(reasons.to_dict(), {})
                windows = pd.read_csv(os.path.join(out, f"{base}__spectral_windows.csv"))
                bands = windows[windows.record == "detection_band"]
                self.assertEqual(bands[["band_begin_nm", "band_end_nm"]].values.tolist(), [[400 + 50 * k, 440 + 50 * k] for k in image["detectors"]])
                lines = windows[windows.record == "excitation_line"]
                self.assertEqual(dict(zip(lines.wavelength_nm, lines.intensity_percent)), image["lines"])
                profile = pd.read_csv(os.path.join(out, f"{base}__emission_profile.csv"))
                self.assertEqual(profile.band_centre_nm.tolist(), [420 + 50 * k for k in image["detectors"]])
                np.testing.assert_allclose(pd.read_csv(os.path.join(out, f"{base}__flim_fits.csv")).tau1_ns, image["tau"], rtol=0.02)


# ------------------------------------------------------------------------------------------------ 4. the table of each figure
def series_in(ax):
    """What one plot shows, without its image, texts and legend: curves [(x, y)]; histograms [(edges, heights)]; points [(x, y, ends of the
    error bar in x, ends in y)]; boxes [(from, to)]; v, h: places of the lines across the whole plot; ticks: of a colour bar."""
    from matplotlib.container import ErrorbarContainer
    from matplotlib.patches import Rectangle, StepPatch
    got = dict(curves=[], histograms=[], points=[], boxes=[], v=[], h=[])
    bars = [c for c in ax.containers if isinstance(c, ErrorbarContainer)]
    of_bars = {id(line) for c in bars for line in (c.lines[0], *c.lines[1])}
    for c in bars:
        (x,), (y,) = c.lines[0].get_data()
        (in_x,), (in_y,) = (lc.get_segments() for lc in c.lines[2])
        got["points"].append((x, y, *in_x[:, 0], *in_y[:, 1]))
    for line in ax.lines:
        x, y = (np.asarray(v, float) for v in line.get_data())
        if id(line) in of_bars:
            continue
        if line.get_transform() == ax.transData:
            got["curves"].append((x, y))
        else:
            got["v" if x[0] == x[-1] else "h"].append((x if x[0] == x[-1] else y)[0])
    for p in ax.patches:
        if isinstance(p, StepPatch):
            heights, edges, _ = p.get_data()
            got["histograms"].append((edges, heights))
        elif isinstance(p, Rectangle):
            got["boxes"].append((p.get_x(), p.get_x() + p.get_width()))
        else:
            raise AssertionError(f"a drawn {type(p).__name__} that this test does not know")
    return {k: v for k, v in got.items() if v}


class TestTableOfEachFigure(FolderCase):
    """What matplotlib is given to draw, read from the figure when it is saved, is compared with the CSV of the same name. A curve, histogram,
    line, box or error bar that the table does not explain fails the test, and so does a figure of a kind that is not known here."""

    def same(self, got, want):
        want = [ax for ax in ({k: v for k, v in ax.items() if len(v)} for ax in want) if ax]
        self.assertEqual([{k: len(v) for k, v in ax.items()} for ax in got], [{k: len(v) for k, v in ax.items()} for ax in want])
        for ax, (one, other) in enumerate(zip(got, want)):
            for kind in one:
                for a, b in zip(one[kind], other[kind]):
                    for u, v in zip(np.atleast_1d(*a), np.atleast_1d(*b)) if isinstance(a, tuple) else ((a, b),):
                        np.testing.assert_allclose(u, v, rtol=1e-9, err_msg=f"axes {ax}, {kind}")

    # one function for each kind of figure: what its table says is drawn, for each plot of the figure
    @staticmethod
    def intensity(t):
        bins, marks = t[t.marker == "histogram"], t[t.marker.str.match("P|saturation")]
        height = bins["count"] / (bins.bin_hi - bins.bin_lo + 1)
        height[height == 0] = height[height > 0].min() / 2                         # the axis is logarithmic: empty bins at its lower end
        return [dict(histograms=[(np.append(bins.bin_lo, bins.bin_hi.iloc[-1] + 1), height)], v=list(marks.value))]

    @staticmethod
    def z_profile(t):
        return [dict(curves=[(c.z_um, c[y]) for _, c in t.groupby("channel")]) for y in ("mean", "p99")]

    @staticmethod
    def t_profile(t):
        return [dict(curves=[(c.time_s, c["mean"]) for _, c in t.groupby("channel")])]

    @staticmethod
    def spectral_windows(t):
        bands, lines = t[(t.record == "detection_band") & t.band_begin_nm.notna()], t[t.record == "excitation_line"].get("wavelength_nm", [])
        return [dict(boxes=list(zip(bands.band_begin_nm, bands.band_end_nm)), v=list(lines))]

    @staticmethod
    def emission_profile(t):
        return [dict(points=[(r.band_centre_nm, r[y], r.band_begin_nm, r.band_end_nm, r[y] - r[e], r[y] + r[e]) for _, r in t.iterrows()], h=[0])
                for y, e in (("mean_bg_subtracted", "sd"), ("normalised_mean", "normalised_sd"))]

    @staticmethod
    def fit(t):
        lasx = [(t.lasx_fit_t_ns.dropna(), t.lasx_fit.dropna().clip(lower=0.5))] if "lasx_fit" in t else []
        t = t[t.t_ns.notna()]                                                      # the fit of LAS X can have more times than the decay
        tail = t[t.model_tail.notna()]
        pulse = t.irf_unit_area / t.irf_unit_area.max() * t.counts.max()           # "(scaled)" to the highest count, as the legend says
        np.testing.assert_allclose(t.irf_scaled, pulse, rtol=1e-9)
        return [dict(curves=[(t.t_ns, t.counts.clip(lower=0.5)), (t.t_ns, t.model_selected), (t.t_ns, t.irf_scaled.clip(lower=0.1)),
                             (tail.t_ns, tail.model_tail), *lasx]),
                dict(curves=[(t.t_ns, t.weighted_residual_selected)], h=[0]), dict(curves=[(tail.t_ns, tail.weighted_residual_tail)], h=[0])]

    @staticmethod
    def lifetimes(t):
        return [dict(histograms=[(np.append(s.bin_left, s.bin_right.iloc[-1]), s.photon_weighted_count) for _, s in t.groupby("series", sort=False)])]

    @staticmethod
    def phasor(t):
        """The phasor plot (its picture is compared in the test itself) and the histograms of the two lifetimes; the maps are pictures."""
        points, taus = t[t.G.notna()], t[t.series.isin(["tau_phase", "tau_modulation"])]
        return [dict(curves=[(p.G, p.S) for _, p in points.iterrows()]),
                dict(histograms=[(np.append(s.bin_left, s.bin_right.iloc[-1]), s.photon_weighted_count) for _, s in taus.groupby("series", sort=False)])]

    KINDS = {r"__ch\d\d_intensity": "intensity", "__z_profile": "z_profile", "__t_profile": "t_profile", "__spectral_windows": "spectral_windows",
             "__emission_profile": "emission_profile", r"__flim_fit_ch\d": "fit", r"__flim_phasor_ch\d": "phasor",
             r"__flim_(lasx_meantau|lasx_tauhist|fastflim)_ch\d": "lifetimes"}

    def compare(self, drawn, kinds):
        """Every figure with its table; kinds: the kinds that must be among them."""
        met = []
        for stem, fig in drawn.figures.items():
            kind = next((v for k, v in self.KINDS.items() if re.search(k + "$", stem)), None)
            with self.subTest(os.path.basename(stem)):
                self.assertIsNotNone(kind, "a figure that this test does not know")
                got = [s for s in map(series_in, fig.axes) if s]
                met.append(kind)
                self.same(got, getattr(self, kind)(pd.read_csv(stem + ".csv")))
        self.assertEqual(sorted(met), sorted(kinds))

    def images(self, data, axes, path="raw/img.vsi", **md):
        """The figures that `analyse` makes of one image of two channels."""
        tmp = self.folder()
        cfg = ta.base_cfg(tmp)
        cfg.setdefault("analysis", {})["flim"] = {"fit": FAST}
        row = ta.row_for(tmp, "x", path, [dict(index=c, name=f"dye {c}", role="FL", colour=k) for c, k in enumerate(("green", "red"))], name="scan")
        ta.write_ome(row["out_tif"], data, axes, PhysicalSizeX=0.25, PhysicalSizeY=0.25, **md)
        with Drawn() as drawn:
            self.assertEqual(an.analyse_series(row, cfg, ta.VERSIONS, log=lambda *x: None)["status"], "ok")
        return drawn

    def test_histograms_and_profiles(self):
        """ANALYSIS_METHODS.md, section 2: "Every figure is written as a vector PDF and a 300-dpi PNG, with [...] a CSV of every plotted value".
        Histograms with one bin for each grey value and with wider bins (some of them empty), and the profiles over Z and over time."""
        rng = np.random.default_rng(3)
        data = np.stack([rng.integers(90, 700, (5, 24, 32)), rng.gamma(2, 900, (5, 24, 32)) + 100], axis=1).astype(np.uint16)
        data[:, 1, 0, 0] = 9000                                                    # far above the others: empty bins between
        data = (data * np.linspace(1, 0.6, 5)[:, None, None, None]).astype(np.uint16)
        self.compare(self.images(data, "ZCYX", PhysicalSizeZ=0.7), ["intensity"] * 2 + ["z_profile", "spectral_windows"])
        self.compare(self.images(data, "TCYX", TimeIncrement=2.5, TimeIncrementUnit="s"), ["intensity"] * 2 + ["t_profile", "spectral_windows"])

    def test_histogram_of_a_colour_camera(self):
        """The same sentence, for the histograms of R, G and B with the line at the saturation value."""
        tmp = self.folder()
        cfg = ta.base_cfg(tmp)
        rng = np.random.default_rng(4)
        for dtype, high in ((np.uint8, 256), (np.uint16, 5000)):
            row = ta.row_for(tmp, dtype.__name__, chans=[dict(index=0, name="RGB", role="RGB", colour=None)])
            ta.write_ome(row["out_tif"], rng.integers(0, high, (24, 32, 3)).astype(dtype), "YXS", photometric="rgb")
            with self.subTest(dtype.__name__), Drawn() as drawn:
                an.analyse_series(row, cfg, ta.VERSIONS, log=lambda *x: None)
                (stem, fig), = drawn.figures.items()
                table = pd.read_csv(stem + ".csv")
                limit, = set(table.saturation_value)
                self.assertEqual({limit}, set(pd.read_csv(stem.replace("__rgb_histogram", "__intensity_stats") + ".csv").saturation_value))
                self.same([series_in(fig.axes[0])], [dict(v=[limit], curves=[
                    ((s.bin_lo + s.bin_hi) / 2, s.drawn) for _, s in table.groupby("sample", sort=False)])])
                self.assertEqual(table["sample"].unique().tolist(), ["R", "G", "B"])

    def test_spectrum_and_decay(self):
        """The same sentence, for a .lif: the detection windows and laser lines, the emission profile with its error bars, and the decay with its
        fits and residuals. FLIM_METHODS.md, section 5: "Every plotted number is in a CSV beside the figure". Then the same decay with a fit
        that LAS X stored, once with fewer and once with more times than the decay (its curve was in no table up to 1.4.0)."""
        path = os.path.join(self.folder(), "a.lif")
        write_lif(path, [lif.image("scan", ("Green", "Red"), lif.setting({2: ("", "Green"), 4: ("", "Red")}, {488: 5, 561: 3}),
                                   properties=[dict(DetectorName=lif.NAMES[k - 1]) for k in (2, 4)])],
                  {0: flim_image([decay(100_000, [(1, 1.0)], background=0.2)], tp.STEP * 1e9, tp.FREQ, tp.STEP * 1e9, 1e9 / tp.FREQ)})
        data = np.random.default_rng(5).integers(50, 900, (2, 16, 24)).astype(np.uint16)
        data[:, 4:9, 4:12] += np.array([800, 300], np.uint16)[:, None, None]
        self.compare(self.images(data, "CYX", path), ["intensity"] * 2 + ["spectral_windows", "emission_profile", "fit"])

        real = F.stored_decays
        for times in (40, 700):
            curve = 900 * np.exp(-np.arange(times) / 30)
            with self.subTest(times=times), mock.patch.object(F, "stored_decays", lambda fd: [
                    {**d, "lasx_fit": dict(time_s=np.arange(times) * 0.031e-9, curve=curve, residuals=curve * 0, weights=curve * 0 + 1)} for d in real(fd)]):
                drawn = self.images(data, "CYX", path)
                (stem, fig), = ((k, v) for k, v in drawn.figures.items() if k.endswith("__flim_fit_ch1"))
                self.assertIn("LAS X stored fit", [line.get_label() for line in fig.axes[0].lines])
                self.compare(drawn, ["intensity"] * 2 + ["spectral_windows", "emission_profile", "fit"])

    def test_histograms_of_the_maps_of_las_x(self):
        """The same sentence, for the histograms of the lifetimes that LAS X stored in each pixel."""
        maps = tp.TestStoredLifetimeMaps("run_flim")
        self.addCleanup(maps.doCleanups)
        with Drawn() as drawn:
            maps.run_flim()
        self.compare(drawn, ["lifetimes"] * 3 + ["fit"])

    def test_phasor_plot(self):
        """The same sentence, for the phasor of each pixel: every bin of the plot, the point of the summed decay and those of the fitted lifetimes
        (up to 1.4.0 the table held the histograms of the two lifetimes only)."""
        maps = tp.TestStoredLifetimeMaps("run_flim")
        self.addCleanup(maps.doCleanups)
        shape, real, tree = maps.HALF.shape, F.analyse_lif_flim, F._image_tree
        rng = np.random.default_rng(0)

        def with_phasors(source, *args, **kwargs):
            """The stand-in of a .lif with the maps `Phasor Real` and `Phasor Imaginary` of LAS X beside the decay."""
            file = F._open_lif(source)
            raw = file.images[0]
            decay_ = F.whole_image_decays(raw.xml_element.find("./Data/SingleMoleculeDetection/Dataset/FlimData"))[0]
            _, g, s = F.phasor_of_histogram(decay_["counts"], decay_["t_center_s"], tp.FREQ)
            file.images += [tp.Map(name, mean + rng.normal(0, 0.02, shape), None, name[7]) for name, mean in (("Phasor Real", g), ("Phasor Imaginary", s))]
            children = {id(m.xml_element) for m in file.images[1:]}
            with mock.patch.object(F, "_image_tree", return_value=({}, lambda e: raw if id(e) in children else None)):
                return real(source, *args, **kwargs)

        with mock.patch.object(F, "analyse_lif_flim", with_phasors), Drawn() as drawn, \
                mock.patch.object(F, "irf_words", side_effect=lambda fit: f"response: {fit['irf_model']}"):
            maps.run_flim()
        self.assertIs(F._image_tree, tree)
        (stem, fig), = ((k, v) for k, v in drawn.figures.items() if k.endswith("__flim_phasor_ch1"))
        summary = pd.read_csv(stem.replace("_phasor_ch1", "_phasor") + ".csv")     # names the response that was fitted (up to 1.4.0: always Gaussian)
        self.assertTrue(summary.calibration.dropna().str.startswith("response: gaussian ").all() and summary.calibration.notna().any())
        table = pd.read_csv(stem + ".csv")
        plot = fig.axes[0].images[0]
        semicircle = fig.axes[0].lines[0]                                          # the same line for every file, not a value of this one
        np.testing.assert_allclose(np.hypot(semicircle.get_xdata() - 0.5, semicircle.get_ydata()), 0.5)
        semicircle.remove()
        bins = table[table.series == "phasor2d"]
        picture = np.asarray(plot.get_array())
        left, right, bottom, top = plot.get_extent()
        rows, columns = picture.shape
        again = np.zeros_like(picture)
        again[np.rint((bins.S_bin_left - bottom) / (top - bottom) * rows).astype(int),
              np.rint((bins.G_bin_left - left) / (right - left) * columns).astype(int)] = np.log10(bins.photon_weighted_count + 1)
        np.testing.assert_allclose(picture, again, rtol=1e-9)
        self.assertGreater(len(bins), 50)
        self.assertEqual(table[table.G.notna()].series.tolist(), ["phasor_summed_decay", "phasor_fitted_tau1"])
        self.compare(drawn, ["lifetimes"] * 3 + ["fit", "phasor"])


class TwoFlimImagesOfOneName(unittest.TestCase):
    """Each gets its own lifetimes (known issue 591; since 1.5.0): the second one had those of the first."""
    TAU = (2.0, 4.0)

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d, self.lif = d.name, os.path.join(d.name, "a.lif")
        write_lif(self.lif, [lif.image("twin", ("Blue", "Green"), lif.setting({k: ("", "Blue") for k in (1, 3)}, {405: 7}),
                                       properties=[dict(DetectorName=lif.NAMES[k - 1]) for k in (1, 3)]) for _ in self.TAU],
                  {k: flim_image([decay(300_000, [(1, tau)])], tp.STEP * 1e9, tp.FREQ, tp.STEP * 1e9, 1e9 / tp.FREQ) for k, tau in enumerate(self.TAU)})

    def run_image(self, k, said, **flim_settings):
        from lmproc import analysis
        folder = os.path.join(self.d, str(k), "analysis")
        os.makedirs(folder, exist_ok=True)
        got = analysis.run_flim_hook(dict(path=self.lif, name="twin"), folder, "twin", {"flim": {"fit": FAST, **flim_settings}}, 0.1, k, log=said.append)
        self.assertEqual(got["errors"], [])
        return pd.read_csv(os.path.join(folder, "twin__flim_fits.csv")), folder

    def test_each_has_its_own_lifetimes(self):
        from lmproc import analysis
        for k, tau in enumerate(self.TAU):
            fits, folder = self.run_image(k, [])
            np.testing.assert_allclose(fits.tau1_ns, tau, rtol=0.03)
            path = os.path.join(folder, "twin__flim_summary.json")
            with open(path, encoding="utf-8") as fh:
                summary = json.load(fh)
            self.assertEqual(summary[F.IMAGE_PLACE], [k, 2])
            again = F.image_of_a_summary(summary)
            self.assertEqual((again, again.place, again.of), ("twin/FLIM", k, 2))
            # an archive of an earlier version: only the second one is made again
            row = dict(path=self.lif, name="twin", out_base="twin", lif_entry=float(k))
            with mock.patch.object(analysis, "analysis_dir", return_value=folder):
                self.assertFalse(analysis.of_an_earlier_reading(row, {}, {"inputs": {"stated_bits": 8}, analysis.SCALE_BARS_COUNTED: 1}))
                del summary[F.IMAGE_PLACE]
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(summary, fh)
                self.assertEqual(analysis.of_an_earlier_reading(row, {}, {"inputs": {"stated_bits": 8}, analysis.SCALE_BARS_COUNTED: 1}), k == 1)

    def test_a_ptu_export_that_can_be_of_either_is_not_used(self):
        name = F.settings({})["ptu"]["name_pattern"].format(image_path_safe="twin_FLIM", lif_stem="a")
        with open(os.path.join(self.d, name), "wb") as fh:
            fh.write(b"x")
        for k, tau in enumerate(self.TAU):
            said = []
            fits, _ = self.run_image(k, said, ptu={"search_dirs": [self.d]})
            np.testing.assert_allclose(fits.tau1_ns, tau, rtol=0.03)
            self.assertEqual(len([x for x in said if "PTU export is not used: 2 raw FLIM images of the .lif are named 'twin/FLIM'" in x]), 1, said)
            self.assertIsNone(F.export_there(self.lif, F.RawImage("twin/FLIM", k, 2), F.settings({"ptu": {"search_dirs": [self.d]}})))
        self.assertIsNotNone(F.find_ptu_export(self.lif, "twin/FLIM", F.settings({"ptu": {"search_dirs": [self.d]}})))      # the only image of its name

    def test_which_one_has_to_be_stated(self):
        with self.assertRaisesRegex(ValueError, "2 raw FLIM images .* which one is meant"):
            F.analyse_lif_flim(self.lif, "twin/FLIM", self.d, "x", {"flim": {"fit": FAST}}, 0.1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
