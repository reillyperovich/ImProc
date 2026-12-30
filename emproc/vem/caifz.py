# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.vem.caifz -- open-source reader for the Dragonfly session containers (.ORSSession / .ORSObject).

Purpose
    Read a Dragonfly session without Dragonfly:
      * read_caifz_index()         header and XML object index
      * parse_caifz_xml()          XML index -> ElementTree root (with two repairs)
      * index_caifz_records()      locate every binary record without decompressing
      * read_caifz_record()        decode one record to bytes
      * caifz_record_slots(), caifz_objects(), caifz_object_geometry()
                                   which record belongs to which XML element / object
      * read_caifz_channel()       image channel -> (z, y, x) uint8, uint16 or float32
      * read_caifz_roi_runs()      ROI -> run table (begin, end)
      * read_caifz_multiroi_runs() multi-ROI -> run table (begin, end, label)
      * label_lists()              the labels of these runs against a second record of the file
      * read_caifz_label_names()   multi-ROI class names
      * runs_to_volume(), merge_touching_runs()   run tables -> dense label volume / canonical runs

How the format is known
    The container layout was reverse-engineered from session files with open-source Python
    only; no vendor documentation was used. Every statement below is tagged VERIFIED (with the
    kind of check that supports it) or ASSUMED. The checks were made on real sessions of format
    versions 1619, 1627 and 2063; they are enforced again on every file by the functions here
    and by the step emproc.vem.steps.session_read, so a file that departs from the layout is
    reported, not silently misread.
    NOT covered: agreement with what Dragonfly itself exports (orientation conventions,
    ValueSlope / ValueOffset). That needs an export made inside Dragonfly; see the step
    emproc.vem.steps.export_compare.

File layout
    bytes  0-7   magic  ASCII "CAIFZ" followed by three NUL bytes
    bytes  5-11  zero bytes, then the ASCII format version (four or five digits, at the end; a build number of the writing application)
    bytes 12-19  little-endian uint64: length of the XML index that follows
    bytes 20-..  XML index (object tree, titles, geometry), NUL-padded to the stored length
    then         binary records, back to back, to the last byte of the file

    Older containers (Dragonfly 2021 and 2022, read since 1.5): "ORSZ" or "ORSD", then a little-endian uint64 with the byte at
    which the XML index begins, the records, and the index up to the end of the file. The index gives the first byte of each
    record (record_slots_by_offset). An ORSZ record is as below, with one whole frame in each segment; an ORSD record is
    <u64 LE length> and the bytes themselves. Everything after that is the same for all three.

Records
    record   = <u64 LE total_raw_len> followed by SEGMENTS until the frames inside them have
               produced total_raw_len bytes. total_raw_len == 0 means the record has no segment.
    segment  = <u64 LE seg_len><seg_len bytes of compressed stream>. A segment is NOT a frame:
               a large buffer is ONE Zstandard frame flushed in pieces of 131,591 bytes
               (the output-buffer size of zstd's streaming compressor); small buffers fit in
               one segment.
    frames   = the concatenated segment bytes of a record are one or more complete Zstandard
               frames (RFC 8878). Every frame declares its content size.
    VERIFIED by index_caifz_records(): walking a file this way consumes it exactly to the last
    byte, yields as many records as the sum of all _dataRecordCount attributes in the XML, and
    every frame ends exactly at a segment end.
    The RecordOffset / DataOffset values in the XML of CAIFZ files were all 2**64-1 (unset) in the files seen,
    so records can only be located by walking them in order.
    Two other readings were tried and are WRONG; they are recorded so nobody repeats them:
    "record = raw_len + compressed_len + one frame" and "each length-prefixed piece is a whole
    frame" (the latter fails at the first large buffer).

Voxel layout (all decoders)
    linear voxel index = x + nx * (y + ny * z)        (x fastest, z slowest)
    so numpy arrays are returned as (z, y, x). VERIFIED for image channels by neighbour
    correlation against a swapped-axis control, and for labels by controls against the image
    (see emproc.vem.steps.session_read). ASSUMED: objects are not time series (TSize > 1 is not handled).
    Direction vectors: voxel sizes, voxel counts and volumes do not depend on them; the slice number of a label frame
    does, so the step `traced` places frames only where the third grid axis is z (geom["z_is_slice"], since 1.4.1; a
    grid turned or mirrored in the image plane keeps its slices).

Voxel size (since 1.4.1)
    <orientationBox> holds it. <VoxelIndexToRCSMatrix> of the same object holds it a second time (length of each column;
    the determinant is the voxel volume). The two agreed within 1e-15 in all 595 objects of 41 public files. An object
    that states two different sizes, a sheared grid, or a size that is zero, negative or missing cannot be used: it is
    named when the session is loaded (voxel_size_lines) and refused when a step needs it (_NoGeometry). An object without
    the matrix is named as not confirmed.

Runtime notes
    Indexing reads only block headers: it scales with the number of records and segments, not
    with the decoded size. Decoding a record costs time and memory linear in its decoded size.

Not a command-line script; import it:  from emproc.vem import caifz
Requires: numpy; zstandard only for the functions that decode records.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import os
import re
import struct
import xml.etree.ElementTree as ET

import numpy as np

ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
CAIFZ_NO_OFFSET = 2 ** 64 - 1
# Dragonfly keeps, for an edited ROI, a hidden object titled "undoROI<GUID of the edited
# object><class name>" that holds the state before the last edit. The prefix is a property of
# the software, not of any dataset.
UNDO_TITLE_PREFIX = "undoROI"

CLASS_CHANNEL = "CxvChannel"
CLASS_ROI = "CxvVolume_ROI"
CLASS_MULTIROI = "CxvLabeledMultiROI"


# --------------------------------------------------------------------------- header and XML index
OLDER_CONTAINERS = {b"ORSZ": "ORSZ", b"ORSD": "ORSD"}        # Dragonfly 2021 to 2022, read since 1.5; module header


class UnsupportedSessionFormat(ValueError):
    """The file is no container of Dragonfly that is read here, or its index cannot be found."""


def _not_text(raw: bytes) -> int:
    """Number of places in raw that are not UTF-8 (a U+FFFD that a title really holds is text)."""
    mark = "\ufffd"
    return raw.decode("utf-8", errors="replace").count(mark) - raw.count(mark.encode())


def describe_magic(head: bytes) -> str:
    """The first bytes of a file as text: printable ASCII kept, every other byte as \\xNN."""
    return "".join(chr(b) if 32 <= b < 127 else f"\\x{b:02x}" for b in head)


def damaged_index(path: str | os.PathLike, idx: dict) -> str:
    """'' or the words for an index (of read_caifz_index) that is not whole text. Dragonfly writes UTF-8 and stores no checksum, neither for the index
    nor for the records, so this is one of the few signs of a damaged copy (known issue 382)."""
    n = idx["bad_text"]
    return "" if not n else (f"{path}: the index holds {n} byte sequence(s) that are no text (UTF-8), shown as '\ufffd': the file is probably a damaged copy. "
                             "Compare its SHA-256 with that of the original")


def read_caifz_index(path: str | os.PathLike) -> dict:
    """Read the header and XML object index of a session container (layout: module header).

    Returns dict(version, xml_length, file_bytes, xml, records, bad_text) with xml as str; records: the first byte of the records and the
    one after the last; bad_text: see damaged_index. version is the number in a CAIFZ header, else the name of the older container.
    Raises UnsupportedSessionFormat (a ValueError) if the file starts with none of the known marks.
    """
    with open(path, "rb") as fh:
        head = fh.read(20)
        older = OLDER_CONTAINERS.get(head[:4])
        if older:
            size, start = os.path.getsize(path), struct.unpack("<Q", head[4:12].ljust(8, b"\0"))[0]
            fh.seek(min(start, size))
            xml = fh.read() if start >= 12 else b""
            if not xml.lstrip().startswith(b"<"):
                raise UnsupportedSessionFormat(f"{path}: the header of this {older} container says that its index begins at byte {start}, and there is none "
                                 f"(the file has {size} bytes): it is incomplete or damaged")
            return dict(version=older, xml_length=len(xml), file_bytes=size, xml=xml.decode("utf-8", errors="replace"), records=(12, start),
                        bad_text=_not_text(xml))
        if head[:5] != b"CAIFZ":
            raise UnsupportedSessionFormat(f"not a CAIFZ container: {path} starts with '{describe_magic(head[:5])}'; this is not a Dragonfly "
                                           "session container that vEmProc can read (CAIFZ, ORSZ, ORSD). See docs/emproc/vem/SESSION_FORMAT.md.")
        xml_len = struct.unpack("<Q", head[12:20])[0]
        raw = fh.read(xml_len)
    xml = raw.decode("utf-8", errors="replace")
    size = os.path.getsize(path)
    return dict(version=build_number(head), xml_length=xml_len, file_bytes=size, xml=xml,
                records=(20 + xml_len, size), bad_text=_not_text(raw))


def build_number(head: bytes) -> str:
    """The number at the end of the first 12 bytes of a CAIFZ file. Newer programs write five digits: up to 1.4.2 12473 was read as 2473 (known issue 498)."""
    return head[5:12].lstrip(b"\0").decode("ascii", errors="replace")


def parse_caifz_xml(xml: str) -> ET.Element:
    """Parse the XML object index returned by read_caifz_index() into an ElementTree root.

    Two repairs are needed before a standard XML parser accepts it:
      * the index is NUL-padded after the closing root tag up to the length stored in the header;
      * some element names contain ':' (a frame identifier appended to the tag name), which is
        not a declared namespace; ':' is replaced by '__' in element names only.
    """
    nul = xml.find("\x00")
    if nul >= 0:
        xml = xml[:nul]
    xml = re.sub(r"<(/?)([A-Za-z_][\w.\-]*(?::[\w.\-]+)+)",
                 lambda m: "<" + m.group(1) + m.group(2).replace(":", "__"), xml)
    return ET.fromstring(xml)


# --------------------------------------------------------------------------- records
class _SegmentCursor:
    """Sequential reader over the compressed stream of one record (a run of segments)."""

    def __init__(self, fh, pos: int, file_bytes: int):
        self.fh, self.pos, self.file_bytes = fh, pos, file_bytes
        self.left = 0                 # unread bytes in the current segment
        self.segs: list[tuple[int, int]] = []   # (offset of segment data, seg_len)

    def _next_segment(self) -> None:
        """Read the <u64 seg_len> at the cursor and enter that segment."""
        self.fh.seek(self.pos)
        head = self.fh.read(8)
        if len(head) < 8:
            raise EOFError(f"file ends inside a segment header at byte {self.pos}")
        n = struct.unpack("<Q", head)[0]
        if n == 0 or self.pos + 8 + n > self.file_bytes:
            raise ValueError(f"implausible segment length {n} at byte {self.pos}")
        self.segs.append((self.pos + 8, n))
        self.pos += 8
        self.left = n

    def read(self, n: int) -> bytes:
        """Return the next n bytes of the stream, crossing segment boundaries as needed."""
        out = b""
        while n:
            if self.left == 0:
                self._next_segment()
            k = min(n, self.left)
            self.fh.seek(self.pos)
            out += self.fh.read(k)
            self.pos += k
            self.left -= k
            n -= k
        return out

    def skip(self, n: int) -> None:
        """Advance n bytes of the stream without reading them."""
        while n:
            if self.left == 0:
                self._next_segment()
            k = min(n, self.left)
            self.pos += k
            self.left -= k
            n -= k


def _walk_zstd_frame(cur: _SegmentCursor) -> int:
    """Step over one Zstandard frame by its block headers (no decompression).

    Returns the content size the frame declares. Layout per RFC 8878: magic, frame header
    descriptor, optional window descriptor / dictionary id / frame content size, then blocks
    with a 3-byte header (bit 0 last-block flag, bits 1-2 type, bits 3-23 size; an RLE block
    stores a single byte), then an optional 4-byte checksum.
    """
    if cur.read(4) != ZSTD_MAGIC:
        raise ValueError(f"expected a Zstandard frame before byte {cur.pos}")
    fhd = cur.read(1)[0]
    fcs_flag, single_segment, has_checksum, dict_flag = fhd >> 6, (fhd >> 5) & 1, (fhd >> 2) & 1, fhd & 3
    if not single_segment:
        cur.skip(1)
    cur.skip((0, 1, 2, 4)[dict_flag])
    fcs_bytes = (1 if single_segment else 0, 2, 4, 8)[fcs_flag]
    if fcs_bytes == 0:
        raise ValueError(f"Zstandard frame before byte {cur.pos} does not declare its content size")
    content = int.from_bytes(cur.read(fcs_bytes), "little") + (256 if fcs_bytes == 2 else 0)
    while True:
        bh = int.from_bytes(cur.read(3), "little")
        last, btype, bsize = bh & 1, (bh >> 1) & 3, bh >> 3
        if btype == 3:
            raise ValueError(f"reserved Zstandard block type before byte {cur.pos}")
        cur.skip(1 if btype == 1 else bsize)
        if last:
            break
    if has_checksum:
        cur.skip(4)
    return content


def index_caifz_records(path: str | os.PathLike) -> list[dict]:
    """Locate every binary record of a CAIFZ file without decompressing anything.

    Returns one dict per record, in file order:
        offset      byte offset of the record's <u64 total_raw_len>
        raw_len     decoded length in bytes
        end         byte offset just past the record
        comp_bytes  compressed bytes (segment payloads only)
        segs        [(data_offset, seg_len), ...]
        frames      [(first_seg, stop_seg, content_size), ...]  (indices into segs)
        stored      True where the bytes are not compressed (ORSD); a record is then one segment and one "frame"
        older       True in an ORSZ or ORSD container
    Raises ValueError (or EOFError when the file ends inside a segment header) if the layout
    described in the module header is violated anywhere, or if the walk does not end exactly at
    the end of the file. A truncated file is therefore detected here.
    Runtime: scales with the number of records and segments; nothing is decompressed.
    """
    idx = read_caifz_index(path)
    pos, file_bytes = idx["records"]                         # file_bytes: where the records end
    stored = idx["version"] == "ORSD"
    records: list[dict] = []
    with open(path, "rb", buffering=1 << 20) as fh:
        while pos < file_bytes:
            fh.seek(pos)
            head = fh.read(8)
            if len(head) < 8:
                raise ValueError(f"file ends inside a record header at byte {pos}")
            total = struct.unpack("<Q", head)[0]
            if stored:
                if pos + 8 + total > file_bytes:
                    raise ValueError(f"record {len(records)} at byte {pos}: {total} bytes, more than the file holds")
                records.append(dict(offset=pos, raw_len=total, end=pos + 8 + total, comp_bytes=total, stored=True, older=True,
                                    segs=[(pos + 8, total)] if total else [], frames=[(0, 1, total)] if total else []))
                pos += 8 + total
                continue
            cur = _SegmentCursor(fh, pos + 8, file_bytes)
            got, frames = 0, []
            while got < total:
                first_seg = len(cur.segs)
                content = _walk_zstd_frame(cur)
                if cur.left != 0:
                    raise ValueError(f"record {len(records)}: a frame ends inside a segment at byte {cur.pos}")
                frames.append((first_seg, len(cur.segs), content))
                got += content
            if got != total:
                raise ValueError(f"record {len(records)} at byte {pos}: frames give {got} bytes, header says {total}")
            records.append(dict(offset=pos, raw_len=total, end=cur.pos,
                                comp_bytes=sum(n for _o, n in cur.segs), segs=cur.segs, frames=frames,
                                older=idx["version"] in OLDER_CONTAINERS.values()))
            pos = cur.pos
    if pos != file_bytes:
        raise ValueError(f"record walk ended at byte {pos}, the records end at {file_bytes}")
    return records


def _frames(path: str | os.PathLike, rec: dict):
    """The decoded frames of one record, in order."""
    if not rec["frames"]:
        return
    if not rec.get("stored"):
        import zstandard
        dctx = zstandard.ZstdDecompressor()
    with open(path, "rb") as fh:
        for first_seg, stop_seg, content in rec["frames"]:
            parts = []
            for off, n in rec["segs"][first_seg:stop_seg]:
                fh.seek(off)
                parts.append(fh.read(n))
            data = parts[0] if len(parts) == 1 else b"".join(parts)
            if not rec.get("stored"):
                data = dctx.decompress(data)
            if len(data) != content:
                raise ValueError(f"frame decoded to {len(data)} bytes, declared {content}")
            yield data


def read_caifz_record(path: str | os.PathLike, rec: dict) -> bytes:
    """Decode one record (an entry of index_caifz_records) to its raw bytes.

    Each frame is decompressed in one call from its exact compressed extent, so the cost is
    linear in the record size. (Feeding a large frame to a streaming decompressor object and
    asking for the unused tail is far slower and must not be used.) Requires the `zstandard`
    package, imported in _frames so that code which never decodes records does not depend on it.
    """
    outs = list(_frames(path, rec))
    out = outs[0] if len(outs) == 1 else b"".join(outs)
    if len(out) != rec["raw_len"]:
        raise ValueError(f"record decoded to {len(out)} bytes, declared {rec['raw_len']}")
    return out


def caifz_record_slots(root: ET.Element) -> list[tuple[ET.Element, ET.Element, int]]:
    """Return, for record number i, the XML element that owns it: (top_level_object, element, k).

    An element with attribute _dataRecordCount="n" owns n consecutive records (k = 0..n-1).
    Records follow the order of the elements' END tags: all records of an element's children
    come before the element's own records.
      VERIFIED, grouping per object: array objects (CxvArrayDouble / UnsignedLong / Float /
        Bool) have record length == <size> * item size under this assignment (checked again on
        every file by emproc.vem.steps.session_read).
      VERIFIED, child before parent: in an image channel that carries key/value entries the
        records are, in order, those of the entries and then the channel's own record, whose
        length is nx*ny*nz bytes. Under start-tag order the channel record would sit on the
        wrong slot.
    """
    slots: list[tuple[ET.Element, ET.Element, int]] = []

    def visit(obj: ET.Element, el: ET.Element) -> None:
        for child in el:
            visit(obj, child)
        n = el.attrib.get("_dataRecordCount")
        if n is not None:
            slots.extend((obj, el, k) for k in range(int(n)))

    for obj in root:
        visit(obj, obj)
    return slots


# Elements and attributes in which an older container names the first byte of a record, and the number k of that record in its owner.
OFFSET_NAMES = {"RecordOffset": 0, "DataOffset": 0, "RecordOffsetLL": 1,
                **{"RecordOffset" + s: k for k, s in enumerate(("P", "L", "R", "N", "PR", "C", "FS"))}}


def record_slots_by_offset(root: ET.Element, records: list[dict]) -> list[tuple[ET.Element, ET.Element, int]]:
    """The same as caifz_record_slots for an ORSZ or ORSD container, whose XML gives the place of each record. Raises ValueError unless
    every record is named exactly once and every named place is the first byte of a record."""
    number = {r["offset"]: i for i, r in enumerate(records)}
    slots: list = [None] * len(records)

    def put(obj, owner, name, text):
        place = int(text)
        if place == CAIFZ_NO_OFFSET:
            return
        i = number.get(place)
        if i is None or slots[i] is not None:
            raise ValueError(f"the XML names byte {place} ({owner.tag}/{name}), where " + ("no record begins" if i is None else
                             f"a record begins that belongs to {slots[i][1].tag} already"))
        slots[i] = (obj, owner, OFFSET_NAMES[name])

    for obj in root:
        for el in obj.iter():
            if el.tag in OFFSET_NAMES:
                continue
            for name, value in [(c.tag, c.text or "") for c in el] + list(el.attrib.items()):
                if name in OFFSET_NAMES and value.strip():
                    put(obj, el, name, value)
    if None in slots:
        raise ValueError(f"{sum(s is None for s in slots)} of {len(records)} records are named nowhere in the XML")
    return slots


VOXEL_SIZE_TOLERANCE = 1e-6          # largest relative difference between the two voxel sizes of one object
VOXEL_SIZE_RANGE_NM = (1e-2, 1e5)    # 0.01 nm to 0.1 mm; a size outside is named in a warning (an image without a scale)
BOX_TOLERANCE = 0.01                 # of a voxel: a box further from a whole number of voxels is named


def _second_voxel_size(obj: ET.Element) -> tuple[np.ndarray, float] | None:
    """(voxel size along the three grid axes, voxel volume) in metres from <VoxelIndexToRCSMatrix>, or None without it."""
    m = obj.find("VoxelIndexToRCSMatrix")
    if m is None:
        return None
    a = np.array([[float(m.attrib[f"r{i}c{j}"]) for j in range(3)] for i in range(3)])
    return np.linalg.norm(a, axis=0), abs(float(np.linalg.det(a)))


def caifz_object_geometry(obj: ET.Element) -> dict | None:
    """Voxel grid of an object from its <orientationBox>: n = (nx, ny, nz), spacing in nm, origin in nm.

    The XML stores spacing and total size in metres; n is size / spacing rounded to an integer. rounded: the box is no whole
    number of voxels, so n is a guess (since 1.5). size_check says whether
    a second value of the file confirms the spacing (ok, not_checked), z_is_slice whether the third grid axis is z, so that
    a z position is a slice number.
    Returns None if the object has no orientationBox. Raises ValueError, with the title of the object, for a voxel size
    that is missing, zero, negative or not a number, and where the two values of the file disagree (module header).
    An object that is no image, ROI or multi-ROI (a visual, for example) is not checked; None if its box has no spacing.
    """
    box = obj.find("orientationBox")
    if box is None:
        return None
    name, voxels = f"{obj.tag} {obj.findtext('title')!r}", obj.tag in (CLASS_CHANNEL, CLASS_ROI, CLASS_MULTIROI)
    try:
        spacing = [float(box.attrib[f"direction{i}Spacing"]) for i in range(3)]
        size = [float(box.attrib[f"direction{i}Size"]) for i in range(3)]
    except (KeyError, ValueError) as err:
        if not voxels:
            return None
        raise ValueError(f"{name}: voxel size or box size missing or not a number ({err})") from None
    if not voxels and not all(np.isfinite(s) and np.isfinite(d) and d != 0 for s, d in zip(size, spacing)):
        return None
    if voxels and not all(np.isfinite(v) and v > 0 for v in spacing + size):
        raise ValueError(f"{name}: voxel size {spacing} m and box size {size} m must be above zero")
    second = _second_voxel_size(obj) if voxels else None
    if second is not None:
        apart = max(float(np.max(np.abs(second[0] / spacing - 1))), abs(second[1] / float(np.prod(spacing)) - 1))
        if not apart <= VOXEL_SIZE_TOLERANCE:
            raise ValueError(f"{name}: the file states two different voxel sizes: orientationBox "
                             f"{[round(v * 1e9, 5) for v in spacing]} nm, VoxelIndexToRCSMatrix "
                             f"{[round(float(v) * 1e9, 5) for v in second[0]]} nm (or its grid is sheared)")
    axes = [tuple(float(a == b) for b in "xyz") if d is None else tuple(float(d.attrib[b]) for b in "xyz")
            for a, d in (("xyz"[i], box.find(f"direction{i}")) for i in range(3))]
    z_is_slice = all(abs(v - w) < 1e-6 for v, w in zip(axes[2], (0.0, 0.0, 1.0)))
    origin = box.find("origin")
    return dict(size_check="not_checked" if second is None else "ok", z_is_slice=z_is_slice, axes=axes,
                n=tuple(int(round(s / d)) for s, d in zip(size, spacing)),
                rounded=max(abs(s / d - round(s / d)) for s, d in zip(size, spacing)) > BOX_TOLERANCE,
                spacing_nm=tuple(d * 1e9 for d in spacing),
                origin_nm=tuple(float(origin.attrib[a]) * 1e9 for a in "xyz") if origin is not None else None)


class _NoGeometry(dict):
    """The geometry of an object whose voxel grid cannot be used: any look-up raises ValueError with the reason. So one bad
    object that no step needs (an empty label image, a hidden undo buffer) does not stop the others."""

    def __init__(self, reason: str):
        super().__init__()
        self.reason = reason

    def __bool__(self):
        return True

    def __getitem__(self, key):
        raise ValueError(self.reason)


def geometry_error(entry: dict) -> str:
    """'' or the reason why the voxel grid of an object cannot be used (an entry of caifz_objects)."""
    return getattr(entry["geom"], "reason", "")


def _geometry_or_reason(obj: ET.Element):
    try:
        geom = caifz_object_geometry(obj)
    except ValueError as err:
        return _NoGeometry(str(err))
    if geom is None and obj.tag in (CLASS_CHANNEL, CLASS_ROI, CLASS_MULTIROI):
        return _NoGeometry(f"{obj.tag} {obj.findtext('title')!r}: no orientationBox, so its voxel grid is not known")
    return geom


# --------------------------------------------------------------------------- objects
def caifz_objects(root: ET.Element, records: list[dict]) -> list[dict]:
    """Group the records by the top-level XML object that owns them.

    Returns one dict per top-level object that has at least one record (and per image, region and
    label image without any, but for the undo buffers of a CAIFZ file):
        obj    the XML element          cls   its tag, e.g. "CxvChannel"
        guid   32 hex digits            title text of <title> (may be None)
        geom   caifz_object_geometry(obj) or None; where that raises, a stand-in that raises the same when it is used
               (geometry_error(entry) gives the reason)
        older  True in an ORSZ or ORSD container
        rec    {(slot, k): record_number}; slot is "(self)" for the object's own record,
               otherwise the tag of the child element that owns the record
               ("Entry:<Key>" for <Entry Key="..."> elements, "LabelScalars/<tag>" for those in LabelScalars).
    Raises ValueError if the number of records differs from the number the XML declares.
    """
    slots = caifz_record_slots(root)
    older = not slots and bool(records)
    if older:
        slots = record_slots_by_offset(root, records)
    if len(slots) != len(records):
        raise ValueError(f"{len(records)} records in the file but the XML declares {len(slots)}")
    table: dict[int, dict] = {}
    # LabelScalars (measures of the labels) and InternalScalars (names, colours) both have elements ScalarValues_<n>.
    measures = {id(el) for obj in root for el in obj.iterfind("LabelScalars/*")}
    for i, (obj, el, k) in enumerate(slots):
        entry = table.get(id(obj))
        if entry is None:
            entry = table[id(obj)] = dict(older=older, obj=obj, cls=obj.tag, guid=obj.attrib.get("GUID", "")[:32],
                                          title=obj.findtext("title"), geom=_geometry_or_reason(obj), rec={})
        if el is obj:
            slot = "(self)"
        elif el.tag == "Entry" and "Key" in el.attrib:
            slot = "Entry:" + el.attrib["Key"]
        else:
            slot = ("LabelScalars/" if id(el) in measures else "") + el.tag
        entry["rec"][(slot, k)] = i
    for obj in root:                                  # an object of which the file holds no data is named all the same; in a CAIFZ file since 1.5, but
        if obj.tag in (CLASS_CHANNEL, CLASS_ROI, CLASS_MULTIROI) and id(obj) not in table:             # for the undo buffers, which are often empty there
            if older or not (obj.findtext("title") or "").startswith(UNDO_TITLE_PREFIX):
                table[id(obj)] = dict(older=older, obj=obj, cls=obj.tag, guid=obj.attrib.get("GUID", "")[:32], title=obj.findtext("title"),
                                      geom=_geometry_or_reason(obj), rec={})
    return list(table.values())


def load_session(path: str | os.PathLike) -> tuple[dict, list[dict], list[dict]]:
    """Convenience: (index, records, objects) of a session in one call.

    Prints a WARNING for an index that is no text (damaged_index). Equivalent to read_caifz_index + index_caifz_records + caifz_objects(parse_caifz_xml(...)).
    """
    idx = read_caifz_index(path)
    if damaged_index(path, idx):
        print(f"WARNING: {damaged_index(path, idx)}")
    records = index_caifz_records(path)
    return idx, records, caifz_objects(parse_caifz_xml(idx["xml"]), records)


def voxel_size_lines(objects: list[dict]) -> list[str]:
    """Lines for the screen: how many voxel sizes a second value of the file confirms; by title those that nothing
    confirms, those outside VOXEL_SIZE_RANGE_NM and those that cannot be used. Since 1.4.1."""
    bad = [r for r in map(geometry_error, objects) if r]
    objects = [o for o in objects if o["geom"] and not geometry_error(o)]
    def names(some):
        return ", ".join(repr(o["title"]) for o in some[:10]) + (f" and {len(some) - 10} more" if len(some) > 10 else "")
    open_ = [o for o in objects if o["geom"]["size_check"] != "ok"]
    odd = [o for o in objects if not all(VOXEL_SIZE_RANGE_NM[0] <= v <= VOXEL_SIZE_RANGE_NM[1] for v in o["geom"]["spacing_nm"])]
    out = [f"voxel size confirmed by a second value of the file: {len(objects) - len(open_)} of {len(objects)} object(s)"]
    if open_:
        out.append(f"WARNING: the voxel size of {len(open_)} object(s) could not be confirmed by a second reading of the "
                   f"file; it is used as stored: {names(open_)}")
    if odd:
        out.append(f"WARNING: the voxel size of {len(odd)} object(s) is not between 0.01 nm and 0.1 mm; check that the "
                   f"image was loaded with its scale: {names(odd)}")
    parts = [o for o in objects if o["geom"]["rounded"]]
    if parts:                                     # up to 1.4.1 the number was rounded without a word (known issue 307)
        out.append(f"WARNING: the box of {len(parts)} object(s) is no whole number of voxels, so their number of columns, rows or slices was "
                   f"rounded, and the voxel size or the box in the file is wrong: {names(parts)}")
    if bad:
        out.append(f"WARNING: {len(bad)} object(s) have no voxel grid that can be used: " + "; ".join(bad[:10])
                   + (f"; and {len(bad) - 10} more" if len(bad) > 10 else ""))
    return out


SAME_SIZE = 1e-3                     # voxel sizes that differ by less, as a fraction, are taken for one


def unequal_size_notes(grids) -> list[str]:
    """One sentence per grid (columns, rows, slices) whose objects do not all have one voxel size (known issue 370). grids: (title, n, spacing
    in nm[, directions of the axes]) of each object; objects of one grid whose axes point in other directions are other scans and are not
    compared. In Dragonfly the scale of an image can be corrected without the regions that were drawn on it, or the reverse: each
    object then agrees with itself, and the volumes follow the size of the object that is measured."""
    of_grid: dict[tuple, list] = {}
    for title, n, spacing, *axes in grids:
        directions = tuple(round(float(v), 3) + 0.0 for axis in (axes[0] if axes else ()) for v in axis)
        sizes = of_grid.setdefault((tuple(int(v) for v in n), directions), [])
        for size, titles in sizes:
            flat = 2 if n[2] == 1 else 3                             # the thickness that a single image was given is no scale of it
            if np.allclose(size[:flat], spacing[:flat], rtol=SAME_SIZE, atol=0):
                titles.append(title)
                break
        else:
            sizes.append((tuple(float(v) for v in spacing), [title]))
    return [f"objects of {n[0]} x {n[1]} x {n[2]} voxels have {len(sizes)} different voxel sizes (x, y, z in nm): "
            + "; ".join(f"{' x '.join(f'{v:.6g}' for v in size)}: " + ", ".join(repr(t) for t in titles[:5])
                        + (f" and {len(titles) - 5} more" if len(titles) > 5 else "") for size, titles in sizes)
            + ". If they show the same volume, only one size can be right" for (n, _directions), sizes in of_grid.items() if len(sizes) > 1]


def unequal_sizes(objects: list[dict]) -> list[str]:
    """unequal_size_notes() of the images, regions and label images of a session, without the undo buffers."""
    return unequal_size_notes((o["title"], o["geom"]["n"], o["geom"]["spacing_nm"], o["geom"]["axes"]) for o in objects
                              if o["cls"] in (CLASS_CHANNEL, CLASS_ROI, CLASS_MULTIROI) and not geometry_error(o) and o["geom"] and not is_undo_buffer(o))


def own_grid_lines(entries: list[dict], objects: list[dict]) -> list[str]:
    """The warning for those of `entries` that do not lie on the grid of an image of the session, for example a region that was cropped in Dragonfly:
    their slices are counted from the first slice of their own grid, and its border is not that of the image (known issue 500)."""
    images = [o["geom"] for o in objects if o["cls"] == CLASS_CHANNEL and o["geom"] and not geometry_error(o) and not is_undo_buffer(o)]

    def on(a, b):
        if tuple(a["n"]) != tuple(b["n"]) or any(abs(p / q - 1) > SAME_SIZE for p, q in zip(a["spacing_nm"], b["spacing_nm"])):
            return False
        return a["origin_nm"] is None or b["origin_nm"] is None or all(
            abs(p - q) < 0.1 * s for p, q, s in zip(a["origin_nm"], b["origin_nm"], b["spacing_nm"]))
    own = list(dict.fromkeys(o["title"] for o in entries if images and o["geom"] and not any(on(o["geom"], i) for i in images)))
    if not own:
        return []
    return [f"WARNING: {len(own)} object(s) lie on a grid of their own, not on that of an image, for example because they were cropped: z_first and z_last count from "
            f"the first slice of that grid, and its border is not the border of the image: {', '.join(map(repr, own[:10]))}"
            + (f" and {len(own) - 10} more" if len(own) > 10 else "")]


def nothing_to_read(classes) -> str:
    """The warning for a file with none of the three classes that this reader decodes, else "" (known issue 422). `classes`: the
    class names of the objects in the file."""
    classes = set(classes)
    if classes & {CLASS_CHANNEL, CLASS_ROI, CLASS_MULTIROI}:
        return ""
    others = sorted(classes)
    return ("the file holds no image, ROI or multi-ROI, the only objects that are read here"
            + (f"; it holds {', '.join(others[:10])}" + (f" and {len(others) - 10} more classes" if len(others) > 10 else "") if others else ""))


def intensity_scales(objects: list[dict]) -> list[str]:
    """One sentence per image whose <ValueSlope> is not 1 or whose <ValueOffset> is not 0 (known issue 376): the reader gives the stored
    values, and the file does not say in which unit the scaled ones are. In the only public images with such a scale that were
    compared with their source (doi 10.5281/zenodo.16927937) the stored values are those of the source."""
    notes = []
    for o in objects:
        if o["cls"] == CLASS_CHANNEL and not is_undo_buffer(o):
            slope, offset = ((o["obj"].findtext(tag) or "").strip() or nothing for tag, nothing in (("ValueSlope", "1"), ("ValueOffset", "0")))
            if (float(slope), float(offset)) != (1.0, 0.0):
                notes.append(f"image {o['title']!r} has an intensity scale in the session (slope {float(slope):.6g}, offset {float(offset):.6g}): it is not "
                             "applied, the values that are read and exported are the stored ones")
    return notes


def beyond_32_bits(geom: dict) -> bool:
    """True for a grid of more than 2**32 voxels, whose later voxels a 32-bit run table cannot name."""
    return int(np.prod(geom["n"], dtype=object)) > 2 ** 32


def large_grid_lines(objects: list[dict]) -> list[str]:
    """The warning for ROIs with 32-bit runs only on a grid of more than 2**32 voxels, by title. Since 1.4.1."""
    some = [o for o in objects if o["cls"] == CLASS_ROI and not geometry_error(o) and not is_undo_buffer(o)
            and beyond_32_bits(o["geom"]) and o["obj"].find("RecordOffsetLL") is None]
    if not some:
        return []
    return [f"WARNING: {len(some)} region(s) on a grid of more than 2^32 voxels hold no second record: voxels after the first 2^32, "
            "if the region had any, are not in the file. Compare their voxel numbers with Dragonfly: "
            + ", ".join(repr(o["title"]) for o in some[:10]) + (f" and {len(some) - 10} more" if len(some) > 10 else "")]


def is_undo_buffer(entry: dict) -> bool:
    """True if the object is one of Dragonfly's hidden undo buffers (see UNDO_TITLE_PREFIX)."""
    return (entry["title"] or "").startswith(UNDO_TITLE_PREFIX)


# <DataType> of a CxvChannel -> how its voxels are stored. 0: by the record length and the images; 2 and 6 (since 1.5): by public files.
# 6 was compared with the source of the image: a slice of "40C filtered (20% input).ORSObject" is, bit for bit, one of 40C_filtered.mrc (32-bit
# float; doi 10.5281/zenodo.16927937), though the object has a ValueSlope of 0.078. 2: the record holds two bytes per voxel in all 56 images seen,
# titles of the same session say "16bit", and only the unsigned reading gives a smooth image and lies in the display window that the file stores
# (doi 10.5281/zenodo.11658230 and 13382997).
CHANNEL_DTYPES = {"0": "<u1", "2": "<u2", "6": "<f4"}


def read_caifz_channel(path: str | os.PathLike, records: list[dict], entry: dict) -> np.ndarray:
    """Decode the voxel buffer of a CxvChannel to a (z, y, x) array.

    <DataType> 0 (unsigned 8-bit), 2 (unsigned 16-bit) and 6 (32-bit float) are read, see CHANNEL_DTYPES;
    any other value raises NotImplementedError because its meaning is UNKNOWN.
    The stored values are returned unchanged: <ValueSlope>/<ValueOffset> are NOT applied
    (whether Dragonfly applies them on export is NOT VERIFIED).
    Raises ValueError if the record length is not that of nx*ny*nz voxels.
    """
    obj = entry["obj"]
    if obj.findtext("DataType") not in CHANNEL_DTYPES:
        raise NotImplementedError(f"CxvChannel DataType {obj.findtext('DataType')!r}: layout unknown")
    dtype = np.dtype(CHANNEL_DTYPES[obj.findtext("DataType")])
    if obj.findtext("TSize") not in (None, "1"):
        raise NotImplementedError("time series channels (TSize > 1) are not handled")
    nx, ny, nz = entry["geom"]["n"]
    rec = records[entry["rec"][("(self)", 0)]]
    if rec["raw_len"] != nx * ny * nz * dtype.itemsize:
        raise ValueError(f"channel record holds {rec['raw_len']} bytes, grid needs {nx * ny * nz * dtype.itemsize}")
    return np.frombuffer(read_caifz_record(path, rec), dtype=dtype).reshape(nz, ny, nx)


def read_caifz_roi_runs(path: str | os.PathLike, records: list[dict], entry: dict) -> tuple[np.ndarray, np.ndarray]:
    """Decode a CxvVolume_ROI to its runs: (begin, end), int64, INCLUSIVE linear voxel indices.

    The object's own record is a flat array of little-endian uint32 pairs (begin, end). On a grid of more than 2**32
    voxels (2048 x 2048 from slice 1025 on) the object can have a second own record, named <RecordOffsetLL> in the XML, with
    the runs that end above 2**32 - 1 as uint64 pairs; where the XML names it and the file holds one record, the ROI is
    refused. Real files also hold ROIs on such grids without that name (4 of 10 in PorosityAll.ORSSession): they are read,
    and large_grid_lines names them. Up to 1.4.0 that record was left out without a word, so such a ROI
    lost voxels. VERIFIED on ROI "5050-matrix" of the public session PorosityAll.ORSSession (doi 10.5281/zenodo.13382997):
    40,986 more runs, sorted, inside the grid, and after the last run of the first record.
    Checked here on every call (ValueError otherwise): length divisible by 8, begin <= end,
    begins strictly increasing, runs do not overlap, all inside the grid.
    Runs that TOUCH (next begin == previous end + 1) are allowed: real files contain ROIs with
    a few runs split exactly at a z-slice boundary, and such a record is correct data (after
    merging touching runs it was voxel-identical to the same class stored in the other
    encoding, a multi-ROI). An earlier version of this reader rejected touching runs; that
    requirement was an over-generalisation from one file and was removed.
    Use merge_touching_runs() when a canonical run list is needed.
    The XML holds no voxel count for a ROI, so there is no stored number to compare with.
    """
    nx, ny, nz = entry["geom"]["n"]
    own = sorted(k for slot, k in entry["rec"] if slot == "(self)")
    if not own and (not entry.get("older") or not any(entry["obj"].find(n) is not None for n in ("RecordOffset", "RecordOffsetLL"))):
        # Nothing is written for an empty region (the state before its first edit, for example). No data can be overlooked by this:
        # caifz_objects has made sure that every record of the file has its owner (by its place, or by the numbers that the index declares).
        # RecordOffset says something in an older container only; in a CAIFZ file it is 2^64 - 1 for every region.
        return np.zeros(0, np.int64), np.zeros(0, np.int64)
    if own != ([0] if entry["obj"].find("RecordOffsetLL") is None else [0, 1]):
        raise ValueError(f"ROI {entry['title']!r} has {len(own)} record(s) of its own: layout unknown")
    parts = []
    for k, item in zip(own, ("<u4", "<u8")):
        raw = read_caifz_record(path, records[entry["rec"][("(self)", k)]])
        pair_bytes = 2 * np.dtype(item).itemsize
        if len(raw) % pair_bytes:
            raise ValueError(f"ROI record length {len(raw)} is not a multiple of {pair_bytes}")
        parts.append(np.frombuffer(raw, dtype=item).reshape(-1, 2).astype(np.int64))
    pairs = np.concatenate(parts)
    begin, end = pairs[:, 0].copy(), pairs[:, 1].copy()
    if begin.size:
        if np.any(end < begin) or np.any(begin[1:] <= end[:-1]) or end[-1] >= nx * ny * nz:
            raise ValueError("ROI runs are not a sorted, disjoint run list inside the grid")
    return begin, end


def merge_touching_runs(begin: np.ndarray, end: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Merge runs that touch (next begin == previous end + 1). Input must be sorted and disjoint.

    Two run lists describe the same voxel set if and only if their merged forms are equal, so
    this is how objects are compared without building dense volumes.
    """
    if begin.size == 0:
        return begin, end
    breaks = np.nonzero(begin[1:] != end[:-1] + 1)[0]
    return np.concatenate([begin[:1], begin[breaks + 1]]), np.concatenate([end[breaks], end[-1:]])


def _u32(path, records, entry, slot, k=0) -> np.ndarray:
    """One record of an object as an int64 array of its little-endian uint32 items."""
    return np.frombuffer(read_caifz_record(path, records[entry["rec"][(slot, k)]]), dtype="<u4").astype(np.int64)


def _long_runs(path, records, entry, begin: np.ndarray, end: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Run limits of the live nodes with those of the records LLBeginInt and LLEndInt put in (see read_caifz_multiroi_runs)."""
    far = begin >= 2 ** 31
    if not np.array_equal(far, end >= 2 ** 31) or not np.array_equal(begin[far], end[far]):
        raise ValueError("multi-ROI runs beyond voxel 2^31 do not name one place in LLBeginInt and LLEndInt")
    if not far.any():
        return begin, end
    if any((s, 0) not in entry["rec"] for s in ("LLBeginInt", "LLEndInt")):
        raise ValueError("multi-ROI runs beyond voxel 2^31 name places in LLBeginInt and LLEndInt, which hold no record")
    long_begin, long_end = (np.frombuffer(read_caifz_record(path, records[entry["rec"][(s, 0)]]), dtype="<u8") for s in ("LLBeginInt", "LLEndInt"))
    place = 2 ** 32 - begin[far]
    if long_begin.size != long_end.size or place.max() >= long_begin.size or max(long_begin.max(), long_end.max()) >= 2 ** 63:
        raise ValueError("multi-ROI runs beyond voxel 2^31 name places that LLBeginInt and LLEndInt do not have")
    begin, end = begin.copy(), end.copy()
    begin[far], end[far] = long_begin[place].astype(np.int64), long_end[place].astype(np.int64)
    return begin, end


def read_caifz_multiroi_runs(path: str | os.PathLike, records: list[dict],
                             entry: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Decode a CxvLabeledMultiROI to its runs: (begin, end, label), sorted by begin.

    begin/end are INCLUSIVE linear voxel indices (int64); label is the class number (>= 1).
    Storage: a node pool for a balanced search tree of runs. Records, in order,
        TreeData k=0..6 = parent, left, right, next, previous (uint32 each), colour (uint8),
                          free stack (uint32)      [named P, L, R, N, PR, C, FS in the XML]
        Labels, BeginInt, EndInt = per-node label and run limits (uint32)
    The pool also contains FREED nodes with stale values, so the flat tables must not be used
    directly (read flat, they double-count and can give more voxels than the grid holds). Live
    nodes are those reachable through left/right from <LabelData><TreeData Root="...">.
    Node 0 is a header and is never live; parent[0] is NOT the root (that reading was tried and
    reaches almost nothing). The meaning of TreeData 5 and 6 is UNKNOWN in detail; neither is
    used.
    A run that reaches voxel 2**31 or beyond lies in two more records, LLBeginInt and LLEndInt (uint64 each, since 1.5): BeginInt and
    EndInt of its node then hold, as a negative signed 32-bit number, minus the place of the run in these records; place 0 is
    never used. Refused in 1.4.1, where 1.4.0 stopped at a check or, on a grid of more than 2**32 voxels, could name wrong slices.
    VERIFIED on three label images of a public session (doi 10.5281/zenodo.13382997), see docs/emproc/vem/SESSION_FORMAT.md, section 7.
    Checked on every call (ValueError otherwise):
        parent[Root] == 0; nodes reached == IntervalCount; begin-sorted live nodes follow the
        `next` chain; live runs do not overlap; no live label is 0; inside the grid; and the
        run lengths sum to the object's TotalLabelSize attribute (Dragonfly's own voxel count).
    """
    obj = entry["obj"]
    tree = obj.find("LabelData/TreeData")
    root_id, n_intervals = int(tree.attrib["Root"]), int(tree.attrib["IntervalCount"])
    total = int(obj.attrib["TotalLabelSize"])
    empty = (np.zeros(0, np.int64),) * 3
    if root_id == 0:
        if n_intervals or total:
            raise ValueError("multi-ROI has no root but declares intervals or labelled voxels")
        return empty
    parent, left, right, nxt = (_u32(path, records, entry, "TreeData", k) for k in range(4))
    label, begin, end = (_u32(path, records, entry, s) for s in ("Labels", "BeginInt", "EndInt"))
    n = parent.size
    if not (left.size == right.size == nxt.size == n and min(label.size, begin.size, end.size) >= n):
        raise ValueError("multi-ROI tree and run tables have inconsistent lengths")
    if not 0 < root_id < n or parent[root_id] != 0:
        raise ValueError(f"multi-ROI root {root_id} is not a node whose parent is 0")
    live = np.zeros(n, dtype=bool)
    frontier, reached = np.array([root_id], dtype=np.int64), 0
    while frontier.size:                         # breadth-first walk, one tree level per pass
        if live[frontier].any():
            raise ValueError("multi-ROI tree revisits a node")
        live[frontier] = True
        reached += frontier.size
        kids = np.concatenate([left[frontier], right[frontier]])
        frontier = kids[kids != 0]
    if int(np.count_nonzero(live)) != reached or reached != n_intervals:
        raise ValueError(f"multi-ROI tree reaches {np.count_nonzero(live)} nodes, XML IntervalCount is {n_intervals}")
    nodes = np.nonzero(live)[0]
    if obj.find("LabelData/LLBeginInt") is not None:
        begin, end = _long_runs(path, records, entry, begin[nodes], end[nodes])
    else:
        begin, end = begin[nodes], end[nodes]
    order = np.argsort(begin, kind="stable")
    nodes, b, e = nodes[order], begin[order], end[order]
    lab = label[nodes]
    nx, ny, nz = entry["geom"]["n"]
    if (np.any(e < b) or np.any(b[1:] <= e[:-1]) or e[-1] >= nx * ny * nz or np.any(lab == 0)
            or not np.array_equal(nxt[nodes][:-1], nodes[1:])):
        raise ValueError("multi-ROI live runs fail the order / overlap / label / next-chain checks")
    if int((e - b + 1).sum()) != total:
        raise ValueError(f"multi-ROI live runs cover {int((e - b + 1).sum())} voxels, TotalLabelSize is {total}")
    return b, e, lab


def label_lists(path: str | os.PathLike, records: list[dict], entry: dict, begin: np.ndarray, label: np.ndarray) -> tuple[int, str] | None:
    """Compare the label of each run (begin, label of read_caifz_multiroi_runs) with the lists that Dragonfly keeps for each label. Since 1.5.
    Returns (runs whose label the lists confirm, '' or what does not fit), or None when the object has no such lists.
    Storage: LabelIntervalsStart[k] = place in LabelIntervals where the list of label k begins (0: none). LabelIntervals (both uint32) holds at a
    place, always odd, the node of a run, and after it the place of the next one (0: end). Places that are not used hold node 0.
    The lists do not enter the decoding, so they test it. VERIFIED on 53 label images in 11 public files (docs/emproc/vem/SESSION_FORMAT.md,
    section 7). Not seen by this test: a wrong begin or end of a run (TotalLabelSize tests their sum)."""
    if ("LabelIntervals", 0) not in entry["rec"] or ("LabelIntervalsStart", 0) not in entry["rec"] or not label.size:
        return None
    start, cells, labels, first = (_u32(path, records, entry, s) for s in ("LabelIntervalsStart", "LabelIntervals", "Labels", "BeginInt"))
    node = cells[1::2]
    after = np.zeros(node.size, np.int64)
    after[:cells[2::2].size] = cells[2::2]
    used = node > 0
    if int(np.count_nonzero(used)) != label.size:
        return 0, f"the lists hold {np.count_nonzero(used)} runs, the tree {label.size}"
    if node.max() >= min(labels.size, first.size):
        return 0, "the lists name a node that does not exist"
    if entry["obj"].find("LabelData/LLBeginInt") is None and not np.array_equal(np.sort(first[node[used]]), begin):
        return 0, "the lists name other runs than the tree"
    of = labels[node].astype(np.int64)                      # label of the run at each place
    heads = np.flatnonzero(start[1:]) + 1
    entry_at, linked = start[heads].astype(np.int64), np.flatnonzero(used & (after > 0))
    if np.any(after[linked] % 2 == 0) or np.any(entry_at % 2 == 0) or max(after.max(), entry_at.max(initial=0)) // 2 >= node.size:
        return 0, "a list points to a place that holds no run"
    said = np.zeros(node.size, np.int64)                    # label by the lists: of the first run by the start, of the others by the run before
    said[after[linked] // 2] = of[linked]
    said[entry_at // 2] = heads
    good = int(np.count_nonzero(used & (said == of)))
    return good, "" if good == label.size else f"{label.size - good} run(s) have another label in the lists, or are in none"


def read_caifz_label_names(path: str | os.PathLike, records: list[dict], entry: dict) -> dict[int, str]:
    """Class names of a CxvLabeledMultiROI: {label number: name}.

    Read from the scalar slot "ScalarValues_2" of InternalScalars: one Zstandard frame per label, each
    <u64 LE label number><UTF-16 BIG-endian text, NUL terminated>. In the older containers these entries follow one another
    (an ORSZ file has the number and the text in two frames). Dragonfly 2021 wrote "InternalScalarValues_2": the texts alone,
    from label 0 on, "" for a label without a name.
    ASSUMED (not named in the XML): slot 2 is the name slot. Evidence: it is the only
    string-typed slot (type code 9 in DataTypesScalarValues) and its content equals the class
    list stored by the Segmentation Wizard. Returns {} if the slot is absent.
    Raises ValueError when a frame decodes to another length than declared, is shorter than its
    8-byte label number, or repeats a label number (a later name would silently replace an earlier one).
    """
    key = next((k for k in (("ScalarValues_2", 0), ("InternalScalarValues_2", 0)) if k in entry["rec"]), None)
    if key is None:
        return {}
    rec = records[entry["rec"][key]]
    names: dict[int, str] = {}
    if key[0] == "InternalScalarValues_2":
        texts = read_caifz_record(path, rec).decode("utf-16-be").split("\x00")
        size = int(entry["obj"].findtext("InternalScalarValues_2/size") or 0)
        if texts.pop() or len(texts) != size:
            raise ValueError(f"the slot with the names of the labels holds {len(texts)} texts, the XML says {size}")
        return {number: text for number, text in enumerate(texts) if text}
    for data in (_name_entries(read_caifz_record(path, rec)) if rec.get("older") else _frames(path, rec)):
        if len(data) < 8:
            raise ValueError(f"label-name frame of {len(data)} bytes is shorter than its 8-byte label number")
        number = int.from_bytes(data[:8], "little")
        if number in names:
            raise ValueError(f"label number {number} occurs twice in the label-name slot "
                             f"({names[number]!r} and {data[8:].decode('utf-16-be', 'replace').rstrip(chr(0))!r})")
        names[number] = data[8:].decode("utf-16-be").rstrip("\x00")
    return names


def _name_entries(data: bytes):
    """The entries <u64 label number><UTF-16 text, NUL> that follow one another in the name record of an older container."""
    at = 0
    while at < len(data):
        stop = at + 8
        while data[stop:stop + 2] not in (b"\0\0", b""):
            stop += 2
        if stop >= len(data):
            raise ValueError(f"the names of the labels end in the middle of an entry, at byte {at} of {len(data)}")
        yield data[at:stop + 2]
        at = stop + 2


def stored_label_volumes(path: str | os.PathLike, records: list[dict], entry: dict) -> np.ndarray | None:
    """The volumes of the labels of a CxvLabeledMultiROI that the session stores in LabelScalars (measured by Dragonfly or a plugin of it), in m3 (position = label number,
    0 unused), or None when there is no measure "volume" in cubic metres, without a slope or an offset.
    VERIFIED on 9,297 labels of doi 10.5281/zenodo.13490759 (two label images): each equals the number of its voxels times the voxel volume."""
    stored = entry["obj"].find("LabelScalars")
    names = [] if stored is None else [e.attrib.get("Value", "").strip().lower() for e in stored.iterfind("DescriptionScalarValues/Entry")]
    if names.count("volume") != 1:
        return None
    k = names.index("volume")
    unit = stored.find(f"ScalarValuesDimensionUnit_{k}")

    def doubles(tag):
        slot = entry["rec"].get((f"LabelScalars/{tag}", 0))
        return None if slot is None else np.frombuffer(read_caifz_record(path, records[slot]), "<f8")
    if unit is None or unit.findtext("registrationKey") != "CANONICAL_DIMENSION_METER_VOLUME" or unit.attrib.get("dimensionConversionFactor") != "1":
        return None
    for tag, nothing in (("SlopeScalarValues", 1.0), ("OffsetScalarValues", 0.0)):
        numbers = doubles(tag)
        if numbers is None or len(numbers) <= k or numbers[k] != nothing:
            return None
    return doubles(f"ScalarValues_{k}")


def voxels_per_label(labels: np.ndarray, lengths: np.ndarray, stored: np.ndarray) -> np.ndarray:
    """The number of voxels of each label from the labels and lengths of its runs, for compare_label_volumes. Position = label number up to the
    last one that `stored` has; larger numbers follow without gaps, so that one very large number needs no memory of its size."""
    labels, n = np.asarray(labels, dtype=np.int64), len(stored)
    beyond = labels >= n
    if beyond.any():
        labels = labels.copy()
        labels[beyond] = n + np.unique(labels[beyond], return_inverse=True)[1]
    return np.bincount(labels, weights=lengths, minlength=1)


CHANGED_LABELS = "the others differ: the labels were changed after they had been measured, or they are read wrongly"
ONE_FACTOR = (", or the voxel size was another one (the stored volumes are {:.6g} times these by the median)")


def compare_label_volumes(stored: np.ndarray, voxels: np.ndarray, spacing_nm) -> tuple[str, int, int, float]:
    """Compare the volumes that the session stores with those of the decoded voxels. voxels: their number per label, from 0 on.
    Returns (verdict, equal labels, labels, factor); the factor is the median of stored / decoded. Verdicts:
        "equal"    every label has its stored volume, within 1e-6;
        "scaled"   nine labels in ten, of at least two sizes, differ by one and the same factor: the image had another voxel size when
                   it was measured, or the voxel size is read wrongly;
        "changed"  anything else: the labels were changed after they had been measured, or they are read wrongly."""
    n = max(len(stored), len(voxels))
    a, m = np.zeros(n), np.zeros(n)
    a[:len(stored)], m[:len(voxels)] = stored, voxels
    m *= float(np.prod(spacing_nm)) * 1e-27
    a, m = a[1:], m[1:]
    used = (a != 0) | (m != 0)
    a, m = a[used], m[used]
    equal = int(np.count_nonzero(np.abs(a - m) <= 1e-6 * m))
    both = (a > 0) & (m > 0)
    ratio = a[both] / m[both]
    factor = float(np.median(ratio)) if ratio.size else float("nan")
    if equal == a.size:
        return "equal", equal, int(a.size), factor
    alike = np.abs(ratio - factor) <= 1e-6 * factor
    scaled = abs(factor - 1) > 1e-6 and np.count_nonzero(alike) >= 0.9 * a.size and np.unique(m[both][alike]).size > 1
    return "scaled" if scaled else "changed", equal, int(a.size), factor


def voxel_box(begin, end, grid) -> tuple[np.ndarray, np.ndarray]:
    """The smallest and the largest x, y and z that inclusive runs of linear indices reach (a run can go on in the next row or
    slice)."""
    nx, ny, _nz = (int(v) for v in grid)
    row0, row1 = begin // nx, end // nx
    x0, x1 = np.where(row1 > row0, 0, begin % nx), np.where(row1 > row0, nx - 1, end % nx)
    y0, y1 = np.where(row1 // ny > row0 // ny, 0, row0 % ny), np.where(row1 // ny > row0 // ny, ny - 1, row1 % ny)
    return (np.array([x0.min(), y0.min(), (row0 // ny).min()], float), np.array([x1.max(), y1.max(), (row1 // ny).max()], float))


def runs_in_box(begin: np.ndarray, end: np.ndarray, grid) -> tuple[np.ndarray, tuple[int, int, int]]:
    """(volume, (z, y, x) of its first voxel): the voxels of inclusive runs as a (z, y, x) array of True and False that is only as large
    as the box around them. A small object in a grid of 1e9 voxels then needs neither the memory nor the time of the grid (since 1.5)."""
    if not len(begin):
        return np.zeros((0, 0, 0), dtype=bool), (0, 0, 0)
    first, last = (corner.astype(np.int64) for corner in voxel_box(begin, end, grid))
    nx, ny, _nz = (int(v) for v in grid)
    bx, by, bz = (int(v) for v in last - first + 1)

    def inside(i):
        # A run that goes on in the next row (slice) makes the box as wide (high) as the grid, so its ends stay one run in the box.
        return ((i // (nx * ny) - first[2]) * by + i // nx % ny - first[1]) * bx + i % nx - first[0]
    return runs_to_volume(inside(begin), inside(end), 1, (bz, by, bx)).astype(bool), (int(first[2]), int(first[1]), int(first[0]))


def runs_to_volume(begin: np.ndarray, end: np.ndarray, label, shape_zyx: tuple[int, int, int]) -> np.ndarray:
    """Paint disjoint inclusive runs of linear voxel indices into a dense (z, y, x) label array.

    `label` is an array (one value per run) or a scalar (e.g. 1 for a single ROI).
    Because runs never overlap, a difference array followed by a cumulative sum gives the label
    inside each run and 0 elsewhere. Output dtype: uint8 if every label <= 255, uint16 up to 65535, else
    uint32. Labels above 32767 were refused up to 1.4.2 (known issue 373).
    Memory: about 3 bytes per voxel of the grid while running, 8 with a label above 32767.
    """
    nvox = int(np.prod(shape_zyx))
    lab = np.broadcast_to(np.asarray(label, dtype=np.int64), np.shape(begin))
    top = int(lab.max()) if lab.size else 0
    if top > np.iinfo(np.int32).max:
        raise ValueError(f"label {top} is not supported: the largest one is {np.iinfo(np.int32).max}")
    kind = np.int16 if top <= 32767 else np.int32
    delta = np.zeros(nvox + 1, dtype=kind)
    delta[begin] += lab.astype(kind)              # begins are unique (runs are disjoint)
    delta[end + 1] -= lab.astype(kind)            # so are the positions just past each run
    np.cumsum(delta, out=delta)
    return delta[:nvox].astype(np.uint8 if top <= 255 else np.uint16 if top <= 65535 else np.uint32).reshape(shape_zyx)
