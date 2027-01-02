# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.qc.lifetime -- FLIM lifetime evidence, autofluorescence baseline and graded lifetime flags (step flim-flags).

Purpose (sub-steps, given as the first argument)
  evidence   one row per FLIM acquisition x detector channel (HyD NDD 1-3): settings, photons, lmproc own-fit
             lifetimes + fit quality, LAS X mean lifetime, fast-FLIM, IRF-calibrated phasor centroid + per-pixel
             spread, and a PULSE-RESOLVED re-fit of the LAS X-stored whole-image decay (two interleaved excitation
             pulses: fixed 1045-nm line and tunable line).
  baseline   autofluorescence baseline groups from the reference (untreated / unstained) acquisitions, grouped by
             detector band AND excitation wavelength AND objective; permutation tests of pooling between dates and
             between excitation configurations of one date.
  shift      shift of every treated acquisition (expected channel) against the matching baseline group, in units of
             baseline dispersion.
  reference  fluorophore consistency against a table of published lifetimes (reference phasor at the repetition
             rate, two-component phasor unmixing, lifetime between baseline and reference). Which reference rows
             belong to which treatment is set in the configuration (flim.reference_rules: direct / substitute / none).
             RUNNABLE ON ITS OWN: python -m lmproc.qc flim-flags reference --table <reference_lifetimes.csv> ...
  flags      flim_flags.csv, exactly one row per FLIM acquisition.
  qcplot     multi-page PDF of the pulse-resolved fits (visual check).
  selftest   synthetic tests of the two-pulse fit, the statistics and the phasor unmixing.
  sensitivity  flags recomputed under the alternative analysis settings (minor-pulse threshold 5 %, lifetime bound
             of one pulse period, 12.5 ns at 80 MHz) -> flim_flags_sensitivity.csv
  all        evidence, baseline, shift, flags, qcplot (reference is run separately)
    A study without a FLIM image (no row of table 04 with flim = y): every step writes the tables without rows and says so.
Instrument
    Written for the Leica Stellaris 8 DIVE (LAS X): non-descanned detectors 'HyD NDD 1' to 'HyD NDD 3', a fixed
    1045-nm line and a tunable line, 80 MHz. The lmproc per-item FLIM tables (<analysis_dir>/<image_name>__flim_*.csv,
    __flim_summary.json, __spectral_windows.csv) are read; the per-pixel LAS X phasor maps are read from the .lif
    named in the summary (read-only, liffile).
Inputs
    <qc>/04_control_assignment.csv (rows with flim == 'y'), <qc>/03_acquisition_settings_per_channel.csv
Outputs (all in --out-dir; CSV files start with '#' comment lines: read with pandas.read_csv(path, comment='#'))
    flim_evidence_per_channel.csv, flim_pulse_resolved_per_line.csv, flim_pulse_order_summary.csv,
    flim_baseline_groups.csv, flim_baseline_pooling_tests.csv, flim_shift_vs_baseline.csv,
    flim_baseline_leave_one_out.csv, flim_fluorophore_consistency.csv, flim_flags.csv, flim_two_pulse_fit_qc.pdf,
    flim_flags_sensitivity.csv (+ sub-folders _sensitivity_*), caches _cache_two_pulse_fits.csv and
    _cache_perpixel_phasor_spread.csv (delete them or pass --refit / --recompute-pixel-spread to recompute)
Parameters
    --qc DIR (required except selftest), --out-dir DIR (required except selftest), --config YAML (flim section:
    rng_seed is required by baseline, shift, reference, all and sensitivity; reference_rules; vocabulary),
    --table CSV (reference), --synthetic (reference on a built-in SYNTHETIC table), --refit, --recompute-pixel-spread
How to run
    python -m lmproc.qc flim-flags all --qc <qc folder> --out-dir <qc folder>/flim --config <yaml>
    python -m lmproc.qc flim-flags reference --qc <qc> --out-dir <qc>/flim --config <yaml> --table <reference_lifetimes.csv>
    python -m lmproc.qc flim-flags sensitivity --qc <qc> --out-dir <qc>/flim --config <yaml>
    python -m lmproc.qc flim-flags selftest
    Fits run in worker processes started with subprocess (python -m lmproc.qc.lifetime _fitworker); where the
    system refuses them the fits run serially (same results).
Exit code
    0 done; 1 a sub-step failed, or (evidence, all) the per-pixel phasor maps of an acquisition could not be read
    (the reason is kept in column ph_px_error and in value_caveat of flim_evidence_per_channel.csv; the error is
    cached, --recompute-pixel-spread retries); 2 wrong command line, missing configuration value, or --out-dir inside
    the code repository. A channel without a recorded excitation line (table 03 `excitation` missing, not a JSON list
    of {"nm": ...}, empty, or no single row of table 03 for the detector) gets pulse-resolved rows with line_nm empty,
    excitation 'not recorded' and usable False ('not assessable: excitation line not recorded'): its pulses are not
    attributed to a laser line. Item ids are read as text (lmproc.qc.schema.ID_DTYPES).
GRADED EVIDENCE, NOT IDENTIFICATION: a flag states how the whole-image lifetime/phasor of one detector
band compares with unlabelled tissue; it never proves that a given fluorophore is present.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations
import re
import argparse, hashlib, json, os, sys, itertools, math, warnings
import numpy as np
import pandas as pd
try:
    from scipy.special import erfcx, erfc
    from scipy.optimize import least_squares
    from scipy import stats
except ModuleNotFoundError as e:         # the core without the extra `qc`: the help is printed, main() refuses the rest
    if (e.name or "").split(".")[0] != "scipy":
        raise
    stats = None
from lmproc import __version__
from lmproc.qc.schema import marked_not_assessable
from improc import provenance as _prov   # disclosed provenance record in metadata (docs/PROVENANCE.md)

CREDIT = "Reilly Perovich, ORCID 0009-0002-2767-9060 (https://orcid.org/0009-0002-2767-9060)"
SCRIPT_VERSION = f"lmproc.qc.lifetime (ImProc {__version__})"

# ----------------------------------------------------------------------------------------------
# configuration (every analytic constant in one place). The values below are the defaults; configure() sets them
# from the flim and vocabulary sections of the configuration (lmproc.qc.config) before a sub-step runs.
# ----------------------------------------------------------------------------------------------
REP_RATE_MHZ = 80.0                      # laser repetition rate (flim_summary.json frequency_hz)
T_NS = 1000.0 / REP_RATE_MHZ             # pulse period, 12.5 ns
BIN_NS = 0.09696969697                   # TCSPC bin width (flim_summary.json tcspc_resolution_s)
OMEGA = 2.0 * np.pi * REP_RATE_MHZ / 1000.0   # angular frequency in rad/ns (first harmonic)

CHI2_OK = (0.8, 1.5)                     # lmproc convention: chi2_red outside this range = poor fit
MIN_PHOTONS = 10000                      # lmproc convention: fewer photons = lifetime not assessable
SUBBIN_NS = 0.5 * BIN_NS                 # lmproc convention: tau below half a bin = unresolved
TAU_BOUNDS = (0.01, T_NS / 2.0)          # two-pulse fit: lifetime bounds in ns; a component slower than half the
                                         # period cannot be separated from the constant background
SIGMA_BOUNDS = (0.015, 0.35)             # two-pulse fit: Gaussian IRF sigma bounds in ns
DELTA_SEED = {920: 7.96, 1100: 7.85}     # delay 1045-nm pulse -> tunable pulse, seed by tunable wavelength
DELTA_HALF_RANGE = 0.25                  # ns, allowed deviation of the delay from its seed
RISE_Z_MIN = 5.0                         # minimum onset-step z for a second pulse to count as detected
N_WORKERS = 8                            # worker processes for the pulse-resolved fits
BIC_MARGIN = 10.0                        # simplest model within this BIC distance of the best is selected
MINOR_PULSE_FRAC = 0.10                  # a pulse below this photon share of its channel is a 'minor pulse': its tail
                                         # sits on the tail of the dominant pulse, so it is compared only with
                                         # baselines of the identical excitation configuration (matched systematics)
ALPHA = 0.05                             # prediction-region level for 'beyond baseline dispersion'
MIN_N_BASELINE = 3                       # groups with n < 3: dispersion not estimated
BAND_TOL_NM = 1.0                        # detection bands are labelled by edges rounded to 1 nm
PIXEL_MIN_PHOTONS = 20                   # per-pixel phasor threshold used by lmproc
PERM_MAX_EXACT = 50000                   # exact permutation test up to this many splits, else Monte Carlo
RNG_SEED = None                          # flim.rng_seed (required for the Monte Carlo branch of permutation_test)

REFERENCE_CLASSES = ("negative control", "untreated tissue", "unstained, same session")
# Treatment -> reference rules (flim.reference_rules of the configuration):
#   mode 'direct'     : rows whose `fluorophore` is exactly `exact`; results carry `label`
#   mode 'substitute' : rows whose `fluorophore` starts with `prefix`; compared over the full tau_low..tau_high span of
#                       those rows; the result is capped at the weaker classes CLASS_SUBSTITUTE / CLASS_SUBSTITUTE_AWAY
#   mode 'none'       : no published reference lifetime retrieved -> NO_REF; `context_prefix` rows are printed in a
#                       separate context column and NEVER enter a flag (no proxy)
NO_REF = "not assessable: no published reference lifetime retrieved"
CLASS_SUBSTITUTE = "consistent with substitute reference range (parent dye in solution; low confidence)"
CLASS_SUBSTITUTE_AWAY = "lifetime shifted, not toward substitute reference range (parent dye in solution; low confidence)"
REFERENCE_RULES = {}
CROSS_DATE_NOTE = ""                     # flim.cross_date_note: appended in brackets to the cross-date comparison text
SPAN_GRID = 61                           # lifetimes evaluated across a substitute reference span (inclusive ends)
PENDING = "pending (reference_lifetimes.csv not yet received)"
PENDING_AGAIN = "pending (another lifetime, baseline, treatment, rule or published lifetime since the step reference, or a new image: run that step again)"

_FIT_CONSTANTS = ("REP_RATE_MHZ", "T_NS", "BIN_NS", "OMEGA", "SUBBIN_NS", "TAU_BOUNDS", "DELTA_SEED", "DELTA_HALF_RANGE")


def configure(cfg: dict) -> None:
    """Set the module constants from the configuration (sections flim and vocabulary of lmproc.qc.config)."""
    global REP_RATE_MHZ, T_NS, BIN_NS, OMEGA, SUBBIN_NS, TAU_BOUNDS, DELTA_SEED, DELTA_HALF_RANGE, MINOR_PULSE_FRAC
    global MIN_PHOTONS, CHI2_OK, ALPHA, MIN_N_BASELINE, N_WORKERS, RNG_SEED, REFERENCE_CLASSES, REFERENCE_RULES
    global CLASS_SUBSTITUTE, CLASS_SUBSTITUTE_AWAY, CROSS_DATE_NOTE
    f = cfg["flim"]
    REP_RATE_MHZ = float(f["rep_rate_mhz"]); T_NS = 1000.0 / REP_RATE_MHZ; OMEGA = 2.0 * np.pi * REP_RATE_MHZ / 1000.0
    BIN_NS = float(f["tcspc_bin_ns"]); SUBBIN_NS = 0.5 * BIN_NS
    TAU_BOUNDS = (0.01, float(f["tau_max_ns"]) if f["tau_max_ns"] is not None else T_NS / 2.0)
    DELTA_SEED = {int(k): float(v) for k, v in f["delta_seed_ns"].items()}
    DELTA_HALF_RANGE = float(f["delta_half_range_ns"]); MINOR_PULSE_FRAC = float(f["minor_pulse_fraction"])
    MIN_PHOTONS = f["min_photons"]; CHI2_OK = tuple(f["chi2_ok"]); ALPHA = float(f["alpha"])
    MIN_N_BASELINE = int(f["min_n_baseline"]); N_WORKERS = int(f["n_workers"])
    RNG_SEED = None if f["rng_seed"] is None else int(f["rng_seed"])
    REFERENCE_CLASSES = tuple(cfg["vocabulary"]["reference_classes"])
    REFERENCE_RULES = {str(k): dict(v) for k, v in (f["reference_rules"] or {}).items()}
    CLASS_SUBSTITUTE = f["class_substitute"]; CLASS_SUBSTITUTE_AWAY = f["class_substitute_away"]
    CROSS_DATE_NOTE = f["cross_date_note"] or ""


def fit_constants() -> dict:
    """The constants the decay fit depends on (handed to the worker processes)."""
    g = globals()
    return {k: (list(g[k]) if isinstance(g[k], tuple) else ({str(a): b for a, b in g[k].items()} if isinstance(g[k], dict) else g[k]))
            for k in _FIT_CONSTANTS}


def set_fit_constants(d: dict) -> None:
    g = globals()
    for k, v in d.items():
        g[k] = tuple(v) if k == "TAU_BOUNDS" else ({int(a): b for a, b in v.items()} if k == "DELTA_SEED" else v)

# ----------------------------------------------------------------------------------------------
# small helpers
# ----------------------------------------------------------------------------------------------
def log(*a):
    print(*a, flush=True)

def phasor_of_tau(tau_ns):
    """Phasor (g, s) of a mono-exponential decay with lifetime tau at the laser repetition rate."""
    x = OMEGA * np.asarray(tau_ns, dtype=float)
    return 1.0 / (1.0 + x * x), x / (1.0 + x * x)

def write_csv(df, path, header_note):
    """CSV with a provenance comment block (lines start with '#'; read with pandas comment='#'). Written under a temporary
    name first: a cache that a run left cut short would be taken as complete."""
    with _prov.written_whole(path, []) as tmp, open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(f"# {os.path.basename(path)} - {header_note}\n")
        # no date on this line (since 1.2.0): the table has the same bytes in every run; the run manifest holds the time
        fh.write(f"# credit: {CREDIT}; produced by {SCRIPT_VERSION}\n")
        fh.write("# read with pandas.read_csv(path, comment='#'); unpublished data, do not share\n")
        df.to_csv(fh, index=False)

def read_csv(path, **kw):
    """Read a table written by write_csv (comment lines '#'); item-id columns are text (lmproc.qc.schema.ID_DTYPES)."""
    from lmproc.qc.schema import ID_DTYPES
    return pd.read_csv(path, comment="#", **{"dtype": ID_DTYPES, **kw})

def read_cache(path):
    """A cache, or None when it holds no table: up to 1.4.0 a study without per-pixel values left such a file, and every later run
    ended in a Python error until it was deleted by hand."""
    try:
        t = read_csv(path)
    except pd.errors.EmptyDataError:
        return None
    return t if {"item_id", "flim_channel"} <= set(t.columns) else None

def fmt(x, nd=3):
    return "NA" if x is None or (isinstance(x, float) and not np.isfinite(x)) else f"{x:.{nd}f}"

# ----------------------------------------------------------------------------------------------
# two-pulse periodic reconvolution model of the LAS X-stored whole-image decay
# ----------------------------------------------------------------------------------------------
def emg(t, tau, sig):
    """Unit-area Gaussian(0, sig) convolved with (1/tau) exp(-t/tau); numerically stable."""
    z = (sig / tau - t / sig) / np.sqrt(2.0)
    with np.errstate(over="ignore", under="ignore", invalid="ignore"):
        a = 0.5 / tau * np.exp(-0.5 * (t / sig) ** 2) * erfcx(np.maximum(z, -5.0))
        b = 0.5 / tau * np.exp(0.5 * (sig / tau) ** 2 - t / tau) * erfc(z)
    return np.where(z > -5.0, a, b)

def emg_periodic(tp, tau, sig):
    """Periodic (T_NS) sum of emg for tp in [0, T): images n = -1 (leading IRF edge) and n = 0 explicitly,
    all later images (n >= 1) as the closed-form geometric series of the pure exponential tail."""
    q = np.exp(-T_NS / tau)
    with np.errstate(over="ignore", under="ignore"):
        tail = (1.0 / tau) * np.exp(0.5 * (sig / tau) ** 2 - tp / tau) * q / (1.0 - q) if q > 1e-300 else 0.0
    return emg(tp, tau, sig) + emg(tp - T_NS, tau, sig) + tail

_NODES = (np.arange(4) + 0.5) / 4 - 0.5      # 4 sub-samples per bin (bin-averaged model)

def model_counts(t, p, n_a, n_b, parts=False):
    """Expected counts per bin.  p = [bkg, tA, delta, sigma, ln(photons) x n_a, tau x n_a,
    ln(photons) x n_b, tau x n_b]; pulse A at tA, pulse B at tA + delta (modulo the period)."""
    b, t_a, dl, sig = p[:4]
    k = 4
    tt = t[:, None] + _NODES[None, :] * BIN_NS
    comp = []
    for n, t0 in ((n_a, t_a), (n_b, t_a + dl)):
        mu = np.zeros_like(tt)
        la = p[k:k + n]; ta = p[k + n:k + 2 * n]; k += 2 * n
        tp = np.mod(tt - t0, T_NS)
        for a_, tau in zip(la, ta):
            mu += np.exp(a_) * BIN_NS * emg_periodic(tp, tau, sig)
        comp.append(mu.mean(axis=1))
    if parts:
        return b, comp[0], comp[1]
    return b + comp[0] + comp[1]

def _dev_res(p, t, d, n_a, n_b):
    """Signed square roots of the Poisson deviance terms (least squares on these = Poisson MLE)."""
    mu = np.maximum(model_counts(t, p, n_a, n_b), 1e-9)
    with np.errstate(divide="ignore", invalid="ignore"):
        term = np.where(d > 0, d * np.log(d / mu), 0.0)
    return np.sign(d - mu) * np.sqrt(np.maximum(2.0 * (mu - d + term), 0.0))

_TAU_SEEDS = {0: [[], [], []],
              1: [[0.5], [1.5], [0.15]],
              2: [[0.15, 1.0], [0.3, 2.5], [0.05, 0.6]],
              3: [[0.05, 0.4, 1.8], [0.15, 0.8, 3.0], [0.03, 0.25, 1.0]]}

def _fit_once(t, d, n_a, n_b, t_a0, delta0):
    """Best of three starts of one (n_a, n_b) model with pulse A seeded at t_a0."""
    best = None
    b0 = max(float(np.percentile(d, 2)), 0.1)
    tot = max(float(d.sum()) - b0 * len(d), 10.0)
    amax = math.log(d.sum() * 3.0 + 10.0)
    npul = (1 if n_a else 0) + (1 if n_b else 0)
    for i in range(3):
        sa, sb = _TAU_SEEDS[n_a][i], _TAU_SEEDS[n_b][i]
        p0 = [b0, t_a0, delta0, 0.06] + [math.log(tot / npul / max(n_a, 1))] * n_a + sa \
             + [math.log(tot / npul / max(n_b, 1))] * n_b + sb
        lo = [0.0, t_a0 - 0.4, delta0 - DELTA_HALF_RANGE, SIGMA_BOUNDS[0]] + [-5.0] * n_a + [TAU_BOUNDS[0]] * n_a \
             + [-5.0] * n_b + [TAU_BOUNDS[0]] * n_b
        hi = [max(float(d.max()), 1.0), t_a0 + 0.4, delta0 + DELTA_HALF_RANGE, SIGMA_BOUNDS[1]] + [amax] * n_a \
             + [TAU_BOUNDS[1]] * n_a + [amax] * n_b + [TAU_BOUNDS[1]] * n_b
        try:
            r = least_squares(_dev_res, p0, bounds=(lo, hi), args=(t, d, n_a, n_b), method="trf",
                              x_scale="jac", max_nfev=600, xtol=1e-10, ftol=1e-10)
        except Exception:
            continue
        dev = float(np.sum(r.fun ** 2))
        if best is None or dev < best["deviance"]:
            best = dict(p=np.array(r.x), deviance=dev)
    if best is None:
        return None
    k = len(best["p"]) - (0 if n_b else 1)        # delta is not a free parameter without pulse B
    n = len(d)
    mu = model_counts(t, best["p"], n_a, n_b)
    best.update(k=k, n_a=n_a, n_b=n_b, bic=best["deviance"] + k * math.log(n),
                chi2_red=float(np.sum((d - mu) ** 2 / np.maximum(mu, 1e-9)) / max(n - k, 1)))
    return best

def _pulse_summary(amps_ln, taus):
    """Photons, fractions, intensity- and amplitude-weighted mean lifetime and model phasor of one pulse."""
    a = np.exp(np.asarray(amps_ln, float)); tau = np.asarray(taus, float)
    order = np.argsort(tau); a, tau = a[order], tau[order]
    n = float(a.sum()); f = a / n
    g, s = phasor_of_tau(tau)
    at_bound = bool(np.any(((tau >= TAU_BOUNDS[1] * 0.99) | (tau <= TAU_BOUNDS[0] * 1.01)) & (f > 0.02)))
    return dict(photons=n, n_exp=len(tau), taus=";".join(f"{x:.4f}" for x in tau),
                fractions=";".join(f"{x:.4f}" for x in f),
                tau_int=float(np.sum(f * tau)),            # intensity (photon) weighted mean lifetime
                tau_amp=float(1.0 / np.sum(f / tau)),      # amplitude weighted mean lifetime
                g=float(np.sum(f * g)), s=float(np.sum(f * s)),
                f_subbin=float(f[tau < SUBBIN_NS].sum()), at_bound=at_bound)

def rise_score(t, d, pos):
    """Model-free pulse-onset detector: largest Poisson z of a count step across three bins,
    z = (d[i+2] - d[i-1]) / sqrt(d[i+2] + d[i-1] + 1), for bins within +-0.35 ns of `pos` (cyclic).
    A decay gives negative steps; an excitation pulse (or a detector after-pulse) gives a positive step."""
    n = len(d); best = -np.inf
    for i in range(n):
        dt = (t[i] - pos + T_NS / 2.0) % T_NS - T_NS / 2.0
        if abs(dt) <= 0.35:
            a = d[(i - 1) % n]; b = d[(i + 2) % n]
            best = max(best, (b - a) / math.sqrt(a + b + 1.0))
    return float(best)

def fit_two_pulse_channel(t, d, lines):
    """Pulse-resolved fit of one stored decay histogram.
    lines: dict(fixed_nm=1045 or None, tunable_nm=920/1100 or None, fixed_pct, tunable_pct) from the metadata.
    Dual-line acquisitions: pulse A (leads by `delta`) is assigned to the fixed 1045-nm line, pulse B (lags)
    to the tunable line (assignment inferred, see METHODS).  Which of the two is the dominant pulse is decided
    without a model: the second pulse is searched delta after and delta before the largest peak with
    rise_score(); the position with the larger onset step wins.  Single-line acquisitions: one pulse, assigned
    to the recorded line.  Returns a flat dict (keys p2_*, pulse-specific keys pA_* / pB_*)."""
    out = dict(p2_status="not fitted", p2_model="", p2_chi2_red=np.nan, p2_bkg_per_bin=np.nan, p2_tA_ns=np.nan,
               p2_delta_ns=np.nan, p2_sigma_ns=np.nan, p2_photons_hist=float(d.sum()), p2_second_pulse_check="",
               p2_rise_z_lag=np.nan, p2_rise_z_lead=np.nan, p2_order_basis="")
    if d.sum() < 1000:
        out["p2_status"] = "not assessable: fewer than 1000 photons in the stored decay"
        return out
    dual = bool(lines.get("fixed_nm")) and bool(lines.get("tunable_nm"))
    t_peak = float(t[int(np.argmax(d))])
    t_dom = t_peak - 0.12                                  # seed: just before the largest bin
    delta0 = seed_of_the_delay(lines)
    z_lag = rise_score(t, d, t_peak + delta0)              # a second pulse delta AFTER the dominant one
    z_lead = rise_score(t, d, t_peak - delta0)             # a second pulse delta BEFORE the dominant one
    out.update(p2_rise_z_lag=z_lag, p2_rise_z_lead=z_lead)
    if dual:
        if max(z_lag, z_lead) >= RISE_Z_MIN:
            dom_is_a = z_lag >= z_lead
            out["p2_order_basis"] = (f"onset detection: step z = {z_lag:.1f} at +{delta0:.2f} ns, {z_lead:.1f} at -{delta0:.2f} ns "
                                     f"from the largest peak -> dominant pulse {'leads (1045 nm)' if dom_is_a else 'lags (tunable line)'}")
        else:
            fp, tp = lines.get("fixed_pct", np.nan), lines.get("tunable_pct", np.nan)
            dom_is_a = not (np.isfinite(fp) and np.isfinite(tp) and tp > fp)
            out["p2_order_basis"] = (f"FALLBACK (no second-pulse onset with z >= {RISE_Z_MIN:g}: z = {z_lag:.1f} / {z_lead:.1f}): dominant pulse "
                                     f"assigned to the line with the higher recorded power ({'1045 nm' if dom_is_a else 'tunable line'})")
        t_a0 = t_dom if dom_is_a else float(np.mod(t_dom - delta0, T_NS))
        grid = [(a, b) for a in (1, 2, 3) for b in (1, 2, 3)]
    else:
        t_a0 = t_dom
        grid = [(a, 0) for a in (1, 2, 3)]
        out["p2_second_pulse_check"] = (f"single-line metadata; onset step z = {z_lag:.1f} at +{delta0:.2f} ns and {z_lead:.1f} at "
                                        f"-{delta0:.2f} ns from the peak (z >= {RISE_Z_MIN:g} = a second pulse or a detector after-pulse)")
    fits = [f for f in (_fit_once(t, d, a, b, t_a0, delta0) for a, b in grid) if f is not None]
    if not fits:
        out["p2_status"] = "fit failed"; return out
    bic_min = min(f["bic"] for f in fits)
    sel = min((f for f in fits if f["bic"] <= bic_min + BIC_MARGIN), key=lambda f: (f["k"], f["bic"]))
    p, n_a, n_b = sel["p"], sel["n_a"], sel["n_b"]
    out.update(p2_status="fitted", p2_model=f"two-pulse Gaussian-IRF reconvolution, {n_a}-exp + {n_b}-exp" if dual
               else f"single-pulse Gaussian-IRF reconvolution, {n_a}-exp",
               p2_chi2_red=sel["chi2_red"], p2_bkg_per_bin=float(p[0]), p2_tA_ns=float(np.mod(p[1], T_NS)),
               p2_delta_ns=float(p[2]) if dual else np.nan, p2_sigma_ns=float(p[3]),
               p2_params=json.dumps([float(x) for x in p]), p2_nA=n_a, p2_nB=n_b)
    k = 4
    pa = _pulse_summary(p[k:k + n_a], p[k + n_a:k + 2 * n_a]); k += 2 * n_a
    pb = _pulse_summary(p[k:k + n_b], p[k + n_b:k + 2 * n_b]) if n_b else None
    tot = pa["photons"] + (pb["photons"] if pb else 0.0)
    for pre, q in (("pA", pa), ("pB", pb)):
        if q is None:
            continue
        q["frac"] = q["photons"] / tot
        for kk, v in q.items():
            out[f"{pre}_{kk}"] = v
    return out

def _fit_worker(in_json, out_json):
    """Worker process: fit the decays listed in in_json ({constants, jobs}), write the results to out_json."""
    payload = json.load(open(in_json, encoding="utf-8"))
    set_fit_constants(payload["constants"])
    res = []
    for j in payload["jobs"]:
        one = fit_two_pulse_channel(np.array(j["t"], float), np.array(j["d"], float), j["lines"])
        one.update(item_id=j["item_id"], flim_channel=j["flim_channel"])
        res.append(one)
    json.dump(res, open(out_json, "w", encoding="utf-8"))

def fit_all_decays(decays):
    """Fit every stored decay.  Independent worker processes (plain subprocesses running this module; a process
    pool can be refused by sandboxed systems) with a serial fall-back.  Results do not depend on the route."""
    import subprocess, tempfile
    keys = sorted(decays)
    jobs = [dict(item_id=k[0], flim_channel=k[1], t=list(map(float, decays[k][0])), d=list(map(float, decays[k][1])),
                 lines=decays[k][2]) for k in keys]
    scratch = None
    try:
        scratch = tempfile.TemporaryDirectory(prefix="flimfit_", ignore_cleanup_errors=True)   # not in out_dir: a step
        tmp, procs = scratch.name, []                                          # that is killed would leave it there
        pkg_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # folder that holds lmproc/
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([pkg_root] + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else [])))
        for w in range(N_WORKERS):
            chunk = jobs[w::N_WORKERS]
            if not chunk:
                continue
            fin, fout = os.path.join(tmp, f"in_{w}.json"), os.path.join(tmp, f"out_{w}.json")
            json.dump(dict(constants=fit_constants(), jobs=chunk), open(fin, "w", encoding="utf-8"))
            procs.append((subprocess.Popen([sys.executable, "-m", "lmproc.qc.lifetime", "_fitworker", "--table", fin, "--out-dir", fout], env=env), fout))
        res = []
        for pr, fout in procs:
            if pr.wait() != 0:
                raise RuntimeError("fit worker failed")
            res += json.load(open(fout, encoding="utf-8"))
        log(f"[evidence]   {len(res)} decays fitted in {len(procs)} worker processes")
        return res
    except Exception as e:
        log(f"[evidence]   worker processes unavailable ({type(e).__name__}: {e}); fitting serially (about 10 s per decay)")
        res = []
        for i, j in enumerate(jobs):
            one = fit_two_pulse_channel(np.array(j["t"], float), np.array(j["d"], float), j["lines"])
            one.update(item_id=j["item_id"], flim_channel=j["flim_channel"]); res.append(one)
            if (i + 1) % 20 == 0:
                log(f"[evidence]   {i + 1}/{len(jobs)} decays fitted")
        return res
    finally:
        if scratch:
            scratch.cleanup()

# ----------------------------------------------------------------------------------------------
# STEP 1 - per-channel lifetime evidence
# ----------------------------------------------------------------------------------------------
def load_phase1(qc_dir):
    from lmproc.qc.schema import ID_DTYPES                       # item ids are text
    ca = pd.read_csv(os.path.join(qc_dir, "04_control_assignment.csv"), dtype=ID_DTYPES)
    st = pd.read_csv(os.path.join(qc_dir, "03_acquisition_settings_per_channel.csv"), dtype=ID_DTYPES)
    flim = ca[ca["flim"] == "y"].copy().reset_index(drop=True)
    return ca, st, flim

def copied_references(ca, flim) -> set:
    """The reference acquisitions that are a copy of another one, or derived from it (since 1.4.1): no further reference. Up to 1.4.0
    a copy that dup-apply had marked counted in n, in the covariance and in the limit of the baseline."""
    from lmproc.qc.schema import copies_of_items, same_acquisition
    copies = copies_of_items(ca)
    if not copies:
        return set()
    return set(same_acquisition(flim.loc[flim["reference_class"].isin(REFERENCE_CLASSES), "item_id"], dict(zip(ca["item_id"], ca["parent_item"])), copies))

EXCITATION_NOT_RECORDED = "not assessable: excitation line not recorded"


def parse_excitation(js):
    """03 settings `excitation` JSON -> dict(fixed_nm, fixed_pct, tunable_nm, tunable_pct, lines, config).
    A value that is missing, is not a JSON list of {"nm": ...} records, or lists no line gives lines = config =
    'unknown' (as the validator says: treated as not recorded). Such a channel has no recorded line, so its pulses
    are not attributed to any laser line (step_evidence marks them not assessable)."""
    try:
        recs = [r for r in json.loads(js) if r.get("pct") is None or float(r["pct"]) != 0]       # a laser at 0 % was off
        fixed = [r for r in recs if abs(float(r["nm"]) - 1045.0) < 0.5]
        tun = [r for r in recs if abs(float(r["nm"]) - 1045.0) >= 0.5]
        if not (fixed or tun):
            raise ValueError("no excitation line in the record")
        if len({round(float(r["nm"]), 1) for r in tun}) > 1:       # up to 1.4.2 only the first was kept (known issue 578)
            return dict(fixed_nm=None, fixed_pct=np.nan, tunable_nm=None, tunable_pct=np.nan, lines="unknown",
                        config="+".join(f"{float(r['nm']):g}" + ("" if r.get("pct") is None else f"@{float(r['pct']):.1f}%") for r in fixed + tun),      # compared with the same lines only
                        several=" and ".join(f"{float(r['nm']):g} nm" for r in tun))
        pct = lambda r: float(r["pct"]) if r.get("pct") is not None else np.nan     # power not recorded: NaN
        d = dict(fixed_nm=1045 if fixed else None, fixed_pct=pct(fixed[0]) if fixed else np.nan,
                 tunable_nm=int(round(float(tun[0]["nm"]))) if tun else None,
                 tunable_pct=pct(tun[0]) if tun else np.nan)
    except Exception:
        return dict(fixed_nm=None, fixed_pct=np.nan, tunable_nm=None, tunable_pct=np.nan, lines="unknown", config="unknown")
    parts = ([f"1045"] if fixed else []) + ([str(d["tunable_nm"])] if tun else [])
    cfg = ([f"1045@{d['fixed_pct']:.1f}%"] if fixed else []) + ([f"{d['tunable_nm']}@{d['tunable_pct']:.1f}%"] if tun else [])
    d["lines"] = "+".join(parts); d["config"] = "+".join(cfg)
    return d

def band_label(b0, b1):
    return f"{int(round(b0 / BAND_TOL_NM) * BAND_TOL_NM)}-{int(round(b1 / BAND_TOL_NM) * BAND_TOL_NM)}"

def parse_expected(v):
    """04_control_assignment `expected_channels` (';'-separated intensity-channel indices, may be NaN)."""
    if v is None or (isinstance(v, float) and not np.isfinite(v)):
        return []
    return [int(float(x)) for x in str(v).split(";") if x.strip() not in ("", "nan")]

def _num(row, name):
    """float(row[name]) or NaN when the column is absent (lmproc writes some columns only when used)."""
    try:
        return float(row[name])
    except Exception:
        return float("nan")

def _read_opt(path):
    return pd.read_csv(path) if os.path.exists(path) else None

def _channels_planes(im):
    """A LAS X map as (channel, plane, Y, X), or None when its axes are others. LAS X leaves out an axis of length 1: the maps of
    one detector have no C axis, and those of a z-stack have a Z axis. Up to 1.4.0 the first axis was always taken for the
    channel, so that of a z-stack of one detector only the first plane was used."""
    a = np.asarray(im.asarray(), dtype=np.float64)
    dims = [str(d) for d in (getattr(im, "dims", None) or ())]
    if len(dims) != a.ndim:                          # a reader that names no axes
        dims = ["C", "Y", "X"][-a.ndim:] if a.ndim in (2, 3) else []
    if dims[-2:] != ["Y", "X"]:
        return None
    a = np.moveaxis(a, dims.index("C"), 0) if "C" in dims else a[None]
    return a.reshape(a.shape[0], -1, *a.shape[-2:])

def perpixel_spread(summary_json, phasor_rows):
    """Photon-weighted centroid and covariance of the per-pixel IRF-calibrated phasor, over all planes of a stack (px_planes).
    Source: LAS X per-pixel 'Phasor Real/Imaginary/Intensity' maps inside the .lif (read-only), 3x3 median
    filter, pixels with >= PIXEL_MIN_PHOTONS photons, calibrated with the fitted-IRF phasor stored by lmproc
    (phase, modulation) - the same recipe lmproc used for its per-pixel centroid.
    A channel for which no spread can be computed gets {'px_note': reason} (maps not stored as exactly one image
    each, channel outside the map stack, IRF phasor not finite): never an absent value without a reason. A map that
    cannot be read raises (the caller records it as px_error, which fails the step)."""
    import liffile
    from lmproc.flim import median_of_lit
    res = {}
    chans = [int(c) for c in phasor_rows["channel"]]
    with liffile.LifFile(summary_json["lif_path"]) as lif:
        base = summary_json["image_path"]
        arr = {}
        for nm in ("Phasor Real", "Phasor Imaginary", "Phasor Intensity"):
            ims = [im for im in lif.images if im.path == base + "/" + nm]
            if len(ims) != 1:
                why = (f"per-pixel spread not computed: {len(ims)} images named '{base}/{nm}' in the .lif "
                       "(exactly 1 needed)")
                return {c: dict(px_note=why) for c in chans}
            arr[nm] = _channels_planes(ims[0])
            if arr[nm] is None:
                why = f"per-pixel spread not computed: '{base}/{nm}' has the axes {getattr(ims[0], 'dims', None)}, not channel, plane, Y, X"
                return {c: dict(px_note=why) for c in chans}
    for _, row in phasor_rows.iterrows():
        c = int(row["channel"]) - 1
        if c >= arr["Phasor Real"].shape[0]:
            res[c + 1] = dict(px_note=f"per-pixel spread not computed: channel {c + 1} is not in the LAS X phasor "
                                      f"map stack ({arr['Phasor Real'].shape[0]} channel(s))")
            continue
        if not (np.isfinite(row["irf_phase_rad"]) and np.isfinite(row["irf_modulation"])):
            res[c + 1] = dict(px_note="per-pixel spread not computed: the fitted-IRF phasor (phase, modulation) "
                                      "of this channel is not finite")
            continue
        w_all = arr["Phasor Intensity"][c]
        g, s = (np.where(w_all > 0, arr[nm][c], np.nan) for nm in ("Phasor Real", "Phasor Imaginary"))      # no photons, no phasor (known issue 369)
        g, s = (np.stack([median_of_lit(p) for p in v]) for v in (g, s))                # each plane by itself
        z = (g + 1j * s) * np.exp(-1j * row["irf_phase_rad"]) / row["irf_modulation"]
        m = (w_all >= PIXEL_MIN_PHOTONS) & np.isfinite(z)
        if m.sum() < 2:
            res[c + 1] = dict(px_n_pixels_recomputed=int(m.sum()), px_planes=len(w_all))
            continue
        w = w_all[m]; G = z.real[m]; S = z.imag[m]
        gm = np.sum(w * G) / w.sum(); sm = np.sum(w * S) / w.sum()
        res[c + 1] = dict(px_planes=len(w_all), px_n_pixels_recomputed=int(m.sum()), px_n_photons_recomputed=float(w.sum()),
                          px_G_recomputed=float(gm), px_S_recomputed=float(sm),
                          px_sd_G=float(np.sqrt(np.sum(w * (G - gm) ** 2) / w.sum())),
                          px_sd_S=float(np.sqrt(np.sum(w * (S - sm) ** 2) / w.sum())),
                          px_cov_GS=float(np.sum(w * (G - gm) * (S - sm)) / w.sum()))
    return res

def fit_lines(ex) -> dict:
    """The laser lines and their power (parse_excitation) that the fit of a decay depends on."""
    return dict(fixed_nm=ex.get("fixed_nm"), tunable_nm=ex.get("tunable_nm"),
                fixed_pct=ex.get("fixed_pct", float("nan")), tunable_pct=ex.get("tunable_pct", float("nan")))

def seed_of_the_delay(lines) -> float:
    """The first value of the delay between the two pulses, by the wavelength of the tunable line."""
    return DELTA_SEED.get(int(lines.get("tunable_nm") or 920), 7.96)

def fit_inputs(t, d, lines, **other) -> str:
    """SHA-256 of all that the fit of one decay depends on: the decay itself, the laser lines and their power (table 03), the
    constants of the configuration (fit_constants; of DELTA_SEED only the value for these lines, so that one for a new
    wavelength changes no other fit) and those of this module. Nine digits: the same on every platform. other: constants that
    are to have another value than they have now."""
    constants = {**fit_constants(), "DELTA_SEED": seed_of_the_delay(lines), "SIGMA_BOUNDS": SIGMA_BOUNDS, "RISE_Z_MIN": RISE_Z_MIN,
                 "BIC_MARGIN": BIC_MARGIN, **other}
    text = json.dumps([[f"{x:.9g}" for x in t], [f"{x:.9g}" for x in d], lines, constants], sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()

def _decay_table(path):
    """__flim_fit_ch<k>.csv without the rows that hold the fit of LAS X only: its curve can have more points than the decay that `analyse` fitted."""
    t = pd.read_csv(path)
    return t[t["counts"].notna()]


def fits_of_other_decays(fit_cache, decays):
    """Acquisitions whose cached fit was not made from the present decay (__flim_fit_ch<k>.csv: `analyse` has written another one,
    known issue 109), laser lines and constants of the configuration (known issue 116), or that are new. The cache of 1.3.1 or
    earlier does not say what it was made from: every fit is made again once."""
    if "p2_inputs_sha256" not in fit_cache:
        return sorted({i for i, _ in decays})
    of = {(i, int(k)): s for i, k, s in zip(fit_cache["item_id"], fit_cache["flim_channel"], fit_cache["p2_inputs_sha256"])}
    return sorted({i for (i, k), (t, d, lines) in decays.items() if of.get((i, k)) != fit_inputs(t, d, lines)})

def spreads_to_read(px_cache, px_jobs, analysed_again):
    """Acquisitions whose per-pixel spread is not in the cache or was calibrated with another IRF than the present one. The rows of
    1.3.1 or earlier do not hold their IRF: there it is the acquisitions that `analyse` has fitted since (analysed_again: their
    __flim_fits.csv has the column other_solution). One whose maps could not be read (px_error) waits for --recompute-pixel-spread."""
    c = px_cache.reindex(columns=["item_id", "flim_channel", "px_irf_phase_rad", "px_irf_modulation", "px_error"])
    failed = set(c.loc[c["px_error"].notna(), "item_id"])
    of = {(i, int(k)): (a, m) for i, k, a, m in zip(c["item_id"], c["flim_channel"], c["px_irf_phase_rad"], c["px_irf_modulation"])}
    def other(i, r):
        was, now = of.get((i, int(r["channel"]))), (r["irf_phase_rad"], r["irf_modulation"])
        if was is None:
            return True
        return (np.isfinite(was).all() or i in analysed_again) and not np.allclose(was, now, rtol=0, atol=1e-6, equal_nan=True)
    return sorted({i for i, _, rows in px_jobs if i not in failed for _, r in rows.iterrows() if other(i, r)})


def of_another_source(px_cache, source_of: dict, lif_of: dict) -> set:
    """Acquisitions whose per-pixel spread was read from another state of the .lif than that of the present analysis (known issue 119): LAS X can make the
    phasor maps again while the decay, and so the IRF, stays the same. source_of: {item: SHA-256 of the .lif that was analysed}. The rows of an earlier
    version do not say it: they are read again once, while the .lif (lif_of) is there."""
    c = px_cache.reindex(columns=["item_id", "px_source_sha256"]).drop_duplicates("item_id")
    was = {i: s if isinstance(s, str) else "" for i, s in zip(c["item_id"], c["px_source_sha256"])}
    return {i for i, now in source_of.items() if now and i in was and was[i] != now and (was[i] or os.path.exists(lif_of[i]))}


def analysed_source(path) -> str:
    """The SHA-256 of the source files that <base>__analysis.json names; "" when it is not there or holds none."""
    try:
        with open(path, encoding="utf-8") as fh:
            return " ".join(sorted(v for v in json.load(fh)["inputs"]["source_sha256"].values() if v))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return ""


LINE_COLUMNS = ["item_id", "flim_channel", "detector", "band", "intensity_channel_index", "is_expected_channel", "acq_date", "objective",
                "treatment", "is_baseline_reference", "assessability", "excitation_config", "line_nm", "line_pct", "pulse", "line_assignment",
                "photons", "photon_share", "n_exp", "taus_ns", "photon_fractions", "tau_int_ns", "tau_amp_ns", "g", "s", "f_subbin", "chi2_red",
                "model", "usable", "minor_pulse", "caveat"]                                    # flim_pulse_resolved_per_line.csv


GROUP_COLUMNS = ["baseline_id", "layer", "detector", "band_nm", "excitation", "objective", "scope", "acq_dates", "n_used", "members", "status"]   # flim_baseline_groups.csv
TEST_COLUMNS = ["layer", "detector", "band_nm", "excitation", "objective", "comparison", "n_a", "n_b", "testable", "conclusion"]                    # flim_baseline_pooling_tests.csv


def has_rows(path) -> bool:
    """Whether a table is there and holds more than its first line."""
    if not os.path.exists(path):
        return False
    with open(path, encoding="utf-8-sig", errors="replace") as fh:
        return sum(1 for line in fh if line.strip() and not line.startswith("#")) > 1


def write_empty_tables(out_dir, keep=False) -> list:
    """The tables of a study without a FLIM image: the columns that the later steps read, and no row. keep: a table that is there stays.
    Returns the names of the tables that were written."""
    os.makedirs(out_dir, exist_ok=True)
    item = ["item_id", "session_folder", "acq_date", "image_name", "treatment"]
    compared = ["item_id", "treatment", "acq_date", "detector", "band", "layer", "excitation", "excitation_config", "baseline_id", "baseline_match",
                "baseline_n", "tau_ns", "g", "s", "mahalanobis_d", "d_crit_95", "phasor_p", "phasor_outside_95", "status"]
    tables = {"flim_evidence_per_channel.csv": item + ["reference_class", "unit_role", "assessability", "control_tier", "is_baseline_reference", "flim_channel",
                                                       "detector", "intensity_channel_index", "band", "objective", "excitation_lines", "excitation_config",
                                                       "is_expected_channel", "n_photons_decay", "decay_file", "p2_status", "p2_chi2_red", "value_caveat"],
              "flim_pulse_resolved_per_line.csv": LINE_COLUMNS,
              "flim_pulse_order_summary.csv": ["excitation_config", "detector", "line_nm", "n_acquisitions_with_this_dominant_line"],
              "flim_baseline_groups.csv": GROUP_COLUMNS,
              "flim_baseline_pooling_tests.csv": TEST_COLUMNS,
              "flim_shift_vs_baseline.csv": compared + ["intensity_channel_index", "combo_n_baselines", "combo_shifted", "combo_phasor_p_max"],
              "flim_baseline_leave_one_out.csv": [c for c in compared if c != "treatment"],
              "flim_flags.csv": item + ["flim_role", "flim_flag", "flag_reason", "part_a_class", "reference_class", "control_tier", "excitation_config", "objective", *FLUO_COLS],
              "flim_flags_sensitivity.csv": ["item_id", "treatment", "flim_role", "flag_differs_between_settings"]}
    new = [n for n in tables if not (keep and os.path.exists(os.path.join(out_dir, n)))]
    for n in new:
        write_csv(pd.DataFrame(columns=tables[n]), os.path.join(out_dir, n), "no row: the study has no FLIM image (table 04, column flim)")
    return new


def several_flim_images(folder, name, names) -> list:
    """The file names of the FLIM images of one acquisition that `analyse` kept apart because it has several
    (lmproc.analysis.flim_stems: <name>__<FLIM image>), when none has the name of the acquisition. names: the
    acquisitions of the study, of which one can be called <name>__something itself."""
    end = "__flim_summary.json"
    if not os.path.isdir(folder) or os.path.exists(os.path.join(folder, name + end)):
        return []
    stems = sorted(f[:-len(end)] for f in os.listdir(folder) if f.endswith(end) and f.startswith(name + "__"))
    return [x for x in stems if not any(x == n or x.startswith(n + "__") for n in names if n.startswith(name + "__"))]


def channel_of_detectors(summary, *tables) -> dict:
    """{detector: FLIM channel} for HyD NDD 1 to 3. The number of a FLIM channel counts the detectors that were in use: with NDD 1 switched off,
    channel 1 is NDD 2. `analyse` writes the name of the detector beside each channel (__flim_summary.json, __flim_fits.csv, __flim_phasor.csv).
    Up to 1.4.2 channel k was taken for NDD k (known issue 574); so it is where no name is recorded. A detector that the file does not have
    gets a number that no channel has, also not one of another detector (HyD NDD 4, HyD S 1)."""
    dets, named = [f"HyD NDD {k}" for k in (1, 2, 3)], {}
    known = lambda d: isinstance(d, str) and d.strip() != ""
    for c, d in ((summary or {}).get("channels") or {}).items():
        if isinstance(d, dict) and known(d.get("detector")):
            named[int(c) + 1] = d["detector"]
    for t in tables:
        if t is not None and {"channel", "detector"} <= set(t.columns):
            named.update({int(c): d for c, d in zip(t["channel"], t["detector"]) if known(d)})
    if not named:
        return {d: k for k, d in enumerate(dets, 1)}
    of = {d: c for c, d in sorted(named.items(), reverse=True)}
    free = iter(range(max(named) + 1, max(named) + 4))
    return {d: of[d] if d in of else next(free) for d in dets}


def other_time_axis(summary) -> str:
    """What the FLIM data of an image say against the pulse rate and the bin width of the configuration ("" when nothing). The photons of a
    pulse are computed with the bin width: with bins of twice the width they are twice too many (known issue 575)."""
    out = []
    for key, unit, factor, now, name in (("frequency_hz", "MHz", 1e-6, REP_RATE_MHZ, "flim.rep_rate_mhz"), ("tcspc_resolution_s", "ns", 1e9, BIN_NS, "flim.tcspc_bin_ns")):
        try:
            of_file = float((summary or {}).get(key)) * factor
        except (TypeError, ValueError):
            continue
        if np.isfinite(of_file) and of_file > 0 and abs(of_file / now - 1) > 0.01:
            out.append(f"{of_file:.5g} {unit} in the file, {name} is {now:.5g}")
    return "; ".join(out)


def step_evidence(qc_dir, out_dir, refit=False, recompute_px=False):
    ca, st, flim = load_phase1(qc_dir)
    log(f"[evidence] FLIM acquisitions in 04_control_assignment.csv: {len(flim)}")
    cache_fit = os.path.join(out_dir, "_cache_two_pulse_fits.csv")
    cache_px = os.path.join(out_dir, "_cache_perpixel_phasor_spread.csv")
    changed = _prov.changed_since_listed([cache_fit, cache_px], out_dir)          # its values would go into the tables
    for c in changed:
        log(f"[evidence] WARNING: {c} is not as the last run manifest lists it: it is not used, and computed again")
    fit_cache = read_cache(cache_fit) if (os.path.exists(cache_fit) and not refit and cache_fit not in changed) else None
    px_cache = read_cache(cache_px) if (os.path.exists(cache_px) and not recompute_px and cache_px not in changed) else None

    copies = copied_references(ca, flim)
    rows, decays, px_jobs, sources, analysed_again, phasors, other_axis, many_lines = [], {}, [], {}, set(), set(), [], []
    for _, it in flim.iterrows():
        base = os.path.join(it["analysis_dir"], it["image_name"])
        several = several_flim_images(it["analysis_dir"], it["image_name"], set(flim["image_name"]))
        if several:
            log(f"[evidence] WARNING: {it['item_id']} has {len(several)} FLIM images ({', '.join(several)}). A row of table 04 stands for one: none of them "
                "is read, and its rows have no lifetime. Take their values from the files of `analyse`")
        fits = _read_opt(base + "__flim_fits.csv")
        phas = _read_opt(base + "__flim_phasor.csv")
        sw = _read_opt(base + "__spectral_windows.csv")
        ms = _read_opt(base + "__flim_lasx_mapstats.csv")
        lp = _read_opt(base + "__flim_lasx_fitparams.csv")
        summ = json.load(open(base + "__flim_summary.json", encoding="utf-8")) if os.path.exists(base + "__flim_summary.json") else None
        s_it = st[st["item_id"] == it["item_id"]]
        expected = parse_expected(it["expected_channels"])
        phasors.update((it["item_id"], int(c)) for c in ([] if phas is None else phas["channel"]))
        if summ is not None and phas is not None:
            sources[it["item_id"]] = base + "__analysis.json"
            px_jobs.append((it["item_id"], summ, phas[phas["what"].str.startswith("summed")]))
        if why := other_time_axis(summ):
            if marked_not_assessable(it["assessability"]):          # its values enter no flag and no limit
                log(f"[evidence] WARNING: {it['item_id']} has another pulse rate or bin width than the configuration ({why}): its photon numbers and pulse fits are wrong. "
                    "Table 04 marks it as not assessable, so no flag uses them")
            else:
                other_axis.append(f"{it['item_id']} ({why})")
        of_detector = channel_of_detectors(summ, fits, phas)
        for det, k in of_detector.items():
            r = dict(item_id=it["item_id"], session_folder=it["session_folder"], image_name=it["image_name"],
                     treatment=it["treatment"], reference_class=it["reference_class"], unit_role=it["unit_role"],
                     assessability=it["assessability"], control_tier=it["control_tier"],
                     # a copy of a reference is no further reference (since 1.4.1): it would count twice in n and in the limits
                     is_baseline_reference=it["reference_class"] in REFERENCE_CLASSES and it["item_id"] not in copies,
                     flim_no_stored_decay=bool(it["flim_no_stored_decay"]),
                     flim_channel=k, lasx_channel_index=k - 1, detector=det)
            # ---- channel mapping: FLIM channel k <-> detector name <-> intensity channel of the OME-TIFF
            srow = s_it[s_it["detector"] == det]
            if len(srow) == 1:
                srow = srow.iloc[0]
                ex = parse_excitation(srow["excitation"])
                if ex.get("several"):
                    many_lines.append(f"{it['item_id']} {det} ({ex['several']})")
                r.update(acq_date=srow["acq_date"], intensity_channel_index=int(srow["channel"]),
                         intensity_channel_name=srow["name"], em_class=srow["em_class"],
                         band_begin_nm=srow["band_begin_nm"], band_end_nm=srow["band_end_nm"],
                         band=band_label(srow["band_begin_nm"], srow["band_end_nm"]),
                         band_confidence=srow["band_confidence"], gain=srow["gain"], objective=srow["objective"],
                         excitation_lines=ex["lines"], excitation_config=ex["config"],
                         ex_fixed_1045_pct=ex["fixed_pct"], ex_tunable_nm=ex["tunable_nm"], ex_tunable_pct=ex["tunable_pct"],
                         zoom=srow["Zoom"], pixel_dwell_s=srow["PixelDwellTime"], frame_average=srow["FrameAverage"],
                         line_accumulation=srow["Line_Accumulation"])
            else:
                ex = dict(fixed_nm=None, tunable_nm=None, lines="unknown", config="unknown")
                r.update(intensity_channel_index=np.nan, band="unknown", excitation_lines="unknown", excitation_config="unknown")
            r["channel_mapping_method"] = (f"detector name: lmproc FLIM channel {k} and LAS X fit channel {k - 1} "
                                           f"are those of detector '{det}'; intensity channel = the row of 03_acquisition_settings "
                                           f"with detector '{det}' (name '<detector> Intensity')")
            r["is_expected_channel"] = bool(r.get("intensity_channel_index") in expected)
            # cross-check band and excitation against __spectral_windows.csv
            xc = "spectral_windows.csv missing"
            if sw is not None:
                fl = sw[(sw["record"] == "detection_band") & (sw["role"] == "FL") & (sw["detector"] == det)]
                exl = sw[sw["record"] == "excitation_line"]
                ok_band = len(fl) == 1 and abs(fl.iloc[0]["band_begin_nm"] - r.get("band_begin_nm", np.nan)) < 0.01 \
                    and abs(fl.iloc[0]["band_end_nm"] - r.get("band_end_nm", np.nan)) < 0.01 \
                    and int(fl.iloc[0]["channel"]) == r.get("intensity_channel_index")
                sw_lines = "+".join(str(int(round(w))) for w in sorted(exl["wavelength_nm"], key=lambda w: (abs(w - 1045) > 0.5, w)))
                ok_ex = sw_lines == r.get("excitation_lines")
                xc = "agree" if (ok_band and ok_ex) else f"DISAGREE (band ok={ok_band}, excitation ok={ok_ex}: {sw_lines})"
            r["settings_vs_spectral_windows"] = xc
            # ---- lmproc own fit of the whole-image decay (selected reconvolution model + selected tail fit)
            sel = tail = None
            if fits is not None:
                if "other_solution" in fits.columns:
                    analysed_again.add(it["item_id"])
                a = fits[(fits["channel"] == k) & (fits["fit_type"] == "reconvolution") & (fits["selected"] == True)]
                b = fits[(fits["channel"] == k) & (fits["fit_type"] == "tail") & (fits["selected"] == True)]
                sel = a.iloc[0] if len(a) == 1 else None
                tail = b.iloc[0] if len(b) == 1 else None
            if sel is not None:
                chi = float(sel["chi2_red"])
                sub = isinstance(sel["resolution_flag"], str) and sel["resolution_flag"].startswith("unresolved")
                r.update(n_photons_decay=float(sel["n_photons"]), own_model=sel["model"], own_irf_type=sel["irf_model"],
                         own_n_exp=int(sel["n_exp"]), own_chi2_red=chi, own_fit_poor=not (CHI2_OK[0] <= chi <= CHI2_OK[1]) or str(sel["quality"]).startswith("poor"),
                         own_fit_quality=sel["quality"], own_tau_int_ns=float(sel["tau_int_ns"]),
                         own_tau_int_se_sys=_num(sel, "tau_int_ns_se_sys"), own_tau_amp_ns=float(sel["tau_amp_ns"]),
                         own_tau_amp_se_sys=_num(sel, "tau_amp_ns_se_sys"), own_tau_amp_status=sel["tau_amp_status"],
                         own_subbin_flag=bool(sub), own_subbin_detail=sel["resolution_flag"],
                         own_satellite_in_model=bool(sel["satellite"]), own_r_satellite=_num(sel, "r_satellite"),
                         own_satellite_delay_ns=_num(sel, "t1_ns") - _num(sel, "t0_ns"), own_irf_fwhm_ns=_num(sel, "irf_fwhm_ns"),
                         own_headline=sel["headline_lifetime"])
            else:
                r.update(own_model=f"none ({len(several)} FLIM images in one acquisition, none read)" if several else "none (no selected reconvolution fit)",
                         own_fit_quality="no fit")
            if tail is not None:
                r.update(tail_model=tail["model"], tail_chi2_red=float(tail["chi2_red"]), tail_tau_int_ns=float(tail["tau_int_ns"]),
                         tail_tau_amp_ns=float(tail["tau_amp_ns"]), tail_quality=tail["quality"], tail_window=tail["tail_window"])
            if summ is not None:
                chs = summ.get("channels", {}).get(str(k - 1), {})
                r["lmproc_satellite_note"] = re.split(r" (?:HYPOTHESIS|NOTE)\b", str(chs.get("satellite_hypothesis", "")))[0].strip()
                r["lmproc_channel_skipped"] = str(chs.get("skipped", ""))
            # ---- IRF-calibrated phasor (lmproc): whole-image summed decay and per-pixel photon-weighted mean
            if phas is not None:
                a = phas[(phas["channel"] == k) & phas["what"].str.startswith("summed")]
                b = phas[(phas["channel"] == k) & phas["what"].str.startswith("per-pixel")]
                if len(a) == 1:
                    a = a.iloc[0]
                    ok = np.isfinite(a["G"]) and abs(a["G"]) < 2 and abs(a["S"]) < 2
                    r.update(ph_G=float(a["G"]) if ok else np.nan, ph_S=float(a["S"]) if ok else np.nan,
                             ph_tau_phase_ns=float(a["tau_phase_ns"]) if ok else np.nan,
                             ph_tau_mod_ns=float(a["tau_modulation_ns"]) if ok else np.nan,
                             ph_n_photons=float(a["n_photons"]), ph_irf_phase_rad=float(a["irf_phase_rad"]),
                             ph_irf_modulation=float(a["irf_modulation"]), ph_calibration=a["calibration"],
                             ph_valid=bool(ok))
                    r.setdefault("n_photons_decay", float(a["n_photons"]))
                    if not ok:
                        r["ph_note"] = f"stored summed-decay phasor not finite/plausible (G={a['G']:.3g}, S={a['S']:.3g}); set to NA"
                if len(b) == 1:
                    b = b.iloc[0]
                    r.update(ph_px_G=float(b["G"]), ph_px_S=float(b["S"]), ph_px_n_pixels=b["n_pixels"],
                             ph_px_n_photons=float(b["n_photons"]))
            # ---- LAS X values: per-pixel map statistics and the whole-image LAS X fit
            if ms is not None:
                for mp, pre in (("FlimMeanDecayTime", "lasx_meantau"), ("Fast Flim", "fastflim")):
                    a = ms[(ms["channel"] == k) & (ms["map"] == mp)]
                    if len(a) == 1 and a.iloc[0]["n_pixels"] > 0:
                        a = a.iloc[0]
                        r.update({f"{pre}_pw_mean_ns": float(a["photon_weighted_mean"]), f"{pre}_pw_median_ns": float(a["photon_weighted_median"]),
                                  f"{pre}_pw_p5_ns": float(a["photon_weighted_p5"]), f"{pre}_pw_p95_ns": float(a["photon_weighted_p95"]),
                                  f"{pre}_n_pixels": int(a["n_pixels"]), f"{pre}_n_photons": float(a["n_photons"])})
            if lp is not None:
                a = lp[lp["channel"] == k - 1]
                for c in ("region_index", "stack_plane_index"):      # -1: the whole image. The fit of a region or a plane is not that of the image (known issue 627)
                    if c in a: a = a[pd.to_numeric(a[c], errors="coerce").fillna(-1) == -1]
                def _val(name):
                    v = a[a["parameter"].str.startswith(name)]["value"]
                    return float(v.iloc[0]) * 1e9 if len(v) and np.isfinite(v.iloc[0]) else np.nan
                if len(a):
                    r.update(lasx_fit_tau_amp_ns=_val("tau_amp"), lasx_fit_tau_int_ns=_val("tau_int"),
                             lasx_fit_meandecaytime_ns=_val("FlimMeanDecayTime"),
                             lasx_fit_chi2=float(a["lasx_chi2"].iloc[0]), lasx_fit_n_components=int(a["n_components"].iloc[0]),
                             lasx_fit_model=a["model"].iloc[0])
            r["lasx_note"] = ("LAS X mean lifetime is amplitude-weighted; LAS X fitted one global multi-exponential per "
                              "channel (per-pixel maps hold global taus); LAS X chi2 is its own statistic")
            if not np.isfinite(r.get("lasx_fit_tau_amp_ns", np.nan)) and not np.isfinite(r.get("lasx_meantau_pw_mean_ns", np.nan)):
                r["lasx_note"] = "no LAS X lifetime value stored for this channel (fit parameters empty/default, maps empty)"
            # ---- stored decay for the pulse-resolved fit
            dpath = base + f"__flim_fit_ch{k}.csv"
            if os.path.exists(dpath):
                dd = _decay_table(dpath)
                step = np.median(np.diff(dd["t_ns"].to_numpy(float))) if len(dd) > 1 else np.nan
                if step > 0 and abs(step / BIN_NS - 1) > 0.01 and not other_time_axis(summ) and not marked_not_assessable(it["assessability"]):
                    other_axis.append(f"{it['item_id']} (bins of {step:.5g} ns in {os.path.basename(dpath)}, flim.tcspc_bin_ns is {BIN_NS:.5g})")
                decays[(it["item_id"], k)] = (dd["t_ns"].to_numpy(float), dd["counts"].to_numpy(float), fit_lines(ex))
                r["decay_file"] = os.path.basename(dpath)
            rows.append(r)
    if other_axis:
        raise SystemExit(f"flim-flags: refused: {len(other_axis)} FLIM image(s) have another pulse rate or bin width than the configuration, so their photon numbers "
                         f"and fits would be wrong: {'; '.join(other_axis[:6])}{'; ...' if len(other_axis) > 6 else ''}. Set these two values in the section flim of "
                         "the configuration (--config). Images with different values need a QC folder each")
    if many_lines:
        log(f"[evidence] WARNING: {len(many_lines)} channel(s) have more than one laser line beside 1045 nm in table 03: {'; '.join(many_lines[:6])}"
            f"{'; ...' if len(many_lines) > 6 else ''}. This step can tell a pulse of 1045 nm and one other apart, no more: the line is treated as not recorded")
    ev = pd.DataFrame(rows)
    # A value that no row holds (no __flim_fits.csv, no LAS X map statistics or no phasor table anywhere in the run)
    # is a column of NA, never an absent column: baseline, shift and reference read these columns by name, and in
    # 1.1.0 stopped with a KeyError. Each such row already says why (own_fit_quality 'no fit', lasx_note).
    absent = [c_ for c_ in W_METRICS + ("ph_G", "ph_S") if c_ not in ev.columns]
    for c_ in absent:
        ev[c_] = np.nan
    if absent:
        log(f"[evidence] no row holds a value for {', '.join(absent)}: columns written as NA")
    if "decay_file" not in ev.columns:                         # no acquisition has a stored decay: the later steps read this column too
        ev["decay_file"] = np.nan
    log(f"[evidence] rows (acquisition x detector): {len(ev)}; stored decays found: {len(decays)}")

    # A cache that was made of the results of an earlier `analyse` gave their values to the tables, without a message.
    other = fits_of_other_decays(fit_cache, decays) if fit_cache is not None else []
    if other:
        log(f"[evidence] {len(other)} acquisition(s) are not in the cached fits, or were fitted there from another decay, other laser "
            f"lines or other settings, or by version 1.3.1 or earlier, which does not say from what (for example {other[0]}): all "
            "decays are fitted again. After the step evidence alone, run baseline, shift and flags too (the step all runs them)")
        fit_cache = None
    if fit_cache is not None and len(fit_cache):                 # rows of decays that are there no more
        there = [(i, int(k)) in decays for i, k in zip(fit_cache["item_id"], fit_cache["flim_channel"])]
        if not all(there):
            log(f"[evidence] {len(there) - sum(there)} cached fit(s) have no stored decay any more: not used")
            fit_cache = fit_cache[there]
    if px_cache is not None and len(px_cache):
        items = {i for i, _ in phasors}
        there = [i in items if int(k) == 0 else (i, int(k)) in phasors for i, k in zip(px_cache["item_id"], px_cache["flim_channel"])]
        if not all(there):
            log(f"[evidence] {len(there) - sum(there)} cached per-pixel spread(s) have no phasor any more: not used")
            px_cache = px_cache[there]
    to_read = {i for i, _, _ in px_jobs} if px_cache is None else set(spreads_to_read(px_cache, px_jobs, analysed_again))
    if px_cache is not None:             # up to 1.4.0 only the first plane of a stack was read, and the cache does not say so
        c = px_cache.reindex(columns=["item_id", "px_planes", "px_n_pixels_recomputed", "px_note"])
        first_plane = set(c.loc[c["px_planes"].isna() & c["px_n_pixels_recomputed"].notna(), "item_id"]) - to_read
        # its words for the maps of several detectors with several planes, which it did not use at all
        not_used = set(c.loc[c["px_note"].astype(str).str.contains("is not in the LAS X phasor map stack (shape", regex=False), "item_id"])
        there = {i for i, summ, _ in px_jobs if i in first_plane | not_used and os.path.exists(str(summ.get("lif_path")))}
        to_read |= there
        if first_plane - there:
            log(f"[evidence] WARNING: the per-pixel spread of {len(first_plane - there)} acquisition(s) is from version 1.4.0 or earlier, which used "
                f"only the first plane of a z-stack of one detector, and the .lif is not there to read it again (for example {min(first_plane - there)})")
    source_of = {i: analysed_source(sources[i]) for i, _, _ in px_jobs}
    if px_cache is not None:
        maps = of_another_source(px_cache, source_of, {i: str(summ.get("lif_path")) for i, summ, _ in px_jobs}) - to_read
        if maps:
            log(f"[evidence] the per-pixel spread of {len(maps)} acquisition(s) can be that of earlier phasor maps, because the .lif was changed since "
                f"or the cache does not say which one it was (for example {min(maps)}): they are read again")
        to_read_for_irf, to_read = to_read, to_read | maps
    if px_cache is not None and to_read_for_irf:
        log(f"[evidence] {len(to_read_for_irf)} acquisition(s) are not in the cache of the per-pixel spread, or have, or can have, another IRF "
            f"or number of planes there (for example {min(to_read_for_irf)}): they are read again")

    # ---- pulse-resolved two-pulse fits (cached)
    if fit_cache is None:
        keys = sorted(decays)
        log(f"[evidence] fitting {len(keys)} stored decays with the pulse-resolved model ...")
        res = fit_all_decays(decays)
        fit_cache = pd.DataFrame([dict(r, p2_inputs_sha256=fit_inputs(*decays[(r["item_id"], r["flim_channel"])])) for r in res],
                                 columns=None if res else ["item_id", "flim_channel", "p2_status", "p2_chi2_red", "p2_inputs_sha256"])
        write_csv(fit_cache, cache_fit, "cache of the pulse-resolved fits of the LAS X-stored whole-image decays (pulse A leads, pulse B lags)")
    else:
        log(f"[evidence] using cached pulse-resolved fits: {cache_fit}")
        _prov.note_kept(cache_fit)
    ev = ev.merge(fit_cache.drop(columns="p2_inputs_sha256", errors="ignore").astype({"flim_channel": int}), on=["item_id", "flim_channel"], how="left")

    # ---- per-pixel phasor spread from the LAS X maps (cached)
    if px_cache is None or to_read:
        jobs = [j for j in px_jobs if j[0] in to_read]
        log(f"[evidence] reading per-pixel LAS X phasor maps of {len(jobs)} acquisitions (read-only) ...")
        res = []
        for item_id, summ, prow in jobs:
            irf = {int(c): dict(px_irf_phase_rad=float(a), px_irf_modulation=float(m))
                   for c, a, m in zip(prow["channel"], prow["irf_phase_rad"], prow["irf_modulation"])}
            try:
                d = perpixel_spread(summ, prow)
            except Exception as e:                      # never fail silently: record the reason
                d = {}
                res.append(dict(item_id=item_id, flim_channel=0, px_error=f"{type(e).__name__}: {e}"))
            for ch, v in d.items():
                v.update(item_id=item_id, flim_channel=ch, **irf[ch]); res.append(v)
        for v in res:
            v["px_source_sha256"] = source_of[v["item_id"]]
        kept = [] if px_cache is None else [px_cache[~px_cache["item_id"].isin(to_read)]]
        px_cache = pd.concat([*kept, pd.DataFrame(res, columns=None if res else ["item_id", "flim_channel"])], ignore_index=True)
        for c_ in ("px_irf_phase_rad", "px_irf_modulation"):      # also where no map could be used: shows the version
            if c_ not in px_cache.columns:
                px_cache[c_] = np.nan
        write_csv(px_cache, cache_px, "cache of the per-pixel calibrated phasor centroid and spread (photon-weighted)")
    else:
        log(f"[evidence] using cached per-pixel phasor spread: {cache_px}")
        _prov.note_kept(cache_px)
    # read errors of the per-pixel maps (rows flim_channel 0 with px_error) stay visible: column ph_px_error of every
    # channel row of the acquisition, a clause of value_caveat, and exit code 1 of the step (see main)
    px_err = (px_cache.loc[px_cache["px_error"].notna(), ["item_id", "px_error"]].drop_duplicates("item_id")
              if "px_error" in px_cache.columns else None)
    px_cache = px_cache[px_cache["flim_channel"] > 0].drop(columns=[c for c in ("px_error", "px_irf_phase_rad", "px_irf_modulation", "px_source_sha256")
                                                                    if c in px_cache.columns]).astype({"flim_channel": int})
    ev = ev.merge(px_cache.rename(columns={c: "ph_" + c for c in px_cache.columns if c.startswith("px_")}),
                  on=["item_id", "flim_channel"], how="left")
    if px_err is not None and len(px_err):
        ev = ev.merge(px_err.rename(columns={"px_error": "ph_px_error"}), on="item_id", how="left")
        log(f"[evidence] per-pixel phasor maps NOT read for {len(px_err)} acquisition(s) (ph_px_error; cached in "
            f"{os.path.basename(cache_px)}; re-run with --recompute-pixel-spread to retry): "
            + "; ".join(f"{i}: {e}" for i, e in zip(px_err["item_id"], px_err["px_error"])))

    # ---- assign pulses to excitation lines; build the long per-line table
    long_rows = []
    for i, r in ev.iterrows():
        dual = r["excitation_lines"].count("+") == 1
        unrecorded = r["excitation_lines"] == "unknown"      # no line recorded in table 03: no attribution to a laser
        tot = r.get("p2_photons_hist", np.nan)
        for pre in ("pA", "pB"):
            if f"{pre}_photons" not in ev.columns or not np.isfinite(r.get(f"{pre}_photons", np.nan)):
                continue
            if unrecorded:
                nm, pct = np.nan, np.nan
                how = ("not assigned: no excitation line recorded (table 03 excitation missing or not a JSON list of "
                       "lines, or no single row of table 03 for this detector)")
            elif dual:
                nm, pct = (1045, r["ex_fixed_1045_pct"]) if pre == "pA" else (r["ex_tunable_nm"], r["ex_tunable_pct"])
                how = "dual-line acquisition: leading pulse = 1045 nm, lagging pulse = tunable line (inferred)"
            else:
                nm, pct = ((r["ex_tunable_nm"], r["ex_tunable_pct"]) if pd.notna(r["ex_tunable_nm"])
                           else (1045, r["ex_fixed_1045_pct"]))
                how = "single-line acquisition: the only pulse = the recorded line"
            usable = (r[f"{pre}_photons"] >= MIN_PHOTONS) and not bool(r[f"{pre}_at_bound"]) and not unrecorded
            cav = [EXCITATION_NOT_RECORDED] if unrecorded else []
            if r[f"{pre}_photons"] < MIN_PHOTONS: cav.append(f"not assessable: pulse photons {r[f'{pre}_photons']:.0f} < {MIN_PHOTONS}")
            if bool(r[f"{pre}_at_bound"]): cav.append("unreliable: a component sits at a lifetime bound")
            if not (CHI2_OK[0] <= r["p2_chi2_red"] <= CHI2_OK[1]): cav.append(f"POOR FIT chi2_red {r['p2_chi2_red']:.3g}")
            minor = bool(r[f"{pre}_frac"] < MINOR_PULSE_FRAC)
            if minor: cav.append(f"minor pulse ({100 * r[f'{pre}_frac']:.2f} % of channel photons): comparable only with the identical excitation configuration")
            if r[f"{pre}_f_subbin"] > 0: cav.append(f"sub-bin component (tau < {SUBBIN_NS:.4f} ns) carries {100 * r[f'{pre}_f_subbin']:.1f} % of pulse photons")
            long_rows.append(dict(item_id=r["item_id"], flim_channel=r["flim_channel"], detector=r["detector"], band=r["band"],
                                  intensity_channel_index=r["intensity_channel_index"], is_expected_channel=r["is_expected_channel"],
                                  acq_date=r["acq_date"], objective=r["objective"], treatment=r["treatment"],
                                  is_baseline_reference=r["is_baseline_reference"], assessability=r["assessability"],
                                  excitation_config=r["excitation_config"], line_nm=np.nan if unrecorded else int(nm),
                                  line_pct=float(pct), pulse=pre,
                                  line_assignment=how, photons=r[f"{pre}_photons"], photon_share=r[f"{pre}_frac"],
                                  n_exp=int(r[f"{pre}_n_exp"]), taus_ns=r[f"{pre}_taus"], photon_fractions=r[f"{pre}_fractions"],
                                  tau_int_ns=r[f"{pre}_tau_int"], tau_amp_ns=r[f"{pre}_tau_amp"], g=r[f"{pre}_g"], s=r[f"{pre}_s"],
                                  f_subbin=r[f"{pre}_f_subbin"], chi2_red=r["p2_chi2_red"], model=r["p2_model"],
                                  usable=bool(usable), minor_pulse=minor, caveat="; ".join(cav) if cav else "fit ok"))
    pl = pd.DataFrame(long_rows, columns=None if long_rows else LINE_COLUMNS)
    # QC of the pulse-order rule: within one excitation configuration the same line should dominate a detector
    dom = pl.sort_values("photon_share", ascending=False).groupby(["item_id", "flim_channel"]).head(1)
    order = dom.groupby(["excitation_config", "detector", "line_nm"]).size().rename("n_acquisitions_with_this_dominant_line").reset_index()
    write_csv(order, os.path.join(out_dir, "flim_pulse_order_summary.csv"),
              "QC: which excitation line carries the dominant pulse, per excitation configuration x detector (should be one line per row group)")
    n_mixed = int((order.groupby(["excitation_config", "detector"]).size() > 1).sum())
    log(f"[evidence] pulse-order QC: {n_mixed} configuration x detector group(s) with more than one dominant line (see flim_pulse_order_summary.csv)")
    # wide copies of the per-line values in the evidence table
    for nm_lab, selr in (("x1045", pl["line_nm"] == 1045), ("xtun", pl["line_nm"].notna() & (pl["line_nm"] != 1045))):
        sub = pl[selr][["item_id", "flim_channel", "line_nm", "line_pct", "photons", "photon_share", "n_exp", "taus_ns",
                        "photon_fractions", "tau_int_ns", "tau_amp_ns", "g", "s", "f_subbin", "usable", "minor_pulse", "caveat"]]
        sub = sub.rename(columns={c: f"{nm_lab}_{c}" for c in sub.columns if c not in ("item_id", "flim_channel")})
        ev = ev.merge(sub, on=["item_id", "flim_channel"], how="left")
    ev = ev.drop(columns=[c for c in ev.columns if c.startswith(("pA_", "pB_")) or c in ("p2_params", "p2_nA", "p2_nB")])

    # ---- caveat carried on every value of the row
    def _cav(r):
        c = []
        if r["flim_no_stored_decay"] or not isinstance(r.get("decay_file"), str):
            c.append("NO STORED DECAY: no own fit, no phasor, no pulse-resolved fit")
        if isinstance(r.get("own_fit_quality"), str) and r["own_fit_quality"] not in ("ok", "no fit"):
            c.append(f"lmproc own fit {r['own_fit_quality'].upper() if r['own_fit_quality'].startswith('poor') else r['own_fit_quality']}")
        if r.get("own_subbin_flag") is True:
            c.append(f"lmproc own fit {r['own_subbin_detail']}; tau_amp {r['own_tau_amp_status']}")
        if r.get("own_satellite_in_model") is True:
            c.append(f"second pulse modelled by lmproc as 'satellite' (r = {r['own_r_satellite']:.3g} at +{r['own_satellite_delay_ns']:.2f} ns)")
        if np.isfinite(r.get("xtun_photons", np.nan)) and np.isfinite(r.get("x1045_photons", np.nan)):
            c.append(f"TWO EXCITATION PULSES in the stored decay (1045 nm share {r['x1045_photon_share']:.3f}, "
                     f"{int(r['xtun_line_nm'])} nm share {r['xtun_photon_share']:.3f}): whole-histogram values "
                     "(own fit, LAS X, fast-FLIM, phasor) mix both excitation lines")
        if isinstance(r.get("p2_status"), str) and r["p2_status"] == "fitted" and not (CHI2_OK[0] <= r["p2_chi2_red"] <= CHI2_OK[1]):
            c.append(f"pulse-resolved fit POOR (chi2_red {r['p2_chi2_red']:.3g})")
        if isinstance(r.get("ph_note"), str):
            c.append(r["ph_note"])
        if isinstance(r.get("ph_px_error"), str):
            c.append(f"per-pixel phasor maps not read ({r['ph_px_error']}): no per-pixel spread")
        if isinstance(r.get("ph_px_note"), str):
            c.append(r["ph_px_note"])
        if r.get("excitation_lines") == "unknown" and isinstance(r.get("decay_file"), str):
            c.append(EXCITATION_NOT_RECORDED + ": the pulses of the stored decay are not attributed to a laser line")
        if isinstance(r.get("assessability"), str) and r["assessability"] != "assessable":
            c.append(r["assessability"])
        c.append("whole-image decay: all structures in the field are mixed")
        return "; ".join(c)
    ev["value_caveat"] = ev.apply(_cav, axis=1)
    ev = ev.sort_values(["item_id", "flim_channel"]).reset_index(drop=True)
    write_csv(ev, os.path.join(out_dir, "flim_evidence_per_channel.csv"),
              "STEP 1: one row per FLIM acquisition x detector channel; lifetimes in ns; see docs/lmproc/qc/METHODS.md of ImProc, section 4")
    write_csv(pl.sort_values(["item_id", "flim_channel", "line_nm"]), os.path.join(out_dir, "flim_pulse_resolved_per_line.csv"),
              "STEP 1 (long form): pulse-resolved lifetime and model phasor per acquisition x detector x excitation line")
    log(f"[evidence] wrote flim_evidence_per_channel.csv ({len(ev)} rows) and flim_pulse_resolved_per_line.csv ({len(pl)} rows)")
    return ev, pl

# ----------------------------------------------------------------------------------------------
# statistics: dispersion units, prediction regions, permutation tests
# ----------------------------------------------------------------------------------------------
def t_prediction(x, vals):
    """Position of a new value x relative to a baseline sample: z = (x - mean)/SD (SD with n-1), and the
    two-sided p-value that x belongs to the same normal population (prediction interval, Student t, n-1 df)."""
    vals = np.asarray(vals, float); n = len(vals)
    if n < 2 or not np.isfinite(x):
        return dict(n=n, mean=np.nan, sd=np.nan, z=np.nan, p=np.nan)
    m = vals.mean(); sd = vals.std(ddof=1)
    if sd <= 0:
        return dict(n=n, mean=m, sd=sd, z=np.nan, p=np.nan)
    z = (x - m) / sd
    t = z / math.sqrt(1.0 + 1.0 / n)
    return dict(n=n, mean=float(m), sd=float(sd), z=float(z), p=float(2.0 * stats.t.sf(abs(t), n - 1)))

def hotelling_prediction(x, pts):
    """Position of a new phasor point x relative to a baseline cloud: Mahalanobis distance d (baseline
    covariance, n-1) and the p-value that x belongs to the same bivariate normal population
    (T2 = d^2 n/(n+1); T2 (n-2)/(2(n-1)) ~ F(2, n-2)).  d_crit = d at which p = ALPHA."""
    pts = np.asarray(pts, float); n = len(pts)
    out = dict(n=n, d=np.nan, T2=np.nan, p=np.nan, d_crit=np.nan)
    if n < 3 or not np.all(np.isfinite(x)):
        return out
    m = pts.mean(axis=0); S = np.cov(pts.T, ddof=1)
    if not np.isfinite(S).all() or np.linalg.det(S) <= 1e-18:
        return out
    dv = np.asarray(x, float) - m
    d2 = float(dv @ np.linalg.solve(S, dv))
    T2 = d2 * n / (n + 1.0)
    F = T2 * (n - 2.0) / (2.0 * (n - 1.0))
    fc = stats.f.ppf(1.0 - ALPHA, 2, n - 2)
    out.update(d=math.sqrt(d2), T2=T2, p=float(stats.f.sf(F, 2, n - 2)),
               d_crit=math.sqrt(fc * 2.0 * (n - 1.0) / (n - 2.0) * (n + 1.0) / n))
    return out

def _t2_two_sample(a, b):
    na, nb = len(a), len(b)
    if a.ndim == 1:
        va, vb = a.var(ddof=1), b.var(ddof=1)
        den = math.sqrt(va / na + vb / nb)
        return abs(a.mean() - b.mean()) / den if den > 0 else np.nan
    sp = ((na - 1) * np.cov(a.T, ddof=1) + (nb - 1) * np.cov(b.T, ddof=1)) / (na + nb - 2)
    if np.linalg.det(sp) <= 1e-18:
        return np.nan
    dv = a.mean(axis=0) - b.mean(axis=0)
    return float(na * nb / (na + nb) * dv @ np.linalg.solve(sp, dv))

def permutation_test(a, b):
    """Two-sample permutation test.  Statistic: Hotelling T2 (2-D input) or |Welch t| (1-D input).
    Exact enumeration of all splits when their number is <= PERM_MAX_EXACT, else seeded Monte Carlo."""
    a = np.asarray(a, float); b = np.asarray(b, float)
    na, nb = len(a), len(b)
    if na < 2 or nb < 2:
        return dict(stat=np.nan, p=np.nan, n_perm=0, kind="not testable (n < 2 in one set)")
    obs = _t2_two_sample(a, b)
    if not np.isfinite(obs):
        return dict(stat=np.nan, p=np.nan, n_perm=0, kind="not testable (degenerate dispersion)")
    allv = np.concatenate([a, b]); idx = np.arange(na + nb)
    n_split = math.comb(na + nb, na)
    if n_split <= PERM_MAX_EXACT:
        splits = itertools.combinations(idx, na); kind = "exact"
    else:
        if RNG_SEED is None:
            raise RuntimeError("flim.rng_seed is not set: the permutation test needs it for Monte Carlo sampling")
        rng = np.random.default_rng(RNG_SEED)
        splits = (rng.permutation(idx)[:na] for _ in range(20000)); kind = "Monte Carlo (20000)"
    ge = tot = 0
    for sidx in splits:
        m = np.zeros(na + nb, bool); m[list(sidx)] = True
        s = _t2_two_sample(allv[m], allv[~m])
        tot += 1
        if np.isfinite(s) and s >= obs - 1e-12:
            ge += 1
    p = (ge + (0 if kind == "exact" else 1)) / (tot + (0 if kind == "exact" else 1))
    return dict(stat=float(obs), p=float(p), n_perm=tot, kind=kind)

def smallest_p(na, nb):
    """The smallest p that permutation_test can give for groups of na and nb: one of all divisions, or two where the groups are of
    one size, because the mirror image of a division has the same statistic. 3 and 3: 2 of 20, so p is never below 0.1."""
    n_split = math.comb(na + nb, na)
    return (2 if na == nb else 1) / n_split if n_split <= PERM_MAX_EXACT else 1 / 20001

# ----------------------------------------------------------------------------------------------
# STEP 2 - autofluorescence baseline groups
# ----------------------------------------------------------------------------------------------
W_METRICS = ("own_tau_int_ns", "own_tau_amp_ns", "lasx_meantau_pw_mean_ns", "fastflim_pw_mean_ns")

NO_DATE = "acquisition date not recorded in table 03"

def without_date_or_objective(both):
    """The rows of references whose channel stands in table 03 without a date or an objective (a detector without a row there has neither, and is
    none of them)."""
    return both["is_baseline_reference"].map(_b) & both["intensity_channel_index"].notna() & (both["acq_date"].isna() | both["objective"].isna())

def _layer_tables(out_dir):
    """Two analysis layers in one common long format (columns: layer, key columns, tau, g, s, usable).
    layer P = pulse-resolved (per excitation line); layer W = whole histogram as stored by lmproc."""
    ev = read_csv(os.path.join(out_dir, "flim_evidence_per_channel.csv"))
    pl = read_csv(os.path.join(out_dir, "flim_pulse_resolved_per_line.csv"))
    p = pl.copy()
    p["layer"] = "P"
    p["excitation"] = [f"{int(v)} nm" if pd.notna(v) else "not recorded" for v in p["line_nm"]]   # no recorded line
    p["tau"] = p["tau_int_ns"]
    p["exclusion"] = np.where(p["usable"], "", p["caveat"])
    p["minor"] = p["minor_pulse"].astype(bool)
    w = ev.copy()
    w["layer"] = "W"
    w["excitation"] = w["excitation_config"]
    w["tau"] = w["own_tau_int_ns"]; w["g"] = w["ph_G"]; w["s"] = w["ph_S"]
    ok = (w["ph_valid"] == True) & np.isfinite(w["tau"]) & (w["n_photons_decay"] >= MIN_PHOTONS)
    w["usable"] = ok
    w["exclusion"] = np.where(ok, "", np.where(w["decay_file"].isna(), "no stored decay",
                              np.where(~(w["n_photons_decay"] >= MIN_PHOTONS), f"photons < {MIN_PHOTONS}",
                                       "no valid lmproc phasor/own fit")))
    w["caveat"] = w["value_caveat"]
    w["line_nm"] = np.nan; w["line_pct"] = np.nan; w["minor"] = False
    cols = ["layer", "item_id", "flim_channel", "detector", "band", "intensity_channel_index", "is_expected_channel",
            "acq_date", "objective", "treatment", "is_baseline_reference", "assessability", "excitation",
            "excitation_config", "line_nm", "line_pct", "tau", "g", "s", "usable", "minor", "exclusion", "caveat"]
    for m in W_METRICS:
        p[m] = np.nan
    both = pd.concat([p[cols + list(W_METRICS)], w[cols + list(W_METRICS)]], ignore_index=True)
    bad = both["assessability"] != "assessable"
    both.loc[bad & both["usable"], "exclusion"] = both.loc[bad & both["usable"], "assessability"]
    both.loc[bad, "usable"] = False
    # A reference without a date or objective belongs to no baseline, because a baseline is one of a date and an objective. Up to 1.4.2 groupby()
    # left it out without a word ("n < 3 usable acquisitions" beside four of them), and one missing date among others ended in a traceback (known issue 483)
    lost = without_date_or_objective(both)
    both.loc[lost & both["usable"], "exclusion"] = np.where(both.loc[lost & both["usable"], "acq_date"].isna(), NO_DATE, "objective not recorded in table 03")
    both.loc[lost, "usable"] = False
    return ev, pl, both

def _group_row(bid, layer, key, scope, sub, cand):
    """Summary of one baseline (sub = usable reference rows, cand = all candidate reference rows)."""
    n = len(sub)
    r = dict(baseline_id=bid, layer="pulse-resolved" if layer == "P" else "whole-histogram (lmproc)",
             detector=key[0], band_nm=key[1], excitation=key[2], objective=key[3], scope=scope,
             acq_dates=";".join(sorted(sub["acq_date"].astype(str).unique())),
             excitation_configs=" | ".join(sorted(sub["excitation_config"].unique())),
             n_reference_candidates=len(cand), n_used=n, n_excluded=len(cand) - n,
             excluded=" | ".join(f"{a}: {b if not u else 'minor pulse (photon share < %g %%)' % (100 * MINOR_PULSE_FRAC)}"
                                 for a, b, u in zip(cand["item_id"], cand["exclusion"], cand["usable"]) if a not in set(sub["item_id"])),
             members=";".join(sub["item_id"]),
             status="ok" if n >= MIN_N_BASELINE else f"n < {MIN_N_BASELINE}: dispersion not estimated")
    if n >= 1:
        r.update(g_mean=sub["g"].mean(), s_mean=sub["s"].mean(), tau_mean_ns=sub["tau"].mean(), tau_median_ns=sub["tau"].median(),
                 tau_min_ns=sub["tau"].min(), tau_max_ns=sub["tau"].max())
    if n >= 2:
        r.update(tau_sd_ns=sub["tau"].std(ddof=1))
    if n >= MIN_N_BASELINE:
        S = np.cov(sub[["g", "s"]].to_numpy().T, ddof=1)
        r.update(cov_gg=S[0, 0], cov_gs=S[0, 1], cov_ss=S[1, 1], sd_g=math.sqrt(S[0, 0]), sd_s=math.sqrt(S[1, 1]),
                 corr_gs=S[0, 1] / math.sqrt(S[0, 0] * S[1, 1]) if S[0, 0] > 0 and S[1, 1] > 0 else np.nan)
    r["tau_definition"] = ("intensity-weighted mean lifetime of the pulse (pulse-resolved fit)" if layer == "P"
                           else "lmproc own-fit intensity-weighted mean lifetime (whole histogram)")
    r["phasor_definition"] = (f"model phasor of the fitted pulse decay at {REP_RATE_MHZ:g} MHz (IRF-deconvolved)" if layer == "P"
                              else "lmproc IRF-calibrated phasor of the whole-image decay")
    if layer == "W":
        for m in W_METRICS[1:]:
            v = sub[m].dropna()
            r[f"{m}_mean"] = v.mean() if len(v) else np.nan
            r[f"{m}_sd"] = v.std(ddof=1) if len(v) >= 2 else np.nan
            r[f"{m}_n"] = len(v)
    return r

def _test_pair(a, b, label, key, layer, what):
    ph = permutation_test(a[["g", "s"]].to_numpy(), b[["g", "s"]].to_numpy())
    ta = permutation_test(a["tau"].to_numpy(), b["tau"].to_numpy())
    mwu = np.nan
    if len(a) >= 2 and len(b) >= 2:
        mwu = float(stats.mannwhitneyu(a["tau"], b["tau"], alternative="two-sided", method="exact").pvalue)
    enough = len(a) >= MIN_N_BASELINE and len(b) >= MIN_N_BASELINE and np.isfinite(ph["p"]) and np.isfinite(ta["p"])
    lowest = smallest_p(len(a), len(b))
    testable = enough and lowest < ALPHA          # a test that cannot find a difference does not show that there is none (known issue 338)
    agree = bool(testable and ph["p"] >= ALPHA and ta["p"] >= ALPHA)
    return dict(layer="pulse-resolved" if layer == "P" else "whole-histogram (lmproc)", detector=key[0], band_nm=key[1],
                excitation=key[2], objective=key[3], comparison=what, sets=label, n_a=len(a), n_b=len(b),
                members_a=";".join(a["item_id"]), members_b=";".join(b["item_id"]),
                phasor_statistic="two-sample Hotelling T2, permutation", phasor_T2=ph["stat"], phasor_p=ph["p"],
                phasor_permutations=f"{ph['kind']}, {ph['n_perm']} splits",
                tau_statistic="|Welch t| of the mean lifetime, permutation", tau_abs_t=ta["stat"], tau_p=ta["p"],
                tau_mean_a_ns=a["tau"].mean() if len(a) else np.nan, tau_mean_b_ns=b["tau"].mean() if len(b) else np.nan,
                g_mean_a=a["g"].mean() if len(a) else np.nan, s_mean_a=a["s"].mean() if len(a) else np.nan,
                g_mean_b=b["g"].mean() if len(b) else np.nan, s_mean_b=b["s"].mean() if len(b) else np.nan,
                tau_p_mann_whitney_exact=mwu,
                testable=bool(testable), agree_at_alpha=agree,
                conclusion=("agree (both p >= %.2f): pooling allowed" % ALPHA) if agree else
                ("DISAGREE (p < %.2f in phasor or lifetime): not pooled" % ALPHA) if testable else
                (f"not testable (with {len(a)} and {len(b)} references p cannot be below {lowest:.2g}, and the limit is {ALPHA:g}): not pooled")
                if enough else f"not testable (a set has n < {MIN_N_BASELINE} or degenerate dispersion): not pooled")

def build_baselines(both):
    """All baseline groups + pooling tests.  Returns (groups DataFrame, tests DataFrame, registry dict).
    (date, excitation configuration) subgroups keep every usable reference value; groups that mix
    configurations or dates use robust values only (minor pulses excluded, see MINOR_PULSE_FRAC)."""
    ref = both[both["is_baseline_reference"]]
    groups, tests, reg = [], [], {}
    minor_txt = f"minor pulses (share < {100 * MINOR_PULSE_FRAC:g} %) excluded"
    for (layer, det, band, exc, obj), cand in ref.groupby(["layer", "detector", "band", "excitation", "objective"], sort=True):
        key = (det, band, exc, obj)
        use = cand[cand["usable"]]
        rob = use[~use["minor"]]
        base_id = f"{layer}|{det}|{band} nm|{exc}"
        entry = dict(undated=cand.loc[cand["acq_date"].isna(), "item_id"].nunique(), sub={}, subr={}, date={}, pooled=None, pooled_allowed=False, date_cfg_agree={}, one_cfg=set())
        # (date, excitation configuration) subgroups
        for (date, cfg), s in use.groupby(["acq_date", "excitation_config"]):
            bid = f"{base_id}|{date}|{cfg}"
            c = cand[(cand["acq_date"] == date) & (cand["excitation_config"] == cfg)]
            groups.append(_group_row(bid, layer, key, "one date, one excitation configuration", s, c))
            entry["sub"][(date, cfg)] = (bid, s)
            sr = s[~s["minor"]]
            if len(sr) == len(s):
                entry["subr"][(date, cfg)] = (bid, s)
            elif len(sr):
                bid2 = bid + "|robust pulses only"
                groups.append(_group_row(bid2, layer, key, "one date, one excitation configuration; " + minor_txt, sr, c))
                entry["subr"][(date, cfg)] = (bid2, sr)
        # date level (configurations of one date together) + within-date configuration test
        for date, s in rob.groupby("acq_date"):
            cfgs = sorted(s["excitation_config"].unique())
            if len(cfgs) > 1:
                ok_all = True
                for ca_, cb_ in itertools.combinations(cfgs, 2):
                    tr = _test_pair(s[s["excitation_config"] == ca_], s[s["excitation_config"] == cb_],
                                    f"{date} {ca_}  versus  {date} {cb_}", key, layer, "same date, two excitation configurations")
                    tests.append(tr); ok_all &= tr["agree_at_alpha"]
                entry["date_cfg_agree"][date] = ok_all
                bid = f"{base_id}|{date}|all configurations"
                row = _group_row(bid, layer, key, "one date, excitation configurations together; " + minor_txt, s, cand[cand["acq_date"] == date])
                row["pooling_allowed"] = ok_all
                if not ok_all:
                    row["status"] = "NOT USED: configurations disagree or not testable (see flim_baseline_pooling_tests.csv)"
                groups.append(row)
                entry["date"][date] = (bid, s)
            else:
                entry["date_cfg_agree"][date] = True      # nothing to compare: choose_baselines says so
                entry["one_cfg"].add(date)
                entry["date"][date] = entry["subr"][(date, cfgs[0])]
        # across dates: every pair of dates (pooling test)
        cand_dates = sorted(cand["acq_date"].dropna().unique())
        if len(cand_dates) > 1:
            ok_all = True
            for da, db in itertools.combinations(cand_dates, 2):
                tr = _test_pair(rob[rob["acq_date"] == da], rob[rob["acq_date"] == db], f"{da}  versus  {db}", key, layer,
                                "two dates (pooling test; " + minor_txt + ")")
                tests.append(tr); ok_all &= tr["agree_at_alpha"]
            bid = f"{base_id}|all dates pooled"
            row = _group_row(bid, layer, key, "all dates pooled; " + minor_txt, rob, cand)
            row["pooling_allowed"] = bool(ok_all)
            if not ok_all:
                row["status"] = "NOT USED: dates disagree or not testable (see flim_baseline_pooling_tests.csv)"
            groups.append(row)
            entry["pooled"] = (bid, rob); entry["pooled_allowed"] = bool(ok_all)
        reg[(layer, det, band, exc, obj)] = entry
    # whole-histogram layer: the dates never share an excitation configuration, so they are never pooled;
    # the date-versus-date test is still reported (it shows how strongly the pulse mixture drives these values)
    w = ref[(ref["layer"] == "W") & ref["usable"]]
    for (det, band, obj), s in w.groupby(["detector", "band", "objective"], sort=True):
        for da, db in itertools.combinations(sorted(s["acq_date"].unique()), 2):
            tests.append(_test_pair(s[s["acq_date"] == da], s[s["acq_date"] == db], f"{da}  versus  {db}",
                                    (det, band, "all excitation configurations of the date", obj), "W",
                                    "two dates, whole-histogram values; excitation configurations differ between the dates (never pooled)"))
    return pd.DataFrame(groups), pd.DataFrame(tests), reg

def step_baseline(out_dir):
    ev, pl, both = _layer_tables(out_dir)
    n_ref = both.loc[both["is_baseline_reference"], "item_id"].nunique()
    log(f"[baseline] reference (untreated/unstained) acquisitions: {n_ref}")
    lost = both[without_date_or_objective(both)]
    if len(lost):
        log(f"[baseline] WARNING: {lost['item_id'].nunique()} reference(s) have no acq_date or no objective in table 03 and are in no baseline: {', '.join(sorted(set(lost['item_id'].astype(str))))}")
    groups, tests, _ = build_baselines(both)
    if not len(groups): groups = pd.DataFrame(columns=GROUP_COLUMNS)                # no reference with a date: a table without columns cannot be read again
    if not len(tests): tests = pd.DataFrame(columns=TEST_COLUMNS)
    write_csv(groups, os.path.join(out_dir, "flim_baseline_groups.csv"),
              "STEP 2: autofluorescence baseline groups by detector band x excitation x objective; phasor cloud "
              "(centroid, covariance) and lifetime distribution; n per group")
    write_csv(tests, os.path.join(out_dir, "flim_baseline_pooling_tests.csv"),
              "STEP 2: permutation tests of baseline agreement (dates against each other; excitation configurations within a date)")
    log(f"[baseline] wrote flim_baseline_groups.csv ({len(groups)} rows), flim_baseline_pooling_tests.csv ({len(tests)} rows)")
    return groups, tests

# ----------------------------------------------------------------------------------------------
# STEP 3a - shift of treated acquisitions against the matching baseline
# ----------------------------------------------------------------------------------------------
def _b(x):
    return x is True or str(x) == "True"

def choose_baselines(reg, layer, det, band, exc, obj, date, cfg, minor=False):
    """Baseline(s) for one treated channel.  Returns ([(baseline_id, rows), ...], match description).
    Order of preference: (1) same date + same excitation configuration; (2) same date, other configuration
    of the same line, if the configurations agree; (3) other dates pooled, only if the dates agree;
    (4) every date-specific baseline separately (the shift must then exceed every one of them).
    A minor pulse (photon share < MINOR_PULSE_FRAC) is compared only with the identical configuration."""
    e = reg.get((layer, det, band, exc, obj))
    if e is None and pd.isna(obj):
        return [], "no matched baseline (the objective of this acquisition is not recorded in table 03)"
    if e is None:
        return [], "no matched baseline (no reference acquisition with this detector band, excitation and objective)"
    ok = lambda t: t is not None and len(t[1]) >= MIN_N_BASELINE
    same = " (identical excitation configuration)" if layer == "W" else ""
    if ok(e["sub"].get((date, cfg))):
        return [e["sub"][(date, cfg)]], "same date, same excitation configuration"
    if minor:
        others = [v for (d, c), v in sorted(e["sub"].items()) if c == cfg and d != date and ok(v)]
        if others:
            return others, "other date, identical excitation configuration" + ("; the shift must exceed every one" if len(others) > 1 else "")
        return [], (f"no matched baseline: minor pulse (photon share < {100 * MINOR_PULSE_FRAC:g} %) and no reference group "
                    f"with the identical excitation configuration {cfg}")
    if date in e["date"] and ok(e["date"][date]) and e["date_cfg_agree"].get(date, False):
        return [e["date"][date]], ("same date, same excitation line, other configuration(s) "
                                   + ("(agreement not tested: the references have one configuration)" if date in e["one_cfg"] else "(configurations agree)"))
    if e["pooled"] is not None and e["pooled_allowed"] and ok(e["pooled"]):
        return [e["pooled"]], "other date(s): pooled baseline (dates agree)"
    cands = []
    for d in sorted(e["date"]):
        if d == date:
            continue
        if e["date_cfg_agree"].get(d, False) and ok(e["date"][d]):
            cands.append(e["date"][d])
        else:
            cands += [v for (dd, c), v in sorted(e["subr"].items()) if dd == d and ok(v)]
    if len(cands) > 1:
        return cands, "other dates: date-specific baselines disagree or are untested; the shift must exceed every one" + same
    if len(cands) == 1:
        return cands, "other date: one date-specific baseline" + same
    if any(ok(v) for v in e["sub"].values()):       # large enough, and not used: only groups of this date get here (minor pulses apart)
        return [], ("no matched baseline (the reference groups with other excitation configurations disagree with each other, or could not be tested; see "
                    "flim_baseline_pooling_tests.csv)")
    return [], f"no matched baseline (reference group(s) for this band and excitation have n < {MIN_N_BASELINE} usable acquisitions" + (f"; {e['undated']} more have no acquisition date in table 03)" if e.get("undated") else ")")

NO_DISPERSION = "not assessable: the dispersion of the baseline cannot be estimated (its phasors are identical or lie on a line)"

def read_shift(out_dir):
    """flim_shift_vs_baseline.csv. In a table of 1.4.0 or earlier a value without a region (no phasor_p) is called 'compared' and lies
    'inside': it gets the status that step_shift gives it now, for step reference as for step flags."""
    sh = read_csv(os.path.join(out_dir, "flim_shift_vs_baseline.csv"))
    comp = sh["status"] == "compared"
    lost = comp & sh["phasor_p"].isna()
    if lost.any():
        key = sh[["item_id", "detector", "layer", "excitation"]].astype(str).agg("|".join, axis=1)
        inside = comp & ~lost & ~sh["phasor_outside_95"].map(_b)                    # inside one baseline: that decides, as in step_shift
        sh.loc[lost | (comp & key.isin(key[lost]) & ~key.isin(key[inside])), "status"] = NO_DISPERSION
    return sh

def _shift_stats(row, bid, pts, match):
    tp = t_prediction(row["tau"], pts["tau"].to_numpy())
    hp = hotelling_prediction(np.array([row["g"], row["s"]]), pts[["g", "s"]].to_numpy())
    r = dict(baseline_id=bid, baseline_match=match, baseline_n=len(pts), baseline_members=";".join(pts["item_id"]),
             tau_ns=row["tau"], baseline_tau_mean_ns=tp["mean"], baseline_tau_sd_ns=tp["sd"], tau_z=tp["z"], tau_p=tp["p"],
             tau_outside_95=bool(np.isfinite(tp["p"]) and tp["p"] < ALPHA),
             g=row["g"], s=row["s"], baseline_g_mean=pts["g"].mean(), baseline_s_mean=pts["s"].mean(),
             dG=row["g"] - pts["g"].mean(), dS=row["s"] - pts["s"].mean(), mahalanobis_d=hp["d"], d_crit_95=hp["d_crit"],
             hotelling_T2=hp["T2"], phasor_p=hp["p"], phasor_outside_95=bool(np.isfinite(hp["p"]) and hp["p"] < ALPHA),
             status="compared" if np.isfinite(hp["p"]) else NO_DISPERSION)      # without a region nothing is inside it (since 1.4.1)
    for m in W_METRICS[1:]:
        if row["layer"] == "W" and np.isfinite(row.get(m, np.nan)):
            r[f"{m}_z"] = t_prediction(row[m], pts[m].dropna().to_numpy())["z"]
    return r

_ID_COLS = ["item_id", "treatment", "acq_date", "detector", "band", "intensity_channel_index", "layer", "excitation",
            "excitation_config", "line_nm", "line_pct"]
NOT_A_FLIM_CHANNEL = ("not assessable: expected channel {ch} was not recorded by a FLIM detector (no row in "
                      "flim_evidence_per_channel.csv)")

def step_shift(qc_dir, out_dir):
    ca, st, flim = load_phase1(qc_dir)
    ev, pl, both = _layer_tables(out_dir)
    groups, tests, reg = build_baselines(both)
    rows = []
    treated = flim[~flim["reference_class"].isin(REFERENCE_CLASSES)]
    for _, it in treated.iterrows():
        exp = parse_expected(it["expected_channels"])
        for ch in exp:
            sub = both[(both["item_id"] == it["item_id"]) & (both["intensity_channel_index"] == ch)]
            if not len(sub):                         # the expected channel was not recorded by a FLIM detector
                base = {c: np.nan for c in _ID_COLS}
                base.update(item_id=it["item_id"], treatment=it["treatment"], layer="P", excitation="none",
                            detector="no FLIM detector", intensity_channel_index=ch,
                            status=NOT_A_FLIM_CHANNEL.format(ch=ch))
                rows.append(base)
                continue
            if not (sub["layer"] == "P").any():      # no pulse-resolved row at all (no stored decay)
                w = sub[sub["layer"] == "W"]
                base = {c: (w.iloc[0][c] if len(w) else np.nan) for c in _ID_COLS}
                base.update(item_id=it["item_id"], treatment=it["treatment"], layer="P", excitation="none",
                            status="not assessable: no stored decay histogram (no pulse-resolved fit possible)")
                rows.append(base)
            for _, r in sub.iterrows():
                base = {c: r[c] for c in _ID_COLS}
                base["measurement_caveat"] = r["caveat"]
                if not r["usable"]:
                    base["status"] = "not assessable: " + (re.sub("^not assessable:? *", "", str(r["exclusion"])) or "value not usable")
                    rows.append(base); continue
                bl, match = choose_baselines(reg, r["layer"], r["detector"], r["band"], r["excitation"], r["objective"],
                                             r["acq_date"], r["excitation_config"], minor=bool(r["minor"]))
                if not bl:
                    base.update(status=match, tau_ns=r["tau"], g=r["g"], s=r["s"]); rows.append(base); continue
                got = [dict(base, **_shift_stats(r, bid, pts, match)) for bid, pts in bl]
                if any(x["status"] != "compared" for x in got) and all(x["phasor_outside_95"] for x in got if x["status"] == "compared"):
                    for x in got:                    # it has to lie outside every baseline, and for one this is not known
                        x["status"] = NO_DISPERSION
                rows += got
    sh = pd.DataFrame(rows)
    # the columns of a comparison exist even where no row was compared: no treated acquisition with an expected
    # channel, no matching baseline for any value, or only channels that are not assessable (1.1.0: KeyError)
    for c_ in _ID_COLS + ["status", "phasor_outside_95", "phasor_p", "baseline_id"]:
        if c_ not in sh.columns:
            sh[c_] = np.nan
    if not rows:                                 # no treated acquisition with an expected channel: an empty table, said
        log("[shift] no treated acquisition with an expected channel: flim_shift_vs_baseline.csv has no rows")
    elif not (sh["status"] == "compared").any():
        log("[shift] no value was compared with a baseline: every row of flim_shift_vs_baseline.csv says why (status)")
    sh["layer"] = sh["layer"].map({"P": "pulse-resolved", "W": "whole-histogram (lmproc)"})
    # one verdict per combination (item x detector x layer x excitation): shifted only if beyond EVERY baseline used
    keyc = ["item_id", "detector", "layer", "excitation"]
    comp = sh[sh["status"] == "compared"]
    agg = comp.groupby(keyc).agg(combo_n_baselines=("baseline_id", "size"), combo_shifted=("phasor_outside_95", "all"),
                                 combo_phasor_p_max=("phasor_p", "max")).reset_index()
    sh = sh.merge(agg, on=keyc, how="left")
    write_csv(sh, os.path.join(out_dir, "flim_shift_vs_baseline.csv"),
              "STEP 3a: lifetime and phasor shift of each treated acquisition (expected channel) versus the matching "
              "autofluorescence baseline, in units of baseline dispersion (tau_z, mahalanobis_d) with prediction p-values")
    # leave-one-out on the reference acquisitions: empirical false-positive rate of the 95 % region
    loo = []
    for (layer, det, band, exc, obj), e in reg.items():
        for (date, cfg), (bid, pts) in e["sub"].items():
            for i in range(len(pts)):
                rest = pts.drop(pts.index[i])
                if len(rest) < MIN_N_BASELINE:
                    continue
                r = pts.iloc[i]
                d = dict(item_id=r["item_id"], detector=det, band=band, layer="pulse-resolved" if layer == "P" else "whole-histogram (lmproc)",
                         excitation=exc, acq_date=date, excitation_config=cfg, is_expected_channel_of_item=False)
                d.update(_shift_stats(r, bid + "|leave-one-out", rest, "leave-one-out within its own date + configuration subgroup"))
                loo.append(d)
    if not loo:                                  # 1.1.0 stopped here with KeyError 'layer' (no column to group by)
        log(f"[shift] leave-one-out: no reference subgroup has more than {MIN_N_BASELINE} usable values; "
            "flim_baseline_leave_one_out.csv has no rows (the false-positive rate of the 95 % region is not estimated)")
    loo = pd.DataFrame(loo, columns=None if loo else ["item_id", "detector", "band", "layer", "excitation", "acq_date",
                                                      "excitation_config", "phasor_outside_95"])
    write_csv(loo, os.path.join(out_dir, "flim_baseline_leave_one_out.csv"),
              "STEP 3a check: each reference acquisition tested against the rest of its own baseline subgroup")
    log(f"[shift] wrote flim_shift_vs_baseline.csv ({len(sh)} rows); leave-one-out rows {len(loo)}")
    for lay, l in (loo[loo["status"] == "compared"] if "status" in loo else loo).groupby("layer"):
        log(f"[shift] leave-one-out, {lay}: {int(l['phasor_outside_95'].sum())} of {len(l)} reference values outside the 95 % phasor region "
            f"({100 * l['phasor_outside_95'].mean():.1f} %; nominal {100 * ALPHA:g} %)")
    return sh, loo

# ----------------------------------------------------------------------------------------------
# STEP 3b - fluorophore consistency against reference_lifetimes.csv  (runnable on its own)
# ----------------------------------------------------------------------------------------------
REF_COLUMNS = ["fluorophore", "tau_ns", "tau_low_ns", "tau_high_ns", "conditions", "doi"]

def synthetic_reference_table():
    """SYNTHETIC table used only to prove that the code runs.  The lifetimes are arbitrary round numbers and are
    NOT literature values; the names follow the configured reference rules so that the real code path is exercised
    (one row per direct rule, substitute prefix and context prefix; a 'not found' row per rule without reference)."""
    syn = "SYNTHETIC - arbitrary number, NOT a literature value"
    rows = []
    for treatment, rule in REFERENCE_RULES.items():
        names = []
        if rule.get("mode") == "direct":
            names.append(rule["exact"])
        elif rule.get("mode") == "substitute":
            names.append(rule["prefix"] + "; SYNTHETIC TEST ROW)")
        if rule.get("context_prefix"):
            names.append(rule["context_prefix"] + "; SYNTHETIC TEST ROW)")
        for n_ in names:
            rows.append(dict(fluorophore=n_, tau_ns=2.5, tau_low_ns=2.0, tau_high_ns=3.0, conditions=syn, doi="none (synthetic)"))
        if rule.get("mode") == "none" and not rule.get("context_prefix"):
            rows.append(dict(fluorophore=f"{treatment} (no reference; SYNTHETIC TEST ROW)", tau_ns="not found", tau_low_ns=None,
                             tau_high_ns=None, conditions=syn, doi="none (synthetic)"))
    return pd.DataFrame(rows, columns=["fluorophore", "tau_ns", "tau_low_ns", "tau_high_ns", "conditions", "doi"])

def load_reference(table):
    """Read reference_lifetimes.csv defensively: lifetimes that are not numbers ('not found', empty) become NaN."""
    ref = pd.read_csv(table, comment="#", dtype=str) if isinstance(table, str) else table.astype(object).copy()
    missing = [c for c in REF_COLUMNS if c not in ref.columns]
    if missing:
        raise SystemExit(f"reference table lacks column(s) {missing}; required: {REF_COLUMNS}")
    ref = ref.copy()
    ref["fluorophore"] = ref["fluorophore"].astype(str).str.strip()
    for c in ("tau_ns", "tau_low_ns", "tau_high_ns"):
        ref[c] = pd.to_numeric(ref[c], errors="coerce")
        ref.loc[~(ref[c] > 0), c] = np.nan
    ref["row_in_table"] = np.arange(len(ref))       # 0-based data row of the table, for traceability
    return ref

def select_reference(treatment, ref):
    """Apply REFERENCE_RULES.  Returns dict(mode, label, rows (reference rows of the rule), context)."""
    rule = REFERENCE_RULES.get(treatment)
    if rule is None:
        return dict(mode="none", label="", rows=ref.iloc[0:0], context="", why=f"no reference rule for treatment '{treatment}'")
    out = dict(mode=rule["mode"], label=rule.get("label", ""), rows=ref.iloc[0:0], context="", why="")
    if rule["mode"] == "direct":
        out["rows"] = ref[ref["fluorophore"] == rule["exact"]]
    elif rule["mode"] == "substitute":
        out["rows"] = ref[ref["fluorophore"].str.startswith(rule["prefix"])]
    used = ["tau_ns"] if rule["mode"] == "direct" else ["tau_ns", "tau_low_ns", "tau_high_ns"]
    if rule["mode"] != "none" and not np.isfinite(out["rows"][used].to_numpy(float)).any():
        out.update(mode="none", why="the reference rows of this treatment hold no numeric lifetime")
    if rule.get("context_prefix"):
        ctx = ref[ref["fluorophore"].str.startswith(rule["context_prefix"])]
        out["context"] = " | ".join(f"{rule['context_name']}: {r['fluorophore']}: tau {r['tau_ns']:g} ns (range {r['tau_low_ns']:g}-{r['tau_high_ns']:g}), "
                                    f"{r['conditions']}, doi {r['doi']}" for _, r in ctx.iterrows() if np.isfinite(r["tau_ns"]))
    return out

def unmix_two_component(P, B, R, S, n):
    """Two-component phasor unmixing of point P between baseline centroid B and reference position R.
    f = fraction of photons assigned to the reference component (projection on the mixing line B-R);
    perp = signed distance of P from the mixing line; baseline SD along and across the line from the
    baseline covariance S (n baseline acquisitions); thr = half-width of the 95 % prediction interval in SD."""
    P, B, R = (np.asarray(x, float) for x in (P, B, R))
    v = R - B; u = P - B; L = float(np.hypot(*v))
    vh = v / L; nh = np.array([vh[1], -vh[0]])
    f = float(u @ vh) / L; perp = float(u @ nh)
    sd_par = math.sqrt(max(float(vh @ S @ vh), 0.0)); sd_perp = math.sqrt(max(float(nh @ S @ nh), 0.0))
    thr = float(stats.t.ppf(1 - ALPHA / 2, n - 1) * math.sqrt(1 + 1.0 / n))
    return dict(f=f, residual=abs(perp), residual_signed=perp, line_length=L, sd_parallel=sd_par, sd_perpendicular=sd_perp,
                residual_in_baseline_sd=abs(perp) / sd_perp if sd_perp > 0 else np.nan,
                f_baseline_sd=sd_par / L, threshold_sd=thr,
                toward=bool(f * L > thr * sd_par), residual_small=bool(abs(perp) <= thr * sd_perp),
                f_not_beyond_reference=bool(f <= 1.0 + thr * sd_par / L))

def _eval_reference(P, pts, tau_c, tau_lo, tau_hi, grid=False):
    """Unmixing of phasor P against the baseline points `pts` at the central, low and high reference lifetime
    (suffixes '', '_low', '_high'); with grid=True also on SPAN_GRID lifetimes across [tau_lo, tau_hi].
    'criteria met' = toward the reference AND residual small AND fraction not beyond the reference (the
    geometric part of 'consistent'; the shift beyond baseline dispersion is tested separately)."""
    n = len(pts); B = pts[["g", "s"]].mean().to_numpy(); S = np.cov(pts[["g", "s"]].to_numpy().T, ddof=1)
    d = {}
    for lab, tau in (("", tau_c), ("_low", tau_lo), ("_high", tau_hi)):
        if not (isinstance(tau, (int, float)) and np.isfinite(tau)):
            continue
        R = np.array(phasor_of_tau(tau)); u = unmix_two_component(P, B, R, S, n)
        d.update({f"ref_phasor_g{lab}": R[0], f"ref_phasor_s{lab}": R[1], f"unmix_fraction{lab}": u["f"],
                  f"unmix_residual{lab}": u["residual"], f"unmix_residual_in_baseline_sd{lab}": u["residual_in_baseline_sd"],
                  f"toward_reference{lab}": u["toward"], f"residual_small{lab}": u["residual_small"],
                  f"fraction_not_beyond_reference{lab}": u["f_not_beyond_reference"],
                  f"criteria_met{lab}": bool(u["toward"] and u["residual_small"] and u["f_not_beyond_reference"])})
        d["unmix_fraction_baseline_sd"] = u["f_baseline_sd"]; d["unmix_threshold_sd"] = u["threshold_sd"]
    if grid and np.isfinite(tau_lo) and np.isfinite(tau_hi):
        taus = np.linspace(tau_lo, tau_hi, SPAN_GRID)
        us = [unmix_two_component(P, B, np.array(phasor_of_tau(t)), S, n) for t in taus]
        met = np.array([u["toward"] and u["residual_small"] and u["f_not_beyond_reference"] for u in us])
        res = np.array([u["residual_in_baseline_sd"] for u in us])
        i = int(np.nanargmin(res))
        d.update(span_n_grid=SPAN_GRID, span_any_criteria_met=bool(met.any()),
                 span_tau_criteria_met_ns=f"{taus[met].min():.3f}-{taus[met].max():.3f}" if met.any() else "none",
                 span_tau_min_residual_ns=float(taus[i]), span_min_residual_in_baseline_sd=float(res[i]),
                 span_unmix_fraction_at_min_residual=float(us[i]["f"]),
                 span_any_toward=bool(any(u["toward"] for u in us)))
    return d

def step_reference(qc_dir, out_dir, table=None, synthetic=False):
    """STEP 3b.  One row per treated acquisition x expected channel x reference value used (x compared excitation
    line x baseline; at the reported setting each acquisition has at most one compared line per channel)."""
    if synthetic:
        ref = load_reference(synthetic_reference_table()); tag = "_SYNTHETIC_TEST"; src = "SYNTHETIC TEST TABLE (not literature values)"
    else:
        if not table or not os.path.exists(table):
            raise SystemExit("reference step: give --table <reference_lifetimes.csv> (or --synthetic for the code test)")
        ref = load_reference(table); tag = ""; src = os.path.abspath(table)
    log(f"[reference] table: {src}; rows: {len(ref)}; rows with a numeric tau_ns: {int(np.isfinite(ref['tau_ns']).sum())}")
    ca, st, flim = load_phase1(qc_dir)
    ev, pl, both = _layer_tables(out_dir)
    _, _, reg = build_baselines(both)
    pts_of = {}                                  # the name of a baseline does not hold its objective
    for (*_, obj), e in reg.items():
        for v in list(e["sub"].values()) + list(e["subr"].values()) + list(e["date"].values()) + ([e["pooled"]] if e["pooled"] else []):
            pts_of[v[0], obj] = v[1]
    objective = dict(zip(zip(both["item_id"], both["intensity_channel_index"], both["layer"]), both["objective"]))
    sh = read_shift(out_dir)
    keep = ["item_id", "acq_date", "detector", "band", "intensity_channel_index", "excitation_config", "excitation",
            "baseline_id", "baseline_match", "baseline_n", "tau_ns", "baseline_tau_mean_ns", "g", "s", "baseline_g_mean",
            "baseline_s_mean", "mahalanobis_d", "d_crit_95", "phasor_p", "phasor_outside_95", "combo_shifted"]
    opt = lambda r, k: r[k] if k in r.index else np.nan       # optional columns of the reference table
    rows = []
    treated = flim[~flim["reference_class"].isin(REFERENCE_CLASSES)]
    for _, it in treated.iterrows():
        sel = select_reference(it["treatment"], ref)
        for ch in parse_expected(it["expected_channels"]):
            s_ch = sh[(sh["item_id"] == it["item_id"]) & (sh["intensity_channel_index"] == ch)]
            sp = s_ch[s_ch["layer"] == "pulse-resolved"]
            sw = s_ch[(s_ch["layer"] == "whole-histogram (lmproc)")]
            e_rows = ev[(ev["item_id"] == it["item_id"]) & (ev["intensity_channel_index"] == ch)]
            if not len(e_rows):                      # not a FLIM channel: a row that says so (1.1.0: IndexError)
                why = NOT_A_FLIM_CHANNEL.format(ch=ch)
                rows.append(dict(item_id=it["item_id"], treatment=it["treatment"], intensity_channel_index=ch,
                                 reference_mode=sel["mode"], reference_label=sel["label"], reference_table=src,
                                 parent_protein_context=sel["context"], reference_status="not evaluated: " + why[len("not assessable: "):],
                                 reference_value_kind="none", row_class=why))
                continue
            e_ch = e_rows.iloc[0]
            # ---- whole-histogram values side by side (never enter the flag)
            wh = dict(wh_g=e_ch["ph_G"], wh_s=e_ch["ph_S"], wh_tau_int_ns=e_ch["own_tau_int_ns"], wh_own_fit_quality=e_ch["own_fit_quality"],
                      wh_lasx_meantau_ns=e_ch["lasx_meantau_pw_mean_ns"], wh_fastflim_ns=e_ch["fastflim_pw_mean_ns"],
                      wh_status="not comparable: " + ("; ".join(sorted(set(sw["status"]))) if len(sw) else "no whole-histogram value"))
            swc = sw[sw["status"] == "compared"]
            wpts = None
            if len(swc):
                w0 = swc.iloc[0]; wpts = pts_of[w0["baseline_id"], objective[it["item_id"], ch, "W"]]
                wh.update(wh_status="compared with the baseline of the identical excitation configuration", wh_baseline_id=w0["baseline_id"],
                          wh_baseline_n=int(w0["baseline_n"]), wh_mahalanobis_d=w0["mahalanobis_d"], wh_d_crit_95=w0["d_crit_95"],
                          wh_phasor_outside_95=_b(w0["phasor_outside_95"]), wh_tau_z=w0["tau_z"])
            base0 = dict(item_id=it["item_id"], treatment=it["treatment"], acq_date=e_ch["acq_date"], detector=e_ch["detector"], band=e_ch["band"],
                         intensity_channel_index=ch, excitation_config=e_ch["excitation_config"], reference_mode=sel["mode"],
                         reference_label=sel["label"], reference_table=src, parent_protein_context=sel["context"])
            comp = sp[sp["status"] == "compared"]
            reasons = "; ".join(sorted(set(f"{a}: {b}" for a, b in zip(sp["excitation"], sp["status"]) if b != "compared")))
            if sel["mode"] == "none":
                # no reference lifetime: one row per expected channel, the baseline comparison is carried for context
                d = dict(base0); d.update(wh)
                if len(comp):
                    c0 = comp.sort_values("phasor_p", ascending=False).iloc[0]
                    d.update({k: c0[k] for k in keep})
                d.update(reference_status=NO_REF + (f" ({sel['why']})" if sel["why"] else ""), reference_value_kind="none",
                         row_class=NO_REF, not_compared_excitations=reasons)
                rows.append(d); continue
            if not len(comp):
                d = dict(base0); d.update(wh)
                d.update(reference_status="not evaluated: no baseline comparison in this channel (" + (reasons or "no pulse-resolved value") + ")",
                         reference_value_kind="none", row_class="not assessable: no baseline comparison in the expected channel",
                         not_compared_excitations=reasons)
                rows.append(d); continue
            # reference values used: every row of the rule with a numeric tau_ns; for a substitute also the span of all rows
            vals = []
            lo_all, hi_all = np.nanmin(sel["rows"]["tau_low_ns"].to_numpy(float)), np.nanmax(sel["rows"]["tau_high_ns"].to_numpy(float))
            for _, h in sel["rows"].iterrows():
                if np.isfinite(h["tau_ns"]):
                    vals.append(dict(kind="single published value", fluorophore=h["fluorophore"], tau=h["tau_ns"],
                                     lo=h["tau_low_ns"] if np.isfinite(h["tau_low_ns"]) else h["tau_ns"],
                                     hi=h["tau_high_ns"] if np.isfinite(h["tau_high_ns"]) else h["tau_ns"],
                                     conditions=h["conditions"], doi=h["doi"], rows=str(int(h["row_in_table"])),
                                     confidence=opt(h, "confidence"), mono=opt(h, "mono_exponential"), grid=False))
            if sel["mode"] == "substitute":
                vals.append(dict(kind="span of all substitute rows (tau_low..tau_high)", fluorophore=sel["rows"]["fluorophore"].iloc[0], tau=np.nan,
                                 lo=float(lo_all), hi=float(hi_all), conditions="span over rows " + ";".join(str(int(x)) for x in sel["rows"]["row_in_table"]),
                                 doi="; ".join(sorted(set(sel["rows"]["doi"].dropna().astype(str)))),
                                 rows=";".join(str(int(x)) for x in sel["rows"]["row_in_table"]),
                                 confidence="low (substitute: parent dye in solution)", mono="see the single rows", grid=True))
            for _, c in comp.iterrows():
                pts = pts_of[c["baseline_id"], objective[it["item_id"], ch, "P"]]
                P = np.array([c["g"], c["s"]]); shifted = _b(c["phasor_outside_95"])
                for v in vals:
                    d = dict(base0); d.update({k: c[k] for k in keep}); d.update(wh)
                    d.update(reference_status="evaluated", reference_value_kind=v["kind"], fluorophore=v["fluorophore"], ref_tau_ns=v["tau"],
                             ref_tau_low_ns=v["lo"], ref_tau_high_ns=v["hi"], ref_conditions=v["conditions"], ref_doi=v["doi"],
                             ref_rows_in_table=v["rows"], ref_confidence=v["confidence"], ref_mono_exponential=v["mono"],
                             not_compared_excitations=reasons)
                    r_ = _eval_reference(P, pts, v["tau"], v["lo"], v["hi"], grid=v["grid"])
                    d.update(r_)
                    geo = [r_.get(k) for k in ("criteria_met", "criteria_met_low", "criteria_met_high") if k in r_]
                    geo_any = bool(any(geo) or r_.get("span_any_criteria_met", False))
                    d.update(criteria_met_any=geo_any, consistent=bool(shifted and r_.get("criteria_met", False)),
                             consistent_any=bool(shifted and geo_any))
                    taus_ref = [x for x in (v["tau"], v["lo"], v["hi"]) if np.isfinite(x)]
                    lo2, hi2 = min([c["baseline_tau_mean_ns"]] + taus_ref), max([c["baseline_tau_mean_ns"]] + taus_ref)
                    d["tau_between_baseline_and_reference"] = bool(lo2 <= c["tau_ns"] <= hi2)
                    if not shifted:
                        d["row_class"] = "no shift beyond baseline dispersion (reference comparison descriptive only)"
                    elif sel["mode"] == "direct":
                        d["row_class"] = FLAG_CONSISTENT if geo_any else FLAG_SHIFTED_AWAY
                    else:
                        d["row_class"] = CLASS_SUBSTITUTE if geo_any else CLASS_SUBSTITUTE_AWAY
                    # whole-histogram unmixing, side by side (approximate for dual-line acquisitions: both pulses included)
                    if wpts is not None and np.isfinite(e_ch["ph_G"]):
                        rw = _eval_reference(np.array([e_ch["ph_G"], e_ch["ph_S"]]), wpts, v["tau"], v["lo"], v["hi"], grid=v["grid"])
                        for k_ in ("unmix_fraction", "unmix_fraction_low", "unmix_fraction_high", "unmix_residual_in_baseline_sd",
                                   "unmix_residual_in_baseline_sd_low", "unmix_residual_in_baseline_sd_high", "span_any_criteria_met"):
                            if k_ in rw:
                                d["wh_" + k_] = rw[k_]
                        d["wh_note"] = ("whole-histogram phasor includes both excitation pulses and is not IRF-deconvolved per pulse: "
                                        "approximate, shown side by side, never used for the flag")
                    rows.append(d)
    cons = pd.DataFrame(rows)
    first = ["item_id", "treatment", "detector", "band", "excitation", "reference_mode", "reference_status", "reference_label", "row_class",
             "reference_value_kind", "fluorophore", "ref_tau_ns", "ref_tau_low_ns", "ref_tau_high_ns", "ref_doi"]
    cons = cons[[c for c in first if c in cons.columns] + [c for c in cons.columns if c not in first]]
    path = os.path.join(out_dir, f"flim_fluorophore_consistency{tag}.csv")
    write_csv(cons, path, ("SYNTHETIC CODE TEST - reference lifetimes are arbitrary, results are NOT findings. " if synthetic else "")
              + f"STEP 3b: one row per treated acquisition x expected channel x reference value used; reference phasor at {REP_RATE_MHZ:g} MHz, "
                "two-component phasor unmixing between baseline centroid and reference, residual from the mixing line, lifetime "
                "between baseline and reference; pulse-resolved values with the lmproc whole-histogram values (wh_*) side by side")
    log(f"[reference] wrote {os.path.basename(path)} ({len(cons)} rows)")
    log(cons["reference_status"].str.slice(0, 70).value_counts().to_string())
    step_flags(qc_dir, out_dir, consistency=cons, tag=tag, ref_source=src)
    return cons

# ----------------------------------------------------------------------------------------------
# FLAGS - exactly one row per FLIM acquisition
# ----------------------------------------------------------------------------------------------
FLAG_CONSISTENT = "lifetime consistent with fluorophore"
FLAG_SHIFTED_AWAY = "lifetime shifted, not toward fluorophore"
FLAG_NOT_DISTINGUISHABLE = "not distinguishable from autofluorescence"
FLAG_NOT_ASSESSABLE = "not assessable"
FLAG_PENDING = "pending: lifetime shifted beyond baseline dispersion; direction relative to the fluorophore awaits reference_lifetimes.csv"
FLAG_REFERENCE = "reference image (autofluorescence baseline; not flagged)"
STATEMENT = "graded evidence from whole-image decays, not an identification of the fluorophore"

FLUO_COLS = ["fluorophore_reference", "reference_label", "reference_rows_doi", "ref_tau_ns", "ref_tau_low_ns", "ref_tau_high_ns",
             "ref_phasor_g", "ref_phasor_s", "ref_phasor_g_low", "ref_phasor_s_low", "ref_phasor_g_high", "ref_phasor_s_high",
             "unmix_fraction", "unmix_fraction_low", "unmix_fraction_high", "unmix_residual", "unmix_residual_low", "unmix_residual_high",
             "unmix_residual_in_baseline_sd", "unmix_residual_in_baseline_sd_low", "unmix_residual_in_baseline_sd_high",
             "tau_between_baseline_and_reference", "fluorophore_consistency", "parent_protein_context"]

def _fill_fluo(r, text):
    for c in FLUO_COLS:
        r[c] = text

def _reference_columns(r, c_it, det, exc, shifted):
    """Fill the fluorophore-consistency columns of one flags row from the consistency rows of the deciding
    detector x excitation line.  Returns (mode, verdict) with verdict in {'consistent', 'away', None}.
    With several baselines the criteria must hold against every one; with several reference values one
    value that meets them is enough (direct) or the span row decides (substitute)."""
    c = c_it[(c_it["detector"] == det) & (c_it["excitation"] == exc) & (c_it["reference_status"] == "evaluated")]
    if not len(c):
        return None, None
    mode = c["reference_mode"].iloc[0]
    kind = "span of all substitute rows (tau_low..tau_high)" if mode == "substitute" else "single published value"
    cc = c[c["reference_value_kind"] == kind]
    g = cc.groupby(["fluorophore", "ref_doi", "ref_rows_in_table"], dropna=False).agg(
        ok=("criteria_met_any", lambda x: all(_b(v) for v in x)), resid=("unmix_residual_in_baseline_sd_low", "max")).reset_index()
    g = g.sort_values(["ok", "resid"], ascending=[False, True])
    b = g.iloc[0]
    row = cc[(cc["fluorophore"] == b["fluorophore"]) & (cc["ref_rows_in_table"].astype(str) == str(b["ref_rows_in_table"]))].sort_values("phasor_p", ascending=False).iloc[0]
    all_doi = "; ".join(sorted(set("; ".join(c["ref_doi"].dropna().astype(str)).split("; "))))
    r.update(fluorophore_reference=f"{row['fluorophore']} [{row['reference_value_kind']}; table rows {row['ref_rows_in_table']}; {row['ref_conditions']}]",
             reference_label=row["reference_label"], reference_rows_doi=all_doi, parent_protein_context="not applicable")
    for k in ("ref_tau_ns", "ref_tau_low_ns", "ref_tau_high_ns", "ref_phasor_g", "ref_phasor_s", "ref_phasor_g_low", "ref_phasor_s_low",
              "ref_phasor_g_high", "ref_phasor_s_high", "unmix_fraction", "unmix_fraction_low", "unmix_fraction_high", "unmix_residual",
              "unmix_residual_low", "unmix_residual_high", "unmix_residual_in_baseline_sd", "unmix_residual_in_baseline_sd_low",
              "unmix_residual_in_baseline_sd_high", "tau_between_baseline_and_reference"):
        v = row[k] if k in row.index else np.nan
        r[k] = v if not (isinstance(v, float) and not np.isfinite(v)) else "not applicable (span row: see the _low/_high columns)" if mode == "substitute" else "not available"
    geo = bool(b["ok"])
    span_txt = (f"; lifetimes of the span meeting the geometric criteria: {row['span_tau_criteria_met_ns']} ns" if mode == "substitute" else "")
    desc = (f"unmixing fraction {row['unmix_fraction_low']:.3f} (tau_low {row['ref_tau_low_ns']:g} ns) / {row['unmix_fraction_high']:.3f} (tau_high {row['ref_tau_high_ns']:g} ns), "
            f"residual {row['unmix_residual_in_baseline_sd_low']:.2f} / {row['unmix_residual_in_baseline_sd_high']:.2f} baseline SD{span_txt}")
    if not shifted:
        r["fluorophore_consistency"] = (f"not evaluated for the flag: no shift beyond baseline dispersion. Descriptive only [{row['reference_label']}]: {desc}; "
                                        f"geometric criteria {'met' if geo else 'not met'}")
        return mode, None
    r["fluorophore_consistency"] = (f"[{row['reference_label']}] shifted beyond baseline dispersion; {desc}; "
                                    f"{'toward the reference with small residual' if geo else 'not along the baseline-to-reference mixing line, or not toward / beyond the reference'}")
    return mode, ("consistent" if geo else "away")

def compared_before(consistency, sh, flim) -> set:
    """Treated acquisitions whose comparison with the published lifetimes (flim_fluorophore_consistency.csv, step reference) was
    made with another lifetime, baseline or treatment than the tables hold now, or that it lacks: `all` does not run
    `reference`. Below 0.001 (ns, or of g and s) it is the same fit on another computer. Nothing was compared for a
    treatment without a published lifetime (mode "none")."""
    on = ["detector", "excitation", "baseline_id"]
    values = ["tau_ns", "g", "s", "baseline_n", "baseline_tau_mean_ns", "baseline_g_mean", "baseline_s_mean"]

    def of(t):
        return {tuple(r.get(k) for k in on): [float(r.get(k, np.nan)) for k in values] for _, r in t.iterrows()}

    def name(v):                                 # one treatment can be 1, 1.0 or "01" in the two tables, or TRUE and True
        v = "" if pd.isna(v) else str(v)
        try:
            return float(v)
        except ValueError:
            return v.lower() if v.lower() in ("true", "false") else v
    other = set()
    for _, it in flim[~flim["reference_class"].isin(REFERENCE_CLASSES)].iterrows():
        exp, was = parse_expected(it["expected_channels"]), consistency[consistency["item_id"] == it["item_id"]]
        if not exp:
            continue
        if {name(v) for v in was["treatment"]} != {name(it["treatment"])}:
            other.add(it["item_id"])
            continue
        if set(was["reference_mode"]) == {"none"}:
            continue
        s = sh[(sh["item_id"] == it["item_id"]) & (sh["layer"] == "pulse-resolved") & (sh["status"] == "compared")]
        now, then = of(s[s["intensity_channel_index"].isin(exp)]), of(was[was["reference_status"] == "evaluated"])
        if set(now) != set(then) or any(not np.allclose(now[k], then[k], rtol=0, atol=1e-3, equal_nan=True) for k in now):
            other.add(it["item_id"])
    return other

def other_reference(consistency, flim) -> set:
    """Treated acquisitions that step reference compared by another rule (flim.reference_rules) or with other published values than
    the configuration and the table hold now (since 1.4.1: up to 1.4.0 the flag of the earlier rule or value stayed without a
    message). The rule is applied again to the table named in flim_fluorophore_consistency.csv, and what it gives is compared
    with what the file says, so that a file of an earlier version is looked at too."""
    was = consistency.reindex(columns=["item_id", "reference_mode", "reference_label", "reference_table", "reference_status", "reference_value_kind",
                                       "fluorophore", "ref_tau_ns", "ref_tau_low_ns", "ref_tau_high_ns", "ref_doi", "ref_conditions", "parent_protein_context"])
    tables, other = {}, set()
    def text(v):                                 # conditions such as 25 come back from the file as 25.0
        v = "" if pd.isna(v) else str(v).strip()
        try:
            return f"{float(v):.6g}"
        except ValueError:
            return v
    num = lambda v: "" if pd.isna(v) else f"{float(v):.6g}"
    for path in was["reference_table"].dropna().unique():
        try:
            tables[path] = load_reference(path)
        except (OSError, ValueError, SystemExit) as e:
            log(f"[flags] WARNING: the table of published lifetimes that the step reference used cannot be read ({path}: {type(e).__name__}): whether "
                "its values have changed is not known")
    for _, it in flim[~flim["reference_class"].isin(REFERENCE_CLASSES)].iterrows():
        w = was[was["item_id"] == it["item_id"]]
        ref = tables.get(w["reference_table"].dropna().iloc[0]) if w["reference_table"].notna().any() else None
        if not len(w) or ref is None:
            continue
        sel = select_reference(it["treatment"], ref)
        same = (set(w["reference_mode"].map(text)) == {sel["mode"]} and set(w["reference_label"].map(text)) == {text(sel["label"])}
                and set(w["parent_protein_context"].map(text)) == {text(sel["context"])})
        one = w[(w["reference_status"] == "evaluated") & (w["reference_value_kind"] == "single published value")]
        if same and len(one):
            then = {(text(r["fluorophore"]), num(r["ref_tau_ns"]), num(r["ref_tau_low_ns"]), num(r["ref_tau_high_ns"]), text(r["ref_doi"]),
                     text(r["ref_conditions"])) for _, r in one.iterrows()}
            low = lambda r, c: r["tau_ns"] if pd.isna(r[c]) else r[c]
            now = {(text(r["fluorophore"]), num(r["tau_ns"]), num(low(r, "tau_low_ns")), num(low(r, "tau_high_ns")), text(r["doi"]), text(r["conditions"]))
                   for _, r in sel["rows"].iterrows() if np.isfinite(r["tau_ns"])}
            same = now == then
        span = w[(w["reference_status"] == "evaluated") & (w["reference_value_kind"] != "single published value")]
        if same and len(span):                   # the range over all rows of a substitute
            same = (set(zip(span["ref_tau_low_ns"].map(num), span["ref_tau_high_ns"].map(num)))
                    == {(num(np.nanmin(sel["rows"]["tau_low_ns"].to_numpy(float))), num(np.nanmax(sel["rows"]["tau_high_ns"].to_numpy(float))))})
        if not same:
            other.add(it["item_id"])
    return other

NOT_IN_BASELINE = "not used in the autofluorescence baseline"           # avg-summary counts by these words

def step_flags(qc_dir, out_dir, consistency=None, tag="", ref_source=None):
    ca, st, flim = load_phase1(qc_dir)
    ev = read_csv(os.path.join(out_dir, "flim_evidence_per_channel.csv"))
    sh = read_shift(out_dir)
    loo = read_csv(os.path.join(out_dir, "flim_baseline_leave_one_out.csv"))
    if "phasor_p" in loo:
        loo = loo[loo["phasor_p"].notna()]                   # without a region a reference lies neither inside nor outside
    real_path = os.path.join(out_dir, "flim_fluorophore_consistency.csv")
    from_file = consistency is None and tag == "" and os.path.exists(real_path)
    if from_file:
        consistency = read_csv(real_path)
        ref_source = str(consistency["reference_table"].dropna().iloc[0]) if "reference_table" in consistency.columns and consistency["reference_table"].notna().any() else "flim_fluorophore_consistency.csv (existing)"
    groups = os.path.join(out_dir, "flim_baseline_groups.csv")
    used = {i for m in read_csv(groups, dtype={"members": str})["members"].dropna() for i in str(m).split(";")} if os.path.exists(groups) else None
    copies = copied_references(ca, flim)
    counted = copies & set(ev.loc[ev["is_baseline_reference"].map(_b), "item_id"])        # tables of 1.4.0 or earlier, or marked as a copy since
    if counted:
        log(f"[flags] WARNING: the baselines in this folder still count {len(counted)} cop(ies) of a reference (for example {min(counted)}): run flim-flags all")
    any_ref = consistency is not None and len(consistency) > 0
    before = compared_before(consistency, sh, flim) if any_ref else set()
    if any_ref and from_file:
        before |= other_reference(consistency, flim[~flim["item_id"].isin(before)])
    if before:
        log(f"[flags] WARNING: {len(before)} acquisition(s) have another lifetime, baseline or treatment than the one that the step reference "
            f"compared with the published lifetimes, another rule or published lifetime, or are new (for example {min(before)}): their fluorophore columns are pending. Run the step "
            f"reference again (--table {ref_source}); it writes the flags too")
    rows = []
    for _, it in flim.iterrows():
        have_ref = any_ref and it["item_id"] not in before
        e = ev[ev["item_id"] == it["item_id"]]
        exp = parse_expected(it["expected_channels"])
        e_exp = e[e["intensity_channel_index"].isin(exp)]
        r = dict(item_id=it["item_id"], session_folder=it["session_folder"], acq_date=e["acq_date"].iloc[0],
                 image_name=it["image_name"], treatment=it["treatment"], reference_class=it["reference_class"],
                 control_tier=it["control_tier"], excitation_config=e["excitation_config"].iloc[0],
                 objective=e["objective"].iloc[0],
                 expected_detector_bands="; ".join(f"{a} ({b} nm)" for a, b in zip(e_exp["detector"], e_exp["band"])),
                 evidence_statement=STATEMENT)
        _fill_fluo(r, "" if have_ref else PENDING_AGAIN if any_ref else PENDING)
        s_all = sh[sh["item_id"] == it["item_id"]]
        sp = s_all[s_all["layer"] == "pulse-resolved"]
        sw = s_all[s_all["layer"] == "whole-histogram (lmproc)"]
        cav = sorted(set(e_exp["value_caveat"].dropna())) if len(e_exp) else []
        c_it = consistency[consistency["item_id"] == it["item_id"]] if have_ref else None
        rule_mode = REFERENCE_RULES.get(it["treatment"], {}).get("mode")
        if have_ref and c_it is not None and len(c_it):
            rule_mode = c_it["reference_mode"].iloc[0]       # as recorded when the consistency table was written
        ctx = ""
        if have_ref and c_it is not None and len(c_it) and "parent_protein_context" in c_it.columns:
            ctx = str(c_it["parent_protein_context"].dropna().iloc[0]) if c_it["parent_protein_context"].notna().any() else ""
        if it["reference_class"] in REFERENCE_CLASSES:
            l = loo[(loo["item_id"] == it["item_id"]) & (loo["layer"] == "pulse-resolved")]
            r.update(flim_role="reference (autofluorescence baseline)", flim_flag=FLAG_REFERENCE,
                     part_a_class="not applicable (reference image)",
                     flag_reason=(f"member of the autofluorescence baseline; leave-one-out: {int(l['phasor_outside_95'].sum())} of "
                                  f"{len(l)} detector x excitation-line values outside the 95 % region of its own subgroup")
                     if len(l) else "member of the autofluorescence baseline; no leave-one-out value (subgroup too small or values not usable)")
            if used is not None and it["item_id"] not in used:              # up to 1.4.2 it was called a member all the same (known issue 483)
                r["flag_reason"] = NOT_IN_BASELINE + ": " + (str(it["assessability"]) if it["assessability"] != "assessable" else "no usable value, or no date or objective in table 03")
            if it["item_id"] in copies:
                r["flag_reason"] = ("still counted in the autofluorescence baseline of these tables (run flim-flags all)" if it["item_id"] in counted else
                                    NOT_IN_BASELINE) + ": a copy of another reference, or derived from it (parent_item)"
            _fill_fluo(r, "not applicable (reference image)")
            rows.append(r); continue
        r["flim_role"] = "treated" if exp else "treatment unresolved"
        if not exp:
            r.update(flim_flag=FLAG_NOT_ASSESSABLE, part_a_class=FLAG_NOT_ASSESSABLE,
                     flag_reason="treatment unresolved: no expected channel and no fluorophore to compare with"
                                 + ("" if it["assessability"] == "assessable" else f"; {it['assessability']}"))
            _fill_fluo(r, "not applicable (no expected fluorophore)")
            rows.append(r); continue
        comp = sp[sp["status"] == "compared"]
        # whole-histogram concordance (only where a baseline with the identical excitation configuration exists)
        wc = sw[sw["status"] == "compared"]
        if len(wc):
            r["whole_histogram_check"] = " | ".join(
                f"{a} {b}: phasor {'OUTSIDE' if _b(o) else 'inside'} 95 % region (d = {d:.2f}, crit {dc:.2f}, n = {n}), tau_z = {z:+.2f}"
                for a, b, o, d, dc, n, z in zip(wc["detector"], wc["excitation"], wc["phasor_outside_95"], wc["mahalanobis_d"],
                                                wc["d_crit_95"], wc["baseline_n"], wc["tau_z"]))
        else:
            r["whole_histogram_check"] = "not comparable: " + ("; ".join(sorted(set(sw["status"]))) if len(sw) else "no whole-histogram value")
        if not len(comp):
            reasons = sorted(set(f"{a} {b}: {c}" for a, b, c in zip(sp["detector"], sp["excitation"], sp["status"])))
            r.update(flim_flag=FLAG_NOT_ASSESSABLE, part_a_class=FLAG_NOT_ASSESSABLE, n_combinations_tested=0,
                     flag_reason="; ".join(reasons) if reasons else "no lifetime value in the expected channel",
                     caveats=" || ".join(cav))
            _fill_fluo(r, "not applicable (not assessable: no baseline comparison in the expected channel)")
            if have_ref and rule_mode == "none":
                r["fluorophore_consistency"] = NO_REF; r["parent_protein_context"] = ctx or "none"
            rows.append(r); continue
        # deciding combination: smallest conservative p (largest p over the baselines of a combination)
        combos = comp.sort_values("phasor_p", ascending=False).groupby(["detector", "excitation"], sort=False).head(1)
        combos = combos.sort_values(["combo_shifted", "phasor_p"], ascending=[False, True])
        dc = combos.iloc[0]
        any_shift = bool(combos["combo_shifted"].map(_b).any())
        not_ass = sp[sp["status"] != "compared"]
        same = str(dc["baseline_match"]).startswith("same date")
        r.update(n_combinations_tested=len(combos), deciding_detector=dc["detector"], deciding_band_nm=dc["band"],
                 deciding_excitation=dc["excitation"], baseline_id=dc["baseline_id"], baseline_match=dc["baseline_match"],
                 baseline_n=int(dc["baseline_n"]), n_baselines_for_combination=int(dc["combo_n_baselines"]),
                 tau_int_ns=dc["tau_ns"], baseline_tau_mean_ns=dc["baseline_tau_mean_ns"], baseline_tau_sd_ns=dc["baseline_tau_sd_ns"],
                 tau_z=dc["tau_z"], tau_p=dc["tau_p"], phasor_g=dc["g"], phasor_s=dc["s"], baseline_g_mean=dc["baseline_g_mean"],
                 baseline_s_mean=dc["baseline_s_mean"], mahalanobis_d=dc["mahalanobis_d"], d_crit_95=dc["d_crit_95"],
                 phasor_p=dc["phasor_p"], shift_beyond_baseline_dispersion=any_shift,
                 baseline_date_relation="same session" if same else "other date(s) only",
                 comparison_strength=("same-session baseline (tissue and settings of the same day)" if same
                                      else "cross-date baseline: a date/preparation effect cannot be separated from a treatment effect"
                                           + (f" ({CROSS_DATE_NOTE})" if CROSS_DATE_NOTE else "") + "; weaker evidence than a baseline of the same date"),
                 all_combinations=" | ".join(f"{a} {b}: d = {d:.2f} (crit {c:.2f}, n = {n}), p = {p:.3g}, tau_z = {z:+.2f}, "
                                             f"{'SHIFTED' if _b(s) else 'within baseline'}"
                                             for a, b, d, c, n, p, z, s in zip(combos["detector"], combos["excitation"], combos["mahalanobis_d"],
                                                                               combos["d_crit_95"], combos["baseline_n"], combos["phasor_p"],
                                                                               combos["tau_z"], combos["combo_shifted"])),
                 not_assessed_combinations=" | ".join(sorted(set(f"{a} {b}: {c}" for a, b, c in zip(not_ass["detector"], not_ass["excitation"], not_ass["status"])))),
                 caveats=" || ".join(cav))
        shift_txt = (f"{dc['detector']} at {dc['excitation']}: Mahalanobis distance {dc['mahalanobis_d']:.2f} baseline SD "
                     f"(95 % limit {dc['d_crit_95']:.2f}, n = {int(dc['baseline_n'])}), tau_z = {dc['tau_z']:+.2f}; baseline: {dc['baseline_match']}")
        r["part_a_class"] = "lifetime shifted beyond baseline dispersion" if any_shift else FLAG_NOT_DISTINGUISHABLE
        if not any_shift:
            r.update(flim_flag=FLAG_NOT_DISTINGUISHABLE,
                     flag_reason=f"phasor inside the 95 % prediction region of the baseline in all {len(combos)} expected-channel x "
                                 f"excitation-line combination(s) (smallest p = {combos['phasor_p'].min():.3g})")
        if not have_ref:
            if any_shift:
                r.update(flim_flag=FLAG_PENDING, flag_reason=shift_txt + (f" || {PENDING_AGAIN}" if any_ref else ""))
            rows.append(r); continue
        # ---- part (b): fluorophore consistency from the consistency table
        if rule_mode == "none" or c_it is None or not len(c_it):
            _fill_fluo(r, NO_REF)
            r["parent_protein_context"] = ctx or "none"
            if any_shift:
                r.update(flim_flag=NO_REF,
                         flag_reason="lifetime shifted beyond baseline dispersion (" + shift_txt + "), but the direction relative to the "
                                     "fluorophore cannot be assessed: no published reference lifetime was retrieved for this treatment")
            rows.append(r); continue
        if any_shift:
            verdicts = []
            for _, cb in combos[combos["combo_shifted"].map(_b)].iterrows():
                tmp = {}
                mode, v = _reference_columns(tmp, c_it, cb["detector"], cb["excitation"], True)
                verdicts.append((v == "consistent", cb["detector"], cb["excitation"], mode, tmp))
            verdicts.sort(key=lambda x: not x[0])
            okv, det_, exc_, mode, tmp = verdicts[0]
            r.update(tmp)
            if mode is None:
                _fill_fluo(r, "not assessable: no reference evaluation for the shifted channel")
                r.update(flim_flag=FLAG_NOT_ASSESSABLE, flag_reason="lifetime shifted (" + shift_txt + ") but no reference evaluation exists for this channel")
            else:
                cls = (FLAG_CONSISTENT if okv else FLAG_SHIFTED_AWAY) if mode == "direct" else (CLASS_SUBSTITUTE if okv else CLASS_SUBSTITUTE_AWAY)
                r.update(flim_flag=cls, flag_reason=shift_txt + f" || reference: {r['fluorophore_reference']} [{r['reference_label']}]; "
                         f"{r['fluorophore_consistency']}; reference table: {ref_source}")
        else:
            mode, _ = _reference_columns(r, c_it, dc["detector"], dc["excitation"], False)
            if mode is None:
                _fill_fluo(r, "not assessable: no reference evaluation for the deciding channel")
        rows.append(r)
    fl = pd.DataFrame(rows)
    assert len(fl) == len(flim) == fl["item_id"].nunique(), "flags table must have exactly one row per FLIM acquisition"
    first = ["item_id", "session_folder", "acq_date", "image_name", "treatment", "flim_role", "flim_flag", "flag_reason", "part_a_class"]
    fl = fl[first + [c for c in fl.columns if c not in first]]
    name = f"flim_flags{tag}.csv"
    note = ("SYNTHETIC CODE TEST - fluorophore columns computed from arbitrary lifetimes, NOT findings. " if tag else "") + \
           "one row per FLIM acquisition; " + STATEMENT + ("; fluorophore consistency from " + str(ref_source) if any_ref
                                                         else "; fluorophore-consistency columns PENDING (step 3b not run on a literature table)")
    write_csv(fl, os.path.join(out_dir, name), note)
    log(f"[flags] wrote {name}: {len(fl)} rows")
    log(fl["flim_flag"].value_counts().to_string())
    return fl

# ----------------------------------------------------------------------------------------------
# QC figure of the pulse-resolved fits
# ----------------------------------------------------------------------------------------------
def step_qcplot(qc_dir, out_dir):
    import matplotlib
    matplotlib.rcdefaults()                              # not the settings of the computer (known issue 588)
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    plt.rcParams.update({"font.size": 8, "axes.spines.top": False, "axes.spines.right": False, "pdf.fonttype": 42,
                         "font.family": "DejaVu Sans"})
    ca, st, flim = load_phase1(qc_dir)
    cache = read_csv(os.path.join(out_dir, "_cache_two_pulse_fits.csv"))
    if "p2_inputs_sha256" not in cache.columns:
        log("[qcplot] WARNING: the cached fits are of version 1.3.1 or earlier and do not say with which laser lines and settings they were "
            "made: if table 03 or the section flim was changed since, run flim-flags all")
    ev = read_csv(os.path.join(out_dir, "flim_evidence_per_channel.csv"))
    path = os.path.join(out_dir, "flim_two_pulse_fit_qc.pdf")
    col = {"data": "#444444", "model": "#D55E00", "A": "#0072B2", "B": "#009E73"}
    n_pages = 0
    with PdfPages(path, metadata=_prov.pdf_metadata()) as pdf:   # no creation date (same bytes with --identical-bytes)
        for _, it in flim.iterrows():
            c_it = cache[(cache["item_id"] == it["item_id"]) & (cache["p2_status"] == "fitted")]
            if not len(c_it):
                continue
            fig, axs = plt.subplots(2, 3, figsize=(11, 5.2), sharex=True, gridspec_kw=dict(height_ratios=[3, 1], hspace=0.08))
            e_it = ev[ev["item_id"] == it["item_id"]]
            for k in (1, 2, 3):
                ax, axr = axs[0, k - 1], axs[1, k - 1]
                c = c_it[c_it["flim_channel"] == k]
                er = e_it[e_it["flim_channel"] == k].iloc[0]
                dpath = os.path.join(it["analysis_dir"], it["image_name"] + f"__flim_fit_ch{k}.csv")
                if not len(c) or not os.path.exists(dpath):
                    ax.text(0.5, 0.5, "no pulse-resolved fit", transform=ax.transAxes, ha="center"); continue
                c = c.iloc[0]
                dd = _decay_table(dpath); t = dd["t_ns"].to_numpy(float); d = dd["counts"].to_numpy(float)
                s = st[(st["item_id"] == it["item_id"]) & (st["detector"] == er["detector"])]
                lines = fit_lines(parse_excitation(s.iloc[0]["excitation"]) if len(s) == 1 else {})
                # a folder of the step sensitivity can hold the fits with the longest lifetime that it tries
                longest = [list(TAU_BOUNDS)] + ([[TAU_BOUNDS[0], T_NS]] if os.path.basename(os.path.abspath(out_dir)).startswith("_sensitivity_") else [])
                if not (c["p2_inputs_sha256"] in [fit_inputs(t, d, lines, TAU_BOUNDS=x) for x in longest] if isinstance(c.get("p2_inputs_sha256"), str)
                        else abs(c["p2_photons_hist"] - d.sum()) <= 0.5):              # the cache of 1.3.1 or earlier
                    log(f"[qcplot] WARNING: {it['item_id']}, {er['detector']}: another decay, laser line or setting since the fit: run flim-flags all")
                    ax.text(0.5, 0.5, "another decay, laser line or setting\nsince the fit: run flim-flags all", transform=ax.transAxes, ha="center"); continue
                p = np.array(json.loads(c["p2_params"])); na, nb = int(c["p2_nA"]), int(c["p2_nB"])
                bkg, ma, mb = model_counts(t, p, na, nb, parts=True)
                mu = bkg + ma + mb
                dual = nb > 0
                la = "1045 nm pulse" if dual else f"{er['excitation_lines']} nm pulse"
                ax.semilogy(t, np.clip(d, 0.5, None), ".", ms=3, color=col["data"], label="stored decay (LAS X)")
                ax.semilogy(t, np.clip(bkg + ma, 0.5, None), "-", lw=1, color=col["A"], label=la + " + background")
                if dual:
                    ax.semilogy(t, np.clip(bkg + mb, 0.5, None), "-", lw=1, color=col["B"], label=f"{int(er['ex_tunable_nm'])} nm pulse + background")
                ax.semilogy(t, np.clip(mu, 0.5, None), "-", lw=0.8, color=col["model"], label="model sum")
                ax.set_title(f"{er['detector']}  {er['band']} nm   chi2_red = {c['p2_chi2_red']:.3g}", fontsize=8)
                if k == 1:
                    ax.set_ylabel(f"photons per {1000 * BIN_NS:.0f} ps bin")
                    axr.set_ylabel("deviance\nresidual")
                ax.legend(fontsize=6, frameon=False, loc="upper right")
                axr.plot(t, _dev_res(p, t, d, na, nb), "-", lw=0.7, color=col["data"]); axr.axhline(0, lw=0.5, color="k")
                axr.set_xlabel(f"time in the {T_NS:g} ns pulse period (ns)")
            fig.suptitle(f"{it['item_id']}  {it['image_name']}  |  {it['treatment']}  |  excitation {e_it['excitation_config'].iloc[0]}\n"
                         f"pulse-resolved fit of the LAS X-stored whole-image decay  -  {CREDIT}", fontsize=8)
            fig.subplots_adjust(top=0.86, left=0.07, right=0.99, bottom=0.1)
            pdf.savefig(fig, dpi=150); plt.close(fig); n_pages += 1
    _prov.embed_pdf(path, "lmproc", "qc.flim-flags")          # incremental update, pages untouched
    log(f"[qcplot] wrote flim_two_pulse_fit_qc.pdf ({n_pages} pages)")
    return path

# ----------------------------------------------------------------------------------------------
# self-test on synthetic data
# ----------------------------------------------------------------------------------------------
def selftest():
    rng = np.random.default_rng(1)
    t = (np.arange(127) + 0.5) * BIN_NS
    # 1. two-pulse decay with known components
    truth = [50.0, 1.5, 7.96, 0.05, math.log(6e5), math.log(4e5), 0.3, 2.0, math.log(1e5), math.log(1e5), 0.5, 3.0]
    d = rng.poisson(model_counts(t, np.array(truth), 2, 2)).astype(float)
    r = fit_two_pulse_channel(t, d, dict(fixed_nm=1045, tunable_nm=920))
    ta_true = 0.6 * 0.3 + 0.4 * 2.0; tb_true = 0.5 * 0.5 + 0.5 * 3.0
    log(f"[selftest] two-pulse fit: tau_int A {r['pA_tau_int']:.3f} (true {ta_true:.3f}), B {r['pB_tau_int']:.3f} (true {tb_true:.3f}), "
        f"delta {r['p2_delta_ns']:.3f} (true 7.960), chi2_red {r['p2_chi2_red']:.2f}")
    assert abs(r["pA_tau_int"] / ta_true - 1) < 0.05 and abs(r["pB_tau_int"] / tb_true - 1) < 0.10
    assert abs(r["p2_delta_ns"] - 7.96) < 0.02 and 0.7 < r["p2_chi2_red"] < 1.4
    ga, sa = 0.6 * np.array(phasor_of_tau(0.3)) + 0.4 * np.array(phasor_of_tau(2.0))
    assert abs(r["pA_g"] - ga) < 0.01 and abs(r["pA_s"] - sa) < 0.01
    # 1b. reversed dominance (pulse B dominant) and single pulse
    truth2 = [20.0, 1.5, 7.96, 0.05, math.log(5e4), 1.0, math.log(2e6), 0.8]
    d2 = rng.poisson(model_counts(t, np.array(truth2), 1, 1)).astype(float)
    r2 = fit_two_pulse_channel(t, d2, dict(fixed_nm=1045, tunable_nm=920))
    log(f"[selftest] dominant lagging pulse: share A {r2['pA_frac']:.4f} (true {5e4 / 2.05e6:.4f}), tau B {r2['pB_tau_int']:.3f} (true 0.800)")
    assert abs(r2["pA_frac"] - 5e4 / 2.05e6) < 0.005 and abs(r2["pB_tau_int"] - 0.8) < 0.03
    truth3 = [10.0, 1.5, 7.96, 0.05, math.log(1e6), 2.5]
    d3 = rng.poisson(model_counts(t, np.array(truth3 + []), 1, 0)).astype(float)
    r3 = fit_two_pulse_channel(t, d3, dict(fixed_nm=None, tunable_nm=920))
    log(f"[selftest] single pulse: tau {r3['pA_tau_int']:.3f} (true 2.500)")
    assert abs(r3["pA_tau_int"] - 2.5) < 0.05
    # 2. phasor of a mono-exponential
    g, s = phasor_of_tau(1.0 / OMEGA); assert abs(g - 0.5) < 1e-12 and abs(s - 0.5) < 1e-12
    # 3. unmixing recovers a known fraction with zero residual
    B = np.array([0.9, 0.2]); R = np.array(phasor_of_tau(3.0)); P = 0.7 * B + 0.3 * R
    u = unmix_two_component(P, B, R, np.diag([1e-4, 1e-4]), 7)
    assert abs(u["f"] - 0.3) < 1e-12 and u["residual"] < 1e-12 and u["toward"] and u["residual_small"]
    # 4. the 95 % prediction region has ~5 % false positives under the null (n = 7 and n = 4)
    for n in (7, 4):
        fp = np.mean([hotelling_prediction(x[-1], x[:-1])["p"] < ALPHA for x in rng.normal(size=(4000, n + 1, 2))])
        log(f"[selftest] Hotelling prediction region, n = {n}: false-positive rate {fp:.3f} (nominal {ALPHA})")
        assert 0.03 < fp < 0.07
    # 5. permutation test separates shifted groups and not identical ones
    a = rng.normal(size=(5, 2)); b = rng.normal(size=(7, 2))
    p_same = permutation_test(a, b)["p"]; p_diff = permutation_test(a, b + 5.0)["p"]
    log(f"[selftest] permutation test: same population p = {p_same:.3f}; shifted by 5 SD p = {p_diff:.4f}")
    assert p_diff < 0.01 and 0 < p_same <= 1
    log("[selftest] all tests passed")

# ----------------------------------------------------------------------------------------------
# sensitivity of the flags to the analysis settings that were varied during development
# ----------------------------------------------------------------------------------------------
def _made_from(folder) -> set:
    t = read_csv(os.path.join(folder, "_cache_two_pulse_fits.csv"))
    return set(map(tuple, t.reindex(columns=["item_id", "flim_channel", "p2_inputs_sha256"]).astype(str).to_numpy()))

def step_sensitivity(qc_dir, out_dir):
    """Recompute the flags under the alternative settings that were tried while the pulse-resolved layer was
    developed, so that the effect of every such choice is visible (see FLIM_FLAG_METHODS.md, 'Analysis history')."""
    import shutil
    global MINOR_PULSE_FRAC, TAU_BOUNDS
    keep = (MINOR_PULSE_FRAC, TAU_BOUNDS)
    period = f"{T_NS:g}".replace(".", "p")                       # 12p5 at 80 MHz
    settings = [("reported", keep[0], keep[1][1], None, None),
                ("minor_5pct", 0.05, keep[1][1], "_sensitivity_minor_pulse_5pct", "main"),
                (f"taumax_{period}", keep[0], T_NS, f"_sensitivity_tau_max_{period}ns", None),
                (f"minor_5pct_taumax_{period}", 0.05, T_NS, f"_sensitivity_minor_5pct_tau_max_{period}ns", f"_sensitivity_tau_max_{period}ns")]
    flags = {}
    try:
        for name, frac, tmax, sub, fit_from in settings:
            if sub is None:
                flags[name] = read_csv(os.path.join(out_dir, "flim_flags.csv")); continue
            d = os.path.join(out_dir, sub); os.makedirs(d, exist_ok=True)
            shutil.copyfile(os.path.join(out_dir, "_cache_perpixel_phasor_spread.csv"), os.path.join(d, "_cache_perpixel_phasor_spread.csv"))
            if fit_from is not None:
                src_dir = out_dir if fit_from == "main" else os.path.join(out_dir, fit_from)
                shutil.copyfile(os.path.join(src_dir, "_cache_two_pulse_fits.csv"), os.path.join(d, "_cache_two_pulse_fits.csv"))
            MINOR_PULSE_FRAC = frac; TAU_BOUNDS = (keep[1][0], tmax)
            log(f"[sensitivity] setting '{name}': minor-pulse threshold {frac:g}, lifetime upper bound {tmax:g} ns -> {sub}")
            step_evidence(qc_dir, d, refit=fit_from is None)
            if fit_from == "main" and _made_from(out_dir) != _made_from(d):
                log("[sensitivity] WARNING: the fits behind flim_flags.csv, the reported setting, were made from other decays, laser lines or "
                    "settings, or by version 1.3.1 or earlier: run flim-flags all, then sensitivity again")
            step_baseline(d); step_shift(qc_dir, d)
            flags[name] = step_flags(qc_dir, d)
    finally:
        MINOR_PULSE_FRAC, TAU_BOUNDS = keep
    base = flags["reported"][["item_id", "treatment", "flim_role"]].copy()
    for name, f in flags.items():
        f = f.set_index("item_id")
        base[f"flag__{name}"] = base["item_id"].map(f["flim_flag"])
        for c in ("deciding_detector", "deciding_excitation", "baseline_n", "mahalanobis_d", "d_crit_95", "phasor_p", "n_combinations_tested"):
            base[f"{c}__{name}"] = base["item_id"].map(f[c]) if c in f.columns else np.nan
    # the class of the shift: `reference` is not run with the alternative settings, so their flags stay pending
    shift = pd.DataFrame({name: base["item_id"].map(f.set_index("item_id")["part_a_class"]) for name, f in flags.items()})
    base["flag_differs_between_settings"] = shift.nunique(axis=1) > 1
    write_csv(base, os.path.join(out_dir, "flim_flags_sensitivity.csv"),
              "flags under the reported setting and under the alternative settings tried during development "
              f"(minor-pulse threshold 5 % instead of {100 * keep[0]:g} %; lifetime upper bound {T_NS:g} ns instead of {keep[1][1]:g} ns); "
              "flag_differs_between_settings compares the class of the shift (part_a_class of the flags tables)")
    log(f"[sensitivity] wrote flim_flags_sensitivity.csv; acquisitions whose flag differs between settings: "
        f"{int(base['flag_differs_between_settings'].sum())} of {len(base)}")
    return base

# ----------------------------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m lmproc.qc flim-flags", allow_abbrev=False, description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=["all", "evidence", "baseline", "shift", "reference", "flags", "qcplot", "selftest", "sensitivity", "_fitworker"])
    ap.add_argument("--qc", "--qc-dir", dest="qc_dir", default=None, help="QC folder with the input tables 03 and 04 (required except selftest)")
    ap.add_argument("--out-dir", default=None, help="output folder, created (required except selftest)")
    ap.add_argument("--config", default=None, help="YAML configuration (lmproc.qc.config; section flim)")
    ap.add_argument("--table", default=None, help="reference_lifetimes.csv for step reference")
    ap.add_argument("--synthetic", action="store_true", help="step reference on the built-in SYNTHETIC test table")
    ap.add_argument("--refit", action="store_true", help="recompute the pulse-resolved fits (ignore cache)")
    ap.add_argument("--recompute-pixel-spread", action="store_true", help="re-read the per-pixel phasor maps (ignore cache)")
    a = ap.parse_args(argv)
    if stats is None:
        print("flim-flags needs the package scipy: python -m pip install 'improc-microscopy[qc]'", file=sys.stderr)
        return 2
    if a.step == "selftest":
        selftest(); return 0
    if a.step == "_fitworker":              # internal: worker process of fit_all_decays (--table = input, --out-dir = output file)
        _fit_worker(a.table, a.out_dir); return 0
    if not a.qc_dir or not a.out_dir:
        ap.error("--qc and --out-dir are required for this step")
    from lmproc.qc.config import load_config, require
    from lmproc.qc.guards import refuse_inside_repository
    refuse_inside_repository({"--out-dir": a.out_dir})
    cfg = load_config(a.config)
    if a.step in ("all", "baseline", "shift", "reference", "flags", "sensitivity"):
        require(cfg, "flim.rng_seed")
    configure(cfg)
    os.makedirs(a.out_dir, exist_ok=True)
    if os.path.exists(os.path.join(a.qc_dir, "04_control_assignment.csv")) and not len(load_phase1(a.qc_dir)[2]):      # since 1.4.1; before, a traceback (KeyError)
        filled = [n for n in sorted(os.listdir(a.out_dir)) if n.startswith("flim_") and n.endswith(".csv") and has_rows(os.path.join(a.out_dir, n))]
        if filled:
            print(f"flim-flags: table 04 has no row with flim = y now, and {a.out_dir} holds the lifetimes of an earlier run ({', '.join(filled)}). Nothing was changed. "
                  "Correct the column flim of table 04, or move the earlier tables away", file=sys.stderr)
            return 1
        n = len(write_empty_tables(a.out_dir))
        log(f"flim-flags: no FLIM image in table 04 (no row with flim = y), so there is no lifetime to compute. {n} tables without rows written to {a.out_dir}")
        return 0
    px_failed = []
    if a.step in ("all", "evidence"):
        ev, _ = step_evidence(a.qc_dir, a.out_dir, refit=a.refit, recompute_px=a.recompute_pixel_spread)
        from lmproc.qc.guards import write_inputs_of_flags
        write_inputs_of_flags(a.qc_dir, "flim-flags", a.out_dir)          # so that consolidate sees that table 03 or 04 was changed (known issue 477)
        if "ph_px_error" in ev.columns:
            px_failed = sorted(ev.loc[ev["ph_px_error"].notna(), "item_id"].astype(str).unique())
    if a.step in ("all", "baseline"):
        step_baseline(a.out_dir)
    if a.step in ("all", "shift"):
        step_shift(a.qc_dir, a.out_dir)
    if a.step in ("all", "flags"):
        step_flags(a.qc_dir, a.out_dir)
    if a.step == "reference":
        step_reference(a.qc_dir, a.out_dir, table=a.table, synthetic=a.synthetic)
    if a.step in ("all", "qcplot"):
        step_qcplot(a.qc_dir, a.out_dir)
    if a.step == "sensitivity":
        step_sensitivity(a.qc_dir, a.out_dir)
    if px_failed:                       # recorded read errors are failures, not a silent NaN
        print(f"FAILED: per-pixel phasor maps not read for {len(px_failed)} acquisition(s) (ph_px_error in "
              f"flim_evidence_per_channel.csv): {', '.join(px_failed)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
