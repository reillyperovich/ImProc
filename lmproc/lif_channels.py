# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.lif_channels - which detector, dye and laser line belong to which channel of a confocal image in a Leica .lif,
and how many bits its values have.

Why. Bio-Formats (LIFReader.translateDetectors; the same in 8.0.0 and 9.0.0) collects the dyes of ALL settings that are
stored with an image, first those of the setting that was open when the image was saved and then those of the sequences,
drops a dye that comes twice, and gives the last SizeC of them to the channels. For a sequential scan the names are
then mostly one or more channels off: a nuclear stain can be named "Leica/SiR". The excitation wavelengths are given
to the channels by another count, which is wrong still more often. KNOWN_ISSUES 101.

What the file says. An image holds the setting of every sequence (LAS X: ATLConfocalSettingDefinition; older LAS AF
files without sequences: FilterSettingRecord), and in each its detectors ("IsActive"), the dye and the band of each
detector, and the laser lines with their intensity. The channels of the image are the active detectors of the first
sequence in their order, then those of the second, and so on. Two readings:

  property   LAS X 4 (and some of LAS X 3) writes detector, dye and sequence of each channel beside the channel
             (ChannelProperty: DetectorName, DyeName, SequentialSettingIndex). Taken as it is.
  detectors  else the k-th active detector of the sequences is channel k. Accepted only when their number is the number of
             channels, and, when there is more than one sequence, when the colour table (LUTName) of every channel is that
             of its detector. A derived image with fewer channels, or one whose colours were changed afterwards, is
             "not confirmed".

  Checked on the headers of 95 public .lif files (one per record; 1,664 images): where both readings are possible they
  gave the same sequence for all 347 channels.

A dye is what was chosen in LAS X for the detector; it says nothing of the sample. An excitation wavelength is
given only when exactly one laser line was on in the sequence of the channel: with two, the file does not say which of
them excites the dye.

Images of a camera have no such setting; nothing is said of them here (status "none").

Credit: Reilly Perovich (ORCID 0009-0002-2767-9060).
"""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET

NONE, READ, NOT_CONFIRMED = "no confocal setting", "read", "not confirmed"

_SETTING = "ATLConfocalSettingDefinition"
_OWN_CHANNELS = "./Data/Image/ImageDescription/Channels/ChannelDescription"


def _number(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def hardware_settings(xe) -> list:
    """The different hardware settings stored with an image: one. LAS X writes the same one twice into an image that it
    merged from the tiles of a scan; two that differ were not seen."""
    found = (xe.findall("./Data/Image/Attachment[@Name='HardwareSetting']")
             or xe.findall("./Data/Image/Attachment[@Name='HardwareSettingList']/HardwareSetting"))
    return list({ET.tostring(h).strip(): h for h in reversed(found)}.values())[::-1] if len(found) > 1 else found


def sequences_of(hardware) -> list:
    """The setting of each sequence, in the order of the scan; the one setting of an image without sequences."""
    block = "LDM_Block_Sequential/LDM_Block_Sequential_"
    return (hardware.findall(f"{block}List/{_SETTING}") or hardware.findall(_SETTING)[:1]
            or hardware.findall(f"{block}Master/{_SETTING}")[:1])


def laser_lines(setting) -> list:
    """[(wavelength in nm, intensity in %)] of the laser lines that were on in one setting, each wavelength once. Only the
    intensity says it: the state of the laser is that of the moment of saving, and LAS AF did not use IsLineChecked."""
    out = {}
    for line in setting.findall("AotfList/Aotf/LaserLineSetting"):
        nm, pct = _number(line.get("LaserLine")), _number(line.get("IntensityDev"))
        if nm and pct and pct > 0:
            out[nm] = max(pct, out.get(nm, 0.0))
    return sorted(out.items())


def _dye(text) -> str:
    text = (text or "").strip()
    return "" if text == "None" else text


def _detectors(setting) -> list:
    """One dict per active detector of a setting, in the order of the file."""
    dyes = {b.get("Channel"): _dye(b.get("DyeName"))
            for block in ("Spectro_RLD", "Spectro") for b in setting.findall(f"{block}/MultiBand")}
    luts = {x.get("Channel"): x.get("LutName") for x in setting.findall("LUT_List/LUT")}
    return [dict(detector=d.get("Name") or "", dye=dyes.get(d.get("Channel"), ""), lut=luts.get(d.get("Channel")))
            for d in setting.findall("DetectorList/Detector") if d.get("IsActive") == "1"]


def _from_records(hardware) -> list:
    """The channels of an older LAS AF image without sequences, whose setting is a list of FilterSettingRecord."""
    records = hardware.findall("FilterSetting/FilterSettingRecord")
    def value(cls, attribute):
        return [(r.get("ObjectName") or "", r.get("Data"), r.get("Variant") or "") for r in records
                if r.get("ClassName") == cls and r.get("Attribute") == attribute]
    # Data = the number of the detector: 1 to 5 inside the scan head, as "SP Mirror Channel 1" to "5"; 100 for transmitted
    # light; from 1000 non-descanned ones, from 1200 APDs. These have no mirror, so no dye ("PMT NDD1" is not "PMT 1"). The
    # records are in the order of the names (HyD 2 before PMT 1), the channels in that of the DetectorList of newer images
    active = [(name, _number(unit) or 0) for name, unit, state in value("CDetectionUnit", "State") if state == "Active"]
    active.sort(key=lambda d: (1000 <= d[1] < 1200, d[1]))
    stains = {_number(re.sub(r"\D+", "", name)): stain for name, _, stain in value("CSpectrophotometerUnit", "Stain")}
    lines = {}
    for name, nm, pct in value("CAotf", "Intensity"):      # "AOBS" is the beam splitter, "...Low" the second level
        nm, pct = _number(nm), _number(pct)
        if "AOTF" in name.upper() and not name.endswith("Low") and nm and nm > 300 and pct and pct > 0:
            lines[nm] = max(pct, lines.get(nm, 0.0))
    return [dict(sequence=0, detector=name, dye=_dye(stains.get(unit)), lines=sorted(lines.items())) for name, unit in active]


def channel_settings(xe) -> dict:
    """What the setting of a confocal image says of its channels. xe: the <Element> of the image (liffile: xml_element).
    Returns dict(status, reading, reason, n_sequences, channels): status READ with one dict per channel (sequence,
    detector, dye, lines), NOT_CONFIRMED with the reason and no channels, or NONE for an image without such a setting."""
    from .catalog import channel_props_of
    out = dict(status=NONE, reading="", reason="", n_sequences=0, channels=[])
    hardware = hardware_settings(xe)
    settings = [sequences_of(h) for h in hardware]
    old = [] if any(settings) else [_from_records(h) for h in hardware]
    if not any(settings) and not any(old):
        return out
    props, n = channel_props_of(xe), len(xe.findall(_OWN_CHANNELS))

    def no(reason):
        return dict(out, status=NOT_CONFIRMED, reason=reason)
    if len(hardware) > 1:
        return no(f"{len(hardware)} different hardware settings are stored with the image")
    if old:
        if len(old[0]) != n:
            return no(f"{len(old[0])} active detectors for {n} channels")
        return dict(out, status=READ, reading="detectors", n_sequences=1, channels=old[0])
    sequences = settings[0]
    out["n_sequences"] = len(sequences)
    if props and all(p.get("DetectorName") and (len(sequences) == 1 or p.get("SequentialSettingIndex")) for p in props):
        found = []
        for k, p in enumerate(props):
            s = _number(p.get("SequentialSettingIndex") or 0)
            if s is None or not 0 <= s < len(sequences):
                return no(f"channel {k} names sequence {p.get('SequentialSettingIndex')} of {len(sequences)}")
            found.append(dict(sequence=int(s), detector=p["DetectorName"], dye=_dye(p.get("DyeName")),
                              lines=laser_lines(sequences[int(s)])))
        return dict(out, status=READ, reading="property", channels=found)
    active = [dict(d, sequence=s, lines=laser_lines(q)) for s, q in enumerate(sequences) for d in _detectors(q)]
    if len(active) != n:
        return no(f"{len(active)} active detectors for {n} channels")
    for k, (d, p) in enumerate(zip(active, props)):
        if len(sequences) > 1 and d["lut"] and d["lut"] != p.get("LUTName"):
            return no(f"channel {k} has the colour table {p.get('LUTName')!r}, its detector {d['lut']!r}")
    return dict(out, status=READ, reading="detectors", channels=active)


def corrected(setting: dict, names: list, excitation: list) -> tuple:
    """(names, excitation) as the file says them, for the values that Bio-Formats gives one image; None for a channel
    without one. setting: channel_settings. A list in which Bio-Formats gives nothing at all stays so (ImProc then writes its
    own names), and the values of an image without a confocal setting are returned as they are. When the setting is not
    confirmed, no name and no wavelength is given."""
    names = [n if n is not None and str(n).strip() not in ("", "None") else None for n in names]
    if setting["status"] == NONE:
        return names, list(excitation)
    channels = setting["channels"]
    known = setting["status"] == READ and len(channels) == len(names)
    dyes = [c["dye"] or None for c in channels] if known else [None] * len(names)
    single = [c["lines"][0][0] if len(c["lines"]) == 1 else None for c in channels] if known else [None] * len(names)
    return (dyes if any(names) else names), (single if any(excitation) else list(excitation))


def stated_bits(metadata: dict, n_channels: int) -> list:
    """The bits per value that a .lif states for its channels ("Resolution" of ChannelDescription), from the original
    metadata that `convert` saves (<base>.original_metadata.json): the different numbers, [] when it is not stated for each
    of the n_channels. Bio-Formats does not read it: it gives 12-bit values as 16 bits (KNOWN_ISSUES
    100). When <Image> has no attribute, Bio-Formats gives every channel the number 0 and keeps the last one only
    (KNOWN_ISSUES 103): one value with that number then stands for all channels. In 95 public files the channels of
    an image never differed."""
    found = {}
    for where in ("global", "series"):
        for key, value in (metadata.get(where) or {}).items():
            m = re.fullmatch(r"(?:Image #(\d+)\|)?ChannelDescription(?: #(\d+))?\|Resolution", key)
            if m and _number(value):
                found.setdefault(int(m.group(1) or 0), {})[int(m.group(2) or 0)] = int(_number(value))
    bits = found[min(found)] if found else {}         # the image itself; a higher number is an image inside it
    if list(bits) == [0]:
        bits = dict.fromkeys(range(n_channels), bits[0])
    return sorted(set(bits.values())) if sorted(bits) == list(range(n_channels)) else []
