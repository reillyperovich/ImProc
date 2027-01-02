# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""The images that a cellSens .vsi names, with the size of their pixels, read from the bytes of the file (since 1.4.1).

Purpose
    A .vsi holds a list of its images; the pixels of each lie in a folder of its own, _<name>_/stack<number>/. Bio-Formats
    8.0.0 does not look at that number: it gives the first folder, by its name as text, the size of the first image in the list,
    the second folder that of the second, and so on. When one folder is missing, every later image gets the width, the height
    and the pixel size of another image, without an error (KNOWN_ISSUES 146). It also gives the small pictures inside the .vsi (the
    preview of a scan, the mask of the sample) the pixel size of whichever image is next in the list, and it takes every number
    for micrometres without a look at the unit that stands beside it. This module reads the list itself.

What it gives
    stacks_fault(path)                 why the .vsi was cut short, or the folders beside it do not fit its list, or it holds several pictures in itself that
                                       Bio-Formats would mix up, or "" (lmproc.complete refuses such a source
                                       file before anything is converted); missing_stacks(path): the numbers that are missing
    vsi_pixel_sizes(path, src, infos)  one dict per Bio-Formats series, as lmproc.verify.check_pixel_size takes it:
                                       {"x_um", "y_um", "z_um", "source", "convention", "not_checked": {axis: reason},
                                        "no_length": {axis: reason}}
    vsi_images(path)                   the list itself

How a series finds its image
    A series with pixels in an .ets file: by the number of the stack folder of that file, never by its place in the list.
    A picture inside the .vsi: by the TIFF page that has its width, height and number of samples; the list says which page
    belongs to which image. A page that holds the pixels themselves (the mask of the sample) has the size of its image. A page
    that is a small copy of an image has none: the file does not state how much smaller it is. Nor has an image that Bio-Formats
    makes of several pages (_pictures_fault).
    The .ets file must hold an image of this width and height, by its own statement or by the number of its tiles, so that a folder of
    another image, or of another recording with the same name, is noticed (tile_grid).
    What does not fit is never given a number: "no_length" leaves the pixel size out, "not_checked" says that nothing was compared.

Layout (the numbers of the fields are those that Bio-Formats uses too; what they hold was checked on the files below; little endian)
    A .vsi is a TIFF file with a tree of fields from byte 8 on. A volume is a head of 24 bytes (int16 24, int16 version, int32,
    int64 distance to its first field, int32 with the number of fields in the low 28 bits, 4 bytes) and its fields, a chain. A
    field: int32 type, int32 tag, uint32 distance from the head of the volume to the next field (0: the last), int32 number of
    bytes of its data; an int32 number follows when bit 27 of the type is set; then the data, or a volume when bit 28 is set.
    2000                                 all images of the file
      2001 (number of the stack)         one image
        2002 (0)                         its pixels
          2018 / 2053                    int32 left, top, right, bottom, in pixels: only when they lie in _<name>_/stack<number>/
          2019 (page)                    the TIFF page with a small copy of it
          2016 (page)                    the TIFF page with the pixels themselves
        2005 / 2019, 2020, 2030          two doubles, the size of a pixel in X and Y; its unit as text, "10^-6m^1"; the name
        2007 (n) / 2008 (0)              axis n: 2023 = 1 for Z; 2013 the step: 268435456 its unit, 268435458 the number (double)

Checked on
    25 public .vsi files (Zenodo and the sample archive of the OME consortium), 23 of them with this tree: 96 images, of which 47 have
    their pixels in a folder and 28 in a page. For each of the 12 .vsi that were deposited with their folders, these are the folders
    that the list names, and no others. For the complete files X, Y and Z are those of Bio-Formats 8.0.0, which gives no Z when the
    step is negative. Two files of 2013 have no such tree: nothing is compared for them.

Limits
    The lists of files with several images were seen from slide scanners only (folders 1, 10000, 10001, ...).
    A tree that this module cannot follow is "not_checked", never an error, and never a missing folder.
    A folder of another recording is not noticed when its images have the same width and height, or, in .ets files before version 6, need
    as many tiles.

Inputs, outputs, dependencies
    Reads some hundred bytes at each step and writes nothing. Python standard library only; no Bio-Formats, no Java.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import mmap
import os
import re
import struct

SOURCE = "the list of images in the .vsi"
CONVENTION = "the size of one pixel, as the entry of the image stores it"
ANOTHER_COPY = "another copy of it does not help"                 # jobs.py then gives no advice to copy it again
MOST_FIELDS = 5_000_000                                          # a damaged file must not keep the program busy
_HEAD, _FIELD = struct.Struct("<hhiqii"), struct.Struct("<IiIi")
_SECOND, _VOLUME, _INLINE = 1 << 27, 1 << 28, 1 << 30
_STACK = re.compile(r"(?i)stack(\d+)")
_UNIT = re.compile(r"(?:10\^([-+]?\d+)\s*)?m(?:\^1)?")


class _Unknown(Exception):
    """The tree of fields is not as described above."""


class _Tree:
    """The fields of the open .vsi `data` (bytes or mmap)."""

    def __init__(self, data):
        self.data, self.left = data, MOST_FIELDS

    def fields(self, volume: int):
        """(tag, number, type, position of the data, bytes of the data) of every field of the volume that begins at `volume`."""
        size, _, _, first, count, _ = _HEAD.unpack_from(self.data, volume)
        if size != _HEAD.size:
            raise _Unknown(f"no list of fields at byte {volume}")
        at = volume + first
        for n in range(count & 0xFFFFFFF):
            if at < volume or self.left <= 0:
                raise _Unknown(f"a field at byte {at} that cannot be followed")
            self.left -= 1
            kind, tag, following, length = _FIELD.unpack_from(self.data, at)
            data, number = at + _FIELD.size, 0
            if kind & _SECOND:
                number, data = struct.unpack_from("<i", self.data, data)[0], data + 4
            yield tag, number, kind, (at + 12 if kind & _INLINE else data), length
            if not following:
                return
            if volume + following <= at:                         # backwards: a circle
                raise _Unknown(f"the field at byte {at} names an earlier one as the next")
            at = volume + following

    def below(self, volume: int, *tags) -> list:
        """The volumes [(number, position)] that are reached from `volume` over fields with these tags, one level each."""
        found = [(0, volume)]
        for tag in tags:
            found = [(number, data) for _, v in found for t, number, kind, data, _ in self.fields(v) if t == tag and kind & _VOLUME]
        return found

    def value(self, data: int, length: int, layout: str):
        """Numbers of one field, or None when it holds fewer bytes."""
        s = struct.Struct("<" + layout)
        return s.unpack_from(self.data, data) if length >= s.size else None

    def text(self, data: int, length: int) -> str:
        return bytes(self.data[data:data + max(0, min(length, 2000))]).decode("utf-16-le", "replace").rstrip("\0")


def unit_um(text: str | None) -> float | None:
    """Micrometres of one unit as cellSens writes it: 1.0 for "10^-6m^1", 0.001 for "10^-9m^1"; None when it is no length."""
    m = _UNIT.fullmatch((text or "").strip())
    exponent = int(m.group(1) or 0) + 6 if m else 99
    return None if abs(exponent) > 30 else 1.0 if exponent == 0 else 10.0 ** exponent


def _z_step(tree: _Tree, image: int) -> tuple:
    """(step, unit) of the Z axis of the image at `image`; (None, None) when it states none."""
    for axis in tree.below(image, 2007, 2008):
        kind, step = None, (None, None)
        for tag, _, _, data, length in tree.fields(axis[1]):
            if tag == 2023:
                kind = tree.value(data, 4, "i")
            elif tag == 2013:
                unit = number = None
                for t, _, _, d, n in tree.fields(data):
                    if t == 268435456:
                        unit = tree.text(d, n)
                    elif t == 268435458:
                        number = tree.value(d, n, "d")
                step = (number[0] if number else None, unit)
        if kind == (1,) and step[0] is not None:
            return step
    return None, None


def _pages(data) -> list:
    """(width, height, samples of a pixel) of every page of the TIFF file, in the order of the file; also of a BigTIFF file, or one in the other byte order."""
    order, big = "<" if data[:2] == b"II" else ">", struct.unpack("<H" if data[:2] == b"II" else ">H", data[2:4])[0] == 43
    offset, count, entry, value = ("Q", "Q", 20, 12) if big else ("I", "H", 12, 8)
    pages, seen = [], set()
    at = struct.unpack_from(order + offset, data, 8 if big else 4)[0]
    while at and at not in seen and len(pages) < 10_000:
        seen.add(at)
        found, n = {277: 1}, struct.unpack_from(order + count, data, at)[0]
        first = at + struct.calcsize(order + count)
        for i in range(min(n, 65535)):
            tag, kind = struct.unpack_from(order + "HH", data, first + entry * i)
            if tag in (256, 257, 277):
                found[tag] = struct.unpack_from(order + {3: "H", 16: "Q"}.get(kind, "I"), data, first + entry * i + value)[0]
        pages.append((found.get(256, 0), found.get(257, 0), found[277]))
        at = struct.unpack_from(order + offset, data, first + entry * n)[0]
    return pages


def vsi_images(path: str) -> dict:
    """{"images": [...], "pages": [...], "reason": text}. An image: {"stack", "name", "width", "height" (None when its pixels do not lie in
    a folder), "x", "y", "unit", "z", "z_unit", "page", "copy_page"}. "reason" says why the list is empty when it could not be read; "cut": because
    a file with such a tree names a place that lies behind its own end."""
    out, has_tree = {"images": [], "pages": [], "reason": "", "cut": False}, False
    try:
        with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
            if data[:4] != b"II*\0":
                if data[:4] in (b"II+\0", b"MM\0*", b"MM\0+"):
                    out["pages"] = _pages(data)
                raise _Unknown("the file does not begin as a .vsi does")
            if len(data) < 8 + _HEAD.size:
                out["cut"] = True
                raise _Unknown(f"the file ends inside its head: it has {len(data)} bytes")
            has_tree = len(data) >= 8 + _HEAD.size and _HEAD.unpack_from(data, 8)[0] == _HEAD.size
            out["pages"] = _pages(data)
            tree = _Tree(data)
            for stack, image in tree.below(8, 2000, 2001):
                e = dict.fromkeys(("name", "width", "height", "x", "y", "unit", "z", "z_unit", "page", "copy_page"))
                e["stack"] = stack
                for number, pixels in tree.below(image, 2002):
                    if number:                                   # 2002 (1), (2) ...: one per plane or channel, without a size
                        continue
                    for tag, page, _, d, n in tree.fields(pixels):
                        if tag == 2018:
                            for t, _, _, d2, n2 in tree.fields(d):
                                box = tree.value(d2, n2, "4i") if t == 2053 else None
                                if box:
                                    e["width"], e["height"] = box[2] - box[0], box[3] - box[1]
                        elif tag in (2016, 2019):
                            e["page" if tag == 2016 else "copy_page"] = page
                for _, properties in tree.below(image, 2005):
                    for tag, _, _, d, n in tree.fields(properties):
                        if tag == 2019:
                            e["x"], e["y"] = tree.value(d, n, "2d") or (None, None)
                        elif tag in (2020, 2030):
                            e["unit" if tag == 2020 else "name"] = tree.text(d, n)
                e["z"], e["z_unit"] = _z_step(tree, image)
                out["images"].append(e)
            if not out["images"]:
                raise _Unknown("it names no image")
    except (_Unknown, struct.error, IndexError, ValueError, OverflowError) as err:
        out.update(images=[], reason=f"{SOURCE} could not be read: {err}", cut=out["cut"] or has_tree and isinstance(err, (struct.error, IndexError)))
    return out


def _is_pixel_file(name: str) -> bool:
    """An .ets file with the pixels of an image: frame_t.ets, frame_t_0.ets. Not blob_21_f_Frame#0.ets, a picture that belongs to an
    entry of the metadata, and not ._frame_t.ets, which macOS writes beside a file on some disks."""
    return name.lower().endswith(".ets") and not name.lower().startswith((".", "blob"))


def stack_number(ets: str) -> int | None:
    """The number of the stack folder in which the .ets file lies: 10001 for _<name>_/stack10001/frame_t.ets."""
    m = _STACK.fullmatch(os.path.basename(os.path.dirname(ets)))
    return int(m.group(1)) if m else None


def stack_files(path: str) -> list:
    """[(number, [pixel files])] of the stack folders beside the .vsi, in the order of their names as text (1, 10, 11, 2): the order in
    which Bio-Formats 8.0.0 gives them to the images of the list. A folder without a pixel file is left out."""
    d = os.path.join(os.path.dirname(path), f"_{os.path.splitext(os.path.basename(path))[0]}_")
    found = []
    for name in sorted(os.listdir(d)) if os.path.isdir(d) else ():
        m, folder = _STACK.fullmatch(name), os.path.join(d, name)
        files = sorted(n for n in os.listdir(folder) if _is_pixel_file(n)) if m and os.path.isdir(folder) else []
        if files:
            found.append((int(m.group(1)), files))
    return found


def tile_grid(ets: str) -> tuple | None:
    """What an .ets file says of its largest picture, from its head and its table of the tiles: (width and height of a tile, columns, rows,
    whether every place has a tile, (width, height) of the picture or None). Files of version 6 state the last. None: cannot be read."""
    try:
        with open(ets, "rb") as f:
            head = f.read(64)
            ndim, at = struct.unpack("<iq", head[12:24])
            table, count = struct.unpack("<qi", head[32:44])
            if head[:4] != b"SIS\0" or not 3 <= ndim < 32 or not 0 < count < 10_000_000 or at < 0 or table < 0:
                return None
            f.seek(at)
            second = f.read(200)
            version, width, height, dims, across, down = struct.unpack("<4xH22x2i148x3i4x", second)
            f.seek(table)
            row = 4 + 4 * ndim + 16                              # a number, the place (column, row, ..., level), position, length, a number
            rows = f.read(row * count)
    except (OSError, struct.error, ValueError):
        return None
    if second[:4] != b"ETS\0" or not (0 < width <= 65536 and 0 < height <= 65536) or len(rows) != row * count:
        return None
    places = {p[:2] for p in struct.iter_unpack(f"<4x{ndim}i16x", rows) if p[-1] == 0}
    if not places or min(map(min, places)) < 0:
        return None
    columns, lines = (1 + max(p[i] for p in places) for i in (0, 1))
    own = (across, down) if version >= 6 and 2 <= dims < 32 and across > 0 and down > 0 else None
    return width, height, columns, lines, len(places) == columns * lines, own


def _misfits(ets: list, by_stack: dict) -> dict:
    """{pixel file: (what does not fit, whether its pixel size is left out)} for the files that do not hold the image that the .vsi names for
    their folder: the folders were exchanged, or come from another recording with the same name (Image_01.vsi).
    An .ets of version 6 states its width and height: those of the .vsi in all 14 public files, so another size is a certain sign.
    Version 3 states none, and the tiles are counted: 16 public images have as many as they need, and one has two columns and two rows more
    although its pixel size is right. So when one image alone does not fit, its size is only reported as not compared; when its tiles are
    those of another image of the .vsi, or several images do not fit, the size is left out. A tile that is wholly empty is not always
    stored: fewer tiles are a sign only when every place of the grid has one."""
    odd = {}
    grids = {f: (e, g) for f in ets if (e := by_stack.get(stack_number(f))) and (g := tile_grid(f))}

    def needs(e, g):
        return -(-e["width"] // g[0]), -(-e["height"] // g[1])

    for f, (e, g) in grids.items():
        size, (columns, rows) = (e["width"], e["height"]), needs(e, g)
        if g[5]:
            if g[5] != size:
                odd[f] = f"holds an image of {g[5][0]} x {g[5][1]} pixels, and the .vsi names one of {size[0]} x {size[1]} for it", True
        elif g[2:4] != (columns, rows) and (g[2] > columns or g[3] > rows or g[4]):
            odd[f] = (f"holds {g[2]} x {g[3]} tiles of {g[0]} x {g[1]} pixels, and the image that the .vsi names for it ({size[0]} x {size[1]} "
                      f"pixels) needs {columns} x {rows}", any(needs(o, g) == g[2:4] for o in by_stack.values() if o is not e))
    return {f: (f"{os.path.basename(os.path.dirname(f))} {text}: these can be the pixels of another image", sure or len(odd) > 1)
            for f, (text, sure) in odd.items()}


def pixel_files_of_series(src) -> list:
    """The pixel files of an open lmproc.bf.Source, in the order of its series: series k has its pixels in the k-th one. Later series are pictures inside the .vsi."""
    return [f for f in map(str, src.reader.getUsedFiles(False)) if _is_pixel_file(os.path.basename(f))]


def with_own_pixels(path: str, src, infos: list) -> set:
    """The series of an open .vsi that are images, however small they are, and no small copy of one and no preview of the slide or the sample (known issue 708): those
    with an .ets file, and, in a .vsi without any, the picture that the list of images names as the pixels of an image (2016, not 2019)."""
    ets, found = pixel_files_of_series(src), vsi_images(path)
    if ets:
        by_stack, own = {e["stack"]: e for e in found["images"] if e["width"]}, set()
        for f, i in zip(ets, infos):                             # with a damaged .ets file Bio-Formats can give the preview as the first series
            e, g, size = by_stack.get(stack_number(f)), tile_grid(f), (i["size_x"], i["size_y"])
            if e and (e["width"], e["height"]) == size or g and (g[5] == size if g[5] else (-(-size[0] // g[0]), -(-size[1] // g[1])) == g[2:4]):
                own.add(i["series"])
        return own
    if any(e["width"] for e in found["images"]):                 # its folder is missing
        return set()
    pages = {found["pages"][e["page"]] for e in found["images"] if e["page"] is not None and 0 <= e["page"] < len(found["pages"])}
    return {i["series"] for i in infos if (i["size_x"], i["size_y"], i["size_c"] if i.get("is_rgb") else 1) in
            {p[:3] for p in pages if sum(q[:3] == p[:3] for q in found["pages"]) == 1}}


def further_axes(path: str, stack: int | None) -> dict:
    """{number of an axis beside X and Y, from 0: what it is (1 Z, 2 time, 3 wavelength, 4 channel, 9 phase)} of the image with this stack number; of the only
    image with pixels in a folder when the number is not known. {} when the .vsi does not say it."""
    images = vsi_images(path)["images"]
    if stack is None:
        with_pixels = [e["stack"] for e in images if e["width"]]
        stack = with_pixels[0] if len(with_pixels) == 1 else None
    found = {}
    try:
        with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
            tree = _Tree(data)
            for number, image in tree.below(8, 2000, 2001) if images and stack is not None else ():
                for axis, volume in tree.below(image, 2007) if number == stack else ():
                    for part, properties in tree.below(volume, 2008):
                        for tag, _, _, at, _ in tree.fields(properties):
                            kind = tree.value(at, 4, "i") if tag == 2023 and part == 0 else None
                            if kind:
                                found[axis] = kind[0]
    except (_Unknown, struct.error, IndexError, ValueError, OverflowError):
        return {}
    return found


def missing_stacks(path: str, images: list | None = None) -> list:
    """The numbers of the images in the .vsi whose pixels lie in a stack folder that is not there, or that holds no .ets file. [] when
    none is missing, for every other kind of file, and when the list of images could not be read."""
    if os.path.splitext(path)[1].lower() != ".vsi":
        return []
    there = {n for n, _ in stack_files(path)}
    return [e["stack"] for e in (vsi_images(path)["images"] if images is None else images) if e["width"] and e["stack"] not in there]


def _pictures_fault(listed: dict) -> str:
    """Why Bio-Formats may not give the pictures inside a .vsi without .ets files as they are, or "": there are several behind the first page, which is the
    preview (KNOWN_ISSUES 258). It then makes one image of them, also of other images, of planes in Z or time, and of pages of another size or kind, whose pixels
    are read wrongly; or it leaves some out. What it does depends on the kind of the pages and on fields of the list, and no file of a microscope was found
    that shows which pages belong together: such a file is refused."""
    n = len(listed["pages"]) - 1
    return "" if n < 2 else (
        f"the .vsi has no .ets file and holds {n} pictures behind its preview. Bio-Formats can leave some of them out, or make one image of them although they are "
        f"different ones, and does not say so. The file itself is whole, and {ANOTHER_COPY}. Save or export each image as a file of its own with the software of "
        "the microscope")


def stacks_fault(path: str) -> str:
    """Why Bio-Formats would give images of this .vsi the size of others: stack folders are missing, or are not those of the list, one
    file each, in the same order. Or the .vsi itself was cut short: Bio-Formats then gives the images that it has read until there, and does not say
    that others are missing. Or it holds several pictures and no .ets file (_pictures_fault). "" when all is as it should be, for other files, and
    when the list could not be read for another reason."""
    if os.path.splitext(path)[1].lower() != ".vsi":
        return ""
    listed = vsi_images(path)
    if listed["cut"]:
        return (f"the .vsi names a place that lies behind its own end ({os.path.getsize(path)} bytes): it was cut short, and images would be missing "
                "without a word. Copy the .vsi again")
    images = listed["images"]
    if not images:                                               # also when the list could not be read: the pages alone show most of it
        return "" if stack_files(path) else _pictures_fault(listed)
    folder = f"_{os.path.splitext(os.path.basename(path))[0]}_"
    missing, there = missing_stacks(path, images), stack_files(path)
    needed = [e["stack"] for e in images if e["width"]]
    if missing:
        names = {e["stack"]: e["name"] for e in images}
        text = ", ".join(f"stack{n} ({names[n] or 'no name'})" for n in missing[:8]) + (", ..." if len(missing) > 8 else "")
        return (f"{len(missing)} of the {len(needed)} images that the .vsi names have no pixels here: {folder}{os.sep} must hold {text}. "
                "Copy the .vsi together with this whole folder")
    if there and ([n for n, _ in there] != needed or len(needed) > 1 and any(len(files) != 1 for _, files in there)):
        return (f"the stack folders in {folder} are not those that the .vsi names, one .ets file each and in the same order ("
                f"{', '.join(str(n) for n, _ in there[:8])}; in the .vsi {', '.join(map(str, needed[:8]))}): Bio-Formats would give images "
                "the size of others")
    return "" if there else _pictures_fault(listed)


def _sizes(e: dict, z_planes: int) -> dict:
    """The sizes of the image `e` in micrometres, with the reason for every axis that has none."""
    out = {"source": f"{SOURCE}: stack{e['stack']}, {(e['name'] or 'without a name')[:60]!r}, unit {e['unit'] or 'not given'}",
           "convention": CONVENTION, "not_checked": {}, "no_length": {}}
    um = unit_um(e["unit"])
    for ax in "xy":
        if not e[ax] or not e[ax] > 0 or e[ax] == float("inf"):
            out["no_length"][ax] = "the file states no pixel size for this image"
        elif um is None:
            out["no_length"][ax] = f"the file states the pixel size in the unit {(e['unit'] or '')[:40]!r}, which is no length"
        else:
            out[f"{ax}_um"] = e[ax] * um
    um = unit_um(e["z_unit"])
    if z_planes < 2:
        out["not_checked"]["z"] = "a single plane"
    elif not e["z"] or um is None:
        out["not_checked"]["z"] = "the file states no distance between the planes"
    else:
        out["z_um"] = abs(e["z"]) * um                           # negative: the stack was recorded downwards
    return out


def _none(reason: str, key: str) -> dict:
    return {"source": SOURCE, "convention": CONVENTION, "not_checked": {}, "no_length": {}, key: dict.fromkeys("xyz", reason)}


def vsi_pixel_sizes(path: str, src, infos: list) -> list:
    """See the text of the module. src: an open lmproc.bf.Source (its used_files), infos: its series_info of every series."""
    found = vsi_images(path)
    if found["reason"]:
        return [_none(found["reason"], "not_checked") for _ in infos]
    images, pages = found["images"], found["pages"]
    ets = pixel_files_of_series(src)
    by_stack = {e["stack"]: e for e in images if e["width"]}
    misfits, out = _misfits(ets, by_stack), []
    for s, info in enumerate(infos):
        size = info["size_x"], info["size_y"]
        if s < len(ets):
            e = by_stack.get(stack_number(ets[s]))
            where = os.path.join(os.path.basename(os.path.dirname(ets[s])), os.path.basename(ets[s]))
            if e is None:
                out.append(_none(f"the .vsi names no image with pixels in {where}", "no_length"))
            elif (e["width"], e["height"]) != size:
                out.append(_none(f"the image in {where} has {e['width']} x {e['height']} pixels in the .vsi, and Bio-Formats gives "
                                 f"{size[0]} x {size[1]}: the size of another image", "no_length"))
            elif ets[s] in misfits:
                out.append(_none(misfits[ets[s]][0], "no_length" if misfits[ets[s]][1] else "not_checked"))
            else:
                out.append(_sizes(e, info["size_z"]))
            continue
        # a picture inside the .vsi
        same = [n for n, p in enumerate(pages) if p[:3] == (*size, info["size_c"] if info.get("is_rgb") else 1)]
        named = [e for e in images if e["page"] in same]
        planes = info.get("image_count") or 1                    # several: only with convert.on_incomplete_source: convert (_pictures_fault)
        if planes > 1:
            out.append(_none(f"{planes} pictures inside the .vsi in one image: they can be different images", "no_length"))
        elif len(named) == len(same) == 1:
            out.append(_sizes(named[0], info["size_z"]))
        elif len(same) == 1:
            out.append(_none("a small picture of an image or of the whole file (page "
                             f"{same[0] + 1} of the .vsi), for which the file states no pixel size", "no_length"))
        else:
            out.append(_none("a picture inside the .vsi that cannot be told from others: "
                             f"{len(same)} pages have {size[0]} x {size[1]} pixels", "no_length"))
    return out
