# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""The times of the planes (OME: Plane.DeltaT) of Olympus .oir images, and the time between two time points (OME: Pixels.TimeIncrement) of Olympus
.oif and .oib, of Zeiss .lsm and of Leica .lif images, put right with the times that the microscope wrote. And the exposure times (OME: Plane.ExposureTime) of
Zeiss .czi and Nikon .nd2 images, and times of the planes of a .czi that are no times.

Bio-Formats (8.0.0) gives another number than the time that passed:
  - a time series of an .oir gets the time that one scan needs as the time between two time points, also when the microscope waited in between
    (2.2 s for 10 s; right only when no interval was set). The file holds the time of each frame: that is taken here, for all planes of the time
    point the time of its first frame, counted from the first time point, also when it is a stack. A time point after the last one of the image
    is one in which the recording was stopped. When a frame has no time, or when it does not fit the date and time of the same frame, the
    planes get no time;
  - an image with one time point gets 1 s: in an .oif or .oib as a placeholder (also a line scan, whose times are its rows), in an .lsm because the
    settings hold a time also when no time series was made;
  - a time series of an .oif or .oib gets the duration / (n - 1), but the duration that the file states is n times the time between two time points
    (1 % too long for 100 time points, a factor of 2 for two);
  - a time series of an .lsm gets the time that was set, not the time that it took (20 s for 20.8 s, 0 s for "as fast as possible").
Here an image with one time point gets no time between time points. A time series gets the mean one, or none when the time points are not at equal
intervals. A plane of an .oif or .oib without a time of its own gets the number of the plane in seconds from Bio-Formats: that is left out, too.
An .oir has no time between time points in Bio-Formats, and gets none here.
Bio-Formats 9.0.0 takes for an .oir the time between two time points that was set, when one was set: right as long as the microscope kept it. The time of
each frame in the file is taken here all the same, so the results do not depend on the release.

A time series of a .lif can have the time that was set, too (5 s for 5.19 s): it gets the mean one of its planes.
The tiles of a tile scan in a .lif are images of their own, and Bio-Formats (8.0.0 and 9.0.0) gives each one the date and the times of the first tile. Each tile
gets its own here, from the time stamps that LAS X wrote for the frames (read with liffile), if those of the first tile are the ones that Bio-Formats
gives. If they are not, or the frames of the scan have no time stamps, the values stay, and it is said that they are those of the first tile.

The day and the time of an .lsm (OME: Image.AcquisitionDate) are 5 hours later in Bio-Formats (8.0.0) than in the file, which counts the days from
1899-12-30 (lmproc.lsm_pixel_size, START): the zero of its conversion (loci.common.DateTools.MICROSOFT_EPOCH) is 5 hours off. They are replaced by the
time in the file when they differ by exactly that, so that a version of Bio-Formats without the fault stays as it is. Bio-Formats also cuts off the
fraction of a second, which makes 14.99999 of 15; here the time is rounded. Of a number that is no date, Bio-Formats makes one: that is left out. The file
does not say which clock it means; lmproc.catalog takes it as the clock of the microscope's computer.

An exposure time of a .czi is 1000 times too long in Bio-Formats 8.0.0, which gives a number in milliseconds as seconds (9.0.0 has the right unit
for a time from the settings of the experiment, and not for one from the metadata of a tile). It is also taken from the
settings of the experiment, which list the tracks that were switched off too, so that a channel can get the time of another one. The file records a time
for each channel of the image (Information/Image/Dimensions/Channels/Channel/ExposureTime, in nanoseconds): that is taken here in place of the
one that Bio-Formats gives. A channel for which the file records none, or whose planes have different times in Bio-Formats, gets none, and one
for which Bio-Formats gives none stays without.

The time of a plane of a .czi is the time in its block (AcquisitionTime) minus the time at which the recording began, or, when the block has none, the
one in the list TimeStamps of the file. Blocks can hold a placeholder (the year 1, so that every plane of a public file has -63,891,976,353.559 s), and
the list can hold NaN: so in the public file Zenodo 22090339, whose blocks state the times of the planes that were projected (AcquisitionTimes), which
Bio-Formats and ImProc do not read. The planes get no time when one of them is more than two days before the start (BEFORE), more than ten years after it (LONGEST: then the start is the placeholder)
or not a finite number, or when no plane of a time series has another time at another time point (no_czi_times). A smaller negative time stays as Bio-Formats gives it: the two
times can come from two clocks or two time zones, and those between the planes are right all the same. The second rule is not for a file with several
phases (axis H): Bio-Formats gives them as time points, and they can have one time.
The time between two time points (TimeIncrement) comes from another place in the file and stays.

Exposure times of an .nd2: Bio-Formats (8.0.0 and 9.0.0) collects the numbers that it finds in the settings and gives them to the channels in turn. When a laser
scanner recorded several channels in one scan, the first channel gets the time that was set, the second one the time that the scan took, and the others get
that, too, or none (6 s, 5.8 s, none for three channels of one scan of 5.8 s). The file records the setting of each channel (PicturePlanes, SampleIndex): the exposure in the text of this setting when
a camera wrote one, else its ExposureTime. That is taken here. The text can be rounded (24 ms for 24.3 ms): when ExposureTime rounds to it and is
not nearer to the text of another setting, ExposureTime is taken, and a value of Bio-Formats that is either of the two stays. When the setting states neither, the value of Bio-Formats stays, but not when it differs between channels of
one setting.

Usage:   changes = correct_times(src)        src: lmproc.bf.Source; corrects src.meta. {series: {OME field: what was changed}}
         times = czi_exposures(path)         [the exposure time of each channel in seconds, or None] that a .czi records. ValueError as below
         times = nd2_exposures(path)         [(number of the setting, exposure time in seconds or None, the time in the text of a camera or None)] of each
                                             channel of an .nd2. ValueError as below
         times = oir_times(files, n)         the times of the n time points of an .oir and its further files, in seconds. ValueError: they are not
                                             known; the text says why
         no_czi_times(times, path)           why the times {(z, c, t): seconds} of the planes of this .czi are no times; "" when they can be
         another_interval(xml, n)            whether an OME-XML text gives another time between its time points than its planes
         other_times(ome_tiff, src, s)       [(OME field, plane, time in src, time in the file, outcome)] for DeltaT and ExposureTime: the first
                                             plane in an OME-TIFF of series s that has another time than in src (a FAIL for DeltaT of an .oir and
                                             ExposureTime of a .czi or of a corrected .nd2, whose times are proved, and for DeltaT of a .czi that is no time (no_czi_times)
                                             and that src has not; else "not compared", with both values, also for a time that was taken
                                             out of src), and the
                                             number of planes for which the file, unlike src, states none (OME does not ask for them); [] when
                                             there is neither, or when the OME-XML cannot be read
Credit:  Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import datetime as dt
import io
import itertools
import math
import os
import re
import struct
import xml.etree.ElementTree as ET

UNEQUAL = 0.1                               # two time points further from the mean interval than this share of it: no equal intervals
LSM_LATE = dt.timedelta(hours=5)            # by this much the date that Bio-Formats gives for an .lsm is too late
SAME = 1e-6                                 # relative: the two numbers are the same
CLOCK = 0.1                                 # seconds: the time of a frame and its date, which is written to 0.001 s, agree
BEFORE = 2 * 24 * 3600.0                    # seconds: two time zones, or two clocks that were set, differ by less
LONGEST = 10 * 366 * 24 * 3600.0            # seconds: no recording is longer; the start of the recording is a placeholder
NOT_STATED = "not compared: ImProc has no time of the source for it"      # an outcome of other_times: a time that Bio-Formats gives and correct_times took out
HEAD, FRAME, LAST_KIND = 96, 1, 5           # of an .oir: bytes of the head, the type of a block with the text of a frame, the largest type


def correct_times(src) -> dict:
    """Corrects the metadata of every series, and says what was changed: {series: {OME field: text}}."""
    if str(src.path).lower().endswith(".oir"):
        return correct_oir(src)
    if str(src.path).lower().endswith(".czi"):
        return correct_czi(src)
    if str(src.path).lower().endswith(".nd2"):
        return correct_nd2(src)
    if str(src.path).lower().endswith(".ims"):
        return fill_ims(src)
    from java.lang import Double
    from ome.units import UNITS
    from ome.units.quantity import Time
    olympus, out = not str(src.path).lower().endswith(".lsm"), {}
    leica = str(src.path).lower().endswith(".lif")
    dates = {} if olympus and not leica else correct_lif_tiles(src) if leica else correct_lsm_dates(src)
    for s in range(src.series_count):
        src.reader.setSeries(s)
        n, m, changes = int(src.reader.getSizeT()), src.meta, dates.get(s, {})
        planes = int(m.getPlaneCount(s))
        if olympus and not leica and n == 1 and planes > 1:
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
    """Corrects the date of every series of an .lsm when Bio-Formats gives one that is LSM_LATE after the time in the file, and takes it away when the
    number in the file is no date."""
    from ome.xml.model.primitives import Timestamp

    from .lsm_pixel_size import read_head
    try:
        days = read_head(str(src.path))["start"]
    except Exception:                                                   # none that can be read: there is nothing to compare with
        days = None
    if days is None:
        return {}
    try:
        ms = round(days * 86400e3)
        ms = round(ms, -3) if abs(ms - round(ms, -3)) <= 1 else ms      # the number of days is a little more or less than a whole second
        start = dt.datetime(1899, 12, 30) + dt.timedelta(milliseconds=ms)
    except (OverflowError, ValueError):
        out = {}
        for s in range(src.series_count):
            was = src.meta.getImageAcquisitionDate(s)
            if was is not None:
                src.meta.setImageAcquisitionDate(None, s)
                out[s] = {"Image.AcquisitionDate(left out)": f"{was.getValue()}: Sample0Time of the file is {days:g} days, which is no date"}
        return out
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
    date = start.isoformat(timespec="milliseconds" if start.microsecond else "seconds")
    for s, was in given.items():
        src.meta.setImageAcquisitionDate(Timestamp(date), s)
        out[s] = {"Image.AcquisitionDate(corrected)": f"{was.isoformat()} -> {date}: Sample0Time of the file; Bio-Formats is 5 hours late"}
    return out


def tile_times(stamps, dims: str, shape: tuple) -> list:
    """For each tile of a scan of these axes (liffile) [{(z, c, t): time stamp} of its planes]; [] when the number of time stamps is not that of the frames,
    one is missing, or an axis is none of M, T, Z and C. stamps: datetime64, one for each frame, the last axis fastest."""
    axes = [(d, n) for d, n in zip(dims, shape) if d not in "YXS"]
    if stamps is None or dims[-1:] != "X" and dims[-2:] != "XS" or any(d not in "MTZC" for d, _ in axes) or len(stamps) != math.prod(n for _, n in axes):
        return []
    out = [{} for _ in range(dict(axes).get("M", 1))]
    for at, stamp in zip(itertools.product(*(range(n) for _, n in axes)), stamps):
        if str(stamp) == "NaT":
            return []
        i = dict(zip((d for d, _ in axes), at))
        out[i.get("M", 0)][tuple(i.get(d, 0) for d in "ZCT")] = stamp
    return out


def correct_lif_tiles(src) -> dict:
    """The date and the times of the planes of each tile of the tile scans of a .lif."""
    import liffile
    from java.lang import Double
    from ome.units import UNITS
    from ome.units.quantity import Time
    from ome.xml.model.primitives import Timestamp
    from . import naming as nm
    from .verify import _open_lif, lif_image_for_series, lif_series_occurrence, lif_tiles
    m, out = src.meta, {}
    try:
        with _open_lif(src.path) as lif:
            images, scans = list(lif.images), {}
            if all(lif_tiles(im) == 1 for im in images):
                return {}
            for s in range(src.series_count):
                k, n = lif_series_occurrence(src, s)
                image = lif_image_for_series(images, {"name": str(m.getImageName(s))}, None, k, n)[0]
                if image is not None and lif_tiles(image) > 1:
                    scans.setdefault(id(image), (image, []))[1].append(s)
            for image, tiles in scans.values():
                times = tile_times(image.timestamps, "".join(image.dims), tuple(image.shape))
                first = _own_times(src, tiles[0], times[0]) if len(times) == len(tiles) else None
                given = m.getImageAcquisitionDate(tiles[0])
                right = (first is not None and given is not None and str(min(times[0].values()))[:19] == str(given)[:19]
                         and all(was is None or abs(was - now) < CLOCK for was, now in zip(_plane_times(m, tiles[0]), first)))
                for s, own in zip(tiles[1:], times[1:] if right else [None] * len(tiles)):
                    if own is None:
                        out[s] = {"Image.AcquisitionDate(of the first tile)": "the time stamps of the frames are not there or do not fit those of the first tile: "
                                                                               "the date and the times of this tile are those of the first one"}
                        continue
                    was, now, planes = str(m.getImageAcquisitionDate(s)), str(min(own.values()))[:19], _own_times(src, s, own)
                    m.setImageAcquisitionDate(Timestamp(now), s)
                    given = _plane_times(m, s)
                    for p, t in enumerate(planes):
                        if given[p] is not None:
                            m.setPlaneDeltaT(Time(Double(t), UNITS.SECOND), s, p)
                    out[s] = {"Image.AcquisitionDate(corrected)": f"{was} -> {now}: the time stamps of the tile; Bio-Formats gives those of the first one"}
    except (liffile.LifFileError, OSError, ValueError, KeyError, IndexError):          # what reads this file with liffile says so (lif_channels)
        return {}
    finally:
        src.reader.setSeries(0)
    return out


def _plane_times(m, s: int) -> list:
    return [seconds(m.getPlaneDeltaT(s, p)) for p in range(int(m.getPlaneCount(s)))]


def _own_times(src, s: int, stamps: dict):
    """The times of the planes of series `s` in the order of Bio-Formats, in seconds from the first one; None when they are not the planes of the series."""
    src.reader.setSeries(s)
    at = {int(src.reader.getIndex(*zct)): t for zct, t in stamps.items()}
    if sorted(at) != list(range(int(src.meta.getPlaneCount(s)))):
        return None
    start = min(at.values())
    return [round((at[p] - start).astype("timedelta64[ms]").astype(int) / 1000, 3) for p in range(len(at))]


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


def correct_oir(src) -> dict:
    """correct_times for an .oir."""
    from java.lang import Double
    from ome.units import UNITS
    from ome.units.quantity import Time
    out, m = {}, src.meta
    for s in range(src.series_count):
        src.reader.setSeries(s)
        n = int(src.reader.getSizeT())
        point = [int(src.reader.getZCTCoords(p)[2]) for p in range(int(m.getPlaneCount(s)))] if n > 1 else []      # the time point of each plane
        was = {t: seconds(m.getPlaneDeltaT(s, p)) for p, t in reversed(list(enumerate(point)))}
        if not was:
            continue
        try:
            times, why = oir_times(src.used_files(), n), "the time that the microscope wrote into the first frame of each time point"
        except (OSError, TypeError, ValueError, struct.error) as e:
            times, why = None, f"{e}"[:200]
        if times and not any(was[t] is None or not same(was[t], times[t], times[-1]) for t in was):
            continue
        for p, t in enumerate(point):
            m.setPlaneDeltaT(Time(Double(times[t]), UNITS.SECOND) if times else None, s, p)
        before = shown([was[t] for t in sorted(was)])
        if times:
            out[s] = {"Plane.DeltaT(corrected)": f"{before} -> {shown(times)}: {why}"}
        elif set(was.values()) != {None}:
            out[s] = {"Plane.DeltaT(removed)": f"{before}: {why}"}
    src.reader.setSeries(0)
    return out


def times_in(xml: str, field: str = "DeltaT") -> dict:
    """{(z, c, t): seconds} of the planes of the first image of an OME-XML text; None for a time in a unit that is not known."""
    from .verify import _S_PER_UNIT
    out = {}
    for _, e in ET.iterparse(io.BytesIO(xml.encode("utf-8"))):
        tag = e.tag.rsplit("}", 1)[-1]
        if tag == "Plane" and e.get(field) is not None:
            unit = _S_PER_UNIT.get(e.get(field + "Unit", "s"))
            out[tuple(int(e.get(f"The{ax}")) for ax in "ZCT")] = unit and float(e.get(field)) * unit
        elif tag == "Pixels":
            break
    return out


def another_interval(xml: str, n: int) -> bool:
    """Whether the OME-XML text of an image with n time points gives another time between them (TimeIncrement) than the times of its own planes, or
    one although there is none, as 1.4.0 and earlier wrote it for .oif and .oib (KNOWN_ISSUES 152). No source file is needed for this."""
    from .verify import _S_PER_UNIT
    pixels = next((e for _, e in ET.iterparse(io.BytesIO(xml.encode("utf-8")), events=("start",)) if e.tag.rsplit("}", 1)[-1] == "Pixels"), None)
    unit = None if pixels is None or pixels.get("TimeIncrement") is None else _S_PER_UNIT.get(pixels.get("TimeIncrementUnit", "s"))
    if not unit:
        return False
    planes = times_in(xml) if n > 1 else {}                          # the planes of a stack are not needed
    step = interval([planes.get((0, 0, t)) for t in range(n)])[0]
    return step is None or abs(step - float(pixels.get("TimeIncrement")) * unit) > 1e-5 * step


def other_times(ome_tiff: str, src, s: int) -> list:
    """See the head of this module."""
    import tifffile
    judged = {".oir": "DeltaT", ".czi": "ExposureTime"}.get(os.path.splitext(str(src.path))[1].lower())
    if str(src.path).lower().endswith(".nd2") and s in src.times_corrected:           # the file proves the ones that were corrected
        judged = "ExposureTime"
    try:
        with tifffile.TiffFile(ome_tiff) as tf:
            xml = tf.ome_metadata or "<OME/>"
        found = {field: times_in(xml, field) for field in ("DeltaT", "ExposureTime")}
    except (OSError, SyntaxError, TypeError, ValueError):                            # damaged: other checks of the file say so
        return []
    src.reader.setSeries(s)
    at = [tuple(int(v) for v in src.reader.getZCTCoords(p)) for p in range(int(src.meta.getPlaneCount(s)))]
    out = []
    for field, file_has in found.items():
        get = getattr(src.meta, "getPlane" + field)
        right = {place: seconds(get(s, p)) for p, place in enumerate(at)}
        last = max([v for v in right.values() if v is not None and v < float("inf")], default=0.0) if field == "DeltaT" else 0.0      # NaN is not < inf
        no_times = field == "DeltaT" and str(src.path).lower().endswith(".czi") and no_czi_times(file_has, str(src.path), int(src.reader.getSizeT()))
        removed = f"Plane.{field}(removed)" in src.times_corrected.get(s, {})
        other, left_out = None, 0                                    # the first plane with another time; planes without one in the file
        for place, time in right.items():
            there = file_has.get(place)
            if time is None:
                differs = there is not None and (field == judged and s in src.times_corrected or no_times or removed)
            else:
                left_out += there is None
                differs = there is not None and not same(time, there, last)
            if differs and other is None:
                other = (field, "plane Z {}, C {}, T {}".format(*place), time, there,
                         "FAIL" if field == judged or no_times else NOT_STATED if time is None else
                         "not compared: differs, but another program can count or round these times otherwise")
        out += [other] if other else []
        if left_out:
            out.append((field, f"{left_out} of {len(right)} planes", None, None, "not compared: the file states none"))
    return out


def same(a: float, b: float, last: float = 0.0) -> bool:
    """Whether two times are the same; two that are no number are. last: the last one of a time series, whose settings can hold more decimals than its
    frames."""
    return a != a and b != b or math.isclose(a, b, rel_tol=SAME, abs_tol=SAME * max(last, 0.0))


def shown(times: list) -> str:
    return ", ".join("none" if t is None else f"{t:g}" for t in times[:4]) + (" ..." if len(times) > 4 else "") + " s"


def oir_times(files: list, n: int) -> list:
    """See the head of this module."""
    first = {}                                                       # {number of the time point: (time in s, date) of its first frame}
    for text in (t for path in files for t in oir_frames(str(path))):
        point = re.search(rb'\bid="(?:[a-su-z]\d+)*t(\d+)(?:[a-z]\d+)*_', text)
        if not point:
            continue                                                 # not a frame of a time series, such as a reference image
        at = re.search(rb"axisType>\s*TIMELAPSE\s*<[^<>]*>\s*<[^<>]*position>\s*([^<\s]+)", text)
        date = re.search(rb"creationDateTime>\s*([^<\s]+)", text)
        if not at or not date:
            raise ValueError("a frame in the file has no time")
        now = float(at[1]) / 1000, dt.datetime.fromisoformat(date[1].decode("ascii", "replace"))
        first[int(point[1])] = min(now, first.get(int(point[1]), now), key=lambda v: v[0])
    points = [first[k] for k in sorted(first)]
    if len(points) not in (n, n + 1) or max(first) - min(first) != len(points) - 1:
        raise ValueError(f"the file holds frames of {len(points)} time points, and the image has {n}")
    del points[n:]                                                   # the recording was stopped in this one, which is not in the image
    times = [round(at - points[0][0], 9) for at, _ in points]
    if any(not b > a for a, b in zip(times, times[1:])):
        raise ValueError("the times of the frames do not increase")
    if any(abs((date - points[0][1]).total_seconds() - t) > CLOCK for t, (_, date) in zip(times, points)):
        raise ValueError("the times of the frames do not fit their dates")
    return times


def oir_frames(path: str):
    """The text (XML) of each frame of one file of an .oir. The blocks lie one behind the other: length, type, content."""
    with open(path, "rb", buffering=512) as f:
        head, size = f.read(HEAD), os.path.getsize(path)
        if len(head) < HEAD or not head.startswith(b"OLYMPUSRAWFORMAT"):
            raise ValueError("a file does not begin as an .oir file")
        index, = struct.unpack_from("<Q", head, 40)                  # the place of the list of blocks; not there when the recording broke off
        at, end = HEAD, index if HEAD <= index < size else size
        while at + 8 <= end:
            f.seek(at)
            length, kind = struct.unpack("<II", f.read(8))
            if kind > LAST_KIND or (kind, length) == (0, 0) or at + 8 + length > size:
                raise ValueError("a block of the file is damaged")
            if kind == FRAME:
                yield f.read(length)
            at += 8 + length


def no_czi_times(times: dict, path: str, size_t: int) -> str:
    """See the head of this module."""
    from .czi_names import phases_and_times
    known = {place: v for place, v in times.items() if v is not None}
    if not all(-BEFORE <= v < LONGEST for v in known.values()):
        return "Bio-Formats gives a time more than two days before the start of the recording or more than ten years after it, or no number"
    points = {}                                                      # {(z, c): the times of its time points}
    for (z, c, _), v in known.items():
        points.setdefault((z, c), []).append(v)
    if any(len(v) > 1 for v in points.values()) and all(len(set(v)) == 1 for v in points.values()):
        try:
            return "" if phases_and_times(path, size_t)[0] > 1 else "Bio-Formats gives one time for all time points"
        except (OSError, ValueError, struct.error):                  # it is not known whether these are phases: nothing is taken away
            return ""
    return ""


def correct_czi(src) -> dict:
    """correct_times for a .czi: the exposure times, and times of the planes that are no times."""
    from java.lang import Double
    from ome.units import UNITS
    from ome.units.quantity import Time
    from .czi_tiles import PICTURES
    out, m, recorded, why = {}, src.meta, None, ""
    for s in range(src.series_count):
        src.reader.setSeries(s)
        planes = int(m.getPlaneCount(s))
        passed = {tuple(int(v) for v in src.reader.getZCTCoords(p)): seconds(m.getPlaneDeltaT(s, p)) for p in range(planes)}
        false_times = no_czi_times(passed, str(src.path), int(src.reader.getSizeT()))
        if false_times:
            for p in range(planes):
                m.setPlaneDeltaT(None, s, p)
            out[s] = {"Plane.DeltaT(removed)": f"{shown([v for (z, c, _), v in sorted(passed.items()) if (z, c) == (0, 0)])}: {false_times}"}
        given = [seconds(m.getPlaneExposureTime(s, p)) for p in range(planes)]
        if not any(v is not None for v in given):
            continue
        if recorded is None:
            try:
                recorded = czi_exposures(str(src.path))
            except (OSError, ValueError, struct.error) as e:
                recorded, why = [], f"the exposure times in the file cannot be read ({e})"[:200]
        channel = [int(src.reader.getZCTCoords(p)[1]) for p in range(planes)]
        picture, changes = str(m.getImageName(s)) in PICTURES, {}
        for c in sorted(set(channel)):
            was = {v for v, k in zip(given, channel) if k == c and v is not None}
            now = recorded[c] if c < len(recorded) else None
            if not was:
                continue
            if picture:
                now, no = None, "no exposure time of this picture is known"
            elif len(recorded) != max(channel) + 1:
                now, no = None, why or f"the file records exposure times of {len(recorded)} channels, and the image has {max(channel) + 1}"
            elif len(was) > 1:
                now, no = None, "the planes of the channel have different exposure times"
            else:
                no = "the file records no exposure time for this channel"
            if now is not None and same(now, *was):
                continue
            for p, k in enumerate(channel):
                if k == c and given[p] is not None:
                    m.setPlaneExposureTime(None if now is None else Time(Double(now), UNITS.SECOND), s, p)
            before = shown(sorted(was))
            changes[f"Plane.ExposureTime[C{c}]({'removed' if now is None else 'corrected'})"] = (
                f"{before}: {no}" if now is None else f"{before} -> {shown([now])}: the exposure time that the file records for this channel")
        if changes:
            out.setdefault(s, {}).update(changes)
    src.reader.setSeries(0)
    return out


def rounded(m) -> float:
    """How far a time in seconds can be from the text that shows it rounded: half a step of its last digit. m: the match of a number and its unit."""
    return 0.5 * 10.0 ** -len(m[1].partition(".")[2]) * {"s": 1.0, "ms": 1e-3}.get(m[2], 1e-6) * (1 + 1e-9)


def _time_in_the_text(setting: dict) -> tuple:
    """(whether a camera wrote an exposure into the text of this setting, the time in seconds or None, how far the exact time can be from it)."""
    text = re.findall(r"^\s*Exposure:\s*(.*?)\s*$", str(setting.get("SpecSettings") or ""), re.M)
    m = re.fullmatch(r"([\d.]+)\s*(s|ms|[\u00b5\u03bcu]s)", text[0]) if len(set(text)) == 1 else None
    return (True, round(float(m[1]) * {"s": 1.0, "ms": 1e-3}.get(m[2], 1e-6), 12), rounded(m)) if m else (bool(text), None, 0.0)


def nd2_exposures(path: str) -> list:
    """See the head of this module."""
    import nd2

    def rows(v):
        return list(v.values()) if isinstance(v, dict) else list(v or [])
    try:
        with nd2.ND2File(path) as f:
            facts = f.unstructured_metadata()
        planes = next(facts[k] for k in facts if k.startswith("ImageMetadataSeq"))["SLxPictureMetadata"]["PicturePlanes"]
        settings, out = rows(planes.get("SampleSetting")), []
        shown_times = [_time_in_the_text(v) for v in settings]
        for plane in rows(planes.get("PlaneNew") or planes.get("Plane")):
            k = int(plane.get("SampleIndex") or 0)
            camera, shows, half = shown_times[k]
            time = float(settings[k].get("ExposureTime") or 0) / 1e3
            # a camera: the time that was set. The text shows it rounded, 24 ms for 24.3 ms; ExposureTime is the exact one, or that of another channel
            if camera and (shows is None or abs(time - shows) > half or any(
                    other is not None and abs(time - other) <= abs(time - shows) for i, (_, other, _) in enumerate(shown_times) if i != k and other != shows)):
                time = shows
            out.append((k, time if time and 0 < time < float("inf") else None, shows if time else None))
        return out
    except Exception as e:                                              # an old .nd2, a TIFF file with this name, a damaged one
        raise ValueError(f"the settings of the channels cannot be read ({type(e).__name__})") from e


def nd2_right(given: dict, recorded: list) -> dict:
    """{channel: (exposure time in seconds or None, why)} for the channels whose time has to change. given: {channel: the time of Bio-Formats or None};
    recorded: nd2_exposures(). A time that is the one of the text of a camera stays, too."""
    out = {}
    if len(recorded) != len(given):
        return out
    for c, (setting, now, shows) in enumerate(recorded):
        others = {given[k] for k, (n, *_) in enumerate(recorded) if n == setting}
        if now is not None:
            if given[c] is None and others == {None} or given[c] is not None and any(math.isclose(given[c], v, rel_tol=1e-4) for v in (now, shows or now)):
                continue                                                # none was given to any of them: it stays so
            out[c] = now, "the exposure time in the setting of this channel"
        elif len(others) > 1 and given[c] is not None:
            out[c] = None, "the channel was recorded in one scan with others, which got another time or none"
    return out


def correct_nd2(src) -> dict:
    """correct_times for an .nd2: the exposure times."""
    from java.lang import Double
    from ome.units import UNITS
    from ome.units.quantity import Time
    out, m, recorded = {}, src.meta, None
    for s in range(src.series_count):
        src.reader.setSeries(s)
        given = [seconds(m.getPlaneExposureTime(s, p)) for p in range(int(m.getPlaneCount(s)))]
        if not any(v is not None for v in given):
            continue
        if recorded is None:
            try:
                recorded = nd2_exposures(str(src.path))
            except ValueError:
                recorded = []
        channel = [int(src.reader.getZCTCoords(p)[1]) for p in range(len(given))]
        first = {c: next(v for v, k in zip(given, channel) if k == c) for c in sorted(set(channel))}
        changes = {}
        for c, (now, why) in nd2_right(first, recorded).items():
            was = {v for v, k in zip(given, channel) if k == c}
            if len(was) > 1:                                            # times that change during the recording: not known here
                continue
            for p, k in enumerate(channel):
                if k == c:
                    m.setPlaneExposureTime(None if now is None else Time(Double(now), UNITS.SECOND), s, p)
            changes[f"Plane.ExposureTime[C{c}]({'removed' if now is None else 'corrected'})"] = f"{shown([*was])}" + (f": {why}" if now is None else f" -> {shown([now])}: {why}")
        if changes:
            out[s] = changes
    src.reader.setSeries(0)
    return out


IMS_FILLED = "Plane.DeltaT(from TimePoint1, TimePoint2 ... of the file)"
IMS_ONE_SECOND = "exactly 1 s apart, which programs also write when they know no time"


def ims_times(path: str, n: int) -> tuple:
    """([seconds since the first time point] of the n time points of an .ims, "") or ([], why they are not taken). The file states a date for each, and
    Bio-Formats does not pass them on (known issue 457). Not taken: dates that begin on 2000-01-01, which Imaris writes when it knows none, that
    are missing, or that do not rise."""
    import h5py
    try:
        with h5py.File(path, "r") as f:
            held = f["DataSetInfo/TimeInfo"].attrs
            texts = [b"".join(held[f"TimePoint{i + 1}"].tolist()).decode("latin-1").strip() for i in range(n)]
            if f"TimePoint{n + 1}" in held:
                return [], "the file states times of more time points than the image has"
        dates = [dt.datetime.fromisoformat(re.sub(r"(\.\d{6})\d+$", r"\1", x)) for x in texts]
    except (OSError, KeyError, ValueError, AttributeError, TypeError) as e:
        return [], f"the file states no time for each time point ({type(e).__name__})"
    if dates[0].date() == dt.date(2000, 1, 1):
        return [], "the times of the file begin on 2000-01-01, which stands for no time"
    times = [(x - dates[0]).total_seconds() for x in dates]
    if any(b <= a for a, b in itertools.pairwise(times)):
        return [], "the times of the file do not rise"
    return times, ""


def fill_ims(src) -> dict:
    """correct_times for an .ims: the time of every plane is that of its time point. Only for a series over time, and only where Bio-Formats gives none."""
    from java.lang import Double
    from ome.units import UNITS
    from ome.units.quantity import Time
    from ome.xml.model.primitives import NonNegativeInteger
    from java.lang import Integer
    out, m = {}, src.meta
    for s in range(src.series_count):
        src.reader.setSeries(s)
        n, planes, held = int(src.reader.getSizeT()), int(src.reader.getImageCount()), int(m.getPlaneCount(s))
        if n < 2 or any(m.getPlaneDeltaT(s, p) is not None for p in range(held)):
            continue
        times, _ = ims_times(str(src.path), n)
        if not times:
            continue
        for p in range(planes):
            at = [int(v) for v in src.reader.getZCTCoords(p)]
            for axis, v in zip("ZCT", at) if p >= held else ():
                getattr(m, f"setPlaneThe{axis}")(NonNegativeInteger(Integer(v)), s, p)
            m.setPlaneDeltaT(Time(Double(times[at[2]]), UNITS.SECOND), s, p)
        steps = {round(b - a, 6) for a, b in itertools.pairwise(times)}
        out[s] = {IMS_FILLED: f"0 s to {times[-1]:g} s" + (f"; {IMS_ONE_SECOND}" if steps == {1.0} else "")}
    src.reader.setSeries(0)
    return out


def czi_exposures(path: str) -> list:
    """See the head of this module."""
    from .czi_names import channel_elements
    times = [c.findtext("ExposureTime") for c in channel_elements(path)]
    times = [float(t) / 1e9 if t and t.strip() else None for t in times]
    return [t if t and 0 < t < float("inf") else None for t in times]
