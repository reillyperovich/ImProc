# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.tools.pixel_size_agreement -- measure how far the Bio-Formats pixel size and the vendor value differ.

Purpose
    The measurement behind the tolerance of the independent pixel-size check of `convert`
    (lmproc.verify.check_pixel_size, since 1.2.0). For every series of one or more
    catalogues, the X and Y pixel size that Bio-Formats gave (columns physical_size_x_um, physical_size_y_um) is
    compared with the vendor value that the catalogue read without Bio-Formats' pixel-size code (enrich column,
    key vendor_pixel_size), with the comparison that `convert` runs. Nothing is converted and no image is read:
    only the catalogue tables. Run `python -m lmproc --config <run config> --steps catalog` first.

How to run (repository root, conda env lmproc or emproc; needs no Java)
    python -m lmproc.tools.pixel_size_agreement --catalog <work_dir>/catalog_series.csv [--catalog ...]
        --out <folder outside the repository> [--tolerances 1e-12,1e-9,1e-6,1e-4,1e-3] [--print-values]

Outputs (in --out; an earlier output of the same name is moved to _superseded/, never overwritten)
    pixel_size_agreement.csv           one row per series: path, series, name, format, action, series_class,
                                       outcome at the format's tolerance, Y dimension used, and per axis X and Y
                                       both values, the relative difference, the outcome and the reason. It names
                                       the files: keep it with the data.
    pixel_size_agreement_summary.json  per format and group ("to convert": action convert; "not converted": every
                                       other action): series, series with at least one axis compared, outcome
                                       counts at the format's tolerance, the largest relative difference, and for
                                       each tolerance of --tolerances the number of series with an axis above it.
                                       No path, file name, image name or value of a pixel size.
    printed                            the summary without values (format, group, counts, and for each tolerance
                                       whether every series compared stays within it); --print-values adds the
                                       largest relative difference. Written so that a run on data that must stay
                                       private can be reported by its printed lines alone.
Exit code 0 = no series to convert is a mismatch at its format's tolerance; 1 = at least one is, or no series to
    convert has an axis compared (NOT VERIFIED: nothing was measured); 2 = wrong command line, a catalogue that
    cannot be read or lacks a column, --out inside the code repository, or a value of IMPROC_IDENTICAL_BYTES
    other than 1, 0 or empty. --identical-bytes is accepted, as on every command line of the toolkit, and
    changes nothing here (no record is embedded in the tables).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import json
import math
import os
import sys

import pandas as pd

from improc import provenance as _prov
from lmproc import verify as V

DEFAULT_TOLERANCES = (1e-12, 1e-9, 1e-6, 1e-4, 1e-3)
NEEDED = ("path", "series", "ext", "action", "enrich", "physical_size_x_um", "physical_size_y_um")
AXES = ("x", "y")


def _num(v):
    """A catalogue cell as float or None (empty, NaN or not a number)."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def _vendor(cell):
    """enrich["vendor_pixel_size"] of a catalogue cell (JSON text), or None."""
    try:
        e = json.loads(cell) if isinstance(cell, str) and cell.strip() else {}
    except ValueError:
        return None
    v = e.get("vendor_pixel_size") if isinstance(e, dict) else None
    return v if isinstance(v, dict) else None


def measure(cat: pd.DataFrame) -> pd.DataFrame:
    """One row per catalogue series with the comparison of lmproc.verify.check_pixel_size at the format's
    tolerance (X and Y; the Z of an .ims or a .czi, which `convert` compares too, is left out here)."""
    rows = []
    for r in cat.itertuples(index=False):
        ext = str(r.ext).lower() if isinstance(r.ext, str) else ""
        info = {f"physical_size_{a}_um": _num(getattr(r, f"physical_size_{a}_um")) for a in AXES}
        info["physical_size_z_um"] = None
        chk = V.check_pixel_size(info, _vendor(r.enrich), ext)
        axes = {a: chk["axes"][a] for a in AXES}
        compared = [a for a in AXES if axes[a]["relative_difference"] is not None]
        row = {"path": r.path, "series": r.series, "name": getattr(r, "name", ""), "format": ext,
               "action": r.action, "series_class": getattr(r, "series_class", ""),
               "group": "to convert" if r.action == "convert" else "not converted",
               "outcome": "mismatch" if any(axes[a]["outcome"] == "mismatch" for a in AXES)
               else ("ok" if compared else "not_checked"),
               "tolerance_relative": chk["tolerance_relative"], "y_dimension": chk.get("y_dimension") or "",
               "max_relative_difference": max((axes[a]["relative_difference"] for a in compared), default=None)}
        for a in AXES:
            for k in ("bioformats_um", "vendor_um", "relative_difference", "outcome", "reason"):
                row[f"{a}_{k}"] = axes[a][k]
        rows.append(row)
    return pd.DataFrame(rows)


def summarise(df: pd.DataFrame, tolerances) -> list:
    """Per format and group: counts, the largest relative difference and, per tolerance, the series above it.
    Holds no path, name or pixel size."""
    out = []
    for (fmt, group), g in df.groupby(["format", "group"], sort=True):
        comp = g[g.max_relative_difference.notna()]
        mx = float(comp.max_relative_difference.max()) if len(comp) else None
        out.append({
            "format": fmt, "group": group, "series": int(len(g)), "series_compared": int(len(comp)),
            "outcomes_at_format_tolerance": {k: int(v) for k, v in g.outcome.value_counts().sort_index().items()},
            "format_tolerance": float(g.tolerance_relative.iloc[0]),
            "max_relative_difference": mx,
            "series_above": {f"{t:g}": int((comp.max_relative_difference > t).sum()) for t in tolerances},
        })
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m lmproc.tools.pixel_size_agreement",
                                 description="Relative difference of the Bio-Formats and the vendor pixel size, "
                                             "per series of a catalogue (no conversion, no Java).")
    ap.add_argument("--catalog", required=True, action="append", help="<work_dir>/catalog_series.csv (repeatable)")
    ap.add_argument("--out", required=True, help="output folder, outside the repository")
    ap.add_argument("--tolerances", default=",".join(f"{t:g}" for t in DEFAULT_TOLERANCES),
                    help="comma-separated relative tolerances to report (default %(default)s)")
    ap.add_argument("--print-values", action="store_true",
                    help="also print the largest relative difference per format and group")
    _prov.add_identical_bytes_argument(ap, help=_prov.IDENTICAL_BYTES_NO_EFFECT_HELP)
    a = ap.parse_args(argv)
    _prov.show_every_name()
    try:                                                 # the switch of every command line (docs/PROVENANCE.md)
        _prov.identical_bytes_switch(a.identical_bytes)
    except ValueError as e:
        print(f"pixel_size_agreement: {e}", file=sys.stderr)
        return 2
    from lmproc.cli import _inside                       # the test the main command applies to its output folders
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if _inside(a.out, repo):
        print(f"pixel_size_agreement: --out ({a.out}) is inside the code repository; choose a folder outside it",
              file=sys.stderr)
        return 2
    try:
        tolerances = sorted({float(t) for t in a.tolerances.split(",") if t.strip()})
        if not tolerances or any(not (t > 0) for t in tolerances):
            raise ValueError("each tolerance must be a positive number")
    except ValueError as e:
        print(f"pixel_size_agreement: --tolerances: {e}", file=sys.stderr)
        return 2
    cats = []
    for c in a.catalog:
        try:
            cat = pd.read_csv(c, low_memory=False)
        except Exception as e:                           # noqa: BLE001 - any unreadable table is refused
            print(f"pixel_size_agreement: cannot read {c}: {type(e).__name__}: {e}", file=sys.stderr)
            return 2
        missing = [k for k in NEEDED if k not in cat.columns]
        if missing:
            print(f"pixel_size_agreement: {c} lacks the column(s) {', '.join(missing)}", file=sys.stderr)
            return 2
        cats.append(cat)
    df = measure(pd.concat(cats, ignore_index=True))
    summary = summarise(df, tolerances) if len(df) else []
    from lmproc.convert import move_aside                # an earlier output is moved aside, never overwritten
    os.makedirs(a.out, exist_ok=True)
    csv_path = os.path.join(a.out, "pixel_size_agreement.csv")
    js_path = os.path.join(a.out, "pixel_size_agreement_summary.json")
    for p in (csv_path, js_path):
        move_aside(p)
    df.to_csv(csv_path, index=False)
    with open(js_path, "w", encoding="utf-8") as fh:
        json.dump({"tool": "lmproc.tools.pixel_size_agreement", "tolerances": tolerances,
                   "groups": summary}, fh, indent=1)
    for s in summary:
        line = (f"{s['format'] or '(no extension)'} | {s['group']} | series {s['series']} | compared "
                f"{s['series_compared']} | at the format tolerance {s['format_tolerance']:g}: "
                + ", ".join(f"{k} {v}" for k, v in s["outcomes_at_format_tolerance"].items()))
        if s["series_compared"]:
            line += " | " + "; ".join(f"within {t}: {'yes' if n == 0 else f'no ({n} above)'}"
                                      for t, n in s["series_above"].items())
        if a.print_values and s["max_relative_difference"] is not None:
            line += f" | largest relative difference {s['max_relative_difference']:.3g}"
        print(line)
    conv = df[df.group == "to convert"] if len(df) else df
    if not len(conv) or not (conv.outcome != "not_checked").any():
        print("NOT VERIFIED: no series to convert has an axis compared; nothing was measured")
        return 1
    n_bad = int((conv.outcome == "mismatch").sum())
    if n_bad:
        print(f"MISMATCH: {n_bad} series to convert differ by more than their format's tolerance "
              f"(details stay in {csv_path})")
        return 1
    n = int((conv.outcome != "not_checked").sum())
    print(f"AGREE: the {n} series to convert with an axis compared are within their format's tolerance"
          + (f"; the other {len(conv) - n} of {len(conv)} are NOT COMPARED: their file has no second reading of the size, or an earlier "
             "version wrote the catalogue (then run --steps catalog)" if n < len(conv) else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
