# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.ometiff -- write one SEM frame as OME-TIFF and check it by reading it back.

Purpose
    Lossless conversion: the full stored frame (no crop, no rescale, same dtype) is written with
    tifffile as a single-plane OME-TIFF whose OME-XML (written by this module, schema 2016-06)
    carries
      * Pixels PhysicalSizeX / PhysicalSizeY in micrometres, copied from the vendor pixel size
        (omitted, not guessed, when the vendor gave none);
      * every vendor key as one M entry of a MapAnnotation (namespace NAMESPACE), when
        convert.write_original_metadata is true;
      * the detected data bar as an OME ROI (one Rectangle covering rows first_row..bottom).
    The XML is written to ImageDescription as UTF-8 bytes with literal non-ASCII characters
    (e.g. the micro sign of PhysicalSizeXUnit="\u00b5m"), as the OME-TIFF specification and
    tifffile's own OME writer do. It must NOT use numeric character references: Bio-Formats 8.0.0
    then falls back from OMETiffReader to TiffDelegateReader and reports PhysicalSizeX = 1 (found
    by bisection against a tifffile ome=True control; see docs/emproc/sem/WORKFLOW.md).
    Characters that XML 1.0 forbids (control characters) are replaced by U+FFFD, counted and
    reported. No UUID, date or host name is written by this module.
    Since 1.2.0 write(..., record=...) adds the ImProc provenance record (improc.provenance, schema
    improc-provenance/2) as a second MapAnnotation; by default the record carries the run id and start time
    of the run, and with --identical-bytes it holds none, so the bytes are identical between runs. It is kept
    only if check_structure() accepts the XML with it.
    verify() reads the file back and compares the pixel SHA-256 and the physical pixel size: with tifffile, which also
    wrote the file, and since 1.4.1 with Pillow, a second reader that shares no code with it (emproc.readback).
Inputs
    numpy 2-D array, pixel size (um or None), vendor key/value pairs, data-bar rows
Outputs
    build_ome_xml(...) -> (xml text, replaced count); write(path, ...) -> dict(xml_replaced_chars)
    check_structure(xml_bytes) -> list of problems (offline structural check, no Java)
    verify(path, expected_sha, px_um) -> dict(pixel_sha256, pixel_match, physical_size_x_um,
                                              physical_size_y_um, physical_match, is_ome, n_map_entries,
                                              structure_problems, second_sha256, second_problems, second_note)
Parameters
    compression "zlib" or "none"; NAMESPACE
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

import numpy as np

from emproc import readback
from emproc.sem import __version__
from emproc.sem.tables import pixel_sha256
from improc import provenance as _prov   # disclosed provenance record in metadata (docs/PROVENANCE.md)

NAMESPACE = "emproc.sem/vendor-metadata"
OME_NS = "http://www.openmicroscopy.org/Schemas/OME/2016-06"
_TYPES = {"uint8": "uint8", "uint16": "uint16", "uint32": "uint32", "int8": "int8", "int16": "int16",
          "int32": "int32", "float32": "float", "float64": "double"}
_BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _clean(text: str) -> tuple[str, int]:
    """Text with XML-forbidden characters replaced by U+FFFD, and the number replaced."""
    n = len(_BAD_XML.findall(text))
    return (_BAD_XML.sub("\ufffd", text) if n else text), n


def _num(v: float) -> str:
    return format(float(v), ".10g")


def build_ome_xml(name: str, frame_shape: tuple[int, int], dtype: str, px_um: float | None,
                  py_um: float | None, channel_name: str, pairs: list[tuple[str, str]] | None,
                  databar: tuple[int, int] | None, description: str = "") -> tuple[str, int]:
    """OME-XML text for one plane; returns (xml, number of replaced characters).

    databar = (first_row, rows) of the invalid region, or None.
    """
    rows, cols = frame_shape
    if dtype not in _TYPES:
        raise ValueError(f"pixel type {dtype} cannot be written to OME-TIFF by this module")
    replaced = 0

    def a(text) -> str:
        nonlocal replaced
        t, n = _clean(str(text))
        replaced += n
        return quoteattr(t)

    def t(text) -> str:
        nonlocal replaced
        s, n = _clean(str(text))
        replaced += n
        return escape(s)

    phys = ""
    if px_um is not None and py_um is not None:
        phys = (f' PhysicalSizeX="{_num(px_um)}" PhysicalSizeXUnit="\u00b5m"'
                f' PhysicalSizeY="{_num(py_um)}" PhysicalSizeYUnit="\u00b5m"')
    parts = ['<?xml version="1.0" encoding="UTF-8"?>',
             f'<OME xmlns="{OME_NS}" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
             f'xsi:schemaLocation="{OME_NS} {OME_NS}/ome.xsd" Creator={a("emproc.sem " + __version__)}>',
             f'<Image ID="Image:0" Name={a(name)}>']
    if description:
        parts.append(f"<Description>{t(description)}</Description>")
    parts.append(f'<Pixels ID="Pixels:0" DimensionOrder="XYCZT" Type="{_TYPES[dtype]}" SizeX="{cols}" '
                 f'SizeY="{rows}" SizeC="1" SizeZ="1" SizeT="1"{phys}>')
    parts.append(f'<Channel ID="Channel:0:0" SamplesPerPixel="1" Name={a(channel_name or "SEM")}/>')
    parts.append('<TiffData IFD="0" PlaneCount="1"/>')
    parts.append("</Pixels>")
    if databar is not None:
        parts.append('<ROIRef ID="ROI:0"/>')
    if pairs is not None:
        parts.append('<AnnotationRef ID="Annotation:0"/>')
    parts.append("</Image>")
    if pairs is not None:
        parts.append(f'<StructuredAnnotations><MapAnnotation ID="Annotation:0" Namespace={a(NAMESPACE)}><Value>')
        for k, v in pairs:
            parts.append(f"<M K={a(k)}>{t(v)}</M>")
        parts.append("</Value></MapAnnotation></StructuredAnnotations>")
    if databar is not None:
        first, n = databar
        parts.append(f'<ROI ID="ROI:0" Name="data bar"><Description>burned-in information bar; rows '
                     f'{first}-{first + n - 1} are not image data</Description><Union>'
                     f'<Rectangle ID="Shape:0" X="0" Y="{first}" Width="{cols}" Height="{n}" '
                     f'Text="data bar"/></Union></ROI>')
    parts.append("</OME>")
    return "\n".join(parts), replaced


def write(path: str | os.PathLike, frame: np.ndarray, *, name: str, px_um: float | None,
          channel_name: str, pairs: list[tuple[str, str]] | None, databar: tuple[int, int] | None,
          compression: str = "zlib", description: str = "", record: dict | None = None) -> dict:
    """Write `frame` unchanged as a one-plane OME-TIFF (see module header). record: the ImProc provenance
    record to embed (improc.provenance.record), or None for none."""
    import tifffile

    if frame.ndim != 2:
        raise ValueError("only single 2-D frames are written by emproc.sem")
    xml, replaced = build_ome_xml(name, frame.shape, str(frame.dtype), px_um, px_um, channel_name, pairs,
                                  databar, description)
    comp = None if compression == "none" else "zlib"
    data = xml.encode("utf-8")
    if record is not None:                 # kept only if the structural check still passes (else logged, left out)
        data = _prov.embed_ome_xml(data, record, validate=lambda x: not check_structure(x))
    # bytes: tifffile writes them unchanged (a str description must be 7-bit ASCII)
    tifffile.imwrite(path, frame, description=data, metadata=None, photometric="minisblack",
                     compression=comp, software=f"emproc.sem {__version__}")
    return {"xml_replaced_chars": replaced}


def parse_physical_size(xml: str) -> tuple[float | None, float | None, str | None]:
    """(PhysicalSizeX, PhysicalSizeY, unit) of the first Pixels element of an OME-XML text."""
    root = ET.fromstring(xml)
    px = root.find(f".//{{{OME_NS}}}Pixels")
    if px is None:
        return None, None, None
    x, y = px.get("PhysicalSizeX"), px.get("PhysicalSizeY")
    return (float(x) if x else None, float(y) if y else None, px.get("PhysicalSizeXUnit"))


def description_bytes(tif) -> bytes:
    """Raw bytes of ImageDescription (tag 270) of the first page of an open TiffFile ("" if none)."""
    tag = tif.pages.first.tags.get(270)
    if tag is None:
        return b""
    fh = tif.filehandle
    fh.seek(tag.valueoffset)
    return fh.read(tag.count).rstrip(b"\x00")


def check_structure(data: bytes) -> list[str]:
    """Offline structural check of the OME-XML bytes this module writes (no Java, no XSD).

    Checks the properties Bio-Formats' OMETiffReader relies on and that were found to matter:
    UTF-8 text starting with '<?xml' and ending with '</OME>'; no numeric character references
    (they make Bio-Formats 8.0.0 fall back to TiffDelegateReader); OME 2016-06 namespace; one
    Image with one Pixels (Type, DimensionOrder, SizeX/Y and SizeC/Z/T = 1); one Channel; one
    TiffData IFD=0 PlaneCount=1; physical-size units, when present, equal to the micro sign + m;
    unique IDs; every ROIRef / AnnotationRef pointing to an existing ROI / annotation.
    Returns the list of problems (empty = passed).
    """
    problems: list[str] = []
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return ["ImageDescription is not UTF-8"]
    if not text.startswith("<?xml"):
        problems.append("does not start with an XML declaration")
    if not text.rstrip().endswith("</OME>"):
        problems.append("does not end with </OME>")
    if re.search(r"&#x?[0-9A-Fa-f]+;", text):
        problems.append("numeric character reference present (Bio-Formats falls back to the plain TIFF reader)")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as err:
        return problems + [f"not well-formed XML: {err}"]
    ns = f"{{{OME_NS}}}"
    if root.tag != ns + "OME":
        problems.append(f"root element is {root.tag}, not OME 2016-06")
    images = root.findall(ns + "Image")
    if len(images) != 1:
        problems.append(f"{len(images)} Image elements (expected 1)")
    pix = root.findall(f".//{ns}Pixels")
    if len(pix) != 1:
        return problems + [f"{len(pix)} Pixels elements (expected 1)"]
    px = pix[0]
    for attr in ("ID", "Type", "DimensionOrder", "SizeX", "SizeY", "SizeC", "SizeZ", "SizeT"):
        if not px.get(attr):
            problems.append(f"Pixels lacks {attr}")
    for attr in ("SizeC", "SizeZ", "SizeT"):
        if px.get(attr) not in (None, "1"):
            problems.append(f"Pixels {attr} = {px.get(attr)} (expected 1)")
    for attr in ("PhysicalSizeXUnit", "PhysicalSizeYUnit"):
        if px.get(attr) is not None and px.get(attr) != "\u00b5m":
            problems.append(f"{attr} = {px.get(attr)!r} (expected the micro sign + m)")
    if len(px.findall(ns + "Channel")) != 1:
        problems.append("expected exactly one Channel")
    td = px.findall(ns + "TiffData")
    if len(td) != 1 or td[0].get("IFD") != "0" or td[0].get("PlaneCount") != "1":
        problems.append("expected one TiffData IFD=0 PlaneCount=1")
    ids = [e.get("ID") for e in root.iter() if e.get("ID") and not e.tag.endswith("Ref")]
    if len(ids) != len(set(ids)):
        problems.append("duplicate IDs")
    for ref in root.iter():
        if ref.tag in (ns + "ROIRef", ns + "AnnotationRef") and ref.get("ID") not in ids:
            problems.append(f"{ref.tag.split('}')[1]} {ref.get('ID')} points to nothing")
    return problems


def vendor_map_entries(xml: str) -> int:
    """Number of M entries in the MapAnnotation(s) of NAMESPACE (the vendor keys); the provenance record's
    annotation (another namespace) is not counted. Before 1.2.0 every M entry of the XML was counted."""
    root = ET.fromstring(xml.encode("utf-8") if isinstance(xml, str) else xml)
    return sum(1 for ann in root.iter(f"{{{OME_NS}}}MapAnnotation") if ann.get("Namespace") == NAMESPACE
               for _m in ann.iter(f"{{{OME_NS}}}M"))


def _physical_ok(xml: str | bytes, px_um: float | None) -> tuple:
    """(PhysicalSizeX, PhysicalSizeY, whether both are px_um in micrometres) of an OME-XML text; px_um None: none stored."""
    x, y, unit = parse_physical_size(xml) if xml else (None, None, None)
    if px_um is None:
        return x, y, x is None and y is None
    return x, y, (x is not None and y is not None and unit == "\u00b5m"
                  and _num(x) == _num(px_um) and _num(y) == _num(px_um))


def second_read(path: str | os.PathLike, expected_sha: str, px_um: float | None, dtype: str) -> dict:
    """Read the OME-TIFF with the second reader (emproc.readback): every plane (there is one) and the pixel size.
    second_problems: what differs ([] = nothing); second_note: why it could not be used for this pixel type."""
    out = {"second_sha256": None, "second_problems": [], "second_note": ""}
    if not readback.can_read(dtype):
        out["second_note"] = f"not read with {readback.SECOND_READER}: it has no pixel type {dtype}"
        return out
    try:
        planes = list(readback.second_planes(path, dtype))
        out["second_sha256"] = pixel_sha256(planes[0])
        if len(planes) != 1:
            out["second_problems"].append(f"{readback.SECOND_READER} reads {len(planes)} planes, not one")
        if out["second_sha256"] != expected_sha:
            out["second_problems"].append(f"pixel SHA-256 of the read-back with {readback.SECOND_READER} differs from the source")
        if not _physical_ok(readback.second_description(path), px_um)[2]:
            out["second_problems"].append(f"physical pixel size read with {readback.SECOND_READER} differs")
    except Exception as err:                       # a file that a second program cannot read is no verified file
        out["second_problems"].append(f"{readback.SECOND_READER} cannot read the file: {type(err).__name__}: {err}"[:200])
    return out


def verify(path: str | os.PathLike, expected_sha: str, px_um: float | None) -> dict:
    """Read the OME-TIFF back with two readers; compare pixel SHA-256 and physical pixel size with the source."""
    import tifffile

    with tifffile.TiffFile(path) as tif:
        arr = tif.pages.first.asarray()
        is_ome = bool(tif.is_ome)
        xml = tif.ome_metadata or ""
        raw = description_bytes(tif)
    sha = pixel_sha256(arr)
    x, y, phys_ok = _physical_ok(xml, px_um)
    n_map = vendor_map_entries(xml) if xml else 0
    return {"pixel_sha256": sha, "pixel_match": sha == expected_sha, "physical_size_x_um": x,
            "physical_size_y_um": y, "physical_match": phys_ok, "is_ome": is_ome, "n_map_entries": n_map,
            "shape": tuple(arr.shape), "dtype": str(arr.dtype), "structure_problems": check_structure(raw),
            **second_read(path, expected_sha, px_um, str(arr.dtype))}
