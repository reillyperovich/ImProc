# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Synthetic ground-truth tests for lmproc.flim (no microscopy data needed).

Run from the repository root in conda env `lmproc` (stdlib unittest, as the
other lmproc tests):
    python -m unittest discover -s tests/lmproc -p test_flim.py -v
    python -m unittest discover -s tests/lmproc -v      (all lmproc tests)
Decays are simulated by Monte Carlo photon arrival times (independent of the
fitted model): pulse at t0 + Gaussian jitter (sigma) + exponential delay,
folded modulo the 12.5 ns period (so incomplete decays from earlier pulses pile
up exactly as on the instrument), histogrammed into 128 bins of 96.97 ps
(the Stellaris TCSPC grid; photons in the last 0.09 ns of the period are lost,
as in the LAS X histograms), plus Poisson background.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import csv
import json
import math
import os
import xml.etree.ElementTree as ET

import pathlib
import subprocess
import tempfile
import time
import unittest
import warnings
from unittest import mock

import sys

import numpy as np

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)
from lmproc import flim as F  # noqa: E402

STEP = 9.696969697e-11
T = 12.5e-9
NB = 128
TC = (np.arange(NB) + 0.5) * STEP
FREQ = 80e6


def simulate(taus, fracs, n=1_000_000, t0=1.6e-9, sigma=0.08e-9, bg=5.0, seed=1, tau_irf=None):
    """fracs = photon (intensity) fractions of the components. tau_irf: add a
    one-sided exponential IRF tail (EMG IRF) of this time constant (s)."""
    rng = np.random.default_rng(seed)
    comp = rng.choice(len(taus), size=n, p=fracs)
    t = t0 + rng.normal(0, sigma, n) + rng.exponential(np.asarray(taus)[comp])
    if tau_irf:
        t = t + rng.exponential(tau_irf, n)
    h, _ = np.histogram(np.mod(t, T), bins=NB, range=(0, NB * STEP))
    return (h + rng.poisson(bg, NB)).astype(float)


def fc(**kw):
    f = F.settings({})["fit"]
    f.update(kw)
    return f


def _defaults_match_yaml():
    import yaml
    y = yaml.safe_load(open(os.path.join(REPO, "config", "lmproc", "blocks", "flim.yaml"), encoding="utf-8"))["flim"]
    d = F.DEFAULTS

    def same(a, b, path=""):
        assert set(a) == set(b), f"keys differ at {path}: {set(a) ^ set(b)}"
        for k in a:
            if isinstance(a[k], dict):
                same(a[k], b[k], path + "." + k)
            else:
                assert a[k] == b[k] or (isinstance(a[k], float) and abs(a[k] - b[k]) < 1e-15), f"{path}.{k}: {a[k]} != {b[k]}"
    same(d, y)


def _periodic_decay_matches_brute_force():
    """Closed-form periodic EMG == numerical convolution of the pulse train."""
    t0, tau, sg, per = 1.6, 2.0, 0.08, 12.5
    t = np.linspace(0, per, 400, endpoint=False)
    s = np.linspace(-200, per, 852001)          # excitation time axis: 200 ns history + 1 period
    ds = s[1] - s[0]
    ref = []
    for ti in t[::40]:
        u = ti - s                              # time since excitation at s
        g = sum(np.exp(-0.5 * ((s - (t0 - n * per)) / sg) ** 2) for n in range(-1, 17)) / (sg * math.sqrt(2 * math.pi))
        ref.append(np.sum(g * np.exp(-u / tau) * (u >= 0)) * ds)
    got = F.periodic_decay(t[::40], t0, tau, sg, per)
    assert np.allclose(got, ref, rtol=2e-3, atol=1e-6)


def _periodic_decay_of_a_broad_irf():
    """An IRF as broad as 2 ns (sigma_bounds_ns can be raised to it): the closed form against the plain sum over 400 earlier pulses. Its tail reaches over
    the end of the period, so pulses on both sides count."""
    t = (np.arange(256) + .5) * 12.5 / 256
    for tau in (.3, 1., 4., 20.):
        ref = sum(F._emg(t - 5 + n * 12.5, tau, 2.) for n in range(-6, 400))
        np.testing.assert_allclose(F.periodic_decay(t, 5, tau, 2., 12.5), ref, rtol=0, atol=1e-9 * ref.max())


def _mono_fit_recovers_tau_within_2pct():
    y = simulate([2.5e-9], [1.0], seed=11)
    r = F.fit_all_models(y, TC, STEP, T, fc(models=[1, 2]))
    s = r["fits"][r["selected"]]
    assert s["n_exp"] == 1, r["reason"]
    assert abs(s["tau1_ns"] - 2.5) / 2.5 < 0.02
    assert abs(s["t0_ns"] - 1.6) < 0.02 and abs(s["sigma_ns"] - 0.08) < 0.02
    assert s["tau1_ns_se"] > 0 and abs(s["tau1_ns"] - 2.5) < 5 * s["tau1_ns_se"]
    assert 0.7 < s["chi2_red"] < 1.6


def _bi_fit_recovers_taus_within_5pct():
    # equal amplitudes (alpha 0.5/0.5) -> photon fractions 0.2 / 0.8
    y = simulate([0.8e-9, 3.2e-9], [0.2, 0.8], seed=2)
    r = F.fit_all_models(y, TC, STEP, T, fc(models=[1, 2]))
    s = r["fits"][r["selected"]]
    assert s["n_exp"] == 2, r["reason"]
    assert abs(s["tau1_ns"] - 0.8) / 0.8 < 0.05
    assert abs(s["tau2_ns"] - 3.2) / 3.2 < 0.05
    assert abs(s["alpha1"] - 0.5) < 0.05
    # tau_amp = 2.0 ns, tau_int = (0.5*0.64+0.5*10.24)/(0.5*0.8+0.5*3.2) = 2.72 ns
    assert abs(s["tau_amp_ns"] - 2.0) / 2.0 < 0.05
    assert abs(s["tau_int_ns"] - 2.72) / 2.72 < 0.05


def _periodic_correction_tau_5ns():
    y = simulate([5e-9], [1.0], seed=7)
    r = F.fit_all_models(y, TC, STEP, T, fc(models=[1]))
    s = r["fits"][r["selected"]]
    assert abs(s["tau1_ns"] - 5.0) / 5.0 < 0.02
    # without the periodic (pile-up) term (period -> 1 us) the estimate is biased
    r2 = F.fit_decay(y, TC, STEP, 1e-6, 1, fc())
    assert abs(r2["tau1_ns"] - 5.0) / 5.0 > 0.05
    assert r2["chi2_red"] > 3 * s["chi2_red"]


def _phasor_mono_on_semicircle_after_irf_calibration():
    y = simulate([2.5e-9], [1.0], seed=5, bg=0.0)
    r = F.fit_all_models(y, TC, STEP, T, fc(models=[1]))
    s = r["fits"][r["selected"]]
    irfp = F.irf_phasor(s, FREQ)
    _, g, sv = F.phasor_of_histogram(y, TC, FREQ, s["b_per_bin"])
    gc, sc = F.calibrate(g, sv, irfp)
    assert abs(gc ** 2 + sc ** 2 - gc) < 0.01          # universal semicircle
    tp, tm = F.apparent_lifetimes(gc, sc, FREQ)
    assert abs(tp - 2.5) / 2.5 < 0.03 and abs(tm - 2.5) / 2.5 < 0.03
    # numeric (binned) and analytic IRF phasors agree for a narrow IRF
    assert abs(irfp["phase_rad"] - irfp["analytic_phase_rad"]) < 0.02


def _satellite_detected_and_fitted():
    rng = np.random.default_rng(3)
    n = 800_000
    t = 1.6e-9 + rng.normal(0, 0.08e-9, n) + rng.exponential(1.5e-9, n)
    t2 = 9.4e-9 + rng.normal(0, 0.08e-9, n // 30) + rng.exponential(1.5e-9, n // 30)
    h, _ = np.histogram(np.mod(np.concatenate([t, t2]), T), bins=NB, range=(0, NB * STEP))
    y = (h + rng.poisson(3, NB)).astype(float)
    sat = F.detect_satellite(y, TC * 1e9, fc())
    assert sat is not None and abs(sat["t_ns"] - 9.45) < 0.4
    r = F.fit_all_models(y, TC, STEP, T, fc(models=[1]))
    s = r["fits"][r["selected"]]
    assert s["satellite"] and abs(s["tau1_ns"] - 1.5) / 1.5 < 0.02
    assert abs(s["r_satellite"] - 1 / 30) < 0.01


def _quality_flag_low_photons():
    y = simulate([2.5e-9], [1.0], n=3000, bg=0.2, seed=9)
    r = F.fit_all_models(y, TC, STEP, T, fc(models=[1]))
    assert r["fits"][0]["quality"].startswith("poor") and "photons" in r["fits"][0]["quality"]


def _streaming_zcyxh_memmap(tmp_path):
    """accumulate_raw streams a ZCYXH memmap in bands and reproduces the
    direct sums and the per-pixel phasor of the z-summed decays."""
    Z, C, Y, X = 3, 2, 12, 10
    rng = np.random.default_rng(0)
    mm = np.lib.format.open_memmap(tmp_path / "h.npy", mode="w+", dtype=np.uint16, shape=(Z, C, Y, X, NB))
    shape = np.exp(-np.maximum(TC - 1.6e-9, 0) / 2.0e-9) * (TC > 1.5e-9) + 0.01
    for z in range(Z):
        for c in range(C):
            lam = rng.uniform(0, 3, (Y, X, 1)) * shape[None, None, :]
            mm[z, c] = rng.poisson(lam).astype(np.uint16)
    mm.flush()
    del mm                                          # close the writer memmap now (Windows file lock)
    arr = np.load(tmp_path / "h.npy", mmap_mode="r")
    try:
        src = F.ArrayHistogramSource(arr, "ZCYXH", STEP, T, FREQ)
        cfg = F.settings({"flim": {"max_ram_gb": 1e-6, "fit": {"mask_min_photons_per_pixel": 5}}})
        acc = F.accumulate_raw(src, cfg)
        full = np.array(arr, dtype=np.float64)      # in-RAM copy, no view on the file
    finally:
        # Release every reference to the read memmap before TemporaryDirectory
        # removes h.npy: on Windows an open mapping makes the cleanup fail with
        # PermissionError [WinError 32].
        src = None
        mmap_obj = getattr(arr, "_mmap", None)
        del arr
        import gc
        gc.collect()
        if mmap_obj is not None and not mmap_obj.closed:
            try:
                mmap_obj.close()
            except BufferError:                     # a view still exists; gc above normally prevents this
                pass
    assert acc["n_bands"] == Z * C * Y              # 1-row bands under the tiny RAM budget
    assert np.allclose(acc["decay_all"], full.sum(axis=(0, 2, 3)))
    inten = full.sum(axis=-1)
    m = inten >= 5
    exp_mask = np.stack([full[:, c][m[:, c]].sum(axis=0) for c in range(C)])
    assert np.allclose(acc["decay_masked"], exp_mask)
    zsum = full.sum(axis=0)                         # C,Y,X,H
    _, g, s = F.phasor_of_histogram(zsum[1, 4, 7], TC, FREQ)
    I = acc["I"][1, 4, 7]
    assert np.isclose(acc["IG"][1, 4, 7] / I, g) and np.isclose(acc["IS"][1, 4, 7] / I, s)


# ---- child-to-parent mapping on a synthetic LAS X XML structure ----------
_XML = """
<LMSDataContainerHeader><Element Name="proj"><Children>
 <Element Name="S_IMG_1"><Data><Image/></Data><Children>
  <Element Name="FLIM"><Data><SingleMoleculeDetection/></Data><Children>
   <Element Name="FlimDecayTime 1 ch1"><Data><Image/></Data></Element>
   <Element Name="Phasor Real"><Data><Image/></Data></Element>
  </Children></Element></Children></Element>
 <Element Name="S_Img_1"><Data><Image/></Data><Children>
  <Element Name="FLIM"><Data><SingleMoleculeDetection/></Data><Children>
   <Element Name="FlimDecayTime 2 ch3"><Data><Image/></Data></Element>
  </Children></Element></Children></Element>
</Children></Element></LMSDataContainerHeader>"""


class _Im:
    def __init__(self, el, path):
        self.xml_element, self.path, self.name = el, path, el.get("Name")


class _Lif:
    def __init__(self, xml):
        self.xml_element = ET.fromstring(xml)
        self.images = []

        def walk(el, prefix):
            for ch in el.findall("./Children/Element"):
                p = (prefix + "/" if prefix else "") + ch.get("Name")
                self.images.append(_Im(ch, p))
                walk(ch, p)
        walk(self.xml_element.find("Element"), "")


def _child_to_parent_mapping_is_case_exact():
    lif = _Lif(_XML)
    by_el, anc = F._image_tree(lif)
    im = {i.path: i for i in lif.images}
    assert anc(im["S_IMG_1/FLIM/FlimDecayTime 1 ch1"].xml_element) is im["S_IMG_1/FLIM"]
    assert anc(im["S_Img_1/FLIM/FlimDecayTime 2 ch3"].xml_element) is im["S_Img_1/FLIM"]
    assert anc(im["S_IMG_1/FLIM"].xml_element) is im["S_IMG_1"]
    assert anc(im["S_IMG_1"].xml_element) is None
    kids = [i.path for i in lif.images if anc(i.xml_element) is im["S_IMG_1/FLIM"]]
    assert sorted(kids) == ["S_IMG_1/FLIM/FlimDecayTime 1 ch1", "S_IMG_1/FLIM/Phasor Real"]


def _parse_child_name():
    assert F.parse_child_name("FlimDecayTime 2 ch3") == {"kind": "FlimDecayTime", "component": 2, "channel": 2}
    assert F.parse_child_name("ChiSquare 1 ch1")["kind"] == "ChiSquare"
    assert F.parse_child_name("Pattern Matching Scatter Plot Channel 2")["channel"] == 1
    assert F.parse_child_name("Fast Flim") == {"kind": "Fast Flim", "component": None, "channel": None}


def _lasx_fit_table_amplitude_weighting():
    fd = ET.fromstring("""<FlimData><LifetimeDecays><LifetimeDecays><Channel>0</Channel>
      <StackPlaneIndex>-1</StackPlaneIndex><RegionIndex>-1</RegionIndex>
      <FitFlim><FitModel><BasicModel>ExponentialReconvolution</BasicModel><NumberExponentialComponents>2</NumberExponentialComponents>
      <Parameters><Identifier>FlimDecayTime</Identifier><Type>Free</Type><Value>1e-9</Value></Parameters>
      <Parameters><Identifier>FlimDecayTime</Identifier><ComponentIndex>1</ComponentIndex><Type>Free</Type><Value>3e-9</Value></Parameters>
      <Parameters><Identifier>FlimAmplitude</Identifier><Type>Free</Type><Value>100</Value></Parameters>
      <Parameters><Identifier>FlimAmplitude</Identifier><ComponentIndex>1</ComponentIndex><Type>Free</Type><Value>300</Value></Parameters>
      <Parameters><Identifier>FlimMeanDecayTime</Identifier><Type>Derived</Type><Value>2.5e-9</Value></Parameters>
      </FitModel></FitFlim></LifetimeDecays></LifetimeDecays></FlimData>""")
    rows = F.lasx_fit_table(fd)
    d = {r["parameter"]: r["value"] for r in rows}
    assert math.isclose(d["tau_amp (sum a_i tau_i / sum a_i)"], 2.5e-9)
    assert math.isclose(d["tau_int (sum a_i tau_i^2 / sum a_i tau_i)"], (100 * 1 + 300 * 9) / (100 + 900) * 1e-9)
    assert abs(d["rel. diff FlimMeanDecayTime vs tau_amp"]) < 1e-12


def _the_start_values_of_a_fit_that_was_never_made_give_no_lifetime():
    text = """<FlimData><LifetimeDecays><LifetimeDecays><Channel>0</Channel><FitFlim><FitModel><ChiSquare>{0}</ChiSquare>
      <Parameters><Identifier>FlimDecayTime</Identifier><Valid>{1}</Valid><Value>4e-9</Value></Parameters>
      <Parameters><Identifier>FlimAmplitude</Identifier><Valid>{1}</Valid><Value>100</Value></Parameters>
      </FitModel></FitFlim></LifetimeDecays></LifetimeDecays></FlimData>"""
    for chi2, valid, derived in ((0, "false", 0), (1.1, "false", 2), (0, "true", 2)):
        rows = F.lasx_fit_table(ET.fromstring(text.format(chi2, valid)))
        assert [r["type"] for r in rows].count("Derived") == derived, (chi2, valid)
        assert len(rows) == 2 + derived


def _lasx_phasor_frame_check_raw():
    y = simulate([2.0e-9], [1.0], seed=4)
    _, g, s = F.phasor_of_histogram(y, TC, FREQ)
    pint = np.array([[y.sum() * 0.25, y.sum() * 0.75]])
    chk = F.lasx_phasor_frame_check(pint, np.full((1, 2), g), np.full((1, 2), s),
                                    {"counts": y, "t_center_s": TC}, FREQ, 0.01)
    assert chk["frame"] == "raw" and chk["distance"] < 1e-12
    chk2 = F.lasx_phasor_frame_check(pint, np.full((1, 2), g + 0.05), np.full((1, 2), s),
                                     {"counts": y, "t_center_s": TC}, FREQ, 0.01)
    assert chk2["frame"] == "undetermined"


def _emg_response_matches_numeric_convolution():
    """EMG-IRF response == Gaussian-IRF response convolved numerically with
    the unit-area exponential tail exp(-s/a)/a."""
    t0, tau, sg, a, per = 1.6, 2.0, 0.06, 0.25, 12.5
    t = np.linspace(0.5, 12.0, 60)
    s = np.linspace(0, 25 * a, 20001)
    k = np.exp(-s / a) / a
    ref = [np.trapezoid(F.periodic_decay(ti - s, t0, tau, sg, per) * k, s) for ti in t]
    got = F.periodic_decay_emg_irf(t, t0, tau, sg, a, per)
    assert np.allclose(got, ref, rtol=1e-4, atol=1e-7)


def _emg_irf_data_fitted_better_by_emg_mono():
    y = simulate([2.5e-9], [1.0], sigma=0.06e-9, tau_irf=0.25e-9, seed=3)
    r = F.fit_all_models(y, TC, STEP, T, fc(models=[1, 2]))
    g = [f for f in r["fits"] if f["irf_model"] == "gaussian" and f["n_exp"] == 1][0]
    e = [f for f in r["fits"] if f["irf_model"] == "emg" and f["n_exp"] == 1][0]
    assert e["aic"] < g["aic"] - 100
    assert 0.7 < e["chi2_red"] < 1.4 and g["chi2_red"] > 3
    s = r["fits"][r["selected"]]
    assert s["irf_model"] == "emg" and s["n_exp"] == 1, r["reason"]
    assert abs(s["tau1_ns"] - 2.5) / 2.5 < 0.02
    assert abs(s["tauirf_ns"] - 0.25) / 0.25 < 0.1


def _emg_irf_data_bi_within_5pct():
    # 3e6 photons: with an EMG IRF the fast component correlates with tau_irf
    # (SE(tau1) ~ 0.02 ns = 2.7 % at 1e6 photons), so 1e6 is too few for a
    # deterministic 5 % test; at 3e6, |tau1 - 0.8| < 0.01 ns for seeds 6-8.
    y = simulate([0.8e-9, 3.2e-9], [0.2, 0.8], n=3_000_000, sigma=0.06e-9, tau_irf=0.15e-9, seed=6)
    r = F.fit_all_models(y, TC, STEP, T, fc(models=[1, 2]))
    s = r["fits"][r["selected"]]
    assert s["irf_model"] == "emg" and s["n_exp"] == 2, r["reason"]
    assert abs(s["tau1_ns"] - 0.8) / 0.8 < 0.05 and abs(s["tau2_ns"] - 3.2) / 3.2 < 0.05
    g2 = [f for f in r["fits"] if f["irf_model"] == "gaussian" and f["n_exp"] == 2][0]
    assert s["aic"] < g2["aic"]


def _tail_fit_recovers_3ns_within_3pct():
    y = simulate([0.8e-9, 3.0e-9], [0.3, 0.7], sigma=0.06e-9, tau_irf=0.1e-9, seed=8)
    r = F.fit_all_models(y, TC, STEP, T, fc(models=[2]))
    s = r["fits"][r["selected"]]
    tr = F.fit_tail_all(y, TC, STEP, T, fc(), s)
    ts = tr["fits"][tr["selected"]]
    long_tau = ts[f"tau{ts['n_exp']}_ns"]
    assert abs(long_tau - 3.0) / 3.0 < 0.03, (long_tau, tr["reason"])
    assert 0.7 < ts["chi2_red"] < 1.5
    assert "tail window" in tr["window"]


def _systematics_se_inflation():
    y = simulate([0.8e-9, 3.2e-9], [0.2, 0.8], sigma=0.06e-9, tau_irf=0.25e-9, seed=4)
    r = F.fit_decay(y, TC, STEP, T, 2, fc(), irf_model="gaussian")   # wrong IRF model -> chi2_red > 1
    assert r["chi2_red"] > 1.5
    f = math.sqrt(r["chi2_red"])
    assert math.isclose(r["tau1_ns_se_sys"], r["tau1_ns_se"] * f, rel_tol=1e-9)
    assert math.isclose(r["tau_amp_ns_se_sys"], r["tau_amp_ns_se"] * f, rel_tol=1e-9)


def _sub_bin_rule():
    """tau below 0.5 x bin width -> 'unresolved (sub-bin)', headline tau_int,
    tau_amp marked unstable; a resolved fit keeps the default headline."""
    base = {"n_exp": 2, "converged": True, "at_bound": "", "alpha1": 0.6, "alpha1_se": 0.01,
            "alpha2": 0.4, "alpha2_se": 0.01, "tau2_ns": 2.0, "bin_width_ns": STEP * 1e9,
            "n_photons": 1e6, "chi2_red": 1.0, "tau_amp_ns": 0.8, "tau_amp_ns_se": 0.01, "tau_amp_ns_se_sys": 0.01,
            "tau_int_ns": 1.9, "tau_int_ns_se": 0.02, "tau_int_ns_se_sys": 0.02}
    r = F._validate(dict(base, tau1_ns=0.03), fc())
    assert r["resolution_flag"].startswith("unresolved (sub-bin)") and "0.0485" in r["resolution_flag"]
    assert r["headline_lifetime"] == "tau_int" and r["headline_lifetime_ns"] == 1.9
    assert r["tau_amp_status"].startswith("unstable") and r["valid"]
    r2 = F._validate(dict(base, tau1_ns=0.05), fc())          # 0.05 > 0.0485: resolved
    assert r2["resolution_flag"] == "ok" and r2["headline_lifetime"] == "tau_amp" and r2["tau_amp_status"] == "ok"
    # end-to-end: a real fit carries the bin width and the flag
    y = simulate([2.5e-9], [1.0], seed=11)
    s = F.fit_all_models(y, TC, STEP, T, fc(models=[1]))["fits"][0]
    assert math.isclose(s["bin_width_ns"], STEP * 1e9) and s["resolution_flag"] == "ok"


class TestFlim(unittest.TestCase):
    def test_defaults_match_yaml(self):
        _defaults_match_yaml()

    def test_periodic_decay_matches_brute_force(self):
        _periodic_decay_matches_brute_force()

    def test_periodic_decay_of_a_broad_irf(self):
        _periodic_decay_of_a_broad_irf()

    def test_mono_fit_recovers_tau_within_2pct(self):
        _mono_fit_recovers_tau_within_2pct()

    def test_bi_fit_recovers_taus_within_5pct(self):
        _bi_fit_recovers_taus_within_5pct()

    def test_periodic_correction_tau_5ns(self):
        _periodic_correction_tau_5ns()

    def test_phasor_mono_on_semicircle_after_irf_calibration(self):
        _phasor_mono_on_semicircle_after_irf_calibration()

    def test_satellite_detected_and_fitted(self):
        _satellite_detected_and_fitted()

    def test_a_lifetime_at_the_end_of_its_range_is_poor(self):
        """Known issue 276: the flag was `ok`, and only the column `valid` said that the decay does not fix this lifetime."""
        from lmproc import flim
        r = {"n_photons": 1e6, "chi2_red": 1.0, "converged": True, "headline_lifetime_ns": 2.0, "headline_lifetime_ns_se_sys": 0.1}
        for ends, flag in (("", "ok"), ("tauirf_ns;sigma_ns", "ok"), ("tau2_ns", "poor: tau2_ns at the end of the allowed range"),
                           ("tau1_ns;tau3_ns;tauirf_ns", "poor: tau1_ns, tau3_ns at the end of the allowed range")):
            self.assertEqual(flim.quality_flag(dict(r, at_bound=ends), flim.settings({})["fit"]), flag)

    def test_quality_flag_low_photons(self):
        _quality_flag_low_photons()

    def test_child_to_parent_mapping_is_case_exact(self):
        _child_to_parent_mapping_is_case_exact()

    def test_parse_child_name(self):
        _parse_child_name()

    def test_the_start_values_of_a_fit_that_was_never_made_give_no_lifetime(self):
        """Known issue 564: 4 ns stood in the table as computed from LAS X parameters."""
        _the_start_values_of_a_fit_that_was_never_made_give_no_lifetime()

    def test_lasx_fit_table_amplitude_weighting(self):
        _lasx_fit_table_amplitude_weighting()

    def test_lasx_phasor_frame_check_raw(self):
        _lasx_phasor_frame_check_raw()

    def test_emg_response_matches_numeric_convolution(self):
        _emg_response_matches_numeric_convolution()

    def test_emg_irf_data_fitted_better_by_emg_mono(self):
        _emg_irf_data_fitted_better_by_emg_mono()

    def test_emg_irf_data_bi_within_5pct(self):
        _emg_irf_data_bi_within_5pct()

    def test_tail_fit_recovers_3ns_within_3pct(self):
        _tail_fit_recovers_3ns_within_3pct()

    def test_systematics_se_inflation(self):
        _systematics_se_inflation()

    def test_sub_bin_rule(self):
        _sub_bin_rule()

    def test_streaming_zcyxh_memmap(self):
        with tempfile.TemporaryDirectory() as d:    # strict cleanup: fails if a memmap is left open
            _streaming_zcyxh_memmap(pathlib.Path(d))

    def test_own_fit_skip_reason(self):
        """Acquisitions without a stored decay histogram get an explicit reason."""
        empty = ET.fromstring("<FlimData><LifetimeDecays><NumberChannels>3</NumberChannels></LifetimeDecays></FlimData>")
        r = F.own_fit_skip_reason(empty, 1, "LMSRAW")
        self.assertIn("FlimData/LifetimeDecays has no entries", r)
        # one entry per channel, RawDataFrequency empty
        blank = ET.fromstring("<FlimData><LifetimeDecays>" + "".join(
            f"<LifetimeDecays><Channel>{c}</Channel><StackPlaneIndex>-1</StackPlaneIndex>"
            "<RawDataFrequency></RawDataFrequency></LifetimeDecays>" for c in range(3)) + "</LifetimeDecays></FlimData>")
        self.assertIn("entry of channel 2 has an empty RawDataFrequency", F.own_fit_skip_reason(blank, 1, "LMSRAW"))
        self.assertIn("'LMSRAW'", r)
        self.assertIn("no own decay fit / phasor", r)
        self.assertIn("no FlimData element", F.own_fit_skip_reason(None, 0, "LMSRAW"))
        other = ET.fromstring("<FlimData><LifetimeDecays><LifetimeDecays><Channel>0</Channel>"
                              "</LifetimeDecays></LifetimeDecays></FlimData>")
        self.assertIn("for channel 3", F.own_fit_skip_reason(other, 2, "LMSRAW"))
        self.assertIn("PTU", F.own_fit_skip_reason(None, 0, "LMSRAW", "fit.source = 'ptu' but no PTU export found"))


class TestWorkers(unittest.TestCase):
    def test_the_fits_run_in_new_interpreters_with_the_same_result(self):
        """A worker that is forked while a JVM runs in this process can wait for ever (known issue 71)."""
        from concurrent import futures
        from unittest import mock
        made = []

        class Pool(futures.ProcessPoolExecutor):
            def __init__(self, *a, mp_context=None, initializer=None, **k):
                made.append((mp_context and mp_context.get_start_method(), initializer))
                super().__init__(*a, mp_context=mp_context, initializer=initializer, **k)

        def values(n):
            r = F.fit_all_models(y, TC, STEP, T, fc(models=[1], satellite="off", n_workers=n))
            return r["selected"], r["reason"], [{k: repr(v) for k, v in f.items() if k != "_model"} for f in r["fits"]]
        y = simulate([2.5e-9], [1.0], seed=11)
        with mock.patch.object(futures, "ProcessPoolExecutor", Pool), mock.patch.object(F.os, "cpu_count", return_value=2), \
                warnings.catch_warnings():
            warnings.filterwarnings("error", message="parallel fitting failed")
            parallel = values(2)
            self.assertEqual(made, [("spawn", F._end_with_the_run)])
            self.assertEqual(values(1), parallel)
        self.assertEqual((len(made), len(parallel[2])), (1, 2))     # the two models of the IRF

    def test_a_worker_ends_with_the_run(self):
        """Ctrl+C ends a program in which a JVM runs without closing the pool; here os._exit stands for it."""
        script = f"""import multiprocessing, os, sys, time
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, {REPO!r})
from lmproc.flim import _end_with_the_run

def beat(path):
    for _ in range(1200):
        with open(path, "a") as fh:
            fh.write(".")
        time.sleep(0.05)
    os._exit(0)

if __name__ == "__main__":
    ex = ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn"), initializer=_end_with_the_run)
    ex.submit(beat, sys.argv[1])
    while not os.path.exists(sys.argv[1]):
        time.sleep(0.05)
    os._exit(3)
"""
        with tempfile.TemporaryDirectory() as d:
            name, beats = os.path.join(d, "run.py"), os.path.join(d, "beats")
            with open(name, "w", encoding="utf-8") as fh:
                fh.write(script)
            self.assertEqual(subprocess.run([sys.executable, name, beats], timeout=120).returncode, 3)
            for _ in range(20):                                    # the worker would write for a minute
                size = os.path.getsize(beats)
                time.sleep(1)
                if os.path.getsize(beats) == size:
                    break
            else:
                self.fail("the worker still runs 20 s after the run has ended")


class TestTwoSolutions(unittest.TestCase):
    """The EMG model has the same curve for two sets of parameters: the tail of the IRF and a neighbouring lifetime, as a rule
    the shortest, exchanged (known issue 108)."""

    def test_the_two_have_one_curve(self):
        rng = np.random.default_rng(5)
        for n, satellite in ((1, None), (2, None), (3, {"t_ns": 9.0, "rel_height": 0.01})):
            m = F.DecayModel(TC * 1e9, STEP * 1e9, T * 1e9, n, satellite=satellite is not None, irf_model="emg")
            for _ in range(20):
                tau = np.sort(np.exp(rng.uniform(np.log(0.2), np.log(6.0), n)))
                tail = [1.6, 0.08, 0.5 * tau[0], 7.0] + ([0.01, 9.0] if satellite else [])
                p = np.r_[rng.uniform(1e3, 1e5, n), tau, tail]
                q = F.exchange_irf_tail(m, p)
                a, b, back = m.unpack(p), m.unpack(q), F.exchange_irf_tail(m, q)
                self.assertEqual((b["tau_irf"], min(b["tau"])), (tau[0], 0.5 * tau[0]))
                if n == 3:              # a tail longer than two lifetimes: one of its neighbours, whichever gives amplitudes above zero
                    p2 = np.r_[p[:n], tau, 1.6, 0.08, np.sqrt(tau[1] * tau[2]), 7.0, 0.01, 9.0]
                    q2 = F.exchange_irf_tail(m, p2)
                    self.assertIn(m.unpack(q2)["tau_irf"], (tau[1], tau[2]))
                    self.assertTrue((q2[:n] > 0).all())
                    self.assertLess(np.abs(m.mu(q2) - m.mu(p2)).max(), 1e-9 * m.mu(p2).max())
                    np.testing.assert_allclose(F.exchange_irf_tail(m, q2), p2, rtol=1e-6)
                self.assertTrue((b["a"] > 0).all())
                self.assertLess(np.abs(m.mu(q) - m.mu(p)).max(), 1e-9 * m.mu(p).max())
                np.testing.assert_allclose(back, p, rtol=1e-6)
                (_, _, _, int_p), (_, _, _, int_q) = F._derived(m, p), F._derived(m, q)
                self.assertAlmostEqual(int_p + a["tau_irf"], int_q + b["tau_irf"], places=9)
                self.assertAlmostEqual((a["a"] * a["tau"]).sum() / (b["a"] * b["tau"]).sum(), 1, places=9)

    def test_a_component_without_photons_is_not_taken_for_the_tail(self):
        """Two fits with one lifetime too many: the time of the empty component (amplitude at its lower bound) means nothing."""
        m = F.DecayModel(TC * 1e9, STEP * 1e9, T * 1e9, 2, irf_model="emg")
        lo, hi = np.r_[[1e-6] * 2, [0.01] * 2, 0, 0.001, 0.005, 0], np.r_[[1e12] * 2, [50] * 2, 12, 2, 2.0, 1e9]
        for tail, tau, unused in ((0.9955, 0.1491, 0.6079), (0.68752, 0.24325, 0.01)):
            p = np.array([1.2e7, 1e-6, tau, unused, 1.6, 0.06, tail, 5.0])
            q = F.other_solution(m, p, lo, hi)
            self.assertEqual((q[6], q[2], q[3], q[1]), (tau, tail, unused, 1e-6))
            self.assertAlmostEqual(F._derived(m, q)[2], tail, places=6)
            self.assertLess(np.abs(m.mu(q) - m.mu(p)).max(), 1e-7 * m.mu(p).max())

    def test_the_tail_of_the_irf_is_the_shorter_time_whatever_the_search_ends_in(self):
        """Up to 1.3.1 the seeds 0.1 and 0.9 ns for the tail of the IRF gave a lifetime of 0.6 and of 0.15 ns for this decay."""
        m = F.DecayModel(TC * 1e9, STEP * 1e9, T * 1e9, 1, irf_model="emg")
        y = np.round(m.mu(np.array([4e5, 0.6, 1.6, 0.06, 0.15, 5.0])))
        for seed in (0.1, 0.9):
            r = F.fit_decay(y, TC, STEP, T, 1, fc(tau_irf_seed_ns=seed), irf_model="emg")
            self.assertTrue(r["converged"])
            for name, value in (("tauirf_ns", 0.15), ("tau1_ns", 0.6), ("tau_amp_ns", 0.6), ("a1", 4e5)):
                self.assertAlmostEqual(r[name], value, delta=0.01 * value, msg=name)
            self.assertRegex(r["other_solution"], r"^the same curve with tau_irf = 0\.[56]\d* ns and lifetimes of 0\.1[45]\d* ns: "
                                                  r"tau_amp = 0\.1[45]\d* ns, tau_int = 0\.1[45]\d* ns$")
        self.assertEqual(F.fit_decay(y, TC, STEP, T, 1, fc(), irf_model="gaussian")["other_solution"], "")
        # a shortest lifetime above the upper bound of tau_irf (2 ns) cannot be the tail of the IRF: one solution
        lo, hi = np.zeros(6), np.array([1e9, 50, 12, 2, 2.0, 1e9])
        for tau, two in ((1.9, True), (2.1, False)):
            other = F.other_solution(m, np.array([4e5, tau, 1.6, 0.06, 0.15, 5.0]), lo, hi)
            self.assertEqual(other is not None, two)


def decay_entry(counts, channel=0, **index):
    """One LifetimeDecays entry of the LAS X XML. index: StackPlaneIndex, RegionIndex, ... (-1 = the whole image)."""
    index = {"StackPlaneIndex": -1, **index}
    return (f"<LifetimeDecays><Channel>{channel}</Channel>" + "".join(f"<{k}>{v}</{k}>" for k, v in index.items())
            + f"<RawDataStartTime>{STEP / 2}</RawDataStartTime><RawDataTimeStep>{STEP}</RawDataTimeStep>"
            f"<Period>{T}</Period><RawDataFrequency>{' '.join(str(int(v)) for v in counts)}</RawDataFrequency></LifetimeDecays>")


class TestMedian(unittest.TestCase):
    def test_against_scipy(self):
        """median_of_lit gives numpy's nanmedian of each window, whatever the size of map and window, and phasorpy's filter where no pixel is NaN."""
        import warnings

        from scipy.ndimage import generic_filter, median_filter
        r = np.random.default_rng(4)
        for k in range(60):
            a, size, repeat = r.normal(size=r.integers(1, 25, 2)), int(r.choice([1, 2, 3, 4, 5])), int(r.integers(0, 3))
            if k % 2:
                a[r.random(a.shape) < r.random()] = np.nan
            want = a
            for _ in range(repeat):
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")                      # a window without a number
                    want = np.where(np.isfinite(want), generic_filter(want, np.nanmedian, size=size, mode="nearest"), np.nan)
            np.testing.assert_allclose(F.median_of_lit(a, size, repeat), want, rtol=1e-14)
        a = r.random((300, 200))
        np.testing.assert_array_equal(F.median_of_lit(a), median_filter(a, size=3, mode="nearest"))


class TestModelChoice(unittest.TestCase):
    """Known issues 437 and 438: a component whose amplitude has no standard error, and a refused model that fits far better."""

    @staticmethod
    def fit(n, aic, se, irf="gaussian", **k):
        r = dict(irf_model=irf, n_exp=n, satellite=False, k=2 * n + 3 + (irf == "emg"), aic=aic, converged=True, at_bound="", bin_width_ns=.1, n_photons=1e5, chi2_red=1.0,
                 tau_amp_ns=1.5, tau_amp_ns_se=.1, tau_amp_ns_se_sys=.1, tau_int_ns=2., tau_int_ns_se=.1, tau_int_ns_se_sys=.1)
        for i in range(1, n + 1):
            r.update({f"alpha{i}": 1 / n, f"alpha{i}_se": se, f"tau{i}_ns": float(i)})
        return F._validate({**r, **k}, fc())

    def test_an_amplitude_without_an_error_is_not_fixed(self):
        for se in (float("nan"), 0.0):
            r = self.fit(2, 100., se)
            self.assertEqual((r["valid"], r["invalid_reason"]), (False, "the SE of alpha1 cannot be calculated; the SE of alpha2 cannot be calculated"))
            self.assertTrue(self.fit(1, 100., se)["valid"])            # the only component: alpha is 1 by definition
        self.assertTrue(self.fit(2, 100., .1)["valid"])

    def test_a_refused_model_that_fits_better_is_named(self):
        one, good, bad = self.fit(1, 200., .1), self.fit(2, 195., .1), self.fit(3, 150., .3, "emg")
        self.assertFalse(bad["valid"])
        said = F.better_refused([one, good, bad], 0, "aic", 10.0)
        self.assertIn("EMG IRF, 3-exp, AIC lower by 50.0, tau_amp = 1.5 ns, tau_int = 2 ns; refused because alpha1/SE = 1.1 < 2.0", said)
        self.assertEqual(F.better_refused([one, good, {**bad, "aic": 190.5}], 0, "aic", 10.0), "")         # not by delta_criterion_min
        self.assertEqual(F.better_refused([one, good], 0, "aic", 10.0), "")
        self.assertEqual(F.better_refused([bad], None, "aic", 10.0), "")                                   # no model is chosen: said elsewhere
        self.assertEqual(F.better_refused([one, {**bad, "aic": float("nan")}], 0, "aic", 10.0), "")


class TestTailFitBesideABetterOne(unittest.TestCase):
    def test_a_refused_tail_fit_that_fits_better_makes_the_selected_one_poor(self):
        """Known issue 616: one lifetime was `ok` for a decay of two; the rule of known issue 438 was not asked of tail fits."""
        y, f = simulate([0.5e-9, 4e-9], [0.5, 0.5], n=300_000), fc()
        own = dict(t0_ns=1.6, irf_fwhm_ns=0.19, satellite=False, irf_model="gaussian", n_exp=2)
        real = F.fit_tail

        def refused(*a):                         # the fit with two lifetimes fits better and is not valid
            r = real(*a)
            return {**r, "converged": r["n_exp"] == 1}
        with mock.patch.object(F, "fit_tail", refused):
            tail = F.fit_tail_all(y, TC, STEP, T, {**f, "tail_models": [1, 2]}, own)
        chosen = tail["fits"][tail["selected"]]
        self.assertEqual(chosen["n_exp"], 1)
        self.assertTrue(chosen["quality"].startswith("poor: ") and chosen["quality"].endswith("a refused model fits clearly better"), chosen["quality"])
        self.assertIn("BUT a model that the validity rules refuse fits clearly better", tail["reason"])
        self.assertEqual(F.fit_tail_all(y, TC, STEP, T, {**f, "tail_models": [1]}, own)["better_refused"], "")


class TestBoundsAndCriteria(unittest.TestCase):
    """The own fit and the tail fit of one decay of 4 ns, IRF 0.08 ns."""

    def both(self, **kw):
        y, f = simulate([4e-9], [1.0], n=200_000), fc(satellite="off", models=[1], irf_models=["gaussian"], **kw)
        own = F._validate(F.fit_decay(y, TC, STEP, T, 1, f), f)
        return own, F._validate(F.fit_tail(y, TC, STEP, T, 1, f, own), f)

    def test_a_value_at_its_upper_bound_is_named_and_the_fit_is_not_valid(self):
        own, tail = self.both(tau_bounds_ns=[0.01, 2.0])
        for r in (own, tail):
            self.assertAlmostEqual(r["tau1_ns"], 2.0, delta=.02)
            self.assertIn("tau1_ns", r["at_bound"].split(";"))
            self.assertFalse(r["valid"])
        own, _ = self.both(sigma_bounds_ns=[0.005, 0.05])
        self.assertIn("sigma_ns", own["at_bound"].split(";"))
        self.assertFalse(own["valid"])
        for r in self.both():                                       # within the bounds of the default
            self.assertEqual(r["at_bound"], "")

    def test_the_information_criteria_by_hand(self):
        """AIC = 2 k + 2 nll, AICc = AIC + 2 k (k + 1) / (n - k - 1), BIC = k ln n + 2 nll; k: a, tau, t0, sigma, b, and a, tau, b of the tail fit."""
        for r, k in zip(self.both(), (5, 3)):
            n = len(r["_arrays"]["counts"])
            self.assertEqual((r["k"], r["n_bins"]), (k, n))
            self.assertAlmostEqual(r["aic"], 2 * k + 2 * r["nll"], places=6)
            self.assertAlmostEqual(r["aicc"] - r["aic"], 2 * k * (k + 1) / (n - k - 1), places=6)
            self.assertAlmostEqual(r["bic"], k * np.log(n) + 2 * r["nll"], places=6)


class TestStandardErrors(unittest.TestCase):
    def test_the_errors_are_right_when_the_background_is_near_zero(self):
        """Known issue 443: the step for a background of 0 was 1e-12 photons, which is lost in the rounding of the counts. The error of a lifetime came out too small, or as no number."""
        for irf in ("gaussian", "emg"):
            for photons, taus, shares in ((1e6, [3.0], [1.0]), (1e8, [4.0], [1.0]), (1e7, [1.0, 4.0], [0.4, 0.6])):
                for b in (0.0, 1e-9, 5.0):
                    with self.subTest(irf=irf, photons=photons, taus=taus, background=b):
                        m = F.DecayModel(TC * 1e9, STEP * 1e9, 12.5, len(taus), irf_model=irf)
                        p = np.array([photons * f / x for f, x in zip(shares, taus)] + taus + [1.6, 0.08] + [0.15] * (irf == "emg") + [b])
                        mu, one = m.mu(p), np.eye(p.size)
                        steps = [1.0 if n == "b_per_bin" else 1e-5 * v for n, v in zip(m.names(), p)]        # the counts are linear in the background: any step is right
                        J = np.array([(m.mu(p + one[j] * h) - m.mu(p - one[j] * h)) / (2 * h) for j, h in enumerate(steps)]).T
                        right = np.sqrt(np.diag(np.linalg.inv(J.T @ (J / mu[:, None]))))
                        np.testing.assert_allclose(np.sqrt(np.diag(F._fisher_cov(m, mu, p))), right, rtol=1e-5)

    def test_a_fit_window_does_not_change_the_phasor_of_the_summed_decay(self):
        """Known issue 444: only the bins of the window were taken, and a decay of 2 ns had 1.67 ns by its modulation."""
        for tau in (1.0, 3.0):
            y = simulate([tau * 1e-9], [1.0])
            got = []
            for window in (None, [0.0, 10.0], [1.2, 8.0]):
                r = F.fit_decay(y, TC, STEP, T, 1, fc(fit_window_ns=window))
                irf = F.irf_phasor(F.on_the_whole_decay(r, TC), FREQ)
                _, g, s = F.phasor_of_histogram(y, TC, FREQ, r["b_per_bin"])
                got.append(F.apparent_lifetimes(*F.calibrate(g, s, irf), FREQ))
            np.testing.assert_allclose(got, tau, rtol=0.02)

    def test_the_error_of_a_fitted_lifetime_is_that_of_repeated_decays(self):
        m = F.DecayModel(TC * 1e9, STEP * 1e9, 12.5, 1)
        mu = m.mu(np.array([1e7 / 4, 4.0, 1.6, 0.08, 0.0]))
        fits = [F.fit_decay(np.random.default_rng(k).poisson(mu).astype(float), TC, STEP, T, 1, fc()) for k in range(5)]
        errors, spread = [r["tau1_ns_se"] for r in fits], np.std([r["tau1_ns"] for r in fits], ddof=1)
        self.assertLess(max(errors) / min(errors), 1.02)                       # 0.0022 to 0.0045 before
        self.assertTrue(0.3 < np.mean(errors) / spread < 4, (np.mean(errors), spread))

    def test_a_long_lifetime_with_few_photons_is_not_fitted_to_the_noise(self):
        """Known issue 531: the fit started at the largest step of two neighbouring bins, which is noise in such a decay, and ended there: 0.01 to 0.6 ns, or 50 ns."""
        t = (np.arange(128) + 0.5) * 12.5 / 128
        for seed, tau, t0, i in ((1, 20, 1.0, 0), (1, 20, 2.0, 3), (2, 12, 0.2, 2), (3, 12, 4.0, 1), (3, 20, 0.2, 1)):
            with self.subTest(tau=tau, t0=t0):
                mu = F.DecayModel(t, 12.5 / 128, 12.5, 1).mu(np.array([1.5e4 / tau, tau, t0, 0.12, 1.0]))
                y = np.random.default_rng([seed, tau, int(t0 * 10), i]).poisson(mu).astype(float)
                r = F.fit_decay(y, t * 1e-9, 12.5e-9 / 128, 12.5e-9, 1, fc())
                self.assertLess(r["nll"], F._nll(y, mu) + 0.01)                 # not worse than the true curve; 173 to 610 worse before
                self.assertAlmostEqual(r["t0_ns"], t0, delta=0.2)


class TestStoredDecays(unittest.TestCase):
    """The .lif is a stand-in that holds one photon-counting channel and the decay histograms that LAS X stores in the XML."""

    def _run(self, source, folder, search_dirs=(), entries=None, maps=()):
        """Run the whole of analyse_lif_flim with this `fit.source`; the records, and the rows of the summary. maps: (name, array Y X) that LAS X stored."""
        import json

        import liffile

        entries = entries or decay_entry(simulate([2.0e-9], [1.0], n=200_000))
        xml = ET.fromstring(
            "<Element><Data><SingleMoleculeDetection><Dataset><FlimData><LifetimeDecays>"
            f"<NumberChannels>1</NumberChannels>{entries}</LifetimeDecays></FlimData></Dataset></SingleMoleculeDetection></Data></Element>")

        class Acquisition(liffile.LifFlimImage):
            """One raw FLIM acquisition with what analyse_lif_flim reads of it, and nothing else."""
            def __init__(self):             # no .lif behind it
                pass
            path, name, xml_element, tcspc_resolution, sizes = "scan/FLIM", "FLIM", xml, STEP, {"Y": 16, "X": 16, "H": NB}
            attrs = {"RawData": {"LaserPulseFrequency": FREQ, "Format": "LMSRAW", "VoxelSizeX": 1e-7, "Sequence": {
                "SequenceItem": {"Detectors": {"Detectors": {"Name": "HyD 1", "Identifier": "1"}}}}}}

        class Map:
            def __init__(self, name, a):
                self.name, self.path, self.uuid, self.dims = name, "scan/FLIM/" + name, name, ("C", "Y", "X")
                self.a = np.asarray(a, "f4")[None]
                self.shape, self.dtype, self.nbytes = self.a.shape, self.a.dtype, self.a.nbytes
                self.xml_element = ET.fromstring("<Element><Data><Image/></Data></Element>")

            def asarray(self, out=None):
                return self.a.copy()

        of = Acquisition()
        maps = [Map(*m) for m in maps]
        own = {id(m.xml_element) for m in maps}
        lif = mock.Mock(images=[of, *maps], xml_element=xml)
        source_file = os.path.join(folder, "a.lif")
        open(source_file, "wb").close()
        cfg = {"flim": {"fit": {"source": source, "models": [1], "tail_models": [1], "irf_models": ["gaussian"],
                                "n_workers": 1}, "ptu": {"search_dirs": list(search_dirs)}}}
        with mock.patch.object(F, "_open_lif", return_value=lif), \
                mock.patch.object(F, "_image_tree", return_value=({}, lambda element: of if id(element) in own else None)):
            records = F.analyse_lif_flim(source_file, "scan/FLIM", folder, "a", cfg, 0.1)
        with open(os.path.join(folder, "a__flim_summary.json"), encoding="utf-8") as fh:
            return records, json.load(fh)

    def test_maps_with_dark_pixels(self):
        """Known issues 369, 430 and 431. Lines one pixel wide with photons of one lifetime. Up to 1.4.2 the dark pixels beside them were (0, 0) in the 3 x 3
        median, one pixel without a number removed all, and the amplitudes had no threshold and no photons as weights."""
        import pandas as pd
        decay = simulate([2.0e-9], [1.0], n=200_000)
        t = (np.arange(NB) + 0.5) * STEP
        z = (decay * np.exp(2j * np.pi * FREQ * t)).sum() / decay.sum()
        lit = np.zeros((16, 16), bool)
        lit[:, ::4] = True
        n = np.where(lit, 1000.0, 0.0)
        n[1, 1] = 2.0                                                        # below the threshold
        for dark in (0.0, np.nan):
            maps = [("Phasor Real", np.where(lit, z.real, dark)), ("Phasor Imaginary", np.where(lit, z.imag, dark)), ("Phasor Intensity", n),
                    ("FlimDecayTime 1 ch1", np.where(lit, 2e-9, 1e-9)), ("FlimAmplitude 1 ch1", np.where(lit, 50.0, 1.0))]
            with self.subTest(dark=dark), tempfile.TemporaryDirectory() as d:
                self._run("lasx_stored_decay", d, entries=decay_entry(decay), maps=maps)
                p = pd.read_csv(os.path.join(d, "a__flim_phasor.csv"))
                self.assertEqual(p.lasx_frame_frame[0], "raw")
                self.assertEqual((len(p), p.n_pixels[1], p.n_photons[1]), (2, 64, 64000))
                np.testing.assert_allclose(p.loc[1, ["G", "S"]].astype(float), p.loc[0, ["G", "S"]].astype(float), atol=5e-3)       # without its background
                m = pd.read_csv(os.path.join(d, "a__flim_lasx_mapstats.csv")).set_index("map").loc["FlimAmplitude 1"]
                self.assertEqual((m.n_pixels, m.n_photons, m.photon_weighted_mean), (64, 64000, 50))

    def test_the_decay_of_a_region_is_not_taken_for_the_whole_image(self):
        """LAS X stores the decay of each region drawn in it after that of the whole image (known issue 109)."""
        import pandas as pd
        whole, first, last = (simulate([tau], [1.0], n=n) for tau, n in ((2.0e-9, 200_000), (1.0e-9, 50_000), (4.0e-9, 20_000)))
        entries = decay_entry(whole, RegionIndex=-1), decay_entry(first, RegionIndex=0), decay_entry(last, RegionIndex=1)
        for order in (entries, entries[::-1]):
            with tempfile.TemporaryDirectory() as d:
                _, summary = self._run("auto", d, entries="".join(order))
                fits = pd.read_csv(os.path.join(d, "a__flim_fits.csv"))
            self.assertAlmostEqual(summary["channels"]["0"]["fit"]["tau1_ns"], 2.0, delta=0.05)
            self.assertEqual(set(fits.loc[fits["fit_type"] == "reconvolution", "n_photons"]), {whole.sum()})
            self.assertTrue(fits["decay_source"].str.endswith("not fitted: the decays of 2 region(s) drawn in LAS X").all())
        # with nothing for the whole image, nothing is fitted, and the channel is listed
        for part in ("RegionIndex", "StackPlaneIndex", "TimeIndex", "LoopIndex", "EmissionWavelengthIndex", "ExcitationWavelengthIndex"):
            with tempfile.TemporaryDirectory() as d:
                records, _ = self._run("auto", d, entries=decay_entry(first, **{part: 0}))
                self.assertFalse(os.path.exists(os.path.join(d, "a__flim_fits.csv")))
            self.assertIn("LAS X stored no whole-image decay histogram for channel 1", [r for r in records if r.get("skipped")][0]["skipped"])

    def test_each_channel_has_its_own_calculated_irf(self):
        """One IRF per channel, whatever the number of regions."""
        irf = "<InstrumentResponseFunctions><Frequency>{}</Frequency></InstrumentResponseFunctions>".format
        entries = "".join(decay_entry(np.full(4, c + 1), channel=c, RegionIndex=r) for c in (0, 1) for r in (-1, 0))
        decays = F.whole_image_decays(ET.fromstring(
            f"<FlimData><LifetimeDecays>{entries}</LifetimeDecays><CalculatedInstrumentResponseFunctions>{irf('1 2')}{irf('3 4')}"
            "</CalculatedInstrumentResponseFunctions></FlimData>"))
        self.assertEqual([(c, d["counts"][0], list(d["lasx_irf"]["counts"]), d["n_regions"]) for c, d in decays.items()],
                         [(0, 1, [1, 2], 1), (1, 2, [3, 4], 1)])

    # `fit.source: ptu` requires a PTU export (known issue 23)
    def test_without_an_export_nothing_is_fitted_and_the_channel_is_listed(self):
        with tempfile.TemporaryDirectory() as d:
            records, summary = self._run("ptu", d)
            self.assertFalse(os.path.exists(os.path.join(d, "a__flim_fits.csv")))
            skipped = [r for r in records if r.get("skipped")]
            self.assertEqual([(r["kind"], r["channel"]) for r in skipped], [("flim_decay_fit+phasor", 1)])
            self.assertIn("requires a PTU export", skipped[0]["skipped"])
            self.assertIn("no PTU export found in ptu.search_dirs", skipped[0]["skipped"])
            self.assertNotIn("fit", summary["channels"]["0"])

    def test_an_export_that_cannot_be_used_is_no_export(self):
        with tempfile.TemporaryDirectory() as d:
            name = F.settings({})["ptu"]["name_pattern"].format(image_path_safe="scan_FLIM", lif_stem="a")
            with open(os.path.join(d, name), "wb") as fh:
                fh.write(b"not a PTU file")
            records, summary = self._run("ptu", d, search_dirs=[d])
            self.assertFalse(os.path.exists(os.path.join(d, "a__flim_fits.csv")))
            self.assertEqual((summary["ptu_export"]["name"], summary["ptu_export"]["bytes"]), (name, 14))      # so it is not tried again at every run
            self.assertIn("could not be used", [r for r in records if r.get("skipped")][0]["skipped"])

    @contextlib.contextmanager
    def with_ptufile(self, module):
        """This in place of the package ptufile; None: as when it is not installed. Other modules that are loaded meanwhile stay (mock.patch.dict drops them)."""
        was = sys.modules.pop("ptufile", self)
        sys.modules["ptufile"] = module
        try:
            yield
        finally:
            del sys.modules["ptufile"]
            if was is not self:
                sys.modules["ptufile"] = was

    def test_an_export_that_cannot_be_read_is_named(self):
        """`auto` fitted the stored decay in its place without a word, and did not look again when ptufile was installed (known issue 458)."""
        from lmproc import analysis as an
        with tempfile.TemporaryDirectory() as d:
            name = F.settings({})["ptu"]["name_pattern"].format(image_path_safe="scan_FLIM", lif_stem="a")
            with open(os.path.join(d, name), "wb") as fh:
                fh.write(b"not a PTU file")
            for source, said in (("auto", 1), ("ptu", 0), ("lasx_stored_decay", 0)):
                with self.subTest(source), self.with_ptufile(None):                                   # as when it is not installed
                    records, summary = self._run(source, d, search_dirs=[d])
                    warned = [w for r in records for w in r.get("warnings", ())]
                    self.assertEqual(len(warned), said, warned)
                    if source == "auto":
                        self.assertRegex(warned[0], "could not be used .ImportError: ptufile is required.*The decay that LAS X stored is fitted in its place")
                        self.assertEqual(summary["ptu_export"]["not_used"]["ptufile"], "")
                        os.makedirs(os.path.join(d, "analysis"))
                        with open(os.path.join(d, "analysis", "a__flim_summary.json"), "w", encoding="utf-8") as fh:
                            json.dump(summary, fh)
            row = dict(path=os.path.join(d, "a.lif"), out_tif=os.path.join(d, "tif", "a.ome.tif"), out_base="a")
            for version, again in (("", ""), ("2026.1", "could not be used (ImportError: ptufile is required to read PTU exports (pip install ptufile)), and ptufile 2026.1 is installed now")):
                with mock.patch.object(F, "ptufile_version", return_value=version):
                    why = an.another_export(row, {"flim": {"ptu": {"search_dirs": [d]}}}, dict(outputs=["analysis/a__flim_summary.json"]))
                    self.assertTrue(why.endswith(again) and bool(why) == bool(again), why)

    def test_the_bins_of_an_export_are_those_of_the_laser_period(self):
        """An export of LAS X has photons in one bin more than the period holds, and could not be read (known issue 458)."""
        photons = np.random.default_rng(1).poisson(3, (1, 4, 5, 1, 12))
        ptu = mock.Mock(dims=("T", "Y", "X", "C", "H"), shape=(1, 4, 5, 1, 13), number_bins_in_period=12, frequency=FREQ, tcspc_resolution=STEP)
        ptu.decode_image = lambda channel, frame, dtime: photons[:, :, :, [channel]]                # what ptufile gives for dtime=0
        with self.with_ptufile(mock.Mock(PtuFile=lambda path: ptu, __version__="1")):
            acc = F.accumulate_raw(F.PtuHistogramSource("x.ptu"), F.settings({}))
        np.testing.assert_array_equal(acc["decay_all"][0], photons.sum((0, 1, 2, 3)))

    def test_the_frames_of_an_export_are_added_before_the_mask(self):
        """The frames of a repeated scan were taken for Z planes, and each one was compared with the 20 photons of the mask (known issue 563)."""
        photons = np.zeros((10, 4, 5, 1, 12), int)
        photons[:, :, :3, :, 4] = 3                                                                  # 30 photons in 12 pixels, 3 in a frame
        photons[:, :, 3:, :, 4] = 1                                                                  # 10 photons in the others
        ptu = mock.Mock(dims=("T", "Y", "X", "C", "H"), shape=photons.shape, number_bins_in_period=12, frequency=FREQ, tcspc_resolution=STEP)
        ptu.decode_image = lambda channel, frame, dtime: photons if frame is None else photons.sum(0, keepdims=True)
        for planes, z, pixels, said in ((1, 1, 12, "10 frames added"), (4, 1, 12, "10 frames added"), (10, 10, 0, "10 frames are the 10 Z planes")):
            with self.subTest(planes=planes), self.with_ptufile(mock.Mock(PtuFile=lambda path: ptu, __version__="1")):
                src = F.PtuHistogramSource("x.ptu", planes)
                acc = F.accumulate_raw(src, F.settings({}))
                self.assertEqual((src.sizes["Z"], int(acc["n_pixels_masked"][0]), acc["decay_masked"][0].sum()), (z, pixels, 30.0 * pixels))
                self.assertEqual(acc["decay_all"][0].sum(), 440)
                self.assertIn(said, src.description)

    def test_an_export_with_another_number_of_channels_is_refused(self):
        """ptufile leaves out a detector without photons at either end, and the next one took its place (known issue 595)."""
        ptu = mock.Mock(dims=("T", "Y", "X", "C", "H"), shape=(1, 4, 5, 1, 13), number_bins_in_period=12, frequency=FREQ, tcspc_resolution=STEP)
        with self.with_ptufile(mock.Mock(PtuFile=lambda path: ptu, __version__="1")):
            self.assertEqual([F.PtuHistogramSource("x.ptu", 1, n).sizes["C"] for n in (None, 1)], [1, 1])
            with self.assertRaisesRegex(ValueError, "photons in 1 channel.s. and the acquisition has 2 detector"):
                F.PtuHistogramSource("x.ptu", 1, 2)

    def test_without_a_valid_model_every_place_says_so(self):
        """The best of the refused models was called `selected` in the figure, with the quality `ok` (known issue 459)."""
        import pandas as pd
        decay = simulate([2.0e-9], [1.0], n=200_000)
        real = F._validate

        def refused(fit, fc):
            real(fit, fc)
            if fit["fit_type"] != "tail":
                fit.update(valid=False, invalid_reason="at bound: sigma_ns")
            return fit
        for wrong in (True, False):
            texts = []
            with self.subTest(wrong), tempfile.TemporaryDirectory() as d, mock.patch.object(F, "_validate", refused if wrong else real), \
                    mock.patch("matplotlib.axes.Axes.set_title", new=lambda axes, text, **_: texts.append(text)):
                records, summary = self._run("lasx_stored_decay", d, entries=decay_entry(decay))
                fits = pd.read_csv(os.path.join(d, "a__flim_fits.csv"), keep_default_na=False).query("fit_type == 'reconvolution'")
                warned = [w for r in records for w in r.get("warnings", ())]
                self.assertEqual(len(warned), wrong)
                self.assertEqual(any("[NO VALID MODEL]\nnot valid, lowest AIC: " in x for x in texts), wrong)
                self.assertEqual(any("\nselected: " in x for x in texts), not wrong)
                self.assertEqual((fits.selected.astype(str) == "True").sum(), not wrong)
                self.assertEqual(fits.selection_reason[0].startswith("no model passed the validity rules: the lowest AIC, "), wrong)
                self.assertEqual("refused because at bound: sigma_ns" in summary["channels"]["0"]["fit_selection"], wrong)
                if wrong:
                    self.assertRegex(warned[0], "no model of .* is valid. .*refused because at bound: sigma_ns")

    def test_the_phasor_of_every_pixel_from_the_photons_of_an_export(self):
        """The phasor maps, which only an export (or maps of LAS X in the raw frame) brings: 16 x 16 pixels of 400 photons with
        one lifetime of 2 ns."""
        h = simulate([2.0e-9], [1.0], n=200_000)
        photons = np.random.default_rng(0).poisson(np.broadcast_to(h / h.sum() * 400, (1, 16, 16, NB)))
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(F, "find_ptu_export", return_value="x.ptu"), \
                mock.patch.object(F, "PtuHistogramSource", return_value=F.ArrayHistogramSource(photons, "CYXH", STEP, T, FREQ)):
            records, _ = self._run("ptu", d)
            self.assertEqual([r for r in records if r.get("skipped")], [])
            with open(os.path.join(d, "a__flim_phasor.csv"), encoding="utf-8") as fh:
                rows = list(csv.DictReader(x for x in fh if not x.startswith("#")))
        row = next(r for r in rows if r["what"].startswith("per-pixel maps"))
        self.assertEqual(int(row["n_pixels"]), 256)
        for tau in ("tau_phase_ns", "tau_modulation_ns"):
            self.assertAlmostEqual(float(row[tau]), 2.0, delta=0.1)

    def test_auto_and_the_stored_decay_are_fitted_as_before(self):
        for source in ("auto", "lasx_stored_decay"):
            with self.subTest(source=source), tempfile.TemporaryDirectory() as d:
                records, summary = self._run(source, d)
                self.assertEqual([r for r in records if r.get("skipped")], [])
                self.assertTrue(os.path.exists(os.path.join(d, "a__flim_fits.csv")))
                self.assertAlmostEqual(summary["channels"]["0"]["fit"]["tau1_ns"], 2.0, delta=0.05)


if __name__ == "__main__":
    unittest.main(verbosity=2)
