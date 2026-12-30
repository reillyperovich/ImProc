# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""The pixel size of an Imaris .ims and of a Nikon .nd2, put right where Bio-Formats gives another one than the file states (since 1.4.1).

  - .ims, smaller resolution levels: Imaris makes a level from the means of 2 pixels and leaves an odd last one out, so a pixel of level k is
    2^k times as large as one of the full image. Bio-Formats 8.0.0 divides the length of the full image by the number of pixels of the level, or takes
    the size of the full image for every level. The first is up to 1.5 % too large in X and Y, and more for few pixels.
  - .ims of Andor Fusion (Dragonfly), distance of the planes: the two ends in Z that the file states are the first and the last focus position. For
    51 planes they are 50 steps apart; Bio-Formats divides by 51. The settings in the same file state the step (lmproc.verify.ims_extent, "z_step").
  - .ims that Imaris made from a Zeiss .lsm: Bio-Formats takes the size of the recording block, which has three decimals (0.143 for 0.14282 um).
  - .nd2: a file that NIS-Elements wrote again can hold a former calibration. Bio-Formats takes X from it and Y from the valid one.

Nothing is guessed: a size is put in only where two places of the file agree on it, and every other difference is left to the check of the pixel size
(lmproc.verify.check_pixel_size), which refuses the image.

Usage:   changes = correct_pixel_sizes(source)   source: an open lmproc.bf.Source; it is called there, before any step reads the metadata, and corrects it
         {series: {OME field: "before -> after um (why)"}}, for `metadata_corrections.csv`
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import os

OTHER_PIXELS = "the image has another number of pixels"   # lmproc.catalog.ims_pixel_size says it, and the record of a failed conversion (lmproc.convert.record_error)
SAME = 1e-9                                        # relative: two numbers that were stored as the same one


def halvings(full: int, level: int):
    """How many times `full` pixels were halved, an odd last one left out, to give `level` pixels; None: they were not."""
    k = 0
    while full >> k > level:
        k += 1
    return k if full >> k == level else None


def ims_full_size(extent: dict, ax: str, pixels: int):
    """The pixel size in um of the full image of an .ims that the file states for this axis, or None: the length / the number of pixels that the
    file states with it (`pixels`, the number of Bio-Formats, where it states none), or the step of Andor Fusion in Z."""
    if ax == "z" and extent.get("z_step"):
        return extent["z_step"]
    return extent[ax] / ((extent.get("pixels") or {}).get(ax) or pixels) if extent.get(ax) else None


def ims_level_halvings(extent: dict, first: dict, info: dict, ax: str):
    """halvings() of the full image to this series; None also for a level of one pixel, which says nothing about its size."""
    n = info[f"size_{ax}"]
    return (halvings((extent.get("pixels") or {}).get(ax) or first[f"size_{ax}"], n) if n > 1 else None) if info["series"] else 0


def _is_rounded(um: float, text, exact: float) -> bool:
    """Is `um` this text (three decimals in the recording block of a Zeiss LSM), and `exact` the same size with more digits?"""
    try:
        half = 0.5 * 10.0 ** -len(text.strip().partition(".")[2])
        return abs(float(text) - um) <= SAME * um and abs(exact - um) <= half * (1 + SAME)
    except (AttributeError, ValueError):
        return False


def of_ims(infos: list, extent: dict) -> dict:
    """{series: {axis: (um, why)}} for an .ims. infos: lmproc.bf.Source.series_info of every series; extent: lmproc.verify.ims_extent."""
    from .verify import relative_difference
    full, out = infos[0], {}
    for ax in "xyz":
        size, stated = full.get(f"physical_size_{ax}_um"), ims_full_size(extent, ax, full[f"size_{ax}"])
        if not size:
            continue
        if stated and relative_difference(size, stated) > SAME:
            if ax == "z" and extent.get("z_step"):
                out[0] = {**out.get(0, {}), ax: (stated, "the step of the planes that the settings of Andor Fusion state; the length in Z that the file states is that "
                                                         "of one step less than its number of planes, and Bio-Formats divides it by that number")}
            elif _is_rounded(size, (extent.get("rounded") or {}).get(ax), stated):
                out[0] = {**out.get(0, {}), ax: (stated, "the length of the image / its number of pixels; Bio-Formats takes the rounded size of the Zeiss recording")}
        if stated and relative_difference(size, stated) <= 0.005:                  # the two agree but for digits: the size with all of them
            size = stated
        elif 0 in out and ax in out[0]:
            size = stated
        for info in infos[1:]:
            was, k = info.get(f"physical_size_{ax}_um"), ims_level_halvings(extent, full, info, ax)
            if was and k is not None and relative_difference(was, size * 2 ** k) > SAME:
                out.setdefault(info["series"], {})[ax] = (size * 2 ** k, f"a smaller copy of the full image: {2 ** k} x its pixel size")
    return out


def of_nd2(infos: list, stated: list) -> dict:
    """{series: {axis: (um, why)}} for an .nd2. stated: lmproc.nd2_pixel_size.nd2_pixel_sizes. Only X, and only where Bio-Formats itself reads the
    stated value for Y."""
    from .verify import relative_difference
    out = {}
    for info, v in zip(infos, stated):
        x, y, right = info.get("physical_size_x_um"), info.get("physical_size_y_um"), v.get("x_um")
        if None not in (x, y, right, v.get("y_um")) and max(relative_difference(y, right), relative_difference(y, v["y_um"])) <= SAME \
                and relative_difference(x, right) > SAME:
            out[info["series"]] = {"x": (right, "Bio-Formats reads a former calibration that NIS-Elements left in the file")}
    return out


def correct_pixel_sizes(src) -> dict:
    """Put the pixel sizes of an open .ims or .nd2 right in the metadata that every step reads; what was changed."""
    ext, path = os.path.splitext(str(src.path))[1].lower(), str(src.path)
    if ext not in (".ims", ".nd2"):
        return {}
    infos = [src.series_info(s) for s in range(src.series_count)]
    if ext == ".ims":
        from .verify import ims_extent
        right = of_ims(infos, ims_extent(path))
    else:
        from .nd2_pixel_size import nd2_pixel_sizes
        from .second_decode import is_tiff
        # a TIFF file with this ending holds no former calibration of NIS-Elements: a difference there is reported, not corrected
        right = {} if is_tiff(path) else of_nd2(infos, nd2_pixel_sizes(path, infos))
    src.reader.setSeries(0)
    if not right:
        return {}
    from java.lang import Double
    from ome.units import UNITS
    from ome.units.quantity import Length
    changes = {}
    for s, axes in right.items():
        for ax, (um, why) in axes.items():
            getattr(src.meta, f"setPixelsPhysicalSize{ax.upper()}")(Length(Double(float(um)), UNITS.MICROMETER), s)
            changes.setdefault(s, {})[f"Pixels.PhysicalSize{ax.upper()}(corrected)"] = f"{infos[s][f'physical_size_{ax}_um']} -> {um} um ({why})"
    return changes
