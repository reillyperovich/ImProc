# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.steps.analyse -- exact histogram and image-quality measures of the valid region of every converted micrograph.

Purpose
    For every converted micrograph read the OME-TIFF, take the rows above the data bar (the
    valid region; the whole frame when no bar was found) and compute the measures of
    emproc.sem.quality: exact histogram, saturated / zero fractions, clipping levels (since 1.5), robust noise sigma (MAD of the
    3 x 3 high-pass residual), sharpness (variance of the Laplacian), row-stripe index from the
    row-mean power spectrum, and top-to-bottom intensity drift.
Inputs
    convert/conversion.csv, catalog/micrographs.csv, convert/tif/<id>.ome.tif
Outputs (<work_dir>/analyse/)
    analysis/<id>__hist.csv (value, count), image_quality.csv, errors.csv
Parameters
    analyse.noise (mad_highpass), analyse.sharpness (laplacian_var), analyse.stripe (row_fft):
    each names the single method implemented in this release
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

from emproc.sem import quality
from emproc.sem.steps._common import Errors, catalogue_row, need_table, not_converted, note_version, read_converted, set_aside_earlier, warn_replaced_sources, write_tables
from emproc.sem.tables import write_csv

COLUMNS = ["id", "rows_analysed", "cols", "dtype", "min", "max", "mean", "std", "saturated_count",
           "saturated_fraction", "zero_count", "zero_fraction", "noise_sigma", "sharpness_laplacian_var",
           "sharpness_rel", "stripe_index", "stripe_hf_std", "stripe_peak_period_rows", "drift_slope_per_row",
           "drift_top_bottom_rel", "noise_method", "sharpness_method", "stripe_method", "status", "message",
           "white_level", "white_count", "white_fraction", "black_level", "black_count", "black_fraction"]
CLIPPED = 0.01   # part of the pixels clipped at one end above which a picture is counted on the screen


def run(cfg) -> int:
    """Run the analyse step (see module header)."""
    conv = need_table(cfg, "convert", "conversion.csv")
    micro = {m["id"]: m for m in need_table(cfg, "catalog", "micrographs.csv")}
    out_dir = cfg.out_dir("analyse")
    hist_dir = out_dir / "analysis"
    hist_dir.mkdir(exist_ok=True)
    errors = Errors("analyse")
    warn_replaced_sources(cfg, errors, conv, micro)
    missing = not_converted(cfg, errors, conv, micro)
    rows = []
    for c in conv:
        if c["status"] != "ok":
            continue
        rid = c["id"]
        row = {"id": rid, "status": "failed", "message": "", "noise_method": cfg.get("analyse", "noise"),
               "sharpness_method": cfg.get("analyse", "sharpness"), "stripe_method": cfg.get("analyse", "stripe")}
        try:
            frame = read_converted(cfg, c)
            m = catalogue_row(micro, rid)
            valid = int(m["valid_rows"]) if m["valid_rows"] else frame.shape[0]
            region = frame[:valid]
            write_csv(hist_dir / f"{rid}__hist.csv",
                      [{"value": repr(v) if region.dtype == "float64" else v, "count": n} for v, n in quality.histogram(region)], ["value", "count"])
            row.update(quality.measures(region))
            row.update(dtype=str(frame.dtype), status="ok")
        except Exception as err:
            msg = f"{type(err).__name__}: {err}"
            row["message"] = msg[:300]
            errors.add(c["out_file"], msg, id_=rid)
        rows.append(row)
    set_aside_earlier(cfg, errors, hist_dir, "*__hist.csv", {f"{r['id']}__hist.csv" for r in rows if r["status"] == "ok"}, "histograms",
                      "image_quality.csv")
    write_tables(errors, out_dir, [("image_quality.csv", sorted(rows, key=lambda d: d["id"]), COLUMNS)])
    print(f"analyse: {sum(r['status'] == 'ok' for r in rows)} of {len(rows) + missing} analysed")
    clipped = [r["id"] for r in rows if max(r.get("white_fraction") or 0, r.get("black_fraction") or 0) > CLIPPED]
    if clipped:
        print(f"NOTE: {len(clipped)} of {len(rows)} pictures have more than {CLIPPED:.0%} of their pixels clipped at the bright or the dark end "
              "(white_fraction, black_fraction in image_quality.csv)")
    note_version(cfg.step_dir("analyse"))
    return 1 if errors.failed else 0
