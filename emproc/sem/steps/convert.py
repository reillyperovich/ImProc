# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.steps.convert -- write every catalogued micrograph losslessly as OME-TIFF and check it by reading it back.

Purpose
    For every micrograph of catalog/micrographs.csv with status ok: read the full stored frame from
    the source (read-only), check that its pixel SHA-256 still equals the catalogued one (the
    source has not changed), write tif/<id>.ome.tif (emproc.sem.ometiff: same dtype, no crop, no
    rescale; PhysicalSizeX/Y in um from the vendor pixel size; all vendor keys of
    catalog/metadata_long.csv as an OME MapAnnotation when convert.write_original_metadata is true;
    the data bar as an OME ROI), read it back with two readers (tifffile and, since 1.4.1, Pillow: columns
    pixel_sha256_readback and pixel_sha256_readback_2) and compare the pixel SHA-256 and the physical size, and
    check the OME-XML structure offline (emproc.sem.ometiff.check_structure).
    A micrograph without a vendor pixel size is converted without PhysicalSize (calibration =
    missing); that is reported, not guessed. The same holds for a micrograph whose pixel size the
    catalog step refused because it contradicts the stored field width (calibration =
    refused_mismatch) or because the sidecars of its copies state different sizes (refused_sidecars).
    The column `calibration` otherwise names where the value came from: vendor, field_width or
    pixel_size_accepted (see catalog.on_calibration_mismatch).
Inputs
    catalog/micrographs.csv, catalog/metadata_long.csv, the source files
Outputs (<work_dir>/convert/)
    tif/<id>.ome.tif, conversion.csv (one row per micrograph, status ok | failed), errors.csv,
    made_by.csv (version of emproc.sem; also of render and analyse, since 1.5)
    Each OME-TIFF carries the ImProc provenance record (since 1.2.0) with the conversion identifier of its source
    file; by default the record also carries the run id and start time, and with --identical-bytes it holds
    none, so two runs give identical bytes.
Parameters
    convert.compression (zlib | none), convert.write_original_metadata (true | false)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import os

from emproc.sem import ometiff
from improc import provenance as _prov   # provenance record in the OME-XML (docs/PROVENANCE.md)
from emproc.sem.steps._common import Errors, changed_sources, need_table, note_version, read_frame, rel_to, set_aside_earlier, write_tables
from emproc.sem.tables import file_sha256, num, pixel_sha256

COLUMNS = ["id", "source_file", "out_file", "rows", "cols", "dtype", "pixel_sha256_source",
           "pixel_sha256_readback", "pixel_match", "physical_size_x_um", "readback_physical_size_x_um",
           "readback_physical_size_y_um", "physical_match", "calibration", "n_vendor_keys", "n_map_entries",
           "databar_roi", "xml_replaced_chars", "ome_structure", "out_sha256", "status", "message",
           "pixel_sha256_readback_2",              # the second reader (emproc.readback), since 1.4.1; empty: see message
           "sidecar_sha256"]                       # the text file whose keys the OME-TIFF holds (Hitachi), since 1.5


def map_pairs(meta_rows: list[dict]) -> list[tuple[str, str]]:
    """MapAnnotation entries of one micrograph: Zeiss 'label = value', Hitachi 'value'; in file order."""
    out = []
    for m in sorted(meta_rows, key=lambda d: int(d["order"])):
        value = f"{m['label']} = {m['value']}" if m["label"] else m["value"]
        out.append((m["key"], value))
    return out


def run(cfg) -> int:
    """Run the convert step (see module header)."""
    micro = need_table(cfg, "catalog", "micrographs.csv")
    meta = need_table(cfg, "catalog", "metadata_long.csv")
    by_id: dict[str, list[dict]] = {}
    for m in meta:
        by_id.setdefault(m["id"], []).append(m)
    out_dir = cfg.out_dir("convert")
    tif_dir = out_dir / "tif"
    tif_dir.mkdir(exist_ok=True)
    errors = Errors("convert")
    rows = []
    write_meta = cfg.get("convert", "write_original_metadata")
    for m in micro:
        if m["status"] != "ok":
            continue
        rid = m["id"]
        row = {"id": rid, "source_file": m["file"], "rows": m["rows"], "cols": m["cols"], "dtype": m["dtype"],
               "pixel_sha256_source": m["pixel_sha256"],
               "sidecar_sha256": m.get("sidecar_sha256"), "status": "failed", "message": ""}
        try:
            frame = read_frame(m["file"])
            if pixel_sha256(frame) != m["pixel_sha256"]:
                raise ValueError("source pixels differ from the catalogued pixel SHA-256 (file changed since catalog)")
            changed = changed_sources(m)                # same pixels, other metadata: up to 1.4.1 the size of the former file was written
            if changed:
                raise ValueError(f"{' and '.join(changed)} changed since catalog: the pixel size and the vendor keys of the catalogue are those of "
                                 "the former file. Run all steps again")
            if write_meta and len(by_id.get(rid, [])) != int(m["n_vendor_keys"]):
                raise ValueError(f"catalog/metadata_long.csv holds {len(by_id.get(rid, []))} vendor keys of this image, and "
                                 f"catalog/micrographs.csv counts {m['n_vendor_keys']}: the table was cut short or edited. Run all steps again")
            px_nm = num(m["pixel_size_x_nm"])
            px_um = px_nm / 1000.0 if px_nm else None
            first = int(m["databar_first_row"]) if m["databar_present"] == "true" else None
            bar = (first, frame.shape[0] - first) if first is not None else None
            pairs = map_pairs(by_id.get(rid, [])) if write_meta else None
            out = tif_dir / f"{rid}.ome.tif"
            # provenance record (run keys unless --identical-bytes) with the conversion identifier
            # of this source (improc.provenance.conversion_id: the SHA-256 of the image and, since 1.5, of its text file, which holds the
            # pixel size; series 0; the version)
            rec = _prov.record("sem", "convert",
                               conversion_id=_prov.conversion_id(
                                   {os.path.basename(f): sha for f, sha in ((m["file"], m["sha256"]), (m.get("sidecar_file"), m.get("sidecar_sha256")))
                                    if f and sha}, 0))
            with _prov.written_whole(out) as tmp:       # it takes its name when it was read back and found right
                w = ometiff.write(tmp, frame, name=rid, px_um=px_um, channel_name=m["detector"] or "SEM",
                                  pairs=pairs, databar=bar, compression=cfg.get("convert", "compression"),
                                  description=f"SEM micrograph {rid}; vendor {m['vendor']}; source file SHA-256 {m['sha256']}"
                                              + (f"; text file SHA-256 {m['sidecar_sha256']}" if m.get("sidecar_sha256") else "")
                                              + ("; the source is a JPEG, stored with loss" if "JPEG" in (m.get("source_format") or "") else ""),
                                  record=rec)
                v = ometiff.verify(tmp, m["pixel_sha256"], px_um)
                row.update(out_file=rel_to(out, cfg.work_dir), pixel_sha256_readback=v["pixel_sha256"],
                           pixel_sha256_readback_2=v["second_sha256"],
                           pixel_match=v["pixel_match"], physical_size_x_um=px_um,
                           readback_physical_size_x_um=v["physical_size_x_um"],
                           readback_physical_size_y_um=v["physical_size_y_um"], physical_match=v["physical_match"],
                           calibration=m.get("calibration_decision") or ("vendor" if px_um else "missing"),
                           n_vendor_keys=len(by_id.get(rid, [])),
                           n_map_entries=v["n_map_entries"], databar_roi=bar is not None,
                           xml_replaced_chars=w["xml_replaced_chars"],
                           ome_structure="ok" if not v["structure_problems"] else "; ".join(v["structure_problems"]),
                           out_sha256=file_sha256(tmp))
                problems = []
                if not v["pixel_match"]:
                    problems.append("read-back pixel SHA-256 differs from the source")
                if not v["physical_match"]:
                    problems.append("read-back physical pixel size differs")
                if v["structure_problems"]:
                    problems.append("OME-XML structure: " + "; ".join(v["structure_problems"]))
                problems += v["second_problems"]
                if not v["is_ome"]:
                    problems.append("tifffile does not recognise the output as OME-TIFF")
                if write_meta and v["n_map_entries"] != len(pairs):
                    problems.append("MapAnnotation entry count differs from the vendor key count")
                if problems:
                    raise ValueError("; ".join(problems))
            row["status"] = "ok"
            if w["xml_replaced_chars"]:
                row["message"] = f"{w['xml_replaced_chars']} XML-forbidden characters replaced by U+FFFD"
            if v["second_note"]:
                row["message"] = "; ".join(x for x in (row["message"], v["second_note"]) if x)
                errors.add(m["file"], v["second_note"], "warning", id_=rid)
        except Exception as err:
            msg = f"{type(err).__name__}: {err}"
            row["message"] = msg[:300]
            errors.add(m["file"], msg, id_=rid)
            row["out_file"] = ""
        rows.append(row)
    set_aside_earlier(cfg, errors, tif_dir, "*.ome.tif", {f"{r['id']}.ome.tif" for r in rows if r["status"] == "ok"},
                       "OME-TIFFs", "conversion.csv")
    write_tables(errors, out_dir, [("conversion.csv", sorted(rows, key=lambda d: d["id"]), COLUMNS)])
    good = [r for r in rows if r["status"] == "ok"]
    twice = sum(bool(r["pixel_sha256_readback_2"]) for r in good)
    print(f"convert: {len(good)} of {len(rows)} converted and verified (read back with tifffile"
          + (" and Pillow)" if twice == len(good) else f"; {len(good) - twice} of them not with a second reader, reasons in convert/errors.csv)"))
    note_version(cfg.step_dir("convert"))
    return 1 if errors.failed else 0
