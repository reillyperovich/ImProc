# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.vem.caifz -- open-source reader for the Dragonfly session container (.ORSSession / .ORSObject).

Purpose
    Read a Dragonfly session without Dragonfly:
      * read_caifz_index()         header and XML object index
      * parse_caifz_xml()          XML index -> ElementTree root (with two repairs)
      * index_caifz_records()      locate every binary record without decompressing
      * read_caifz_record()        decode one record to bytes
      * caifz_record_slots(), caifz_objects(), caifz_object_geometry()
                                   which record belongs to which XML element / object
      * read_caifz_channel()       image channel -> (z, y, x) uint8
      * read_caifz_roi_runs()      ROI -> run table (begin, end)
      * read_caifz_multiroi_runs() multi-ROI -> run table (begin, end, label)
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
    bytes  8-11  ASCII format version (four digits; a build number of the writing application)
    bytes 12-19  little-endian uint64: length of the XML index that follows
    bytes 20-..  XML index (object tree, titles, geometry), NUL-padded to the stored length
    then         binary records, back to back, to the last byte of the file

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
    The RecordOffset / DataOffset values in the XML were all 2**64-1 (unset) in the files seen,
    so records can only be located by walking them in order.
    Two other readings were tried and are WRONG; they are recorded so nobody repeats them:
    "record = raw_len + compressed_len + one frame" and "each length-prefixed piece is a whole
    frame" (the latter fails at the first large buffer).

Voxel layout (all decoders)
    linear voxel index = x + nx * (y + ny * z)        (x fastest, z slowest)
    so numpy arrays are returned as (z, y, x). VERIFIED for image channels by neighbour
    correlation against a swapped-axis control, and for labels by controls against the image
    (see emproc.vem.steps.session_read). ASSUMED: objects are axis-aligned and not time series; the
    direction vectors are ignored, rotated objects and TSize > 1 are not handled.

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
class UnsupportedSessionFormat(ValueError):
    """The file is not a CAIFZ session container (for example an older ORSZ container)."""


def describe_magic(head: bytes) -> str:
    """The first bytes of a file as text: printable ASCII kept, every other byte as \\xNN."""
    return "".join(chr(b) if 32 <= b < 127 else f"\\x{b:02x}" for b in head)


def read_caifz_index(path: str | os.PathLike) -> dict:
    """Read the header and XML object index of a session container (layout: module header).

    Returns dict(version, xml_length, file_bytes, xml) with xml as str.
    Raises UnsupportedSessionFormat (a ValueError) if the file does not start with the CAIFZ magic.
    """
    with open(path, "rb") as fh:
        head = fh.read(20)
        if head[:5] != b"CAIFZ":
            kind = ("an ORSZ container (the session format of Dragonfly versions before CAIFZ), which vEmProc does "
                    "not read" if head[:4] == b"ORSZ" else "not a Dragonfly session container that vEmProc can read")
            raise UnsupportedSessionFormat(f"not a CAIFZ container: {path} starts with '{describe_magic(head[:5])}'; "
                                           f"this is {kind}. See docs/emproc/vem/SESSION_FORMAT.md.")
        xml_len = struct.unpack("<Q", head[12:20])[0]
        xml = fh.read(xml_len).decode("utf-8", errors="replace")
    return dict(version=head[8:12].decode("ascii", errors="replace"), xml_length=xml_len,
                file_bytes=os.path.getsize(path), xml=xml)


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
    Raises ValueError (or EOFError when the file ends inside a segment header) if the layout
    described in the module header is violated anywhere, or if the walk does not end exactly at
    the end of the file. A truncated file is therefore detected here.
    Runtime: scales with the number of records and segments; nothing is decompressed.
    """
    idx = read_caifz_index(path)
    file_bytes = idx["file_bytes"]
    pos = 20 + idx["xml_length"]
    records: list[dict] = []
    with open(path, "rb", buffering=1 << 20) as fh:
        while pos < file_bytes:
            fh.seek(pos)
            head = fh.read(8)
            if len(head) < 8:
                raise ValueError(f"file ends inside a record header at byte {pos}")
            total = struct.unpack("<Q", head)[0]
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
                                comp_bytes=sum(n for _o, n in cur.segs), segs=cur.segs, frames=frames))
            pos = cur.pos
    if pos != file_bytes:
        raise ValueError(f"record walk ended at byte {pos}, file has {file_bytes}")
    return records


def read_caifz_record(path: str | os.PathLike, rec: dict) -> bytes:
    """Decode one record (an entry of index_caifz_records) to its raw bytes.

    Each frame is decompressed in one call from its exact compressed extent, so the cost is
    linear in the record size. (Feeding a large frame to a streaming decompressor object and
    asking for the unused tail is far slower and must not be used.) Requires the `zstandard`
    package, imported here so that code which never decodes records does not depend on it.
    """
    import zstandard

    if rec["raw_len"] == 0:
        return b""
    dctx = zstandard.ZstdDecompressor()
    outs = []
    with open(path, "rb") as fh:
        for first_seg, stop_seg, content in rec["frames"]:
            parts = []
            for off, n in rec["segs"][first_seg:stop_seg]:
                fh.seek(off)
                parts.append(fh.read(n))
            data = dctx.decompress(parts[0] if len(parts) == 1 else b"".join(parts))
            if len(data) != content:
                raise ValueError(f"frame decoded to {len(data)} bytes, declared {content}")
            outs.append(data)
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


def caifz_object_geometry(obj: ET.Element) -> dict | None:
    """Voxel grid of an object from its <orientationBox>: n = (nx, ny, nz), spacing in nm, origin in nm.

    The XML stores spacing and total size in metres; n is size / spacing rounded to an integer.
    Returns None if the object has no orientationBox.
    """
    box = obj.find("orientationBox")
    if box is None:
        return None
    spacing = [float(box.attrib[f"direction{i}Spacing"]) for i in range(3)]
    size = [float(box.attrib[f"direction{i}Size"]) for i in range(3)]
    origin = box.find("origin")
    return dict(n=tuple(int(round(s / d)) for s, d in zip(size, spacing)),
                spacing_nm=tuple(d * 1e9 for d in spacing),
                origin_nm=tuple(float(origin.attrib[a]) * 1e9 for a in "xyz") if origin is not None else None)


# --------------------------------------------------------------------------- objects
def caifz_objects(root: ET.Element, records: list[dict]) -> list[dict]:
    """Group the records by the top-level XML object that owns them.

    Returns one dict per top-level object that has at least one record:
        obj    the XML element          cls   its tag, e.g. "CxvChannel"
        guid   32 hex digits            title text of <title> (may be None)
        geom   caifz_object_geometry(obj) or None
        rec    {(slot, k): record_number}; slot is "(self)" for the object's own record,
               otherwise the tag of the child element that owns the record
               ("Entry:<Key>" for <Entry Key="..."> elements).
    Raises ValueError if the number of records differs from the number the XML declares.
    """
    slots = caifz_record_slots(root)
    if len(slots) != len(records):
        raise ValueError(f"{len(records)} records in the file but the XML declares {len(slots)}")
    table: dict[int, dict] = {}
    for i, (obj, el, k) in enumerate(slots):
        entry = table.get(id(obj))
        if entry is None:
            entry = table[id(obj)] = dict(obj=obj, cls=obj.tag, guid=obj.attrib.get("GUID", "")[:32],
                                          title=obj.findtext("title"), geom=caifz_object_geometry(obj), rec={})
        if el is obj:
            slot = "(self)"
        elif el.tag == "Entry" and "Key" in el.attrib:
            slot = "Entry:" + el.attrib["Key"]
        else:
            slot = el.tag
        entry["rec"][(slot, k)] = i
    return list(table.values())


def load_session(path: str | os.PathLike) -> tuple[dict, list[dict], list[dict]]:
    """Convenience: (index, records, objects) of a session in one call.

    Equivalent to read_caifz_index + index_caifz_records + caifz_objects(parse_caifz_xml(...)).
    """
    idx = read_caifz_index(path)
    records = index_caifz_records(path)
    return idx, records, caifz_objects(parse_caifz_xml(idx["xml"]), records)


def is_undo_buffer(entry: dict) -> bool:
    """True if the object is one of Dragonfly's hidden undo buffers (see UNDO_TITLE_PREFIX)."""
    return (entry["title"] or "").startswith(UNDO_TITLE_PREFIX)


def read_caifz_channel(path: str | os.PathLike, records: list[dict], entry: dict) -> np.ndarray:
    """Decode the voxel buffer of a CxvChannel to a (z, y, x) array.

    Only <DataType>0</DataType> has been met and checked (unsigned 8-bit, one byte per voxel);
    any other value raises NotImplementedError because its meaning is UNKNOWN.
    The stored bytes are returned unchanged: <ValueSlope>/<ValueOffset> are NOT applied
    (whether Dragonfly applies them on export is NOT VERIFIED).
    Raises ValueError if the record length differs from nx*ny*nz.
    """
    obj = entry["obj"]
    if obj.findtext("DataType") != "0":
        raise NotImplementedError(f"CxvChannel DataType {obj.findtext('DataType')!r}: layout unknown")
    if obj.findtext("TSize") not in (None, "1"):
        raise NotImplementedError("time series channels (TSize > 1) are not handled")
    nx, ny, nz = entry["geom"]["n"]
    rec = records[entry["rec"][("(self)", 0)]]
    if rec["raw_len"] != nx * ny * nz:
        raise ValueError(f"channel record holds {rec['raw_len']} bytes, grid needs {nx * ny * nz}")
    return np.frombuffer(read_caifz_record(path, rec), dtype=np.uint8).reshape(nz, ny, nx)


def read_caifz_roi_runs(path: str | os.PathLike, records: list[dict], entry: dict) -> tuple[np.ndarray, np.ndarray]:
    """Decode a CxvVolume_ROI to its runs: (begin, end), int64, INCLUSIVE linear voxel indices.

    The object's own record is a flat array of little-endian uint32 pairs (begin, end).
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
    raw = read_caifz_record(path, records[entry["rec"][("(self)", 0)]])
    if len(raw) % 8:
        raise ValueError(f"ROI record length {len(raw)} is not a multiple of 8")
    pairs = np.frombuffer(raw, dtype="<u4").reshape(-1, 2).astype(np.int64)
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
    nodes = nodes[np.argsort(begin[nodes], kind="stable")]
    b, e, lab = begin[nodes], end[nodes], label[nodes]
    nx, ny, nz = entry["geom"]["n"]
    if (np.any(e < b) or np.any(b[1:] <= e[:-1]) or e[-1] >= nx * ny * nz or np.any(lab == 0)
            or not np.array_equal(nxt[nodes][:-1], nodes[1:])):
        raise ValueError("multi-ROI live runs fail the order / overlap / label / next-chain checks")
    if int((e - b + 1).sum()) != total:
        raise ValueError(f"multi-ROI live runs cover {int((e - b + 1).sum())} voxels, TotalLabelSize is {total}")
    return b, e, lab


def read_caifz_label_names(path: str | os.PathLike, records: list[dict], entry: dict) -> dict[int, str]:
    """Class names of a CxvLabeledMultiROI: {label number: name}.

    Read from the scalar slot "ScalarValues_2": one Zstandard frame per label, each
    <u64 LE label number><UTF-16 BIG-endian text, NUL terminated>.
    ASSUMED (not named in the XML): slot 2 is the name slot. Evidence: it is the only
    string-typed slot (type code 9 in DataTypesScalarValues) and its content equals the class
    list stored by the Segmentation Wizard. Returns {} if the slot is absent.
    Raises ValueError when a frame decodes to another length than declared, is shorter than its
    8-byte label number, or repeats a label number (a later name would silently replace an earlier one).
    """
    import zstandard

    key = ("ScalarValues_2", 0)
    if key not in entry["rec"]:
        return {}
    rec = records[entry["rec"][key]]
    names: dict[int, str] = {}
    dctx = zstandard.ZstdDecompressor()
    with open(path, "rb") as fh:
        for first_seg, stop_seg, content in rec["frames"]:
            parts = []
            for off, n in rec["segs"][first_seg:stop_seg]:
                fh.seek(off)
                parts.append(fh.read(n))
            data = dctx.decompress(b"".join(parts))
            if len(data) != content:
                raise ValueError(f"label-name frame decoded to {len(data)} bytes, declared {content}")
            if len(data) < 8:
                raise ValueError(f"label-name frame of {len(data)} bytes is shorter than its 8-byte label number")
            number = int.from_bytes(data[:8], "little")
            if number in names:
                raise ValueError(f"label number {number} occurs twice in the label-name slot "
                                 f"({names[number]!r} and {data[8:].decode('utf-16-be', 'replace').rstrip(chr(0))!r})")
            names[number] = data[8:].decode("utf-16-be").rstrip("\x00")
    return names


def runs_to_volume(begin: np.ndarray, end: np.ndarray, label, shape_zyx: tuple[int, int, int]) -> np.ndarray:
    """Paint disjoint inclusive runs of linear voxel indices into a dense (z, y, x) label array.

    `label` is an array (one value per run) or a scalar (e.g. 1 for a single ROI).
    Because runs never overlap, a difference array followed by a cumulative sum gives the label
    inside each run and 0 elsewhere. Output dtype: uint8 if every label <= 255, else uint16.
    Memory: about 3 bytes per voxel of the grid while running.
    """
    nvox = int(np.prod(shape_zyx))
    lab = np.broadcast_to(np.asarray(label, dtype=np.int64), np.shape(begin))
    top = int(lab.max()) if lab.size else 0
    if top > 32767:
        raise ValueError("labels above 32767 are not supported")
    delta = np.zeros(nvox + 1, dtype=np.int16)
    delta[begin] += lab.astype(np.int16)          # begins are unique (runs are disjoint)
    delta[end + 1] -= lab.astype(np.int16)        # so are the positions just past each run
    np.cumsum(delta, out=delta)
    return delta[:nvox].astype(np.uint8 if top <= 255 else np.uint16).reshape(shape_zyx)
