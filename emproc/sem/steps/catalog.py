# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.steps.catalog -- list every source file, recognise SEM micrographs by signature, hash, pair and read them.

Purpose
    Walk the source folders (read-only, sorted), recognise micrographs by signature only, never
    by file name:
      * Zeiss SmartSEM: a TIFF whose first page carries tag 34118 (CZ_SEM). A multi-page TIFF with
        that tag is listed as zeiss_multiframe and skipped with a warning (it is a stack, not a micrograph).
      * Hitachi: a .txt file whose first line is [SemImageFile] and whose ImageName exists in the
        same folder; that image is the micrograph (TIFF, JPEG or BMP; emproc.sem.pictures).
    Then, for every candidate: SHA-256 of the file; identical files form duplicate sets (one
    micrograph row per unique file; the first by source order and path is the representative);
    pixel SHA-256; data-bar detection (emproc.sem.databar); all vendor keys; normalised core
    fields (emproc.sem.fields). Hitachi annotated / _raw twins are paired when they share the
    folder and the stem (<stem> and <stem>_raw) and every key of HITACHI_TWIN_KEYS is identical.
Inputs
    cfg.sources (read-only), cfg.exclude_globs, catalog.sidecar_encodings, catalog.calibration_tolerance
    (written to the column calibration_tolerance of every row), catalog.on_calibration_mismatch, databar.method
Outputs (<work_dir>/catalog/)
    files.csv           every file: kind, vendor, sha256 (candidates), id, role (representative, duplicate, or since 1.5
                        same_file: a link to a file that is listed), note
    micrographs.csv     one row per unique micrograph (emproc.sem.fields.MICROGRAPH_COLUMNS)
    duplicates.csv      byte-identical sets (kind file) and pixel-identical sets of different files (kind pixels)
    twins.csv           Hitachi annotated / _raw candidate pairs with status and differing keys
    metadata_long.csv   every vendor key of every unique micrograph, one row per key
    missing_fields.csv  (id, field, reason) for every core field left blank
    databar.csv         detector result per micrograph (method, rows, reason)
    reader_notes.csv    reader anomalies (e.g. a key found by only one of the two Zeiss parsers)
    settings.csv        sources and settings with which the catalogue was made; later steps refuse it when they have others (since 1.5)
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

import numpy as np

from emproc.sem import databar, drawn_scale, fields, hitachi, pictures, zeiss
from emproc.sem.steps._common import NO_FILE, NOT_READABLE, Errors, catalogue_settings, former_names, note_version, optional_table, read_frame, write_tables
from emproc.sem.tables import file_sha256, pixel_sha256
from emproc.outputs import begin, file_key, finish, printable

TIFF_EXT = {".tif", ".tiff"}
SIDECAR_EXT = {".txt"}
PICTURE_EXT = TIFF_EXT | {".bmp", ".jpg", ".jpeg"}
ID_DIGITS = 12
# Least correlation of the grey values of a picture and its copy in another format. 120 public pictures saved as JPEG with quality 50: 0.998 or more;
# 1163 pairs of different ones: 0.978 or less. No limit is safe: two recordings of one place, taken one after the other, can reach 0.998, and the JPEG
# of a faint, noisy picture can fall to 0.92. So the pictures that are taken for copies are named on the screen, too (known issue 508).
SAME_PICTURE = 0.985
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
NOT_UTF8 = "the name is not UTF-8 text, so no table can hold it and the file is not read: rename it"
SIZE_KEYS = ("PixelSize", "DataSize", "FOV", "Magnification")       # sidecar keys that decide the pixel size
PLACE_KEYS = ("ImageName", "Directory")                             # sidecar keys that a copy under another name or in another folder may have changed


def _walk(cfg, errors: Errors) -> list[dict]:
    """Every file of every source (sorted), minus exclude_globs. A linked folder below a source is not entered (links can
    form a loop): it gets a warning."""
    is_junction = getattr(os.path, "isjunction", lambda _p: False)       # Python 3.12, whose os.walk leaves them out, too
    out, listed, again, fits = [], set(), 0, set()

    def left_out(rel):
        """Whether a pattern of exclude_globs fits this path; the patterns that fit something are kept."""
        found = {g for g in cfg.exclude_globs if fnmatch.fnmatchcase(rel, g)}
        fits.update(found)
        return bool(found)

    for si, src in enumerate(cfg.sources):
        root = Path(os.path.abspath(src))

        def onerror(err, _root=root):
            errors.add(getattr(err, "filename", _root), f"{NOT_READABLE}: {err}")

        n_errors, any_file = len(errors.rows), False
        for dirpath, dirnames, filenames in os.walk(root, onerror=onerror):
            any_file = any_file or bool(filenames)
            dirnames.sort()
            links = []
            for dn in dirnames:
                p = Path(dirpath) / dn
                rel = p.relative_to(root).as_posix() + "/"
                if p.is_symlink() or is_junction(p):
                    links.append(dn)
                    if not left_out(rel):
                        errors.add(p, "linked folder: not scanned. To read it, give the folder that it points to under sources",
                                   "warning")
            dirnames[:] = [dn for dn in dirnames if dn not in links]         # os.walk of older Pythons follows a junction of Windows
            for fn in sorted(filenames):
                p = Path(dirpath) / fn
                rel = p.relative_to(root).as_posix()
                if left_out(rel):
                    continue
                if printable(p) != str(p):              # up to 1.4.1 one such name stopped the step, also of a file that is no image
                    errors.add(printable(p), NOT_UTF8, "error" if p.suffix.lower() in PICTURE_EXT | SIDECAR_EXT else "warning")
                    continue
                if os.path.normcase(str(p)) in listed:   # sources that lie inside each other (since 1.5)
                    again += 1
                    continue
                listed.add(os.path.normcase(str(p)))
                key = str(p)
                try:
                    st = p.stat()
                    size, key = st.st_size, file_key(str(p), st)
                except OSError as err:
                    errors.add(p, f"cannot stat: {err}")
                    size = None
                out.append({"key": key,"source_index": si, "relpath": rel, "file": str(p), "size_bytes": size,
                            "kind": "other", "vendor": "", "sha256": "", "id": "", "role": "", "note": ""})
        if not any_file and len(errors.rows) == n_errors:
            errors.add(root, NO_FILE)
            print(f"catalog: ERROR: {root}: {NO_FILE}")
    unused = [g for g in cfg.exclude_globs if g not in fits]
    if unused:                                       # known issue 663
        print(f"WARNING: {len(unused)} pattern(s) of exclude_globs fit no file, so they leave nothing out: {', '.join(map(repr, unused[:10]))}. They are compared with the whole path below the "
              "source folder, with / between the folders, and upper and lower case count")
    if again:
        print(f"catalog: the source folders lie inside each other: {again} file(s) that an earlier source holds are listed once, there")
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


def _entries_text(sc: dict) -> str:
    """The entries of a sidecar as one text, to compare two of them."""
    return "\n".join(f"{e['section']}|{e['key']}={e['raw']}" for e in sc["entries"])


def _starts_as_tiff(path: str) -> bool:
    """True for the first four bytes of a TIFF or BigTIFF. A file that cannot be opened is none."""
    try:
        with open(path, "rb") as fh:
            return fh.read(4) in (b"II*\0", b"MM\0*", b"II+\0", b"MM\0+")
    except OSError:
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
                f["kind"], f["vendor"], f["note"] = "zeiss_multiframe", "zeiss", f"{n_pages} pages: not converted"
                errors.add(f["file"], f"SmartSEM TIFF with {n_pages} pages: not a single micrograph, so it is skipped "
                                      "(no OME-TIFF, no picture, no pixel size)", "warning")
            elif is_sem:
                f["kind"], f["vendor"] = "zeiss_tiff", "zeiss"
            else:
                f["kind"] = "tiff_other"
        elif _starts_as_tiff(f["file"]) and (ext == "" or ext.startswith(".tif") or zeiss.has_cz_sem(f["file"])):
            f["note"] = "a TIFF by its first bytes, not read: its name does not end in .tif or .tiff"
            errors.add(f["file"], "left out (no OME-TIFF, no picture): the file is a TIFF by its first bytes, but its name does not end in .tif or "
                                  ".tiff. Read a copy with that ending", "warning")
    sidecars = {}
    other_forms = {}                                # sidecar -> why its form is not read
    named_like = {}                                 # (folder, stem) -> the sidecar with this name, whatever it names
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
            named_like[Path(f["file"]).parent, Path(f["file"]).stem] = f["file"]
            if hitachi.other_form(sc["entries"]):          # its image is named, but in a key that is not read
                f["kind"], f["note"] = "hitachi_sidecar_orphan", hitachi.other_form(sc["entries"])
                other_forms[f["file"]] = f["note"]
                errors.add(f["file"], f["note"], "warning")
                continue
            if sc["image"] is None:
                f["kind"], f["note"] = "hitachi_sidecar_orphan", "ImageName not found in the folder"
                errors.add(f["file"], "sidecar names an image that is not in its folder" if any(
                    e["key"] in ("ImageName", "FileName") and e["raw"] for e in sc["entries"]) else
                    "sidecar without the key ImageName: it cannot be paired with an image, which is skipped", "warning")
                continue
            sidecars[f["file"]] = sc
    claims: dict[str, list[str]] = {}               # image -> the sidecars that name it, in path order
    for sfile, sc in sidecars.items():
        if str(sc["image"]) not in by_path:
            by_path[sfile]["note"] = "image excluded by exclude_globs"
            errors.add(sfile, "the image named by this sidecar is excluded by exclude_globs", "warning")
            continue
        claims.setdefault(str(sc["image"]), []).append(sfile)
    claimed: dict[str, str] = {}
    pictures = {(Path(p).parent, Path(p).stem) for p in by_path if Path(p).suffix.lower() in PICTURE_EXT}
    unclear: dict[str, str] = {}                    # image -> why no sidecar can be taken for it
    for img, by in claims.items():
        rec = by_path[img]
        # The sidecar that names the image and has its name is the right one. Where the sidecar with its name names
        # another image, the files were renamed, and no metadata (pixel size, sample, voltage) can be trusted: up to
        # 1.4.0 the image then got those of the other micrograph, with status ok.
        own = named_like.get((Path(img).parent, Path(img).stem), by[0])
        claimed[img] = own if own in by else by[0]
        for sfile in by:
            if sfile != claimed[img]:
                errors.add(img, f"image claimed by two sidecars ({claimed[img]}, {sfile})")
        if own not in by:
            unclear[img] = (f"the sidecar {Path(own).name} has the name of this image but names another one, and "
                            f"{Path(by[0]).name} names this one: the files were renamed, so it is not known which metadata "
                            "belong to the image. Give image and sidecar their names back (ImageName in the sidecar)")
        elif len(by) > 1 and Path(claimed[img]).stem != Path(img).stem and len({_entries_text(sidecars[x]) for x in by}) > 1:
            unclear[img] = (f"{len(by)} sidecars with different contents name this image, and none has its name: it is not "
                            "known which metadata belong to the image")
        elif Path(claimed[img]).stem != Path(img).stem and (Path(img).parent, Path(claimed[img]).stem) in pictures:
            unclear[img] = (f"the only sidecar that names this image is {Path(claimed[img]).name}, and an image with the name of "
                            "that sidecar lies beside it: the files were renamed, so it is not known which metadata belong to "
                            "the image. Correct ImageName in the sidecar")
        elif Path(claimed[img]).stem != Path(img).stem:
            errors.add(img, f"read with the sidecar {Path(claimed[img]).name}, which names this image but has another "
                            "name: check that the two belong together", "warning")
        if rec["vendor"] == "zeiss":
            errors.add(img, "image carries a CZ_SEM tag and is named by a Hitachi sidecar: vendor conflict")
            rec["note"] = "vendor conflict"
            continue
        rec["vendor"], rec["kind"], rec["note"] = "hitachi", "hitachi_image", f"sidecar {Path(claimed[img]).name}"
        by_path[claimed[img]]["note"] = f"image {Path(img).name}"
    broken = {(Path(f["file"]).parent, Path(f["file"]).stem): Path(f["file"]).name for f in files
              if f["kind"] in ("hitachi_sidecar_unreadable", "text_unreadable")}
    for f in files:                                 # a micrograph whose own sidecar names another file is left out: say so
        own = named_like.get((Path(f["file"]).parent, Path(f["file"]).stem))
        torn = broken.get((Path(f["file"]).parent, Path(f["file"]).stem))
        left_out = f["kind"] == "tiff_other" or f["kind"] == "other" and Path(f["file"]).suffix.lower() in PICTURE_EXT
        if left_out and torn:                       # errors.csv names the sidecar already
            f["note"] = f"not read: {torn}, which has its name, could not be read"
        elif f["kind"] == "other" and own in sidecars and sidecars[own]["image"].stem == Path(f["file"]).stem:
            other = _not_the_same_picture(f["file"], sidecars[own]["image"])
            f["note"] = f"{'left out: ' + other if other else 'a copy in another format'}: its sidecar names {sidecars[own]['image'].name}"
            if other:                               # up to 1.4.2 it was called a copy without a look at it (known issue 496)
                errors.add(f["file"], f"left out (no OME-TIFF, no picture): {other}. The text file with its name, {Path(own).name}, names "
                           f"{sidecars[own]['image'].name}, which has the same name in another format. If both are micrographs, give this one its own "
                           "text file", "warning")
        elif left_out and own in other_forms:
            f["note"] = f"left out: {Path(own).name}, which has its name, is {other_forms[own]}"
            errors.add(f["file"], f"left out (no OME-TIFF, no picture): {Path(own).name}, which has its name, is {other_forms[own]}", "warning")
        elif left_out and own:
            f["note"] = f"left out: no sidecar names it; {Path(own).name} names another image or none"
            errors.add(f["file"], f"left out (no OME-TIFF, no picture): the sidecar with its name, {Path(own).name}, names "
                                  "another image or none (ImageName), and no other sidecar names this one", "warning")
    cands = []
    for f in files:
        if f["kind"] == "zeiss_tiff":
            cands.append({"rec": f, "vendor": "zeiss", "sidecar": None})
        elif f["kind"] == "hitachi_image":
            cands.append({"rec": f, "vendor": "hitachi", "sidecar": sidecars[claimed[f["file"]]],
                          "sidecar_file": claimed[f["file"]], "unclear": unclear.get(f["file"])})
    return cands


def _not_the_same_picture(file: str, named: Path) -> str:
    """'' when the picture in `file` shows what the picture `named` shows (equal size, and grey values that rise and fall together, as after JPEG or
    another contrast), else what speaks against it."""
    try:
        a, b = (read_frame(p).astype(np.float64) for p in (file, named))
    except Exception as err:                        # colour, or damaged
        return f"it could not be compared with {named.name} ({type(err).__name__})"
    if a.shape != b.shape or min(a.shape) < 4:
        return f"it is {a.shape[1]} x {a.shape[0]} pixels large and {named.name} is {b.shape[1]} x {b.shape[0]}"
    rows, cols = a.shape[0] // 4, a.shape[1] // 4      # means of 4 x 4 pixels, which the loss of a JPEG and noise hardly change
    a, b = (x[:rows * 4, :cols * 4].reshape(rows, 4, cols, 4).mean(axis=(1, 3)) for x in (a, b))
    a, b = a - a.mean(), b - b.mean()
    size = float(np.sqrt((a * a).sum() * (b * b).sum()))
    alike = float((a * b).sum()) / size if size else float(not a.any() and not b.any())
    return "" if alike >= SAME_PICTURE else (f"its grey values are not those of {named.name} (correlation {alike:.2f}): another picture, or a faint one "
                                             "stored with much loss")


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


def _check_grey_scale(path, frame, notes: list) -> None:
    """ValueError for an image that shows its high stored values dark: WhiteIsZero, or a colour table that falls. The
    stored values are passed on as they are, so the converted picture would be the negative. A table that falls only in
    places (single entries kept for coloured annotation, a rainbow) gives a note: the values are converted, not its colours."""
    import tifffile

    with tifffile.TiffFile(path) as tif:
        photometric, table = tif.pages.first.photometric, tif.pages.first.colormap
    if photometric == tifffile.PHOTOMETRIC.MINISWHITE:
        raise ValueError("stored as WhiteIsZero (0 is white): the converted picture would be the negative. Use "
                         "the file as the microscope software wrote it")
    if photometric != tifffile.PHOTOMETRIC.PALETTE or table is None:
        return
    shown = table[:, np.unique(frame)].astype(np.float64)          # colours of the grey values that occur in the image
    light = np.array([0.299, 0.587, 0.114]) @ shown                # brightness (weights of ITU-R BT.601)
    values = np.arange(len(light)) - (len(light) - 1) / 2
    if values @ light < 0:                                         # over the whole range, higher values are darker
        raise ValueError("stored with a colour table that runs from light to dark: the converted picture would be the "
                         "negative. Use the file as the microscope software wrote it")
    if np.any(shown[0] != shown[1]) or np.any(shown[1] != shown[2]) or np.any(np.diff(light) < -0.02 * table.max()):
        notes.append("the image has a colour table that is not a plain grey ramp: the stored values are converted, not "
                     "the colours")


def _further_images(path) -> int:
    """Number of pages after the first that are images of their own, not a smaller copy (preview) marked as such."""
    import tifffile

    with tifffile.TiffFile(path) as tif:
        shape = tif.pages.first.shape
        return sum(1 for p in tif.pages[1:] if p.shape == shape or not p.is_reduced)


def _read_one(cand: dict, cfg, notes: list) -> dict:
    """Pixels, data bar, metadata and normalised fields of one representative file."""
    rec, vendor = cand["rec"], cand["vendor"]
    if cand.get("unclear"):
        raise ValueError(cand["unclear"])
    what = pictures.kind(rec["file"])
    if not what:
        if not Path(rec["file"]).stat().st_size:
            raise ValueError("the file is empty (0 bytes): the copy may have been stopped")
        if Path(rec["file"]).suffix.lower() in (".tif", ".tiff", ".jpg", ".jpeg", ".bmp"):
            raise ValueError("the first bytes are not those of a TIFF, JPEG or BMP file: the file is damaged, or it is of another kind")
        raise ValueError(f"image format {Path(rec['file']).suffix} is not supported (TIFF, JPEG and BMP are)")
    more = _further_images(rec["file"]) if what == "TIFF" else 0
    if more:
        raise ValueError(f"the file holds {more + 1} images (pages): only single-frame micrographs are converted")
    frame = read_frame(rec["file"], notes)
    if frame.ndim != 2:
        raise ValueError(f"frame shape {frame.shape}: only single-channel 2-D frames are supported")
    if frame.dtype.kind == "f" and not np.isfinite(frame).all():
        raise ValueError("the image holds pixels that are infinite or not a number: it is not converted, rendered or measured")
    if what == "TIFF":
        _check_grey_scale(rec["file"], frame, notes)
        lossy, turned, cand["perhaps_lossy"] = pictures.tiff_facts(rec["file"])
        if lossy:                                      # no microscope software is known to write it: a converter did
            what = pictures.JPEG_IN_TIFF
        cand["turned"] = turned not in (0, 1)
    rows, cols = frame.shape
    out = {"rows": rows, "cols": cols, "dtype": str(frame.dtype), "pixel_sha256": pixel_sha256(frame), "source_format": what}
    if cfg.get("databar", "method") == "auto":
        db = databar.detect(frame)
        db["method"] = databar.METHOD
    else:
        db = {"present": None, "kind": "", "first_row": None, "band_last_row": None, "rows": None, "valid_rows": rows,
              "band_value": None, "reason": "databar.method is none: not run", "method": "none"}
    out["databar"] = db
    out["drawn_scale"] = drawn_scale.measure(frame, db, vendor)
    meta, frame_note = [], ""
    if vendor == "zeiss":
        z = zeiss.read_zeiss(rec["file"])
        for i, u in enumerate(z["unnamed"]):
            meta.append({"order": i, "section": "unnamed", "key": f"_unnamed_{i:02d}", "label": "", "value": u,
                         "number": zeiss.split_value(u)[0], "unit": zeiss.split_value(u)[1]})
        base = len(meta)
        for e in z["entries"]:
            meta.append({"order": base + e["order"], "section": "CZ_SEM", "key": e["key"], "label": e["label"],
                         "value": e["raw"], "number": e["number"], "unit": e["unit"]})
        values = {f"_unnamed_{i:02d}": u for i, u in enumerate(z["unnamed"])}      # keys as in metadata_long.csv
        values.update((e["key"], e["raw"]) for e in z["entries"])
        out["metadata_parser"], out["metadata_encoding"] = z["parser"], ""
        notes += z["anomalies"]
        raster = fields.stored_raster(vendor, values)
        if raster and raster != (cols, rows):
            frame_note = f"Store resolution {values['dp_image_store']!r} differs from the frame {cols} x {rows}"
    else:
        sc = cand["sidecar"]
        for e in sc["entries"]:
            num, unit = zeiss.split_value(e["raw"])
            meta.append({"order": e["order"], "section": e["section"], "key": e["key"], "label": "",
                         "value": e["raw"], "number": num, "unit": unit})
        values = hitachi.entry_map(sc["entries"])
        out["metadata_parser"], out["metadata_encoding"] = "sidecar_lines", sc["encoding"]
        notes += sc["anomalies"]
        raster = fields.stored_raster(vendor, values)
        if raster and raster != (cols, rows):
            frame_note = f"DataSize {values.get('DataSize')!r} differs from the frame {cols} x {rows}"
    if frame_note:
        notes.append(frame_note)
    out["frame_note"] = frame_note
    norm, missing = fields.normalise(vendor, values, rows, cols, tolerance=cfg.get("catalog", "calibration_tolerance"))
    out.update(norm)
    out["meta"], out["missing"], out["values"] = meta, missing, values
    out["n_vendor_keys"] = len(meta)
    return out


def _as_number(text: str):
    """(number, unit) of a sidecar value, so that 12.5 and 12.50000 are one value; the text itself when it is none."""
    number, unit = zeiss.split_value(text)
    return text if number is None else (float(number), unit)


def _sidecars_disagree(group: list[dict]) -> str:
    """'' or the reason why no pixel size can be used: the sidecars of byte-identical copies of an image state different
    sizes."""
    stated = set()
    for sc in (c["sidecar"] for c in group if c["sidecar"]):
        values = hitachi.entry_map(sc["entries"])
        stated.add(tuple(values.get(k, "") for k in SIZE_KEYS))
    if len({tuple(_as_number(v) for v in key) for key in stated}) < 2:
        return ""
    return ("the sidecars of the copies of this image state different sizes ("
            + "; ".join(", ".join(f"{k}={v}" for k, v in zip(SIZE_KEYS, key) if v) for key in sorted(stated))
            + "): no pixel size is used. Keep the sidecar that belongs to the image")


def _copies_say(group: list[dict]) -> str:
    """'' or a sentence with the keys in which the sidecars of byte-identical copies of an image differ, sizes and places left out: the sample, the
    voltage, the date. Only one of them can belong to the image; up to 1.4.2 the others were dropped without a word (known issue 465)."""
    said = [(c["sidecar_file"], hitachi.entry_map(c["sidecar"]["entries"])) for c in group if c["sidecar"]]
    differ = []
    for key in dict.fromkeys(k for _f, values in said for k in values):
        if key in (*SIZE_KEYS, *PLACE_KEYS):
            continue
        stated: dict = {}
        for file, values in said:
            text = values.get(key, "").strip()
            stated.setdefault(_as_number(text), (text, file))
        if len(stated) > 1:
            differ.append(f"{key}: " + ", ".join(f"{text or 'nothing'} ({file})" for text, file in stated.values()))
    if not differ:
        return ""
    return (f"copies of this image have text files that differ in {len(differ)} key(s): {'; '.join(differ[:5])}{'; ...' if len(differ) > 5 else ''}. The first file, "
            f"{said[0][0]}, was used. Only one can belong to the image: look which, and keep that one")


def _day_first(cands: list[dict]) -> set[str]:
    """Serial numbers of the Hitachi microscopes with a date such as 21/01/2015. A TM3000 writes the date as its Windows is set, and a
    date such as 06/01/2015 of the same microscope is then 6 January, not 1 June (known issue 426)."""
    found = set()
    for c in cands:
        values = hitachi.entry_map(c["sidecar"]["entries"]) if c["sidecar"] else {}
        date = re.fullmatch(r"(\d{1,2})/(\d{1,2})/\d{4}", (values.get("Date") or "").strip())
        if date and int(date[1]) > 12 >= int(date[2]) and values.get("SerialNumber"):
            found.add(values["SerialNumber"].strip())
    return found


def run(cfg) -> int:
    """Run the catalog step (see module header); 0 = no failed item, 1 otherwise."""
    out_dir = cfg.out_dir("catalog")
    errors = Errors("catalog")
    begin(out_dir, "catalog")                          # until every table is written: later steps refuse the catalogue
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
    used_patterns: set = set()
    day_first = _day_first(cands)
    for set_no, (sha, group) in enumerate(groups.items(), start=1):
        rep = next((c for c in group if not c.get("unclear")), group[0])      # a copy with mixed-up text files does not stand for a right one (known issue 542)
        for c in group:
            if c is not rep and c.get("unclear") and not rep.get("unclear"):
                errors.add(c["rec"]["file"], f"{c['unclear']}. It is a byte-identical copy of {rep['rec']['file']}, which is read in its place", "warning", id_=ids[sha])
        group = [rep] + [c for c in group if c is not rep]
        rid, seen = ids[sha], {}
        for i, c in enumerate(group):
            c["rec"]["id"] = rid
            first = seen.setdefault(c["rec"]["key"], c["rec"]["file"])      # another path to one file is no copy (since 1.5)
            c["rec"]["role"] = "representative" if i == 0 else "duplicate" if first == c["rec"]["file"] else "same_file"
            if c["rec"]["role"] == "same_file":
                c["rec"]["note"] = f"the same file as {first}: one of the two is a link, not a copy"
        row = {k: None for k in fields.MICROGRAPH_COLUMNS}
        r = rep["rec"]
        row.update(id=rid, vendor=rep["vendor"], file=r["file"], sha256=sha, source_index=r["source_index"],
                   relpath=r["relpath"], folder=str(Path(r["relpath"]).parent.as_posix()),
                   duplicate_of=";".join(c["rec"]["file"] for c in group[1:] if c["rec"]["role"] == "duplicate"))
        notes: list[str] = []
        try:
            if rep["sidecar"]:                          # the later steps compare it with this one, as they do with the image
                row.update(sidecar_file=rep["sidecar_file"], sidecar_sha256=file_sha256(rep["sidecar_file"]))
            info = _read_one(rep, cfg, notes)
        except Exception as err:
            msg = f"{type(err).__name__}: {err}"
            errors.add(r["file"], msg, id_=rid)
            row.update(status="failed", message=msg[:300])
            micro.append(row)
            continue
        if info.get("date") and rep["vendor"] == "hitachi" and info.get("serial_raw") in day_first:
            stored = info["values"]["Date"].strip()
            first, second = (int(n) for n in stored.split("/")[:2])
            if first != second and second <= 12:            # 05/05/2015 is one day in both orders, and 25 in the second place is the day
                info["date"] = None
                info["missing"] = sorted(info["missing"] + [("date", "ambiguous:Date")])
                errors.add(r["file"], f"the first number of Date={stored} can be the day or the month: other text files of this microscope "
                                      "(SerialNumber) have the day first. No date is used", "warning", id_=rid)
        for k in fields.METADATA_FIELDS + ["beam_deceleration", "averaging_applied", "pixel_time_us", "stage_tilt_stored", "serial_raw", "pixel_size_source_key", "calibration_check", "calibration_rel_diff",
                                           "pixel_size_header_nm", "pixel_size_field_width_nm", "calibration_decision",
                                           "calibration_tolerance", "pixel_size_scaling", "calibration_basis",
                                           "rows", "cols", "dtype", "pixel_sha256", "n_vendor_keys",
                                           "metadata_parser", "metadata_encoding", "source_format"]:
            row[k] = info.get(k)
        # A pixel size that contradicts the stored field width is not passed on unless the configuration says
        # which of the two values holds. A refusal is an error row: the micrograph is still converted (its
        # pixels are not in doubt) but without calibration, and the run ends with exit code 1.
        policy, pattern = cfg.mismatch_policy(r["relpath"])
        used_patterns.add(pattern)
        refused = fields.apply_calibration_policy(row, policy)
        if refused:
            errors.add(r["file"], refused + (f". {info['frame_note']}: the image was cropped or resized after it was saved"
                                            if info["frame_note"] else ""), id_=rid)
            info["missing"] = sorted(info["missing"] + [("pixel_size_x_nm", "refused:calibration_mismatch"),
                                                        ("pixel_size_y_nm", "refused:calibration_mismatch")])
        clear = [c for c in group if not c.get("unclear")]
        disagree = _sidecars_disagree(clear)
        if disagree:
            row.update(pixel_size_x_nm=None, pixel_size_y_nm=None, calibration_decision="refused_sidecars")
            errors.add(r["file"], disagree, id_=rid)
            info["missing"] = sorted(info["missing"] + [("pixel_size_x_nm", "refused:sidecars_disagree"),
                                                        ("pixel_size_y_nm", "refused:sidecars_disagree")])
        elif info["frame_note"] and row["calibration_decision"] in ("field_width", "pixel_size_accepted"):
            errors.add(r["file"], f"{info['frame_note']}: the pixel size taken by catalog.on_calibration_mismatch "
                                  f"({row['pixel_size_x_nm']:g} nm) holds only if the image was "
                       + ("resized, not cropped" if row["calibration_decision"] == "field_width" else
                          "cropped, not resized"), "warning", id_=rid)
        differ = _copies_say(clear)
        if differ:
            errors.add(r["file"], differ, "warning", id_=rid)
        refused = fields.apply_drawn_scale(row, info["drawn_scale"], policy)
        if refused:
            errors.add(r["file"], refused, id_=rid)
            info["missing"] = sorted(info["missing"] + [("pixel_size_x_nm", "refused:drawn_scale"), ("pixel_size_y_nm", "refused:drawn_scale")])
        elif row["calibration_decision"] == "refused_mismatch" and row.get("scale_text"):
            # SmartSEM's own crops: one more witness for the person who has to choose (since 1.5)
            errors.add(r["file"], f"seen in the picture: {row['scale_text']}. This speaks {'for' if row['drawn_scale_check'] == 'agrees' else 'against'} "
                                  "the pixel size of the header (pixel_size)", "warning", id_=rid)
        # A size that nothing could be compared with is used, but never without a word: a warning per micrograph
        # (errors.csv, summary.md) and a line of the step. So is a micrograph that gets no scale bar.
        if rep.get("turned"):
            errors.add(r["file"], "the TIFF is marked as turned or mirrored (tag Orientation), so a viewer shows it in another position. The OME-TIFF and the picture have the "
                                  "pixels as they are stored, without the mark: look which position is right, above all where left and right matter", "warning", id_=rid)
        if rep.get("perhaps_lossy"):
            errors.add(r["file"], f"the TIFF is stored with the compression {rep['perhaps_lossy']}, which exists with and without loss, and the file does not say which it is. No "
                                  "microscope is known to write it: a program that saved the picture again may have changed the grey values", "warning", id_=rid)
        hole = pictures.zero_hole(r["file"])
        if hole:
            errors.add(r["file"], (f"{hole[1]} bytes of the file from byte {hole[0]} on are zero, and they begin{' and end' if hole[0] + hole[1] < os.path.getsize(r['file']) else ''} at "
                                   f"multiples of {pictures.BLOCK} bytes: a copy that was stopped or a bad part of a disk leaves such a hole. The grey values in it are probably not "
                                   "those of the picture. Compare the file with the original before measuring"), "warning", id_=rid)
        unchecked = fields.unchecked_text(row)
        if unchecked:
            errors.add(r["file"], unchecked, "warning", id_=rid)
        slowed = fields.deceleration_text(info["values"]) if rep["vendor"] == "hitachi" else fields.deceleration_on_text(info)
        if slowed:
            errors.add(r["file"], slowed, "warning", id_=rid)
        tilt = fields.tilt_correction_text(row) or (fields.tilt_compensation_text(info["values"]) if rep["vendor"] == "hitachi" else "")
        if tilt:
            errors.add(r["file"], tilt, "warning", id_=rid)
        db = info["databar"]
        row.update(databar_present=db["present"], databar_first_row=db["first_row"],
                   databar_rows=db["rows"], valid_rows=db["valid_rows"],
                   missing_fields=fields.missing_column(info["missing"]), status="ok", message=unchecked)
        db_rows.append({"id": rid, **{k: db.get(k) for k in DATABAR_COLUMNS if k != "id"}})
        for m in info["meta"]:
            meta_rows.append({"id": rid, "vendor": rep["vendor"], **m})
        for f_, reason in info["missing"]:
            missing_rows.append({"id": rid, "field": f_, "reason": reason})
        for n in notes:
            note_rows.append({"id": rid, "file": r["file"], "note": n})
        if row["calibration_check"] == "mismatch":
            note_rows.append({"id": rid, "file": r["file"],
                              "note": f"pixel size and field width ({row['calibration_basis']}) differ by "
                                      f"{row['calibration_rel_diff']:.4%}"
                                      f" (decision: {row['calibration_decision']})"})
        if len(group) > 1:
            for c in group:
                dup_rows.append({"set_id": f"F{set_no:05d}", "kind": "file", "sha256": sha, "id": rid,
                                 "file": c["rec"]["file"], "role": c["rec"]["role"]})
        if rep["vendor"] == "hitachi":
            for c in group:                         # each copy in its own folder: the raw file can stand beside a later one (known issue 508)
                p = Path(c["rec"]["file"])
                hitachi_info.setdefault((c["rec"]["source_index"], str(p.parent), p.stem), {"id": rid, "file": c["rec"]["file"], "values": info["values"]})
        row.pop("scale_text", None)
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
            sizes = {float(row["pixel_size_x_nm"]) for row in rows_ if row["pixel_size_x_nm"]}
            if len(sizes) > 1 and max(sizes) > min(sizes) * (1 + 1e-9):      # an edited copy beside the original, for one
                for row in rows_:
                    errors.add(row["file"], f"{len(rows_)} files hold these pixels, with different pixel sizes in their metadata ("
                               + ", ".join(f"{s:g}" for s in sorted(sizes)) + " nm): at most one can be right (set "
                               f"P{pix_no:05d} of duplicates.csv)", "warning", id_=row["id"])
            samples = sorted({(row.get("sample_id") or "").strip() for row in rows_} - {""})
            if len(samples) > 1:                    # since 1.5 (known issue 496); byte-identical copies are compared in _copies_say
                for row in rows_:
                    errors.add(row["file"], f"{len(rows_)} files hold equal pixels under different samples in their metadata (" + ", ".join(samples)
                               + f"): one picture belongs to one sample (set P{pix_no:05d} of duplicates.csv)", "warning", id_=row["id"])
    # Hitachi annotated / _raw twins
    twin_rows = []
    by_id = {row["id"]: row for row in micro}
    for (si, folder, stem), raw in sorted(hitachi_info.items()):
        if not stem.endswith("_raw"):
            continue
        ann = hitachi_info.get((si, folder, stem[:-4]))
        if ann is None or ann["id"] == raw["id"] or any((t["annotated_id"], t["raw_id"]) == (ann["id"], raw["id"]) for t in twin_rows):      # one file under both names, or a pair that was copied as a pair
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
    if not micro:                                     # up to 1.4.0: exit code 0 and "Errors and warnings: none"
        errors.add("", f"no micrograph was found among the {len(files)} file(s) of the source folders: a Zeiss TIFF has the tag "
                   "CZ_SEM, a Hitachi image a text file with [SemImageFile] beside it (column kind of files.csv)")
        print(f"catalog: FAILED: {errors.rows[-1]['message']}")
    if "convert" not in getattr(cfg, "requested_steps", ()):        # it stays as it is, with the names of the conversion (known issue 504)
        former = former_names(optional_table(cfg, "convert", "conversion.csv"), micro, files)
        for row in former:
            errors.add(row["file"], row["message"], "warning", id_=row["id"])     # convert can be the next command; report fails
        if former:
            print(f"catalog: WARNING: convert/conversion.csv lists {len(former)} micrograph(s) under a former file name (names in catalog/errors.csv). "
                  f"Run all steps again: {fields.names_text(former)}")
    write_tables(errors, out_dir, [
        ("files.csv", [{k: f[k] for k in FILE_COLUMNS} for f in sorted(files, key=key)], FILE_COLUMNS),
        ("settings.csv", catalogue_settings(cfg), ["setting", "value"]),
        ("micrographs.csv", sorted(micro, key=key), fields.MICROGRAPH_COLUMNS),
        ("duplicates.csv", sorted(dup_rows, key=lambda d: (d["set_id"], d["file"])), DUP_COLUMNS),
        ("twins.csv", sorted(twin_rows, key=lambda d: (d["annotated_file"], d["raw_file"])), TWIN_COLUMNS),
        ("metadata_long.csv", sorted(meta_rows, key=lambda d: (d["id"], d["order"])), META_COLUMNS),
        ("missing_fields.csv", sorted(missing_rows, key=lambda d: (d["id"], d["field"])), MISSING_COLUMNS),
        ("databar.csv", sorted(db_rows, key=lambda d: d["id"]), DATABAR_COLUMNS),
        ("reader_notes.csv", sorted(note_rows, key=lambda d: (d["id"], d["note"])), NOTE_COLUMNS),
    ])
    note_version(out_dir)
    finish(out_dir, "catalog")
    n_ok = sum(1 for m in micro if m["status"] == "ok")
    print(f"catalog: {len(files)} files, {len(cands)} micrograph files, {len(micro)} unique "
          f"({n_ok} read), {len(twin_rows)} twin candidates, "
          f"{sum(1 for r in errors.rows if r['severity'] == 'error')} errors")
    for line in fields.calibration_lines(micro):
        print("catalog: " + line)
    for start, what in (("taken with the tilt correction", "image(s) taken with tilt correction, so that X and Y do not have the same scale for every surface"),
                        ("copies of this image have text files", "image(s) with equal copies whose text files say different things, for example another sample"),
                        ("a copy that was stopped or a bad part of a disk leaves such a hole", "picture(s) with a hole of zeros, probably damaged"),
                        ("TIFF could not be opened", "TIFF(s) left out, because they could not be opened"),
                        ("not a single micrograph, so it is skipped", "SmartSEM TIFF(s) left out, because they hold more than one image"),
                        ("present but not readable", "SmartSEM TIFF(s) left out, because their header could not be read"),
                        ("but its name does not end in .tif", "TIFF(s) left out, because their name does not end in .tif or .tiff"),
                        ("marked as turned or mirrored", "TIFF(s) marked as turned or mirrored: a viewer shows them in another position than the converted files"),
                        ("which exists with and without loss", "TIFF(s) stored with a compression that can lose grey values"),
                        ("read with the sidecar", "image(s) read with a sidecar of another name that names them"),
                        ("taken with beam deceleration, and the header", "image(s) taken with beam deceleration, without a landing energy in the header"),
                        ("files hold equal pixels", "image(s) whose pixels another file holds under another sample name"),
                        ("files hold these pixels", "image(s) whose pixels another file holds with another pixel size")):
        named = sorted({r["file"] for r in errors.rows if start in r["message"]})
        if named:
            print(f"catalog: WARNING: {len(named)} {what} (reasons in catalog/errors.csv): "
                  f"{fields.names_text([{'file': Path(f).name} for f in named])}")
    unused = [p for p in cfg.get("catalog", "on_calibration_mismatch_of") if p not in used_patterns]
    if unused:
        print(f"catalog: WARNING: catalog.on_calibration_mismatch_of names no micrograph with: {', '.join(unused)} (paths as in the column "
              "relpath of catalog/micrographs.csv; the first pattern that fits counts)")
    nameless = [{"file": r["file"]} for r in errors.rows if r["message"] == NOT_UTF8]
    if nameless:
        print(f"catalog: WARNING: {len(nameless)} file(s) not read, because the name is not UTF-8 text: {fields.names_text(nameless)}")
    taken = [f for f in files if str(f.get("note") or "").startswith("a copy in another format")]
    if taken:
        print(f"catalog: {len(taken)} picture(s) left out as copies in another format of the micrograph of the same name (their grey values rise and fall together, "
              f"which two recordings of one place can do as well): {fields.names_text(taken)}")
    alone = [f for f in files if f["kind"] == "other" and not f.get("note") and Path(f["file"]).suffix.lower() in PICTURE_EXT]
    if alone:                                         # a Hitachi picture whose text file was lost, or any other picture
        print(f"catalog: {len(alone)} JPEG or BMP file(s) are not named by a Hitachi sidecar, so they are not read (kind other in catalog/files.csv): "
              f"{fields.names_text(alone, 3)}")
    other = [f for f in files if f["kind"] == "tiff_other" and not f.get("note")]
    if other:
        print(f"catalog: {len(other)} TIFF file(s) are neither Zeiss SmartSEM files nor named by a Hitachi sidecar, so they are not "
              f"read (kind tiff_other in catalog/files.csv): {fields.names_text(other, 3)}")
    left = [f for f in files if str(f.get("note") or "").startswith("left out")]
    form = [f for f in left if "of another form" in f["note"]]
    left = [f for f in left if f not in form]
    if form:
        print(f"catalog: WARNING: {len(form)} image(s) left out, because the text file with their name has a form that is not read "
              f"(reasons in catalog/errors.csv): {fields.names_text(form)}")
    if left:
        print(f"catalog: WARNING: {len(left)} image(s) left out, because the sidecar with their name names another image "
              f"(reasons in catalog/errors.csv): {fields.names_text(left)}")
    return 1 if errors.failed else 0
