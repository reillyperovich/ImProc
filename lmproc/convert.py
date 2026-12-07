# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.convert - STEP 2. Vendor series -> lossless OME-TIFF, PROVEN lossless.

For every series with action == 'convert' in catalog_series.csv:

 1. METADATA. The OME-XML that Bio-Formats builds from the vendor file
    (with original-metadata population ON) is reduced to this one Image.
    Every vendor key/value is kept as an OME OriginalMetadata annotation.
    OME fields Bio-Formats left EMPTY are filled from vendor keys that the
    catalogue parsed (channel names, display colour, pixel size, acquisition
    date, a meaningful Image name). Non-empty fields are never overwritten.
    Each filled field is listed in the sidecar under "enriched".
 2. PIXELS. Planes are streamed from Bio-Formats in full-width row bands,
    hashed (SHA-256 over the plane's bytes in C order; streaming over row
    bands gives the identical digest as hashing the whole plane) and written
    by tifffile (TiffWriter), with the OME-XML built by the Bio-Formats
    OMEXMLService in the first IFD, zlib (Deflate) compression, tiled
    when planes are large, BigTIFF when large. Nothing is rescaled or
    cast: dtype, bit depth and every pixel value are preserved.
 3. VERIFY. 'passed' requires all three of:
    a. tifffile read-back (a reader independent of Bio-Formats): IFD count =
       plane count, each plane's SHA-256 = the source hash, dtype and Y/X
       size match, and the file carries OME-XML. Recorded only, not part of
       'passed': whether every channel name and a PhysicalSizeX appear in
       that OME-XML, and the number of OriginalMetadata annotations;
    b. Bio-Formats read-back (OMETiffReader): one series; X, Y, Z, C and T
       sizes, plane count, pixel type and samples per pixel match; the
       channel names match (None, "" and "None" all mean "no name"); each
       plane's SHA-256 = the source hash. PhysicalSizeX is read back and
       recorded, not compared;
    c. the OME-XML validates against the OME schema.
    A failure renames the output *.FAILED.ome.tif, and a file that an
    earlier conversion left under the good name is moved to _superseded/,
    so the good name never holds a file whose current record says FAILED.
 4. PROJECTIONS for STEP 3 are accumulated in the same pass (no second read):
    per channel, maximum over Z at the first time point and, for time
    series, maximum over Z and T. Planes whose longest side exceeds
    render.max_png_px are block-averaged by an integer factor first (PNG
    only; the OME-TIFF is full resolution). Saved as meta/<base>.proj.npz.

Sidecars per series in <out_folder>/meta/:
    <base>.conversion.json        everything above + timings + versions
    <base>.original_metadata.json the vendor key/values (also in the TIFF)
Source files (.vsi + every .ets, .lif) are SHA-256 hashed once per run and
listed in <work_dir>/source_hashes.csv.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import time

import numpy as np

from .bf import Source, bf_version, start_jvm
from improc import provenance as _prov   # disclosed provenance record in metadata (docs/PROVENANCE.md)

COLOUR_RGBA = {  # OME Channel Color is a signed 32-bit RGBA integer
    "green": (0, 255, 0), "red": (255, 0, 0), "magenta": (255, 0, 255),
    "blue": (0, 0, 255), "cyan": (0, 255, 255), "yellow": (255, 255, 0),
    "grey": (255, 255, 255),
}


def _rgba_int(rgb):
    r, g, b = rgb
    v = (r << 24) | (g << 16) | (b << 8) | 255
    return v - (1 << 32) if v >= (1 << 31) else v


def move_aside(path: str):
    """Rule: no file is ever deleted. An existing file that would be
    replaced is moved to <dir>/_superseded/<UTC time>__<name>."""
    if not os.path.exists(path):
        return None
    d = os.path.join(os.path.dirname(path), "_superseded")
    os.makedirs(d, exist_ok=True)
    dst = os.path.join(d, dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "__" + os.path.basename(path))
    os.replace(path, dst)
    return dst


def file_sha256(path: str, chunk: int = 16 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# metadata
# ---------------------------------------------------------------------------
def single_image_metadata(src: Source, s: int):
    """Copy of the reader's OME-XML holding only Image `s` (as Image 0)."""
    from loci.common.services import ServiceFactory
    from loci.formats.services import OMEXMLService
    service = ServiceFactory().getInstance(OMEXMLService)
    xml = service.getOMEXML(src.meta)
    meta = service.createOMEXMLMetadata(xml)
    root = meta.getRoot()
    images = list(root.copyImageList())
    for k, img in enumerate(images):
        if k != s:
            root.removeImage(img)
    # A reader-populated model marks Pixels as <MetadataOnly/>; an OME-TIFF
    # must instead list TiffData (added later), so drop it and any BinData.
    pix = root.getImage(0).getPixels()
    pix.setMetadataOnly(None)
    for b in list(pix.copyBinDataList()):
        pix.removeBinData(b)
    meta.setRoot(root)
    return service, meta


def enrich_metadata(meta, row, chans: list, enrich: dict, provenance: dict) -> dict:
    """Fill EMPTY OME fields from vendor values; return what was filled."""
    from ome.units import UNITS
    from ome.units.quantity import Length
    from ome.xml.model.primitives import Color, Timestamp
    from java.lang import Double
    filled = {}
    nC = int(meta.getChannelCount(0))
    for c in range(nC):
        info = chans[c] if c < len(chans) else {}
        cur = meta.getChannelName(0, c)
        if (cur is None or str(cur).strip() in ("", "None")) and info.get("name"):
            meta.setChannelName(str(info["name"]), 0, c)
            filled[f"Channel[{c}].Name"] = info["name"]
        if meta.getChannelColor(0, c) is None and info.get("colour") in COLOUR_RGBA:
            r_, g_, b_ = COLOUR_RGBA[info["colour"]]
            meta.setChannelColor(Color(r_, g_, b_, 255), 0, c)
            filled[f"Channel[{c}].Color"] = info["colour"]
    # cellSens correction: Bio-Formats 8.0 assigns the vendor emission-
    # wavelength list ('Channel Wavelength Value #k', which cellSens writes for
    # FLUORESCENCE channels only) to channels 0..k-1 regardless of a leading
    # transmitted-light channel, shifting every wavelength by one channel
    # (observed: DIC=670 nm, Cy5=610 nm). When the vendor list length equals
    # the number of non-TL channels, re-assign it to those channels in order
    # and clear the TL channel's wavelength.
    wl = enrich.get("vendor_emission_nm")
    if wl and len(chans) == nC:
        fl_idx = [c for c, info in enumerate(chans) if info.get("role") != "TL"]
        if len(wl) == len(fl_idx):
            from ome.units.quantity import Length as _L
            for c in range(nC):
                before = meta.getChannelEmissionWavelength(0, c)
                before = None if before is None else float(before.value().doubleValue())
                after = wl[fl_idx.index(c)] if c in fl_idx else None
                if before != after:
                    meta.setChannelEmissionWavelength(
                        None if after is None else _L(Double(float(after)), UNITS.NANOMETER), 0, c)
                    filled[f"Channel[{c}].EmissionWavelength(corrected)"] = f"{before} -> {after} nm"
    for ax, key in (("X", "physical_size_x_um"), ("Y", "physical_size_y_um"), ("Z", "physical_size_z_um")):
        getter = getattr(meta, f"getPixelsPhysicalSize{ax}")
        if getter(0) is None and enrich.get(key):
            getattr(meta, f"setPixelsPhysicalSize{ax}")(Length(Double(float(enrich[key])), UNITS.MICROMETER), 0)
            filled[f"Pixels.PhysicalSize{ax}"] = f"{enrich[key]} um"
    if meta.getImageAcquisitionDate(0) is None and enrich.get("acquisition_utc"):
        meta.setImageAcquisitionDate(Timestamp(str(enrich["acquisition_utc"])), 0)
        filled["Image.AcquisitionDate"] = enrich["acquisition_utc"]
    name = meta.getImageName(0)
    if name is None or str(name) in ("", "macro image"):
        meta.setImageName(str(row["out_base"]), 0)
        filled["Image.Name"] = f"{row['out_base']} (Bio-Formats name was '{name}')"
    # little-endian output; tell the writer explicitly
    from java.lang import Boolean
    meta.setPixelsBigEndian(Boolean(False), 0)
    # provenance as an OME CommentAnnotation linked to the image
    def _count(fn, *args):          # Bio-Formats throws if the block is absent
        try:
            return int(fn(*args))
        except Exception:
            return 0
    k = _count(meta.getCommentAnnotationCount)
    aid = f"Annotation:lmproc:{k}"
    meta.setCommentAnnotationID(aid, k)
    meta.setCommentAnnotationNamespace("lmproc/provenance", k)
    meta.setCommentAnnotationValue(json.dumps(provenance, default=str), k)
    meta.setImageAnnotationRef(aid, 0, _count(meta.getImageAnnotationRefCount, 0))
    return filled


# ---------------------------------------------------------------------------
# projections (for PNG rendering)
# ---------------------------------------------------------------------------
class Projector:
    """Per-channel running max over Z (t=0) and over Z,T, optionally binned."""

    def __init__(self, info: dict, max_px: int):
        self.f = max(1, math.ceil(max(info["size_x"], info["size_y"]) / max_px))
        self.ny, self.nx = info["size_y"] // self.f, info["size_x"] // self.f
        self.spp = info["rgb_channel_count"]
        self.nc = info["size_c"] // self.spp if self.spp > 1 else info["size_c"]
        self.nt = info["size_t"]
        shape = (self.nc, self.ny, self.nx) + ((self.spp,) if self.spp > 1 else ())
        self.t0 = np.zeros(shape, np.float32)
        self.tmax = np.zeros(shape, np.float32) if self.nt > 1 else None
        self._first = np.ones(self.nc, bool)

    def add_band(self, band: np.ndarray, y0: int, c: int, t: int):
        f = self.f
        a = band.astype(np.float32)
        if f > 1:
            # rows y0..y0+h map to binned rows y0/f..; caller passes bands of
            # height multiple of f starting at multiples of f
            h = (a.shape[0] // f) * f
            w = self.nx * f
            a = a[:h, :w]
            a = a.reshape(h // f, f, self.nx, f, *a.shape[2:]).mean(axis=(1, 3))
            y0 //= f
        else:
            a = a[:, : self.nx]
        y1 = min(y0 + a.shape[0], self.ny)
        a = a[: y1 - y0]
        if t == 0:
            np.maximum(self.t0[c, y0:y1], a, out=self.t0[c, y0:y1])
        if self.tmax is not None:
            np.maximum(self.tmax[c, y0:y1], a, out=self.tmax[c, y0:y1])

    def save(self, path: str, meta: dict):
        d = {"t0": self.t0, "bin": np.int32(self.f)}
        if self.tmax is not None:
            d["tmax"] = self.tmax
        np.savez_compressed(path, **d, meta=np.bytes_(json.dumps(meta, default=str)))


# ---------------------------------------------------------------------------
# verification with tifffile (independent of Bio-Formats)
# ---------------------------------------------------------------------------
_UM_PER_UNIT = {"µm": 1.0, "μm": 1.0, "um": 1.0, "nm": 1e-3, "pm": 1e-6, "Å": 1e-4, "mm": 1e3, "cm": 1e4,
                "dm": 1e5, "m": 1e6}       # micro sign and Greek mu both occur; other units are not compared


def _same_size(a, b) -> bool:
    """Two physical sizes in micrometres are the same value (the XML holds the full decimal form of a double)."""
    return a is not None and b is not None and math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=0.0)


def expected_physical_um(info: dict, enrich: dict | None = None) -> dict:
    """The pixel sizes that the written OME-XML must hold: the value of the source as Bio-Formats gives it and,
    only where Bio-Formats gives none, the vendor value that enrich_metadata() fills in."""
    enrich = enrich or {}
    return {ax: info.get(f"physical_size_{ax}_um") if info.get(f"physical_size_{ax}_um") is not None
            else (float(enrich[f"physical_size_{ax}_um"]) if enrich.get(f"physical_size_{ax}_um") else None)
            for ax in ("x", "y", "z")}


def ome_xml_facts(xml: str) -> dict:
    """Channel names and physical pixel sizes (in micrometres) of the first image of an OME-XML block.

    Parsed as XML, so names with characters that XML escapes compare as the names they are. A size whose unit
    is not in _UM_PER_UNIT is returned as None with its unit named in "units_not_compared"."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(xml)
    pixels = next((e for e in root.iter() if e.tag.rsplit("}", 1)[-1] == "Pixels"), None)
    if pixels is None:
        raise ValueError("the OME-XML has no Pixels element")
    names = [e.get("Name") for e in pixels if e.tag.rsplit("}", 1)[-1] == "Channel"]
    sizes, skipped = {}, []
    for ax in ("X", "Y", "Z"):
        raw, unit = pixels.get(f"PhysicalSize{ax}"), pixels.get(f"PhysicalSize{ax}Unit", "µm")
        if raw is None:
            sizes[ax.lower()] = None
        elif unit in _UM_PER_UNIT:
            sizes[ax.lower()] = float(raw) * _UM_PER_UNIT[unit]
        else:
            sizes[ax.lower()] = None
            skipped.append(f"{ax}:{unit}")
    return {"channel_names": names, "physical_um": sizes, "units_not_compared": skipped}


def verify_with_tifffile(path: str, info: dict, plane_hashes: list, band_rows: int,
                         chans: list, physical_um: dict | None = None) -> dict:
    """Read the written file back with tifffile and compare it with the source.

    chans: the channel names that the file must hold ([] = none to compare). physical_um: the pixel sizes that
    it must hold, {"x": .., "y": .., "z": ..} in micrometres; None = those of `info`. Since 1.1.0 the channel
    names and the VALUES of the pixel sizes decide the result; before 1.1.0 it was only recorded whether they were present."""
    import tifffile
    out = {"reader": f"tifffile {tifffile.__version__}", "checks": {}}
    ok = True
    with tifffile.TiffFile(path) as tf:
        pages = tf.pages
        n = len(pages)
        out["checks"]["ifd_count"] = [n, len(plane_hashes)]
        ok &= n == len(plane_hashes)
        bad = []
        for k in range(min(n, len(plane_hashes))):
            p = pages[k]
            h = hashlib.sha256()
            if p.is_tiled and p.imagelength * p.imagewidth > 64e6:
                import zarr
                z = zarr.open(p.aszarr(), mode="r")
                for y in range(0, p.imagelength, band_rows):
                    a = np.asarray(z[y: y + band_rows])
                    h.update(np.ascontiguousarray(a.astype(a.dtype.newbyteorder("="))).tobytes())
            else:
                a = p.asarray()
                h.update(np.ascontiguousarray(a.astype(a.dtype.newbyteorder("="))).tobytes())
            if h.hexdigest() != plane_hashes[k]:
                bad.append(k)
        out["checks"]["planes_identical"] = [n - len(bad), len(plane_hashes)]
        out["checks"]["mismatched_planes"] = bad[:20]
        ok &= not bad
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
            # the names are compared one by one when the counts agree; otherwise every real name must be there
            names_ok = (got == want) if len(got) == len(want) else all(n in got for n in want if n is not None)
            out["checks"]["channel_names_in_ome"] = bool(names_ok)
            out["checks"]["channel_names"] = facts["channel_names"]
            ok &= names_ok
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


def final_names(meta) -> list:
    """Channel names as they will be in the OME-XML (after enrichment)."""
    return [str(meta.getChannelName(0, c)) if meta.getChannelName(0, c) is not None else None
            for c in range(int(meta.getChannelCount(0)))]


def ome_xml_with_tiffdata(service, meta, zct, filename):
    """Add one TiffData per IFD (IFD i = plane i) + UUIDs; validate the XML."""
    import uuid
    from ome.xml.model.primitives import NonNegativeInteger as NNI
    from java.lang import Integer
    u = "urn:uuid:" + str(uuid.uuid4())
    meta.setUUID(u)
    for i, (z, c, t) in enumerate(zct):
        meta.setTiffDataIFD(NNI(Integer(i)), 0, i)
        meta.setTiffDataFirstZ(NNI(Integer(z)), 0, i)
        meta.setTiffDataFirstC(NNI(Integer(c)), 0, i)
        meta.setTiffDataFirstT(NNI(Integer(t)), 0, i)
        meta.setTiffDataPlaneCount(NNI(Integer(1)), 0, i)
        meta.setUUIDFileName(filename, 0, i)
        meta.setUUIDValue(u, 0, i)
    xml = str(service.getOMEXML(meta))
    valid = bool(service.validateOMEXML(xml))
    # Stored as UTF-8 bytes in ImageDescription, exactly as the Bio-Formats
    # OME-TIFF writer does (the OME-TIFF specification allows UTF-8 there;
    # 'µm' units need it, and Bio-Formats does not decode &#181; references).
    return xml.encode("utf-8"), valid


def verify_with_bioformats(path: str, info: dict, plane_hashes: list, band_rows: int, names: list,
                           physical_um: dict | None = None) -> dict:
    """Re-open the OME-TIFF with Bio-Formats (the reader used by Fiji/QuPath).

    physical_um: the pixel sizes that the file must hold, in micrometres; None = those of `info`. Since 1.1.0 a
    pixel size that the source has must read back with the same value; before 1.1.0 the value was only recorded."""
    out = {"reader": "Bio-Formats OMETiffReader", "checks": {}}
    ok = True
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
        ok &= [_no_name(n) for n in oi["ome_channel_names"]] == [_no_name(n) for n in names]
        out["checks"]["physical_size_x_um"] = oi["physical_size_x_um"]
        want_px = physical_um if physical_um is not None else expected_physical_um(info)
        px = {}
        for ax in ("x", "y", "z"):
            w, g = want_px.get(ax), oi.get(f"physical_size_{ax}_um")
            same = True if w is None else _same_size(w, g)
            px[ax] = {"expected_um": w, "read_back_um": g, "same": bool(same)}
            ok &= same
        out["checks"]["physical_size_um"] = px
        bad = []
        for i in range(len(plane_hashes)):
            h = hashlib.sha256()
            for y0 in range(0, info["size_y"], band_rows):
                hh = min(band_rows, info["size_y"] - y0)
                h.update(np.ascontiguousarray(o.read_plane(0, i, 0, y0, info["size_x"], hh)).tobytes())
            if h.hexdigest() != plane_hashes[i]:
                bad.append(i)
        out["checks"]["planes_identical"] = [len(plane_hashes) - len(bad), len(plane_hashes)]
        ok &= not bad
    out["passed"] = bool(ok)
    return out


def _xml_escape(s: str) -> str:
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


# ---------------------------------------------------------------------------
def convert_series(src: Source, row: dict, cfg: dict, source_hashes: dict, versions: dict) -> dict:
    """Convert one catalogued series. Returns the report dict (also saved)."""
    t_start = time.time()
    s = int(row["series"])
    info = src.series_info(s)
    chans = json.loads(row["channels"])
    enrich = json.loads(row["enrich"])
    # cellSens projections (__CSMIP): inherit the parent's channel NAMES only
    # when count and order are proven by per-channel pixel identity with the
    # parent MIP (lmproc/csmip.py). None for other rows.
    from .csmip import inherit_names

    def _csmip_plane(c):
        for i in range(info["image_count"]):
            if tuple(int(v) for v in src.zct(s, i)) == (0, c, 0):
                return src.read_plane(s, i)
        raise KeyError(f"no plane (z=0, c={c}, t=0)")
    chans, name_rec = inherit_names(row, info, _csmip_plane, chans, cfg)
    tcfg, rcfg = cfg["tiff"], cfg["render"]
    out_tif = row["out_tif"]
    meta_dir = os.path.join(os.path.dirname(os.path.dirname(out_tif)), "meta")
    os.makedirs(os.path.dirname(out_tif), exist_ok=True)
    os.makedirs(meta_dir, exist_ok=True)
    base = row["out_base"]
    report_path = os.path.join(meta_dir, base + ".conversion.json")
    # Write into a staging sub-folder under the FINAL file name: the OME-XML
    # names its own file (UUID FileName) and Bio-Formats only treats the file
    # as OME-TIFF if that name matches. Moved into place only after it passes.
    stage = os.path.join(os.path.dirname(out_tif), "_staging")
    os.makedirs(stage, exist_ok=True)
    tmp = os.path.join(stage, os.path.basename(out_tif))
    for p in (tmp, out_tif[: -len(".ome.tif")] + ".FAILED.ome.tif"):
        move_aside(p)                       # never delete

    provenance = {
        "pipeline": "ImProc lmproc", "pipeline_version": versions.get("lmproc"),
        "git_commit": versions.get("git_commit"), "source": row["path"], "source_series": s,
        "source_sha256": {os.path.basename(k): v for k, v in source_hashes.items()},
        "converted_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "bioformats": versions.get("bioformats"),
        # empty CSV cells arrive as NaN; the annotation is text or ''
        "construct_annotation": "" if not isinstance(row.get("construct"), str) else row["construct"],
        "construct_window": "" if not isinstance(row.get("construct_window"), str) else row["construct_window"],
    }
    if name_rec is not None:                 # recorded in the OME provenance CommentAnnotation
        provenance["channel_name_inheritance"] = name_rec
    service, meta = single_image_metadata(src, s)
    filled = enrich_metadata(meta, row, chans, enrich, provenance)

    spp = info["rgb_channel_count"]
    dtype = np.dtype({"uint8": np.uint8, "int8": np.int8, "uint16": np.uint16, "int16": np.int16,
                      "uint32": np.uint32, "int32": np.int32, "float": np.float32,
                      "double": np.float64}[info["pixel_type"]])
    raw_bytes = info["size_x"] * info["size_y"] * spp * dtype.itemsize * info["image_count"]
    big = raw_bytes > tcfg["bigtiff_above_gb"] * 1e9
    tiled = max(info["size_x"], info["size_y"]) > tcfg["tile_above"]
    tile = int(tcfg["tile"])
    W, H = info["size_x"], info["size_y"]
    nplanes = info["image_count"]
    zct = [src.zct(s, i) for i in range(nplanes)]

    # OME-TIFF plane map: IFD i holds Bio-Formats plane i (z, c, t).
    xml, xml_valid = ome_xml_with_tiffdata(service, meta, zct, os.path.basename(out_tif))
    # provenance record as an OME MapAnnotation; kept only if Bio-Formats still validates the XML
    xml = _prov.embed_ome_xml(xml, _prov.record("lmproc", "convert"),
                              validate=lambda x: bool(service.validateOMEXML(x.decode("utf-8"))))

    proj = Projector(info, int(rcfg["max_png_px"]))
    # Row band height: whole plane if untiled; else a common multiple of the
    # tile height (tiles are emitted whole) and the PNG binning factor.
    band = math.lcm(tile, proj.f) if tiled else H
    level = int(tcfg.get("zlib_level", 6))
    import tifffile
    photometric = "rgb" if spp > 1 else "minisblack"
    plane_hashes = []

    def tiles_of_plane(i, h, cc, t):
        for y0 in range(0, H, band):
            hh = min(band, H - y0)
            a = np.ascontiguousarray(src.read_plane(s, i, 0, y0, W, hh))
            h.update(a.tobytes())
            proj.add_band(a, y0, cc, t)
            for ty0 in range(0, hh, tile):
                for x0 in range(0, W, tile):
                    tl = a[ty0: ty0 + tile, x0: x0 + tile]
                    if tl.shape[0] != tile or tl.shape[1] != tile:   # pad edge tiles
                        pad = np.zeros((tile, tile) + tl.shape[2:], tl.dtype)
                        pad[: tl.shape[0], : tl.shape[1]] = tl
                        tl = pad
                    yield tl

    with tifffile.TiffWriter(tmp, bigtiff=bool(big), ome=False, byteorder="<") as tw:
        for i in range(nplanes):
            z, c, t = zct[i]
            cc = c // spp if spp > 1 else c
            h = hashlib.sha256()
            shape = (H, W, spp) if spp > 1 else (H, W)
            kw = dict(photometric=photometric, planarconfig="contig" if spp > 1 else None,
                      compression="zlib", compressionargs={"level": level}, metadata=None, software="lmproc",
                      description=xml if i == 0 else None, maxworkers=int(tcfg.get("threads", 8)))
            if tiled:
                tw.write(tiles_of_plane(i, h, cc, t), shape=shape, dtype=dtype, tile=(tile, tile), **kw)
            else:
                a = np.ascontiguousarray(src.read_plane(s, i))
                h.update(a.tobytes())
                proj.add_band(a, 0, cc, t)
                tw.write(a, rowsperstrip=max(1, min(H, 256)), **kw)
            plane_hashes.append(h.hexdigest())
    t_write = time.time() - t_start
    want_px = expected_physical_um(info, enrich)
    ver = verify_with_tifffile(tmp, info, plane_hashes, band if tiled else H, final_names(meta), want_px)
    ver_bf = verify_with_bioformats(tmp, info, plane_hashes, band if tiled else H, final_names(meta), want_px)
    ver["bioformats_readback"] = ver_bf
    ver["ome_xml_schema_valid"] = xml_valid
    ver["passed"] = bool(ver["passed"] and ver_bf["passed"] and xml_valid)
    final = out_tif if ver["passed"] else out_tif[: -len(".ome.tif")] + ".FAILED.ome.tif"
    move_aside(final)                       # an older version is kept, not overwritten
    if not ver["passed"]:
        # A file left under the good name by an earlier conversion must not sit next to this FAILED record:
        # consumers open out_tif directly. It is moved aside like every other replaced file (never deleted).
        move_aside(out_tif)
    os.replace(tmp, final)
    proj_path = os.path.join(meta_dir, base + ".proj.npz")
    for old in (proj_path, report_path, os.path.join(meta_dir, base + ".original_metadata.json")):
        move_aside(old)                     # --force re-runs keep the previous sidecars
    proj.save(proj_path, {"channels": chans, "bin": proj.f, "size_t": info["size_t"],
                          "size_z": info["size_z"],
                          # pixel sizes as written into the OME-XML (vendor value
                          # only fills an EMPTY field); used for PNG scale bars
                          "physical_size_x_um": enrich.get("physical_size_x_um") or info["physical_size_x_um"],
                          "physical_size_y_um": enrich.get("physical_size_y_um") or info["physical_size_y_um"]})
    om = {"global": src.global_metadata(), "series": src.series_metadata(s)}
    with open(os.path.join(meta_dir, base + ".original_metadata.json"), "w", encoding="utf8") as fh:
        json.dump(om, fh, indent=1, sort_keys=True)
    report = {
        "status": "ok" if ver["passed"] else "FAILED_VERIFICATION",
        "output": final, "output_bytes": os.path.getsize(final),
        "source": row["path"], "source_series": s, "source_used_files_sha256": source_hashes,
        "series_info": info, "channels": chans, "enriched": filled,
        "channel_name_inheritance": name_rec,
        "writer": {"library": f"tifffile {tifffile.__version__}", "ome_xml": "Bio-Formats OMEXMLService",
                   "compression": f"zlib/Deflate level {level} (lossless)", "bigtiff": bool(big),
                   "tiled": bool(tiled), "tile": [tile, tile] if tiled else None},
        "uncompressed_bytes": raw_bytes,
        "plane_order": "Bio-Formats plane index (DimensionOrder %s)" % info["dimension_order"],
        "plane_zct": zct, "plane_sha256": plane_hashes,
        "verification": ver, "projection": {"file": proj_path, "bin_factor": proj.f},
        "seconds": {"read_write": round(t_write, 1), "total": round(time.time() - t_start, 1)},
        "versions": versions,
    }
    with open(report_path, "w", encoding="utf8") as fh:
        json.dump(report, fh, indent=1, default=str)
    return report


def _same_source(recorded, row: dict) -> bool:
    """True when a conversion record names the source file of this catalogue row. With the row's path relative
    to its source root (`rel`) the comparison is on that relative path, so an archive that was moved to another
    drive or folder is not converted again; without it, on the full path. Case and separators as the platform
    compares paths."""
    norm = lambda p: os.path.normcase(os.path.normpath(str(p)))
    rec = norm(recorded)
    rel = row.get("rel")
    if isinstance(rel, str) and rel.strip():
        tail = norm(rel)
        return rec == tail or rec.endswith(os.sep + tail)
    return rec == norm(row.get("path"))


def already_done(row: dict) -> bool:
    """Idempotent re-runs: skip series whose verified output exists. The conversion record must be the record
    of THIS series (same source file, see _same_source, and same source series), so a series can never be
    counted as done because another series once wrote a file under the same output name."""
    meta_dir = os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "meta")
    rp = os.path.join(meta_dir, row["out_base"] + ".conversion.json")
    if not (os.path.exists(rp) and os.path.exists(row["out_tif"])):
        return False
    try:
        r = json.load(open(rp, encoding="utf8"))
        if row.get("file_class") == "cs_projection" and "channel_name_inheritance" not in r:
            return False                    # converted before the CSMIP channel-name rule (lmproc/csmip.py)
        if not _same_source(r.get("source"), row) or r.get("source_series") != int(row["series"]):
            return False                    # the record belongs to a different source or series
        return r.get("status") == "ok" and os.path.getsize(row["out_tif"]) == r.get("output_bytes")
    except Exception:
        return False
