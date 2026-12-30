# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.qc.earlier_sizes -- no scale bar from a pixel size that an earlier version of ImProc compared with nothing.

Purpose
    Up to 1.4.0, `convert` compared the pixel size of some formats only with the one that the source file states, and wrote some wrong ones
    with the status "ok" (KNOWN_ISSUES 5, 127, 128 and others). The QC steps take the pixel size from the OME-TIFF and from table 01, and
    both hold the same wrong number then. Since 1.4.1 `catalog` reads the stated size and `convert` compares it, also for images that an
    earlier version converted: only then the size of such an image is used for a scale bar here.

How it is asked
    conversion record beside the OME-TIFF (<output_root>/<folder>/meta/<image>.conversion.json)
        none                                    not an image of LmProc: the table and the file are compared, as before
        written by 1.4.1 or later               convert compared the size when it wrote it
        written by an earlier version           the catalogue decides: the row of this image in catalog_series.csv must be of 1.4.1 or
                                                later, and must not name another size (lmproc.convert.recorded_conversion)
    The catalogue is looked for in <output_root>/_pipeline/ and in the other folders directly in <output_root>, else in the folder given
    with --work-dir. An archive that was copied to another place has no such row for its images: run `catalog` there.

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import json
import os
import re

SIZE_ASKED = "pixel_size_for_bar"   # in made_from of a thumbnail whose pixel size guards.pixel_size_for_bar of 1.4.1 or later gave
WORK_DIRS: list = []                # --work-dir of the step that runs: where catalog_series.csv is, when it is not in output_root
_rows: dict = {}                    # catalogue read -> {output file: row}


def _catalogue(path: str) -> dict:
    """{path_key(out_tif): row} of the series of one catalog_series.csv that 1.4.1 or later wrote; read once."""
    from lmproc.convert import of_an_earlier_catalogue, path_key
    from lmproc.report import read_catalog_csv
    key = (path, os.stat(path).st_mtime_ns)
    if key not in _rows:
        try:
            rows = read_catalog_csv(path).to_dict("records")
        except (OSError, ValueError):                       # empty, or no table
            rows = []
        _rows[key] = {path_key(r["out_tif"]): r for r in rows if isinstance(r.get("out_tif"), str) and not of_an_earlier_catalogue(r)}
    return _rows[key]


def catalogue_row(tif: str) -> dict | None:
    """The row of this OME-TIFF in a catalogue of 1.4.1 or later, or None."""
    from lmproc.convert import path_key
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(tif))))
    inside = sorted(e.path for e in os.scandir(root) if e.is_dir()) if os.path.isdir(root) else []
    for folder in dict.fromkeys([*WORK_DIRS, os.path.join(root, "_pipeline"), *inside]):
        path = os.path.join(folder, "catalog_series.csv")
        if os.path.isfile(path) and (row := _catalogue(path).get(path_key(tif))):
            return row
    return None


def thumbnail_size(z) -> float:
    """um per pixel of an open thumbnail of avg-thumbnails, for a scale bar. NaN, so no bar, for one of 1.4.0 or before: its size can be a wrong
    one. avg-thumbnails makes such a thumbnail again."""
    try:
        asked = SIZE_ASKED in json.loads(str(z["made_from"]))
    except (KeyError, ValueError, TypeError):
        asked = False
    return float(z["um_per_px"]) if asked else float("nan")


def thumbnail_without_size(z) -> str:
    """Why thumbnail_size() gives NaN for an open thumbnail, in words."""
    try:
        asked = SIZE_ASKED in json.loads(str(z["made_from"]))
    except (KeyError, ValueError, TypeError):
        asked = False
    return ("avg-thumbnails had no pixel size that it could use (the reason is in averages/_thumbs/_log.csv, column no_scale_bar)" if asked else
            "its thumbnail was made by 1.4.0 or earlier, which did not compare the pixel size: run avg-thumbnails")


def why_no_bar(tif: str) -> str:
    """Why the pixel size of this OME-TIFF must not be used for a scale bar, or "" when nothing speaks against it."""
    from lmproc.convert import SIZES_COMPARED_SINCE, pixel_size_wrong, recorded_conversion
    status, rec = recorded_conversion(dict(out_tif=tif, out_base=os.path.basename(tif).removesuffix(".ome.tif")))
    if status is None:
        return ""
    if status != "ok":
        return f"its conversion record has the status {status}: run convert"
    version = str((rec.get("versions") or {}).get("lmproc") or "")
    if tuple(int(n) for n in re.findall(r"\d+", version)[:3]) >= SIZES_COMPARED_SINCE:
        return ""
    row = catalogue_row(tif)
    if row is None:
        return f"ImProc {version or 'of an earlier version'} did not compare this pixel size: run all steps of this version first"
    wrong = pixel_size_wrong(row)
    if wrong:
        return f"{wrong}: run convert"
    status = recorded_conversion(row)[0]
    return "" if status == "ok" else f"its conversion has the status {status}: run convert"
