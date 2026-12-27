# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.qc.guards -- checks that the QC steps run before they write or build on anything.

Purpose
    refuse_inside_repository()
        Every output folder of a QC step must lie outside the code repository (the folder that holds the lmproc
        package), as the main command line (python -m lmproc) already requires for its own outputs. A folder inside
        the repository is refused with ConfigError, which python -m lmproc.qc reports as exit code 2 before anything
        is written.
    intensity_hard_checks()
        intensity-report writes <intensity folder>/qa_checks.json with the hard checks that failed. The steps that
        build on the intensity tables (consolidate, review-select, avg-thumbnails, avg-build) call this function and
        refuse to run (exit code 1, one line) when that record lists a failed hard check. When the record does not
        exist the steps run as before and print that the tables were used without that check.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import json
import os

from lmproc.qc.config import ConfigError


def repository_root() -> str:
    """The folder that contains the lmproc package (the root of the code repository in a clone)."""
    import lmproc
    return os.path.dirname(os.path.dirname(os.path.abspath(lmproc.__file__)))


def refuse_inside_repository(folders: dict) -> None:
    """folders: {argument label: output folder}. Raises ConfigError naming every folder that lies inside the
    code repository; empty or missing values are ignored (the step's own argument checks deal with them)."""
    from lmproc.cli import _inside      # the same test the main command line applies to its output folders
    repo = repository_root()
    bad = [f"{label} ({path})" for label, path in folders.items()
           if isinstance(path, str) and path.strip() and _inside(path, repo)]
    if bad:
        raise ConfigError(f"output folder inside the code repository ({repo}): {'; '.join(bad)}; "
                          "choose a folder outside it")


def pixel_size_for_bar(tif: str, stated) -> float:
    """The pixel size in um that a scale bar of this image may be drawn with. `stated`: pixel_size_um_xyz of table 01
    ('x;y;z') or its first value. ValueError, with the reason, when there is none, when the pixels are not square within
    1 % (a bar would be right in one direction only), when the table and the OME-TIFF differ by more than 1 %, or when an earlier version of
    ImProc wrote the OME-TIFF and nothing has compared its size with the source file since (lmproc.qc.earlier_sizes)."""
    import math
    import tifffile
    from lmproc.qc.earlier_sizes import why_no_bar
    from lmproc.verify import ome_xml_facts
    if why := why_no_bar(tif):
        raise ValueError(why)
    part = [] if stated is None else [p.strip() for p in str(stated).split(";")]
    num = [None if p.lower() in ("", "nan", "none") else float(p) for p in part[:2]]
    x, y = (num + [None, None])[:2]
    with tifffile.TiffFile(tif) as tf:
        xml = tf.ome_metadata
    size = ome_xml_facts(xml)["physical_um"] if xml else {}
    fx, fy = size.get("x"), size.get("y")
    for ax, a, b in (("X", x, fx), ("Y", y, fy)):
        if a is not None and b is not None and not math.isclose(a, b, rel_tol=0.01):
            raise ValueError(f"table 01 gives the pixel size {ax} {a:g} um, the OME-TIFF {b:g} um")
    x, y = fx if x is None else x, fy if y is None else y
    if x is None or not math.isfinite(x) or x <= 0:
        raise ValueError(f"no usable pixel size ({stated})")
    if y is not None and not math.isclose(x, y, rel_tol=0.01):
        raise ValueError(f"the pixels are not square ({x:g} x {y:g} um)")
    return x


def bar_length(width_um: float):
    """The largest round length (um) up to 30 % of the width of the picture; ValueError when none fits."""
    fit = [v for v in (0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000,
                       50000) if v <= 0.3 * width_um]
    if not fit or fit[-1] < 0.1 * width_um:
        raise ValueError(f"no round length suits a picture {width_um:g} um wide")
    return fit[-1]


def intensity_hard_checks(intensity_dir: str):
    """Result of the hard checks of intensity-report for the tables in intensity_dir.

    Returns (refusal, note). refusal is a one-line text when <intensity_dir>/qa_checks.json lists a failed hard
    check, cannot be read, or does not state the result; the calling step prints it and exits with 1. Otherwise
    refusal is None and note says whether the checks passed or the record does not exist."""
    p = os.path.join(intensity_dir, "qa_checks.json")
    if not os.path.exists(p):
        return None, (f"note: intensity-report check record not found ({p}); the intensity tables are used "
                      "without the intensity-report hard checks")
    try:
        with open(p, encoding="utf8") as fh:
            failed = json.load(fh).get("hard_checks_failed")
    except (OSError, ValueError, AttributeError) as e:
        return f"refused: intensity-report check record {p} cannot be read ({type(e).__name__}: {e})", None
    if failed is None:
        return f"refused: intensity-report check record {p} does not state the result of the hard checks", None
    if failed:
        return (f"refused: intensity-report hard checks failed ({', '.join(sorted(failed))}; {p}); "
                "correct the cause and re-run intensity-report before building on these intensity tables"), None
    return None, f"intensity-report hard checks passed ({p})"
