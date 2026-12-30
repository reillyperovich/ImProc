# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Zeiss .czi of which Bio-Formats gives black, empty, cut, moved or exchanged images without a message.

A .czi has a list of its blocks: which part of which plane each of them holds, and at which size. Bio-Formats (8.0.0 and 9.0.0, ZeissCZIReader) works out from
this list how many images and planes there are, how large they are and which block belongs where. For rare files it does so wrongly (KNOWN_ISSUES
110 and 174), and every later check compares with this reading. Here the list is read a second time without Bio-Formats, and compared with the place
that Bio-Formats has given to each block. No pixel is read. A file is refused when
  - a block of the full size is not used, or two different planes, scenes or channels got one place, so that one hides the other and
    another plane stays black (time points that do not begin at 0 or have gaps: refused before, with a reason of their own, by
    lmproc.czi_tiles.numbered_otherwise);
  - a block holds several planes, which Bio-Formats does not show all (a line scan over time or over Z is read whole, one over both is not);
  - a plane is stored as a smaller copy (pyramid) only;
  - a block lies outside its image in part or as a whole: the image is cut, or the block was moved, or the image is black;
  - an image of a file without smaller copies is larger than its tiles reach, so that a black border counts in every mean value;
  - planes of a mosaic begin more than a tenth of a tile further to the right or below than others, and are moved to the same corner (less than that:
    a warning, see lmproc.czi_names.moved_planes);
  - the pixels of a block are stored in a way that Bio-Formats does not decode (the raw exposures of an ApoTome), or decodes wrongly in this file;
  - a smaller copy is drawn over the image, or images are stored larger than they are and are not the first ones;
  - several scenes, acquisitions or angles are the planes of one image;
  - the scenes are in another order than their numbers, and so have the names and the places of each other;
  - Bio-Formats gives an image for a scene that the file does not hold.

Usage:   reason = wrongly_read(reader, paths)     reader: loci.formats.ImageReader on the file; paths: Source.used_files()
Returns: "" when every block is where the file puts it; else what is wrong and what to do. Also "" when the list cannot be read or does not name every
         block (a recording that broke off), or when this release of Bio-Formats does not show the places of its blocks: nothing is known then.
         Each block repeats its entry of the list. Where the two differ in a file that would be refused, the reason says that the file is damaged.
Not seen: planes that the file does not hold at all (black in Bio-Formats: a recording that was stopped); what is inside the blocks.
Credit:  Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import functools
import os
import struct
from collections import namedtuple

from .czi_names import JPEG_XR, entries, is_czi

# How a release of Bio-Formats finds the full size of a smaller copy, whose corner it takes for a mosaic: it goes back from image to image while this is
# true for the widths of the image before and of this one (ZeissCZIReader.openBytes in 8.0.0, getBaseResolution in 9.0.0, which also asks for a ratio
# that rounds to 2 or more). Of another release nothing is known, and this fault is then left to the second decoder of `convert`.
GOES_BACK = {"8.0.0": lambda before, here: before > here,
             "9.0.0": lambda before, here: before > here and 2 * before >= 3 * here}
DECODED = {0, 1, 2, 4, 5, 6, 104, 504}       # the ways to store pixels that ZeissCZIReader decodes; of any other it shows the first stored bytes as the image
FEW = 10                                     # planes of a mosaic that begin less than this part of a tile apart are read, with a warning (lmproc.czi_names)
CAMERA, COLOUR = 104, {3, 4, 8, 9}                                           # two of these ways; the types of pixels that are blue, green, red
GIVEN = namedtuple("GIVEN", "file place image plane level x y w h")         # one block, and where Bio-Formats puts it


def wrongly_read(reader, paths: list) -> str:
    """See the head of this module."""
    try:
        files = {_same(p): p for p in paths if is_czi(p)}
        listed = {(name, at): b for name, p in files.items() for at, b in blocks_in(p).items()}
        given, *more = places(reader)
        given = list(dict.fromkeys(given))                       # two names of one file (symbolic links) are read twice, block over block
        if any(b[:2] not in listed for b in given):
            return ""
        what = compare(*_once(listed, given, *more))
        if what and not all(map(_repeated, files.values())):
            from .complete import INCOMPLETE, check
            if all(check(p)["outcome"] == INCOMPLETE for p in files.values()):          # each names the damage of the others, and `convert` asks one of them
                # cut short: `convert` refuses it, or converts it with on_incomplete_source: convert. But not when the blocks that are left are read wrongly, too
                there = {b[:2] for b in given}
                left = {k: v for k, v in listed.items() if k in there}
                what = _renumbered(listed, left) or compare(*_once(left, given, *more), cut=True)
                return what and f"Bio-Formats reads this file wrongly, and not only because it is incomplete: {what}"
            return ("the file is damaged, or a program changed a part of it only: its list of blocks and the blocks themselves do not say the same. Copy it "
                    "again from where it was recorded, or open it in ZEN and look at each image")
    except (OSError, ValueError, struct.error, AttributeError):
        return ""
    return what and (f"Bio-Formats reads this file wrongly: {what}. Export its images from ZEN, or save each of them there at its full size "
                     "as a file of its own")


def _renumbered(listed: dict, left: dict) -> str:
    """Whether the blocks that are left of a file that was cut short get other places than they have in the whole one: "" or what is wrong. Bio-Formats counts
    the time points that there are, and puts every number beyond this count on the last place; of Z planes and channels it takes the largest number. The
    planes of a second phase, rotation or illumination stand behind all time points, Z planes or channels of the first."""
    for axis, outer, name in (("T", "H", "time points"), ("Z", "R", "Z planes"), ("C", "I", "channels")):
        whole, now = ({axes.get(axis, (0,))[0] for small, axes, *_ in blocks.values() if not small} for blocks in (listed, left))
        n, m = (len(v) if axis == "T" else max(v, default=0) + 1 for v in (whole, now))
        if n != m and (any(axes.get(outer, (0,))[0] for _, axes, *_ in left.values()) or axis == "T" and any(min(t, n - 1) != min(t, m - 1) for t in now)):
            return f"{name} are gone, and it gives other planes their numbers"
    return ""


def _once(listed: dict, given: list, *more) -> tuple:
    """The same without the blocks of an exact copy of the file, which Bio-Formats reads too when its name ends with a number in brackets and lays over
    those of the file. (That it is an exact copy, or another part of the recording, was checked before: lmproc.czi_names.)"""
    by_file, first, copies = {b[:2]: b[2:] for b in given}, {}, set()
    for (path, at), (small, axes, *kind) in listed.items():
        k = first.setdefault((at, small, tuple(sorted(axes.items())), *kind), (path, at))
        if k[0] != path and by_file.get(k) == by_file.get((path, at)):
            copies.add((path, at))
    return {k: v for k, v in listed.items() if k not in copies}, [b for b in given if b[:2] not in copies], *more


def _same(path) -> str:
    return os.path.normcase(os.path.realpath(str(path)))


def _own(f):
    """(entry, axes, stored) of each block in the list of this open .czi that lies in this file, and not in another part of the recording."""
    head = f.read(112)
    if not head.startswith(b"ZISRAWFILE") or len(head) < 112:
        raise ValueError("not a whole .czi file")
    part, directory = struct.unpack_from("<iq", head, 32 + 48)
    return (e for e in entries(f, directory) if struct.unpack_from("<i", e[0], 14)[0] in (0, part))


def blocks_in(path: str) -> dict:
    """{place in the file: (whether it is a smaller copy, {axis: (start, size)}, the number of its type of pixels, whether it is stored in another
    size than it covers, the number of the way in which its pixels are stored, its stored width and height)} of each block that this file holds,
    from its own list."""
    with open(path, "rb") as f:
        out = {}
        for e, axes, stored in _own(f):
            other = any(stored.get(a, 0) not in (0, axes[a][1]) for a in (b"X", b"Y") if a in axes)
            size = tuple(stored.get(a, 0) or axes.get(a, (0, 1))[1] for a in (b"X", b"Y"))
            out[struct.unpack_from("<q", e, 6)[0]] = (e[22] != 0 and other, {k.decode("latin-1"): v for k, v in axes.items()},
                                                      struct.unpack_from("<i", e, 2)[0], other, struct.unpack_from("<i", e, 18)[0], size)
        return out


def _repeated(path: str) -> bool:
    """Whether each block of the file holds the same entry as the list, but for its place in the file, which a program can leave out there."""
    with open(path, "rb") as f, open(path, "rb") as g:
        for e, axes, _ in _own(f):
            g.seek(max(0, struct.unpack_from("<q", e, 6)[0]))
            name, here = g.read(32 + 16)[:16], g.read(32 + 20 * len(axes))
            if (name, here[:6], here[14:32]) != (b"ZISRAWSUBBLOCK\0\0", e[:6], e[14:]) or any(
                    here[k:k + 12] != a.ljust(4, b"\0") + struct.pack("<ii", *v) for k, (a, v) in zip(range(32, len(here), 20), axes.items())):
                return False
    return True


def places(reader) -> tuple:
    """What Bio-Formats made of the blocks: ([GIVEN, ...], [(width, height, planes, how many sizes of it follow, this one included) of each image and
    of its smaller copies, or None for a picture of the label or of the slide], whether tiles are put together, how many planes it takes
    from the rows of one block, or 0, the release of Bio-Formats, for GOES_BACK)."""
    from loci.formats import FormatTools
    czi = reader.getReader()
    core = [None if c.thumbnail else (int(c.sizeX), int(c.sizeY), int(c.imageCount), int(c.resolutionCount)) for c in czi.getCoreMetadataList()]
    same = functools.lru_cache(maxsize=None)(_same)                  # asked once for each file, and not for each block: a network drive is slow
    given = [GIVEN(same(str(b.filename)), int(b.startingPosition), int(b.coreIndex), int(b.planeIndex), int(b.resolutionIndex), int(b.col),
                   int(b.row), int(b.x), int(b.y)) for b in _hidden(czi, "planes")]
    first, rows = czi.getCoreMetadataList()[0], int(_hidden(czi, "scanDim"))
    scan = 1 < rows == int(first.imageCount) // max(1, int(first.sizeC) * int(_hidden(czi, "phases"))) and len(given) != int(first.imageCount)
    return given, core, bool(_hidden(czi, "prestitched")), rows if scan else 0, str(FormatTools.VERSION)


def _hidden(czi, name: str):
    """The value of a private field of ZeissCZIReader."""
    try:
        field = czi.getClass().getDeclaredField(name)
        field.setAccessible(True)
        return field.get(czi)
    except Exception as e:                                                             # noqa: BLE001  (java.lang.NoSuchFieldException and others)
        raise AttributeError(name) from e


def compare(listed: dict, given: list, core: list, stitched: bool, rows: int, release: str, cut: bool = False) -> str:
    """What is wrong, or "". listed: {(file, place): blocks_in}; cut: only those that are left of a file that was cut short; the others: places()."""
    def where(axes):                                                 # the plane of a block: all but its place in X and Y and its number in a mosaic
        return tuple(sorted((a, v[0]) for a, v in axes.items() if a not in "XYM" and v[0]))
    full = {k: where(axes) for k, (small, axes, *_) in listed.items() if not small}
    raw = {b[4] for b in listed.values() if not b[0]} - DECODED
    if raw:
        return (f"its pixels are stored in a way that Bio-Formats does not decode (compression {min(raw)}; 121 are the raw exposures of an ApoTome): it shows "
                "the first of the stored bytes as the image")
    empty = {where(axes) for small, axes, *_ in listed.values() if small} - set(full.values())
    if empty:
        return f"the file holds only smaller copies of {len(empty)} plane(s), not the full size, and Bio-Formats gives an empty image"
    several = [[(a, n) for a, (_, n) in listed[k][1].items() if a not in "XY" and n > 1] for k in full]
    if any(several):
        if _line_scan(full, several, given, core, stitched, rows):
            return ""
        return "blocks of the file hold several planes each, and Bio-Formats does not show them all: planes are black or incomplete"
    images, at, types = {}, {}, {}                    # {(image, plane): [GIVEN]}; {image: the plane of its first block}; {image: {type of pixels}}
    for b in given:
        if b.level == 0 and (b.file, b.place) in full:
            images.setdefault((b.image, b.plane), []).append(b)
    lost = len(full) - sum(map(len, images.values()))
    lost += sum(len(bs) for (i, p), bs in images.items() if i >= len(core) or core[i] is None or p >= core[i][2])
    if lost:
        return f"{lost} of {len(full)} blocks are not in its images (when the file is a copy, it can be damaged: copy it again)"
    for (i, p), bs in sorted(images.items()):
        planes = {full[b.file, b.place] for b in bs}
        if len(planes) > 1 or (len(bs) > 1 and not stitched) or len({b[5:] for b in bs}) < len(bs):
            return "several planes, scenes or tiles have one place in its images: one hides the others, and other planes are black"
        plane = dict(planes.pop())
        if any(plane.get(a) != at.setdefault(i, plane).get(a) for a in ("BSV" if cut else "SV")):
            return "it gives several scenes, acquisitions or angles as the planes of one image"
        types.setdefault(i, set()).update(listed[b.file, b.place][2] for b in bs)
    parts = {tuple((a, k) for a, k in sorted(at[i].items()) if a in "BSV") for i in at}                    # scenes, acquisitions and angles
    if any(len(t) > 1 for t in types.values()) or (len(parts) > 1 and len(set().union(*types.values())) > 1):
        return "its blocks hold pixels of several types, such as 8 and 16 bits, and Bio-Formats reads all as the first one"
    if rows:
        return "it takes the rows of a block for several planes"
    wrong = drawn(listed, images, given, core, stitched)
    if wrong:
        return wrong
    exact = set() if any(small for small, *_ in listed.values()) else {i for i, _ in images} - {b.image for b in given if listed[b.file, b.place][3]}
    wrong = outside(images, given, core, stitched, release, exact)
    if wrong:
        return wrong
    scenes, i = {}, 0
    while i < len(core) and core[i] is not None:
        if i not in at and cut:                                  # all blocks of this scene or acquisition are gone: its image is black, and `check` says why
            i += core[i][3]
            continue
        if i not in at:
            return "it gives an image for a scene that the file does not hold (a file of the recording can be missing)"
        scenes.setdefault(tuple((a, k) for a, k in sorted(at[i].items()) if a in "BV"), []).append(at[i].get("S", 0))
        i += core[i][3]
    if any(s != sorted(s) for s in scenes.values()):
        return "its scenes do not begin at number 0, and Bio-Formats gives them each other's names and places"
    return ""


def _line_scan(full: dict, several: list, given: list, core: list, stitched: bool, rows: int) -> bool:
    """Whether the rows of the blocks are the time points or the Z planes of a line scan, which Bio-Formats shows so when every block has them all."""
    if not rows or core[0][1] != 1 or core[1:].count(None) != len(core) - 1 or any(v not in ([("T", rows)], [("Z", rows)]) for v in several):
        return False
    lines = {}
    for b in given:
        lines.setdefault(b.plane, []).append(b)
    left = min(b.x for b in given)
    return (len(given) == len(full) and all(b.image == 0 and b.plane < core[0][2] // rows and b.y == given[0].y for b in given)
            and (not stitched or all(b.x - left + b.w <= core[0][0] and (b.w, b.h) != core[0][:2] for b in given))
            and all(len({full[b.file, b.place] for b in bs}) == 1 and len({b.x for b in bs}) == len(bs) for bs in lines.values())
            and (stitched or all(len(bs) == 1 and (bs[0].x, bs[0].y) == (0, 0) for bs in lines.values())))


def drawn(listed: dict, images: dict, given: list, core: list, stitched: bool) -> str:
    """What Bio-Formats does wrongly with the pixels of a block that has the right place: "" or what is wrong."""
    before = set()
    for b in given:
        if b.level == 0 and b.image < len(core) and core[b.image]:
            if not listed[b.file, b.place][0]:
                before.add((b.image, b.plane))
            elif b.w > 1 and ((b.image, b.plane) in before) == stitched:        # the last tile of a mosaic is on top; of a single picture the first is taken
                return "it draws a smaller copy of the image over the image"
    its = {}
    for (i, _), bs in sorted(images.items()):
        its.setdefault(i, []).extend((b, *listed[b.file, b.place][2:]) for b in bs)
    for i, bs in its.items():
        width, height = core[i][:2]
        if any(way == CAMERA and (b.w, b.h) != (width, height) for b, _, _, way, _ in bs):
            return f"its tiles are stored in a way (compression {CAMERA}) that Bio-Formats decodes with the width of the whole image, and their rows are mirrored"
        if any(kind in COLOUR for _, kind, *_ in bs) and len({way == JPEG_XR for *_, way, _ in bs}) > 1:
            return "its colour tiles are stored in several ways, and Bio-Formats exchanges red and blue in some of them"
        if any(other for _, _, other, _, _ in bs) and (any(size != (width, height) for *_, size in bs) or len({b.plane for b, *_ in bs}) < len(bs)):
            return "it holds an image that is stored larger than it is (PALM), and Bio-Formats does not use the stored size for every image: rows are displaced, or the image is cut or hides another"
        begin = {}
        for b, *_ in bs:
            if stitched and (b.w, b.h) != (width, height):
                x, y = begin.get(b.plane, (b.x, b.y))
                begin[b.plane] = min(x, b.x), min(y, b.y)
        by = [max(v) - min(v) for v in zip(*begin.values())]
        if by and (by[0] * FEW > min(b.w for b, *_ in bs) or by[1] * FEW > min(b.h for b, *_ in bs)):
            return (f"the tiles of some channels or time points begin {max(by)} pixels further to the right or below than those of others, as in a recording that "
                    "was stopped, and it moves them all to the same corner")
    return ""


def outside(images: dict, given: list, core: list, stitched: bool, release: str, exact: set) -> str:
    """Whether a block lies outside its image, as ZeissCZIReader.openBytes draws it: "" or what is wrong. exact: the images that must be as large as
    their tiles reach. With smaller copies Bio-Formats takes the rounded size of a copy, which is a little larger, and nothing is lost."""
    corner, reach = {}, {}
    for b in given:
        x, y = corner.get((b.image, b.plane), (b.x, b.y))
        corner[b.image, b.plane] = min(x, b.x), min(y, b.y)
    copies, goes_back = any(b.level for b in given), GOES_BACK.get(release, GOES_BACK["8.0.0"])
    for (i, p), bs in sorted(images.items()):
        width, height = core[i][:2]
        base = i
        while copies and base > 0 and goes_back(core[base - 1][0], core[base][0]):              # it looks for the full size of a smaller copy so, and can end
            base -= 1                                                                 # in the scene before
        if base != i and release not in GOES_BACK:
            continue
        moved = set()
        for b in bs:
            x, y = (0, 0) if not stitched or (b.w, b.h) == (width, height) else (
                (b.x - corner[base, p][0], b.y - corner[base, p][1]) if (base, p) in corner else (width, height))
            moved.add((x - b.x, y - b.y))
            if (b.w, b.h) != (width, height) and corner.get((base, p)) != corner[i, p]:
                return (f"it takes the corner of another scene for that of the scene of {width} x {height} pixels, which is black or moved")
            reach[i] = max(reach.get(i, (0, 0))[0], x + b.w), max(reach.get(i, (0, 0))[1], y + b.h)
            if x < 0 or y < 0 or x + b.w > width or y + b.h > height:
                return f"an image has {width} x {height} pixels, and its tiles reach to {max(width, x + b.w)} x {max(height, y + b.h)}: it is cut"
        if len(moved) > 1:
            return f"an image has {width} x {height} pixels, the size of one tile, and its tiles lie over each other"
    for i in sorted(exact & set(reach)):
        its = [b for (k, _), bs in images.items() if k == i for b in bs]                  # the planes of a stopped recording can hold different tiles
        x, y = (max(reach[i][0], max(b.x + b.w for b in its) - min(b.x for b in its)), max(reach[i][1], max(b.y + b.h for b in its) - min(b.y for b in its)))
        if x < core[i][0] or y < core[i][1]:
            return f"an image has {core[i][0]} x {core[i][1]} pixels, and its tiles reach to {x} x {y} only: the rest is black"
    return ""
