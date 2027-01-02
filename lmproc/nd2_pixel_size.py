# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""The pixel size that a Nikon .nd2 states, read a second time without Bio-Formats (since 1.4.1).

The library nd2 follows the map of the file to the valid metadata. Bio-Formats 8.0.0 searches the file from its beginning instead, and differs in
two cases, seen on public files and on changed copies of them:
  - NIS-Elements leaves the former metadata in a file that it writes again. Bio-Formats takes X from the first entry it finds, which can be the
    former calibration, and Y from the last (seen in a public file: lmproc.pixel_size_corrections);
  - an image that was never calibrated holds the number 1.0 and says that it is not calibrated (bCalibrated is false). Bio-Formats gives 1.0 um.

Usage:   sizes = nd2_pixel_sizes(path, infos)    infos: lmproc.bf.Source.series_info of every series
         one dict per series, as lmproc.verify.check_pixel_size takes it: {"x_um", "y_um", "z_um", "source", "convention",
         "not_checked": {axis: reason}, "no_length": {axis: reason}}
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import math


MICRON = {"micron", "microns", "um", "\u00b5m", "\u03bcm", "\\u00B5m", "\\u00b5m"}       # as ImageJ writes the unit, also with the letter in ASCII


def tiff_pixel_sizes(path: str, infos: list) -> list:
    """The same for a TIFF file with the ending .nd2, as ImageJ saves one (known issue 440): XResolution and YResolution are pixels per unit, `spacing` is the
    distance of two planes, and `unit` is in the text of the first directory. Only micrometres are taken."""
    import tifffile
    out = {"source": "XResolution, YResolution, unit and spacing of an ImageJ TIFF, read with tifffile",
           "convention": "the size of one pixel is 1 / resolution, and the distance of two planes is as the file states it", "no_length": {}}

    def none_read(reason):
        return [{**out, "not_checked": dict.fromkeys("xyz", reason)} for _ in infos]
    try:
        with tifffile.TiffFile(path) as f:
            text = {k: v for k, v in (f.imagej_metadata or {}).items()}
            held = [f.pages[0].tags.get(k) for k in ("XResolution", "YResolution")]
            held = [None if h is None or not all(h.value) else h.value[1] / h.value[0] for h in held]
    except Exception as err:
        return none_read(f"the TIFF file could not be read with tifffile: {type(err).__name__}: {err}".replace(str(path), "the file")[:300])
    if str(text.get("unit")).strip() not in MICRON:
        return none_read(f"a TIFF file with the ending .nd2, and it does not state its size in micrometres (unit {text.get('unit')!r})")
    rows = []
    for info in infos:
        rows.append({**out, "not_checked": {"z": "a single plane"} if info["size_z"] < 2 else {}})
        for ax, value in zip("xyz", [*held, text.get("spacing")]):
            if ax in rows[-1]["not_checked"]:
                continue
            if isinstance(value, (int, float)) and math.isfinite(value) and value > 0:
                rows[-1][f"{ax}_um"] = float(value)
            else:
                rows[-1]["not_checked"][ax] = "the file states no size"
    return rows


def nd2_pixel_sizes(path: str, infos: list) -> list:
    """X and Y: dCalibration (um per pixel), if the file says that it is calibrated. Z: the step of the Z loop. All series of an .nd2 are
    positions of one recording with one calibration."""
    out = {"source": "NIS-Elements metadata (dCalibration, bCalibrated, step of the Z loop) read with nd2",
           "convention": "the size of one pixel, and the distance of two planes, as the file stores them"}

    def none_read(reason):
        return [{**out, "not_checked": dict.fromkeys("xyz", reason), "no_length": {}} for _ in infos]
    from .second_decode import is_tiff
    if is_tiff(path):
        return tiff_pixel_sizes(path, infos)
    try:
        import nd2
        with nd2.ND2File(path) as f:
            legacy = bool(f.is_legacy)
            volume = f.metadata.channels[0].volume
            size = {k: int(v) for k, v in f.sizes.items()}
            steps = [abs(float(loop.parameters.stepUm)) for loop in f.experiment if loop.type == "ZStackLoop"]
    except ImportError:
        return none_read("nd2 is not installed, so the calibration was not read from the file")
    except Exception as err:                       # for example a TIFF with the name .nd2
        return none_read(f"the calibration could not be read with nd2: {type(err).__name__}: {err}".replace(str(path), "the file")[:300])
    rows = []
    for info in infos:
        r = {**out, "not_checked": {}, "no_length": {}}
        rows.append(r)
        if (size.get("X"), size.get("Y")) != (info["size_x"], info["size_y"]):
            r["not_checked"] = dict.fromkeys("xyz", f"nd2 gives an image of {size.get('X')} x {size.get('Y')} pixels, another than this series")
            continue
        for i, ax in enumerate("xy"):
            value, axis = volume.axesCalibration[i], str(volume.axesInterpretation[i])
            if axis != "distance":
                r["no_length"][ax] = f"the axis is {axis}, not a length"
            elif not volume.axesCalibrated[i]:
                r["no_length"][ax] = "the file says that the image is not calibrated (bCalibrated is false)"
            elif not (math.isfinite(value) and value > 0):
                r["not_checked"][ax] = "the file holds no positive calibration"
            else:
                r[f"{ax}_um"] = float(value)
        if info["size_z"] < 2:
            r["not_checked"]["z"] = "a single plane"
        elif size.get("Z", info["size_z"]) != info["size_z"]:
            r["no_length"]["z"] = (f"the file states a stack of {size['Z']} planes and Bio-Formats gives {info['size_z']}: its axes are exchanged, and the planes "
                                   "of this image are not one stack")
        elif legacy or not steps or not (math.isfinite(steps[0]) and steps[0] > 0):
            r["not_checked"]["z"] = "the file states no step of a Z loop"
        else:
            r["z_um"] = steps[0]
    return rows
