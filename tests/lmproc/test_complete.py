# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""lmproc/complete.py: is a source file complete?

What is tested, on small files that this test builds byte by byte (.lif, .czi, .nd2, .ets, .ims, .oir) or with tifffile (.lsm):
  - a complete file is "complete", without a warning; also a compressed .lsm, whose strip lengths are those before
    compression, a .czi that names subblocks of another file part, and a .vsi with its .ets files; a .vsi with a stack
    folder that holds no .ets file gets a warning; an .oir is checked with the files in which it goes on;
  - the same file cut at EVERY length is never "complete", raises nothing, and the outcome names the missing bytes
    where the file tells them;
  - the same file with its last bytes set to zero: "incomplete" where a structure stood there, otherwise a warning
    from ZERO_RUN bytes on, but not for zeros behind the last data that the file names;
  - a complete file of every format with more bytes behind it (zeros up to a multiple of 4096 as in public .lif files,
    or anything else) is "complete"; the same file cut between two blocks and then filled with zeros is not;
  - an .nd2 without its index: "not closed" when every chunk is whole, otherwise "incomplete";
  - a file of another kind, random bytes, an empty file and a format without a check are never "incomplete" for a
    structure that is not known, and never raise;
  - the command line for whole folders (lmproc/tools/check_sources.py): lines, table, exit codes, no path with --counts.
No Java and no microscope file.

    python -m unittest discover -s tests/lmproc -p test_complete.py -v      (repository root, env lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import csv
import io
import os
import struct
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)
from lmproc import complete as co  # noqa: E402
import vendor_files as vf  # noqa: E402

RNG = np.random.default_rng(5)


def pixels(n: int) -> bytes:
    """n bytes, none of them zero."""
    return RNG.integers(1, 255, size=n, dtype=np.uint8).tobytes()


def lif(sizes=(700, 0, 900), old=False, data=None) -> bytes:
    """A .lif file: the XML block, then one memory block for each size. old: 32-bit lengths."""
    xml = ("<LMSDataContainerHeader>" + "".join(f'<Memory Size="{n}" MemoryBlockID="MemBlock_{i}"/>'
                                                for i, n in enumerate(sizes)) + "</LMSDataContainerHeader>")
    xml = xml.encode("utf-16-le")
    body = b"\x2a" + struct.pack("<i", len(xml) // 2) + xml
    out = struct.pack("<ii", 0x70, len(body)) + body
    for i, n in enumerate(sizes):
        name = f"MemBlock_{i}".encode("utf-16-le")
        body = b"\x2a" + struct.pack("<i" if old else "<q", n) + b"\x2a" + struct.pack("<i", len(name) // 2) + name
        out += struct.pack("<ii", 0x70, len(body)) + body + (pixels(n) if data is None else data[:n])
    return out


def segment(name: bytes, body: bytes) -> bytes:
    return name.ljust(16, b"\0") + struct.pack("<qq", len(body), len(body)) + body


def czi(blocks=3, elsewhere=0) -> bytes:
    """A .czi file: file header, subblocks, metadata, subblock directory. elsewhere: subblocks of another file part,
    which the directory names and this file does not hold."""
    out, entries = b"\0" * (32 + 512), b""
    for i in range(blocks + elsewhere):
        mine = i < blocks
        pos = len(out) if mine else 10 ** 9
        entries += b"DV" + struct.pack("<iqiiBBBBBBi", 0, pos, 0 if mine else 1, 0, 0, 0, 0, 0, 0, 0, 1) + b"\1" * 20
        if mine:
            out += segment(b"ZISRAWSUBBLOCK", pixels(400))
    meta = len(out)
    out += segment(b"ZISRAWMETADATA", struct.pack("<i", 300).ljust(256, b"\0") + pixels(300))
    directory = len(out)
    out += segment(b"ZISRAWDIRECTORY", struct.pack("<i", blocks + elsewhere).ljust(128, b"\0") + entries)
    head = struct.pack("<iiii", 1, 0, 0, 0) + b"\1" * 32 + struct.pack("<iqqiq", 0, directory, meta, 0, 0)
    return segment(b"ZISRAWFILE", head.ljust(512, b"\0")) + out[32 + 512:]


def nd2_chunk(name: bytes, data: bytes, room=48) -> bytes:
    return struct.pack("<IIq", 0x0ABECEDA, room, len(data)) + name.ljust(room, b"\0") + data


def nd2(images=2, closed=True, behind=False) -> bytes:
    """An .nd2 file: a first chunk and one chunk per image, each at a multiple of 4096 or straight after the one
    before; then the chunk map, whose data end with its signature and its position. The chunk with the width, height and
    channels of the images stands before them, or behind them (behind=True): both are found in real files."""
    out = nd2_chunk(b"ND2 FILE SIGNATURE CHUNK NAME01!", pixels(64), 32)
    size = nd2_chunk(b"ImageAttributesLV!", pixels(40))
    out += b"" if behind else size
    for i in range(images):
        out += b"\0" * (-len(out) % 4096 if i % 2 == 0 else 0) + nd2_chunk(b"ImageDataSeq|%d!" % i, pixels(700))
    out += size if behind else b""
    if closed:
        end = b"ND2 CHUNK MAP SIGNATURE 0000001!" + struct.pack("<q", len(out))
        out += nd2_chunk(b"ND2 FILEMAP SIGNATURE NAME 0001!", pixels(96) + end, 32)
    return out


def ets(tiles=4) -> bytes:
    """An .ets file: the two heads, the tiles, the table of the tiles."""
    ndim, start = 4, 64 + 228
    data = [pixels(300) for _ in range(tiles)]
    table = start + sum(map(len, data))
    out = b"SIS\0" + struct.pack("<iiiqiiqi", 64, 2, ndim, 64, 228, 0, table, tiles)
    out = out.ljust(64, b"\0") + b"ETS\0".ljust(228, b"\1") + b"".join(data)
    pos = start
    for i, d in enumerate(data):
        out += struct.pack("<i", 0) + struct.pack(f"<{ndim}i", i, 0, 0, 0) + struct.pack("<qii", pos, len(d), 0)
        pos += len(d)
    return out


def ims(version=2, n=600, user=0) -> bytes:
    """The head of an HDF5 file (its superblock, version 0 to 3), then n bytes of data."""
    head = b"\x89HDF\r\n\x1a\n"
    if version < 2:                              # versions, widths, B-tree numbers, flags; then the addresses
        head += bytes([version, 0, 0, 0, 0, 8, 8, 0]) + struct.pack("<HHI", 4, 16, 0) + b"\x20\0\0\0" * version
        behind = 8 + 40                          # the driver block and the entry of the root group
    else:
        head += bytes([version, 8, 8, 0])
        behind = 8 + 4                           # the root group and the checksum
    end = user + len(head) + 24 + behind + n     # an address counts from the start of the file
    return bytes(user) + head + struct.pack("<QQQ", user, 2 ** 64 - 1, end) + b"\x11" * behind + pixels(n)


def lsm(compression=None, pages=3, shape=(24, 30), order="<") -> bytes:
    """A classic TIFF as an .lsm file is one, and some .nd2 files (order ">": big-endian)."""
    import tifffile
    b = io.BytesIO()
    with tifffile.TiffWriter(b, bigtiff=False, byteorder=order) as tw:
        for i in range(pages):
            tw.write(RNG.integers(1, 255, size=shape, dtype=np.uint8), rowsperstrip=8, compression=compression,
                     metadata=None, contiguous=False)
    return b.getvalue()


def oir(planes=3, closed=True) -> bytes:
    """An .oir file: head, settings, blocks of pixels, index."""
    with tempfile.TemporaryDirectory() as d:
        a = vf.image((planes, 12, 10))
        vf.write_oir(os.path.join(d, "a.oir"), vf.oir_blocks([(f"z{k + 1:03d}", 0, a[k]) for k in range(planes)], 5), (12, 10),
                     axes=[("ZSTACK", planes)], closed=closed)
        with open(os.path.join(d, "a.oir"), "rb") as fh:
            return fh.read()


def look(data: bytes, ext: str) -> dict:
    return co.check_open(io.BytesIO(data), len(data), ext)


def oib(sectors=9, shift=9, tables=1, free=0) -> bytes:
    """A compound file (OLE2) of `sectors` sectors of pixels, then `tables` sectors of the allocation table, of which the first 109 stand in the head and the others in
    a sector of its own, then `free` sectors that are not in use."""
    n, listed = 1 << shift, range(sectors, sectors + tables)
    chained, used = len(listed) > 109, sectors + tables + (tables > 109)
    head = co.OLE2 + bytes(16) + struct.pack("<HHHHH6xIIIIIIIII", 0x3E, 3 if shift == 9 else 4, 0xFFFE, shift, 6, 0, tables, 0, 0, 4096, 0xFFFFFFFE, 0,
                                             used - 1 if chained else 0xFFFFFFFE, int(chained))
    head += b"".join(struct.pack("<I", k) for k in [*listed[:109], *[0xFFFFFFFF] * 109][:109])
    table = [0xFFFFFFFE] * used + [0xFFFFFFFF] * (tables * n // 4 - used)
    more = struct.pack(f"<{n // 4}I", *[*listed[109:], *[0xFFFFFFFF] * n][:n // 4 - 1], 0xFFFFFFFE) if chained else b""
    return head.ljust(n, b"\0") + pixels(sectors * n) + struct.pack(f"<{len(table)}I", *table) + more + pixels(free * n)


def oib_stream_last(length: int, shift=12, in_directory=False) -> bytes:
    """A compound file whose last sectors belong to one stream of `length` bytes: sector 0 is the allocation table, 1 the directory, and the stream follows. Its last
    sector is filled with the letter x. `in_directory`: the directory stands behind the stream."""
    n = 1 << shift
    count = -(-length // n)
    folder, first = (count + 1, 1) if in_directory else (1, 2)
    head = co.OLE2 + bytes(16) + struct.pack("<HHHHH6xIIIIIIIII", 0x3E, 3 if shift == 9 else 4, 0xFFFE, shift, 6, 0, 1, folder, 0, 4096, 0xFFFFFFFE, 0, 0xFFFFFFFE, 0)
    head += struct.pack("<109I", 0, *[0xFFFFFFFF] * 108)

    def entry(name, kind, start, size):
        raw = name.encode("utf-16-le")
        return raw.ljust(64, b"\0") + struct.pack("<HBB", len(raw) + 2, kind, 1) + bytes(48) + struct.pack("<IQ", start, size)

    # the upper half of the length is not defined in files with sectors of 512 bytes: some writers leave something there
    names = entry("Root Entry", 5, 0xFFFFFFFE, 0) + entry("small", 2, 0, 100) + entry("Stream00", 2, first, length | (7 << 32 if shift == 9 else 0))
    table = [0xFFFFFFFF] * (n // 4)
    table[0], table[folder] = 0xFFFFFFFD, 0xFFFFFFFE
    for k in range(count):
        table[first + k] = first + k + 1 if k < count - 1 else 0xFFFFFFFE
    parts = [names.ljust(n, b"\0"), pixels(length) + b"x" * (count * n - length)]
    return head.ljust(n, b"\0") + struct.pack(f"<{n // 4}I", *table) + b"".join(parts[::-1] if in_directory else parts)


WHOLE = {"lif": (".lif", lif()), "old lif": (".lif", lif(old=True)), "czi": (".czi", czi()), "nd2": (".nd2", nd2()), "nd2, size behind the images": (".nd2", nd2(behind=True)),
         "ets": (".ets", ets()), "lsm": (".lsm", lsm()), "ims": (".ims", ims()), "old ims": (".ims", ims(0)),
         "oir": (".oir", oir()), "nd2, a TIFF": (".nd2", lsm()), "nd2, a big-endian TIFF": (".nd2", lsm(order=">")), "oib": (".oib", oib()), "oib, large sectors": (".oib", oib(shift=12))}


class TestCompleteFiles(unittest.TestCase):
    def test_a_complete_file_is_complete_without_a_warning(self):
        more = {"czi with subblocks of another part": (".czi", czi(elsewhere=2)), "czi without subblocks": (".czi", czi(0)),
                "lif without images": (".lif", lif(())), "many subblocks": (".czi", czi(co.LAST_BLOCKS * 2)),
                "ims with superblock 1": (".ims", ims(1)), "ims with superblock 3": (".ims", ims(3)),
                "ims behind a user block": (".ims", ims(user=512))}
        for name, (ext, data) in {**WHOLE, **more}.items():
            with self.subTest(name):
                r = look(data, ext)
                self.assertEqual((r["outcome"], r["warning"], r["missing_bytes"]), ("complete", "", None), r)

    def test_the_lengths_of_a_compressed_lsm_are_not_used(self):
        """Tag 279 of a compressed .lsm holds the lengths before compression, which reach past the end of the file."""
        import tifffile
        data = bytearray(lsm("zlib"))
        with tifffile.TiffFile(io.BytesIO(bytes(data))) as tf:
            places = [(t.valueoffset, t.dtype, t.count) for p in tf.pages for t in [p.tags[279]]]
        for at, kind, count in places:
            code = {3: "H", 4: "I"}[int(kind)]
            data[at:at + struct.calcsize(code) * count] = struct.pack(f"<{count}{code}", *[60000] * count)
        self.assertEqual(look(bytes(data), ".lsm")["outcome"], "complete")

    def test_an_lsm_whose_pixels_are_longer_than_the_file(self):
        """No strip ends behind the file, and together they need more than it has: what a file of 4 GiB or more, whose positions are
        cut to 32 bits, looks like when a part of it is missing."""
        import tifffile
        data = bytearray(lsm(pages=3))
        with tifffile.TiffFile(io.BytesIO(bytes(data))) as tf:
            tag, at, total = tf.pages[0].tags[279], tf.pages[0].dataoffsets[0], sum(sum(p.databytecounts) for p in tf.pages)
            one = tf.pages[0].databytecounts[0]
        longer = len(data) - at
        struct.pack_into({3: "<H", 4: "<I"}[int(tag.dtype)], data, tag.valueoffset, longer)
        r = look(bytes(data), ".lsm")
        self.assertEqual((r["outcome"], r["missing_bytes"]), ("incomplete", total - one + longer - len(data)), r)

    def test_bytes_that_are_lost_among_the_pixels(self):
        """Known issues 336 and 360: bytes behind the pixels hid that some of them were gone, and the rest of the picture was moved."""
        import tifffile
        end = b"\x2c\0\0\0\xffRAW" + bytes(range(40))
        whole = lsm() + end
        with tifffile.TiffFile(io.BytesIO(whole)) as tf:
            at = max(tf.pages[-1].dataoffsets) + 100
        self.assertEqual(look(whole, ".lsm")["outcome"], "complete")
        self.assertEqual(look(lsm() + b"\1" * 48, ".lsm")["outcome"], "complete")                  # another end says nothing
        for lost in (1, 2, 16, 47, 48, 49, 200):
            r = look(whole[:at] + whole[at + lost:], ".lsm")
            self.assertEqual(r["outcome"], "incomplete", lost)
            self.assertIn(f"{lost} bytes of the file are missing" if lost <= 48 else "the file has", r["reason"])

        def with_list(data, place):                              # the position of the list stands at byte 104
            return data[:104] + struct.pack("<q", place) + data[112:] + segment(b"ZISRAWATTDIR", b"\0" * 9000)
        data = czi()
        whole = with_list(data, len(data))
        self.assertEqual(look(whole, ".czi")["outcome"], "complete")
        for place in (len(data) + 2, len(data) + 256, len(data) - 16, len(whole) + 5):
            r = look(with_list(data, place), ".czi")
            self.assertEqual(r["outcome"], "incomplete", place)
            self.assertIn("the list of the attachments", r["reason"])
        # the usual case: the lists and the metadata before the pixels, and an attachment behind them
        entry = (b"A1".ljust(12, b"\0") + struct.pack("<qi", len(data) + 32 + 256 + 128, 0)).ljust(128, b"\0")
        whole = data[:104] + struct.pack("<q", len(data)) + data[112:] + segment(b"ZISRAWATTDIR", struct.pack("<i", 1).ljust(256, b"\0") + entry)
        self.assertEqual(look(whole + segment(b"ZISRAWATTACH", b"\5" * 300), ".czi")["outcome"], "complete")
        self.assertIn("3 subblocks", look(whole + segment(b"ZISRAWATTACH", b"\5" * 300), ".czi")["reason"])
        r = look(whole + segment(b"ZISRAWATTACH", b"\5" * 300)[2:], ".czi")
        self.assertEqual(r["outcome"], "incomplete")
        self.assertIn("attachment 1 of 1", r["reason"])

    def test_an_lsm_of_4_gib_and_more(self):
        data, size = lsm(pages=3), 2 ** 32 + 5
        _, _, total = co._lsm_directories(io.BytesIO(data), len(data), False, "<")
        self.assertEqual(total, 3 * 24 * 30)
        with self.assertRaisesRegex(co.Unknown, "the pixel data are not longer than the file"):
            co.check_lsm(io.BytesIO(data), size)
        with mock.patch.object(co, "_lsm_directories", return_value=("", 0, size + 9)), self.assertRaises(co.Incomplete) as e:
            co.check_lsm(io.BytesIO(data), size)
        self.assertEqual(e.exception.missing, 9)
        with mock.patch.object(co, "_lsm_directories", side_effect=co.Incomplete("a table lies behind the end")), \
                self.assertRaisesRegex(co.Unknown, "32 bits: a table lies behind the end"):
            co.check_lsm(io.BytesIO(data), size)
        self.assertEqual(co._lsm_directories(io.BytesIO(data), len(data), True, "<")[2], total)

    def test_an_oir_that_was_not_closed(self):
        """The program broke off: the head gives no numbers, and there is no index."""
        data = oir(closed=False)
        r = look(data, ".oir")
        self.assertEqual(r["outcome"], "not closed", r)
        self.assertIn("The last planes can be missing", r["warning"])
        ends = 0
        for n in range(96, len(data)):
            r = look(data[:n], ".oir")
            self.assertIn(r["outcome"], ("not closed", "incomplete"), n)
            ends += r["outcome"] == "not closed"
        self.assertLess(ends, 30)                                # only where a block ends
        self.assertEqual(look(data + b"\1" * 50, ".oir")["outcome"], "not checked")
        with self.assertRaises(co.NotClosed) as zeros:           # a place that was never filled is no row of blocks of 8 bytes
            co.check_oir(io.BytesIO(data + bytes(8000)), len(data) + 8000)
        with self.assertRaises(co.NotClosed) as none:
            co.check_oir(io.BytesIO(data), len(data))
        self.assertEqual(str(zeros.exception), str(none.exception))

    def test_black_pixels_at_the_end_are_a_warning_and_no_refusal(self):
        n = co.ZERO_RUN + 5                                                  # and the last byte of the block's name
        r = look(lif((n,), data=b"\0" * n), ".lif")
        self.assertEqual((r["outcome"], r["zero_bytes_at_end"]), ("ends in zeros", n + 1))
        n += 1
        self.assertIn(f"the last {n:,} bytes of the file are zero", r["warning"])
        n = co.ZERO_RUN - 2
        r = look(lif((n,), data=b"\0" * n), ".lif")
        self.assertEqual((r["outcome"], r["warning"]), ("complete", ""))

    def test_bytes_behind_the_last_data_are_no_fault(self):
        """Some programs and copies fill a file with zeros up to a multiple of 4096: public .lif files have up to 3589
        zeros behind their last block. A .czi ends with a table of attachments that is mostly empty."""
        more = {"lif, last block empty": (".lif", lif((700, 0))), "lif without images": (".lif", lif(())),
                "czi with attachments": (".czi", czi() + segment(b"ZISRAWATTDIR", b"\0" * 9000)),
                "nd2 of whole pages": (".nd2", nd2(3))}
        for name, (ext, data) in {**WHOLE, **more}.items():
            if name == "lif without images":                                # its XML text names no block: see below
                continue
            for n in (1, 7, 8, 39, 40, 41, 100, -len(data) % 4096, 3 * co.ZERO_RUN):
                for what, tail in (("zeros", b"\0" * n), ("other bytes", b"\x2a" * n)):
                    with self.subTest(name, more=what, bytes=n):
                        r = look(data + tail, ext)
                        self.assertEqual((r["outcome"], r["warning"], r["missing_bytes"]), ("complete", "", None), r)
        r = look(lif() + b"\0" * 2835, ".lif")
        self.assertEqual(r["reason"], "4 blocks, all that the XML text names; 2,835 more bytes follow the last one")
        r = look(nd2(3) + b"\0" * 100, ".nd2")
        self.assertEqual(r["reason"], "the chunk map stands behind 3 images; 100 more bytes follow it")
        # nothing in the file says that there is no other block
        self.assertEqual(look(lif(()) + b"\0" * 100, ".lif")["outcome"], "incomplete")


class TestDamagedFiles(unittest.TestCase):
    def test_a_file_cut_at_any_length_is_never_complete(self):
        for name, (ext, data) in WHOLE.items():
            seen = {}
            for n in range(len(data)):
                r = look(data[:n], ext)
                seen[r["outcome"]] = seen.get(r["outcome"], 0) + 1
                self.assertNotEqual(r["outcome"], "complete", (name, n, r))
                if r["missing_bytes"] is not None:
                    self.assertGreater(r["missing_bytes"], 0, (name, n, r))
            # only a stump that shows no known structure is "not checked"; an .nd2 can end between two chunks
            self.assertGreater(seen["incomplete"] + (seen.get("not closed", 0) if name == "nd2" else 0),
                               0.9 * len(data), (name, seen))
            self.assertLessEqual(seen.get("not closed", 0), 2, (name, seen))   # after each of the two images

    def test_zeros_from_any_byte_on_never_raise(self):
        """A copy of full size whose end was not filled gives a result, wherever the zeros begin (also inside a tag of a
        .lsm): an exception would end the run for every other file."""
        for ext, data in ((".lif", lif()), (".lsm", lsm()), (".lsm", lsm("lzw")), (".czi", czi()), (".ets", ets())):
            for n in range(len(data)):
                self.assertIn(look(data[:n] + bytes(len(data) - n), ext)["outcome"],
                              ("complete", "incomplete", "not checked", "ends in zeros", "not closed"), (ext, n))

    def test_missing_bytes_of_a_cut_image(self):
        r = look(lif((700, 900))[:-250], ".lif")
        self.assertEqual((r["outcome"], r["missing_bytes"]), ("incomplete", 250), r)
        self.assertIn("MemBlock_1", r["reason"])

    def test_an_end_of_zeros(self):
        for name, (ext, data) in WHOLE.items():
            for n in (1, 100, len(data) // 2):
                with self.subTest(name, zeros=n):
                    r = look(data[:-n] + b"\0" * n, ext)
                    if ext in (".czi", ".nd2", ".ets", ".oir") and "TIFF" not in name and n >= 100:
                        self.assertEqual(r["outcome"], "incomplete", r)       # the structure at the end is gone
                    else:
                        self.assertNotEqual(r["outcome"], "not checked", r)
        big = lif((700, 3 * co.ZERO_RUN))
        r = look(big[:-2 * co.ZERO_RUN] + b"\0" * 2 * co.ZERO_RUN, ".lif")
        self.assertEqual((r["outcome"], r["zero_bytes_at_end"]), ("ends in zeros", 2 * co.ZERO_RUN))
        self.assertIn("unfilled end of a copy that stopped", r["warning"])

    def test_an_oir_shorter_than_its_header_says(self):
        """Bio-Formats gives fewer planes, or black ones, for such a file, and no error."""
        data = oir()
        r = look(data[:900], ".oir")
        self.assertEqual((r["outcome"], r["missing_bytes"]), ("incomplete", len(data) - 900), r)
        self.assertIn(f"the file header gives {len(data):,} bytes, the file has 900", r["reason"])
        r = look(data[:900] + bytes(len(data) - 900), ".oir")                # full size, not filled
        self.assertEqual(r["outcome"], "incomplete", r)
        self.assertIn(f"no index of the blocks stands at byte {struct.unpack_from('<q', data, 40)[0]:,}", r["reason"])
        for at in (32, 40, 48):                                              # a head of another kind is not refused
            other = data[:at] + struct.pack("<q", 10 ** 6) + data[at + 8:]
            self.assertEqual(look(other, ".oir")["outcome"], "not checked", at)

    def test_an_nd2_without_its_index(self):
        """Not closed by the recording program: every chunk is whole, so nothing is refused, but a warning is given."""
        data = nd2(3, closed=False)
        r = look(data, ".nd2")
        self.assertEqual((r["outcome"], r["missing_bytes"]), ("not closed", None), r)
        self.assertIn("The 3 image blocks in it are whole", r["warning"])
        self.assertIn(r["outcome"], co.TO_LOOK_AT)
        r = look(data[:-30], ".nd2")
        self.assertEqual((r["outcome"], r["missing_bytes"]), ("incomplete", 30), r)
        self.assertIn("ImageDataSeq|2 (chunk 5) ends at byte", r["reason"])
        r = look(data[:4096] + b"\0" * 5000, ".nd2")                          # full size, not filled
        self.assertEqual(r["outcome"], "incomplete", r)
        self.assertIn("no chunk stands at byte 4,096", r["reason"])
        r = look(nd2()[:-40] + b"\0" * 40, ".nd2")                            # it was closed: the index is damaged
        self.assertEqual((r["outcome"], r["reason"]), ("incomplete", "the index of the file (chunk map) is damaged"))
        with mock.patch.object(co, "MOST_CHUNKS", 2):
            self.assertEqual(look(data, ".nd2")["outcome"], "not checked")
        for name, n in ((b"ImageDataSeq|9!", 5000), (b"ImageDataSeq|9!", 9000)):   # whole chunks, the last one black
            self.assertEqual(look(data + nd2_chunk(name, b"\0" * n), ".nd2")["outcome"], "ends in zeros")

    def test_an_nd2_cut_behind_its_images(self):
        """The chunk with the width, height and channels of the images can stand behind them. A copy that stopped before it
        is refused: without it Bio-Formats gave one image of 3840 x 3840 in the place of three channels of 1920 x 2560."""
        whole = nd2(3, behind=True)
        self.assertEqual(look(whole, ".nd2")["outcome"], "complete")
        size, index = whole.index(b"ImageAttributesLV!") - 16, whole.index(b"ND2 FILEMAP") - 16
        for at in (size, size - 700 - 64):                                    # behind the last image, and before it
            r = look(whole[:at], ".nd2")
            self.assertEqual(r["outcome"], "incomplete", (at, r))
            self.assertIn("ImageAttributesLV) is missing", r["reason"])
        r = look(whole[:index], ".nd2")                                       # only the index is missing: no image is
        self.assertEqual(r["outcome"], "not closed", r)

    def test_an_nd2_whose_unfilled_end_is_short(self):
        """A limit: zeros from the end of a whole chunk to the end of the file, less than up to the next multiple of
        4096, are the space that an .nd2 leaves between two chunks. Not refused, but never "complete"."""
        data = nd2(3, closed=False)
        r = look(data + b"\0" * 300, ".nd2")
        self.assertEqual(r["outcome"], "not closed", r)
        self.assertNotEqual(r["warning"], "")
        r = look(data + b"\0" * (-len(data) % 4096 + 4096), ".nd2")           # one block more: a chunk is missing
        self.assertEqual(r["outcome"], "incomplete", r)

    def strips_of(self, data):
        """(position, image number) of every strip, in the order of the file."""
        import tifffile
        with tifffile.TiffFile(io.BytesIO(data)) as tf:
            return sorted((at, i + 1) for i, page in enumerate(tf.pages) for at in page.dataoffsets)

    def test_a_compressed_lsm_with_a_strip_that_was_not_filled(self):
        """Its lengths cannot be used, but compressed data never begin with zeros: zeros from any strip on are found."""
        data = lsm("zlib")
        for at, image in self.strips_of(data)[1:]:
            with self.subTest(at=at):
                r = look(data[:at] + b"\0" * (len(data) - at), ".lsm")
                self.assertEqual(r["outcome"], "incomplete", r)      # (or a directory behind it is named as empty)
                r = look(data[:at] + b"\0" * co.ZERO_START + data[at + co.ZERO_START:], ".lsm")   # a hole, the rest is there
                self.assertEqual(r["outcome"], "incomplete", r)
                self.assertIn(f"image {image} at byte {at:,}", r["reason"])
        for kind in ("zlib", "lzw"):
            self.assertEqual(look(lsm(kind), ".lsm")["outcome"], "complete", kind)
        plain, (at, _) = lsm(), self.strips_of(lsm())[-1]
        self.assertNotEqual(look(plain[:at] + b"\0" * 16 + plain[at + 16:], ".lsm")["outcome"], "incomplete")   # black pixels

    def test_a_compressed_lsm_with_zeros_inside_its_last_strip(self):
        """Zeros that begin inside the last compressed strip: a warning as for every format, since nothing tells where
        that strip ends. Before, the strip counted as one byte long and the zeros behind it as outside the data."""
        import tifffile
        b = io.BytesIO()
        with tifffile.TiffWriter(b, bigtiff=False, byteorder="<") as tw:
            for i in range(2):
                tw.write(RNG.integers(1, 255, size=(64, 400), dtype=np.uint8), rowsperstrip=64, compression="zlib",
                         metadata=None, contiguous=False)
        data = b.getvalue()
        at, _ = self.strips_of(data)[-1]
        self.assertGreater(len(data) - at, 3 * co.ZERO_RUN)
        self.assertEqual(look(data, ".lsm")["outcome"], "complete")
        r = look(data[:at + 100] + b"\0" * (len(data) - at - 100), ".lsm")
        self.assertEqual(r["outcome"], "ends in zeros", r)
        self.assertIn("unfilled end of a copy that stopped", r["warning"])

    def test_a_compressed_lsm_cut_inside_its_last_strip_is_not_found(self):
        """The limit that KNOWN_ISSUES 54 names: only the first byte of a compressed strip is known to be needed."""
        data = lsm("zlib")
        at, _ = self.strips_of(data)[-1]
        self.assertEqual(look(data[:at], ".lsm")["outcome"], "incomplete")
        self.assertEqual(look(data[:at + 1], ".lsm")["outcome"], "complete")

    def test_a_lif_file_that_ends_between_two_blocks(self):
        """Its chain of blocks is whole: only the XML text knows of the others."""
        data = lif((700, 0, 900))
        end = data.rindex(struct.pack("<i", 0x70))                          # where the last block begins
        r = look(data[:end], ".lif")
        self.assertEqual((r["outcome"], r["missing_bytes"]), ("incomplete", 900), r)
        self.assertIn("the first is MemBlock_2 (900 bytes)", r["reason"])

    def test_a_file_cut_between_two_blocks_and_filled_with_zeros(self):
        """The same zeros as behind a complete file, but blocks are missing: the .lif names them. An .nd2 without its
        index does not say how many images it had: it is never "complete" either."""
        for old in (False, True):
            data = lif((700, 0, 900, 300), old=old)
            heads = [i for i in range(len(data)) if data[i:i + 4] == struct.pack("<i", 0x70)
                     and data[i + 8:i + 9] == b"\x2a"][1:]
            self.assertEqual(len(heads), 4)
            for at, missing in zip(heads, (1900, 1200, 1200, 300)):
                for n in (0, 1, 8, 100, -at % 4096, 3 * co.ZERO_RUN):
                    r = look(data[:at] + b"\0" * n, ".lif")
                    self.assertEqual((r["outcome"], r["missing_bytes"]), ("incomplete", missing), (at, n, r))
        data = nd2(3, closed=False)
        cuts = [i for i in range(1, len(data)) if data[i:i + 4] == b"\xda\xce\xbe\x0a"] + [len(data)]
        for at in cuts:
            for n in (0, 1, 100, -at % 4096, 3 * co.ZERO_RUN):
                self.assertIn(look(data[:at] + b"\0" * n, ".nd2")["outcome"], ("not closed", "incomplete"), (at, n))
        whole = nd2(3)                                                       # cut inside the index, then filled
        for at in range(whole.rindex(b"\xda\xce\xbe\x0a") + 1, len(whole)):
            r = look(whole[:at] + b"\0" * (len(whole) - at + 100), ".nd2")
            # the last bytes of the position of the index are zeros anyway; without its first bytes there is no index
            allowed = ("complete",) if not whole[at:].strip(b"\0") else ("incomplete", "not closed")
            self.assertIn(r["outcome"], allowed, (at, r))

    def test_a_block_of_a_lif_file_that_stands_elsewhere(self):
        data = lif((700, 900))
        at = data.index(struct.pack("<i", 0x70), 200)
        r = look(data[:at] + b"\0\0\0\0" + data[at + 4:], ".lif")
        self.assertEqual(r["outcome"], "incomplete")
        self.assertIn("no block stands at byte", r["reason"])


class TestUnknownFiles(unittest.TestCase):
    def test_another_kind_of_file_is_not_checked(self):
        for ext in co.CHECKS:
            for other in (pixels(5000), b"a note of 32 characters: see DOI", b"PK\x03\x04" + pixels(5000), b"plain text " * 400):
                self.assertEqual(look(other, ext)["outcome"], "not checked", ext)
            for name, (kind, data) in WHOLE.items():
                if kind != ext and (kind, ext) != (".lsm", ".nd2") and "TIFF" not in name:
                    self.assertEqual(look(data, ext)["outcome"], "not checked", (ext, name))

    def test_short_files_and_formats_without_a_check(self):
        for ext in co.CHECKS:
            for n in range(0, 120):
                self.assertIn(look(b"\0" * n, ext)["outcome"], ("incomplete", "not checked"))
            self.assertEqual(look(b"", ext)["outcome"], "incomplete")
        for ext in (".oif", ".vsi", ""):
            self.assertEqual(look(b"", ext)["reason"], "the file is empty")
            self.assertEqual(look(pixels(50), ext)["outcome"], "not checked")
            r = look(b"x" + b"\0" * co.ZERO_RUN, ext)
            self.assertEqual((r["outcome"], r["warning"] != ""), ("ends in zeros", True), ext)


class PathCase(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = d.name

    def path(self, name):
        return os.path.join(self.tmp, name)

    def put(self, name, data):
        p = os.path.join(self.tmp, *name.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(data)
        return p


class TestPaths(PathCase):
    def test_an_oir_is_checked_with_the_files_in_which_it_goes_on(self):
        whole = oir()
        p = self.put("a [1].oir", whole)
        for name in ("a [1]_00001", "a [1]_00002", "a [1]_0001", "a [1]_00001.txt", "b_00001"):
            self.put(name, whole)
        self.assertEqual([os.path.basename(x) for x in co.oir_parts(p)], ["a [1]_00001", "a [1]_00002"])
        self.assertEqual(co.oir_parts(self.path("a [1]_00001")), [])
        r = co.check(p)
        self.assertEqual((r["outcome"], r["warning"], r["file"]), ("complete", "", p))
        second = self.put("a [1]_00002", whole[:-30])
        r = co.check(p)
        self.assertEqual((r["outcome"], r["file"], r["missing_bytes"]), ("incomplete", second, 30))
        os.remove(self.path("a [1]_00001"))
        self.put("a [1]_00002", whole)
        r = co.check(p)
        self.assertEqual(r["outcome"], "complete")
        self.assertIn("goes on in 1 other file(s), the last of them a [1]_00002: at least one is missing", r["warning"])

    def test_extension_in_capitals(self):
        p = self.put("A.LIF", lif()[:-10])
        r = co.check(p)
        self.assertEqual((r["outcome"], r["file"], r["missing_bytes"]), ("incomplete", p, 10))

    def test_a_vsi_is_checked_by_its_ets_files(self):
        v = self.put("s [1].vsi", b"II*\0" + pixels(300))                  # a name with characters of a file pattern
        self.assertEqual(co.check(v)["outcome"], "not checked")              # no .ets file beside it
        self.put("_s [1]_/stack1/frame_t_0.ets", ets())
        self.assertEqual(co.check(v)["outcome"], "complete")
        bad = self.put("_s [1]_/stack10001/frame_t_0.ets", ets()[:-7])
        r = co.check(v)
        self.assertEqual((r["outcome"], r["file"]), ("incomplete", bad))
        zeros = self.put("_s [1]_/stack10001/frame_t_0.ets", b"SIS?" + b"\0" * co.ZERO_RUN)
        r = co.check(v)                                                      # before a file that was found complete
        self.assertEqual((r["outcome"], r["file"]), ("ends in zeros", zeros))

    def test_a_stack_folder_of_a_vsi_without_its_ets_file(self):
        """One image of the .vsi is not there: nothing else says so, because the others are read without an error."""
        v = self.put("s.vsi", b"II*\0" + pixels(300))
        for n in ("stack1", "stack10001"):
            os.makedirs(os.path.join(self.tmp, "_s_", n))
        r = co.check(v)                                                      # no .ets file at all
        self.assertEqual((r["outcome"], r["warning"]), ("not checked", ""))
        self.assertIn("none of its 2 stack folder(s) holds an .ets file", r["reason"])
        self.put("_s_/stack1/frame_t_0.ets", ets())
        r = co.check(v)
        self.assertEqual(r["outcome"], "complete")
        self.assertIn("1 of the 2 stack folders of the .vsi hold no .ets file (stack10001): images can be missing", r["warning"])
        self.put("_s_/stack10001/frame_t_0.ets", ets()[:-7])                 # incomplete is said alone
        self.assertEqual((co.check(v)["outcome"], co.check(v)["warning"]), ("incomplete", ""))
        self.put("_s_/stack10001/frame_t_0.ets", ets())
        os.makedirs(os.path.join(self.tmp, "_s_", "thumbs"))                 # no folder of a stack
        r = co.check(v)
        self.assertEqual((r["outcome"], r["warning"]), ("complete", ""))

    def test_an_ets_file_in_capitals_or_in_a_deeper_folder_is_checked(self):
        for name in ("_a_/stack1/FRAME_T.ETS", "_a_/stack1/level2/frame_t.ets", "_a_/frame_t.ets"):
            with self.subTest(name):
                self.tmp = tempfile.mkdtemp(dir=self.tmp)
                v = self.put("a.vsi", b"II*\0" + pixels(300))
                self.put("_a_/stack1/frame_t_0.ets", ets())
                bad = self.put(name, ets()[:-7])
                r = co.check(v)
                self.assertEqual((r["outcome"], r["file"]), ("incomplete", bad))

    def test_an_ets_file_in_a_folder_that_is_a_link_is_checked(self):
        v = self.put("a.vsi", b"II*\0" + pixels(300))
        self.put("_a_/stack1/frame_t_0.ets", ets())
        self.put("elsewhere/frame_t_0.ets", ets()[:-7])
        link = os.path.join(self.tmp, "_a_", "stack2")
        try:
            os.symlink(os.path.join(self.tmp, "elsewhere"), link, target_is_directory=True)
        except OSError as e:                                                 # Windows without the privilege
            self.skipTest(f"a symbolic link cannot be made here: {e}")
        r = co.check(v)
        self.assertEqual((r["outcome"], r["file"]), ("incomplete", os.path.join(link, "frame_t_0.ets")))
        self.put("elsewhere/frame_t_0.ets", ets())
        os.symlink(os.path.join(self.tmp, "_a_"), os.path.join(self.tmp, "elsewhere", "back"),
                   target_is_directory=True)                                 # a link to a folder above it: no endless walk
        self.assertEqual(co.check(v)["outcome"], "complete")
        self.assertEqual(len(co.pixel_files(v, [])), 2)

    def test_the_tif_files_of_an_oif_are_checked(self):
        """Bio-Formats writes zeros for the rows that a .tif of an .oif lacks, without an error: the .oif is incomplete then."""
        v = self.put("a.oif", "[ProfileSaveInfo]\r\n".encode("utf-16"))
        self.assertEqual(co.check(v)["outcome"], "not checked")                 # without its folder: Bio-Formats refuses it
        self.put("a.oif.files/s_C001.pty", b"\xff\xfe")
        self.put("a.oif.files/._s_C001.tif", b"\0\5\x16\7")                     # a side file of macOS
        for name in ("s_C001Z001.tif", "s_C001Z002.TIF"):
            self.put("a.oif.files/" + name, lsm(pages=1))
        r = co.check(v)
        self.assertEqual((r["outcome"], r["warning"]), ("complete", ""))
        for cut in (0, 4, 60, len(lsm(pages=1)) - 1):
            bad = self.put("a.oif.files/s_C001Z002.TIF", lsm(pages=1)[:cut])
            r = co.check(v)
            self.assertEqual((r["outcome"], r["file"]), ("incomplete", bad), cut)
        self.put("a.oif.files/s_C001Z002.TIF", b"no TIFF, but as long as one" * 9)
        self.assertEqual(co.check(v)["outcome"], "not checked")

    def test_the_text_names_the_file_that_it_is_about(self):
        """1.4.1 said "the last 411,649 bytes of the file are zero" of a public .oif of 63,728 bytes: they are in one of its .tif files, and two more are so."""
        tif, tile = lsm(pages=1), ets()
        for ext, data, folder in ((".oif", tif, "a.oif.files"), (".vsi", tile, "_a_/stack1")):
            source = self.put("a" + ext, b"x" * 40)
            for n in "123":
                self.put(f"{folder}/f_{n}{'.tif' if ext == '.oif' else '.ets'}", data)
            name = {n: f"{folder}/f_{n}{'.tif' if ext == '.oif' else '.ets'}" for n in "123"}
            said = lambda key: co.check(source)[key].replace(os.sep, "/")
            with self.subTest(ext):
                self.assertEqual(said("warning"), "")
                self.put(name["2"], data[:-9])
                self.assertTrue(said("reason").startswith(name["2"] + ": "), said("reason"))
                self.put(name["3"], data[:-9])
                self.assertTrue(said("reason").startswith(name["2"] + " (and 1 other file with the outcome 'incomplete'): "), said("reason"))
                for n in "123":
                    self.put(name[n], b"no known kind of file" + b"\0" * (co.ZERO_RUN + int(n)))
                self.assertTrue(said("warning").startswith(name["1"] + " (and 2 other files with the outcome 'ends in zeros'): the last "
                                                           f"{co.ZERO_RUN + 1:,} bytes of the file are zero"), said("warning"))
        alone = self.put("a.lif", b"no known kind of file" + b"\0" * co.ZERO_RUN)               # a file by itself: as before
        self.assertTrue(co.check(alone)["warning"].startswith(f"the last {co.ZERO_RUN:,} bytes of the file are zero"))
        self.assertTrue(co.check(self.put("b.lif", lif()[:-10]))["reason"].startswith("the pixel data of "))

    def test_the_side_files_of_macos_are_no_ets_files(self):
        v = self.put("a.vsi", b"II*\0" + pixels(300))
        self.put("_a_/stack1/frame_t_0.ets", ets())
        self.put("_a_/stack1/._frame_t_0.ets", b"\0\5\x16\7" + b"\0" * 4092)
        self.assertEqual(co.check(v)["outcome"], "complete")

    def test_an_incomplete_ets_file_is_found_beside_one_that_cannot_be_read(self):
        """Without an incomplete file the error is raised: a source of which a part was not read is never complete."""
        v = self.put("a.vsi", b"II*\0" + pixels(300))
        locked = self.put("_a_/stack1/frame_t_0.ets", ets())
        other = self.put("_a_/stack2/frame_t_0.ets", ets()[:-7])
        real_open, real_scandir = open, os.scandir

        def no_open(p, *a, **k):
            if p == locked:
                raise PermissionError(13, "the file is in use")
            return real_open(p, *a, **k)

        def no_list(p):
            if os.path.basename(p) == "stack1":
                raise PermissionError(13, "access is denied")
            return real_scandir(p)
        for name, change in (("a file", mock.patch("builtins.open", no_open)),
                             ("a folder", mock.patch.object(os, "scandir", no_list))):
            with self.subTest(name):
                self.put("_a_/stack2/frame_t_0.ets", ets()[:-7])
                with change:
                    r = co.check(v)
                self.assertEqual((r["outcome"], r["file"]), ("incomplete", other))
                self.put("_a_/stack2/frame_t_0.ets", ets())
                with change, self.assertRaises(PermissionError):
                    co.check(v)

    def test_a_file_is_not_changed(self):
        p = self.put("a.czi", czi())
        before = os.stat(p).st_mtime_ns
        co.check(p)
        with open(p, "rb") as fh:
            self.assertEqual((fh.read()[:10], os.stat(p).st_mtime_ns), (b"ZISRAWFILE", before))


class TestOlympusTextAndCompoundFile(PathCase):
    """Known issue 709."""

    def test_an_oib_that_was_cut_anywhere(self):
        for data in (oib(), oib(shift=12), oib(3, tables=112)):
            self.assertEqual(look(data, ".oib")["outcome"], "complete")
            for n in (0, 1, 8, 80, 511, 512, 700, len(data) // 2, len(data) - 600, len(data) - 1):
                r = look(data[:n], ".oib")
                self.assertEqual(r["outcome"], "incomplete", (n, r))
        whole = oib(free=2)                                                     # sectors behind the last one in use can be missing
        self.assertEqual([look(whole[:len(whole) - k], ".oib")["outcome"] for k in (0, 700, 1024, 1025)], ["complete"] * 3 + ["incomplete"])

    def test_an_oib_whose_last_sector_is_not_filled(self):
        """A public file (Zenodo 25391263) ends with the last byte of its last stream, 3,386 bytes before the end of the sector."""
        for shift, length in ((12, 3 * 4096 + 710), (9, 20 * 512 + 25), (12, 2 * 4096)):
            whole, n = oib_stream_last(length, shift), 1 << shift
            unused = -length % n
            for cut, outcome, missing in ((0, "complete", None), (unused, "complete", None), (unused // 2, "complete", None), (unused + 1, "incomplete", 1),
                                          (unused + 9, "incomplete", 9), (unused + n, "incomplete", None)):
                with self.subTest(shift=shift, length=length, cut=cut):
                    r = look(whole[:len(whole) - cut], ".oib")
                    self.assertEqual(r["outcome"], outcome, r)
                    if missing:
                        self.assertEqual(r["missing_bytes"], missing, r)
        behind = oib_stream_last(9000, in_directory=True)                       # the last sector holds the directory: all of it is needed
        self.assertEqual([look(behind[:len(behind) - k], ".oib")["outcome"] for k in (0, 1)], ["complete", "incomplete"])

    def test_an_oif_whose_text_was_cut(self):
        """Its pixels lie in other files, and those are whole."""
        text = '[Axis 0 Parameters Common]\r\nAxisCode="X"\r\n[ProfileSaveInfo]\r\nIniFileName0="a.oif.files\\s_C001.pty"\r\n[Version Info]\r\nSystemName="FLUOVIEW FV1000"\r\nA=1\r\n'
        self.put("a.oif.files/s_C001.tif", lsm(pages=1))
        for code in ("utf-16", "latin-1"):
            whole = text.encode(code)
            self.assertEqual(co.check(self.put("a.oif", whole))["outcome"], "complete")
            self.assertEqual(co.check(self.put("a.oif", whole[:-2]))["outcome"], "incomplete" if code == "utf-16" and len(whole[:-2]) % 2 else "complete")
            width = 2 if code == "utf-16" else 1
            for n in (0, 1, 3, 10 * width, (text.index("[ProfileSaveInfo]") + 0) * width + (width == 2) * 2, (text.index("FLUOVIEW") + 3) * width, len(whole) - 4 * width - 4 * width):
                r = co.check(self.put("a.oif", whole[:n]))
                self.assertEqual(r["outcome"], "incomplete", (code, n, r))
                self.assertTrue(r["file"].endswith("a.oif"))

    def test_an_empty_vsi_beside_whole_pixel_files(self):
        self.put("_a_/stack1/frame_t.ets", ets())
        r = co.check(self.put("a.vsi", b""))
        self.assertEqual((r["outcome"], r["reason"]), ("incomplete", "the file is empty"))

    def test_an_ims_and_an_oir_cut_inside_the_head(self):
        for ext, data, most in ((".ims", ims(), 47), (".oir", oir(), 95)):
            for n in (0, 1, 7, 20, most):
                self.assertEqual(look(data[:n], ext)["outcome"], "incomplete", (ext, n))


class TestCheckSourcesTool(PathCase):
    """python -m lmproc.tools.check_sources: the same check for whole folders."""

    def run_tool(self, *argv):
        from lmproc.tools import check_sources as cs
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cs.main([str(a) for a in argv])
        return code, out.getvalue(), err.getvalue()

    def test_lines_table_and_exit_codes(self):
        src, table = os.path.join(self.tmp, "src"), os.path.join(self.tmp, "o", "t.csv")
        self.put("src/a.czi", czi())
        self.put("src/deep/b.nd2", nd2())
        self.put("src/deep/c.oib", pixels(50))
        self.put("src/notes.txt", b"no vendor file")
        code, out, _ = self.run_tool(src)
        self.assertEqual((code, out.splitlines()[-1]), (0, "check_sources: 3 files, 0 incomplete or not readable"), out)
        bad = self.put("src/deep/d.lif", lif()[:-10])
        code, out, _ = self.run_tool(src, "--out", table)
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines()[0].split(": ")[0], f"INCOMPLETE {bad}")
        self.assertIn(".lif: 1 files: 1 incomplete", out)
        with open(table, encoding="utf-8", newline="") as fh:
            rows = {os.path.basename(r["path"]): r for r in csv.DictReader(fh)}
        self.assertEqual({k: r["outcome"] for k, r in rows.items()},
                         {"a.czi": "complete", "b.nd2": "complete", "c.oib": "not checked", "d.lif": "incomplete"})
        self.assertEqual(rows["d.lif"]["missing_bytes"], "10")
        code, out, _ = self.run_tool(src, "--counts", "--out", table)
        self.assertEqual((code, self.tmp in out, "d.lif" in out), (1, False, False), out)
        self.assertEqual(len(os.listdir(os.path.join(self.tmp, "o", "_superseded"))), 1)      # the earlier table

    def test_a_link_that_is_not_followed_is_named(self):
        """Known issue 368: the files behind it were left out without a word, exit code 0."""
        src, far = os.path.join(self.tmp, "src"), os.path.join(self.tmp, "far")
        self.put("src/a.czi", czi())
        self.put("far/b.lif", lif()[:-10])
        self.put("src/p.vsi", b"II*\0" + pixels(300))
        self.put("pix/stack1/frame_t_0.ets", ets())
        try:
            os.symlink(os.path.join(self.tmp, "pix"), os.path.join(src, "_p_"), target_is_directory=True)      # read with its .vsi: not named
            os.symlink(src, os.path.join(src, "back"), target_is_directory=True)                               # looked at anyway: not named
            self.assertEqual(self.run_tool(src)[0], 0)
            os.symlink(far, os.path.join(src, "old"), target_is_directory=True)
        except OSError as e:                                                 # Windows without the privilege
            self.skipTest(f"a symbolic link cannot be made here: {e}")
        code, out, _ = self.run_tool(src)
        self.assertEqual((code, [ln for ln in out.splitlines() if "NOT CHECKED" in ln]),
                         (1, [f"NOT CHECKED {os.path.join(src, 'old')}: a link to {os.path.realpath(far)}, which is not followed: name that folder too"]))
        code, out, _ = self.run_tool(src, "--counts")
        self.assertEqual((code, self.tmp in out, "a link that is not followed" in out), (1, False, True), out)
        code, out, _ = self.run_tool(src, far)
        self.assertEqual((code, "NOT CHECKED" in out, "INCOMPLETE" in out), (1, False, True), out)
        os.rename(far, far + "_2")
        code, out, _ = self.run_tool(src)
        self.assertEqual(code, 1)
        self.assertIn("old: a link to", out)
        self.assertIn("which is not there", out)

    def test_the_table_is_never_written_beside_the_sources(self):
        """Up to 1.4.0 it was, and a table of the user with that name was moved into a new folder _superseded there."""
        whole, notes = self.put("src/deep/a.czi", czi()), self.put("src/deep/notes.csv", b"of the user")
        for paths in ([os.path.join(self.tmp, "src")], [whole]):
            code, out, err = self.run_tool(*paths, "--out", notes)
            self.assertEqual((code, out, "nothing is ever written there" in err), (2, "", True), err)
        self.assertEqual(sorted(os.listdir(os.path.dirname(whole))), ["a.czi", "notes.csv"])
        with open(notes, "rb") as fh:
            self.assertEqual(fh.read(), b"of the user")

    def test_a_vsi_without_pixels_is_named(self):
        for name in ("a", "b"):
            self.put(f"src/{name}.vsi", b"II*\0" + pixels(300))
            os.makedirs(os.path.join(self.tmp, "src", f"_{name}_", "stack1"))
            os.makedirs(os.path.join(self.tmp, "src", f"_{name}_", "stack2"))
        self.put("src/_b_/stack1/frame_t_0.ets", ets())
        code, out, _ = self.run_tool(os.path.join(self.tmp, "src"))
        self.assertEqual(code, 0)
        said = out.splitlines()
        self.assertEqual([x.split(".vsi: ")[0] for x in said[:2]],
                         [f"{w} {os.path.join(self.tmp, 'src', n)}" for w, n in (("NOT CHECKED", "a"), ("WARNING", "b"))])
        self.assertIn("1 of the 2 stack folders", said[1])
        self.assertNotIn("src", self.run_tool(os.path.join(self.tmp, "src"), "--counts")[1])

    def test_a_named_file_of_another_kind_is_not_checked(self):
        """KNOWN_ISSUES 57: exit code 1, as for a folder that holds only such files."""
        text, whole = self.put("s/notes.txt", b"x" * 50), self.put("s/a.czi", czi())
        code, out, _ = self.run_tool(text)
        self.assertEqual((code, out.splitlines()[0][:12]), (1, "NOT CHECKED "), out)
        self.assertIn("NOT CHECKED: no vendor file found", out)
        code, out, _ = self.run_tool(text, whole)                        # it is named, and the other one counts
        self.assertEqual((code, f"NOT CHECKED {text}" in out), (0, True), out)

    def test_a_named_ets_file_is_checked(self):
        """INCOMPLETE names the .ets file of a .vsi: the copy that replaces it can be checked by itself."""
        whole, cut = self.put("s/_a_/stack1/frame_t_0.ets", ets()), self.put("s/_a_/stack2/frame_t_0.ets", ets()[:-7])
        code, out, _ = self.run_tool(whole)
        self.assertEqual((code, "NOT CHECKED" in out, "1 files, 0 incomplete" in out), (0, False, True), out)
        code, out, _ = self.run_tool(cut)
        self.assertEqual((code, "NOT CHECKED" in out, out.startswith("INCOMPLETE")), (1, False, True), out)

    def test_nothing_checked_is_1_and_a_wrong_call_is_2(self):
        code, out, _ = self.run_tool(self.put("empty/x.txt", b"x") and os.path.join(self.tmp, "empty"))
        self.assertEqual(code, 1)
        self.assertIn("NOT CHECKED", out)
        self.assertEqual(self.run_tool(os.path.join(self.tmp, "absent"))[0], 2)
        self.assertEqual(self.run_tool(self.tmp, "--out", os.path.join(os.path.dirname(co.__file__), "t.csv"))[0], 2)

    def test_out_is_never_a_source_file_or_a_folder(self):
        data = czi()
        p = self.put("s/a.czi", data)
        os.makedirs(os.path.join(self.tmp, "d.csv"))
        for out in (p, os.path.join(self.tmp, "d.csv"), os.path.join(self.tmp, "s"), os.path.join(self.tmp, "new.txt")):
            code, _, err = self.run_tool(p, "--out", out)
            self.assertEqual(code, 2, out)
            self.assertIn("must be the name of a file that ends in .csv", err)
        with open(p, "rb") as fh:
            self.assertEqual(fh.read(), data)
        self.assertEqual(sorted(os.listdir(self.tmp)), ["d.csv", "s"])
        self.assertEqual(os.listdir(os.path.join(self.tmp, "s")), ["a.czi"])

    def test_a_file_that_cannot_be_read(self):
        self.put("s/a.czi", czi())
        with mock.patch.object(co, "check", side_effect=PermissionError("locked")):
            code, out, _ = self.run_tool(os.path.join(self.tmp, "s"))
        self.assertEqual(code, 1)
        self.assertIn("ERROR ", out)
        self.assertIn("locked", out)


if __name__ == "__main__":
    unittest.main()
