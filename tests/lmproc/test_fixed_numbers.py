# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_fixed_numbers.py -- the numbers that LmProc measures in made recordings, compared with stored ones in every release.

Purpose
    "converts them losslessly to open formats (OME-TIFF), renders images with scale bars calibrated from the file's own metadata, measures
    what can be measured without assumptions, and writes tables that record what was done" (README.md): this sentence as a whole, on
    recordings whose every grey value is known, and with every number of the tables fixed (fixed_numbers.csv in this folder).
What is analysed (no microscope file; the grey values follow from a formula of whole numbers, not from a generator of random numbers of
a package, so they are the same with every version of every package)
    TestRecordings   two .czi files through all steps with Bio-Formats: a stack of 2 channels, 4 planes and 3 times with a disc that grows
                     with depth and fades with time, and a colour picture. Pixels of the OME-TIFF against the formula; statistics,
                     background, Otsu mask, histograms, depth and time profiles, display range, scale bar and pictures against the stored numbers.
    TestLifetimes    a .lif with two stored decays (one of 2.0 ns; one of 0.6 and 2.8 ns): fits and phasors against the stored numbers, and
                     the fitted lifetimes against those the decays were made with.
    TestStoredMaps   a stand-in for a .lif with the maps that LAS X stores for each pixel (photons, two lifetimes, an amplitude, the phasor), four pixels
                     of ten without light: statistics, histograms and the phasor of the pixels against the stored numbers.
    TestQualitySteps the intensity steps of lmproc.qc on six made images: metrics, thresholds and flags against the stored numbers.
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc -p test_fixed_numbers.py -v
How to renew the stored numbers: tests/fixed_numbers.py
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import functools
import glob
import hashlib
import importlib.util
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
import tifffile
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for folder in (os.path.join(HERE, "qc"), HERE, REPO):
    sys.path.insert(0, folder)
import test_czi_names as czi  # noqa: E402
import test_published_promises as stand_in  # noqa: E402
import test_published_promises_analysis as decays  # noqa: E402
import test_published_promises_metadata as whole  # noqa: E402

spec = importlib.util.spec_from_file_location("fixed_numbers", os.path.join(REPO, "tests", "fixed_numbers.py"))      # by its file: the folder
fixed = importlib.util.module_from_spec(spec)                                                                       # tests on the path would hide lmproc
spec.loader.exec_module(fixed)
STORED = os.path.join(HERE, "fixed_numbers.csv")
# A fit ends where the search ends, and the last steps of a search depend on the mathematical library of the system: one part in a thousand,
# far below the uncertainty of a lifetime; the numbers around it (likelihood, residuals) likewise.
# The threshold of the mask of lmproc.qc is found in numbers of 32 bits (seven figures).
TOLERANCE = [("flim", "", 1e-3, 1e-6), ("stored maps phasor", "", 1e-3, 1e-6), ("qc per_image_mask", "mask_log", 1e-5, 0.0), ("qc per_image_mask", "mask_thr", 1e-5, 0.0),
             ("qc per_image_mask", "mask_eta", 1e-5, 0.0)]
KEPT = ("channel", "n_exp", "irf_model", "model", "selected", "selected_bic")
STEPS_OF_SEARCH = ("n_iter",)              # how long a search takes is no measurement
SIZE = {"Z": 4, "C": 2, "T": 3, "Y": 48, "X": 64}
SCALE = ('<Scaling><Items><Distance Id="X"><Value>2.5E-07</Value></Distance><Distance Id="Y"><Value>2.5E-07</Value></Distance>'
         '<Distance Id="Z"><Value>1E-06</Value></Distance></Items></Scaling>')
DATE = "<AcquisitionDateAndTime>2030-01-06T10:30:00Z</AcquisitionDateAndTime>"
CHANNELS = '<Dimensions><Channels><Channel Id="Channel:0" Name="EGFP"/><Channel Id="Channel:1" Name="mCherry"/></Channels></Dimensions>'


def scatter(shape, seed, below):
    """Whole numbers from 0 to below - 1 without a visible order (the mixing step of SplitMix64, on 64-bit whole numbers)."""
    x = np.arange(1, int(np.prod(shape)) + 1, dtype=np.uint64) * np.uint64(0x9E3779B97F4A7C15) + np.uint64(seed)
    x = (x ^ (x >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
    x = (x ^ (x >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
    return ((x ^ (x >> np.uint64(31))) % np.uint64(below)).astype(np.int64).reshape(shape)


def plane(c, z, t):
    """Background of 100 or 150 with a scatter of 40, and a disc of radius 8 to 17 pixels that fades by 60 grey values a time point."""
    y, x = np.mgrid[:SIZE["Y"], :SIZE["X"]]
    disc = (y - 24) ** 2 + (x - 32) ** 2 < (8 + 3 * z) ** 2
    return (100 + 50 * c + scatter(disc.shape, 1000 + 100 * c + 10 * z + t, 40) + disc * (400 * (c + 1) - 60 * t)).astype("uint16")


def colour_picture():
    return scatter((40, 64, 3), 7, 200).astype("uint8")


def sums(rows, first="bin_lo", last="bin_hi", count="count"):
    """A histogram as its number of bins, of values and their sum and sum of squares, each of whole numbers."""
    n = [(float(r[first]), float(r[last]), float(r[count])) for r in rows if r[count] not in ("", "nan")]
    assert all(a == b for a, b, _ in n), "a bin of more than one grey value"
    return {"bins": len(n), "values": int(sum(c for *_, c in n)), "sum": int(sum(a * c for a, _, c in n)), "squares": int(sum(a * a * c for a, _, c in n))}


def noisy_decay(photons, parts, seed):
    """The counts of a decay with a scatter as wide as that of counted photons (the sum of twelve equal scatters is close to a normal one)."""
    mean = decays.decay(photons, parts, seed=None)
    normal = sum(scatter(mean.shape, seed + k, 1000) for k in range(12)) / 1000 - 6
    return np.rint(np.maximum(mean + normal * np.sqrt(mean), 0)).astype(int)


# ------------------------------------------------------------------------------------------------ the three analyses
def analyse_recordings(run):
    """All steps on the two .czi files, in the folders of run; the numbers of every table."""
    information = f"<Image>{DATE}{CHANNELS}</Image>"
    czi.write_czi(os.path.join(run.src, "stack.czi"), [(plane(c, z, t), {"C": c, "Z": z, "T": t}) for t in range(SIZE["T"]) for z in range(SIZE["Z"])
                                                       for c in range(SIZE["C"])], info=information, before=SCALE)
    czi.write_czi(os.path.join(run.src, "colour.czi"), [(colour_picture(), {})], info=f"<Image>{DATE}</Image>", before=SCALE)
    failed, log = run.run(*whole.STEPS)
    assert not any(failed.values()), "\n".join(log[-40:])
    out = {}
    for path in sorted(glob.glob(os.path.join(run.out, "*", "analysis", "*.csv"))):
        name, rows = os.path.basename(path)[:-4], fixed.read_rows(path)
        if name.endswith(("_histogram", "_intensity")):
            marker = [r for r in rows if r.get("marker", "histogram") != "histogram"]
            for sample in sorted({r.get("sample", "") for r in rows}):
                out.update(fixed.cells(name, [{"sample": sample, **sums([r for r in rows if r not in marker and r.get("sample", "") == sample])}], ["sample"]))
            if marker:
                out.update(fixed.cells(name + " (markers)", marker, ["marker"]))
        else:
            keys = [k for k in ("channel", "population", "record", "z_index", "t_index") if k in rows[0]]
            out.update(fixed.cells(name, rows, keys))
    for table in ("display_ranges.csv", "scale_bars.csv"):
        out.update(fixed.cells(table[:-4], fixed.read_rows(os.path.join(run.wd, table)), ["base", "variant", *(["channel"] if "display" in table else [])]))
    for base in ("stack", "colour"):       # the upper third, where the scale bar and its text are not: two builds of FreeType draw letters differently
        rows = [{"variant": v, **{c: float(p[:p.shape[0] // 3, :, k].astype(np.int64).sum()) for k, c in enumerate(("red", "green", "blue"))},
                 "height": p.shape[0], "width": p.shape[1]} for v, p in sorted(run.pictures(base).items())]
        out.update(fixed.cells(f"pictures of {base}", rows, ["variant"]))
    return out


def analyse_lifetimes():
    """The lifetime track of `analyse` on two stored decays: (the numbers of its tables, the rows of the fits)."""
    case = decays.FolderCase()
    try:
        _, stem = case.analyse_flim([noisy_decay(200000, [(1.0, 2.0)], 11), noisy_decay(400000, [(0.5, 0.6), (0.5, 2.8)], 31)],
                                    models=[1, 2], tail_models=[1, 2])
        out = {}
        for path in sorted(glob.glob(stem + "*.csv")):
            name, rows = os.path.basename(path)[3:-4], fixed.read_rows(path)
            if "t_ns" in rows[0]:          # the curve: every eighth bin
                out.update(fixed.cells(name, [{"bin": k, **{c: rows[k][c] for c in ("t_ns", "counts", "model_selected")}} for k in range(0, len(rows), 8)], ["bin"]))
            else:
                # a fit that was not selected has a component that the decay does not hold: where its search ends is chance
                rows = [r if r.get("selected", "True") == "True" else {k: v if k in KEPT else "" for k, v in r.items()} for r in rows]
                keys = [k for k in ("channel", "fit", "kind", "n_exp", "irf_model", "what") if k in rows[0]]
                out.update(fixed.cells(name, rows, keys, STEPS_OF_SEARCH))
        return out, fixed.read_rows(stem + "fits.csv")
    finally:
        case.doCleanups()


def analyse_stored_maps():
    """The lifetime track of `analyse` on maps that LAS X stored: the numbers of its tables that rest on them."""
    case = stand_in.TestStoredLifetimeMaps("run_flim")
    try:
        shape = case.HALF.shape
        photons = 60 + scatter(shape, 71, 400)
        photons[scatter(shape, 75, 10) < 4] = 0                  # four pixels of ten without light; the other maps hold a number there nevertheless
        real, imaginary = ((middle + scatter(shape, seed, 65) - 32) / 1024 for middle, seed in ((-15, 73), (722, 74)))       # around the phasor of the decay; exact in 16 bits
        stem = case.run_flim(photons.astype(float), times=(2048 + scatter(shape, 72, 1024)) / 1024, more=("FlimDecayTime 1 ch1", "FlimAmplitude 1 ch1"), phasor=(real, imaginary),
                             counts=noisy_decay(200000, [(1.0, 2.0)], 11))
        out = {}
        for path in sorted(glob.glob(stem + "*.csv")):
            name, rows = "stored maps " + os.path.basename(path)[8:-4], fixed.read_rows(path)
            if name.endswith(("fits", "fit_ch1")):               # these rest on the decay: analyse_lifetimes
                continue
            if name.endswith("phasor_ch1"):                      # the plot, one row for each bin: the middle of all
                bins = [[float(r[k]) for k in ("G_bin_left", "S_bin_left", "photon_weighted_count")] for r in rows if r["series"] == "phasor2d"]
                n = sum(b[2] for b in bins)
                rows = [{"photons": n, "G": sum(b[0] * b[2] for b in bins) / n, "S": sum(b[1] * b[2] for b in bins) / n}]
            keys = [k for k in ("map", "channel", "what", "bin_left") if k in rows[0]]
            out.update(fixed.cells(name, rows, keys))
        return out
    finally:
        case.doCleanups()


def analyse_quality():
    """intensity-metrics and intensity-flags on six made images: the numbers of their tables."""
    import qc_synth
    import test_pipeline
    count = iter(range(100))

    def picture(level, rng, size=64, bg=100, red=60):
        y, x = np.mgrid[:size, :size]
        disc = (y - 32) ** 2 + (x - 32) ** 2 < 21 ** 2
        return np.stack([bg - 10 + disc * k + scatter(disc.shape, 5000 + next(count), 21) for k in (level, red)]).astype(np.uint16)
    with tempfile.TemporaryDirectory() as tmp:
        with mock.patch.object(qc_synth, "_image", picture):
            _, qc = qc_synth.make_archive(tmp)
        for step in (["intensity-metrics", "--workers", "1"], ["intensity-flags", "--config", qc_synth.write_config(tmp)]):
            code, text = test_pipeline.run(*step, "--qc", qc)
            assert code == 0, text
        out = {}
        for name, keys in (("per_image_channel_metrics", ["item_id", "channel", "population"]), ("per_image_mask", ["item_id"]),
                           ("per_image_channel_ratios", ["item_id", "population", "num_channel", "den_channel"]), ("intensity_flags", ["item_id"]),
                           ("thresholds", ["group_id"]), ("reference_leave_one_out", ["group_id", "reference_item"])):
            out.update(fixed.cells("qc " + name, fixed.read_rows(os.path.join(qc, "intensity", name + ".csv")), keys))
        return out


def measure():
    """Every number, for the renewal."""
    whole.WithBioFormats.setUpClass()
    return {**analyse_recordings(whole.Folders()), **analyse_lifetimes()[0], **analyse_stored_maps(), **analyse_quality()}


@functools.cache
def stored():
    return fixed.read(STORED)


class Case(unittest.TestCase):
    def same_as_stored(self, found, belongs):
        """belongs(table) is true for the stored tables that this analysis writes."""
        want = {k: v for k, v in stored().items() if belongs(k[0])}
        self.assertGreater(len(want), 50)
        lines = fixed.differences(want, found, TOLERANCE)
        self.assertEqual(lines, [], f"\n{len(lines)} of {len(want)} stored numbers differ (tests/fixed_numbers.py says what to do):\n" + "\n".join(lines[:40]))


class TestRecordings(whole.WithBioFormats, Case):
    def test_input(self):
        """The recordings themselves are the ones that the stored numbers belong to."""
        digest = hashlib.sha256()
        for t in range(3):
            for z in range(4):
                for c in range(2):
                    digest.update(plane(c, z, t).astype("<u2").tobytes())
        digest.update(colour_picture().tobytes())
        self.assertEqual(digest.hexdigest(), "564ca53d60c27b0384038bff95ee0dd68fe0c6d9989402591fd46d61b25f6928")

    def test_every_number(self):
        run = whole.Folders()
        found = analyse_recordings(run)
        with self.subTest("lossless"):
            with tifffile.TiffFile(run.find("stack.ome.tif")) as tif:
                got, axes = tif.series[0].asarray(), tif.series[0].axes
            self.assertEqual(got.dtype, np.uint16)
            got = np.transpose(got, [axes.index(a) for a in "TZCYX"])
            np.testing.assert_array_equal(got, [[[plane(c, z, t) for c in range(2)] for z in range(4)] for t in range(3)])
            with tifffile.TiffFile(run.find("colour.ome.tif")) as tif:
                got, axes = tif.series[0].asarray().squeeze(), tif.series[0].axes
            np.testing.assert_array_equal(got if got.shape[-1] == 3 else np.moveaxis(got, 0, -1), colour_picture()[..., ::-1], axes)     # a .czi holds blue first
        with self.subTest("scale bar"):
            for r in fixed.read_rows(os.path.join(run.wd, "scale_bars.csv")):
                self.assertEqual(float(r["scale_bar_px_drawn"]) * 0.25, float(r["scale_bar_um"]), r["variant"])       # 0.25 um: the file's own size
                x = np.asarray(Image.open(r["png"]).convert("L"))[-int(r["bar_margin_px"]) - 2]                      # a row through the bar
                self.assertEqual(int((x == 255).sum()), int(r["scale_bar_px_drawn"]), r["png"])
        with self.subTest("measures, without lmproc"):
            for c in range(2):
                v = np.array([[plane(c, z, t) for z in range(4)] for t in range(3)]).astype(float)
                at = ("stack__intensity_stats", f"{c} | all_voxels")
                self.assertEqual([float(found[(*at, k)]) for k in ("n_pixels", "min", "max")], [v.size, v.min(), v.max()])
                self.assertAlmostEqual(float(found[(*at, "mean")]), v.mean(), 9)
                self.assertAlmostEqual(float(found[(*at, "sd")]), v.std(), 9)
        self.same_as_stored(found, lambda table: not table.startswith(("flim", "stored maps", "qc ")))


class TestLifetimes(Case):
    def test_every_number(self):
        found, fits = analyse_lifetimes()
        best = {r["channel"]: r for r in fits if r["selected_bic"] == "True"}
        self.assertAlmostEqual(float(best["1"]["tau1_ns"]), 2.0, delta=0.02)                 # what the decays were made with
        self.assertAlmostEqual(float(best["2"]["tau1_ns"]), 0.6, delta=0.03)
        self.assertAlmostEqual(float(best["2"]["tau2_ns"]), 2.8, delta=0.1)
        self.same_as_stored(found, lambda table: table.startswith("flim"))


class TestStoredMaps(Case):
    def test_every_number(self):
        self.same_as_stored(analyse_stored_maps(), lambda table: table.startswith("stored maps"))


class TestQualitySteps(Case):
    def test_every_number(self):
        self.same_as_stored(analyse_quality(), lambda table: table.startswith("qc "))


if __name__ == "__main__":
    if sys.argv[1:] == ["--renew"]:
        sys.exit(fixed.renew(STORED, measure, TOLERANCE))
    unittest.main()
