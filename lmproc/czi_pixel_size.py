# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""The pixel size of a Zeiss .czi, which Bio-Formats gives to some images wrongly.

A .czi states one pixel size (Metadata/Scaling/Items/Distance, in metres). It holds for every scene that is stored in its own size, however
large the scene is. Three things go wrong:
  - Bio-Formats 9.0.0 (no release from 8.0.0 to 8.5.0) makes it larger for the smaller copies of an image (pyramid). For that,
    ZeissCZIReader.translateScaling multiplies it by (size of the scene that it takes for the full image / size of this scene). For every
    scene after the first one with smaller copies, that is this first one, when they all have copies; else it can be another one. Before it,
    and without smaller copies, a scene that is much narrower than the one before it is taken for a copy. Series 0 keeps the stated value.
  - Every release gives the pixel size of the scan to the pictures of the label and of the whole slide too. They were taken by another camera, and
    their pixels are much larger.
  - Every release gives the stated size to the calculated image of a localization microscope (PALM). Such an image covers, for example, 256 x 256
    pixels of the camera, for which the file states the size, and is stored with 2560 x 2560 pixels, so a pixel of it is 10 times smaller.
    Bio-Formats gives an image the stored size only when the file says PALM and has at most two images and two blocks (`stored_sizes`);
    otherwise an image has the size in camera pixels, for which the stated pixel size is right, but its rows are displaced, because the tile is
    read as if it were stored in that size: lmproc.czi_tiles.stored_in_another_size refuses such a file (known issue 175).
Every scale bar, and every length that somebody measures on the OME-TIFF, goes by this number (KNOWN_ISSUES 126 to 128).

Usage:   sizes = CziPixelSizes(source)   source: an open lmproc.bf.Source; it is called there, before any step reads the metadata, and corrects it
         sizes.changes                   {series: {OME field: what was changed}}, for `metadata_corrections.csv`
         sizes.removed                   {series: {"x": micrometres, ...}}: what Bio-Formats gave an image that has no pixel size here
         sizes.vendor(series)            for the check of the pixel size (lmproc.verify.check_pixel_size), read here without Bio-Formats
"""
from __future__ import annotations

import os
import struct
import xml.etree.ElementTree as ET

from .czi_names import is_czi, metadata_xml, read_heads

REMOVED = "Pixels.PhysicalSize(removed)"
PICTURE = "a picture of the label or of the whole slide, to which Bio-Formats gives the pixel size of the scan"
UNKNOWN = ("the file is of a localization microscope (PALM), whose images can be stored enlarged, and the list of its tiles does not tell by how "
           "much this one is, so the size of its pixels is not known")


class CziPixelSizes:
    def __init__(self, src):
        """Give every scene the pixel size of series 0, times size / stored size, and the pictures of the label and the slide none."""
        from .bf import length_um
        m, self.path, self.stated, self.scale = src.meta, str(src.path), None, {}
        self.changes, self.removed, self.none = {}, {}, {}                      # none: {series: why the image has no pixel size}
        src.reader.setSeries(0)
        tiles = stored_sizes(self.path, [p for p in src.used_files() if is_czi(p)] or [self.path], int(src.reader.getImageCount()))
        first = {ax: getattr(m, f"getPixelsPhysicalSize{ax}")(0) for ax in "XY"}
        for s in range(src.series_count):
            src.reader.setSeries(s)
            width, height = int(src.reader.getSizeX()), int(src.reader.getSizeY())
            picture = bool(src.reader.isThumbnailSeries())
            self.scale[s] = scale_of(tiles, width, height)
            if picture or not self.scale[s]:
                self.none[s] = PICTURE if picture else UNKNOWN
                sizes = {ax: getattr(m, f"getPixelsPhysicalSize{ax}")(s) for ax in ("XYZ" if picture else "XY")}
                self.removed[s] = {ax.lower(): length_um(v) for ax, v in sizes.items() if v is not None}
                for ax in sizes:
                    getattr(m, f"setPixelsPhysicalSize{ax}")(None, s)
                if self.removed[s]:
                    self.changes[s] = {REMOVED: self.none[s]}
                continue
            for ax, by, stored in zip("XY", self.scale[s], (width, height)):
                was, right = getattr(m, f"getPixelsPhysicalSize{ax}")(s), times(first[ax], by)
                was_um, now_um = length_um(was), length_um(right)
                if None not in (was_um, now_um) and was_um != now_um:
                    getattr(m, f"setPixelsPhysicalSize{ax}")(right, s)
                    why = (f"the image is stored enlarged: {round(stored * by)} pixels as {stored}" if by != 1 else
                           "Bio-Formats scales it by the size of another scene")
                    self.changes.setdefault(s, {})[f"Pixels.PhysicalSize{ax}(corrected)"] = f"{was_um} -> {now_um} um ({why})"
        src.reader.setSeries(0)

    def vendor(self, series: int) -> dict:
        """The pixel size that the file states for this image, as lmproc.verify.check_pixel_size takes it. "no_length": {axis: reason} for an
        image that has no pixel size here."""
        self.stated = self.stated or stated(self.path)
        out = dict(self.stated)
        if series in self.none:                                    # a picture has no pixel size at all; else the distance of the planes is known
            axes = "xyz" if self.none[series] == PICTURE else "xy"
            out["no_length"] = dict.fromkeys(axes, self.none[series])
            out["not_checked"] = out["not_checked"] | out["no_length"]
            return {k: v for k, v in out.items() if k not in [f"{ax}_um" for ax in axes]}
        for ax, by in zip("xy", self.scale[series]):
            if f"{ax}_um" in out:
                out[f"{ax}_um"] *= by
        return out


def says_palm(xml: str) -> bool:
    """What ZeissCZIReader.checkPALM of Bio-Formats looks for in the metadata: a tag of the LSM software, or the setting of the first track."""
    try:
        at = ET.fromstring(xml.strip("\ufeff\0 \r\n"))
    except ET.ParseError:
        return "palm" in xml.lower()                               # Bio-Formats repairs some texts before it reads them
    if any(tag.get("Name", "").lower().startswith("palm") for custom in list(at.iter("CustomAttributes"))[:1] for tag in custom.iter("LsmTag")):
        return True
    for name in ("Experiment", "ExperimentBlocks", "AcquisitionBlock", "MultiTrackSetup", "TrackSetup", "PalmSlider"):
        at = next(at.iter(name), None)
        if at is None:
            return False
    return (at.text or "").lower() == "true"


def stored_sizes(path: str, paths: list, images: int):
    """{(width, height, stored width, stored height)} of the tiles where Bio-Formats gives an image its stored size: `path` says PALM, its first
    series has at most two images, and all files of the recording (paths) together have at most two blocks. Else an empty set. None: `path` says
    PALM, but the list of the blocks cannot be read."""
    try:
        with open(path, "rb") as f:
            xml = metadata_xml(f, struct.unpack_from("<q", f.read(32 + 80), 32 + 60)[0], os.path.getsize(path))
    except (OSError, struct.error):
        return set()
    if images > 2 or not says_palm(xml):
        return set()
    try:
        heads = [read_heads(p) for p in paths]
    except (OSError, ValueError, struct.error):
        return None
    return set() if sum(h["blocks"] for h in heads) > 2 else set().union(*(h["stored"] for h in heads))


def scale_of(tiles, width: int, height: int):
    """(size / stored size) in X and Y of an image: of the tiles that are stored with its size; 1 when it has the size of a tile that is not, and
    in every file but those of `stored_sizes`. None: the tiles do not tell."""
    if tiles is None:
        return None
    by = {(w / sw, h / sh) for w, h, sw, sh in tiles if (sw, sh) == (width, height)}
    if not by and (not tiles or (width, height) in {t[:2] for t in tiles}):
        by = {(1.0, 1.0)}
    return by.pop() if len(by) == 1 else None


def times(length, by: float):
    """An ome.units Length, times a number."""
    if length is None or by == 1:
        return length
    from java.lang import Double
    from ome.units.quantity import Length
    return Length(Double(length.value().doubleValue() * by), length.unit())


def stated(path: str) -> dict:
    """The pixel size that the file states, as lmproc.verify.check_pixel_size takes it."""
    out = {"source": "Zeiss metadata, Scaling/Items/Distance (metres)",
           "convention": "the size of one pixel, as the entry stores it; for an image that is stored enlarged, times size / stored size",
           "not_checked": {}}
    try:
        with open(path, "rb") as f:
            at = struct.unpack_from("<q", f.read(32 + 80), 32 + 60)[0]
            xml = metadata_xml(f, at, os.path.getsize(path))
        distances = ET.fromstring(xml.strip("\ufeff\0 \r\n")).iterfind("Metadata/Scaling/Items/Distance")
        found = {d.get("Id"): float(d.findtext("Value") or 0) for d in distances}
    except (OSError, ValueError, struct.error, ET.ParseError) as e:
        return {**out, "not_checked": dict.fromkeys("xyz", f"the metadata of the file could not be read: {type(e).__name__}: {e}"[:200])}
    for ax in "xyz":
        if found.get(ax.upper(), 0) > 0:
            out[f"{ax}_um"] = found[ax.upper()] * 1e6
        else:
            out["not_checked"][ax] = "the file states no size for this axis"
    return out
