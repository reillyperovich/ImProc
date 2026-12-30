# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""lmproc/lsm_pixel_size.py: the pixel size that a Zeiss .lsm states, and when it is not taken for the image.

Run:     PYTHONPATH=<ImProc> python -m unittest test_lsm_pixel_size     (in this folder)
Needs:   the standard library; the last class also Bio-Formats and tifffile (the lmproc environment), else it is skipped
The files are written here byte by byte. Public files hold only scans of x-y planes, so the other kinds of scan are written after the source
code of two readers (Bio-Formats, tifffile), not after a file of a microscope. Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import shutil
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lmproc.lsm_pixel_size import lsm                                              # noqa: E402

VOXEL = (1e-7, 1e-7, 1.3333333333333332e-06)
NONE = 1e-19                                        # what the microscope writes as VoxelSizeZ of a single plane


def settings(spacing=(), mode="Plane", more=b""):
    """ScanInformation: the recording (0x10000000) with its spacings in micrometres, then the list of its lasers and the end."""
    out = struct.pack("<III", 0x10000000, 0, 0) + struct.pack("<III", 0x10000001, 2, 5) + b"name\0"
    out += struct.pack("<III", 0x10000008, 2, len(mode) + 1) + mode.encode() + b"\0"
    for entry, value in zip((0x1000001C, 0x1000001D, 0x1000001E), spacing):
        out += struct.pack("<IIId", entry, 5, 8, value)
    return out + more + struct.pack("<III", 0x30000000, 0, 0) + struct.pack("<III", 0xFFFFFFFF, 0, 0) * 2


def write_lsm(path, x=16, y=12, z=1, t=1, p=1, m=1, scan=0, voxel=VOXEL, info=None, rows=None, pages=None, magic=0x0400494C, tag=34412, rotations=1,
              stamps=None):
    """A .lsm of one channel with 8 bits. rows, pages: rows of an image and number of images, else y and z * t * p * m.
    stamps: the time of each time point in seconds."""
    rows, pages = rows or y, pages or z * t * p * m
    head = bytearray(464)
    struct.pack_into("<Ii8i", head, 0, magic, 464, x, y, z, 1, t, 1, 4, 4)
    struct.pack_into("<3d", head, 40, *voxel)
    struct.pack_into("<HH", head, 88, scan, 0)
    struct.pack_into("<5i", head, 264, p, m, rotations, 1, 1)
    out, pointer = bytearray(b"II*\0" + struct.pack("<I", 0)), 4

    def put(data):
        out.extend(b"\0" * (len(out) % 2) + data)
        return len(out) - len(data)
    if info is not None:
        struct.pack_into("<I", head, 124, put(info))
    if stamps:
        struct.pack_into("<I", head, 132, put(struct.pack(f"<ii{len(stamps)}d", 8 + 8 * len(stamps), len(stamps), *stamps)))
    for k in range(pages):
        for small, w, h, samples in ((0, x, rows, 1), (1, 4, 4, 3)):                              # each image, then its thumbnail
            strips = [put(bytes([k % 250 + 1]) * (w * h)) for _ in range(samples)]
            entries = [(254, 4, 1, small), (256, 4, 1, w), (257, 4, 1, h),
                       (258, 3, 1, 8) if samples == 1 else (258, 3, 3, put(struct.pack("<3H", 8, 8, 8))),
                       (259, 3, 1, 1), (262, 3, 1, 2 if small else 1),
                       (273, 4, samples, strips[0] if samples == 1 else put(struct.pack("<3I", *strips))),
                       (277, 3, 1, samples), (279, 4, samples, w * h if samples == 1 else put(struct.pack("<3I", *[w * h] * 3))), (284, 3, 1, 2)]
            if not k and not small:
                entries.append((tag, 1, 464, put(bytes(head))))
            at = put(struct.pack("<H", len(entries)) + b"".join(struct.pack("<HHII", *e) for e in entries) + b"\0" * 4)
            struct.pack_into("<I", out, pointer, at)
            pointer = at + 2 + 12 * len(entries)
    with open(path, "wb") as f:
        f.write(out.ljust(5000, b"\0"))                                       # Bio-Formats takes no shorter file for a .lsm
    return path


def image(x=16, y=12, z=1):
    return {"size_x": x, "size_y": y, "size_z": z}


class Files(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def put(self, name="a.lsm", **kw):
        return write_lsm(os.path.join(self.tmp, name), **kw)


class Stated(Files):
    def one(self, seen=None, **kw):
        got = lsm(self.put(**kw), [seen or image()])
        self.assertEqual(len(got), 1)
        self.assertEqual({ax for ax in "xyz" if f"{ax}_um" in got[0]} | set(got[0]["not_checked"]), set("xyz"))       # each axis has one of both
        return got[0]

    def test_a_stack(self):
        for info in (None, settings((0.1, 0.1, 1.3333333333333333), "Stack")):                 # without and with the scan settings
            got = self.one(image(z=3), z=3, info=info)
            self.assertEqual((got["x_um"], got["y_um"], got["z_um"]), (1e-7 * 1e6, 1e-7 * 1e6, 1.3333333333333333))
            self.assertEqual(got["not_checked"], {})
            self.assertIn("34412", got["source"])

    def test_both_first_numbers_of_the_tag(self):
        self.assertEqual(self.one(magic=0x0300494C)["x_um"], 1e-7 * 1e6)                       # older files begin with this one

    def test_one_plane_has_no_distance(self):
        # the scan settings then hold the step that was set for the next stack, 5 um; it is not the size of this image
        for z in (NONE, 0.0, 1e-6):
            got = self.one(voxel=(1e-7, 1e-7, z), info=settings((0.1, 0.1, 5.0)))
            self.assertNotIn("z_um", got)
            self.assertEqual(set(got["not_checked"]), {"z"})
            if z == 1e-6:                                                                   # the step of a stack that was not made
                self.assertEqual((got["not_checked"]["z"], got["no_length"]), ("one plane: there is no distance", {}))
            else:
                self.assertEqual(got["no_length"], got["not_checked"])
                self.assertIn("no size of a pixel: the file states no distance between two planes", got["no_length"]["z"])

    def test_a_stack_without_a_step(self):
        for z in (0.0, NONE, float("nan"), float("inf"), -1e-6):
            got = self.one(image(z=3), z=3, voxel=(1e-7, 1e-7, z))
            self.assertIn("no size of a pixel", got["not_checked"]["z"])
            self.assertEqual(set(got["not_checked"]), {"z"})

    def test_an_image_that_was_not_calibrated(self):
        for value in (0.0, 1.0):
            got = self.one(voxel=(value, value, value))
            self.assertEqual(set(got["not_checked"]), set("xyz"))
            self.assertIn("no size of a pixel", got["not_checked"]["x"])

    def test_every_tile_and_every_time_has_the_same_size(self):
        got = lsm(self.put(p=2, m=3), [image()] * 6)
        self.assertEqual([g["x_um"] for g in got], [1e-7 * 1e6] * 6)
        self.assertEqual(self.one(scan=3, t=4)["y_um"], 1e-7 * 1e6)
        self.assertEqual(self.one(image(z=2), scan=6, z=2, t=4)["z_um"], VOXEL[2] * 1e6)

    def test_a_mosaic_has_the_size_of_its_tiles(self):
        # its scan settings hold the number of samples of a tile (0x1000000B), and it has more columns
        info = settings((0.1, 0.1, 0.5), more=struct.pack("<IIIi", 0x1000000B, 4, 4, 10))
        got = self.one(info=info)
        self.assertEqual((got["x_um"], got["y_um"]), (1e-7 * 1e6, 1e-7 * 1e6))

    def test_x_z_scan(self):
        # the rows are steps in Z; VoxelSizeY is not their distance, and X stays a length
        for scan in (1, 4):
            got = self.one(image(y=9), scan=scan, y=1, z=9, rows=9, pages=1, info=settings((0.1, 0.1, 1.3333333333333333), "ZScan"))
            self.assertEqual(got["x_um"], 1e-7 * 1e6)
            self.assertIn("steps in Z", got["not_checked"]["y"])
            self.assertEqual(got["not_checked"]["z"], "the image has 1 plane(s), the entry is for 9")

    def test_line_scan(self):
        got = self.one(image(y=30), scan=2, y=1, t=30, rows=30, pages=1)
        self.assertEqual(got["x_um"], 1e-7 * 1e6)
        self.assertIn("moments in time", got["not_checked"]["y"])
        self.assertIn("one row", self.one(image(y=1), scan=0, y=1)["not_checked"]["y"])

    def test_scans_whose_axes_are_not_known(self):
        # the mean of regions and a point scan have no columns at a distance: no size may be written, so no scale bar. Of a scan along a curve
        # the columns can be at that distance, and of a kind that is not known nothing is said.
        for scan, none in ((5, "xy"), (7, "y"), (8, "y"), (9, "y"), (10, "xy"), (11, ""), (65535, "")):
            got = self.one(scan=scan)
            self.assertEqual((set(got["not_checked"]), set(got["no_length"])), (set("xyz"), set(none)))
            self.assertIn(f"ScanType {scan}", got["not_checked"]["x"])
        got = self.one(info=settings((0.1, 0.1, 1.0), "Line"))                                                # the tag says a plane
        self.assertIn("'Line'", got["not_checked"]["y"])
        self.assertEqual(got["x_um"], 1e-7 * 1e6)

    def test_an_image_of_another_size_than_the_entry(self):
        got = self.one(image(32, 24))
        self.assertEqual(got["not_checked"]["x"], "the image has 32 column(s), the entry is for 16")
        self.assertIn("24 row(s)", got["not_checked"]["y"])
        self.assertIn("6 plane(s)", self.one(image(z=6), z=3)["not_checked"]["z"])                       # rotations are counted as planes

    def test_the_file_states_two_sizes(self):
        got = self.one(info=settings((0.2, 0.1, 1.0)))
        self.assertEqual(got["not_checked"]["x"], "the file states two sizes: VoxelSizeX 0.1 um and, in the scan settings, 0.2 um; which one "
                                                  "is true cannot be known here")
        self.assertEqual(got["no_length"], {"x": got["not_checked"]["x"]})                                      # so no scale bar is drawn
        self.assertEqual(got["y_um"], 1e-7 * 1e6)
        self.assertEqual(set(self.one(info=settings((0.101, 0.101, 1.0)))["no_length"]), set("xy"))             # 1 % apart
        self.assertEqual(set(self.one(image(z=3), z=3, info=settings((0.1, 0.1, 1.0), "Stack"))["no_length"]), {"z"})
        self.assertEqual(self.one(info=settings((0.0, 0.1, 1.0)))["x_um"], 1e-7 * 1e6)                          # none stated there

    def test_only_the_settings_of_the_recording_count(self):
        behind = settings((0.1, 0.1, 1.0)) + struct.pack("<IIId", 0x1000001C, 5, 8, 0.2)                  # after the list of the lasers
        self.assertEqual(self.one(info=behind)["x_um"], 1e-7 * 1e6)
        cut = struct.pack("<6I", 0x10000000, 0, 0, 0x10000002, 2, 0x7FFFFFF0)                             # a text longer than the file
        self.assertEqual(self.one(info=cut)["x_um"], 1e-7 * 1e6)

    def test_nothing_is_raised(self):
        whole = self.put(info=settings((0.1, 0.1, 1.0)))
        with open(whole, "rb") as f:
            data = f.read()
        broken = os.path.join(self.tmp, "broken.lsm")
        for length in [*range(0, len(data), 7), len(data)]:                                            # the file is cut anywhere
            with open(broken, "wb") as f:
                f.write(data[:length])
            got, = lsm(broken, [image()])
            self.assertEqual({ax for ax in "xyz" if f"{ax}_um" in got} | set(got["not_checked"]), set("xyz"))
        for at in range(0, len(data), 3):                                                              # one byte is another one
            with open(broken, "wb") as f:
                f.write(data[:at] + bytes([data[at] ^ 0xFF]) + data[at + 1:])
            self.assertEqual(len(lsm(broken, [image()])), 1)
        for path, infos in ((os.path.join(self.tmp, "none.lsm"), [image()] * 2), (self.tmp, [image()] * 2), (None, [{}, {}]), (whole, [None, None]),
                            (self.put("t.lsm", tag=40000), [image()] * 2), (self.put("m.lsm", magic=1), [image()] * 2)):
            got = lsm(path, infos)
            self.assertEqual([set(g["not_checked"]) for g in got], [set("xyz")] * 2)
            self.assertIn("could not be read", got[0]["not_checked"]["x"])
        self.assertEqual(lsm(whole, []), [])


class WithTheReaders(Files):
    """Bio-Formats 8.0.0 reads the files of this test, and lmproc.verify compares."""
    @classmethod
    def setUpClass(cls):
        try:
            from lmproc import bf
            from lmproc.verify import check_pixel_size
            bf.start_jvm("2g")
        except Exception as e:
            raise unittest.SkipTest(f"needs ImProc and Bio-Formats: {e}")
        cls.bf, cls.check = bf, staticmethod(check_pixel_size)

    def read(self, **kw):
        path = self.put(**kw)
        with self.bf.Source(path) as src:
            infos = [src.series_info(s) for s in range(src.series_count)]
        return infos, [self.check(i, v, ".lsm", 1e-9) for i, v in zip(infos, lsm(path, infos))]

    def test_x_y_planes_agree(self):
        for kw in (dict(z=3), dict(z=2, t=3, scan=6), dict(t=3, scan=3, voxel=(1e-7, 1e-7, NONE)), dict(m=2, p=2)):
            infos, got = self.read(**kw)
            self.assertEqual(len(infos), kw.get("m", 1) * kw.get("p", 1))
            for g in got:
                self.assertEqual((g["outcome"], g["axes"]["x"]["relative_difference"], g["axes"]["y"]["relative_difference"]), ("ok", 0, 0))

    def test_what_bioformats_gives_to_axes_that_are_no_lengths(self):
        """X is right. The rows of an x-z scan and of a line scan get VoxelSizeY, and one plane gets the 1e-19 m that stand for no distance."""
        (i,), (g,) = self.read(scan=1, y=1, z=9, rows=9, pages=1, voxel=(1e-7, 2e-7, 1e-6))
        self.assertEqual((i["size_y"], i["size_z"], i["physical_size_x_um"], i["physical_size_y_um"]), (9, 1, 1e-7 * 1e6, 2e-7 * 1e6))
        self.assertEqual((g["outcome"], g["axes"]["y"]["outcome"], g["axes"]["z"]["outcome"]), ("ok", "no_length", "not_checked"))
        (i,), (g,) = self.read(scan=2, y=1, t=30, rows=30, pages=1, voxel=(1e-7, 2e-7, NONE))
        self.assertEqual((i["size_y"], i["size_t"], i["physical_size_y_um"]), (30, 1, 2e-7 * 1e6))
        self.assertEqual((g["outcome"], g["axes"]["y"]["outcome"], g["axes"]["z"]["outcome"]), ("ok", "no_length", "no_length"))
        self.assertAlmostEqual(i["physical_size_z_um"], 1e-13, delta=1e-16)
        _, (g,) = self.read(info=settings((0.2, 0.2, 1.0)))                                           # two sizes in one file
        self.assertEqual([g["axes"][ax]["outcome"] for ax in "xy"], ["no_length"] * 2)
        (i,), (g,) = self.read(z=2, rotations=3, pages=6)
        self.assertEqual((i["size_z"], g["axes"]["z"]["outcome"]), (6, "not_checked"))

    def test_tifffile_reads_the_same(self):
        from tifffile import TiffFile
        with TiffFile(self.put(z=3, info=settings((0.1, 0.1, 1.3333333333333333), "Stack"))) as t:
            tag = t.lsm_metadata
        self.assertEqual([tag[f"VoxelSize{ax}"] for ax in "XYZ"], list(VOXEL))
        self.assertEqual((tag["ScanInformation"]["ScanMode"], tag["ScanInformation"]["PlaneSpacing"]), ("Stack", 1.3333333333333333))


if __name__ == "__main__":
    unittest.main()
