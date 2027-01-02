# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Purpose : tests for lines of the second readers of .czi, .lsm, .oif and .ims (lmproc/second_decode.py, lmproc/verify.py) and of the digests of
            planes in which a small fault changed no result of the tests before. Each test was seen to pass on the code as it is and to
            fail with the fault that its comment names.
Inputs  : none; every file is made up here with the builders of vendor_files and test_second_decoder_ims.
Outputs : none outside a temporary folder.
Run     : cd tests/lmproc && PYTHONPATH=../..:.:qc python -m unittest test_second_readers_small_faults
Credit  : Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import hashlib
import os
import shutil
import struct
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_second_decoder_vendors as vendors  # noqa: E402
import vendor_files as vf  # noqa: E402
from lmproc import second_decode as sd  # noqa: E402
from lmproc import verify as V  # noqa: E402

GIB = 2 ** 30


class CziSmallFaults(vendors.CziWithStandIn):
    """Blocks of 24 rows x 20 columns, uint16, and mosaics of them."""

    def test_a_block_that_lacks_its_last_byte(self):
        # fault: data_offset + data_size > filesize -> > filesize + 1
        blocks = self.blocks()
        blocks[-1]["deleted"] = True                            # its directory entry is pointed at a copy behind everything else
        path = self.write(blocks)
        with open(path, "rb") as fh:
            data = bytearray(fh.read())
        own = data.index(b"DELETED".ljust(16, b"\0"))
        copy = b"ZISRAWSUBBLOCK".ljust(16, b"\0") + data[own + 16: own + 32 + 256 + 960]           # head, 256 bytes before the pixels, 24 x 20 x 2
        entry = data.index(struct.pack("<q", own), own + 32 + 256 + 960)                     # in the directory
        data[entry: entry + 8] = struct.pack("<q", len(data))
        for cut in (0, 1):
            with self.subTest(cut=cut):
                name = self.path(f"cut{cut}.czi")
                with open(name, "wb") as fh:
                    fh.write((data + copy)[:len(data) + len(copy) - cut])
                if not cut:
                    self.same(name, self.a)
                else:
                    rec = self.not_compared("is cut short by the end of the file", name, self.a, warning="look at the image")
                    self.assertEqual((rec["planes"], rec["planes_unreadable"]), (11, 1))

    def test_what_stands_where_a_colour_mosaic_has_no_tile(self):
        # fault: 255 if n > 1 and many -> 255 if n > 1. Bio-Formats fills with white only when the file has smaller copies.
        a = vf.image((1, 1, 1, 24, 20, 3), "uint8")
        path = self.write([vf.czi_block(a[0, 0, 0, y: y + 12, x: x + 10], "BGR24", X=x, Y=y, M=m) for m, (y, x) in enumerate(((0, 0), (0, 10), (12, 0)))])
        for many, fill in ((1, 0), (2, 255)):
            with self.subTest(resolutions=many):
                shown = a.copy()
                shown[0, 0, 0, 12:, 10:] = fill
                self.same(path, shown, resolution_count=many)
                shown[0, 0, 0, 12:, 10:] = 255 - fill
                self.fails("1 of 1 plane(s) decode differently", path, shown, resolution_count=many)

    def test_a_channel_that_lies_exactly_a_tenth_of_a_tile_beside_the_other(self):
        # fault: right * FEW > width -> >=. Two tiles of 20 pixels; the second channel lies 2 pixels further to the right: 2 x 10 = 20, not more.
        a = vf.image((1, 2, 1, 24, 42))
        a[0, 1, 0, :, 40:] = 0
        a[0, 0, 0, :, 40:] = 0
        path = self.write([vf.czi_block(a[0, c, 0, :, x: x + 20], C=c, M=m, X=100 + x + 2 * c) for c in (0, 1) for m, x in ((0, 0), (1, 20))])
        rec = self.same(path, a, warning="Z 0 C 1 T 0 (2 pixels to the right and 0 down)")
        self.assertEqual(rec["planes_displaced"], 1)

    def test_tiles_of_two_files_that_overlap_by_a_half_or_less(self):
        # fault: 2 * overlap > area -> 3 * overlap > area. Tiles of 20 columns without a number, in two files.
        pixels = vf.image((2, 24, 20), seed=3)
        for at, text in ((12, "They hold different tiles or planes"), (10, "They hold different tiles or planes"),      # 8 and 10 of 20 columns
                         (9, "They hold different pixels of the same planes")):                                     # 11 of 20
            with self.subTest(at=at):
                sd._czi_together.cache_clear()
                path, other = self.write([vf.czi_block(pixels[0])], f"s{at}.czi"), self.write([vf.czi_block(pixels[1], X=at)], f"s{at} (1).czi")
                shown = np.zeros((1, 1, 1, 24, 20 + at), "uint16")
                shown[..., :20], shown[..., at:] = pixels[0], pixels[1]                                             # the later file lies on top
                rec = self.decode(path, shown, facts={"used_files": [path, other]})
                self.assertIn(text, rec["warning"])
                self.assertEqual(rec["status"], "MISMATCH" if at == 9 else "identical", rec)

    def test_a_block_whose_length_is_no_multiple_of_32(self):
        # fault: -(-length // 32) * 32 -> length // 32 * 32: the blocks behind it are not found
        a = vf.image((1, 1, 2, 9, 7))                           # 256 + 9 x 7 x 2 = 382 bytes, up to 384 in the file
        path = self.write([vf.czi_block(a[0, 0, 0], Z=0), vf.czi_block(a[0, 0, 0], Z=0, listed=False), vf.czi_block(a[0, 0, 1], Z=1)])
        with open(path, "rb") as fh:
            data = fh.read()
        self.assertEqual(data.count(struct.pack("<qq", 384, 382)), 3)
        with open(path, "wb") as fh:
            fh.write(data.replace(struct.pack("<qq", 384, 382), struct.pack("<qq", 382, 382)))
        self.assertEqual(self.same(path, a)["blocks_not_in_directory"], 1)

    def test_zeros_at_the_begin_of_compressed_data(self):
        # fault: 0 <= at -> 0 < at
        for codec, n in (("JPEG XR", 4096), ("LZW", 512)):
            self.assertIn(f"{n:,} or more zeros in a row from byte 0 ", sd.zeros_in(bytes(n) + b"\1", codec))
            self.assertEqual(sd.zeros_in(bytes(n - 1) + b"\1", codec), "")
            self.assertEqual(sd.zeros_in(b"\1" + bytes(n), codec), "")             # zeros at the end fill up the data

    def test_the_metadata_state_one_plane_more_than_the_file_holds(self):
        # fault: stated > held -> stated > held + 1
        for stated, warning in ((3, ""), (4, "its metadata state 4 planes along Z (the file holds 3)")):
            self.same(self.write(self.blocks(), stated={"SizeZ": stated}), self.a, warning=warning)

    def test_the_first_code_of_a_huffman_table(self):
        # fault: the table 0x10 (AC, number 0) -> 0x11 (AC, number 1). Where its first code ends a block, many zeros can be a flat area.
        def table(kind, first):                                 # one code of 2 bits, one of 3
            return bytes([kind, 0, 1, 1, *[0] * 13, first, 5])
        for first_0, first_1, lost in ((0, 1, False), (1, 0, True)):
            body = table(0x00, 3) + table(0x10, first_0) + table(0x11, first_1)
            data = b"\xff\xd8\xff\xc4" + struct.pack(">H", 2 + len(body)) + body + b"\xff\xda" + b"\1" * 20 + bytes(512) + b"\1\xff\xd9"
            self.assertEqual(sd._first_ac_code(data), first_0)
            self.assertEqual(bool(sd.zeros_in(data, "JPEG")), lost)

    def test_one_of_three_tiles_is_stored_as_large_as_the_image(self):
        # fault: more than 2 images -> more than 3: the tile would be taken for the whole image, and the series would pass
        a, fine = self.a[0, 0, 0], vf.image((24, 20), seed=5)
        tiles = [vf.czi_block(a[:12, :10], X=0, Y=0, M=0), vf.czi_block(a[:12, 10:], X=10, Y=0, M=1)]
        odd = vf.czi_block(fine, X=0, Y=12, M=2, stored=(24, 20))
        odd["axes"].update(X=(0, 10), Y=(12, 12))
        self.fails("1 tile(s) of Z 0 C 0 T 0 are stored in another size than they have", self.write([*tiles, odd]), fine[None, None, None])

    def test_a_channel_that_lies_below_the_other_and_is_as_wide_as_the_image(self):
        # fault: its width > that of the image -> >=
        a = vf.image((1, 2, 1, 26, 40))
        a[0, :, 0, 24:] = 0
        path = self.write([vf.czi_block(a[0, c, 0, :24, x: x + 20], C=c, M=m, X=x, Y=2 * c) for c in (0, 1) for m, x in ((0, 0), (1, 20))])
        rec = self.same(path, a, warning="Z 0 C 1 T 0 (0 pixels to the right and 2 down)")
        self.assertEqual(rec["planes_displaced"], 1)


class LsmSmallFaults(vendors.Lsm):
    def test_a_recording_of_one_row_that_was_cut_short(self):
        # fault: an uncompressed strip of one row is given to the decoder for compressed ones
        a = vf.image((1, 1, 2, 1, 40))
        path = self.write(a)
        with open(path, "rb") as fh:
            at = fh.read().index(a[0, 0, 1].tobytes())
        with mock.patch("lmproc.second_decode.os.path.getsize", return_value=at + 30):           # as in test_a_file_that_was_cut_short
            self.same(path, a, edit=lambda b: b.__setitem__((0, 0, 1, 0, slice(15, None)), 0), warning="Z 1 C 0 T 0 (rows 0 missing)")

    def test_two_strips_at_one_place_in_a_large_file(self):
        # fault: at < last -> at <= last: the second would be looked for 4 GiB further
        raw, lengths = [[5000], [6000], [6000], [7000]], [[1000], [500], [500], [500]]
        self.assertIsNone(sd.lsm_positions(raw, lengths, 5 * GIB, 1, 1, 1))
        raw[2] = [6500]
        self.assertEqual(sd.lsm_positions(raw, lengths, 5 * GIB, 1, 1, 1), raw)

    def test_the_order_of_time_position_and_tile(self):
        # fault: transpose(2, 1, 0, 3, 4) -> transpose(2, 0, 1, 3, 4). The directories run through T, then P, then M; the recording went through M
        # first, then P, then T.
        m, p, t, at, true = 2, 3, 2, 5000, [[0] for _ in range(2 * 12)]
        for k in range(t):
            for j in range(p):
                for i in range(m):
                    for small, n in ((0, GIB - 512), (1, 48)):
                        true[2 * ((i * p + j) * t + k) + small] = [at]
                        at += n
        raw = [[v % 2 ** 32 for v in a] for a in true]
        self.assertEqual(sd.lsm_positions(raw, [[GIB - 512], [48]] * 12, at, m, p, t), true)

    def test_a_left_out_image_that_ends_with_the_file(self):
        # fault: position + length <= size of the file -> <
        path = self.write(last="image")
        with open(path, "rb") as fh:
            end = fh.read().rindex(self.a[-1, 1, -1].tobytes()) + 960        # its last channel: 24 x 20 x 2 bytes
        for size, whole in ((end, True), (end - 1, False)):
            with self.subTest(size=size - end), mock.patch("lmproc.second_decode.os.path.getsize", return_value=size):
                if whole:
                    self.fails("leaves out 1 whole plane(s) that the file holds: the image of TIFF directory 12, the last one", path, self.a)
                else:
                    self.same(path, self.a, warning="1 plane(s) that were recorded only in part are left out by Bio-Formats: the image of TIFF directory 12")

    def test_an_image_more_than_the_positions_share(self):
        # fault: the first image behind the last position is not looked at. Five images for two positions: two each, and one is left.
        a = vf.image((5, 1, 1, 24, 20))
        path = self.write(a, t=2, m=2)
        for s in (0, 1):
            self.fails("leaves out 1 whole plane(s) that the file holds: the image of TIFF directory 8", path, a[2 * s: 2 * s + 2], series=s)

    def test_a_series_behind_the_last_position(self):
        # fault: series >= positions -> series > positions
        self.not_compared("the file holds 6 image(s) for 1 position(s)", self.write(), self.a, series=1)

    def test_fewer_rows_than_the_file_holds(self):
        # fault: only the width is compared
        self.not_compared("the images have 20 x 12 pixels in Bio-Formats and 20 x 24 in the file", self.write(), self.a[..., :12, :])

    def test_pixels_of_12_bits(self):
        # fault: bits of the data type != bits that the file states -> <
        a = vf.image((1, 1, 2, 24, 20))
        path = self.write(a)
        with open(path, "rb") as fh:
            data = fh.read()
        entry = struct.pack("<HHI", 258, 3, 1)
        self.assertEqual(data.count(entry + struct.pack("<HH", 16, 0)), 2)
        with open(path, "wb") as fh:
            fh.write(data.replace(entry + struct.pack("<HH", 16, 0), entry + struct.pack("<HH", 12, 0)))
        self.not_compared("pixels of 12 bits are not known in this format", path, a)


class OifSmallFaults(vendors.OifWithStandIn):
    def test_a_compressed_plane_that_lacks_its_last_byte(self):
        # fault: held < n -> held < n - 1
        import tifffile
        tif = os.path.join(self.write(compression="lzw") + ".files", "s_C001Z001T001.tif")
        with tifffile.TiffFile(tif) as t:
            end = t.pages[0].dataoffsets[-1] + t.pages[0].databytecounts[-1]
        self.assertEqual(end, os.path.getsize(tif))
        with open(tif, "r+b") as fh:
            fh.truncate(end - 1)
        self.not_compared("the strip of the rows 0 to 23 is cut short", self.path("a.oif"), self.a, warning="look at the image")

    def test_two_files_for_one_plane(self):
        # fault: the second file with the same numbers takes the place of the first without a word
        folder = self.write() + ".files"
        shutil.copy(os.path.join(folder, "s_C002Z001T001.tif"), os.path.join(folder, "s_C01Z001T001.tif"))
        self.not_compared("two files for one plane: ", self.path("a.oif"), self.a)

    def test_a_settings_file_that_gives_a_higher_or_lower_number_than_the_name(self):
        # fault: states != n -> states < n
        for name, k, number in (("s_C001Z001T001", "Z", 3), ("s_C001Z003T001", "Z", 1)):
            with self.subTest(name):
                pty = os.path.join(self.write() + ".files", name + ".pty")
                with open(pty, "rb") as fh:
                    head, sep, rest = fh.read().decode("utf-16").partition(f"[Axis {vf.OIF_AXES.index(k)} Parameters]")
                axis, _, others = rest.partition("[")
                self.assertEqual(axis.count("Number="), 1)
                axis = axis.partition("Number=")[0] + f"Number={number}\r\n"
                with open(pty, "wb") as fh:
                    fh.write(b"\xff\xfe" + (head + sep + axis + ("[" + others if others else "")).encode("utf-16-le"))
                self.not_compared(f"the settings file {name}.pty gives other numbers than its name", self.path("a.oif"), self.a)

    def test_more_time_points_than_the_file_states(self):
        # fault: T is not compared with the file
        self.fails("Z 3, C 2, T 4, the file states X 20, Y 24, Z 3, C 2, T 2", self.write(), np.concatenate([self.a] * 2))

    def test_a_reference_image_of_another_height(self):
        # fault: only its width is compared
        ref = vf.image((24, 20), seed=4)
        path = self.write(references=[ref])
        self.same(path, ref[None, None, None], series=1)
        self.fails("has 20 x 24 pixels, and Bio-Formats gives it as 20 x 12", path, ref[None, None, None, :12], series=1)


class EngineSmallFaults(vendors.Engine):
    def test_a_plane_with_more_rows_than_bio_formats_gives(self):
        # fault: size != plane_bytes -> size < plane_bytes
        def rows(reader, i, real=sd.LsmReader.rows):
            return [*real(reader, i), np.zeros((1, 5), "uint16")] if i == 2 else real(reader, i)
        with mock.patch.object(sd.LsmReader, "rows", rows):
            self.not_compared("1 of the 4 planes cannot be compared", self.path("a.lsm"), self.a, warning="Z 2 C 0 T 0 has another size in the file")


class DigestOfALargePage(vendors.Case):
    """verify._page_hash reads a page of more than 64 million pixels in bands of rows."""

    def test_the_bands_make_up_the_whole_page(self):
        # fault: a band that lacks its last row
        import tifffile

        class Page:                                             # the page, said to be so wide that it is read in bands; its width decides nothing else
            imagewidth = 10 ** 9

            def __init__(self, page):
                self.page = page

            def __getattr__(self, name):
                return getattr(self.page, name)
        grey, colour = vf.image((100, 70)), vf.image((100, 70, 3), "uint8")
        for name, a, kw in (("grey", grey, {}), ("big endian", grey, dict(byteorder=">")), ("contig", colour, dict(planarconfig="contig")),
                            ("separate", np.moveaxis(colour, -1, 0), dict(planarconfig="separate"))):
            with self.subTest(name):
                path = self.path(name + ".tif")
                tifffile.imwrite(path, a, tile=(16, 16), photometric="minisblack" if a.ndim == 2 else "rgb", metadata=None, **kw)
                with tifffile.TiffFile(path) as tf, mock.patch.object(tifffile.TiffPage, "asarray", side_effect=AssertionError("not in bands")):
                    for rows in (32, 48, 100, 128):
                        self.assertEqual(V._page_hash(Page(tf.pages[0]), rows),
                                         (hashlib.sha256((grey if a.ndim == 2 else colour).tobytes()).hexdigest(), name == "separate"))


@unittest.skipUnless(vendors.installed("h5py"), "h5py is not installed")
class ImsSmallFaults(vendors.Case):
    def test_a_chunk_that_begins_where_the_image_ends(self):
        # fault: offset < size -> offset <= size: a stored chunk of the padding would stand for a lost one of the image
        import h5py
        with h5py.File(self.path("a.h5"), "w") as f:
            d = f.create_dataset("Data", shape=(6, 4, 4), chunks=(2, 4, 4), dtype="uint16")
            d[0:2] = 1
            d[4:6] = 1                                          # the image has the planes 0 to 3
            self.assertEqual(V.ims_chunks_not_stored(d, (4, 4, 4)), (1, 2))

    def test_a_data_set_that_is_too_small_along_one_axis(self):
        # fault: smaller along any axis -> smaller along all axes
        from test_second_decoder_ims import info_of, write_ims
        a = vf.image((1, 1, 4, 6, 7))
        for axis in range(3):
            with self.subTest("ZYX"[axis]):
                size = [4, 6, 7]
                size[axis] += 1
                write_ims(self.path("a.ims"), a, pad=(0, 0, 0), sizes={(0, 0): tuple(size)}, dataset_info=False)
                zct = [(z, 0, 0) for z in range(size[0])]
                rec = V.second_decode_ims(self.path("a.ims"), info_of(size[0], 1, 1, size[1], size[2]), zct, ["0" * 64] * len(zct))
                self.assertEqual((rec["status"], rec["passed"]), ("not compared", None), rec)
                self.assertIn(f"is smaller than the stated size (Z, Y, X) {tuple(size)}", rec["reason"])


@unittest.skipUnless(vendors.installed("czifile"), "czifile is not installed")
class CziSmallFaultsWithCzifile(CziSmallFaults):
    REPLACED = {}


@unittest.skipUnless(vendors.installed("oiffile"), "oiffile is not installed")
class OifSmallFaultsWithOiffile(OifSmallFaults):
    REPLACED = {}


def load_tests(loader, tests, pattern):
    """Only the tests of this file: the classes they build on are collected in their own files."""
    suite = unittest.TestSuite()
    for case in (CziSmallFaults, CziSmallFaultsWithCzifile, LsmSmallFaults, OifSmallFaults, OifSmallFaultsWithOiffile, EngineSmallFaults, DigestOfALargePage,
                 ImsSmallFaults):
        names = [n for c in case.__mro__ if c.__module__ == __name__ for n in c.__dict__ if n.startswith("test_")]
        suite.addTests(loader.loadTestsFromNames(names, case))
    return suite


if __name__ == "__main__":
    unittest.main()
