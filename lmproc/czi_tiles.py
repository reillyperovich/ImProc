"""Zeiss .czi mosaics of which Bio-Formats gives one tile only.

Bio-Formats (8.0.0 to 9.0.0, ZeissCZIReader) gives some recordings with several tiles in a plane the size of one tile, and drops the other tiles
without a message. This happens in a mosaic whose tiles have no number (axis M), and when it finds no smaller copies of the image (pyramid) in the
file and
  - there are as many scenes as tiles in a scene: 2 scenes of 2 tiles, 4 of 4, 9 of 9 (assignPlaneIndices takes the scenes for the tiles). The
    image of the first scene is then the last tile of the last scene, and the other images are black;
  - the numbers of its Z planes or channels do not begin at 0 or have gaps, and there are as many tiles as Bio-Formats counts planes; or
  - the tiles are not all of one size, and the first tile is stored last in the file (one of 805 public files).
Every later check compares with this reading. So Source refuses such a file.

A second rule, stored_in_another_size, refuses a file with a tile that is stored larger or smaller than the place that it covers, where Bio-Formats
does not go by the stored size. A third, numbered_otherwise, refuses a file whose Z planes, channels or time points are not numbered from 0.

Usage:   reason = tiles_left_out(path, used, sizes)      used: Source.used_files(); sizes: [(width, height)] of each image that Bio-Formats
                                                         gives, without the pictures of the label and of the whole slide
Returns: "" when an image is larger than one tile, or when no plane has several tiles; else what is wrong and what to do.

The rule goes by the result and not by the cause: a plane of the file is larger than its largest tile, but no image of Bio-Formats is. One
exception is right: with several acquisitions or angles, Bio-Formats can give each tile as an image of its own, when all tiles have one size.
Not seen: a file whose list of blocks is not there or not whole (a recording that broke off); scenes of one tile each whose tiles are numbered
on from scene to scene; a tile that the file lists as being in another file of the recording, when that file is not there (the second decoder names
it in a WARNING); several acquisitions or angles with two pixel types; and smaller copies that the file does not mark as
such. Files of which Bio-Formats gives black, cut, moved or exchanged images for other reasons are found by lmproc.czi_planes.
"""
from __future__ import annotations

import struct

from .czi_names import is_czi, read_heads, stated_number

PICTURES = "label image", "macro image"                            # the names that Bio-Formats gives the pictures of the label and of the whole slide


def stored_in_another_size(path: str, used: list, images: int) -> str:
    """Why the picture would be wrong (known issue 175; since 1.4.1): a tile that is no smaller copy is stored with another number of pixels than it
    covers (the calculated image of a localization microscope), and Bio-Formats does not use the stored size (lmproc.czi_pixel_size.stored_sizes).
    It then takes the first bytes of the tile as if they had the size that it covers, and the rows come out displaced. "" when that is not so."""
    from .czi_pixel_size import stored_sizes
    paths = [p for p in used if is_czi(p)] or [path]
    try:
        heads = [read_heads(p) for p in paths]
    except (OSError, ValueError, struct.error):
        return ""
    if not any(h["resampled"] for h in heads) or stored_sizes(path, paths, images) != set():
        return ""
    w, h, sw, sh = next(t for x in heads for t in sorted(x["stored"]) if t[:2] != t[2:])
    return (f"a tile that covers {w} x {h} pixels is stored with {sw} x {sh} pixels, and Bio-Formats reads such a tile only from a file of a "
            "localization microscope (PALM) with at most two images; from this file it gives displaced rows. Export the image from ZEN "
            "instead, or save each image of the file as a file of its own")


def numbered_otherwise(path: str, used: list) -> str:
    """Why planes would be black, lost or under another channel name (known issue 195; since 1.4.1): the Z planes, channels or time points of the
    file are not numbered from 0 without a gap, as in a part that was cut out of a longer recording. "" when they are, or when nothing is known.

    Bio-Formats 8.0.0, tried with files that were written for it (tests/lmproc/test_czi_tiles.py):
    Z, C   it counts up to the largest number, and gives a black plane for each number that the file does not have; the names of the channels
           then go to the wrong ones;
    T      it counts the time points that there are, and puts every number beyond this count on the last place: of 4, 5, 6 it gives two black
           planes and the picture of 4. This is right only when all but the last number run from 0 (a single time point; 0 and 2)."""
    try:
        heads = [read_heads(p) for p in [p for p in used if is_czi(p)] or [path]]
    except (OSError, ValueError, struct.error):
        return ""
    for axis, name in ((b"C", "channels"), (b"Z", "Z planes"), (b"T", "time points")):
        n = sorted({dict(plane).get(axis, 0) for h in heads for plane in h["tiles"]})
        if n and n[:-1 if axis == b"T" else None] != list(range(len(n) - (axis == b"T"))):
            shown, said = ", ".join(map(str, n[:6])) + (f", ... {n[-1]}" if len(n) > 6 else ""), stated_number(heads, axis.decode(), len(n))
            return (f"the numbers of the {name} in the file are {shown}, and do not run from 0 without a gap: Bio-Formats gives black planes for "
                    "the missing numbers" + (", and leaves out planes that are there" if axis == b"T" else "")
                    + (f". The metadata state {said} {name}, so a file of the recording can be missing: copy it beside the others. If none is missing, export"
                       if said > len(n) else ". Export") + " the image from ZEN, or "
                    f"save it there as a new file, and see that the new one has {len(n)} {name}")
    return ""


def tiles_left_out(path: str, used: list, sizes: list) -> str:
    """See the head of this module."""
    try:
        heads = [read_heads(p) for p in [p for p in used if is_czi(p)] or [path]]        # a recording can be divided into several files
    except (OSError, ValueError, struct.error):
        return ""                                                  # the list of its blocks cannot be read here: nothing is known
    planes, most = {}, {}               # the places of the tiles; the largest number of tiles in a plane, by scene, acquisition and angle
    for h in heads:
        for plane, tiles in h["tiles"].items():
            planes.setdefault(plane, set()).update(tiles)
    for plane, tiles in planes.items():
        part = tuple(v for v in plane if v[0] in (b"S", b"B", b"V"))
        most[part] = max(most.get(part, 0), len(tiles))
    # width and height: of the largest tile, of the largest plane, and of the largest image
    tile = [max((t[k] for tiles in planes.values() for t in tiles), default=0) for k in (2, 3)]
    plane = [max((max(t[k] + t[k + 2] for t in tiles) - min(t[k] for t in tiles) for tiles in planes.values()), default=0) for k in (0, 1)]
    image = [max((size[k] for size in sizes), default=0) for k in (0, 1)]
    each_an_image = len(sizes) >= sum(most.values()) and len({t[2:] for tiles in planes.values() for t in tiles}) == 1
    if plane == tile or any(i > t for i, t in zip(image, tile)) or each_an_image:
        return ""
    pyramid, scenes = any(h["pyramid"] for h in heads), len({dict(part).get(b"S", 0) for part in most})
    ways = ['"Split Scenes (Write files)"'] * (scenes > 1) + ['"Generate Image Pyramid"'] * (not pyramid)
    return (f"Bio-Formats gives an image of {image[0]} x {image[1]} pixels, which is one tile, and leaves the others out: the file holds up to "
            f"{max(most.values())} tiles in a plane, {plane[0]} x {plane[1]} pixels, and "
            + ("an image pyramid that Bio-Formats does not use" if pyramid else "no image pyramid") + ". "
            + (f"In ZEN, run {' or '.join(ways)} on it, and convert the new file instead" if ways else "Export the image from ZEN instead"))
