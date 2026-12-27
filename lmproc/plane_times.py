# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""The time between two time points (OME: Pixels.TimeIncrement) of Olympus .oif and .oib and of Zeiss .lsm images, put right with the times of
the planes (OME: Plane.DeltaT), which the microscope wrote for each plane.

Bio-Formats (8.0.0) gives another number than the time that passed:
  - an image with one time point gets 1 s: in an .oif or .oib as a placeholder (also a line scan, whose times are its rows), in an .lsm because the
    settings hold a time also when no time series was made;
  - a time series of an .oif or .oib gets the duration / (n - 1), but the duration that the file states is n times the time between two time points
    (1 % too long for 100 time points, a factor of 2 for two);
  - a time series of an .lsm gets the time that was set, not the time that it took (20 s for 20.8 s, 0 s for "as fast as possible").
Here an image with one time point gets none. A time series gets the mean time between its time points, or none when they are not at equal
intervals. A plane of an .oif or .oib without a time of its own gets the number of the plane in seconds from Bio-Formats: that is left out, too.

The day and the time of an .lsm (OME: Image.AcquisitionDate) are 5 hours later in Bio-Formats (8.0.0) than in the file, which counts the days from
1899-12-30 (lmproc.lsm_pixel_size, START): the zero of its conversion (loci.common.DateTools.MICROSOFT_EPOCH) is 5 hours off. They are put right when
they differ by exactly that, so that a version of Bio-Formats without the fault stays as it is. The file does not say which clock it means; like the
times of the other formats, it is taken as UTC.

Usage:   changes = correct_times(src)        src: lmproc.bf.Source; corrects src.meta. {series: {OME field: what was changed}}
Credit:  Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import datetime as dt

UNEQUAL = 0.1                               # two time points further from the mean interval than this share of it: no equal intervals
LSM_LATE = dt.timedelta(hours=5)            # by this much the date that Bio-Formats gives for an .lsm is too late
SAME = 1e-6                                 # relative: the two numbers are the same


def correct_times(src) -> dict:
    """Corrects the metadata of every series, and says what was changed: {series: {OME field: text}}."""
    from java.lang import Double
    from ome.units import UNITS
    from ome.units.quantity import Time
    olympus, out = not str(src.path).lower().endswith(".lsm"), {}
    dates = {} if olympus else correct_lsm_dates(src)
    for s in range(src.series_count):
        src.reader.setSeries(s)
        n, m, changes = int(src.reader.getSizeT()), src.meta, dates.get(s, {})
        planes = int(m.getPlaneCount(s))
        if olympus and n == 1 and planes > 1:
            times = [seconds(m.getPlaneDeltaT(s, p)) for p in range(planes)]
            if times == list(range(len(times))):
                for p in range(len(times)):
                    m.setPlaneDeltaT(None, s, p)
                changes["Plane.DeltaT(removed)"] = "0 s, 1 s ...: the file states no times of these planes, and Bio-Formats numbers them"
        was = seconds(m.getPixelsTimeIncrement(s))
        if was is not None:
            first = [int(src.reader.getIndex(0, 0, t)) for t in range(n)] if n > 1 else []
            times = [seconds(m.getPlaneDeltaT(s, p)) if p < planes else None for p in first]
            step, why = interval(times)
            if step is None:
                m.setPixelsTimeIncrement(None, s)
                changes["Pixels.TimeIncrement(removed)"] = f"{was:g} s: {why}"
            elif abs(step - was) > SAME * step:
                m.setPixelsTimeIncrement(Time(Double(step), UNITS.SECOND), s)
                changes["Pixels.TimeIncrement(corrected)"] = f"{was:g} s -> {step:g} s: {why}"
        if changes:
            out[s] = changes
    src.reader.setSeries(0)
    return out


def correct_lsm_dates(src) -> dict:
    """Corrects the date of every series of an .lsm when Bio-Formats gives one that is LSM_LATE after the time in the file."""
    from ome.xml.model.primitives import Timestamp

    from .lsm_pixel_size import read_head
    try:
        days = read_head(str(src.path))["start"]
        start = dt.datetime(1899, 12, 30) + dt.timedelta(days=days)
    except Exception:                       # no such entry, or none that can be read: there is nothing to compare with
        return {}
    given = {}
    for s in range(src.series_count):
        date = src.meta.getImageAcquisitionDate(s)
        try:
            given[s] = dt.datetime.fromisoformat(str(date.getValue()).rstrip("Z"))
        except (AttributeError, ValueError):                                        # no date
            continue
    if not any(abs(g - LSM_LATE - start) <= dt.timedelta(seconds=2) for g in given.values()):
        return {}
    out = {}
    for s, was in given.items():
        date = (was - LSM_LATE).isoformat(timespec="milliseconds" if was.microsecond else "seconds")
        src.meta.setImageAcquisitionDate(Timestamp(date), s)
        out[s] = {"Image.AcquisitionDate(corrected)": f"{was.isoformat()} -> {date}: Sample0Time of the file; Bio-Formats is 5 hours late"}
    return out


def interval(times: list) -> tuple:
    """(the mean time between the time points in seconds or None, the reason). times: that of the first plane of each time point, None if the
    file has none."""
    if len(times) < 2:
        return None, "the image has one time point, so there is no time between time points"
    if None in times:
        return None, "the planes have no times, and the number is a setting or a placeholder"
    step = round((times[-1] - times[0]) / (len(times) - 1), 9)
    if step <= 0 or any(abs(b - a - step) > UNEQUAL * step for a, b in zip(times, times[1:])):
        return None, "by the times of the planes, the time points are not at equal intervals"
    return step, "the mean time between the time points, from the times of the planes"


def seconds(t):
    """A time of the OME metadata in seconds, or None."""
    from ome.units import UNITS
    v = None if t is None else t.value(UNITS.SECOND)
    return None if v is None else float(v.doubleValue())
