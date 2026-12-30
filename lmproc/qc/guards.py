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
        build on the intensity tables (consolidate, review-select, review-sheets, avg-thumbnails, avg-build, avg-summary)
        call this function and refuse to run (exit code 1, one line) when that record lists a failed hard check. Since
        1.4.1 they refuse as well when intensity-metrics recorded a failed comparison (verification_summary.json), and when
        the record of intensity-report was made from other tables than the present ones (SHA-256 in checked_tables). When
        the record does not exist the steps run as before and print that the tables were used without that check.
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
    1 % (a bar would be right in one direction only), when the table and the OME-TIFF differ by more than 1 %, when the OME-TIFF states
    no size (convert leaves out one that is no length, and `render` draws no bar either: the number in the table is then one that nothing
    confirms), or when an earlier version of ImProc wrote the OME-TIFF and nothing has compared its size with the source file since
    (lmproc.qc.earlier_sizes)."""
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
    if fx is None and x is not None:
        raise ValueError(f"the OME-TIFF states no pixel size, so nothing confirms the {x:g} um of table 01")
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


CHECKED_TABLES = ("intensity_flags.csv", "per_image_channel_metrics.csv")    # their SHA-256 goes into qa_checks.json


def metrics_not_verified(intensity_dir: str):
    """What the comparison of intensity-metrics with the tables of lmproc found wrong (verification_summary.json), in words,
    or None: nothing, or no such file. The step that found it ended with exit code 1."""
    p = os.path.join(intensity_dir, "verification_summary.json")
    if not os.path.exists(p):
        return None
    try:
        with open(p, encoding="utf8") as fh:
            v = json.load(fh)
        found = [f"{v[k]} {what}" for k, what in (("n_errors", "item(s) failed"), ("n_mismatch", "statistic(s) differ from lmproc")) if v.get(k)]
        if v.get("other_status"):
            found.append(f"rows not compared {v['other_status']}")
        if v.get("items_not_compared") or v.get("n_items_compared") != v.get("n_items_done"):
            found.append("item(s) of which nothing was compared")
    except (OSError, ValueError, AttributeError, TypeError) as e:
        return f"{p} cannot be read ({type(e).__name__}: {e})"
    return f"{'; '.join(found)} ({p})" if found else None


def intensity_hard_checks(intensity_dir: str):
    """Result of the hard checks of intensity-report for the tables in intensity_dir.

    Returns (refusal, note). refusal is a one-line text when <intensity_dir>/qa_checks.json lists a failed hard
    check, cannot be read, does not state the result or was made from other tables, or when intensity-metrics recorded a
    failed comparison; the calling step prints it and exits with 1. Otherwise
    refusal is None and note says whether the checks passed or the record does not exist."""
    p = os.path.join(intensity_dir, "qa_checks.json")
    wrong = metrics_not_verified(intensity_dir)
    if wrong and not os.path.exists(p):
        return (f"refused: the check of the measurements by intensity-metrics failed: {wrong}; correct the cause and run "
                "intensity-metrics and the steps after it again"), None
    if not os.path.exists(p):
        return None, (f"note: intensity-report check record not found ({p}); the intensity tables are used "
                      "without the intensity-report hard checks")
    try:
        with open(p, encoding="utf8") as fh:
            record = json.load(fh)
        failed, checked = record.get("hard_checks_failed"), record.get("checked_tables")
    except (OSError, ValueError, AttributeError) as e:
        return f"refused: intensity-report check record {p} cannot be read ({type(e).__name__}: {e})", None
    if failed is None:
        return f"refused: intensity-report check record {p} does not state the result of the hard checks", None
    if failed:
        return (f"refused: intensity-report hard checks failed ({', '.join(sorted(failed))}; {p}); "
                "correct the cause and re-run intensity-report before building on these intensity tables"), None
    if wrong:                                       # the record that says "passed" is one of earlier tables
        return (f"refused: the check of the measurements by intensity-metrics failed: {wrong}; correct the cause and run "
                "intensity-metrics and the steps after it again"), None
    if not isinstance(checked, dict):               # written by 1.4.0 or earlier
        return None, (f"intensity-report hard checks passed ({p}); this record does not say which tables were checked: run "
                      "intensity-report again if intensity-metrics or intensity-flags has run since")
    from improc.provenance import file_sha256
    other = [n for n, sha in checked.items() if not os.path.exists(os.path.join(intensity_dir, n))
             or file_sha256(os.path.join(intensity_dir, n)) != sha]
    if other:
        return (f"refused: {', '.join(other)} changed after intensity-report checked it ({p}): run intensity-report again"), None
    return None, f"intensity-report hard checks passed ({p})"
