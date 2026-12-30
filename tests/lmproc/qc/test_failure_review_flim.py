"""
tests/lmproc/qc/test_failure_review_flim.py -- failure paths of `lmproc.qc flim-flags` found by the 1.2.0 review
of failure paths (docs/FAILURE_REVIEW.md, rows L1 to L5).

Each test states what 1.1.0 did and what the step does now. Every input is synthetic: the acquisition of
`flim_archive` (tests/lmproc/qc/test_qc_failure_reporting.py) and, for the per-pixel maps, a stand-in for the
`liffile` module, so that no `.lif` file is read and nothing is downloaded.

    L1  perpixel_spread returned an empty result, without a reason, when the LAS X phasor maps were not stored as
        exactly one image each, when a channel was outside the map stack, or when the fitted-IRF phasor was not
        finite. Now each such channel gets a reason (px_note), carried into value_caveat of
        flim_evidence_per_channel.csv.
    L3  An expected channel that no FLIM detector recorded: shift wrote no row for it, and reference stopped with an
        IndexError. Now both write a row that says so.
    L4  shift with no reference subgroup large enough for the leave-one-out check stopped with KeyError 'layer'.
        Now the table is written with its columns and no rows, and the log says why.
    L5  evidence with no row holding a value of a lifetime column (no __flim_fits.csv anywhere in the run), and shift
        with no value compared with a baseline (a run without reference acquisitions), stopped later steps with a
        KeyError. Now the columns are written as NA and every row says why in its status.

Run from the repository root:  python -m unittest discover -s tests/lmproc -p "test_failure_review_flim.py"

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import glob
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for _p in (str(ROOT), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import qc_synth  # noqa: E402
from improc import provenance  # noqa: E402
from lmproc.qc import lifetime  # noqa: E402
from test_qc_failure_reporting import flim_archive, run  # noqa: E402

EXCITATION_920 = json.dumps([{"nm": 920.0, "pct": 5.0}])
EXCITATION_BOTH = json.dumps([{"nm": 1045.0, "pct": 10.0}, {"nm": 920.0, "pct": 20.0}])


# ---------------------------------------------------------------------------------------------- stand-in for liffile
class _Image:
    def __init__(self, path, array, dims=None):
        self.path = path
        self._a = np.asarray(array)
        if dims:
            self.dims = dims

    def asarray(self):
        return self._a


def fake_liffile(images):
    """A module object with LifFile(path) -> context manager whose .images are `images` (list of _Image)."""
    class LifFile:
        def __init__(self, path):
            self.images = images

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False
    return types.SimpleNamespace(LifFile=LifFile)


def maps(base, n_channels=1, size=6, photons=100.0, g=0.5, s=0.3):
    """The three LAS X per-pixel phasor maps of image `base`: uniform G, S and photon count per channel."""
    shape = (n_channels, size, size)
    return [_Image(base + "/Phasor Real", np.full(shape, g)),
            _Image(base + "/Phasor Imaginary", np.full(shape, s)),
            _Image(base + "/Phasor Intensity", np.full(shape, photons))]


def phasor_rows(*channels, irf_phase=0.0, irf_mod=1.0):
    return pd.DataFrame([dict(channel=c, irf_phase_rad=irf_phase, irf_modulation=irf_mod) for c in channels])


SUMMARY = {"lif_path": "synthetic.lif", "image_path": "img"}


class TestL1PerPixelSpreadReasons(unittest.TestCase):
    def spread(self, images, rows):
        with mock.patch.dict(sys.modules, {"liffile": fake_liffile(images)}):
            return lifetime.perpixel_spread(SUMMARY, rows)

    def test_maps_absent_give_a_reason_per_channel(self):
        res = self.spread([], phasor_rows(1, 2))
        self.assertEqual(sorted(res), [1, 2])
        for c in (1, 2):
            self.assertEqual(set(res[c]), {"px_note"})
            self.assertIn("0 images named 'img/Phasor Real'", res[c]["px_note"])

    def test_a_map_stored_twice_gives_a_reason(self):
        imgs = maps("img") + [_Image("img/Phasor Real", np.zeros((1, 6, 6)))]
        res = self.spread(imgs, phasor_rows(1))
        self.assertIn("2 images named 'img/Phasor Real'", res[1]["px_note"])

    def test_channel_outside_the_stack_gives_a_reason(self):
        res = self.spread(maps("img", n_channels=1), phasor_rows(1, 2))
        self.assertIn("px_G_recomputed", res[1])                        # channel 1 computed as before
        self.assertIn("channel 2 is not in the LAS X phasor map stack", res[2]["px_note"])

    def test_non_finite_irf_phasor_gives_a_reason(self):
        res = self.spread(maps("img"), phasor_rows(1, irf_phase=float("nan")))
        self.assertIn("fitted-IRF phasor (phase, modulation) of this channel is not finite", res[1]["px_note"])

    def test_values_unchanged_where_the_maps_are_complete(self):
        res = self.spread(maps("img", g=0.5, s=0.3, photons=100.0), phasor_rows(1))
        self.assertNotIn("px_note", res[1])
        self.assertEqual(res[1]["px_n_pixels_recomputed"], 36)
        self.assertAlmostEqual(res[1]["px_G_recomputed"], 0.5)
        self.assertAlmostEqual(res[1]["px_S_recomputed"], 0.3)
        self.assertAlmostEqual(res[1]["px_sd_G"], 0.0)

    def test_dark_pixels_beside_thin_lines(self):
        """Known issue 369: pixels without photons, 0 or no number in the maps, went into the 3 x 3 median and pulled the centroid to (0, 0)."""
        lit = np.zeros((1, 6, 6), bool)
        lit[:, :, ::3] = True
        for dark in (0.0, np.nan):
            imgs = maps("img")
            for im, v in zip(imgs, (0.5, 0.3, 100.0)):
                im._a = np.where(lit, v, 0.0 if v == 100.0 else dark)
            res = self.spread(imgs, phasor_rows(1))[1]
            self.assertEqual((res["px_n_pixels_recomputed"], round(res["px_G_recomputed"], 9), round(res["px_S_recomputed"], 9), round(res["px_sd_G"], 9)), (12, 0.5, 0.3, 0.0))

    def test_the_rows_of_the_fit_of_las_x_are_no_decay(self):
        """Known issue 432: with flim.fit.fit_window_ns, the curve of LAS X has more points than the decay: the fit failed, without a reason."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a__flim_fit_ch1.csv")
            pd.DataFrame(dict(t_ns=[0.1, 0.2, np.nan], counts=[5, 0, np.nan], lasx_fit=[5.0, 1.0, 0.5])).to_csv(p, index=False)
            t = lifetime._decay_table(p)
        self.assertEqual((t["t_ns"].tolist(), t["counts"].tolist()), ([0.1, 0.2], [5, 0]))

    def test_every_plane_of_a_stack_is_used(self):
        """KNOWN_ISSUES 182: the maps of a z-stack of one detector have the axes Z, Y, X, and only the first plane was used."""
        w = np.stack([np.full((6, 6), 20.0), np.full((6, 6), 200.0), np.full((6, 6), 200.0)])
        g = np.stack([np.full((6, 6), 0.9), np.full((6, 6), 0.4), np.full((6, 6), 0.4)])
        for dims, cut in ((("Z", "Y", "X"), lambda a: a), (("C", "Z", "Y", "X"), lambda a: a[None]), (("Z", "C", "Y", "X"), lambda a: a[:, None])):
            imgs = [_Image("img/Phasor " + n, cut(a), dims) for n, a in (("Real", g), ("Imaginary", g / 2), ("Intensity", w))]
            res = self.spread(imgs, phasor_rows(1, 2))
            self.assertEqual((res[1]["px_planes"], res[1]["px_n_pixels_recomputed"], res[1]["px_n_photons_recomputed"]), (3, 108, w.sum()))
            self.assertAlmostEqual(res[1]["px_G_recomputed"], (w * g).sum() / w.sum())
            self.assertIn("channel 2 is not in the LAS X phasor map stack (1 channel(s))", res[2]["px_note"])
        imgs = [_Image("img/Phasor " + n, a[1], ("Y", "X")) for n, a in (("Real", g), ("Imaginary", g / 2), ("Intensity", w))]
        self.assertAlmostEqual(self.spread(imgs, phasor_rows(1))[1]["px_G_recomputed"], 0.4)      # one detector, one plane
        imgs = [_Image("img/Phasor " + n, a, ("X", "Y", "Z")) for n, a in (("Real", g), ("Imaginary", g / 2), ("Intensity", w))]
        self.assertIn("has the axes ('X', 'Y', 'Z')", self.spread(imgs, phasor_rows(1))[1]["px_note"])

    def test_the_spread_of_an_earlier_version_is_read_again(self):
        d = tempfile.mkdtemp(prefix="lmproc_flim_l1_")
        self.addCleanup(shutil.rmtree, d, True)
        cfg = qc_synth.write_config(d)
        qc, out = flim_archive(d, EXCITATION_920, lif_summary=True, px_cache=pd.DataFrame([dict(item_id="F-01", flim_channel=1, px_n_pixels_recomputed=7)]))
        step = ("flim-flags", "evidence", "--qc", qc, "--out-dir", out, "--config", cfg)
        value = lambda: pd.read_csv(os.path.join(out, "flim_evidence_per_channel.csv"), comment="#").ph_px_n_pixels_recomputed.iloc[0]
        lif = json.loads(next(Path(d).rglob("*__flim_summary.json")).read_text(encoding="utf-8"))
        with mock.patch.dict(sys.modules, {"liffile": fake_liffile(maps(lif["image_path"]))}):
            rc, txt = run(*step)                                      # the .lif is not there: the value stays, and is named
            self.assertEqual((rc, value()), (0, 7), txt)
            self.assertIn("used only the first plane of a z-stack", txt)
            with mock.patch.object(lifetime.os.path, "exists", lambda p, real=os.path.exists: p == lif["lif_path"] or real(p)):
                rc, txt = run(*step)
            self.assertEqual((rc, value()), (0, 36), txt)
            rc, txt = run(*step)
            self.assertEqual((rc, value(), "first plane" in txt), (0, 36, False), txt)

    def test_the_maps_of_several_detectors_and_planes_are_read_after_an_earlier_version(self):
        """1.4.0 did not use maps with the axes C, Z, Y, X and wrote that the channel is not in them; that text stayed in the cache."""
        d = tempfile.mkdtemp(prefix="lmproc_flim_l1_")
        self.addCleanup(shutil.rmtree, d, True)
        cfg = qc_synth.write_config(d)
        note = "per-pixel spread not computed: channel 1 is not in the LAS X phasor map stack (shape (1, 3, 6, 6))"
        qc, out = flim_archive(d, EXCITATION_920, lif_summary=True, px_cache=pd.DataFrame([dict(item_id="F-01", flim_channel=1, px_note=note)]))
        lif = json.loads(next(Path(d).rglob("*__flim_summary.json")).read_text(encoding="utf-8"))
        imgs = [_Image(m.path, np.repeat(m.asarray()[:, None], 3, axis=1), ("C", "Z", "Y", "X")) for m in maps(lif["image_path"])]
        with mock.patch.dict(sys.modules, {"liffile": fake_liffile(imgs)}):
            for there, pixels in ((False, None), (True, 108)):            # without the .lif the row stays, and the step does not fail
                with mock.patch.object(lifetime.os.path, "exists", lambda p, real=os.path.exists: (there and p == lif["lif_path"]) or real(p)):
                    rc, txt = run("flim-flags", "evidence", "--qc", qc, "--out-dir", out, "--config", cfg)
                self.assertEqual(rc, 0, txt)
                ev = pd.read_csv(os.path.join(out, "flim_evidence_per_channel.csv"), comment="#").iloc[0]
                self.assertEqual(ev.get("ph_px_n_pixels_recomputed"), pixels)

    def test_reason_reaches_value_caveat_and_does_not_fail_the_step(self):
        d = tempfile.mkdtemp(prefix="lmproc_flim_l1_")
        self.addCleanup(shutil.rmtree, d, True)
        cfg = qc_synth.write_config(d)
        qc, out = flim_archive(d, EXCITATION_920, lif_summary=True)
        with mock.patch.dict(sys.modules, {"liffile": fake_liffile([])}):
            rc, txt = run("flim-flags", "evidence", "--qc", qc, "--out-dir", out, "--config", cfg)
        self.assertEqual(rc, 0, txt)                                       # a reason, not a read error
        ev = pd.read_csv(os.path.join(out, "flim_evidence_per_channel.csv"), comment="#")
        ch1 = ev[ev.flim_channel == 1].iloc[0]
        self.assertIn("per-pixel spread not computed: 0 images named", ch1.ph_px_note)
        self.assertIn("per-pixel spread not computed", ch1.value_caveat)


class TestCachesOfAnEarlierAnalyse(unittest.TestCase):
    """The step took its cached fits and spreads for the present ones after `analyse` had written another decay or another
    IRF: the tables held the values of the earlier decay, with exit code 0 and no message."""

    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="lmproc_flim_caches_")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.cfg = qc_synth.write_config(self.d)
        self.qc, self.out = flim_archive(self.d, EXCITATION_920, lif_summary=True)
        self.fit = pd.read_csv(os.path.join(self.out, "_cache_two_pulse_fits.csv")).iloc[0].to_dict()
        self.base = os.path.join(self.d, "analysis", "img_F-01")

    def decay(self, photons):
        pd.DataFrame({"t_ns": np.arange(100) * 0.097, "counts": np.full(100, photons / 100)}).to_csv(self.base + "__flim_fit_ch1.csv", index=False)

    def fit_all_decays(self, decays):
        """In place of the fits, which take most of a minute: the row of the archive with the photons of the decay."""
        return [dict(self.fit, item_id=i, flim_channel=k, p2_photons_hist=d.sum(), pA_photons=d.sum()) for (i, k), (_, d, _) in decays.items()]

    def irf(self, phase):
        f = self.base + "__flim_phasor.csv"
        pd.read_csv(f).assign(irf_phase_rad=phase).to_csv(f, index=False)

    def evidence(self, *options):
        """(were the decays fitted again, were maps read again), the row of detector 1, the text of the step"""
        with mock.patch.dict(sys.modules, {"liffile": fake_liffile(maps("img"))}), \
                mock.patch.object(lifetime, "fit_all_decays", self.fit_all_decays):
            rc, txt = run("flim-flags", "evidence", "--qc", self.qc, "--out-dir", self.out, "--config", self.cfg, *options)
        self.assertEqual(rc, 0, txt)
        ev = pd.read_csv(os.path.join(self.out, "flim_evidence_per_channel.csv"), comment="#")
        self.assertNotIn("ph_px_irf_phase_rad", ev.columns)                               # the tables have no new column
        return ("stored decays with the pulse-resolved model" in txt, "reading per-pixel" in txt), ev.set_index(["item_id", "flim_channel"]).loc[("F-01", 1)], txt

    def spread_of_131(self):
        """The cached spread as 1.3.1 or earlier wrote it, without its IRF."""
        f = os.path.join(self.out, "_cache_perpixel_phasor_spread.csv")
        pd.read_csv(f, comment="#").drop(columns=["px_irf_phase_rad", "px_irf_modulation"]).to_csv(f, index=False)
        os.remove(os.path.join(self.out, provenance.MANIFEST_NAME))             # else it is a changed cache

    def second_acquisition(self):
        for f, column in (("04_control_assignment", ["image_name"]), ("03_acquisition_settings_per_channel", [])):
            t = pd.read_csv(os.path.join(self.qc, f + ".csv"))
            pd.concat([t, t.assign(item_id="F-02", **{c: "img_F-02" for c in column})]).to_csv(os.path.join(self.qc, f + ".csv"), index=False)
        for f in glob.glob(self.base + "__flim_*"):
            shutil.copy(f, f.replace("img_F-01", "img_F-02"))

    def assertCalibratedWith(self, phase, r):
        self.assertAlmostEqual(np.arctan2(r.ph_px_S_recomputed, r.ph_px_G_recomputed), np.arctan2(0.3, 0.5) - phase, places=6)

    def test_phasor_maps_that_las_x_made_again(self):
        """Known issue 119: with the same decay the IRF is the same, and the spread of the earlier maps stayed without a word."""
        lif = os.path.join(self.d, "source.lif")
        with open(self.base + "__flim_summary.json", encoding="utf-8") as fh:
            summary = dict(json.load(fh), lif_path=lif)
        with open(self.base + "__flim_summary.json", "w", encoding="utf-8") as fh:
            json.dump(summary, fh)

        def analysed(sha):
            with open(self.base + "__analysis.json", "w", encoding="utf-8") as fh:
                json.dump(dict(inputs=dict(source_sha256={lif: sha})), fh)
        self.assertEqual(self.evidence()[0][1], True)                          # the maps are read for the first time
        cache = os.path.join(self.out, "_cache_perpixel_phasor_spread.csv")
        analysed("a" * 64)                                                    # the cache does not say which .lif it was
        self.assertFalse(self.evidence()[0][1])                               # the .lif is not there: the spread stays
        with open(lif, "wb"):
            pass
        again, row, text = self.evidence()
        self.assertTrue(again[1])
        self.assertIn("can be that of earlier phasor maps", text)
        self.assertNotIn("ph_px_source_sha256", row.index)                    # the tables have no new column
        self.assertEqual(set(pd.read_csv(cache, comment="#").px_source_sha256), {"a" * 64})
        self.assertFalse(self.evidence()[0][1])                               # nothing changed
        analysed("b" * 64)
        self.assertTrue(self.evidence()[0][1])
        self.assertFalse(self.evidence()[0][1])

    def test_an_acquisition_with_several_flim_images_is_named(self):
        """Known issue 291: `analyse` names their files <image>__<FLIM image>__flim_*. The step read none of them, and the acquisition
        looked like one without a fit. One called img_F-01__x beside it is an acquisition of its own."""
        self.second_acquisition()
        for f in glob.glob(self.base + "__flim_*"):
            for stem in ("img_F-01__A", "img_F-01__B"):
                shutil.copy(f, f.replace("img_F-01", stem))
            os.remove(f)
        _, r, txt = self.evidence()
        self.assertEqual(r.own_model, "none (2 FLIM images in one acquisition, none read)")
        self.assertIn("WARNING: F-01 has 2 FLIM images (img_F-01__A, img_F-01__B)", txt)
        self.assertNotIn("WARNING: F-02", txt)
        folder = os.path.dirname(self.base)
        self.assertEqual(lifetime.several_flim_images(folder, "img_F-01", {"img_F-01", "img_F-01__A"}), ["img_F-01__B"])
        self.assertEqual(lifetime.several_flim_images(folder, "img_F-02", {"img_F-02"}), [])
        self.assertEqual(lifetime.several_flim_images(os.path.join(folder, "none"), "img_F-01", {"img_F-01"}), [])

    def test_another_decay_or_irf_is_not_answered_from_the_cache(self):
        made, r, _ = self.evidence()
        self.assertEqual((made, r.xtun_photons), ((False, True), 1e5))                    # the archive has no spread yet
        self.assertEqual(self.evidence()[0], (False, False))                              # nothing changed: the caches are used
        self.decay(1e6)
        made, r, _ = self.evidence()
        self.assertEqual((made, r.p2_photons_hist, r.xtun_photons), ((True, False), 1e6, 1e6))
        self.irf(0.4)
        made, r, _ = self.evidence()
        self.assertEqual(made, (False, True))
        self.assertCalibratedWith(0.4, r)
        self.assertEqual(self.evidence()[0], (False, False))

    def test_a_spread_of_an_earlier_version_is_computed_again_where_the_irf_can_be_another(self):
        self.evidence()
        self.spread_of_131()
        self.irf(0.4)
        fits = pd.DataFrame([dict(channel=1, fit_type="tail", selected=False)])
        fits.to_csv(self.base + "__flim_fits.csv", index=False)                           # `analyse` has kept these tables:
        self.assertEqual(self.evidence()[0], (False, False))                              # the IRF is that of the cache
        fits.assign(other_solution=np.nan).to_csv(self.base + "__flim_fits.csv", index=False)
        made, r, _ = self.evidence("--refit")                                             # whatever becomes of the other cache
        self.assertEqual(made, (True, True))
        self.assertCalibratedWith(0.4, r)
        self.assertEqual(self.evidence()[0], (False, False))

    def test_a_decay_that_is_there_no_more_has_no_value_of_the_caches(self):
        self.second_acquisition()
        self.evidence()
        for f in ("fit_ch1", "phasor"):
            os.remove(f"{self.base}__flim_{f}.csv")
        made, r, txt = self.evidence()
        self.assertEqual(made, (False, False))
        self.assertTrue(r[["p2_photons_hist", "ph_px_sd_G"]].isna().all())
        self.assertIn("1 cached fit(s) have no stored decay any more: not used", txt)
        self.assertIn("1 cached per-pixel spread(s) have no phasor any more: not used", txt)
        lines = pd.read_csv(os.path.join(self.out, "flim_pulse_resolved_per_line.csv"), comment="#")
        self.assertEqual(lines.item_id.unique().tolist(), ["F-02"])

    def test_only_the_spread_that_can_be_another_is_read_again(self):
        """The maps of the other acquisition cannot be read now: its spread stays."""
        self.evidence()
        self.second_acquisition()                                                         # it is in neither of the caches
        self.assertEqual(self.evidence()[0], (True, True))
        with open(self.base.replace("F-01", "F-02") + "__flim_summary.json", "w", encoding="utf-8") as f:
            json.dump(dict(lif_path="not there", image_path="other", channels={}), f)
        self.irf(0.4)
        made, r, txt = self.evidence()
        self.assertIn("of 1 acquisitions", txt)
        self.assertCalibratedWith(0.4, r)
        c = pd.read_csv(os.path.join(self.out, "_cache_perpixel_phasor_spread.csv"), comment="#").set_index("item_id")
        self.assertTrue(c.loc["F-02", "px_G_recomputed"] > 0)
        self.assertEqual(self.evidence()[0], (False, False))

    def test_the_picture_does_not_show_the_model_of_another_decay(self):
        self.evidence()
        self.decay(1e6)
        rc, txt = run("flim-flags", "qcplot", "--qc", self.qc, "--out-dir", self.out, "--config", self.cfg)
        self.assertEqual(rc, 0, txt)
        self.assertIn("WARNING: F-01, HyD NDD 1: another decay, laser line or setting since the fit: run flim-flags all", txt)

    def settings_03(self, excitation):
        f = os.path.join(self.qc, "03_acquisition_settings_per_channel.csv")
        pd.read_csv(f).assign(excitation=excitation).to_csv(f, index=False)

    def test_a_corrected_laser_line_or_setting_is_not_answered_from_the_cache(self):
        """KNOWN_ISSUES 116: the fit depends on the lines of table 03, their power and the constants of the configuration."""
        self.evidence()
        self.assertEqual(self.evidence()[0], (False, False))                              # nothing changed
        self.settings_03(EXCITATION_BOTH)
        made, r, txt = self.evidence()
        self.assertEqual((made, r.excitation_lines), ((True, False), "1045+920"))
        self.assertIn("were fitted there from another decay, other laser lines or other settings", txt)
        self.assertNotIn("p2_inputs_sha256", r.index)                                     # the tables have no new column
        self.assertEqual(self.evidence()[0], (False, False))
        self.settings_03(EXCITATION_BOTH.replace(": 20.0", ": 35.0"))                             # the power decides between two pulses
        self.assertEqual(self.evidence()[0], (True, False))
        self.settings_03(EXCITATION_BOTH.replace(": 20.0", ": 35.0").replace('"pct"', ' "pct"'))  # the same, written otherwise
        self.assertEqual(self.evidence()[0], (False, False))
        for flim in (dict(rep_rate_mhz=40.0), dict(tcspc_bin_ns=0.0975), dict(tau_max_ns=4.0), dict(delta_half_range_ns=0.5),
                     dict(delta_seed_ns={920: 7.0})):
            self.cfg = qc_synth.write_config(self.d, flim=flim)
            self.assertEqual(self.evidence()[0], (True, False), flim)
            self.assertEqual(self.evidence()[0], (False, False), flim)
        self.cfg = qc_synth.write_config(self.d, flim=dict(delta_seed_ns={920: 7.0, 800: 6.9}, n_workers=1, min_photons=5))
        self.assertEqual(self.evidence()[0], (False, False))                              # no fit depends on these: 800 nm is of no image

    def test_the_fits_of_an_earlier_version_are_made_again_once(self):
        self.evidence()
        f = os.path.join(self.out, "_cache_two_pulse_fits.csv")
        pd.read_csv(f, comment="#").drop(columns="p2_inputs_sha256").assign(
            p2_params="[1.0, 1.0, 7.96, 0.06, 11.0, 1.0]", p2_nA=1, p2_nB=0).to_csv(f, index=False)
        os.remove(os.path.join(self.out, provenance.MANIFEST_NAME))                       # else it is a changed cache
        rc, txt = run("flim-flags", "qcplot", "--qc", self.qc, "--out-dir", self.out, "--config", self.cfg)
        self.assertEqual((rc, "since the fit" in txt), (0, False), txt)                   # the same decay: its picture is right
        self.assertIn("WARNING: the cached fits are of version 1.3.1 or earlier and do not say", txt)
        made, _, txt = self.evidence()
        self.assertEqual(made, (True, False))
        self.assertIn("or by version 1.3.1 or earlier, which does not say from what", txt)
        self.assertEqual(self.evidence()[0], (False, False))


class TestTheReferenceOfAnEarlierFit(unittest.TestCase):
    """KNOWN_ISSUES 116: `all` does not run the step reference. After new fits its table was that of the earlier ones, and the flag
    was made of the new lifetime and the earlier comparison, with exit code 0 and no message."""
    REFERENCES = {f"R-{i}": 1.0 + 0.01 * i for i in range(5)}
    FAR, NEAR = "lifetime shifted, not toward fluorophore", "lifetime consistent with fluorophore"

    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="lmproc_flim_reference_")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.cfg = qc_synth.write_config(self.d, flim=dict(reference_rules={"construct-A": dict(mode="direct", exact="FP-1", label="FP-1")}))
        self.qc, self.out = flim_archive(self.d, EXCITATION_920, lif_summary=False, px_cache=pd.DataFrame(
            [dict(item_id="F-01", flim_channel=1, px_n_pixels_recomputed=100)]))
        self.row = pd.read_csv(os.path.join(self.out, "_cache_two_pulse_fits.csv")).iloc[0].to_dict()
        os.remove(os.path.join(self.out, "_cache_two_pulse_fits.csv"))
        self.images(["F-01"])
        self.tau, self.phasor = {**self.REFERENCES, "F-01": 3.0, "F-02": 3.0}, {}
        self.table = os.path.join(self.d, "ref.csv")
        pd.DataFrame([dict(fluorophore="FP-1", tau_ns=3.0, tau_low_ns=2.9, tau_high_ns=3.1, conditions="made up", doi="10.0/0")]).to_csv(
            self.table, index=False)

    def images(self, treated):
        """The tables 03 and 04 of these acquisitions and five references; each decay has its own number of photons."""
        t04, t03 = (pd.read_csv(os.path.join(self.qc, f)).iloc[:1] for f in ("04_control_assignment.csv", "03_acquisition_settings_per_channel.csv"))
        ids = [*self.REFERENCES, *treated]
        pd.concat([t04.assign(item_id=i, image_name="img_" + i, **(dict(treatment="none", reference_class="untreated tissue") if i[0] == "R"
                                                                   else dict(treatment="construct-A", reference_class=np.nan))) for i in ids]
                  ).to_csv(os.path.join(self.qc, "04_control_assignment.csv"), index=False)
        pd.concat([t03.assign(item_id=i) for i in ids]).to_csv(os.path.join(self.qc, "03_acquisition_settings_per_channel.csv"), index=False)
        first = os.path.join(self.d, "analysis", "img_F-01__flim_")
        for i in ids:
            for kind in ("fit_ch1.csv", "phasor.csv"):
                if i != "F-01":
                    shutil.copy(first + kind, first.replace("F-01", i) + kind)

    def fit_all_decays(self, decays):
        out = []
        for (i, k), (_, d, _) in decays.items():
            g, s = self.phasor.get(i) or lifetime.phasor_of_tau(self.tau[i])
            out.append(dict(self.row, item_id=i, flim_channel=k, p2_photons_hist=d.sum(), pA_photons=d.sum(), pA_tau_int=self.tau[i], pA_tau_amp=self.tau[i],
                            pA_g=float(g), pA_s=float(s), p2_params="[1.0, 1.0, 7.96, 0.06, 11.0, 1.0]", p2_nA=1, p2_nB=0))
        return out

    def flags(self, *step):
        """(the flag of each treated acquisition, the text)"""
        with mock.patch.object(lifetime, "fit_all_decays", self.fit_all_decays):
            rc, txt = run("flim-flags", *step, "--qc", self.qc, "--out-dir", self.out, "--config", self.cfg)
        self.assertEqual(rc, 0, txt)
        t = pd.read_csv(os.path.join(self.out, "flim_flags.csv"), comment="#").set_index("item_id")
        self.columns = t.loc[[i for i in t.index if i[0] == "F"]]
        return self.columns.flim_flag.to_dict(), txt

    def decay(self, item, photons):
        f = os.path.join(self.d, "analysis", f"img_{item}__flim_fit_ch1.csv")
        pd.read_csv(f).assign(counts=photons / 128).to_csv(f, index=False)

    def test_a_flag_is_pending_until_the_reference_is_of_the_present_fits(self):
        self.assertEqual(self.flags("all")[0], {"F-01": lifetime.FLAG_PENDING})           # no table yet, as before
        self.assertEqual(self.columns.fluorophore_consistency.iloc[0], lifetime.PENDING)
        self.assertEqual(self.flags("reference", "--table", self.table)[0], {"F-01": self.NEAR})
        for step in (["flags"], ["all"], ["all", "--refit"]):                             # nothing changed
            flags, txt = self.flags(*step)
            self.assertEqual((flags, "[flags] WARNING" in txt), ({"F-01": self.NEAR}, False), txt)
        self.tau["F-01"] = 3.0004                                                         # the same fit on another computer
        self.assertEqual(self.flags("all", "--refit")[0], {"F-01": self.NEAR})
        self.tau["F-01"] = 6.0                                                            # `analyse` has written another decay
        self.decay("F-01", 2e5)
        flags, txt = self.flags("all")
        self.assertEqual(flags, {"F-01": lifetime.FLAG_PENDING})
        self.assertIn("[flags] WARNING: 1 acquisition(s) have another lifetime, baseline or treatment", txt)
        self.assertEqual(self.columns.fluorophore_consistency.iloc[0], lifetime.PENDING_AGAIN)
        self.assertIn(lifetime.PENDING_AGAIN, self.columns.flag_reason.iloc[0])
        self.assertEqual(self.flags("reference", "--table", self.table)[0], {"F-01": self.FAR})
        self.assertEqual(self.flags("all")[0], {"F-01": self.FAR})
        self.images(["F-01", "F-02"])                                                     # a new image: only its flag is pending
        flags, txt = self.flags("all")
        self.assertEqual(flags, {"F-01": self.FAR, "F-02": lifetime.FLAG_PENDING})
        self.assertIn("(for example F-02)", txt)
        self.tau["R-0"] = 1.3                                                             # another baseline: every one
        self.decay("R-0", 3e5)
        self.assertEqual(set(self.flags("all")[0].values()), {lifetime.FLAG_PENDING})

    def test_a_treatment_without_a_published_lifetime_is_not_pending(self):
        self.cfg = qc_synth.write_config(self.d, flim=dict(reference_rules={"construct-A": dict(mode="none")}))
        self.flags("all")
        self.assertEqual(self.flags("reference", "--table", self.table)[0], {"F-01": lifetime.NO_REF})
        self.tau["F-01"] = 6.0
        self.assertEqual(self.flags("all", "--refit")[0], {"F-01": lifetime.NO_REF})

    def test_a_published_range_without_a_central_value_is_no_reference(self):
        """`reference` wrote no row for such an image, so that it would be pending for ever."""
        pd.read_csv(self.table).assign(tau_ns="not found").to_csv(self.table, index=False)
        self.flags("all")
        for step in (["reference", "--table", self.table], ["all"]):
            flags, txt = self.flags(*step)
            self.assertEqual((flags, "[flags] WARNING" in txt), ({"F-01": lifetime.NO_REF}, False), txt)

    def treatment(self, name):
        f = os.path.join(self.qc, "04_control_assignment.csv")
        t = pd.read_csv(f)
        t.assign(treatment=t.treatment.where(t.item_id != "F-01", name)).to_csv(f, index=False)

    def test_a_corrected_treatment_is_pending(self):
        self.cfg = qc_synth.write_config(self.d, flim=dict(reference_rules={
            "construct-A": dict(mode="direct", exact="FP-1", label="FP-1"), "construct-B": dict(mode="none")}))
        self.flags("all")
        self.assertEqual(self.flags("reference", "--table", self.table)[0], {"F-01": self.NEAR})
        for now, flag, step in (("construct-B", lifetime.NO_REF, "all"), ("construct-A", self.NEAR, "all"), ("construct-B", lifetime.NO_REF, "flags"),
                                ("construct-A", self.NEAR, "flags"), ("construct-B", lifetime.NO_REF, ""), ("construct-A", self.NEAR, "")):
            self.treatment(now)
            if step:                                                                      # "": `reference` directly after the correction
                flags, txt = self.flags(step)
                self.assertEqual(flags, {"F-01": lifetime.FLAG_PENDING}, (now, step))
                self.assertIn("another lifetime, baseline or treatment than the one that the step reference compared", txt)
            for step_ in (["reference", "--table", self.table], ["flags"]):
                flags, txt = self.flags(*step_)
                self.assertEqual((flags, "[flags] WARNING" in txt), ({"F-01": flag}, False), (now, step, txt))

    def test_a_corrected_rule_or_published_lifetime_is_pending(self):
        """KNOWN_ISSUES 182: the flag of the earlier rule or lifetime stayed, without a message."""
        t = pd.read_csv(self.table)
        pd.concat([t, t.assign(fluorophore="FP-2", tau_ns=0.2, tau_low_ns=0.1, tau_high_ns=0.3)]).to_csv(self.table, index=False)
        rule = lambda name: qc_synth.write_config(self.d, flim=dict(reference_rules={"construct-A": dict(mode="direct", exact=name, label="dye")}))
        self.cfg = rule("FP-1")
        self.flags("all")
        reference = ("reference", "--table", self.table)
        self.assertEqual(self.flags(*reference)[0], {"F-01": self.NEAR})
        self.assertEqual(self.flags("all")[0], {"F-01": self.NEAR})                       # nothing changed
        self.cfg = rule("FP-2")
        flags, txt = self.flags("all")
        self.assertEqual(flags, {"F-01": lifetime.FLAG_PENDING})
        self.assertIn("another rule or published lifetime", txt)
        self.assertEqual(self.flags(*reference)[0], {"F-01": self.FAR})
        t = pd.read_csv(self.table)
        t.assign(tau_ns=3.0, tau_low_ns=2.9, tau_high_ns=3.1).to_csv(self.table, index=False)
        self.assertEqual(self.flags("flags")[0], {"F-01": lifetime.FLAG_PENDING})
        self.assertEqual(self.flags(*reference)[0], {"F-01": self.NEAR})
        os.remove(self.table)                                                             # whether it has changed is not known, and said
        flags, txt = self.flags("all")
        self.assertEqual(flags, {"F-01": self.NEAR})
        self.assertIn("whether its values have changed is not known", txt)

    def test_a_corrected_range_of_a_substitute_is_pending(self):
        """The flag of a substitute rests on the range over all its rows, also on a row without a central value."""
        self.cfg = qc_synth.write_config(self.d, flim=dict(reference_rules={"construct-A": dict(mode="substitute", prefix="dye", label="25")}))
        table = lambda low: pd.DataFrame([dict(fluorophore="dye a", tau_ns=0.3, tau_low_ns=0.2, tau_high_ns=0.4, conditions="25", doi="10.0/0"),
                                          dict(fluorophore="dye b", tau_ns="", tau_low_ns=low, tau_high_ns=5.0, conditions="", doi="")]).to_csv(self.table, index=False)
        table(2.0)
        self.flags("all")
        flag = self.flags("reference", "--table", self.table)[0]
        flags, txt = self.flags("all")
        self.assertEqual((flags, "[flags] WARNING" in txt), (flag, False), txt)           # 25 is read back as 25.0: not another one
        table(0.1)
        self.assertEqual(self.flags("all")[0], {"F-01": lifetime.FLAG_PENDING})

    def copy_of(self, item, of):
        f = os.path.join(self.qc, "04_control_assignment.csv")
        t = pd.read_csv(f).astype({"unit_role": object})
        t["parent_item"] = t["parent_item"].astype(object) if "parent_item" in t else np.nan
        t["parent_item"] = t["parent_item"].astype(object)
        t.loc[t.item_id == item, ["parent_item", "unit_role"]] = [of, f"duplicate acquisition of {of}"]
        t.to_csv(f, index=False)

    def test_a_copy_of_a_reference_is_no_further_reference(self):
        """KNOWN_ISSUES 181: two copies among five references made n = 5, a narrower limit and another flag."""
        self.tau.update({"R-0": 1.00, "R-1": 1.03, "R-2": 1.06, "R-3": 1.00, "R-4": 1.03, "F-01": 1.13})
        self.flags("all")
        self.copy_of("R-3", "R-0"); self.copy_of("R-4", "R-1")
        self.assertIn("WARNING: the baselines in this folder still count 2 cop(ies) of a reference (for example R-3)", self.flags("flags")[1])
        t = pd.read_csv(os.path.join(self.out, "flim_flags.csv"), comment="#").set_index("item_id")
        self.assertIn("still counted in the autofluorescence baseline", t.flag_reason["R-3"])
        self.assertEqual(self.flags("all")[0], {"F-01": lifetime.FLAG_NOT_DISTINGUISHABLE})
        self.assertEqual(self.columns.baseline_n.iloc[0], 3)
        t = pd.read_csv(os.path.join(self.out, "flim_flags.csv"), comment="#").set_index("item_id")
        self.assertEqual(t.flim_flag["R-3"], lifetime.FLAG_REFERENCE)
        self.assertIn("not used in the autofluorescence baseline: a copy", t.flag_reason["R-3"])
        self.copy_of("R-2", "R-0")                                                        # two references are too few
        self.assertEqual(self.flags("all")[0], {"F-01": lifetime.FLAG_NOT_ASSESSABLE})
        self.assertIn("n < 3 usable", self.columns.flag_reason.iloc[0])

    def test_without_a_region_nothing_is_inside_it(self):
        """KNOWN_ISSUES 182: with references of nearly the same phasor the flag said "inside the 95 % prediction region (p = nan)"."""
        self.tau.update({f"R-{i}": 1.0 + 0.001 * i for i in range(5)})
        self.assertEqual(self.flags("all")[0], {"F-01": lifetime.FLAG_NOT_ASSESSABLE})
        self.assertIn(lifetime.NO_DISPERSION, self.columns.flag_reason.iloc[0])
        f = os.path.join(self.out, "flim_shift_vs_baseline.csv")                          # a table of 1.4.0, and the step flags alone
        t = pd.read_csv(f, comment="#")
        t.assign(status="compared", combo_shifted=False, combo_n_baselines=1).to_csv(f, index=False)
        for step in (["flags"], ["reference", "--table", self.table], ["flags"]):         # and reference, which wrote 'evaluated' rows from it
            flags, txt = self.flags(*step)
            self.assertEqual((flags, "[flags] WARNING" in txt), ({"F-01": lifetime.FLAG_NOT_ASSESSABLE}, False), txt)

    def test_a_shift_table_of_an_earlier_version_with_one_baseline_without_a_region(self):
        """Outside one baseline and without a region for the other one: not known, as when the step shift is run now."""
        base = dict(item_id="F-01", detector="D1", layer="pulse-resolved", excitation="920 nm", status="compared")
        for outside, status in ((True, lifetime.NO_DISPERSION), (False, "compared")):
            pd.DataFrame([dict(base, phasor_p=0.001 if outside else 0.5, phasor_outside_95=outside), dict(base, phasor_p=np.nan, phasor_outside_95=False)]
                         ).to_csv(os.path.join(self.d, "flim_shift_vs_baseline.csv"), index=False)
            self.assertEqual(lifetime.read_shift(self.d).status.tolist(), [status, lifetime.NO_DISPERSION])

    def test_the_text_does_not_name_a_test_that_was_not_made(self):
        f = os.path.join(self.qc, "03_acquisition_settings_per_channel.csv")
        t = pd.read_csv(f)
        t.loc[t.item_id == "F-01", "excitation"] = json.dumps([{"nm": 920.0, "pct": 40.0}])
        t.to_csv(f, index=False)
        self.flags("all")
        self.assertIn("agreement not tested: the references have one configuration", self.columns.baseline_match.iloc[0])
        self.assertNotIn("configurations agree", self.columns.baseline_match.iloc[0])

    def test_a_treatment_that_is_a_number_is_one_treatment(self):
        """Read from two tables it can be 1, 1.0 or 01; a column that holds only TRUE and False is read as truth values."""
        of = lambda v: pd.DataFrame([dict(item_id="F-01", reference_class="", expected_channels="0", treatment=v, reference_mode="none")])
        for was, now, other in ((1, "01", set()), (1.0, "1", set()), (float("nan"), None, set()), ("a", "a", set()), (1, "2", {"F-01"}),
                                (True, "TRUE", set()), (False, "true", {"F-01"}), (True, "1", {"F-01"}),
                                ("a", float("nan"), {"F-01"})):
            self.assertEqual(lifetime.compared_before(of(was), None, of(now)), other, (was, now))

    def test_the_baseline_of_another_objective_is_not_used(self):
        """KNOWN_ISSUES 125: the published lifetime was compared from the baseline of the objective that was read last."""
        self.tau.update({"F-01": 2.0, **{f"R-{i}": 2.0 + 0.01 * (i - 5) for i in range(5, 10)}})
        self.phasor["F-01"] = tuple(np.mean([lifetime.phasor_of_tau(1.02), lifetime.phasor_of_tau(3.0)], axis=0))     # half of each
        self.REFERENCES = {f"R-{i}": 1.0 for i in range(10)}
        self.images(["F-01"])
        f = os.path.join(self.qc, "03_acquisition_settings_per_channel.csv")
        t = pd.read_csv(f)
        t.assign(objective=["40x" if i in {f"R-{k}" for k in range(5, 10)} else "25x" for i in t.item_id]).to_csv(f, index=False)
        self.flags("all")
        self.assertEqual(self.flags("reference", "--table", self.table)[0], {"F-01": self.NEAR})
        c = pd.read_csv(os.path.join(self.out, "flim_fluorophore_consistency.csv"), comment="#")
        self.assertAlmostEqual(float(c.unmix_fraction.iloc[0]), 0.5, 2)
        self.assertAlmostEqual(float(c.baseline_tau_mean_ns.iloc[0]), 1.02)

    def test_sensitivity_says_when_the_reported_flags_are_of_other_fits(self):
        self.flags("all")
        warned = "the fits behind flim_flags.csv, the reported setting, were made from other decays"
        self.assertNotIn(warned, self.flags("sensitivity")[1])
        folder = os.path.join(self.out, "_sensitivity_tau_max_12p5ns")
        with mock.patch.object(lifetime, "fit_all_decays", self.fit_all_decays):
            rc, txt = run("flim-flags", "qcplot", "--qc", self.qc, "--out-dir", folder, "--config", self.cfg)
        self.assertEqual((rc, "WARNING" in txt), (0, False), txt)                         # its own upper bound of the lifetimes
        self.decay("F-01", 2e5)
        self.assertIn(warned, self.flags("sensitivity")[1])
        self.flags("all")
        self.assertNotIn(warned, self.flags("sensitivity")[1])

    def test_sensitivity_after_reference_compares_the_class_of_the_shift(self):
        """With the alternative settings `reference` is not run: every shifted image was marked as different, and so as provisional."""
        self.flags("all")
        self.flags("reference", "--table", self.table)
        self.flags("sensitivity")
        t = pd.read_csv(os.path.join(self.out, "flim_flags_sensitivity.csv"), comment="#").set_index("item_id")
        self.assertEqual((t.flag__reported["F-01"], t.flag__minor_5pct["F-01"]), (self.NEAR, lifetime.FLAG_PENDING))
        self.assertFalse(t.flag_differs_between_settings.any())
        f = os.path.join(self.out, "flim_flags.csv")                                      # the class is another one with the reported setting
        r = pd.read_csv(f, comment="#")
        r.assign(part_a_class=r.part_a_class.where(r.item_id != "F-01", lifetime.FLAG_NOT_DISTINGUISHABLE)).to_csv(f, index=False)
        self.flags("sensitivity")
        t = pd.read_csv(os.path.join(self.out, "flim_flags_sensitivity.csv"), comment="#").set_index("item_id")
        self.assertEqual(t.index[t.flag_differs_between_settings].tolist(), ["F-01"])


class TestReasonWithoutABaseline(unittest.TestCase):
    def test_large_groups_of_one_day_that_disagree_are_not_called_too_small(self):
        """Known issue 363: the reason said "n < 3 usable acquisitions" of two groups with four references each."""
        key, n = ("P", "HyD", "500-550", "920 nm", "20x"), lifetime.MIN_N_BASELINE

        def reason(size, agree):
            a, b = ("id a", pd.DataFrame(dict(tau=[1.0] * size))), ("id b", pd.DataFrame(dict(tau=[1.6] * size)))
            entry = dict(sub={("d1", "a"): a, ("d1", "b"): b}, subr={("d1", "a"): a, ("d1", "b"): b}, date={"d1": ("all", pd.concat([a[1], b[1]]))},
                         pooled=None, pooled_allowed=False, date_cfg_agree={"d1": agree}, one_cfg=set())
            return lifetime.choose_baselines({key: entry}, *key, "d1", "c")
        found, why = reason(n + 1, False)
        self.assertEqual(found, [])
        self.assertIn("disagree with each other, or could not be tested", why)
        self.assertTrue(why.startswith("no matched baseline"))
        self.assertIn(f"n < {n} usable", reason(n - 1, False)[1])
        self.assertEqual(len(reason(n + 1, True)[0]), 1)


class TestL3L4L5ShiftAndReference(unittest.TestCase):
    """One treated acquisition, no reference acquisition, no __flim_fits.csv; expected channels 0 (recorded by
    HyD NDD 1) and 3 (recorded by no FLIM detector)."""

    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp(prefix="lmproc_flim_l3_")
        cls.cfg = qc_synth.write_config(cls.d)
        px = pd.DataFrame([dict(item_id="F-01", flim_channel=1, px_n_pixels_recomputed=100)])
        cls.qc, cls.out = flim_archive(cls.d, EXCITATION_920, px_cache=px, lif_summary=False)
        f = os.path.join(cls.qc, "04_control_assignment.csv")
        t = pd.read_csv(f)
        t["expected_channels"] = "0;3"
        t.to_csv(f, index=False)
        cls.rc, cls.txt = {}, {}
        for step in (["evidence"], ["baseline"], ["shift"], ["reference", "--synthetic"]):
            cls.rc[step[0]], cls.txt[step[0]] = run("flim-flags", step[0], "--qc", cls.qc, "--out-dir", cls.out,
                                                    "--config", cls.cfg, *step[1:])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def table(self, name):
        return pd.read_csv(os.path.join(self.out, name), comment="#")

    def test_every_step_ends_with_exit_code_0(self):
        for step in ("evidence", "baseline", "shift", "reference"):
            self.assertEqual(self.rc[step], 0, f"{step}: {self.txt[step]}")

    def test_L5_lifetime_columns_absent_from_every_row_are_written_as_na(self):
        ev = self.table("flim_evidence_per_channel.csv")
        for c in lifetime.W_METRICS:
            self.assertIn(c, ev.columns)
            self.assertTrue(ev[c].isna().all(), c)
        self.assertIn("columns written as NA", self.txt["evidence"])
        self.assertTrue((ev.own_fit_quality == "no fit").all())             # each row says why

    def test_L3_shift_names_the_expected_channel_without_a_flim_detector(self):
        sh = self.table("flim_shift_vs_baseline.csv")
        r = sh[sh.intensity_channel_index == 3]
        self.assertEqual(len(r), 1)
        self.assertEqual(r.iloc[0].detector, "no FLIM detector")
        self.assertEqual(r.iloc[0].status, lifetime.NOT_A_FLIM_CHANNEL.format(ch=3))

    def test_L5_shift_without_any_baseline_says_why_in_every_row(self):
        sh = self.table("flim_shift_vs_baseline.csv")
        for c in ("baseline_id", "phasor_outside_95", "phasor_p", "combo_shifted"):
            self.assertIn(c, sh.columns)
        self.assertFalse((sh.status == "compared").any())
        self.assertTrue(sh.status.notna().all())
        r0 = sh[(sh.intensity_channel_index == 0) & (sh.layer == "pulse-resolved")]
        self.assertTrue(r0.status.str.startswith("no matched baseline").all(), r0.status.tolist())
        self.assertIn("no value was compared with a baseline", self.txt["shift"])

    def test_L4_leave_one_out_table_has_columns_and_no_rows(self):
        loo = self.table("flim_baseline_leave_one_out.csv")
        self.assertEqual(len(loo), 0)
        for c in ("item_id", "layer", "phasor_outside_95"):
            self.assertIn(c, loo.columns)
        self.assertIn("leave-one-out: no reference subgroup has more than", self.txt["shift"])

    def test_L3_reference_names_the_expected_channel_without_a_flim_detector(self):
        co = self.table("flim_fluorophore_consistency_SYNTHETIC_TEST.csv")
        r = co[co.intensity_channel_index == 3]
        self.assertEqual(len(r), 1)
        self.assertTrue(r.iloc[0].reference_status.startswith("not evaluated: expected channel 3 was not recorded"))
        self.assertEqual(r.iloc[0].row_class, lifetime.NOT_A_FLIM_CHANNEL.format(ch=3))
        r0 = co[co.intensity_channel_index == 0]                            # the recorded channel: as in 1.1.0
        self.assertEqual(len(r0), 1)
        self.assertTrue(r0.iloc[0].reference_status.startswith("not assessable: no published reference lifetime"))


if __name__ == "__main__":
    unittest.main()
