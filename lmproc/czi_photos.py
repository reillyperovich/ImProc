# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""The photos of the label and of the whole slide in a Zeiss .czi, of which Bio-Formats can give a part only.

A slide scanner stores such a photo as a small .czi of its own in an attachment ("Label", "SlidePreview"). Bio-Formats (8.0.0 to 9.0.0,
ZeissCZIReader.readAttachments) opens it as any .czi, and takes the first plane of its first image. When the photo is made of several tiles,
two things can happen without a message (KNOWN_ISSUES 157):
  - the image is one part of the photo: 422 of 2,900 columns in a public file. No image is made of such a photo;
  - there is no image of the photo at all, because Bio-Formats takes the tiles for time points. `catalog` says so.

Usage:   photos(path)                       {"label image": Photo, "macro image": Photo}: the photos that the file holds, by the names that
                                            Bio-Formats gives their images
         cut_photo(path, info)              why the image `info` (name, size_x, size_y, image_count) is not the whole photo, or "". Raises
                                            OSError when the file cannot be read
         photos_not_given(path, names)      [text, ...]: the photos of the file of which Bio-Formats gives no image; names: of all its images
The sizes are compared, not the pixels.

Format: the head of the file gives the place of ZISRAWATTDIR, the list of the attachments (128 bytes each: place, type, name). An attachment
(ZISRAWATTACH) begins with its size, and its content follows after 256 bytes.
"""
from __future__ import annotations

import os
import struct
from collections import namedtuple

from .czi_names import read_heads
from .czi_tiles import PICTURES

NAMES = dict(zip(("Label", "SlidePreview"), PICTURES))             # the name of the attachment: that of the image in Bio-Formats
WHAT = dict(zip(PICTURES, ("the photo of the label", "the photo of the whole slide")))
Photo = namedtuple("Photo", "width height tiles planes problem")   # of the whole photo; problem: why its size is not known, else ""


def attachments(path: str) -> dict:
    """{name of the image: the bytes of the attachment} of the photos, the first one of each name, as Bio-Formats takes them."""
    size, found = os.path.getsize(path), {}
    with open(path, "rb") as f:
        head = f.read(32 + 80)
        at = struct.unpack_from("<q", head, 32 + 72)[0] if head.startswith(b"ZISRAWFILE") and len(head) == 112 else 0
        if not 0 < at < size:                                      # no attachments
            return {}
        f.seek(at)
        head = f.read(32 + 256)
        if not head.startswith(b"ZISRAWATTDIR") or len(head) < 288:
            raise ValueError("the list of its attachments is not whole")
        entries = [f.read(128) for _ in range(min(struct.unpack_from("<i", head, 32)[0], (size - at) // 128))]
        places = sorted((struct.unpack_from("<q", e, 12)[0], e[48:].split(b"\0")[0].decode("utf-8", "replace").strip()) for e in entries if len(e) == 128)
        for at, name in places:
            if name in NAMES and NAMES[name] not in found and 0 < at < size:
                f.seek(at + 32)
                found[NAMES[name]] = struct.unpack("<i", f.read(4))[0], at + 32 + 256
        out = {}
        for name, (n, at) in found.items():
            f.seek(at)
            out[name] = f.read(max(0, min(n, size - at)))
    return out


def photos(path: str) -> dict:
    """See the head of this module."""
    out = {}
    for name, content in attachments(path).items():
        try:
            planes = read_heads(content)["tiles"]
            tiles = {t for plane in planes.values() for t in plane}
            width, height = (max(t[k] + t[k + 2] for t in tiles) - min(t[k] for t in tiles) for k in (0, 1))
            out[name] = Photo(width, height, len(tiles), len(planes), "")
        except (ValueError, struct.error) as e:
            out[name] = Photo(0, 0, 0, 0, f"{type(e).__name__}: {e}"[:200])
    return out


def cut_photo(path: str, info: dict) -> str:
    """See the head of this module. "" for every image that is no photo of a .czi."""
    if info.get("name") not in PICTURES or not str(path).lower().endswith(".czi"):
        return ""
    what = WHAT[info["name"]]
    try:
        photo = photos(path).get(info["name"])
    except (ValueError, struct.error) as e:
        photo = Photo(0, 0, 0, 0, f"{type(e).__name__}: {e}"[:200])
    if photo is None or photo.problem:
        why = photo.problem if photo else "it is not in the list of the attachments"
        return f"nothing shows that Bio-Formats gives {what} whole: its size in the file cannot be read ({why})"
    width, height, images = (int(info[k]) for k in ("size_x", "size_y", "image_count"))
    if (width, height) != (photo.width, photo.height):
        given = "a part of {} only" if width < photo.width or height < photo.height else "{} with a border that is not in the file"
        return (f"Bio-Formats gives {given.format(what)}: {width} x {height} pixels. The file holds {photo.width} x {photo.height} pixels in "
                f"{photo.tiles} tile(s)")
    if images > 1 or photo.planes > 1:                             # channels, or scenes that lie over each other
        return f"the file holds {photo.planes} planes of {what}, and Bio-Formats gives the first one only" + f", {images} times" * (images > 1)
    return ""


def photos_not_given(path: str, names) -> list:
    """See the head of this module."""
    try:
        found = photos(path)
    except (OSError, ValueError, struct.error):
        return []                                                  # nothing is known of its photos
    return [f"the file holds {WHAT[name]}" + (f" ({p.width} x {p.height} pixels)" if not p.problem else "")
            + ", of which Bio-Formats gives no image, so there is none in the output" for name, p in found.items() if name not in names]
