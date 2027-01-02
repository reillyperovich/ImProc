# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.spectral - detection-window spectra and coarse channel emission
profiles, from VENDOR METADATA ONLY (no band is ever assumed or guessed).
Lambda-scan (spectral-axis) images are not handled by this module, so a
'spectrum' here is (a) the excitation lines and detection windows that were
set, and (b) the background-subtracted mean intensity of each fluorescence
channel plotted at its detection-band centre.

(a) DETECTION WINDOWS  <base>__spectral_windows.{png,pdf,csv,json}
    Leica LIF (liffile, XML only; image = the LAS X element whose path equals
        the Bio-Formats series name, k-th occurrence):
        channel k        own ChannelDescription k: DetectorName, DyeName,
                         ChannelType (PhotonCounting/PhotonIntegration/
                         MeanArrivalTime), DigitalGatingMode,
                         SequentialSettingIndex s; where the file writes none
                         (most of LAS X 3 and older), s is the sequence of the
                         k-th active detector (lmproc.lif_channels)
        setting          HardwareSetting/ATLConfocalSettingDefinition (master);
                         for sequential acquisitions with >1 sequence, the
                         s-th LDM_Block_Sequential_List definition for lasers
                         and detectors
        detector         DetectorList/Detector[@Name = DetectorName]: Type,
                         ScanType (Internal = descanned HyD S/X, RLD = non-
                         descanned NDD, TLD = transmitted), Gain,
                         AcquisitionModeName (HyD mode), Channel number
        band             MultiBand[@Channel = Detector@Channel] in Spectro
                         (internal detectors) or Spectro_RLD (non-descanned,
                         4Tune) : LeftWorld..RightWorld nm. LAS X stores
                         Spectro only in the master setting; for a sequence
                         s > 0 of a multi-sequence acquisition the master band
                         is used and flagged band_confidence =
                         'master_setting_only'. A channel whose sequence
                         index has no definition at all takes detector,
                         band and lasers from the master setting, is
                         flagged the same way and gets a missing row
                         (field 'sequence_setting').
        excitation       AotfList/Aotf/LaserLineSetting with IntensityDev >
                         spectral.laser_min_intensity_percent (%), per sequence;
                         multiphoton lines (> axis maximum) are listed in the
                         figure as text, not drawn.
    Olympus cellSens (.vsi; <base>.original_metadata.json):
        The light-path element names are stored by cellSens under the keys
        'Microscope Objective Name #k' (the objective first, then one group
        per channel). Groups = equal split of the remaining elements into
        SizeC groups. A band-pass name 'B<centre>/<width>' gives
        centre -/+ width/2. A band is ACCEPTED only when exactly one distinct
        band-pass of the channel's group contains that channel's OME
        EmissionWavelength (as corrected by lmproc convert); otherwise the
        band is listed as missing. band_confidence = 'inferred_validated'.
        Laser lines are not recorded by cellSens -> listed as missing
        (OME ExcitationWavelength is used if present). Exposure per channel =
        OME Plane ExposureTime.
    Zeiss .czi: the light sources of each channel in the file (lasers, or the
        colours of the lamp), not ExcitationWavelength, which is the best
        wavelength of the dye (known issue 475). None stated -> missing.
    Other formats: OME ExcitationWavelength (line) and EmissionWavelength
        (a single value, no band edges -> band listed as missing).
    Every absent value -> <work_dir>/reports/spectral_missing.csv.

(b) EMISSION PROFILE  <base>__emission_profile.{png,pdf,csv,json}
    Channels: role FL with an accepted band. Common mask = Otsu threshold
    (lmproc.analysis.otsu_threshold, 256 bins) on S = sum over those channels
    of (MIP_c - background_c), mask = S > threshold. Per channel: mean +- SD
    of (MIP_c - background_c) over the mask pixels, n = mask pixels; plotted at
    the band centre, horizontal error bar = half the band width. Raw and
    normalised (to the largest mean) panels. Channels that differ in detector,
    gain, detector mode, exposure or excitation setting are flagged 'not
    directly comparable' (figure and CSV); those settings are recorded.

Credit: Reilly Perovich (ORCID 0009-0002-2767-9060).
"""
from __future__ import annotations

import json
import os
import re

import numpy as np

from . import analysis as an
from . import naming as nm
from .czi_names import light_of_channels
from .light_sources import oir_light


# ---------------------------------------------------------------------------
# Leica LIF
# ---------------------------------------------------------------------------
def _hw(xe):
    att = xe.find("./Data/Image/Attachment[@Name='HardwareSetting']")
    if att is None:
        return None, []
    main = att.find("ATLConfocalSettingDefinition")
    if main is None:
        main = att.find("LDM_Block_Sequential/LDM_Block_Sequential_Master/ATLConfocalSettingDefinition")
    seqs = att.findall("LDM_Block_Sequential/LDM_Block_Sequential_List/ATLConfocalSettingDefinition")
    return main, seqs


def _band_of(defn, det_channel: str):
    if defn is None or det_channel is None:
        return None, ""
    for blk in ("Spectro", "Spectro_RLD"):
        for mb in defn.findall(f"{blk}/MultiBand"):
            if mb.get("Channel") == det_channel:
                b0, b1 = an._f(mb.get("LeftWorld")), an._f(mb.get("RightWorld"))
                if b0 is not None and b1 is not None and b1 > b0:
                    return (b0, b1), f"{blk}/MultiBand[@Channel={det_channel}]"
                return None, f"{blk}/MultiBand[@Channel={det_channel}] has no valid edges ({b0}, {b1})"
    return None, ""


def _lasers_of(defn, thr: float) -> list:
    out = []
    if defn is None:
        return out
    names = {an._f(l.get("Wavelength")): l.get("LaserName") for l in defn.findall("LaserArray/Laser")}
    for k, a in enumerate(defn.findall("AotfList/Aotf")):
        for l in a.findall("LaserLineSetting"):
            wl, it = an._f(l.get("LaserLine")), an._f(l.get("IntensityDev"))
            if wl is not None and it is not None and it > thr:
                out.append(dict(wavelength_nm=wl, intensity_percent=it, aotf=k, laser=names.get(wl, "")))
    return out


def lif_windows(lif_path: str, name: str, occurrence: int, chans: list, acfg: dict) -> dict:
    import liffile
    from .catalog import channel_props_of
    from .lif_channels import channel_settings
    thr = float(acfg["spectral"].get("laser_min_intensity_percent", 0.0))
    with liffile.LifFile(lif_path) as lf:
        images = list(lf.images)
        paths = [im.path for im in images]
        hit = nm.resolve_image(paths, name, occurrence)          # one name resolver (lmproc.naming)
        if hit is None:                                           # never another image of the same name
            n_same = len(nm.images_named(paths, name))
            reason = nm.not_found_reason(name, occurrence, n_same, os.path.basename(lif_path))
            return dict(channels=[], lasers=[], meta={}, not_found=reason,
                        missing=[dict(channel="", field="all", reason=reason)])
        im = images[hit[0]]
        xe = im.xml_element
        props = channel_props_of(xe)
        # known issue 565: the settings hold one window, the last one
        moves = (f"a wavelength scan of {im.sizes['\u03bb']} steps: the detection window is another one at each step, and the setting holds one of them only"
                 if "\u03bb" in getattr(im, "dims", ()) else "")
        # known issue 594: of an excitation scan they hold the laser of one step
        swept = (f"an excitation scan of {im.sizes['\u039b']} steps: the laser is another one at each step, and the setting holds one of them only"
                 if "\u039b" in getattr(im, "dims", ()) else "")
        main, seqs = _hw(xe)
        multi = len(seqs) > 1
        # most files of LAS X 3 and older write no sequence beside a channel: then it is that of its detector (KNOWN_ISSUES 102)
        order = channel_settings(xe) if multi and any(not p.get("SequentialSettingIndex") for p in props) else None
        meta = dict(source="Leica LIF XML (liffile)", image_path=im.path, occurrence=occurrence,
                    n_sequences=max(1, len(seqs)), objective=None if main is None else main.get("ObjectiveName"),
                    numerical_aperture=None if main is None else main.get("NumericalAperture"),
                    pinhole_airy=None if main is None else main.get("PinholeAiry"),
                    pixel_dwell_time_s=None if main is None else main.get("PixelDwellTime"),
                    frame_average=None if main is None else main.get("FrameAverage"),
                    line_average=None if main is None else main.get("LineAverage"),
                    frame_accumulation=None if main is None else main.get("FrameAccumulation"),
                    filters=[] if main is None else [dict(wheel=w.get("FilterWheelName"), filter=w.get("FilterName"))
                                                    for w in main.findall("FilterWheel/Wheel")])
        out, missing, lasers_all = [], [], {}
        if main is None:
            older = xe.find("./Data/Image/Attachment[@Name='HardwareSettingList']") is not None        # LAS AF (KNOWN_ISSUES 103)
            no_setting = "no HardwareSetting attachment"
            if xe.find("./Data/Image/Attachment[@Name='HardwareSetting']") is not None:          # a camera: its filter cubes and exposure times are there
                no_setting = "the HardwareSetting attachment has no settings of a confocal scanner; those of a camera or another kind are not read for this table"
            missing.append(dict(channel="", field="hardware_setting", reason=no_setting + (
                "; the HardwareSettingList of older files is not read for this table" if older else "")))
        if len(props) != len(chans):
            missing.append(dict(channel="", field="channel_alignment",
                                reason=f"{len(props)} LIF ChannelDescriptions vs {len(chans)} converted channels"))
        for k, ch in enumerate(chans):
            p = props[k] if k < len(props) else {}
            s = int(p.get("SequentialSettingIndex") or 0)
            if order is not None and not p.get("SequentialSettingIndex"):
                s = order["channels"][k]["sequence"] if k < len(order["channels"]) else None
            # a sequence index with no definition of its own falls back to the master setting: recorded,
            # and the band is flagged as master_setting_only (never presented as read 'exact')
            no_seq_def = multi and s is not None and s >= len(seqs)
            defn = None if s is None else seqs[s] if (multi and s < len(seqs)) else main
            if no_seq_def:
                missing.append(dict(channel=k, field="sequence_setting",
                                    reason=(f"SequentialSettingIndex {s} but only {len(seqs)} sequence definitions: "
                                            "detector, band and excitation taken from the master setting")))
            det = None
            for d_ in (defn, main):
                if d_ is None:
                    continue
                for e in d_.findall("DetectorList/Detector"):
                    if e.get("Name") == p.get("DetectorName"):
                        det = e
                        break
                if det is not None:
                    break
            band, bsrc = _band_of(defn, None if det is None else det.get("Channel"))
            conf = "master_setting_only" if no_seq_def else "exact"
            if band is not None and no_seq_def:
                bsrc = "master " + bsrc + f" (no definition for sequence {s})"
            if band is None and defn is not main:
                band, bsrc = _band_of(main, None if det is None else det.get("Channel"))
                if band is not None:
                    conf = "master_setting_only"
                    bsrc = "master " + bsrc + f" (sequence {s} definition has no Spectro block)"
            lz = [] if swept else _lasers_of(defn, thr)
            if s is not None:
                lasers_all[s] = lz
            dye = p.get("DyeName") or (det.get("DyeName") if det is not None else "") or ch.get("dye") or ""
            if band is not None and moves:
                band, bsrc = None, moves
            rec = dict(channel=k, name=ch.get("name"), role=ch.get("role"), colour=ch.get("colour"), dye=dye,
                       detector=p.get("DetectorName"), detector_type=None if det is None else det.get("Type"),
                       scan_type=None if det is None else det.get("ScanType"),
                       detector_mode=None if det is None else det.get("AcquisitionModeName"),
                       gain=None if det is None else an._f(det.get("Gain")),
                       channel_type=p.get("ChannelType"), gating=p.get("DigitalGatingMode"), sequence=s,
                       excitation=json.dumps([dict(nm=l["wavelength_nm"], pct=round(l["intensity_percent"], 3))
                                              for l in lz]),
                       exposure_s=None)
            if ch.get("role") == "TL" or (det is not None and det.get("ScanType") == "TLD"):
                rec.update(band_begin_nm=None, band_end_nm=None, band_source="transmitted light (no emission band)",
                           band_confidence="not_applicable")
            elif band is None:
                why = no_setting if main is None else bsrc or (f"no MultiBand for detector channel {det.get('Channel')}" if det is not None
                               else f"detector '{p['DetectorName']}' not in DetectorList" if p.get("DetectorName") else "the file names no detector beside this channel")
                rec.update(band_begin_nm=None, band_end_nm=None, band_source="", band_confidence="missing")
                missing.append(dict(channel=k, field="detection_band", reason=why))
            else:
                rec.update(band_begin_nm=band[0], band_end_nm=band[1], band_source=bsrc, band_confidence=conf)
            if swept and ch.get("role") != "TL":
                missing.append(dict(channel=k, field="excitation", reason=swept))
            elif s is None:
                missing.append(dict(channel=k, field="excitation",
                                    reason=f"the file does not show in which sequence it was scanned: {order['reason']}"))
            elif not lz and defn is not None and ch.get("role") != "TL":
                missing.append(dict(channel=k, field="excitation",
                                    reason=f"no laser line in AotfList with IntensityDev > {thr} % in sequence {s}; "
                                           "a laser that the file names elsewhere (LaserArray, for example a pulsed or infrared one) is not read for this table"))
            out.append(rec)
        meta["lasers_by_sequence"] = {str(k): v for k, v in lasers_all.items()}
    return dict(channels=out, lasers=[dict(l, sequence=s) for s, v in lasers_all.items() for l in v],
                meta=meta, missing=missing)


# ---------------------------------------------------------------------------
# Olympus cellSens
# ---------------------------------------------------------------------------
def _numbered(d: dict, stem: str) -> list:
    out = []
    for k, v in d.items():
        m = re.fullmatch(re.escape(stem) + r"\s*#(\d+)", k)
        if m:
            out.append((int(m.group(1)), v))
    return [v for _, v in sorted(out)]


def cellsens_windows(row: dict, st, chans: list, acfg: dict) -> dict:
    sp = acfg["spectral"]
    p = os.path.join(an.meta_dir_of(row), row["out_base"] + ".original_metadata.json")
    om = {}
    if os.path.exists(p):
        with open(p, encoding="utf8") as fh:
            j = json.load(fh)
        om = {**(j.get("global") or {}), **(j.get("series") or {})}
    elems = _numbered(om, "Microscope Objective Name")
    nC = len(chans)
    missing, out = [], []
    groups = None
    if elems and len(elems) > 1 and (len(elems) - 1) % nC == 0:
        g = (len(elems) - 1) // nC
        groups = [elems[1 + k * g: 1 + (k + 1) * g] for k in range(nC)]
    meta = dict(source="cellSens original metadata (" + os.path.basename(p) + ")" if om else "none",
                light_path_elements=elems, objective=elems[0] if elems else om.get("Microscope Objective Name"),
                numerical_aperture=om.get("Microscope Numerical Aperture"),
                camera=next((v for v in _numbered(om, "Microscope Device Model") if "camera" in str(v).lower()), None),
                camera_bit_depth=om.get("Microscope Camera Actual Bit Depth"),
                laser_lamp_intensity_raw=_numbered(om, "Microscope Laser/Lamp Intensity"),
                grouping=(f"objective + {nC} groups of {(len(elems) - 1) // nC}" if groups else
                          f"not groupable ({len(elems)} elements, {nC} channels)"))
    if not om:
        missing.append(dict(channel="", field="all", reason="no original_metadata.json"))
    rb = re.compile(sp["cellsens_band_regex"])
    rd = re.compile(sp["cellsens_dichroic_regex"])
    for k, ch in enumerate(chans):
        oc = st.channels[k] if k < len(st.channels) else {}
        wl = oc.get("emission_nm")
        exl = oc.get("excitation_nm")
        expo = st.planes.get((0, k, 0), {}).get("exposure_s")
        grp = groups[k] if groups else []
        cands = sorted({(float(m.group(1)) - float(m.group(2)) / 2, float(m.group(1)) + float(m.group(2)) / 2, e)
                        for e in grp for m in [rb.match(str(e).strip())] if m})
        dich = [e for e in grp if rd.match(str(e).strip())]
        rec = dict(channel=k, name=ch.get("name"), role=ch.get("role"), colour=ch.get("colour"),
                   dye=ch.get("dye", "") or "", detector=meta["camera"], detector_type="camera",
                   scan_type="widefield/spinning disk", detector_mode="", gain=None,
                   channel_type="", gating="", sequence=None, exposure_s=expo,
                   excitation=json.dumps([dict(nm=exl, pct=None)]) if exl else "[]",
                   light_path_group=json.dumps(grp), dichroic=";".join(dich),
                   vendor_emission_nm=wl)
        if ch.get("role") == "TL":
            rec.update(band_begin_nm=None, band_end_nm=None, band_source="transmitted light (no emission band)",
                       band_confidence="not_applicable")
        else:
            inside = sorted({(a, b) for a, b, e in cands if wl is not None and a <= wl <= b})
            if wl is None:
                why = "no OME EmissionWavelength to validate a light-path band-pass"
            elif not groups:
                why = meta["grouping"]
            elif not cands:
                why = f"no band-pass filter name in light-path group {grp}"
            elif len(inside) != 1:
                why = (f"{len(inside)} distinct band-passes of group {grp} contain the emission wavelength "
                       f"{wl:g} nm (need exactly 1)")
            else:
                why = ""
            if why:
                rec.update(band_begin_nm=None, band_end_nm=None, band_source="", band_confidence="missing")
                missing.append(dict(channel=k, field="detection_band", reason=why))
            else:
                a, b = inside[0]
                fname = [e for a_, b_, e in cands if (a_, b_) == (a, b)][0]
                rec.update(band_begin_nm=a, band_end_nm=b, band_confidence="inferred_validated",
                           band_source=(f"cellSens light-path element '{fname}' (group {k}); contains OME "
                                        f"EmissionWavelength {wl:g} nm"))
            if not exl:
                missing.append(dict(channel=k, field="excitation",
                                    reason="laser line not recorded in cellSens metadata (only 'Laser/Lamp Intensity #k' values)"))
        out.append(rec)
    lasers = [dict(wavelength_nm=r["excitation"] and json.loads(r["excitation"])[0]["nm"], intensity_percent=None,
                   sequence=r["sequence"], laser="OME ExcitationWavelength")
              for r in out if r["excitation"] not in ("[]", "")]
    return dict(channels=out, lasers=lasers, meta=meta, missing=missing)


# a .czi or .lsm of a confocal microscope states its bands; the table must not say that the file has none (known issue 442)
NOT_FROM_FILE = "; the bands that a file of this format can state are not read for this table"


def czi_light(path: str, n: int) -> tuple:
    """(czi_names.light_of_channels of a .czi with n channels, why there is none)."""
    try:
        light = light_of_channels(path)
    except (OSError, ValueError) as e:
        return [], f"the source file cannot be read ({e})"
    return (light, "") if len(light) == n else ([], f"the source file names {len(light)} channel(s) and the image has {n}")


def ome_windows(st, chans: list, light=None, no_light: str = "") -> dict:
    """light: for a .czi or .oir, the light of each channel (czi_light, light_sources.oir_light); None for the other formats, whose OME ExcitationWavelength is taken."""
    out, missing, lasers = [], [], []
    for k, ch in enumerate(chans):
        oc = st.channels[k] if k < len(st.channels) else {}
        nm_, stated = ([oc["excitation_nm"]] if oc.get("excitation_nm") else [], "OME ExcitationWavelength") if light is None else light[k] if k < len(light) else ([], "")
        rec = dict(channel=k, name=ch.get("name"), role=ch.get("role"), colour=ch.get("colour"),
                   dye=ch.get("dye", "") or (oc.get("fluor") or ""), detector="", detector_type="",
                   scan_type="", detector_mode="", gain=None, channel_type="", gating="", sequence=k,
                   exposure_s=st.planes.get((0, k, 0), {}).get("exposure_s"),
                   excitation=json.dumps([dict(nm=x, pct=None) for x in nm_]), vendor_excitation_nm=oc.get("excitation_nm"),
                   vendor_emission_nm=oc.get("emission_nm"), band_begin_nm=None, band_end_nm=None,
                   band_source="", band_confidence="missing")
        if ch.get("role") == "TL":
            rec.update(band_source="transmitted light (no emission band)", band_confidence="not_applicable")
        else:
            missing.append(dict(channel=k, field="detection_band",
                                reason=("only a single OME EmissionWavelength "
                                        f"({oc['emission_nm']:g} nm), no band edges" if oc.get("emission_nm")
                                        else "no OME EmissionWavelength") + NOT_FROM_FILE))
            lasers += [dict(wavelength_nm=x, intensity_percent=None, sequence=k, laser=stated) for x in nm_]
            if not nm_ and oc.get("excitation_nm"):              # known issue 475
                missing.append(dict(channel=k, field="excitation", reason=f"{no_light or 'LmProc finds no light source of the channel in the source file'}; its ExcitationWavelength "
                                    f"({oc['excitation_nm']:g} nm) can be the best wavelength of the dye and is not shown as the light"))
            elif not nm_:
                missing.append(dict(channel=k, field="excitation", reason="no OME ExcitationWavelength" if light is None else
                                    no_light or "LmProc finds no light source of the channel in the source file"))
        out.append(rec)
    return dict(channels=out, lasers=lasers, meta=dict(source="OME-XML only"), missing=missing)


def detection_windows(row: dict, st, chans: list, acfg: dict, lif_occurrence: int = 0) -> dict:
    ext = os.path.splitext(str(row.get("path", "")))[1].lower()
    if ext == ".lif":
        return lif_windows(row["path"], str(row.get("name")), lif_occurrence, chans, acfg)
    if ext == ".vsi":
        return cellsens_windows(row, st, chans, acfg)
    if ext == ".czi":
        return ome_windows(st, chans, *czi_light(row["path"], len(chans)))
    if ext == ".oir":                                          # not those of the OME-TIFF: one of an earlier version has the edges of the bands (known issue 560)
        return ome_windows(st, chans, *oir_light(row["path"], [st.channels[k].get("name") if k < len(st.channels) else None for k in range(len(chans))]))
    return ome_windows(st, chans)


# ---------------------------------------------------------------------------
# figures
# ---------------------------------------------------------------------------
def _label(r):
    s = f"ch{r['channel']:02d} {r.get('name') or 'unnamed'}"
    d = (r.get("dye") or "").replace("Leica/", "")
    return s + (f" | {d}" if d else "")


def line_labels(ax, lines: dict) -> float:
    """Write the names of the excitation lines ({nm: [text, ...]}) upright above the axes, and return the height that they take, in points. The sequences that
    use the same line share one text, and texts of lines that are close together are moved apart, so that each can be read (known issue 441)."""
    if not lines:
        return 0.0
    fig, texts = ax.figure, []
    for wl in sorted(lines):
        same = f"{wl:g} nm"                            # "488 nm (1 %) seq 0, (2 %) seq 1"
        one = [lines[wl][0], *(t.removeprefix(same).strip() for t in lines[wl][1:])]
        texts.append(ax.annotate(", ".join(t for t in one if t), (wl, 1.0), xycoords=("data", "axes fraction"), xytext=(0, 3), textcoords="offset points",
                                 rotation=90, va="bottom", ha="center", fontsize=6, annotation_clip=False))
    boxes, pt = [t.get_window_extent(fig.canvas.get_renderer()) for t in texts], 72.0 / fig.dpi
    at, gap = [ax.transData.transform((wl, 0))[0] * pt for wl in sorted(lines)], max(b.width for b in boxes) * pt + 1
    place = list(at)
    for i in range(1, len(place)):
        place[i] = max(place[i], place[i - 1] + gap)
    for t, x, p in zip(texts, at, place):
        t.set_position((p - x, 3))
    return max(b.height for b in boxes) * pt + 3


def windows_figure(base, win, out_dir, acfg, versions, common_side):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    import pandas as pd
    lo_ax, hi_ax = acfg["spectral"]["axis_nm"]
    rows = win["channels"]
    stem = os.path.join(out_dir, f"{base}__spectral_windows")
    off_axis = []
    # FLIM auxiliary channels (no display colour) take the colour of the FL
    # channel recorded by the same detector, so one detector = one colour.
    # No other channel does: UNKNOWN is grey here as in its PNG
    det_col = {r.get("detector"): r.get("colour") for r in rows if r.get("role") == "FL" and r.get("colour")}
    rows = [dict(r, colour=r.get("colour") or (det_col.get(r.get("detector")) if r.get("role") == "FLIM_AUX" else None)) for r in rows]
    with an.style():
        fig, ax = plt.subplots(figsize=(6.6, 0.9 + 0.32 * max(1, len(rows))))
        for i, r in enumerate(rows):
            y = len(rows) - 1 - i
            col = an.chan_colour(r, i)
            if r.get("band_begin_nm") is not None:
                b0, b1 = r["band_begin_nm"], r["band_end_nm"]
                c0, c1 = max(b0, lo_ax), min(b1, hi_ax)
                ls = "-" if r["band_confidence"] == "exact" else "--"
                ax.add_patch(Rectangle((c0, y - 0.36), c1 - c0, 0.72, facecolor=col, alpha=0.35, edgecolor=col,
                                       lw=0.9, ls=ls))
                ax.text(min(c1 + 3, hi_ax - 1), y, f"{b0:.0f}\u2013{b1:.0f} nm" + (" \u2192" if b1 > hi_ax else ""),
                        va="center", ha="left" if c1 + 60 < hi_ax else "right", fontsize=6,
                        bbox=dict(facecolor="white", edgecolor="none", pad=0.6) if c1 + 60 < hi_ax else None)
            else:
                txt = ("transmitted light: no emission band" if r["band_confidence"] == "not_applicable"
                       else "band not read: see spectral_missing.csv")
                ax.text((lo_ax + hi_ax) / 2, y, txt, va="center", ha="center", fontsize=6, style="italic",
                        color=an.NEUTRAL, bbox=dict(facecolor="white", edgecolor="none", pad=0.6))
        seen, drawn = set(), {}
        for l in win["lasers"]:
            wl = l.get("wavelength_nm")
            if wl is None:
                continue
            key = (wl, l.get("sequence"))
            if key in seen:
                continue
            seen.add(key)
            pct = l.get("intensity_percent")
            lab = f"{wl:g} nm" + (f" ({pct:.3g} %)" if pct is not None else "")
            if win["meta"].get("n_sequences", 1) > 1:
                lab += f" seq {l.get('sequence')}"
            if lo_ax <= wl <= hi_ax:
                wl = round(float(wl), 2)                             # a file can state 488.00000000000006
                if wl not in drawn:
                    ax.axvline(wl, color="#333333", lw=1.0, ls=(0, (3, 1.5)))
                drawn.setdefault(wl, []).append(lab)
            else:
                off_axis.append(lab)
        ax.set_xlim(lo_ax, hi_ax)
        ax.set_ylim(-0.6, len(rows) - 0.4)
        ax.set_yticks(range(len(rows)))
        ax.set_yticklabels([_label(r) for r in rows][::-1])
        ax.set_xlabel("Wavelength (nm)")
        n_on = sum(1 for l in win["lasers"] if l.get("wavelength_nm") is not None)
        above = line_labels(ax, drawn)                               # the title and the note stand above the names of the lines, not on them
        if off_axis:
            ax.annotate("Excitation outside axis (e.g. multiphoton): " + ", ".join(off_axis), (1.0, 1.0), xycoords="axes fraction", xytext=(0, above + 2),
                        textcoords="offset points", ha="right", va="bottom", fontsize=6)
        ax.set_title("Detection windows (boxes) and excitation lines (dashed) recorded at acquisition", loc="left", pad=above + (14 if off_axis else 4))
        notes = []
        if not n_on:
            notes.append("excitation wavelengths not read: see spectral_missing.csv")
        if any(r.get("band_confidence") in ("inferred_validated", "master_setting_only") for r in rows):
            notes.append("dashed outline: band inferred from the light-path filter name or the master setting "
                         "(see CSV band_source)")
        if notes:
            import textwrap
            nt = "; ".join(notes)
            ax.annotate(textwrap.fill(nt[0].upper() + nt[1:] + ".", 120), (0.0, 0.0), xycoords="axes fraction", xytext=(0, -30), textcoords="offset points",
                        fontsize=6, ha="left", va="top", color=an.NEUTRAL)
        desc = (f"{base}: detection windows from {win['meta'].get('source')}; solid box = band read directly, "
                "dashed box = band inferred/validated or from the master setting (see CSV band_source); "
                "lasers with intensity > threshold drawn as dashed lines.")
        files = an.save_figure(fig, stem, f"{base} detection windows", desc, versions)
        plt.close(fig)
    recs = [dict(record="detection_band", **r) for r in rows] + \
           [dict(record="excitation_line", channel="", **{k: v for k, v in l.items()}) for l in win["lasers"]]
    csvp = an.write_csv(pd.DataFrame(recs), stem + ".csv")
    an.write_json(dict(common_side, figure=files, csv=csvp, kind="spectral_windows", metadata=win["meta"],
                       missing=win["missing"], off_axis_excitation=off_axis), stem + ".json")
    return dict(series=base, file=files[1], kind="spectral_windows", channel="all", scale_bar_um="",
                notes="wavelength diagram (no image panel)")


def comparability(rows: list) -> tuple:
    """(flag, differing attributes) for channels in one profile."""
    keys = ("detector", "detector_type", "detector_mode", "gain", "exposure_s", "excitation", "sequence")
    diff = [k for k in keys if len({json.dumps(r.get(k), default=str) for r in rows}) > 1]
    return bool(diff), [PLAIN.get(k, k) for k in diff]


def not_stated(rows: list) -> list:
    """What the file does not state for some channel, so that nobody knows whether it is the same for all: the excitation, or both gain and exposure time
    (known issue 435)."""
    return [what for what, gone in (("the excitation setting", lambda r: r.get("excitation") in (None, "", "[]")),
                                    ("the gain or the exposure time", lambda r: all(_missing(r.get(k)) for k in ("gain", "exposure_s")))) if any(gone(r) for r in rows)]


def _missing(v) -> bool:
    return v is None or v == "" or v != v


PLAIN = {"detector": "detector", "detector_type": "detector type", "detector_mode": "detector mode",
         "gain": "gain", "exposure_s": "exposure time", "excitation": "excitation setting",
         "sequence": "acquisition sequence"}


def emission_profile(base, st, win, per_ch, stats_rows, out_dir, acfg, versions, common_side):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import pandas as pd
    sp = acfg["spectral"]
    bg = {r["channel"]: r["background"] for r in stats_rows if r.get("population") == "mip"}
    use = [r for r in win["channels"] if r["role"] == "FL" and r.get("band_begin_nm") is not None
           and r["channel"] in per_ch and per_ch[r["channel"]].get("mip") is not None]
    if len(use) < int(sp["min_channels_for_profile"]):
        return None, (f"{len(use)} fluorescence channel(s) with a known detection band "
                      f"(need >= {sp['min_channels_for_profile']})")
    S = None
    for r in use:
        a = per_ch[r["channel"]]["mip"].astype(np.float64) - bg[r["channel"]]
        S = a if S is None else S + a
    thr = an.otsu_threshold(S, 256)
    mask = S > thr
    n = int(mask.sum())
    if n == 0:
        return None, "empty Otsu mask on the channel sum"
    flag, diff = comparability(use)
    unknown = [] if flag else not_stated(use)
    out = []
    for r in use:
        v = per_ch[r["channel"]]["mip"][mask].astype(np.float64) - bg[r["channel"]]
        out.append(dict(series=base, channel=r["channel"], name=r["name"], dye=r["dye"],
                        band_begin_nm=r["band_begin_nm"], band_end_nm=r["band_end_nm"],
                        band_centre_nm=(r["band_begin_nm"] + r["band_end_nm"]) / 2,
                        band_width_nm=r["band_end_nm"] - r["band_begin_nm"], band_confidence=r["band_confidence"],
                        background=bg[r["channel"]], mean_bg_subtracted=float(v.mean()), sd=float(v.std()),
                        n_mask_pixels=n, detector=r.get("detector"), detector_type=r.get("detector_type"),
                        detector_mode=r.get("detector_mode"), gain=r.get("gain"), exposure_s=r.get("exposure_s"),
                        excitation=r.get("excitation"), sequence=r.get("sequence"),
                        directly_comparable=not flag and not unknown,
                        comparability_note=("not directly comparable: differ in " + ", ".join(diff)) if flag else
                        "not known whether directly comparable: the file does not state " + ", ".join(unknown) if unknown else
                        "same detector settings and excitation"))
    mx = max(abs(o["mean_bg_subtracted"]) for o in out) or 1.0
    for o in out:
        o["normalised_mean"] = o["mean_bg_subtracted"] / mx
        o["normalised_sd"] = o["sd"] / mx
    stem = os.path.join(out_dir, f"{base}__emission_profile")
    with an.style():
        fig, axs = plt.subplots(1, 2, figsize=(6.8, 2.8), gridspec_kw=dict(wspace=0.35))
        for k, (ycol, ecol, ax) in enumerate((("mean_bg_subtracted", "sd", axs[0]),
                                              ("normalised_mean", "normalised_sd", axs[1]))):
            for i, o in enumerate(out):
                col = an.chan_colour(next(r for r in use if r["channel"] == o["channel"]), i)
                ax.errorbar(o["band_centre_nm"], o[ycol], xerr=o["band_width_nm"] / 2, yerr=o[ecol], fmt="o",
                            color=col, ms=4, lw=0.9, capsize=2,
                            mfc="white" if o["band_confidence"] != "exact" else col,
                            label=f"ch{o['channel']:02d}" + (f" {o['dye'].replace('Leica/', '')}" if o["dye"] else ""))
                # the number only: a whole name ran over the next point (known issue 441); the names are in the legend
                ax.annotate(f"ch{o['channel']:02d}", (o["band_centre_nm"], o[ycol]), textcoords="offset points", xytext=(4, 4), fontsize=6)
            ax.axhline(0, color=an.NEUTRAL, lw=0.5)
            ax.set_xlabel("Detection-band centre (nm); bar = band width")
            ax.set_xlim(*sp["axis_nm"])
            ax.margins(y=0.15)
        axs[0].set_ylabel("Mean \u2212 background in mask (raw counts)")
        axs[1].set_ylabel("Normalised to largest channel mean")
        axs[0].set_title(f"Channel emission profile, n = {n} mask pixels", loc="left")
        axs[1].set_title("Normalised", loc="left")
        axs[1].legend(loc="upper left", bbox_to_anchor=(1.02, 1.0), fontsize=6)
        if not any(json.loads(o["excitation"] or "[]") for o in out):
            diff_note = " The excitation was not read: see spectral_missing.csv."
        else:
            diff_note = ""
        if unknown:
            diff_note = " Not known whether directly comparable: the file does not state " + ", ".join(unknown) + "."
        if flag or diff_note:
            import textwrap
            fig.text(0.01, -0.04, textwrap.fill(("Not directly comparable: channels differ in " + ", ".join(diff) +
                     " (recorded in CSV)." if flag else "") + diff_note +
                     " Error bars: SD across mask pixels (y), half band width (x).", 130), fontsize=6, ha="left", va="top")
        desc = (f"{base}: background-subtracted mean (+-SD across {n} pixels of the common Otsu mask on the sum "
                f"of FL channel MIPs, threshold {thr:g}) per channel at its detection-band centre. Open markers: "
                "band inferred/validated or from master setting.")
        files = an.save_figure(fig, stem, f"{base} emission profile", desc, versions)
        plt.close(fig)
    csvp = an.write_csv(pd.DataFrame(out), stem + ".csv")
    an.write_json(dict(common_side, figure=files, csv=csvp, kind="emission_profile", mask_rule=
                       "Otsu (256 bins) on sum over FL channels of (MIP - background); mask = sum > threshold",
                       otsu_threshold=thr, n_mask_pixels=n, projection="per-channel MIP (as intensity analysis)",
                       directly_comparable=not flag and not unknown, differing=diff, not_stated=unknown), stem + ".json")
    return dict(series=base, file=files[1], kind="emission_profile", channel="all", scale_bar_um="",
                notes=("not directly comparable: " + ", ".join(diff)) if flag else "not known whether directly comparable: not stated: " + ", ".join(unknown) if unknown else "line/point plot (no image panel)"), ""


def analyse_spectral(row, st, chans, per_ch, stats_rows, out_dir, base, cfg, acfg, versions, common_side,
                     lif_occurrence=0) -> dict:
    idx, skipped = [], []
    win = detection_windows(row, st, chans, acfg, lif_occurrence)
    missing = [dict(series=base, source=row.get("path"), **m) for m in win["missing"]]
    none = win.get("not_found") or "no channel records"      # an occurrence not found names itself
    if win["channels"]:
        idx.append(windows_figure(base, win, out_dir, acfg, versions, common_side))
    else:
        skipped.append(dict(series=base, kind="spectral_windows", channel="", reason=none))
    res, why = emission_profile(base, st, win, per_ch, stats_rows, out_dir, acfg, versions, common_side) \
        if win["channels"] else (None, none)
    if res:
        idx.append(res)
    else:
        skipped.append(dict(series=base, kind="emission_profile", channel="", reason=why))
    return {"index": idx, "skipped": skipped, "missing": missing}
