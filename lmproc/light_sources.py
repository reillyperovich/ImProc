"""
The light in the OME metadata of an .oir, .lsm, .oib or .oif, and the objective of a .vsi, put right where Bio-Formats (8.0.0 and 9.0.0) gives another one than the file states.

.oir  Bio-Formats writes the two edges of the detection band of a channel as its excitation and its emission wavelength: 430 and 470 nm for a
      channel that was excited at 405 nm and detected from 430 to 470 nm (known issue 560). The file names the laser of each channel
      (imageInfo/phase/channel/laserDataId, "LD405_..."; its wavelength is in the list of lasers) and how much of each one passed
      (mainLaser/transmissivity), and which ones were switched off (imagingMainLaser enable="false"): one that was off is not taken. The laser is taken as ExcitationWavelength, and the
      EmissionWavelength is taken out: a band is no single wavelength. The settings list the channels in the order in which they were recorded (CH4, CH2, CH3
      in a file with two phases), and Bio-Formats sorts them, so they are matched by their names (known issue 702). When the channels of the file cannot be
      matched with those of the image, both are taken out.
.lsm  Bio-Formats gives the wavelengths of the light that was used to the lasers of the microscope in turn, so that a laser named "Diode 405-30"
      has 633 nm (known issue 561). A name with one wavelength in it states the right one, and that is taken; a laser with another name, such as
      "Argon/2", which has several lines, gets none, because its wavelength can be that of another laser. The wavelength stays when there is no other:
      one laser only, or lasers without any name (known issue 561). A laser for which Bio-Formats gives no wavelength stays without.
.oib, .oif  The file lists the lasers of the microscope and which of them were on ([Laser 0 Parameters] Laser Enable). The wavelength that it states with a
      channel can be a laser that was off (known issue 593): it is taken out, and the channel keeps its reference to a laser. For any other channel that
      refers to a laser of another wavelength than its own light, the reference is taken out (known issue 561).
.vsi  cellSens writes the objective and, behind it, the filters and mirrors of the light path under one name ("Microscope Objective Name #1", "#2" ...), and
      Bio-Formats can take the last one as the model of the objective: "D405/488/561/640" for "UPLSAPO S" (known issue 571). The first one is taken,
      as lmproc.spectral does.

Usage:   changes = correct_light(src)             src: lmproc.bf.Source; corrects src.meta. {series: {OME field: what was changed}}
         rows = oir_channels(path)                [{"name", "begin_nm", "end_nm", "lasers_nm": [...], "wavelength_scan"}] of the channels of an .oir. ValueError
                                                  or OSError: they cannot be read
         light, why = oir_light(path, names)      names: those of the channels of the image, in its order, None for one without a name. For lmproc.spectral:
                                                  ([([nm], source of the value)] for each channel, "") or ([], why there is none)
Credit:  Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import re
import struct
import xml.etree.ElementTree as ET

from .oir_pixel_size import every, first, number, settings, values

FROM = "laser of the channel in the .oir"
NO_MATCH = "the channels of the file could not be matched with those of the image"


def oir_channels(path: str) -> list:
    """See the head of this module."""
    try:
        root = ET.fromstring(settings(str(path)))
        lines = {int(v) for e in every(root, "wavelength") if (v := number(e.text)) and v == int(v)}
        on = {e.get("laserDataId") for e in every(root, "mainLaser") if (number(values(e).get("transmissivity")) or 0) > 0}
        # a laser that is switched off keeps its percentage (known issue 615)
        on -= {e.get("id") for e in every(root, "imagingMainLaser") if e.get("enable") == "false" or values(e).get("forcedOff") == "true"}
        # the axes that were recorded are in imageInfo; those of the settings have a switch (enable)
        scan = any(values(e).get("axis") == "LAMBDA" and e.get("enable") is None for e in every(first(root, "imageInfo"), "axis"))
        out = []
        for phase in every(first(root, "imageInfo"), "phase"):
            for c in every(phase, "channel"):
                stated = {k: v for e in c.iter() for k, v in values(e).items() if v}
                named = {(e.text or "").strip() for e in every(c, "laserDataId")} & on          # a channel can name several, side by side
                numbers = {int(m[1]) for v in named if (m := re.match(r"LD(\d{3,4})_", v))}
                out.append(dict(name=stated.get("name", ""), begin_nm=number(stated.get("startWavelength")), end_nm=number(stated.get("endWavelength")),
                                lasers_nm=[float(x) for x in sorted(numbers & lines)], wavelength_scan=scan))
        return out
    except (ET.ParseError, TypeError, struct.error) as e:
        raise ValueError(f"the settings in the file cannot be read ({type(e).__name__})") from e


def in_order_of(names: list, rows: list) -> list:
    """The rows of oir_channels in the order of the channels of the image, by name; [] when the names do not decide it and it matters (known issue 702)."""
    by_name = {r["name"]: r for r in rows}
    if len(rows) != len(names):
        return []
    if len(by_name) == len(rows) and "" not in by_name and set(by_name) == set(names):
        return [by_name[x] for x in names]
    same = ("begin_nm", "end_nm", "lasers_nm")                                  # one channel, or channels that are alike: any order is right
    return list(rows) if all(r[k] == rows[0][k] for r in rows for k in same) else []


def oir_light(path: str, names: list) -> tuple:
    """See the head of this module."""
    n = len(names)
    try:
        rows = oir_channels(path)
    except (OSError, ValueError) as e:
        return [], f"the source file cannot be read ({e})"
    if len(rows) == 1 and rows[0]["wavelength_scan"]:           # every channel of the image is a band of the one channel of the file
        rows = rows * n
    if len(rows) != n:
        return [], f"the source file names {len(rows)} channel(s) and the image has {n}"
    rows = in_order_of(names, rows)
    return ([(r["lasers_nm"], FROM) for r in rows], "") if rows else ([], NO_MATCH)


def line_in_the_name(model: str):
    """The wavelength in the name of a laser ("HeNe633", "Diode 405-30", "DPSS 561-10"), or None when it states none, or more than one."""
    found = {int(x) for x in re.findall(r"(?<!\d)\d{3,4}(?!\d)", model or "") if 300 <= int(x) <= 1400}
    return float(found.pop()) if len(found) == 1 else None


def nm(length):
    """A length of the OME metadata in nanometres, or None."""
    from ome.units import UNITS
    v = None if length is None else length.value(UNITS.NANOMETER)
    return None if v is None else float(v.doubleValue())


def correct_light(src) -> dict:
    """See the head of this module."""
    path = str(src.path).lower()
    if path.endswith(".vsi"):
        return _vsi(src)
    out = {}
    for s in range(src.series_count):
        changes = (_oir if path.endswith(".oir") else _lsm if path.endswith(".lsm") else _olympus)(src, s)
        if changes:
            out[s] = changes
    return out


def light_path(metadata: dict) -> list:
    """The names that cellSens gives the parts of the light path, the objective first."""
    found = [(int(k[1]), v) for k, v in ((re.fullmatch(r"Microscope Objective Name\s*#(\d+)", k), v) for k, v in metadata.items()) if k]
    return [v for _, v in sorted(found)]


def _vsi(src) -> dict:
    """The model of an objective that is another part of the light path. An objective to which images with different first names refer stays."""
    m, first, out = src.meta, {}, {}
    ids = {str(m.getObjectiveID(i, o)): (i, o) for i in range(int(m.getInstrumentCount())) for o in range(int(m.getObjectiveCount(i)))}
    for s in range(src.series_count):
        refers = m.getRoot().getImage(s).getObjectiveSettings()
        at = ids.get(str(refers.getID())) if refers is not None else None
        names = light_path(src.series_metadata(s)) or light_path(src.global_metadata())
        if at and names:
            first.setdefault(at, {})[s] = names
    for (i, o), images in first.items():
        given = m.getObjectiveModel(i, o)
        if given is None or len({names[0] for names in images.values()}) != 1:
            continue
        name = next(iter(images.values()))[0]
        if str(given) != name and all(str(given) in names[1:] for names in images.values()):
            m.setObjectiveModel(name, i, o)
            out.update({s: {"Objective.Model(corrected)": f"{given} -> {name}: the file names the objective first, then the filters and mirrors of the light path"} for s in images})
    src.reader.setSeries(0)
    return out


def _oir(src, s: int) -> dict:
    from java.lang import Double
    from ome.units import UNITS
    from ome.units.quantity import Length
    m, changes = src.meta, {}
    n = int(m.getChannelCount(s))
    given = [(nm(m.getChannelExcitationWavelength(s, c)), nm(m.getChannelEmissionWavelength(s, c))) for c in range(n)]
    if not any(v is not None for pair in given for v in pair):
        return {}
    try:
        rows, why = oir_channels(src.path), ""
        rows = in_order_of([None if (x := m.getChannelName(s, c)) is None else str(x) for c in range(n)], rows)
    except (OSError, ValueError) as e:
        rows, why = [], str(e)
    if not why and (len(rows) != n or any(pair != (None, None) and pair != (r["begin_nm"], r["end_nm"]) for pair, r in zip(given, rows))):
        rows, why = [], NO_MATCH
    for c, (light, end) in enumerate(given):
        if light is None and end is None:
            continue
        lasers = rows[c]["lasers_nm"] if rows else []
        laser = lasers[0] if len(lasers) == 1 else None                         # the field holds one
        if laser != light:
            m.setChannelExcitationWavelength(None if laser is None else Length(Double(laser), UNITS.NANOMETER), s, c)
            changes[f"Channel[{c}].ExcitationWavelength({'removed' if laser is None else 'corrected'})"] = (
                (f"{light:g} nm" if light else "none") + (f" -> {laser:g} nm: the laser of the channel" if laser else f": {why or ('the channel had several lasers, ' + ', '.join(f'{x:g}' for x in lasers) + ' nm' if lasers else 'the file names no laser of the channel that was on')}")
                + "; Bio-Formats gives the first edge of the detection band")
        if end is not None:
            m.setChannelEmissionWavelength(None, s, c)
            changes[f"Channel[{c}].EmissionWavelength(removed)"] = f"{end:g} nm: the last edge of the detection band, no wavelength of an emission"
    return changes


def _lsm(src, s: int) -> dict:
    from java.lang import Double
    from ome.units import UNITS
    from ome.units.quantity import Length
    root, changes = src.meta.getRoot(), {}
    lasers = [x for i in range(int(root.sizeOfInstrumentList())) for k in range(int(root.getInstrument(i).sizeOfLightSourceList()))
              for x in [root.getInstrument(i).getLightSource(k)] if x.getClass().getSimpleName() == "Laser"]
    no_other = len(lasers) == 1 or not any(str(x.getModel() or "").strip() for x in lasers)      # whose wavelength it could be (known issue 561)
    done = src.__dict__.setdefault("_lasers_put_right", {})                    # the lasers belong to the file; every series names what was changed
    for i in range(int(root.sizeOfInstrumentList())):
        instrument = root.getInstrument(i)
        for k in range(int(instrument.sizeOfLightSourceList())):
            laser = instrument.getLightSource(k)
            if (i, k) not in done and laser.getClass().getSimpleName() == "Laser":
                was, model = nm(laser.getWavelength()), str(laser.getModel() or "")
                now = line_in_the_name(model)
                done[i, k] = ""
                if was is not None and was != now and not (now is None and no_other):
                    laser.setWavelength(None if now is None else Length(Double(now), UNITS.NANOMETER))
                    done[i, k] = f"{was:g} nm -> {f'{now:g} nm' if now else 'none'}: " + ("the name of the laser states it" if now else "the name of the laser states no single line") + f" ({model})"
            if done.get((i, k)):
                changes[f"Instrument[{i}].Laser[{k}].Wavelength(corrected)"] = done[i, k]
    return changes


def lasers_that_were_on(gmd: dict):
    """The wavelengths of the lasers that were on in an .oif or .oib, by its metadata from Bio-Formats; None when it does not say so of every laser that it lists."""
    on = set()
    listed = sorted({m[0] for k in gmd if (m := re.match(r"\[Laser \d+ Parameters\] ", str(k)))})
    for head in listed:
        enabled, wave = str(gmd.get(head + "Laser Enable", "")).strip(), number(str(gmd.get(head + "LaserWavelength", "")).strip())
        if enabled not in ("0", "1") or (enabled == "1" and not wave):
            return None
        if enabled == "1":
            on.add(wave)
    return on or None


def _olympus(src, s: int) -> dict:
    m, changes, on = src.meta, {}, lasers_that_were_on(src.global_metadata())
    root = m.getRoot()
    lasers = {str(x.getID()): nm(x.getWavelength()) for i in range(int(root.sizeOfInstrumentList()))
              for k in range(int(root.getInstrument(i).sizeOfLightSourceList()))
              for x in [root.getInstrument(i).getLightSource(k)] if x.getClass().getSimpleName() == "Laser"}
    for c in range(int(m.getChannelCount(s))):
        channel = root.getImage(s).getPixels().getChannel(c)
        used, light = channel.getLightSourceSettings(), nm(channel.getExcitationWavelength())
        laser = lasers.get(str(used.getID())) if used is not None else None
        if on and light and all(abs(x - light) >= 1 for x in on):
            channel.setExcitationWavelength(None)
            changes[f"Channel[{c}].ExcitationWavelength(removed)"] = f"{light:g} nm: by the file no laser of this wavelength was on, but {', '.join(f'{x:g}' for x in sorted(on))} nm"
            continue
        if laser and light and abs(laser - light) >= 1:
            channel.setLightSourceSettings(None)
            changes[f"Channel[{c}].LightSourceSettings(removed)"] = f"{used.getID()} is a laser of {laser:g} nm, and the channel was excited at {light:g} nm"
    return changes
