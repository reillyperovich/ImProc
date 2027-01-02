# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""The name, the emission wavelength and the exposure time of each channel of a cellSens .vsi, read from the file by the number of the channel (since 1.5.0).

Purpose
    Bio-Formats (8.0.0 and 9.0.0) collects the names of the channels of an image in one list, the wavelengths in a second and the exposure times in a third, in the
    order in which the file lists them, and gives the first of a list to channel 0, the next to channel 1, and so on. It leaves out an empty name. So
    one channel without a name moves all names behind it to other channels, and with them their roles and colours in the pictures, and channels that the file lists in
    another order than their numbers get the values of each other (KNOWN_ISSUES 707). Nothing said so. The file itself holds the number of the channel with each value.

What it does
    channels_of(path)       {stack: {number of the channel: {"name", "emission_nm", "exposure_s"}}}, for the images with an axis of channels; a value
                            that the file does not state is None. {} when the list of images cannot be read or does not show which channel is which
    correct_channels(src)   puts the names, wavelengths and times of an open lmproc.bf.Source right. {series: {"changes": {OME field: "before -> after"}, "undecided": text,
                            "emission": whether the file states a wavelength with the number of a channel}} for the series whose names can be relied on afterwards.
                            The values of Bio-Formats stay where they are those of the file, which was so in every public file that was tried.
                            "undecided": the list of the file cannot be read, and Bio-Formats gives fewer names than channels. They are then taken out: no name is
                            better than that of another channel

Layout (see lmproc/vsi_pixel_size.py for the tree)
    2000 / 2001 (stack)                  one image
      2007 (axis) / 2008 (c)             entry c of an axis beside X and Y; 2023 in entry 0 says what the axis is: 4 for the channels
        2419                             the name of channel c
        2417 / 268435456, 268435458      its emission wavelength: the unit as text ("10^-9m^1"), the number (double)
        2043 / (n) / 120114 / 100002     its exposure time in microseconds
    Seen in one public file with five images of three channels (Zenodo 14850164). No public file with a channel that has no name, or with another order, was found: these
    two were tried on files that were made for the test.

Limits
    An image is found by the number of its stack folder, as in lmproc/vsi_pixel_size.py. Pictures inside the .vsi have one channel, or are refused.

Inputs, outputs, dependencies
    Reads some hundred bytes at each step and writes nothing. Python standard library only, apart from the metadata object of Bio-Formats that correct_channels changes.
    Tests: tests/lmproc/test_vsi_channels.py
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import mmap
import struct

from .vsi_pixel_size import _VOLUME, _Tree, _Unknown, pixel_files_of_series, stack_number, unit_um

AXIS, ENTRY, KIND, CHANNELS = 2007, 2008, 2023, 4
NAME, WAVELENGTH, UNIT, NUMBER, CAMERA, EXPOSURE = 2419, 2417, 268435456, 268435458, (2043, None, 120114), 100002
NO_LIST = ("the list of channels in the .vsi could not be read, and Bio-Formats gives {given} name(s) for {n} channels without saying for which: no channel gets a name. "
           "Look in cellSens which channel is which")


def _entry(tree: _Tree, volume: int) -> tuple:
    """(what the axis is or None, the values of the channel) of one entry of an axis."""
    kind, found = None, dict(name=None, emission_nm=None, exposure_s=None)
    for tag, _, form, at, length in tree.fields(volume):
        if tag == KIND:
            kind = (tree.value(at, length, "i") or (None,))[0]
        elif tag == NAME:
            found["name"] = tree.text(at, length).strip() or None
        elif tag == WAVELENGTH and form & _VOLUME:
            unit = number = None
            for t, _, _, d, n in tree.fields(at):
                if t == UNIT:
                    unit = unit_um(tree.text(d, n))
                elif t == NUMBER:
                    number = tree.value(d, n, "d")
            if unit and number and 0 < number[0] < float("inf"):
                found["emission_nm"] = round(number[0] * unit * 1e3, 6)
    for _, camera in tree.below(volume, CAMERA[0]):
        for _, _, form, device, _ in tree.fields(camera):
            for _, settings in tree.below(device, CAMERA[2]) if form & _VOLUME else ():
                for tag, _, _, at, length in tree.fields(settings):
                    if tag == EXPOSURE:
                        time = tree.value(at, length, "i")
                        found["exposure_s"] = time[0] / 1e6 if time and time[0] > 0 else None
    return kind, found


def channels_of(path: str) -> dict:
    """See the text of the module."""
    out = {}
    try:
        with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
            if data[:4] != b"II*\0":
                return {}
            tree = _Tree(data)
            for stack, image in tree.below(8, 2000, 2001):
                axes = []
                for _, axis in tree.below(image, AXIS):
                    entries = [(c, *_entry(tree, volume)) for c, volume in tree.below(axis, ENTRY)]
                    if any(kind == CHANNELS for _, kind, _ in entries):
                        axes.append([(c, values) for c, _, values in entries])
                # two axes of channels, or two entries with one number: the file does not say which channel is which
                if len(axes) == 1 and len({c for c, _ in axes[0]}) == len(axes[0]):
                    out[stack] = dict(axes[0])
    except (OSError, _Unknown, struct.error, IndexError, ValueError, OverflowError):
        return {}
    return out


def _rows(src) -> dict:
    """{series: the values of its channels 0, 1, ..., or None when the file does not show them} for the series with pixels in an .ets file and more than one channel."""
    found, ets, out = channels_of(str(src.path)), pixel_files_of_series(src), {}
    for s in range(min(len(ets), src.series_count)):
        n = int(src.meta.getChannelCount(s))
        if n < 2:                                                # one channel, or a colour image
            continue
        listed = found.get(stack_number(ets[s]))
        nothing = dict(name=None, emission_nm=None, exposure_s=None)
        out[s] = [listed.get(c, nothing) for c in range(n)] if listed and set(listed) <= set(range(n)) else None
    return out


def _names(src, s: int) -> list:
    given = [src.meta.getChannelName(s, c) for c in range(int(src.meta.getChannelCount(s)))]
    return [(str(x).strip() or None) if x is not None else None for x in given]


def correct_channels(src) -> dict:
    """See the text of the module. A value of Bio-Formats for a channel of which the file states none is taken out only when it is the value of another channel:
    it can come from a place that this module does not read."""
    from java.lang import Double
    from ome.units import UNITS
    from ome.units.quantity import Length, Time
    m, out = src.meta, {}

    def number(value, unit):
        return None if value is None else float(value.value(unit).doubleValue())

    def same(a, b):
        return a == b or None not in (a, b) and not isinstance(a, str) and abs(a - b) <= 1e-6 * abs(b)

    def wrong(before, c, key):
        now = rows[c][key]
        return not same(before, now) and (now is not None or any(same(before, r[key]) for r in rows))
    for s, rows in _rows(src).items():
        changes, names = {}, _names(src, s)
        given = sum(map(bool, names))
        no_names = rows is None and 0 < given < len(names)
        for c, before in enumerate(names):
            if before and no_names or rows and wrong(before, c, "name"):
                now = rows[c]["name"] if rows else None
                m.setChannelName(now, s, c)
                changes[f"Channel[{c}].Name(corrected)"] = f"{before or 'none'} -> {now or 'none'}"
        if not rows:
            if no_names:
                out[s] = dict(changes=changes, undecided=NO_LIST.format(given=given, n=len(names)), emission=False)
            continue
        for c, row in enumerate(rows):
            before, now = number(m.getChannelEmissionWavelength(s, c), UNITS.NANOMETER), row["emission_nm"]
            if wrong(before, c, "emission_nm"):
                m.setChannelEmissionWavelength(None if now is None else Length(Double(now), UNITS.NANOMETER), s, c)
                changes[f"Channel[{c}].EmissionWavelength(corrected)"] = f"{before} -> {now} nm"
        channel_of = {p: m.getPlaneTheC(s, p) for p in range(int(m.getPlaneCount(s)))}
        for c in range(len(rows)):
            mine = [p for p, k in channel_of.items() if k is not None and int(k.getValue().intValue()) == c]
            was, now = {number(m.getPlaneExposureTime(s, p), UNITS.SECOND) for p in mine}, rows[c]["exposure_s"]
            if any(wrong(before, c, "exposure_s") for before in was):
                for p in mine:
                    m.setPlaneExposureTime(None if now is None else Time(Double(now), UNITS.SECOND), s, p)
                changes[f"Plane.ExposureTime[C{c}](corrected)"] = f"{', '.join(map(str, sorted(was, key=str)))} -> {now} s"
        out[s] = dict(changes=changes, undecided="", emission=any(r["emission_nm"] for r in rows))
    return out
