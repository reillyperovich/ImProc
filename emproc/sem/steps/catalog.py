# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.steps.catalog -- list every source file, recognise SEM micrographs by signature, hash, pair and read them.

Purpose
    Walk the source folders (read-only, sorted), recognise micrographs by signature only, never
    by file name:
      * Zeiss SmartSEM: a TIFF whose first page carries tag 34118 (CZ_SEM). A multi-page TIFF with
        that tag is listed as zeiss_multiframe and left to vEmProc.
      * Hitachi: a .txt file whose first line is [SemImageFile] and whose ImageName exists in the
        same folder; that image is the micrograph (TIFF only in this release; BMP/JPEG are listed as
        failed items so that they are not lost silently).
    Then, for every candidate: SHA-256 of the file; identical files form duplicate sets (one
    micrograph row per unique file; the first by source order and path is the representative);
    pixel SHA-256; data-bar detection (emproc.sem.databar); all vendor keys; normalised core
    fields (emproc.sem.fields). Hitachi annotated / _raw twins are paired when they share the
    folder and the stem (<stem> and <stem>_raw) and every key of HITACHI_TWIN_KEYS is identical.
Inputs
    cfg.sources (read-only), cfg.exclude_globs, catalog.sidecar_encodings, catalog.calibration_tolerance
    (written to the column calibration_tolerance of every row), catalog.on_calibration_mismatch, databar.method
Outputs (<work_dir>/catalog/)
    files.csv           every file: kind, vendor, sha256 (candidates), id, role, note
    micrographs.csv     one row per unique micrograph (emproc.sem.fields.MICROGRAPH_COLUMNS)
    duplicates.csv      byte-identical sets (kind file) and pixel-identical sets of different files (kind pixels)
    twins.csv           Hitachi annotated / _raw candidate pairs with status and differing keys
    metadata_long.csv   every vendor key of every unique micrograph, one row per key
    missing_fields.csv  (id, field, reason) for every core field left blank
    databar.csv         detector result per micrograph (method, rows, reason)
    reader_notes.csv    reader anomalies (e.g. a key found by only one of the two Zeiss parsers)
    errors.csv          per-file problems (severity error -> the step returns 1)
Parameters
    HITACHI_TWIN_KEYS below; ID_DIGITS = 12 (id = <vendor>_<first hex digits of the file SHA-256>)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import fnmatch
import logging
import os
import re
from pathlib import Path

from emproc.sem import databar, fields, hitachi, zeiss
from emproc.sem.steps._common import Errors, read_frame
from emproc.sem.tables import file_sha256, pixel_sha256, write_csv

TIFF_EXT = {".tif", ".tiff"}
SIDECAR_EXT = {".txt"}
ID_DIGITS = 12
# Acquisition keys that must be identical for a Hitachi annotated / _raw pair (image-processing
# keys such as ImgEnhance, EdgeEnhance, NoiseRejection may differ between the two files).
HITACHI_TWIN_KEYS = ["InstructName", "SerialNumber", "Date", "Time", "DataSize", "PixelSize",
                     "AcceleratingVoltage", "WorkingDistance", "Magnification", "EmissionCurrent",
                     "SignalName", "Vacuum", "FOV", "LensMode", "ScanSpeed", "StagePositionX",
                     "StagePositionY", "StagePositionZ", "StagePositionR", "StagePositionT"]

FILE_COLUMNS = ["source_index", "relpath", "file", "size_bytes", "kind", "vendor", "sha256", "id", "role", "note"]
DUP_COLUMNS = ["set_id", "kind", "sha256", "id", "file", "role"]
TWIN_COLUMNS = ["annotated_id", "raw_id", "annotated_file", "raw_file", "status", "keys_compared", "differing_keys"]
META_COLUMNS = ["id", "vendor", "order", "section", "key", "label", "value", "number", "unit"]
MISSING_COLUMNS = ["id", "field", "reason"]
DATABAR_COLUMNS = ["id", "method", "kind", "present", "first_row", "band_last_row", "rows", "valid_rows", "band_value", "reason"]
NOTE_COLUMNS = ["id", "file", "note"]


def _walk(cfg, errors: Errors) -> list[dict]:
    """Every file of every source (sorted), minus exclude_globs."""
    out = []
    for si, src in enumerate(cfg.sources):
        root = Path(os.path.abspath(src))

        def onerror(err, _root=root):
            errors.add(getattr(err, "filename", _root), f"folder not readable: {err}")

        for dirpath, dirnames, filenames in os.walk(root, onerror=onerror):
            dirnames.sort()
            for fn in sorted(filenames):
                p = Path(dirpath) / fn
                rel = p.relative_to(root).as_posix()
                if any(fnmatch.fnmatchcase(rel, g) for g in cfg.exclude_globs):
                    continue
                try:
                    size = p.stat().st_size
                except OSError as err:
                    errors.add(p, f"cannot stat: {err}")
                    size = None
                out.append({"source_index": si, "relpath": rel, "file": str(p), "size_bytes": size,
                            "kind": "other", "vendor": "", "sha256": "", "id": "", "role": "", "note": ""})
    return out


class _TifffileMessages(logging.Handler):
    """Collects what tifffile logs while one file is opened.

    tifffile drops a tag whose value it cannot read (for example a value offset beyond the end of the file) and
    only logs it, so a SmartSEM TIFF whose CZ_SEM tag is damaged would otherwise look like a TIFF without the tag
    (kind tiff_other) and be left out without a word. Used as a context manager around the open; the logger level
    is lowered to WARNING for that time if it was set higher, and restored."""

    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record):
        self.messages.append(record.getMessage())

    def __enter__(self):
        self._log = logging.getLogger("tifffile")
        self._level = self._log.level
        if self._log.getEffectiveLevel() > logging.WARNING:
            self._log.setLevel(logging.WARNING)
        self._log.addHandler(self)
        return self

    def __exit__(self, *exc):
        self._log.removeHandler(self)
        self._log.setLevel(self._level)
        return False


def _classify(files: list[dict], cfg, errors: Errors) -> list[dict]:
    """Set kind/vendor; return candidates [{rec, vendor, sidecar}] in file order."""
    import tifffile

    by_path = {f["file"]: f for f in files}
    for f in files:
        ext = Path(f["file"]).suffix.lower()
        if ext in TIFF_EXT:
            msgs = _TifffileMessages()
            try:
                with msgs, tifffile.TiffFile(f["file"]) as tif:
                    is_sem = zeiss.CZ_SEM_TAG in tif.pages.first.tags
                    n_pages = len(tif.pages)
            except Exception as err:
                f["kind"], f["note"] = "tiff_unreadable", f"{type(err).__name__}: {err}"[:200]
                errors.add(f["file"], f"TIFF could not be opened: {f['note']}", "warning")
                continue
            dropped = [m for m in msgs.messages if f"TiffTag {zeiss.CZ_SEM_TAG}" in m]
            if dropped and not is_sem:
                # A source file that cannot be read is skipped with a warning; the run does not fail because of it
                # (maintainer's decision, 1.2.0). Before, this file became tiff_other without a reason.
                f["kind"], f["vendor"], f["note"] = "zeiss_tag_unreadable", "zeiss", dropped[0][:200]
                errors.add(f["file"], f"CZ_SEM tag ({zeiss.CZ_SEM_TAG}) present but not readable, so the micrograph "
                                      f"is skipped: {f['note']}", "warning")
                continue
            if is_sem and n_pages > 1:
                f["kind"], f["vendor"], f["note"] = "zeiss_multiframe", "zeiss", f"{n_pages} pages: left to vEmProc"
            elif is_sem:
                f["kind"], f["vendor"] = "zeiss_tiff", "zeiss"
            else:
                f["kind"] = "tiff_other"
    sidecars = {}
    for f in files:
        if Path(f["file"]).suffix.lower() not in SIDECAR_EXT:
            continue
        try:
            is_sidecar = hitachi.sniff_sidecar(f["file"], cfg.get("catalog", "sidecar_encodings"))
        except OSError as err:              # unreadable: it may be the sidecar of an image in this folder
            f["kind"], f["note"] = "text_unreadable", f"{type(err).__name__}: {err}"[:200]
            errors.add(f["file"], f"text file could not be read, so it may be an unrecognised [SemImageFile] "
                                  f"sidecar: {f['note']}", "warning")
            continue
        if is_sidecar:
            try:
                sc = hitachi.read_sidecar(f["file"], cfg.get("catalog", "sidecar_encodings"))
            except (hitachi.SidecarError, OSError) as err:
                f["kind"], f["note"] = "hitachi_sidecar_unreadable", str(err)[:200]
                errors.add(f["file"], f"[SemImageFile] sidecar could not be read: {err}")
                continue
            f["kind"], f["vendor"] = "hitachi_sidecar", "hitachi"
            if sc["image"] is None:
                f["kind"], f["note"] = "hitachi_sidecar_orphan", "ImageName not found in the folder"
                errors.add(f["file"], "sidecar names an image that is not in its folder", "warning")
                continue
            sidecars[f["file"]] = sc
    claimed: dict[str, str] = {}
    for sfile, sc in sidecars.items():
        img = str(sc["image"])
        if img not in by_path:
            by_path[sfile]["note"] = "image excluded by exclude_globs"
            errors.add(sfile, "the image named by this sidecar is excluded by exclude_globs", "warning")
            continue
        rec = by_path[img]
        if img in claimed:
            errors.add(img, f"image claimed by two sidecars ({claimed[img]}, {sfile})")
            continue
        claimed[img] = sfile
        if rec["vendor"] == "zeiss":
            errors.add(img, "image carries a CZ_SEM tag and is named by a Hitachi sidecar: vendor conflict")
            rec["note"] = "vendor conflict"
            continue
        rec["vendor"], rec["kind"], rec["note"] = "hitachi", "hitachi_image", f"sidecar {Path(sfile).name}"
        by_path[sfile]["note"] = f"image {Path(img).name}"
    cands = []
    for f in files:
        if f["kind"] == "zeiss_tiff":
            cands.append({"rec": f, "vendor": "zeiss", "sidecar": None})
        elif f["kind"] == "hitachi_image":
            cands.append({"rec": f, "vendor": "hitachi", "sidecar": sidecars[claimed[f["file"]]],
                          "sidecar_file": claimed[f["file"]]})
    return cands


def _make_ids(shas: list[tuple[str, str]]) -> dict[str, str]:
    """sha -> id '<vendor>_<hex prefix>'; the prefix grows where two digests would collide."""
    out = {}
    n = ID_DIGITS
    while True:
        prefixes = {}
        for sha, vendor in shas:
            prefixes.setdefault(sha[:n], set()).add(sha)
        if all(len(v) == 1 for v in prefixes.values()) or n >= 64:
            break
        n += 4
    for sha, vendor in shas:
        out[sha] = f"{vendor}_{sha[:n]}"
    return out


def _read_one(cand: dict, cfg, notes: list) -> dict:
    """Pixels, data bar, metadata and normalised fields of one representative file."""
    rec, vendor = cand["rec"], cand["vendor"]
    if Path(rec["file"]).suffix.lower() not in TIFF_EXT:
        raise ValueError(f"image format {Path(rec['file']).suffix} is not supported (TIFF only)")
    frame = read_frame(rec["file"])
    if frame.ndim != 2:
        raise ValueError(f"frame shape {frame.shape}: only single-channel 2-D frames are supported")
    rows, cols = frame.shape
    out = {"rows": rows, "cols": cols, "dtype": str(frame.dtype), "pixel_sha256": pixel_sha256(frame)}
    if cfg.get("databar", "method") == "auto":
        db = databar.detect(frame)
        db["method"] = databar.METHOD
    else:
        db = {"present": None, "kind": "", "first_row": None, "band_last_row": None, "rows": None, "valid_rows": rows,
              "band_value": None, "reason": "databar.method is none: not run", "method": "none"}
    out["databar"] = db
    meta = []
    if vendor == "zeiss":
        z = zeiss.read_zeiss(rec["file"])
        for i, u in enumerate(z["unnamed"]):
            meta.append({"order": i, "section": "unnamed", "key": f"_unnamed_{i:02d}", "label": "", "value": u,
                         "number": zeiss.split_value(u)[0], "unit": zeiss.split_value(u)[1]})
        base = len(meta)
        for e in z["entries"]:
            meta.append({"order": base + e["order"], "section": "CZ_SEM", "key": e["key"], "label": e["label"],
                         "value": e["raw"], "number": e["number"], "unit": e["unit"]})
        values = {e["key"]: e["raw"] for e in z["entries"]}
        out["metadata_parser"], out["metadata_encoding"] = z["parser"], ""
        notes += z["anomalies"]
        store = values.get("dp_image_store", "")
        m = re.fullmatch(r"\s*(\d+)\s*\*\s*(\d+)\s*", store)
        if m and (int(m.group(1)), int(m.group(2))) != (cols, rows):
            notes.append(f"Store resolution {store!r} differs from the frame {cols} x {rows}")
    else:
        sc = cand["sidecar"]
        for e in sc["entries"]:
            num, unit = zeiss.split_value(e["raw"])
            meta.append({"order": e["order"], "section": e["section"], "key": e["key"], "label": "",
                         "value": e["raw"], "number": num, "unit": unit})
        values = hitachi.entry_map(sc["entries"])
        out["metadata_parser"], out["metadata_encoding"] = "sidecar_lines", sc["encoding"]
        notes += sc["anomalies"]
        m = re.fullmatch(r"\s*(\d+)\s*[xX]\s*(\d+)\s*", values.get("DataSize", ""))
        if m and (int(m.group(1)), int(m.group(2))) != (cols, rows):
            notes.append(f"DataSize {values.get('DataSize')!r} differs from the frame {cols} x {rows}")
    norm, missing = fields.normalise(vendor, values, rows, cols, tolerance=cfg.get("catalog", "calibration_tolerance"))
    out.update(norm)
    out["meta"], out["missing"], out["values"] = meta, missing, values
    out["n_vendor_keys"] = len(meta)
    return out


def run(cfg) -> int:
    """Run the catalog step (see module header); 0 = no failed item, 1 otherwise."""
    out_dir = cfg.out_dir("catalog")
    errors = Errors("catalog")
    files = _walk(cfg, errors)
    cands = _classify(files, cfg, errors)
    for c in cands:
        try:
            c["rec"]["sha256"] = file_sha256(c["rec"]["file"])
        except OSError as err:
            errors.add(c["rec"]["file"], f"cannot read: {err}")
            c["rec"]["note"] = "unreadable"
    cands = [c for c in cands if c["rec"]["sha256"]]
    groups: dict[str, list[dict]] = {}
    for c in cands:                                   # files and cands are in (source, path) order
        groups.setdefault(c["rec"]["sha256"], []).append(c)
    ids = _make_ids([(sha, g[0]["vendor"]) for sha, g in groups.items()])
    micro, meta_rows, missing_rows, db_rows, note_rows, dup_rows = [], [], [], [], [], []
    hitachi_info: dict[tuple, dict] = {}
    for set_no, (sha, group) in enumerate(groups.items(), start=1):
        rep = group[0]
        rid = ids[sha]
        for i, c in enumerate(group):
            c["rec"]["id"] = rid
            c["rec"]["role"] = "representative" if i == 0 else "duplicate"
        row = {k: None for k in fields.MICROGRAPH_COLUMNS}
        r = rep["rec"]
        row.update(id=rid, vendor=rep["vendor"], file=r["file"], sha256=sha, source_index=r["source_index"],
                   relpath=r["relpath"], folder=str(Path(r["relpath"]).parent.as_posix()),
                   duplicate_of=";".join(c["rec"]["file"] for c in group[1:]))
        notes: list[str] = []
        try:
            info = _read_one(rep, cfg, notes)
        except Exception as err:
            msg = f"{type(err).__name__}: {err}"
            errors.add(r["file"], msg, id_=rid)
            row.update(status="failed", message=msg[:300])
            micro.append(row)
            continue
        for k in fields.METADATA_FIELDS + ["serial_raw", "pixel_size_source_key", "calibration_check", "calibration_rel_diff",
                                           "pixel_size_header_nm", "pixel_size_field_width_nm", "calibration_decision",
                                           "calibration_tolerance", "pixel_size_scaling",
                                           "rows", "cols", "dtype", "pixel_sha256", "n_vendor_keys",
                                           "metadata_parser", "metadata_encoding"]:
            row[k] = info.get(k)
        # A pixel size that contradicts the stored field width is not passed on unless the configuration says
        # which of the two values holds. A refusal is an error row: the micrograph is still converted (its
        # pixels are not in doubt) but without calibration, and the run ends with exit code 1.
        refused = fields.apply_calibration_policy(row, cfg.get("catalog", "on_calibration_mismatch"))
        if refused:
            errors.add(r["file"], refused, id_=rid)
            info["missing"] = sorted(info["missing"] + [("pixel_size_x_nm", "refused:calibration_mismatch"),
                                                        ("pixel_size_y_nm", "refused:calibration_mismatch")])
        db = info["databar"]
        row.update(databar_present=db["present"], databar_first_row=db["first_row"],
                   databar_rows=db["rows"], valid_rows=db["valid_rows"],
                   missing_fields=fields.missing_column(info["missing"]), status="ok", message="")
        db_rows.append({"id": rid, **{k: db.get(k) for k in DATABAR_COLUMNS if k != "id"}})
        for m in info["meta"]:
            meta_rows.append({"id": rid, "vendor": rep["vendor"], **m})
        for f_, reason in info["missing"]:
            missing_rows.append({"id": rid, "field": f_, "reason": reason})
        for n in notes:
            note_rows.append({"id": rid, "file": r["file"], "note": n})
        if row["calibration_check"] == "mismatch":
            note_rows.append({"id": rid, "file": r["file"],
                              "note": f"pixel size and stored field width differ by {row['calibration_rel_diff']:.4%}"
                                      f" (decision: {row['calibration_decision']})"})
        if len(group) > 1:
            for c in group:
                dup_rows.append({"set_id": f"F{set_no:05d}", "kind": "file", "sha256": sha, "id": rid,
                                 "file": c["rec"]["file"], "role": c["rec"]["role"]})
        if rep["vendor"] == "hitachi":
            p = Path(r["file"])
            hitachi_info[(r["source_index"], str(p.parent), p.stem)] = {"id": rid, "file": r["file"],
                                                                        "values": info["values"]}
        micro.append(row)
    # pixel-identical micrographs stored in different files (reported, not merged)
    by_pix: dict[str, list[dict]] = {}
    for row in micro:
        if row.get("pixel_sha256"):
            by_pix.setdefault(row["pixel_sha256"], []).append(row)
    pix_no = 0
    for psha, rows_ in by_pix.items():
        if len(rows_) > 1:
            pix_no += 1
            for i, row in enumerate(rows_):
                dup_rows.append({"set_id": f"P{pix_no:05d}", "kind": "pixels", "sha256": psha, "id": row["id"],
                                 "file": row["file"], "role": "first" if i == 0 else "same_pixels"})
    # Hitachi annotated / _raw twins
    twin_rows = []
    by_id = {row["id"]: row for row in micro}
    for (si, folder, stem), raw in sorted(hitachi_info.items()):
        if not stem.endswith("_raw"):
            continue
        ann = hitachi_info.get((si, folder, stem[:-4]))
        if ann is None:
            continue
        diff = [k for k in HITACHI_TWIN_KEYS if ann["values"].get(k) != raw["values"].get(k)]
        status = "paired" if not diff else "keys_differ"
        twin_rows.append({"annotated_id": ann["id"], "raw_id": raw["id"], "annotated_file": ann["file"],
                          "raw_file": raw["file"], "status": status, "keys_compared": len(HITACHI_TWIN_KEYS),
                          "differing_keys": ";".join(diff)})
        if status == "paired":
            by_id[ann["id"]]["twin_of"] = raw["id"]
            by_id[raw["id"]]["twin_of"] = ann["id"]
    key = lambda d: (d["source_index"], d["relpath"])  # noqa: E731
    write_csv(out_dir / "files.csv", sorted(files, key=key), FILE_COLUMNS)
    write_csv(out_dir / "micrographs.csv", sorted(micro, key=key), fields.MICROGRAPH_COLUMNS)
    write_csv(out_dir / "duplicates.csv", sorted(dup_rows, key=lambda d: (d["set_id"], d["file"])), DUP_COLUMNS)
    write_csv(out_dir / "twins.csv", sorted(twin_rows, key=lambda d: (d["annotated_file"], d["raw_file"])), TWIN_COLUMNS)
    write_csv(out_dir / "metadata_long.csv", sorted(meta_rows, key=lambda d: (d["id"], d["order"])), META_COLUMNS)
    write_csv(out_dir / "missing_fields.csv", sorted(missing_rows, key=lambda d: (d["id"], d["field"])), MISSING_COLUMNS)
    write_csv(out_dir / "databar.csv", sorted(db_rows, key=lambda d: d["id"]), DATABAR_COLUMNS)
    write_csv(out_dir / "reader_notes.csv", sorted(note_rows, key=lambda d: (d["id"], d["note"])), NOTE_COLUMNS)
    errors.write(out_dir / "errors.csv")
    n_ok = sum(1 for m in micro if m["status"] == "ok")
    print(f"catalog: {len(files)} files, {len(cands)} micrograph files, {len(micro)} unique "
          f"({n_ok} read), {len(twin_rows)} twin candidates, "
          f"{sum(1 for r in errors.rows if r['severity'] == 'error')} errors")
    return 1 if errors.failed else 0
