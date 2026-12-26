"""Zeiss .czi mosaics of which Bio-Formats gives one tile only.

Bio-Formats (8.0.0 to 9.0.0, ZeissCZIReader) gives some recordings with several tiles in a plane the size of one tile, and drops the other tiles
without a message. This happens in a mosaic whose tiles have no number (axis M), and when it finds no smaller copies of the image (pyramid) in the
file and
  - there are as many scenes as tiles in a scene: 2 scenes of 2 tiles, 4 of 4, 9 of 9 (assignPlaneIndices takes the scenes for the tiles). The
    image of the first scene is then the last tile of the last scene, and the other images are black;
  - the numbers of its Z planes or channels do not begin at 0 or have gaps, and there are as many tiles as Bio-Formats counts planes; or
  - the tiles are not all of one size, and the first tile is stored last in the file (one of 805 public files).
Every later check compares with this reading. So Source refuses such a file.

Usage:   reason = tiles_left_out(path, used, sizes)      used: Source.used_files(); sizes: [(width, height)] of each image that Bio-Formats
                                                         gives, without the pictures of the label and of the whole slide
Returns: "" when an image is larger than one tile, or when no plane has several tiles; else what is wrong and what to do.

The rule goes by the result and not by the cause: a plane of the file is larger than its largest tile, but no image of Bio-Formats is. One
exception is right: with several acquisitions or angles, Bio-Formats can give each tile as an image of its own, when all tiles have one size.
Not seen: a file whose list of blocks is not there or not whole (a recording that broke off); scenes of one tile each whose tiles are numbered
on from scene to scene; a tile that the file lists as being in another file of the recording, when that file is not there (the second decoder names
it in a WARNING); several acquisitions or angles with two pixel types; smaller copies that the file does not mark as such; and a scene
whose image has the right size and is black or moved, because Bio-Formats took the corner of another scene for its own (KNOWN_ISSUES 110).
"""
from __future__ import annotations

import struct

from .czi_names import is_czi, read_heads

PICTURES = "label image", "macro image"                            # the names that Bio-Formats gives the pictures of the label and of the whole slide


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
