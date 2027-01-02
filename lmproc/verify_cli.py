# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.verify_cli - the step `verify`: check an existing OME-TIFF, written by any converter, against its vendor
source.

    python -m lmproc verify --source <vendor file> --series <n> --ome-tiff <file to check> --out <folder>
    lmproc verify ...                                   (the same, through the installed console script)

PURPOSE
    Runs on a file that ImProc did not necessarily write the same pixel and metadata comparison that `convert` runs
    on its own output (lmproc/verify.py): the source series is decoded with Bio-Formats and every plane hashed
    (SHA-256, C order); the file is read back with tifffile and with Bio-Formats; each plane, the plane count, the
    data type and sizes, the channel names, the pixel sizes, the dimension order, significant bits, time increment
    and units, and, since 1.4.1, the colour and the emission wavelength of each channel, the magnification of the
    objective and the acquisition date are compared; the OME-XML of the file is validated against the OME schema. The file that is checked
    is opened read-only: it is never written to, renamed or moved, and its SHA-256 before and after the run is
    recorded.

INPUTS
    --source    the vendor file (any format Bio-Formats reads; for a .vsi the .ets files must be beside it)
    --series    the series of the source that the file holds (0-based, as Bio-Formats counts them)
    --ome-tiff  the OME-TIFF to check
    --out       an output folder outside this repository and outside the folder of the source
    --jvm-heap  maximum Java heap (default 1g)
    --identical-bytes  the switch of every ImProc command line (also IMPROC_IDENTICAL_BYTES=1): the provenance
                record in <name>.verify.json then holds no run id or time (docs/PROVENANCE.md). This step embeds
                nothing into image files, so it changes only that record and the run block of the manifest.

OUTPUTS (in --out; an earlier output of the same name is moved to _superseded/, never overwritten)
    <name>.verify.json   the verification record: inputs and their SHA-256, versions, expected values, both
                         read-back records, the storage layout of the file by class, the outcome and the exit code
    <name>.verify.csv    one row per check: reader, fact, source_value, file_value, outcome
                         (outcome: pass, FAIL, not compared, harmless)
    improc_manifest.json the provenance manifest of the files this run wrote (docs/PROVENANCE.md)
    <name> is the file name of the checked OME-TIFF without .ome.tif / .tif.

REFERENCE
    The expected values are those that Bio-Formats decodes from the source. A value that the source does not
    state but the file does (a channel name, a pixel size and its unit, a time increment) is listed as not
    compared, with the value in the file: it neither passes nor fails. Values that `convert` takes from the
    vendor metadata where Bio-Formats has none (catalogue rules for some formats) are not used by this step.
    Since 1.4.1 the planes of a .lif, .nd2 or .ims are compared with those of the second decoder of `convert` first; when they
    differ, the source is refused, because a file with the same planes would not hold the image (KNOWN_ISSUES 176).
    Four exceptions. Bio-Formats can give a wrong pixel size (KNOWN_ISSUES 64, 65, 128, 146, 147): where it differs
    from the one that `catalog` reads in the file without Bio-Formats, the stated size is expected (expected_pixel_sizes).
    An image that has the size of Bio-Formats on an axis that is no length, or for which the file states none, fails
    (rows_of_sizes_not_given; KNOWN_ISSUES 127, 132, 133). Bio-Formats can give
    the channels of a confocal .lif the names of other channels (KNOWN_ISSUES 101): expected are those of the setting in the
    file (lmproc/lif_channels.py). Where that setting does not confirm them, or Bio-Formats gives no name at all, the names
    are not compared, and a line says so. DeltaT of an .oir time series and ExposureTime of a .czi are compared with the times
    that the file itself records (lmproc/plane_times.py; KNOWN_ISSUES 93, 104, 105): another time fails, and so does one that
    Bio-Formats gives and the file does not prove. DeltaT of a .czi fails when it is no time (more than two days before the
    start or ten years after it, no number, or the same at all time points; KNOWN_ISSUES 241) and the source has another, or none.
    A colour, an emission wavelength, a magnification or a date is compared when both the source and the file state it; one
    that the file leaves out is listed as not compared. The excitation wavelengths, and the emission wavelengths of a .vsi, are
    listed but not judged, because Bio-Formats can give them to other channels; a line names those that differ.

DIFFERENCES THAT DO NOT CHANGE THE IMAGE
    Reported by class and never a failure: lmproc.verify.HARMLESS_CLASSES (compression, tiling, strip layout, plane
    order on disk when every plane is found by its Z, C and T index, creator string, RGB sample layout, BigTIFF,
    a SignificantBits attribute left out while the source uses every bit of the pixel type, the name of the image,
    sub-resolutions).
    Any other difference in a fact named under PURPOSE fails. DeltaT and ExposureTime of the planes fail only where the source
    proves or disproves them (REFERENCE); of the other formats one that differs is listed and named in a line. Not looked at: the positions of the
    stage, the aperture, the gain, the pinhole and every other setting of the microscope.

LAYOUTS THAT `convert` NEVER WRITES
    handled:  sub-resolution pyramids in SubIFDs (only the full resolution is compared, and the record says so);
              BigTIFF; RGB samples stored planar or interleaved.
    refused (exit code 2, the layout named): a data set spread over several OME-TIFF files (TiffData that names
              another file, or the OME-XML in a companion file; a file that was renamed names itself, by its own
              UUID, and is compared, unless a file with its earlier name lies beside it); several series (Image elements) in one file;
              reduced-resolution copies in the main chain of image file directories; an RGB source stored as
              single-sample planes.

EXIT CODE
    0 verified; 1 not verified (at least one check failed, the pixel data of the checked file cannot be decoded, or
    the checked file changed during the run), or the run manifest could not be written;
    2 wrong command line (including a value of IMPROC_IDENTICAL_BYTES other than 0 or 1), unreadable input, a source
    file that is incomplete (since 1.4.1, lmproc/complete.py) or whose planes a second reader does not confirm, a refused layout, or an output folder that is refused; nothing is verified.

The comparison is the one `convert` runs on its own output (docs/lmproc/WORKFLOW.md, sections 3.2 and 3.3).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import datetime as dt
import hashlib
import json
import os
import sys
import time

import numpy as np

from . import __version__, complete
from . import verify as V
from .bf import ends_after_ctrl_c
from .czi_names import MOVED
from .czi_photos import cut_photo
from .plane_times import NOT_STATED, other_times

EXIT_VERIFIED, EXIT_NOT_VERIFIED, EXIT_REFUSED = 0, 1, 2
CSV_COLUMNS = ["reader", "fact", "source_value", "file_value", "outcome"]


class Refused(Exception):
    """Wrong input, unreadable input or a layout that is refused: exit code 2, nothing verified."""


def _sha256_file(path: str, chunk: int = 16 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


def _inside(path: str, folder: str) -> bool:
    p, r = os.path.normcase(os.path.realpath(path)), os.path.normcase(os.path.realpath(folder))
    return p == r or p.startswith(r.rstrip(os.sep) + os.sep)


def _stem(path: str) -> str:
    name = os.path.basename(path)
    for ext in (".ome.tiff", ".ome.tif", ".tiff", ".tif"):
        if name.lower().endswith(ext):
            return name[: -len(ext)]
    return name


# ---------------------------------------------------------------------------------------------------------------
# storage layout of the checked file (tifffile)
# ---------------------------------------------------------------------------------------------------------------
def inspect_layout(path: str) -> dict:
    """Storage properties of the file by class (HARMLESS_CLASSES), and the facts that decide a refusal."""
    import tifffile
    with tifffile.TiffFile(path) as tf:
        pages = list(tf.pages)
        p0 = pages[0]
        xml = tf.ome_metadata or ""
        lay = V.ome_plane_layout(xml, os.path.basename(path)) if xml else None
        if lay is not None:                                 # JSON-safe: (z, c, t) keys become [[z, c, t], ifd] pairs
            lay = dict(lay, plane_ifd=[[list(k), v] for k, v in sorted(lay["plane_ifd"].items())])
        creator = None
        if xml:
            import xml.etree.ElementTree as ET
            try:
                creator = ET.fromstring(xml).get("Creator")
            except Exception:
                creator = None
        return {
            "compression": sorted({str(getattr(p.compression, "name", p.compression)) for p in pages}),
            "tiling": sorted({f"{p.tilelength}x{p.tilewidth}" for p in pages if p.is_tiled}),
            "strip_layout": sorted({int(p.rowsperstrip) for p in pages if not p.is_tiled and p.rowsperstrip}),
            "creator": {"ome_creator": creator, "tiff_software": p0.software or None},
            "rgb_sample_layout": sorted({("planar" if int(p.planarconfig) == 2 else "interleaved")
                                         for p in pages if p.samplesperpixel > 1}),
            "bigtiff": bool(tf.is_bigtiff),
            "sub_resolutions": len(p0.subifds or ()),
            "reduced_in_main_chain": sum(bool(p.is_reduced) for p in pages),
            "samples_per_pixel": sorted({int(p.samplesperpixel) for p in pages}),
            "ifd_count": len(pages),
            "has_ome_xml": bool(xml),
            "ome": lay,
        }


def refusal(layout: dict, info: dict, folder: str = "") -> str:
    """'' when the layout can be compared, else the name of the refused layout and why. folder: that of the file."""
    lay = layout.get("ome") or {}
    earlier = lay.get("renamed_from")
    if earlier and folder and os.path.exists(os.path.join(folder, os.path.basename(earlier))):
        return (f"the file was renamed, its OME-XML gives its name as {earlier}, and a file of that name lies beside it: "
                "Bio-Formats would read that one in its place. Check a copy in a folder of its own")
    if lay.get("binary_only"):
        return "a data set spread over several files: the OME-XML is in a companion file (BinaryOnly)"
    if lay.get("other_files"):
        return ("a data set spread over several OME-TIFF files: TiffData refers to " +
                ", ".join(lay["other_files"][:5]))
    if lay.get("images", 0) > 1:
        return f"several series in one file ({lay['images']} Image elements); this step compares one series"
    if layout.get("reduced_in_main_chain"):
        return (f"{layout['reduced_in_main_chain']} reduced-resolution image file directories in the main chain "
                "(not SubIFDs): the planes cannot be told from their copies")
    if int(info.get("rgb_channel_count", 1)) > 1 and layout.get("samples_per_pixel") == [1]:
        return ("RGB source stored as single-sample planes: the samples of one source plane are spread over "
                "several image file directories")
    return ""


# ---------------------------------------------------------------------------------------------------------------
# the source side
# ---------------------------------------------------------------------------------------------------------------
def decode_source(src, s: int, max_band_bytes: int = 64 << 20) -> tuple:
    """(plane_hashes, plane_zct, band_rows): SHA-256 of every plane of series s as Bio-Formats decodes it (C order,
    interleaved samples; the digest equals that of the whole plane for any band height) and its (z, c, t)."""
    info = src.series_info(s)
    H, W = info["size_y"], info["size_x"]
    itemsize = np.dtype({"uint8": np.uint8, "int8": np.int8, "uint16": np.uint16, "int16": np.int16,
                         "uint32": np.uint32, "int32": np.int32, "float": np.float32,
                         "double": np.float64}[info["pixel_type"]]).itemsize
    row_bytes = W * max(1, info["rgb_channel_count"]) * itemsize
    band = max(1, min(H, max_band_bytes // max(1, row_bytes)))
    hashes, zct = [], []
    for i in range(info["image_count"]):
        h = hashlib.sha256()
        for y0 in range(0, H, band):
            h.update(np.ascontiguousarray(src.read_plane(s, i, 0, y0, W, min(band, H - y0))).tobytes())
        hashes.append(h.hexdigest())
        zct.append(tuple(int(v) for v in src.zct(s, i)))
    return hashes, zct, band


# ---------------------------------------------------------------------------------------------------------------
# table rows
# ---------------------------------------------------------------------------------------------------------------
def _fmt(v):
    if v is None:
        return ""
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)


def _rows_of(reader: str, rec: dict, info: dict, names: list, want_px: dict,
             no_name: str = "the source has no name for them") -> list:
    """One row per check of a read-back record. no_name: why a channel has no name to compare."""
    c, rows = rec.get("checks", {}), []

    def row(fact, src_v, file_v, outcome):
        rows.append(dict(reader=reader, fact=fact, source_value=_fmt(src_v), file_value=_fmt(file_v),
                         outcome=outcome))

    def pf(ok):
        return "pass" if ok else "FAIL"
    if isinstance(c.get("ifd_count"), list):
        row("image file directories", c["ifd_count"][1], c["ifd_count"][0], pf(c["ifd_count"][0] == c["ifd_count"][1]))
    elif isinstance(c.get("ifd_count"), dict):
        row("image file directories", None, None, "not compared: " + c["ifd_count"].get("not_compared", ""))
    if "planes_identical" in c:
        n_ok, n = c["planes_identical"]
        bad = c.get("mismatched_planes_zct") or c.get("mismatched_planes") or []
        row("planes identical (SHA-256)", n, n_ok, pf(n_ok == n and not bad) +
            ("" if not bad else f": planes {bad} (z, c, t) differ"))
    if "dtype" in c:
        want = {"float": "float32", "double": "float64"}.get(info["pixel_type"], info["pixel_type"])
        row("data type", c["dtype"][1], c["dtype"][0], pf(np.dtype(c["dtype"][0]).newbyteorder("=") == np.dtype(want)))
    if "yx" in c:
        row("size Y, X", c["yx"][1], c["yx"][0], pf(c["yx"][0] == c["yx"][1]))
    for k in ("series_count", "size_x", "size_y", "size_z", "size_c", "size_t", "image_count", "pixel_type",
              "rgb_channel_count"):
        if k in c:
            if k == "series_count":
                row("series in the file", 1, c[k], pf(c[k] == 1))
            else:
                row(k, c[k][1], c[k][0], pf(c[k][0] == c[k][1]))
    if "ome_xml_parsed" in c:
        row("OME-XML present and parsed", True, c["ome_xml_parsed"], pf(c["ome_xml_parsed"] is True))
    if "channel_names" in c:
        gaps = c.get("channel_names_not_compared") or []
        row("channel names", names, c["channel_names"], pf(c.get("channel_names_same")) +
            ("" if not gaps else f"; channels {gaps} not compared: {no_name}"))
    for ax, x in (c.get("physical_size_um") or {}).items():
        row(f"pixel size {ax.upper()} (um)", x.get("expected_um"), x.get("read_back_um"),
            pf(x.get("same")) if x.get("expected_um") is not None else
            "pass: neither states one" if x.get("read_back_um") is None else
            "not compared: the source states no value; the value in the file cannot be checked")
    facts = c.get("pixel_facts")
    if isinstance(facts, dict) and "not_compared" in facts:
        row("pixel facts", None, None, "not compared: " + facts["not_compared"])
    elif isinstance(facts, dict):
        for k, x in facts.items():
            if k == "units":
                for ax, u in x.items():
                    row(f"unit {ax.upper()}", u.get("expected"), u.get("read_back"),
                        "not compared: " + u["not_compared"] if "not_compared" in u else pf(u.get("same")))
            elif "not_compared" in x:
                row(k, x.get("expected"), x.get("read_back"), "not compared: " + x["not_compared"])
            elif not x.get("same") and x.get("harmless"):
                row(k, x.get("expected"), x.get("read_back"), "harmless: " + x["harmless"])
            else:
                row(k, x.get("expected"), x.get("read_back"), pf(x.get("same")))
    if c.get("rgb_sample_layout"):
        row("RGB sample layout", "interleaved", c["rgb_sample_layout"], "harmless: rgb_sample_layout")
    return rows


def layout_rows(layout: dict) -> list:
    """The storage layout by class: reported, never compared."""
    rows = []
    for cls in ("compression", "tiling", "strip_layout", "creator", "rgb_sample_layout", "bigtiff",
                "sub_resolutions"):
        v = layout.get(cls)
        if v in (None, [], 0, False):
            continue
        note = "harmless: " + cls
        if cls == "sub_resolutions":
            note += f" ({v} reduced copies; only the full resolution was compared)"
        rows.append(dict(reader="tifffile (layout)", fact=cls, source_value="", file_value=_fmt(v), outcome=note))
    return rows


# ---------------------------------------------------------------------------------------------------------------
# what the OME-XML says of the channels, the objective and the image (since 1.4.1, KNOWN_ISSUES 184)
# ---------------------------------------------------------------------------------------------------------------
NM_PER_UNIT = {"nm": 1.0, "µm": 1e3, "μm": 1e3, "um": 1e3, "mm": 1e6, "m": 1e9, "Å": 0.1, "pm": 1e-3}


def _colour(rgba) -> str:
    """An OME colour (red, green, blue and opacity in one signed number) as #RRGGBB: the opacity is not compared."""
    return "#" + f"{int(rgba) & 0xFFFFFFFF:08X}"[:6]


def description_of_the_source(src, s: int) -> dict:
    """{fact: value or None} of series `s` as lmproc.bf holds it: for each channel colour, emission_nm and excitation_nm (lists),
    magnification, name, date."""
    from ome.units import UNITS
    m, n = src.meta, int(src.meta.getChannelCount(s))

    def each(get, value):
        out = []
        for c in range(n):
            v = get(s, c)
            out.append(None if v is None else value(v))
        return out

    def nm_(v):
        x = v.value(UNITS.NANOMETER)
        return None if x is None else float(x.doubleValue())
    settings = m.getRoot().getImage(s).getObjectiveSettings()      # the getter of its ID raises where there is none
    magnification, lens = None, None if settings is None else settings.getID()
    for i in range(m.getInstrumentCount() if lens is not None else 0):
        for j in range(m.getObjectiveCount(i)):
            if str(m.getObjectiveID(i, j)) == str(lens) and m.getObjectiveNominalMagnification(i, j) is not None:
                magnification = float(m.getObjectiveNominalMagnification(i, j).doubleValue())
    name, date = m.getImageName(s), m.getImageAcquisitionDate(s)
    return {"colour": each(m.getChannelColor, lambda v: _colour(int(v.getValue().intValue()))),
            "emission_nm": each(m.getChannelEmissionWavelength, nm_), "excitation_nm": each(m.getChannelExcitationWavelength, nm_),
            "magnification": magnification, "name": None if name is None else str(name),
            "date": None if date is None else str(date.getValue())}


def description_of_the_file(xml: str) -> dict:
    """The same facts of the first image of an OME-XML text, as it is written there: an attribute that is left out is None."""
    import xml.etree.ElementTree as ET

    def tag(e):
        return e.tag.rsplit("}", 1)[-1]
    root = ET.fromstring(xml)
    image = next(e for e in root.iter() if tag(e) == "Image")
    channels = [e for p in image if tag(p) == "Pixels" for e in p if tag(e) == "Channel"]

    def waves(what):
        found = [(c.get(what), NM_PER_UNIT.get(c.get(what + "Unit", "nm"))) for c in channels]
        return [None if v is None or unit is None else float(v) * unit for v, unit in found]
    lens = next((e.get("ID") for e in image if tag(e) == "ObjectiveSettings"), None)
    power = next((e.get("NominalMagnification") for e in root.iter() if tag(e) == "Objective" and lens and e.get("ID") == lens), None)
    return {"colour": [None if c.get("Color") is None else _colour(c.get("Color")) for c in channels],
            "emission_nm": waves("EmissionWavelength"), "excitation_nm": waves("ExcitationWavelength"),
            "magnification": None if power is None else float(power), "name": image.get("Name"),
            "date": next(((e.text or "").strip() or None for e in image if tag(e) == "AcquisitionDate"), None)}


def _same_fact(a, b) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return abs(a - b) <= 1e-6 * max(abs(a), abs(b))
    return a == b


def _second(date):
    """A date and time to the second, in UTC when it has a zone; the text itself when it is none."""
    try:
        t = dt.datetime.fromisoformat(str(date).replace("Z", "+00:00"))
    except ValueError:
        return date
    return (t.astimezone(dt.timezone.utc) if t.tzinfo else t).replace(microsecond=0, tzinfo=None).isoformat()


def _same_time(a, b) -> bool:
    """To the second, and with one second more or less, because one program rounds the fraction of a second and another one cuts it off."""
    a, b = _second(a), _second(b)
    with contextlib.suppress(TypeError, ValueError):
        return abs(dt.datetime.fromisoformat(a) - dt.datetime.fromisoformat(b)) <= dt.timedelta(seconds=1)
    return a == b


def description_rows(stated: dict, found: dict, ext: str) -> list:
    """One row per fact that the source or the file states. FAIL where both state it and it differs; the name of the image is a
    harmless class; wavelengths that Bio-Formats can give to other channels are not judged (KNOWN_ISSUES 101; for a .vsi
    lmproc.convert.enrich_metadata)."""
    wrong = "Bio-Formats can give the wavelengths of a source to other channels"
    not_judged = {"excitation_nm": wrong, **({"emission_nm": wrong} if ext.lower() == ".vsi" else {})}
    labels = {"colour": "channel colours", "emission_nm": "emission wavelengths (nm)", "excitation_nm": "excitation wavelengths (nm)",
              "magnification": "magnification of the objective", "name": "image name", "date": "acquisition date"}
    rows = []
    for key, label in labels.items():
        a, b = stated[key], found[key]
        pairs = list(zip(a, b)) if isinstance(a, list) else [(a, b)]
        if all(x is None and y is None for x, y in pairs):
            continue
        both = [(x, y) for x, y in pairs if x is not None and y is not None]
        same = all(_same_time(x, y) if key == "date" else _same_fact(x, y) for x, y in both)
        if key == "name" and both:
            outcome = "pass" if same else "harmless: image_name"
        elif not both:
            outcome = f"not compared: the {'source' if all(x is None for x, _ in pairs) else 'file'} states none"
        elif key in not_judged:
            outcome = "pass" if same else f"not compared: differs, but {not_judged[key]}"
        else:
            outcome = ("pass" if same else "FAIL") + ("" if len(both) == len(pairs) else "; only the channels for which both state one")
        rows.append(dict(reader="OME-XML", fact=label, source_value=_fmt(a), file_value=_fmt(b), outcome=outcome))
    return rows


def _describe(src, series: int) -> tuple:
    """(description_of_the_source, ""), or ({}, why it could not be read): said in the table, never an error of the step."""
    try:
        return description_of_the_source(src, series), ""
    except Exception as err:
        return {}, f"{type(err).__name__}: {err}"[:200]


def _rows_of_the_description(stated: tuple, ome_tiff: str, source: str) -> list:
    import tifffile
    facts, error = stated
    try:
        with tifffile.TiffFile(ome_tiff) as tf:
            xml = tf.ome_metadata
        if facts and xml:
            return description_rows(facts, description_of_the_file(xml), os.path.splitext(source)[1])
        error = error or "the file carries no OME-XML"
    except Exception as err:
        error = f"{type(err).__name__}: {err}"[:200]
    return [dict(reader="OME-XML", fact="channel colours, wavelengths, magnification, date", source_value="", file_value="",
                 outcome=f"not compared: {error}")]


# ---------------------------------------------------------------------------------------------------------------
# the step
# ---------------------------------------------------------------------------------------------------------------
def check_out_folder(out: str, source: str, repo: str) -> None:
    """Refuse an output folder inside the repository or inside the folder of the source (as the other steps do)."""
    if _inside(out, repo):
        raise Refused(f"--out ({out}) is inside the code repository; choose a folder outside it")
    if _inside(out, os.path.dirname(os.path.abspath(source))):
        raise Refused(f"--out ({out}) is inside the folder of the source ({os.path.dirname(source)}); "
                      "choose a folder outside every source folder")


def pages_of_another_size(ome_tiff: str, info: dict) -> str:
    """The first page of the file whose directory states another height, width or number of samples than the source has
    ("page 1 states 2147483647 x 400 x 1 (Y, X, samples), ..."); "" when all agree. A damaged number of this kind makes a
    reader ask for more memory than there is, which is no lack of memory."""
    import tifffile
    want = (int(info["size_y"]), int(info["size_x"]), int(info.get("rgb_channel_count", 1) or 1))
    with tifffile.TiffFile(ome_tiff) as tf:
        for n, page in enumerate(tf.pages):
            page = page.aspage()
            found = (int(page.imagelength), int(page.imagewidth), int(page.samplesperpixel))
            if found != want:
                return (f"page {n} states {' x '.join(map(str, found))} (Y, X, samples), the source has "
                        f"{' x '.join(map(str, want))}")
    return ""


def expected_pixel_sizes(source: str, src, info: dict) -> tuple:
    """(sizes, check, rows): the pixel size per axis that the file must hold (as lmproc.verify.pixel_sizes_written gives
    it). It is the one that Bio-Formats gives for the source. It is compared with the second reading that `catalog` makes of the
    source (lmproc.catalog.stated_pixel_size), as `convert` does (check: lmproc.verify.check_pixel_size), and where the two differ
    the stated one is expected, with a row of the table that says so: Bio-Formats can give a wrong one (KNOWN_ISSUES 64, 65,
    128, 146, 147). An axis that is no length, or for which the source states none, has no expected size."""
    from .catalog import stated_pixel_size
    sizes, rows = V.pixel_sizes_written(info), []                        # no vendor value fills an empty field
    check = V.check_pixel_size(info, stated_pixel_size(src, info["series"]), os.path.splitext(source)[1])
    for ax, c in check["axes"].items():
        if c["outcome"] == "mismatch":
            sizes[ax] = {"um": c["vendor_um"], "source": "vendor_on_mismatch"}
            rows.append(dict(reader="source", fact=f"pixel size {ax.upper()} (um) that the source states",
                             source_value=_fmt(c["vendor_um"]), file_value="",
                             outcome=f"not compared: Bio-Formats gives {_fmt(c['bioformats_um'])} for the source, which "
                                     "is wrong; the file is compared with the stated value"))
        elif c["outcome"] == "no_length":
            sizes[ax] = {"um": None, "source": "none", "removed": c["reason"]}
    return sizes, check, rows


def rows_of_sizes_not_given(src, info: dict, check: dict, ver: dict) -> list:
    """Rows on the axes for which Bio-Formats gives no size, or one that is none (check["axes"]: no_length). FAIL where the file has
    the size of Bio-Formats all the same: a picture of the label in a .czi with the pixel size of the scan (KNOWN_ISSUES 127), or time
    as Y (KNOWN_ISSUES 132); in Z only for a stack, because nothing is measured with it in a single plane. Where the source states a
    size, the one in the file is compared with it. Another size was put in by somebody, and nothing can be said of it."""
    from .czi_pixel_size import PICTURE
    czi, wrong, rows = src.czi_pixel_sizes, {}, []
    if czi and czi.none.get(info["series"]) == PICTURE:
        wrong = {ax: (um, PICTURE) for ax, um in czi.removed[info["series"]].items()}
    if src.pixel_size_removed:                             # an .ims whose unit is no length
        wrong.update({ax: (um, src.pixel_size_removed) for ax, um in src.pixel_sizes_removed.get(info["series"], {}).items()})
    wrong.update({ax: (c["bioformats_um"], c["reason"]) for ax, c in check["axes"].items() if c["outcome"] == "no_length"})
    for ax, x in ((ver.get("checks") or {}).get("physical_size_um") or {}).items():
        found, stated = x.get("read_back_um"), (check["axes"].get(ax) or {}).get("vendor_um")
        row = dict(reader="source", source_value="", file_value=_fmt(found))
        if ax in wrong and (ax != "z" or info["size_z"] > 1) and V._same_size(found, wrong[ax][0]):
            rows.append({**row, "fact": f"pixel size {ax.upper()} (um) of an image for which none is known", "outcome": f"FAIL: {wrong[ax][1]}"})
        elif ax not in wrong and x.get("expected_um") is None and stated is not None:
            same = found is not None and V.relative_difference(found, stated) <= check["tolerance_relative"]
            rows.append({**row, "fact": f"pixel size {ax.upper()} (um) that the source states", "source_value": _fmt(stated),
                         "outcome": "not compared: Bio-Formats gives none, and the file has none" if found is None else "pass" if same else "FAIL"})
    return rows


def bits_of_the_source(src, series: int, ome_tiff: str, want: dict) -> list:
    """Bio-Formats writes 16 significant bits for an image of 12 bits in many .czi files (KNOWN_ISSUES 100), although it reads the 12 in the
    source. A file that holds this number is right: it becomes the expected one in `want`, and a row says so. Else no row, and nothing changes."""
    import tifffile
    try:
        with tifffile.TiffFile(ome_tiff) as tf:
            there = V.ome_xml_facts(tf.ome_metadata or "")["significant_bits"]
        src.reader.setSeries(series)
        stated = int(src.reader.getBitsPerPixel())
    except Exception:                                      # no OME-XML, or a damaged one: other checks say so
        return []
    usual = (want or {}).get("significant_bits")
    if usual is None or there is None or there == usual or there != stated:
        return []
    want["significant_bits"] = stated
    return [dict(reader="source", fact="significant bits that the source states", source_value=_fmt(stated), file_value=_fmt(there),
                 outcome=f"pass; Bio-Formats writes {usual} into an OME-TIFF")]


def rows_of_planes_not_held(second: dict) -> list:
    """The rows of the table for planes that the second reader did not find in the source as they stand in the output. The planes that it found are
    equal then ("pass"), and without these rows the table said nothing of the others (known issue 273)."""
    kinds = (("planes_not_recorded", "are not in the source, so there is nothing to compare them with"),
             ("planes_incomplete", "are only partly in the source; what is missing has nothing to be compared with"),
             ("planes_displaced", "hold the recorded pixels at another place than the source states"))
    blocks = "blocks_not_recorded", f"block(s) of the {second.get('chunks_in_planes') or 0:,} are not in the source: every reader gives zeros for them"     # .ims
    said = [(key, f"{second[key]:,} plane(s) {text}") for key, text in kinds if second.get(key)]
    said += [(blocks[0], f"{second['chunks_not_stored']:,} {blocks[1]}")] if second.get("chunks_not_stored") else []
    return [dict(reader=second["decoder"] or "second decoder", fact=key.replace("_", " ") + " (source)", source_value="", file_value="",
                 outcome=f"not compared: {text}") for key, text in said]


def second_reading(source: str, src, info: dict, zct: list, hashes: list) -> dict:
    """The record of the second decoder of `convert` (lmproc.verify.second_decoder_check) on the planes of the source. Up to 1.4.0 only an .ims
    had it here, and only with an untested release of Bio-Formats: an OME-TIFF with the mixed stacks of KNOWN_ISSUES 176 was `verified`."""
    from .bf import bf_version
    ext = os.path.splitext(source)[1].lower()
    occurrence, n = 0, src.series_count or None            # .nd2: a series for each position of the file
    if ext == ".lif":                                      # found by its name and place among the images of this name
        occurrence, n = V.lif_series_occurrence(src, info["series"])
    # imaris_cache and the release: an .ims that h5py did not compare is refused where Bio-Formats can give zeros (KNOWN_ISSUES 90, 91)
    return V.second_decoder_check(source, ext, info, zct, hashes, None, occurrence, n_series=n, imaris_cache=src.imaris_cache,
                                  bioformats=bf_version().get("bioformats"),
                                  source_facts=src.second_decode_facts() if hasattr(src, "second_decode_facts") else None)


def verify_file(source: str, series: int, ome_tiff: str) -> dict:
    """Compare `ome_tiff` with series `series` of `source`. Returns the record (without writing anything).
    Raises Refused for unreadable input or a refused layout."""
    from .bf import Source, out_of_java_heap
    t0 = time.time()
    for what, p in (("--source", source), ("--ome-tiff", ome_tiff)):
        if not os.path.isfile(p):
            raise Refused(f"{what} {p}: no such file")
    if os.path.samefile(source, ome_tiff):
        raise Refused(f"--source and --ome-tiff are the same file ({ome_tiff}): there is nothing to compare")
    try:                                                   # Bio-Formats can give zeros for what a source file does not hold
        found = complete.check(source)
    except OSError as err:
        raise Refused(f"--source {source}: cannot be read: {err}"[:400]) from None
    if found["outcome"] == complete.INCOMPLETE:
        raise Refused(f"--source {source}: {complete.why_not(found['reason'])}. Its planes can be wrong, so nothing was "
                      "compared with them"[:700])
    before = _sha256_file(ome_tiff)
    try:
        import tifffile
        with tifffile.TiffFile(ome_tiff) as tf:
            _ = len(tf.pages)
    except Exception as err:
        raise Refused(f"--ome-tiff {ome_tiff}: unreadable as TIFF: {type(err).__name__}: {err}"[:400]) from None
    try:
        src = Source(source)
    except Exception as err:
        raise Refused(f"--source {source}: Bio-Formats cannot read it: {type(err).__name__}: {err}"[:400]) from None
    with src:
        if not 0 <= series < src.series_count:
            raise Refused(f"--series {series}: the source has {src.series_count} series (0 to "
                          f"{src.series_count - 1})")
        info = src.series_info(series)
        cut = cut_photo(source, info)
        if cut:
            raise Refused(f"--source {source}: {cut}. Nothing was compared with it")
        layout = inspect_layout(ome_tiff)
        why = refusal(layout, info, os.path.dirname(os.path.abspath(ome_tiff)))
        if why:
            raise Refused(f"layout refused: {why}")
        used = {}
        try:
            for f in src.used_files():
                used[f] = _sha256_file(f)
        except OSError:
            used = {source: _sha256_file(source)}
        try:
            hashes, zct, band = decode_source(src, series)
        except Exception as err:
            raise Refused(f"--source {source}: Bio-Formats cannot decode series {series}: {type(err).__name__}: {err}"
                          [:400]) from None
        second = second_reading(source, src, info, zct, hashes)
        if second["passed"] is False:
            raise Refused(f"--source {source}: the planes that Bio-Formats gives for series {series} are not confirmed by a "
                          f"second reader, so nothing was compared with them: {second['reason']}"[:700])
        written, size_check, size_rows = expected_pixel_sizes(source, src, info)
        want_px = {ax: v["um"] for ax, v in written.items()}
        want_facts = V.expected_pixel_facts(src.pixel_facts(series), written)
        bits_row = bits_of_the_source(src, series, ome_tiff, want_facts)
        times = other_times(ome_tiff, src, series)
        lif = src.lif_channels.get(series) or {}           # a .lif: see lmproc.bf.Source._correct_lif_channels
        described = _describe(src, series)
    names = list(info["ome_channel_names"])
    no_name = "the source has no name for them"
    if lif.get("reason"):
        no_name = f"the setting in the source does not confirm the names that Bio-Formats gives ({lif['reason']})"
    elif any(lif.get("dyes") or []) and not any(names):
        no_name = "Bio-Formats gives no name for them; the setting in the source states " + ", ".join(
            f"{c}: {dye or 'no dye'}" for c, dye in enumerate(lif["dyes"]))
    t_src = time.time() - t0
    broken = []                                            # readers that cannot decode the pixel data of the file
    try:
        ver = V.verify_with_tifffile(ome_tiff, info, hashes, band, names, want_px, pixel_facts=want_facts,
                                     plane_zct=zct, source_gaps_not_compared=True)
    except MemoryError as err:                             # says nothing about the file, unless its own numbers are wrong
        wrong = pages_of_another_size(ome_tiff, info)
        if not wrong:
            raise Refused(f"--ome-tiff {ome_tiff}: the memory of the computer ran out while tifffile read it ({err})"
                          [:400]) from None
        ver = {"passed": False, "checks": {}, "error": f"{wrong}: {type(err).__name__}: {err}"[:400]}
        broken.append(("tifffile", ver["error"]))
    except Exception as err:                               # the header was read above: damaged pixel data
        ver = {"passed": False, "checks": {}, "error": f"{type(err).__name__}: {err}"[:400]}
        broken.append(("tifffile", ver["error"]))
    try:
        ver_bf = V.verify_with_bioformats(ome_tiff, info, hashes, band, names, want_px, pixel_facts=want_facts,
                                          plane_zct=zct, source_gaps_not_compared=True)
    except Exception as err:
        if ver["passed"] and out_of_java_heap(err):        # says nothing about the file: nothing was verified
            raise Refused(f"--ome-tiff {ome_tiff}: the Java heap ran out while Bio-Formats read it; run again with a "
                          f"larger --jvm-heap ({type(err).__name__}: {err})"[:400]) from None
        if ver["passed"] and isinstance(err, MemoryError):
            raise Refused(f"--ome-tiff {ome_tiff}: the memory of the computer ran out while Bio-Formats read it ({err})"
                          [:400]) from None
        if not broken:                                     # a file that it cannot open: nothing was compared with it
            try:                                           # a file that it opens has damaged pixel data
                with Source(ome_tiff):
                    pass
            except Exception:
                raise Refused(f"--ome-tiff {ome_tiff}: Bio-Formats cannot read it: {type(err).__name__}: {err}"[:400]) \
                    from None
        ver_bf = {"passed": False, "checks": {}, "error": f"{type(err).__name__}: {err}"[:400]}
        broken.append(("Bio-Formats", ver_bf["error"]))
    schema = _schema_valid(ome_tiff)
    after = _sha256_file(ome_tiff)
    unchanged = before == after
    passed = bool(ver["passed"] and ver_bf["passed"] and schema.get("valid") is True and unchanged)
    rows = ([dict(reader=reader, fact="pixel data can be decoded", source_value="", file_value=error, outcome="FAIL")
             for reader, error in broken]
            + [dict(reader="source", fact="the source file is whole", source_value=found["outcome"], file_value="",
                    outcome=f"not compared: {found['warning']}")] * bool(found["warning"])
            + [dict(reader=second["decoder"] or "second decoder", fact="planes of the source, by a second reader", source_value="", file_value="",
                    outcome="pass" if second["passed"] else f"{'FAIL' if second.get('planes_unreadable') else 'not compared'}: {second['reason']}")]
            + rows_of_planes_not_held(second)
            + size_rows + rows_of_sizes_not_given(src, info, size_check, ver)
            + [dict(reader="source", fact=f"{field} (s) of {plane}", source_value=_fmt(right), file_value=_fmt(there), outcome=outcome)
               for field, plane, right, there, outcome in times]
            + bits_row
            + _rows_of("tifffile", ver, info, names, want_px, no_name)
            + _rows_of("Bio-Formats", ver_bf, info, names, want_px, no_name)
            + _rows_of_the_description(described, ome_tiff, source)
            + [dict(reader="Bio-Formats", fact="OME-XML valid against the OME schema", source_value="",
                    file_value=_fmt(schema.get("valid")), outcome="pass" if schema.get("valid") is True else
                    "FAIL" + (": " + schema["error"] if schema.get("error") else ""))]
            + [dict(reader="sha256", fact="checked file unchanged by the run", source_value=before,
                    file_value=after, outcome="pass" if unchanged else "FAIL")]
            + layout_rows(layout))
    # the table and the outcome must agree: a failed check without a FAIL row gets one, and any FAIL row means
    # not verified (a guard against a check that the table does not show)
    if not passed and not any(r["outcome"].startswith("FAIL") for r in rows):
        rows.append(dict(reader="record", fact="a check of a read-back record failed", source_value="",
                         file_value="", outcome="FAIL: see verification in the JSON record"))
    passed = passed and not any(r["outcome"].startswith("FAIL") for r in rows)
    sub = layout.get("sub_resolutions") or 0
    return {
        "step": "lmproc verify",
        "status": "verified" if passed else "not verified",
        "exit_code": EXIT_VERIFIED if passed else EXIT_NOT_VERIFIED,
        "source": source, "source_series": series, "source_used_files_sha256": used,
        "source_check": found, "source_second_decoder": second,
        "checked_file": ome_tiff, "checked_file_sha256_before": before, "checked_file_sha256_after": after,
        "checked_file_unchanged": unchanged,
        "series_info": info, "plane_zct": zct, "plane_sha256": hashes,
        "expected": {"reference": "the metadata that Bio-Formats decodes from the source; a value the source "
                                  "does not state is not compared. The pixel size is the one that the source states "
                                  "where Bio-Formats gives another; an axis that is no length has none, nor a picture "
                                  "of the label or of the slide",
                     "channel_names": names, "physical_size": written, "pixel_facts": want_facts,
                     "pixel_size_check": size_check},
        "layout": layout,
        "resolution_compared": "full resolution only" + (f" ({sub} reduced copies in SubIFDs not compared)"
                                                         if sub else ""),
        "harmless_classes": V.HARMLESS_CLASSES,
        "verification": {"tifffile": ver, "bioformats": ver_bf, "ome_xml_schema_valid": schema,
                         "ome_xml_write_check": "not applicable: the text given to the writer of this file is not "
                                                "known; the read-backs compare the file with the source"},
        "rows": rows,
        "seconds": {"source_decode_hash": round(t_src, 2), "total": round(time.time() - t0, 2)},
    }


def _schema_valid(path: str) -> dict:
    """{"valid": bool or None, "error": text}: the file's OME-XML validated by the Bio-Formats OMEXMLService."""
    try:
        import tifffile
        with tifffile.TiffFile(path) as tf:
            xml = tf.ome_metadata
        if not xml:
            return {"valid": False, "error": "the file carries no OME-XML"}
        from loci.common.services import ServiceFactory
        from loci.formats.services import OMEXMLService
        service = ServiceFactory().getInstance(OMEXMLService)
        return {"valid": bool(service.validateOMEXML(xml)), "error": ""}
    except Exception as err:
        return {"valid": None, "error": f"{type(err).__name__}: {err}"[:200]}


def write_outputs(rec: dict, out: str) -> list:
    """Write <name>.verify.json and <name>.verify.csv into `out`; an earlier file of the same name is moved to
    _superseded/ (lmproc.convert.move_aside), never overwritten."""
    from .convert import move_aside
    os.makedirs(out, exist_ok=True)
    stem = _stem(rec.get("checked_file") or "unnamed")
    jp, cp = os.path.join(out, stem + ".verify.json"), os.path.join(out, stem + ".verify.csv")
    for p in (jp, cp):
        move_aside(p)
    rows = rec.pop("rows", [])
    with open(jp, "w", encoding="utf8") as fh:
        json.dump(rec, fh, indent=1, default=str, ensure_ascii=False)
    with open(cp, "w", encoding="utf8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in CSV_COLUMNS})
    rec["rows"] = rows
    return [jp, cp]


@ends_after_ctrl_c()
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="lmproc verify", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", required=True, help="the vendor file")
    ap.add_argument("--series", required=True, type=int, help="series of the source (0-based)")
    ap.add_argument("--ome-tiff", required=True, help="the OME-TIFF to check (opened read-only)")
    ap.add_argument("--out", required=True, help="output folder outside the repository and the source folder")
    ap.add_argument("--jvm-heap", default="1g")
    from improc import provenance as _prov
    _prov.add_identical_bytes_argument(ap)
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:                                # argparse: 0 for --help, 2 for a wrong command line
        return int(e.code or 0)
    _prov.show_every_name()
    try:
        _prov.identical_bytes_switch(a.identical_bytes)
    except ValueError as e:
        print(f"lmproc verify: refused: {e}", file=sys.stderr)
        return EXIT_REFUSED
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = os.path.abspath(a.out)
    try:
        check_out_folder(out, a.source, repo)
        if a.series < 0:
            raise Refused(f"--series {a.series}: must be 0 or more")
    except Refused as e:
        print(f"lmproc verify: refused: {e}", file=sys.stderr)
        return EXIT_REFUSED
    _prov.start_run(None)
    before = _prov.snapshot_roots([out])
    started = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    try:
        from .bf import bf_version, not_the_tested_bioformats, start_jvm
        start_jvm(a.jvm_heap)
        versions = {"lmproc": __version__, "python": sys.version.split()[0], **bf_version()}
        other_release = not_the_tested_bioformats(versions)
        if other_release:
            print(f"lmproc verify: WARNING: {other_release}", file=sys.stderr)
        import tifffile
        versions["tifffile"] = tifffile.__version__
    except Exception as e:
        print(f"lmproc verify: could not start, nothing was verified: {type(e).__name__}: {e}"[:500], file=sys.stderr)
        return EXIT_REFUSED
    try:
        rec = verify_file(os.path.abspath(a.source), a.series, os.path.abspath(a.ome_tiff))
    except Refused as e:
        rec = {"step": "lmproc verify", "status": "refused", "exit_code": EXIT_REFUSED, "reason": str(e),
               "source": os.path.abspath(a.source), "source_series": a.series,
               "checked_file": os.path.abspath(a.ome_tiff), "rows": []}
        print(f"lmproc verify: refused, nothing verified: {e}", file=sys.stderr)
    rec.update(started_utc=started, versions=versions, provenance=_prov.record("lmproc", "verify"))
    paths = write_outputs(rec, out)
    manifests = _prov.write_run_manifests([out], before, "lmproc", "verify", lambda *_: True)      # it moves its earlier files aside
    if rec["status"] != "refused":
        failed = [r for r in rec["rows"] if r["outcome"].startswith("FAIL")]
        second = rec["source_second_decoder"]
        if second.get("warning"):                          # blocks or planes of an .ims that the file does not hold
            print(f"lmproc verify: WARNING: {second['warning']}", file=sys.stderr)
        # the first line is often the only one that is read or kept, so it says itself that no second reader saw these planes
        print(("NOT VERIFIED" if rec["exit_code"] != EXIT_VERIFIED else "VERIFIED" if second["passed"] else "VERIFIED AGAINST BIO-FORMATS ALONE") +
              f": {rec['checked_file']} against {rec['source']} series {rec['source_series']}; "
              f"{len(rec['rows'])} checks, {len(failed)} failed; record {paths[0]}")
        for r in failed[:20]:
            print(f"  FAIL {r['reader']}: {r['fact']}: source {r['source_value'] or 'none'} file {r['file_value']}")
        if rec["source_check"]["warning"]:
            found = rec["source_check"]["warning"]
            print(f"  WARNING the source: {found}" + ("" if found.startswith(MOVED) else ". Compare it with the file that the microscope saved"))
        if not second["passed"]:                           # which formats have a second decoder: docs/lmproc/WORKFLOW.md, section 3.2, step 3 (e)
            print(f"  pixels of the source: NOT CONFIRMED: they rest on Bio-Formats alone: {second['reason']}")
        for r in rec["rows"]:
            if r["reader"] == "source" and r["fact"].startswith("pixel size ") and r["outcome"].startswith("not compared: Bio-Formats gives none"):
                print(f"  {r['fact']}: {r['source_value']} um; the checked file has none")
        gaps = {r["outcome"].split("; ", 1)[-1] for r in rec["rows"] if r["fact"] == "channel names" and "not compared" in r["outcome"]}
        for text in sorted(gaps):
            print(f"  channel names: {text}")
        for r in rec["rows"]:                              # not what the file leaves out: nothing in it is unchecked then
            if r["reader"] == "OME-XML" and r["outcome"].startswith("not compared") and "the file states none" not in r["outcome"]:
                print(f"  {r['fact']}: {r['outcome']}" + (f"; source {r['source_value'] or 'none'} file {r['file_value']}" if r["file_value"] else ""))
        for r in rec["rows"]:                              # times of the planes that nothing proves
            if r["reader"] == "source" and r["outcome"].startswith(("not compared: differs", NOT_STATED)):
                print(f"  {r['fact']}: {r['outcome']}; source {r['source_value'] or 'none'} file {r['file_value']}")
        stated = {r["fact"].split(" (um)")[0] for r in rec["rows"] if r["reader"] == "source"}
        for r in rec["rows"]:                              # a size that somebody put in, or that no reader of the source gives
            axis = r["fact"].split(" (um)")[0]
            if r["reader"] == "tifffile" and axis.startswith("pixel size ") and axis not in stated and r["file_value"] \
                    and r["outcome"].startswith("not compared"):
                print(f"  {axis}: NOT CHECKED: the source states none that ImProc can read; the file says {r['file_value']} um")
            if r["reader"] == "tifffile" and r["fact"] == "time_increment_s" and r["file_value"] and r["outcome"].startswith("not compared"):
                print(f"  time between time points: NOT CHECKED: the source states none, or the image has one time point; the file says {r['file_value']} s")
        expected = rec.get("expected") or {}
        for ax in "xy":                                    # a size that no second reading of the source confirmed: the file has it, nothing more
            c = ((expected.get("pixel_size_check") or {}).get("axes") or {}).get(ax) or {}
            um = ((expected.get("physical_size") or {}).get(ax) or {}).get("um")
            if um is not None and c.get("outcome") == "not_checked":
                print(f"  pixel size {ax.upper()}: NOT CONFIRMED: {um:.6g} um rests on one reading of the source: {c.get('reason')}")
    if manifests.failed and int(rec["exit_code"]) == EXIT_VERIFIED:
        # as in every arm since 1.2.0: a run whose manifest could not be written is not reported as a success
        print(f"lmproc verify: exit code 1: {len(manifests.failed)} run manifest(s) not written (reason above)",
              file=sys.stderr)
        return EXIT_NOT_VERIFIED
    return int(rec["exit_code"])


if __name__ == "__main__":
    sys.exit(main())
