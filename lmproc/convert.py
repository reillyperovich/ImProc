# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.convert - STEP 2. Vendor series -> lossless OME-TIFF, PROVEN lossless.

For every series with action == 'convert' in catalog_series.csv:

 1. METADATA. The OME-XML that Bio-Formats builds from the vendor file
    (with original-metadata population ON) is reduced to this one Image.
    Every vendor key/value that Bio-Formats returns is kept as an OME OriginalMetadata
    annotation.
    OME fields Bio-Formats left EMPTY are filled from vendor keys that the
    catalogue parsed (channel names, display colour, pixel size, acquisition
    date, a meaningful Image name). Non-empty fields are never overwritten,
    except a pixel size that the check of item 3 f. found to differ from the
    vendor value when convert.on_pixel_size_mismatch is "vendor", and the
    dye names and excitation wavelengths of a .lif, which Bio-Formats can
    give to the wrong channels (lmproc.lif_channels).
    Each filled or replaced field is listed in the sidecar under "enriched".
 2. PIXELS. Planes are streamed from Bio-Formats in full-width row bands,
    hashed (SHA-256 over the plane's bytes in C order; streaming over row
    bands gives the identical digest as hashing the whole plane) and written
    by tifffile (TiffWriter), with the OME-XML built by the Bio-Formats
    OMEXMLService in the first IFD, zlib (Deflate) compression, tiled
    when planes are large, BigTIFF when large. Nothing is rescaled or
    cast: dtype, bit depth and every pixel value are preserved.
 3. VERIFY. 'passed' requires all of:
    a. tifffile read-back (no code in common with Bio-Formats; the library
       and Deflate codec that wrote the file): IFD count = plane count,
       each plane's SHA-256 = the source hash, dtype and Y/X
       size match, and the file carries OME-XML. Recorded only, not part of
       'passed': whether every channel name and a PhysicalSizeX appear in
       that OME-XML, and the number of OriginalMetadata annotations;
    b. Bio-Formats read-back (OMETiffReader): one series; X, Y, Z, C and T
       sizes, plane count, pixel type and samples per pixel match; the
       channel names match (None, "" and "None" all mean "no name"); each
       plane's SHA-256 = the source hash. PhysicalSizeX is read back and
       recorded, not compared;
    c. the OME-XML validates against the OME schema;
    d. (since after 1.1.0) the check of the write: the OME-XML block read
       back from disk equals, byte for byte, the text the writer was given
       (SHA-256 of both recorded under "ome_xml_write_check").
    Since after 1.1.0 both read-backs also compare the dimension order,
    significant bits, time increment and the unit of every physical size
    with the source; the Bio-Formats read-back counts the image file
    directories; the tifffile read-back fails on a different number of
    channel names.
    e. (since after 1.1.0) the second decode of the source: for a Leica
       .lif, liffile, and for a Nikon .nd2 (since 1.2.0), the nd2 package
       (neither has code in common with Bio-Formats) decodes every plane
       again and each must give the SHA-256 that Bio-Formats gave; a
       difference fails ("second_decoder", status MISMATCH, planes and both
       digests listed). Since after 1.3.1 also .ims (h5py), since after 1.4.2
       also Zeiss .czi (czifile) and .lsm (tifffile) and Olympus .oib, .oif
       (oiffile) and .oir (read by lmproc itself): lmproc/second_decode.py,
       which says what each reader shares with Bio-Formats. Other formats, an
       image or series the second decoder does not give as the same planes, or the key
       second_decoder.enabled: false are recorded as "not compared" with the
       reason, which neither passes nor fails. A series with planes that it
       finds damaged in the source file fails (status DAMAGED, unless
       convert.on_incomplete_source: convert). (Of the others, an .ims that h5py did not
       compare can fail, too: lmproc.verify.ims_not_confirmed.)
    f. (since after 1.1.0) the check of the pixel size against the vendor
       metadata: the Bio-Formats value of X and Y against the value the
       catalogue read from the vendor metadata (.lif: the LAS X dimension description,
       length / (N - 1); .vsi: the cellSens Calibration entry; with Z too, .ims:
       the length of the image / the number of pixels, .czi: the Scaling entry),
       within a relative tolerance per format (1e-9, for .ims 1e-6;
       lmproc.verify.pixel_size_tolerance). On a mismatch the key
       convert.on_pixel_size_mismatch decides: refuse (default; not
       verified), ome (Bio-Formats value kept) or vendor (vendor value
       written; the scale bar uses it). Recorded as "pixel_size_check".
    The comparison functions of a., b., e. and f. are in lmproc/verify.py (moved
    there after 1.1.0); this module imports them under the same names.
    A failure puts the output into tif/_failed/, and a file that an
    earlier conversion left under the good name is moved to _superseded/,
    so the good name never holds a file whose current record says FAILED.
 4. PROJECTIONS for STEP 3 are accumulated in the same pass (no second read):
    per channel, maximum over Z at the first time point and, for time
    series, maximum over Z and T. Planes whose longest side exceeds
    render.max_png_px are block-averaged by an integer factor first (PNG
    only; the OME-TIFF is full resolution). Saved as meta/<base>.proj.npz.

Sidecars per series in <out_folder>/meta/:
    <base>.conversion.json        everything above + conversion time, timings, versions (a run record:
                                  it differs between runs; docs/PROVENANCE.md), and the size and SHA-256
                                  of the OME-TIFF as it was left, which a re-run checks before it takes
                                  the series as done (resume_state)
    <base>.original_metadata.json the vendor key/values (also in the TIFF)
    <base>.proj.npz               the projections of step 4 (written by improc.provenance.savez: the
                                  same bytes on Windows and on other systems)
Identical bytes (since 1.2.0, on request): with --identical-bytes (IMPROC_IDENTICAL_BYTES=1) the OME-TIFF, the
projections and the original metadata hold nothing that differs between two runs of one version on the same
source with the same settings. By default the ImProc record in the OME-XML carries the run id, install id,
start time and configuration hash of the run (improc.provenance.record), so only that annotation differs. In
both modes the OME UUID is a name-based UUID of the conversion identifier (improc.provenance.conversion_id:
SHA-256 of the source files' SHA-256, the series and the version), not a random one; the conversion time is kept
in conversion.json and in the run manifest, not in the OME-XML; the projections and the original metadata
hold no run value. The thread count (tiff.threads) does not change the bytes: every strip or tile is
compressed on its own.
Source files (.vsi + every .ets, .lif) are SHA-256 hashed once per run and
listed in <work_dir>/source_hashes.csv.
"""
from __future__ import annotations

import datetime as dt
import functools
import hashlib
import itertools
import json
import math
import ntpath
import os
import re
import threading
import time
from contextlib import nullcontext

import numpy as np

from .bf import Source, bf_version, start_jvm, stop_if_jvm_gone
from .dedupe import is_under
from .naming import lp
from .pixel_size_corrections import OTHER_PIXELS
from improc import provenance as _prov   # disclosed provenance record in metadata (docs/PROVENANCE.md)
from improc.provenance import conversion_id, conversion_uuid, savez, source_names   # identical bytes between runs
from improc.provenance import file_sha256_now, file_sha256_remembered, note_moved, note_absent, note_kept, written_whole   # one hash for both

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
    replaced is moved to <dir>/_superseded/<UTC time>__<name>, or to
    <UTC time>_2__<name>, _3 ... when a file of that name was already moved there in the same second."""
    if not os.path.exists(lp(path)):
        return None
    d = os.path.join(os.path.dirname(path), "_superseded")
    os.makedirs(lp(d), exist_ok=True)
    stamp, name = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ"), os.path.basename(path)
    dst, n = os.path.join(d, f"{stamp}__{name}"), 1
    while os.path.lexists(lp(dst)):               # os.replace would overwrite it
        n += 1
        dst = os.path.join(d, f"{stamp}_{n}__{name}")
    os.replace(lp(path), lp(dst))                 # 30 characters longer than the path: it can pass the limit of Windows
    note_moved(path, dst)                         # listed in the manifest of the run ("moved_aside")
    return dst


def superseded_names(folder: str) -> dict:
    """{name: the newest file that move_aside made of it} in <folder>/_superseded/."""
    aside, found = os.path.join(folder, "_superseded"), {}
    names = [f.partition("__") for f in os.listdir(lp(aside))] if os.path.isdir(lp(aside)) else []
    for stamp, sep, name in sorted(names, key=lambda f: (f[0][:16], len(f[0]), f[0])):          # <UTC>, <UTC>_2, ...
        if re.fullmatch(r"\d{8}T\d{6}Z(_\d+)?", stamp) and name:
            found[name] = os.path.join(aside, stamp + sep + name)
    return found


def failed_path(out_tif: str) -> str:
    """Where the file of a series that fails a check goes: tif/_failed/<base>.ome.tif. A folder of its own, because a
    name in tif/ can be that of another source: up to 1.3.0 the file was tif/<base>.FAILED.ome.tif, which is the
    output of a source file called <base>.FAILED (KNOWN_ISSUES 53)."""
    return os.path.join(os.path.dirname(out_tif), "_failed", os.path.basename(out_tif))


def path_key(path: str) -> str:
    """One spelling of a path, to ask whether two paths name the same file."""
    return os.path.normcase(os.path.abspath(path))


def file_key(path: str):
    """The file or folder itself (disk and number), so that two spellings of one place are one: a link, a mapped drive, capitals on a disk that does not
    tell them apart. None when it is not there, or when its disk gives no number."""
    try:
        its = os.stat(lp(path))
    except OSError:
        return None
    return (its.st_dev, its.st_ino) if its.st_ino else None


CATALOGUE_OUTPUTS = "_catalogue_outputs"         # key of the configuration in the convert step: see failed_path_1_3_0


def failed_path_1_3_0(row: dict, outputs_of_the_catalogue=()) -> str | None:
    """The file that 1.3.0 or earlier left for this series when it failed a check, tif/<base>.FAILED.ome.tif; None
    when it is not there or can be the output of a source file called <base>.FAILED, which is never touched: the
    record of this series must name the file and say that it is not verified, no record of a series
    <base>.FAILED may exist, and the catalogue may give the name to no series (outputs_of_the_catalogue: path_key
    of the output of every series; the command line passes it as cfg[CATALOGUE_OUTPUTS]). The record of a series
    is written after its output is in place, so with several workers a missing record does not show that no other
    worker has just written that output."""
    old = row["out_tif"][: -len(".ome.tif")] + ".FAILED.ome.tif"
    meta = os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "meta", row["out_base"])
    if not os.path.exists(old) or os.path.exists(meta + ".FAILED.conversion.json") or \
            path_key(old) in outputs_of_the_catalogue:
        return None
    try:
        with open(meta + ".conversion.json", encoding="utf8") as fh:
            r = json.load(fh)
        mine = r["status"] == "FAILED_VERIFICATION" and os.path.basename(str(r["output"]).replace("\\", "/")) == \
            os.path.basename(old)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return old if mine else None


def write_json_atomic(path: str, obj, finished=None, **dump_args) -> None:
    """Write obj as JSON to path so that path never holds a part of it: the text goes to a temporary file in the
    same folder (.<random>.tmp, a name that run manifests do not list), is flushed to disk, and takes the
    name in one step. An error or a stop of the process during the write leaves no file under the name (or the
    earlier one, when the caller did not move it aside); the temporary file is removed when the write fails.
    finished: the other files that are complete with it, for the notes (improc.provenance.written_whole)."""
    with written_whole(path, finished) as tmp, open(tmp, "w", encoding="utf8") as fh:
        json.dump(obj, fh, **dump_args)


def file_sha256(path: str, chunk: int = 16 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# metadata
# ---------------------------------------------------------------------------
def source_ome_xml(src: Source, service):
    """The reader's OME-XML as text, serialised once per open file and kept on the source.

    The reader fills the store when the file is opened and nothing in lmproc writes to it afterwards, so every
    series of a file gets the same text (the store holds all images of the file, and serialising it again for
    each series took as long as the first time). The text is kept together with the store it was made from and
    is used only for that store. Each series still parses its own copy: single_image_metadata() changes it."""
    kept = getattr(src, "_ome_xml", None)
    if kept is not None and kept[0] is src.meta:
        return kept[1]
    xml = service.getOMEXML(src.meta)
    src._ome_xml = (src.meta, xml)
    return xml


def source_ome_xml_length(src: Source) -> int:
    """Number of characters of the OME-XML of the whole open file (source_ome_xml(); the text is made here if it
    was not yet, and kept for the series). The heap that single_image_metadata() needs grows with it."""
    from loci.common.services import ServiceFactory
    from loci.formats.services import OMEXMLService
    xml = source_ome_xml(src, ServiceFactory().getInstance(OMEXMLService))
    return int(xml.length()) if hasattr(xml, "length") else len(xml)


def single_image_metadata(src: Source, s: int):
    """Copy of the reader's OME-XML holding only Image `s` (as Image 0)."""
    from loci.common.services import ServiceFactory
    from loci.formats.services import OMEXMLService
    service = ServiceFactory().getInstance(OMEXMLService)
    xml = source_ome_xml(src, service)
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


def has_the_name_before(channel: dict, c: int, corrected) -> bool:
    """Whether a channel of the catalogue has the name that lmproc.bf replaced or took out as that of another channel."""
    name = channel.get("name")
    return bool(name) and str((corrected or {}).get(f"Channel[{c}].Name(corrected)", "")).startswith(f"{name} -> ")


def enrich_metadata(meta, row, chans: list, enrich: dict, provenance: dict, corrected=None) -> dict:
    """Fill EMPTY OME fields from vendor values; return what was filled. corrected: what lmproc.bf has put right in the
    metadata of a .lif ("Channel[c].Name(corrected)": "before -> after"). A catalogue of an earlier version can still hold the
    name before: the name and the colour of that row are then of another channel, and are not used."""
    from ome.units import UNITS
    from ome.units.quantity import Length
    from ome.xml.model.primitives import Color, Timestamp
    from java.lang import Double
    filled = {}
    nC = int(meta.getChannelCount(0))
    for c in range(nC):
        info = chans[c] if c < len(chans) else {}
        if has_the_name_before(info, c, corrected):
            info = {}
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
READ_BYTES = 256 * 2 ** 20           # rows of a tiled plane that are read at once hold at most this many bytes (one row of tiles at least)
PROJECTED_BYTES = 64 * 2 ** 20       # rows that Projector has as 32-bit numbers at once (one row of bins at least)


def rows_at_once(tile: int, f: int, row_bytes: int) -> int:
    """How many rows of a tiled plane are read at once: whole tiles, because tiles are written whole, and whole bins of the PNG where that is not too much. Up to
    1.4.1 it was always both: 5,632 rows for tiles of 512 and bins of 11, which is 1.5 GB for a colour plane of 90,000 columns (known issue 330)."""
    return min(math.lcm(tile, f), max(1, READ_BYTES // max(1, row_bytes * tile)) * tile)


class Projector:
    """Per-channel running max over Z (t=0) and over Z,T, optionally binned.

    Both start as "no value yet" (NaN, which np.fmax passes over), not as 0: from 0 every negative grey value came out as 0
    (known issue 137), and with np.maximum one NaN in one plane replaced the values of all others. A pixel that has no
    number in any plane stays NaN; render draws it black and says how many there are."""

    def __init__(self, info: dict, max_px: int):
        self.f = max(1, math.ceil(max(info["size_x"], info["size_y"]) / max_px))
        self.f = max(1, min(self.f, info["size_x"], info["size_y"]))      # a line scan of few rows keeps at least one
        self.ny, self.nx = info["size_y"] // self.f, info["size_x"] // self.f
        self.spp = info["rgb_channel_count"]
        self.nc = info["size_c"] // self.spp if self.spp > 1 else info["size_c"]
        self.nt = info["size_t"]
        shape = (self.nc, self.ny, self.nx) + ((self.spp,) if self.spp > 1 else ())
        self.t0 = np.full(shape, np.nan, np.float32)
        self.tmax = np.full(shape, np.nan, np.float32) if self.nt > 1 else None

    def add_band(self, band: np.ndarray, y0: int, c: int, t: int):
        """Rows y0, y0 + 1, ... of a plane, whose bands come from the top to the bottom. Their number is free: rows that do not fill a bin wait
        for the next band. The values are those of a band of any other height, bit for bit (known issue 330)."""
        f = self.f
        if y0 == 0:
            self._waiting = band[:0, : self.nx * f]
        if f > 1:
            n = len(self._waiting)
            if (y0 - n) % f:
                raise ValueError(f"the band begins at row {y0} with {n} row(s) of the band before it: rows are missing between them")
            band = band[:, : self.nx * f]
            if n:                                 # the bin that begins in the band before
                first = band[: f - n]
                begun = np.concatenate((self._waiting, first))
                if len(begun) < f:
                    self._waiting = begun
                    return
                self._add(begun, (y0 - n) // f, c, t)
                band, y0 = band[f - n:], y0 + f - n
            whole = band.shape[0] // f * f
            self._waiting = band[whole:].copy()
            band = band[:whole]
        else:
            band = band[:, : self.nx]
        # in parts of whole bins: as 32-bit numbers a band of 8 bits needs four times its size
        step = f * max(1, PROJECTED_BYTES // max(1, 4 * f * int(np.prod(band.shape[1:]))))
        for y in range(0, band.shape[0], step):
            self._add(band[y: y + step], (y0 + y) // f, c, t)

    def _add(self, rows: np.ndarray, y0: int, c: int, t: int):
        """rows: a whole number of bins, with the columns of whole bins only; y0: the first binned row."""
        f, a = self.f, rows.astype(np.float32)
        if f > 1:
            a = a.reshape(a.shape[0] // f, f, self.nx, f, *a.shape[2:]).mean(axis=(1, 3))
        y1 = min(y0 + a.shape[0], self.ny)
        a = a[: y1 - y0]
        if t == 0:
            np.fmax(self.t0[c, y0:y1], a, out=self.t0[c, y0:y1])
        if self.tmax is not None:
            np.fmax(self.tmax[c, y0:y1], a, out=self.tmax[c, y0:y1])

    def save(self, path: str, meta: dict):
        d = {"t0": self.t0, "bin": np.int32(self.f)}
        if self.tmax is not None:
            d["tmax"] = self.tmax
        # improc.provenance.savez: numpy's own writer records the operating system in the ZIP headers
        savez(path, **d, meta=np.bytes_(json.dumps(meta, default=str)))


class BackgroundSave:
    """Projector.save(path, meta) in a thread of its own, so that the checks of the OME-TIFF run meanwhile.

    The file is the one a direct call writes: the same function with the same arrays, which nothing changes
    once the last plane is read. result() waits for the thread and raises what the save raised, so a file that
    could not be written stops the series as it did when it was written in line."""

    def __init__(self, proj: "Projector", path: str, meta: dict):
        self.path, self._error = path, None
        self._thread = threading.Thread(target=self._run, args=(proj, path, meta), name="lmproc-proj-save")
        self._thread.start()

    def _run(self, proj, path, meta):
        try:
            proj.save(path, meta)
        except BaseException as e:   # handed to the thread that calls result(); nothing is dropped
            self._error = e

    def wait(self):
        """Wait for the thread without raising (for the path on which another error is already on its way)."""
        self._thread.join()

    def result(self) -> str:
        self._thread.join()
        if self._error is not None:
            raise self._error
        return self.path


# ---------------------------------------------------------------------------
# verification: the comparison functions live in lmproc/verify.py (moved there unchanged after 1.1.0). They are
# imported under their old names, so that `from lmproc.convert import verify_with_tifffile` and the like keep
# working and convert_series() calls them through this module.
# ---------------------------------------------------------------------------
from .verify import (_UM_PER_UNIT, _no_name, _same_size, expected_physical_um, relative_difference,  # noqa: E402,F401
                     expected_pixel_facts, ome_xml_facts, ome_xml_write_check, pixel_sizes_written,
                     lif_not_compared_and_in_doubt, lif_series_occurrence, nd2_not_compared_and_in_doubt, never_recorded, only_zeros, planes_of_zeros, repeated_planes,
                     second_decoder_check,
                     values_not_compared_and_in_doubt, verify_with_bioformats, verify_with_tifffile)
from .verify import (NO_MICROSCOPE, NO_UNIT, NOT_SQUARE, ONE_UM, REMOVED_NO_LENGTH, REPLACED_ON_MISMATCH, SIZE_CHECK_NOT_RECORDED, SIZE_CONFIRMED,  # noqa: E402
                     PIXEL_SIZE_POLICIES, SIZE_MISMATCH, SIZE_NONE, SIZE_NOT_COMPARED, SIZE_REPLACED, bar_size_check, check_pixel_size)
from .second_decode import READERS  # noqa: E402


def final_names(meta) -> list:
    """Channel names as they will be in the OME-XML (after enrichment)."""
    return [str(meta.getChannelName(0, c)) if meta.getChannelName(0, c) is not None else None
            for c in range(int(meta.getChannelCount(0)))]


def ome_xml_with_tiffdata(service, meta, zct, filename, file_uuid: str):
    """Add one TiffData per IFD (IFD i = plane i) + the file's UUID; validate the XML.

    file_uuid: "urn:uuid:..." of the file; convert_series passes the name-based UUID of the conversion
    (improc.provenance.conversion_uuid), so two runs write the same OME-XML. Before 1.2.0 it was random."""
    from ome.xml.model.primitives import NonNegativeInteger as NNI
    from java.lang import Integer
    u = str(file_uuid)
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


def _xml_escape(s: str) -> str:
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


# ---------------------------------------------------------------------------
# The part of convert_series that runs now, for the message of an error that does not name it (a Java heap that
# ran out; lmproc/jobs.py). One conversion runs at a time in a process.
STEP_METADATA, STEP_READ, STEP_WRITE, STEP_READ_BACK, STEP_RECORDS = (
    "building the metadata", "reading planes", "writing the OME-TIFF", "a read-back of the written file",
    "writing the sidecars and the record")
_step = [""]


def set_step(name: str) -> None:
    _step[0] = name


def current_step() -> str:
    """The part of convert_series that ran last in this process ('' before any)."""
    return _step[0]


def _read_plane(src, *a):
    """src.read_plane(*a) as the step "reading planes"; the step that ran before is named again after the read,
    not after an error: the step named is then the one that failed."""
    before = current_step()
    set_step(STEP_READ)
    got = src.read_plane(*a)
    set_step(before)
    return got


# status of the record of a series that was not converted because the Java heap ran out (write_heap_failure_record)
STATUS_FAILED_JAVA_HEAP = "FAILED_JAVA_HEAP"
# ... because its source file is incomplete (lmproc/complete.py; write_refusal_record)
STATUS_REFUSED_SOURCE = "REFUSED_INCOMPLETE_SOURCE"
# ... because its source file can be incomplete, and convert.on_suspect_source is "refuse"
STATUS_REFUSED_SUSPECT = "REFUSED_SUSPECT_SOURCE"
# ... because Bio-Formats gives only a part of this photo of a slide (lmproc/czi_photos.py); the scans of the file are converted
STATUS_REFUSED_PHOTO = "REFUSED_CUT_PHOTO"
# ... yet: a re-run did not accept its output and the conversion that replaces it has not passed
# (write_not_accepted_record), or its conversion ended with an error (record_error)
STATUS_FAILED_NOT_CONVERTED = "FAILED_NOT_CONVERTED"


def record_path(row: dict) -> str:
    """meta/<out_base>.conversion.json of a catalogue row."""
    return os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "meta", row["out_base"] + ".conversion.json")


def write_not_accepted_record(row: dict, why: str, versions: dict):
    """A re-run does not take the output of this series as done although its record says "ok" (the output or the
    source is not the file of the record, or the record holds no SHA-256): leave the series as NOT converted on disk
    before it is converted again, and return where the output went (None: there was none).

    The output is moved to _superseded/, the record too, and a record with STATUS_FAILED_NOT_CONVERTED, the reason
    and no "output" is written. A conversion that passes replaces it; one that fails, or a run that is stopped,
    leaves it, so that no table shows the series as converted (KNOWN_ISSUES 52). Nothing is deleted.

    An output that cannot be moved (on Windows, a file that another program holds open) stays under its name. The
    record is written all the same, and the error is raised again for the line in run.log."""
    moved, held = None, None
    try:
        moved = move_aside(row["out_tif"])
    except OSError as e:
        held = e
    what = "The file was moved aside" if held is None else f"The file could not be moved aside ({held!r})"[:300]
    _write_no_output_record(row, STATUS_FAILED_NOT_CONVERTED,
                            f"{why}. {what} and the conversion that replaces it has not passed.",
                            versions, output_moved_to=moved,
                            **({"output_not_moved": f"{held!r}"[:300]} if held is not None else {}))     # was_not_moved
    if held is not None:
        raise held
    return moved


# Bio-Formats looks one byte behind its data when it unpacks a tile with lossless JPEG (KNOWN_ISSUES 601)
SOUND_TILE = "the .vsi can be sound: Bio-Formats fails on some tiles that are compressed with lossless JPEG (known issue 601)"


def record_error(row: dict, error: str, versions: dict, step: str | None = None) -> None:
    """What a conversion that ended with an error leaves, so that every table gives the series as failed and says why (up to
    1.3.1 a series without a record counted as "not run"; KNOWN_ISSUES 73):

    * without a record, one with STATUS_FAILED_NOT_CONVERTED and the error is written (_write_no_output_record);
    * a record with STATUS_FAILED_NOT_CONVERTED (write_not_accepted_record, or an earlier error) gets this error, step and
      time; why an earlier output was not accepted stays in "not_accepted" and before the error in "reason";
    * the record of an earlier output that is there, or was there ("ok"), stays: nothing says that this output is wrong;
    * the record of an earlier failure is replaced when the conversion began (step: the part that failed; None: the source
      file could not be opened, or the worker process stopped) and the file of that failure was moved aside: the record
      is what tells whose file it is (failed_path_1_3_0)."""
    status, rec = recorded_conversion(row)
    try:                                                      # an .ims of which Bio-Formats gives another number of pixels can fail while it is read
        found = ((json.loads(row.get("enrich") or "{}") or {}).get("vendor_pixel_size") or {}).get("source") or ""
    except (TypeError, ValueError, AttributeError):
        found = ""
    if OTHER_PIXELS in found and OTHER_PIXELS not in error:
        error = f"{found[found.index(OTHER_PIXELS):].split(';')[0]}; {error}"
    if str(row.get("path")).lower().endswith(".vsi") and re.search(r"Index (\d+) out of bounds for length \1\b", error):
        error = f"{error}; {SOUND_TILE}"
    reason = f"the conversion ended with an error{f' ({step})' if step else ''}: {error}"
    if status == STATUS_FAILED_NOT_CONVERTED:
        first = rec.get("not_accepted") or (rec.get("reason") if "error" not in rec else None)
        rec.update({"reason": f"{first} {reason}" if first else reason, **({"not_accepted": first} if first else {}),
                    "error": error, "step": step, "failed_utc": _now(), "versions": versions})
        write_json_atomic(record_path(row), rec, indent=1, default=str)
    elif status is None or (step is not None and status != "ok" and not has_output(row) and not failed_path_1_3_0(row)):
        _write_no_output_record(row, STATUS_FAILED_NOT_CONVERTED, reason, versions, error=error, step=step)


def failed_since(row: dict, when) -> bool:
    """Whether the record of the series says that its conversion ended with an error at `when` (UTC) or later. Records hold
    whole seconds. The record of an output that was not accepted (write_not_accepted_record) has a time but no error."""
    rec = recorded_conversion(row)[1]
    failed = _utc(rec.get("failed_utc")) if "error" in rec else None
    return failed is not None and failed >= when.replace(microsecond=0)


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def set_aside_unrecorded(row: dict) -> dict:
    """Move an OME-TIFF that lies under the name of the series while no record does to _superseded/, and return the field
    of the new record that says so ({} when there is none). The conversion that made it ended before it wrote its record."""
    if os.path.exists(record_path(row)) or not os.path.exists(row["out_tif"]):
        return {}
    try:
        return {"output_moved_to": move_aside(row["out_tif"])}
    except OSError as e:                          # on Windows, a file that another program holds open
        return {"output_not_moved": f"{e!r}"[:300]}


def _write_no_output_record(row: dict, status: str, reason: str, versions: dict, **more) -> None:
    """Write <name>.conversion.json for a series without an output: it has `status` and `reason` and no "output", so
    no step takes the series as converted and the next run tries again. An earlier record is moved to _superseded/, and so
    is an OME-TIFF that has the name of the output while no record does (set_aside_unrecorded)."""
    path = record_path(row)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    unrecorded = set_aside_unrecorded(row)
    move_aside(path)
    write_json_atomic(path, {
        "status": status, "reason": reason, **unrecorded, **more,
        "failed_utc": _now(),
        "source": row["path"], "source_series": int(row["series"]), "versions": versions,
    }, indent=1, default=str)


def has_output(row: dict) -> bool:
    """Whether the output of an earlier conversion is under its name together with a record."""
    rec = os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "meta", row["out_base"] + ".conversion.json")
    return os.path.exists(rec) and os.path.exists(row["out_tif"])


def was_not_moved(row: dict) -> bool:
    """Whether the record of a refused source says that the output under the name could not be moved to _superseded/ (it
    was open in another program): the next run tries again (KNOWN_ISSUES 57)."""
    try:
        with open(record_path(row), encoding="utf8") as fh:
            return bool(json.load(fh).get("output_not_moved"))
    except (OSError, ValueError, AttributeError, TypeError):
        return False


def is_of_another_series(row: dict) -> bool:
    """Whether the record under the output name of this series has status "ok" and is that of another source file or
    series (the catalogue gave the name to this one since; see resume_state)."""
    try:
        with open(record_path(row), encoding="utf8") as fh:
            r = json.load(fh)
        return r.get("status") == "ok" and (not _same_source(r.get("source"), row)
                                            or r.get("source_series") != int(row["series"]))
    except (OSError, ValueError, AttributeError):
        return False


# What the steps after `convert` say of a series whose record cannot be used (recorded_conversion); no record holds them.
STATUS_RECORD_OF_ANOTHER = "RECORD_OF_ANOTHER_SOURCE"
STATUS_RECORD_UNREADABLE = "UNREADABLE"
STATUS_WRONG_PIXEL_SIZE = "WRONG_PIXEL_SIZE"      # converted by an earlier version with another pixel size than the file states


def names_another_series(row: dict, record: dict) -> bool:
    """Whether a conversion record names another source file or another series than this catalogue row. A record that
    names no source, or a row without a path, is no evidence for that. The source of a row can also have been replaced by another file of
    the same name: the column that lmproc.source_change.replaced_sources fills says so."""
    if row.get("source_replaced") and isinstance(row["source_replaced"], str):
        return True
    if record.get("source") is None or not (row.get("path") or row.get("rel")):
        return False
    return not _same_source(record["source"], row) or (record.get("source_series") is not None
                                                       and record["source_series"] != int(row["series"]))


def recorded_conversion(row: dict) -> tuple:
    """(status, record) of the conversion of this series, for every step that reads what `convert` left:
    (None, {})                      no record: the series was not converted;
    (the status of the record, it)  the record is that of this source file and series;
    (STATUS_RECORD_OF_ANOTHER, {})  the record under the name is that of another source file or series: a new catalogue
                                    gave the name to this one, and `convert` has not run since. What lies in tif/, meta/
                                    and png/ under the name shows the other image, so none of it may be used for this
                                    series, whatever its status is (KNOWN_ISSUES 58);
    (STATUS_WRONG_PIXEL_SIZE, {})   the record says "ok", and the file states another pixel size (pixel_size_wrong): an earlier version
                                    did not compare it; or `convert` wrote this status into the record, because it could not make the image
                                    again (record_wrong_pixel_size). No picture with a wrong scale bar is made or kept as right (KNOWN_ISSUES 128);
    (STATUS_RECORD_UNREADABLE, {})  the record cannot be read."""
    path = lp(record_path(row))
    if not os.path.exists(path):
        return None, {}
    try:
        with open(path, encoding="utf8") as fh:
            rec = json.load(fh)
        if names_another_series(row, rec):
            return STATUS_RECORD_OF_ANOTHER, {}
        if rec.get("status") == STATUS_WRONG_PIXEL_SIZE or (rec.get("status") == "ok" and pixel_size_wrong(row, rec)):
            return STATUS_WRONG_PIXEL_SIZE, {}
        return rec.get("status"), rec
    except (OSError, ValueError, TypeError, AttributeError):
        return STATUS_RECORD_UNREADABLE, {}


def recorded_sha256(record: dict) -> str:
    """The SHA-256 of the OME-TIFF that a conversion record holds, "" when it holds none (1.2.0 or earlier) or no whole one."""
    sha = record.get("output_sha256")
    return sha.lower() if isinstance(sha, str) and len(sha) == 64 else ""


def output_changed(row: dict, record: dict, projection: bool = True) -> str:
    """Why the OME-TIFF of a series, or its projection, is not the file that `convert` verified, or "" when they are: the
    size and the SHA-256 of the record (KNOWN_ISSUES 86, 87). A record of 1.2.0 or earlier without a SHA-256 can show the
    size only; a projection that is not there shows nothing. projection=False: for a step that reads the OME-TIFF only."""
    what = "the OME-TIFF is not the file that convert verified"
    try:
        size, want = os.path.getsize(lp(row["out_tif"])), recorded_sha256(record)
        if record.get("output_bytes") not in (None, size):
            return f"{what} ({size} bytes, the record has {record['output_bytes']})"
        got = file_sha256_now(row["out_tif"]) if want else ""
        if got != want:
            return f"{what} (SHA-256 {got}, the record has {want})"
        if not projection:
            return ""
        proj = series_records(os.path.dirname(record_path(row)), row["out_base"])[2]
        why = projection_changed(record, file_sha256_now(proj)) if os.path.exists(lp(proj)) else ""
        return f"{RESUME_PROJECTION} ({why})" if why else ""
    except OSError as e:
        return f"{OUTPUT_NOT_READ} ({e!r})"[:300]


def converted_again(row: dict) -> bool:
    """Whether `convert` made the OME-TIFF of this series more than once, so that figures which nothing compared with it can be
    those of an earlier file that had been changed. The records in meta/_superseded/ show it (1.3.1 and earlier keep them
    too): one that is "ok" and is that of another conversion (converted_utc; the file was changed, or gone, or made again
    with --force), one that cannot be read, or one of write_not_accepted_record. A record that only got its SHA-256 later
    (RESUME_ADOPTED) is of the same conversion. A file that was put back from a copy leaves nothing."""
    name, folder = row["out_base"] + ".conversion.json", os.path.join(os.path.dirname(record_path(row)), "_superseded")
    now = recorded_conversion(row)[1].get("converted_utc")
    for f in os.listdir(lp(folder)) if os.path.isdir(lp(folder)) else []:
        if f.partition("__")[2] == name:
            try:
                with open(lp(os.path.join(folder, f)), encoding="utf8") as fh:
                    rec = json.load(fh)
                if (rec.get("status") == "ok" and rec.get("converted_utc") != now
                        or str(rec.get("reason")).startswith((RESUME_CHANGED, RESUME_NO_HASH))):
                    return True
            except (OSError, ValueError, AttributeError):
                return True
    return False


def projection_sha256(record: dict) -> str:
    """The SHA-256 of the projection that a conversion record holds, "" when it holds none (1.3.1 or earlier)."""
    made = record.get("projection")
    return str((made.get("sha256") if isinstance(made, dict) else "") or "").lower()


def projection_unproven(row: dict, record: dict) -> bool:
    """Whether the projection of a series is there and its conversion record holds no SHA-256 to compare it with."""
    return not projection_sha256(record) and os.path.exists(
        lp(series_records(os.path.dirname(record_path(row)), row["out_base"])[2]))


PROJECTION_VALUES = "maximum of the planes"        # "projection": {"values": ...} of a record since 1.4.1
SIGNED_PIXEL_TYPES = ("int8", "int16", "int32", "float", "double")


def projection_cut_at_zero(record: dict, projection) -> str:
    """Why the projection of an earlier version can show negative values as 0, or "" when it does not (known issue 137).

    Up to 1.4.0 it was the maximum of 0 and the planes. That is the same for unsigned images. For signed and floating ones a
    pixel above 0 is right too, so only a projection that holds a 0, or a NaN, is doubted. The OME-TIFF is right in any case.
    projection: the path of proj.npz, or the open one."""
    made = record.get("projection")
    if (isinstance(made, dict) and made.get("values")) or (
            (record.get("series_info") or {}).get("pixel_type") not in SIGNED_PIXEL_TYPES):
        return ""
    try:
        with (np.load(lp(projection)) if isinstance(projection, str) else nullcontext(projection)) as d:
            if all((d[k] > 0).all() for k in ("t0", "tmax") if k in d.files):
                return ""
    except FileNotFoundError:
        return ""
    except Exception as e:                        # damaged: whatever its reader raises
        return f"{RESUME_CUT_AT_ZERO} (it cannot be read: {type(e).__name__})"
    return RESUME_CUT_AT_ZERO


def projection_of_an_earlier_version(record: dict, projection) -> str:
    """Why the projection that an earlier version made of a series can be wrong, or "": see projection_cut_at_zero, and an image with several
    colour channels, of which 1.4.0 and earlier laid all on the first (known issue 171)."""
    made, info = record.get("projection"), record.get("series_info") or {}
    samples = int(info.get("rgb_channel_count") or 1)
    if samples > 1 and int(info.get("size_c") or 0) > samples and not (isinstance(made, dict) and made.get("values")):
        return RESUME_COLOUR_CHANNELS
    return projection_cut_at_zero(record, projection)


def names_of_another_lif_image(record: dict, row: dict) -> bool:
    """True when a .lif holds several images of this name of which liffile finds fewer (lif_entry -1, lmproc.catalog.probe_file), and
    the record has other channel names than the catalogue has now: they were those of the image that liffile keeps. The same when liffile
    (2026.10.3 and later) now finds all of them (lif_images_of_name), and the record is one of 1.4.0 or earlier, made with a liffile that did not.
    Or the image had no names of its own at all, because its name in the .lif holds a letter beyond Latin-1."""
    def number(column):
        try:
            return float(row.get(column))
        except (TypeError, ValueError):           # no .lif, or a catalogue without this column
            return float("nan")
    now = row.get("channels") or "[]"
    now = json.loads(now) if isinstance(now, str) else now
    # its entry in the file was not found by its name, and now it is (known issue 439)
    if any("lif-xml-mismatch" in str(c.get("rule")) for c in record.get("channels") or []) and not any("lif-xml-mismatch" in str(c.get("rule")) for c in now):
        return True
    if number("lif_entry") != -1 and not (number("lif_images_of_name") > 1 and version_of_record(record) < (1, 4, 1)):
        return False
    return [c.get("name") or "" for c in record.get("channels") or []] != [c.get("name") or "" for c in now]


def vsi_channels_were_exchanged(record: dict, row: dict) -> bool:
    """True when the names, wavelengths or exposure times of a .vsi had to be put right (catalogue: enrich["channels_put_right"], lmproc/vsi_channels.py), and the record
    was made by a version that did not do it: its channels have those of each other."""
    enrich = row.get("enrich")
    enrich = json.loads(enrich) if isinstance(enrich, str) and enrich.strip() else enrich if isinstance(enrich, dict) else {}
    return bool(set(enrich.get("channels_put_right") or []) - set(record.get("enriched") or {}))


def lsm_date_was_late(record: dict, row: dict) -> bool:
    """True when the record of an .lsm has a date of acquisition that is 5 hours after the one of the catalogue (lmproc.plane_times.LSM_LATE), or has
    one and the catalogue has none, because the number in the .lsm is no date: the OME-TIFF then holds the wrong one."""
    from .plane_times import LSM_LATE
    if not str(row.get("path")).lower().endswith(".lsm"):
        return False
    was, now = ("" if str(x) in ("None", "nan") else str(x or "").rstrip("Z") for x in ((record.get("series_info") or {}).get("acquisition_date"),
                                                                                         row.get("acquisition_date")))
    if not (was and now):
        return bool(was)
    try:
        return abs(dt.datetime.fromisoformat(was) - dt.datetime.fromisoformat(now) - LSM_LATE) <= dt.timedelta(seconds=2)
    except ValueError:
        return False


def czi_has_no_times(record: dict, row: dict) -> bool:
    """True when the OME-TIFF of a .czi holds times of its planes that are no times (lmproc.plane_times.no_czi_times), as 1.4.0 or earlier wrote them."""
    import tifffile
    from .plane_times import no_czi_times, times_in
    if not str(row.get("path")).lower().endswith(".czi") or any(k.startswith("Plane.DeltaT") for k in record.get("enriched") or {}):
        return False
    try:
        with tifffile.TiffFile(lp(row["out_tif"])) as tf:
            return bool(no_czi_times(times_in(tf.ome_metadata or "<OME/>"), str(row["path"]), int(float(row.get("size_t") or 0))))
    except (OSError, SyntaxError, TypeError, ValueError):                           # the OME-XML is damaged
        return False


def projection_changed(record: dict, sha256: str) -> str:
    """Why a projection with this SHA-256 is not the file that `convert` wrote with the OME-TIFF, or "" when it is
    (KNOWN_ISSUES 87). A record of 1.3.1 or earlier does not hold the SHA-256 and shows nothing."""
    want = projection_sha256(record)
    return f"SHA-256 {sha256}, the record has {want}" if want and want != sha256 else ""


def write_refusal_record(row: dict, reason: str, source_check: dict, versions: dict, set_aside: bool,
                         status: str = STATUS_REFUSED_SOURCE) -> str:
    """Record that a series was not converted because its source file is incomplete (or can be: STATUS_REFUSED_SUSPECT);
    return what became of an earlier output: "none" (there was none), "set aside", "held" (it could not be moved and is
    still under its name) or "kept".

    set_aside: the output was made from this same incomplete file, so it can hold wrong planes, or it is not the file
    that was verified, or it is the image of another source file or series. It is moved to
    _superseded/ like every replaced file and the record says why. Otherwise an earlier output stays with its
    record, untouched: it was made from another state of the source file, which may have been complete."""
    had = has_output(row)
    if had and not set_aside:
        return "kept"
    moved, held = None, None
    try:
        moved = move_aside(row["out_tif"]) if had else None
    except OSError as e:                          # on Windows, a file that another program holds open
        held = f"{e!r}"[:300]
    _write_no_output_record(row, status, reason, versions, source_check=source_check,
                            **({"output_set_aside": moved} if moved else {}),
                            **({"output_not_moved": held} if held else {}))
    return "held" if held else "set aside" if had else "none"


def write_heap_failure_record(row: dict, reason: str, error: str, step: str, jvm_heap, jvm_max_heap_bytes: int,
                              versions: dict, ome_xml_characters=None) -> str:
    """Write <name>.conversion.json for a series that was not converted because the Java heap ran out, and return
    "written" or "kept".

    The record has status STATUS_FAILED_JAVA_HEAP and "reason" (what ran out, the step, jvm_heap, the largest heap
    of the JVM, the length of the OME-XML of the file and what to do); it has no "output", so no step takes the series as converted and the next run
    converts it. An earlier record is moved to _superseded/ first. "kept": the output of an earlier conversion is
    under its name together with its record; both are left as they are (as for every other error of a
    conversion), and nothing is written."""
    if has_output(row):
        return "kept"
    _write_no_output_record(row, STATUS_FAILED_JAVA_HEAP, reason, versions, error=error, step=step,
                            jvm_heap=jvm_heap, jvm_max_heap_bytes=int(jvm_max_heap_bytes) or None,
                            ome_xml_characters=ome_xml_characters)
    return "written"


def convert_series(src: Source, row: dict, cfg: dict, source_hashes: dict, versions: dict,
                   source_check: dict | None = None, unchanged=None) -> dict:
    """Convert one catalogued series. Returns the report dict (also saved). source_check: what lmproc/complete.py
    found for the source file; it is written into the record. unchanged() is called after the last reading of the source and raises
    when a source file is not the one of source_hashes any more (source_change.Unchanged); then no output takes its name."""
    t_start = time.time()
    set_step(STEP_METADATA)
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
                return _read_plane(src, s, i)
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
    proj_tmp = os.path.join(stage, base + ".proj.npz")
    for p in (tmp, proj_tmp, failed_path(out_tif),
              failed_path_1_3_0(row, cfg.get(CATALOGUE_OUTPUTS) or ())):
        if p:
            move_aside(p)                   # never delete

    # Conversion identifier: the same source files, series and version give the same id, in any run and
    # folder. The source's own SHA-256 when the caller passes none (direct calls; the command line always does).
    if source_hashes:
        names = source_names(source_hashes)               # two files of one name in two folders: both are listed
        src_sha = {names[k]: v for k, v in source_hashes.items()}
    else:
        src_sha = {os.path.basename(row["path"]): file_sha256(row["path"])} if os.path.isfile(row["path"]) else {}
    conv_id = conversion_id(src_sha, s)
    converted_utc = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")   # conversion.json only
    provenance = {
        "pipeline": "ImProc lmproc", "pipeline_version": versions.get("lmproc"),
        "git_commit": versions.get("git_commit"), "source": row["path"], "source_series": s,
        "source_sha256": src_sha, "conversion_id": conv_id,
        "bioformats": versions.get("bioformats"),
        # empty CSV cells arrive as NaN; the annotation is text or ''
        "construct_annotation": "" if not isinstance(row.get("construct"), str) else row["construct"],
        "construct_window": "" if not isinstance(row.get("construct_window"), str) else row["construct_window"],
    }
    if name_rec is not None:                 # recorded in the OME provenance CommentAnnotation
        provenance["channel_name_inheritance"] = name_rec
    service, meta = single_image_metadata(src, s)
    lif_check = (getattr(src, "lif_channels", None) or {}).get(s)     # a .lif: dyes and excitation wavelengths (lmproc/bf.py)
    of_vsi = (getattr(src, "vsi_channels", None) or {}).get(s) or {}     # names, wavelengths and exposure times by the number of the channel (lmproc/vsi_channels.py)
    by_number = of_vsi.get("changes") or {}
    if of_vsi.get("emission"):                                       # nothing to conclude from the roles
        enrich = {k: v for k, v in enrich.items() if k != "vendor_emission_nm"}
    filled = enrich_metadata(meta, row, chans, enrich, provenance, lif_check["changes"] if lif_check else by_number)
    filled.update(by_number)
    if getattr(src, "pixel_size_removed", ""):                       # an .ims in the unit "Pixel" (lmproc/bf.py)
        filled["Pixels.PhysicalSize(removed)"] = src.pixel_size_removed
    if lif_check:
        filled.update(lif_check["changes"])
    if getattr(src, "czi_pixel_sizes", None):                # a .czi (lmproc/czi_pixel_size.py)
        filled.update(src.czi_pixel_sizes.changes.get(s, {}))
    if getattr(src, "pixel_size_corrections", None):         # an .ims or .nd2 (lmproc/pixel_size_corrections.py)
        filled.update(src.pixel_size_corrections.get(s, {}))
    filled.update((getattr(src, "times_corrected", None) or {}).get(s, {}))          # an .oif, .oib, .oir, .lsm, .czi or .nd2 (lmproc/plane_times.py)
    filled.update((getattr(src, "light_corrected", None) or {}).get(s, {}))          # an .oir, .lsm, .oib or .oif (lmproc/light_sources.py)
    # check of the pixel size against the vendor metadata (lmproc/verify.py, check_pixel_size): the Bio-Formats value
    # against the value the catalogue read from the vendor metadata. On a mismatch, convert.on_pixel_size_mismatch
    # decides: refuse (default; the result is not verified), ome (the Bio-Formats value stays) or vendor (the vendor
    # value is written over it, and the scale bar uses it). Every outcome is recorded under "pixel_size_check".
    ext = row.get("ext") if isinstance(row.get("ext"), str) and row.get("ext") else os.path.splitext(str(row["path"]))[1]
    px_check = check_pixel_size(info, enrich.get("vendor_pixel_size") if isinstance(enrich, dict) else None, ext)
    px_check["catalog_version"] = None if of_an_earlier_catalogue(row) else str(row["catalog_version"])      # of the second reading
    px_check["policy"] = str((cfg.get("convert") or {}).get("on_pixel_size_mismatch", "refuse"))
    if px_check["outcome"] == "mismatch" and px_check["policy"] == "vendor":
        from ome.units import UNITS
        from ome.units.quantity import Length
        from java.lang import Double
        enrich = dict(enrich)
        for ax, a in px_check["axes"].items():
            if a["outcome"] == "mismatch":
                getattr(meta, f"setPixelsPhysicalSize{ax.upper()}")(
                    Length(Double(float(a["vendor_um"])), UNITS.MICROMETER), 0)
                enrich[f"physical_size_{ax}_um"] = float(a["vendor_um"])
                filled[REPLACED_ON_MISMATCH.format(AX=ax.upper())] = (
                    f"{a['bioformats_um']} um -> {a['vendor_um']} um (convert.on_pixel_size_mismatch: vendor)")
    # a value of Bio-Formats for an axis that is no length in this image, or for which the file states none, is left out (since 1.4.1)
    if px_check["policy"] != "ome":
        for ax, a in px_check["axes"].items():
            if a["outcome"] == "no_length":
                getattr(meta, f"setPixelsPhysicalSize{ax.upper()}")(None, 0)
                filled[REMOVED_NO_LENGTH.format(AX=ax.upper())] = f"{a['bioformats_um']} um -> none: {a['reason']}"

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
    xml, xml_valid = ome_xml_with_tiffdata(service, meta, zct, os.path.basename(out_tif),
                                           conversion_uuid(conv_id))
    # provenance record as an OME MapAnnotation; kept only if Bio-Formats still validates the XML
    xml = _prov.embed_ome_xml(xml, _prov.record("lmproc", "convert", conversion_id=conv_id),
                              validate=lambda x: bool(service.validateOMEXML(x.decode("utf-8"))))

    proj = Projector(info, int(rcfg["max_png_px"]))
    # Row band height: whole plane if untiled; else whole tiles (rows_at_once)
    band = rows_at_once(tile, proj.f, W * spp * dtype.itemsize) if tiled else H
    level = int(tcfg.get("zlib_level", 6))
    import tifffile
    photometric = "rgb" if spp > 1 else "minisblack"
    plane_hashes = []

    def read(*a):
        return np.ascontiguousarray(_read_plane(src, *a))

    def tiles_of_plane(i, h, c, t):
        for y0 in range(0, H, band):
            hh = min(band, H - y0)
            a = read(s, i, 0, y0, W, hh)
            h.update(a.tobytes())
            proj.add_band(a, y0, c, t)
            for ty0 in range(0, hh, tile):
                for x0 in range(0, W, tile):
                    tl = a[ty0: ty0 + tile, x0: x0 + tile]
                    if tl.shape[0] != tile or tl.shape[1] != tile:   # pad edge tiles
                        pad = np.zeros((tile, tile) + tl.shape[2:], tl.dtype)
                        pad[: tl.shape[0], : tl.shape[1]] = tl
                        tl = pad
                    yield tl

    set_step(STEP_WRITE)
    with tifffile.TiffWriter(tmp, bigtiff=bool(big), ome=False, byteorder="<") as tw:
        for i in range(nplanes):
            z, c, t = zct[i]                          # c counts the channels of a colour camera, not their samples
            h = hashlib.sha256()
            shape = (H, W, spp) if spp > 1 else (H, W)
            kw = dict(photometric=photometric, planarconfig="contig" if spp > 1 else None,
                      compression="zlib", compressionargs={"level": level}, metadata=None, software="lmproc",
                      description=xml if i == 0 else None, maxworkers=int(tcfg.get("threads", 8)))
            if tiled:
                tw.write(tiles_of_plane(i, h, c, t), shape=shape, dtype=dtype, tile=(tile, tile), **kw)
            else:
                a = read(s, i)
                h.update(a.tobytes())
                proj.add_band(a, 0, c, t)
                tw.write(a, rowsperstrip=max(1, min(H, 256)), **kw)
            plane_hashes.append(h.hexdigest())
    t_write = time.time() - t_start
    # One value per axis for the OME-XML, the read-back comparison and the scale bar (lmproc/verify.py), with the
    # source of each value: what enrich_metadata() actually filled decides where the vendor value was written.
    written_px = pixel_sizes_written(info, enrich, filled)
    # proj.npz is written while the file is checked: every plane has been read, so the projections are final,
    # and compressing them took a large part of the time of a series when it was done after the checks. It goes
    # to the staging folder and is moved into place below, after the checks and only when it was written.
    proj_save = BackgroundSave(proj, proj_tmp, {
        "channels": chans, "bin": proj.f, "size_t": info["size_t"], "size_z": info["size_z"],
        # pixel sizes exactly as written into the OME-XML, and their source (bioformats,
        # vendor or none); used for the PNG scale bars and named in their text
        "physical_size_x_um": written_px["x"]["um"],
        "physical_size_y_um": written_px["y"]["um"],
        "physical_size_x_source": written_px["x"]["source"],
        "physical_size_y_source": written_px["y"]["source"]})
    try:
        set_step(STEP_READ_BACK)
        want_px = {ax: v["um"] for ax, v in written_px.items()}
        # dimension order, significant bits, time increment and units of the source, as the file must hold them
        # (a reader stand-in without pixel_facts gives None: recorded as not compared, never as passed)
        want_facts = expected_pixel_facts(src.pixel_facts(s) if hasattr(src, "pixel_facts") else None, written_px)
        # check of the write: the OME-XML block on disk is, byte for byte, the text given to the writer
        write_check = ome_xml_write_check(tmp, xml)
        ver = verify_with_tifffile(tmp, info, plane_hashes, band if tiled else H, final_names(meta), want_px,
                                   pixel_facts=want_facts)
        ver_bf = verify_with_bioformats(tmp, info, plane_hashes, band if tiled else H, final_names(meta), want_px,
                                        pixel_facts=want_facts)
        ver["bioformats_readback"] = ver_bf
        ver["ome_xml_schema_valid"] = xml_valid
        ver["ome_xml_write_check"] = write_check
        # second decode of the source (Leica .lif: liffile; Nikon .nd2: nd2; Imaris .ims: h5py; lmproc/verify.py. Zeiss .czi:
        # czifile, .lsm: tifffile; Olympus .oib, .oif: oiffile, .oir: read there; lmproc/second_decode.py): every plane must give
        # the digest that Bio-Formats gave. Other formats, or switched off by second_decoder.enabled: false, are recorded as
        # "not compared" with the reason; that neither passes nor fails, but for an .ims (ims_not_confirmed). A disagreement fails the conversion.
        uid = row.get("lif_uuid") if isinstance(row.get("lif_uuid"), str) and row.get("lif_uuid").strip() else None
        ext = row.get("ext") if isinstance(row.get("ext"), str) and row.get("ext") else None
        occurrence, n_named = 0, None
        second_on = bool((cfg.get("second_decoder") or {}).get("enabled", True))
        if second_on and (ext or os.path.splitext(str(row["path"]))[1]).lower() == ".lif":
            # without a UniqueID, the image is found by the series name and its occurrence among every series of the
            # file, as the catalogue pairs them; a tile scan takes one occurrence per tile (lif_image_for_series). Their number
            # shows with a UniqueID too whether liffile has every image of that name
            occurrence, n_named = lif_series_occurrence(src, s)
        elif second_on and (ext or os.path.splitext(str(row["path"]))[1]).lower() == ".nd2":
            n_named = int(getattr(src, "series_count", 0) or 0) or None         # one series for each position of the file
        # an .oir and a .czi: identifiers of the channels, files that Bio-Formats put together, attached pictures
        facts = src.second_decode_facts() if second_on and hasattr(src, "second_decode_facts") else None
        second = second_decoder_check(row["path"], ext, info, zct, plane_hashes, uid, occurrence,
                                      enabled=second_on, n_series=n_named,
                                      imaris_cache=getattr(src, "imaris_cache", None),
                                      bioformats=versions.get("bioformats"), source_facts=facts)
        refuse_damaged_planes(second, cfg)
        ver["second_decoder"] = second
        if unchanged is not None:
            unchanged()                     # the last reading of the source is over
        # a pixel-size mismatch with on_pixel_size_mismatch: refuse leaves the result not verified (pixels verified)
        px_check["refused"] = px_check["outcome"] == "mismatch" and px_check["policy"] == "refuse"
        ver["pixel_size_check"] = px_check
        ver["passed"] = bool(ver["passed"] and ver_bf["passed"] and xml_valid and write_check["passed"]
                             and second["passed"] is not False and not px_check["refused"])
    except BaseException:
        proj_save.wait()                    # no thread is left writing when the error of a check leaves here
        raise
    proj_save.result()                      # raises what the save raised: no proj.npz, no converted series
    if not ver["passed"]:
        stop_if_jvm_gone()                  # Ctrl+C: the check could not read the file, which can be good
    set_step(STEP_RECORDS)
    final = out_tif if ver["passed"] else failed_path(out_tif)
    os.makedirs(os.path.dirname(final), exist_ok=True)
    # An older version is kept, not overwritten. A file left under the good name by an earlier conversion must not sit
    # next to a FAILED record either: consumers open out_tif directly. These files come before their record: when one of
    # them cannot be moved (on Windows, a file that another program holds open), the record of a good one still describes it.
    # Not so when the new file did not pass: the source gives no good output now, and a record "ok" that stayed would hide it.
    held = None
    for path in (out_tif, final) if ver["passed"] else (report_path, out_tif, final):
        try:
            move_aside(path)
        except OSError as e:
            if ver["passed"]:
                raise
            held = held or e                # the others are moved all the same: no earlier output stays "ok"
    if held is not None:
        raise RuntimeError(f"{failure_reason(ver, of_an_earlier_catalogue(row))}; then {held!r}") from held
    # The record of the earlier conversion is moved aside BEFORE the new file takes its name: from here until the
    # new record is written the series has no record, so a run that stops in between leaves a file that a re-run
    # converts again ("no conversion record"), never a new file described by the old record.
    move_aside(report_path)
    os.replace(tmp, final)
    proj_path = os.path.join(meta_dir, base + ".proj.npz")
    for old in (proj_path, os.path.join(meta_dir, base + ".original_metadata.json")):
        move_aside(old)                     # --force re-runs keep the previous sidecars
    os.replace(proj_tmp, proj_path)
    om = {"global": src.global_metadata(), "series": src.series_metadata(s)}
    write_json_atomic(os.path.join(meta_dir, base + ".original_metadata.json"), om, indent=1, sort_keys=True)
    # hashed once: the run manifest takes this digest if the file is untouched until the end of the run
    output_sha256 = file_sha256_remembered(final)
    report = {
        "status": "ok" if ver["passed"] else "FAILED_VERIFICATION",
        **({} if ver["passed"] else {"reason": failure_reason(ver, of_an_earlier_catalogue(row))}),
        "conversion_id": conv_id, "converted_utc": converted_utc,
        # size and SHA-256 of the file as it was left; a later run takes the series as done only while the file
        # still has both (already_done)
        "output": final, "output_bytes": os.path.getsize(final), "output_sha256": output_sha256,
        "source": row["path"], "source_series": s, "source_used_files_sha256": source_hashes,
        "source_check": source_check or {"outcome": "not checked", "reason": "no check was made"},
        "series_info": info, "channels": chans, "enriched": filled,
        # per axis: the pixel size in the OME-XML (micrometres) and its source: "bioformats" (the value of the
        # source as Bio-Formats gives it), "bioformats_corrected" (put right when the file was opened), "vendor" (a vendor
        # value that filled an empty field), "vendor_on_mismatch" or "none"
        "physical_size_written": written_px,
        "channel_name_inheritance": name_rec,
        # a .lif: whether its setting shows the dye and the laser line of each channel (lmproc/lif_channels.py); the
        # values of Bio-Formats that were replaced or left out are under "enriched"
        **({LIF_CHECK: {k: lif_check[k] for k in ("status", "reason")}} if lif_check else {}),
        "writer": {"library": f"tifffile {tifffile.__version__}", "ome_xml": "Bio-Formats OMEXMLService",
                   "compression": f"zlib/Deflate level {level} (lossless)", "bigtiff": bool(big),
                   "tiled": bool(tiled), "tile": [tile, tile] if tiled else None},
        "uncompressed_bytes": raw_bytes,
        "plane_order": "Bio-Formats plane index (DimensionOrder %s)" % info["dimension_order"],
        "plane_zct": zct, "plane_sha256": plane_hashes,
        "verification": ver,
        "projection": {"file": proj_path, "bin_factor": proj.f, "sha256": file_sha256_remembered(proj_path),
                       "values": PROJECTION_VALUES},
        "seconds": {"read_write": round(t_write, 1), "total": round(time.time() - t_start, 1)},
        "versions": versions,
    }
    # whole, or not there (never a part); from here on the next run takes the series as done, so its files are noted first
    write_json_atomic(report_path, report, [final, *series_records(meta_dir, base)[1:]], indent=1, default=str)
    return report


def refuse_damaged_planes(second: dict, cfg: dict) -> None:
    """A series of which the second decoder found planes whose data are damaged in the source file does not pass (UPGRADING, entry 404): Bio-Formats can give wrong
    pixels for them without an error. The status becomes "DAMAGED". With convert.on_incomplete_source: convert the series is converted and named in a WARNING, as it was
    with every setting before. second: what verify.second_decoder_check gave, changed in place."""
    if second.get("planes_unreadable") and second.get("passed") is None and (cfg.get("convert") or {}).get("on_incomplete_source", "refuse") == "refuse":
        second.update(status="DAMAGED", passed=False, reason=f"{second.get('reason')}. Bio-Formats gives pixels for such planes without an error, and they can be wrong. Copy the file "
                      "again from where the microscope saved it. If no good copy exists, convert.on_incomplete_source: convert converts it all the same")


def failure_reason(ver: dict, earlier_catalogue: bool = False) -> str:
    """Why a converted file was not accepted, in words, from the checks of its record ("verification")."""
    why = []
    size = ver.get("pixel_size_check") or {}
    if size.get("refused"):
        why += [f"pixel size {ax.upper()}: Bio-Formats {a['bioformats_um']:.6g} um, vendor metadata {a['vendor_um']:.6g} um "
                f"({size.get('vendor_source')})" for ax, a in size["axes"].items() if a["outcome"] == "mismatch"]
        if earlier_catalogue:
            why.append("ImProc 1.4.0 or an earlier version wrote the catalogue, which can hold another size: run --steps catalog,convert")
    second = ver.get("second_decoder") or {}
    if second.get("passed") is False:
        why.append(f"second decoder: {second.get('reason') or second.get('status')}")
    for reader, rec in (("tifffile", ver), ("Bio-Formats", ver.get("bioformats_readback") or {})):
        same, n = (rec.get("checks") or {}).get("planes_identical") or (0, 0)
        if same != n:
            why.append(f"{n - same} of {n} planes differ when {reader} reads the OME-TIFF back")
        units = ((rec.get("checks") or {}).get("pixel_facts") or {}).get("units") or {}
        why += [f"unit of the pixel size {ax.upper()}: {u['expected']} expected, {reader} reads {u['read_back']}"
                for ax, u in units.items() if isinstance(u, dict) and u.get("same") is False]
    if ver.get("ome_xml_schema_valid") is False:
        why.append("the OME-XML is not valid against the OME schema")
    return "; ".join(why) or "a check of the written file failed: see verification in conversion.json"


def _same_source(recorded, row: dict) -> bool:
    """True when a conversion record names the source file of this catalogue row. With the row's path relative
    to its source root (`rel`) the comparison is on that relative path, so an archive that was moved to another
    drive or folder is not converted again; without it, on the full path. Case as the platform compares paths; the
    separators / and \\ are the same, so a record that was written on Windows is recognized on Linux."""
    norm = lambda p: os.path.normcase(os.path.normpath(str(p))).replace("\\", "/")
    rec = norm(recorded)
    rel = row.get("rel")
    if isinstance(rel, str) and rel.strip():
        tail = norm(rel)
        return rec == tail or rec.endswith("/" + tail)
    return rec == norm(row.get("path"))


def _utc(text):
    """An ISO 8601 time as an aware datetime, or None."""
    try:
        t = dt.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None


def manifest_evidence(output_root: str, out_tif: str, record_path: str, record: dict):
    """Evidence, from a run manifest, of the SHA-256 that an OME-TIFF had at the end of the run that converted it,
    for a conversion record that holds no "output_sha256" (written by 1.2.0 or earlier). Returns a dict (sha256,
    manifest, run_id, run_created_utc) or None.

    A manifest (improc_manifest.json of output_root, or one kept in its _superseded/ folder) is evidence only when
    all of this holds:
      * it lists the conversion record with the SHA-256 that the record file has NOW. The record holds the time
        of its conversion, so only a manifest written after that conversion can list this digest, and the record
        has not changed since;
      * its run started before the conversion ended ("created_utc" of the run block, or of the record block in the
        manifests of 1.0.0 to 1.1.0, is before "converted_utc" of the
        record; both are in whole seconds, and an equal second is not accepted, because a second run can have
        started in it: such a series is converted again). Together with the point above this makes it the manifest of the run that converted the
        series. The manifest of a LATER run is refused: 1.2.0 took a series as done by its size alone, so such a
        manifest can hold the digest of a file that had already changed;
      * it lists the OME-TIFF with a size and a SHA-256.
    The caller compares that size and SHA-256 with the file. What this cannot show: a change between the checks of
    the series and the end of the same run, when the manifest was written (a record of this version takes the
    digest directly after the checks)."""
    root = os.path.abspath(output_root)
    try:
        rel_tif = os.path.relpath(os.path.abspath(out_tif), root).replace(os.sep, "/")
        rel_rec = os.path.relpath(os.path.abspath(record_path), root).replace(os.sep, "/")
    except ValueError:                                       # another drive
        return None
    if rel_tif.startswith("../") or rel_rec.startswith("../"):
        return None
    converted = _utc(record.get("converted_utc"))
    if converted is None:
        return None
    name = "improc_manifest.json"
    cands = [os.path.join(root, name)]
    sup = os.path.join(root, "_superseded")
    if os.path.isdir(sup):
        for f in sorted(os.listdir(sup)):
            p = os.path.join(sup, f)
            if f.endswith("__" + name) and os.path.isfile(p):
                cands.append(p)
            elif os.path.isfile(os.path.join(p, name)):
                cands.append(os.path.join(p, name))
    record_sha = None
    for mp in cands:
        try:
            with open(mp, encoding="utf8") as fh:
                m = json.load(fh)
            if m.get("hash_algorithm") != "sha256":
                continue
            run = m.get("run") or m.get("record") or {}      # 1.0.0 to 1.1.0 hold the start of the run in "record"
            started = _utc(run.get("created_utc"))
            if started is None or started >= converted:
                continue
            files = {f.get("path"): f for f in m.get("files") or [] if isinstance(f, dict)}
            e_rec, e_tif = files.get(rel_rec), files.get(rel_tif)
            if not e_rec or not e_tif:
                continue
            sha = e_tif.get("sha256")
            if not (isinstance(sha, str) and len(sha) == 64 and isinstance(e_tif.get("size"), int)):
                continue
            if record_sha is None:
                record_sha = file_sha256(record_path)
            if str(e_rec.get("sha256")).lower() != record_sha:
                continue
            return dict(sha256=sha.lower(), size=e_tif["size"], manifest=os.path.relpath(mp, root).replace(os.sep, "/"),
                        run_id=run.get("run_id"), run_created_utc=run.get("created_utc"))
        except Exception:                                    # an unreadable manifest is no evidence
            continue
    return None


def resume_state(row: dict, output_root: str | None = None) -> tuple:
    """(done, reason) for a re-run. Done only when the verified output of THIS series is still the file that was
    verified: the conversion record is the record of this series (same source file, see _same_source, and same
    source series, so a series is never counted as done because another series once wrote a file under the same
    output name), its status is "ok", and the output has the size and the SHA-256 that the record holds
    ("output_bytes", "output_sha256"). The whole output is read for the digest on every re-run. The projection that
    `render` draws from must be there and have the SHA-256 of the record too (projection_changed).

    A record without "output_sha256" (written by 1.2.0 or earlier) cannot show that the file is unchanged, so the
    series is not done and is converted again, with one exception when output_root is given: the manifest of the
    run that converted the series lists the OME-TIFF with its SHA-256 (manifest_evidence), and the file has that
    size and that SHA-256 now. Then the digest is written into the record ("output_sha256", and
    "output_sha256_from", which names the manifest; the record as it was is moved to _superseded/) and the series
    is done, unless one of the other questions says no; the reason starts with RESUME_ADOPTED and the command line logs it. Size alone is never accepted.
    The reason names what was found; the command line logs it whenever an output with an "ok" record is not
    accepted."""
    meta_dir = os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "meta")
    rp = os.path.join(meta_dir, row["out_base"] + ".conversion.json")
    if not os.path.exists(rp):
        return False, "no conversion record"
    if not os.path.exists(row["out_tif"]):
        return False, "no output file"
    try:
        with open(rp, encoding="utf8") as fh:
            r = json.load(fh)
        if not _same_source(r.get("source"), row) or r.get("source_series") != int(row["series"]):
            # an "ok" record under this output name is the conversion of another series: the output is not the
            # image of this one, and the command line moves it aside before it converts (RESUME_OTHER_SERIES)
            if r.get("status") in ("ok", STATUS_WRONG_PIXEL_SIZE):
                return False, (f"{RESUME_OTHER_SERIES}: it is the conversion of series {r.get('source_series')} of "
                               f"{r.get('source')}")
            return False, f"the record has status {r.get('status')!r} and belongs to a different source or series"
        if row.get("file_class") == "cs_projection" and "channel_name_inheritance" not in r:
            # converted before the CSMIP channel-name rule (lmproc/csmip.py)
            return False, "converted before the channel-name rule of cellSens projections"
        if r.get("status") not in ("ok", STATUS_WRONG_PIXEL_SIZE):         # the second: the caller asks pixel_size_wrong
            return False, f"the record has status {r.get('status')!r}"
        size = os.path.getsize(row["out_tif"])
        if size != r.get("output_bytes"):
            return False, f"{RESUME_CHANGED}: {size} bytes, the record has {r.get('output_bytes')}"
        want = r.get("output_sha256")
        if not (isinstance(want, str) and len(want) == 64):
            ev = manifest_evidence(output_root, row["out_tif"], rp, r) if output_root else None
            if ev is None:
                return False, RESUME_NO_HASH
            if size != ev["size"]:
                return False, f"{RESUME_CHANGED}: {size} bytes, the run manifest {ev['manifest']} has {ev['size']}"
            got = file_sha256(row["out_tif"])
            if got != ev["sha256"]:
                return False, f"{RESUME_CHANGED}: SHA-256 {got}, the run manifest {ev['manifest']} has {ev['sha256']}"
            new = {}
            for k, v in r.items():
                if k not in ("output_sha256", "output_sha256_from"):
                    new[k] = v
                if k == "output_bytes":
                    new["output_sha256"] = got
                    new["output_sha256_from"] = dict(
                        manifest=ev["manifest"], run_id=ev["run_id"], run_created_utc=ev["run_created_utc"],
                        recorded_utc=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                        note="This record was written without a SHA-256 of the output. The digest is the one "
                             "that the manifest of the converting run lists for the output; the output had that "
                             "size and that SHA-256 when it was read again at recorded_utc.")
            move_aside(rp)                                   # the record as it was written is kept
            write_json_atomic(rp, new, [], indent=1, default=str)
            r, taken = new, f"{RESUME_ADOPTED} {ev['manifest']} (run {ev['run_id']})"
            # the questions below hold for this record, too: up to 1.4.1 only the next run asked them (KNOWN_ISSUES 267)
        else:
            taken = "verified output unchanged (size and SHA-256 as recorded)"
            got = file_sha256_remembered(row["out_tif"])      # for the manifest, when no earlier one lists the file
            if got != want.lower():
                return False, f"{RESUME_CHANGED}: SHA-256 {got}, the record has {want}"
        proj = series_records(meta_dir, row["out_base"])[2]
        why = projection_changed(r, file_sha256_now(proj)) if os.path.exists(lp(proj)) else "it is not there"      # render needs it (known issue 530)
        if why:
            return False, f"{RESUME_PROJECTION}: {why}"
        why = projection_of_an_earlier_version(r, proj)
        if why:
            return False, why
        why = lif_not_compared_and_in_doubt(r) or nd2_not_compared_and_in_doubt(r) or values_not_compared_and_in_doubt(r)
        if why:
            return False, f"{RESUME_IN_DOUBT}: {why}"
        if names_of_another_lif_image(r, row):
            return False, RESUME_OTHER_NAMES
        if vsi_channels_were_exchanged(r, row):
            return False, RESUME_VSI_CHANNELS
        if lsm_date_was_late(r, row):
            return False, RESUME_LATE_DATE
        if czi_has_no_times(r, row):
            return False, RESUME_NO_TIMES
        return True, taken
    except Exception as e:
        return False, f"the record or the output could not be read ({e!r})"


def series_records(meta_dir: str, base: str) -> list:
    """The three files in meta/ that `convert` writes for a series, the record first."""
    return [os.path.join(meta_dir, base + end) for end in (".conversion.json", ".original_metadata.json", ".proj.npz")]


def recorded_output_sha256(row: dict) -> str:
    """The SHA-256 of the OME-TIFF in the conversion record of this series, or "": no record, or one that holds none."""
    try:
        with open(lp(record_path(row)), encoding="utf8") as fh:
            return str(json.load(fh).get("output_sha256") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def set_aside_pictures(row: dict, cfg: dict) -> tuple:
    """Move the PNGs of this series and its analysis files to _superseded/ (nothing is deleted), because its OME-TIFF is another
    one now. A run of `convert` alone left them beside the new file, with the earlier pixels and scale bar, and nothing said so
    (KNOWN_ISSUES 150). Returns (number moved, [names that could not be moved])."""
    from .analysis import set_aside_products, settings
    from .render import EarlierPngs
    n, held = EarlierPngs().set_aside(row) if row.get("out_png_dir") else (0, [])
    m, more = set_aside_products(row, settings(cfg), combined=True)
    return n + m, held + more


def note_kept_outputs(row: dict) -> None:
    """For a series that resume_state found done: its record, its OME-TIFF and the other files in meta/ are noted for the
    manifest of this run, for the case that no manifest lists them (improc.provenance.note_kept)."""
    record, *others = series_records(os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "meta"), row["out_base"])
    note_kept(record, [row["out_tif"], *others])


def recorded_sources(row: dict) -> dict:
    """{path now: (path in the record, SHA-256 in the record)} of the source files of this series, from its conversion
    record. Files beside the main file (the .ets files of a .vsi) are looked for beside it, so an archive that was
    moved as a whole is found, also from Windows to Linux: the paths of a record are taken apart by the rules of the
    system that wrote it. {} when there is no record or it holds none."""
    try:
        rp = os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "meta", row["out_base"] + ".conversion.json")
        with open(rp, encoding="utf8") as fh:
            r = json.load(fh)
        rules = ntpath if re.match(r"[A-Za-z]:[\\/]|\\\\|//[^/\\]+/.*\\", str(r["source"])) else os.path
        home = rules.dirname(str(r["source"]))
        now = os.path.dirname(str(row["path"]))
        return {os.path.normpath(os.path.join(now, *re.split(r"[\\/]" if rules is ntpath else re.escape(os.sep),
                                                             rules.relpath(p, home)))): (p, sha)
                for p, sha in (r.get("source_used_files_sha256") or {}).items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}




def source_state(row: dict, known, digest) -> tuple:
    """("same" | "changed" | "not compared", text): whether the source files of a converted series are still the files
    that were converted, by the SHA-256 in its record.

    known(path, size, mtime) gives a SHA-256 that an earlier run computed for a file of this path, size and time of
    change (source_hashes.csv), or None; digest(path) reads the file. A file is read only when no earlier digest
    fits, so an archive that nobody touched, or that was moved with its times, costs no reading. Every recorded file
    is looked at: "changed" when one that can be read differs, also beside one that is not there. "not compared":
    the record holds no digest, or a file is not there now, or cannot be read (the text begins with SOURCE_NOT_READ), and no
    other differs; such a series is taken as done, as before."""
    recorded = recorded_sources(row)
    if not recorded:
        return "not compared", "the record holds no SHA-256 of the source"
    not_read = None
    for path, (was, want) in recorded.items():
        try:
            st = os.stat(path)
            got = known(path, st.st_size, st.st_mtime) or known(was, st.st_size, st.st_mtime) or digest(path)
        except OSError as e:
            there = not isinstance(e, (FileNotFoundError, NotADirectoryError)) and os.path.lexists(path)
            text = f"{SOURCE_NOT_READ}: " * there + f"{path}: {e.strerror or e}"
            not_read = text if not_read is None or there and not not_read.startswith(SOURCE_NOT_READ) else not_read
            continue
        if got != want:
            two = ""
            if os.path.normcase(was) != os.path.normcase(path):          # can be another file, and not a later state of this one (known issues 462 and 674)
                two = f", {TWO_SOURCES if os.path.isfile(was) else SOURCE_AWAY}: {was}"
            return "changed", f"{RESUME_SOURCE_CHANGED}: {path} has SHA-256 {got}, the record has {want}{two}"
    return ("not compared", not_read) if not_read else ("same", "")


SOURCE_NOT_READ = "a source file is there but cannot be read"           # source_state: not compared, and no file that is away
# reasons of resume_state that the command line reports: an output with an "ok" record that is not accepted
OUTPUT_NOT_READ = "the OME-TIFF or its projection cannot be read"      # output_changed: nothing was compared
RESUME_CHANGED = "the output is not the file that was verified"
RESUME_SOURCE_CHANGED = "the source file is not the file that was converted"
TWO_SOURCES = "of another file that is still there"
SOURCE_AWAY = "of a file in another place, which is not there now"
RESUME_OTHER_SERIES = "the record belongs to a different source or series"
RESUME_NO_HASH = "the record holds no SHA-256 of the output (written by 1.2.0 or earlier)"
RESUME_PROJECTION = "the projection (proj.npz) is not the file that was written with the output"
RESUME_CUT_AT_ZERO = "its projection was made by version 1.4.0 or earlier, which showed negative grey values as 0 (known issue 137)"
RESUME_COLOUR_CHANNELS = "its projection was made by version 1.4.0 or earlier, which laid all colour channels of an image over one another (known issue 171)"
RESUME_IN_DOUBT = "version 1.4.0 or earlier did not compare its pixels with the second decoder, and they can be wrong (known issues 159, 160, 176 and 196)"
RESUME_OTHER_NAMES = ("an earlier version gave it the channel names of another image that has the same name in the .lif "
                      "(known issue 166), or none from the file, because it did not find the image there (known issue 439, mostly a letter beyond Latin-1 in its "
                      "name; in 1.1.0 and earlier also the tiles of a tile scan)")
RESUME_VSI_CHANNELS = ("version 1.5.0rc1 or earlier gave channels of this .vsi the name, the wavelength or the exposure time of other channels of the image "
                       "(known issue 707)")
RESUME_LATE_DATE = ("version 1.4.0 or earlier gave it a time of acquisition that is 5 hours later than the time in the .lsm, or one where the .lsm has none "
                    "(known issue 164); in a time series the time between two time points, and in a line scan the size in Y, can be wrong, too (known "
                    "issues 152 and 148)")
RESUME_NEW_PART = "it was made without a file of its recording that is there now (known issues 162 and 240)"
RESUME_NO_TIMES = ("version 1.4.0 or earlier gave its planes times (DeltaT) that are more than two days before the start, more than ten years after it, no number, or the "
                   "same at all time points "
                   "(known issue 241)")
RESUME_PIXEL_SIZE = "its pixel size is not the one that the file states"
# reason of a series taken as done on the evidence of a run manifest (manifest_evidence); logged too
RESUME_DAMAGED = "its source file has damaged planes"
RESUME_SETTING = "its pixel size was decided with another value of convert.on_pixel_size_mismatch"
RESUME_ADOPTED = "the record held no SHA-256; the output has the size and SHA-256 listed by the run manifest"


def written_size_now(row: dict, rec: dict) -> tuple:
    """(written, check): the pixel size in the OME-TIFF as its record holds it, and verify.check_pixel_size of it against the second
    reading in the catalogue row (which holds none for some formats, or when an earlier version wrote it)."""
    try:
        enrich = row.get("enrich")
        enrich = json.loads(enrich) if isinstance(enrich, str) and enrich.strip() else enrich if isinstance(enrich, dict) else {}
        written = rec.get("physical_size_written") or pixel_sizes_written(rec.get("series_info") or {}, enrich)
        vendor = enrich.get("vendor_pixel_size")
        sizes = {f"physical_size_{ax}_um": (written.get(ax) or {}).get("um") for ax in "xyz"}
        return written, check_pixel_size(sizes, vendor, os.path.splitext(str(row["path"]))[1])
    except (KeyError, TypeError, ValueError, AttributeError):
        return {}, None


def pixel_size_wrong(row: dict, rec: dict | None = None) -> str:
    """Why the converted image of this series has another pixel size than its source file states, or "". rec: its conversion record, when
    the caller has read it.

    An earlier version compared the size for fewer formats, or not at all, so an output with the status "ok" can have a wrong one. The
    size in the record of the conversion is compared with the second reading that `catalog` of this version put into the row, with the
    tolerance of the format (verify.check_pixel_size). Nothing is said where one of the two is missing, and where that conversion found
    the difference and the user chose the value of Bio-Formats (convert.on_pixel_size_mismatch: ome). A record that says itself that the size is wrong
    (record_wrong_pixel_size) keeps saying it until the image is made again."""
    if rec is None:
        try:
            with open(lp(record_path(row)), encoding="utf8") as fh:
                rec = json.load(fh)
        except (OSError, ValueError):
            return ""
    recorded = (rec.get("verification") or {}).get("pixel_size_check") or {}
    # "ome" is a choice for this image only where that conversion saw the difference: 1.4.0 wrote the setting into every record, also into
    # those of formats of which it had compared nothing
    chosen = recorded.get("policy") == "ome" and any(a.get("outcome") in ("mismatch", "no_length") for a in (recorded.get("axes") or {}).values())
    told = str(rec.get("status_reason") or RESUME_PIXEL_SIZE) if rec.get("status") == STATUS_WRONG_PIXEL_SIZE else ""
    check = written_size_now(row, rec)[1] if (told or rec.get("status") == "ok") and not chosen else None
    if check is None:
        return told
    # a size in Z that the file does not state is no reason to make an image of one plane again: nothing is measured with it
    planes = (rec.get("series_info") or {}).get("size_z") or 0
    wrong = [f"{ax.upper()} {a['bioformats_um']:.6g} um, " + (f"stated {a['vendor_um']:.6g} um" if a["outcome"] == "mismatch" else a["reason"])
             for ax, a in check["axes"].items() if a["outcome"] == "mismatch" or a["outcome"] == "no_length" and (ax != "z" or planes > 1)]
    if version_of_record(rec) < (1, 4, 0):         # it gave a smaller level of an .ims the size of the full image; 1.4.0 and later can have read the length in the file
        wrong += [f"{ax.upper()} {a['bioformats_um']:.6g} um, by the full image {a['expected_um']:.6g} um" for ax, a in check["axes"].items()
                  if a.get("expected_um") and relative_difference(a["bioformats_um"], a["expected_um"]) > 0.3]
    return f"{RESUME_PIXEL_SIZE}: {', '.join(wrong)}" + (f" ({check['vendor_source']})" if check["vendor_source"] else "") if wrong else told


def size_setting_changed(rec: dict, now: str) -> str:
    """How the pixel size of a converted image would be another one with the present convert.on_pixel_size_mismatch (`now`), or "". rec: its
    conversion record. Only where Bio-Formats and the file disagree does the setting decide anything (known issue 274):
    a difference   `ome` keeps the size of Bio-Formats, `vendor` writes the stated one, and `refuse` accepts neither;
    no length      `ome` keeps the size of Bio-Formats; the other two write none."""
    check = (rec.get("verification") or {}).get("pixel_size_check") or {}
    then, planes = check.get("policy"), (rec.get("series_info") or {}).get("size_z") or 0
    if then not in PIXEL_SIZE_POLICIES or then == now or rec.get("status") != "ok":
        return ""
    axes = [ax.upper() for ax, a in (check.get("axes") or {}).items()
            if a.get("outcome") == "mismatch" or a.get("outcome") == "no_length" and "ome" in (then, now) and (ax != "z" or planes > 1)]
    return f"{RESUME_SETTING}: {then} then, {now} now ({', '.join(axes)})" if axes else ""


def damage_setting_changed(rec: dict, now: str, second_on: bool = True) -> str:
    """Why an image with damaged planes, which was accepted with convert.on_incomplete_source: convert or by an earlier version, is not accepted with the present
    value (`now`) `refuse`, or "" (known issue 609). rec: its conversion record. Made again, it fails: refuse_damaged_planes. Without the second decoder
    (`second_on`) it is left as it was accepted: nothing would find the damage in the new conversion, and it would be "ok"."""
    second = (rec.get("verification") or {}).get("second_decoder") or {}
    if now != "refuse" or not second_on or rec.get("status") != "ok" or not second.get("planes_unreadable") or second.get("passed") is not None:
        return ""
    return f"{RESUME_DAMAGED}: the data of {second['planes_unreadable']} plane(s) cannot be decoded, and convert.on_incomplete_source is refuse now"


def record_wrong_pixel_size(row: dict, why: str) -> None:
    """Writes STATUS_WRONG_PIXEL_SIZE into the conversion record of an image that cannot be made again, because its source file is not there.
    A person or a program that reads the record alone must not find "ok" beside a wrong size. The record as it was is moved to _superseded/;
    nothing else in it changes ("status_before" and "status_reason" are added), and `convert` makes the image again when the source is back."""
    path = record_path(row)
    with open(lp(path), encoding="utf8") as fh:
        rec = json.load(fh)
    if rec.get("status") == STATUS_WRONG_PIXEL_SIZE:
        return
    new = {}
    for k, v in rec.items():
        new[k] = STATUS_WRONG_PIXEL_SIZE if k == "status" else v
        if k == "status":
            new.update(status_before=v, status_reason=why)
    with written_whole(path, []) as tmp:
        with open(tmp, "w", encoding="utf8") as fh:
            json.dump(new, fh, indent=1, default=str)
        move_aside(path)                          # only now: on a full disk the record stays, and the next run names the size, too (known issue 281)


def recorded_bar_size_check(row: dict) -> tuple | None:
    """verify.bar_size_check for this converted series: what its record says of the size in X or, when an earlier version compared nothing,
    what the second reading in the present catalogue says of the size that was written. None when the series is not "ok"."""
    status, rec = recorded_conversion(row)
    if status != "ok":
        return None
    written, now = written_size_now(row, rec)
    check, later = (rec.get("verification") or {}).get("pixel_size_check") or {}, rec.get(COMPARED_LATER) or {}
    recorded = bar_size_check(check, written)
    filled = (written.get("x") or {}).get("source") == "vendor"          # Bio-Formats gave none: `now` is the reading that wrote it
    again = bar_size_check(now, written) if now is not None and not filled else recorded
    # confirmed both times: the words of this version also say how exactly the file fixes the size (known issue 151)
    said = again if recorded[0] in (SIZE_NOT_COMPARED, SIZE_CHECK_NOT_RECORDED) or recorded[0] == again[0] == SIZE_CONFIRMED else recorded
    # the second reading of 1.4.0 could be wrong itself (.ims: UPGRADING, entries 95 and 96): log, tables, pictures and methods text all say so
    if said[0] == SIZE_CONFIRMED and of_an_earlier_catalogue(row):
        return SIZE_NOT_COMPARED, f"{READ_BY_AN_EARLIER_VERSION}: run --steps catalog,convert with the source file. It found: {said[1]}"
    if said is recorded and said[0] in (SIZE_CONFIRMED, SIZE_REPLACED) and later.get("outcome"):          # what this version found when it could read the size
        return later["outcome"], str(later.get("note"))
    if said is recorded and (said[0] == SIZE_CONFIRMED or said[0] == SIZE_REPLACED and again[0] == SIZE_NOT_COMPARED) and not check.get("catalog_version"):
        why = "no second reading in the catalogue" if again is recorded else again[1]
        return SIZE_NOT_COMPARED, f"{READ_BY_AN_EARLIER_VERSION}. The step catalog of this version could not read it: {why}. It found: {said[1]}"
    return said


READ_BY_AN_EARLIER_VERSION = "only version 1.4.0 or earlier read the size a second time, and that reading can be wrong itself"


def of_an_earlier_catalogue(row: dict) -> bool:
    """Whether 1.4.0 or an earlier version wrote this row of catalog_series.csv: since 1.4.1 it says which version did."""
    v = row.get("catalog_version")
    return not (isinstance(v, str) and v.strip())


def step_not_confirmed(row: dict) -> str:
    """Why the distance between the planes of this converted Z stack was not confirmed by the second reading of its file, or "" (known issue 453). The check of
    the pixel size is "ok" as soon as one axis is, and the scale bar uses X alone, so the reason stood in the record only."""
    status, rec = recorded_conversion(row)
    z = (((rec.get("verification") or {}).get("pixel_size_check") or {}).get("axes") or {}).get("z") or {}
    if status != "ok" or int((rec.get("series_info") or {}).get("size_z") or 1) < 2 or z.get("outcome") not in ("not_checked", "no_length"):
        return ""
    um = ((rec.get("physical_size_written") or {}).get("z") or {}).get("um")
    return (f"{um:g} um is written" if um else "none is written") + f"; {z.get('reason') or 'nothing in the file confirms it'}"


def pixel_size_lines(rows: list, setting: str | None = None) -> tuple:
    """(lines, number of images with a wrong size; setting: convert.on_pixel_size_mismatch of this run): the lines of run.log on the pixel size of the converted series `rows`: how many were confirmed
    by a second reading of the file, and the names of those whose size is wrong, or rests on one reading alone. Nobody can see either in the
    picture."""
    found, wrong, own_line, unread = {}, [], set(), set()
    for r in rows:
        got, name = recorded_bar_size_check(r), f"{r['out_folder']}/{r['out_base']}"
        if of_an_earlier_catalogue(r):
            unread.add(name)
        if got:
            found.setdefault(got[0], []).append((name, got[1]))
            if str(r.get("path") or "").lower().endswith(".ims") and ims_not_compared(r):
                own_line.add(name)                 # the line on .ims files says what helps
        elif pixel_size_wrong(r):
            axes = re.findall(r"(?:: |, )([XYZ]) [-+.0-9e]+ um", pixel_size_wrong(r))
            wrong.append(name + (f" ({', '.join(axes)})" if axes else ""))

    def names(of):
        return ", ".join(of[:20]) + (f", and {len(of) - 20} more" if len(of) > 20 else "")

    n = {k: len(v) for k, v in found.items()}
    assumed = sum(NO_UNIT in text for _, text in found.get(SIZE_CONFIRMED, []))
    assumed = f" ({assumed} of them without a unit in the file)" if assumed else ""
    lines = ["convert: pixel size of the " + f"{sum(n.values())} series ok or already done: confirmed by a second reading of the file "
             f"{n.get(SIZE_CONFIRMED, 0)}{assumed}, not compared {n.get(SIZE_NOT_COMPARED, 0) + n.get(SIZE_CHECK_NOT_RECORDED, 0)}, no pixel size "
             f"{n.get(SIZE_NONE, 0)}" + (f", replaced by the stated size {n[SIZE_REPLACED]}" if SIZE_REPLACED in n else "")
             + (f", another size stated {n[SIZE_MISMATCH]}" if SIZE_MISMATCH in n else "")]
    if wrong:
        lines.append(f"WARNING convert: {len(wrong)} image(s) that an earlier version converted have a wrong pixel size, and could not be converted "
                     f"again because their source file is not there or was refused (status {STATUS_WRONG_PIXEL_SIZE}; in brackets the axes): {names(wrong)}. Where X "
                     "is wrong, the scale bar is, too. Put the whole source files back and run all steps again")
    if SIZE_MISMATCH in found:
        lines.append(f"WARNING convert: {n[SIZE_MISMATCH]} image(s) keep the pixel size of Bio-Formats although the file states another one "
                     f"(convert.on_pixel_size_mismatch: ome): {names([x for x, _ in found[SIZE_MISMATCH]])}")
    # such an image is made again, and refused, by `convert` with its source file (jobs.py). Here are those that this could not be done for, or that are still to do
    other = [f"{r['out_folder']}/{r['out_base']} ({why.removeprefix(RESUME_SETTING + ': ')})" for r in rows if setting == "refuse"
             for why in [size_setting_changed(recorded_conversion(r)[1], setting)] if why]
    if other:
        lines.append(f"WARNING convert: {len(other)} image(s) were accepted with another value of convert.on_pixel_size_mismatch, and the present one, refuse, "
                     f"does not accept their size: {names(other)}. Their source file was not there, or convert has not run since the change. Until it runs "
                     "with the source files, do not use their scale bars. To keep the size, set the former value again")
    alone = [x for x in found.get(SIZE_NOT_COMPARED, []) + found.get(SIZE_CHECK_NOT_RECORDED, []) if x[0] not in own_line]
    if alone:
        lines.append(f"WARNING convert: the pixel size of {len(alone)} image(s) could not be confirmed by a second reading of the file with this version, "
                     f"so their scale bars rest on one reading of it, or on what an earlier version compared: {names([x for x, _ in alone])}. Compare a scale bar with the software of the "
                     "microscope before you use it. The reason is in the column pixel_size_x_note of conversion_log.csv (step report)")
    if n_unread := sum(x in unread for x, _ in alone):
        lines.append(f"WARNING convert: for {n_unread} of these {len(alone)} image(s) this version made no second reading, because 1.4.0 or an earlier version wrote the "
                     "catalogue, and it did not read the second size of every file, or read it otherwise. Their pixel sizes can be wrong. Run --steps catalog,convert, then the other "
                     "steps, with the source files in the folders of 'sources': an image with a wrong size is then converted again")
    one = [name for of in found.values() for name, text in of if text.endswith(ONE_UM)]
    if one:
        lines.append(f"WARNING convert: {len(one)} image(s) have {ONE_UM}, before you use a scale bar: {names(one)}")
    for what, advice in ((NO_MICROSCOPE, "The number in the file is damaged or wrong"), (NOT_SQUARE, "This is right for a scan along Z, for example. Otherwise the size of one axis is wrong")):
        odd = [f"{name} {text[text.rindex(what) + len(what) + 1:]}" for of in found.values() for name, text in of if f"; {what}" in text]
        if odd:                                    # both readings take what the file says, so they agree
            lines.append(f"WARNING convert: {len(odd)} image(s) have {what}: {names(odd)}. {advice}: compare with the software of the microscope before you use a scale bar")
    in_x = {name for name, _ in found.get(SIZE_CONFIRMED, [])}      # for the others, a line above or that on .ims files says that nothing is confirmed
    steps = [f"{r['out_folder']}/{r['out_base']} ({why})" for r in rows if r.get("out_tif") and f"{r['out_folder']}/{r['out_base']}" in in_x
             for why in [step_not_confirmed(r)] if why]
    if steps:
        lines.append(f"WARNING convert: the distance between the planes of {len(steps)} Z stack(s) is not confirmed by a second reading of the file: {names(steps)}. "
                     "Compare it with the software of the microscope before you use a depth, a volume or a 3D view")
    bare = [name for of in found.values() for name, text in of if NO_UNIT in text]
    if bare:
        lines.append(f"WARNING convert: the file of {len(bare)} image(s) names no unit for its lengths, and micrometres are assumed. Nothing in the "
                     f"file can confirm it: compare a scale bar with the software of the microscope before you use it: {names(bare)}")
    rough = [name for of in found.values() for name, text in of if any(float(p) > 1 for p in re.findall(r"([\d.]+) % larger", text))]
    if rough:
        lines.append(f"WARNING convert: the file of {len(rough)} image(s) states their pixel size with so few digits that it is not known to 1 %, and a "
                     f"scale bar can be wrong by as much: {names(rough)}. How much is in the column pixel_size_x_note of conversion_log.csv (step report)")
    return lines, len(wrong)


def repeated_plane_lines(rows: list) -> list:
    """The line of run.log that names the images of which some planes hold exactly the picture of an earlier one (verify.repeated_planes), or none.
    Those with the status "ok" only; the records of earlier versions say it, too."""
    again = [f"{r['out_folder']}/{r['out_base']}" for r in rows for status, record in [recorded_conversion(r)]
             if status == "ok" and repeated_planes(record)]
    return [f"WARNING convert: in {len(again)} image(s) some planes hold exactly the picture of an earlier plane: a channel that was recorded at fewer time "
            "points or depths than the others was filled up with copies, the recording repeated a picture, or all pixels have one value: " + ", ".join(again[:20])
            + (f", and {len(again) - 20} more" if len(again) > 20 else "") + ". A copy is no measurement: leave these planes out of curves over time or "
            "depth. Which ones is in the column source_check_note of conversion_log.csv (step report)"] if again else []


def one_second_lines(rows: list) -> list:
    """The line of run.log that names the .ims series whose time points are exactly 1 s apart (known issue 457), or none."""
    from .plane_times import IMS_FILLED, IMS_ONE_SECOND
    named = [f"{r['out_folder']}/{r['out_base']}" for r in rows for status, record in [recorded_conversion(r)]
             if status == "ok" and IMS_ONE_SECOND in str((record.get("enriched") or {}).get(IMS_FILLED))]
    return [f"WARNING convert: the time points of {len(named)} .ims series are {IMS_ONE_SECOND}: " + ", ".join(named[:20])
            + (f", and {len(named) - 20} more" if len(named) > 20 else "") + ". Compare the time axis with your notes before you use a rate"] if named else []


def same_image_lines(rows: list) -> list:
    """The line of run.log that names the images of this run that hold the very same planes, or none (known issue 275). Those with the status "ok" only.

    `catalog` finds copies of a file, also under another name. A program can write the same recording into a new file with another name of the
    image, another time or another identifier; both are then converted, and a person who counts images counts one recording twice. The SHA-256
    of every plane shows it. Left out, as in verify.repeated_planes, are images of one row, whose few pixels can be equal by chance, and images
    whose planes are all equal, as an empty one is."""
    of = {}
    for r in rows:
        status, rec = recorded_conversion(r)
        info, planes = rec.get("series_info") or {}, rec.get("plane_sha256") or []
        if status == "ok" and int(info.get("size_y") or 0) > 1 and planes and (len(set(planes)) > 1 or not only_zeros(rec)):
            key = (tuple(planes), *(info.get(k) for k in ("pixel_type", "size_x", "size_y", "size_z", "size_c", "size_t", "rgb_channel_count")))
            of.setdefault(key, []).append(f"{r['out_folder']}/{r['out_base']}")
    again = [" = ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "") for names in of.values() if len(names) > 1]
    return [f"WARNING convert: {len(again)} group(s) of images hold exactly the same pixels. Their files differ (another name, time or "
            "identifier of the image in the file, two files of one recording, or two images of one file), or duplicates.by_content is false and copies are converted: " + "; ".join(again[:10]) + (f"; and {len(again) - 10} more" if len(again) > 10 else "")
            + ". Count each recording once. To convert one of two files only, name the other in 'exclude_files'"] if again else []


def black_plane_lines(rows: list) -> list:
    """The line of run.log that names the images of which some planes hold nothing but zeros (verify.planes_of_zeros), or none. Those with the
    status "ok" only; the records of earlier versions say it, too."""
    black = [f"{r['out_folder']}/{r['out_base']}" for r in rows for status, record in [recorded_conversion(r)]
             if status == "ok" and (planes_of_zeros(record) or never_recorded(record))]
    return [f"WARNING convert: in {len(black)} image(s) some planes hold nothing but zeros: they were never recorded, as when a recording was stopped, or "
            "nothing was seen there: " + ", ".join(black[:20]) + (f", and {len(black) - 20} more" if len(black) > 20 else "") + ". Look which of the two it is: "
            "leave planes that were never recorded out of measurements; zeros that were recorded are values. Which planes is in the column "
            "source_check_note of conversion_log.csv (step report), for an .ims also in second_decoder_reason"] if black else []


SIZES_COMPARED_SINCE = (1, 4, 1)          # the first version that compares the pixel size with a second reading in every format that allows it


def version_of_record(rec: dict) -> tuple:
    """The version of LmProc that wrote a conversion record, as numbers; () when it names none."""
    return tuple(int(n) for n in re.findall(r"\d+", str((rec.get("versions") or {}).get("lmproc") or ""))[:3])


def note_compared_sizes(rows: list, version: str) -> int:
    """Writes into the conversion record of an image of 1.4.0 or earlier what this version found when it compared the pixel size with the second
    reading in the catalogue: "pixel_size_compared_later". Without it the image counts as one that nothing was compared with as soon as its source
    file is taken away, although an earlier run had confirmed it. Only once, and nothing else in the record changes. Number of records written."""
    n, before = 0, min(SIZES_COMPARED_SINCE, version_of_record({"versions": {"lmproc": version}}))
    for r in rows:
        try:
            with open(lp(record_path(r)), encoding="utf8") as fh:
                rec = json.load(fh)
            if of_an_earlier_catalogue(r) or rec.get("status") != "ok" or version_of_record(rec) >= before or COMPARED_LATER in rec:
                continue
            got = recorded_bar_size_check(r)
            if got and got[0] not in (SIZE_CHECK_NOT_RECORDED, SIZE_NOT_COMPARED):          # nothing was compared: the image goes on being named
                write_json_atomic(record_path(r), {**rec, COMPARED_LATER: dict(lmproc=version, outcome=got[0], note=got[1])}, [], indent=1, default=str)
                n += 1
        except (OSError, ValueError, AttributeError, TypeError):
            continue                               # a record that cannot be read or written: other lines name it
    return n


COMPARED_LATER = "pixel_size_compared_later"      # key of the conversion record: note_compared_sizes


def _of_another_configuration(source: str, sources) -> bool:
    """Whether the source file of an image is in its place and lies in none of the folders of `sources` (known issue 608): two configurations can share an output_root."""
    return bool(sources) and os.path.isfile(lp(source)) and not any(is_under(os.path.realpath(source), os.path.realpath(s)) for s in sources if s)


def outside_the_catalogue(output_root: str, rows: list, no_record: list | None = None, left: list | None = None,
                          sources=(), elsewhere: list | None = None) -> tuple:
    """(not_compared, wrong, moved, unread, interval, without_part): names of converted images that lie in the output folders and that the present catalogue does not hold as a
    series to convert, because their source file is not there any more or the image has another name or folder now. `catalog` reads
    source files only, so nothing in the run compares these images with anything. `not_compared`: an earlier version than
    SIZES_COMPARED_SINCE wrote the record, which says "ok", and no later one compared the size (note_compared_sizes); `wrong`: the record says STATUS_WRONG_PIXEL_SIZE;
    `moved`: the catalogue holds the same image under another name, (earlier name, name now, status of the new image: "ok" only while its OME-TIFF is
    there), whichever version wrote the record (its date was put right, a name was confirmed, the .lif has more images now). The two records show whether it
    is the same recording (_same_recording). The new image is looked for by the place of the source file, and then by the SHA-256 of the files that were used,
    because a file or its folder can be renamed. Without a new image nothing shows it, so the earlier one is in `not_compared` and `interval`, too. An image of
    another recording counts as one whose source file is not in the catalogue. `unread`: like
    `not_compared`, but the source file is in its place and the catalogue has no image of it (an .ims that another release of Bio-Formats had
    read, for example). `interval`: .oif and .oib images of an earlier version, but not those of `moved` with a new image, with another time between
    their time points than their planes give (KNOWN_ISSUES 152), which their OME-TIFF alone shows. `without_part`: images of a later file of a divided
    .czi, which was read without a file that is beside it now, the first one as a rule (not in `not_compared`): (name, whether an image of now was made
    of the same files and more). The image of the whole recording has the name of the first file. It can be missing: not converted yet, or refused because another
    file is not there. rows: the whole catalogue. no_record: a list that receives the names of the images whose conversion record cannot be read. left: one
    that receives the other images with "ok" and no image of now: their source was excluded, deleted or is held (known issue 608)."""
    from .czi_names import parts_not_read
    from .report import STATUS_NOT_RUN, conversion_status

    def place(path, series):
        return re.split(r"[\\/]", str(path))[-1].lower(), int(series)

    def files_of(rec):
        """The SHA-256 of the source files of which an image was made; empty when the record does not hold them all."""
        its = frozenset(map(str, (rec.get("source_used_files_sha256") or {}).values()))
        return its if all(len(sha) == 64 for sha in its) else frozenset()

    @functools.lru_cache(maxsize=None)
    def images_of_now():
        """{(files_of, number in the file): (row, "ok", record)} of the images of the catalogue that are there. Read only when an earlier image needs it."""
        its = {}
        for r in itertools.chain(*now.values()):
            status, rec = conversion_status(r)
            if status == "ok" and files_of(rec):
                its.setdefault((files_of(rec), int(r["series"])), (r, status, rec))
        return its

    @functools.lru_cache(maxsize=None)
    def files_of_now():
        """file_key of each OME-TIFF of the catalogue."""
        return {file_key(r["out_tif"]) for r in rows if isinstance(r.get("out_tif"), str) and r["out_tif"]} - {None}

    def part_of_czi(rec, tif, base):
        """Whether an image was made of files of a divided .czi that are all there, without another one that is there, too."""
        source = str(rec.get("source"))
        used = list(recorded_sources({"out_tif": tif, "out_base": base, "path": source}))
        return bool(used) and all(os.path.isfile(lp(p)) for p in used) and any(True for _ in parts_not_read(source, used))
    now = {}
    for r in rows:
        if r.get("action") == "convert" and isinstance(r.get("out_tif"), str) and r["out_tif"]:
            now.setdefault(place(r["path"], r["series"]), []).append(r)
    known = {path_key(r["out_tif"]) for r in rows if isinstance(r.get("out_tif"), str) and r["out_tif"]}
    names_of_now = {(str(r.get("out_folder")), str(r.get("out_base"))) for r in rows if isinstance(r.get("out_tif"), str) and r["out_tif"]}
    in_small_letters = {}
    for its in names_of_now:
        in_small_letters.setdefault((its[0].casefold(), its[1].casefold()), []).append(its)

    def listed(folder, base):
        """Whether output_root lists an OME-TIFF in these very letters. A disk that does not tell capitals apart opens it in others, too."""
        its = os.path.join(output_root, folder, "tif")
        return folder in os.listdir(lp(output_root)) and base + ".ome.tif" in os.listdir(lp(its))

    def is_of_now(folder, base, tif):
        """Whether an OME-TIFF is that of an image of the catalogue, also when output_root is written in another way than there (a link, a mapped drive), or
        when the disk does not tell capitals apart."""
        if path_key(tif) in known or (folder, base) in names_of_now:
            return True
        key, same = file_key(tif), in_small_letters.get((folder.casefold(), base.casefold()), ())
        if key is None or key in files_of_now():
            return key is not None or bool(same)
        # some network and external disks give each spelling of a path a number of its own
        return any(os.path.exists(lp(os.path.join(output_root, f, "tif", b + ".ome.tif"))) and not listed(f, b) for f, b in same)
    with_images = {path_key(str(r.get("path"))) for r in rows}
    old, wrong, moved, unread, interval, without_part, end = [], [], [], [], [], [], ".conversion.json"
    for folder in sorted(e.name for e in os.scandir(lp(output_root)) if e.is_dir()) if os.path.isdir(lp(output_root)) else []:
        meta = os.path.join(output_root, folder, "meta")
        for name in sorted(n for n in os.listdir(lp(meta)) if n.endswith(end)) if os.path.isdir(lp(meta)) else []:
            base = name[:-len(end)]
            tif = os.path.join(output_root, folder, "tif", base + ".ome.tif")
            if not os.path.exists(lp(tif)) or is_of_now(folder, base, tif):
                continue
            try:
                with open(lp(os.path.join(meta, name)), encoding="utf8") as fh:
                    rec = json.load(fh)
                early = version_of_record(rec) < SIZES_COMPARED_SINCE
                status = rec.get("status")
                same = [(r, *conversion_status(r)) for r in now.get(place(rec.get("source"), rec.get("source_series")), []) if _same_source(rec.get("source"), r)]
                same = [x for x in same if x[1] != "ok" or _same_recording(rec, x[2])]
                same.sort(key=lambda x: (x[1] != "ok", path_key(str(x[0]["path"])) != path_key(str(rec["source"]))))
                if status == "ok" and not (same and same[0][1] == "ok"):
                    renamed = images_of_now().get((files_of(rec), int(rec["source_series"])))
                    same = [renamed] if renamed else same
                renewed = bool(same) and same[0][1] == "ok"
            except (OSError, ValueError, AttributeError, TypeError):
                if no_record is not None:
                    no_record.append(f"{folder}/{base}")
                continue
            if status == STATUS_WRONG_PIXEL_SIZE:
                wrong.append(f"{folder}/{base}")
            elif status == "ok" and not same and str(rec.get("source")).lower().endswith(".czi") and (
                    (in_the_whole := bool(files_of(rec)) and any(files_of(rec) < files for files, _ in images_of_now())) or part_of_czi(rec, tif, base)):
                without_part.append((f"{folder}/{base}", in_the_whole))
            elif status == "ok" and (same or early and COMPARED_LATER not in rec):
                if same:
                    moved.append((f"{folder}/{base}", f"{same[0][0]['out_folder']}/{same[0][0]['out_base']}", same[0][1] or STATUS_NOT_RUN))
                if renewed or not early or COMPARED_LATER in rec:
                    pass
                elif not same and os.path.isfile(lp(str(rec.get("source")))) and path_key(str(rec.get("source"))) not in with_images:
                    unread.append(f"{folder}/{base}")
                else:
                    old.append(f"{folder}/{base}")
            elif status == "ok" and elsewhere is not None and _of_another_configuration(str(rec.get("source")), sources):
                elsewhere.append(f"{folder}/{base}")
            elif status == "ok" and left is not None:
                left.append(f"{folder}/{base}")
            if status == "ok" and early and not renewed and str(rec.get("source")).lower().endswith((".oif", ".oib")) and another_interval_in(tif, rec):
                interval.append(f"{folder}/{base}")
    return old, wrong, moved, unread, interval, without_part


NO_IMAGE_NOW = "no image of it in the catalogue"   # image_now_status of EARLIER_IMAGES
OUTSIDE_SOURCES = "source file is in its place, outside the folders of sources"          # the same column: of another configuration, or taken out of sources
EARLIER_IMAGES = "earlier_images.csv"             # in work_dir: the images of an earlier run that have another folder or name now


def _same_recording(rec: dict, other: dict) -> bool:
    """Whether two conversion records are those of one recording: the source files that were used, or all planes, have the same SHA-256. The name of
    the source file does not show it: Image0001.oib of the next day has the same, also when it replaced the first one. Images of one plane, or of planes that
    are all the same, can be black: they must have the same time of acquisition, too. Without a time, planes of zeros show nothing."""
    files = [sorted(map(str, (x.get("source_used_files_sha256") or {}).values())) for x in (rec, other)]
    planes = [list(map(str, x.get("plane_sha256") or [])) for x in (rec, other)]
    times = [str((x.get("series_info") or {}).get("acquisition_date")) for x in (rec, other)]
    same_files, same_planes = (bool(a) and a == b and all(len(sha) == 64 for sha in a) for a, b in (files, planes))
    return same_files or same_planes and (len(set(planes[0])) > 1 or times[0] == times[1] and (times[0] != "None" or not only_zeros(rec)))


def _holds_only(folder: str, bases) -> bool:
    """Whether every file below an output folder is the OME-TIFF, a record, a picture, a figure or a table that ImProc made of one of the images `bases`;
    earlier ones in _superseded/ count, but no OME-TIFF there or in tif/_failed/: it can be the only one of another recording. A PNG says in its text of which
    OME-TIFF it was made; a figure or table has one of the names of `analyse`; the OME-TIFF has the size that its record states. False when a folder
    cannot be read."""
    from .combine import ALL_SUFFIX, is_product, names_beside
    from .naming import owner_of
    from .render import made_of

    def stop(error):
        raise error

    def ours(of, name, path, names):
        if of in ("tif", "meta"):
            ends = (".ome.tif",) if of == "tif" else (".conversion.json", ".original_metadata.json", ".proj.npz")
            base = next((name[:-len(e)] for e in ends if name.endswith(e)), None)
            if base not in bases or of == "meta":
                return base in bases
            with open(lp(os.path.join(folder, "meta", base + ".conversion.json")), encoding="utf8") as fh:
                return json.load(fh).get("output_bytes") == os.path.getsize(path)
        base = owner_of(name, bases)
        if base is None or of not in ("png", "analysis", "analysis_ALL"):
            return False
        kind, ext = os.path.splitext(name[len(base) + 2:])
        if of == "analysis" and name.endswith("__flim_summary.json"):    # that of `analyse` names the FLIM image; somebody can have put another one there
            with open(lp(path), encoding="utf8") as fh:
                made = json.load(fh)
            own = name[:-len("__flim_summary.json")]                     # a copy under another name is no file of ImProc: it can be the only one of an earlier fit
            return isinstance(made, dict) and not {"image_path", "flim_image"}.isdisjoint(made) and made.get("base", own) == own
        return (made_of(path) == base + ".ome.tif" if of == "png" else name == base + ALL_SUFFIX if of == "analysis_ALL" else
                name == base + "__analysis.json" or ext in (".json", ".csv", ".pdf", ".png") and is_product(kind, names_beside(names, base)))
    try:
        for d, _, names in os.walk(lp(folder), onerror=stop, followlinks=True):
            of, *below = os.path.relpath(d, lp(folder)).split(os.sep)
            plain = [re.sub(r"^\d{8}T\d{6}Z(_\d+)?__", "", n) for n in names] if below == ["_superseded"] else names
            for name in names:
                path = os.path.join(d, name)
                if below == ["_superseded"] and of != "tif":
                    name = re.sub(r"^\d{8}T\d{6}Z(_\d+)?__", "", name)
                elif below:
                    return False
                if not ours(of, name, path, plain):
                    return False
        return True
    except (OSError, ValueError, AttributeError):
        return False


def earlier_images(output_root: str, rows: list, moved: list, converted: bool) -> list:
    """The rows of EARLIER_IMAGES for `moved` of outside_the_catalogue. The last column is True when the earlier folder can be deleted as a whole: each
    image in it is one of `moved` with a new image, it holds no other file (_holds_only), and the catalogue puts no image into it, by whichever path and in
    whichever capitals. An image whose source file is gone, was replaced or was refused can be the only one. converted: False after `catalog` alone, and then
    nothing is True."""
    folders = {os.path.dirname(os.path.dirname(r["out_tif"])) for r in rows if isinstance(r.get("out_tif"), str) and r["out_tif"]}
    used = {of(f) for f in folders for of in (path_key, file_key)} - {None}
    names = {str(r.get("out_folder")).casefold() for r in rows}
    found, delete = {}, {}
    for name, _, status in moved:
        folder, base = name.split("/", 1)
        found.setdefault(folder, {})[base] = status == "ok"
    for folder, bases in found.items():
        path = os.path.join(output_root, folder)
        delete[folder] = converted and all(bases.values()) and not {path_key(path), file_key(path)} & used and folder.casefold() not in names and _holds_only(path, bases)
    return [dict(earlier_image=name, image_now=now, image_now_status=status, earlier_folder_can_be_deleted=delete[name.split("/", 1)[0]])
            for name, now, status in moved]


def outside_the_catalogue_lines(output_root: str, rows: list, converted: bool = True, sources=()) -> tuple:
    """(lines of run.log, number of images with a wrong size, rows of EARLIER_IMAGES) for outside_the_catalogue; converted: see earlier_images. Up to 20
    images are named; of more, the folders are, each with the number of its images, so that the list is complete. Those of `interval` are all named, as at
    the end of `convert`: beside right ones in the same folder nothing else would show which they are."""
    def names(of):
        if len(of) <= 20:
            return ", ".join(of)
        per = {}
        for x in of:
            per[x.split("/", 1)[0]] = per.get(x.split("/", 1)[0], 0) + 1
        return "in the folders " + ", ".join(f"{k} ({n})" for k, n in per.items())

    no_record, left, elsewhere = [], [], []
    old, wrong, moved, unread, interval, without_part = outside_the_catalogue(output_root, rows, no_record, left, sources, elsewhere)
    why = ("the catalogue does not hold them, because their source file is not in the folders of 'sources' or cannot be read, or they have another "
           "name or folder now")
    lines = []
    if wrong:
        lines.append(f"WARNING convert: {len(wrong)} image(s) in the output folders have a wrong pixel size (status "
                     f"{STATUS_WRONG_PIXEL_SIZE}; where X is wrong, the scale bar is, too) and are not converted again: {why}. Put the source files back and run all steps, or "
                     f"delete these images with their pictures: {names(wrong)}")
    if old:
        lines.append(f"WARNING convert: the pixel size of {len(old)} image(s) that an earlier version converted was not compared with anything: "
                     f"{why}. Their pixel sizes and scale bars can be wrong although their records say ok (UPGRADING.md, \"From 1.4.0 to 1.4.1\"). Put "
                     f"the source files back and run all steps, or compare a scale bar with the software of the microscope: {names(old)}")
    if no_record:
        lines.append(f"WARNING convert: the conversion record of {len(no_record)} image(s) in the output folders that the catalogue does not hold cannot be read "
                     "(meta/<name>.conversion.json is damaged, or closed to this user). Nothing says whether they were verified, nor whether their pixel size was "
                     f"compared: do not use them before their source files were converted again: {names(no_record)}")
    if unread:
        lines.append(f"WARNING convert: {len(unread)} image(s) that an earlier version converted were not compared with anything: their source file is "
                     "there, but the catalogue has no image of it. This Bio-Formats cannot read it, or a setting leaves it out: see the columns file_class and "
                     "reason of catalog_files.csv. Their pixels, pixel sizes and scale bars can be wrong although their records say ok, and --force "
                     f"does not make them again. Compare them with the software of the microscope, or delete them with their pictures: {names(unread)}")
    for replaced, what in (True, "The image of the whole recording is there now, under the name of its first file. Use that one, and delete these with their pictures and tables"), (
            False, "There is no image now that holds their planes (not converted yet, or refused: see catalog_files.csv). Do not use them as images of the whole recording, "
                   "and keep them until it is converted"):
        those = [name for name, is_replaced in without_part if is_replaced == replaced]
        if those:
            lines.append(f"WARNING convert: {len(those)} image(s) of .czi files were made by an earlier run without a file of their recording that is there now "
                         f"(known issue 162): planes, scenes or tiles are not in them, or black. {what} (UPGRADING.md, entry 149): {names(those)}")
    if interval:                                  # those that the catalogue holds are named at the end of `convert` (other_times_in_file)
        lines.append(f"WARNING convert: the time between two time points (TimeIncrement) in {len(interval)} .oif or .oib image(s) of an earlier version is not "
                     f"the time that passed, or there is one although the image has one time point (known issue 152). They are not converted again: {why}. "
                     "Put the source files back and run --steps catalog,convert --match \"[.](oif|oib)$\" --force, or take the interval of a time series from "
                     f"the times of its planes (DeltaT) in the same OME-TIFF (UPGRADING.md, entry 92): {', '.join(interval)}")
    if moved:
        without = sum(status != "ok" for _, _, status in moved)
        lines.append(f"WARNING convert: {len(moved)} image(s) that an earlier run converted have another folder or name now, because their date, "
                     "their place, their source file, a name in sessions.csv or a setting is another one than then, or other files were put into their folder "
                     "or taken out of it, or this version reads another date, or none, in a name (UPGRADING.md, entry 419). They are converted under the new name"
                     + (f", but for {without} of them there is no new image yet (not converted by this run, failed or refused), and it can be another recording whose "
                        "file has the same name: keep the earlier one of each"
                        if without else "")
                     + ". The earlier files stay as they are, and no step looks at them any more: use the new ones, and delete the earlier ones with their "
                     f"pictures and tables when you have checked them. {EARLIER_IMAGES} lists them all, and says which have a new image and which folder can be "
                     "deleted as a whole (UPGRADING.md, entry 154; improc verify then names the deleted files as MISSING): "
                     + names([f"{name} -> {now}" for name, now, _ in moved]))
    if left:
        lines.append(f"WARNING convert: {len(left)} image(s) of an earlier run stay in the output folders, and the catalogue has no image of them now: their source file was "
                     "left out (exclude_files, exclude_paths), moved or deleted, or it is held or cannot be read. No step looks at them any more. When the source was left out because "
                     "it is wrong (a wrong pixel size, for example), delete these images with their pictures and tables; when it is missing, they can be the only ones. "
                     f"{EARLIER_IMAGES} lists them all: {names(left)}")
    if elsewhere:
        lines.append(f"convert: {len(elsewhere)} image(s) in the output folders are of source files that are in their place, outside the folders of 'sources': another "
                     "configuration with the same output_root made them, or their folder was taken out of 'sources' since. This run does not look at them. When the folder was taken out "
                     f"because its images are wrong, delete them with their pictures and tables. {EARLIER_IMAGES} lists them: {names(elsewhere)}")
    return lines, len(wrong), earlier_images(output_root, rows, moved + [(name, "", NO_IMAGE_NOW) for name in left] + [(name, "", OUTSIDE_SOURCES) for name in elsewhere], converted)


# what a record says of the independent second decode (verify.second_decoder_check). A series whose second decode
# is "not compared" passes when every other check passes: the second decode exists for the formats of
# verify.SECOND_DECODERS only, and can be switched off. These statuses are counted apart, so that "passed" is not read
# as "compared and equal".
SECOND_DECODE_STATUSES = ("identical", "MISMATCH", "DAMAGED", "not compared")
SECOND_DECODE_NOT_RECORDED = "not recorded"          # a record written before the second decode, or unreadable


def second_decode_status(record) -> str:
    """One of SECOND_DECODE_STATUSES as the conversion record holds it, else SECOND_DECODE_NOT_RECORDED."""
    try:
        status = record["verification"]["second_decoder"]["status"]
    except (KeyError, TypeError):
        return SECOND_DECODE_NOT_RECORDED
    return status if status in SECOND_DECODE_STATUSES else SECOND_DECODE_NOT_RECORDED


def recorded_second_decode(row: dict) -> str:
    """second_decode_status of the conversion record of this series on disk (no record or unreadable: not recorded)."""
    meta_dir = os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "meta")
    try:
        with open(os.path.join(meta_dir, row["out_base"] + ".conversion.json"), encoding="utf8") as fh:
            return second_decode_status(json.load(fh))
    except (OSError, ValueError):
        return SECOND_DECODE_NOT_RECORDED


def second_decode_counts(statuses) -> str:
    """The counts for run.log: 'compared and equal N, not compared N', then 'not recorded N' if there is any."""
    statuses = list(statuses)
    text = (f"compared and equal {statuses.count('identical')}, "
            f"not compared {statuses.count('not compared')}")
    n = statuses.count(SECOND_DECODE_NOT_RECORDED)
    return text + (f", not recorded {n}" if n else "")


LIF_CHECK = "lif_channel_check"                  # key of the conversion record, since after 1.3.1


def lif_not_compared(row: dict) -> bool:
    """True for a series of a .lif that an earlier version (1.3.1 or before) converted with status "ok": it wrote the dye
    names and the excitation wavelengths into the OME-TIFF as Bio-Formats gives them (KNOWN_ISSUES 101)."""
    status, rec = recorded_conversion(row)
    return status == "ok" and LIF_CHECK not in rec


def lif_other_names_shown(row: dict) -> bool:
    """True for a converted series of a .lif whose names, roles and colours in the PNGs, figures and tables too can be those of
    other channels. The catalogue of 1.3.1 or before did not find its image by name (mostly a letter beyond Latin-1) and took the
    names that Bio-Formats gave. In the catalogue of this version, row, they are those of the file, or none. When row is still of
    that catalogue, only the record of a conversion by this version shows the names that were put right."""
    try:
        status, rec = recorded_conversion(row)
        now, then = json.loads(row["channels"]), rec["channels"]
        return (status == "ok" and any("lif-xml-mismatch" in str(c.get("rule")) for c in now)
                and ([c.get("name") or None for c in now] != [c.get("name") or None for c in then]
                     or any(has_the_name_before(x, c, rec.get("enriched")) for c, x in enumerate(then))))
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def another_interval_in(tif: str, info: dict) -> bool:
    """Whether the OME-TIFF of an .oif, .oib or .lif gives another time between its time points than the times of its planes (KNOWN_ISSUES 152). No source
    file is needed. info: the conversion record or, without its series_info, the catalogue row, for the number of time points."""
    import tifffile
    from .plane_times import another_interval
    try:
        with tifffile.TiffFile(lp(tif)) as tf:
            return another_interval(tf.ome_metadata or "<OME/>", int((info.get("series_info") or info).get("size_t") or 1))
    except (OSError, SyntaxError, TypeError, ValueError):
        return False


def other_times_in_file(row: dict) -> bool:
    """True for a converted series that has other times than its source file states, or times that the file does not prove, because an earlier version
    wrote those of Bio-Formats: a time series of an .oir without the pauses between two scans (KNOWN_ISSUES 105), or a .czi with wrong exposure times
    (KNOWN_ISSUES 93, 104), or an .nd2 with an exposure time at another channel (KNOWN_ISSUES 451). False when the source file is not there: nothing can be compared then. Or an .oif, .oib or .lif with another time between
    its time points than the times of its own planes give (KNOWN_ISSUES 152, 567); no source file is needed for that."""
    import struct
    import tifffile
    from .plane_times import czi_exposures, nd2_exposures, nd2_right, oir_times, same, times_in
    status, rec = recorded_conversion(row)
    if str(row["path"]).lower().endswith((".oif", ".oib", ".lif")):
        return status == "ok" and another_interval_in(row["out_tif"], rec if rec.get("series_info") else row)
    czi, nikon = (str(row["path"]).lower().endswith(e) for e in (".czi", ".nd2"))
    files = [row["path"]] if czi or nikon else list(recorded_sources(row)) or [row["path"]]
    n = int((rec.get("series_info") or row).get("size_t") or 0)
    if (status != "ok" or not (czi or nikon or n > 1) or any(k.startswith(("Plane.DeltaT", "Plane.ExposureTime")) for k in rec.get("enriched") or {})
            or not all(map(os.path.exists, files))):
        return False
    try:
        with tifffile.TiffFile(lp(row["out_tif"])) as tf:
            times = times_in(tf.ome_metadata or "<OME/>", "ExposureTime" if czi or nikon else "DeltaT")
        if not times:
            return False
        if nikon:
            try:
                recorded = nd2_exposures(row["path"])
            except ValueError:
                return False
            return bool(nd2_right({c: times.get((0, c, 0)) for c in range(int((rec.get("series_info") or row).get("size_c") or 0))}, recorded))
        try:
            right = czi_exposures(row["path"]) if czi else oir_times(files, n)
        except (TypeError, ValueError, struct.error):                               # the file does not prove its times
            return True
        at = 1 if czi else 2                                                        # the place of C and of T in (z, c, t)
        last = 0.0 if czi else right[-1]
        return any(v is None or k[at] >= len(right) or right[k[at]] is None or not same(v, right[k[at]], last) for k, v in times.items())
    except (OSError, SyntaxError, TypeError, ValueError):                           # the OME-XML is damaged
        return False


def czi_of_other_files(row: dict) -> bool:
    """True for a converted series of a .czi for which Bio-Formats read other files too, or another one instead, because of the names
    (KNOWN_ISSUES 107), and which are no parts of one recording, or are not there now under these names, so that nothing can be compared.
    `convert` takes such an image of 1.3.1 or before as done, because its source file is still the same, or is not there."""
    if recorded_conversion(row)[0] != "ok":
        return False
    from .czi_names import is_czi, other_recording
    path = os.path.normpath(str(row["path"]))
    files = {os.path.normcase(p): (p, sha) for p, (_, sha) in recorded_sources(row).items()}
    own = files.get(os.path.normcase(path), ("", None))[1]
    if not os.path.exists(path):                                       # the file is not there, or has another name now: its record says it
        return any(sha != own and ".czi" in p.lower() for p, sha in files.values())
    now = [p if os.path.exists(p) else path if sha == own else None for p, sha in files.values()]      # an exact copy that is gone
    return any(p is None and ".czi" in q.lower() for p, (q, _) in zip(now, files.values())) or bool(
        other_recording(path, [p for p in now if p and is_czi(p)]))


def czi_of_one_tile(rows: list, of_the_file: list) -> list:
    """Those of `rows`, converted series of one .czi, that hold one tile only of a mosaic (KNOWN_ISSUES 110), or whose rows are displaced because
    a tile is stored in another size than Bio-Formats takes (175), or that hold black planes because the numbers of its planes do not run
    from 0 (195). of_the_file: all rows of this
    .czi in the catalogue, also those that a run with --match-base or --limit leaves out. `convert` takes such images of 1.3.1 or before as
    done, because the source file is still the same. [] when the source file is not there now."""
    from .czi_names import is_czi
    from .czi_tiles import PICTURES, numbered_otherwise, stored_in_another_size, tiles_left_out
    path = os.path.normpath(str(rows[0]["path"]))
    records = {int(r["series"]): rec for r in of_the_file if isinstance(r.get("out_tif"), str)      # not those that `catalog` skips
               for status, rec in [recorded_conversion(r)] if status == "ok"}
    done = [r for r in rows if int(r["series"]) in records and r.get("name") not in PICTURES]
    if not done or not os.path.exists(path):
        return []
    sizes = [(int(i["size_x"]), int(i["size_y"])) for r in of_the_file if r.get("name") not in PICTURES
             for i in [records.get(int(r["series"]), {}).get("series_info") or r]]       # the file can be another one since `catalog`
    used = [p for p, _ in recorded_sources(done[0]).values() if os.path.exists(p) and is_czi(p)]
    first = records.get(0, {}).get("series_info") or next((r for r in of_the_file if int(r["series"]) == 0), {})
    planes = int(first.get("size_z") or 1) * int(first.get("size_t") or 1) * max(1, int(first.get("size_c") or 1) // int(first.get("rgb_channel_count") or 1))
    return done if (tiles_left_out(path, used, sizes) or stored_in_another_size(path, used, planes)
                    or numbered_otherwise(path, used)) else []


def lif_channel_note(rep: dict) -> str:
    """The line for run.log when names or excitation wavelengths that Bio-Formats gave a .lif were not those of the file."""
    now = [str(v).rsplit(" -> ", 1)[-1] for k, v in (rep.get("enriched") or {}).items()
           if k.startswith("Channel[") and k.endswith("(corrected)")]
    if not now or LIF_CHECK not in rep:
        return ""
    reason, out = rep[LIF_CHECK]["reason"], sum(v.startswith("none") for v in now)
    if reason:
        said = f"left out, because the setting in the file does not confirm them ({reason})"
    elif out == len(now):
        said = "left out, because the file states no dye or more than one laser line for the channel"
    else:
        said = "replaced by those that the file states for each channel" + (
            ", or left out where it states no dye or more than one laser line" if out else "")
    return f"channel names or excitation wavelengths of Bio-Formats were {said}; see 'enriched' in its conversion.json"


def ims_not_compared(row: dict) -> bool:
    """True for a series of an .ims whose conversion is "ok" without one of the two checks that need h5py: the second
    decode, and the pixel size against the length that the file states (KNOWN_ISSUES 64, 65). h5py was not installed when
    `catalog` or `convert` ran, or hdf5plugin was not and the file is compressed in a way that needs it (LZ4), or the record
    is of 1.3.1 or before, which had neither check. True also for a series that no second decoder compared, of a version that
    did not switch off the cache of Bio-Formats 8.1.0 or later, which can give zeros (KNOWN_ISSUES 90): 1.4.0 with a Bio-Formats
    of the user's own and second_decoder.enabled: false."""
    status, rec = recorded_conversion(row)
    v = (rec.get("verification") or {}) if status == "ok" else None
    if v is None:
        return False
    size, second = v.get("pixel_size_check") or {}, v.get("second_decoder") or {}
    release = str((rec.get("versions") or {}).get("bioformats") or "8.0.")
    if second.get("passed") is not True and "bioformats_imaris_cache" not in second and not release.startswith("8.0."):
        return True
    why = [second.get("reason"), *(a.get("reason") for a in (size.get("axes") or {}).values())]
    return not size.get("vendor_source") or any(text in str(w) for w in why
                                                for text in ("h5py is not installed", "pip install hdf5plugin"))


def second_decode_not_possible(row: dict, second: dict) -> bool:
    """True when the second reader for the format of a .czi, .lsm, .oib, .oif or .oir was there and switched on, and the series was
    not compared all the same (an attached picture of the label, for example): run.log then has the reason. second:
    verification.second_decoder of its record."""
    ext, why = os.path.splitext(str(row.get("path")))[1].lower(), str(second.get("reason") or "")
    return ext in READERS and second.get("status") == "not compared" and not any(
        x in why for x in ("is not installed", "is too old", "switched off"))


def second_reader_missing(row: dict) -> str:
    """For a series of a .czi, .lsm, .oib, .oif or .oir whose conversion is "ok" and could be compared: why it was not. The package
    that reads the format a second time ("czifile", "oiffile") when it was not installed or too old, "earlier" when a version
    without a second reader for the format converted it; "" for every other series."""
    ext = os.path.splitext(str(row.get("path")))[1].lower()
    if ext not in READERS:
        return ""
    status, rec = recorded_conversion(row)
    second = ((rec.get("verification") or {}).get("second_decoder") or {}) if status == "ok" else None
    if second is None or second.get("status") == "identical":
        return ""
    why = str(second.get("reason") or "")
    if "is not installed" in why or "is too old" in why:
        return READERS[ext].library
    return "earlier" if not second or why.startswith("no second decoder for") else ""


def already_done(row: dict) -> bool:
    """Idempotent re-runs: skip a series whose verified output exists unchanged (resume_state)."""
    return resume_state(row)[0]
