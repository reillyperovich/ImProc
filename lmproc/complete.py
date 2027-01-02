# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Is a source file complete? A check of the file itself, without Bio-Formats and without Java (after 1.3.0).

Purpose
    Bio-Formats can return zeros for the bytes that a file does not hold, instead of an error. `convert` compares its
    OME-TIFF with that reading, so a source file that was cut short (a copy or a download that stopped) was converted
    with status "ok" and wrong planes (KNOWN_ISSUES 54). This module asks the file itself, before it is converted.

What is checked
    1. The numbers that the file holds about itself (function CHECKS[extension]): where its last data end, against
       the size of the file, and whether a block stands where the file says that one stands.
         .lif   the chain of blocks: each block gives its own length and that of its pixel data; and that every memory
                block with pixel data that the XML text names is there. What follows the last of them does not count:
                some .lif files are filled with zeros up to a multiple of 4096;
         .lsm   the chain of image file directories, and the offset and length of every strip or tile; of a
                compressed strip (LZW, Deflate) only that it begins inside the file and not with zeros: a file cut
                inside its last compressed strip is NOT found; and, since 1.4.2, that a file whose pixels are not compressed did
                not lose some of them: the 48 bytes with which ZEN ends many files begin where the pixels end;
         .czi   the positions of the subblock directory and of the metadata in the file header, the position of every
                subblock in the directory, and the lengths of those that stand last in the file; since 1.4.2 the positions of
                its attachments, which stand behind the last pixels in most files and are moved when bytes are lost before them; since 1.4.1 also whether
                the other files of a recording that was divided into several are there (lmproc/czi_names.py, missing_parts), and
                the same check of each of them: Bio-Formats fills one image from all, so the worst result stands for each file;
         .nd2   the signature and the position of the chunk map (the index) in the last 40 bytes; without them, the
                chain of chunks from the first byte to the index or to the last byte; an .nd2 that is a TIFF file as .lsm;
         .ims   an Imaris file is an HDF5 file: its head (the superblock) gives the position where the data of the
                file end;
         .oir   the size of the file and the position of its block index, which its head gives (since 1.4.1), for the file
                and, after 1.4.2, for each of the files in which a long recording goes on (name_00001, name_00002 ...,
                without an extension); "warning" says when the numbers of these have a gap. The head of a file that the program did
                not finish gives no numbers: its blocks are followed instead, and the file is "not closed";
         .vsi   for every .ets file with its pixels: the table of its tiles, their offsets and lengths. The folders of
                the image stacks that hold no .ets file are counted: with none at all the .vsi is "not checked", and
                when some have one, "warning" says how many have not (the outcome stays that of the .ets files). Since
                1.4.1 the list of images in the .vsi itself is read (lmproc/vsi_pixel_size.py): when the folder of one
                of them is missing, or the folders are others than the list names, the outcome is "incomplete", because
                Bio-Formats then gives images the size and the pixel size of others, without an error. So it is when there
                is no .ets file and the .vsi holds several pictures in itself that Bio-Formats would mix up or leave out;
         .oib   since 1.5.0: the allocation table of the compound file, which names every sector that is in use;
         .oif   since 1.5.0, whether its text ends inside a line or before the section that names the planes; since 1.4.1, every .tif file of its folder <name>.oif.files as .lsm: Bio-Formats fills what such a file lacks
                with zeros, without an error. A .tif that is missing altogether is refused by Bio-Formats.
       A file that is shorter than its own numbers say, or that has no block where it names one, is "incomplete". An
       .nd2 whose chunks are all whole but that has no index is "not closed", as long as the chunk with the width, the
       height and the channels of its images (ImageAttributesLV) is there: the recording program did not finish it
       (tried: Bio-Formats gave every image of such a file), and nothing in it says whether images are missing.
    2. The bytes at the end of the file, for every format: a long run of zeros (ZERO_RUN bytes or more) is what a copy
       leaves that reserved the whole size and then stopped. The outcome is then "ends in zeros", with a warning,
       and never "incomplete", because a complete file can end with black pixels and nothing in the file tells the
       two apart. Zeros behind everything that check 1 read, such as the empty places that a .czi keeps for
       attachments, do not count.

What is not checked
    Damage in the middle of a file, and pixel values. The second decode of `convert` (after 1.4.2, lmproc/second_decode.py)
    names planes and rows that an .oib, .oif or .oir does not hold. The text of an .oif that was cut exactly between two lines.
    A structure that this module does not know gives "not checked", never "incomplete": an unknown file is not refused.

Result (check)
    {"outcome": "complete" | "ends in zeros" | "not closed" | "incomplete" | "not checked", "reason": text (of
     check 1), "missing_bytes": int or None, "zero_bytes_at_end": int, "warning": text or ""}
    For an .oif and a .vsi, whose pixels lie in other files, the text begins with the name of the file that it is about, and says how many
    others have the same outcome.
    Only "incomplete" is refused. TO_LOOK_AT are the outcomes with which a series is converted and gets the status
    "ok" although planes can be missing; the log, the tables and the summary name them.

Inputs, outputs, dependencies
    Reads a few small parts of the file and writes nothing. Python standard library only.

Layouts
    .lif, .czi (ZISRAW), .nd2 (chunk map) and .ets as read by liffile, czifile, nd2 and Bio-Formats; TIFF 6.0 for .lsm;
    the HDF5 File Format Specification, version 3.0, section II.A (superblock) for .ims. The head of an .oir is not
    described in public: the numbers used here agree in 251 of 252 public files; the other one was not closed.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import functools
import os
import re
import struct

from .czi_names import missing_parts
from .vsi_pixel_size import ANOTHER_COPY, stacks_fault

ZERO_RUN = 4096                       # bytes: a run of zeros at the end of a file from which on it is reported
ZERO_LIMIT = 64 * 2 ** 20             # bytes: the run is counted up to here
LSM_END = 48, b"\x2c\0\0\0\xffRAW"  # .lsm: the length and the first bytes of what stands behind the pixels of many files (13 of 20 public ones)
LAST_BLOCKS = 32                      # .czi: subblocks at the end of the file whose own header is read
ZERO_START = 16                       # .lsm: a compressed strip that begins with this many zero bytes was not filled
ZERO_START_IN = (5, 8, 32946)         # ... for these TIFF compressions (LZW, Deflate)
MOST_CHUNKS = 200_000                 # .nd2 without an index at its end: chunks followed before the check gives up

MEMORY = re.compile(r"<Memory\b[^>]*>")                       # .lif: <Memory Size="..." MemoryBlockID="MemBlock_..."/>
ATTRIBUTE = re.compile(r'(\w+)="([^"]*)"')

COMPLETE, INCOMPLETE, NOT_CHECKED = "complete", "incomplete", "not checked"
ENDS_IN_ZEROS, NOT_CLOSED = TO_LOOK_AT = "ends in zeros", "not closed"


class Incomplete(Exception):
    """The file does not hold what it says it holds. missing: bytes past its end, None when not known."""

    def __init__(self, reason: str, missing: int | None = None):
        super().__init__(reason)
        self.missing = missing


class NotClosed(Exception):
    """Every part of the file is whole, but the program that recorded it did not finish it."""


class Unknown(Exception):
    """A structure that this module does not know: the file is not checked."""


def _read(f, at: int, n: int, size: int, what: str) -> bytes:
    """n bytes at position `at`; Incomplete when the file ends before."""
    if at < 0:
        raise Unknown(f"{what}: position {at}")
    if at + n > size:
        raise Incomplete(f"{what} should stand at byte {at:,}, the file has {size:,} bytes", at + n - size)
    f.seek(at)
    b = f.read(n)
    if len(b) != n:
        raise Unknown(f"{what}: {len(b)} of {n} bytes could be read")
    return b


def check_lif(f, size: int) -> tuple:
    """Leica .lif: blocks from the first byte to the last. Each block: int32 0x70, int32 length, then that many bytes
    (0x2A ...). The first holds the XML text; each of the others is a memory block: 0x2A, the length of its pixel data
    (int64, in old files int32), 0x2A, int32 number of characters, name; the pixel data follow the block. The XML
    text names the memory blocks with their sizes, so a file that ends between two blocks is found too, and bytes
    behind the last block are nothing that is missing: some files are filled with zeros up to a multiple of 4096."""
    if size == 0:
        raise Incomplete("the file is empty")
    tag, length = struct.unpack("<ii", _read(f, 0, 8, size, "block 1"))
    if tag != 0x70 or length < 1 or _read(f, 8, 1, size, "block 1") != b"\x2a":
        raise Unknown("the first block is not that of a .lif file")
    at = 8 + length
    if at > size:
        raise Incomplete("the file ends inside its XML text", at - size)
    named = {}                                    # memory blocks with pixel data that the XML text names: size
    for tag in MEMORY.findall(_read(f, 8, length, size, "block 1")[5:].decode("utf-16-le", "replace")):
        a = dict(ATTRIBUTE.findall(tag))
        if a.get("Size", "").isdigit() and int(a["Size"]) and a.get("MemoryBlockID"):
            named[a["MemoryBlockID"]] = int(a["Size"])

    n, names, other = 1, set(), ""                # other: what stands where one more block could begin
    while at < size:
        what = f"block {n + 1}"
        if size - at < 8:
            other = f"the file ends inside the head of {what}"
            break
        tag, length = struct.unpack("<ii", _read(f, at, 8, size, what))
        if tag != 0x70 or length < 1:
            other = f"no block stands at byte {at:,}, where {what} should begin"
            break
        b = _read(f, at + 8, length, size, what)
        if b[0] != 0x2A or length < 10:
            other = f"{what} at byte {at:,} is not a memory block"
            break
        if b[9:10] == b"\x2a":
            data, name = struct.unpack("<q", b[1:9])[0], b[14:]
        elif b[5:6] == b"\x2a":
            data, name = struct.unpack("<i", b[1:5])[0], b[10:]
        else:
            raise Unknown(f"{what} has a head that is not known")
        if data < 0:
            raise Unknown(f"{what} has a negative length")
        at += 8 + length
        name = name.decode("utf-16-le", "replace").rstrip("\0")
        if at + data > size:
            raise Incomplete(f"the pixel data of {name} ({what}) end at byte {at + data:,}, the file has {size:,} bytes",
                             at + data - size)
        at += data
        names.add(name)
        n += 1
    gone = [k for k in named if k not in names]
    if gone:
        raise Incomplete((f"{other}; " if other else "")
                         + f"{len(gone)} memory block(s) with pixel data that the XML text names are not in the file, the "
                         f"first is {gone[0]} ({named[gone[0]]:,} bytes)", sum(named[k] for k in gone))
    if other and not named:                       # nothing says how many blocks there should be
        raise Incomplete(other)
    if other:
        return f"{n} blocks, all that the XML text names; {size - at:,} more bytes follow the last one", at
    return f"{n} blocks, the last one ends at the end of the file", size


def check_lsm(f, size: int, order: str = "<") -> tuple:
    """Zeiss .lsm (a classic little-endian TIFF): every image file directory of the chain, and every strip or tile that
    they name. order: ">" for a big-endian file (check_nd2). The lengths of compressed strips are not used: .lsm files hold the lengths before compression there.
    Of a compressed strip only two things can be told without decoding it: that its first byte is in the file, and
    that it does not begin with ZERO_START zero bytes, which neither LZW nor Deflate data do (an unfilled place).
    From 4 GiB on the positions of the strips are cut to 32 bits. What can be told of such a file (after 1.4.2) is that its
    pixels, when they are not compressed, are not longer than the file; it is "not checked" otherwise."""
    large = size >= 2 ** 32
    try:
        text, end, total = _lsm_directories(f, size, large, order)
    except Incomplete as e:
        if large:
            raise Unknown(f"4 GiB or larger, and a .lsm holds its positions in 32 bits: {e}") from None
        raise
    if total > size:
        raise Incomplete(f"the pixel data are {total:,} bytes, and the file has {size:,}", total - size)
    if large:
        raise Unknown("4 GiB or larger: a .lsm holds its positions in 32 bits; the pixel data are not longer than the file")
    return text, end


def _lsm_directories(f, size: int, large: bool, order: str) -> tuple:
    """(text, end of the last data, bytes of all uncompressed pixel data) of the directories of a .lsm. large: the positions of the
    pixels, which are cut to 32 bits, are not checked."""
    if _read(f, 0, 4, size, "the TIFF header") != (b"II*\0" if order == "<" else b"MM\0*"):
        raise Unknown("not a classic TIFF of this byte order")
    head = _read(f, 0, 8, size, "the TIFF header")
    at, n, seen, end, total = struct.unpack(order + "I", head[4:])[0], 0, set(), 0, 0
    kinds = {3: ("H", 2), 4: ("I", 4)}
    packed, marks = [], set()                    # compressed strips (position, image); where anything known begins

    def values(entry):
        typ, count = struct.unpack(order + "HI", entry[2:8])
        if typ not in kinds:
            raise Unknown(f"a strip table of TIFF type {typ}")
        code, width = kinds[typ]
        raw = entry[8:8 + width * count] if width * count <= 4 else \
            _read(f, struct.unpack(order + "I", entry[8:])[0], width * count, size, f"a strip table of image {n + 1}")
        return struct.unpack(f"{order}{count}{code}", raw)

    while at:
        if at in seen:
            raise Unknown("the image file directories form a loop")
        seen.add(at)
        marks.add(at)
        k = struct.unpack(order + "H", _read(f, at, 2, size, f"image file directory {n + 1}"))[0]
        if k == 0:
            raise Incomplete(f"image file directory {n + 1} at byte {at:,} is empty")
        b = _read(f, at + 2, 12 * k + 4, size, f"image file directory {n + 1}")
        tags = {struct.unpack(order + "H", b[12 * i:12 * i + 2])[0]: b[12 * i:12 * i + 12] for i in range(k)}
        compression = values(tags[259])[0] if 259 in tags else 1
        for offsets, lengths in ((273, 279), (324, 325)):
            if offsets not in tags:
                continue
            pos = values(tags[offsets])
            cnt = values(tags[lengths]) if lengths in tags and compression == 1 else (1,) * len(pos)
            for p, c in zip(pos, cnt):
                total += c if p and compression == 1 else 0
                if p + c > size and not large:
                    raise Incomplete(f"the pixel data of image {n + 1} end at byte {p + c:,}, the file has {size:,} bytes",
                                     p + c - size)
                end = max(end, p + c)
                marks.add(p)
                if compression in ZERO_START_IN:
                    packed.append((p, n + 1))
        at = struct.unpack(order + "I", b[-4:])[0]
        n += 1
    for p, image in () if large else packed:             # large: these are not the positions
        if size - p >= ZERO_START and not any(_read(f, p, ZERO_START, size, f"the pixel data of image {image}")):
            raise Incomplete(f"the compressed pixel data of image {image} at byte {p:,} begin with {ZERO_START} zero bytes: "
                             "this place of the file was not filled")
    room, mark = LSM_END
    if not packed and not large and 0 <= size - end < room and _read(f, size - room, len(mark), size, "the end of the file") == mark:
        raise Incomplete(f"the pixel data end at byte {end:,}, {size - end} bytes before the end of the file, and {room} bytes should follow them: {room - size + end} "
                         "bytes of the file are missing, and every pixel behind the gap is moved", room - size + end)
    if packed:
        # where the last compressed strip ends is not known: up to the next thing that is known, or the end of the
        # file, so that zeros there are reported (check 2)
        last = max(p for p, _ in packed)
        end = max(end, min((m for m in marks if m > last), default=size))
    return f"{n} images, the last pixel data {'end' if not packed else 'begin'} at byte " \
           f"{end if not packed else max(p for p, _ in packed):,}", end, total


def check_czi(f, size: int) -> tuple:
    """Zeiss .czi (ZISRAW): segments with a head of 32 bytes (16 bytes name, int64 allocated, int64 used). The file
    header names the positions of the subblock directory and of the metadata; the directory those of all subblocks."""
    if _read(f, 0, 10, size, "the file header") != b"ZISRAWFILE":
        raise Unknown("the file does not begin with a ZISRAWFILE segment")
    head = _read(f, 0, 32 + 80, size, "the file header")
    # major, minor, 2 reserved (int32), primary GUID, file GUID (16 bytes each), file part (int32), directory (int64),
    # metadata (int64), update pending (int32), attachment directory (int64)
    part, directory, metadata, _, attached = struct.unpack("<iqqiq", head[32 + 48:32 + 80])

    def segment(pos, name, what):
        b = _read(f, pos, 32, size, what)
        if not b.startswith(name):
            raise Incomplete(f"{what} does not stand at byte {pos:,}, where the file names it")
        used = struct.unpack("<q", b[24:])[0]
        if used > 0 and pos + 32 + used > size:
            raise Incomplete(f"{what} ends at byte {pos + 32 + used:,}, the file has {size:,} bytes", pos + 32 + used - size)
        return used

    if not directory:
        raise Unknown("the file header names no subblock directory")
    used = segment(directory, b"ZISRAWDIRECTORY", "the subblock directory")
    end = 0
    if metadata:
        segment(metadata, b"ZISRAWMETADATA", "the metadata")          # 256 bytes, then the XML text
        end = metadata + 32 + 256 + struct.unpack("<i", _read(f, metadata + 32, 4, size, "the metadata"))[0]
        if end > size:
            raise Incomplete(f"the metadata end at byte {end:,}, the file has {size:,} bytes", end - size)
    if attached:                                       # they can be all that stands behind the last pixels (59 of 96 public files): bytes that are lost there move them
        length = segment(attached, b"ZISRAWATTDIR", "the list of the attachments")
        n = struct.unpack("<i", _read(f, attached + 32, 4, size, "the list of the attachments"))[0]
        for i in range(n if 0 < n <= (length - 256) // 128 else 0):        # 128 bytes each: "A1", 10 bytes, position (int64), file part (int32) ...
            entry = _read(f, attached + 32 + 256 + 128 * i, 24, size, "the list of the attachments")
            place, file_part = struct.unpack("<qi", entry[12:])
            if entry[:2] == b"A1" and file_part == part:
                segment(place, b"ZISRAWATTACH", f"attachment {i + 1} of {n}")
    count = struct.unpack("<i", _read(f, directory + 32, 4, size, "the subblock directory"))[0]
    if count < 0 or used < 128:
        raise Unknown("a subblock directory that is not known")
    b = _read(f, directory + 32 + 128, used - 128, size, "the subblock directory")
    at, positions = 0, []
    for _ in range(count):
        if b[at:at + 2] == b"\0\0":
            raise Incomplete("the subblock directory has an empty entry")
        if b[at:at + 2] != b"DV" or at + 32 > len(b):
            raise Unknown("a directory entry that is not known")
        pos, file_part = struct.unpack("<qi", b[at + 6:at + 18])
        dims = struct.unpack("<i", b[at + 28:at + 32])[0]
        if file_part == part:                      # a subblock of another file of a multi-file .czi is not here
            positions.append(pos)
        at += 32 + 20 * dims
    end = max(end, directory + 32 + 128 + at)
    positions.sort()
    for pos in positions[-LAST_BLOCKS:]:
        end = max(end, pos + 32 + segment(pos, b"ZISRAWSUBBLOCK", "a subblock with pixel data"))
    return f"{count} subblocks, the directory and the metadata stand where the file names them", end


def check_nd2(f, size: int) -> tuple:
    """Nikon .nd2 (since NIS-Elements 3): the last 40 bytes are a signature of 32 bytes and the position of the chunk
    map, a chunk like any other (int32 0x0ABECEDA, ...) and the last one. When something else stands at the end, the
    chunks are followed from the first one (nd2_chain). Older .nd2 files (JPEG 2000) are built differently. Some .nd2 files
    are TIFF files: they are checked as a .lsm is."""
    head = _read(f, 0, 4, size, "the file header")
    if head in (b"II*\0", b"MM\0*"):
        return check_lsm(f, size, "<" if head == b"II*\0" else ">")
    if head in (b"II+\0", b"MM\0+"):
        raise Unknown("a BigTIFF file under the name of an .nd2; its directories are followed by the second decoder only")
    if head != b"\xda\xce\xbe\x0a":
        raise Unknown("an older .nd2 (JPEG 2000) or another kind of file")
    end = _read(f, size - 40, 40, size, "the chunk map signature")
    if not end.startswith(b"ND2 CHUNK MAP SIGNATURE"):
        images, stop = nd2_chain(f, size)
        if stop:
            return f"the chunk map stands behind {images} images; {size - stop:,} more bytes follow it", stop
        raise NotClosed("the file has no index of its contents (chunk map): the program that recorded it did not finish it, "
                        f"or a copy stopped between two images. The {images} image blocks in it are whole; the file does not say "
                        "whether more are missing")
    pos = struct.unpack("<q", end[32:])[0]
    if _read(f, pos, 4, size, "the chunk map") != b"\xda\xce\xbe\x0a":
        raise Incomplete(f"no chunk map stands at byte {pos:,}, where the file names it")
    return "the chunk map stands where the end of the file names it", size


def nd2_chain(f, size: int) -> tuple:
    """Follow the chunks of an .nd2 from the first one: int32 0x0ABECEDA, int32 length of the name, int64 length of the
    data, name, data; the next chunk follows at once or at the next multiple of 4096. Return the number of images and
    the position at which the index (chunk map) ends, 0 without an index. Incomplete: the file ends inside a chunk,
    there is none where the next should begin, or the index does not end with its signature and its own position; also
    when there is no index and no chunk ImageAttributesLV (ImageAttributes in older files): it holds the width, the height
    and the channels of the images and can stand behind them, and without it Bio-Formats gives images of another shape."""
    at, n, images, described = 0, 0, 0, False
    while at < size:
        b = _read(f, at, min(48, size - at), size, f"chunk {n + 1}")
        if b[:4] != b"\xda\xce\xbe\x0a" and at % 4096 and (len(b) == 48 or not any(b)):
            at += -at % 4096                              # the space up to the next chunk
            continue
        if b[:4] != b"\xda\xce\xbe\x0a" or len(b) < 48:
            raise Incomplete(f"the file does not end with its index (chunk map), and no chunk stands at byte {at:,}")
        name, data = struct.unpack("<Iq", b[4:16])
        if data < 0:
            raise Unknown(f"chunk {n + 1} has a negative length")
        begin, at = at, at + 16 + name + data
        n += 1
        if at > size:
            what = b[16:].split(b"!")[0].decode("ascii", "replace")
            raise Incomplete(f"{what} (chunk {n}) ends at byte {at:,}, the file has {size:,} bytes", at - size)
        if b[16:].startswith(b"ND2 FILEMAP SIGNATURE"):
            tail = _read(f, at - 40, 40, size, "the chunk map signature")
            if not tail.startswith(b"ND2 CHUNK MAP SIGNATURE") or struct.unpack("<q", tail[32:])[0] != begin:
                raise Incomplete("the index of the file (chunk map) is damaged")
            return images, at
        images += b[16:].startswith(b"ImageDataSeq|")
        described = described or b[16:].startswith(b"ImageAttributes")
        if n > MOST_CHUNKS:
            raise Unknown(f"no index (chunk map), and more than {MOST_CHUNKS:,} chunks")
    if not images:
        raise Incomplete("the file ends before its first image")
    if not described:
        raise Incomplete("the file ends before its index (chunk map), and the chunk with the width, the height and the channels of "
                         "its images (ImageAttributesLV) is missing")
    return images, 0


def check_ets(f, size: int) -> tuple:
    """Olympus/Evident .ets (the pixels of a .vsi): a head that names a table with the position and length of each tile."""
    if _read(f, 0, 4, size, "the file header") != b"SIS\0":
        raise Unknown("not an .ets file")
    b = _read(f, 0, 48, size, "the file header")
    ndim = struct.unpack("<i", b[12:16])[0]
    table, count = struct.unpack("<qi", b[32:44])
    if not 0 < ndim < 32 or count < 0:
        raise Unknown("an .ets header that is not known")
    row = 4 + 4 * ndim + 8 + 4 + 4
    b = _read(f, table, row * count, size, "the table of the tiles")
    end = table + row * count
    for i in range(count):
        pos, n = struct.unpack("<qi", b[row * i + 4 + 4 * ndim:row * i + 16 + 4 * ndim])
        if pos <= 0 or n < 0:
            raise Incomplete(f"tile {i + 1} of {count} has no position in the table of the tiles")
        if pos + n > size:
            raise Incomplete(f"tile {i + 1} of {count} ends at byte {pos + n:,}, the file has {size:,} bytes", pos + n - size)
        end = max(end, pos + n)
    return f"{count} tiles, the last data end at byte {end:,}", end


def check_ims(f, size: int) -> tuple:
    """Imaris .ims (HDF5): the superblock at the start of the file (or behind a user block of 512 bytes x 2^n) gives the
    end-of-file address, the first byte behind all data of the file. HDF5 itself refuses a file that is shorter."""
    _begins(_read(f, 0, min(size, 8), size, "the HDF5 signature"), size, b"\x89HDF\r\n\x1a\n", 48)
    for at in (0, 512, 1024, 2048):
        if at + 8 > size:
            raise Unknown("no HDF5 signature")
        f.seek(at)
        if f.read(8) == b"\x89HDF\r\n\x1a\n":
            break
    else:
        raise Unknown("no HDF5 signature")
    head = _read(f, at, 24, size, "the HDF5 superblock")
    version = head[8]
    if version in (0, 1):
        width, first = head[13], 24 + 4 * version
    elif version in (2, 3):
        width, first = head[9], 12
    else:
        raise Unknown(f"HDF5 superblock of version {version}")
    if width not in (4, 8):
        raise Unknown(f"HDF5 addresses of {width} bytes")
    # three addresses: of the base, of the free space or the extension, and the end of the file
    b = _read(f, at + first, 3 * width, size, "the HDF5 superblock")
    end = int.from_bytes(b[2 * width:], "little")
    if end == 2 ** (8 * width) - 1 or end <= at + first:
        raise Unknown("the HDF5 superblock gives no end of the file")
    if end > size:
        raise Incomplete(f"the data end at byte {end:,}, the file has {size:,} bytes", end - size)
    return f"HDF5, the last data end at byte {end:,}", end


def check_oir(f, size: int) -> tuple:
    """Olympus .oir: the head gives the size of the file and the position and length of the index of its blocks, which
    ends the file and begins with FF FF FF FF. Bio-Formats reads a file that was cut short without a word: the planes
    that are lost are missing or black. The three numbers are FF ... FF when the program did not finish the file; its blocks
    (u32 length, u32 type 0 to 5, data) are then followed from the head to the end."""
    _begins(_read(f, 0, min(size, 96), size, "the head"), size, b"OLYMPUSRAWFORMAT", 96)
    head = _read(f, 0, 96, size, "the head") if size >= 96 else b""
    if not head.startswith(b"OLYMPUSRAWFORMAT"):
        raise Unknown("the file does not begin as an .oir file")
    stated, index, n = struct.unpack_from("<QQQ", head, 32)
    if head[32:56] == b"\xff" * 24:
        at, k = 96, 0
        while at < size:
            length, kind = struct.unpack("<II", _read(f, at, 8, size, f"block {k + 1}"))
            if kind > 5:
                raise Unknown(f"no block stands at byte {at:,}, in a file whose head was not completed")
            if not length and kind != 5:                 # only type 5 is empty: these are zeros, as of a file that was not filled
                break
            at, k = at + 8 + length, k + 1
        if at > size:
            raise Incomplete(f"block {k} ends at byte {at:,}, the file has {size:,} bytes, and its head was not completed", at - size)
        raise NotClosed(f"the program that recorded the file did not finish it: the head gives no size, and no index stands behind the {k:,} "
                        "blocks. The last planes can be missing")
    if index < 56 or stated != index + 4 + 8 * n:           # first: a head whose three numbers do not agree is not known, and nothing is refused for it
        raise Unknown(f"an .oir header that is not known ({stated:,} bytes, index of {n:,} blocks at byte {index:,})")
    if stated > size:
        raise Incomplete(f"the file header gives {stated:,} bytes, the file has {size:,}", stated - size)
    if _read(f, index, 4, size, "the index of the blocks") != b"\xff" * 4:
        raise Incomplete(f"no index of the blocks stands at byte {index:,}, where the file names it")
    if n and _read(f, index + 4 * (2 * n - 1), 8, size, "the last entry of the index") == b"\0" * 8:
        raise Incomplete("the index of the blocks ends in zeros")
    return f"the size of the file and the place of its index of {n:,} blocks agree with its head", stated


OLE2 = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"                # the first bytes of an .oib


def check_oib(f, size: int) -> tuple:
    """Olympus .oib: a compound file (OLE2, [MS-CFB] of Microsoft). Its first 512 bytes name the sectors that hold the allocation table (FAT), and the table has one
    number for every sector of the file; the last sector that is not free is the end of the data (since 1.5.0). Some files end with the last byte of their last stream,
    and not with its sector: these are whole."""
    _begins(_read(f, 0, min(size, 512), size, "the head"), size, OLE2, 512)
    head = _read(f, 0, 512, size, "the head of the compound file") if size >= 512 else bytes(512)
    shift, tables, chained = struct.unpack_from("<H", head, 30)[0], struct.unpack_from("<I", head, 44)[0], struct.unpack_from("<I", head, 68)[0]
    if head[:8] != OLE2 or shift not in (9, 12):
        raise Unknown("the file does not begin as an .oib file")
    sector, free = 1 << shift, 0xFFFFFFFF
    numbers, seen = [n for n in struct.unpack_from("<109I", head, 76) if n < 0xFFFFFFFA], set()
    while chained < 0xFFFFFFFA and len(numbers) < tables:          # the list goes on in sectors of its own
        if chained in seen:
            raise Unknown("the list of the allocation table forms a loop")
        seen.add(chained)
        *more, chained = struct.unpack(f"<{sector // 4}I", _read(f, (chained + 1) * sector, sector, size, "the list of the allocation table"))
        numbers += [n for n in more if n < 0xFFFFFFFA]
    if not tables or len(numbers) < tables:
        raise Unknown(f"an allocation table of {len(numbers)} of {tables} sectors")
    last = -1
    for i, n in reversed(list(enumerate(numbers[:tables]))):       # from the end: the first entry that is not free is the last sector
        entries = struct.unpack(f"<{sector // 4}I", _read(f, (n + 1) * sector, sector, size, "the allocation table"))
        used = [k for k, v in enumerate(entries) if v != free]
        if used:
            last = i * (sector // 4) + used[-1]
            break
    end = (last + 2) * sector
    if size < end < size + sector:                                 # only the last sector is short: does it hold data up to its end?
        end -= sector - _bytes_in_sector(f, size, head, sector, numbers[:tables], last)
    if end > size:
        raise Incomplete(f"the last sector that the allocation table names has data up to byte {end:,}, the file has {size:,} bytes", end - size)
    return f"{last + 1:,} sectors in use, the last one ends at byte {end:,}", end


def _bytes_in_sector(f, size: int, head: bytes, sector: int, tables: list, wanted: int) -> int:
    """How many bytes of the sector `wanted` of a compound file hold data: the directory states the first sector and the length of every stream, and the allocation
    table the sectors that follow. A sector of no stream (of a table or the directory) counts as full."""
    fat = [v for n in tables for v in struct.unpack(f"<{sector // 4}I", _read(f, (n + 1) * sector, sector, size, "the allocation table"))]

    def chain(n):
        for _ in fat:                                              # not more steps than sectors: a loop ends, too
            if n >= len(fat):                                      # the marks for the end of a chain are larger than every sector number
                return
            yield n
            n = fat[n]

    smallest = struct.unpack_from("<I", head, 56)[0]               # a shorter stream lies inside the stream of the root entry
    folder = list(chain(struct.unpack_from("<I", head, 48)[0]))
    if wanted in folder:
        return sector
    for n in folder:
        block = _read(f, (n + 1) * sector, sector, size, "the directory")
        for at in range(0, sector, 128):
            kind, (first, length) = block[at + 66], struct.unpack_from("<IQ", block, at + 116)
            if sector == 512:
                length &= 0xFFFFFFFF                               # the upper half is not defined in files with sectors of 512 bytes
            if kind == 5 or kind == 2 and length >= smallest:      # 5: the root entry, 2: a stream
                for i, k in enumerate(chain(first)):
                    if k == wanted:
                        return max(0, min(sector, length - i * sector))
    return sector


def oif_text_fault(path: str) -> str:
    """Why the text file <name>.oif was cut short, or "" (since 1.5.0). It is an INI file of FluoView: sections, and lines of the form name=value. It is cut when it ends
    inside a line, or before the section that names the files with the planes ([ProfileSaveInfo]), without which Bio-Formats reads nothing. A text that ends
    between two lines behind this section is not found."""
    with open(path, "rb") as f:
        raw = f.read(64 * 2 ** 20)
    if len(raw) < 4:
        return f"the text file {os.path.basename(path)} has only {len(raw)} bytes: it was cut short"
    wide = raw[:2] in (b"\xff\xfe", b"\xfe\xff")
    text = raw.decode("utf-16" if wide else "latin-1", "replace")
    if not text.lstrip("\ufeff \r\n\t").startswith("["):
        return ""                                                  # not known
    last = re.split(r"\r\n|\r|\n", text)[-1].strip("\0 \t")
    if wide and len(raw) % 2 or last and not re.fullmatch(r'\[[^\]]*\]|[^="]+=(?:"[^"]*"|[^"]*)', last):
        return f"the text file {os.path.basename(path)} ends inside a line: it was cut short"
    if "[ProfileSaveInfo]" not in text:
        return f"the text file {os.path.basename(path)} ends before the section that names the files with its planes: it was cut short"
    return ""


def _begins(head: bytes, size: int, whole: bytes, needed: int) -> None:
    """Incomplete when a file that is too short to be checked begins as a file of its kind does."""
    if size < needed and whole.startswith(head[:len(whole)]):
        raise Incomplete(f"the file ends inside its head: it has {size:,} bytes", needed - size)


# extension -> check(open file, size): returns (text for "reason", position at which the last data end that the file
# names), or raises Incomplete or Unknown
CHECKS = {".lif": check_lif, ".lsm": check_lsm, ".czi": check_czi, ".nd2": check_nd2, ".ets": check_ets,
          ".ims": check_ims, ".oir": check_oir, ".oib": check_oib}


def zero_run(f, size: int, limit: int = ZERO_LIMIT) -> int:
    """Number of zero bytes at the end of the file (counted up to `limit`)."""
    n, step = 0, 4096
    while n < min(size, limit):
        k = min(step, size - n)
        f.seek(size - n - k)
        b = f.read(k)
        s = b.rstrip(b"\0")
        n += len(b) - len(s)
        if s or not b:
            break
        step = min(step * 4, 2 ** 20)
    return min(n, limit)


def check_open(f, size: int, ext: str) -> dict:
    """check() for an open binary file of `size` bytes."""
    rec = {"outcome": NOT_CHECKED, "reason": "", "missing_bytes": None, "zero_bytes_at_end": 0, "warning": ""}
    fn, end = CHECKS.get(ext), size
    if size == 0:                                                # of every format: nothing can be read from it (since 1.5.0 also .oib, .oif, .oir, .ims, .vsi)
        rec.update(outcome=INCOMPLETE, reason="the file is empty")
        return rec
    if fn is None:
        rec["reason"] = f"no check for {ext or 'files without an extension'}"
    else:
        try:
            reason, end = fn(f, size)
            rec.update(outcome=COMPLETE, reason=reason)
        except Incomplete as e:
            rec.update(outcome=INCOMPLETE, reason=str(e), missing_bytes=e.missing)
        except NotClosed as e:
            rec.update(outcome=NOT_CLOSED, reason=str(e), warning=str(e))
        except (Unknown, struct.error, ValueError, IndexError, OverflowError, MemoryError) as e:
            rec.update(outcome=NOT_CHECKED, reason=f"structure not known: {e}")
    rec["zero_bytes_at_end"] = z = zero_run(f, size)
    if rec["outcome"] != INCOMPLETE and end - (size - z) >= ZERO_RUN:          # zeros that lie inside the data
        rec["outcome"] = ENDS_IN_ZEROS
        rec["warning"] = (f"the last {'' if z < ZERO_LIMIT else 'more than '}{z:,} bytes of the file are zero. They can be black "
                          "pixels, or the unfilled end of a copy that stopped")
    return rec


@functools.lru_cache(maxsize=4096)
def _check_part(path: str, size: int, changed: int) -> dict:
    """check_open for one file of a divided .czi. Kept, because each file of the recording asks for all the others."""
    with open(path, "rb") as f:
        return check_open(f, size, ".czi")


def pixel_files(path: str, not_listed: list) -> list:
    """The .tif files in the folder <name>.oif.files of an .oif; and the .ets files of a .vsi: every file below the folder _<name>_ whose name ends in .ets, in small or capital
    letters and at any depth (as lmproc.dedupe takes them); [] for every other file. A folder that is a link is looked
    into, once. A name that begins with a dot is left out, as Bio-Formats does: "._frame_t_0.ets" is what macOS writes
    beside a file on some disks, and holds no pixels. The error of a folder that cannot be listed goes to `not_listed`."""
    stem, ext = os.path.splitext(os.path.basename(path))
    if ext.lower() == ".oif":
        d = path + ".files"
        try:
            names = os.listdir(d) if os.path.isdir(d) else []
        except OSError as e:
            not_listed.append(e)
            names = []
        return sorted(os.path.join(d, n) for n in names if n.lower().endswith((".tif", ".tiff")) and not n.startswith("."))
    d = os.path.join(os.path.dirname(path), f"_{stem}_")
    if ext.lower() != ".vsi" or not os.path.isdir(d):
        return []
    found, seen = [], set()
    for folder, below, names in os.walk(d, onerror=not_listed.append, followlinks=True):
        real = os.path.realpath(folder)
        if real in seen:                                         # a link to a folder that was looked into
            below.clear()
            continue
        seen.add(real)
        below.sort()
        found += [os.path.join(folder, n) for n in names if n.lower().endswith(".ets") and not n.startswith(".")]
    return sorted(found)


def oir_parts(path: str) -> list:
    """The files <name>_00001, <name>_00002 ... (without an extension) in which a long .oir goes on, sorted; [] for other
    files."""
    folder, name = os.path.split(os.path.splitext(os.path.abspath(path))[0])
    if os.path.splitext(path)[1].lower() != ".oir":
        return []
    return sorted(os.path.join(folder, f) for f in os.listdir(folder)
                  if f.startswith(name) and re.fullmatch(r"_[0-9]{5}", f[len(name):]))


def stack_folders(path: str) -> list:
    """The folders of the image stacks of a .vsi: the folders `stack<number>` directly in _<name>_; [] for other files."""
    stem, ext = os.path.splitext(os.path.basename(path))
    d = os.path.join(os.path.dirname(path), f"_{stem}_")
    if ext.lower() != ".vsi" or not os.path.isdir(d):
        return []
    return sorted(os.path.join(d, n) for n in os.listdir(d) if re.fullmatch(r"(?i)stack\d+", n)
                  and os.path.isdir(os.path.join(d, n)))


def why_not(reason: str) -> str:
    """The words before the reason of a source file with the outcome "incomplete"; another choice where the file is whole and Bio-Formats cannot read it rightly."""
    return f"the source file {'cannot be converted as it is' if ANOTHER_COPY in reason else 'is incomplete'}: {reason}"


def check(path: str) -> dict:
    """Check the source file `path` (for a .vsi its .ets files, for an .oif its .tif files, for an .oir also the files in which it goes on).
    See the module text for the result; "file" names the file that the result is about. OSError when a file cannot be read or a folder of
    .ets files cannot be listed, unless another file is incomplete: that is enough to say that the source is."""
    results, errors = [], []
    ets, parts = pixel_files(path, errors), oir_parts(path)
    tiff = ".lsm" if path.lower().endswith(".oif") else ""       # the .tif files of an .oif are read as an .lsm is
    for p in ets or [path, *parts]:
        try:
            size = os.path.getsize(p)
            with open(p, "rb") as f:
                kind = tiff if tiff and p in ets else ".oir" if p in parts else os.path.splitext(p)[1].lower()
                results.append(dict(check_open(f, size, kind), file=p))
        except OSError as e:
            errors.append(e)
    order = (INCOMPLETE, *TO_LOOK_AT, NOT_CHECKED, COMPLETE)     # the worst result stands for the source
    worst = min(results, key=lambda r: order.index(r["outcome"]), default=None)
    if errors and (worst is None or worst["outcome"] != INCOMPLETE):
        raise errors[0]
    if ets:                                                      # the .oif or .vsi itself is a small file, and not the one to look at
        n = sum(r["outcome"] == worst["outcome"] for r in results) - 1
        which = os.path.relpath(worst["file"], os.path.dirname(path)) + (
            f" (and {n} other file{'s' * (n > 1)} with the outcome '{worst['outcome']}')" if n else "")
        worst.update({k: f"{which}: {worst[k]}" for k in ("reason", "warning") if worst[k]})
    stacks = stack_folders(path)                                 # of a .vsi
    empty = [os.path.basename(s) for s in stacks if not any(p.startswith(s + os.sep) for p in ets)]
    if stacks and not ets:
        worst["reason"] = (f"none of its {len(stacks)} stack folder(s) holds an .ets file: the pixels are missing, or lie in "
                           "the .vsi itself")
    elif empty and worst["outcome"] != INCOMPLETE:
        text = (f"{len(empty)} of the {len(stacks)} stack folders of the .vsi hold no .ets file ({', '.join(empty[:5])}"
                f"{', ...' if len(empty) > 5 else ''}): images can be missing")
        worst["warning"] = f"{worst['warning']}. {text}" if worst["warning"] else text
    fault = stacks_fault(path) if worst["outcome"] != INCOMPLETE else ""
    if ets and worst["outcome"] != INCOMPLETE and not fault:     # the pixels are whole; the .oif or .vsi that describes them can be cut, too (known issue 709)
        fault = "the file is empty" if os.path.getsize(path) == 0 else oif_text_fault(path) if tiff else ""
    if path.lower().endswith(".czi") and worst["outcome"] not in (INCOMPLETE, NOT_CHECKED):
        others, said = [], []                                    # the other files of a recording that ZEN divided into several
        fault, text = missing_parts(path, others)
        for p in others if not fault else ():
            try:
                found = _check_part(p, os.path.getsize(p), os.stat(p).st_mtime_ns)
            except OSError:
                continue                                         # opening the recording names it (lmproc.czi_names.other_recording)
            if found["outcome"] == INCOMPLETE:
                fault = f"{os.path.basename(p)}, another file of the same recording, is incomplete: {found['reason']}"
                break
            if found["outcome"] in TO_LOOK_AT:
                said.append(f"{os.path.basename(p)}, another file of the same recording: {found['warning']}")
                worst["outcome"] = found["outcome"] if worst["outcome"] == COMPLETE else worst["outcome"]
        worst["warning"] = ". ".join(filter(None, [worst["warning"], *said, text]))
    if fault:
        worst.update(outcome=INCOMPLETE, reason=fault, file=path)
    if parts and worst["outcome"] != INCOMPLETE and int(parts[-1][-5:]) != len(parts):
        text = (f"the file goes on in {len(parts)} other file(s), the last of them {os.path.basename(parts[-1])}: at least one "
                "is missing")
        worst["warning"] = f"{worst['warning']}. {text}" if worst["warning"] else text
    return worst
