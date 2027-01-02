# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_published_promises_runs.py -- sentences of the documents of LmProc that only a whole run can show, and that had no test of
their own or a test of a part only.

Each test gives the sentence word for word, and the document it stands in, in its docstring. The tests hold the program to the
sentence: when one of them fails, the program is to be put right, not the test.

What is tested (small made files; no microscope file, no network)
    TestEverySetting    every key of config/lmproc/blocks/flim.yaml has an entry in one of two tables: another value that must change a named
                        output of the lifetime track, or the reason why none can show in a made file. A new key without an entry fails
    TestNames           two source folders with one relative path, and a source file that is written anew while it is converted
    TestPixelTypes      32-bit integers, floating point with NaN and signed integers: the pixels of the OME-TIFF, and the percentiles
    TestLabel           the label of the display range on a colour-camera image and on an image with a long name
    TestTwoRuns         the same bytes twice, for all steps on a .lif with a lifetime image, and for dup-hash, dup-apply and flim-flags of lmproc.qc
    TestMethodsText     the methods paragraph when a step has not run, after a changed setting and after a file that was not converted
Needs Java and Bio-Formats, except for TestEverySetting and the steps of lmproc.qc; skipped with the reason without them.
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc -p test_published_promises_runs.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import datetime as dt
import glob
import hashlib
import os
import pickle
import shutil
import struct
import sys
import types
import unittest
from unittest import mock

import numpy as np
import pandas as pd
import tifffile
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.dirname(os.path.dirname(HERE)), HERE, os.path.join(HERE, "qc")):
    sys.path.insert(0, _p)
from improc import provenance as pv  # noqa: E402
from lmproc import analysis as an  # noqa: E402
from lmproc import config_values as cv  # noqa: E402
from lmproc import flim as F  # noqa: E402
import lif_files as lif  # noqa: E402
import test_czi_names as czi  # noqa: E402
import test_published_promises as tp  # noqa: E402
import test_published_promises_analysis as ap  # noqa: E402
import test_published_promises_metadata as whole  # noqa: E402
import vendor_files as vendor  # noqa: E402

# ------------------------------------------------------------------------------------------------ the settings of the lifetime track
STEP, PERIOD = tp.STEP * 1e9, 1e9 / tp.FREQ             # ns
QUICK = {"fit.n_workers": 1, "fit.models": [1], "fit.tail_models": [1], "fit.irf_models": ["gaussian"], "fit.satellite": "off", "display.dpi": 60,
         "fit.n_starts": 2, "fit.max_starts": 1}
MAPS = "maps"                                            # the maps that LAS X stored, beside the decay
EXPORT = "export"                                        # an export of the photons of every pixel
PULSES = "second pulse"                                  # a decay with a second pulse of 3 % after 7 ns
TWO = "two lifetimes"
FAR = "a start that is far away"                            # the last search of a fit begins 20 % beside the place where the searches before it ended

# {setting: (what the .lif holds, the settings beside it, another value, the file whose content must change, its column or None for all of it)}.
# A file is named by what follows a__flim_; "is there" in the place of the column: the file is made with one of the two values only.
SHOWN = {
    "display.max_px": (MAPS, {}, 16, "lasx_meantau_ch1.png", None),
    "display.intensity_percentile": (MAPS, {}, 50, "lasx_meantau_ch1.png", None),
    "display.tau_percentiles": (MAPS, {}, [30, 60], "lasx_meantau_ch1.png", None),
    "display.tau_cmap": (MAPS, {}, "cividis", "lasx_meantau_ch1.png", None),
    "display.map_cmap": (MAPS, {}, "gray", "phasor_ch1.png", None),
    "display.dpi": (MAPS, {}, 70, "fit_ch1.png", None),
    "display.font_sizes": (MAPS, {}, [9, 8, 7], "fit_ch1.png", None),
    "lasx.min_photons_per_pixel": (MAPS, {}, 150, "lasx_mapstats.csv", "n_pixels"),
    "lasx.hist_bins": (MAPS, {}, 20, "lasx_meantau_ch1.csv", "bin_right"),
    "lasx.unit_check_rtol": (MAPS, {}, 1e-9, "lasx_mapstats.csv", "unit_check"),
    "lasx.render_phasor_plot": (MAPS, {}, False, "lasx_phasorplot.png", "is there"),
    "fit.source": (MAPS, {}, "ptu", "fits.csv", "is there"),
    "fit.models": (TWO, {}, [1, 2], "fits.csv", "n_exp"),
    "fit.satellite": (PULSES, {}, "on", "fits.csv", "satellite"),
    "fit.satellite_min_rel_height": (PULSES, {"fit.satellite": "auto"}, 0.5, "fits.csv", "satellite"),
    "fit.satellite_min_local_jump": (PULSES, {"fit.satellite": "auto"}, 50, "fits.csv", "satellite"),
    "fit.satellite_min_delay_ns": (PULSES, {"fit.satellite": "auto"}, 9.0, "fits.csv", "satellite"),
    "fit.satellite_z": (PULSES, {"fit.satellite": "auto"}, 1000, "fits.csv", "satellite"),
    "fit.irf_models": (TWO, {}, ["gaussian", "emg"], "fits.csv", "irf_model"),
    "fit.tau_irf_bounds_ns": (TWO, {"fit.irf_models": ["emg"]}, [0.5, 2.0], "fits.csv", "tauirf_ns"),
    "fit.tail_models": (TWO, {}, [1, 2], "fits.csv", "n_exp"),
    "fit.tail_start_fwhm": (TWO, {}, 9.0, "fits.csv", "n_bins"),
    "fit.tail_end_ns": (TWO, {}, 9.0, "fits.csv", "n_bins"),
    "fit.tail_satellite_exclusion_fwhm": (PULSES, {"fit.satellite": "auto"}, [3.0, 9.0], "fits.csv", "n_bins"),
    "fit.t0_seed": (TWO, {}, "steepest_rise", "fits.csv", "seed_t0_sigma"),
    "fit.sigma_bounds_ns": (TWO, {}, [0.3, 1.0], "fits.csv", "sigma_ns"),
    "fit.tau_bounds_ns": (TWO, {}, [0.01, 1.0], "fits.csv", "at_bound"),
    "fit.background": (TWO, {}, False, "fits.csv", "k"),
    "fit.bin_nodes": (TWO, {}, 1, "fits.csv", "nll"),
    "fit.fit_window_ns": (TWO, {}, [0.0, 10.0], "fits.csv", "n_bins"),
    "fit.max_iter": (TWO, {}, 0, "fits.csv", "n_iter"),
    "fit.rel_tol": (FAR, {}, 1.0, "fits.csv", "n_iter"),      # from the usual start one step can be enough with any value: rounding decides (seen on macOS)
    "fit.criterion": (TWO, {}, "bic", "fits.csv", "selection_reason"),
    "fit.delta_criterion_min": (TWO, {"fit.models": [1, 2]}, 1e9, "fits.csv", "selected"),
    "fit.min_amplitude_z": (TWO, {"fit.models": [2]}, 1e6, "fits.csv", "valid"),
    "fit.min_tau_ratio": (TWO, {"fit.models": [2]}, 100, "fits.csv", "valid"),
    "fit.bound_rtol": (TWO, {}, 0.99, "fits.csv", "at_bound"),
    "fit.max_relative_se": (TWO, {}, 1e-6, "fits.csv", "quality"),
    "fit.min_photons": (TWO, {}, 10 ** 9, "fits.csv", "quality"),
    "fit.chi2_red_range": (TWO, {}, [0.0, 1e9], "fits.csv", "quality"),
    "fit.sub_bin_factor": (TWO, {}, 100, "fits.csv", "resolution_flag"),
    "fit.headline_default": (TWO, {}, "tau_int", "fits.csv", "headline_lifetime"),
    "fit.mask_min_photons_per_pixel": (EXPORT, {}, 150, "fits.csv", "n_photons"),
    "phasor.median_size": (MAPS, {}, 5, "phasor_ch1.csv", "photon_weighted_count"),
    "phasor.median_repeat": (MAPS, {}, 3, "phasor_ch1.csv", "photon_weighted_count"),
    "phasor.min_photons_per_pixel": (MAPS, {}, 150, "phasor.csv", "n_pixels"),
    "phasor.subtract_background_summed": (MAPS, {}, False, "phasor.csv", "G"),
    "phasor.frame_check_tol": (MAPS, {}, 1e-9, "phasor.csv", "what"),
    "phasor.hist_bins": (MAPS, {}, 64, "phasor_ch1.csv", "G_bin_left"),
    "ptu.search_dirs": (EXPORT, {}, [], "fits.csv", "decay_source"),
    "ptu.name_pattern": (EXPORT, {}, "{lif_stem}.ptu", "fits.csv", "decay_source"),
}

ONLY_ONE = "one value only; every other one is refused before the run"           # held against lmproc.config_values below
START = "where the search for the best fit begins; the fit that it ends in is to be the same"
NOT_SHOWN = {
    "max_ram_gb": "how much is read at once; the numbers do not depend on it (test_flim.py, test_streaming_zcyxh_memmap)",
    "fit.n_workers": "how many fits run at once; the numbers do not depend on it (test_flim.py, TestWorkers)",
    "fit.tau_irf_seed_ns": START + " (test_flim.py, TestTwoSolutions)",
    "fit.sigma_seed_ns": START,
    "fit.n_starts": START,
    "fit.max_starts": START,
    "fit.estimator": ONLY_ONE,
    "fit.z_mode": "per_z keeps a decay for each plane in memory only; no file holds it",
    "phasor.harmonic": ONLY_ONE,
    "phasor.calibration": ONLY_ONE,
}


def leaves(block, above=""):
    """{"fit.models": [1, 2, 3], ...} of a block of settings."""
    out = {}
    for k, v in block.items():
        out.update(leaves(v, f"{above}{k}.") if isinstance(v, dict) else {above + k: v})
    return out


def nested(flat):
    """The block of settings of such a table."""
    out = {}
    for path, v in flat.items():
        *parents, last = path.split(".")
        d = out
        for p in parents:
            d = d.setdefault(p, {})
        d[last] = v
    return out


class Watched(dict):
    """A block of settings that notes which of them are read."""
    def __init__(self, block):
        super().__init__(block)
        self.read = {}

    def __getitem__(self, k):
        self.read[k] = super().__getitem__(k)
        return self.read[k]

    def get(self, k, default=None):
        self.read[k] = super().get(k, default)
        return self.read[k]


KEPT = {}


def fit_once(y, t, step, period, n, fc, *, _real=F.fit_decay, **more):
    """lmproc.flim.fit_decay, which takes most of the time: a decay is fitted once for all settings that differ only in what a fit does not read."""
    key = pickle.dumps((y, t, step, period, n, more))
    for read, result in KEPT.setdefault(key, []):
        if all(repr(fc.get(k)) == repr(v) for k, v in read.items()):
            return dict(result)
    watched = Watched(fc)
    result = _real(y, t, step, period, n, watched, **more)
    KEPT[key].append((watched.read, result))
    return dict(result)


def counts_of(what):
    if what in (TWO, FAR):
        return ap.decay(200_000 if what == TWO else 100_000, [(0.4, 0.6), (0.6, 2.8)], background=20.0)
    y = ap.decay(200_000, [(1, 1.5)], background=20.0)
    return y + (ap.decay(6_000, [(1, 1.5)], t0=8.6, background=0.0) if what == PULSES else 0)


class TestEverySetting(ap.FolderCase):
    """config/lmproc/blocks/flim.yaml: "Every parameter that changes a FLIM output is here; lmproc/flim.py DEFAULTS are identical". That the two
    are identical is in test_flim.py; here each of them does something, on the way that the setting takes in a run (analysis.flim)."""

    def analyse(self, what, changes, wanted):
        """The folder with the outputs. wanted: the file that is looked at; a picture that is not looked at is not written, to save time."""
        d = self.folder()
        path, out, y = os.path.join(d, "a.lif"), os.path.join(d, "out"), counts_of(what)
        t = (np.arange(y.size) + 0.5) * STEP
        pulse = " ".join(f"{v:.0f}" for v in 1000 * np.exp(-((t - 1.6) / 0.1) ** 2 / 2))
        raw = ap.flim_image([y], STEP, tp.FREQ, STEP, PERIOD).replace(
            "</LifetimeDecays></FlimData>", "</LifetimeDecays><CalculatedInstrumentResponseFunctions><InstrumentResponseFunctions>"
            f"<StartTime>{t[0] * 1e-9}</StartTime><TimeStep>{STEP * 1e-9}</TimeStep><Frequency>{pulse}</Frequency></InstrumentResponseFunctions>"
            "</CalculatedInstrumentResponseFunctions></FlimData>")
        ap.write_lif(path, [lif.image("scan", ("Green",), lif.setting({2: ("", "Green")}, {488: 5}))], {0: raw})
        random, shape, maps = np.random.default_rng(3), (16, 24), []
        photons = random.integers(30, 400, shape).astype(float)
        if what == MAPS:
            point = (y * np.exp(2j * np.pi * t / PERIOD)).sum() / y.sum()
            real, imaginary = (v + random.normal(0, 0.02, shape) for v in (point.real, point.imag))
            maps = [tp.Map("Phasor Intensity", photons, None, "u0"), tp.Map("FlimMeanDecayTime 1 ch1", random.uniform(1.0, 3.0, shape), 1e9, "u1"),
                    tp.Map("Phasor Real", real, None, "u3"), tp.Map("Phasor Imaginary", imaginary, None, "u4"), tp.Map("Phasor Plot", np.eye(32), None, "u5")]
        if what == EXPORT:
            changes = {"ptu.search_dirs": [d], **changes}
            open(os.path.join(d, "scan_FLIM.ptu"), "wb").close()
        each = random.poisson(photons[..., None] * y / y.sum())[None]                  # the photons of every pixel, in place of the reader of .ptu
        real_open, real_tree = F._open_lif, F._image_tree

        def opened(p):
            """The .lif with the maps of LAS X below its lifetime image."""
            file = real_open(p)
            return types.SimpleNamespace(images=[*file.images, *maps], xml_element=file.xml_element, close=file.close)

        def tree(file):
            by, above = real_tree(types.SimpleNamespace(images=[m for m in file.images if m not in maps], xml_element=file.xml_element))
            raw_image = next(m for m in file.images if m.path == "scan/FLIM")
            mine = {id(m.xml_element) for m in maps}
            return by, lambda e: raw_image if id(e) in mine else above(e)
        stated = {"u1": {"identifier": "FlimMeanDecayTime", "component": "0", "min": [None], "max": [float(maps[1].a.max()) * 1.001e-9]}} if maps else {}
        from matplotlib.figure import Figure
        real_save, real_layout, real_figure = Figure.savefig, Figure.tight_layout, F._Writer.figure
        real_search = F._lm_poisson
        search = (lambda model, y, start, *a: real_search(model, y, start * 1.2, *a)) if what == FAR else real_search
        stem, ending = os.path.splitext(wanted)
        drawn = []

        def figure(writer, fig, kind, *a, **k):
            drawn.append(kind)
            return real_figure(writer, fig, kind, *a, **k)

        def save(fig, name, *a, **k):       # known by its kind, not by `name`: a file may be written under a passing name first
            if drawn[-1:] == [stem] and "." + (k.get("format") or os.path.splitext(name)[1][1:]) == ending:
                real_save(fig, name, *a, **k)
            else:
                open(name, "wb").close()
        with mock.patch.object(F, "_open_lif", opened), mock.patch.object(F, "_image_tree", tree), mock.patch.object(Figure, "savefig", save), \
                mock.patch.object(F._Writer, "figure", figure), \
                mock.patch.object(F, "fit_decay", fit_once), mock.patch.object(F, "_lm_poisson", search), \
                mock.patch.object(Figure, "tight_layout", real_layout if wanted.endswith(".png") else lambda fig, *a, **k: None), \
                mock.patch.object(F, "xml_image_stats", lambda fd: stated), mock.patch.object(pv, "embed_png"), mock.patch.object(pv, "embed_pdf"), \
                mock.patch.object(F, "PtuHistogramSource", lambda p, planes, detectors: F.ArrayHistogramSource(each, "CYXH", STEP * 1e-9, PERIOD * 1e-9, tp.FREQ)):
            settings = an.settings({"analysis": {"flim": nested({**QUICK, **changes})}})
            found = an.run_flim_hook(dict(path=path, name="scan"), out, "a", settings, 0.1, log=lambda *x: None)
        self.assertEqual(found["errors"], [])
        return out

    @staticmethod
    def content(folder, name, column):
        path = os.path.join(folder, "a__flim_" + name)
        if column == "is there":
            return os.path.exists(path)
        if name.endswith(".png"):
            with Image.open(path) as p:
                return p.size, p.convert("RGB").tobytes()
        return pd.read_csv(path, dtype=str, keep_default_na=False)[column].tolist()

    def compare(self, what):
        before = {}
        for setting, (of, beside, value, name, column) in SHOWN.items():
            if of != what:
                continue
            with self.subTest(setting=setting, output=name, column=column):
                key = repr(beside), name if name.endswith(".png") else ""
                if key not in before:
                    before[key] = self.analyse(what, beside, name)
                    if len(before) == 1:                                   # nothing changes when no setting does
                        again = self.analyse(what, beside, name)
                        self.assertEqual(self.content(again, name, column), self.content(before[key], name, column))
                after = self.content(self.analyse(what, {**beside, setting: value}, name), name, column)
                self.assertNotEqual(after, self.content(before[key], name, column))

    def test_every_setting_is_in_a_table(self):
        self.assertEqual(set(SHOWN) & set(NOT_SHOWN), set())
        self.assertEqual({*SHOWN, *NOT_SHOWN}, set(leaves(F.DEFAULTS)))
        for setting, why in NOT_SHOWN.items():
            if why == ONLY_ONE:
                self.assertEqual(cv.WORDS["analysis.flim." + setting], (leaves(F.DEFAULTS)[setting],), setting)

    def test_settings_of_the_maps(self):
        self.compare(MAPS)

    def test_settings_of_the_fit(self):
        self.compare(TWO)
        self.compare(FAR)

    def test_settings_of_the_second_pulse(self):
        self.compare(PULSES)

    def test_settings_of_an_export(self):
        self.compare(EXPORT)


# ------------------------------------------------------------------------------------------------ whole runs
DAY = whole.lif_time(dt.datetime(2030, 6, 18, 12))
FAST = {"flim": {"fit": ap.FAST}}


def write_flim_lif(path, pixels, tau):
    """A .lif with one image of one channel and a raw lifetime image below it whose stored decay has the lifetime tau (ns); as Bio-Formats needs it."""
    name, xml, data = lif.image("scan", ("Green",), lif.setting({2: ("Leica/FITC", "Green")}, {488: 5}), pixels=pixels, xy=pixels.shape[::-1])
    ap.write_lif(path, [(name, xml.replace("</Image>", DAY), data)], {0: ap.flim_image([ap.decay(50_000, [(1, tau)])], STEP, tp.FREQ, STEP, PERIOD)})
    block = "MemBlock_f".encode("utf-16-le")                                        # the photons, of which there are none
    with open(path, "ab") as fh:
        fh.write(struct.pack("<IIBQBI", 0x70, len(block) + 14, 0x2A, 0, 0x2A, len(block) // 2) + block)


def files_of(folder):
    """{path below folder: SHA-256} of the files that a run leaves there, without the manifests and without what was set aside."""
    out = {}
    for d, _, names in os.walk(folder):
        for n in names:
            rel = os.path.relpath(os.path.join(d, n), folder).replace(os.sep, "/")
            if n != pv.MANIFEST_NAME and "_superseded" not in rel:
                with open(os.path.join(d, n), "rb") as fh:
                    out[rel] = hashlib.sha256(fh.read()).hexdigest()
    return out


class TestNames(whole.WithBioFormats):
    """lmproc/README.md: "an output, a PNG or a figure that belongs to another source file or series than its name now stands for is never used"."""

    def test_two_source_folders_with_one_relative_path(self):
        """Two files day/a.lif of one size and one time. Each has the name `a` when it is the only one; the other's outputs are there under it."""
        f = self.folders(analysis=FAST)
        top = os.path.dirname(os.path.dirname(f.src))
        roots, pixels, taus = [os.path.join(top, n) for n in ("one", "two")], {}, {}
        for k, root in enumerate(roots):
            os.makedirs(os.path.join(root, "day"))
            path = os.path.join(root, "day", "a.lif")
            y, x = np.mgrid[:16, :24]
            pixels[root], taus[root] = (100 + 40 * (x if k else y)).astype("uint16"), (1.0, 3.0)[k]
            write_flim_lif(path, pixels[root], taus[root])
            os.utime(path, ns=(1_900_000_000 * 10 ** 9,) * 2)

        def outputs_are_of(*expected):
            rows = {r.root: r for r in f.series().itertuples()}
            self.assertEqual(set(rows), set(expected))
            for root, r in rows.items():
                np.testing.assert_array_equal(tifffile.imread(r.out_tif).squeeze(), pixels[root])
                picture = f.pictures(r.out_base)["ch00_ch0_grey"][..., 0].astype(int)
                along = np.diff(picture, axis=1 if root == roots[1] else 0)
                self.assertTrue((along >= 0).all() and along.any(), r.out_base)
                self.assertFalse(np.diff(picture, axis=0 if root == roots[1] else 1).any(), r.out_base)
                figures = os.path.join(os.path.dirname(os.path.dirname(r.out_tif)), "analysis", r.out_base)
                self.assertEqual(set(pd.read_csv(figures + "__intensity_stats.csv")["max"]), {pixels[root].max()})
                self.assertAlmostEqual(pd.read_csv(figures + "__flim_fits.csv").tau1_ns[0], taus[root], delta=0.1)
            return {r.out_base for r in rows.values()}
        for sources in (roots[1:], roots[:1], roots):
            with self.subTest(sources=[os.path.basename(r) for r in sources]):
                f.cfg["sources"] = sources
                if sources == roots[:1]:                                            # what is there is of the other file: without convert nothing is made of it
                    before = files_of(f.out)
                    failed, logs = f.run("catalog", "render", "analyse", "report")
                    self.assertTrue(any(failed.values()), logs)
                    after = files_of(f.out)
                    changed = {n for n in after if after[n] != before.get(n) and n.endswith((".png", ".pdf", "_stats.csv", "_fits.csv"))}
                    self.assertEqual(changed, set())
                failed, logs = f.run(*whole.STEPS)
                self.assertFalse([k for k, v in failed.items() if v], logs)
                self.assertEqual(outputs_are_of(*sources), {"a"} if len(sources) == 1 else {"day__a__one", "day__a__two"})

    def test_a_source_that_is_written_anew_while_it_is_converted(self):
        """A mixture of two states of a file is not a verified image, and the next run has the file as it is then."""
        from lmproc import convert
        f = self.folders()
        path = os.path.join(f.src, "a.lif")
        images = [np.random.default_rng(k).integers(1, 60000, (3, 16, 24)).astype("uint16") for k in range(2)]

        def write(k):
            name, xml, data = lif.sequential("scan", pixels=images[k])
            lif.write_lif(path + ".new", [(name, xml.replace("</Image>", DAY), data)])
            with open(path + ".new", "rb") as new, open(path, "r+b" if os.path.exists(path) else "wb") as fh:
                fh.write(new.read())
            os.remove(path + ".new")
        write(0)
        real, planes = convert._read_plane, []

        def read(src, *a):
            planes.append(a)
            if len(planes) == 2:                                                    # one plane is read, two are not
                write(1)
            return real(src, *a)
        with mock.patch.object(convert, "_read_plane", read):
            failed, logs = f.run("catalog", "convert")
        self.assertGreater(len(planes), 2)
        self.assertTrue(failed["convert"], logs)
        self.assertEqual([d for d, _, names in os.walk(f.out) for n in names if n.endswith(".ome.tif")
                          and os.path.basename(d) not in ("_failed", "_staging")], [])
        failed, logs = f.run("catalog", "convert")
        self.assertFalse(failed["convert"], logs)
        np.testing.assert_array_equal(tifffile.imread(f.series().out_tif[0]).squeeze(), images[1])


class TestPixelTypes(whole.WithBioFormats):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        try:
            import test_second_decoder_ims as ims
        except (ImportError, unittest.SkipTest) as e:
            raise unittest.SkipTest(f"the .ims files are written with h5py: {e}")
        cls.f = f = whole.Folders()
        cls.addClassCleanup(f.keep.cleanup)
        random, cls.made = np.random.default_rng(1), {}
        for name in ("uint32", "float32", "int16", "int32"):
            if name == "float32":
                a = random.normal(0, 1e5, (1, 1, 3, 32, 40)).astype(name)
                a[0, 0, 1, 4, 5] = np.nan
            else:
                a = random.integers(np.iinfo(name).min, np.iinfo(name).max, (1, 1, 3, 32, 40), dtype=name, endpoint=True)
            cls.made[name + ".ims"] = a.squeeze()
            ims.ConvertAnIms.whole_ims(os.path.join(f.src, name + ".ims"), "um", 0.1, data=a)
        cls.made["float.czi"], cls.made["float.lsm"] = (random.normal(0, 1e5, shape).astype("float32") for shape in ((24, 20), (16, 24)))
        vendor.write_czi(os.path.join(f.src, "float.czi"), [vendor.czi_block(cls.made["float.czi"], "GRAY32FLOAT", C=0)])
        vendor.write_lsm(os.path.join(f.src, "float.lsm"), cls.made["float.lsm"][None, None], sample_format=3)
        cls.failed, cls.logs = f.run("catalog", "convert", "analyse")
        cls.rows = {os.path.basename(r.path): r for r in f.series().itertuples()}

    def test_type_and_values(self):
        """lmproc/README.md: "dtype and values are never changed". Bio-Formats gives the signed integers of an .ims as unsigned ones, which cannot hold
        them: such an image is refused, and no image with other values takes its name."""
        self.assertEqual(set(self.rows), set(self.made))
        for name, a in self.made.items():
            with self.subTest(name):
                tif = self.rows[name].out_tif
                if name.startswith("int"):
                    self.assertFalse(os.path.exists(tif))
                    self.assertTrue([x for x in self.logs if x.startswith("FAIL") and f"/{name[:-4]} " in x], self.logs)
                else:
                    got = tifffile.imread(tif).squeeze()
                    self.assertEqual((got.dtype, got.shape), (a.dtype, a.shape))
                    self.assertEqual(got.tobytes(), a.tobytes())                        # the bits, so that NaN and -0.0 count too
        self.assertEqual(self.failed["convert"], 2)

    def test_percentiles(self):
        """docs/lmproc/ANALYSIS_METHODS.md, section 2: "Percentiles are exact, numpy method `inverted_cdf`: the smallest value v with CDF(v) >= p". Of
        32-bit integers above 2^24, which 32-bit floating point cannot hold, and of an image with a pixel without a number."""
        for name in ("uint32.ims", "float32.ims", "float.czi", "float.lsm"):
            with self.subTest(name):
                a, r = self.made[name], self.rows[name]
                table = pd.read_csv(os.path.join(os.path.dirname(os.path.dirname(r.out_tif)), "analysis", r.out_base + "__intensity_stats.csv"))
                top = np.fmax.reduce(a) if a.ndim == 3 else a
                for population, values in (("all_voxels", a), ("mip", top)):
                    values = np.sort(values[np.isfinite(values)].astype(float))
                    got, = table[table.population == population].to_dict("records")
                    self.assertEqual(got["n_pixels"], values.size)
                    columns = [c for c in table if c[0] == "p" and c[1:].replace(".", "").isdigit()]
                    self.assertGreaterEqual(len(columns), 10)
                    for c in columns:                                                    # the rank by whole numbers: ceil(p n / 100)
                        n = round(float(c[1:]) * 100) * values.size
                        self.assertEqual(got[c], values[max(-(-n // 10_000), 1) - 1], (population, c))


class TestLabel(whole.WithBioFormats):
    def test_a_colour_camera_and_a_long_name(self):
        """docs/lmproc/WORKFLOW.md, section 3.3: "a short label is burned into the top left of every display copy, drawn like the scale-bar label: `own
        display range`, `display range of <reference>`, [...] or the `range_source` of a colour-camera image; its text is stored in
        `DisplayRange_label`". The colours of the scale-bar label are set to two that no picture here has. (On a small picture a long label
        is cut at its edge; the stored text is whole.)"""
        f = self.folders()
        f.cfg["render"]["label_display_range"] = True
        f.cfg["render"]["scale_bar"].update(bar_rgb=[250, 0, 250], outline_rgb=[0, 90, 200])
        info = "<Image><AcquisitionDateAndTime>2030-01-06T10:30:00Z</AcquisitionDateAndTime></Image>"
        long_name = "a_name_as_long_as_people_give_them_" * 2
        y, x = np.mgrid[:200, :300]
        for k, name in enumerate(("first", long_name, "alone")):
            czi.write_czi(os.path.join(f.src, name + ".czi"), [((100 + 7 * k + x + y).astype("uint16"), {})], info=info)
        czi.write_czi(os.path.join(f.src, "colour.czi"), [(np.repeat((x // 2)[..., None], 3, 2).astype("uint8"), {})], info=info)
        f.run("catalog")
        rows = {os.path.basename(r.path)[:-4]: r for r in f.series().itertuples()}
        reference, member = (f"{rows[n].out_folder}/{rows[n].out_base}" for n in ("first", long_name))
        f.cfg["render"]["display_groups"] = {"g": {"members": [reference, member], "reference": reference}}
        failed, logs = f.run("catalog", "convert", "render")
        self.assertFalse([k for k, v in failed.items() if v], logs)
        words = {"first": f"display range of {reference}", long_name: f"display range of {reference}", "alone": "own display range",
                 "colour": "native values (colour camera)"}
        for name, label in words.items():
            pictures = [p for p in glob.glob(os.path.join(f.out, "*", "png", "*.png")) if os.path.basename(p).startswith(rows[name].out_base + "__")]
            self.assertTrue(pictures, name)
            for p in pictures:
                with self.subTest(os.path.basename(p)), Image.open(p) as picture:
                    self.assertEqual(picture.text["DisplayRange_label"], label)
                    a = np.asarray(picture.convert("RGB")).astype(int)
                    for colour in ((250, 0, 250), (0, 90, 200)):
                        at = np.argwhere((np.abs(a - colour) < 40).all(axis=2))
                        self.assertGreater(len(at), 20)
                        self.assertLess(at.min(axis=0)[0], 40)
                        self.assertLess(at.min(axis=0)[1], 40)


class TestTwoRuns(whole.WithBioFormats):
    """docs/PROVENANCE.md: "two runs of one version on the same source, with the same settings and with the switch on in both, write the same bytes
    into every file of class `data`"."""
    @classmethod
    def setUpClass(cls):                                                             # Java is asked for in the one test that needs it
        cls.enterClassContext(mock.patch.dict(os.environ, {pv.ENV_IDENTICAL_BYTES: "1"}))

    def same(self, a, b):
        data = {n for n in a if pv.output_class(n) == pv.DATA}
        self.assertEqual(set(a), set(b))
        self.assertEqual({n for n in data if a[n] != b[n]}, set())
        return data

    def test_all_steps_with_a_lifetime_image(self):
        whole.WithBioFormats.setUpClass.__func__(type(self))
        f = self.folders(analysis=FAST)
        write_flim_lif(os.path.join(f.src, "a.lif"), np.random.default_rng(2).integers(1, 4000, (16, 24)).astype("uint16"), 2.0)
        found, configured = [], shutil.copytree(f.cfg["config_dir"], f.cfg["config_dir"] + "_before")
        for _ in range(2):
            shutil.rmtree(f.out, ignore_errors=True)
            shutil.rmtree(f.cfg["config_dir"])
            shutil.copytree(configured, f.cfg["config_dir"])
            failed, logs = f.run(*whole.STEPS)
            self.assertFalse([k for k, v in failed.items() if v], logs)
            found.append({**files_of(f.out), **{"cfg/" + n: h for n, h in files_of(f.cfg["config_dir"]).items()}})
        data = {os.path.basename(n) for n in self.same(*found)}
        self.assertLessEqual({"catalog_series.csv", "catalog_files.csv", "sessions.csv", "METHODS_batch_conversion.md", "channel_table.csv", "a.ome.tif",
                              "a__flim_fits.csv", "a__flim_fit_ch1.png", "a__flim_fit_ch1.pdf", "a__flim_phasor.csv", "a__flim_summary.json"}, data)

    def twice(self, folder, *steps):
        """Run the steps of lmproc.qc on folder, put folder back as it was, and run them again: the names of the files of class data that they wrote."""
        from test_qc_failure_reporting import run
        before, found, given = folder + "_before", [], files_of(folder)
        shutil.copytree(folder, before)
        self.addCleanup(shutil.rmtree, before, True)
        for k in range(2):
            if k:
                shutil.rmtree(folder)
                shutil.copytree(before, folder)
            for argv in steps:
                code, said = run(*argv)
                self.assertEqual(code, 0, said)
            found.append(files_of(folder))
        return {os.path.basename(n) for n in self.same(*found) if found[0][n] != given.get(n)}

    def test_the_copies_of_an_image(self):
        import qc_synth
        d = os.path.join(self.folders().keep.name, "archive")
        root, qc = qc_synth.make_archive(d)
        table = pd.read_csv(os.path.join(qc, "01_sheet_catalogue_reconciliation.csv")).set_index("item_id").ome_tiff_relpath
        shutil.copy(os.path.join(root, table["IT-01"]), os.path.join(root, table["IT-02"]))
        pd.DataFrame([dict(dup_set=1, item_id=i, keep_item="IT-01", action=a, basis="the same pixels") for i, a in (("IT-01", "keep"), ("IT-02", "duplicate"))]
                     ).to_csv(os.path.join(qc, "duplicates", "duplicate_sets.csv"), index=False)
        written = self.twice(d, ("dup-hash", "--qc", qc, "--root", root, "--threads", "3"), ("dup-apply", "--qc", qc))
        self.assertLessEqual({"pixel_hashes.csv", "duplicate_sets_raw.csv", "04_control_assignment.csv"}, written)

    def test_the_flags_of_the_lifetimes(self):
        import test_published_promises_qc as qc_tests
        written = []

        def run(*argv):
            """In place of the one run of the step that `archive` makes."""
            written.append(self.twice(os.path.dirname(argv[argv.index("--qc") + 1]), argv))
            return 0, ""
        case = qc_tests.TestLifetimes("archive")
        self.addCleanup(case.doCleanups)
        with mock.patch.object(qc_tests, "run", run):
            case.archive(3)
        self.assertLessEqual({"flim_flags.csv", "flim_evidence_per_channel.csv", "flim_shift_vs_baseline.csv", "flim_two_pulse_fit_qc.pdf"}, written[0])


class TestMethodsText(whole.WithBioFormats):
    def test_the_text_is_of_what_was_done(self):
        """README.md: ImProc "writes tables that record what was done and a draft of the methods paragraph, for you to check and complete". It states
        what the files on disk went through: not a step that has not run, not a setting that was changed since, not a file that was not converted."""
        f = self.folders()

        def write(name, seed):
            pixels = np.random.default_rng(seed).integers(1, 4000, (3, 16, 24)).astype("uint16")
            image, xml, data = lif.sequential("scan", pixels=pixels)
            lif.write_lif(os.path.join(f.src, name), [(image, xml.replace("</Image>", DAY), data)])

        def text(*steps, fails=()):
            failed, logs = f.run(*steps, "report")
            self.assertEqual({k for k, v in failed.items() if v}, set(fails), logs)
            with open(os.path.join(f.wd, "reports", "METHODS_batch_conversion.md"), encoding="utf8") as fh:
                return " ".join(fh.read().split())
        write("a.lif", 1)
        now = text("catalog", "convert")
        self.assertIn("No PNG image was rendered.", now)
        self.assertNotIn("percentile", now)
        self.assertIn("percentile for fluorescence", text("render"))
        self.assertIn("1.0th-99.99th percentile for fluorescence", text())
        f.cfg["render"]["fl_percentiles"] = [5, 90]
        now = text()                                                                   # changed, and the pictures are still the earlier ones
        self.assertIn("1.0th-99.99th percentile for fluorescence", now)
        self.assertNotIn("90.0th", now)
        now = text("render")
        self.assertIn("5.0th-90.0th percentile for fluorescence", now)
        self.assertNotIn("99.99th", now)
        write("b.lif", 2)
        f.run("catalog")
        write("b.lif", 3)                                                              # changed after the catalogue: not converted
        os.utime(os.path.join(f.src, "b.lif"), ns=(1_900_000_000 * 10 ** 9,) * 2)
        now = text("convert", fails=("convert", "report"))
        self.assertIn("Of 2 files found, 2 raw and 0 deconvolved containers yielded 1 verified OME-TIFFs", now)
        self.assertIn("NOT VERIFIED: 1 series failed verification", now)
        self.assertIn("5.0th-90.0th percentile for fluorescence", now)                 # of the image that has pictures


if __name__ == "__main__":
    unittest.main(verbosity=2)
