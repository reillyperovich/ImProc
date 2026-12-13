# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.steps.render -- PNG of the valid region with a scale bar from metadata, and the untouched frame.

Purpose
    For every converted micrograph (convert/conversion.csv status ok) read the OME-TIFF and write
      png/<id>__valid.png  rows above the data bar at their stored grey levels: an 8- or 16-bit frame
                           keeps its values and bit depth, with no display stretch (since 1.2.0);
                           block-mean reduced by an integer factor if the longer side exceeds
                           render.max_px (means rounded half up), with a 1-2-5 scale bar computed from
                           the vendor pixel size (none if the pixel size is missing; that is recorded).
                           Only a frame of another dtype (float, for example) is mapped linearly to 8 bits
                           between the 0.1 and 99.9 percentiles of those rows (numpy 'linear' percentile,
                           recorded); display_ranges.csv says which mapping each PNG has;
      png/<id>__frame.png  the full stored frame without any change (8- or 16-bit greyscale PNG).
    Both PNGs carry the ImProc provenance record in one iTXt chunk (since 1.2.0; improc.provenance.embed_png:
    the image chunks are not touched). By default the record carries the run id and start time of the run; with
    --identical-bytes it holds none, so two runs write the same bytes.
Inputs
    convert/conversion.csv, catalog/micrographs.csv, convert/tif/<id>.ome.tif
Outputs (<work_dir>/render/)
    png/<id>__valid.png, png/<id>__frame.png, display_ranges.csv, scale_bars.csv, errors.csv
Parameters
    render.max_px, render.scale_bar_fraction, render.series; PERCENTILES = (0.1, 99.9)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import numpy as np

from emproc.sem import png
from improc import provenance as _prov   # provenance record in the PNGs (docs/PROVENANCE.md)
from emproc.sem.steps._common import Errors, need_table, read_frame, rel_to
from emproc.sem.tables import num, write_csv

PERCENTILES = (0.1, 99.9)
DISPLAY_COLUMNS = ["id", "valid_rows", "cols", "dtype", "mapping", "p_low", "p_high", "display_low", "display_high",
                   "downsample", "png_valid", "png_frame", "status", "message"]
BAR_COLUMNS = ["id", "pixel_size_nm", "downsample", "display_pixel_size_nm", "field_width_display_um",
               "bar_length_nm", "bar_label", "bar_px", "bar_fraction", "bar_drawn_length_nm", "bar_rel_error",
               "in_range", "drawn", "reason"]


def run(cfg) -> int:
    """Run the render step (see module header)."""
    conv = need_table(cfg, "convert", "conversion.csv")
    micro = {m["id"]: m for m in need_table(cfg, "catalog", "micrographs.csv")}
    out_dir = cfg.out_dir("render")
    png_dir = out_dir / "png"
    png_dir.mkdir(exist_ok=True)
    errors = Errors("render")
    disp, bars = [], []
    fr = tuple(cfg.get("render", "scale_bar_fraction"))
    series = tuple(cfg.get("render", "series"))
    for c in conv:
        if c["status"] != "ok":
            continue
        rid = c["id"]
        m = micro[rid]
        row = {"id": rid, "status": "failed", "message": ""}
        try:
            frame = read_frame(cfg.work_dir / c["out_file"])
            valid = int(m["valid_rows"]) if m["valid_rows"] else frame.shape[0]
            region = frame[:valid]
            if region.dtype in png.STORED_DTYPES:     # stored grey levels: the PNG shows 0..dtype max as stored
                lo, hi = None, None
                row.update(p_low="", p_high="", display_low=0, display_high=int(np.iinfo(region.dtype).max))
            else:                                      # no stored grey scale a PNG can hold: percentile map
                lo, hi = (float(v) for v in np.percentile(region, PERCENTILES))
                row.update(p_low=PERCENTILES[0], p_high=PERCENTILES[1], display_low=lo, display_high=hi)
            px_nm = num(m["pixel_size_x_nm"])
            img, facts = png.render_valid(region, lo, hi, px_nm, cfg.get("render", "max_px"), fr, series)
            if m.get("calibration_decision") == "refused_mismatch":
                facts["reason"] = ("pixel size and stored field width disagree: no scale bar drawn "
                                   "(see catalog.on_calibration_mismatch)")
            pv, pf = png_dir / f"{rid}__valid.png", png_dir / f"{rid}__frame.png"
            png.write_png(pv, img)
            _prov.embed_png(pv, "sem", "render")     # one iTXt chunk (run keys unless --identical-bytes)
            note = ""
            if frame.dtype in (np.uint8, np.uint16):
                png.write_png(pf, frame)
                _prov.embed_png(pf, "sem", "render")
                pf_rel = rel_to(pf, cfg.work_dir)
            else:
                pf_rel, note = "", f"frame dtype {frame.dtype} has no lossless greyscale PNG form: frame PNG not written"
            row.update(valid_rows=valid, cols=frame.shape[1], dtype=str(frame.dtype), mapping=facts["mapping"],
                       downsample=facts["downsample"], png_valid=rel_to(pv, cfg.work_dir),
                       png_frame=pf_rel, status="ok", message=note)
            bars.append({"id": rid, "pixel_size_nm": px_nm, **{k: facts.get(k) for k in BAR_COLUMNS
                                                              if k not in ("id", "pixel_size_nm")}})
        except Exception as err:
            msg = f"{type(err).__name__}: {err}"
            row["message"] = msg[:300]
            errors.add(c["out_file"], msg, id_=rid)
        disp.append(row)
    write_csv(out_dir / "display_ranges.csv", sorted(disp, key=lambda d: d["id"]), DISPLAY_COLUMNS)
    write_csv(out_dir / "scale_bars.csv", sorted(bars, key=lambda d: d["id"]), BAR_COLUMNS)
    errors.write(out_dir / "errors.csv")
    print(f"render: {sum(r['status'] == 'ok' for r in disp)} of {len(disp)} rendered")
    return 1 if errors.failed else 0
