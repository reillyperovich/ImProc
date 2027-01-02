# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.verify - the comparison of a written OME-TIFF with its decoded source (STEP 2, part 3 "VERIFY").

PURPOSE
    The functions that decide whether a conversion is verified. They read a written OME-TIFF back with two readers
    and compare what they find with what the source holds. `lmproc.convert` writes the file and calls them; they
    write nothing and never change the file they read.

    Moved here unchanged from `lmproc/convert.py` after 1.1.0, so that the comparison can be extended in one
    module and called on files that `convert` did not write. `lmproc.convert` still provides every name below
    under its old name, so existing imports keep working.

FUNCTIONS (inputs, outputs, parameters)
    pixel_sizes_written(info, enrich=None, filled=None) -> {"x", "y", "z": {"um", "source"}}
        info: the series description of `lmproc.bf.Source.series_info`; enrich: the vendor values of the catalogue;
        filled: the record of `convert.enrich_metadata`. The pixel size of each axis as the written OME-XML holds
        it (the Bio-Formats value of the source and, only where Bio-Formats gives none, the vendor value that
        `convert.enrich_metadata` fills in) and its source (PIXEL_SIZE_SOURCES). The only function that decides this value: the read-backs compare with it and the scale bar uses
        it (since after 1.1.0).
    expected_physical_um(info, enrich=None, filled=None) -> {"x", "y", "z": micrometres or None}
        The values of pixel_sizes_written(), without their sources.
    ome_xml_facts(xml) -> {"channel_names", "physical_um", "units_not_compared"}
        Channel names and pixel sizes (micrometres) of the first image of an OME-XML text, parsed as XML.
    verify_with_tifffile(path, info, plane_hashes, band_rows, chans, physical_um=None) -> record
        Read-back with tifffile: image file directory count, SHA-256 of every plane, data type, Y/X size,
        presence and parse of the OME-XML, channel names, pixel sizes. tifffile shares no code with Bio-Formats,
        but it is the library that wrote the file, with the same Deflate codec (imagecodecs, libdeflate): it shows
        that tifffile reads back what tifffile wrote (see READERS below).
    verify_with_bioformats(path, info, plane_hashes, band_rows, names, physical_um=None) -> record
        Read-back with Bio-Formats (OMETiffReader): series count, sizes, plane count, pixel type, samples per
        pixel, channel names, pixel sizes and the SHA-256 of every plane. Bio-Formats decoded the source too; its
        TIFF parser and Deflate codec (java.util.zip, zlib) are not those of the writer.
    ome_xml_write_check(path, given) -> record
        Check of the write (since after 1.1.0): the OME-XML block read back from disk equals, byte for byte, the
        text the writer was given (one documented normalisation: the trailing NUL of a TIFF ASCII field). It does
        not compare with the source; the read-backs do.
    expected_pixel_facts(source_facts, written=None), compare_pixel_facts(want, got)
        Dimension order, significant bits, time increment and the unit of every physical size: what the file must
        hold, and the comparison with what a reader exposes (a fact it does not expose is "not compared").
    ome_plane_layout(xml, file_name=None) -> {"images", "binary_only", "other_files", "dimension_order",
                                              "plane_ifd", "planes", "error"}
        Where each plane (Z, C, T) of the first image is stored, by the TiffData rules of the OME-TIFF
        specification (IFD, FirstZ/C/T, PlaneCount; without TiffData, IFD i = plane i in DimensionOrder); used by
        the verify step (lmproc/verify_cli.py) for files that other converters wrote.
    HARMLESS_CLASSES
        The differences that do not change the image, each with its reason. The verify step reports them by class
        and they never fail; `convert` does not use them.
    verify_with_tifffile / verify_with_bioformats keywords plane_zct and source_gaps_not_compared, and
    compare_pixel_facts keywords harmless and source_gaps_not_compared: used only by the verify step (planes
    found by Z, C and T; a value that the source does not state is not compared). `convert` passes none of them.
    second_decoder_check(path, ext, info, zct, bf_hashes, uid=None, occurrence=0, enabled=True, n_series=None,
                         source_facts=None) -> record
    second_decode_lif(path, info, zct, bf_hashes, uid=None, occurrence=0, lif=None, n_series=None) -> record
    lif_image_for_series(images, info, uid=None, occurrence=0, n_series=None) -> (image, how, reason)
    lif_series_occurrence(src, series) -> (occurrence, n_series)
    second_decode_nd2(path, info, zct, bf_hashes, nd=None) -> record
    nd2_layout(nd, info) -> (layout, reason)
    second_decode_ims(path, info, zct, bf_hashes, h5=None) -> record
    ims_layout(h5, info) -> (layout, reason)
    ims_chunks_not_stored(dataset, region) -> (not stored, in region)
        The second decode of the source (since after 1.1.0): for a Leica .lif, liffile, for a Nikon .nd2 (since
        1.2.0) the nd2 package, and for an Imaris .ims (since after 1.3.1) h5py, which share no code with
        Bio-Formats (see READERS below), decode every plane again and each must give the SHA-256 that Bio-Formats
        gave. Record
        {"decoder", "status" ("identical" | "MISMATCH" | "not compared"), "passed" (True | False | None),
        "reason", ...}; any other format, an image or series that the second decoder does not give as the same
        planes, or enabled=False is "not compared" (passed None). `convert` fails on "MISMATCH";
        lmproc.tools.crosscheck_lif runs the same comparison for a .lif. The formats of Zeiss (.czi, .lsm) and of
        Olympus (.oib, .oif, .oir) have their second decode in lmproc/second_decode.py (since after 1.4.2).
    check_pixel_size(info, vendor, ext=None, tolerance=None) -> record
        The check of the pixel size against the vendor metadata (since after 1.1.0): per axis, the Bio-Formats
        value against the vendor value that the catalogue read without Bio-Formats' pixel-size code
        (lmproc.catalog): for a .lif, from the LAS X XML as liffile reads it (parsed with xml.etree; Bio-Formats
        parses it with javax.xml); for a .vsi, the cellSens "Calibration" entry, which Bio-Formats itself reads
        into its original metadata and which, in Bio-Formats, comes from the numbers that also set its pixel
        size (CellSensReader.readTags, tag 2019): for a .vsi the check covers Bio-Formats' step from that entry to
        the OME pixel size, not its reading of the file. Record
        {"outcome" ("ok" | "mismatch" | "not_checked"), "tolerance_relative", "tolerance_reason", "vendor_source",
        "convention", "axes": {axis: {"bioformats_um", "vendor_um", "relative_difference", "outcome", "reason"}}};
        `convert` adds "policy" (convert.on_pixel_size_mismatch: PIXEL_SIZE_POLICIES) and "refused". What was put right or taken out in a .czi when the
        file was opened (lmproc.czi_pixel_size) is in the record under "enriched".
        Tolerance per format (pixel_size_tolerance; the reasons are in PIXEL_SIZE_TOLERANCE_REASON_BY_FORMAT): .lif, .vsi and .czi
        1e-9, .ims 1e-6; any other format PIXEL_SIZE_REL_TOLERANCE = 1e-4, provisional (TODO), used by no check today.
    Each record is a dict {"reader", "checks", "passed"}; "passed" is True only if every compared fact agrees.
    plane_hashes: the SHA-256 (hex) of each source plane in C order, IFD i = plane i. band_rows: rows read at a
    time for large planes (memory bound only; the digest is the same for any band height).

READERS (what they share; checked 2026-12-13 with Bio-Formats 8.0.0, tifffile 2026.3.3 and imagecodecs 2026.3.6, Linux x86-64;
    for the versions named here only the metadata of the packages were read again, 2026-12-25; Windows and macOS: TODO; for
    the readers of .czi, .lsm, .oib, .oif and .oir see lmproc/second_decode.py)
    Bio-Formats 9.0.0 (decodes the source; read-back with Bio-Formats): Java, the Open Microscopy Environment,
        LIFReader GPL-2.0-or-later. Reads the pixels of a .lif as raw bytes at the plane's offset (no codec),
        parses the LAS X XML with javax.xml, inflates TIFF Deflate with java.util.zip (ome.codecs.ZlibCodec;
        zlib 1.3.2 in this environment).
    tifffile 2026.12.12 (writes the file; read-back with tifffile): Python, Christoph Gohlke, BSD-3-Clause; TIFF
        Deflate in both directions with imagecodecs 2026.11.11 (same author) and libdeflate 1.26.
    nd2 0.12.1 (second decode of a .nd2, since 1.2.0): Python and NumPy, Talley Lambert, BSD-3-Clause; pure
        Python (no compiled code in the package). Reads the chunk map of the file and each frame's bytes with
        its own code (uncompressed frames in place, lossless ones inflated with Python's zlib), stepping from row
        to row by the row length in bytes that the file states (widthBytes); Bio-Formats computes that
        padding instead. A frame that the chunk map does not list is given as zeros. No Bio-Formats code. It
        requires dask, ome-types (pydantic, xsdata) and resource-backed-dask-array, none of which takes part in
        reading a frame; old (JPEG 2000) .nd2 files need imagecodecs. Shared with Bio-Formats: for lossless
        frames, the zlib library (Python's zlib module here, java.util.zip there), not traced (TODO).
    liffile 2026.2.16 (second decode of a .lif): Python and NumPy, Christoph Gohlke, BSD-3-Clause; requires NumPy
        only. Reads the pixels of a .lif as raw bytes at the frame's offset and parses the LAS X XML with
        xml.etree. No Bio-Formats code. It carries adapted copies of tifffile helpers (9 of its 27 top-level
        definitions have a namesake in tifffile, none identical); two run on every frame (create_output,
        product). It imports imagecodecs when installed but uses it, and tifffile, only for XLIF files; a traced
        frame read of a .lif ran no tifffile or imagecodecs code.
    h5py 3.16.0 with HDF5 2.0.0, and hdf5plugin 7.1.0 for the LZ4 filter 32004 (second decode of an Imaris .ims,
        when installed): Python bindings of the HDF5 C library (h5py BSD-3-Clause; its wheels bundle HDF5,
        licence of The HDF Group); hdf5plugin (MIT; each filter it bundles keeps its own open-source licence, as
        its documentation lists) registers compression filters that HDF5 itself lacks. Checked
        on 2026-12-23 in the pinned LmProc environment with these two added by pip. Bio-Formats reads an
        .ims with ImarisHDFReader through its NetCDFService, that is the pure-Java HDF5 reader of netCDF-Java
        (Unidata) bundled in bioformats_package.jar (its jhdf5 copy of the C library is not used for .ims): the
        two readers share no HDF5 code. Shared with Bio-Formats: the format as Imaris writes it, and for
        Deflate-compressed chunks the zlib lineage (java.util.zip there). Bio-Formats reads the LZ4 filter from
        8.1.0, with a decoder in Java (io.airlift aircompressor): no LZ4 code is shared.
    Shared by every comparison: ImProc's own code (SHA-256 from hashlib over NumPy arrays in C order; the pairing
    of planes by Z, C and T) and the operating system's file reads. liffile and Bio-Formats (and nd2 and
    Bio-Formats) interpret the same format as the vendor writes it, so a misreading of the format that both make
    is not found by the second decode.
    Details: docs/lmproc/WORKFLOW.md, section 3.2, "What the three readers share".

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import contextlib
import functools
import hashlib
import itertools
import json
import math
import os

import numpy as np

from .bf import BIOFORMATS, IMARIS_CACHE_NOT_OFF, Source
from .czi_names import NEVER_RECORDED
from .second_decode import BF_NUMPY_DTYPES, READERS, TiffReader, is_tiff, second_decode

_UM_PER_UNIT = {"µm": 1.0, "μm": 1.0, "um": 1.0, "nm": 1e-3, "pm": 1e-6, "Å": 1e-4, "mm": 1e3, "cm": 1e4,
                "dm": 1e5, "m": 1e6, "fm": 1e-9, "in": 25400.0}       # micro sign and Greek mu both occur; other units are not compared


def _same_size(a, b) -> bool:
    """Two physical sizes in micrometres are the same value (the XML holds the full decimal form of a double)."""
    return a is not None and b is not None and math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=0.0)


# Where the pixel size written into the OME-XML comes from (conversion.json "physical_size_written", the
# projection sidecar, scale_bars.csv and the PNG text). "none": no length that converts to micrometres is written.
PIXEL_SIZE_SOURCES = ("bioformats", "bioformats_corrected", "vendor", "vendor_on_mismatch", "none")
# filled-record key of an axis whose Bio-Formats value was replaced by the vendor value on a mismatch
# (convert.on_pixel_size_mismatch: vendor; see check_pixel_size)
REPLACED_ON_MISMATCH = "Pixels.PhysicalSize{AX}(replaced on mismatch)"
# filled-record key of an axis whose Bio-Formats value was left out, because the axis is no length in this image (time in a line scan, for
# example) or the file states none (vendor_pixel_size["no_length"]; see check_pixel_size)
REMOVED_NO_LENGTH = "Pixels.PhysicalSize{AX}(removed)"


def pixel_sizes_written(info: dict, enrich: dict | None = None, filled: dict | None = None) -> dict:
    """The pixel size of each axis as the written OME-XML holds it, and where the value comes from.

    The one place that decides this value: `convert.convert_series` uses it for the read-back comparison and for
    the value saved for the scale bar, so the bar and the OME-XML always carry the same number.

    Returns {"x" | "y" | "z": {"um": micrometres or None, "source": one of PIXEL_SIZE_SOURCES}}.
    Rule (that of `convert.enrich_metadata`): the value of the source as Bio-Formats gives it; only where Bio-Formats
    gives none, the vendor value that the catalogue parsed (`enrich`) fills the empty field.
    filled: the record returned by `convert.enrich_metadata` (keys "Pixels.PhysicalSizeX" and so on). When given,
    the vendor value counts for exactly the axes listed there, that is, for what was written. When None, the rule
    above is applied to `info` and `enrich`. An axis listed under REPLACED_ON_MISMATCH (the vendor value written
    over the Bio-Formats value because convert.on_pixel_size_mismatch is `vendor`; since after 1.1.0) has the
    source "vendor_on_mismatch" and the value enrich["physical_size_<axis>_um"]. An axis of a .czi that lmproc.czi_pixel_size put
    right when the file was opened (`info` has the right value) has the source "bioformats_corrected"."""
    enrich = enrich or {}
    out = {}
    for ax in ("x", "y", "z"):
        key = f"physical_size_{ax}_um"
        bf = info.get(key)
        if filled is not None and REPLACED_ON_MISMATCH.format(AX=ax.upper()) in filled:
            out[ax] = {"um": float(enrich[key]), "source": "vendor_on_mismatch"}
            continue
        if filled is not None and REMOVED_NO_LENGTH.format(AX=ax.upper()) in filled:
            out[ax] = {"um": None, "source": "none", "removed": filled[REMOVED_NO_LENGTH.format(AX=ax.upper())]}
            continue
        if filled is not None:
            vendor = f"Pixels.PhysicalSize{ax.upper()}" in filled
        else:
            vendor = bf is None and bool(enrich.get(key))
        if vendor:
            out[ax] = {"um": float(enrich[key]), "source": "vendor"}
        elif bf is not None:
            corrected = f"Pixels.PhysicalSize{ax.upper()}(corrected)" in (filled or {})
            out[ax] = {"um": bf, "source": "bioformats_corrected" if corrected else "bioformats"}
        elif "Pixels.PhysicalSize(removed)" in (filled or {}):       # when the file was opened (lmproc.bf, lmproc.czi_pixel_size)
            out[ax] = {"um": None, "source": "none", "removed": filled["Pixels.PhysicalSize(removed)"]}
        else:
            out[ax] = {"um": None, "source": "none"}
    return out


def expected_physical_um(info: dict, enrich: dict | None = None, filled: dict | None = None) -> dict:
    """The pixel sizes that the written OME-XML must hold, {"x", "y", "z": micrometres or None}: the values of
    pixel_sizes_written() (the value of the source as Bio-Formats gives it and, only where Bio-Formats gives none,
    the vendor value that enrich_metadata() fills in)."""
    return {ax: v["um"] for ax, v in pixel_sizes_written(info, enrich, filled).items()}


_S_PER_UNIT = {"s": 1.0, "ms": 1e-3, "µs": 1e-6, "μs": 1e-6, "ns": 1e-9, "ps": 1e-12, "min": 60.0, "h": 3600.0,
               "d": 86400.0}               # TimeIncrement units with a fixed length in seconds; others are not compared


def ome_xml_facts(xml: str) -> dict:
    """Facts of the first image of an OME-XML block, parsed as XML (so names with characters that XML escapes
    compare as the names they are).

    channel_names; physical_um: the physical pixel sizes in micrometres (a size whose unit is not in _UM_PER_UNIT
    is None, with "<axis>:<unit>" in "units_not_compared"); and, since after 1.1.0, dimension_order,
    significant_bits, time_increment_s (seconds; a unit not in _S_PER_UNIT gives None and "T:<unit>" in
    "units_not_compared") and units: the unit of each physical size ("x", "y", "z") and of the time increment
    ("t") as written, or the OME default ("µm", "s") when a value is given without a unit, or None without a value."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(xml)
    pixels = next((e for e in root.iter() if e.tag.rsplit("}", 1)[-1] == "Pixels"), None)
    if pixels is None:
        raise ValueError("the OME-XML has no Pixels element")
    names = [e.get("Name") for e in pixels if e.tag.rsplit("}", 1)[-1] == "Channel"]
    sizes, skipped, units = {}, [], {}
    for ax in ("X", "Y", "Z"):
        raw, unit = pixels.get(f"PhysicalSize{ax}"), pixels.get(f"PhysicalSize{ax}Unit", "µm")
        units[ax.lower()] = None if raw is None else unit
        if raw is None:
            sizes[ax.lower()] = None
        elif unit in _UM_PER_UNIT:
            sizes[ax.lower()] = float(raw) * _UM_PER_UNIT[unit]
        else:
            sizes[ax.lower()] = None
            skipped.append(f"{ax}:{unit}")
    raw_t, unit_t = pixels.get("TimeIncrement"), pixels.get("TimeIncrementUnit", "s")
    units["t"] = None if raw_t is None else unit_t
    t_s = None
    if raw_t is not None:
        if unit_t in _S_PER_UNIT:
            t_s = float(raw_t) * _S_PER_UNIT[unit_t]
        else:
            skipped.append(f"T:{unit_t}")
    sb = pixels.get("SignificantBits")
    return {"channel_names": names, "physical_um": sizes, "units_not_compared": skipped,
            "dimension_order": pixels.get("DimensionOrder"),
            "significant_bits": None if sb is None else int(sb),
            "time_increment_s": t_s, "units": units}


# ---------------------------------------------------------------------------------------------------------------
# Facts of the Pixels element beyond sizes, pixels and names (since after 1.1.0)
# ---------------------------------------------------------------------------------------------------------------
PIXEL_FACTS = ("dimension_order", "significant_bits", "time_increment_s", "units")


def expected_pixel_facts(source_facts: dict | None, written: dict | None = None) -> dict | None:
    """The facts that the written OME-XML must hold: those of the source (`lmproc.bf.Source.pixel_facts`), with
    the unit of an axis whose pixel size was filled or replaced from the vendor metadata set to the unit it was written in
    (micrometres; `written` = pixel_sizes_written()). None when the source gives no facts."""
    if source_facts is None:
        return None
    want = {k: source_facts.get(k) for k in PIXEL_FACTS}
    units = dict(source_facts.get("units") or {})
    for ax, v in (written or {}).items():
        if v.get("source") in ("vendor", "vendor_on_mismatch"):       # Bio-Formats gives a very small length in nm
            units[ax] = "µm"
        elif v.get("removed"):
            units[ax] = None
    want["units"] = {k: units.get(k) for k in ("x", "y", "z", "t")}
    return want


def compare_pixel_facts(want: dict | None, got: dict, harmless: dict | None = None,
                        source_gaps_not_compared: bool = False) -> tuple[dict, bool]:
    """Compare the facts that a reader exposes (`got`, same keys as PIXEL_FACTS) with the expected ones.

    Returns (record, ok). Per fact: {"expected", "read_back", "same"}. A fact the reader does not expose (key
    absent from `got`) is recorded as {"not_compared": reason} and does not count as passed or failed. With
    want None, nothing is compared and the record says so. harmless: {fact: class}; a difference in such a fact
    is recorded with "harmless": class and does not fail (used by the verify step for the dimension order when
    the planes are matched by their Z, C and T index; see HARMLESS_CLASSES). source_gaps_not_compared (the verify
    step): a fact, or the unit of an axis, that the source does not state (expected None) while the file does is
    recorded as {"expected": None, "read_back": value, "not_compared": reason} and neither passes nor fails;
    False (convert): compared, as before."""
    gap = "the source states no value; the value in the file cannot be checked"
    if want is None:
        return {"not_compared": "no expected values were given"}, True
    harmless = harmless or {}
    rec, ok = {}, True
    for k in PIXEL_FACTS:
        if k not in got:
            rec[k] = {"not_compared": "not exposed by this reader"}
            continue
        w, g = want.get(k), got.get(k)
        if k == "units":
            sub = {}
            for ax in ("x", "y", "z", "t"):
                wa, ga = (w or {}).get(ax), (g or {}).get(ax)
                if source_gaps_not_compared and wa is None and ga is not None:
                    sub[ax] = {"expected": None, "read_back": ga, "not_compared": gap}
                    continue
                same = wa == ga
                sub[ax] = {"expected": wa, "read_back": ga, "same": bool(same)}
                ok &= same
            rec[k] = sub
            continue
        if source_gaps_not_compared and w is None and g is not None:
            rec[k] = {"expected": None, "read_back": g, "not_compared": gap}
            continue
        if k == "time_increment_s":
            same = (w is None and g is None) or _same_size(w, g)
        else:
            same = w == g
        rec[k] = {"expected": w, "read_back": g, "same": bool(same)}
        if not same and k in harmless:
            rec[k]["harmless"] = harmless[k]
            continue
        ok &= same
    return rec, bool(ok)


# ---------------------------------------------------------------------------------------------------------------
# Where each plane is on disk, from the OME-XML (since after 1.1.0; used by the verify step for files that other
# converters wrote, whose image file directories need not follow the plane order of the source)
# ---------------------------------------------------------------------------------------------------------------
# Differences that do not change the image. The verify step reports them by class and they never fail the check;
# any other difference in a fact that it compares fails (docs/lmproc/WORKFLOW.md, section 3.8, names what it does not
# compare). Each entry states why the class cannot change a pixel or a compared fact.
HARMLESS_CLASSES = {
    "compression": "lossless compression of the stored planes: the planes are compared after decoding",
    "tiling": "tiles or strips of another size: the planes are compared after decoding, as whole planes",
    "strip_layout": "rows per strip: the planes are compared after decoding, as whole planes",
    "plane_order_on_disk": "the order of the image file directories, and the DimensionOrder that describes it, "
                           "when every plane is found by its Z, C and T index (TiffData) and is identical",
    "creator": "the Creator attribute of the OME-XML and the Software tag: they name the writer, not the image",
    "rgb_sample_layout": "samples of an RGB plane stored planar (separate) instead of interleaved: compared after "
                         "reordering to interleaved, the order in which the source is decoded",
    "bigtiff": "BigTIFF (64-bit offsets) instead of classic TIFF: a container property",
    "significant_bits_unstated": "no SignificantBits attribute in the file while the source uses every bit of the "
                                 "pixel type: the attribute is optional in the OME schema (2016-06) and a value "
                                 "equal to the width of the type says nothing the pixel type does not; a smaller "
                                 "source value that the file leaves out still fails",
    "image_name": "the name of the image is given by the program that writes the file (tifffile writes Image0): it changes no "
                  "pixel and no other fact",
    "sub_resolutions": "reduced-resolution copies in SubIFDs: only the full resolution is compared, and the record "
                       "says so",
}


def _zct_of_index(i: int, order: str, sizes: dict) -> tuple:
    """Z, C, T of plane index `i` for a DimensionOrder such as "XYCZT" (the first letter after XY varies fastest)."""
    coords = {}
    for d in order[2:]:
        coords[d] = i % sizes[d]
        i //= sizes[d]
    return coords["Z"], coords["C"], coords["T"]


def _index_of_zct(z: int, c: int, t: int, order: str, sizes: dict) -> int:
    idx, mult = 0, 1
    for d, v in zip(order[2:], [{"Z": z, "C": c, "T": t}[d] for d in order[2:]]):
        idx += v * mult
        mult *= sizes[d]
    return idx


def ome_plane_layout(xml: str, file_name: str | None = None) -> dict:
    """The layout of the planes of an OME-TIFF as its OME-XML describes it.

    Returns {"images": number of Image elements, "binary_only": True when the OME-XML is in a companion file,
    "other_files": file names (or UUIDs) of other files that TiffData refers to, "renamed_from": the name that the
    file gives itself (the UUID is its own) when that is not file_name, else "", "dimension_order",
    "plane_ifd": {(z, c, t): IFD index} for the first image, "planes": number of planes, "error": text or ""}.
    TiffData rules of the OME-TIFF specification: IFD defaults to 0, FirstZ/C/T to 0; PlaneCount defaults to 1
    when IFD is given, else to every remaining plane; without TiffData, IFD i holds plane i in DimensionOrder.
    C counts channels (an RGB channel with three samples is one)."""
    import xml.etree.ElementTree as ET
    out = {"images": 0, "binary_only": False, "other_files": [], "renamed_from": "", "dimension_order": None,
           "plane_ifd": {}, "planes": 0, "error": ""}
    try:
        root = ET.fromstring(xml)
    except Exception as err:
        out["error"] = f"{type(err).__name__}: {err}"[:200]
        return out
    tag = lambda e: e.tag.rsplit("}", 1)[-1]                               # noqa: E731
    out["binary_only"] = any(tag(e) == "BinaryOnly" for e in root)
    images = [e for e in root if tag(e) == "Image"]
    out["images"] = len(images)
    pixels = next((e for e in images[0] if tag(e) == "Pixels"), None) if images else None
    if pixels is None:
        out["error"] = "no Image with a Pixels element"
        return out
    order = pixels.get("DimensionOrder", "XYZCT")
    chans = [e for e in pixels if tag(e) == "Channel"]
    spp = int(chans[0].get("SamplesPerPixel", 1)) if chans else 1
    sizes = {"Z": int(pixels.get("SizeZ", 1)), "T": int(pixels.get("SizeT", 1)),
             "C": max(1, int(pixels.get("SizeC", 1)) // max(1, spp))}
    n = sizes["Z"] * sizes["C"] * sizes["T"]
    out.update(dimension_order=order, planes=n)
    root_uuid = (root.get("UUID") or "").strip()
    tds = [e for e in pixels if tag(e) == "TiffData"]
    if not tds:
        out["plane_ifd"] = {_zct_of_index(i, order, sizes): i for i in range(n)}
        return out
    own_names = set()
    for td in tds:
        uu = next((e for e in td if tag(e) == "UUID"), None)
        if uu is not None:
            fn = (uu.get("FileName") or "").strip()
            val = (uu.text or "").strip()
            if fn and file_name and fn != file_name and val and val == root_uuid:
                own_names.add(fn)                              # its own UUID under another name: it was renamed
            elif fn and file_name and fn != file_name:
                out["other_files"].append(fn)
            elif not fn and val and root_uuid and val != root_uuid:
                out["other_files"].append(val)
        ifd = int(td.get("IFD", 0))
        start = _index_of_zct(int(td.get("FirstZ", 0)), int(td.get("FirstC", 0)), int(td.get("FirstT", 0)),
                              order, sizes)
        pc = td.get("PlaneCount")
        pc = int(pc) if pc is not None else (1 if td.get("IFD") is not None else n - start)
        for k in range(pc):
            if start + k < n:
                out["plane_ifd"][_zct_of_index(start + k, order, sizes)] = ifd + k
    if len(own_names) == 1:
        out["renamed_from"] = own_names.pop()
    else:                                                      # one UUID for files of several names: not one file
        out["other_files"] += own_names
    out["other_files"] = sorted(set(out["other_files"]))
    return out


# ---------------------------------------------------------------------------------------------------------------
# Check of the write: the OME-XML block on disk is the text the writer was given (since after 1.1.0)
# ---------------------------------------------------------------------------------------------------------------
OME_XML_WRITE_CHECK_NORMALISATION = (
    "one trailing NUL byte removed from the ImageDescription read back: the terminator that the TIFF "
    "specification requires at the end of an ASCII field, which the writer adds")


def ome_xml_write_check(path: str, given: bytes) -> dict:
    """Read the OME-XML block (ImageDescription of the first image file directory) back from disk as raw bytes
    and compare it byte for byte with the text the writer was given.

    This checks the WRITE: it shows that the file holds the text the writer was given, not that the text agrees
    with the source (the read-backs compare the source). The one normalisation is OME_XML_WRITE_CHECK_NORMALISATION.
    Returns {"check": "ome_xml_write_check", "given_sha256", "read_back_sha256", "given_bytes", "read_back_bytes",
    "normalisation", "normalisation_applied", "passed"}; "error" names why the block could not be read."""
    import tifffile
    given = bytes(given)
    out = {"check": "ome_xml_write_check", "given_sha256": hashlib.sha256(given).hexdigest(),
           "given_bytes": len(given), "read_back_sha256": None, "read_back_bytes": None,
           "normalisation": OME_XML_WRITE_CHECK_NORMALISATION, "passed": False}
    try:
        with tifffile.TiffFile(path) as tf:
            tag = tf.pages[0].tags.get(270)            # ImageDescription
            if tag is None:
                out["error"] = "the first image file directory has no ImageDescription"
                return out
            fh = tf.filehandle
            fh.seek(tag.valueoffset)
            raw = fh.read(tag.count)
    except Exception as err:                              # a file that cannot be opened passes nothing
        out["error"] = f"{type(err).__name__}: {err}"[:200]
        return out
    applied = raw.endswith(b"\x00")
    if applied:
        raw = raw[:-1]
    out.update(read_back_sha256=hashlib.sha256(raw).hexdigest(), read_back_bytes=len(raw), passed=raw == given,
               normalisation_applied=bool(applied))
    return out


def _page_hash(p, band_rows: int) -> tuple:
    """(SHA-256 of a page's samples in C order, interleaved; True when the samples are stored planar)."""
    h = hashlib.sha256()
    sep = p.samplesperpixel > 1 and int(p.planarconfig) == 2           # PLANARCONFIG.SEPARATE
    if p.is_tiled and p.imagelength * p.imagewidth > 64e6:
        import zarr
        z = zarr.open(p.aszarr(), mode="r")
        for y in range(0, p.imagelength, band_rows):
            a = np.asarray(z[:, y: y + band_rows] if sep else z[y: y + band_rows])
            a = np.moveaxis(a, 0, -1) if sep else a
            h.update(np.ascontiguousarray(a.astype(a.dtype.newbyteorder("="))).tobytes())
    else:
        a = p.asarray()
        a = np.moveaxis(a, 0, -1) if sep else a
        h.update(np.ascontiguousarray(a.astype(a.dtype.newbyteorder("="))).tobytes())
    return h.hexdigest(), sep


def verify_with_tifffile(path: str, info: dict, plane_hashes: list, band_rows: int,
                         chans: list, physical_um: dict | None = None, pixel_facts: dict | None = None,
                         plane_zct: list | None = None, source_gaps_not_compared: bool = False) -> dict:
    """Read the written file back with tifffile and compare it with the source.

    chans: the channel names that the file must hold ([] = none to compare). physical_um: the pixel sizes that
    it must hold, {"x": .., "y": .., "z": ..} in micrometres; None = those of `info`. Since 1.1.0 the channel
    names and the VALUES of the pixel sizes decide the result; before 1.1.0 it was only recorded whether they were present.
    pixel_facts: the dimension order, significant bits, time increment and units that the file must hold
    (expected_pixel_facts()); None = not compared, and the record says so. Since after 1.1.0 a different number
    of channel names fails (before, the file passed when every expected name was among the names found).
    plane_zct: the (z, c, t) of each source plane. None (what convert uses for its own files): image file
    directory i holds plane i. Given (the verify step): each plane is found by its Z, C and T index through the
    TiffData of the file's OME-XML (ome_plane_layout), a different DimensionOrder is reported as the harmless
    class plane_order_on_disk, and a SignificantBits attribute that the file leaves out while the source uses
    every bit of the pixel type as the harmless class significant_bits_unstated. RGB samples stored planar are
    compared after reordering to interleaved. source_gaps_not_compared (the verify step): a channel name or a
    pixel fact that the source does not state is recorded as not compared (compare_pixel_facts); the number of
    channel names is still compared."""
    import tifffile
    out = {"reader": f"tifffile {tifffile.__version__}", "checks": {}}
    ok = True
    with tifffile.TiffFile(path) as tf:
        pages = tf.pages
        n = len(pages)
        out["checks"]["ifd_count"] = [n, len(plane_hashes)]
        ok &= n == len(plane_hashes)
        if plane_zct is None:
            where = list(range(min(n, len(plane_hashes))))          # IFD i holds plane i
            unplaced = []
        else:
            lay = ome_plane_layout(tf.ome_metadata or "", os.path.basename(path))
            where = [lay["plane_ifd"].get(tuple(int(v) for v in zct)) for zct in plane_zct]
            unplaced = [k for k, w in enumerate(where) if w is None or w >= n]
            out["checks"]["plane_ifd"] = where
        bad, planar = [], False
        for k, ifd in enumerate(where):
            if k in unplaced:
                bad.append(k)
                continue
            digest, sep = _page_hash(pages[ifd], band_rows)
            planar |= sep
            if digest != plane_hashes[k]:
                bad.append(k)
        if planar:
            out["checks"]["rgb_sample_layout"] = "planar (separate); compared after reordering to interleaved"
        out["checks"]["planes_identical"] = [len(where) - len(bad), len(plane_hashes)]
        out["checks"]["mismatched_planes"] = bad[:20]
        if plane_zct is not None:
            out["checks"]["mismatched_planes_zct"] = [list(plane_zct[k]) for k in bad[:20]]
            out["checks"]["planes_without_a_directory"] = unplaced[:20]
        ok &= not bad and len(where) == len(plane_hashes)
        p0 = pages[0]
        out["checks"]["dtype"] = [str(p0.dtype), info["pixel_type"]]
        want = {"float": "float32", "double": "float64"}.get(info["pixel_type"], info["pixel_type"])
        ok &= str(p0.dtype.newbyteorder("=")) == want
        out["checks"]["yx"] = [[p0.imagelength, p0.imagewidth], [info["size_y"], info["size_x"]]]
        ok &= [p0.imagelength, p0.imagewidth] == [info["size_y"], info["size_x"]]
        ome = tf.ome_metadata or ""
        out["checks"]["ome_xml_bytes"] = len(ome)
        out["checks"]["original_metadata_annotations"] = ome.count("OriginalMetadata")
        out["checks"]["physical_size_x_in_ome"] = 'PhysicalSizeX="' in ome
        ok &= len(ome) > 0
        want_px = physical_um if physical_um is not None else expected_physical_um(info)
        try:
            facts = ome_xml_facts(ome)
        except Exception as err:                      # an OME-XML block that cannot be parsed verifies nothing
            out["checks"]["ome_xml_parsed"] = f"{type(err).__name__}: {err}"[:200]
            out["checks"]["channel_names_in_ome"] = False
            ok = False
        else:
            out["checks"]["ome_xml_parsed"] = True
            got = [_no_name(n) for n in facts["channel_names"]]
            want = [_no_name(n) for n in chans]
            # [] = no names to compare; otherwise the names are compared one by one, and a different number of
            # names fails (before, the file passed when every expected name was among the names found)
            names_ok, gaps = _names_agree(got, want, source_gaps_not_compared)
            out["checks"]["channel_names_in_ome"] = bool(names_ok)
            out["checks"]["channel_names_same"] = bool(names_ok)
            if gaps:
                out["checks"]["channel_names_not_compared"] = gaps
            out["checks"]["channel_names"] = facts["channel_names"]
            if want:
                out["checks"]["channel_count"] = [len(got), len(want)]
            ok &= names_ok
            harmless = None
            if plane_zct is not None:                 # the verify step: files from other converters
                harmless = {"dimension_order": "plane_order_on_disk"}
                full_width = 8 * p0.dtype.itemsize
                if facts["significant_bits"] is None and (pixel_facts or {}).get("significant_bits") == full_width:
                    harmless["significant_bits"] = "significant_bits_unstated"
            rec, facts_ok = compare_pixel_facts(pixel_facts, {k: facts[k] for k in PIXEL_FACTS}, harmless,
                                                source_gaps_not_compared)
            out["checks"]["pixel_facts"] = rec
            ok &= facts_ok
            px = {}
            for ax in ("x", "y", "z"):
                w, g = want_px.get(ax), facts["physical_um"].get(ax)
                not_compared = any(u.startswith(ax.upper() + ":") for u in facts["units_not_compared"])
                # a size that the source has must be in the file with the same value; a unit outside the table
                # is left to the Bio-Formats read-back, which converts every unit
                same = True if (w is None or not_compared) else _same_size(w, g)
                px[ax] = {"expected_um": w, "read_back_um": g, "same": bool(same)}
                ok &= same
            out["checks"]["physical_size_um"] = px
            if facts["units_not_compared"]:
                out["checks"]["physical_size_units_not_compared"] = facts["units_not_compared"]
    out["passed"] = bool(ok)
    return out


def _no_name(n):
    """None for a channel without a name (None, empty or blank text, or the text "None"), else `n` unchanged."""
    return None if n is None or str(n).strip() in ("", "None") else n


def _names_agree(got: list, want: list, source_gaps_not_compared: bool = False) -> tuple[bool, list]:
    """(agree, channels not compared). got, want: names after _no_name(). want [] = nothing to compare. By default
    the lists must be equal (a channel without a name must have none in the file either). source_gaps_not_compared
    (the verify step): the counts must be equal, a channel that has a name in the source must have the same name,
    and a channel without a name in the source is not compared (its index is returned)."""
    if not want:
        return True, []
    if not source_gaps_not_compared:
        return got == want, []
    if len(got) != len(want):
        return False, []
    gaps = [k for k, w in enumerate(want) if w is None and got[k] is not None]
    return all(w is None or got[k] == w for k, w in enumerate(want)), gaps


def ifd_count_bioformats(path: str) -> tuple:
    """(number of image file directories, "") as the TIFF parser of Bio-Formats counts them in the file, or
    (None, reason) when it cannot. Independent of the OME-XML, which declares the planes but does not count the
    directories."""
    try:
        from loci.formats.tiff import TiffParser
        tp = TiffParser(str(path))
        try:
            return int(len(tp.getIFDOffsets())), ""
        finally:
            tp.getStream().close()
    except Exception as err:                      # any failure: not compared, with the reason
        return None, f"{type(err).__name__}: {err}"[:200]


def verify_with_bioformats(path: str, info: dict, plane_hashes: list, band_rows: int, names: list,
                           physical_um: dict | None = None, pixel_facts: dict | None = None,
                           plane_zct: list | None = None, source_gaps_not_compared: bool = False) -> dict:
    """Re-open the OME-TIFF with Bio-Formats (the reader used by Fiji/QuPath).

    physical_um: the pixel sizes that the file must hold, in micrometres; None = those of `info`. Since 1.1.0 a
    pixel size that the source has must read back with the same value; before 1.1.0 the value was only recorded.
    pixel_facts: as for verify_with_tifffile. Since after 1.1.0 the number of image file directories in the file,
    counted by the Bio-Formats TIFF parser, must equal the number of planes (before, a file whose last directory
    was missing passed this read-back when the missing plane was blank).
    plane_zct: as for verify_with_tifffile; given, each source plane is read from the file at the plane index that
    Bio-Formats gives for its Z, C and T. source_gaps_not_compared: as for verify_with_tifffile."""
    out = {"reader": "Bio-Formats OMETiffReader", "checks": {}}
    ok = True
    n_ifd, why = ifd_count_bioformats(path)
    if n_ifd is None:
        out["checks"]["ifd_count"] = {"not_compared": why}
    else:
        out["checks"]["ifd_count"] = [n_ifd, len(plane_hashes)]
        ok &= n_ifd == len(plane_hashes)
    with Source(path) as o:
        out["checks"]["format"] = o.format_name()
        out["checks"]["series_count"] = o.series_count
        ok &= o.series_count == 1
        oi = o.series_info(0)
        for k in ("size_x", "size_y", "size_z", "size_c", "size_t", "image_count", "pixel_type", "rgb_channel_count"):
            out["checks"][k] = [oi[k], info[k]]
            ok &= oi[k] == info[k]
        out["checks"]["channel_names"] = oi["ome_channel_names"]
        # A channel without a name reads back as None or as the empty string, and is expected as None, ""
        # or the text "None"; all of these mean "no name" on BOTH sides. A real name is compared exactly.
        if source_gaps_not_compared:
            names_ok, gaps = _names_agree([_no_name(n) for n in oi["ome_channel_names"]],
                                          [_no_name(n) for n in names], True)
            if gaps:
                out["checks"]["channel_names_not_compared"] = gaps
        else:
            names_ok = [_no_name(n) for n in oi["ome_channel_names"]] == [_no_name(n) for n in names]
        out["checks"]["channel_names_same"] = bool(names_ok)
        ok &= names_ok
        out["checks"]["physical_size_x_um"] = oi["physical_size_x_um"]
        want_px = physical_um if physical_um is not None else expected_physical_um(info)
        px = {}
        for ax in ("x", "y", "z"):
            w, g = want_px.get(ax), oi.get(f"physical_size_{ax}_um")
            same = True if w is None else _same_size(w, g)
            px[ax] = {"expected_um": w, "read_back_um": g, "same": bool(same)}
            ok &= same
        out["checks"]["physical_size_um"] = px
        got_facts = o.pixel_facts(0) if hasattr(o, "pixel_facts") else {}
        rec, facts_ok = compare_pixel_facts(pixel_facts, got_facts,
                                            None if plane_zct is None else {"dimension_order": "plane_order_on_disk"},
                                            source_gaps_not_compared)
        out["checks"]["pixel_facts"] = rec
        ok &= facts_ok
        bad = []
        n_file = int(oi["image_count"])
        for i in range(len(plane_hashes)):
            j = i if plane_zct is None else o.plane_index(0, *[int(v) for v in plane_zct[i]])
            if not 0 <= j < n_file:
                bad.append(i)
                continue
            h = hashlib.sha256()
            for y0 in range(0, info["size_y"], band_rows):
                hh = min(band_rows, info["size_y"] - y0)
                h.update(np.ascontiguousarray(o.read_plane(0, j, 0, y0, info["size_x"], hh)).tobytes())
            if h.hexdigest() != plane_hashes[i]:
                bad.append(i)
        out["checks"]["planes_identical"] = [len(plane_hashes) - len(bad), len(plane_hashes)]
        out["checks"]["mismatched_planes"] = bad[:20]
        if plane_zct is not None:
            out["checks"]["mismatched_planes_zct"] = [list(plane_zct[k]) for k in bad[:20]]
        ok &= not bad
    out["passed"] = bool(ok)
    return out


# ---------------------------------------------------------------------------------------------------------------
# A second decoder of the source (since after 1.1.0)
# ---------------------------------------------------------------------------------------------------------------
# Bio-Formats decodes the source for the conversion and is also one of the two readers of the written file, so a
# decoding fault of Bio-Formats would pass both read-backs. For Leica .lif sources the source is decoded a second
# time with liffile, and for Nikon .nd2 sources (since 1.2.0) with the nd2 package, and every plane must give the
# same SHA-256. Bio-Formats up to 8.2.0 decodes some .nd2 files wrongly (KNOWN_ISSUES 25), which is why .nd2 has one.
# liffile shares no code or codec with Bio-Formats (Python and NumPy; its own parse of the LAS X XML; raw bytes at
# each frame's offset); it is by the author of tifffile and carries adapted copies of some tifffile helpers. nd2 is
# pure Python as well (its own parse of the chunk map; raw or inflated bytes of each frame). A misreading of the
# format that both decoders make is not found. What the readers share: the module docstring, READERS.
# Zeiss .czi and .lsm and Olympus .oib, .oif and .oir (after 1.4.2) have their readers in lmproc/second_decode.py.
SECOND_DECODERS = {".lif": "liffile", ".nd2": "nd2", ".ims": "h5py",   # file extension -> library; others: "not compared"
                   **{ext: reader.library for ext, reader in READERS.items()}}


def _open_lif(path: str):
    """liffile.LifFile(path), opened read-only (a function so that tests can put a stand-in in its place)."""
    import liffile
    return liffile.LifFile(path)


def lif_tiles(image) -> int:
    """Number of Bio-Formats series that one liffile image gives: the size of its tile dimension 'M' (a tile
    scan), else 1 (as `tiles` of lmproc.catalog.lif_structure). Also 1 for an image whose sizes liffile refuses: then
    the other images of the file are still found."""
    try:
        dims, shape = tuple(getattr(image, "dims", ()) or ()), tuple(getattr(image, "shape", ()) or ())
    except ValueError:
        return 1
    if "M" in dims and len(shape) == len(dims):
        return max(1, int(shape[dims.index("M")]))
    return 1


def lif_series_occurrence(src, series: int) -> tuple:
    """(occurrence, n_series) of one Bio-Formats series of a .lif, for lif_image_for_series: the number of
    earlier series of the file with the same name, and the number of all series of the file with that name
    (names compared by lmproc.naming.name_key, counted over every series of the file, as the catalogue counts
    them). `src`: an open lmproc.bf.Source; the names are read once per source and kept on it."""
    from . import naming as nm
    keys = getattr(src, "_lif_series_name_keys", None)
    if keys is None:
        keys = [nm.name_key(src.series_info(j)["name"]) for j in range(int(src.series_count))]
        src._lif_series_name_keys = keys
    key = keys[int(series)]
    return keys[: int(series)].count(key), keys.count(key)


def lif_image_for_series(images: list, info: dict, uid: str | None = None, occurrence: int = 0,
                         n_series: int | None = None) -> tuple:
    """(image, how, reason): the liffile image that holds a Bio-Formats series of a .lif.

    By its LAS X UniqueID when `uid` is given and exactly one image carries it (how "uuid"); else by the
    Bio-Formats series name and `occurrence` (the number of earlier series of the file with the same name;
    how "name+occurrence"), with the resolver of the catalogue (lmproc.naming.resolve_image): the images whose
    LAS X path is that name are taken in file order, and a tile scan (dimension M) takes as many occurrences as
    it has tiles, because Bio-Formats gives each tile as a series with the scan's name. Every tile is thus
    paired with its tile scan, and an image of the same name after the scan with the first occurrence after
    the tiles (up to 1.2.0 every image took one occurrence, so the second tile was paired with the later
    image: KNOWN_ISSUES 32). `n_series`: the number of series of the file with that name
    (lif_series_occurrence); when given and the tile counts do not add up to it, every image takes one
    occurrence.
    (None, "none", reason) when neither finds an image."""
    from . import naming as nm
    if isinstance(uid, str) and uid.strip():
        by_uid = [im for im in images if str(getattr(im, "uuid", "") or "") == uid]
        if len(by_uid) == 1:
            return by_uid[0], "uuid", ""
    paths = [getattr(im, "path", None) for im in images]
    hit = nm.resolve_image(paths, info.get("name"), occurrence, [lif_tiles(im) for im in images], n_series)
    if hit is not None:
        return images[hit[0]], "name+occurrence", ""
    n = len(nm.images_named(paths, info.get("name")))
    return None, "none", (f"no liffile image with UniqueID {uid!r}, and {n} image(s) with the path "
                          f"{info.get('name')!r}: none belongs to occurrence {int(occurrence) + 1} of that name")


def lif_axes_as_bioformats(dims) -> dict:
    """{liffile axis name: the name Bio-Formats gives the same axis} where the two differ, else {}.

    A frame of liffile is the innermost two axes (and S for RGB). For a LAS X XZ scan (XZ, XZT, XZY) those are Z
    and X: liffile names the scanned depth Z, and for an XZY scan names the slower step Y. Bio-Formats gives the
    same frames as planes of Y by X, so it names the depth Y and the slower step Z. The pixels of each frame are
    the same; only the names of the axes differ (KNOWN_ISSUES 24 of 1.2.0).

    The same holds for a line scan over time (XT, XTY: liffile's T is Bio-Formats' Y, and its Y is Bio-Formats' T) and for a
    wavelength scan, whose wavelengths (liffile's λ or Λ) Bio-Formats counts as time points, together with those of the
    file. A tile scan keeps its dimension M: its tiles are series of their own in Bio-Formats (second_decode_lif)."""
    frame = [d for d in dims if d != "S"][-2:]
    out = {"Z": "Y", "Y": "Z"} if frame == ["Z", "X"] else {"T": "Y", "Y": "T"} if frame == ["T", "X"] else {}
    return out | {d: "T" for d in dims if d not in ("Z", "C", "T", "Y", "X", "S", "M")}


def lif_not_compared_and_in_doubt(record: dict) -> str:
    """Why the pixels of an "ok" conversion of a .lif by 1.4.0 or earlier can be wrong (known issues 159 and 160), or "".

    Those versions did not compare tile scans and wavelength scans with liffile, and Bio-Formats 8.0.0 reads some of them
    wrongly: the tiles of a scan whose width is no multiple of 4 pixels, colour tiles that are stored red first (the
    record does not say which are, so all colour tiles are meant), and wavelength scans that were recorded wavelength by
    wavelength at each Z. The second decode of this version compares them all."""
    second = (record.get("verification") or {}).get("second_decoder") or {}
    dims, info = str(second.get("liffile_dims") or ""), record.get("series_info") or {}
    if second.get("status") != "not compared" or "(for example M, the tiles of a tile scan)" not in str(second.get("reason")):
        return ""                                 # the words of 1.2.0 to 1.4.0 for these images, and of no other version
    if "M" in dims:
        if int(info.get("size_x") or 0) % 4:
            return f"a tile scan whose tiles are {info.get('size_x')} pixels wide, which is no multiple of 4"
        if int(info.get("rgb_channel_count") or 1) > 1:
            return "a tile scan in colour"
        if dims[0] != "M":
            return "a tile scan whose tiles were not recorded one after the other"
    waves = [d for d in dims if d in "λΛ"]
    if waves and "Z" in dims and max(dims.index(d) for d in dims if d in "TλΛ") > dims.index("Z"):
        return "a wavelength scan at several Z positions"
    return ""


def nd2_not_compared_and_in_doubt(record: dict) -> str:
    """The same for an .nd2 (known issue 176): 1.2.0 to 1.4.0 passed an image of which the file holds other numbers of planes, time points,
    positions or samples than Bio-Formats gave. This version refuses it, or says "not compared" in other words."""
    second = (record.get("verification") or {}).get("second_decoder") or {}
    reason = str(second.get("reason"))
    if second.get("status") != "not compared" or not str(second.get("decoder")).startswith("nd2"):
        return ""
    if "do not cut the file alike" in " ".join(reason.split()):
        return "nd2 and Bio-Formats did not give the same numbers of planes, time points and positions"
    return "several colour channels in one file" if "Bio-Formats may order their samples" in reason else ""


def values_not_compared_and_in_doubt(record: dict) -> str:
    """The same for an .nd2 or .ims (known issue 196): 1.4.0 or earlier passed an image without a comparison when the second reader found
    another data type in the file than Bio-Formats gave, so that a negative number could come out as a large one."""
    second = (record.get("verification") or {}).get("second_decoder") or {}
    if not str(second.get("decoder")).startswith(("nd2", "h5py")):       # the other readers came later, and this would convert their images at every run
        return ""
    if second.get("status") != "not compared" or "the two readers give other data types" not in " ".join(str(second.get("reason")).split()):
        return ""
    return "Bio-Formats gave another data type than the file holds"


class LifPaddedRows:
    """An image of a .lif with bytes between its rows, read from the file by the places that its XML states. liffile 2026.2.16 refuses the sizes of one whose
    rows are not a whole number of pixels long (910 pixels of 3 bytes in 2,732), as LAS X writes snapshots. Only the plain cases, else ValueError: colour, three
    channels of 8 bits, red, green and blue (ChannelTag 1 to 3) side by side; or grey, one or more channels of whole numbers of 8 or of 9 to 16 bits. In one plane,
    or in a stack over Z and time. Has what second_decode_lif takes from an image of liffile."""
    is_flim = False
    OVER = {"3": "Z", "4": "T"}                                  # DimID: axis of a stack

    def __init__(self, image):
        self.path, self._block, self._data = image.path, image.memory_block, None
        desc = image.xml_element.find(".//ImageDescription")
        its = {t: [x.attrib for x in (() if desc is None else desc.iter(t))] for t in ("ChannelDescription", "DimensionDescription")}
        axes = {d["DimID"]: (int(d["NumberOfElements"]), int(d["BytesInc"])) for d in its["DimensionDescription"] if int(d["NumberOfElements"]) > 1}
        channels, begins = its["ChannelDescription"], [int(c["BytesInc"]) for c in its["ChannelDescription"]]
        if not {"1", "2"} <= set(axes) <= {"1", "2", *self.OVER} or not channels or len({c["Resolution"] for c in channels}) != 1 or any(c["DataType"] != "0" for c in channels):
            raise ValueError("no planes of whole numbers over X, Y, Z and time")
        bits, tags = int(channels[0]["Resolution"]), [int(c["ChannelTag"]) for c in channels]
        self._colour = {t - 1: b for t, b in zip(tags, begins)} if any(tags) else {}
        if not 1 <= bits <= 16 or self._colour and (bits != 8 or len(tags) != 3 or set(self._colour) != {0, 1, 2} or set(begins) != {0, 1, 2}):
            raise ValueError("no colour planes of 8 bits and no grey ones of 8 or 16")
        self.dtype = np.dtype(np.uint8 if bits <= 8 else "<u2")
        (self._x, step), (self._y, self._row) = axes["1"], axes["2"]
        pixel = 3 if self._colour else self.dtype.itemsize
        self._begins = [0] if self._colour else begins
        self._steps = {self.OVER[d]: axes[d] for d in sorted((d for d in axes if d in self.OVER), key=lambda d: -axes[d][1])}      # the slowest first
        self.dims = (*self._steps, *("C" * (len(self._begins) > 1)), "Y", "X", *("S" * bool(self._colour)))
        self.shape = (*(n for n, _ in self._steps.values()), *([len(self._begins)] if len(self._begins) > 1 else ()), self._y, self._x, *([3] if self._colour else ()))
        plane = self._row * (self._y - 1) + pixel * self._x
        places = sorted(b + sum(i * by for i, (_, by) in zip(at, self._steps.values())) for b in self._begins for at in np.ndindex(*(n for n, _ in self._steps.values())))
        if step != pixel or self._row < pixel * self._x or places[0] != 0 or places[-1] + plane > self._block.size or any(b - a < plane for a, b in itertools.pairwise(places)):
            raise ValueError("its rows or planes are not where they should be")

    def frame(self, **at):
        if self._data is None:
            self._data = np.frombuffer(self._block.read(), np.uint8)
        begin = self._begins[at.get("C", 0)] + sum(at.get(axis, 0) * by for axis, (_, by) in self._steps.items())
        if self._colour:
            its = np.lib.stride_tricks.as_strided(self._data[begin:], (self._y, self._x, 3), (self._row, 3, 1))
            return its[:, :, [self._colour[k] for k in range(3)]]
        rows = np.lib.stride_tricks.as_strided(self._data[begin:], (self._y, self._x * self.dtype.itemsize), (self._row, 1))
        return np.ascontiguousarray(rows).view(self.dtype)


def lif_bytes_missing(image) -> str:
    """How many bytes the pixels of an image of a .lif are short of what its XML states, or "" when none are or it is not known. Bio-Formats and liffile both
    read on behind the end of the block, into the next image of the file, so that they agree about pixels that are not of this image (known issue 450)."""
    try:
        held, desc = int(image.memory_block.size), image.xml_element.find(".//ImageDescription")
        last = max(int(c.attrib["BytesInc"]) + (int(c.attrib["Resolution"]) + 7) // 8 for c in desc.iter("ChannelDescription"))      # the end of the first pixel
        needed = last + sum((int(d.attrib["NumberOfElements"]) - 1) * int(d.attrib["BytesInc"]) for d in desc.iter("DimensionDescription") if int(d.attrib["NumberOfElements"]) > 0)
    except (AttributeError, KeyError, TypeError, ValueError):
        return ""
    return "" if held >= needed else (f"the file holds {held:,} bytes of pixels for this image, and its sizes need {needed:,}: what is read as the rest is "
                                      f"what follows in the file, such as the next image, so {needed - held:,} bytes of this image are not in the file")


def lif_with_sizes(image):
    """The image, or its LifPaddedRows when liffile cannot say its sizes, or says them and has more bytes than they need: when the bytes between two rows are as
    many as one pixel, liffile 2026.2.16 takes them for pixels, and each row is moved against the one before (known issue 355)."""
    try:
        fits = image.memory_block.size <= math.prod(image.shape) * np.dtype(image.dtype).itemsize and bool(tuple(image.dims))
    except ValueError:
        fits = False
    except (AttributeError, TypeError):                          # nothing is known of its block
        fits = True
    if not fits:
        with contextlib.suppress(ValueError, KeyError, TypeError, AttributeError):
            return LifPaddedRows(image)
    return image


def second_decode_lif(path: str, info: dict, zct: list, bf_hashes: list, uid: str | None = None,
                      occurrence: int = 0, lif=None, max_listed: int = 20, n_series: int | None = None) -> dict:
    """Decode the planes of one series of a .lif with liffile and compare their SHA-256 with `bf_hashes` (the
    digests of the same planes as Bio-Formats decodes them, C order, RGB samples interleaved; zct: the (z, c, t)
    of each). `lif`: an open liffile.LifFile (else the file is opened here). One plane is in memory at a time.
    `uid`, `occurrence`, `n_series`: how the image is found (lif_image_for_series, lif_series_occurrence).

    Returns {"decoder", "status", "passed", "reason", "match", "liffile_path", "liffile_dims", "planes",
    "n_mismatched", "mismatched_planes", "seconds"}:
      status "identical", passed True: every plane gives the same digest, with the same data type and sizes
          (sizes per axis as Bio-Formats names it: for a LAS X XZ scan liffile's Z is Bio-Formats' Y and its Y is
          Bio-Formats' Z, lif_axes_as_bioformats; the record then holds "axes_renamed");
      status "MISMATCH", passed False: at least one plane differs (each listed with its index, Z, C, T and both
          digests, at most `max_listed`), or the image found by its UniqueID has another data type or other sizes, or the
          file holds fewer bytes for the image than its sizes need (lif_bytes_missing);
      status "not compared", passed None, with the reason: no image found; an image found only by name whose
          data type or sizes differ (the pairing may be wrong); a FLIM (TCSPC) image; an axis beside Z, C, T, Y and X
          that Bio-Formats does not count as time points; another number of images of that name in the two decoders (which
          one is meant is not known); or liffile cannot decode the image ("exception" holds its text). A disagreement
          found before such an exception still fails.
    Tile k of a tile scan (dimension M) is compared with the k-th Bio-Formats series of the scan ("tile" in the record)."""
    import time
    t0 = time.time()
    try:
        import liffile
        version = getattr(liffile, "__version__", "unknown version")
    except ImportError:
        version = "not installed"
    rec = {"decoder": f"liffile {version}", "status": "not compared", "passed": None, "reason": "",
           "match": "none", "planes": 0, "n_mismatched": 0, "mismatched_planes": []}

    def done(**kw):
        rec.update(kw)
        rec["seconds"] = round(time.time() - t0, 3)
        return rec
    own = lif is None
    try:
        lf = _open_lif(path) if own else lif
    except Exception as err:
        return done(reason=f"liffile cannot open the file: {type(err).__name__}: {err}"[:300],
                    exception=f"{type(err).__name__}: {err}"[:300])
    try:
        from . import naming as nm
        images = list(lf.images)
        paths = [getattr(x, "path", None) for x in images]
        im, how, why = lif_image_for_series(images, info, uid, occurrence, n_series)
        rec["match"] = how
        if im is None:
            return done(reason=why)
        im = lif_with_sizes(im)
        if isinstance(im, LifPaddedRows):
            rec["decoder"] += " and the places of the rows in its XML"
        short = "" if getattr(im, "is_flim", False) else lif_bytes_missing(im)
        if short:
            return done(status="MISMATCH", passed=False, reason=short)
        dims = tuple(im.dims)
        rec.update(liffile_path=getattr(im, "path", None), liffile_dims="".join(dims))
        if getattr(im, "is_flim", False):
            return done(reason="a FLIM (TCSPC histogram) image: liffile does not give it as the planes that "
                               "Bio-Formats gives")
        tiles = [lif_tiles(x) for x in images]
        named = sum(tiles[i] for i in nm.images_named(paths, info.get("name")))
        if n_series is not None and 0 < named != int(n_series):    # liffile keeps one of two images of the same path
            return done(reason=f"Bio-Formats gives {n_series} image(s) or tile(s) of the name {info.get('name')!r} and liffile "
                               f"{named}, so it is not known which of them belong together")
        rename = lif_axes_as_bioformats(dims)
        fixed = {}
        if "M" in dims:
            hit = nm.resolve_image(paths, info.get("name"), occurrence, tiles, n_series)
            fixed = {"M": hit[1] if hit and images[hit[0]] is im else 0}      # by its UniqueID: only tile 1 has that
            rec["tile"] = fixed["M"] + 1
        if rename:
            rec["axes_renamed"] = {d: rename[d] for d in dims if d in rename}
        lif_to_bf = {d: rename.get(d, d) for d in dims}
        bf_to_lif = {b: d for d, b in lif_to_bf.items()}
        sizes = {lif_to_bf[d]: int(v) for d, v in zip(dims, im.shape)}          # by Bio-Formats' axis names
        # Bio-Formats counts the time points and the wavelengths in one row, in the order in which the file stores them
        times = {d: int(v) for d, v in zip(dims, im.shape) if lif_to_bf[d] == "T"}
        sizes["T"] = int(np.prod(list(times.values()) or [1]))
        rgb = int(info.get("rgb_channel_count", 1) or 1)
        want = {"Z": int(info["size_z"]), "C": int(info["size_c"]) // rgb, "T": int(info["size_t"]),
                "Y": int(info["size_y"]), "X": int(info["size_x"]), "S": rgb}
        got = {d: sizes.get(d, 1) for d in want}
        want_dtype = np.dtype(BF_NUMPY_DTYPES.get(info.get("pixel_type"), str(info.get("pixel_type"))))
        got_dtype = np.dtype(im.dtype).newbyteorder("=")
        if got != want or got_dtype != want_dtype or len(zct) != len(bf_hashes):
            what = (f"Bio-Formats sizes {want} and data type {want_dtype}, liffile sizes {got} and data type "
                    f"{got_dtype}")
            if how == "uuid" and "T" not in rename.values():       # the same image by its UniqueID: the decoders disagree
                return done(status="MISMATCH", passed=False, reason="the two decoders disagree: " + what)
            return done(reason=("the axes of the image have other sizes in the two decoders, so the planes are not paired: " if how == "uuid" else
                                "the image found by its path has other sizes or another data type, so the pairing may be wrong: ") + what)
        bad = []
        n = 0
        try:
            for i, (z, c, t) in enumerate(zct):
                idx = {**fixed, **{bf_to_lif[d]: int(v) for d, v in (("Z", z), ("C", c)) if d in bf_to_lif}}
                if times:
                    idx.update(zip(times, map(int, np.unravel_index(int(t), tuple(times.values())))))
                fr = np.ascontiguousarray(im.frame(**idx))
                fr = fr.astype(fr.dtype.newbyteorder("="), copy=False)
                digest = hashlib.sha256(fr.tobytes()).hexdigest()
                n += 1
                if digest != bf_hashes[i]:
                    bad.append({"plane": i, "zct": [int(z), int(c), int(t)], "bioformats_sha256": bf_hashes[i],
                                "liffile_sha256": digest})
        except Exception as err:
            text = f"{type(err).__name__}: {err}"[:300]
            if bad:                               # a disagreement already found stands
                return done(status="MISMATCH", passed=False, planes=n, n_mismatched=len(bad),
                            mismatched_planes=bad[:max_listed], exception=text,
                            reason=f"{len(bad)} plane(s) differ before liffile stopped: {text}")
            return done(reason=f"liffile cannot decode this image: {text}", exception=text, planes=n)
        if bad:
            return done(status="MISMATCH", passed=False, planes=n, n_mismatched=len(bad),
                        mismatched_planes=bad[:max_listed],
                        reason=f"{len(bad)} of {n} plane(s) decode differently in Bio-Formats and liffile")
        return done(status="identical", passed=True, planes=n)
    except Exception as err:
        text = f"{type(err).__name__}: {err}"[:300]
        return done(reason=f"liffile cannot decode this image: {text}", exception=text)
    finally:
        if own:
            try:
                lf.close()
            except Exception:
                pass


def _open_nd2(path: str):
    """nd2.ND2File(path), opened read-only (a function so that tests can put a stand-in in its place)."""
    import nd2
    return nd2.ND2File(path)


ND2_LOOP_AXES = ("T", "P", "Z")             # the nd2 package's names of the loops that index frames
ND2_FRAME_AXES = ("C", "Y", "X", "S")       # ... and of the axes inside one frame


def nd2_layout(nd, info: dict, n_series: int | None = None) -> tuple:
    """(layout, reason): where the planes of one Bio-Formats series of a .nd2 lie among the frames of the nd2
    package, or (None, reason) when the planes are not paired. When the file holds another number of planes, time points,
    positions, pixels or samples than Bio-Formats gives, `layout` has only "sizes" and "disagrees" (nd2_disagrees).

    `nd`: an open nd2.ND2File (or a stand-in with sizes, attributes, loop_indices, dtype and read_frame). `info`:
    the Bio-Formats series (lmproc.bf.Source.series_info; "series" is its number). `n_series`: how many series Bio-Formats gives.

    Bio-Formats gives each XY position of a .nd2 as a series, so series k is position P = k of nd2 (a file
    without positions holds series 0 only). Where the only difference is that Bio-Formats gives T time points of one position
    as T series, series k is time point T = k, and the reason says so. A frame of nd2 holds every channel of one (T, P, Z), stored as
    (channels, Y, X, components); components is 3 for RGB. The planes pair:
      "planes"            Bio-Formats gives the same channels: its channel c is nd2 channel c; for RGB (one
                          channel of 3 components, Bio-Formats rgb_channel_count 3), the whole (Y, X, 3) plane;
      "samples_as_channels"  one RGB channel that Bio-Formats gives as three channels of one sample each (its
                          rgb_channel_count is 1): its channel c is component c of nd2.
    Of a recording that was stopped before its end, only the outermost loop holds fewer steps than it states: the numbers of
    the loops inside it must be those of Bio-Formats too.
    The sizes of Z, T, Y and X must be equal, every Z and T of the position must have one frame, and the loops
    must be T, P and Z only; several RGB channels in one file (which Bio-Formats may order otherwise) are not
    paired. Otherwise the reason says what differs and nothing is compared."""
    sizes = {str(k): int(v) for k, v in dict(nd.sizes).items()}
    attrs = nd.attributes
    n_ch = int(getattr(attrs, "channelCount", None) or 1)
    samples = int(getattr(attrs, "componentCount", None) or n_ch)
    comps = samples // n_ch
    height, width = int(attrs.heightPx), int(getattr(attrs, "widthPx", None) or -1)
    extra = [a for a in sizes if a not in ND2_LOOP_AXES + ND2_FRAME_AXES]
    if extra:
        return None, f"nd2 axes {extra} have no counterpart in the planes of one Bio-Formats series"
    loops = [dict(d) for d in (nd.loop_indices or ())] or [{}]
    other = sorted({k for d in loops for k, v in d.items() if k not in ND2_LOOP_AXES and int(v)})
    if other:
        return None, f"nd2 loop(s) {other} have no counterpart in the planes of one Bio-Formats series"
    series, own = int(info.get("series", 0) or 0), "P"           # own: the loop of which each Bio-Formats series is one step
    if not getattr(nd, "is_legacy", False):
        disagrees = nd2_disagrees(sizes, samples, height, width, info, n_series)
        whole = math.prod(sizes.get(ax, 1) for ax in ND2_LOOP_AXES) == int(getattr(attrs, "sequenceCount", None) or len(loops))
        if not whole:                              # stopped before its end: the outermost loop states more steps than were made, those inside it are complete
            disagrees.pop(next((ax for ax in sizes if ax in ND2_LOOP_AXES), None), None)
        elif disagrees == {"T": (1, sizes.get("T")), "P": (sizes.get("T"), 1)}:
            own, disagrees = "T", {}               # each time point is a series of its own, and holds all of its planes
        if disagrees:
            return {"sizes": sizes, "disagrees": disagrees}, nd2_size_verdict(disagrees, f"{n_ch} channel(s) of {comps}" if n_ch > 1 and comps > 1 else "")
    positions = sizes.get(own, 1)
    if comps not in (1, 3):
        return None, f"nd2 gives {comps} components per channel (only 1 and 3 are paired)"
    if series >= positions:
        return None, f"Bio-Formats series {series}, but nd2 gives {positions} position(s), so the planes are not paired"
    frames = {}
    for i, d in enumerate(loops):
        if int(d.get(own, 0)) == series:
            frames[(int(d.get("Z", 0)), 0 if own == "T" else int(d.get("T", 0)))] = i
    rgb = int(info.get("rgb_channel_count", 1) or 1)
    size_c = int(info["size_c"])
    want = {"Z": int(info["size_z"]), "T": int(info["size_t"]), "Y": int(info["size_y"]), "X": int(info["size_x"])}
    got = {"Z": sizes.get("Z", 1), "T": 1 if own == "T" else sizes.get("T", 1), "Y": height, "X": width}
    if comps == 3 and n_ch > 1:
        return None, f"nd2 gives {n_ch} channels of 3 components each, whose order in Bio-Formats is not known, so they are not paired"
    if rgb == comps and size_c // rgb == n_ch:
        mode = "planes"
    elif rgb == 1 and comps == 3 and size_c == 3:
        mode = "samples_as_channels"
    else:
        mode = None
    if got != want or mode is None or len(frames) != want["Z"] * want["T"]:
        return None, (f"the planes of the two readers are not paired: Bio-Formats series {series} has sizes {want}, "
                      f"{size_c} channel(s) with {rgb} sample(s) each; nd2 gives sizes {sizes}, {n_ch} channel(s) "
                      f"with {comps} component(s) each and {len(frames)} frame(s) for this position")
    note = (f"Bio-Formats gives each of the {positions} time points as an image of its own: this one is time point {series + 1}" if own == "T" else "")
    return {"position": series, "frames": frames, "mode": mode, "shape": (n_ch, height, width, comps),
            "nd2_sizes": sizes}, note


ND2_WORDS = {"T": "time point(s)", "Z": "plane(s) in a stack", "P": "position(s)", "X": "pixel(s) in X", "Y": "pixel(s) in Y", "samples": "sample(s) per pixel"}


def nd2_disagrees(sizes: dict, samples: int, height: int, width: int, info: dict, n_series: int | None) -> dict:
    """{axis: (Bio-Formats, the file)} for the numbers in which the two readers differ, by the words of ND2_WORDS (since 1.4.1, known issue
    176). A position is a series of Bio-Formats, and a sample one value of a pixel: 3 for a colour image, 1 for each other channel."""
    series = int(info.get("series", 0) or 0)
    given = {"T": int(info["size_t"]), "Z": int(info["size_z"]), "P": max(int(n_series or 0), series + 1),
             "X": int(info["size_x"]), "Y": int(info["size_y"]), "samples": int(info["size_c"])}
    held = {"T": sizes.get("T", 1), "Z": sizes.get("Z", 1), "P": sizes.get("P", 1), "X": width, "Y": height, "samples": samples}
    if not n_series and series < held["P"]:
        del given["P"]                             # how many Bio-Formats gives is not known
    return {ax: (n, held[ax]) for ax, n in given.items() if n != held[ax] and held[ax] > 0}


def nd2_size_verdict(disagrees: dict, channels: str = "") -> str:
    """nd2_disagrees in words. channels: the channels that make up the samples, for example "4 channel(s) of 3"."""
    held = ", ".join(f"{n} {ND2_WORDS[ax]}" + (f" ({channels})" if channels and ax == "samples" else "") for ax, (_, n) in disagrees.items())
    given = ", ".join(str(n) for n, _ in disagrees.values())
    what = ("the image would mix planes that do not belong together" if set(disagrees) & set("TZP") else
            "the image would not hold the pixels of the file")
    return f"the file holds {held}, and Bio-Formats gives {given}: {what}"


def nd2_plane(frame, layout: dict, c: int):
    """Channel `c` of Bio-Formats (see nd2_layout) out of one frame of the nd2 package: a (Y, X) plane, or (Y, X, 3)
    for an RGB plane. nd2's read_frame drops axes of size 1; the frame is first given back its stored shape
    (channels, Y, X, components), which keeps the order of its values."""
    fr = np.asarray(frame).reshape(layout["shape"])
    if layout["mode"] == "samples_as_channels":
        return fr[c // 3, :, :, c % 3]
    return fr[c] if layout["shape"][3] > 1 else fr[c, :, :, 0]


def in_the_type_of(pl: np.ndarray, dtype: np.dtype) -> tuple:
    """A plane as the second reader gives it, in the data type that Bio-Formats gives, and how many of its values this type cannot hold (known
    issue 196). Two readers can agree on every byte and not on the values: int16 -500 has the bytes of uint16 65036."""
    pl = pl.astype(pl.dtype.newbyteorder("="), copy=False)
    if pl.dtype == dtype:
        return pl, 0
    with np.errstate(invalid="ignore", over="ignore"):
        out = pl.astype(dtype)
        kept = ((out == pl) & ((out < 0) == (pl < 0))) | ((out != out) & (pl != pl))      # NaN stays NaN
    return out, int(pl.size - np.count_nonzero(kept))


def other_values(n: int, got: np.dtype, want: np.dtype, reader: str) -> str:
    return (f"{n:,} value(s) of the file are others in the output: it holds {got} by {reader}, and Bio-Formats gives {want}, "
            "which cannot hold them (a negative number becomes a large one)")


def second_decode_nd2(path: str, info: dict, zct: list, bf_hashes: list, nd=None, max_listed: int = 20, n_series: int | None = None) -> dict:
    """Decode the planes of one series of a .nd2 with the nd2 package and compare their SHA-256 with `bf_hashes`
    (the digests of the same planes as Bio-Formats decodes them, C order, RGB samples interleaved; zct: the
    (z, c, t) of each). `nd`: an open nd2.ND2File (else the file is opened here). `n_series`: how many series Bio-Formats
    gives. One frame is in memory at a time.

    Returns {"decoder", "status", "passed", "reason", "match", "nd2_sizes", "channel_pairing", "planes",
    "n_mismatched", "mismatched_planes", "seconds"}:
      status "identical", passed True: every plane gives the same digest, with the same data type;
      status "MISMATCH", passed False: at least one plane differs (each listed with its index, Z, C, T and both
          digests, at most `max_listed`), or the file holds another number of planes, time points, positions, pixels or samples
          than Bio-Formats gives (nd2_disagrees; no plane is listed), or values that the data type of Bio-Formats cannot hold
          (in_the_type_of; with two data types the values are compared, and "data_types" names both);
      status "not compared", passed None, with the reason: the planes are not paired (nd2_layout), or nd2 cannot open or decode the file ("exception" holds its text). A disagreement found
          before such an exception still fails."""
    import time
    t0 = time.time()
    try:
        import nd2 as _nd2
        version = getattr(_nd2, "__version__", "unknown version")
    except ImportError:
        version = "not installed"
    rec = {"decoder": f"nd2 {version}", "status": "not compared", "passed": None, "reason": "",
           "match": "none", "planes": 0, "n_mismatched": 0, "mismatched_planes": []}

    def done(**kw):
        rec.update(kw)
        rec["seconds"] = round(time.time() - t0, 3)
        return rec
    own = nd is None
    try:
        f = _open_nd2(path) if own else nd
    except ImportError:
        return done(reason="the nd2 package is not installed (environment-lmproc.yml pins it; pip install nd2)")
    except Exception as err:
        return done(reason=f"nd2 cannot open the file: {type(err).__name__}: {err}"[:300],
                    exception=f"{type(err).__name__}: {err}"[:300])
    try:
        layout, why = nd2_layout(f, info, n_series)
        if layout is None:
            return done(reason=why)
        if "disagrees" in layout:
            return done(status="MISMATCH", passed=False, reason=why, nd2_sizes=layout["sizes"])
        rec.update(match="position", nd2_sizes=layout["nd2_sizes"], channel_pairing=layout["mode"])
        want_dtype = np.dtype(BF_NUMPY_DTYPES.get(info.get("pixel_type"), str(info.get("pixel_type"))))
        got_dtype = np.dtype(f.dtype).newbyteorder("=")
        if len(zct) != len(bf_hashes):
            return done(reason=f"{len(zct)} plane(s) named but {len(bf_hashes)} Bio-Formats digest(s) given")
        if got_dtype != want_dtype:
            rec["data_types"] = f"nd2 {got_dtype}, Bio-Formats {want_dtype}: the values are compared"
        bad = []
        n = lost = 0
        cached = (None, None)                    # (frame index, frame): the channels of one frame are read once
        try:
            for i, (z, c, t) in enumerate(zct):
                idx = layout["frames"][(int(z), int(t))]
                if cached[0] != idx:
                    cached = (idx, f.read_frame(idx))
                pl, k = in_the_type_of(np.ascontiguousarray(nd2_plane(cached[1], layout, int(c))), want_dtype)
                lost += k
                digest = hashlib.sha256(pl.tobytes()).hexdigest()
                n += 1
                if digest != bf_hashes[i]:
                    bad.append({"plane": i, "zct": [int(z), int(c), int(t)], "bioformats_sha256": bf_hashes[i],
                                "nd2_sha256": digest})
        except Exception as err:
            text = f"{type(err).__name__}: {err}"[:300]
            if bad:                               # a disagreement already found stands
                return done(status="MISMATCH", passed=False, planes=n, n_mismatched=len(bad),
                            mismatched_planes=bad[:max_listed], exception=text,
                            reason=f"{len(bad)} plane(s) differ before nd2 stopped: {text}")
            return done(reason=f"nd2 cannot decode this series: {text}", exception=text, planes=n)
        if bad:
            return done(status="MISMATCH", passed=False, planes=n, n_mismatched=len(bad),
                        mismatched_planes=bad[:max_listed],
                        reason=f"{len(bad)} of {n} plane(s) decode differently in Bio-Formats and nd2")
        if lost:
            return done(status="MISMATCH", passed=False, planes=n, reason=other_values(lost, got_dtype, want_dtype, "nd2"))
        return done(status="identical", passed=True, planes=n, reason=why)         # why: time points as images
    except Exception as err:
        text = f"{type(err).__name__}: {err}"[:300]
        return done(reason=f"nd2 cannot decode this series: {text}", exception=text)
    finally:
        if own:
            try:
                f.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------------------------------------------
# Second decode of an Imaris .ims with h5py (added after 1.3.1)
# ---------------------------------------------------------------------------------------------------------------
# An Imaris file (format 5.5) is HDF5. The full-resolution planes are the data sets
#   DataSet/ResolutionLevel 0/TimePoint <t>/Channel <c>/Data      shape (Z, Y, X), C order
# padded at the far end of each axis (often to a multiple of the chunk size); the image itself is the corner
# [:size_z, :size_y, :size_x]. The size of the image is stated by the attributes ImageSizeX/Y/Z of each channel group
# (stored as text, one byte per element) and by DataSetInfo/Image X, Y and Z. A chunk that the file never stored is
# read by HDF5 as the fill value (normally 0) without an error, so two readers would agree on zeros there: such chunks
# are counted in the record ("chunks_not_stored"), and the caller decides what to do with them.
IMS_LEVELS = "DataSet"
IMS_LEVEL0 = "DataSet/ResolutionLevel 0"
IMS_FILTER_NAMES = {1: "Deflate", 2: "shuffle", 3: "Fletcher32", 32004: "LZ4", 32008: "bitshuffle", 32015: "Zstandard"}
IMS_SLAB_BYTES = 256 * 2 ** 20      # read at most this many bytes of one channel and time point at a time


def h5py_installed(with_filters: bool = False) -> bool:
    """Whether h5py can be imported; `with_filters`: and hdf5plugin, which some .ims need (LZ4)."""
    try:
        import h5py  # noqa: F401
        if with_filters:
            import hdf5plugin  # noqa: F401
    except ImportError:
        return False
    return True


def _open_ims(path: str):
    """h5py.File(path, "r"), with the filters of hdf5plugin registered when it is installed (a function so that tests
    can put a stand-in in its place). Raises ImportError when h5py is not installed."""
    import h5py
    try:
        import hdf5plugin  # noqa: F401  (registers LZ4 32004 and other filters with HDF5)
    except ImportError:
        pass
    return h5py.File(path, "r", locking=False)      # read only: no lock on a source file or on a network folder


def _ims_text(attrs, key):
    """An Imaris attribute stored as text (an array of single bytes, or a string; UTF-8 or Latin-1), or None."""
    if key not in attrs:
        return None
    v = attrs[key]
    if isinstance(v, str):
        return v
    try:
        v = v if isinstance(v, bytes) else b"".join(bytes(x) for x in np.asarray(v).ravel())
    except Exception:
        return str(v)
    try:
        return v.decode("utf-8")
    except UnicodeDecodeError:
        return v.decode("latin-1")


def _ims_int(attrs, key):
    t = _ims_text(attrs, key)
    try:
        return int(float(t.strip())) if t is not None and t.strip() else None
    except ValueError:
        return None


# Imaris DataSetInfo/Image "Unit" -> micrometres. For an empty or absent unit um is assumed (NO_UNIT).
IMS_UM_PER_UNIT = {"": 1.0, "um": 1.0, "\u00b5m": 1.0, "\u03bcm": 1.0, "micron": 1.0, "microns": 1.0,
                   "nm": 1e-3, "mm": 1e3, "cm": 1e4, "m": 1e6,
                   **{prefix + word: um for prefix, um in (("micro", 1.0), ("nano", 1e-3), ("milli", 1e3), ("centi", 1e4),
                                                           ("", 1e6)) for word in ("meter", "meters", "metre", "metres")}}


def ims_extent(path: str) -> dict:
    """{"x", "y", "z": length of the image in um}, from the corners that an Imaris .ims states (DataSetInfo/Image, ExtMin0
    to ExtMax2; a mirrored axis has them the other way round), read with h5py. An axis without two numbers is left out.
    "pixels": {axis: number of pixels of the image that the file states with this length}. "z_step": the distance of the planes of a stack of Andor
    Fusion (_ims_step), only where there is one. "rounded": {axis: text} the pixel size in the recording block of a Zeiss LSM, where Imaris kept it.
    "unsure": {axis: how much the last digit of the ends can change the length, relative} (_ims_unsure).
    "um_per_unit": the unit of the file in um (Bio-Formats takes every number for um); with "no_unit": True the file names none, and um
    is assumed. "reason": why there is no length at all; with "no_length_unit": True the unit that the file states is no length ("Pixel"), or none that is known
    here, so that no pixel size in micrometres can be taken from it."""
    try:
        with _open_ims(path) as f:
            a = f["DataSetInfo/Image"].attrs
            unit = (_ims_text(a, "Unit") or "").replace("\x00", "").strip()
            corners = [(_ims_text(a, f"ExtMin{i}"), _ims_text(a, f"ExtMax{i}")) for i in range(3)]
            pixels, settings = {ax: _ims_int(a, ax.upper()) for ax in "xyz"}, _ims_fusion_settings(f)
            zeiss = getattr(f["DataSetInfo"].get("SubblockRecording"), "attrs", {})
            rounded = {ax: _ims_text(zeiss, f"RecordingEntry{word}Spacing") for ax, word in (("x", "Sample"), ("y", "Line"), ("z", "Plane"))}
    except ImportError:
        return {"reason": "h5py is not installed, so the length of the image was not read from the file"}
    except Exception as err:                       # another layout
        return {"reason": f"the length of the image could not be read from the file: {type(err).__name__}: {err}"[:300]}
    if unit.lower() not in IMS_UM_PER_UNIT:
        return {"no_length_unit": True, "reason": f"the file gives the size of its image in the unit {unit[:40]!r}, which is "
                                                  "no unit of length that ImProc knows: no pixel size in micrometres is taken "
                                                  "from it"}
    out = {"um_per_unit": IMS_UM_PER_UNIT[unit.lower()], "pixels": {ax: n for ax, n in pixels.items() if n}, "rounded": {ax: v for ax, v in rounded.items() if v}}
    if not unit:
        out["no_unit"] = True
    for ax, (lo, hi) in zip("xyz", corners):
        try:
            size = abs(float(hi) - float(lo)) * out["um_per_unit"]
        except (TypeError, ValueError):
            continue
        if math.isfinite(size) and size > 0:
            out[ax] = size
            out.setdefault("unsure", {})[ax] = _ims_unsure(lo, hi)
    step = _ims_step(settings, corners[2], pixels["z"]) if out["um_per_unit"] == 1 else None
    if step:
        out["z_step"] = step
    return out


def _ims_unsure(*ends) -> float:
    """How much the length between two ends can be wrong, relative to it, because Imaris writes a number with six digits: 25636.2 stands for any
    number from 25636.15 to 25636.25. The ends are places on the stage, so a small image far from its origin has few digits left (27.2 um in
    a public file, known to 0.4 %; KNOWN_ISSUES 151). More digits than six are taken as they are."""
    half = 0.0
    for text in ends:
        value, shown = abs(float(text)), text.strip().lower().partition("e")[0]
        digits = max(6, len(shown.lstrip("+-0.").replace(".", "")))
        half += 0.5 * 10.0 ** (math.floor(math.log10(value)) + 1 - digits) if value else 0.0
    return half / abs(float(ends[1]) - float(ends[0]))


def _ims_fusion_settings(f) -> str:
    """The text that Andor Fusion (Dragonfly) writes into its .ims files, an attribute or a data set of DataSetInfo/CustomData; "" without it."""
    group, name = f["DataSetInfo"].get("CustomData"), "PSF Settings Configuration V2"
    if group is None:
        return ""
    where = group.attrs if name in group.attrs else {name: group[name][()]} if name in group else {}
    return (_ims_text(where, name) or "").replace("\x00", "")


def _ims_step(settings: str, ends: tuple, planes):
    """The distance of the planes that the settings of Andor Fusion state (ResolutionZ), when the length in Z agrees with it: Fusion writes the
    first and the last focus position as the ends, so the length is that of planes - 1 steps. None without these settings, for one plane, and when
    the numbers do not agree (a stack that was cropped or resampled since). The ends are stored with six digits, so the last digit that they show
    is allowed for."""
    try:
        step, (lo, hi) = float(json.loads(settings)["ResolutionZ"]), ends
        length = abs(float(hi) - float(lo))
        digit = max(10.0 ** -len(t.strip().partition(".")[2]) for t in ends)
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    if not (planes and planes > 1 and math.isfinite(step) and step > 0 and length > 0):
        return None
    off, off_n = abs(length / (planes - 1) - step), abs(length / planes - step)
    return step if off < off_n and off <= step * (0.002 + digit / length) else None


def _ims_numbered(group, prefix: str) -> dict:
    """{n: member} of the members of `group` named '<prefix> <n>'."""
    out = {}
    for name in group.keys():
        head, _, num = str(name).rpartition(" ")
        if head == prefix and num.isdigit():
            out[int(num)] = group[name]
    return out


def _ims_level_size(group):
    """(Z, Y, X) that the first channel of a resolution level states, or None."""
    for _, tg in sorted(_ims_numbered(group, "TimePoint").items()):
        for _, cg in sorted(_ims_numbered(tg, "Channel").items()):
            size = tuple(_ims_int(cg.attrs, f"ImageSize{ax}") for ax in "ZYX")
            return None if None in size else size
    return None


def ims_layout(h5, info: dict) -> tuple:
    """(layout, reason): where the planes of one Bio-Formats series of an .ims lie among the HDF5 data sets, or
    (None, reason) when they cannot be paired. When the file agrees with itself about the size of the image and
    Bio-Formats gives another one, `layout` has no "data", only "sizes" and "disagrees": the axes that differ. When the
    file does not agree with itself about it, `layout` has only "warning".

    `h5`: an open h5py.File (or a stand-in with the same mapping interface). `info`: the Bio-Formats series
    (lmproc.bf.Source.series_info). Bio-Formats gives the image itself, resolution level 0, as series 0; its plane
    (z, c, t) is data set TimePoint t / Channel c at index z, cropped to the image size. A smaller level is a resolution of
    that series, or, when it has fewer Z planes, a series of its own: since after 1.4.2 it is paired with the one level of
    the file (1, 2, ...) that states its size in X, Y and Z ("level" in `layout`).
    Paired only when: every channel group of the level states the same ImageSizeX/Y/Z, which equal those of
    Bio-Formats (and, for the image itself, DataSetInfo/Image where it states them); every data set is three-dimensional,
    at least that large, of one data type; and Bio-Formats gives one sample per pixel. Otherwise the reason says what
    differs and nothing is compared. A time point or channel that Bio-Formats gives and that has no data set (the
    acquisition was stopped, also inside a time point) is not in "data": the caller compares the others."""
    level = h5.get(IMS_LEVEL0) if hasattr(h5, "get") else None
    if level is None:
        return None, f"the file has no {IMS_LEVEL0!r} group, so it is not an Imaris 5.5 file as Imaris writes it"
    series = int(info.get("series", 0) or 0)
    if int(info.get("rgb_channel_count", 1) or 1) != 1:
        return None, "Bio-Formats gives several samples per pixel; Imaris stores one per channel, so nothing is paired"
    number, name = 0, IMS_LEVEL0
    if series != 0:
        size = tuple(int(info[k]) for k in ("size_z", "size_y", "size_x"))
        fit = [n for n, group in sorted(_ims_numbered(h5.get(IMS_LEVELS) or {}, "ResolutionLevel").items())
               if n > 0 and _ims_level_size(group) == size]
        if len(fit) != 1:
            return None, (f"Bio-Formats series {series} is a smaller resolution level of the image, but "
                          + (f"{len(fit)} levels" if fit else "no level") + f" of the file have its size (Z, Y, X) {size}")
        number, name = fit[0], f"{IMS_LEVELS}/ResolutionLevel {fit[0]}"
        level = h5.get(name)
    tps = _ims_numbered(level, "TimePoint")
    if not tps:
        return None, f"the group {name!r} holds no time point"
    want = {"Z": int(info["size_z"]), "Y": int(info["size_y"]), "X": int(info["size_x"]),
            "C": int(info["size_c"]), "T": int(info["size_t"])}
    data, dtypes, stated = {}, set(), set()
    for t, tg in sorted(tps.items()):
        for c, cg in sorted(_ims_numbered(tg, "Channel").items()):
            if "Data" not in cg:                   # as a channel that is not there
                continue
            d = cg["Data"]
            size = (_ims_int(cg.attrs, "ImageSizeZ"), _ims_int(cg.attrs, "ImageSizeY"), _ims_int(cg.attrs, "ImageSizeX"))
            if None in size:
                return None, f"time point {t}, channel {c} does not state ImageSizeX, ImageSizeY and ImageSizeZ"
            stated.add(size)
            if len(d.shape) != 3:
                return None, f"time point {t}, channel {c}: data set of shape {tuple(d.shape)}, not (Z, Y, X)"
            if any(int(a) < int(b) for a, b in zip(d.shape, size)):
                return None, (f"time point {t}, channel {c}: data set of shape {tuple(d.shape)} is smaller than the "
                              f"stated size (Z, Y, X) {size}")
            dtypes.add(np.dtype(d.dtype).newbyteorder("="))
            data[(t, c)] = d
    if not data:
        return None, f"no channel of the group {name!r} has a data set 'Data'"
    bf = (want["Z"], want["Y"], want["X"])
    if len(stated) != 1:
        why = f"the channels state different sizes (Z, Y, X): {sorted(stated)}; Bio-Formats gives {bf}"
        return {"warning": f"{why}. A part of a channel can be missing in the output"}, why
    z, y, x = stated.pop()
    image = h5.get("DataSetInfo/Image") if number == 0 else None         # it states the size of the image itself
    if image is not None:
        dsi = (_ims_int(image.attrs, "Z"), _ims_int(image.attrs, "Y"), _ims_int(image.attrs, "X"))
        if None not in dsi and dsi != (z, y, x):
            why = f"DataSetInfo/Image states (Z, Y, X) {dsi}, the channel groups {(z, y, x)}"
            if bf == (z, y, x):
                return None, why
            why += f"; Bio-Formats gives {bf}"
            return {"warning": f"{why}. A part of the image can be missing in the output"}, why
    if len(dtypes) != 1:
        return None, f"the data sets have different data types: {sorted(str(d) for d in dtypes)}"
    got = {"Z": z, "Y": y, "X": x, "C": 1 + max(c for _, c in data), "T": 1 + max(t for t, _ in data)}
    disagrees = {ax: (want[ax], got[ax]) for ax in "TCZYX"
                 if (want[ax] < got[ax] if ax in "TC" else want[ax] != got[ax])}
    if disagrees:
        return {"sizes": got, "disagrees": disagrees}, (
            f"the two readers do not cut the file alike: Bio-Formats series {series} has sizes {want}; "
            f"the Imaris data sets give {got}")
    return {"data": data, "sizes": got, "dtype": dtypes.pop(), "level": number}, ""


def ims_size_verdict(disagrees: dict) -> str:
    """What it means for the output that Bio-Formats gives another size than the data sets, their attributes and
    DataSetInfo/Image together (ims_layout), on the axes {axis: (Bio-Formats, Imaris)}. Bio-Formats takes X, Y and Z
    from the last attribute of these names in the file, so a second data set can set the size of the first.
      A smaller axis: a part of the image is not in the output. A larger X, Y or Z: pixels that the file does not hold.
    Both are wrong images. More time points or channels than the file holds are no such case: every recorded plane is
    there, and second_decode_ims compares it."""
    short = [ax for ax, (bf, ims) in disagrees.items() if bf < ims]
    if short:
        return f"a part of the image is not in the output (axis {', '.join(short)})"
    return f"the output has pixels that the file does not hold (axis {', '.join(disagrees)})"


def ims_chunks_not_stored(dataset, region) -> tuple:
    """(n_not_stored, n_in_region): of the chunks of an HDF5 data set that hold part of `region` (the image corner,
    a tuple of lengths per axis), how many the file never stored (HDF5 reads them as the fill value without an
    error). A data set that is not chunked counts as one chunk. (None, n) when the library cannot list the chunks."""
    chunks = getattr(dataset, "chunks", None)
    dsid = getattr(dataset, "id", None)
    if not chunks:
        try:
            return (0 if dsid.get_storage_size() > 0 else 1), 1
        except Exception:
            return None, 1
    per_axis = [math.ceil(int(r) / int(k)) for r, k in zip(region, chunks)]
    n_in_region = math.prod(per_axis)
    stored = set()

    def keep(info_):
        off = tuple(int(o) for o in info_.chunk_offset)
        if all(o < int(r) for o, r in zip(off, region)):
            stored.add(off)
    try:
        if hasattr(dsid, "chunk_iter"):           # HDF5 1.12.3 or later: one pass over the chunk index
            dsid.chunk_iter(keep)
        else:
            for i in range(int(dsid.get_num_chunks())):
                keep(dsid.get_chunk_info(i))
    except Exception:
        return None, n_in_region
    return n_in_region - len(stored), n_in_region


def zero_plane_sha256(n_bytes: int) -> str:
    """The SHA-256 of a plane of `n_bytes` zeros, computed in parts of 1 MiB."""
    h = hashlib.sha256()
    for k in range(0, n_bytes, 2 ** 20):
        h.update(bytes(min(2 ** 20, n_bytes - k)))
    return h.hexdigest()


def ims_filters(path: str) -> list | None:
    """The compression filters of the image data of an .ims, as second_decode_ims() records them (["Deflate (1)"], for
    example), read from the file without decoding a pixel; None (not known) when h5py is not installed or cannot read it."""
    found = set()
    try:
        with _open_ims(path) as f:
            def look(name, d):
                if name.rsplit("/", 1)[-1] == "Data" and hasattr(d, "id") and hasattr(d.id, "get_create_plist"):
                    plist = d.id.get_create_plist()
                    found.update(int(plist.get_filter(k)[0]) for k in range(plist.get_nfilters()))
            f[IMS_LEVELS].visititems(look)
    except Exception:
        return None
    return _filter_names(found)


def _filter_names(ids) -> list:
    return [f"{IMS_FILTER_NAMES.get(x, 'filter')} ({x})" for x in sorted(ids)]


def second_decode_ims(path: str, info: dict, zct: list, bf_hashes: list, h5=None, max_listed: int = 20) -> dict:
    """Decode the planes of one series of an Imaris .ims with h5py and compare their SHA-256 with `bf_hashes` (the
    digests of the same planes as Bio-Formats decodes them, C order; zct: the (z, c, t) of each). `h5`: an open
    h5py.File (else the file is opened here, with hdf5plugin's filters when it is installed). At most
    IMS_SLAB_BYTES of one channel and time point are in memory at a time, or one row of chunks when that is more.

    Returns {"decoder", "status", "passed", "reason", "match", "ims_sizes", "filters", "chunks_not_stored",
    "chunks_in_planes", "planes", "n_mismatched", "mismatched_planes", "seconds"}:
      status "identical", passed True: every plane gives the same digest, with the same data type;
      status "MISMATCH", passed False: at least one plane differs (each listed with its index, Z, C, T and both
          digests, at most `max_listed`), or Bio-Formats gives an image of another size than the file states
          (ims_size_verdict; no plane is listed), or the file holds values that the data type of Bio-Formats cannot hold
          (in_the_type_of; with two data types the values are compared, and "data_types" names both);
      status "not compared", passed None, with the reason: h5py is not installed; a data set needs a compression
          filter that this HDF5 cannot use (hdf5plugin not installed, for example); the two readers do not cut
          the file alike (ims_layout); or h5py cannot open or decode the file
          ("exception" holds its text). A disagreement found before such an exception still fails.
    A time point or channel that Bio-Formats gives and the file has no data set for was never recorded. Bio-Formats
    gives zeros for its planes; they are counted in "planes_not_recorded", with a "warning", and are not among "planes".
    When Bio-Formats gives anything else for one of them, the series fails.
    "chunks_not_stored": the number of chunks of the level-0 data sets that hold part of the image and that the file
    never stored (both readers give the fill value there, normally zeros, and agree), out of "chunks_in_planes"; None
    when the library could not list them. It is given with every status once the layout is known."""
    import time
    t0 = time.time()
    try:
        import h5py as _h5py
        version = f"h5py {_h5py.__version__} (HDF5 {_h5py.version.hdf5_version})"
    except ImportError:
        _h5py = None
        version = "h5py not installed"
    try:
        import hdf5plugin as _plugin
        version += f", hdf5plugin {getattr(_plugin, 'version', 'unknown version')}"
    except ImportError:
        version += ", without hdf5plugin"
    rec = {"decoder": version, "status": "not compared", "passed": None, "reason": "",
           "match": "none", "planes": 0, "n_mismatched": 0, "mismatched_planes": []}

    def done(**kw):
        rec.update(kw)
        rec["seconds"] = round(time.time() - t0, 3)
        return rec
    own = h5 is None
    try:
        f = _open_ims(path) if own else h5
    except ImportError:
        return done(reason="h5py is not installed, so the .ims is not decoded a second time (pip install h5py "
                           "hdf5plugin)")
    except Exception as err:
        return done(reason=f"h5py cannot open the file: {type(err).__name__}: {err}"[:300],
                    exception=f"{type(err).__name__}: {err}"[:300])
    try:
        layout, why = ims_layout(f, info)
        if layout is None:
            return done(reason=why)
        if "warning" in layout:
            return done(reason=why, warning=layout["warning"])
        if "disagrees" in layout:
            return done(status="MISMATCH", passed=False, reason=f"{ims_size_verdict(layout['disagrees'])}: {why}",
                        ims_sizes=layout["sizes"])
        sizes = layout["sizes"]
        rec.update(match="position", ims_sizes=sizes, ims_resolution_level=layout.get("level", 0))
        # every compression filter of every data set must be usable by this HDF5, else it is not compared
        filters, missing = set(), set()
        for d in layout["data"].values():
            try:
                plist = d.id.get_create_plist()
                for k in range(plist.get_nfilters()):
                    fid = int(plist.get_filter(k)[0])
                    filters.add(fid)
                    if _h5py is not None and not _h5py.h5z.filter_avail(fid):
                        missing.add(fid)
            except AttributeError:
                break                              # a stand-in without a property list: nothing to check
        rec["filters"] = _filter_names(filters)
        region = (sizes["Z"], sizes["Y"], sizes["X"])
        not_stored, in_planes, unknown = 0, 0, False
        for d in layout["data"].values():
            n, m = ims_chunks_not_stored(d, region)
            in_planes += m
            if n is None:
                unknown = True
            else:
                not_stored += n
        rec.update(chunks_not_stored=None if unknown else not_stored, chunks_in_planes=in_planes)
        if missing:
            names = ", ".join(_filter_names(missing))
            return done(reason=(f"the data sets need the compression filter(s) {names}, which this HDF5 cannot use "
                                "(pip install hdf5plugin)"))
        want_dtype = np.dtype(BF_NUMPY_DTYPES.get(info.get("pixel_type"), str(info.get("pixel_type"))))
        if len(zct) != len(bf_hashes):
            return done(reason=f"{len(zct)} plane(s) named but {len(bf_hashes)} Bio-Formats digest(s) given")
        if layout["dtype"] != want_dtype:
            rec["data_types"] = f"h5py {layout['dtype']}, Bio-Formats {want_dtype}: the values are compared"
        # Planes are read channel by channel and time point by time point, in slabs of whole chunks along Z (at most
        # IMS_SLAB_BYTES), so that every compressed chunk is decoded once whatever order Bio-Formats lists the
        # planes in; the digests are then compared in Bio-Formats' order. When one layer of chunks is larger than that
        # (a stitched image: 32 planes of 8192 x 8192 pixels are 4 GiB), it is read in bands of whole chunks along Y, and
        # the rows go into one running digest per plane: the bytes, and so the digest, are those of the whole plane.
        plane_bytes = sizes["Y"] * sizes["X"] * layout["dtype"].itemsize
        by_key = {}
        for i, (z, c, t) in enumerate(zct):
            by_key.setdefault((int(t), int(c)), []).append((int(z), i))
        absent = sorted(key for key in by_key if key not in layout["data"])
        if absent:
            n_absent = sum(len(by_key[key]) for key in absent)
            names = [f"T {t} C {c}" for t, c in absent]
            rec.update(planes_not_recorded=n_absent, planes_not_recorded_list=sorted(i for key in absent for _, i in by_key[key]), warning=(
                f"{n_absent:,} of the {len(zct):,} planes were never recorded: the .ims has no data for "
                + ", ".join(names[:6]) + (f" and {len(names) - 6} more" if len(names) > 6 else "")
                + " (counted from 0). They are zeros in the output"))
            zeros = zero_plane_sha256(sizes["Y"] * sizes["X"] * want_dtype.itemsize)       # as Bio-Formats gives them
            made_up = [dict(plane=i, zct=[int(v) for v in zct[i]], bioformats_sha256=bf_hashes[i], h5py_sha256=None)
                       for key in absent for _, i in sorted(by_key.pop(key)) if bf_hashes[i] != zeros]
            if made_up:
                return done(status="MISMATCH", passed=False, n_mismatched=len(made_up), mismatched_planes=made_up[:max_listed],
                            reason=f"Bio-Formats gives pixels for {len(made_up)} plane(s) that the file does not hold")
        digests = [None] * len(zct)
        error, lost = None, 0
        try:
            for key in sorted(by_key):
                d = layout["data"][key]
                chunk_z, chunk_y = (int(k) for k in d.chunks[:2]) if getattr(d, "chunks", None) else (1, 1)
                depth = max(chunk_z, (IMS_SLAB_BYTES // max(1, plane_bytes)) // chunk_z * chunk_z)
                layers = {}
                for z, i in sorted(by_key[key]):
                    if not 0 <= z < sizes["Z"]:
                        raise IndexError(f"plane {i}: Z index {z} outside 0 to {sizes['Z'] - 1}")
                    layers.setdefault((z // depth) * depth, []).append((z, i))
                for z0, planes in layers.items():
                    z1 = min(z0 + depth, sizes["Z"])
                    row_bytes = max(1, (z1 - z0) * sizes["X"] * layout["dtype"].itemsize)
                    band = max(chunk_y, (IMS_SLAB_BYTES // row_bytes) // chunk_y * chunk_y)
                    running = {i: hashlib.sha256() for _, i in planes}
                    for y0 in range(0, sizes["Y"], band):
                        slab = np.asarray(d[z0: z1, y0: min(y0 + band, sizes["Y"]), : sizes["X"]])
                        for z, i in planes:
                            pl, k = in_the_type_of(np.ascontiguousarray(slab[z - z0]), want_dtype)
                            lost += k
                            running[i].update(pl.tobytes())
                        del slab
                    for i, h in running.items():
                        digests[i] = h.hexdigest()
        except Exception as err:
            error = f"{type(err).__name__}: {err}"[:300]
        n = sum(x is not None for x in digests)
        bad = []
        for i, (z, c, t) in enumerate(zct):
            if digests[i] is not None and digests[i] != bf_hashes[i]:
                bad.append({"plane": i, "zct": [int(z), int(c), int(t)], "bioformats_sha256": bf_hashes[i],
                            "h5py_sha256": digests[i]})
        if error is not None:
            if bad:                               # a disagreement already found stands
                return done(status="MISMATCH", passed=False, planes=n, n_mismatched=len(bad),
                            mismatched_planes=bad[:max_listed], exception=error,
                            reason=f"{len(bad)} plane(s) differ before h5py stopped: {error}")
            return done(reason=f"h5py cannot decode this series: {error}", exception=error, planes=n)
        if bad:
            return done(status="MISMATCH", passed=False, planes=n, n_mismatched=len(bad),
                        mismatched_planes=bad[:max_listed],
                        reason=f"{len(bad)} of {n} plane(s) decode differently in Bio-Formats and h5py")
        if lost:
            return done(status="MISMATCH", passed=False, planes=n, reason=other_values(lost, layout["dtype"], want_dtype, "h5py"))
        damaged = {(z, *key): why for key in by_key for z, why in ims_lost_blocks(layout["data"][key], region).items() if (z, *key) in {(z_, *key) for z_, _ in by_key[key]}}
        if damaged:                               # both readers give the same pixels for them, and they can be wrong
            names = ", ".join(f"Z {z} C {c} T {t}" for z, t, c in sorted(damaged)[:6]) + (f" and {len(damaged) - 6} more" if len(damaged) > 6 else "")
            first = damaged[min(damaged)]
            return done(planes=n - len(damaged), planes_unreadable=len(damaged), exception=first,
                        warning=f"look at the image: the data of {len(damaged):,} of the {len(zct):,} planes are damaged in the file: {names} (counted from 0). Bio-Formats and h5py "
                                "give pixels for them without an error, and they can be wrong",
                        reason=f"{len(damaged):,} of the {len(zct):,} planes cannot be compared, their data are damaged: {names} (counted from 0; {first})")
        return done(status="identical", passed=True, planes=n)
    except Exception as err:
        text = f"{type(err).__name__}: {err}"[:300]
        return done(reason=f"h5py cannot decode this series: {text}", exception=text)
    finally:
        if own:
            try:
                f.close()
            except Exception:
                pass


LZ4_FILTER, LZ4_ZEROS = 32004, 4096           # the HDF5 filter LZ4; a block of a disk


def zeros_in_lz4(chunk: bytes) -> str:
    """Why a chunk that the HDF5 filter LZ4 compressed is damaged: one of its blocks holds 4,096 zero bytes in a row, as a part that was not written or not copied
    has; "" when it does not (known issue 611). LZ4 has no checksum: it can decode such a block without an error, and both readers then give the same wrong
    values. An undamaged block cannot hold such a run, because LZ4 writes any run as a match of a few bytes; the longest one in 51 chunks of three public files was
    106. A block that LZ4 could not make smaller is stored as it is, and black can be thousands of zeros there, so it is left out.
    chunk: as stored: 8 bytes length, 4 bytes length of a block, then for each block 4 bytes stored length and the data (all big-endian)."""
    if chunk.find(b"\0" * LZ4_ZEROS) < 0:
        return ""
    size, block, at = int.from_bytes(chunk[:8], "big"), int.from_bytes(chunk[8:12], "big"), 12
    while size > 0 and block > 0 and at + 4 <= len(chunk):
        whole, n = min(block, size), int.from_bytes(chunk[at:at + 4], "big")
        hole = chunk.find(b"\0" * LZ4_ZEROS, at + 4, at + 4 + n) if n != whole else -1
        if hole >= 0:
            return f"{LZ4_ZEROS:,} or more zeros in a row from byte {hole:,} of a compressed chunk on: this part was lost"
        if n == 0:
            break
        at, size = at + 4 + n, size - whole
    return ""


def ims_lost_blocks(data, region: tuple) -> dict:
    """{Z index: why} for the planes of a data set of an .ims of which a chunk lost a part (zeros_in_lz4); region: (Z, Y, X), the part of the data set that is the
    image. {} for a data set without the filter LZ4, and for a stand-in without chunks."""
    try:
        plist, ids = data.id.get_create_plist(), data.id
        filters = [int(plist.get_filter(k)[0]) for k in range(plist.get_nfilters())]
        if LZ4_FILTER not in filters:
            return {}
        bit, found = 1 << filters.index(LZ4_FILTER), {}
        for k in range(ids.get_num_chunks()):
            offset = ids.get_chunk_info(k).chunk_offset
            if any(o >= n for o, n in zip(offset, region)):
                continue                          # filling beside the image
            mask, stored = ids.read_direct_chunk(offset)
            why = "" if mask & bit else zeros_in_lz4(stored)
            if why:
                found.update(dict.fromkeys(range(offset[0], min(offset[0] + data.chunks[0], region[0])), why))
        return found
    except AttributeError:                        # a stand-in, or an h5py without these functions
        return {}


TESTED_BIOFORMATS = BIOFORMATS["version"]          # the release that ImProc installs


def ims_not_confirmed(rec: dict, info: dict, bf_hashes: list, imaris_cache: str | None, enabled: bool,
                      bioformats: str | None = TESTED_BIOFORMATS) -> dict:
    """The rules for an .ims whose planes the second decoder did not compare (`rec`, passed None; since after 1.4.2, the last
    one since after 1.3.1). In every release from 8.1.0 to 9.0.0 Bio-Formats can give zeros for a part of an .ims, without an error: whole planes
    (KNOWN_ISSUES 90; ImProc switches off the cache that does it, lmproc.bf.imaris_cache_off), and parts of planes for
    some files that are compressed with LZ4 (KNOWN_ISSUES 91). The series fails (passed False, with the reason):
      * when that cache could not be switched off (`imaris_cache` starts with IMARIS_CACHE_NOT_OFF);
      * when a plane is all zeros. A black plane is possible, but then a second reader can confirm it. This holds with
        second_decoder.enabled: false too when EVERY plane is zeros: such an image is of no use, and a fault of the reader gives it;
      * when the file is compressed with a filter that HDF5 does not bring itself, LZ4 for example (rec["filters"]);
      * when another release of Bio-Formats than the tested one read it (`bioformats`, its version): what is wrong in that
        one is not known here.
    With second_decoder.enabled: false (`enabled` False), the last three give a "warning" and no failure, because the comparison
    was given up on purpose; only a series in which every plane is zeros fails all the same. Without h5py the compression is not known, and nothing here tells of it (`lmproc` then says
    at the end of the step that the pixels of the .ims were not checked). A record with a result (passed True or False)
    is returned as it is."""
    if imaris_cache is not None:
        rec["bioformats_imaris_cache"] = imaris_cache
    if rec.get("passed") is not None or rec.get("planes_unreadable"):        # the other planes were compared; these fail by themselves (convert.refuse_damaged_planes)
        return rec
    why = []
    if imaris_cache is not None and imaris_cache.startswith(IMARIS_CACHE_NOT_OFF):
        why.append(f"the cache of the Imaris reader of Bio-Formats, which can give wrong planes, {imaris_cache}")
    dtype = np.dtype(BF_NUMPY_DTYPES.get(info.get("pixel_type"), str(info.get("pixel_type"))))
    zeros = zero_plane_sha256(int(info["size_y"]) * int(info["size_x"]) * dtype.itemsize
                              * int(info.get("rgb_channel_count", 1) or 1))
    n = sum(h == zeros for h in bf_hashes)
    doubts = []
    if n:
        rec["zero_planes_not_confirmed"] = n
        text = (f"{n:,} of the {len(bf_hashes):,} planes are all zeros, and no second reader confirmed that the file "
                "holds zeros there")
        if n < len(bf_hashes) or enabled:
            doubts.append(text)
        else:                                                      # nothing but zeros: not accepted on the word of one reader
            why.append(text + ". A series of nothing but zeros is refused with the second decoder switched off too. Set "
                              "second_decoder.enabled to true, which needs h5py, and hdf5plugin for LZ4, and convert it again: "
                              "it is accepted when h5py finds the same zeros in the file")
    added = [x for x in rec.get("filters") or [] if int(x.rsplit("(", 1)[1][:-1]) > 255]       # HDF5 has 1 to 255 itself
    if added:
        doubts.append(f"the .ims is compressed with {', '.join(added)}, for which Bio-Formats can give zeros in a part of the "
                      "image, and no second reader confirmed the pixels")
    if str(bioformats) != TESTED_BIOFORMATS:
        doubts.append(f"Bio-Formats {bioformats} is not the release that this version of ImProc is tested with "
                      f"({TESTED_BIOFORMATS}): some releases give zeros for a part of an .ims without an error")
    if enabled:
        why += doubts
    elif doubts:
        rec["warning"] = ". Also, ".join(([rec["warning"]] if rec.get("warning") else []) + doubts)
    if why:
        rec.update(passed=False, reason=f"not compared ({rec.get('reason')}), and " + "; and ".join(why))
    return rec


BYTES_OF_A_SAMPLE = {"int8": 1, "uint8": 1, "int16": 2, "uint16": 2, "int32": 4, "uint32": 4, "float": 4, "double": 8}


@functools.lru_cache(maxsize=256)
def _sha256_of_zeros(n: int) -> str:
    digest, piece = hashlib.sha256(), memoryview(bytes(2 ** 20))
    for k in range(0, n, len(piece)):
        digest.update(piece[:n - k])
    return digest.hexdigest()


def never_recorded(record: dict) -> bool:
    """True when the record of a converted image says already that some of its planes were never recorded (an .ims, a .czi: known issue 162)."""
    second = (record.get("verification") or {}).get("second_decoder") or {}
    return bool(second.get("planes_not_recorded")) or NEVER_RECORDED in str((record.get("source_check") or {}).get("warning"))


def only_zeros(record: dict) -> bool:
    """Whether every plane of a converted image holds nothing but zeros. record: that of its conversion."""
    info = record.get("series_info") or {}
    try:
        size = BYTES_OF_A_SAMPLE[info["pixel_type"]] * int(info["size_x"]) * int(info["size_y"]) * int(info.get("rgb_channel_count") or 1)
    except (KeyError, TypeError, ValueError):
        return False
    return set(record.get("plane_sha256") or []) == {_sha256_of_zeros(size)}


def zero_planes(record: dict) -> list:
    """The numbers of the planes of a converted image that hold nothing but zeros, by the SHA-256 of each; [] when the record does not say. record: that of its conversion."""
    info, hashes = record.get("series_info") or {}, record.get("plane_sha256") or []
    try:
        size = BYTES_OF_A_SAMPLE[info["pixel_type"]] * int(info["size_x"]) * int(info["size_y"]) * int(info.get("rgb_channel_count") or 1)
    except (KeyError, TypeError, ValueError):
        return []
    zeros = _sha256_of_zeros(size) if len(hashes) > 1 else None
    return [k for k, digest in enumerate(hashes) if digest == zeros]


def planes_of_zeros(record: dict) -> str:
    """How many planes of a converted image hold nothing but zeros while others hold a picture, in words, or "" (since 1.4.1; known issue 231).
    record: that of its conversion.

    A recording that was stopped keeps its full size in a Leica .lif, and every reader gives zeros for the planes that were never recorded, so no
    comparison of two readers finds them. The SHA-256 of each plane shows it, also in the records of earlier versions. Zeros can be real, too: a dark
    end of a computed stack, a channel without any signal. So this is something to look at, and no fault. "" when all planes are so."""
    hashes, zct = record.get("plane_sha256") or [], record.get("plane_zct") or []
    black = zero_planes(record)
    if not 0 < len(black) < len(hashes):
        return ""
    named = [" ".join(f"{axis} {int(v) + 1}" for axis, v in zip("ZCT", zct[k])) for k in black[:4] if k < len(zct)]
    return (f"{len(black):,} of the {len(hashes):,} planes hold{'s' * (len(black) == 1)} nothing but zeros ({', '.join(named)}{', ...' if len(black) > 4 else ''}, "
            "counted from 1): they were never recorded, as when a recording was stopped, or nothing was seen there")


def repeated_planes(record: dict) -> str:
    """How many planes of a converted image hold exactly the picture of an earlier plane, in words, or "" (known issue 236). record: that of its
    conversion.

    NIS-Elements fills a channel that was recorded at some time points only with copies of its last picture; Imaris holds a flat channel in every depth
    of the stack; and a recording can repeat a picture by a fault of the microscope. The file holds these pixels, so every reader gives them, and two
    pictures of a detector are never equal by chance. Planes of zeros are left to planes_of_zeros(), and so are planes of one row, whose few pixels
    can be equal by chance. The SHA-256 of each plane shows it, also in the records of earlier versions."""
    info, hashes, zct = record.get("series_info") or {}, record.get("plane_sha256") or [], record.get("plane_zct") or []
    try:
        if int(info["size_y"]) < 2 or len(zct) != len(hashes):
            return ""
        size = BYTES_OF_A_SAMPLE[info["pixel_type"]] * int(info["size_x"]) * int(info["size_y"]) * int(info.get("rgb_channel_count") or 1)
    except (KeyError, TypeError, ValueError):
        return ""
    first, again = {}, []
    for k, digest in enumerate(hashes):
        if first.setdefault(digest, k) != k:
            again.append((first[digest], k))
    if again and _sha256_of_zeros(size) in first:
        again = [(a, b) for a, b in again if hashes[b] != _sha256_of_zeros(size)]
    if not again:
        return ""
    moving = [axis for axis, values in zip(range(3), zip(*zct)) if len(set(values)) > 1]               # an axis of one position is not named
    named = [" = ".join(" ".join(f"{'ZCT'[axis]} {int(zct[k][axis]) + 1}" for axis in moving) for k in (b, a)) for a, b in again[:3]]
    return (f"{len(again):,} of the {len(hashes):,} planes hold{'s' * (len(again) == 1)} exactly the picture of an earlier plane "
            f"({', '.join(named)}{', ...' if len(again) > 3 else ''}, counted from 1): a channel that was recorded at fewer time points or depths than the others "
            "was filled up with copies, the recording repeated a picture, or all pixels have one value")


def second_decoder_check(path: str, ext: str | None, info: dict, zct: list, bf_hashes: list,
                         uid: str | None = None, occurrence: int = 0, enabled: bool = True,
                         n_series: int | None = None, imaris_cache: str | None = None,
                         bioformats: str | None = TESTED_BIOFORMATS,
                         source_facts: dict | None = None) -> dict:
    """_second_decoder_check, and one rule for all formats: a series passes only when each of its planes was compared, or is counted among those that the
    file does not hold ("planes_not_recorded"). No reader is known to leave one out without a word; this would say so."""
    rec = _second_decoder_check(path, ext, info, zct, bf_hashes, uid, occurrence, enabled, n_series, imaris_cache, bioformats, source_facts)
    seen = int(rec.get("planes") or 0) + int(rec.get("planes_not_recorded") or 0)
    if rec["passed"] and not seen == len(zct) == len(bf_hashes):
        rec.update(status="not compared", passed=None, reason=f"{rec['decoder']} compared or counted {seen:,} of the {max(len(zct), len(bf_hashes)):,} planes")
    return rec


def _second_decoder_check(path, ext, info, zct, bf_hashes, uid, occurrence, enabled, n_series, imaris_cache, bioformats, source_facts) -> dict:
    """The second decode of `convert` for one series: second_decode_lif() for a .lif source, second_decode_nd2()
    for a .nd2 source (since 1.2.0), second_decode_ims() for an .ims source (since after 1.3.1; "warning" says when the
    file does not hold every block of the image, because both readers then agree on zeros), and
    second_decode.second_decode() for .czi, .lsm, .oib, .oif and .oir (since after 1.4.2; source_facts:
    bf.Source.second_decode_facts); for any other format, or when switched off by the configuration
    (second_decoder.enabled: false), a record with status "not compared" and the reason. Never "passed" without a
    comparison (passed None). An .ims that was not compared can fail (ims_not_confirmed; `imaris_cache`:
    lmproc.bf.Source.imaris_cache; `bioformats`: the version of the release that read it)."""
    ext = (ext if isinstance(ext, str) and ext else os.path.splitext(str(path))[1]).lower()
    lib = SECOND_DECODERS.get(ext)
    if lib is None:
        return {"decoder": None, "status": "not compared", "passed": None,
                "reason": f"no second decoder for {ext or 'files without an extension'} (only "
                          + ", ".join(f"{e}: {v}" for e, v in SECOND_DECODERS.items()) + ")"}
    if not enabled:
        rec = {"decoder": lib, "status": "not compared", "passed": None,
               "reason": "switched off by the configuration (second_decoder.enabled: false)"}
        if ext != ".ims":
            return rec
        rec["filters"] = ims_filters(path)
        return ims_not_confirmed(rec, info, bf_hashes, imaris_cache, enabled, bioformats)
    if ext == ".nd2" and is_tiff(path):            # as ImageJ saves it under the old name
        return second_decode(path, ext, info, zct, bf_hashes, kind=TiffReader, n_series=n_series)
    if ext == ".nd2":
        return second_decode_nd2(path, info, zct, bf_hashes, n_series=n_series)
    if ext == ".ims":
        rec = second_decode_ims(path, info, zct, bf_hashes)
        if rec.get("chunks_not_stored"):
            text = (f"{rec['chunks_not_stored']:,} of the {rec['chunks_in_planes']:,} blocks of the image are not stored in the "
                    ".ims: every reader gives zeros for them. They can be black pixels that were left out, or data that "
                    "were never written")
            rec["warning"] = f"{rec['warning']}. Also, {text}" if rec.get("warning") else text
        if rec["passed"] is None and "filters" not in rec:         # it stopped before it looked at them
            rec["filters"] = ims_filters(path)
        return ims_not_confirmed(rec, info, bf_hashes, imaris_cache, enabled, bioformats)
    if ext in READERS:
        return second_decode(path, ext, info, zct, bf_hashes, **(source_facts or {}))
    return second_decode_lif(path, info, zct, bf_hashes, uid, occurrence, n_series=n_series)


# ---------------------------------------------------------------------------------------------------------------
# A check of the pixel size against the vendor metadata (since after 1.1.0)
# ---------------------------------------------------------------------------------------------------------------
# The pixel size that Bio-Formats gives is compared, per axis, with the value that the catalogue read from the
# vendor metadata without Bio-Formats' pixel-size code (lmproc.catalog: the LAS X dimension description of a .lif
# through liffile; the cellSens "Calibration" entry of a .vsi, which Bio-Formats itself reads into its original
# metadata from the numbers that also set its pixel size, so for a .vsi only Bio-Formats' step from that entry to
# the OME pixel size is checked; the Scaling entry of a .czi, read by lmproc.czi_pixel_size). Both values follow the convention of the format, so
# like values are compared (the record names the convention). A wrong value of the decoder is otherwise written,
# read back and compared with itself.
PIXEL_SIZE_POLICIES = ("refuse", "ome", "vendor")      # convert.on_pixel_size_mismatch
# Relative tolerance per format, each with its reason (recorded with every check). Measured 2026-12-12 with
# lmproc.tools.pixel_size_agreement: .lif on public files; .vsi on files that are not public (only pass or fail
# per tolerance and the data type were reported from that run). Public .vsi files exist (OME sample archive,
# folder CellSens/evident): three were converted after 1.2.0 and the check agreed on them, but their licence was
# not established, so they are in no fetch script and no test, and the measurement stands on the other files.
PIXEL_SIZE_TOLERANCE_BY_FORMAT = {
    ".lif": 1e-9,
    ".vsi": 1e-9,
    ".ims": 1e-6,
    ".czi": 1e-9,
    ".nd2": 1e-9,
    ".lsm": 1e-9,
    ".oif": 1e-9,
    ".oib": 1e-9,
    ".oir": 1e-9,
}
# Z of a .lif: Bio-Formats takes it from another entry than the second reading, with other digits
PIXEL_SIZE_Z_TOLERANCE_BY_FORMAT = {".lif": 1e-5}
PIXEL_SIZE_Z_TOLERANCE_REASON_BY_FORMAT = {
    ".lif": ("measured on 803 stacks of 45 public .lif files (2026-12-26): at most 4.4e-7 for the 55 with the entry dblStepSize, because the "
             "length of the stack is stored with seven digits, and at most 2.2e-16 for the others. 1e-5 is below 1 / N for every stack of "
             "fewer than 100,000 planes, so the other convention (length / N) always shows."),
}
_OIF_TOLERANCE_REASON = (
    "measured on 198 images of 192 public .oif and .oib files (2026-12-26): relative differences 0 to 1.4e-16 on all 395 axes that were "
    "compared, floating-point rounding. X and Y are stated twice in the file, as the length of the scan and as the size of a pixel, and "
    "Bio-Formats takes the second. 1e-9 is the tolerance of the read-back comparison of pixel sizes.")
PIXEL_SIZE_TOLERANCE_REASON_BY_FORMAT = {
    ".lif": ("measured on the 9 series to convert of the 5 public .lif files of paper/demo/open_data_sources.json "
             "(2026-12-12): relative differences 0 to 2.0e-16 on every axis compared, floating-point rounding, "
             "because both readers apply length / (N - 1) to the same stored text. 1e-9 is the tolerance of the "
             "read-back comparison of pixel sizes: about 10^7 times the measured differences, and below "
             "1 / (N - 1) for any N below 10^9, so the other convention (length / N) always shows."),
    ".vsi": ("measured on cellSens files that are not public (2026-12-12): every one of the 48 series with an axis compared (46 to convert; spinning-disk confocal "
             "and upright widefield, single planes, colour images, Z stacks, a time series, projections and a "
             "deconvolved image) agrees within 1e-12; only pass or fail per tolerance was reported. 1e-9 is the "
             "tolerance of the read-back comparison of pixel sizes. Three public .vsi of the OME sample archive "
             "(folder CellSens/evident) were converted after 1.2.0: on the 6 of their 11 series with a vendor "
             "value, X and Y agreed with a relative difference of 0. The licence of these files was not "
             "established, so they are in no fetch script and the measurement is not repeatable from this "
             "repository. TODO: repeat on a public .vsi whose licence allows it."),
    ".ims": ("the length of the image that the file states / the number of pixels of the series. Bio-Formats can give a "
             "smaller resolution level the pixel size of the full image (wrong by a factor of 2 or more), can take the "
             "length of another image in the file, and does not look at the unit. Measured on 19 public .ims files (2026-12-27): "
             "after the corrections of lmproc.pixel_size_corrections the relative difference is 0 for the image itself in all but one, which "
             "holds 22 images and is refused, because both readers take the same text. It does not check the calibration."),
    ".czi": ("measured on 119 images of 80 public .czi files that state a pixel size (2026-12-26): the relative difference is 0 on all "
             "295 axes, because both readers multiply the same text by 10^6. 1e-9 is the tolerance of the read-back comparison of "
             "pixel sizes."),
    ".nd2": ("measured on 42 public .nd2 files (2026-12-26): the relative difference is 0 on every axis, because both readers give the "
             "stored number. 1e-9 is the tolerance of the read-back comparison of pixel sizes."),
    ".lsm": ("measured on 332 images of 325 public .lsm files (2026-12-26): the relative difference is 0 on all 677 axes that were compared, "
             "because both readers multiply the same stored number by 10^6. 1e-9 is the tolerance of the read-back comparison of pixel sizes."),
    ".oif": _OIF_TOLERANCE_REASON,
    ".oib": _OIF_TOLERANCE_REASON,
    ".oir": ("measured on 54 images of 54 public .oir files (2026-12-26): the relative difference is 0 on all 125 axes that were compared, because "
             "both readers take a number as the file stores it: for X and Y the same entry, for the 17 stacks the length of a pixel in Z against "
             "the step of the stack, which are the same text in these files. 1e-9 is the tolerance of the read-back comparison of pixel sizes."),
}
# For a format not listed above: PROVISIONAL (TODO). No such format has a vendor reader of the pixel size today, so no check uses this
# value until a reader is added; the value is fixed by a measurement before then.
PIXEL_SIZE_REL_TOLERANCE = 1e-4
PIXEL_SIZE_REL_TOLERANCE_REASON = (
    "provisional (TODO: to be fixed from a measurement; no public file of this format was measured): small enough "
    "to show a convention that differs by one pixel in 10,000, and large enough for a vendor value stored as "
    "decimal text with five significant digits (relative rounding at most 5e-5)")


def pixel_size_tolerance(ext: str | None) -> tuple:
    """(relative tolerance, reason) of the pixel-size check for a file extension: the measured value of
    PIXEL_SIZE_TOLERANCE_BY_FORMAT, else the provisional PIXEL_SIZE_REL_TOLERANCE."""
    ext = (ext or "").lower()
    if ext in PIXEL_SIZE_TOLERANCE_BY_FORMAT:
        return PIXEL_SIZE_TOLERANCE_BY_FORMAT[ext], PIXEL_SIZE_TOLERANCE_REASON_BY_FORMAT[ext]
    return PIXEL_SIZE_REL_TOLERANCE, PIXEL_SIZE_REL_TOLERANCE_REASON


def relative_difference(a: float, b: float) -> float:
    """|a - b| / max(|a|, |b|): symmetric, 0 for equal values."""
    m = max(abs(a), abs(b))
    return 0.0 if m == 0 else abs(a - b) / m


def screen_resolution(um) -> str:
    """Why a pixel size is no measurement: 25,400 um / 72 or / 96 is the resolution of a screen, which a program writes when it knows no
    size (KNOWN_ISSUES 133; the reader of the image, and the file itself, then give it as a length). "" for every other value.
    A file can hold it as whole pixels per metre (2,834 or 2,835 and 3,779 or 3,780, up to 0.023 % beside) or per centimetre (28 and 38)."""
    for dpi in (72, 96):
        for size in (25400.0 / dpi, 10000.0 / round(dpi / 2.54)):
            if um is not None and relative_difference(float(um), size) <= 2.5e-4:
                about = "" if relative_difference(float(um), 25400.0 / dpi) <= 1e-4 else "about "
                return f"{float(um):.6g} um is {about}25.4 mm / {dpi}, the resolution of a screen that a program writes when it knows no pixel size"
    return ""


def check_pixel_size(info: dict, vendor: dict | None, ext: str | None = None,
                     tolerance: float | None = None) -> dict:
    """Compare, per axis (X, Y, Z), the Bio-Formats pixel size of a series with the vendor value.

    info: lmproc.bf.Source.series_info (physical_size_<axis>_um); vendor: enrich["vendor_pixel_size"] of the
    catalogue row, {"x_um", "y_um", "z_um", "source", "convention", "not_checked": {axis: reason}}, or None.
    Returns {"outcome": "ok" | "mismatch" | "not_checked", "tolerance_relative", "tolerance_reason",
    "vendor_source", "convention", "axes": {axis: {"bioformats_um", "vendor_um", "relative_difference",
    "outcome", "reason"}}}. An axis is "ok" when both values exist and differ by at most `tolerance` (relative),
    "mismatch" when they differ by more, "not_checked" (with the reason) when one value is missing, "no_length" when Bio-Formats gives a
    value although the axis is no length, or the file states none (vendor["no_length"] = {axis: reason}), and when X or Y is the
    resolution of a screen (screen_resolution; Z then too, where it has that value). Since 1.4.1. vendor["only_differs"] = {axis: reason}: a
    value that is not independent; an axis that fits it is "not_checked" with this reason, and one that does not is a "mismatch";
    vendor["within"] = {axis: tolerance}, where the value is not exact; vendor["expected"] = {axis: um} for an axis under "not_checked": a value that is no reading
    of the file. Where it differs, "expected_um" and the reason say so. The outcome is
    "mismatch" if any axis is, else "ok" if any axis is, else "not_checked". tolerance None: the tolerance of the
    format (pixel_size_tolerance); a number is used as given (reason "given by the caller")."""
    vendor = vendor if isinstance(vendor, dict) else None
    ext = (ext or "").lower()
    z_tolerance = PIXEL_SIZE_Z_TOLERANCE_BY_FORMAT.get(ext) if tolerance is None else None
    if tolerance is None:
        tolerance, reason = pixel_size_tolerance(ext)
    else:
        tolerance, reason = float(tolerance), "given by the caller"
    rec = {"tolerance_relative": tolerance, "tolerance_reason": reason,
           **({"tolerance_relative_z": z_tolerance, "tolerance_reason_z": PIXEL_SIZE_Z_TOLERANCE_REASON_BY_FORMAT[ext]} if z_tolerance else {}),
           "vendor_source": (vendor or {}).get("source"), "convention": (vendor or {}).get("convention"),
           "y_dimension": (vendor or {}).get("y_dimension"), "axes": {}}
    gaps, no_length = (vendor or {}).get("not_checked") or {}, dict((vendor or {}).get("no_length") or {})
    screen = {ax: screen_resolution(info.get(f"physical_size_{ax}_um")) or screen_resolution((vendor or {}).get(f"{ax}_um")) for ax in "xyz"}
    if screen["x"] or screen["y"]:
        no_length = {**{ax: why for ax, why in screen.items() if why}, **no_length}
    for ax in ("x", "y", "z"):
        bf = info.get(f"physical_size_{ax}_um")
        v = (vendor or {}).get(f"{ax}_um")
        a = {"bioformats_um": bf, "vendor_um": v, "relative_difference": None}
        if ax in no_length:
            a.update(outcome="no_length" if bf is not None else "not_checked", reason=no_length[ax])
        elif vendor is None:
            a.update(outcome="not_checked", reason="no vendor value in the catalogue row (no vendor reader of the pixel size for this "
                                                   "format, the vendor metadata hold none, or the catalogue was written before this check)")
        elif ax in gaps:
            a.update(outcome="not_checked", reason=gaps[ax])
            other = ((vendor or {}).get("expected") or {}).get(ax)
            if other and bf is not None and relative_difference(float(bf), other) > tolerance:
                a.update(expected_um=other, reason=f"{gaps[ax]}. By the size that Bio-Formats gives for the full image it would be {other:.6g} um: at least one of the two is wrong")
        elif v is None:
            a.update(outcome="not_checked", reason="the vendor metadata hold no value for this axis")
        elif bf is None:
            a.update(outcome="not_checked", reason="Bio-Formats gives no value for this axis (where the vendor value "
                                                   "fills the empty field, it is the only value)")
        else:
            d = relative_difference(float(bf), float(v))
            allowed = ((vendor or {}).get("within") or {}).get(ax) or (z_tolerance if ax == "z" and z_tolerance else tolerance)
            a.update(relative_difference=d, outcome="ok" if d <= allowed else "mismatch", reason="")
            if d <= allowed and ax in ((vendor or {}).get("only_differs") or {}):        # a value that can show an error and confirms nothing
                a.update(outcome="not_checked", reason=vendor["only_differs"][ax])
        rec["axes"][ax] = a
    outs = [a["outcome"] for a in rec["axes"].values()]
    rec["outcome"] = "mismatch" if "mismatch" in outs else ("ok" if "ok" in outs else "not_checked")
    return rec


# what the check says of the pixel size in X, which the scale bar uses (PNG text PixelSize_check, column pixel_size_x_check)
SIZE_CONFIRMED, SIZE_REPLACED, SIZE_NOT_COMPARED = "confirmed", "replaced", "NOT COMPARED"
SIZE_MISMATCH, SIZE_CHECK_NOT_RECORDED, SIZE_NONE = "MISMATCH", "not recorded", "no pixel size"


NO_UNIT = "the file names no unit for its lengths, and micrometres are assumed, by Bio-Formats, too"      # in the text of an .ims
ONE_UM = "exactly 1 um per pixel, which programs also write into a file when they know no size: make sure that it is the true one"


def bar_size_check(check: dict | None, written: dict | None = None) -> tuple:
    """what_the_check_says(), with a remark on a size of exactly 1 um in X and Y: the file states it, so nothing in it can show that it
    stands for "not known", or with odd_size()."""
    outcome, text = what_the_check_says(check, written)
    x, y = (((written or {}).get(ax) or {}).get("um") for ax in "xy")
    odd = ONE_UM if x == y == 1.0 else odd_size(x, y)
    return outcome, f"{text}; {odd}" if odd else text


NO_MICROSCOPE = "a size that no light microscope has"
NOT_SQUARE = "pixels that are not square"


def odd_size(x, y) -> str:
    """What is odd about a pixel size in um that both readings take from the file, or "" (known issue 354). A damaged or wrong number in the file is in both. No size
    is changed or refused for it: a scan along Z, for example, has pixels that are not square. Of 341 images of 142 public files, two have a side more than 0.1 %
    longer than the other, and none a side below 1 nm or above 1 mm."""
    sides = [float(v) for v in (x, y) if v]
    if any(not 1e-3 <= v <= 1e3 for v in sides):
        return f"{NO_MICROSCOPE} (X {x} um, Y {y} um; expected: 1 nm to 1 mm)"
    if len(sides) == 2 and max(sides) > 1.01 * min(sides):
        return f"{NOT_SQUARE} (X {x:.6g} um, Y {y:.6g} um)"
    return ""


def what_the_check_says(check: dict | None, written: dict | None = None) -> tuple:
    """(outcome, text) for the pixel size in X of a converted series, from its record: check = verification["pixel_size_check"], written =
    physical_size_written. SIZE_CONFIRMED: a second reading of the file, not by Bio-Formats, gives the same size. SIZE_REPLACED: the two
    differed, and that of the second reading was written. SIZE_NOT_COMPARED: nothing in the file could confirm the size, so it rests on
    Bio-Formats alone. SIZE_MISMATCH: they differ, and that of Bio-Formats was kept (convert.on_pixel_size_mismatch: ome). SIZE_NONE: the
    image has no pixel size, so no scale bar. SIZE_CHECK_NOT_RECORDED: the record was written before the check."""
    x = (written or {}).get("x") or {}
    if written and x.get("um") is None:
        return SIZE_NONE, x.get("removed") or "the OME-TIFF holds no pixel size in micrometres"
    if not isinstance(check, dict) or not isinstance((check.get("axes") or {}).get("x"), dict):
        return SIZE_CHECK_NOT_RECORDED, "converted by a version without this check"
    a, source = check["axes"]["x"], check.get("vendor_source") or "a second reading of the file"
    if a.get("outcome") == "ok":
        return SIZE_CONFIRMED, f"equal to {source}"
    if a.get("outcome") == "mismatch":
        text = f"Bio-Formats gives {a['bioformats_um']:.6g} um, the file states {a['vendor_um']:.6g} um ({source})"
        return (SIZE_REPLACED, text + "; the stated size is used") if x.get("source") == "vendor_on_mismatch" else (SIZE_MISMATCH, text)
    if x.get("source") == "vendor":
        return SIZE_NOT_COMPARED, f"Bio-Formats gives none; the only value is that of {source}"
    return SIZE_NOT_COMPARED, str(a.get("reason") or "no second reading")
