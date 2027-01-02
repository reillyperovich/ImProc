# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.flim - fluorescence-lifetime (TCSPC FLIM) analysis of Leica LAS X
(Stellaris / FALCON) acquisitions stored in .lif/.lifext files.

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060. Methods text with all
equations, assumptions and limitations: docs/lmproc/FLIM_METHODS.md. Every parameter
lives in config/lmproc/blocks/flim.yaml (key `flim`; in a run configuration it is the
section `analysis.flim`); DEFAULTS below are used only for keys missing from an
older config and are identical to that file.

PUBLIC INTERFACE (called by the `analyse` step of lmproc.cli)
    find_flim_acquisitions(lif_path) -> list[dict]
    analyse_lif_flim(lif_path, image_path, out_dir, base, cfg, um_per_px) -> list[dict]

WHAT THE RESULTS ARE (INTERPRETATION below; written into every fit caption, the fits
table notes and <base>__flim_summary.json)
    Screening estimates. The instrument response function (IRF) is modelled, not
    measured: a Gaussian or exponentially modified Gaussian whose parameters are fitted to
    the sample decay itself, with no reference dye. Every own fit carries a quality flag
    (`quality`: ok, or poor with the reasons); read each lifetime with it.

WHAT IS ANALYSED, AND FROM WHICH DATA (read this before using the numbers)
    A. LAS X results. The FLIM-analysis child images LAS X stores under each
       raw acquisition (FlimDecayTime/Amplitude/Intensity per component,
       FlimMeanDecayTime, ChiSquare, IRF shift/background, tail offset, Fast
       Flim, Phasor Real/Imaginary/Intensity/Mask/Plot) and the fit model and
       parameters stored in the acquisition XML (FlimData/LifetimeDecays/
       FitFlim). These are LAS X's numbers, reported as such.
    B. Own decay-curve fits. Every lifetime this module reports as "fitted" is
       an IRF-reconvolution Poisson maximum-likelihood fit to a photon-count
       decay histogram (mono/bi[/tri]-exponential, Gaussian IRF with fitted
       shift and width, constant background, periodic-excitation pile-up).
       Histogram source, in order of preference:
         1. raw per-pixel TCSPC histograms (a `HistogramSource`: PicoQuant PTU
            exported from LAS X, or any decoded Z,C,Y,X,H array/memmap) -
            summed over a stated intensity mask, streamed plane by plane;
         2. the per-channel whole-image decay histogram LAS X stores in the
            acquisition XML (FlimData/LifetimeDecays/RawDataFrequency, integer
            photon counts per TCSPC bin, all pixels, LAS X thresholds as
            stored). This is the source for Stellaris .lif files whose raw
            photon streams are in LAS X's proprietary 'LMSRAW' /
            'LMSCOMPRESSED' formats, which liffile does not decode (Leica has
            stated that decoding is not permitted for patent reasons) and
            which this module therefore does not attempt to decode.
    C. Phasor. Phasor of the fitted histogram (phasorpy phasor_from_signal on
       axis H at the bin-centre phases), calibrated WITHOUT a reference dye by
       the phasor of the fitted Gaussian IRF passed through the identical
       binning (stated in every output); per-pixel phasors from raw histograms
       when a HistogramSource exists, else LAS X's per-pixel 'Phasor Real /
       Imaginary' maps (verified to be uncalibrated raw-frame phasors, see
       `lasx_phasor_frame_check`) re-calibrated with the same IRF phasor.
       Phasor lifetimes are APPARENT (phase / modulation) and are labelled so;
       the fitted values of B are the reported lifetimes.

Images are never adjusted non-linearly: lifetime maps are colour-coded
linearly between stated percentiles and their brightness is the linear photon
count (0..stated percentile, clipped). Display panels may be block-binned to
at most `display.max_px` pixels (intensity summed, lifetime intensity-weighted;
stated in the sidecar) and every image panel carries a calibrated scale bar
from lmproc.scalebar (no bar + stated reason if uncalibrated).
"""
from __future__ import annotations

import copy
import csv
import datetime
import hashlib
import json
import math
import os
import platform
import re
import sys
import warnings
import xml.etree.ElementTree as ET

import numpy as np

from improc import provenance as _prov   # disclosed provenance record in metadata (docs/PROVENANCE.md)

AUTHOR = "Reilly Perovich, ORCID 0009-0002-2767-9060"
# What the own fits are: stated in every fit caption, the notes of the fits table and the summary JSON.
INTERPRETATION = ("screening estimates: the instrument response (IRF) is modelled, not measured (Gaussian or EMG "
                  "fitted to the sample decay itself; no reference dye); read every lifetime with its quality flag")

# ---------------------------------------------------------------------------
# configuration (mirrors config/lmproc/blocks/flim.yaml; see comments there)
# ---------------------------------------------------------------------------
DEFAULTS = {
    "max_ram_gb": 8.0,
    "display": {
        "max_px": 1024,
        "intensity_percentile": 99.5,
        "tau_percentiles": [2.0, 98.0],
        "tau_cmap": "viridis",
        "map_cmap": "magma",
        "dpi": 300,
        "font_sizes": [8, 7, 6],
    },
    "lasx": {
        "min_photons_per_pixel": 10,
        "hist_bins": 100,
        "unit_check_rtol": 0.02,
        "render_phasor_plot": True,
    },
    "fit": {
        "source": "auto",
        "models": [1, 2, 3],
        "satellite": "auto",
        "satellite_min_rel_height": 0.001,
        "satellite_min_local_jump": 0.3,
        "satellite_min_delay_ns": 1.5,
        "satellite_z": 5.0,
        "irf_models": ["gaussian", "emg"],
        "tau_irf_seed_ns": 0.1,
        "tau_irf_bounds_ns": [0.003, 2.0],
        "n_workers": 6,
        "tail_models": [1, 2, 3],
        "tail_start_fwhm": 5.0,
        "tail_end_ns": None,
        "tail_satellite_exclusion_fwhm": [3.0, 5.0],
        "t0_seed": "lasx_calculated_irf",
        "sigma_seed_ns": 0.08,
        "sigma_bounds_ns": [0.005, 1.0],
        "tau_bounds_ns": [0.01, 50.0],
        "background": True,
        "bin_nodes": 4,
        "fit_window_ns": None,
        "estimator": "poisson_mle",
        "n_starts": 6,
        "max_starts": 10,
        "max_iter": 400,
        "rel_tol": 1e-9,
        "criterion": "aic",
        "delta_criterion_min": 10.0,
        "min_amplitude_z": 2.0,
        "min_tau_ratio": 1.15,
        "bound_rtol": 0.01,
        "min_photons": 10000,
        "max_relative_se": 0.2,
        "chi2_red_range": [0.8, 1.5],
        "sub_bin_factor": 0.5,
        "headline_default": "tau_amp",
        "mask_min_photons_per_pixel": 20,
        "z_mode": "sum_all_z",
    },
    "phasor": {
        "harmonic": 1,
        "median_size": 3,
        "median_repeat": 1,
        "min_photons_per_pixel": 20,
        "subtract_background_summed": True,
        "calibration": "fitted_gaussian_irf",
        "frame_check_tol": 0.01,
        "hist_bins": 256,
    },
    "ptu": {
        "search_dirs": [],
        "name_pattern": "{image_path_safe}.ptu",
    },
}


def settings(cfg: dict | None) -> dict:
    """Merge cfg['flim'] (or cfg itself when it is already the flim block)
    over DEFAULTS, one level deep for the sub-blocks. (Up to 1.4.0 a block
    without fit, phasor and lasx was not read, KNOWN_ISSUES 183.)"""
    cfg = cfg or {}
    blk = cfg.get("flim", cfg if any(k in DEFAULTS for k in cfg) else {})
    out = copy.deepcopy(DEFAULTS)
    for k, v in (blk or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k].update(v)
        else:
            out[k] = v
    return out


class FlimFileError(ValueError):
    """The .lif file cannot be opened / has no images (e.g. 1 KB LAS X stubs)."""


# ---------------------------------------------------------------------------
# XML helpers
# ---------------------------------------------------------------------------
def _tx(el, tag, default=None):
    if el is None:
        return default
    x = el.find(tag)
    return default if x is None or x.text is None else x.text.strip()


def _fl(el, tag, default=None):
    v = _tx(el, tag)
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _floats(el, tag) -> np.ndarray:
    v = _tx(el, tag, "")
    return np.array([float(s) for s in v.split()], dtype=np.float64) if v else np.zeros(0)


# LAS X FLIM-analysis child names: 'FlimDecayTime 2 ch3', 'ChiSquare 1 ch1', ...
_CHILD_RE = re.compile(r"^(?P<kind>Flim[A-Za-z]+|ChiSquare) (?P<comp>\d+) ch(?P<ch>\d+)$")
_PM_RE = re.compile(r"^Pattern Matching Scatter Plot Channel (?P<ch>\d+)$")
# multi-channel (C,Y,X) children: one plane per FLIM channel
_STACK_KINDS = {"Intensity", "Fast Flim", "Standard Deviation", "Phasor Real", "Phasor Imaginary",
                "Phasor Intensity", "Phasor Mask", "Phasor Plot"}
# kinds that carry a time (lifetime-like) quantity; F16 factor 1e9 => stored ns
# LAS X writes 0 into fit-result maps for pixels it did not fit (below its
# ImageFitThreshold); these are NaN (not fitted) in lmproc, counted per map.
ZERO_IS_NOT_FITTED = {"FlimDecayTime", "FlimMeanDecayTime", "FlimMeanPhotonArivalTime", "ChiSquare"}
TIME_KINDS = {"FlimDecayTime", "FlimMeanDecayTime", "FlimMeanPhotonArivalTime",
              "FlimInstrumentResponseFunctionShift", "Fast Flim", "Standard Deviation"}


def parse_child_name(name: str) -> dict:
    """{'kind', 'component' (1-based or None), 'channel' (0-based or None)}."""
    m = _CHILD_RE.match(name)
    if m:
        return {"kind": m["kind"], "component": int(m["comp"]), "channel": int(m["ch"]) - 1}
    m = _PM_RE.match(name)
    if m:
        return {"kind": "Pattern Matching Scatter Plot", "component": None, "channel": int(m["ch"]) - 1}
    return {"kind": name, "component": None, "channel": None}



IRF_NAMES = {"gaussian": "Gaussian", "emg": "EMG"}


def irf_words(fit: dict) -> str:
    """The response of the selected fit, by which the phasor is divided, in words. Up to 1.4.0 the text was "Gaussian" for both."""
    return f"fitted {IRF_NAMES.get(fit['irf_model'], fit['irf_model'])} IRF (t0, sigma{', tau_irf' if fit['irf_model'] == 'emg' else ''})"


def recorded_laser_lines(xe) -> list:
    """Excitation lines recorded ACTIVE (IntensityDev > 0) in the LAS X hardware settings of one image.

    Input : the XML element of a LAS X image (liffile `xml_element`), or None.
    Reads : Data/Image/Attachment[@Name='HardwareSetting'] -> ATLConfocalSettingDefinition (main setting and every
            sequential setting) -> AotfList/Aotf/LaserLineSetting (LaserLine, IntensityDev), with the laser names of
            LaserArray/Laser (via lmproc.spectral).
    Output: one entry per WAVELENGTH (the same line is often stored in several settings with values that differ in the
            last digits): {wavelength_nm, intensity_percent (highest recorded), intensity_percent_all (every recorded
            value, rounded to 3 decimals), aotf, laser}; sorted by intensity (highest first, then wavelength); [] when
            the element or the setting is absent. Nothing is assumed about the instrument: [] means "not recorded".
    """
    from . import spectral as spx
    if xe is None:
        return []
    main, seqs = spx._hw(xe)
    by_wl = {}
    for d in ([main] if main is not None else []) + list(seqs):
        for l in spx._lasers_of(d, 0.0):
            wl, it = float(l["wavelength_nm"]), float(l["intensity_percent"])
            e = by_wl.setdefault(wl, dict(wavelength_nm=wl, intensity_percent=it, intensity_percent_all=set(),
                                          aotf=l.get("aotf"), laser=l.get("laser", "")))
            e["intensity_percent_all"].add(round(it, 3))
            if it > e["intensity_percent"]:
                e["intensity_percent"] = it
            if not e["laser"] and l.get("laser"):
                e["laser"] = l["laser"]
    out = []
    for e in by_wl.values():
        e["intensity_percent_all"] = sorted(e["intensity_percent_all"])
        out.append(e)
    return sorted(out, key=lambda l: (-l["intensity_percent"], -l["wavelength_nm"]))


def format_laser_lines(lines: list) -> str:
    """'1045 nm at 16.6 % and 920 nm at 1 %' (highest recorded intensity of each line, 3 significant digits; a line
    recorded at clearly different intensities in different settings is written as a range, e.g. '920 nm at 8-10 %')."""
    parts = []
    for l in lines:
        vals = l.get("intensity_percent_all") or [l["intensity_percent"]]
        lo, hi = min(vals), max(float(l["intensity_percent"]), max(vals))
        txt = f"{hi:.3g}" if hi - lo < 0.05 * max(hi, 1e-12) else f"{lo:.3g}-{hi:.3g}"
        parts.append(f"{float(l['wavelength_nm']):g} nm at {txt} %")
    return " and ".join(parts)


def satellite_note(sel: dict, lines: list) -> str:
    """Text recorded with a fit that needed the satellite (second-peak) term.

    The first sentence states the fitted satellite peak; the second interprets it ONLY from the excitation lines
    recorded active for this acquisition (`recorded_laser_lines`):
      >= 2 lines : ' HYPOTHESIS (not established; facility to confirm): ...' a second recorded excitation line;
      1 line     : ' NOTE: ...' the recorded settings do not support a second-laser explanation;
      0 lines    : ' NOTE: ...' no active line recorded.
    lmproc.qc.lifetime keeps the text before ' HYPOTHESIS' or ' NOTE'.
    """
    peak = (f"satellite peak at t1 = {sel['t1_ns']:.3f} ns (t1 - t0 = {sel['t1_ns'] - sel['t0_ns']:.2f} ns, "
            f"r = {sel['r_satellite']:.4f}).")
    if len(lines) >= 2:
        return (peak + " HYPOTHESIS (not established; facility to confirm): pulses of a second recorded excitation "
                f"line arriving with a time offset (recorded active lines {format_laser_lines(lines)})")
    if len(lines) == 1:
        return (peak + f" NOTE: only one excitation line is recorded active ({format_laser_lines(lines)}); the recorded "
                "settings do not support a second-laser explanation")
    return peak + " NOTE: no active excitation line is recorded in the acquisition settings"


def _image_tree(lif) -> tuple:
    """
    (images_by_element, nearest_image_ancestor) from the EXACT, case-sensitive
    XML nesting via lmproc.catalog.xml_image_parents (the rule the catalogue
    uses). liffile 2026.2.16 `parent_image` resolves the parent by a
    case-INSENSITIVE path lookup and can map the children of 'a_1/FLIM' to
    'A_1/FLIM' when both images exist; it is never used here.
    """
    from .catalog import xml_image_parents
    images = list(lif.images)
    parents = xml_image_parents(images, getattr(lif, "xml_element", None))
    by_el = {im.xml_element: im for im in images}
    by_el_id = {id(im.xml_element): im for im in images}

    def ancestor(el):
        im = by_el_id.get(id(el))
        return parents.get(id(im)) if im is not None else None
    return by_el, ancestor


def _open_lif(lif_path: str):
    import liffile
    if not os.path.isfile(lif_path):
        raise FlimFileError(f"{lif_path}: no such file")
    try:
        lif = liffile.LifFile(lif_path)
    except Exception as exc:   # stubs of ~1 KB raise here
        raise FlimFileError(f"{lif_path}: cannot be read by liffile ({type(exc).__name__}: {exc})") from exc
    try:
        n = len(lif.images)
    except Exception as exc:
        lif.close()
        raise FlimFileError(f"{lif_path}: image list unreadable ({exc})") from exc
    if n == 0:
        lif.close()
        raise FlimFileError(f"{lif_path}: contains no images (empty LAS X project stub)")
    return lif


def _detectors(flim_im) -> list:
    """Photon-counting detectors of the raw acquisition (RawData/Sequence)."""
    seq = flim_im.attrs["RawData"].get("Sequence", {})
    items = seq.get("SequenceItem", [])
    items = items if isinstance(items, list) else [items]
    out = []
    for it in items:
        d = (it.get("Detectors") or {}).get("Detectors", [])
        d = d if isinstance(d, list) else [d]
        for x in d:
            out.append({k: x.get(k) for k in ("Name", "Identifier", "Detector", "ColorPalette",
                                               "DataType", "DeadTime", "Emission", "Excitation")})
    return out


def _detection_windows(container_el) -> dict:
    """{detector Identifier (str): [(begin_nm, end_nm), ...]} from the LAS X
    HardwareSetting MultiBand entries of the image holding the acquisition
    (Channel attribute == detector Identifier). Unique windows only."""
    out = {}
    if container_el is None:
        return out
    for mb in container_el.findall("./Data/Image/Attachment[@Name='HardwareSetting']//MultiBand"):
        ch = mb.get("Channel")
        try:
            w = (round(float(mb.get("LeftWorld")), 2), round(float(mb.get("RightWorld")), 2))
        except (TypeError, ValueError):
            continue
        out.setdefault(ch, [])
        if w not in out[ch]:
            out[ch].append(w)
    return out


def _skip_channel(det: dict) -> str:
    """Reason to skip a detector (transmitted light / auxiliary), else ''."""
    n = (det.get("Name") or "").lower()
    if "trans" in n or n.startswith("tl") or "aux" in n or det.get("DataType") in ("FlimAux", "FLIM_AUX"):
        return f"non-photon-counting channel '{det.get('Name')}'"
    return ""


def find_flim_acquisitions(lif_path: str) -> list[dict]:
    """
    Every raw TCSPC acquisition (liffile LifFlimImage) in `lif_path`, with
    its LAS X analysis children mapped by XML containment. Raises
    FlimFileError for unreadable/empty files (caller lists them).

    Each record: path, name, uuid, dims, shape, sizes, raw_format,
    raw_decodable (False for LMSRAW/LMSCOMPRESSED), raw_note, frequency_mhz,
    tcspc_resolution_s, number_bins_in_period, voxel_size_um (x, y, z),
    detectors, detection_windows_nm, n_flim_channels, has_stored_decays,
    parent (image path of the element that contains the acquisition, or
    None), children: [{path, name, kind, component, channel, dims, shape,
    dtype}], children_kinds (sorted unique kinds).
    """
    import liffile
    lif = _open_lif(lif_path)
    try:
        by_el, ancestor = _image_tree(lif)
        flims = [im for im in lif.images if isinstance(im, liffile.LifFlimImage)]
        kids = {}
        for im in lif.images:
            a = ancestor(im.xml_element)
            if a is not None:
                kids.setdefault(id(a), []).append(im)
        out = []
        for f in flims:
            ra = f.attrs["RawData"]
            fmt = ra.get("Format")
            ds = f.xml_element.find("./Data/SingleMoleculeDetection/Dataset")
            fd = ds.find("FlimData") if ds is not None else None
            decs = fd.findall("LifetimeDecays/LifetimeDecays") if fd is not None else []
            par = ancestor(f.xml_element)
            ch = []
            for c in kids.get(id(f), []):
                pc = parse_child_name(c.name)
                ch.append({"path": c.path, "name": c.name, **pc, "dims": "".join(c.dims),
                           "shape": tuple(int(s) for s in c.shape), "dtype": str(c.dtype)})
            dets = _detectors(f)
            out.append({
                "lif_path": lif_path, "path": f.path, "name": f.name, "uuid": f.uuid,
                "dims": "".join(f.dims), "shape": tuple(int(s) for s in f.shape),
                "sizes": dict(f.sizes), "raw_format": fmt,
                "raw_decodable": False if fmt in ("LMSRAW", "LMSCOMPRESSED") else None,
                "raw_note": ("LAS X proprietary raw photon format; not decoded (liffile: "
                             "'patent-pending'); export PTU from LAS X FLIM/FCS for per-pixel analysis")
                if fmt in ("LMSRAW", "LMSCOMPRESSED") else "",
                "frequency_mhz": f.frequency, "tcspc_resolution_s": f.tcspc_resolution,
                "number_bins_in_period": f.number_bins_in_period,
                "voxel_size_um": tuple((ra.get("VoxelSize" + a) or 0) * 1e6 for a in "XYZ"),
                "frame_repetitions": ((ra.get("Sequence") or {}).get("SequenceItem") or {}).get("FrameRepetitions")
                if isinstance((ra.get("Sequence") or {}).get("SequenceItem"), dict) else None,
                "detectors": dets,
                "detection_windows_nm": _detection_windows(par.xml_element if par is not None else None),
                "n_flim_channels": int(_fl(fd, "LifetimeDecays/NumberChannels", len(dets)) or len(dets)),
                "has_stored_decays": len(decs) > 0,
                "parent": par.path if par is not None else None,
                "children": ch,
                "children_kinds": sorted({c["kind"] for c in ch}),
            })
        return out
    finally:
        lif.close()


# ---------------------------------------------------------------------------
# A. LAS X results
# ---------------------------------------------------------------------------
def _f16_factor(el) -> float:
    a = el.find("./Data/Image/Attachment[@Name='F16']")
    if a is None:
        return 1.0
    try:
        return float(a.get("FactorF32ToF16"))
    except (TypeError, ValueError):
        return 1.0


def read_child(im) -> tuple:
    """
    (array float64 in LAS X internal SI units, info). LAS X stores float16
    images as f16 = f32 x FactorF32ToF16 (attachment 'F16'); f32 = f16 /
    factor. For time kinds the SI unit is seconds; this is VERIFIED per image
    against the XML statistics in `unit_check` (never assumed).
    """
    a = np.asarray(im.asarray(), dtype=np.float64)
    fac = _f16_factor(im.xml_element)
    if str(im.dtype) == "float16" and fac not in (0.0, 1.0):
        a = a / fac
    return a, {"f16_factor": fac, "dtype": str(im.dtype), "dims": "".join(im.dims), "shape": tuple(im.shape)}


def xml_image_stats(fd) -> dict:
    """{UniqueIdentifier: {'min','max','mean','identifier','component'}} from
    FlimData/Images/Images (fit-parameter images) and the Intensity/FastFlim
    blocks, in LAS X internal SI units, for unit verification."""
    out = {}
    if fd is None:
        return out
    for e in fd.findall("Images/Images"):
        chs = e.findall("Channels")
        out[_tx(e, "UniqueIdentifier")] = {
            "identifier": _tx(e, "Identifier"), "component": _tx(e, "ComponentIndex"),
            "min": [_fl(c, "Minimum") for c in chs], "max": [_fl(c, "Maximum") for c in chs]}
    for tag in ("FastFlimImage", "IntensityImage"):
        e = fd.find(tag)
        if e is not None:
            chs = e.findall("Channels")
            out[_tx(e, "UniqueIdentifier")] = {
                "identifier": tag, "mean": [_fl(c, "Mean") for c in chs],
                "max": [_fl(c, "Maximum") for c in chs], "min": [None] * len(chs),
                "offset": [_fl(c, "IntensityOffset") for c in chs]}
    return out


def unit_check(arr, uuid, stats, chan_index, kind, rtol) -> dict:
    """Compare the decoded child with the XML statistics of the same
    UniqueIdentifier. Returns {'status','unit','detail'}; status is 'verified',
    'mismatch' or 'unverified (...)'."""
    si_unit = "s" if kind in TIME_KINDS else "1 (counts or dimensionless; XML Unit empty)"
    st = stats.get(uuid)
    if st is None:
        return {"status": "unverified (no XML statistics for this image)", "unit": si_unit, "detail": ""}
    i = chan_index if chan_index is not None else 0
    fin = arr[np.isfinite(arr)]
    if fin.size == 0:
        return {"status": "unverified (no finite pixels)", "unit": si_unit, "detail": ""}
    pairs = []
    for key, val in (("max", float(fin.max())), ("min", float(fin.min()))):
        ref = (st.get(key) or [None])[i] if i < len(st.get(key) or []) else None
        if ref is not None and ref != 0:
            pairs.append((key, val, ref))
    if not pairs:
        return {"status": "unverified (XML statistics empty)", "unit": si_unit, "detail": ""}
    ok = all(abs(v / r - 1) <= rtol or abs(v - r) <= rtol * max(abs(r), 1e-30) for _, v, r in pairs)
    if not ok and float(np.abs(fin).max()) == 0.0 and all(abs(r) < 1e-12 for _, _, r in pairs):
        ok = True     # an all-zero map; XML stores +-5e-16 for it
    det = "; ".join(f"{k}: image {v:.6g} vs XML {r:.6g}" for k, v, r in pairs)
    return {"status": "verified" if ok else "mismatch", "unit": si_unit, "detail": det}


def lasx_fit_table(fd) -> list[dict]:
    """
    Long table of the LAS X decay fits stored in the acquisition XML, one row
    per (channel, parameter): value, SD, type, validity, units (s for times,
    photons for amplitudes/intensities as LAS X defines them), model name,
    number of components, fit window, LAS X chi-square. Plus derived rows
    computed HERE from the LAS X parameters (labelled source='computed from
    LAS X parameters'): tau_amp, tau_int, and the relative difference of
    LAS X FlimMeanDecayTime from tau_amp (verifies the weighting convention).
    They are left out for a fit that LAS X never made, whose parameters are
    starting values (known issue 564).
    """
    rows = []
    if fd is None:
        return rows
    for L in fd.findall("LifetimeDecays/LifetimeDecays"):
        ch = int(_fl(L, "Channel", -1))
        fm = L.find("FitFlim/FitModel")
        base = {"channel": ch, "stack_plane_index": _tx(L, "StackPlaneIndex"), "region_index": _tx(L, "RegionIndex"),
                "model": _tx(fm, "BasicModel"), "n_components": _tx(fm, "NumberExponentialComponents"),
                "fit_start_s": _fl(fm, "StartTimeForReconvolution"), "tail_start_s": _fl(fm, "StartTimeForTailFit"),
                "fit_end_s": _fl(fm, "EndTime"), "lasx_chi2": _fl(fm, "ChiSquare"),
                "lower_intensity_threshold": _fl(L, "LowerIntensityThreshold"),
                "upper_intensity_threshold": _fl(L, "UpperIntensityThreshold"),
                "image_fit_threshold": _fl(L, "ImageFitThreshold"), "period_s": _fl(L, "Period")}
        taus, amps, valid = {}, {}, []
        mean_dt = None
        for p in (fm.findall("Parameters") if fm is not None else []):
            ident = _tx(p, "Identifier")
            comp = int(_tx(p, "ComponentIndex", "0") or 0) + 1
            val, sd = _fl(p, "Value"), _fl(p, "ValueStandardDeviation")
            unit = "s" if ident in TIME_KINDS else ("photons" if "Intensity" in (ident or "") else "1")
            rows.append({**base, "parameter": ident, "component": comp, "type": _tx(p, "Type"),
                         "value": val, "sd": sd, "valid": _tx(p, "Valid"), "unit": unit, "source": "LAS X (XML)"})
            valid.append(str(_tx(p, "Valid")).lower() != "false")
            if ident == "FlimDecayTime" and val is not None:
                taus[comp] = val
            if ident == "FlimAmplitude" and val is not None:
                amps[comp] = val
            if ident == "FlimMeanDecayTime":
                mean_dt = val
        # a fit that was never made leaves its starting values in the same places (4 ns, for example): no parameter is valid, and there is no chi-square
        comps = sorted(set(taus) & set(amps)) if base["lasx_chi2"] or any(valid) else []
        if comps:
            a = np.array([amps[c] for c in comps]); t = np.array([taus[c] for c in comps])
            if a.sum() > 0:
                tam = float((a * t).sum() / a.sum())
                tin = float((a * t * t).sum() / (a * t).sum())
                d = {**base, "component": None, "type": "Derived", "sd": None, "valid": None, "unit": "s",
                     "source": "computed from LAS X parameters"}
                rows.append({**d, "parameter": "tau_amp (sum a_i tau_i / sum a_i)", "value": tam})
                rows.append({**d, "parameter": "tau_int (sum a_i tau_i^2 / sum a_i tau_i)", "value": tin})
                if mean_dt:
                    rows.append({**d, "parameter": "rel. diff FlimMeanDecayTime vs tau_amp", "unit": "1",
                                 "value": float(mean_dt / tam - 1)})
    return rows


# the part of an acquisition that a stored decay belongs to: -1 in every one = the whole image of the channel
PART_INDICES = ("StackPlaneIndex", "RegionIndex", "TimeIndex", "LoopIndex", "EmissionWavelengthIndex", "ExcitationWavelengthIndex")


def is_whole_image(L) -> bool:
    """Whether a LifetimeDecays entry is the decay of the whole image: LAS X stores further entries for the same channel, for
    single planes and for the regions drawn in LAS X (RegionIndex 0, 1, ...)."""
    return all(int(_fl(L, k, -1)) == -1 for k in PART_INDICES)


def stored_decays(fd) -> list[dict]:
    """
    Per-channel decay histograms stored by LAS X in the acquisition XML.
    Each: channel, stack_plane_index, region_index, whole_image (is_whole_image),
    counts (photons per bin, float64 of integers), t_center_s
    (RawDataStartTime + k x RawDataTimeStep), step_s, period_s, lasx_fit
    (curve, residuals, time) when stored, lasx_irf
    (CalculatedInstrumentResponseFunctions, one per channel in the order of
    the channels) when stored.
    """
    out = []
    if fd is None:
        return out
    irfs = fd.findall("CalculatedInstrumentResponseFunctions/InstrumentResponseFunctions")
    channels = []
    for i, L in enumerate(fd.findall("LifetimeDecays/LifetimeDecays")):
        ch = int(_fl(L, "Channel", i))
        if ch not in channels:
            channels.append(ch)
        nth = channels.index(ch)
        y = _floats(L, "RawDataFrequency")
        if y.size == 0:
            continue
        t0 = _fl(L, "RawDataStartTime", 0.0); dt = _fl(L, "RawDataTimeStep")
        ff = L.find("FitFlim")
        fit = None
        if ff is not None and _floats(ff, "FitResult").size:
            ft = _floats(ff, "Time")
            fit = {"time_s": ft, "curve": _floats(ff, "FitResult"), "residuals": _floats(ff, "FitResiduals"),
                   "weights": _floats(ff, "Weights")}
        irf = None
        if nth < len(irfs):
            fr = _floats(irfs[nth], "Frequency")
            if fr.size:
                irf = {"counts": fr, "start_s": _fl(irfs[nth], "StartTime"), "step_s": _fl(irfs[nth], "TimeStep")}
        out.append({"channel": ch, "stack_plane_index": int(_fl(L, "StackPlaneIndex", -1)),
                    "region_index": int(_fl(L, "RegionIndex", -1)), "whole_image": is_whole_image(L),
                    "counts": y, "t_center_s": t0 + np.arange(y.size) * dt, "step_s": dt,
                    "period_s": _fl(L, "Period"), "lasx_fit": fit, "lasx_irf": irf,
                    "lower_threshold": _fl(L, "LowerIntensityThreshold"),
                    "upper_threshold": _fl(L, "UpperIntensityThreshold")})
    return out


def whole_image_decays(fd) -> dict[int, dict]:
    """The stored decay of the whole image for each channel (0-based), with n_regions = the number of its regions that have
    a decay of their own in the file."""
    out, regions = {}, {}
    for d in stored_decays(fd):
        if d["whole_image"]:
            out.setdefault(d["channel"], d)
        elif d["region_index"] != -1:
            regions.setdefault(d["channel"], set()).add(d["region_index"])
    return {c: {**d, "n_regions": len(regions.get(c, ()))} for c, d in out.items()}


def lasx_phasor_settings(fd) -> list[dict]:
    """LAS X phasor settings per channel (automatic reference phase in degrees
    and amplitude, filter, threshold) exactly as stored."""
    out = []
    if fd is None:
        return out
    for i, c in enumerate(fd.findall("PhasorData/Channels")):
        out.append({"index": i, "period_s": _fl(c, "Period"), "automatic_reference": _tx(c, "AutomaticReference"),
                    "automatic_reference_phase_deg": _fl(c, "AutomaticReferencePhase"),
                    "automatic_reference_amplitude": _fl(c, "AutomaticReferenceAmplitude"),
                    "filter": _tx(c, "Filter"), "filter_size": _fl(c, "FilterSize"),
                    "intensity_threshold": _fl(c, "IntensityThreshold")})
    return out


# ---------------------------------------------------------------------------
# B. decay model and Poisson maximum-likelihood fit
# ---------------------------------------------------------------------------
_SQ2 = math.sqrt(2.0)


def _emg(x, tau, sigma):
    """Unit-height exponential exp(-x/tau)H(x) convolved with a unit-area
    Gaussian of s.d. sigma (exponentially modified Gaussian), numerically
    stable for all x (erfcx where the argument is positive)."""
    from scipy.special import erfc, erfcx
    x = np.asarray(x, dtype=np.float64)
    z = (sigma / tau - x / sigma) / _SQ2
    out = np.empty_like(x)
    pos = z > 0
    out[pos] = 0.5 * np.exp(-x[pos] ** 2 / (2 * sigma * sigma)) * erfcx(z[pos])
    neg = ~pos
    out[neg] = 0.5 * np.exp(sigma * sigma / (2 * tau * tau) - x[neg] / tau) * erfc(z[neg])
    return out


def periodic_decay(t, t0, tau, sigma, period):
    """
    Response at times t (within one period, same units as tau) to a periodic
    train of Gaussian pulses (centre t0 + nT, all n) of a unit-height
    exponential decay: sum_{n>=-1} EMG(t - t0 + nT). Pulses n >= N use the
    closed geometric form exp(s^2/2tau^2 - (x+NT)/tau) / (1 - exp(-T/tau)),
    valid because N is chosen so that the Gaussian has fully passed
    (x + NT >= sigma^2/tau + 6 sqrt2 sigma). This implements the 1/(1 -
    exp(-T/tau)) incomplete-decay (pile-up from previous pulses) correction
    with the IRF wrapped circularly over the period.
    """
    x = np.asarray(t, dtype=np.float64) - t0
    T = period
    N = max(2, int(math.ceil(1 + (sigma * sigma / tau + 6 * _SQ2 * sigma) / T)))
    s = np.zeros_like(x)
    for n in range(-1, N):
        s += _emg(x + n * T, tau, sigma)
    expo = sigma * sigma / (2 * tau * tau) - (x + N * T) / tau
    s += np.exp(expo) / (-np.expm1(-T / tau))
    return s


def periodic_gaussian(t, t0, sigma, period, n_wrap=2):
    """Unit-area Gaussian pulse train (centres t0 + nT, |n| <= n_wrap)."""
    x = np.asarray(t, dtype=np.float64) - t0
    s = np.zeros_like(x)
    for n in range(-n_wrap, n_wrap + 1):
        s += np.exp(-0.5 * ((x + n * period) / sigma) ** 2)
    return s / (sigma * math.sqrt(2 * math.pi))


def periodic_decay_emg_irf(t, t0, tau, sigma, tau_irf, period):
    """
    Periodic response of a unit-height exponential (tau) to an EMG IRF:
    Gaussian (centre t0, s.d. sigma) convolved with a unit-area one-sided
    exponential tail exp(-t/tau_irf)/tau_irf. Exact identity:
        exp(-t/tau) * [exp(-t/a)/a] = tau/(tau - a) [exp(-t/tau) - exp(-t/a)]
    so the response is tau/(tau - a) [P(tau) - P(a)] with P = periodic_decay
    (periodic wrap and pile-up as for the Gaussian IRF). tau == a is handled
    by a 1e-4 relative offset of a (error O(1e-8) relative).
    """
    a = float(tau_irf)
    if abs(tau - a) < 1e-4 * tau:
        a = tau * (1 - 1e-4)
    return tau / (tau - a) * (periodic_decay(t, t0, tau, sigma, period) - periodic_decay(t, t0, a, sigma, period))


def periodic_irf(t, t0, sigma, period, tau_irf=None):
    """Unit-area periodic IRF: Gaussian, or EMG when tau_irf is given."""
    if tau_irf is None:
        return periodic_gaussian(t, t0, sigma, period)
    return periodic_decay(t, t0, tau_irf, sigma, period) / tau_irf


class DecayModel:
    """
    Expected photon counts per TCSPC bin:
        mu_k = sum_i a_i int_bin_k [P(t; t0, tau_i) + r P(t; t1, tau_i)] dt + b
    P = periodic response of a unit-height exponential to the IRF:
    irf_model 'gaussian' (centre t0, s.d. sigma) or 'emg' (the Gaussian
    convolved with a one-sided exponential tail tau_irf). a_i: amplitude in
    photons per ns at t = t0 (photons of component i per period = a_i tau_i);
    b: constant background (photons per bin); r, t1: optional satellite
    (secondary excitation) peak with its own amplitude ratio and position,
    the same IRF shape and the same decay. Bin integrals by Gauss-Legendre
    quadrature with `nodes` points per bin. Times in ns.
    """

    def __init__(self, t_center_ns, step_ns, period_ns, n_exp, satellite=False, background=True, nodes=4,
                 irf_model="gaussian"):
        self.tc = np.asarray(t_center_ns, dtype=np.float64)
        self.step, self.T, self.n, self.sat, self.bg = float(step_ns), float(period_ns), int(n_exp), bool(satellite), bool(background)
        if irf_model not in ("gaussian", "emg"):
            raise ValueError(f"irf_model must be 'gaussian' or 'emg', got {irf_model!r}")
        self.irf_model = irf_model
        self.emg = irf_model == "emg"
        xi, w = np.polynomial.legendre.leggauss(int(nodes))
        self.tq = (self.tc[:, None] + 0.5 * self.step * xi[None, :]).ravel()
        self.wq = 0.5 * self.step * w
        self.nb = self.tc.size

    # parameter layout (natural units):
    #   a_1..a_n, tau_1..tau_n, t0, sigma, [tau_irf], [b], [r, t1]
    def names(self):
        nm = [f"a{i+1}" for i in range(self.n)] + [f"tau{i+1}_ns" for i in range(self.n)] + ["t0_ns", "sigma_ns"]
        if self.emg:
            nm.append("tauirf_ns")
        if self.bg:
            nm.append("b_per_bin")
        if self.sat:
            nm += ["r_satellite", "t1_ns"]
        return nm

    def unpack(self, p):
        n = self.n
        d = {"a": np.asarray(p[:n]), "tau": np.asarray(p[n:2 * n]), "t0": p[2 * n], "sigma": p[2 * n + 1]}
        j = 2 * n + 2
        d["tau_irf"] = p[j] if self.emg else None
        j += 1 if self.emg else 0
        d["b"] = p[j] if self.bg else 0.0
        j += 1 if self.bg else 0
        d["r"], d["t1"] = (p[j], p[j + 1]) if self.sat else (0.0, None)
        return d

    def _bin(self, f):
        return (f.reshape(self.nb, -1) * self.wq[None, :]).sum(axis=1)

    def _shape(self, tau, t0, sigma, tau_irf, r, t1):
        if self.emg:
            f = periodic_decay_emg_irf(self.tq, t0, tau, sigma, tau_irf, self.T)
            if self.sat:
                f = f + r * periodic_decay_emg_irf(self.tq, t1, tau, sigma, tau_irf, self.T)
        else:
            f = periodic_decay(self.tq, t0, tau, sigma, self.T)
            if self.sat:
                f = f + r * periodic_decay(self.tq, t1, tau, sigma, self.T)
        return self._bin(f)

    def components(self, p):
        """Per-component binned contributions (n x bins), without background."""
        d = self.unpack(p)
        return np.array([a * self._shape(tau, d["t0"], d["sigma"], d["tau_irf"], d["r"], d["t1"])
                         for a, tau in zip(d["a"], d["tau"])])

    def basis(self, taus, t0, sigma, r=0.0, t1=None, tau_irf=None):
        """Columns: binned unit-amplitude component shapes (+ ones for b)."""
        cols = [self._shape(tau, t0, sigma, tau_irf, r, t1) for tau in taus]
        if self.bg:
            cols.append(np.ones(self.nb))
        return np.array(cols).T

    def mu(self, p):
        d = self.unpack(p)
        return self.components(p).sum(axis=0) + d["b"]

    def irf(self, p):
        """Binned IRF (unit area, same binning) incl. the satellite peak."""
        d = self.unpack(p)
        f = periodic_irf(self.tq, d["t0"], d["sigma"], self.T, d["tau_irf"])
        if self.sat:
            f = f + d["r"] * periodic_irf(self.tq, d["t1"], d["sigma"], self.T, d["tau_irf"])
        return self._bin(f)

    def irf_fwhm_ns(self, p, oversample=200):
        """FWHM of the (main-pulse) fitted IRF from a fine grid (ns)."""
        d = self.unpack(p)
        if not self.emg:
            return 2 * math.sqrt(2 * math.log(2)) * d["sigma"]
        span = 10 * d["sigma"] + 20 * d["tau_irf"]
        tt = np.linspace(d["t0"] - 6 * d["sigma"], d["t0"] + span, oversample * 20)
        f = periodic_decay(tt, d["t0"], d["tau_irf"], d["sigma"], 1e6)
        above = tt[f >= f.max() / 2]
        return float(above[-1] - above[0])


def _nll(y, mu):
    """Poisson negative log-likelihood including the log(y!) constant."""
    from scipy.special import gammaln
    mu = np.maximum(mu, 1e-300)
    return float(np.sum(mu - y * np.log(mu) + gammaln(y + 1.0)))


def _poisson_nnls(B, y, n_newton=30):
    """
    min_c sum(mu - y log mu), mu = B c, c >= 0 (convex). Start: NNLS on the
    Neyman-weighted system (weights 1/max(y,1)); then projected Newton steps
    with backtracking. Returns (c, nll).
    """
    from scipy.optimize import nnls
    w = 1.0 / np.sqrt(np.maximum(y, 1.0))
    try:
        c = nnls(B * w[:, None], y * w)[0]
    except RuntimeError:
        c = np.full(B.shape[1], max(y.sum(), 1.0) / max(B.sum(), 1e-12))
    c = np.maximum(c, 1e-9)
    mu = np.maximum(B @ c, 1e-12); f = _nll(y, mu)
    for _ in range(n_newton):
        g = B.T @ (1 - y / mu)
        H = (B * (y / mu ** 2)[:, None]).T @ B + 1e-12 * np.eye(B.shape[1])
        free = (c > 1e-9) | (g < 0)
        if not free.any():
            break
        d = np.zeros_like(c)
        try:
            d[free] = -np.linalg.solve(H[np.ix_(free, free)], g[free])
        except np.linalg.LinAlgError:
            break
        tstep, done = 1.0, False
        while tstep > 1e-8:
            cn = np.maximum(c + tstep * d, 0.0)
            mun = np.maximum(B @ cn, 1e-12); fn = _nll(y, mun)
            if fn <= f:
                done = fn > f - 1e-10
                c, mu, f = cn, mun, fn
                break
            tstep *= 0.5
        else:
            break
        if done:
            break
    return c, f


def _is_log(names):
    # time shifts and the background are linear (b may be ~0: a log
    # parameterisation would trap it at its lower bound); the rest log
    return np.array([not (n.startswith("t0") or n.startswith("t1") or n.startswith("b_")) for n in names])


def _lm_poisson(model, y, p0, lo, hi, max_iter, rel_tol):
    """
    Levenberg-Marquardt / Fisher scoring on the Poisson NLL in transformed
    parameters (log for positive quantities, linear for the time shifts),
    box constraints by clipping. Jacobian by central differences. Returns
    (p, nll, n_iter, converged).
    """
    names = model.names()
    lg = _is_log(names)
    lo_t = np.where(lg, np.log(np.maximum(lo, 1e-12)), lo)
    hi_t = np.where(lg, np.log(hi), hi)

    def to_t(p):
        return np.where(lg, np.log(np.maximum(p, 1e-12)), p)

    def to_p(th):
        with np.errstate(over="ignore"):
            return np.where(lg, np.exp(np.minimum(th, 700.0)), th)

    th = np.clip(to_t(np.asarray(p0, float)), lo_t, hi_t)
    mu = model.mu(to_p(th)); f = _nll(y, mu)
    lam, conv, it = 1e-3, False, 0
    for it in range(1, max_iter + 1):
        J = np.empty((y.size, th.size))
        for j in range(th.size):
            h = 1e-6 * max(1.0, abs(th[j]))
            tp, tm = th.copy(), th.copy(); tp[j] += h; tm[j] -= h
            J[:, j] = (model.mu(to_p(tp)) - model.mu(to_p(tm))) / (2 * h)
        w = 1.0 / np.maximum(mu, 1e-12)
        g = J.T @ (1.0 - y * w)                  # gradient of NLL
        H = (J * w[:, None]).T @ J               # Fisher information
        improved = False
        for _ in range(30):
            A = H + lam * np.diag(np.diag(H) + 1e-12)
            try:
                step = -np.linalg.solve(A, g)
            except np.linalg.LinAlgError:
                lam *= 10; continue
            th_n = np.clip(th + step, lo_t, hi_t)
            mu_n = model.mu(to_p(th_n)); f_n = _nll(y, mu_n)
            if np.isfinite(f_n) and f_n <= f:
                improved = True
                df = f - f_n
                th, mu, f = th_n, mu_n, f_n
                lam = max(lam / 10, 1e-12)
                break
            lam *= 10
        if not improved or df <= rel_tol * max(1.0, abs(f)) or np.max(np.abs(step)) < 1e-9:
            conv = True
            break
    return to_p(th), f, it, conv


def _steps(model, p, count: float):
    """The step of the numerical derivatives in each parameter: 1e-6 of its value, or of the scale of the parameter when the value is near 0. The model is linear in the
    amplitudes, the background and r, so there a step of any size is right. Up to 1.4.2 the scale was 1e-6, so a background of 0 had a step of 1e-12 photons, which
    is lost in the rounding of the counts (known issue 443). count: the mean number of photons per bin."""
    scale = {"a": max(count, 1.0), "b_": max(count, 1.0), "r_": 1.0}
    return np.array([1e-6 * max(abs(v), next((s for k, s in scale.items() if n.startswith(k)), model.step)) for n, v in zip(model.names(), p)])


def _fisher_cov(model, y, p):
    """Covariance of the natural parameters = inverse Fisher information
    J^T diag(1/mu) J at the optimum (Poisson). NaN where singular."""
    mu = model.mu(p)
    J = np.empty((y.size, p.size))
    for j, h in enumerate(_steps(model, p, float(mu.mean()))):
        pp, pm = p.copy(), p.copy(); pp[j] += h; pm[j] -= h
        J[:, j] = (model.mu(pp) - model.mu(pm)) / (2 * h)
    F = (J / np.maximum(mu, 1e-12)[:, None]).T @ J
    try:
        return np.linalg.inv(F)
    except np.linalg.LinAlgError:
        return np.full((p.size, p.size), np.nan)


def exchange_irf_tail(model, p):
    """
    The other parameters with the same curve: tau_irf and the lifetime next to it exchanged. With c_i = a_i tau_i / (tau_i -
    tau_irf), the response of the EMG model is sum_i c_i [P(tau_i) - P(tau_irf)] (periodic_decay_emg_irf), a sum of n + 1
    exponentials whose coefficients c_i and -sum_i c_i add up to zero; which of them is the tail of the IRF is a name only.
    All a_i are above zero when each time below tau_irf has a coefficient below zero, and each time above it one above zero:
    so for two names that are neighbours in time, as a rule the shortest and the second shortest. sum_i a_i tau_i and
    tau_int + tau_irf stay as they are; the a_i, tau_amp and tau_int do not. A component without photons, whose time means
    nothing, is left as it is.
    """
    n, q = model.n, p.copy()
    d = model.unpack(p)
    a, tau, s = np.array(d["a"], float), np.array(d["tau"], float), float(d["tau_irf"])
    empty = a * tau < 1e-3
    c = np.where(empty, 0.0, a * tau / (tau - s))
    side = (tau > s if c.sum() > 0 else tau < s) & ~empty     # the coefficient of tau_irf is -sum_i c_i
    j = int(np.argmin(np.where(side, abs(tau - s), np.inf)))
    c[j], tau[j], s = -c.sum(), s, tau[j]
    q[:n], q[n:2 * n], q[2 * n + 2] = np.where(empty, a, c * (tau - s) / tau), tau, s
    return q


def other_solution(model, p, lo, hi):
    """exchange_irf_tail(model, p) where the bounds of the fit and amplitudes above zero allow it, else None."""
    d = model.unpack(p)
    if d["tau_irf"] is None or d["tau_irf"] in d["tau"]:
        return None
    q = exchange_irf_tail(model, p)
    return q if np.isfinite(q).all() and (q[:model.n] > 0).all() and (q >= lo).all() and (q <= hi).all() else None


def _derived(model, p):
    d = model.unpack(p)
    a, tau = d["a"], d["tau"]
    alpha = a / a.sum()
    tau_amp = float((alpha * tau).sum())
    tau_int = float((a * tau * tau).sum() / (a * tau).sum())
    f = a * tau / (a * tau).sum()
    return alpha, f, tau_amp, tau_int


def _delta_se(fun, p, cov, steps):
    """SE of scalar fun(p) by the delta method (numerical gradient with these steps)."""
    g = np.empty(p.size)
    for j, h in enumerate(steps):
        pp, pm = p.copy(), p.copy(); pp[j] += h; pm[j] -= h
        g[j] = (fun(pp) - fun(pm)) / (2 * h)
    v = float(g @ cov @ g)
    return math.sqrt(v) if v >= 0 and np.isfinite(v) else float("nan")


def detect_satellite(y, t_ns, fc) -> dict | None:
    """
    Secondary excitation peak (seen in some Stellaris NDD decays several ns
    after the main pulse): a bin k more than `satellite_min_delay_ns` after the main
    peak that is the maximum within +-3 bins and exceeds the value 3 bins
    earlier by > max(satellite_z sqrt(y), satellite_min_rel_height x peak).
    Returns {'t_ns', 'rel_height'} or None.
    """
    k0 = int(np.argmax(y)); pk = y[k0]
    best = None
    for k in range(3, y.size - 3):
        if t_ns[k] - t_ns[k0] < fc["satellite_min_delay_ns"]:
            continue
        if y[k] < y[max(0, k - 3):k + 4].max():
            continue
        rise = y[k] - y[k - 3]
        if (rise > fc["satellite_z"] * math.sqrt(max(y[k - 3], 1.0)) and rise > fc["satellite_min_rel_height"] * pk
                and rise > fc["satellite_min_local_jump"] * max(y[k - 3], 1.0)):
            if best is None or rise > best[1]:
                best = (k, rise)
    if best is None:
        return None
    return {"t_ns": float(t_ns[best[0]]), "rel_height": float(best[1] / pk)}


def _seed_t0_sigma(y, t_ns, step_ns, lasx_irf, fc) -> tuple:
    """t0/sigma seeds and a description of where they came from."""
    if fc["t0_seed"] == "lasx_calculated_irf" and lasx_irf is not None and lasx_irf["counts"].sum() > 0:
        c = lasx_irf["counts"]; tt = (lasx_irf["start_s"] + np.arange(c.size) * lasx_irf["step_s"]) * 1e9
        m = float((c * tt).sum() / c.sum()); s = float(math.sqrt(max((c * (tt - m) ** 2).sum() / c.sum(), 1e-6)))
        return m, min(max(s, fc["sigma_bounds_ns"][0] * 2), fc["sigma_bounds_ns"][1] / 2), "LAS X calculated IRF (centroid, s.d.)"
    k = int(np.argmax(np.diff(y))) + 1
    return float(t_ns[k]), float(fc["sigma_seed_ns"]), "steepest rise of the decay; sigma from config"


def _second_t0_seed(y, t_ns, step_ns, t0s, fc):
    """
    The place where the mean of the next half nanosecond lies most above the mean of the half nanosecond before it, if that is
    another place than the seed `t0s`, else None. In a decay of about one pulse period or longer with few photons, the largest
    difference of two neighbouring bins is often noise, far from the pulse; a fit that starts there can end there.
    """
    w = max(3, int(round(0.5 / step_ns)))
    if y.size < 4 * w:
        return None
    c = np.concatenate([[0.0], np.cumsum(np.concatenate([y[-w:], y, y[:w]]))])   # the decay repeats with the laser pulses
    k = np.arange(y.size) + w
    if fc.get("fit_window_ns"):                                                   # a part of the period does not repeat
        k = k[w:-w]
    rise = (c[k + w] - c[k]) - (c[k] - c[k - w])
    s = float(t_ns[int(k[np.argmax(rise)]) - w])
    return s if abs(s - t0s) > max(4 * step_ns, 3 * float(fc["sigma_seed_ns"])) else None


def _add_se(res, names, p, se, cov, model, n_exp):
    """Parameters, derived quantities and both SEs into `res`:
    '<x>_se' statistical (inverse Fisher / delta method);
    '<x>_se_sys' = '<x>_se' x sqrt(chi2_red) when chi2_red > 1 (model-error
    inflation; equal to '<x>_se' otherwise)."""
    sc = math.sqrt(max(1.0, res["chi2_red"]))
    res["se_sys_factor"] = sc

    def put(name, val, s):
        res[name] = float(val); res[name + "_se"] = float(s); res[name + "_se_sys"] = float(s * sc)
    for nm, v, s in zip(names, p, se):
        put(nm, v, s)
    alpha, frac, tau_amp, tau_int = _derived(model, p)
    steps = _steps(model, p, float(model.mu(p).mean()))
    for i in range(n_exp):
        put(f"alpha{i+1}", alpha[i], _delta_se(lambda q, i=i: _derived(model, q)[0][i], p, cov, steps))
        put(f"f{i+1}", frac[i], _delta_se(lambda q, i=i: _derived(model, q)[1][i], p, cov, steps))
    put("tau_amp_ns", tau_amp, _delta_se(lambda q: _derived(model, q)[2], p, cov, steps))
    put("tau_int_ns", tau_int, _delta_se(lambda q: _derived(model, q)[3], p, cov, steps))


def fit_decay(counts, t_center_s, step_s, period_s, n_exp, fc, satellite=None, lasx_irf=None,
              irf_model="gaussian") -> dict:
    """
    Fit one decay histogram with an n_exp-exponential IRF-reconvolution
    model by Poisson maximum likelihood (multi-start LM / Fisher scoring).
    `satellite` = detect_satellite() result to include a secondary excitation
    peak, else None. irf_model: 'gaussian' or 'emg' (Gaussian x one-sided
    exponential tail tau_irf, fitted). Returns a flat result dict (times in
    ns): parameters with statistical SE (inverse Fisher, '<name>_se') and
    systematics-aware SE ('<name>_se_sys' = SE x sqrt(chi2_red) when
    chi2_red > 1, else = SE), fractional amplitudes alpha_i, intensity
    fractions f_i, tau_amp, tau_int (SE by delta method), chi2 (Pearson),
    chi2_red, deviance, NLL, AIC, AICc, BIC, n_photons, n_bins, k, and the
    arrays mu / irf / residuals for plotting.
    """
    y = np.asarray(counts, dtype=np.float64)
    t = np.asarray(t_center_s, dtype=np.float64) * 1e9
    step, T = step_s * 1e9, period_s * 1e9
    sel = np.ones(y.size, bool)
    if fc.get("fit_window_ns"):
        w0, w1 = fc["fit_window_ns"]; sel = (t >= w0) & (t <= w1)
    yy, tt = y[sel], t[sel]
    model = DecayModel(tt, step, T, n_exp, satellite=satellite is not None,
                       background=fc["background"], nodes=fc["bin_nodes"], irf_model=irf_model)
    emg = irf_model == "emg"
    qlo, qhi = fc["tau_irf_bounds_ns"]
    names = model.names()
    t0s, sgs, seed_src = _seed_t0_sigma(yy, tt, step, lasx_irf, fc)
    t0_2 = _second_t0_seed(yy, tt, step, t0s, fc) if seed_src.startswith("steepest") else None
    kpk = int(np.argmax(yy))
    pre = yy[tt < t0s - 5 * max(sgs, step)]
    b0 = float(np.median(pre)) if pre.size >= 3 else float(max(np.percentile(yy, 2), 0.5))
    b0 = max(b0, 0.5)
    nph = float(yy.sum())
    sig_ph = max(nph - b0 * yy.size, 0.1 * nph)
    tail = yy[kpk:] - b0
    wts = np.clip(tail, 0, None)
    mean_arr = float((wts * (tt[kpk:] - tt[kpk])).sum() / max(wts.sum(), 1.0))
    tau_m = float(np.clip(mean_arr, fc["tau_bounds_ns"][0] * 2, fc["tau_bounds_ns"][1] / 2))
    tlo, thi = fc["tau_bounds_ns"]; slo, shi = fc["sigma_bounds_ns"]
    lo = [1e-6] * n_exp + [tlo] * n_exp + [tt[0] - 2.0, slo]
    hi = [1e15] * n_exp + [thi] * n_exp + [tt[-1], shi]
    if emg:
        lo.append(qlo); hi.append(qhi)
    if fc["background"]:
        lo.append(0.0); hi.append(max(yy.max(), 10.0))
    if satellite is not None:
        lo += [1e-6, tt[kpk] + 0.5]; hi += [1.0, tt[-1]]
    lo, hi = np.array(lo, float), np.array(hi, float)
    # --- variable projection: amplitudes a_i and background b enter the
    # model linearly; for fixed nonlinear parameters (tau_i, t0, sigma[, r,
    # t1]) the Poisson NLL is convex in them and is minimised exactly
    # (_poisson_nnls). The profile NLL over the nonlinear parameters is
    # minimised by Nelder-Mead from a fixed grid of tau seeds (reproducible),
    # then all parameters are polished jointly (LM / Fisher scoring), which
    # also gives the Fisher information for the SE.
    nl_lo = [math.log(tlo)] * n_exp + [tt[0] - 2.0, math.log(slo)]
    nl_hi = [math.log(thi)] * n_exp + [tt[-1], math.log(shi)]
    if emg:
        nl_lo.append(math.log(qlo)); nl_hi.append(math.log(qhi))
    js = n_exp + 2 + (1 if emg else 0)          # index of the satellite block in v
    if satellite is not None:
        nl_lo += [math.log(1e-6), tt[kpk] + 0.5]; nl_hi += [0.0, tt[-1]]
    nl_lo, nl_hi = np.array(nl_lo), np.array(nl_hi)

    def prof(v):
        if not np.isfinite(v).all():                # a step of L-BFGS-B that left the numbers (seen on some machines): never the best
            return math.inf, None
        v = np.clip(v, nl_lo, nl_hi)
        taus = np.exp(v[:n_exp]); t0, sg = v[n_exp], math.exp(v[n_exp + 1])
        ti = math.exp(v[n_exp + 2]) if emg else None
        r, t1 = (math.exp(v[js]), v[js + 1]) if satellite is not None else (0.0, None)
        with np.errstate(over="ignore", invalid="ignore"):
            B = model.basis(taus, t0, sg, r, t1, tau_irf=ti)
        if not np.isfinite(B).all():                # a decay that is several pulse periods long, and a short lifetime: no curve
            return math.inf, None
        c, f = _poisson_nnls(B, yy)
        return f, c

    if n_exp == 1:
        tau_sets = [[tau_m], [tau_m * 0.3], [tau_m * 3]]
    else:
        g = np.geomspace(max(tlo * 2, tau_m / 10), min(thi / 2, tau_m * 10), max(int(fc["n_starts"]), n_exp + 1))
        import itertools
        tau_sets = [list(c) for c in itertools.combinations(g, n_exp)]
        if len(tau_sets) > int(fc["max_starts"]):     # evenly thinned, deterministic
            idx = np.unique(np.linspace(0, len(tau_sets) - 1, int(fc["max_starts"])).round().astype(int))
            tau_sets = [tau_sets[i] for i in idx]
    from scipy.optimize import minimize
    bnds = list(zip(nl_lo, nl_hi))
    best = None
    # the second t0 counts only where its curve is clearly the better one: every other result stays the same to the last digit
    for taus, t0_start, gain in [(c, t0s, 0.0) for c in tau_sets] + ([] if t0_2 is None else [(c, t0_2, 0.01) for c in tau_sets]):
        v0 = list(np.log(taus)) + [t0_start, math.log(sgs)]
        if emg:
            v0.append(math.log(fc["tau_irf_seed_ns"]))
        if satellite is not None:
            v0 += [math.log(max(satellite["rel_height"], 1e-5)), satellite["t_ns"] - (tt[kpk] - t0s)]
        v0 = np.clip(np.array(v0, float), nl_lo + 1e-9, nl_hi - 1e-9)
        # L-BFGS-B on the smooth profile NLL (finite-difference gradient)
        o = minimize(lambda v: prof(v)[0], v0, method="L-BFGS-B", bounds=bnds,
                     options={"maxiter": int(fc["max_iter"]), "ftol": 1e-13, "gtol": 1e-7, "eps": 1e-7})
        if np.isfinite(o.x).all() and np.isfinite(o.fun) and (best is None or o.fun < best[1] - gain):
            best = (np.clip(o.x, nl_lo, nl_hi), o.fun)
    if best is None:
        raise ValueError("the fit gave no finite value from any start")
    v, _ = best
    # Nelder-Mead polish from the best start (robust to gradient noise)
    o = minimize(lambda v: prof(v)[0], v, method="Nelder-Mead",
                 options={"maxiter": 300 * v.size, "xatol": 1e-8, "fatol": 1e-8, "adaptive": True})
    v = np.clip(o.x, nl_lo, nl_hi) if o.fun <= best[1] else v
    f_prof, c = prof(v)
    taus = np.exp(v[:n_exp])
    p0 = list(c[:n_exp]) + list(taus) + [v[n_exp], math.exp(v[n_exp + 1])]
    if emg:
        p0.append(math.exp(v[n_exp + 2]))
    if fc["background"]:
        p0.append(c[n_exp])
    if satellite is not None:
        p0 += [math.exp(v[js]), v[js + 1]]
    p0 = np.clip(np.array(p0, float), lo, hi)
    p0[:n_exp] = np.maximum(p0[:n_exp], 1e-6)
    p, nll, nit, conv = _lm_poisson(model, yy, p0, lo, hi, fc["max_iter"], fc["rel_tol"])
    if not (nll <= f_prof + 1e-9):
        p, nll = p0, _nll(yy, model.mu(p0))
    conv = bool(conv or o.success)
    # two solutions have the same curve (exchange_irf_tail), and rounding decides which of them the search ends in: take the one
    # with the shorter IRF tail, and name the other one
    other = other_solution(model, p, lo, hi)
    if other is not None and model.unpack(p)["tau_irf"] > model.unpack(other)["tau_irf"]:
        p, other = other, p
    # order components by lifetime
    d = model.unpack(p)
    order = np.argsort(d["tau"])
    p = p.copy(); p[:n_exp] = d["a"][order]; p[n_exp:2 * n_exp] = d["tau"][order]
    mu = model.mu(p)
    cov = _fisher_cov(model, yy, p)
    se = np.sqrt(np.clip(np.diag(cov), 0, None)); se[~np.isfinite(np.diag(cov))] = np.nan
    k = p.size; nb = yy.size
    chi2 = float(np.sum((yy - mu) ** 2 / np.maximum(mu, 1e-12)))
    dof = max(nb - k, 1)
    with np.errstate(divide="ignore", invalid="ignore"):
        dev = float(2 * np.sum(np.where(yy > 0, yy * np.log(yy / mu), 0.0) - (yy - mu)))
    alpha, frac, tau_amp, tau_int = _derived(model, p)
    res = {"irf_model": irf_model, "bin_width_ns": float(step), "n_exp": n_exp, "satellite": satellite is not None,
           "estimator": "Poisson maximum likelihood",
           "converged": bool(conv), "n_iter": int(nit), "seed_t0_sigma": seed_src,
           "n_photons": nph, "n_bins": int(nb), "k": int(k), "dof": int(dof),
           "nll": nll, "deviance": dev, "chi2": chi2, "chi2_red": chi2 / dof,
           "aic": 2 * k + 2 * nll, "aicc": 2 * k + 2 * nll + (2 * k * (k + 1)) / max(nb - k - 1, 1),
           "bic": k * math.log(nb) + 2 * nll}
    _add_se(res, names, p, se, cov, model, n_exp)
    at_bound = [nm for nm, v, l, h in zip(names, p, lo, hi)
                if (nm.startswith("tau") or nm.startswith("sigma")) and (v <= l * (1 + fc["bound_rtol"]) or v >= h * (1 - fc["bound_rtol"]))]
    if satellite is not None and p[names.index("t1_ns")] >= tt[-1] - step:          # moved out of the window: the decay has no peak there (known issue 618)
        at_bound.append("t1_ns")
    res["at_bound"] = ";".join(at_bound)
    res["other_solution"] = ""
    if other is not None:
        d, (_, _, o_amp, o_int) = model.unpack(other), _derived(model, other)
        res["other_solution"] = (f"the same curve with tau_irf = {d['tau_irf']:.4g} ns and lifetimes of "
                                 f"{', '.join(f'{v:.4g}' for v in np.sort(d['tau']))} ns: tau_amp = {o_amp:.4g} ns, tau_int = {o_int:.4g} ns")
    irf = model.irf(p)
    res["irf_fwhm_ns"] = model.irf_fwhm_ns(p)
    res["_arrays"] = {"t_ns": tt, "counts": yy, "mu": mu, "components": model.components(p),
                      "irf": irf, "residual_w": (yy - mu) / np.sqrt(np.maximum(mu, 1e-12)), "window": sel}
    res["_model"] = model
    res["_p"] = p
    return res


def quality_flag(res, fc) -> str:
    """'ok' or 'poor: <reasons>'; fit_all_models adds one reason, a refused model that fits clearly better (photons < min_photons, chi2_red outside
    chi2_red_range, not converged, a lifetime at the end of the range in which it was looked for (the decay does not fix it then),
    SE of the headline lifetime above max_relative_se of it or not known)."""
    why = []
    if res["n_photons"] < fc["min_photons"]:
        why.append(f"photons {res['n_photons']:.0f} < {fc['min_photons']}")
    lo, hi = fc["chi2_red_range"]
    if not (lo <= res["chi2_red"] <= hi):
        why.append(f"chi2_red {res['chi2_red']:.3g} outside [{lo}, {hi}]")
    if not res["converged"]:
        why.append("not converged")
    ends = [x for x in str(res.get("at_bound") or "").split(";") if re.match(r"tau\d", x)]           # not the tail of the IRF, tauirf
    if ends:                                     # known issue 276
        why.append(f"{', '.join(ends)} at the end of the allowed range")
    most, tau, se = fc["max_relative_se"], res["headline_lifetime_ns"], res["headline_lifetime_ns_se_sys"]
    if most is not None:         # known issue 398: the photons of the background count for min_photons, and a flat decay is fitted well
        if not (np.isfinite(se) and np.isfinite(tau)):
            why.append("the error of the lifetime is not known")
        elif se > most * tau:
            why.append(f"error of the lifetime {se:.3g} of {tau:.3g} ns > {100 * most:g} %")
    return "ok" if not why else "poor: " + "; ".join(why)


def model_label(r) -> str:
    """'EMG IRF, 3-exp + satellite' / 'tail fit, 2-exp' etc."""
    if r.get("fit_type") == "tail":
        return f"tail fit, {r['n_exp']}-exp"
    irf = {"gaussian": "Gaussian IRF", "emg": "EMG IRF"}.get(r.get("irf_model"), str(r.get("irf_model")))
    return f"{irf}, {r['n_exp']}-exp" + (" + satellite" if r.get("satellite") else "")


def _validate(r, fc):
    """Validity rules (see fit_all_models); sets r['valid'], r['invalid_reason'], r['quality']."""
    n = int(r["n_exp"]); why = []
    if not r["converged"]:
        why.append("not converged")
    if r.get("at_bound"):
        why.append("at bound: " + r["at_bound"])
    for i in range(n):
        s = r[f"alpha{i+1}_se"]
        if n > 1 and not s > 0:                      # NaN or 0: the decay does not fix the amplitude (known issue 437)
            why.append(f"the SE of alpha{i+1} cannot be calculated")
        elif n > 1 and not (r[f"alpha{i+1}"] / s >= fc["min_amplitude_z"]):
            why.append(f"alpha{i+1}/SE = {r[f'alpha{i+1}'] / s:.2g} < {fc['min_amplitude_z']}")
    for i in range(n - 1):
        if r[f"tau{i+2}_ns"] / r[f"tau{i+1}_ns"] < fc["min_tau_ratio"]:
            why.append(f"tau{i+2}/tau{i+1} < {fc['min_tau_ratio']}")
    r["valid"] = not why
    r["invalid_reason"] = "; ".join(why)
    # sub-bin rule: a component shorter than
    # sub_bin_factor x TCSPC bin width is not resolved by the histogram
    lim = float(fc["sub_bin_factor"]) * float(r.get("bin_width_ns") or float("nan"))
    sub = [f"tau{i+1} = {r[f'tau{i+1}_ns']:.4g} ns" for i in range(n) if r[f"tau{i+1}_ns"] < lim]
    if sub:
        r["resolution_flag"] = (f"unresolved (sub-bin): {', '.join(sub)} < {fc['sub_bin_factor']} x bin width "
                                f"= {lim:.3g} ns")
        r["tau_amp_status"] = "unstable (sub-bin component dominates amplitudes)"
        r["headline_lifetime"] = "tau_int"
    else:
        r["resolution_flag"] = "ok"
        r["tau_amp_status"] = "ok"
        r["headline_lifetime"] = fc["headline_default"]
    r["headline_lifetime_ns"] = r[f"{r['headline_lifetime']}_ns"]
    r["headline_lifetime_ns_se"] = r[f"{r['headline_lifetime']}_ns_se"]
    r["headline_lifetime_ns_se_sys"] = r[f"{r['headline_lifetime']}_ns_se_sys"]
    r["quality"] = quality_flag(r, fc)
    return r


def select_model(fits, crit, delta):
    """
    Index of the selected fit and the reason. Among valid fits, ordered by
    the number of free parameters k: a fit with more parameters replaces the
    current choice only if it lowers the criterion by >= delta; fits with
    the same k compete on the criterion alone.
    """
    valid = [i for i, r in enumerate(fits) if r["valid"]]
    if not valid:
        return None, "no model passed the validity rules"
    valid.sort(key=lambda i: (fits[i]["k"], fits[i][crit]))
    sel = valid[0]
    for i in valid[1:]:
        if fits[i]["k"] > fits[sel]["k"] and fits[sel][crit] - fits[i][crit] >= delta:
            sel = i
        elif fits[i]["k"] == fits[sel]["k"] and fits[i][crit] < fits[sel][crit]:
            sel = i
    return sel, (f"lowest {crit.upper()} among {len(valid)} valid of {len(fits)} candidate(s) (a model with more "
                 f"parameters must lower {crit.upper()} by >= {delta}); selected {model_label(fits[sel])}, "
                 f"{crit.upper()} = {fits[sel][crit]:.1f}")


def better_refused(fits, sel, crit, delta) -> str:
    """The candidate that fits best among those that the validity rules refuse, when its criterion is lower than that of the selected fit by >= delta: the
    decay holds more than the selected model says then, and its lifetimes can be far off. '' when there is none (known issue 438)."""
    if sel is None:
        return ""
    r = min((r for r in fits if not r["valid"] and np.isfinite(r[crit])), key=lambda r: r[crit], default=None)
    if r is None or not fits[sel][crit] - r[crit] >= delta:
        return ""
    return (f"a model that the validity rules refuse fits clearly better: {model_label(r)}, {crit.upper()} lower by {fits[sel][crit] - r[crit]:.1f}, "
            f"tau_amp = {r['tau_amp_ns']:.4g} ns, tau_int = {r['tau_int_ns']:.4g} ns; refused because {r['invalid_reason']}")


def _say_better(fits, sel, crit, delta) -> str:
    """better_refused; the quality of the selected fit then says so. Up to 1.4.2 only the reason did, and the quality stayed 'ok': the lifetimes of the
    selected model can be far off (known issue 438; of the tail fits, known issue 616)."""
    better = better_refused(fits, sel, crit, delta)
    if better:
        q = fits[sel]["quality"]
        fits[sel]["quality"] = ("poor: " if q == "ok" else q + "; ") + "a refused model fits clearly better"
    return better


def _end_with_the_run():
    """A worker of the fit ends when the run does. Ctrl+C ends a program in which a JVM runs at once, so nothing closes the
    pool, and a worker would wait for its next fit for ever."""
    import multiprocessing
    import threading
    threading.Thread(target=lambda: (multiprocessing.parent_process().join(), os._exit(1)), daemon=True).start()


def _fit_job(args):
    y, t_center_s, step_s, period_s, n, fc, so, lasx_irf, irf_model = args
    return fit_decay(y, t_center_s, step_s, period_s, int(n), fc, satellite=so, lasx_irf=lasx_irf, irf_model=irf_model)


def fit_all_models(counts, t_center_s, step_s, period_s, fc, lasx_irf=None) -> dict:
    """
    Fit every configured candidate: irf_model in fc['irf_models'] x n_exp in
    fc['models'] x (with / without the satellite term per fc['satellite']),
    in parallel over fc['n_workers'] processes (serial if 1 or on failure),
    then select one:
      validity: converged; no tau, sigma or tau_irf at a bound; every
      alpha_i / SE(alpha_i) >= min_amplitude_z; consecutive tau ratio >=
      min_tau_ratio.
      choice: select_model() with fc['criterion'] (AIC default); the BIC
      choice is reported as well ('selected_bic').
    Returns {'fits', 'selected', 'reason', 'selected_bic', 'reason_bic',
             'satellite_detected', 'better_refused'}.
    """
    y = np.asarray(counts, float); t_ns = np.asarray(t_center_s) * 1e9
    sat = detect_satellite(y, t_ns, fc)
    sat_opts = {"off": [None], "on": [None, sat or {"t_ns": float(t_ns[int(np.argmax(y))] + 8.0), "rel_height": 0.01}],
                "auto": [None] + ([sat] if sat else [])}[{True: "on", False: "off"}.get(fc["satellite"], fc["satellite"])]      # YAML: on is true
    jobs = [(y, t_center_s, step_s, period_s, n, fc, so, lasx_irf, irf)
            for irf in fc["irf_models"] for so in sat_opts for n in fc["models"]]
    nw = max(1, min(int(fc.get("n_workers", 1)), len(jobs), os.cpu_count() or 1))
    fits = None
    if nw > 1:
        try:
            import multiprocessing
            from concurrent.futures import ProcessPoolExecutor
            # new interpreters on every platform, as in lmproc/jobs.py: a worker that is forked while a JVM runs here can wait
            # for ever, because JPype asks that JVM for a garbage collection and its threads are not copied (known issue 71)
            with ProcessPoolExecutor(max_workers=nw, mp_context=multiprocessing.get_context("spawn"),
                                     initializer=_end_with_the_run) as ex:
                fits = list(ex.map(_fit_job, jobs))
        except Exception as exc:      # pragma: no cover - fall back to serial
            warnings.warn(f"parallel fitting failed ({exc}); fitting serially")
            fits = None
    if fits is None:
        fits = [_fit_job(j) for j in jobs]
    for r in fits:
        r["fit_type"] = "reconvolution"
        _validate(r, fc)
    crit = fc["criterion"].lower()
    sel, reason = select_model(fits, crit, fc["delta_criterion_min"])
    sel_b, reason_b = select_model(fits, "bic", fc["delta_criterion_min"])
    better = _say_better(fits, sel, crit, fc["delta_criterion_min"])
    return {"fits": fits, "selected": sel, "reason": reason + (f"; BUT {better}" if better else ""), "selected_bic": sel_b, "reason_bic": reason_b,
            "satellite_detected": sat, "better_refused": better}


# ---------------------------------------------------------------------------
# B2. tail fit (no reconvolution)
# ---------------------------------------------------------------------------
class TailModel:
    """
    Tail of the decay after the IRF has passed: for t in the tail window
        mu_k = sum_i a_i int_bin_k [E(t; t0, tau_i) + r E(t; t1, tau_i)] dt + b
    E(t; to, tau) = exp(-((t - to) mod T) / tau) / (1 - exp(-T/tau)) is the
    periodic (pile-up corrected) exponential from excitations at to + nT, so
    a_i is the amplitude at t0 per pulse, as in DecayModel. t0 and the
    satellite (r, t1) are FIXED to the selected reconvolution fit (stated);
    no IRF convolution.
    """

    def __init__(self, t_center_ns, step_ns, period_ns, n_exp, t0, r=0.0, t1=None, background=True, nodes=4):
        self.tc = np.asarray(t_center_ns, float)
        self.step, self.T, self.n, self.bg = float(step_ns), float(period_ns), int(n_exp), bool(background)
        self.t0, self.r, self.t1 = float(t0), float(r or 0.0), t1
        xi, w = np.polynomial.legendre.leggauss(int(nodes))
        self.tq = (self.tc[:, None] + 0.5 * self.step * xi[None, :]).ravel()
        self.wq = 0.5 * self.step * w
        self.nb = self.tc.size

    def names(self):
        nm = [f"a{i+1}" for i in range(self.n)] + [f"tau{i+1}_ns" for i in range(self.n)]
        return nm + (["b_per_bin"] if self.bg else [])

    def unpack(self, p):
        n = self.n
        return {"a": np.asarray(p[:n]), "tau": np.asarray(p[n:2 * n]), "b": p[2 * n] if self.bg else 0.0}

    def _E(self, to, tau):
        x = np.mod(self.tq - to, self.T)
        return np.exp(-x / tau) / (-np.expm1(-self.T / tau))

    def _shape(self, tau):
        f = self._E(self.t0, tau)
        if self.r and self.t1 is not None:
            f = f + self.r * self._E(self.t1, tau)
        return (f.reshape(self.nb, -1) * self.wq[None, :]).sum(axis=1)

    def basis(self, taus):
        cols = [self._shape(t) for t in taus]
        if self.bg:
            cols.append(np.ones(self.nb))
        return np.array(cols).T

    def components(self, p):
        d = self.unpack(p)
        return np.array([a * self._shape(t) for a, t in zip(d["a"], d["tau"])])

    def mu(self, p):
        return self.components(p).sum(axis=0) + self.unpack(p)["b"]


def tail_window(t_ns, counts, sel_fit, fc) -> tuple:
    """(mask, description): bins from data peak + tail_start_fwhm x FWHM of
    the selected fit's IRF to tail_end_ns (or the last bin), minus the
    satellite region [t1 - e0 FWHM, t1 + e1 FWHM] when the selected fit has
    a satellite (e0, e1 = tail_satellite_exclusion_fwhm)."""
    k = int(np.argmax(counts)); fw = float(sel_fit["irf_fwhm_ns"])
    t_start = float(t_ns[k] + fc["tail_start_fwhm"] * fw)
    t_end = float(fc["tail_end_ns"]) if fc.get("tail_end_ns") is not None else float(t_ns[-1])
    m = (t_ns >= t_start) & (t_ns <= t_end)
    desc = (f"tail window {t_start:.3f}-{t_end:.3f} ns (data peak {t_ns[k]:.3f} ns + {fc['tail_start_fwhm']} x "
            f"IRF FWHM {fw:.4f} ns of the selected fit)")
    if sel_fit.get("satellite"):
        e0, e1 = fc["tail_satellite_exclusion_fwhm"]
        t1 = sel_fit["t1_ns"]
        m &= ~((t_ns >= t1 - e0 * fw) & (t_ns <= t1 + e1 * fw))
        desc += f"; satellite region {t1 - e0 * fw:.3f}-{t1 + e1 * fw:.3f} ns excluded"
    return m, desc


def fit_tail(counts, t_center_s, step_s, period_s, n_exp, fc, sel_fit, mask=None) -> dict:
    """Poisson-MLE tail fit (variable projection as fit_decay) with SEs."""
    from scipy.optimize import minimize
    y = np.asarray(counts, float); t = np.asarray(t_center_s, float) * 1e9
    if mask is None:
        mask, _ = tail_window(t, y, sel_fit, fc)
    yy, tt = y[mask], t[mask]
    model = TailModel(tt, step_s * 1e9, period_s * 1e9, n_exp, sel_fit["t0_ns"],
                      r=sel_fit.get("r_satellite") if sel_fit.get("satellite") else 0.0,
                      t1=sel_fit.get("t1_ns") if sel_fit.get("satellite") else None,
                      background=fc["background"], nodes=fc["bin_nodes"])
    tlo, thi = fc["tau_bounds_ns"]
    w = np.clip(yy - yy.min(), 0, None)
    tau_m = float(np.clip((w * (tt - tt[0])).sum() / max(w.sum(), 1.0), tlo * 2, thi / 2))
    bl, bh = [math.log(tlo)] * n_exp, [math.log(thi)] * n_exp

    def prof(v):
        c, f = _poisson_nnls(model.basis(np.exp(np.clip(v, bl, bh))), yy)
        return f, c
    if n_exp == 1:
        sets = [[tau_m], [tau_m * 0.3], [tau_m * 3]]
    else:
        import itertools
        g = np.geomspace(max(tlo * 2, tau_m / 10), min(thi / 2, tau_m * 10), max(int(fc["n_starts"]), n_exp + 1))
        sets = [list(c) for c in itertools.combinations(g, n_exp)]
        if len(sets) > int(fc["max_starts"]):
            idx = np.unique(np.linspace(0, len(sets) - 1, int(fc["max_starts"])).round().astype(int))
            sets = [sets[i] for i in idx]
    best = None
    for s0 in sets:
        o = minimize(lambda v: prof(v)[0], np.log(s0), method="L-BFGS-B", bounds=list(zip(bl, bh)),
                     options={"maxiter": int(fc["max_iter"]), "ftol": 1e-13, "gtol": 1e-7, "eps": 1e-7})
        if best is None or o.fun < best[1]:
            best = (o.x, o.fun, o.success)
    o = minimize(lambda v: prof(v)[0], best[0], method="Nelder-Mead",
                 options={"maxiter": 300 * n_exp, "xatol": 1e-9, "fatol": 1e-9, "adaptive": True})
    v = o.x if o.fun <= best[1] else best[0]
    nll, c = prof(v)
    taus = np.exp(np.clip(v, bl, bh)); order = np.argsort(taus)
    p = np.array(list(c[:n_exp][order]) + list(taus[order]) + ([c[n_exp]] if fc["background"] else []), float)
    p[:n_exp] = np.maximum(p[:n_exp], 1e-9)
    mu = model.mu(p)
    cov = _fisher_cov(model, yy, p)
    se = np.sqrt(np.clip(np.diag(cov), 0, None)); se[~np.isfinite(np.diag(cov))] = np.nan
    k, nb = p.size, yy.size
    chi2 = float(np.sum((yy - mu) ** 2 / np.maximum(mu, 1e-12))); dof = max(nb - k, 1)
    res = {"fit_type": "tail", "irf_model": "none (tail)", "bin_width_ns": float(step_s * 1e9), "n_exp": n_exp, "satellite": bool(sel_fit.get("satellite")),
           "estimator": "Poisson maximum likelihood", "converged": bool(best[2] or o.success), "n_iter": 0,
           "n_photons": float(yy.sum()), "n_bins": int(nb), "k": int(k), "dof": int(dof), "nll": nll,
           "chi2": chi2, "chi2_red": chi2 / dof, "aic": 2 * k + 2 * nll,
           "aicc": 2 * k + 2 * nll + (2 * k * (k + 1)) / max(nb - k - 1, 1), "bic": k * math.log(nb) + 2 * nll,
           "t0_ns": sel_fit["t0_ns"], "tail_t0_fixed_from": model_label(sel_fit)}
    _add_se(res, model.names(), p, se, cov, model, n_exp)
    res["at_bound"] = ";".join(nm for nm, vv in zip(model.names(), p)
                               if nm.startswith("tau") and (vv <= tlo * (1 + fc["bound_rtol"]) or vv >= thi * (1 - fc["bound_rtol"])))
    res["_arrays"] = {"t_ns": tt, "counts": yy, "mu": mu, "residual_w": (yy - mu) / np.sqrt(np.maximum(mu, 1e-12)),
                      "window": mask}
    return res


def fit_tail_all(counts, t_center_s, step_s, period_s, fc, sel_fit) -> dict:
    """Tail fits for n_exp in fc['tail_models'] in the tail window of the
    selected reconvolution fit; selection as select_model (fc criterion)."""
    t = np.asarray(t_center_s) * 1e9
    mask, desc = tail_window(t, np.asarray(counts, float), sel_fit, fc)
    fits = []
    for n in fc["tail_models"]:
        if mask.sum() < 2 * int(n) + 3:
            continue
        r = fit_tail(counts, t_center_s, step_s, period_s, int(n), fc, sel_fit, mask)
        r["tail_window"] = desc
        fits.append(_validate(r, fc))
    crit = fc["criterion"].lower()
    sel, reason = select_model(fits, crit, fc["delta_criterion_min"]) if fits else (None, "tail window too short")
    better = _say_better(fits, sel, crit, fc["delta_criterion_min"])
    return {"fits": fits, "selected": sel, "reason": reason + (f"; BUT {better}" if better else ""), "better_refused": better, "window": desc}


# ---------------------------------------------------------------------------
# C. phasor
# ---------------------------------------------------------------------------
def phasor_of_histogram(counts, t_center_s, frequency_hz, background=0.0) -> tuple:
    """(mean, G, S) of a decay histogram with phasorpy phasor_from_signal on
    the H axis at the bin-centre phases omega t_k (harmonic 1). `background`
    (photons/bin) is subtracted first when given."""
    from phasorpy.phasor import phasor_from_signal
    y = np.asarray(counts, float) - background
    ph = 2 * math.pi * frequency_hz * np.asarray(t_center_s, float)
    m, g, s = phasor_from_signal(y, axis=-1, sample_phase=ph)
    return float(m), float(g), float(s)


def on_the_whole_decay(res, t_center_s) -> dict:
    """A fit with its IRF in all bins of the decay, for irf_phasor. A phasor belongs to a whole period: in a part of it, even the phasor that is
    calibrated with the IRF in the same part gives a wrong lifetime (known issue 444). Without fit_window_ns, `res` as it is."""
    a, old = res["_arrays"], res["_model"]
    if np.all(a["window"]):
        return res
    t = np.asarray(t_center_s, float) * 1e9
    model = DecayModel(t, old.step, old.T, old.n, satellite=old.sat, background=old.bg, nodes=len(old.wq), irf_model=old.irf_model)
    return dict(res, _arrays=dict(a, t_ns=t, irf=model.irf(res["_p"])))


def irf_phasor(res, frequency_hz) -> dict:
    """
    Phasor of the FITTED IRF (Gaussian or EMG, incl. satellite), (i) passed
    through the identical binning and recorded window (primary calibration;
    exact for bins that fill the laser period, see known issue 597) and (ii) analytic (reference): phase
    omega t0 [+ atan(omega tau_irf)], modulation exp(-omega^2 sigma^2 / 2)
    [/ sqrt(1 + omega^2 tau_irf^2)].
    """
    a = res["_arrays"]
    tc_s = a["t_ns"] * 1e-9
    _, g, s = phasor_of_histogram(a["irf"], tc_s, frequency_hz)
    w = 2 * math.pi * frequency_hz * 1e-9      # rad per ns
    ph_a, m_a = w * res["t0_ns"], math.exp(-0.5 * (w * res["sigma_ns"]) ** 2)
    if res.get("irf_model") == "emg":          # x 1/(1 + i w tau_irf)
        ph_a += math.atan(w * res["tauirf_ns"]); m_a /= math.sqrt(1 + (w * res["tauirf_ns"]) ** 2)
    return {"phase_rad": float(math.atan2(s, g)), "modulation": float(math.hypot(g, s)),
            "analytic_phase_rad": float(ph_a), "analytic_modulation": float(m_a), "irf_model": res.get("irf_model"),
            "tau_irf_ns": res.get("tauirf_ns"),
            "t0_ns": res["t0_ns"], "sigma_ns": res["sigma_ns"], "satellite_included": res["satellite"]}


def calibrate(g, s, irfp) -> tuple:
    """Divide the phasor by the IRF phasor: rotate by -phase, scale by 1/m."""
    from phasorpy.phasor import phasor_transform
    return phasor_transform(np.asarray(g, float), np.asarray(s, float), -irfp["phase_rad"], 1.0 / irfp["modulation"])


def median_of_lit(a, size=3, repeat=1) -> np.ndarray:
    """Median of the size x size pixels around each pixel of a map (Y, X), without the pixels that are NaN, which stay NaN; `repeat` times. At the edge the outermost
    pixels are repeated, as in phasorpy and scipy ("nearest"). phasorpy's phasor_filter_median, used up to 1.4.2, gives the same when no pixel is NaN; with an
    even number of pixels in the window its version 0.7 can give too high a value (it takes the mean of the middle value and one that need not be the next)."""
    a, size = np.asarray(a, float), int(size)
    before = size // 2
    rows = max(1, int(2e7) // (a.shape[1] * size * size))         # bands of rows: at most 160 MB at a time
    for _ in range(int(repeat)):
        wide, out = np.pad(a, (before, size - 1 - before), mode="edge"), np.empty_like(a)
        for y in range(0, a.shape[0], rows):
            band = wide[y:y + rows + size - 1]
            v = np.sort(np.lib.stride_tricks.sliding_window_view(band, (size, size)).reshape(-1, a.shape[1], size * size), axis=-1)      # NaN last
            n = np.maximum(np.isfinite(v).sum(-1, keepdims=True), 1)
            out[y:y + rows] = (np.take_along_axis(v, (n - 1) // 2, -1) + np.take_along_axis(v, n // 2, -1))[..., 0] / 2
        a = np.where(np.isfinite(a), out, np.nan)
    return a


def apparent_lifetimes(g, s, frequency_hz) -> tuple:
    """(tau_phase_ns, tau_modulation_ns) via phasorpy (frequency in MHz)."""
    from phasorpy.lifetime import phasor_to_apparent_lifetime
    return phasor_to_apparent_lifetime(np.asarray(g, float), np.asarray(s, float), frequency_hz * 1e-6)


def lasx_phasor_frame_check(pint, preal, pimag, dec, frequency_hz, tol) -> dict:
    """
    Decide in which frame LAS X stored its per-pixel 'Phasor Real/Imaginary':
    the photon-weighted mean over all pixels must equal the phasor of the
    stored whole-image decay (linearity of the phasor transform). Compared
    with (a) the raw (uncalibrated) phasor at bin-centre phases. Returns
    {'frame': 'raw' | 'undetermined', 'dG', 'dS', ...}.
    """
    ok = np.isfinite(preal) & np.isfinite(pimag) & np.isfinite(pint)          # one pixel without a number made both sums NaN (known issue 430)
    w = np.where(ok, pint, 0.0)
    G, S = (float((np.where(ok, v, 0.0) * w).sum() / w.sum()) for v in (preal, pimag))
    _, g0, s0 = phasor_of_histogram(dec["counts"], dec["t_center_s"], frequency_hz)
    d = math.hypot(G - g0, S - s0)
    return {"frame": "raw" if d <= tol else "undetermined", "lasx_weighted_G": G, "lasx_weighted_S": S,
            "decay_raw_G": g0, "decay_raw_S": s0, "dG": G - g0, "dS": S - s0, "distance": d,
            "photons_maps": float(w.sum()), "photons_decay": float(np.sum(dec["counts"])), "tolerance": tol}


# ---------------------------------------------------------------------------
# raw per-pixel histogram sources (streamed; bounded RAM)
# ---------------------------------------------------------------------------
class HistogramSource:
    """
    Interface for raw per-pixel TCSPC histograms. Implementations yield
    (z, c, y0, y1, block) with block = photons[y0:y1, :, :H] (uint/float) for
    one z-plane and channel, in row bands sized so that one band uses at most
    `max_ram_gb` / 4 GB as float64. Attributes: sizes (dict Z,C,Y,X,H),
    t_center_s (H,), step_s, period_s, frequency_hz, description.
    """
    sizes: dict
    description: str = ""

    def bands(self, max_ram_gb):
        raise NotImplementedError


def _band_rows(X, H, max_ram_gb, ny):
    per_row = X * H * 8 * 4               # float64 + temporaries
    return int(max(1, min(ny, (max_ram_gb * 1e9 / 4) // per_row)))


class ArrayHistogramSource(HistogramSource):
    """Any (Z,)C,Y,X,H array-like (numpy array, np.memmap, tifffile memmap,
    zarr) - only the requested band is read."""

    def __init__(self, arr, dims, step_s, period_s, frequency_hz, t_center_s=None, description="array"):
        self.arr, self.dims = arr, dims
        if dims not in ("CYXH", "ZCYXH"):
            raise ValueError(f"dims must be CYXH or ZCYXH, got {dims}")
        sh = arr.shape
        self.sizes = dict(zip(dims, sh)) if dims == "ZCYXH" else {"Z": 1, **dict(zip(dims, sh))}
        H = self.sizes["H"]
        self.step_s, self.period_s, self.frequency_hz = step_s, period_s, frequency_hz
        self.t_center_s = (np.arange(H) + 0.5) * step_s if t_center_s is None else np.asarray(t_center_s)
        self.description = description

    def bands(self, max_ram_gb):
        Z, C, Y, X, H = (self.sizes[k] for k in "ZCYXH")
        n = _band_rows(X, H, max_ram_gb, Y)
        for z in range(Z):
            for c in range(C):
                for y0 in range(0, Y, n):
                    y1 = min(Y, y0 + n)
                    blk = self.arr[z, c, y0:y1] if self.dims == "ZCYXH" else self.arr[c, y0:y1]
                    yield z, c, y0, y1, np.asarray(blk)


class PtuHistogramSource(HistogramSource):
    """
    PicoQuant PTU exported from LAS X FLIM/FCS ('Export Raw Data'), decoded
    with ptufile (optional dependency; not in the pinned environment).
    Decodes one channel at a time. The frames of a scan that was repeated are
    added (frame=-1) before a pixel is compared with the mask. An export of as
    many frames as the acquisition has Z planes (`planes`) is taken for a stack
    (known issue 563). ptufile leaves out the channels before the first and
    after the last one with photons, so an export with another number of
    channels than the acquisition has detectors (`detectors`) is refused: which
    is which cannot be told (known issue 595). Tested on one public export of
    LAS X (a single plane), else on made-up data only.
    """

    def __init__(self, path, planes=1, detectors=None):
        try:
            import ptufile
        except ImportError as exc:
            raise ImportError("ptufile is required to read PTU exports (pip install ptufile)") from exc
        self.path = path
        self.ptu = ptufile.PtuFile(path)
        shp = dict(zip(self.ptu.dims, self.ptu.shape))
        if detectors and shp.get("C", 1) != detectors:
            raise ValueError(f"it has photons in {shp.get('C', 1)} channel(s) and the acquisition has {detectors} detector(s), so which channel belongs to which detector is not known")
        # the bins of one laser period, which bands() asks for: the last photons of a file can lie in one bin more (529 for 528 in an export of LAS X; known issue 458)
        frames = shp.get("T", 1)
        self.sizes = {"Z": planes if frames == planes else 1, "C": shp.get("C", 1), "Y": shp["Y"], "X": shp["X"], "H": int(self.ptu.number_bins_in_period)}
        self.frequency_hz = float(self.ptu.frequency)
        self.period_s = 1.0 / self.frequency_hz
        self.step_s = float(self.ptu.tcspc_resolution)
        self.t_center_s = (np.arange(self.sizes["H"]) + 0.5) * self.step_s
        self.description = f"PTU export {os.path.basename(path)} (ptufile {ptufile.__version__})"
        if frames > 1:
            self.description += f"; its {frames} frames " + (f"are the {planes} Z planes of the acquisition" if frames == planes else "added")

    def bands(self, max_ram_gb):
        for c in range(self.sizes["C"]):
            a = self.ptu.decode_image(channel=c, frame=None if self.sizes["Z"] > 1 else -1, dtime=0)
            a = np.asarray(a)          # T,Y,X,C,H or Y,X,H
            if a.ndim == 5:
                a = a[..., 0, :]
            elif a.ndim == 3:
                a = a[None]
            for z in range(a.shape[0]):
                yield z, c, 0, a.shape[1], a[z]


def accumulate_raw(src: HistogramSource, fc_all: dict) -> dict:
    """
    Stream a HistogramSource band by band and accumulate, per channel:
      decay_masked[c]   sum of histograms of pixels with photons >=
                        fit.mask_min_photons_per_pixel (per pixel of a Z plane),
      decay_all[c]      unmasked sum,
      I[c], IG[c], IS[c] (Y,X) photon sum and photon-weighted raw-phasor sums
                        over z (phasor of each pixel's z-summed decay =
                        IG/I, IS/I; phasorpy phasor_from_signal per band),
      n_pixels_masked[c], n_photons_*.
    RAM: one band (fc max_ram_gb / 4) plus 3 float64 Y x X maps per channel.
    """
    from phasorpy.phasor import phasor_from_signal
    fit, ph = fc_all["fit"], fc_all["phasor"]
    C, Y, X, H = (src.sizes[k] for k in "CYXH")
    thr = float(fit["mask_min_photons_per_pixel"])
    phase = 2 * math.pi * src.frequency_hz * np.asarray(src.t_center_s)
    acc = {"decay_masked": np.zeros((C, H)), "decay_all": np.zeros((C, H)),
           "I": np.zeros((C, Y, X)), "IG": np.zeros((C, Y, X)), "IS": np.zeros((C, Y, X)),
           "n_pixels_masked": np.zeros(C, np.int64), "mask_threshold": thr, "sizes": dict(src.sizes),
           "n_bands": 0}
    for _, c, y0, y1, blk in src.bands(fc_all["max_ram_gb"]):
        b = blk.astype(np.float64)
        inten = b.sum(axis=-1)
        m = inten >= thr
        acc["decay_all"][c] += b.reshape(-1, H).sum(axis=0)
        dm = b[m].sum(axis=0) if m.any() else 0.0
        acc["decay_masked"][c] += dm
        acc["n_pixels_masked"][c] += int(m.sum())
        with np.errstate(invalid="ignore", divide="ignore"):
            _, g, s = phasor_from_signal(b, axis=-1, sample_phase=phase)
        g = np.where(inten > 0, g, 0.0); s = np.where(inten > 0, s, 0.0)
        acc["I"][c, y0:y1] += inten
        acc["IG"][c, y0:y1] += inten * g
        acc["IS"][c, y0:y1] += inten * s
        acc["n_bands"] += 1
    return acc


OF_A_PTU_EXPORT = "raw per-pixel histograms"      # how `decay_source` of such fits begins


class RawImage(str):
    """The path of a raw FLIM image in a .lif, and which one it is of the raw images with this path: two acquisitions can have the same name (known issue 591).
    place: from 0; of: their number. A plain text in its place means the only image of the path."""
    def __new__(cls, path, place: int = 0, of: int = 1):
        x = super().__new__(cls, path)
        x.place, x.of = place, of
        return x


def image_of_a_summary(summary: dict) -> RawImage:
    """The raw image that <base>__flim_summary.json is about. One of an earlier version does not say which of several images of a name it was."""
    return RawImage(str(summary["image_path"]), *(summary.get(IMAGE_PLACE) or ()))


def ptu_of_several(image_path) -> str:
    """Why no PTU export is taken for an image whose path several images have; "" for any other."""
    n = getattr(image_path, "of", 1)
    return f"{n} raw FLIM images of the .lif are named {str(image_path)!r}, and the name of a PTU export does not say which of them it is" if n > 1 else ""


def find_ptu_export(lif_path, image_path, fc_all) -> str | None:
    """Locate a LAS X PTU export of this acquisition by fc['ptu'] rules. None as well when several images have the path: ptu_of_several says so."""
    if ptu_of_several(image_path):
        return None
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", image_path)
    stem = os.path.splitext(os.path.basename(lif_path))[0]
    name = fc_all["ptu"]["name_pattern"].format(image_path_safe=safe, lif_stem=stem)
    for d in fc_all["ptu"].get("search_dirs") or []:
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    return None


IMAGE_PLACE = "image_place"      # key of <base>__flim_summary.json (since 1.5.0): RawImage.place and .of
EXPORT_USED = "ptu_export"       # key of <base>__flim_summary.json (since 1.5.0): export_there


def export_there(lif_path, image_path, fc_all, known: dict | None = None) -> dict | None:
    """What identifies the PTU export of this acquisition that is there now: name, bytes, mtime_ns and sha256; None when there is none, or
    `fit.source` does not use one. analyse_lif_flim adds "not_used" when it could not be read: why, and with which ptufile. known: what an earlier call gave; while bytes and mtime_ns are the same, the file is not read again."""
    path = find_ptu_export(lif_path, image_path, fc_all) if fc_all["fit"]["source"] in ("auto", "ptu") else None
    if path is None:
        return None
    from .dedupe import file_sha256
    st = os.stat(path)
    now = dict(name=os.path.basename(path), bytes=st.st_size, mtime_ns=st.st_mtime_ns)
    return known if known and all(known.get(k) == v for k, v in now.items()) else dict(now, sha256=file_sha256(path))


def ptufile_version() -> str:
    """The version of the package that reads a PTU export, "" when it cannot be loaded."""
    try:
        import ptufile
        return str(getattr(ptufile, "__version__", "?"))
    except Exception:                             # not installed, or for another Python
        return ""


# ---------------------------------------------------------------------------
# provenance, figure style, I/O
# ---------------------------------------------------------------------------
def software_versions() -> dict:
    v = {"python": sys.version.split()[0], "platform": platform.platform()}
    for mod in ("numpy", "scipy", "matplotlib", "phasorpy", "liffile", "tifffile", "PIL", "ptufile"):
        try:
            m = __import__(mod)
            v[mod] = getattr(m, "__version__", "?")
        except ImportError:
            v[mod] = None
    try:
        from .cli import git_tree_sha
        v["git_tree_lmproc"] = git_tree_sha(os.path.dirname(os.path.abspath(__file__)))
    except Exception as exc:          # pragma: no cover
        v["git_tree_lmproc"] = f"unavailable ({exc})"
    return v


def source_id(lif_path: str, image_path: str) -> dict:
    """Identity of the analysed source: sha256 of '<abs lif path>::<image
    path>' plus file size and mtime (the content hash of the .lif itself is
    in the conversion records of lmproc.convert)."""
    ap = os.path.abspath(lif_path)
    st = os.stat(ap)
    return {"lif_path": ap, "image_path": image_path,
            "id_sha256": hashlib.sha256(f"{ap}::{image_path}".encode("utf-8")).hexdigest(),
            "bytes": st.st_size, "mtime_utc": datetime.datetime.fromtimestamp(st.st_mtime, datetime.timezone.utc).isoformat()}


OKABE_ITO = ["#000000", "#E69F00", "#56B4E9", "#009E73", "#F0E442", "#0072B2", "#D55E00", "#CC79A7"]


def _style(fc):
    import matplotlib
    matplotlib.rcdefaults()                              # not the settings of the computer (known issue 588)
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    b, m, s = fc["display"]["font_sizes"]
    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": b, "axes.titlesize": b, "axes.labelsize": b,
        "legend.fontsize": m, "xtick.labelsize": s, "ytick.labelsize": s, "axes.spines.top": False,
        "axes.spines.right": False, "pdf.fonttype": 42, "ps.fonttype": 42, "savefig.dpi": fc["display"]["dpi"],
        "axes.prop_cycle": matplotlib.cycler(color=OKABE_ITO[1:] + OKABE_ITO[:1]), "figure.dpi": 100})
    return plt


def _jsonable(o):
    if isinstance(o, dict):
        return {str(k): _jsonable(v) for k, v in o.items() if not str(k).startswith("_")}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (np.floating,)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, float):
        return None if not math.isfinite(o) else o
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    return o


def _write_csv(path, rows, fields=None):
    rows = list(rows)
    if fields is None:
        fields = []
        for r in rows:
            for k in r:
                if k not in fields and not str(k).startswith("_"):
                    fields.append(k)
    with _prov.written_whole(path) as tmp, open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in fields})
    return path


class _Writer:
    """Writes files named f'{base}__flim_<kind>.<ext>' into out_dir and keeps
    the returned record list. Never overwrites silently: existing outputs of
    the same name are replaced only by a re-run of the same analysis
    (out_dir is an lmproc output folder, never a source folder)."""

    def __init__(self, out_dir, base, prov, fc, render_cfg):
        self.out_dir, self.base, self.prov, self.fc, self.render = out_dir, base, prov, fc, render_cfg
        self.records = []
        os.makedirs(out_dir, exist_ok=True)

    def path(self, kind, ext):
        return os.path.join(self.out_dir, f"{self.base}__flim_{kind}.{ext}")

    def rec(self, path, kind, channel, scale_bar_um, n_photons, notes):
        self.records.append({"file": path, "kind": kind, "channel": channel, "scale_bar_um": scale_bar_um,
                             "n_photons": None if n_photons is None else float(n_photons), "notes": notes})

    def csv(self, kind, rows, channel=None, n_photons=None, notes="", fields=None):
        p = _write_csv(self.path(kind, "csv"), rows, fields)
        self.rec(p, kind, channel, None, n_photons, notes)
        return p

    def json(self, kind, obj, channel=None, notes=""):
        p = self.path(kind, "json")
        with _prov.written_whole(p) as tmp, open(tmp, "w", encoding="utf-8") as fh:
            json.dump(_jsonable(obj), fh, indent=1)
        self.rec(p, kind, channel, None, None, notes)
        return p

    def figure(self, fig, kind, channel, scale_bar_um, n_photons, notes, params, inputs_extra=None, csv_rows=None):
        """PNG (300 dpi) + vector PDF + JSON sidecar (+ CSV of the plotted
        numbers). Author metadata = Reilly Perovich ORCID; no watermark."""
        png, pdf = self.path(kind, "png"), self.path(kind, "pdf")
        title = f"{self.base} {kind}"
        with _prov.written_whole(png) as tmp:                # a run that is stopped leaves no part of a figure (known issue 277)
            fig.savefig(tmp, format="png", dpi=self.fc["display"]["dpi"], metadata={"Author": AUTHOR, "Title": title, "Software": "lmproc.flim"})
            _prov.embed_png(tmp, "lmproc", "analyse.flim", name=png)         # iTXt chunk only
        with _prov.written_whole(pdf) as tmp:
            fig.savefig(tmp, format="pdf", metadata=_prov.pdf_metadata({"Author": AUTHOR, "Title": title, "Creator": "lmproc.flim"}))
            _prov.embed_pdf(tmp, "lmproc", "analyse.flim", name=pdf)         # incremental update, page content untouched
        import matplotlib.pyplot as plt
        plt.close(fig)
        files = [png, pdf]
        if csv_rows is not None:
            files.append(_write_csv(self.path(kind, "csv"), csv_rows))
        side = {"figure": os.path.basename(png), "files": [os.path.basename(f) for f in files],
                "author": AUTHOR,   # no creation time (since 1.2.0): the run manifest holds the time of the run
                "inputs": {**self.prov["source"], **(inputs_extra or {})}, "channel": channel,
                "scale_bar_um": scale_bar_um, "n_photons": n_photons, "notes": notes,
                "parameters": params, "flim_config": self.fc, "software": self.prov["software"]}
        sp = self.path(kind, "json")
        with _prov.written_whole(sp) as tmp, open(tmp, "w", encoding="utf-8") as fh:
            json.dump(_jsonable(side), fh, indent=1)
        files.append(sp)
        for f in files:
            self.rec(f, kind, channel, scale_bar_um if f.endswith(".png") or f.endswith(".pdf") else None,
                     n_photons, notes)


# --- display helpers ---------------------------------------------------------
def _gapped(t, v, step):
    """Insert NaN where bins are missing (excluded windows) so that lines are
    not drawn across gaps."""
    t = np.asarray(t, float); v = np.asarray(v, float)
    if t.size < 2:
        return t, v
    br = np.where(np.diff(t) > 1.5 * step)[0]
    return np.insert(t, br + 1, np.nan), np.insert(v, br + 1, np.nan)


def _pm(v, se):
    """'v +- se' with se to 2 significant figures and v to the same decimal."""
    if se is None or not np.isfinite(se) or se <= 0:
        return f"{v:.4g}"
    d = max(0, 1 - int(math.floor(math.log10(se))))
    return f"{v:.{d}f} +- {se:.{d}f}"


def _block(a, b, how):
    """Block-bin a 2-D array by b (crop to a multiple of b)."""
    if b <= 1:
        return a
    Y, X = (a.shape[0] // b) * b, (a.shape[1] // b) * b
    v = a[:Y, :X].reshape(Y // b, b, X // b, b)
    return v.sum(axis=(1, 3)) if how == "sum" else np.nanmean(v, axis=(1, 3))


def display_bin(shape, fc):
    """Factor by which a map is binned for its panel; never more than its shorter side, or nothing is left of a line scan."""
    return max(1, min(*shape, int(math.ceil(max(shape) / float(fc["display"]["max_px"])))))


def weighted_map_display(val, inten, b):
    """(binned value = intensity-weighted mean, binned intensity = sum)."""
    w = np.where(np.isfinite(val), inten, 0.0)
    v = np.where(np.isfinite(val), val, 0.0)
    I = _block(w, b, "sum")
    with np.errstate(invalid="ignore", divide="ignore"):
        V = _block(v * w, b, "sum") / I
    return np.where(I > 0, V, np.nan), _block(np.asarray(inten, float), b, "sum")


def lifetime_rgb(val, inten, vmin, vmax, imax, cmap_name):
    """Linear colour (val in [vmin, vmax]) x linear brightness (inten / imax,
    clipped to [0, 1]); NaN -> black. Returns uint8 RGB."""
    import matplotlib
    cm = matplotlib.colormaps[cmap_name]
    x = np.clip((val - vmin) / max(vmax - vmin, 1e-30), 0, 1)
    rgb = cm(np.nan_to_num(x))[..., :3]
    br = np.clip(np.nan_to_num(inten) / max(imax, 1e-30), 0, 1)
    rgb = rgb * br[..., None]
    rgb[~np.isfinite(val)] = 0
    return (rgb * 255 + 0.5).astype(np.uint8)


def grey_rgb(val, vmin, vmax, cmap_name):
    import matplotlib
    cm = matplotlib.colormaps[cmap_name]
    x = np.clip((np.nan_to_num(val, nan=vmin) - vmin) / max(vmax - vmin, 1e-30), 0, 1)
    rgb = cm(x)[..., :3]
    rgb[~np.isfinite(val)] = 0
    return (rgb * 255 + 0.5).astype(np.uint8)


def weighted_percentiles(v, w, qs):
    m = np.isfinite(v) & (w > 0)
    if not m.any():
        return [float("nan")] * len(qs)
    v, w = v[m], w[m]
    o = np.argsort(v); v, w = v[o], w[o]
    c = np.cumsum(w) / w.sum()
    return [float(np.interp(q / 100.0, c, v)) for q in qs]


def stated_map_sizes(images) -> dict:
    """{(rows, columns): um per pixel in X} that LAS X maps state themselves (field from centre to centre, in m, in the XML).
    Maps of a fit often state a field of 1 m, which is no size: they have the pixels of another map of their shape."""
    out = {}
    for im in images:
        d = {e.get("DimID"): e for e in im.xml_element.iterfind("./Data/Image/ImageDescription/Dimensions/DimensionDescription")}
        try:
            nx, ny, field = int(d["1"].get("NumberOfElements")), int(d["2"].get("NumberOfElements")), abs(float(d["1"].get("Length")))
        except (KeyError, TypeError, ValueError):
            continue
        if nx > 1 and 0 < field < 1:
            out.setdefault((ny, nx), field * 1e6 / (nx - 1))
    return out


def map_pixel_size(shape, grid, cal, stated) -> tuple:
    """(um per pixel, "") of a map of `shape` (rows, columns), or (None, why it gets no scale bar). `cal` is the pixel size of
    an image of `grid` (rows, columns). A map that LAS X calculated with binning has fewer pixels, each a whole number of
    times as large; the file has to state that size for a map of this shape (`stated`), and no other. Up to 1.4.0 such a map
    got a scale bar as if it had the pixels of the image: 2 times too long in a public file (KNOWN_ISSUES 149)."""
    if cal is None:
        return None, "no pixel size in the OME-TIFF or the LAS X RawData (uncalibrated)"
    own, near = stated.get(tuple(shape)), 0.01 + 1.5 / shape[1]                    # 1.5 / n: a field from edge to edge
    if own is not None and abs(own / cal - 1) <= near:                             # the pixels of the image, or of a part of it
        return cal, ""
    f = max(1, round(grid[1] / shape[1]))
    what = f"the map has {shape[1]} x {shape[0]} pixels, the image {grid[1]} x {grid[0]}"
    if any(n not in (g // f, -(-g // f)) for n, g in zip(shape, grid)):
        return None, what
    if own is None and f > 1:
        return None, f"{what}, and the .lif does not state the pixel size of the map"
    if own is not None and abs(own / (cal * f) - 1) > near:
        return None, f"{what}, and the .lif states {own:.6g} um per pixel for the map, the image has {cal:.6g} um"
    return cal * f, ""


def _barred(rgb, um_per_px, b, render_cfg, no_size="", y_by_x=1.0):
    from . import scalebar
    if no_size:                                   # map_pixel_size
        return rgb, None, no_size
    out, rec, why = scalebar.bar_for(rgb, um_per_px, um_per_px and um_per_px * y_by_x, b, render_cfg)
    return out, (rec.get("scale_bar_um") if not why else None), why


def _show(ax, rgb, title, no_bar=""):
    from matplotlib.patheffects import withStroke
    ax.imshow(rgb, interpolation="nearest")
    if no_bar:                                    # the reason is in the notes
        ax.text(0.02, 0.02, "no scale bar", transform=ax.transAxes, color="w", fontsize=6, va="bottom",
                path_effects=[withStroke(linewidth=1.5, foreground="k")])
    ax.set_xticks([]); ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.set_title(title, loc="left")


def _cbar(fig, ax, vmin, vmax, cmap, label):
    import matplotlib
    sm = matplotlib.cm.ScalarMappable(norm=matplotlib.colors.Normalize(vmin, vmax), cmap=cmap)
    cb = fig.colorbar(sm, ax=ax, fraction=0.046, pad=0.02)
    cb.set_label(label)
    return cb


# ---------------------------------------------------------------------------
# reading LAS X child maps for one channel (bounded RAM)
# ---------------------------------------------------------------------------
ADDED_OVER_Z = {"Phasor Intensity", "Intensity", "FlimIntensity", "FlimAmplitude"}      # photons and amplitudes; the mean of all others


def _child_planes(im, c, max_ram_gb):
    """
    The 2-D float64 maps (SI units, F16 factor applied) of channel `c` of a LAS X
    child, one for each Z plane; one map without a Z axis. NaN = not fitted.
    Large children are read through a temporary memmap (liffile out='memmap').
    """
    fac = _f16_factor(im.xml_element)
    big = im.nbytes > max_ram_gb * 1e9 / 4
    a = im.asarray(out="memmap") if big else im.asarray()
    dims = "".join(im.dims)
    if "C" in dims:
        a = np.take(a, c, axis=dims.index("C"))
        dims = dims.replace("C", "")
    zax = dims.find("Z")
    for z in range(a.shape[zax] if zax >= 0 else 1):
        p = np.array(np.take(a, z, axis=zax) if zax >= 0 else a, dtype=np.float64)
        if p.ndim == 1:                           # liffile leaves out an axis of one row or column
            p = p[None, :] if "X" in dims else p[:, None]
        if str(im.dtype) == "float16" and fac not in (0.0, 1.0):
            p /= fac
        if parse_child_name(im.name)["kind"] in ZERO_IS_NOT_FITTED:
            p[p == 0] = np.nan
        yield p


def _child_plane(im, c, max_ram_gb, photons=None):
    """
    One map of a LAS X child (_child_planes). With a Z axis, photons and amplitudes
    (ADDED_OVER_Z) are added over the planes. Every other quantity (lifetimes, phasors,
    chi-square) is the mean of the planes, weighted by the photons of the pixel in each
    plane; a plane in which the pixel was not fitted is left out. photons: the LAS X image
    of the photons; without one of as many planes, every plane has the same weight.
    Up to 1.4.0 all of them were added: 5 planes of 2.4 ns gave 12 ns (known issue 144).
    """
    planes = _child_planes(im, c, max_ram_gb)
    if n_planes(im) == 1:
        return next(planes)
    if parse_child_name(im.name)["kind"] in ADDED_OVER_Z:
        return sum(planes)
    weights = _child_planes(photons, c, max_ram_gb) if photons is not None and n_planes(photons) == n_planes(im) else None
    total = weight = plain = count = 0.0
    for p in planes:
        w = np.nan_to_num(next(weights)) if weights is not None else np.ones(p.shape)
        w = np.where(np.isfinite(p), w if w.shape == p.shape else 1.0, 0.0)
        v = np.where(np.isfinite(p), p, 0.0)
        total, weight, plain, count = total + v * w, weight + w, plain + v, count + np.isfinite(p)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(weight > 0, total / weight, plain / count)      # a pixel without photons: the mean of its planes


def n_planes(im) -> int:
    """The Z planes of a LAS X child (1 without a Z axis)."""
    dims = "".join(im.dims)
    return int(im.shape[dims.index("Z")]) if "Z" in dims else 1


def _child_range(im, c, max_ram_gb):
    """Smallest and largest value in all Z planes of a child, for unit_check: the statistics in the XML are those of the whole child."""
    ends = [(p[np.isfinite(p)].min(), p[np.isfinite(p)].max()) for p in _child_planes(im, c, max_ram_gb) if np.isfinite(p).any()]
    return np.array([min(e[0] for e in ends), max(e[1] for e in ends)] if ends else [np.nan])


def _hist_rows(values, weights, bins, label, unit):
    m = np.isfinite(values) & (weights > 0)
    if not m.any():
        return [], None
    h, e = np.histogram(values[m], bins=bins, weights=weights[m])
    return [{"series": label, "bin_left": float(e[i]), "bin_right": float(e[i + 1]), "unit": unit,
             "photon_weighted_count": float(h[i])} for i in range(h.size)], (h, e)


def _map_stats(name, val, w, unit, ucheck, thr):
    nf = int((~np.isfinite(val) & (w >= thr)).sum())
    st = _map_stats0(name, val, w, unit, ucheck, thr)
    st["n_pixels_not_fitted_by_lasx"] = nf
    return st


def _map_stats0(name, val, w, unit, ucheck, thr):
    m = np.isfinite(val) & (w >= thr)
    if not m.any():
        return {"map": name, "unit": unit, "n_pixels": 0, "n_photons": 0.0, "unit_check": ucheck["status"]}
    p5, p50, p95 = weighted_percentiles(val[m], w[m], [5, 50, 95])
    return {"map": name, "unit": unit, "n_pixels": int(m.sum()), "n_photons": float(w[m].sum()),
            "photon_weighted_mean": float((val[m] * w[m]).sum() / w[m].sum()), "photon_weighted_median": p50,
            "photon_weighted_p5": p5, "photon_weighted_p95": p95, "min": float(val[m].min()),
            "max": float(val[m].max()), "unit_check": ucheck["status"], "unit_check_detail": ucheck["detail"]}


# ---------------------------------------------------------------------------
# main entry point

def decays_allowed_for_fit(fit_source: str, raw_acc, stored: dict) -> dict:
    """
    The decay histograms stored by LAS X that may be fitted, {channel: decay}.
    `fit.source: ptu` requires a PTU export: without a usable one (raw_acc is
    None) none is allowed, so every channel is skipped with a reason. Up to
    1.3.1 the stored decay was fitted in its place (known issue 23).
    """
    return {} if fit_source == "ptu" and raw_acc is None else stored


def own_fit_skip_reason(fd, channel: int, raw_format, raw_note: str = "", ptu_required: bool = False) -> str:
    """
    Reason why channel `channel` (0-based) of a FLIM acquisition gets no own
    decay fit and no phasor. Called only when neither a decoded raw source
    (PTU export) nor a LAS X stored whole-image decay histogram exists for it,
    or when `fit.source: ptu` forbids the stored one (ptu_required).
    Example: a channel whose LifetimeDecays entry has an empty RawDataFrequency
    is skipped, and this function writes the reason.
    """
    if ptu_required:
        return (f"no own decay fit / phasor: fit.source = 'ptu' requires a PTU export, and none could be used "
                f"({raw_note}); the decay histogram stored by LAS X is not fitted in its place "
                "(set fit.source to auto or lasx_stored_decay for that)")
    entries = fd.findall("LifetimeDecays/LifetimeDecays") if fd is not None else []
    mine = [L for L in entries if int(_fl(L, "Channel", -1)) == channel and is_whole_image(L)]
    if fd is None:
        what = "the acquisition XML has no FlimData element"
    elif not entries:
        what = "LAS X stored no decay histogram (FlimData/LifetimeDecays has no entries)"
    elif mine and all(_floats(L, "RawDataFrequency").size == 0 for L in mine):
        what = (f"the LAS X FlimData/LifetimeDecays entry of channel {channel + 1} has an empty "
                "RawDataFrequency (no decay histogram stored)")
    else:
        what = f"LAS X stored no whole-image decay histogram for channel {channel + 1}"
    why = (f"no own decay fit / phasor: {what}, and raw photons in LAS X '{raw_format}' format "
           "are not decodable (no PTU export used)")
    if raw_note and "PTU" in raw_note:
        why += f"; {raw_note}"
    return why


# ---------------------------------------------------------------------------
def analyse_lif_flim(lif_path: str, image_path: str, out_dir: str, base: str, cfg: dict,
                     um_per_px: float | None, size_yx: tuple | None = None,
                     um_per_px_y: float | None = None) -> list[dict]:
    """
    Analyse one raw FLIM acquisition (`image_path` = liffile path of a
    LifFlimImage) and write every output into `out_dir` as
    f'{base}__flim_<kind>.<ext>'. Returns one record per file written:
    {'file','kind','channel','scale_bar_um','n_photons','notes'}.

    um_per_px: pixel size of the converted series (OME PhysicalSizeX, um).
    If None, the acquisition's own vendor calibration (RawData VoxelSizeX)
    is used; the source is recorded. Never assumed.
    um_per_px_y: its pixel size in Y, when it is known: the label of a bar says
    so when it holds along X only.
    size_yx: rows and columns of the converted series, which um_per_px belongs
    to (None: those of the acquisition); map_pixel_size.
    Sources are opened read-only; nothing is written next to them.
    """
    import liffile
    fc = settings(cfg)
    if fc["phasor"]["harmonic"] != 1:             # no function below takes another one, and LAS X stores maps of the first
        raise ValueError(f"phasor.harmonic is {fc['phasor']['harmonic']!r}: only the first harmonic is computed")
    render_cfg = (cfg or {}).get("render", {}) or {}
    plt = _style(fc)
    lif = _open_lif(lif_path)
    try:
        flim = [im for im in lif.images if isinstance(im, liffile.LifFlimImage) and im.path == image_path]
        if not flim:
            raise ValueError(f"{image_path!r} is not a LifFlimImage in {lif_path}")
        place, of = getattr(image_path, "place", 0), getattr(image_path, "of", 1)
        if len(flim) != of:
            raise ValueError(f"{len(flim)} raw FLIM images of {lif_path} are named {str(image_path)!r}: which one is meant has to be stated (RawImage)")
        flim = flim[place]
        by_el, ancestor = _image_tree(lif)
        kids = [im for im in lif.images if ancestor(im.xml_element) is flim]
        ra = flim.attrs["RawData"]
        freq_hz = float(ra["LaserPulseFrequency"])
        ds = flim.xml_element.find("./Data/SingleMoleculeDetection/Dataset")
        fd = ds.find("FlimData") if ds is not None else None
        prov = {"source": source_id(lif_path, image_path), "software": software_versions()}
        W = _Writer(out_dir, base, prov, fc, render_cfg)
        vx = (ra.get("VoxelSizeX") or 0) * 1e6
        if um_per_px is not None:
            cal, cal_src = float(um_per_px), "OME PhysicalSizeX of the converted series (argument um_per_px)"
            if vx > 0 and abs(vx / cal - 1) > 0.001:
                cal_src += f"; NOTE LAS X RawData VoxelSizeX = {vx:.6g} um differs by {100 * (vx / cal - 1):.3g}%"
        elif vx > 0:
            cal, cal_src = vx, "LAS X RawData VoxelSizeX of the FLIM acquisition (vendor metadata)"
        else:
            cal, cal_src = None, "uncalibrated: no pixel size in OME or LAS X RawData"
        vy = um_per_px_y if um_per_px is not None else (ra.get("VoxelSizeY") or 0) * 1e6
        y_by_x = float(vy) / cal if cal and vy and vy > 0 else 1.0          # 1.0: square, or Y is not known
        dets = _detectors(flim)
        nch = int(_fl(fd, "LifetimeDecays/NumberChannels", len(dets)) or len(dets)) if fd is not None else len(dets)
        container = ancestor(flim.xml_element)
        windows = _detection_windows(container.xml_element if container is not None else None)
        # excitation lines recorded active in this acquisition's own LAS X settings (container first, then the
        # FLIM image itself); used to word the satellite-peak note, never assumed from the instrument
        lasers = recorded_laser_lines(container.xml_element if container is not None else None) \
            or recorded_laser_lines(flim.xml_element)
        stats = xml_image_stats(fd)
        rtol = fc["lasx"]["unit_check_rtol"]
        def size_of(shape):                       # um per pixel of a map of this many rows and columns
            raw, stated = tuple(flim.sizes.get(d, 1) for d in "YX"), stated_map_sizes(kids)
            if vx > 0:
                stated.setdefault(raw, vx)
            return map_pixel_size(shape, raw if size_yx is None or um_per_px is None else tuple(size_yx), cal, stated)

        # children by kind / channel
        single, stack = {}, {}
        for k in kids:
            pc = parse_child_name(k.name)
            if pc["kind"] in _STACK_KINDS:
                stack[pc["kind"]] = k
            elif pc["channel"] is not None and pc["component"] is not None:
                single[(pc["kind"], pc["channel"], pc["component"])] = k
        decs = whole_image_decays(fd)
        ph_set = lasx_phasor_settings(fd)
        # raw per-pixel source (PTU export) if configured and present
        raw_src, raw_acc, raw_note, warn = None, None, "", []
        try:
            export = export_there(lif_path, image_path, fc)      # before it is read; also one that cannot be used
        except OSError:
            export = None                         # so the next run looks at it again
        if fc["fit"]["source"] in ("auto", "ptu"):
            pth = find_ptu_export(lif_path, image_path, fc)
            unclear = ptu_of_several(image_path)
            if unclear and find_ptu_export(lif_path, str(image_path), fc):
                raw_note = f"PTU export is not used: {unclear}"
                warn.append(raw_note)
            elif pth:
                try:
                    raw_src = PtuHistogramSource(pth, max(map(n_planes, [flim] + kids)), nch)
                    raw_acc = accumulate_raw(raw_src, fc)
                except Exception as exc:
                    raw_note = f"PTU export {pth} could not be used ({type(exc).__name__}: {exc})"
                    raw_src = raw_acc = None
                    if export:
                        export["not_used"] = dict(reason=f"{type(exc).__name__}: {exc}"[:300], ptufile=ptufile_version())
                    if fc["fit"]["source"] == "auto":         # `ptu` fits nothing then, and lists the channels
                        warn.append(f"the {raw_note}. The decay that LAS X stored is fitted in its place, without a mask and without the phasor of each pixel from its photons "
                                    "(known issue 458)")
            elif fc["fit"]["source"] == "ptu":
                raw_note = "fit.source = 'ptu' but no PTU export found in ptu.search_dirs"
        fit_decs = decays_allowed_for_fit(fc["fit"]["source"], raw_acc, decs)
        if raw_acc is None and not raw_note:
            raw_note = (f"raw photons in LAS X '{ra.get('Format')}' format are not decoded; decay fits use the "
                        "per-channel whole-image decay histogram stored by LAS X in the acquisition XML "
                        "(no pixel mask applied by lmproc; LAS X thresholds as stored)")

        summary = {"lif_path": lif_path, "image_path": str(image_path), IMAGE_PLACE: [place, of], "base": base, "calibration_um_per_px": cal,
                   "calibration_source": cal_src, "frequency_hz": freq_hz, "tcspc_resolution_s": flim.tcspc_resolution,
                   "raw_format": ra.get("Format"), "decay_source_note": raw_note, "detectors": dets,
                   EXPORT_USED: export, "detection_windows_nm": windows, "recorded_laser_lines": lasers, "lasx_phasor_settings": ph_set,
                   "channels": {}}
        fit_rows, lasx_rows, mapstat_rows, phasor_rows, curve_rows = [], [], [], [], []
        skip_recs = []          # channels without own fit/phasor, with the reason (-> analysis_skipped.csv)
        lasx_rows = lasx_fit_table(fd)
        for r in lasx_rows:
            if r["channel"] is not None and 0 <= r["channel"] < len(dets):
                r["detector"] = dets[r["channel"]].get("Name")
        if lasx_rows:
            W.csv("lasx_fitparams", lasx_rows, n_photons=None,
                  notes="LAS X decay-fit model and parameters as stored in the XML (SI units: s); derived rows "
                        "computed by lmproc from those parameters are labelled in column 'source'")
        thr_l = fc["lasx"]["min_photons_per_pixel"]

        for c in range(nch):
            det = dets[c] if c < len(dets) else {"Name": f"channel {c + 1}"}
            why_skip = _skip_channel(det)
            chinfo = {"detector": det.get("Name"), "identifier": det.get("Identifier"),
                      "detection_window_nm": windows.get(str(det.get("Identifier")), []), "skipped": why_skip}
            summary["channels"][c] = chinfo
            if why_skip:
                continue
            chl = f"ch{c + 1}"
            wtxt = ", ".join(f"{a:.0f}-{b:.0f} nm" for a, b in chinfo["detection_window_nm"]) or "window not stored"
            chname = f"{det.get('Name')} ({wtxt})"
            # ---------------- A. LAS X maps ------------------------------
            w = None; w_src = ""
            photons = stack.get("Phasor Intensity", stack.get("Intensity"))
            if "Phasor Intensity" in stack:
                w = _child_plane(photons, c, fc["max_ram_gb"]); w_src = "LAS X 'Phasor Intensity' (photons/pixel)"
            elif "Intensity" in stack:
                w = _child_plane(photons, c, fc["max_ram_gb"]); w_src = "LAS X 'Intensity'"
            if w is not None:
                b = display_bin(w.shape, fc)
                um, no_um = size_of(w.shape)      # every LAS X map below has the pixels of w
                imax_full = float(np.percentile(w, fc["display"]["intensity_percentile"]))

                def tau_panel(ax, val_ns, title, fig, label="lifetime (ns)", rng=None):
                    V, I = weighted_map_display(val_ns, w, b)
                    lo_, hi_ = rng or weighted_percentiles(val_ns, np.where(w >= thr_l, w, 0), fc["display"]["tau_percentiles"])
                    if not (np.isfinite(lo_) and np.isfinite(hi_)):
                        lo_, hi_ = (np.nanmin(V), np.nanmax(V)) if np.isfinite(V).any() else (0.0, 1.0)
                    if hi_ <= lo_ * (1 + 1e-6):          # constant map: centre it, +-1 %
                        mid = lo_ if lo_ else 1.0
                        lo_, hi_ = mid * 0.99, mid * 1.01
                    imax = float(np.percentile(I, fc["display"]["intensity_percentile"])) or 1.0
                    rgb = lifetime_rgb(V, I, lo_, hi_, imax, fc["display"]["tau_cmap"])
                    rgb, sb, why = _barred(rgb, um, b, render_cfg, no_um, y_by_x)
                    _show(ax, rgb, title, why)
                    _cbar(fig, ax, lo_, hi_, fc["display"]["tau_cmap"], label)
                    return sb, why, (lo_, hi_, imax)

                planes_note = (f"; {n_planes(photons)} Z planes: photons and amplitudes are added, every other value is the mean of the planes, "
                               "weighted by their photons" if n_planes(photons) > 1 else "")
                disp_note = (f"display: block-binned x{b} (photons summed, lifetime photon-weighted); colour linear "
                             f"between photon-weighted p{fc['display']['tau_percentiles'][0]:g}-p{fc['display']['tau_percentiles'][1]:g} "
                             f"of pixels >= {thr_l} photons; brightness linear 0..p{fc['display']['intensity_percentile']:g} "
                             f"of binned photons; weights = {w_src}; pixel size {um} um ({cal_src})"
                             + (f"; {w.shape[1]} x {w.shape[0]} map pixels, each of {um / cal:g} x {um / cal:g} pixels of the image"
                                if um and um != cal else "") + planes_note)
                # mean decay time
                k_md = single.get(("FlimMeanDecayTime", c, 1))
                if k_md is not None:
                    md = _child_plane(k_md, c, fc["max_ram_gb"], photons)
                    uc = unit_check(_child_range(k_md, c, fc["max_ram_gb"]), k_md.uuid, stats, None, "FlimMeanDecayTime", rtol)
                    md_ns = md * 1e9
                    fig, ax = plt.subplots(1, 2, figsize=(7.0, 3.2), gridspec_kw={"width_ratios": [1.15, 1]})
                    sb, why, rng_ = tau_panel(ax[0], md_ns, "LAS X mean decay time (amplitude-weighted)", fig)
                    rows, he = _hist_rows(md_ns, np.where(w >= thr_l, w, 0), fc["lasx"]["hist_bins"], "FlimMeanDecayTime", "ns")
                    if he:
                        ax[1].stairs(he[0], he[1], fill=True, color=OKABE_ITO[5], alpha=0.8)
                    ax[1].set_xlabel("LAS X mean decay time (ns)"); ax[1].set_ylabel("photons per bin")
                    ax[1].set_title("photon-weighted histogram", loc="left")
                    fig.suptitle(chname, x=0.01, ha="left")
                    st = _map_stats("FlimMeanDecayTime", md_ns, w, "ns", uc, thr_l)
                    mapstat_rows.append({"channel": c + 1, "detector": det.get("Name"), "child": k_md.path, **st})
                    ax[1].text(0.98, 0.95, f"n = {st['n_pixels']} px, {st['n_photons']:.3g} photons", transform=ax[1].transAxes,
                               ha="right", va="top", fontsize=fc["display"]["font_sizes"][1])
                    fig.tight_layout()
                    W.figure(fig, f"lasx_meantau_{chl}", c + 1, sb, st["n_photons"],
                             f"LAS X FlimMeanDecayTime (LAS X fit result, not refitted); unit check {uc['status']}; "
                             + disp_note + ("" if sb else f"; NO SCALE BAR: {why}"),
                             {"child": k_md.path, "unit_check": uc, "colour_range_ns": rng_[:2]}, csv_rows=rows)
                # components
                comps = sorted(k[2] for k in single if k[0] == "FlimDecayTime" and k[1] == c)
                if comps:
                    fig, axs = plt.subplots(2, len(comps), figsize=(2.3 * len(comps) + 0.6, 4.6), squeeze=False)
                    sbc, notes_c, rows_c = None, [], []
                    for j, comp in enumerate(comps):
                        kt = single[("FlimDecayTime", c, comp)]
                        tv = _child_plane(kt, c, fc["max_ram_gb"], photons)
                        uc = unit_check(_child_range(kt, c, fc["max_ram_gb"]), kt.uuid, stats, None, "FlimDecayTime", rtol)
                        tns = tv * 1e9
                        st = _map_stats(f"FlimDecayTime {comp}", tns, w, "ns", uc, thr_l)
                        mapstat_rows.append({"channel": c + 1, "detector": det.get("Name"), "child": kt.path, **st})
                        flat = st["n_pixels"] and (st["max"] - st["min"]) <= 1e-3 * max(abs(st["max"]), 1e-12)
                        sbc, why, _ = tau_panel(axs[0, j], tns, f"tau{comp}" + (" (constant map)" if flat else ""), fig)
                        notes_c.append(f"tau{comp}: unit {uc['status']}, range {st.get('min', float('nan')):.4g}-{st.get('max', float('nan')):.4g} ns")
                        ka = single.get(("FlimAmplitude", c, comp))
                        if ka is not None:
                            av = _child_plane(ka, c, fc["max_ram_gb"])
                            A = _block(np.nan_to_num(av), b, "sum")
                            hi_a = float(np.percentile(A, fc["display"]["intensity_percentile"])) or 1.0
                            rgb = grey_rgb(A, 0.0, hi_a, fc["display"]["map_cmap"])
                            rgb, sbc2, why2 = _barred(rgb, um, b, render_cfg, no_um, y_by_x)
                            _show(axs[1, j], rgb, f"amplitude A{comp}", why2)
                            _cbar(fig, axs[1, j], 0, hi_a, fc["display"]["map_cmap"], "A (LAS X units, binned sum)")
                            st_a = _map_stats(f"FlimAmplitude {comp}", av, w, "LAS X amplitude units",
                                              unit_check(_child_range(ka, c, fc["max_ram_gb"]), ka.uuid, stats, None, "FlimAmplitude", rtol), thr_l)
                            mapstat_rows.append({"channel": c + 1, "detector": det.get("Name"), "child": ka.path, **st_a})
                        else:
                            axs[1, j].axis("off")
                    fig.suptitle(f"{chname}: LAS X component lifetimes (brightness = photons) and amplitudes", x=0.01, ha="left")
                    fig.tight_layout()
                    W.figure(fig, f"lasx_components_{chl}", c + 1, sbc, float(w.sum()),
                             "LAS X per-component FlimDecayTime / FlimAmplitude maps (LAS X fit results). "
                             "A constant tau map means LAS X fixed the lifetimes globally and fitted amplitudes per pixel. "
                             + "; ".join(notes_c) + "; " + disp_note + ("" if sbc else f"; NO SCALE BAR: {why}"),
                             {"components": comps})
                # tau histograms (mean + components)
                if k_md is not None or comps:
                    fig, ax = plt.subplots(figsize=(4.2, 3.0))
                    rows_h = []
                    series = ([("FlimMeanDecayTime", single.get(("FlimMeanDecayTime", c, 1)))] if k_md is not None else []) + \
                             [(f"FlimDecayTime {cp}", single[("FlimDecayTime", c, cp)]) for cp in comps]
                    allv = []
                    for nm, kk in series:
                        allv.append(_child_plane(kk, c, fc["max_ram_gb"], photons) * 1e9)
                    finite = np.concatenate([v[np.isfinite(v) & (w >= thr_l)] for v in allv]) if allv else np.zeros(0)
                    if finite.size:
                        lo_h, hi_h = np.percentile(finite, [0.5, 99.5]); hi_h = hi_h if hi_h > lo_h else lo_h + 1e-3
                        edges = np.linspace(lo_h, hi_h, fc["lasx"]["hist_bins"] + 1)
                        for (nm, kk), v, col in zip(series, allv, OKABE_ITO[1:] * 3):
                            rr, he = _hist_rows(v, np.where(w >= thr_l, w, 0), edges, nm, "ns")
                            rows_h += rr
                            if he:
                                ax.stairs(he[0], he[1], color=col, label=nm, lw=1.2)
                        ax.set_yscale("log")
                        ax.legend(frameon=False)
                    ax.set_xlabel("lifetime (ns)"); ax.set_ylabel("photons per bin")
                    ax.set_title(f"{chname}\nLAS X lifetimes, photon-weighted", loc="left")
                    fig.tight_layout()
                    W.figure(fig, f"lasx_tauhist_{chl}", c + 1, None, float(w[w >= thr_l].sum()),
                             f"plot (no scale bar). Pixels with >= {thr_l} photons ({w_src}); LAS X fit results{planes_note}.",
                             {"threshold_photons": thr_l}, csv_rows=rows_h)
                # chi2 / IRF / tail QC maps
                qc = [("ChiSquare", "LAS X chi-square", "1", 1.0), ("FlimInstrumentResponseFunctionShift", "IRF shift (ns)", "ns", 1e9),
                      ("FlimInstrumentResponseFunctionBackground", "IRF background", "LAS X units", 1.0),
                      ("FlimTailOffset", "tail offset", "LAS X units", 1.0)]
                qc = [(k_, t_, u_, s_, single[(k_, c, 1)]) for k_, t_, u_, s_ in qc if (k_, c, 1) in single]
                if qc:
                    fig, axs = plt.subplots(1, len(qc), figsize=(2.6 * len(qc) + 0.4, 2.8), squeeze=False)
                    sbq = None; nq = []
                    for j, (k_, t_, u_, s_, kk) in enumerate(qc):
                        v = _child_plane(kk, c, fc["max_ram_gb"], photons) * s_
                        uc = unit_check(_child_range(kk, c, fc["max_ram_gb"]), kk.uuid, stats, None, k_, rtol)
                        st = _map_stats(k_, v, w, u_, uc, thr_l)
                        mapstat_rows.append({"channel": c + 1, "detector": det.get("Name"), "child": kk.path, **st})
                        V = _block(np.where(np.isfinite(v), v, np.nan), b, "mean")
                        fin = V[np.isfinite(V)]
                        lo_q, hi_q = (np.percentile(fin, [1, 99]) if fin.size else (0, 1))
                        hi_q = hi_q if hi_q > lo_q else lo_q + 1e-6
                        rgb = grey_rgb(V, lo_q, hi_q, fc["display"]["map_cmap"])
                        rgb, sbq, why = _barred(rgb, um, b, render_cfg, no_um, y_by_x)
                        _show(axs[0, j], rgb, t_, why)
                        _cbar(fig, axs[0, j], lo_q, hi_q, fc["display"]["map_cmap"], f"{t_} [{u_}]" if u_ != "ns" else t_)
                        nq.append(f"{k_}: median {st.get('photon_weighted_median', float('nan')):.4g} {u_}, unit {uc['status']}")
                    fig.tight_layout()
                    W.figure(fig, f"lasx_fitqc_{chl}", c + 1, sbq, float(w.sum()),
                             "LAS X per-pixel fit QC maps (block-mean binned x%d, linear p1-p99): " % b + "; ".join(nq) + planes_note
                             + ("" if sbq else f"; NO SCALE BAR: {why}"),
                             {"maps": [q[0] for q in qc]})
                # fast FLIM
                if "Fast Flim" in stack:
                    kf = stack["Fast Flim"]
                    fv = _child_plane(kf, c, fc["max_ram_gb"], photons)
                    uc = unit_check(_child_range(kf, c, fc["max_ram_gb"]), kf.uuid, stats, c, "Fast Flim", rtol)
                    st_fx = stats.get(kf.uuid, {})
                    # XML 'FastFlimImage' stores a photon-weighted mean (SI) - verify the unit with it
                    xm = None
                    for uid, sd_ in stats.items():
                        if sd_.get("identifier") == "FastFlimImage":
                            xm = (sd_.get("mean") or [None] * (c + 1))[c] if c < len(sd_.get("mean") or []) else None
                            offs = (sd_.get("offset") or [None] * (c + 1))[c] if c < len(sd_.get("offset") or []) else None
                    fns = fv * 1e9
                    if xm:
                        wm = float((np.nan_to_num(fv) * w).sum() / max(w.sum(), 1e-12))
                        uc = {"status": "verified" if abs(wm / xm - 1) <= 0.05 else "mismatch", "unit": "s",
                              "detail": f"photon-weighted mean {wm:.6g} s vs XML FastFlimImage Mean {xm:.6g} s (5% tolerance: weights differ)"}
                    fig, ax = plt.subplots(1, 2, figsize=(7.0, 3.2), gridspec_kw={"width_ratios": [1.15, 1]})
                    sb, why, rng_ = tau_panel(ax[0], fns, "fast FLIM / mean arrival time, not a fitted lifetime", fig,
                                              label="mean arrival time (ns)")
                    rows, he = _hist_rows(fns, np.where(w >= thr_l, w, 0), fc["lasx"]["hist_bins"], "Fast Flim", "ns")
                    if he:
                        ax[1].stairs(he[0], he[1], fill=True, color=OKABE_ITO[2], alpha=0.8)
                    ax[1].set_xlabel("fast FLIM mean arrival time (ns)"); ax[1].set_ylabel("photons per bin")
                    ax[1].set_title("not a fitted lifetime", loc="left")
                    fig.suptitle(chname, x=0.01, ha="left")
                    st = _map_stats("Fast Flim", fns, w, "ns", uc, thr_l)
                    mapstat_rows.append({"channel": c + 1, "detector": det.get("Name"), "child": kf.path, **st})
                    fig.tight_layout()
                    W.figure(fig, f"fastflim_{chl}", c + 1, sb, st["n_photons"],
                             "LAS X 'Fast Flim' = photon mean arrival time relative to LAS X's time offset "
                             f"(XML IntensityOffset {offs if xm else 'n/a'} s); NOT a fitted lifetime; unit check "
                             f"{uc['status']} ({uc['detail']}); " + disp_note + ("" if sb else f"; NO SCALE BAR: {why}"),
                             {"child": kf.path, "unit_check": uc}, csv_rows=rows)

            # ---------------- B. own decay fits ---------------------------
            if raw_acc is not None:
                dec = {"counts": raw_acc["decay_masked"][c], "t_center_s": raw_src.t_center_s, "step_s": raw_src.step_s,
                       "period_s": raw_src.period_s, "lasx_irf": None, "lasx_fit": None}
                src_txt = (f"{OF_A_PTU_EXPORT} ({raw_src.description}); mask: pixels with >= "
                           f"{raw_acc['mask_threshold']:g} photons ({int(raw_acc['n_pixels_masked'][c])} pixel-planes); "
                           f"unmasked total {raw_acc['decay_all'][c].sum():.0f} photons")
            elif c in fit_decs:
                dec = fit_decs[c]
                src_txt = ("LAS X whole-image decay histogram stored in the acquisition XML "
                           f"(LowerIntensityThreshold {dec['lower_threshold']}, UpperIntensityThreshold {dec['upper_threshold']}, "
                           "all pixels; no lmproc mask possible: raw photons not decoded)"
                           + (f"; not fitted: the decays of {dec['n_regions']} region(s) drawn in LAS X" if dec["n_regions"] else ""))
            else:
                dec = None
                # No decay histogram for this channel: record WHY (no silent skip).
                why_nofit = own_fit_skip_reason(fd, c, ra.get("Format"), raw_note,
                                                ptu_required=fc["fit"]["source"] == "ptu")
                chinfo["own_fit_skipped"] = why_nofit
                skip_recs.append({"file": "", "kind": "flim_decay_fit+phasor", "channel": c + 1,
                                  "scale_bar_um": "", "n_photons": None, "skipped": why_nofit,
                                  "notes": f"{chname}: {why_nofit}"})
            fitres = None
            if dec is not None:
                if not dec["period_s"] and not freq_hz > 0:
                    raise ValueError(f"the file states neither the period of the decay of {chname} nor a pulse frequency above 0")
                per = dec["period_s"] or 1.0 / freq_hz
                fitres = fit_all_models(dec["counts"], dec["t_center_s"], dec["step_s"], per, fc["fit"], lasx_irf=dec.get("lasx_irf"))
                none_valid = fitres["selected"] is None       # known issue 459: the numbers are those of the best of the refused models, and every place says so
                used = min(range(len(fitres["fits"])), key=lambda i: fitres["fits"][i]["aic"]) if none_valid else fitres["selected"]
                sel = fitres["fits"][used]
                why_used = fitres["reason"] + (f": the lowest AIC, {model_label(sel)}, refused because {sel['invalid_reason']}" if none_valid else "")
                word = "not valid, lowest AIC" if none_valid else "selected"
                tailres = fit_tail_all(dec["counts"], dec["t_center_s"], dec["step_s"], per, fc["fit"], sel)
                tsel = tailres["fits"][tailres["selected"]] if tailres["selected"] is not None else None
                sat_note = satellite_note(sel, lasers) if sel["satellite"] else ""
                for i, r in enumerate(fitres["fits"]):
                    fit_rows.append({"channel": c + 1, "detector": det.get("Name"), "decay_source": src_txt,
                                     "fit_type": "reconvolution", "model": model_label(r),
                                     "selected": i == fitres["selected"], "selected_bic": i == fitres["selected_bic"],
                                     "selection_reason": why_used if i == used else "",
                                     **{k: v for k, v in r.items() if not k.startswith("_")}})
                for i, r in enumerate(tailres["fits"]):
                    fit_rows.append({"channel": c + 1, "detector": det.get("Name"), "decay_source": src_txt,
                                     "fit_type": "tail", "model": model_label(r),
                                     "selected": i == tailres["selected"], "selected_bic": "",
                                     "selection_reason": tailres["reason"] if i == tailres["selected"] else "",
                                     **{k: v for k, v in r.items() if not k.startswith("_")}})
                a = sel["_arrays"]
                # figure: decay + selected fit + IRF + tail fit, residuals of both
                fig, (ax1, ax2, ax3) = plt.subplots(3, 1, figsize=(5.4, 5.6), sharex=True,
                                                    gridspec_kw={"height_ratios": [3, 1, 1]})
                ax1.semilogy(a["t_ns"], np.maximum(a["counts"], 0.5), ".", ms=2.5, color="0.35", label="data (photons/bin)")
                ax1.semilogy(a["t_ns"], a["mu"], "-", color=OKABE_ITO[6], lw=1.2, label=f"{word}: " + model_label(sel))
                irf_sc = a["irf"] / a["irf"].max() * a["counts"].max()
                ax1.semilogy(a["t_ns"], np.maximum(irf_sc, 1e-1), "--", color=OKABE_ITO[5], lw=0.9,
                             label=f"fitted {'EMG' if sel['irf_model'] == 'emg' else 'Gaussian'} IRF (scaled)")
                if tsel is not None:
                    ta = tsel["_arrays"]
                    ax1.semilogy(*_gapped(ta["t_ns"], ta["mu"], sel["_model"].step), "-", color=OKABE_ITO[2], lw=1.0,
                                 label=f"tail fit, {tsel['n_exp']}-exp")
                lf_ = dec.get("lasx_fit")
                if lf_ is not None and lf_["curve"].size:
                    ax1.semilogy(lf_["time_s"] * 1e9, np.maximum(lf_["curve"], 0.5), ":", color=OKABE_ITO[3], lw=1.0, label="LAS X stored fit")
                ax1.set_ylim(max(0.5, a["counts"][a["counts"] > 0].min() * 0.5) if (a["counts"] > 0).any() else 0.5, a["counts"].max() * 3)
                ax1.set_ylabel("photons per bin")
                tl = [f"tau{i+1} = {_pm(sel[f'tau{i+1}_ns'], sel[f'tau{i+1}_ns_se'])} ns" for i in range(sel["n_exp"])]
                taus = "\n".join(", ".join(tl[j:j + 2]) for j in range(0, len(tl), 2))
                flag = sel["quality"]
                subbin = "" if sel["resolution_flag"] == "ok" else "  [sub-bin component: headline tau_int]"
                ax1.set_title(f"{chname}" + ("" if flag == "ok" else "  [POOR FIT]") + ("  [NO VALID MODEL]" if none_valid else "") + subbin
                              + f"\n{word}: {model_label(sel)}\n{taus}", loc="left")
                ax1.legend(frameon=False, loc="upper right", fontsize=fc["display"]["font_sizes"][2])
                for ax_, rr, col, lab in ((ax2, sel, "0.3", word), (ax3, tsel, OKABE_ITO[2], "tail fit")):
                    ax_.axhline(0, color="0.6", lw=0.6)
                    if rr is not None:
                        ax_.plot(*_gapped(rr["_arrays"]["t_ns"], rr["_arrays"]["residual_w"], sel["_model"].step),
                                 "-", color=col, lw=0.8)
                        # chi2 label in the axes title (outside the data area: cannot overlap the trace)
                        ax_.set_title(f"{lab}: chi2_red = {rr['chi2_red']:.3g}, n = {rr['n_photons']:.3g} photons"
                                      + ("" if rr["quality"] == "ok" else " [poor]"), loc="right",
                                      fontsize=fc["display"]["font_sizes"][1])
                    ax_.set_ylabel("(y-mu)/sqrt(mu)")
                ax3.set_xlabel("time after start of TCSPC window (ns)")
                fig.tight_layout()
                crows = [{"t_ns": float(t_), "counts": float(y_), "model_selected": float(m_), "irf_unit_area": float(i_),
                          "irf_scaled": float(d_), "weighted_residual_selected": float(r_)} for t_, y_, m_, i_, d_, r_ in
                         zip(a["t_ns"], a["counts"], a["mu"], a["irf"], irf_sc, a["residual_w"])]
                if tsel is not None:
                    tmap = {round(float(t_), 9): (float(m_), float(r_)) for t_, m_, r_ in
                            zip(tsel["_arrays"]["t_ns"], tsel["_arrays"]["mu"], tsel["_arrays"]["residual_w"])}
                    for cr in crows:
                        m_r = tmap.get(round(cr["t_ns"], 9))
                        cr["model_tail"], cr["weighted_residual_tail"] = (m_r if m_r else ("", ""))
                if lf_ is not None and lf_["curve"].size:       # the fit that LAS X stored has times of its own (not in the table up to 1.4.0)
                    crows += [{} for _ in range(lf_["curve"].size - len(crows))]
                    for cr, t_, y_ in zip(crows, lf_["time_s"], lf_["curve"]):
                        cr["lasx_fit_t_ns"], cr["lasx_fit"] = float(t_) * 1e9, float(y_)
                tail_txt = (f"tail fit ({tailres['window']}; t0 and satellite fixed from the selected fit; no reconvolution): "
                            f"{model_label(tsel)}, " + ", ".join(f"tau{i+1} = {_pm(tsel[f'tau{i+1}_ns'], tsel[f'tau{i+1}_ns_se'])} ns"
                                                               for i in range(tsel["n_exp"])) + f", chi2_red {tsel['chi2_red']:.3g}"
                            if tsel is not None else f"tail fit: {tailres['reason']}")
                W.figure(fig, f"fit_{chl}", c + 1, None, sel["n_photons"],
                         f"plot (no scale bar). {INTERPRETATION}. Own IRF-reconvolution Poisson-MLE fits over IRF models {fc['fit']['irf_models']} x "
                         f"{fc['fit']['models']}-exp (+/- satellite); decay source: {src_txt}; selected ({fc['fit']['criterion'].upper()}): "
                         f"{why_used}; BIC choice: {fitres['reason_bic']}; quality: {flag}; resolution: {sel['resolution_flag']}; "
                         f"headline lifetime: {sel['headline_lifetime']}; tau_amp ({sel['tau_amp_status']}) = "
                         f"{_pm(sel['tau_amp_ns'], sel['tau_amp_ns_se'])} ns (systematics-aware SE x sqrt(chi2_red) = "
                         f"{sel['tau_amp_ns_se_sys']:.2g}), tau_int = {_pm(sel['tau_int_ns'], sel['tau_int_ns_se'])} ns; {tail_txt}"
                         + (f"; {sat_note}" if sat_note else "")
                         + (f"; the decay cannot tell this from {sel['other_solution']}" if sel["other_solution"] else ""),
                         {"selected_model": {k: v for k, v in sel.items() if not k.startswith("_")},
                          "selected_tail_fit": {k: v for k, v in (tsel or {}).items() if not k.startswith("_")},
                          "satellite_detected": fitres["satellite_detected"], "satellite_hypothesis": sat_note}, csv_rows=crows)
                chinfo["fit"] = {k: v for k, v in sel.items() if not k.startswith("_")}
                chinfo["fit_selection"] = why_used
                if none_valid:
                    warn.append(f"no model of {chname} is valid. The figure and the summary give the lifetimes of the refused model with the lowest AIC: {model_label(sel)}, "
                                f"tau_amp = {sel['tau_amp_ns']:.4g} ns, refused because {sel['invalid_reason']} (known issue 459)")
                if fitres["better_refused"]:
                    warn.append(f"the lifetimes of {chname} can be wrong (quality \"{sel['quality']}\"): "
                                f"selected is {model_label(sel)} with tau_amp = {sel['tau_amp_ns']:.4g} ns, but {fitres['better_refused']} (known issue 438)")
                chinfo["fit_selection_bic"] = fitres["reason_bic"]
                chinfo["tail_fit"] = {k: v for k, v in (tsel or {}).items() if not k.startswith("_")}
                chinfo["satellite_hypothesis"] = sat_note

            # ---------------- C. phasor -----------------------------------
            if fitres is not None and not (np.isfinite(freq_hz) and freq_hz > 0):          # apparent lifetimes are the phase through the frequency: `inf`
                why_no = f"the file gives the pulse frequency as {freq_hz:g} Hz, and a phasor needs it (LaserPulseFrequency)"
                chinfo["phasor_skipped"] = why_no
                skip_recs.append({"file": "", "kind": "flim_phasor", "channel": c + 1, "scale_bar_um": "", "n_photons": None, "skipped": why_no,
                                  "notes": f"{chname}: {why_no}"})
            elif fitres is not None:
                irfp = irf_phasor(on_the_whole_decay(sel, dec["t_center_s"]), freq_hz)
                bg = sel.get("b_per_bin", 0.0) if fc["phasor"]["subtract_background_summed"] else 0.0
                _, g0, s0 = phasor_of_histogram(dec["counts"], dec["t_center_s"], freq_hz, bg)
                gc, sc_ = calibrate(g0, s0, irfp)
                tph, tmod = apparent_lifetimes(gc, sc_, freq_hz)
                prow = {"channel": c + 1, "detector": det.get("Name"), "what": "summed decay (fitted histogram)" if np.all(sel["_arrays"]["window"]) else "summed decay (all bins, also those outside fit_window_ns)",
                        "G_raw": g0, "S_raw": s0, "G": float(gc), "S": float(sc_), "tau_phase_ns": float(tph),
                        "tau_modulation_ns": float(tmod), "background_subtracted_per_bin": bg,
                        "irf_phase_rad": irfp["phase_rad"], "irf_modulation": irfp["modulation"],
                        "irf_analytic_phase_rad": irfp["analytic_phase_rad"], "irf_analytic_modulation": irfp["analytic_modulation"],
                        "calibration": f"{irf_words(sel)} through the identical binning; no reference dye",
                        "n_photons": float(np.sum(dec["counts"]))}
                # per-pixel phasor maps
                pmap_src, G, S, I = None, None, None, None
                if raw_acc is not None:
                    I = raw_acc["I"][c]
                    with np.errstate(invalid="ignore", divide="ignore"):
                        G, S = raw_acc["IG"][c] / I, raw_acc["IS"][c] / I
                    pmap_src = "per-pixel phasor from raw photons (phasorpy phasor_from_signal, axis H)"
                elif "Phasor Real" in stack and "Phasor Imaginary" in stack and w is not None:
                    pr = _child_plane(stack["Phasor Real"], c, fc["max_ram_gb"], photons)
                    pi_ = _child_plane(stack["Phasor Imaginary"], c, fc["max_ram_gb"], photons)
                    pint = _child_plane(stack["Phasor Intensity"], c, fc["max_ram_gb"]) if "Phasor Intensity" in stack else w
                    chk = lasx_phasor_frame_check(pint, pr, pi_, dec, freq_hz, fc["phasor"]["frame_check_tol"])
                    prow.update({f"lasx_frame_{k}": v for k, v in chk.items()})
                    if chk["frame"] == "raw":
                        G, S, I = pr, pi_, pint
                        pmap_src = ("LAS X per-pixel 'Phasor Real/Imaginary' (computed by LAS X from raw photons; verified to be "
                                    f"uncalibrated raw-frame phasors: |mean difference| = {chk['distance']:.2g}), re-calibrated "
                                    "with the fitted-IRF phasor" + planes_note)
                    else:
                        pmap_src = None
                        prow["note"] = "LAS X phasor maps not in the raw frame (frame check failed); per-pixel phasor not reported"
                if G is not None:
                    from phasorpy.phasor import phasor_threshold
                    Gc, Sc = calibrate(G, S, irfp)
                    mean_ = np.asarray(I, float)
                    lit = np.isfinite(Gc) & np.isfinite(Sc) & (mean_ > 0)    # a pixel without photons has no phasor: NaN, which the filter leaves out (up to 1.4.2: 0)
                    Gf, Sf = np.where(lit, Gc, np.nan), np.where(lit, Sc, np.nan)
                    Gf, Sf = (median_of_lit(v, fc["phasor"]["median_size"], fc["phasor"]["median_repeat"]) for v in (Gf, Sf))
                    mt, Gt, St = phasor_threshold(mean_, Gf, Sf, mean_min=float(fc["phasor"]["min_photons_per_pixel"]))
                    with np.errstate(invalid="ignore", divide="ignore"):
                        tp, tm = apparent_lifetimes(Gt, St, freq_hz)
                    ok = np.isfinite(Gt) & np.isfinite(St)
                    wI = np.where(ok, mean_, 0.0)
                    npx = int(ok.sum()); nph = float(wI.sum())
                    prow2 = {"channel": c + 1, "detector": det.get("Name"), "what": "per-pixel maps (photon-weighted mean)",
                             "G": float((Gt[ok] * wI[ok]).sum() / max(nph, 1e-12)) if npx else None,
                             "S": float((St[ok] * wI[ok]).sum() / max(nph, 1e-12)) if npx else None,
                             "tau_phase_ns": weighted_percentiles(tp, wI, [50])[0] if npx else None,
                             "tau_modulation_ns": weighted_percentiles(tm, wI, [50])[0] if npx else None,
                             "n_pixels": npx, "n_photons": nph, "source": pmap_src,
                             "median_filter": f"{fc['phasor']['median_size']}x{fc['phasor']['median_size']}, {fc['phasor']['median_repeat']} repeat(s)",
                             "threshold_photons_per_pixel": fc["phasor"]["min_photons_per_pixel"],
                             "note": "tau values are photon-weighted MEDIANS of apparent lifetimes"}
                    phasor_rows += [prow, prow2]
                    # figure
                    b = display_bin(mean_.shape, fc)
                    um_p, no_um_p = size_of(mean_.shape)
                    fig = plt.figure(figsize=(7.2, 6.0))
                    gs = fig.add_gridspec(2, 2)
                    ax0 = fig.add_subplot(gs[0, 0])
                    rng2 = [[-0.05, 1.05], [-0.05, 0.65]]
                    Hh, xe, ye = np.histogram2d(Gt[ok], St[ok], bins=fc["phasor"]["hist_bins"], range=rng2, weights=wI[ok])
                    ax0.imshow(np.log10(Hh.T + 1), origin="lower", extent=[*rng2[0], *rng2[1]], cmap=fc["display"]["map_cmap"], aspect="equal")
                    from phasorpy.lifetime import phasor_semicircle, phasor_from_lifetime
                    sg, ss = phasor_semicircle(); ax0.plot(sg, ss, color="w", lw=0.8)
                    ax0.plot(gc, sc_, "+", color=OKABE_ITO[4], ms=9, mew=1.5)
                    points = [{"series": "phasor_summed_decay", "G": float(gc), "S": float(sc_)}]
                    for i in range(sel["n_exp"]):
                        pg, ps = phasor_from_lifetime(freq_hz * 1e-6, sel[f"tau{i+1}_ns"])
                        ax0.plot(pg, ps, "o", mfc="none", color=OKABE_ITO[2], ms=5)
                        points.append({"series": f"phasor_fitted_tau{i+1}", "G": float(pg), "S": float(ps)})
                    ax0.set_xlabel("G (calibrated)"); ax0.set_ylabel("S (calibrated)")
                    ax0.set_title("phasor plot (photons, log10)\n+ summed decay; o fitted tau_i on semicircle", loc="left")
                    sbp = None
                    for j, (val, nm) in enumerate(((tp, "apparent phase lifetime"), (tm, "apparent modulation lifetime"))):
                        axm = fig.add_subplot(gs[0, 1] if j == 0 else gs[1, 0])
                        V, Ib = weighted_map_display(val, wI, b)
                        lo_, hi_ = weighted_percentiles(val, wI, fc["display"]["tau_percentiles"])
                        if not (np.isfinite(lo_) and np.isfinite(hi_)) or hi_ <= lo_:
                            lo_, hi_ = 0.0, 5.0
                        imax = float(np.percentile(_block(mean_, b, "sum"), fc["display"]["intensity_percentile"])) or 1.0
                        rgb = lifetime_rgb(V, _block(mean_, b, "sum"), lo_, hi_, imax, fc["display"]["tau_cmap"])
                        rgb, sbp, whyp = _barred(rgb, um_p, b, render_cfg, no_um_p, y_by_x)
                        _show(axm, rgb, nm + " (phasor-derived)", whyp)
                        _cbar(fig, axm, lo_, hi_, fc["display"]["tau_cmap"], nm.split()[1] + " lifetime (ns)")
                    axh = fig.add_subplot(gs[1, 1])
                    hr = []
                    fin = np.concatenate([tp[ok & np.isfinite(tp)], tm[ok & np.isfinite(tm)]])
                    if fin.size:
                        lo_h, hi_h = np.percentile(fin, [0.5, 99.5]); hi_h = hi_h if hi_h > lo_h else lo_h + 1e-3
                        edges = np.linspace(lo_h, hi_h, fc["lasx"]["hist_bins"] + 1)
                        for val, nm, col in ((tp, "tau_phase", OKABE_ITO[1]), (tm, "tau_modulation", OKABE_ITO[5])):
                            rr, he = _hist_rows(val, wI, edges, nm, "ns"); hr += rr
                            if he:
                                axh.stairs(he[0], he[1], color=col, label=nm.replace("_", " "))
                        axh.legend(frameon=False)
                    axh.set_xlabel("apparent lifetime (ns)"); axh.set_ylabel("photons per bin")
                    axh.set_title(f"n = {npx} px, {nph:.3g} photons", loc="left")
                    fig.suptitle(f"{chname}: phasor (apparent lifetimes; fitted values are in __flim_fit)", x=0.01, ha="left")
                    fig.tight_layout()
                    # the phasor plot: its two kinds of points and every bin that holds photons (up to 1.4.0 the table had neither)
                    hr += points + [{"series": "phasor2d", "photon_weighted_count": float(Hh[i, j]), "G_bin_left": float(xe[i]),
                                     "G_bin_right": float(xe[i + 1]), "S_bin_left": float(ye[j]), "S_bin_right": float(ye[j + 1])}
                                    for i, j in np.argwhere(Hh > 0)]
                    W.figure(fig, f"phasor_{chl}", c + 1, sbp, nph,
                             f"source: {pmap_src}; calibration: fitted {IRF_NAMES.get(sel['irf_model'], sel['irf_model'])} IRF phasor (phase {irfp['phase_rad']:.4f} rad, "
                             f"modulation {irfp['modulation']:.4f}) - no reference dye; median filter "
                             f"{fc['phasor']['median_size']}x{fc['phasor']['median_size']} x{fc['phasor']['median_repeat']}; threshold "
                             f">= {fc['phasor']['min_photons_per_pixel']} photons/pixel; maps block-binned x{b}; "
                             "phasor plot panel has no scale bar (plot)" + ("" if sbp else f"; NO SCALE BAR on maps: {whyp}"),
                             {"irf_phasor": irfp}, csv_rows=hr)
                else:
                    phasor_rows.append(prow)
                chinfo["phasor_summed"] = prow

        # LAS X phasor plot image, as stored (all channels)
        if fc["lasx"]["render_phasor_plot"] and "Phasor Plot" in stack:
            kp = stack["Phasor Plot"]
            arr = np.asarray(kp.asarray(), float)
            arr = arr if arr.ndim == 3 else arr[None]
            fig, axs = plt.subplots(1, arr.shape[0], figsize=(2.6 * arr.shape[0], 2.0), squeeze=False)
            for j in range(arr.shape[0]):
                axs[0, j].imshow(arr[j], cmap=fc["display"]["map_cmap"], interpolation="nearest")
                axs[0, j].set_title(f"ch{j + 1} (LAS X 'Phasor Plot')", loc="left")
                axs[0, j].set_xlabel("plot pixel"); axs[0, j].set_ylabel("plot pixel")
            fig.tight_layout()
            W.figure(fig, "lasx_phasorplot", None, None, None,
                     "LAS X 'Phasor Plot' image rendered as stored (linear, min-max); it is a plot, not a micrograph: "
                     "no scale bar, axes are LAS X plot pixels (G/S axis calibration not stored in the XML)",
                     {"child": kp.path, "shape": list(arr.shape)})
        if fit_rows:
            W.csv("fits", fit_rows, n_photons=None,
                  notes=f"own IRF-reconvolution Poisson-MLE fits, every model; column 'selected'; {INTERPRETATION}")
        if mapstat_rows:
            W.csv("lasx_mapstats", mapstat_rows, notes=f"LAS X maps, photon-weighted statistics over pixels >= {thr_l} photons")
        if phasor_rows:
            W.csv("phasor", phasor_rows, notes="phasor summary: summed-decay phasor and per-pixel maps; apparent lifetimes")
        summary["interpretation"] = INTERPRETATION
        summary["records_before_summary"] = len(W.records)
        summary["software"] = prov["software"]
        summary["source"] = prov["source"]
        summary["flim_config"] = fc
        W.json("summary", summary, notes="all per-channel results and provenance")
        W.records[-1]["warnings"] = warn
        # Records with a 'skipped' reason write no file; analysis.run_flim_hook
        # routes them to reports/analysis_skipped.csv.
        return W.records + skip_recs
    finally:
        lif.close()
