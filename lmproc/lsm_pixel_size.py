# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""The pixel size that a Zeiss .lsm states, to compare it with that of Bio-Formats (lmproc.verify.check_pixel_size).

The TIFF tag 34412 (CZ_LSMINFO) of the first image holds VoxelSizeX, VoxelSizeY and VoxelSizeZ in metres. Bio-Formats takes its pixel size
from the same three numbers and gives them to the columns, the rows and the planes of every image of the file, whatever they are. So the
comparison finds a wrong reading of these numbers. Where the number itself may not fit the image, the axis gets a reason instead of a value:
  - one plane: the file then holds 1e-19 m as VoxelSizeZ (312 of 325 public files), which is no distance;
  - a scan that is not made of x-y planes (ScanType): the rows of an x-z scan are steps in Z, those of a line scan are moments in time, and in
    the mean of regions or a point scan the columns are no places on a line either;
  - the image has another number of columns, rows or planes than the entry is for;
  - the tag and the scan settings (ScanInformation: SampleSpacing, LineSpacing, PlaneSpacing, in micrometres) state two different sizes.
Only the head of the file is read, with the standard library, never the pixels.

"no_length": {axis: reason} names the axes (also in not_checked) that are no length in this image, or for which the file states none, or two
that differ, although Bio-Formats gives one: no size may be written for them.

Usage:   lsm(path, infos)    infos: [Source.series_info(s) of every series]; a list with one dict for each, as check_pixel_size takes it
Credit:  Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import os
import struct

SOURCE = "Zeiss CZ_LSMINFO (TIFF tag 34412), VoxelSizeX, VoxelSizeY and VoxelSizeZ (metres)"
CONVENTION = "the distance between two pixels, rows or planes, as the entry stores it"
MAGIC = (0x0300494C, 0x0400494C)
PLANES = (0, 3, 6)                                            # ScanType of x-y planes: a plane or a stack, planes in time, stacks in time
ROWS = {1: "steps in Z (x-z scan)", 2: "moments in time (line scan)", 4: "steps in Z (x-z scan in time)"}
NO_PLACES = (5, 10)                                                 # of these, the scans whose columns are no places on a line
OTHER = {5: "the mean of regions in time", 7: "a spline scan", 8: "a spline scan in Z", 9: "a spline scan in Z and time", 10: "a point scan"}
SPACING = {0x1000001C: "x", 0x1000001D: "y", 0x1000001E: "z"}           # SampleSpacing, LineSpacing, PlaneSpacing
SCAN_MODE = 0x10000008
START = 0x10000036                                    # Sample0Time: when the scan began, in days since 1899-12-30 (lmproc.plane_times)
NAMES = {"x": "column", "y": "row", "z": "plane"}
SMALLEST, LARGEST = 1e-12, 1e-3                                  # metres; a number outside is no pixel size (1e-19: none, 1: not calibrated)


def lsm(path: str, infos: list) -> list:
    """For each series the pixel size that the file states, or the reason why there is none. Never raises for a list of infos."""
    try:
        head = read_head(str(path))
        return [stated(info, head) for info in infos]
    except Exception as e:                                    # a file that cannot be read must not stop the catalogue
        why = f"the tag 34412 of the file could not be read: {type(e).__name__}: {e}"[:200]
        return [{"source": SOURCE, "convention": CONVENTION, "not_checked": dict.fromkeys("xyz", why), "no_length": {}} for _ in infos]


def read_head(path: str) -> dict:
    """The numbers of the tag 34412: size (metres), count (DimensionX, Y, Z) and scan (ScanType); and of the scan settings, if there are any:
    spacing (micrometres), mode (ScanMode) and start (Sample0Time, days since 1899-12-30; None without one)."""
    with open(path, "rb") as f:
        def read(form, at):
            f.seek(at)
            return struct.unpack(form, f.read(struct.calcsize(form)))
        order, first = read("<4sI", 0)
        if order != b"II*\0":
            raise ValueError("no TIFF file as Zeiss writes it")
        tags = (read("<HHII", first + 2 + 12 * i) for i in range(read("<H", first)[0]))
        at = next((value for tag, _, _, value in tags if tag == 34412), None)
        if at is None or read("<I", at)[0] not in MAGIC:
            raise ValueError("the first image has no such tag")
        out = {"count": dict(zip("xyz", read("<3i", at + 8))), "size": dict(zip("xyz", read("<3d", at + 40))), "scan": read("<H", at + 88)[0],
               "spacing": {}, "mode": "", "start": None}
        try:
            settings = read("<I", at + 124)[0]
            if not settings or read("<I", settings)[0] != 0x10000000:
                return out
            f.seek(settings + 12)
            for _ in range(500):                                          # the entries of the recording; its lists (tracks, lasers) follow
                entry, _, size = struct.unpack("<III", f.read(12))
                if entry >> 28 != 1:
                    break
                if entry in SPACING and size == 8:
                    out["spacing"][SPACING[entry]] = struct.unpack("<d", f.read(8))[0]
                elif entry == START and size == 8:
                    out["start"] = struct.unpack("<d", f.read(8))[0]
                elif entry == SCAN_MODE and size < 100:
                    out["mode"] = f.read(size).split(b"\0")[0].decode("latin-1")
                else:
                    f.seek(size, os.SEEK_CUR)
        except struct.error:                                         # the settings are cut: the tag itself was read
            pass
        return out


def stated(info: dict, head: dict) -> dict:
    """The pixel size of one series, as lmproc.verify.check_pixel_size takes it."""
    out = {"source": SOURCE, "convention": CONVENTION, "not_checked": {}, "no_length": {}}
    for ax in "xyz":
        no_length = "" if SMALLEST < head["size"][ax] < LARGEST else (
            f"VoxelSize{ax.upper()} is {head['size'][ax]:g} m, which is no size of a pixel: the file states no distance between two {NAMES[ax]}s")
        spacing = head["spacing"].get(ax)
        if not no_length and spacing and info.get(f"size_{ax}") != 1 and abs(head["size"][ax] * 1e6 - spacing) > 1e-6 * abs(spacing):
            no_length = (f"the file states two sizes: VoxelSize{ax.upper()} {head['size'][ax] * 1e6:g} um and, in the scan settings, "
                         f"{spacing:g} um; which one is true cannot be known here")
        if ax == "y" and head["scan"] in ROWS:
            no_length = f"the rows of this image are {ROWS[head['scan']]}, and VoxelSizeY is not their distance (ScanType {head['scan']})"
        elif (ax == "y" and head["scan"] in OTHER) or (ax == "x" and head["scan"] in NO_PLACES):
            no_length = (f"the image is {OTHER[head['scan']]} (ScanType {head['scan']}): its {NAMES[ax]}s are not at the distance "
                         f"VoxelSize{ax.upper()}")
        why = no_length or reason(ax, info.get(f"size_{ax}"), head)
        if why:
            out["not_checked"][ax] = why
            if no_length:
                out["no_length"][ax] = why
        else:
            out[f"{ax}_um"] = head["size"][ax] * 1e6
    return out


def reason(ax: str, n: int, head: dict) -> str:
    """Why the entry is not taken as the size of the pixels on this axis; "" when it is. n: the size of the image that Bio-Formats gives."""
    scan, count = head["scan"], head["count"][ax]
    if scan not in PLANES and scan not in ROWS:
        return f"the image is {OTHER.get(scan, 'of an unknown kind')} (ScanType {scan}): its axes are not known to be lengths"
    if ax != "x" and scan in PLANES and head["mode"] not in ("Plane", "Stack", ""):
        return f"the scan settings name another kind of scan (ScanMode {head['mode'][:40]!r}) than the tag (ScanType {scan})"
    if n != count:
        return f"the image has {n} {NAMES[ax]}(s), the entry is for {count}"
    if n == 1:
        return f"one {NAMES[ax]}: there is no distance"
    return ""
