# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""The pixel size that an Olympus .oir states, for the check of the pixel size (lmproc.verify.check_pixel_size).

The settings of a recording are an XML text, <lsmimage:imageProperties>. The file holds it twice: behind the first frame, and at the end, when the
number of planes is known. In a file that the program of the microscope changed afterwards ("FV3000 (Modified)", one public file) the last text
describes the pixels in the file, and the first one the recording that they came from.
  - Bio-Formats (8.0.0, OIRReader) takes X, Y and Z from the first text: imageInfo/phase/group/channel/length of the last channel. It takes a
    unit that it does not know for micrometres, and it knows none of the names that Olympus uses: MICRO_METER, NANO_METER, MILLI_SECOND ...
  - Here X and Y come from the same entry of the last text, and Z from the step of the Z stack.
A line scan, whose rows are times, and an image that has not the pixels of the scan get a reason in place of a size.

"no_length": {axis: reason} names the axes (also in not_checked) that are no length in this image, or for which the file states none, or two
that differ, although Bio-Formats gives one: no size may be written for them.

Usage:   oir(path, infos)   infos: [lmproc.bf.Source.series_info(s) ...]. A list with one dict per series; it never raises and reads no pixels.
"""
from __future__ import annotations

import math
import os
import re
import struct
import xml.etree.ElementTree as ET

SOURCE = "the last Olympus settings in the file (imageProperties): imageInfo/phase/group/channel/length for X and Y, the step of ZSTACK for Z"
CONVENTION = "the size of one pixel: the length of the scanned line / the number of its pixels; a region of the scan has the same pixels"
UNITS = {"MICRO_METER": 1.0, "NANO_METER": 1e-3, "MILLI_METER": 1e3}               # public files have the first one only
LINE = "the recording is a line scan"
NO_LENGTH, TWO = "which is not known here as a length", "and the first settings in the file state another size"
HEAD, SETTINGS = 96, 0                                                             # bytes of the head; the type of a block of settings
LARGEST = 2 ** 28                                                                  # bytes read of one block (public files: at most 5 MB)


def oir(path: str, infos: list) -> list:
    out = {"source": SOURCE, "convention": CONVENTION}
    try:
        root = ET.fromstring(settings(str(path)))
        return [{**out, **stated(root, info)} for info in infos]
    except Exception as e:
        why = f"the settings in the file could not be read: {type(e).__name__}: {e}"[:200]
        return [{**out, "not_checked": dict.fromkeys("xyz", why), "no_length": {}} for _ in infos]


def settings(path: str) -> str:
    """The last <lsmimage:imageProperties> of the file. The index at the end of the file names the place of every block; without an index (a
    recording that broke off) the blocks are followed from the first one."""
    size = os.path.getsize(path)
    with open(path, "rb", buffering=512) as f:
        head = f.read(HEAD)
        if len(head) < HEAD or not head.startswith(b"OLYMPUSRAWFORMAT"):
            raise ValueError("it does not begin as an .oir file")

        def text(at):
            """(the settings in the block at this place or None, the place of the next block)."""
            f.seek(at)
            length, kind = struct.unpack("<II", f.read(8).ljust(8, b"\xff"))
            block = f.read(min(length, size - at, LARGEST)) if kind == SETTINGS else b""
            found = re.findall(rb"<lsmimage:imageProperties\b.*?</lsmimage:imageProperties>", block, re.DOTALL)
            return (found[-1] if found else None), (at + 8 + length if kind <= 5 and (kind, length) != (0, 0) else size)      # 0, 0: only zeros
        index, n = struct.unpack_from("<QQ", head, 40)
        last = None
        if HEAD <= index < size:
            f.seek(index + 4)
            places = f.read(min(8 * n, size - index - 4, 2 ** 26))
            for at in sorted((k for k, in struct.iter_unpack("<Q", places[:len(places) // 8 * 8]) if HEAD <= k < index), reverse=True):
                last = text(at)[0]
                if last:
                    break
        at = HEAD if last is None else size
        while at + 8 <= size:
            found, at = text(at)
            last = found or last
    if last is None:
        raise ValueError("it holds no settings of a scan (imageProperties)")
    return last.decode("utf-8", "replace")


def stated(root, info: dict) -> dict:
    """The sizes in micrometres and the reasons for the axes without one."""
    image, scan = first(root, "imageInfo"), first(root, "acquisition")
    out, gaps = {}, {}
    channels = lengths(image).values()
    scanned = [c for p in every(scan, "phase") for c in lengths(p).values()]
    height, planes = int(info["size_y"]), int(info["size_z"])
    factors = [values(e) for e in every(scan, "pixelCalibration") + every(scan, "userPixelCalibration")]
    axes = [[values(a) for a in every(e, "axis") if a.get("enable", "true") == a.get("paramEnable", "true") == "true"] for e in (image, scan)]
    steps = next((v for v in ({abs(number(a.get("step")) or 0) for a in some if a.get("axis") == "ZSTACK"} for some in axes) if v), {0})
    other = other_picture(image, scan, int(info["size_x"]), height)
    for ax in "xyz":
        sizes = {c.get(ax) for c in channels}
        size, unit = next(iter(sizes), None) or (None, "")
        if len(sizes) != 1 or not size:
            gaps[ax] = "the file states no size of a pixel, or not the same one for all channels"
        elif unit not in UNITS:
            gaps[ax] = f"the unit of the size is {unit or 'not stated'}, {NO_LENGTH}"
        elif any(number(c.get(ax, "1")) != 1 for c in factors):
            gaps[ax] = "the settings hold a calibration factor, and do not say if the size of a pixel includes it"
        elif ax == "z" and planes < 2:
            gaps[ax] = "the image has one Z plane, so there is no distance between planes"
        elif ax == "z" and (len(steps) != 1 or 0 in steps):
            gaps[ax] = "the settings of the Z stack state no step, or more than one"
        elif ax != "z" and other and (LINE in other or not scanned or (size, unit) in [c.get(ax) for c in scanned]):
            gaps[ax] = other                                                       # else the image has a size of its own, not that of the scan
        elif ax == "y" and any(a.get("axis") in ("TIMELAPSE", "ZSTACK") and number(a.get("maxSize")) == height for a in axes[0] + axes[1]):
            gaps[ax] = f"the recording has as many times or Z planes as the image has rows ({height}): the rows can be these, and Y no length"
        else:
            out[f"{ax}_um"] = (min(steps) if ax == "z" else size) * UNITS[unit]    # the step has no unit of its own: that of z is taken
        read = info.get(f"physical_size_{ax}_um")                                  # by Bio-Formats, from the first settings
        if ax in gaps and ax != "z" and read and size and unit in UNITS and abs(read - size * UNITS[unit]) > 1e-6 * read:
            gaps[ax] += f"; {TWO} ({read:g} um) than the last ones ({size * UNITS[unit]:g} um)"
    none = {ax: why for ax, why in gaps.items() if (ax == "y" and LINE in why) or NO_LENGTH in why or TWO in why}
    return out | {"not_checked": gaps, "no_length": none}


def other_picture(image, scan, width: int, height: int) -> str:
    """Why the pixels of this image need not be those of the scan; empty for the whole scan and for a rectangle of it."""
    kind = next((e.text for e in every(scan, "scannerType")), None)
    whole = [values(e) for s in every(scan, "scannerSettings") if s.get("type") == kind for e in every(s, "imageSize")]
    places = every(image, "coordinates")
    if any("x1" in p.attrib for p in places):
        return f"{LINE}, whose rows are times and whose pixels lie on a line: no public file shows what the size means there"
    if (width, height) not in {(number(s.get("width")), number(s.get("height"))) for s in whole + [p.attrib for p in places]}:
        return f"the image has {width} x {height} pixels, not those of the scan or of a region of it, and the file gives it the size of the scan"
    return ""


def name(e) -> str:
    return e.tag.rsplit("}", 1)[-1]


def every(e, tag: str) -> list:
    return [c for c in e.iter() if name(c) == tag]


def first(e, tag: str):
    found = every(e, tag)
    if not found:
        raise ValueError(f"the settings hold no {tag}")
    return found[0]


def values(e) -> dict:
    return {name(c): (c.text or "").strip() for c in e}


def number(text):
    """A finite number, or None."""
    try:
        v = float(text)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def lengths(e) -> dict:
    """{id of a channel: {"x" | "y" | "z": (size, unit)}}, for the channels that have a size; only positive ones."""
    out = {}
    for c in every(e, "channel"):
        parts = {name(p): values(p) for p in c}
        sizes = {ax: number(v) for ax, v in parts.get("length", {}).items()}
        if "length" in parts:
            out[c.get("id")] = {ax: (v, parts.get("pixelUnit", {}).get(ax, "")) for ax, v in sizes.items() if v and v > 0}
    return out
