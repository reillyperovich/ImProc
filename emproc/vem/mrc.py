# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.vem.mrc -- MRC header parser, volume reader and cross-check with a second reader.

Purpose
    * read_mrc_header()   parse the fixed 1024-byte MRC header in the byte order of the file and
                          test whether the file on disk has the size the header promises
    * open_mrc()          memory-map a volume of a supported voxel mode as (z, y, x) without
                          loading it; any other mode is refused with a message naming it
    * open_mrc_uint8()    the same, for 8-bit volumes only (used by the true-Z steps)
    * voxel_sha256()      SHA-256 of the voxel values, the same for either byte order
    * crosscheck_mrc()    compare this module's reading of one file with the reading of the
                          independent library `mrcfile`, when that library is installed

Format notes (MRC2014; MRC as written by the Fibics Atlas acquisition software)
    * Byte order: bytes 212-215 hold the machine stamp. A first byte 0x44 means little-endian,
      0x11 means big-endian (MRC2014). Every header field and every voxel is read in that order.
      When the stamp is blank or not recognised, the header is tried in both orders: the order in
      which the grid, mode and extended-header length are plausible is used; when both are, the
      order whose promised size is nearer the file size (on a logarithmic scale) is used, and
      little-endian on a tie. When neither is plausible the file is refused with a ValueError that
      names the stamp and the reason. How the order was found is returned as byte_order_source.
    * Voxel modes read (VOXEL_MODES): 0 = 8-bit, 1 = signed 16-bit, 2 = 32-bit float,
      6 = unsigned 16-bit. Mode 0 is "signed 8-bit" in the MRC2014 standard, but the acquisition
      software writes UNSIGNED 8-bit data under mode 0, so mode 0 is read as uint8. Two things in a header say that
      the bytes are signed, and they are then read as int8: the stamp of the program IMOD with its flag "bytes are signed" (since
      1.4.1), and, without that stamp, a minimum from -128 to -1 with a mean and a maximum that fit to it, when no voxel of
      three slices lies outside that range (since 1.5).
      Modes 3, 4, 12 and 101 of the standard are recognised (their size is known, so the
      completeness test still works) but their voxels are not read; any other mode is unknown.
      Both are refused by open_mrc() with a message naming the mode (mode_supported = False).
    * The MAP stamp at bytes 208-211 may be blank; it is reported, not required.
    * The voxel size is stored as cell size in Angstrom divided by the grid sampling. The header holds it once, so it is
      not confirmed; voxel_size_note names what can be seen to be wrong with it. An extended header of the type FEI1 or FEI2
      holds the pixel size of the first image once more: it is compared, never used in place of the other (since 1.5).
    * dmin / dmax / dmean in such files can be placeholders, so they are not returned (a negative dmin is used, see mode 0);
      compute statistics from the voxels instead.

Not a command-line script; import it:  from emproc.vem.mrc import read_mrc_header
Requires: numpy. Optional: mrcfile (only for crosscheck_mrc; the rest never imports it).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import hashlib
import math
import os
import struct
import sys
import warnings

import numpy as np

# Voxel modes that are read: mode -> (numpy type code without byte order, description).
VOXEL_MODES = {0: ("u1", "8-bit, read as unsigned"),
               1: ("i2", "signed 16-bit"),
               2: ("f4", "32-bit float"),
               6: ("u2", "unsigned 16-bit")}
# Modes of the MRC2014 standard that are recognised but not read: mode -> (bytes per voxel, description).
# Mode 101 packs two 4-bit voxels per byte; its size is computed separately (_data_bytes).
OTHER_MRC2014_MODES = {3: (4, "complex signed 16-bit"), 4: (8, "complex 32-bit float"),
                       12: (2, "16-bit float"), 101: (None, "4-bit, two voxels per byte")}
MODES_READ_TEXT = ", ".join(f"{m} ({d})" for m, (_c, d) in VOXEL_MODES.items())

IMOD_STAMP = 1146047817             # bytes 152-155 of a header that IMOD wrote
SECOND_SIZE_TOLERANCE = 0.01        # relative; two readings of one pixel size differ by rounding only
TILT_SERIES = (".st", ".ali", ".preali")
SIGNED_BYTES = "8-bit, signed (IMOD flag)"
SIGNED_BY_MINIMUM = "8-bit, signed (the header gives a minimum below 0)"
SIGNED = (SIGNED_BYTES, SIGNED_BY_MINIMUM)
UNFIT_MINIMUM = "8-bit, read as unsigned (the header gives a minimum below 0, but nothing shows that its statistics are those of the voxels)"

_ORDER_NAME = {"<": "little", ">": "big"}


def mode_description(mode: int) -> str:
    """Words for an MRC voxel mode, for tables and messages."""
    if mode in VOXEL_MODES:
        return VOXEL_MODES[mode][1]
    if mode in OTHER_MRC2014_MODES:
        return OTHER_MRC2014_MODES[mode][1] + " (not read)"
    return "unknown mode (not read)"


def _data_bytes(mode: int, nx: int, ny: int, nz: int) -> int | None:
    """Bytes of voxel data the header promises, or None for a mode whose size is unknown."""
    if mode in VOXEL_MODES:
        return nx * ny * nz * np.dtype(VOXEL_MODES[mode][0]).itemsize
    if mode == 101:
        return (nx + 1) // 2 * ny * nz
    if mode in OTHER_MRC2014_MODES:
        return nx * ny * nz * OTHER_MRC2014_MODES[mode][0]
    return None


def _fields(h: bytes, order: str) -> dict:
    """The header fields this module uses, unpacked in byte order `order` ('<' or '>')."""
    nx, ny, nz, mode = struct.unpack(order + "4i", h[0:16])
    mx, my, mz = struct.unpack(order + "3i", h[28:40])          # grid sampling
    cx, cy, cz = struct.unpack(order + "3f", h[40:52])          # cell size in Angstrom
    axes = struct.unpack(order + "3i", h[64:76])                # axis (1 X, 2 Y, 3 Z) of columns, rows, sections
    angles = struct.unpack(order + "3f", h[52:64])              # cell angles in degrees
    ispg, nsymbt = struct.unpack(order + "2i", h[88:96])        # space group (0: image stack), extended-header bytes
    stamp, flags = struct.unpack(order + "2i", h[152:160])      # IMOD: its stamp, and flag 1 when bytes are signed
    low, high, mean = struct.unpack(order + "3f", h[76:88])     # of the voxels, or placeholders
    signed = ""
    if mode == 0 and stamp == IMOD_STAMP:
        signed = SIGNED_BYTES if flags & 1 else ""
    elif mode == 0 and -128 <= low < 0 and low <= mean <= high <= 127 and low == int(low) and high == int(high):
        signed = SIGNED_BY_MINIMUM                              # unsigned bytes have no value below 0 (known issue 371)
    mrc2014 = h[208:211] == b"MAP"                              # without the stamp the space group is not filled in reliably
    return dict(nx=nx, ny=ny, nz=nz, mode=mode, signed_bytes=signed, statistics=(low, high, mean), m=(mx, my, mz), cell=(cx, cy, cz), axes=axes, nsymbt=nsymbt,
                angles=angles, ispg=ispg, mrc2014=mrc2014)


def _statistics_fit(path: str | os.PathLike, f: dict, offset: int, size: int) -> bool:
    """Do the voxels support a header (fields f of _fields) that gives a minimum below 0 for 8-bit voxels? The statistics can be left
    over from another volume or be placeholders, so the first, the middle and the last slice are read as signed bytes: a value below the
    stated minimum or above the stated maximum refuses them. A range of -128 to 127 excludes nothing; with a mean of exactly 0 it is
    the range of the type and not a measurement, and it is refused as well."""
    low, high, mean = f["statistics"]
    if (low, high, mean) == (-128, 127, 0):
        return False
    one = f["nx"] * f["ny"]
    for z in sorted({0, f["nz"] // 2, f["nz"] - 1}):
        start = offset + z * one
        n = min(one, size - start)                              # a volume that is not whole yet: what is there
        if n > 0:
            plane = np.memmap(path, dtype="i1", mode="r", offset=start, shape=(n,))
            if plane.min() < low or plane.max() > high:
                return False
    return True


def voxel_size_note(f: dict) -> str:
    """'' or what is wrong with the voxel size of a header (fields of _fields): none stored, a value that programs write
    when they do not know the size, an image stack whose Z is no length, or axes in another order. Since 1.4.1."""
    n = (f["nx"], f["ny"], f["nz"])
    ok = [math.isfinite(c) and c > 0 and m > 0 for c, m in zip(f["cell"], f["m"])]
    notes = []
    stack = n[2] > 1 and f["m"][2] == 1 and f["m"][0] > 1               # sampling 1, 1, 1: the cell is one voxel, Z is right
    one = [a for a, good, c, m, k in zip("XYZ", ok, f["cell"], f["m"], n)
           if good and k > 1 and not (a == "Z" and stack) and math.isclose(c / m, 1.0, rel_tol=1e-6)]
    lost = [a for a, good, k in zip("XYZ", ok, n) if not good and not (a == "Z" and k == 1 and ok[0] and ok[1])]
    if lost:
        notes.append(f"no voxel size stored for {', '.join(lost)}")
    if all(ok) and all(math.isclose(c / m, 1.0, rel_tol=1e-6) for c, m in zip(f["cell"], f["m"])):
        notes.append("exactly 0.1 nm (1 Angstrom) on every axis: the value that programs write when they do not know the size")
    elif one:
        notes.append(f"exactly 0.1 nm (1 Angstrom) on {', '.join(one)} only: the value that programs write when they do not know "
                     "the size")
    elif not all(1e-2 <= c / m / 10.0 <= 1e5 for c, m, good in zip(f["cell"], f["m"], ok) if good):
        notes.append("not between 0.01 nm and 0.1 mm: the header is probably not in Angstrom (micrometres, or a diffraction pattern)")
    size = [c / m for c, m, good in zip(f["cell"], f["m"], ok) if good]                     # Angstrom
    if len(size) == 3 and min(n) >= 16 and any(all(math.isclose(s, k * unit, rel_tol=1e-6) for s, k in zip(size, n)) for unit in (1, 10)):
        notes.append(f"the voxel size is the same number as the number of voxels ({' x '.join(map(str, n))}) on every axis: the program that wrote "
                     "the file has probably put the size of the grid in its place")        # known issue 418
    if stack and not lost:
        notes.append("image stack (grid sampling 1 in Z): the Z value is not a distance between the images")
    elif all(ok) and n[2] > 1 and f["ispg"] == 0 and f["mrc2014"] and not math.isclose(f["cell"][2] / f["m"][2], f["cell"][0] / f["m"][0], rel_tol=1e-3):
        notes.append("the header calls the file an image stack (space group 0) and Z differs from X: the Z value may be no "
                     "distance between the slices")
    if f["mrc2014"] and 401 <= f["ispg"] <= 630 and 1 < f["m"][2] < n[2]:                          # MRC2014: 400 + space group of each volume
        notes.append(f"the header calls the file a stack of volumes (space group {f['ispg']}): {n[2]} sections are {n[2] / f['m'][2]:g} volumes of {f['m'][2]} slices, "
                     "not one volume, so the depth is not nz times the Z value")
    one_voxel = f["m"] == (1, 1, 1) and n[2] > 1
    if one_voxel and all(ok) and not notes:                 # tilt series of SerialEM named .mrc look like this (known issue 381)
        notes.append("the grid sampling is 1 on every axis, so the header does not say if the sections are slices of a volume or images of a "
                     "series: for images the Z value is no distance")
    if ok[0] and ok[1] and not one and not math.isclose(f["cell"][0] / f["m"][0], f["cell"][1] / f["m"][1], rel_tol=1e-3):
        notes.append("X and Y differ, which is rare in images: check them against the settings of the microscope or the program that wrote the file")
    if any(a != 0 and not abs(a - 90) < 0.01 for a in f["angles"]):
        notes.append("the axes of the cell are not at right angles: volumes and lengths across the axes do not follow from the "
                     "voxel size alone")
    if sorted(f["axes"]) == [1, 2, 3] and f["axes"] != (1, 2, 3):
        run = [f"voxel_{'xyz'[a - 1]}_nm" for a in f["axes"]]
        notes.append(f"axes stored in another order: columns (nx) have {run[0]}, rows (ny) {run[1]}, sections (nz) {run[2]}")
    return "; ".join(notes)


def second_pixel_size(h: bytes, ext: bytes, order: str) -> tuple[float, float] | None:
    """(x, y) in nm from the record of the first image in an extended header of the type FEI1 or FEI2, or None. The record holds the pixel size in
    metres, as two 64-bit numbers from byte 156 on. It confirms or contradicts the size of the header; it never replaces it, because it can be the
    wrong one itself (a volume that was binned or cropped later can keep the records of the first images)."""
    if h[104:108] not in (b"FEI1", b"FEI2") or len(ext) < 172:
        return None
    x, y = (v * 1e9 for v in struct.unpack(order + "2d", ext[156:172]))
    return (x, y) if all(math.isfinite(v) and v > 0 for v in (x, y)) else None


def second_size_note(size: tuple, second: tuple[float, float] | None) -> str:
    """'' or the words for a second pixel size that is not the one of the header (compared where the header has one)."""
    if second is None or all(not s > 0 or abs(s / t - 1) <= SECOND_SIZE_TOLERANCE for s, t in zip(size, second)):
        return ""
    return (f"the extended header of the microscope holds another pixel size (X {second[0]:.5g} nm, Y {second[1]:.5g} nm): the two contradict each "
            "other, and the file does not say which one holds")


def has_imod_stamp(path: str | os.PathLike) -> bool:
    """True when the file carries the stamp of the program IMOD, in either byte order."""
    with open(path, "rb") as fh:
        fh.seek(152)
        return fh.read(4) in (struct.pack("<i", IMOD_STAMP), struct.pack(">i", IMOD_STAMP))


def _implausible(f: dict, file_bytes: int) -> str:
    """'' when the header values are plausible in this byte order, else the reason."""
    if min(f["nx"], f["ny"], f["nz"]) < 1:
        return f"grid {f['nx']} x {f['ny']} x {f['nz']} is not positive"
    if not 0 <= f["mode"] <= 0xFFFF:
        return f"mode {f['mode']} is out of range"
    if not 0 <= f["nsymbt"] <= max(file_bytes - 1024, 0):
        return f"extended header of {f['nsymbt']} bytes does not fit in the file"
    return ""


def _size_distance(f: dict, file_bytes: int) -> float:
    """|log(promised size / file size)|; infinite when the promised size is unknown."""
    data = _data_bytes(f["mode"], f["nx"], f["ny"], f["nz"])
    if data is None or file_bytes <= 0:
        return math.inf
    return abs(math.log((1024 + f["nsymbt"] + data) / file_bytes))


def byte_order_of(h: bytes, file_bytes: int) -> tuple[str, str]:
    """Byte order ('<' or '>') of a 1024-byte MRC header and how it was found.

    Raises ValueError, naming the machine stamp and the reason, when the order cannot be found."""
    stamp = h[212:216]
    if stamp[0] == 0x44:
        return "<", "machine stamp"
    if stamp[0] == 0x11:
        return ">", "machine stamp"
    what = "blank" if stamp == b"\x00\x00\x00\x00" else f"not recognised ({stamp.hex(' ')})"
    fields = {o: _fields(h, o) for o in "<>"}
    reasons = {o: _implausible(f, file_bytes) for o, f in fields.items()}
    plausible = [o for o in "<>" if not reasons[o]]
    if not plausible:
        raise ValueError(f"byte order unknown: the machine stamp is {what} and the header is plausible in neither "
                         f"byte order (little-endian: {reasons['<']}; big-endian: {reasons['>']})")
    if len(plausible) == 1:
        o = plausible[0]
        return o, f"machine stamp {what}; header plausible only as {_ORDER_NAME[o]}-endian"
    d = {o: _size_distance(fields[o], file_bytes) for o in "<>"}
    o = ">" if d[">"] < d["<"] else "<"
    return o, (f"machine stamp {what}; header plausible in both orders, promised size nearer the file size as "
               f"{_ORDER_NAME[o]}-endian" if d["<"] != d[">"] else
               f"machine stamp {what}; header plausible in both orders and equally near the file size: "
               f"read as little-endian")


def has_map_stamp(path: str | os.PathLike) -> bool:
    """True when bytes 208-211 of the file are the MRC2014 stamp "MAP " (also for a header that cannot be read)."""
    with open(path, "rb") as fh:
        fh.seek(208)
        return fh.read(4) == b"MAP "


def read_mrc_header(path: str | os.PathLike) -> dict:
    """Parse the fixed 1024-byte MRC header in the byte order of the file.

    Returns nx, ny, nz, mode, voxel size in nm (the header stores Angstrom), the size the file
    should have, whether the file on disk is complete, the byte order and how it was found, the
    machine stamp (hex), whether the voxel mode is read (mode_supported) and voxel_size_note.
    `complete == False` identifies truncated / still-transferring copies; for a mode whose size
    is unknown, expected_bytes and complete are None.
    Raises ValueError for a file shorter than the header or one whose byte order cannot be found.
    """
    with open(path, "rb") as fh:
        h, ext = fh.read(1024), fh.read(172)
    if len(h) < 1024:
        raise ValueError(f"file is shorter than the 1024-byte MRC header: {len(h)} bytes")
    actual = os.path.getsize(path)
    order, source = byte_order_of(h, actual)
    f = _fields(h, order)
    if f["signed_bytes"] == SIGNED_BY_MINIMUM and not _statistics_fit(path, f, 1024 + f["nsymbt"], actual):
        f["signed_bytes"] = UNFIT_MINIMUM
    data = _data_bytes(f["mode"], f["nx"], f["ny"], f["nz"])
    expected = 1024 + f["nsymbt"] + data if data is not None else None
    # A cell or sampling of zero, below zero or not a number is no size (0.0 or a negative one was listed up to 1.4.0).
    vox_nm = tuple(round(c / m / 10.0, 5) if m > 0 and c > 0 and math.isfinite(c) else float("nan")
                   for c, m in zip(f["cell"], f["m"]))
    second = second_pixel_size(h, ext if f["nsymbt"] >= 172 else b"", order)
    notes = [voxel_size_note(f), second_size_note(vox_nm[:2], second)]
    if os.path.splitext(path)[1].lower() in TILT_SERIES and f["nz"] > 1 and "image stack" not in notes[0]:
        notes.append("a tilt series by its ending: Z counts the images, its value is no distance")
    elif str(path).lower().endswith(".mrcs") and f["nz"] > 1 and "Z value" not in notes[0]:                  # known issue 501
        notes.append("an image stack by its ending: Z counts the images, its value is no distance")
    return dict(nx=f["nx"], ny=f["ny"], nz=f["nz"], mode=f["mode"],
                voxel_x_nm=vox_nm[0], voxel_y_nm=vox_nm[1], voxel_z_nm=vox_nm[2],
                ext_header_bytes=f["nsymbt"], has_map_stamp=(h[208:212] == b"MAP "),
                expected_bytes=expected, actual_bytes=actual,
                complete=(actual == expected) if expected is not None else None,
                byte_order=_ORDER_NAME[order], byte_order_source=source, machine_stamp=h[212:216].hex(" "),
                mode_supported=f["mode"] in VOXEL_MODES,
                voxel_mode=f["signed_bytes"] or mode_description(f["mode"]),
                voxel_size_note="; ".join(n for n in notes if n),
                second_pixel_size_nm=round(second[0], 5) if second else None)


def voxel_dtype(hd: dict) -> np.dtype:
    """numpy dtype of the voxels described by a header from read_mrc_header (refuses modes not read)."""
    if hd["mode"] not in VOXEL_MODES:
        raise ValueError(f"MRC voxel mode {hd['mode']} ({mode_description(hd['mode'])}) is not read; "
                         f"modes read: {MODES_READ_TEXT}")
    if hd["voxel_mode"] in SIGNED:                    # up to 1.4.0 read as unsigned: -60 as 196
        return np.dtype("i1")
    return np.dtype(("<" if hd["byte_order"] == "little" else ">") + VOXEL_MODES[hd["mode"]][0])


def open_mrc(path: str | os.PathLike) -> np.memmap:
    """Memory-map an MRC volume of a supported mode as a read-only (z, y, x) array in the file's byte order."""
    hd = read_mrc_header(path)
    dtype = voxel_dtype(hd)
    if not hd["complete"]:
        raise ValueError(f"MRC is truncated: {hd['actual_bytes']} of {hd['expected_bytes']} bytes")
    return np.memmap(path, dtype=dtype, mode="r", offset=1024 + hd["ext_header_bytes"],
                     shape=(hd["nz"], hd["ny"], hd["nx"]))


class _Unsigned:
    """Signed 8-bit voxels shown as unsigned ones, value + 128, as they were before a program such as IMOD made them signed. Only what
    is indexed is read and converted."""

    def __init__(self, signed: np.memmap):
        self._signed, self.shape, self.dtype = signed, signed.shape, np.dtype("u1")

    def __len__(self):
        return len(self._signed)

    def __getitem__(self, key):
        return np.asarray(self._signed[key]).view("u1") ^ np.uint8(0x80)


def open_mrc_uint8(path: str | os.PathLike):
    """An 8-bit MRC as a read-only (z, y, x) array of uint8 that is read when it is indexed. Voxels that the header calls signed (IMOD
    flag) are given as value + 128 (since 1.4.1; up to 1.4.0 their bytes were taken as they are, 127 beside 128 for -1 and 0)."""
    hd = read_mrc_header(path)
    if hd["mode"] != 0:
        raise ValueError(f"expected 8-bit MRC (mode 0), got mode {hd['mode']} ({mode_description(hd['mode'])})")
    return _Unsigned(open_mrc(path)) if hd["voxel_mode"] in SIGNED else open_mrc(path)


def zero_slices_at_end(path: str | os.PathLike) -> int:
    """How many slices at the end of a complete volume hold only zeros. A program that reserves the full size of a file before
    it copies the contents leaves such a file when it is stopped, and its size is right (since 1.4.1)."""
    vol, n = open_mrc(path), 0
    while n < len(vol) and not np.any(vol[len(vol) - 1 - n]):
        n += 1
    return n


def array_sha256(data) -> str:
    """SHA-256 of an array's values written as little-endian bytes in C order, one slice at a time.

    8-bit values are hashed as their bytes, so signed and unsigned 8-bit readings of one file agree."""
    a = np.asarray(data)
    if a.dtype.itemsize == 1:
        a = a.view(np.uint8)
    le = a.dtype.newbyteorder("<")
    h = hashlib.sha256()
    for part in (a if a.ndim > 2 else [a]):
        h.update(np.ascontiguousarray(part, dtype=le).tobytes())
    return h.hexdigest()


def voxel_sha256(path: str | os.PathLike) -> str:
    """SHA-256 of the voxel values of an MRC volume (see array_sha256); the same for either byte order."""
    return array_sha256(open_mrc(path))


# ------------------------------------------------------------------ cross-check with a second reader
CROSSCHECK_COLUMNS = ["path", "field", "improc", "second_reader", "result", "note"]
SECOND_READER = "mrcfile"
SIGN_NOTE = (f"8-bit voxels compared as bytes: {SECOND_READER} reads mode 0 as signed and ImProc as unsigned, so whether they are "
             "signed is not checked")


def second_reader():
    """The library mrcfile, or None when it is not installed (it is optional)."""
    try:
        import mrcfile  # noqa: PLC0415  (optional dependency, imported only when asked for)
    except ImportError:
        return None
    return mrcfile


def _order_of_dtype(dt: np.dtype) -> str:
    """'little' or 'big' for a numpy byte-order character ('=' is the order of this computer)."""
    o = dt.byteorder
    if o in "=|":
        return sys.byteorder
    return "little" if o == "<" else "big"


def crosscheck_mrc(path: str | os.PathLike, reader) -> list[dict]:
    """Compare this module's reading of one complete MRC file of a supported mode with `reader` (mrcfile).

    Compared: nx, ny, nz, mode, extended-header bytes, byte order, voxel size x / y / z (nm,
    relative tolerance 1e-6, absolute 1e-5 nm, the rounding of read_mrc_header) and the SHA-256 of
    the voxel values (array_sha256). The second reader is opened read-only and permissive, so that a
    blank MAP stamp is not refused; its warnings are kept in the note of the first row.
    Returns one row per field (CROSSCHECK_COLUMNS) with result "agree" or "DIFFER"; a file the
    second reader cannot open gives one row with result "ERROR".
    """
    path = str(path)
    hd = read_mrc_header(path)
    ours = dict(nx=hd["nx"], ny=hd["ny"], nz=hd["nz"], mode=hd["mode"], ext_header_bytes=hd["ext_header_bytes"],
                byte_order=hd["byte_order"], voxel_x_nm=hd["voxel_x_nm"], voxel_y_nm=hd["voxel_y_nm"],
                voxel_z_nm=hd["voxel_z_nm"], voxel_sha256=voxel_sha256(path))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            with reader.mmap(path, mode="r", permissive=True) as m:
                head = m.header
                vs = m.voxel_size
                theirs = dict(nx=int(head.nx), ny=int(head.ny), nz=int(head.nz), mode=int(head.mode),
                              ext_header_bytes=int(head.nsymbt), byte_order=_order_of_dtype(head.dtype["nx"]),
                              voxel_x_nm=float(vs.x) / 10.0, voxel_y_nm=float(vs.y) / 10.0,
                              voxel_z_nm=float(vs.z) / 10.0,
                              voxel_sha256=array_sha256(m.data) if m.data is not None else "no voxel data")
        except Exception as err:  # the second reader refused the file: recorded, not raised
            return [dict(path=path, field="(file)", improc="read", second_reader=f"{type(err).__name__}: {err}"[:300],
                         result="ERROR", note="; ".join(str(w.message) for w in caught)[:300])]
    note = "; ".join(str(w.message) for w in caught)[:300]
    rows = []
    for field, mine in ours.items():
        other = theirs[field]
        if field.startswith("voxel_") and field.endswith("_nm"):
            both_missing = not math.isfinite(mine) and (not math.isfinite(other) or other <= 0)     # 0 or below is no size: left empty here
            same = both_missing or (math.isfinite(other) and math.isclose(mine, other, rel_tol=1e-6, abs_tol=1e-5))
        else:
            same = mine == other
        said = note if not rows else ""
        if field == "voxel_sha256" and hd["mode"] == 0 and hd["voxel_mode"] not in SIGNED:
            said = SIGN_NOTE
        rows.append(dict(path=path, field=field, improc=mine, second_reader=other,
                         result="agree" if same else "DIFFER", note=said))
    return rows
