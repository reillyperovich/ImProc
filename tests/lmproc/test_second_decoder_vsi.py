# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""lmproc.second_decode.VsiReader: the second decode of a cellSens .vsi, on small .vsi and .ets files that are made here (no Bio-Formats, no Java).

What is tested
    tiles are put at the column and row that the table gives them, cut at the right and lower edge, and what is not stored has the colour of the
    background; Z, time and channel by what the .vsi calls each axis, in any order; colour stored blue first; JPEG, JPEG 2000 (with loss: rounding) and PNG; the picture inside
    the .vsi by its page; every changed pixel, exchanged tile and exchanged plane is a mismatch; what is not known is "not compared"; damage never stops the program.
The same was done on public files with Bio-Formats 9.0.0: see docs/lmproc/WORKFLOW.md.

    python -m unittest discover -s tests/lmproc -p test_second_decoder_vsi.py -v      (repository root, env lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import hashlib
import itertools
import os
import random
import struct
import sys
import tempfile
import types
import unittest

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lmproc import second_decode as sd, verify as V, vsi_pixel_size as vp  # noqa: E402
from test_vsi_pixel_size import MICRON, VOLUME, text, value, volume  # noqa: E402

TYPES = {"int8": 1, "uint8": 2, "int16": 3, "uint16": 4, "int32": 5, "uint32": 6, "float32": 9}
KINDS = {"Z": 1, "T": 2, "L": 3, "C": 4}


def image(stack, width, height, axes=""):
    """One image of the list in a .vsi, whose further axes are `axes` ("TZC")."""
    box = (2002, VOLUME, volume((2018, VOLUME | 1, volume((2053, 259, struct.pack("<4i", 0, 0, width, height))))), 0)
    said = (2005, VOLUME | 1, volume((2019, 260, struct.pack("<2d", 0.5, 0.5)), (2020, 13, text(MICRON)), (2030, 8192, text("a"))))
    more = [(2007, VOLUME, volume((2008, VOLUME | 1, volume((2023, 5, struct.pack("<i", KINDS[a])), (2013, *value(MICRON, 1.0))), 0)), i) for i, a in enumerate(axes)]
    return 2001, VOLUME, volume(box, said, *more), stack


def vsi(images, pages=()) -> bytes:
    """The .vsi with its tree and TIFF pages, each a uint8 array (Y, X) or (Y, X, 3), not compressed."""
    tree = volume((2000, VOLUME, volume(*images), 0))
    out, at = b"", 8 + len(tree)
    for i, a in enumerate(pages):
        n, data = a.shape[2] if a.ndim == 3 else 1, a.tobytes()
        data += b"\0" * (len(data) % 2)
        tags = [(256, 4, a.shape[1]), (257, 4, a.shape[0]), (258, 3, 8), (259, 3, 1), (262, 3, 2 if n == 3 else 1), (273, 4, at + len(out)), (277, 3, n), (278, 4, a.shape[0]), (279, 4, a.size)]
        head = struct.pack("<H", len(tags)) + b"".join(struct.pack("<HHII", t, k, 1, v) for t, k, v in tags)
        here = at + len(out) + len(data)
        out += data + head + struct.pack("<I", 0)
        if i:
            out = out[:link] + struct.pack("<I", here) + out[link + 4:]
        else:
            first = here
        link = len(out) - 4
    return b"II*\0" + struct.pack("<I", first if pages else 0) + tree + out


def ets(planes, tile=(16, 12), code=None, compression=0, background=(), without=(), levels=False, blue_first=False, order=None, own=None):
    """An .ets file. planes: {further axes: array (Y, X) or (Y, X, samples)}; without: {(further axes, column, row)} that are not stored; code: encodes a tile."""
    (tx, ty), rows, body = tile, [], b""
    first = next(iter(planes.values()))
    samples, dtype = first.shape[2] if first.ndim == 3 else 1, first.dtype
    begin = 64 + 228
    for further, a in planes.items():
        a = a.reshape(*a.shape[:2], samples)
        for r, c in itertools.product(range(-(-a.shape[0] // ty)), range(-(-a.shape[1] // tx))):
            if (further, c, r) in without:
                continue
            whole = np.zeros((ty, tx, samples), dtype)
            part = a[r * ty:(r + 1) * ty, c * tx:(c + 1) * tx]
            whole[:part.shape[0], :part.shape[1]] = part
            if blue_first and samples == 3:
                whole = whole[:, :, ::-1]
            data = whole.tobytes() if code is None else code(whole[:, :, 0] if samples == 1 else whole)
            rows.append(((c, r, *further, *((0,) if levels else ())), begin + len(body), len(data)))
            body += data
    if levels:
        rows.append(((0,) * (len(rows[0][0]) - 1) + (1,), begin + len(body), 0))
    if order:
        order.shuffle(rows)
    table = b"".join(struct.pack(f"<i{len(p)}iqii", 0, *p, at, n, 0) for p, at, n in rows)
    second = b"ETS\0" + struct.pack("<9i", 0x30006 if own else 0x30003, TYPES[dtype.name], samples, 4, compression, 90, tx, ty, 1)
    second = second.ljust(108, b"\0") + np.array(background or [0] * samples, dtype).tobytes()
    second = second.ljust(148, b"\0") + struct.pack("<2i", int(blue_first), int(levels))
    second = second.ljust(184, b"\0") + struct.pack("<3i", 2 if own else 0, *(own or (0, 0)))
    head = b"SIS\0" + struct.pack("<iiiqiiqi", 64, 2, len(rows[0][0]), 64, 228, 0, begin + len(body), len(rows))
    return head.ljust(64, b"\0") + second.ljust(228, b"\0") + body + table


def sha(a) -> str:
    return hashlib.sha256(np.ascontiguousarray(a).tobytes()).hexdigest()


class Vsi(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path, self.r = os.path.join(tmp.name, "s.vsi"), np.random.default_rng(3)

    def put(self, list_of_images, files, pages=()):
        with open(self.path, "wb") as f:
            f.write(vsi(list_of_images, pages))
        self.files = []
        for n, data in files.items():
            d = os.path.join(os.path.dirname(self.path), "_s_", f"stack{n}")
            os.makedirs(d, exist_ok=True)
            self.files.append(os.path.join(d, "frame_t.ets"))
            with open(self.files[-1], "wb") as f:
                f.write(data)

    def decode(self, planes, zct=((0, 0, 0),), series=0, more=None, **sizes):
        """The record for these planes, as Bio-Formats would give them."""
        a = planes[0]
        rgb = a.shape[2] if a.ndim == 3 else 1
        info = dict(series=series, size_x=a.shape[1], size_y=a.shape[0], size_z=sizes.get("Z", 1), size_c=sizes.get("C", 1) * rgb, size_t=sizes.get("T", 1), rgb_channel_count=rgb,
                    pixel_type={"float32": "float"}.get(a.dtype.name, a.dtype.name))
        return V.second_decoder_check(self.path, ".vsi", info, list(zct), [sha(p) for p in planes], source_facts={"pixel_files": self.files, **(more or {})})

    def test_tiles_of_every_type_are_put_at_their_places(self):
        for name in TYPES:
            for shape in ((12, 16), (13, 17), (40, 50), (5, 7), (24, 32)):
                a = self.r.integers(0, 100, shape).astype(name)
                with self.subTest(name, shape=shape):
                    self.put([image(1, shape[1], shape[0])], {1: ets({(): a}, order=random.Random(1), levels=True)})
                    rec = self.decode([a])
                    self.assertEqual((rec["status"], rec["planes"], rec["compression"]), ("identical", 1, ["none"]), rec)
                    self.assertNotIn("warning", rec)
                    b = a.copy()
                    b[-1, -1] += 1
                    self.assertEqual(self.decode([b])["status"], "MISMATCH")

    def test_planes_by_the_names_of_the_axes(self):
        size = {"Z": 3, "C": 2, "T": 2}
        zct = [(z, c, t) for t in range(2) for c in range(2) for z in range(3)]
        for axes in itertools.permutations("ZCT"):
            stack = {p: self.r.integers(0, 60000, (20, 30), "uint16") for p in itertools.product(*(range(size[a]) for a in axes))}
            planes = [stack[tuple({"Z": z, "C": c, "T": t}[a] for a in axes)] for z, c, t in zct]
            with self.subTest(axes):
                self.put([image(1, 30, 20, "".join(axes))], {1: ets(stack, order=random.Random(2))})
                rec = self.decode(planes, zct, **size)
                self.assertEqual((rec["status"], rec["planes"]), ("identical", 12), rec)
                planes[4], planes[5] = planes[5], planes[4]
                rec = self.decode(planes, zct, **size)
                self.assertEqual((rec["status"], [m["plane"] for m in rec["mismatched_planes"]]), ("MISMATCH", [4, 5]))

    def test_an_axis_without_a_known_name_is_not_compared(self):
        planes = [self.r.integers(0, 9, (20, 30), "uint8") for _ in range(2)]
        for axes, text_ in (("", "axis 1 is not named"), ("L", "axis 1 is 3")):
            self.put([image(1, 30, 20, axes)], {1: ets({(0,): planes[0], (1,): planes[1]})})
            rec = self.decode(planes, [(0, 0, 0), (1, 0, 0)], Z=2)
            self.assertEqual((rec["status"], rec["passed"]), ("not compared", None))
            self.assertIn(text_, rec["reason"])
        self.put([image(1, 30, 20, "Z")], {1: ets({(0,): planes[0], (1,): planes[1]})})
        rec = self.decode(planes[:1])                                        # Bio-Formats gives one plane of two
        self.assertEqual(rec["status"], "not compared")
        self.assertIn("the file holds 2 plane(s) along Z, and Bio-Formats gives 1", rec["reason"])
        self.assertIn("look at the image", rec["warning"])

    def test_colour_and_what_is_not_stored(self):
        a = self.r.integers(0, 256, (30, 40, 3), "uint8")
        b = a.copy()
        b[12:24, 16:32] = 255, 254, 253
        for blue_first in (False, True):
            self.put([image(1, 40, 30)], {1: ets({(): a}, background=(255, 254, 253), without={((), 1, 1)}, blue_first=blue_first)})
            rec = self.decode([b])
            self.assertEqual((rec["status"], rec.get("planes_incomplete")), ("identical", 1), rec)
            self.assertIn("1 of 9 tiles missing", rec["warning"])
            self.assertEqual(self.decode([a])["status"], "MISMATCH")

    def test_a_plane_without_a_tile_is_the_background(self):
        """Bio-Formats gives the background that the file states, 4095 in a public recording, and not zeros."""
        a = self.r.integers(0, 4000, (30, 40), "uint16")
        self.put([image(1, 40, 30, "Z")], {1: ets({(0,): a, (1,): a}, background=(4095,), without={((0,), c, r) for c in range(3) for r in range(3)})})
        rec = self.decode([np.full_like(a, 4095), a], [(0, 0, 0), (1, 0, 0)], Z=2)
        self.assertEqual((rec["status"], rec["planes_not_recorded"], rec["planes"]), ("identical", 1, 1), rec)
        self.assertIn("1 of the 2 planes are not in the file", rec["warning"])
        self.assertIn("the background that the file states (4095)", rec["warning"])
        self.assertEqual(self.decode([a, a], [(0, 0, 0), (1, 0, 0)], Z=2)["status"], "MISMATCH")

    def test_an_image_without_any_tile(self):
        """Known issue 703: a scan that was cancelled. The .ets file ends behind its two heads, where its table of no tiles begins, and Bio-Formats gives a white image."""
        a = np.full((30, 40, 3), 255, "uint8")
        data = ets({(): a}, background=(255, 255, 255))
        empty = data[:32] + struct.pack("<qi", 292, 0) + data[44:292]                # 292: 64 and 228 bytes of the two heads
        self.assertEqual(len(empty), 292)
        for n in (1, 2):
            self.put([image(1, 40, 30, "Z" * (n - 1))], {1: empty})
            rec = self.decode([a] * n, [(z, 0, 0) for z in range(n)], Z=n)
            self.assertEqual((rec["status"], rec["passed"], rec.get("planes_not_recorded")), ("not compared", None, n), rec)
            self.assertIn(f"{n} of the {n} planes are not in the file", rec["warning"])
        self.assertEqual(self.decode([self.r.integers(0, 9, a.shape, "uint8")] * 2, [(0, 0, 0), (1, 0, 0)], Z=2)["status"], "MISMATCH")

    def test_a_wrong_position_and_lost_parts_of_a_tile(self):
        import imagecodecs as ic
        a = self.r.integers(0, 256, (30, 40), "uint8")
        good = ets({(): a})
        at, = struct.unpack("<q", good[32:40])
        for step in (1, -1, 100):                                            # both readers would take the same wrong bytes
            data = bytearray(good)
            place = at + 28 * 4 + 12
            data[place:place + 8] = struct.pack("<q", struct.unpack("<q", good[place:place + 8])[0] + step)
            self.put([image(1, 40, 30)], {1: bytes(data)})
            rec = self.decode([a])
            self.assertEqual((rec["status"], rec["planes_unreadable"]), ("not compared", 1), rec)
            self.assertIn("look at the image", rec["warning"])
        big = self.r.integers(0, 256, (200, 200, 3), "uint8")
        jpeg = ic.jpeg8_encode(big, 95)
        for n, damaged in ((sd.ZEROS["JPEG"], True), (sd.ZEROS["JPEG"] - 1, False)):
            data = jpeg[:9000] + b"\0" * n + (b"\1" + jpeg[9001 + n:])
            self.put([image(1, 200, 200)], {1: ets({(): big}, tile=(200, 200), code=lambda t, d=data: d, compression=2)})
            rec = self.decode([ic.jpeg8_decode(data)])                       # the library gives pixels, and Bio-Formats uses the same one
            self.assertEqual(rec["status"], "not compared" if damaged else "identical", rec)
            self.assertEqual("zeros in a row" in rec["reason"], damaged)

    def test_zeros_that_are_no_loss(self):
        import imagecodecs as ic
        flat = np.zeros((2048, 2048), "uint8")
        beside = self.r.integers(0, 65536, (300, 2000, 3)).astype("uint16")
        beside[200:] = 0                                                     # noise beside black: more than 1,000 zeros in a good JPEG XR tile
        self.assertGreater(bytes(ic.jpegxr_encode(beside)).count(b"\0" * 600), 0)
        self.assertEqual(sd.zeros_in(bytes(ic.jpegxr_encode(beside)), "JPEG XR"), "")
        for codec, data in (("JPEG", ic.jpeg8_encode(flat, 90)), ("JPEG", ic.jpeg8_encode(flat, 90, optimize=True)), ("lossless JPEG", ic.ljpeg_encode(flat)),
                            ("JPEG 2000", ic.jpeg2k_encode(flat, level=0, reversible=True)), ("JPEG XR", ic.jpegxr_encode(flat)), ("Zstandard", ic.zstd_encode(flat)),
                            ("LZW", ic.lzw_encode(flat)), ("PNG", ic.png_encode(flat)), ("JPEG", b"\xff\xd8" + b"\1" * 99 + b"\0" * 5000)):
            self.assertEqual(sd.zeros_in(bytes(data), codec), "", codec)

    def test_compressed_tiles(self):
        import imagecodecs as ic
        grey, colour = self.r.integers(0, 256, (30, 40), "uint8"), self.r.integers(0, 256, (30, 40, 3), "uint8")
        for a, (kind, code) in itertools.product((grey, colour), ((8, ic.png_encode), (3, lambda t: ic.jpeg2k_encode(t, level=0, reversible=True)))):
            self.put([image(1, 40, 30)], {1: ets({(): a}, code=code, compression=kind)})
            rec = self.decode([a])
            self.assertEqual((rec["status"], rec.get("compression")), ("identical", [sd.VSI_COMPRESSION[kind]]), rec)
        tile = np.kron(self.r.integers(0, 256, (2, 2, 3), "uint8"), np.ones((8, 8, 1), "uint8"))
        data = ic.jpeg8_encode(tile, 95)
        self.put([image(1, 16, 16)], {1: ets({(): tile}, tile=(16, 16), code=lambda t: data, compression=2)})
        rec = self.decode([ic.jpeg8_decode(data)])
        self.assertEqual((rec["status"], "libjpeg-turbo" in rec["codec_shared_with_bioformats"][0]), ("identical", True))
        for wrong in data[:40], b"no picture":                               # one that cannot be decoded is no agreement
            self.put([image(1, 16, 16)], {1: ets({(): tile}, tile=(16, 16), code=lambda t, w=wrong: w, compression=2)})
            rec = self.decode([tile])
            self.assertEqual((rec["status"], rec["planes_unreadable"]), ("not compared", 1))
        self.put([image(1, 16, 16)], {1: ets({(): tile}, tile=(16, 16), compression=9)})
        self.assertIn("compression 9", self.decode([tile])["reason"])

    def test_jpeg_2000_with_loss_is_rounded_differently(self):
        """Bio-Formats and OpenJPEG gave pixels that differ by 1 in 0.5 % of a public slide. That is no fault of the file and no proof either."""
        import imagecodecs as ic
        a = (np.add.outer(np.arange(30), np.arange(40)) * 300 + self.r.integers(0, 500, (30, 40))).astype("uint16")
        self.put([image(1, 40, 30)], {1: ets({(): a}, tile=(40, 30), code=lambda t: ic.jpeg2k_encode(t, level=60, reversible=False), compression=3)})
        with open(self.files[0], "rb") as f:
            f.seek(292)
            exact = ic.jpeg2k_decode(f.read())
        self.assertEqual(self.decode([exact])["status"], "identical")
        for step, want in ((1, "not compared"), (8, "not compared"), (9, "MISMATCH")):
            b = exact.copy()
            b[7, 9] += step
            rows = dict(plane_rows=lambda s, z, c, t, first, n, b=b: b[first:first + n])
            rec = self.decode([b], more=rows)
            self.assertEqual((rec["status"], rec["passed"]), (want, {"not compared": None}.get(want, False)), rec)
            self.assertEqual(rec.get("largest_difference_by_rounding"), step if step < 9 else None)
            self.assertEqual("round differently" in rec["reason"], step < 9)
            self.assertEqual(self.decode([b])["status"], "MISMATCH")         # without the pixels of Bio-Formats
            self.put([image(1, 40, 30)], {1: ets({(): exact}, tile=(40, 30), code=lambda t: ic.jpeg2k_encode(t, level=0, reversible=True), compression=3)})
            self.assertEqual(self.decode([b], more=rows)["status"], "MISMATCH")   # without loss, one value is a difference
            self.put([image(1, 40, 30)], {1: ets({(): a}, tile=(40, 30), code=lambda t: ic.jpeg2k_encode(t, level=60, reversible=False), compression=3)})

    def test_another_image_and_pictures_inside_the_vsi(self):
        a, b = self.r.integers(0, 256, (20, 30), "uint8"), self.r.integers(0, 256, (21, 30), "uint8")
        mask, preview, twin = (self.r.integers(0, 256, s, "uint8") for s in ((9, 11), (10, 14, 3), (9, 11)))
        self.put([image(1, 30, 20), image(10001, 30, 21)], {1: ets({(): a}), 10001: ets({(): b}, own=(30, 21))}, [preview, mask])
        self.assertEqual([self.decode([p], series=s)["status"] for s, p in enumerate((a, b, preview, mask))], ["identical"] * 4)
        self.assertEqual(self.decode([mask], series=3)["tiff_page"], 2)
        self.assertEqual(self.decode([twin], series=3)["status"], "MISMATCH")
        rec = self.decode([a], series=1)                                     # Bio-Formats would give the size of the first image to the second file
        self.assertEqual(rec["status"], "MISMATCH")
        self.assertIn("the .ets file states 30 x 21", rec["reason"])
        self.put([image(1, 30, 20)], {1: ets({(): a})}, [preview, mask, twin])
        self.assertIn("2 of its pages have 11 x 9 pixels", self.decode([mask], series=1)["reason"])

    def test_a_damaged_picture_inside_the_vsi(self):
        """The pictures that are pages of the .vsi were not looked at for lost parts, only the tiles of an .ets file (known issue 365)."""
        import imagecodecs as ic
        import tifffile
        big = self.r.integers(0, 256, (200, 200, 3), "uint8")
        jpeg = ic.jpeg8_encode(big, 95)
        self.files = []

        def write(data, at=None):
            items = [(256, 4, 1, 200), (257, 4, 1, 200), (258, 3, 1, 8), (259, 3, 1, 7), (262, 3, 1, 6), (273, 4, 1, 8 if at is None else at), (277, 3, 1, 3), (278, 4, 1, 200),
                     (279, 4, 1, len(data)), (284, 3, 1, 1)]
            data += b"\0" * (len(data) % 2)
            with open(self.path, "wb") as f:
                f.write(b"II*\0" + struct.pack("<I", 8 + len(data)) + data + struct.pack("<H", len(items)) + b"".join(struct.pack("<HHII", *i) for i in items) + b"\0" * 4)
        for n, damaged in ((0, False), (sd.ZEROS["JPEG"] - 1, False), (sd.ZEROS["JPEG"], True), (4096, True)):
            data = jpeg[:9000] + b"\0" * n + (b"\1" * bool(n) + jpeg[9000 + n + bool(n):])
            write(data)
            with tifffile.TiffFile(self.path) as t:
                given = t.pages[0].asarray()                                  # Bio-Formats decodes with the same library
            with self.subTest(n):
                rec = self.decode([given])
                self.assertEqual(rec["status"], "not compared" if damaged else "identical", rec)
                self.assertEqual("zeros in a row" in rec["reason"], damaged)
                self.assertEqual("look at the image" in rec.get("warning", ""), damaged)
        write(jpeg, at=0)
        self.assertIn("not a place for it", self.decode([big])["reason"])

    def test_a_tile_at_the_place_of_another(self):
        a = self.r.integers(0, 256, (24, 32), "uint8")
        data = bytearray(ets({(): a}))
        at, = struct.unpack("<q", data[32:40])
        data[at + 28 + 12:at + 28 + 20] = data[at + 12:at + 20]               # tile 2 has the position of tile 1: no loss of a byte, and the same lengths
        a[:12, 16:] = a[:12, :16]
        self.put([image(1, 32, 24)], {1: bytes(data)})
        rec = self.decode([a])
        self.assertEqual((rec["status"], rec["planes_unreadable"]), ("not compared", 1), rec)
        self.assertIn("in common with another one", rec["reason"])

    def test_a_tile_that_stands_twice(self):
        a = self.r.integers(0, 256, (12, 16), "uint8")
        data = ets({(): a})
        count = struct.unpack("<i", data[40:44])[0]
        self.put([image(1, 16, 12)], {1: data[:40] + struct.pack("<i", count + 1) + data[44:] + data[-28:]})
        self.assertEqual(self.decode([a])["status"], "not compared")

    def test_damaged_bytes_never_stop_the_program(self):
        a = self.r.integers(0, 256, (30, 40), "uint8")
        good, r, seen = ets({(0,): a, (1,): a[::-1]}), random.Random(4), set()
        self.put([image(1, 40, 30, "Z")], {1: good})
        with open(self.path, "rb") as f:
            tree = f.read()
        for k in range(400):
            data, about = bytearray(good), bytearray(tree)
            its = about if k % 4 == 0 else data
            for _ in range(r.randint(1, 4)):
                its[r.randrange(len(its)) if r.random() < .5 else r.randrange(min(300, len(its)))] = r.choice((0, 1, 255, r.randrange(256)))
            if k % 5 == 0:
                del data[r.randrange(len(data)):]
            with open(self.path, "wb") as f:
                f.write(about)
            with open(self.files[0], "wb") as f:
                f.write(data)
            rec = self.decode([a, a[::-1]], [(0, 0, 0), (1, 0, 0)], Z=2)
            seen.add(rec["status"])
            self.assertEqual(rec["passed"], {"identical": True, "MISMATCH": False, "not compared": None}[rec["status"]])
        self.assertEqual(seen, {"identical", "MISMATCH", "not compared"})

    def test_the_files_come_in_the_order_of_the_series(self):
        used = ["/a/_s_/stack1/frame_t.ets", "/a/_s_/stack10000/blob_21_f_Frame#0.ets", "/a/_s_/stack10001/frame_t_0.ets", "/a/s.vsi"]
        src = types.SimpleNamespace(reader=types.SimpleNamespace(getUsedFiles=lambda no_pixels: used))
        self.assertEqual(sd.source_facts(src, ".VSI")["pixel_files"], [used[0], used[2]])
        self.assertEqual(vp.further_axes(__file__, 1), {})


if __name__ == "__main__":
    unittest.main()
