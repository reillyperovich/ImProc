# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""lmproc/vsi_pixel_size.py: the list of images in a cellSens .vsi, their pixel sizes, and folders that are missing.

What is tested, with small .vsi files that are made here (the tree of fields as in public files; no pixels, no Bio-Formats, no Java)
    a series gets the size of the image whose stack folder holds its pixels, not of the one at the same place in the list; the unit
    beside the number; Z, also negative; the picture of the sample mask by its page; a small copy and the preview of the whole file have no
    size; a missing folder, an additional one and another order are found by lmproc.complete; a damaged tree says "not checked", and never
    a missing folder.
The same was done on 25 public files, with Bio-Formats: see the text of the module.

    python -m unittest discover -s tests/lmproc -p test_vsi_pixel_size.py -v      (repository root, env lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import random
import struct
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lmproc import complete, vsi_pixel_size as V  # noqa: E402
from test_complete import ets as made_ets  # noqa: E402

MICRON, NANO = "10^-6m^1", "10^-9m^1"


def volume(*fields) -> bytes:
    """A volume of fields (tag, type, data[, number]); data of a field with bit 28 is a volume."""
    out = b""
    for i, (tag, kind, data, *number) in enumerate(fields):
        head = 16 + 4 * len(number)
        length = 24 + len(out) + head + len(data)
        length += -length % 4
        body = struct.pack("<IiIi", kind | (1 << 27 if number else 0), tag, length if i < len(fields) - 1 else 0,
                           0 if kind & 1 << 28 else len(data)) + (struct.pack("<i", *number) if number else b"") + data
        out += body.ljust(length - 24 - len(out), b"\0")
    return struct.pack("<hhiqii", 24, 21321, 1, 24, len(fields), 0) + out


def text(s: str) -> bytes:
    return s.encode("utf-16-le")


VOLUME = 1 << 28


def value(unit, number):
    return VOLUME | 2, volume((268435456, 13, text(unit)), (268435458, 10, struct.pack("<d", number)))


def image(stack, name, box=None, size=None, unit=MICRON, page=None, copy=None, z=None):
    pixels = []
    if box:
        pixels.append((2018, VOLUME | 1, volume((2410, 8199, bytes(12)), (2053, 259, struct.pack("<4i", 0, 0, *box)))))
    if copy is not None:
        pixels.append((2019, 10, b"", copy))
    if page is not None:
        pixels.append((2016, 10, bytes(40), page))
    said = [(2030, 8192, text(name))]
    if size:
        said = [(2018, 260, struct.pack("<2d", -5.0, 7.0)), (2019, 260, struct.pack("<2d", *size)), (2020, 13, text(unit)), *said]
    fields = [(2002, VOLUME, volume(*pixels), 0), (2002, VOLUME, volume((2006, 5, bytes(4))), 1), (2005, VOLUME | 1, volume(*said))]
    fields.append((2007, VOLUME, volume((2008, VOLUME | 1, volume((2023, 5, struct.pack("<i", 2)), (2013, *value(MICRON, 99.0))), 0)), 0))
    if z:
        fields.append((2007, VOLUME, volume((2008, VOLUME | 1, volume((2013, *value(*z)), (2023, 5, struct.pack("<i", 1))), 0)), 1))
    return 2001, VOLUME, volume(*fields), stack


def vsi(pages, *images) -> bytes:
    """A .vsi: the head, the tree, and the TIFF pages (width, height, samples)."""
    tree = volume((2, 5, bytes(4)), (2000, VOLUME, volume((2035, 14, bytes(8)), *images), 0))
    out, at = b"", 8 + len(tree)
    for i, (w, h, samples) in enumerate(pages):
        tags = struct.pack("<HHII", 256, 4, 1, w) + struct.pack("<HHII", 257, 4, 1, h) + struct.pack("<HHIHH", 277, 3, 1, samples, 0)
        size = 2 + len(tags) + 4
        out += struct.pack("<H", 3) + tags + struct.pack("<I", at + len(out) + size if i < len(pages) - 1 else 0)
    return b"II*\0" + struct.pack("<I", at) + tree + out


OVERVIEW = image(1, "Overview", (1575, 757), (3.4701, 3.4702), copy=1)
MASK = image(10000, "Sample Mask", None, (34.7, 34.8), page=2)
SCAN_1 = image(10001, "40x_01", (887, 822), (0.17221, 0.17222), copy=3)
POINTS = image(10003, "FocusPoints")
SCAN_2 = image(10004, "40x_02", (780, 824), (0.17223, 0.17224), copy=4)
PAGES = [(611, 216, 3), (492, 236, 3), (158, 76, 1), (277, 256, 3), (243, 257, 3)]


class Vsi(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name

    def put(self, data, *stacks, name="s.vsi", ets="frame_t.ets"):
        """The .vsi with one small .ets file in the folder of each stack; the path."""
        path = os.path.join(self.d, name)
        with open(path, "wb") as f:
            f.write(data)
        for n in stacks:
            d = os.path.join(self.d, f"_{name[:-4]}_", f"stack{n}")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, ets), "wb") as f:
                f.write(made_ets())
        return path

    def sizes(self, path, *shapes):
        """vsi_pixel_sizes for series (width, height, planes, is_rgb), with the pixel files in the order of Bio-Formats."""
        d = os.path.join(os.path.dirname(path), f"_{os.path.basename(path)[:-4]}_")
        files = [os.path.join(d, f"stack{n}", f) for n, fs in V.stack_files(path) for f in fs]
        src = types.SimpleNamespace(reader=types.SimpleNamespace(getUsedFiles=lambda no_pixels: [*files, path]))
        return V.vsi_pixel_sizes(path, src, [{"size_x": w, "size_y": h, "size_z": z, "size_c": 3 if rgb else 1, "is_rgb": rgb, "image_count": z}
                                             for w, h, z, rgb in shapes])

    def test_every_image_has_the_size_that_the_file_states(self):
        p = self.put(vsi(PAGES, OVERVIEW, MASK, SCAN_1, POINTS, SCAN_2), 1, 10001, 10004)
        a, b, c, mask, copy, whole = self.sizes(p, (1575, 757, 1, True), (887, 822, 1, True), (780, 824, 1, True), (158, 76, 1, False),
                                                (277, 256, 1, True), (611, 216, 1, True))
        for got, x, y in ((a, 3.4701, 3.4702), (b, 0.17221, 0.17222), (c, 0.17223, 0.17224), (mask, 34.7, 34.8)):
            self.assertEqual((got["x_um"], got["y_um"], got["no_length"], got["not_checked"]), (x, y, {}, {"z": "a single plane"}))
        for got in (copy, whole):
            self.assertNotIn("x_um", got)
            self.assertIn("for which the file states no pixel size", got["no_length"]["x"])
        self.assertEqual((V.missing_stacks(p), V.stacks_fault(p)), ([], ""))
        self.assertIn("stack10001, '40x_01'", b["source"])

    def test_the_folder_decides_and_not_the_place_in_the_list(self):
        """Without the folder of the first image Bio-Formats gives the pixels of the second image the size of the first."""
        p = self.put(vsi(PAGES, OVERVIEW, MASK, SCAN_1, POINTS, SCAN_2), 10001, 10004)
        first, second = self.sizes(p, (1575, 757, 1, True), (780, 824, 1, True))
        self.assertNotIn("x_um", first)
        self.assertIn("the image in stack10001", first["no_length"]["x"])
        self.assertEqual(second["x_um"], 0.17223)
        self.assertEqual(V.missing_stacks(p), [1])
        r = complete.check(p)
        self.assertEqual(r["outcome"], "incomplete")
        self.assertIn("1 of the 3 images that the .vsi names have no pixels here", r["reason"])
        self.assertIn("stack1 (Overview)", r["reason"])
        self.assertEqual(r["file"], p)

    def test_a_vsi_that_was_copied_alone_is_incomplete(self):
        p = self.put(vsi(PAGES, OVERVIEW, MASK, SCAN_1, POINTS, SCAN_2))
        self.assertEqual(V.missing_stacks(p), [1, 10001, 10004])
        self.assertEqual(complete.check(p)["outcome"], "incomplete")
        p = self.put(vsi([(512, 386, 3), (1360, 1024, 1)], image(1, "Layer 1", None, (1.6125, 1.6125), page=1)), name="inside.vsi")
        self.assertEqual((V.missing_stacks(p), V.stacks_fault(p)), ([], ""))              # its pixels are in the .vsi itself
        self.assertNotEqual(complete.check(p)["outcome"], "incomplete")
        self.assertEqual(self.sizes(p, (1360, 1024, 1, False))[0]["x_um"], 1.6125)

    def test_a_folder_too_many_and_another_order_are_found(self):
        images = [image(n, f"i{n}", (100 + n, 90), (n / 10, n / 10)) for n in (1, 2, 10)]
        p = self.put(vsi(PAGES, *images), 1, 2, 10)                                       # as text: stack1, stack10, stack2
        self.assertEqual(V.missing_stacks(p), [])
        self.assertIn("not those that the .vsi names", V.stacks_fault(p))
        got = self.sizes(p, (101, 90, 1, False), (102, 90, 1, False), (110, 90, 1, False))
        self.assertEqual([g.get("x_um") for g in got], [0.1, None, None])
        p = self.put(vsi(PAGES, OVERVIEW, SCAN_1), 1, 10000, 10001, name="more.vsi")
        self.assertIn("1, 10000, 10001; in the .vsi 1, 10001", V.stacks_fault(p))
        self.assertIn("names no image with pixels in stack10000", self.sizes(p, *[(1575, 757, 1, True)] * 2)[1]["no_length"]["x"])

    def test_the_unit_is_read(self):
        def x(unit):
            return self.sizes(self.put(vsi(PAGES, image(1, "a", (50, 40), (322.5, 322.5), unit)), 1), (50, 40, 1, False))[0]
        self.assertAlmostEqual(x(NANO)["x_um"], 0.3225, places=12)
        self.assertEqual(x(MICRON)["x_um"], 322.5)
        for unit in ("10^-3s^1", "", "10^-6m^2", "10^400m"):
            self.assertIn("which is no length", x(unit)["no_length"]["x"], unit)
            self.assertNotIn("x_um", x(unit))
        p = self.put(vsi(PAGES, image(1, "a", (50, 40))), 1)
        self.assertEqual(self.sizes(p, (50, 40, 1, False))[0]["no_length"]["y"], "the file states no pixel size for this image")

    def test_z(self):
        for z, um in (((MICRON, 0.2), 0.2), ((MICRON, -0.4), 0.4), ((NANO, 250.0), 0.25)):
            p = self.put(vsi(PAGES, image(1, "a", (50, 40), (0.1, 0.1), z=z)), 1)
            self.assertAlmostEqual(self.sizes(p, (50, 40, 7, False))[0]["z_um"], um, places=12)
        self.assertNotIn("z_um", self.sizes(p, (50, 40, 1, False))[0])
        p = self.put(vsi(PAGES, image(1, "a", (50, 40), (0.1, 0.1))), 1)
        self.assertIn("no distance between the planes", self.sizes(p, (50, 40, 7, False))[0]["not_checked"]["z"])

    def test_pages_of_the_same_size_are_not_told_apart(self):
        p = self.put(vsi([(158, 76, 1), (9, 9, 3), (158, 76, 1)], MASK))
        self.assertIn("2 pages have 158 x 76 pixels", self.sizes(p, (158, 76, 1, False))[0]["no_length"]["x"])
        # one image whose pixels are in the .vsi itself
        inside = image(1, "Layer 1", None, (1.6125, 1.6125), page=1)
        p = self.put(vsi([(512, 386, 3), (1360, 1024, 1)], inside), name="one.vsi")
        self.assertEqual((self.sizes(p, (1360, 1024, 1, False))[0]["x_um"], V.stacks_fault(p)), (1.6125, ""))

    def test_several_pictures_in_a_vsi_without_ets_files(self):
        """Bio-Formats makes one image of them, also of different ones, or leaves some out (KNOWN_ISSUES 258): refused, whatever they are."""
        preview, grey, colour = (512, 386, 3), (400, 300, 1), (400, 300, 3)
        one, two = image(1, "Layer 1", None, (1.0, 1.0), page=1), image(2, "Layer 2", None, (2.0, 2.0), page=2)
        for name, pages, images, several in (
                ("nothing", (), (), 0), ("grey", (grey,), (one,), 0), ("colour", (colour,), (one,), 0), ("no list", (grey,), (), 0),
                ("channels, or two images", (grey, grey), (one,), 2), ("two images", (grey, grey), (one, two), 2), ("another size", (grey, (200, 150, 1)), (one, two), 2),
                ("two in colour", (colour, colour), (one, two), 2), ("a small copy", (colour, (90, 60, 3)), (one,), 2), ("three, no list", (grey,) * 3, (), 3)):
            data = vsi([preview, *pages], *images)
            with self.subTest(name):
                p = self.put(data, name=name + ".vsi")
                fault, found = V.stacks_fault(p), complete.check(p)
                self.assertEqual(fault.startswith(f"the .vsi has no .ets file and holds {several} pictures behind its preview"), bool(several), fault)
                self.assertEqual((bool(fault), found["outcome"] == "incomplete"), (bool(several),) * 2)
                self.assertEqual(complete.why_not(fault).startswith("the source file cannot be converted as it is: "), bool(several))
        # with a folder of pixel files Bio-Formats takes the images from there, and the pages are the small copies
        self.assertEqual(V.stacks_fault(self.put(vsi([preview, grey, (90, 60, 1)], image(1, "a", (887, 822), (1.0, 1.0), copy=1)), 1, name="stack.vsi")), "")
        # refused by default; with convert.on_incomplete_source: convert an image of several pages has no size
        p = self.put(vsi([preview, grey, grey], one), name="converted.vsi")
        self.assertIn("2 pictures inside the .vsi in one image", self.sizes(p, (400, 300, 2, False))[0]["no_length"]["x"])

    def test_the_pages_are_counted_in_every_kind_of_tiff(self):
        """Little and big endian, TIFF and BigTIFF: the list of images is read from the first only, the number of pages from all."""
        sizes = [(512, 386, 3), (400, 300, 1), (200, 150, 1)]
        for order, version, offset, count in (("<", 42, "I", "H"), (">", 42, "I", "H"), ("<", 43, "Q", "Q"), (">", 43, "Q", "Q")):
            head = (b"II" if order == "<" else b"MM") + struct.pack(order + "H", version) + (struct.pack(order + "HH", 8, 0) if version == 43 else b"")
            data, at = b"", len(head) + struct.calcsize(order + offset)
            for i, (w, h, samples) in enumerate(sizes):
                fields = b"".join(struct.pack(order + "HH" + offset, tag, kind, 1) + struct.pack(order + "HI"[kind == 4], n).ljust(struct.calcsize(order + offset), b"\0")
                                  for tag, kind, n in ((256, 4, w), (257, 3, h), (277, 3, samples)))
                size = struct.calcsize(order + count) + len(fields) + struct.calcsize(order + offset)
                data += struct.pack(order + count, 3) + fields + struct.pack(order + offset, at + len(data) + size if i < 2 else 0)
            with self.subTest(order=order, version=version):
                p = self.put(head + struct.pack(order + offset, at) + data, name="kind.vsi")
                self.assertEqual(V.vsi_images(p)["pages"], sizes)
                self.assertIn("holds 2 pictures behind its preview", V.stacks_fault(p))

    def test_pictures_and_hidden_files_beside_the_pixels_do_not_count(self):
        p = self.put(vsi(PAGES, OVERVIEW, SCAN_1), 1)
        self.put(vsi(PAGES, OVERVIEW, SCAN_1), 10001, ets="blob_21_f_Frame#0.ets")
        self.put(vsi(PAGES, OVERVIEW, SCAN_1), 10001, ets="._frame_t.ets")
        self.assertEqual(V.missing_stacks(p), [10001])
        self.put(vsi(PAGES, OVERVIEW, SCAN_1), 10001, ets="frame_t_0.ETS")
        self.assertEqual((V.missing_stacks(p), V.stacks_fault(p)), ([], ""))

    def tiles(self, path, stack, columns, rows, side=512, without=(), levels=2, own=None):
        """Puts an .ets file with columns x rows tiles (and one tile for each smaller level) into the folder of the stack. own: the width
        and height that a file of version 6 states."""
        places = [(x, y, 0, 0) for x in range(columns) for y in range(rows) if (x, y) not in without] + [(0, 0, 0, n) for n in range(1, levels)]
        table = b"".join(struct.pack("<5iqii", 0, *p, 292, 4, 0) for p in places)
        data = (b"SIS\0" + struct.pack("<iiiqiiqi", 64, 2, 4, 64, 228, 0, 296, len(places))).ljust(64, b"\0")
        second = b"ETS\0" + struct.pack("<9i", 0x30006 if own else 0x30003, 2, 3, 4, 2, 90, side, side, 1)
        data += (second.ljust(184, b"\0") + struct.pack("<3i", 2 if own else 0, *(own or (0, 0)))).ljust(228, b"\0") + bytes(4) + table
        name = os.path.splitext(os.path.basename(path))[0]
        with open(os.path.join(self.d, f"_{name}_", f"stack{stack}", "frame_t.ets"), "wb") as f:
            f.write(data)

    def test_the_pixels_of_another_image_are_noticed_by_their_tiles(self):
        """Folders that were exchanged, or that come from another recording of the same name (Image_01.vsi)."""
        shapes = (1575, 757, 1, True), (887, 822, 1, True), (780, 1100, 1, True)                         # 4 x 2, 2 x 2 and 2 x 3 tiles
        images = [image(n, name, (w, h), (x, x)) for (w, h, _, _), n, name, x in zip(shapes, (1, 10001, 10004), "abc", (3.4, 0.17, 0.32))]

        def got(*grids, **other):
            p = self.put(vsi(PAGES, *images), 1, 10001, 10004)
            for stack, grid in zip((1, 10001, 10004), grids):
                self.tiles(p, stack, *grid, **other)
            self.assertEqual(V.stacks_fault(p), "")
            return self.sizes(p, *shapes)
        self.assertEqual([g["x_um"] for g in got((4, 2), (2, 2), (2, 3))], [3.4, 0.17, 0.32])
        self.assertEqual([g["x_um"] for g in got((2, 1), (1, 1), (1, 2), side=1024, levels=1)], [3.4, 0.17, 0.32])
        a, b, c = got((4, 2), (2, 3), (2, 2))                                                          # the second and the third exchanged
        self.assertEqual((a["x_um"], b.get("x_um"), c.get("x_um")), (3.4, None, None))
        self.assertIn("stack10001 holds 2 x 3 tiles of 512 x 512 pixels, and the image that the .vsi names for it (887 x 822 pixels) needs 2 x 2",
                      b["no_length"]["x"])
        self.assertIn("another image", c["no_length"]["y"])
        a, b, c = got((9, 9), (7, 7), (2, 3))                                                          # those of another day
        self.assertEqual((sorted(a["no_length"]), sorted(b["no_length"]), c["x_um"]), (["x", "y", "z"], ["x", "y", "z"], 0.32))
        a, b, c = got((4, 2), (5, 5), (2, 3))                                                          # one alone: the size stays, and is reported
        self.assertEqual((b["no_length"], sorted(b["not_checked"]), "x_um" in b), ({}, ["x", "y", "z"], False))
        a, b, c = got((3, 1), (2, 2), (2, 2), without={(1, 0)})                                        # empty tiles are not always stored
        self.assertEqual([g["x_um"] for g in (a, b, c)], [3.4, 0.17, 0.32])
        p = self.put(vsi(PAGES, *images), 1, 10001, 10004)
        for own, right in (((1575, 757), True), ((1575, 758), False)):                                 # version 6 states the size: exact
            self.tiles(p, 1, 4, 2, own=own)
            a = self.sizes(p, *shapes)[0]
            self.assertEqual((a.get("x_um"), "x" in a["no_length"]), (3.4, False) if right else (None, True))
        self.assertIn("stack1 holds an image of 1575 x 758 pixels, and the .vsi names one of 1575 x 757 for it", a["no_length"]["x"])
        self.tiles(p, 1, 9, 9)
        ets = os.path.join(self.d, "_s_", "stack1", "frame_t.ets")
        self.assertEqual(V.tile_grid(ets), (512, 512, 9, 9, True, None))
        with open(ets, "rb") as f:
            data = f.read()
        for damaged in (b"", data[:50], data[:200], data[:-1], data[:32] + b"\xff" * 12 + data[44:], data[:12] + b"\xff" * 12 + data[24:]):
            with open(ets, "wb") as f:
                f.write(damaged)
            self.assertIsNone(V.tile_grid(ets))
        self.assertIsNone(V.tile_grid(ets + ".none"))

    def test_a_tree_that_cannot_be_followed_refuses_nothing(self):
        good = vsi(PAGES, OVERVIEW, MASK, SCAN_1)
        for data in (b"II*\0" + bytes(300), b"", b"II*\0\x08\0\0\0" + b"\xff" * 400, b"MM\0*" + good[4:], good[:8] + bytes(24) + good[32:]):
            p = self.put(data, 1)
            self.assertEqual((V.missing_stacks(p), V.stacks_fault(p)), ([], ""))
            got, = self.sizes(p, (1575, 757, 1, True))
            self.assertIn("could not be read", got["not_checked"]["x"])
            self.assertNotIn("x_um", got)

    def test_a_vsi_that_is_itself_cut_short_is_incomplete(self):
        """Known issue 232: Bio-Formats gives the images that it has read until the end of the file, and three of four were missing without a word."""
        good = vsi(PAGES, OVERVIEW, MASK, SCAN_1, POINTS, SCAN_2)
        for n in [len(good) - 1, len(good) - 4, *range(4, 32, 9), *range(32, len(good), 37)]:
            p = self.put(good[:n], 1, 10001, 10004)
            self.assertEqual(V.vsi_images(p)["images"], [])
            r = complete.check(p)
            self.assertEqual((r["outcome"], f"behind its own end ({n} bytes): it was cut short" in r["reason"]), ("incomplete", True), r)
        self.assertEqual(complete.check(self.put(good, 1, 10001, 10004))["outcome"] == "incomplete", False)

    def test_damaged_bytes_never_stop_the_program(self):
        """600 copies with changed bytes: an answer for each, within the limit of fields."""
        good, rnd = vsi(PAGES, OVERVIEW, MASK, SCAN_1, POINTS, SCAN_2), random.Random(1)
        most, V.MOST_FIELDS = V.MOST_FIELDS, 20_000
        self.addCleanup(setattr, V, "MOST_FIELDS", most)
        for _ in range(600):
            data = bytearray(good)
            for _ in range(rnd.choice((1, 2, 8))):
                data[rnd.randrange(4, len(data))] = rnd.randrange(256)
            p = self.put(bytes(data), 1, 10001, 10004)
            V.stacks_fault(p)
            self.assertEqual(len(self.sizes(p, (1575, 757, 1, True), (611, 216, 1, True))), 2)


if __name__ == "__main__":
    unittest.main()
