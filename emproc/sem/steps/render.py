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
                           the vendor pixel size (none if the pixel size is missing; that is recorded). The bar
                           is at the bottom right, or at the top right where the microscope drew its own scale
                           into the image and the box would cover it (Hitachi, since 1.4.1; column place of scale_bars.csv).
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

from emproc.sem import databar, png
from improc import provenance as _prov   # provenance record in the PNGs (docs/PROVENANCE.md)
from emproc.sem.steps._common import (Errors, catalogue_row, need_table, not_converted, note_version, read_converted, rel_to, same_size, set_aside_earlier,
                                       warn_replaced_sources, write_tables)
from emproc.sem.tables import num

PERCENTILES = (0.1, 99.9)
DISPLAY_COLUMNS = ["id", "valid_rows", "cols", "dtype", "mapping", "p_low", "p_high", "display_low", "display_high",
                   "downsample", "png_valid", "png_frame", "status", "message"]
BAR_COLUMNS = ["id", "pixel_size_nm", "downsample", "display_pixel_size_nm", "field_width_display_um",
               "bar_length_nm", "bar_label", "bar_px", "bar_fraction", "bar_drawn_length_nm", "bar_rel_error",
               "in_range", "drawn", "place", "reason", "calibration_check"]


def write_whole(path, img) -> None:
    """A PNG with the provenance record (one iTXt chunk; run keys unless --identical-bytes), written beside its place first: a run that is
    stopped leaves none that is cut short."""
    with _prov.written_whole(path) as tmp:
        png.write_png(tmp, img)
        _prov.embed_png(tmp, "sem", "render", name=path)


def run(cfg) -> int:
    """Run the render step (see module header)."""
    conv = need_table(cfg, "convert", "conversion.csv")
    micro = {m["id"]: m for m in need_table(cfg, "catalog", "micrographs.csv")}
    out_dir = cfg.out_dir("render")
    png_dir = out_dir / "png"
    png_dir.mkdir(exist_ok=True)
    errors = Errors("render")
    warn_replaced_sources(cfg, errors, conv, micro)
    missing = not_converted(cfg, errors, conv, micro)
    disp, bars = [], []
    fr = tuple(cfg.get("render", "scale_bar_fraction"))
    series = tuple(cfg.get("render", "series"))
    for c in conv:
        if c["status"] != "ok":
            continue
        rid = c["id"]
        row = {"id": rid, "status": "failed", "message": ""}
        try:
            m = catalogue_row(micro, rid)
            frame = read_converted(cfg, c)
            valid = int(m["valid_rows"]) if m["valid_rows"] else frame.shape[0]
            region = frame[:valid]
            if region.dtype in png.STORED_DTYPES:     # stored grey levels: the PNG shows 0..dtype max as stored
                lo, hi = None, None
                row.update(p_low="", p_high="", display_low=0, display_high=int(np.iinfo(region.dtype).max))
            else:                                      # no stored grey scale a PNG can hold: percentile map
                lo, hi = (float(v) for v in np.percentile(region, PERCENTILES))
                row.update(p_low=PERCENTILES[0], p_high=PERCENTILES[1], display_low=lo, display_high=hi)
            px_nm = num(m["pixel_size_x_nm"])
            # The bar is drawn with the size of the table, the OME-TIFF holds the size of the convert step: they are
            # the same unless catalog was run again with other settings or another source (since 1.4.1).
            tif_um = num(c.get("physical_size_x_um"))
            if not same_size(px_nm, tif_um * 1000.0 if tif_um else None):
                raise ValueError(f"the pixel size of catalog/micrographs.csv ({m['pixel_size_x_nm'] or 'none'} nm) is "
                                 f"not the one of the OME-TIFF ({c.get('physical_size_x_um') or 'none'} um): run convert "
                                 "and render again")
            img, facts = png.render_valid(region, lo, hi, px_nm, cfg.get("render", "max_px"), fr, series,
                                          databar.tick_bar(region) if px_nm and m["vendor"] == "hitachi" else None)
            if m.get("calibration_decision") == "refused_sidecars":
                facts["reason"] = "the sidecars of the copies of this image state different sizes: no scale bar drawn"
            elif m.get("calibration_decision") == "refused_mismatch":
                facts["reason"] = ("the pixel size and a second value of the file disagree: no scale bar drawn "
                                   "(see catalog.on_calibration_mismatch)")
            elif m.get("calibration_decision") == "refused_drawn_scale":
                facts["reason"] = "the scale that the microscope drew into the picture contradicts the pixel size: no scale bar drawn"
            pv, pf = png_dir / f"{rid}__valid.png", png_dir / f"{rid}__frame.png"
            write_whole(pv, img)
            note = ""
            if frame.dtype in (np.uint8, np.uint16):
                write_whole(pf, frame)
                pf_rel = rel_to(pf, cfg.work_dir)
            else:
                pf_rel, note = "", f"frame dtype {frame.dtype} has no lossless greyscale PNG form: frame PNG not written"
            row.update(valid_rows=valid, cols=frame.shape[1], dtype=str(frame.dtype), mapping=facts["mapping"],
                       downsample=facts["downsample"], png_valid=rel_to(pv, cfg.work_dir),
                       png_frame=pf_rel, status="ok", message=note)
            bars.append({"id": rid, "pixel_size_nm": px_nm, **{k: facts.get(k) for k in BAR_COLUMNS
                                                              if k not in ("id", "pixel_size_nm", "calibration_check")},
                         "calibration_check": m.get("calibration_check")})
        except Exception as err:
            msg = f"{type(err).__name__}: {err}"
            row["message"] = msg[:300]
            errors.add(c["out_file"], msg, id_=rid)
        disp.append(row)
    done = {r["id"] for r in disp if r["status"] == "ok"}
    set_aside_earlier(cfg, errors, png_dir, "*.png", {f"{i}__{k}.png" for i in done for k in ("valid", "frame")},
                       "pictures", "display_ranges.csv")
    write_tables(errors, out_dir, [("display_ranges.csv", sorted(disp, key=lambda d: d["id"]), DISPLAY_COLUMNS),
                                   ("scale_bars.csv", sorted(bars, key=lambda d: d["id"]), BAR_COLUMNS)])
    print(f"render: {sum(r['status'] == 'ok' for r in disp)} of {len(disp) + missing} rendered")
    note_version(cfg.step_dir("render"))
    return 1 if errors.failed else 0
