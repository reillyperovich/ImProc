# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of the second decode of Zeiss .czi and .lsm and Olympus .oib, .oif and .oir (lmproc/second_decode.py).

Purpose
    Every plane that Bio-Formats decodes from these files is decoded again with another reader. These tests show that
    equal planes pass; that a plane that is wrong, empty, moved, in another place or left out fails and is named, with the
    cause where it is known; that what the file does not hold is said in a warning; and that a file whose data cannot be
    decoded or paired is "not compared" with a reason, and never passes.
Inputs
    No microscope file. vendor_files.py writes small files with known pixels, and what "Bio-Formats" gives is made here
    from the same pixels, with the faults that Bio-Formats 8.0.0 was seen to make. The tests run with stand-ins for the
    packages oiffile and czifile (vendor_stand_ins.py), and again with the packages where they are installed. The reader of
    .oir, which is part of ImProc, is compared with the package oirfile where that is installed.
    With Java, the last class converts the same files with Bio-Formats itself.
How to run (repository root, environment lmproc)
    python -m unittest discover -s tests/lmproc -p test_second_decoder_vendors.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import hashlib
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zlib
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vendor_files as vf  # noqa: E402
import vendor_stand_ins as si  # noqa: E402
from lmproc import second_decode as sd  # noqa: E402
from lmproc import verify as V  # noqa: E402
from test_quickstart import heavy_deps_missing  # noqa: E402


def sha(a):
    return hashlib.sha256(np.ascontiguousarray(a).tobytes()).hexdigest()


def installed(*names):
    try:
        return all(importlib.import_module(n) for n in names)
    except ImportError:
        return False


@contextlib.contextmanager
def replaced(modules: dict):
    """The modules in place of the installed ones (None: not installed). mock.patch.dict(sys.modules) would also forget what is
    imported meanwhile, and JPype cannot be imported twice."""
    before = {name: sys.modules[name] for name in modules if name in sys.modules}
    sys.modules.update(modules)
    try:
        yield
    finally:
        for name in modules:
            sys.modules.pop(name, None)
        sys.modules.update(before)


class Case(unittest.TestCase):
    """One temporary folder per test; the packages of REPLACED are stand-ins."""
    REPLACED = {}
    CHANNELS_FIRST = False               # do the planes count the channels first, then Z, then T; else Z, C, T

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = os.path.realpath(d.name)
        self.addCleanup(sd._czi_layout.cache_clear)
        p = replaced(self.REPLACED)
        p.__enter__()
        self.addCleanup(p.__exit__, None, None, None)

    def path(self, name):
        return os.path.join(self.tmp, name)

    def decode(self, path, a, series=0, edit=None, facts=None, **info):
        """The record for the planes that "Bio-Formats" gives: a, an array (T, C, Z, Y, X) or (T, C, Z, Y, X, samples), after
        edit(a)."""
        a = a.copy()
        if edit:
            edit(a)
        t, c, z, y, x = a.shape[:5]
        samples = a.shape[5] if a.ndim == 6 else 1
        i = dict(series=series, size_z=z, size_c=c * samples, size_t=t, size_y=y, size_x=x, image_count=z * c * t,
                 rgb_channel_count=samples, pixel_type={"float32": "float"}.get(str(a.dtype), str(a.dtype)), **info)
        zct = [(k, j, h) for h in range(t) for j in range(c) for k in range(z)]
        if self.CHANNELS_FIRST:
            zct = [(k, j, h) for h in range(t) for k in range(z) for j in range(c)]
        rec = V.second_decoder_check(path, os.path.splitext(path)[1], i, zct, [sha(a[h, j, k]) for k, j, h in zct], source_facts=facts)
        json.dumps(rec)                                        # it is written into the conversion record
        self.assertEqual(rec["passed"], {"identical": True, "MISMATCH": False, "not compared": None}[rec["status"]])
        return rec

    def same(self, *args, warning="", **kw):
        rec = self.decode(*args, **kw)
        self.assertEqual((rec["status"], rec["reason"], rec["n_mismatched"]), ("identical", "", 0), rec)
        self.assertIn(warning, rec.get("warning", ""))
        self.assertEqual(bool(warning), bool(rec.get("warning")), rec.get("warning"))
        return rec

    def fails(self, text, *args, warning="", **kw):
        rec = self.decode(*args, **kw)
        self.assertEqual(rec["status"], "MISMATCH", rec)
        self.assertIn(text, rec["reason"])
        self.assertIn(warning, rec.get("warning", ""))
        return rec

    def not_compared(self, text, *args, warning="", **kw):
        rec = self.decode(*args, **kw)
        self.assertEqual(rec["status"], "not compared", rec)
        self.assertIn(text, rec["reason"])
        self.assertIn(warning, rec.get("warning", ""))
        return rec


# --- .oir ----------------------------------------------------------------------------------------------------
class Oir(Case):
    """The reader is part of ImProc; it needs no package."""

    def setUp(self):
        super().setUp()
        self.a = vf.image((2, 2, 3, 24, 20))                    # T C Z Y X
        self.facts = {"channel_ids": [vf.guid(0), vf.guid(1)]}

    def blocks(self, a, rows=10):
        t, c, z = a.shape[:3]
        return vf.oir_blocks([(f"z{k + 1:03d}t{h + 1:03d}", j, a[h, j, k]) for h in range(t) for k in range(z) for j in range(c)], rows)

    def write(self, blocks, axes=(("ZSTACK", 3), ("TIMELAPSE", 2)), name="a.oir", **kw):
        kw.setdefault("channels", (0, 1))
        vf.write_oir(self.path(name), blocks, (24, 20), axes=axes, **kw)
        return self.path(name)

    def test_equal_planes_pass(self):
        rec = self.same(self.write(self.blocks(self.a)), self.a, facts=self.facts)
        self.assertEqual((rec["planes"], rec["match"], rec["oir_planes"]), (12, "position", {"T": 2, "L": 1, "Z": 3, "C": 2}))
        self.assertTrue(rec["decoder"].startswith("lmproc "))
        a = vf.image((1, 1, 1, 24, 20), "uint8")
        self.same(self.write(vf.oir_blocks([("", 0, a[0, 0, 0])], 7), axes=(), channels=(0,), dtype="uint8"), a)
        with mock.patch.object(sd, "OIR_BAND_BYTES", 33):        # the pieces that are read end inside a pixel
            self.same(self.write(self.blocks(self.a)), self.a, facts=self.facts)

    def test_a_changed_pixel_fails_and_the_plane_is_named(self):
        def edit(a):
            a[1, 0, 2, 5, 5] ^= 1
        rec = self.fails("1 of 12 plane(s) decode differently", self.write(self.blocks(self.a)), self.a, edit=edit, facts=self.facts)
        bad, = rec["mismatched_planes"]
        self.assertEqual((bad["zct"], bad["lmproc_sha256"]), ([2, 0, 1], sha(self.a[1, 0, 2])))
        self.assertNotEqual(bad["bioformats_sha256"], bad["lmproc_sha256"])

    def test_channels_are_paired_by_their_identifiers(self):
        path = self.write(self.blocks(self.a), channels=(1, 0))
        self.same(path, self.a[:, ::-1], facts={"channel_ids": [vf.guid(1), vf.guid(0)]})
        self.fails("12 of 12", path, self.a, facts={"channel_ids": [vf.guid(1), vf.guid(0)]})
        self.not_compared("cannot be paired", path, self.a)                               # the identifiers are not known

    def test_the_identifiers_of_the_channels_in_the_metadata_of_bio_formats(self):
        meta = {"- Channel CH1 ID": "a", "- Channel DAPI ID #1": "b", "- Channel DAPI ID #2": "c"}
        self.assertEqual(sd.oir_channel_ids(meta, ["DAPI", "CH1", "DAPI"]), ["b", "a", "c"])
        self.assertEqual(sd.oir_channel_ids(meta, ["DAPI", "other"]), [])
        self.assertEqual(sd.oir_channel_ids(meta, ["CH1", None, None]), ["a"])             # a lambda scan
        meta.update({"- Channel null ID": "d", "- Channel AB ID": "e"})
        self.assertEqual(sd.oir_channel_ids(meta, ["CH1", None]), ["a", "d"])              # a second channel without a name
        self.assertEqual(sd.oir_channel_ids(meta, ["A&B"]), ["e"])                         # Bio-Formats leaves the & out of the key

    def test_a_block_that_is_missing_in_the_middle_of_a_plane(self):
        blocks = [b for b in self.blocks(self.a) if not b[0].startswith("z002t001") or not b[0].endswith("00001-0000-4000-8000-000000000000_1")
                  or vf.guid(1) not in b[0]]
        self.assertEqual(len(blocks), 35)
        path = self.write(blocks)

        def hole(a):
            a[0, 1, 1, 10:20] = 0

        def moved(a):                                          # what Bio-Formats does
            a[0, 1, 1, 10:14] = a[0, 1, 1, 20:24]
            a[0, 1, 1, 14:] = 0
        rec = self.same(path, self.a, edit=hole, facts=self.facts, warning="Z 1 C 1 T 0 (rows 10 to 19 missing)")
        self.assertEqual(rec["planes_incomplete"], 1)
        self.fails("moves the rows below it up (Z 1 C 1 T 0, from row 10)", path, self.a, edit=moved, facts=self.facts)

    def test_an_acquisition_that_was_stopped(self):
        a = self.a[:1]
        self.same(self.write(self.blocks(a), axes=(("ZSTACK", 3), ("TIMELAPSE", 9))), a, facts=self.facts,
                  warning="ask for 9 planes of TIMELAPSE, and it holds 1")
        blocks = self.blocks(a)                                  # the program broke off: no index, and no numbers in the head
        self.same(self.write(blocks, closed=False), a, facts=self.facts, warning="was not closed by the program that recorded it")

    def test_a_damaged_place_in_a_file_that_was_not_closed(self):
        path = self.write(self.blocks(self.a), closed=False, texts=6)
        self.same(path, self.a, facts=self.facts, warning="was not closed")
        with open(path, "rb") as fh:
            data = bytearray(fh.read())
        at = data.index(b"z002t001") - 20                        # the block that names the first pixels of the second plane
        for damage in (bytes(8), b"\0\0\0\x70\3\0\0\0"):          # nothing, and a block that would end far behind the file
            data[at: at + 8] = damage
            with open(path, "wb") as fh:
                fh.write(data)
            self.same(path, self.a, facts=self.facts, edit=lambda a: a.__setitem__((0, slice(None), 1), 0),
                      warning=f"a.oir is damaged: no block stands at byte {at:,}")          # the planes behind it are compared

    def test_planes_of_two_areas(self):
        a = self.a[:1, :1, :1]
        blocks = vf.oir_blocks([("", 0, a[0, 0, 0])], 24)
        blocks.append((blocks[0][0].replace("_0_1_", "_0_2_"), *blocks[0][1:]))
        self.not_compared("have 2 different area numbers", self.write(blocks, axes=(), channels=(0,)), a, warning="look at the image: the file holds "
                          "planes of 2 areas")

    def test_the_pixels_of_one_channel_for_two_of_bio_formats(self):
        path = self.write(self.blocks(self.a[:, :1]), channels=(0, 1))
        self.same(path, self.a, facts=self.facts, edit=lambda a: a.__setitem__((slice(None), 1), 0), warning="6 of the 12 planes are not in the file")
        self.fails("gives an empty plane for Z 0 C 0 T 0", path, self.a, facts=self.facts, edit=lambda a: a.fill(0))

    def test_a_channel_without_pixels(self):
        a = self.a[:, :1]
        self.same(self.write(self.blocks(a), in_frame=(0, 1), channels=(0,)), a,
                  warning="the settings in the file name 1 channel(s) of which it holds no pixels: 00000001")

    def test_a_line_scan(self):
        a = self.a[:1, :1, :1]
        blocks = vf.oir_blocks([("t001", 0, a[0, 0, 0])], 10)
        self.same(self.write(blocks, axes=[("TIMELAPSE", 24)], channels=(0,)), a)          # the lines are the time points
        self.fails("have 24 rows, and Bio-Formats gives the first 12", self.write(blocks, axes=[("TIMELAPSE", 24)], channels=(0,)), a[..., :12, :])

    def test_the_width_that_the_file_states(self):
        a = self.a[:1, :1, :1].reshape(1, 1, 1, 48, 10)
        self.fails("are 20 pixels wide, and Bio-Formats gives 10", self.write(self.blocks(self.a[:1, :1, :1]), axes=()), a)

    def test_a_plane_that_the_file_does_not_hold(self):
        path = self.write([b for b in self.blocks(self.a) if not b[0].startswith("z002t001")])

        def black(a):
            a[0, :, 1] = 0
        rec = self.same(path, self.a, edit=black, facts=self.facts, warning="2 of the 12 planes are not in the file: Z 1 C 0 T 0")
        self.assertEqual((rec["planes"], rec["planes_not_recorded"]), (10, 2))
        self.fails("Bio-Formats gives pixels for 2 plane(s) that the file does not hold", path, self.a, facts=self.facts)

    def test_a_plane_that_bio_formats_leaves_out(self):
        self.fails("leaves out 4 whole plane(s) that the file holds: T 1 Z 3 of channel 00000000", self.write(self.blocks(self.a)),
                   self.a[:, :, :2], facts=self.facts)

    def test_a_long_recording_goes_on_in_further_files(self):
        blocks = self.blocks(self.a)
        path = self.write(blocks[:17])
        for k, part in enumerate((blocks[17:26], blocks[26:])):
            vf.write_oir(self.path(f"a_{k + 1:05d}"), part, (24, 20), part=True)
        self.same(path, self.a, facts=self.facts)
        os.remove(self.path("a_00001"))
        rec = self.decode(path, self.a, facts=self.facts)
        self.assertNotEqual(rec["status"], "identical")
        self.assertIn("there are only 2", rec["warning"])

    def test_a_further_file_of_another_recording(self):
        late = [(n.replace("t001", "t003").replace("t002", "t004"), *b) for n, *b in self.blocks(self.a)]
        path = self.write(self.blocks(self.a))
        vf.write_oir(self.path("a_00001"), late, (24, 20), part=True)
        self.same(path, np.concatenate([self.a] * 2), facts=self.facts,
                  warning="ask for 2 planes of TIMELAPSE, and the 2 files hold 4: one of the files with a number behind the name can belong to another")
        vf.write_oir(self.path("a_00001"), self.blocks(self.a[:1, :1, :1]), (24, 20), part=True)
        rec = self.not_compared("two blocks of pixels have the same place in Z 0 C 0 T 0", path, self.a, facts=self.facts,
                                warning="planes stand in two files of the recording")
        self.assertEqual(rec["planes"], 11)

    def test_a_lambda_scan(self):
        a = self.a[0, 0][None, :, None]                          # three wavelengths, which Bio-Formats gives as channels
        blocks = vf.oir_blocks([(f"l{k + 1:03d}", 0, a[0, k, 0]) for k in range(3)], 24)
        self.same(self.write(blocks, axes=[("LAMBDA", 3)], channels=(0,)), a, facts={"channel_ids": [vf.guid(0)]})
        both = blocks + vf.oir_blocks([(f"l{k + 1:03d}", 1, a[0, k, 0]) for k in range(3)], 24)
        self.fails("a lambda scan of 2 channels with 3 wavelengths", self.write(both, axes=[("LAMBDA", 3)]), a, facts=self.facts)

    def test_two_blocks_for_one_place_and_a_name_that_is_not_known(self):
        blocks = self.blocks(self.a)
        double = blocks + [(blocks[0][0], 0, blocks[1][2])]
        self.not_compared("1 of the 12 planes cannot be compared: Z 0 C 0 T 0 (counted from 0): two blocks of pixels have the same place",
                          self.write(double), self.a, facts=self.facts)
        self.fails("leaves out 4 whole plane(s)", self.path("a.oir"), self.a[:, :, :2], facts=self.facts)      # that is seen all the same
        self.not_compared("is not known", self.write([("q001", 0, blocks[0][2])]), self.a, facts=self.facts)

    def test_a_file_that_was_cut_short_never_passes(self):
        with open(self.write(self.blocks(self.a)), "rb") as fh:
            data = fh.read()
        behind = data.rindex(self.a[-1, -1, -1, -1].tobytes()) + 40                        # where the last row ends
        for n in range(0, len(data), 137):
            with open(self.path("cut.oir"), "wb") as fh:
                fh.write(data[:n])
            rec = self.decode(self.path("cut.oir"), self.a, facts=self.facts)
            self.assertTrue(rec["status"] != "identical" or n >= behind and "is cut short" in rec["warning"], (n, rec))


# --- .oif ----------------------------------------------------------------------------------------------------
class OifWithStandIn(Case):
    REPLACED = {"oiffile": si.MODULES["oiffile"]}

    def setUp(self):
        super().setUp()
        self.a = vf.image((2, 2, 3, 24, 20))

    def planes(self, a=None):
        a = self.a if a is None else a
        t, c, z = a.shape[:3]
        return {f"C{j + 1:03d}Z{k + 1:03d}T{h + 1:03d}": a[h, j, k] for h in range(t) for k in range(z) for j in range(c)}

    def write(self, planes=None, sizes=None, order="XYCZT", **kw):
        path = self.path("a.oif")
        shutil.rmtree(path + ".files", ignore_errors=True)
        vf.write_oif(path, planes or self.planes(), dict(dict(X=20, Y=24, C=2, Z=3, T=2), **(sizes or {})), order, **kw)
        return path

    def test_equal_planes_pass(self):
        for compression, name in ((None, "none"), ("lzw", "LZW")):
            if compression and not installed("imagecodecs"):
                continue
            with self.subTest(name):
                rec = self.same(self.write(compression=compression, rowsperstrip=7), self.a)
                self.assertEqual((rec["planes"], rec["compression"], rec["oif_axes"]), (12, [name], dict(X=20, Y=24, C=2, Z=3, T=2)))

    def test_a_reference_image_is_a_series_of_its_own(self):
        ref = vf.image((2, 1, 1, 24, 20), seed=3)[:, 0, 0]
        path = self.write(references=list(ref))
        self.same(path, self.a)
        self.same(path, ref[None, :, None], series=1)
        self.fails("1 of 2", path, ref[None, :, None], series=1, edit=lambda a: a.__setitem__((0, 0, 0, 0, 0), 0))
        self.not_compared("names 2 reference images", path, ref[None, :1, None], series=1)
        twice = self.write(listed=list(self.planes()), references=list(ref), refs_listed=True)
        self.same(twice, self.a)
        self.same(twice, np.concatenate([ref, ref])[None, :, None], series=1)              # Bio-Formats takes both lists
        path = self.write(references=list(ref))
        os.remove(os.path.join(path + ".files", "s_C001-R001.tif"))
        rec = self.same(path, ref[None, :, None], series=1, edit=lambda a: a.__setitem__((0, 0), 0), warning="1 of the 2 planes are not in the file")
        self.assertEqual(rec["planes"], 1)

    def test_reference_images_that_bio_formats_does_not_find(self):
        path = self.path("WT-Rep1.oif")
        vf.write_oif(path, self.planes(), dict(X=20, Y=24, C=2, Z=3, T=2), "XYCZT", references=[self.a[0, 0, 0]])
        lost = "1 reference image(s) that the file holds are in no image of the output: s_C001-R001.tif"
        self.same(path, self.a, warning=lost)
        path = self.write(references=[self.a[0, 0, 0]])
        self.same(path, self.a)
        os.rename(os.path.join(path + ".files", "s_C001-R001.pty"), self.path("lost.pty"))
        self.same(path, self.a, warning=lost)
        path = self.write(references=[self.a[0, 0, 0]])
        for end in ("", ".files"):                               # renamed together: Bio-Formats finds the planes, not the references
            os.rename(path + end, self.path("b.oif") + end)
        self.same(self.path("b.oif"), self.a, warning=lost)

    def test_the_folder_of_another_oif(self):
        path = self.write()
        shutil.copy(path, self.path("b.oif"))
        self.same(self.path("b.oif"), self.a, warning="the .oif has no folder of its own, and the pixels are those of the folder a.oif.files, which "
                                                      "belongs to a.oif beside it")

    def test_the_folder_of_an_oif(self):
        path = self.write()
        os.rename(path, self.path("new name.oif"))               # the main file still names the folder a.oif.files
        self.same(self.path("new name.oif"), self.a)
        os.rename(path + ".files", self.path("a [1].oif.files"))
        os.rename(self.path("new name.oif"), self.path("a [1].oif"))
        other = vf.image(self.a.shape, seed=9)                   # and later another recording gets the old name
        vf.write_oif(self.path("a.oif"), self.planes(other), dict(X=20, Y=24, C=2, Z=3, T=2), "XYCZT")
        self.same(self.path("a [1].oif"), self.a)
        self.fails("the main file names the folder a.oif.files, which Bio-Formats reads, and the .oif has a folder of its own, a [1].oif.files",
                   self.path("a [1].oif"), other)
        os.rename(self.path("a [1].oif"), self.path("c.oif"))
        shutil.rmtree(path + ".files")
        self.not_compared("the folder c.oif.files with the planes is not beside the .oif", self.path("c.oif"), self.a)

    def test_planes_in_the_wrong_places(self):
        rec = self.fails("is the plane s_C001Z003T001.tif of the file: its place is wrong", self.write(), self.a,
                         edit=lambda a: a.__setitem__((0, 0), a[0, 0, ::-1].copy()))
        self.assertEqual(rec["n_mismatched"], 2)

    def test_a_plane_that_is_missing(self):
        planes = self.planes()
        planes["C002Z001T002"] = None
        path = self.write(planes)

        def black(a):
            a[1, 1, 0] = 0
        self.same(path, self.a, edit=black, warning="ask for 12 planes, and it holds 11")
        self.fails("gives pixels for 1 plane(s) that the file does not hold", path, self.a)

    def test_a_plane_that_was_cut_short(self):
        tif = os.path.join(self.write(rowsperstrip=6) + ".files", "s_C001Z001T001.tif")
        with open(tif, "r+b") as fh:
            fh.truncate(os.path.getsize(tif) - 7 * 40 - 3)       # 7 rows and a part of the one above

        def lost(a):
            a[0, 0, 0].reshape(-1).view(np.uint8)[-(7 * 40 + 3):] = 0
        self.same(self.path("a.oif"), self.a, edit=lost, warning="Z 0 C 0 T 0 (rows 16 to 23 missing)")

    @unittest.skipUnless(installed("imagecodecs"), "imagecodecs is not installed")
    def test_a_compressed_plane_that_was_cut_short(self):
        tif = os.path.join(self.write(compression="lzw") + ".files", "s_C001Z001T001.tif")     # the first of the planes
        with open(tif, "r+b") as fh:
            fh.truncate(os.path.getsize(tif) - 50)
        rec = self.not_compared("1 of the 12 planes cannot be decoded by oiffile", self.path("a.oif"), self.a)
        self.assertEqual((rec["planes"], rec["planes_unreadable"]), (11, 1))
        self.assertIn("look at the image: the data of 1 of the 12 planes are damaged in the file, as oiffile reads them: Z 0 C 0 T 0", rec["warning"])
        self.fails("1 of 11 plane(s) decode differently", self.path("a.oif"), self.a, edit=lambda a: a.__setitem__((1, 1, 1), 9))
        with open(os.path.join(self.write(compression="lzw") + ".files", "s_C002Z001T001.tif"), "r+b") as fh:
            fh.seek(-300, os.SEEK_END)                           # tifffile fills up a strip that ends early, and only logs it
            fh.write(bytes(300))
        rec = self.not_compared("1 of the 12 planes cannot be decoded by oiffile, their data are damaged: Z 0 C 1 T 0", self.path("a.oif"), self.a)
        self.assertEqual(rec["planes"], 11)

    @unittest.skipUnless(installed("imagecodecs"), "imagecodecs is not installed")
    def test_every_plane_is_damaged(self):
        """Known issue 612: no plane gave a data type, so nothing was said of the damage, and the image was `ok`."""
        folder = self.write(compression="lzw") + ".files"
        for tif in [f for f in os.listdir(folder) if f.endswith(".tif") and "-R" not in f]:
            import tifffile
            with tifffile.TiffFile(os.path.join(folder, tif)) as tf:
                where = [(at, n) for page in tf.pages for at, n in zip(page.dataoffsets, page.databytecounts)]
            with open(os.path.join(folder, tif), "r+b") as fh:
                for at, n in where:
                    fh.seek(at)
                    fh.write(bytes(n))
        rec = self.not_compared("12 of the 12 planes cannot be decoded by oiffile, their data are damaged", self.path("a.oif"), self.a)
        self.assertEqual((rec["planes"], rec["planes_unreadable"]), (0, 12))

    def test_a_first_plane_without_data(self):
        with open(os.path.join(self.write() + ".files", "s_C001Z001T001.tif"), "wb"):
            pass
        rec = self.not_compared("1 of the 12 planes cannot be decoded", self.path("a.oif"), self.a)
        self.assertEqual(rec["planes"], 11)
        self.fails("its place is wrong", self.path("a.oif"), self.a, edit=lambda a: a.__setitem__((1, 1), a[1, 1, ::-1].copy()))

    def test_sizes_that_the_file_does_not_state(self):
        self.fails("Z 6, C 2, T 2, the file states X 20, Y 24, Z 3", self.write(), np.concatenate([self.a] * 2, 2))
        self.fails("leaves out 4 whole plane(s) that the file holds: s_C001Z003T001.tif", self.write(), self.a[:, :, :2])
        self.not_compared("which are not known", self.write(order="YXCZT"), self.a)

    def test_a_file_of_another_size_among_the_planes(self):
        planes = self.planes()
        planes["C002Z001T002"] = planes["C002Z001T002"][:12]
        self.fails("s_C002Z001T002.tif holds 20 x 12 pixels, and the main file states 20 x 24", self.write(planes), self.a)

    def test_the_cause_is_looked_for_in_files_that_cannot_be_read(self):
        import tifffile
        a = self.a[0, 0, 0]
        tifffile.imwrite(os.path.join(self.write() + ".files", "s_C002Z003T002.tif"), np.stack([a, a]), photometric="minisblack", metadata=None)
        self.fails("then: 1 of the 12 planes cannot be compared: Z 2 C 1 T 1 (counted from 0): s_C002Z003T002.tif has 2 pages",
                   self.path("a.oif"), self.a, edit=lambda a: a.__setitem__((0, 0), a[0, 0, ::-1].copy()))

    def test_a_file_that_does_not_belong_to_the_image(self):
        path = self.write(listed=list(self.planes()))
        shutil.copy(os.path.join(path + ".files", "s_C001Z001T001.tif"), os.path.join(path + ".files", "other_C001Z001T001.tif"))
        self.same(path, self.a, warning="1 .tif file(s) of the folder that the main file does not name are in no image: other_C001Z001T001.tif")
        self.not_compared("none of the 12 .tif file(s) has a name that the main file gives", self.write(listed=["C009Z001T001"]), self.a)

    def test_lambda_is_counted_in_the_channels(self):
        a = vf.image((1, 6, 1, 24, 20))
        planes = {f"C{c + 1:03d}L{k + 1:03d}": a[0, 2 * k + c, 0] for k in range(3) for c in range(2)}
        self.same(self.write(planes, dict(Z=0, T=0, L=3), "XYCL"), a)

    def test_a_line_scan(self):
        a = vf.image((1, 1, 1, 30, 20))
        path = self.write({"C001": a[0, 0, 0]}, dict(Y=0, C=1, Z=0, T=30), "XTC")
        self.same(path, a)
        lines = a[0, 0, 0][:, None, None, None]                  # each line as a plane of its own: empty from the second on
        self.fails("Bio-Formats gives an image of X 20, Y 1, Z 1, C 1, T 30, the file states X 20, Y 30, Z 1, C 1, T 1", path, lines)


# --- .lsm ----------------------------------------------------------------------------------------------------
class Lsm(Case):
    """tifffile is there wherever ImProc runs."""
    CHANNELS_FIRST = True

    def setUp(self):
        super().setUp()
        self.a = vf.image((2, 2, 3, 24, 20))

    def write(self, a=None, **kw):
        a = self.a if a is None else a
        t, c, z, y, x = a.shape
        images = np.moveaxis(a, 2, 1).reshape(t * z, c, y, x)
        vf.write_lsm(self.path("a.lsm"), images, **dict(dict(z=z, t=t), **kw))
        return self.path("a.lsm")

    def test_equal_planes_pass(self):
        rec = self.same(self.write(), self.a)
        self.assertEqual((rec["planes"], rec["compression"], rec["images"], rec["positions"]), (12, ["none"], 6, 1))
        for dtype in ("uint8", "float32"):
            a = vf.image((1, 1, 2, 9, 7), dtype)
            self.same(self.write(a), a)
        a = vf.image((1, 3, 2, 9, 7), "uint8")
        self.same(self.write(a, planar=1), a)                    # the channels side by side in one strip
        with mock.patch.object(sd, "LSM_BAND_BYTES", 100):
            self.same(self.write(), self.a)

    def test_every_position_is_a_series(self):
        a = vf.image((4, 2, 3, 24, 20))                          # two positions with two time points each
        path = self.write(a, t=2, m=2)
        for s in (0, 1):
            self.same(path, a[2 * s: 2 * s + 2], series=s)
        self.fails("12 of 12", path, a[2:], series=0)

    @unittest.skipUnless(installed("imagecodecs"), "imagecodecs is not installed")
    def test_compressed_strips(self):
        import imagecodecs
        for code, compress, name in ((5, imagecodecs.lzw_encode, "LZW"), (8, zlib.compress, "Deflate")):
            with self.subTest(name):
                path = self.write(code=code, compress=compress)
                self.assertEqual(self.same(path, self.a)["compression"], [name])
                with open(path, "rb") as fh:
                    data = bytearray(fh.read())
                strip = compress(self.a[1, 1, 1].tobytes())
                at = data.index(strip)
                data[at + 40: at + 400] = bytes(360)
                with open(path, "wb") as fh:
                    fh.write(data)
                rec = self.not_compared("1 of the 12 planes cannot be decoded by tifffile, their data are damaged: Z 1 C 1 T 1", path, self.a)
                self.assertEqual(rec["planes"], 11)
                self.same(self.write(code=code, compress=compress, reverse=True), self.a)   # the second channel stands first in the file

    def test_an_error_of_the_computer_is_no_damage_of_the_file(self):
        path = self.write(code=8, compress=zlib.compress)
        with mock.patch("tifffile.TiffPage.decode", side_effect=MemoryError("Unable to allocate 9 GiB")):
            rec = self.not_compared("tifffile cannot decode this series: MemoryError: Unable to allocate 9 GiB", path, self.a)
        self.assertNotIn("damaged", rec["reason"])

    def test_a_file_that_was_cut_short(self):
        path = self.write()
        with open(path, "rb") as fh:
            data = bytearray(fh.read())
        at = data.index(self.a[1, 0, 1].tobytes())
        # a cut file has its directories only where these stand before the pixels; here the size of the file is a made-up one
        with mock.patch("lmproc.second_decode.os.path.getsize", return_value=at + 41):
            def lost(a):
                a[1, 0, 1].reshape(-1).view(np.uint8)[41:] = 0
                a[1, 1, 1] = a[1, :, 2] = 0
            self.same(path, self.a, edit=lost, warning="Z 1 C 0 T 1 (rows 1 to 23 missing)")

    def test_a_plane_without_a_position(self):
        path = self.write(no_position=[4])
        self.same(path, self.a, edit=lambda a: a.__setitem__((1, slice(None), 1), 0), warning="2 of the 12 planes are not in the file")
        with open(path, "rb") as fh:
            head = np.frombuffer(fh.read(960), "<u2").reshape(24, 20)

        def rubbish(a):                                         # Bio-Formats reads from byte 0 of the file
            a[1, :, 1] = head
        rec = self.fails("gives pixels for 2 plane(s) that the file does not hold; the file gives no position for these pixels", path, self.a,
                         edit=rubbish, warning="2 of the 12 planes are not in the file")
        self.assertNotIn("They are zeros in the output", rec["warning"])

    def test_two_planes_at_one_place(self):
        self.same(self.write(twice=[4]), self.a, edit=lambda a: a.__setitem__((1, slice(None), 1), a[0, :, 0]),
                  warning="2 strip(s) of pixels stand at the same place as other data")

    def test_positions_of_4_gib_and_more(self):
        gib, t, p = 2 ** 30, 6, 2                                # two positions, recorded in turn; one directory names one position
        at, true = 5000, [[0] for _ in range(4 * t)]
        for k in range(t):
            for j in range(p):
                for small, n in ((0, gib - 512), (1, 48)):
                    true[2 * (j * t + k) + small] = [at]
                    at += n
        raw, n = [[v % 2 ** 32 for v in a] for a in true], [[gib - 512], [48]] * (p * t)
        self.assertEqual(sd.lsm_positions(raw, n, at, 1, p, t), true)
        self.assertIsNone(sd.lsm_positions(raw, n, at - 1, 1, p, t))                       # a file that was cut
        self.assertIsNone(sd.lsm_positions(raw, n, at, 1, 1, 1))                           # an order that is not known
        raw[-2], true[-2] = [0], [0]
        self.assertEqual(sd.lsm_positions(raw, n, at, 1, p, t), true)                      # a plane that was never written

    def test_a_large_file(self):
        with mock.patch.object(sd, "lsm_positions", return_value=None), mock.patch("lmproc.second_decode.os.path.getsize", return_value=2 ** 32):
            self.not_compared("gives only 32 bits of the position of each strip", self.write(), self.a, warning="look at the images")
        path = self.write(t=1, m=2)                              # two series: the positions are completed once
        with mock.patch.object(sd, "lsm_positions", side_effect=lambda raw, *_: raw) as made, \
                mock.patch("lmproc.second_decode.os.path.getsize", return_value=2 ** 32):
            for s in (0, 1):
                self.same(path, self.a[s: s + 1], series=s)
        self.assertEqual(made.call_count, 1)
        self.addCleanup(setattr, sd.LsmReader, "completed", (None, None))

    def test_a_thumbnail_that_is_missing(self):
        with open(self.write(), "rb") as fh:
            data = bytearray(fh.read())
        links, at = [4], int.from_bytes(data[4:8], "little")     # where each directory is named
        while at:
            links.append(at + 2 + 12 * int.from_bytes(data[at: at + 2], "little"))
            at = int.from_bytes(data[links[-1]: links[-1] + 4], "little")
        for k in (1, 2):                                         # the first thumbnail, the second image
            cut = data.copy()
            cut[links[k]: links[k] + 4] = data[links[k + 1]: links[k + 1] + 4]
            with open(self.path("a.lsm"), "wb") as fh:
                fh.write(cut)
            self.not_compared("is a thumbnail, and an image is expected there", self.path("a.lsm"), self.a[:1],
                              warning="look at the images: Bio-Formats takes every second directory of the file, and one is missing")

    def test_channels_of_different_depth(self):
        a = vf.image((1, 2, 1, 24, 20), "uint8")
        path = self.write(a, bits=[8, 16])
        wrong = a.copy()
        wrong[0, 1, 0] = np.frombuffer(a[0, 1, 0].astype("<u2").tobytes()[:480], np.uint8).reshape(24, 20)
        self.fails("channel 1 has 16 bits in the file, and Bio-Formats reads every channel with the 8 bits of the first", path, wrong)
        self.fails("channel 1 has 32 bits in the file", self.write(a, bits=[8, 32]), wrong)

    def test_an_acquisition_that_was_stopped(self):
        self.same(self.write(t=7), self.a, warning="planned with Z 3 and T 7, 21 images, and the file holds 6")
        self.assertIn("Bio-Formats gives Z 1, T 6", self.decode(self.write(t=7), np.moveaxis(self.a, 1, 2).reshape(6, 2, 1, 24, 20))["warning"])
        self.not_compared("so the position of an image is not known", self.write(m=2, z=2, t=2), self.a[0][None, :, :], warning="look at the positions")
        rec = self.not_compared("do not make the Z 3", self.write(t=2), self.a[:1], warning="images can be missing or stand at a wrong place")
        self.assertEqual(rec["planes"], 0)

    def test_z_and_t_that_bio_formats_exchanges(self):
        other = np.moveaxis(self.a, 1, 2).reshape(6, 2, 24, 20).reshape(3, 2, 2, 24, 20).transpose(0, 2, 1, 3, 4)
        self.same(self.write(), other, warning="Bio-Formats gives Z 2, T 3, and the images follow each other in the file as Z 3, T 2")

    def test_images_that_bio_formats_leaves_out(self):
        a = self.a[:, :, :2]
        self.fails("leaves out 2 whole plane(s) that the file holds: the image of TIFF directory 1", self.write(a, thumbnails=False), a[:1])
        self.fails("leaves out 1 whole plane(s) that the file holds: the image of TIFF directory 12, the last one", self.write(last="image"), self.a)
        self.same(self.write(last="empty"), self.a, warning="TIFF directory 12 has no pixels: the recording was stopped")
        self.same(self.write(last="other"), self.a)

    def test_types_of_pixels_that_the_file_states(self):
        a = vf.image((1, 1, 1, 9, 7), "float32")
        whole = a.view("uint32")
        self.not_compared("give other data types", self.write(whole, sample_format=1), a)  # whole numbers, which Bio-Formats takes for floats
        self.same(self.write(whole), a)
        self.not_compared("photometric interpretation 5", self.write(photometric=5), self.a)
        self.not_compared("photometric interpretation 0", self.write(photometric=0), self.a, warning="look at the image: Bio-Formats inverts the values")

    def test_what_is_not_an_lsm_file(self):
        import tifffile
        tifffile.imwrite(self.path("b.lsm"), self.a[0, 0], photometric="minisblack")
        self.not_compared("has no Zeiss block", self.path("b.lsm"), self.a[:1, :1])
        self.not_compared("the file has one directory", self.write(self.a[:1, :, :1], thumbnails=False), self.a[:1, :, :1])
        with open(self.path("c.lsm"), "wb") as fh:
            fh.write(b"\0" * 5000)
        self.assertTrue(self.not_compared("tifffile cannot open the file", self.path("c.lsm"), self.a)["exception"])


# --- .czi ----------------------------------------------------------------------------------------------------
class CziWithStandIn(Case):
    REPLACED = {"czifile": si.MODULES["czifile"]}

    def setUp(self):
        super().setUp()
        self.a = vf.image((2, 2, 3, 24, 20))

    def blocks(self, a=None, t0=0, step=1):
        a = self.a if a is None else a
        t, c, z = a.shape[:3]
        return [vf.czi_block(a[h, j, k], Z=k, C=j, T=t0 + step * h) for h in range(t) for k in range(z) for j in range(c)]

    def tiles(self, a, overlap=0, reverse=False, skip=(), **at):
        """The plane a in four tiles of the half size, numbered M 0 to 3, written in the order M 0, 1, 2, 3 or reversed."""
        h, w = a.shape[0] // 2, a.shape[1] // 2
        out = [vf.czi_block(a[y: y + h + overlap, x: x + w + overlap], X=x + 100, Y=y - 50, M=m, **at)
               for m, (y, x) in enumerate(((0, 0), (0, w), (h, 0), (h, w))) if m not in skip]
        return out[::-1] if reverse else out

    def write(self, blocks, name="a.czi", **kw):
        vf.write_czi(self.path(name), blocks, **kw)
        return self.path(name)

    def test_equal_planes_pass(self):
        rec = self.same(self.write(self.blocks()), self.a)
        self.assertEqual((rec["planes"], rec["compression"], rec["czi_blocks"]), (12, ["none"], {"Z": 3, "C": 2, "T": 2}))
        for dtype, kind in (("uint8", "GRAY8"), ("float32", "GRAY32FLOAT")):
            a = vf.image((1, 1, 1, 9, 7), dtype)
            self.same(self.write([vf.czi_block(a[0, 0, 0], kind)]), a)

    def test_a_changed_pixel_and_an_empty_plane_fail(self):
        path = self.write(self.blocks())
        self.fails("1 of 12", path, self.a, edit=lambda a: a.__setitem__((0, 1, 2, 3, 4), 0))
        self.fails("Bio-Formats gives an empty plane for Z 1 C 0 T 1, and the file holds its pixels", path, self.a,
                   edit=lambda a: a.__setitem__((1, 0, 1), 0))

    def test_colours_are_given_as_red_green_blue(self):
        a = vf.image((1, 2, 1, 24, 20, 3), "uint8")
        path = self.write([vf.czi_block(a[0, c, 0], "BGR24", C=c) for c in range(2)])
        self.same(path, a)
        self.fails("2 of 2", path, a[..., ::-1])

    def test_time_points_are_counted_from_the_first(self):
        gap = "the time points of the file are numbered 5, 8, and Bio-Formats numbers them 0 to 1"
        path = self.write(self.blocks(t0=5, step=3))
        self.same(path, self.a, warning=gap)

        def lost(a):                                            # Bio-Formats 8.0.0 takes the number for the place
            a[...] = 0
        self.fails("12 of 12 plane(s) decode differently", path, self.a, edit=lost)
        self.not_compared("planes along T cannot be paired", path, np.concatenate([self.a] * 2))

    def test_every_scene_is_a_series(self):
        a = vf.image((3, 2, 1, 24, 20))
        path = self.write([vf.czi_block(a[s, c, 0], S=s, C=c, X=1000 * s) for s in range(3) for c in range(2)])
        for s in range(3):
            self.same(path, a[s: s + 1], series=s, facts={"n_series": 3})
        self.fails("2 of 2", path, a[1:2], series=0)
        self.not_compared("make 3 series, and Bio-Formats gives 1", path, a[:1], facts={"n_series": 1}, warning="look at the images")
        self.not_compared("a picture of the label", path, a[:1], series=3, facts={"n_series": 3, "thumbnails": [3]})

    def test_scenes_and_views_that_do_not_begin_at_0(self):
        a = vf.image((2, 1, 1, 24, 20))
        path = self.write([vf.czi_block(a[s, 0, 0], S=s + 1, X=1000 * s) for s in range(2)])
        self.fails("series 0 holds scene 2 of the file, whose scenes are numbered from 1, and Bio-Formats gives it the name and the place of scene 1",
                   path, a[1:], facts={"n_series": 2})                                     # number 2 does not exist: it becomes the first
        for axis in "SBV":                                       # one scene, acquisition block or view that was saved alone
            with self.subTest(axis):
                self.same(self.write([vf.czi_block(a[0, 0, 0], **{axis: 2})]), a[:1], facts={"n_series": 1})

    def test_overlapping_tiles_are_painted_in_the_order_of_the_file(self):
        a = self.a[0, 0, 0]
        for reverse in (False, True):
            blocks = self.tiles(a, overlap=4, reverse=reverse)
            want = np.zeros((28, 24), a.dtype)
            for k, b in enumerate(blocks):                       # every tile has other pixels where it overlaps
                tile = np.full((b["axes"]["Y"][1], b["axes"]["X"][1]), k + 1, a.dtype)
                blocks[k] = vf.czi_block(tile, X=b["axes"]["X"][0], Y=b["axes"]["Y"][0], M=b["axes"]["M"][0])
                y, x = b["axes"]["Y"][0] + 50, b["axes"]["X"][0] - 100
                want[y: y + tile.shape[0], x: x + tile.shape[1]] = tile
            rec = self.decode(self.write(blocks), want[None, None, None])
            self.assertEqual((rec["status"], "pixels_in_several_blocks" in rec), ("identical", True))

    def test_a_tile_that_is_missing(self):
        a = self.a[:1, :, :1]
        path = self.write(self.tiles(a[0, 0, 0], C=0) + self.tiles(a[0, 1, 0], C=1, skip=(0, 2)))

        def hole(b):
            b[0, 1, 0, :, :10] = 0

        def moved(b):                                           # what Bio-Formats does when the left column is missing
            b[0, 1, 0, :, :10], b[0, 1, 0, :, 10:] = b[0, 1, 0, :, 10:].copy(), 0
        self.same(path, a, edit=hole, warning="Z 0 C 1 T 0 (2 tile(s) missing, at pixel (0, 0), (0, 12))")
        self.fails("puts Z 0 C 1 T 0 at the upper left corner of the image, and the file 10 pixels to the right and 0 down", path, a, edit=moved)

    def test_a_channel_that_lies_a_few_pixels_beside_the_other(self):
        """1.4.1 converts such a mosaic with a WARNING (lmproc.czi_names.moved_planes) up to a tenth of a tile, and refuses it from there on."""
        a = vf.image((1, 2, 1, 24, 41))
        a[0, 1, 0, :, 40] = 0                                                              # what the second channel lacks when it is moved
        for by, equal in ((1, True), (3, False)):                                          # the tiles are 20 and 21 (20) pixels wide
            wide = np.zeros((1, 2, 1, 24, 40 + by), a.dtype)
            wide[0, 0, 0], wide[0, 1, 0, :, :40] = np.pad(a[0, 0, 0, :, :40], ((0, 0), (0, by)), constant_values=7), a[0, 1, 0, :, :40]
            path = self.write([vf.czi_block(wide[0, 0, 0, :, :20], C=0, M=0, X=100), vf.czi_block(wide[0, 0, 0, :, 20:], C=0, M=1, X=120),
                               vf.czi_block(wide[0, 1, 0, :, :20], C=1, M=0, X=100 + by), vf.czi_block(wide[0, 1, 0, :, 20:40], C=1, M=1, X=120 + by)])
            if equal:
                rec = self.same(path, wide, warning="1 of the 2 planes hold the recorded pixels at another place: Bio-Formats draws them at the upper left "
                                                    "corner of the image, and the file Z 0 C 1 T 0 (1 pixels to the right and 0 down)")
                self.assertEqual(rec["planes_displaced"], 1)
            else:
                self.fails("the file 3 pixels to the right and 0 down", path, wide)

    def test_numbers_of_scenes_with_a_gap(self):
        a, black = vf.image((2, 1, 1, 24, 20)), np.zeros((1, 1, 1, 24, 20), "uint16")
        small = vf.czi_block(a[0, 0, 0, ::2, ::2], level=2, stored=(12, 10), S=0)
        small["axes"].update(X=(0, 20), Y=(0, 24))
        for more in ([], [small]):
            path = self.write([vf.czi_block(a[0, 0, 0], S=0), vf.czi_block(a[1, 0, 0], S=2, X=1000), *more])
            self.same(path, a[:1], facts={"n_series": 3})
            self.not_compared("the file holds no pixels of this series", path, black, series=1, facts={"n_series": 3},
                              warning="have a gap: for a number that the file does not hold, Bio-Formats gives an empty image")
            self.same(path, a[1:], series=2, facts={"n_series": 3})

    def test_scenes_that_bio_formats_puts_into_another_image(self):
        """Scenes that are not numbered from 0, as when they were saved out of a larger file."""
        a, black = vf.image((2, 1, 1, 24, 20)), np.zeros((1, 1, 1, 24, 20), "uint16")
        path = self.write([vf.czi_block(a[k, 0, 0], S=5 + k, X=1000 * k) for k in range(2)])
        both = np.zeros((1, 1, 1, 24, 1020), "uint16")
        both[..., :20], both[..., 1000:] = a[0], a[1]
        why = "its scenes are numbered from 5, and Bio-Formats puts them into the images as if they were numbered from 0"
        self.fails(f"series 0 holds the scenes 5, 6 of the file in one image: {why}", path, both, facts={"n_series": 2})
        self.fails(f"Bio-Formats gives an empty image for scene 6, which the file holds: {why}", path, black, series=1, facts={"n_series": 2})
        path = self.write([vf.czi_block(a[k, 0, 0], S=1 + 2 * k, X=1000 * k) for k in range(2)])            # 1 and 3
        self.fails("series 0 holds scene 3 of the file, whose scenes are numbered from 1", path, a[1:], facts={"n_series": 3})
        self.fails("Bio-Formats gives an empty image for scene 3, which the file holds", path, black, series=2, facts={"n_series": 3})
        self.fails("series 1 holds scene 1 of the file", path, a[:1], series=1, facts={"n_series": 3})
        path = self.write([vf.czi_block(a[k % 2, 0, 0], S=n, X=1000 * k) for k, n in enumerate((1, 4, 5))])         # 4 is in the fifth image
        self.fails("Bio-Formats gives an empty image for scene 4, which the file holds", path, black, series=3, facts={"n_series": 5})
        self.fails("series 4 holds scene 4 of the file", path, a[1:], series=4, facts={"n_series": 5})
        self.not_compared("the file holds no pixels of this series", path, black, series=2, facts={"n_series": 5}, warning="have a gap")

    def test_one_scene_of_several(self):
        a = self.a[:1, :1, :1]
        rec = self.same(self.write([vf.czi_block(a[0, 0, 0], S=3)], stated=dict(SizeS=4)), a, facts={"n_series": 1},
                        warning="the file holds scene 3 (counted from 0) of the 4 that its metadata state: Bio-Formats can give it the name")
        self.assertEqual(rec["czi_scene"], {"S": 3})

    def test_a_directory_that_contradicts_the_blocks(self):
        with open(self.write(self.blocks()), "rb") as fh:
            data = bytearray(fh.read())
        entry = data.index(b"DV", data.index(b"ZISRAWDIRECTORY"))
        size_z = data.index(b"Z\0\0\0", entry) + 8              # one plane of 3,276,801 would need gigabytes
        for at, value in ((size_z + 2, 50), (size_z - 4, 1), (entry + 2, 0), (entry + 18, 6), (entry + 22, 2), (entry + 6, 7), (entry + 14, 1)):
            wrong = data.copy()
            wrong[at] = value
            with open(self.path("b.czi"), "wb") as fh:
                fh.write(wrong)
            with self.subTest(at - entry):
                rec = self.not_compared("b.czi is damaged: its directory and 1 of its 12 blocks contradict each other", self.path("b.czi"), self.a,
                                        warning="look at the image")
                self.assertLess(rec["seconds"], 5)
        for place in (entry, data.index(b"DV")):                 # the number of axes, in the directory and in a block
            wrong = data.copy()
            wrong[place + 31] = 0x40
            with open(self.path("b.czi"), "wb") as fh:
                fh.write(wrong)
            self.not_compared("b.czi is damaged: the entry of a block has a number of axes that cannot be", self.path("b.czi"), self.a,
                              warning="look at the image")

    def test_a_mosaic_that_is_larger_than_the_image(self):
        a = self.a[:1, :1, :1]
        self.fails("the tiles of Z 0 C 0 T 0 span 20 x 24 pixels, and Bio-Formats gives an image of 15 x 24",
                   self.write(self.tiles(a[0, 0, 0])), a[..., :15])
        wide = np.zeros((1, 1, 1, 24, 30), a.dtype)
        wide[..., :20] = a
        self.same(self.path("a.czi"), wide, warning="the image has 30 x 24 pixels, and the tiles in the file span 20 x 24: the rest was not recorded")
        # Bio-Formats can give the first image the size of a tile of another scene: the border was not recorded, and is not of this image
        two = [vf.czi_block(a[0, 0, 0], S=0), vf.czi_block(vf.image((24, 30), seed=1), S=1, X=1000)]
        self.fails("the tiles of this image span 20 x 24 pixels, and Bio-Formats gives it 30 x 24, the size of a tile of another scene",
                   self.write(two), wide, n_series=2)

    def test_planes_that_were_recorded_at_several_places(self):
        a = self.a[:1, :, :1]
        self.same(self.write([vf.czi_block(a[0, c, 0], C=c, X=3 * c, Y=5 * c) for c in range(2)]), a,
                  warning="the planes were recorded at 2 places, up to 3 pixels apart in X and 5 in Y, also the channels of one image: the output "
                          "lays them on each other")

    def test_a_tile_at_the_place_of_another(self):
        a = self.a[:1, :1, :1]
        below = vf.czi_block(np.full((12, 10), 7, "uint16"), X=100, Y=-50, M=9)
        path = self.write([below] + self.tiles(a[0, 0, 0]))
        same = "1 tile(s) stand at the same place as another one, at pixel (0, 0): the output has one of them"
        self.same(path, a, warning=same)
        self.not_compared("the file holds pixels of Z 0 C 0 T 0 twice with different values, and Bio-Formats gives the first", path, a, warning=same,
                          edit=lambda b: b.__setitem__((0, 0, 0, slice(12), slice(10)), 7))

    def test_tiles_that_are_stored_in_another_size(self):
        a = self.a[:1, :1, :1]
        four = self.tiles(a[0, 0, 0])
        four[3] = vf.czi_block(a[0, 0, 0, 12::2, 10::2], stored=(6, 5), M=3)
        four[3]["axes"].update(X=(110, 10), Y=(-38, 12))
        self.fails("1 tile(s) of Z 0 C 0 T 0 are stored in another size than they have, and Bio-Formats leaves their place empty, the first at pixel "
                   "(10, 12)", self.write(four), a, edit=lambda b: b.__setitem__((..., slice(12, None), slice(10, None)), 0))

    def test_what_the_file_states_and_does_not_hold(self):
        self.same(self.write(self.blocks(), stated=dict(SizeZ=3, SizeT=9, SizeC=5)), self.a,
                  warning="its metadata state 9 time points (the file holds 2)")
        other = vf.czi_block(np.zeros((24, 20), "uint16"), Z=0, C=0, T=2, part=1)
        self.same(self.write(self.blocks() + [other]), self.a,
                  warning="1 blocks that the directory lists are in other files of the recording, which were not found")
        self.same(self.write(self.blocks(), behind=b"\1" * 5000), self.a)                 # bytes behind the end of the file are no segments

    def test_blocks_are_put_together_in_bands_and_decoded_once(self):
        a = self.a[:1, :1, :1]
        path = self.write(self.tiles(a[0, 0, 0]))
        with mock.patch.object(sd, "CZI_BAND_BYTES", 200):       # five rows
            si.CziFile.decoded.clear()
            self.same(path, a)
            self.assertEqual(len(si.CziFile.decoded), 4 if self.REPLACED else 0)
            with mock.patch.object(sd, "CZI_HELD_BYTES", 0):
                self.same(path, a)

    def test_a_block_that_holds_several_planes(self):
        a = self.a[:, :1]
        path = self.write([vf.czi_block(a[t, 0], T=t, Z=(0, 3)) for t in range(2)])
        self.same(path, a)
        self.fails("4 of 6 plane(s) decode differently", path, a, edit=lambda b: b.__setitem__((slice(None), 0, slice(1, None)), 0))

    def test_blocks_that_were_deleted_or_replaced(self):
        old = [vf.czi_block(np.full((24, 20), 7, "uint16"), Z=0, C=0, T=0, listed=False)]
        path = self.write(old + self.blocks())
        self.same(path, self.a)
        self.fails("1 block(s) that its directory does not list any more", path, self.a, edit=lambda a: a.__setitem__((0, 0, 0), 7))
        later = [vf.czi_block(np.full((24, 20), 7, "uint16"), Z=0, C=0, T=2, listed=False)]
        rec = self.not_compared("3 planes along T cannot be paired", self.write(self.blocks() + later, "c.czi"), np.concatenate([self.a, self.a[:1]]),
                                warning="1 block(s) that its directory does not list any more (replaced or deleted), and Bio-Formats uses them")
        self.assertEqual(rec["blocks_not_in_directory"], 1)
        gone = self.blocks()
        gone[0]["deleted"] = True
        self.same(self.write(gone, "b.czi"), self.a, edit=lambda a: a.__setitem__((0, 0, 0), 0), warning="1 of the 12 blocks that the directory")

    def test_a_file_that_holds_smaller_copies_only(self):
        small = vf.czi_block(self.a[0, 0, 0, ::2, ::2], level=2, stored=(12, 10))
        small["axes"].update(X=(0, 20), Y=(0, 24))
        path = self.write([small])
        self.fails("the output is an empty image: the file holds this image only as smaller copies", path, self.a[:1, :1, :1],
                   edit=lambda a: a.fill(0))
        self.same(self.write([small] + self.blocks()), self.a)   # beside the full size they do not count
        same = vf.czi_block(np.full((24, 20), 7, "uint16"), level=2, Z=0, C=0, T=0)
        self.same(self.write(self.blocks() + [same]), self.a)    # nor does a copy of the pyramid that is not smaller

    def test_a_picture_that_is_stored_finer_than_its_place(self):
        a = self.a[:1, :1, :1]
        fine = vf.czi_block(a[0, 0, 0], stored=(24, 20))
        fine["axes"].update(X=(0, 10), Y=(0, 12))
        self.assertEqual(self.same(self.write([fine]), a)["size_in_the_file"], [10, 12])
        path, other = self.write([fine], "s.czi"), self.path("s (1).czi")
        shutil.copy(path, other)
        self.same(path, a, facts={"used_files": [path, other]}, warning="one is a copy")
        self.not_compared("Z 0 C 0 T 0 has 10 x 12 pixels in the image and is stored as 20 x 24", self.write([fine] * 3), a[..., :12, :10],
                          edit=lambda b: b.fill(7), warning="look at the image")

    def test_a_plane_that_is_stored_in_another_size(self):
        a, fine = self.a[:1, :, :1], vf.image((48, 40), seed=5)
        for stored in (fine, fine[:6, :5]):                      # Zeiss' software makes it smaller, or larger; Bio-Formats does neither
            block = vf.czi_block(stored, C=1, stored=stored.shape)
            block["axes"].update(X=(0, 20), Y=(0, 24))
            path = self.write([vf.czi_block(a[0, 0, 0], C=0), block])
            text = f"Z 0 C 1 T 0 has 20 x 24 pixels in the image and is stored as {stored.shape[1]} x {stored.shape[0]}: Bio-Formats does not resize it "
            rec = self.fails("1 of 2 plane(s) decode differently in Bio-Formats and czifile; " + text + "and gives an empty plane", path, a,
                             edit=lambda b: b.__setitem__((0, 1), 0))
            self.assertEqual((rec["n_mismatched"], rec["mismatched_planes"][0]["zct"]), (1, [0, 1, 0]))
            rec = self.not_compared("1 of the 2 planes cannot be compared", path, a, warning="and Bio-Formats is not known to resize it")
            self.assertEqual(rec["planes"], 1)
        for stored in (fine, fine[:20, :24]):
            block = vf.czi_block(stored, C=1, stored=stored.shape)
            block["axes"].update(X=(0, 20), Y=(0, 24))
            self.fails("and cuts its rows wrongly", self.write([vf.czi_block(a[0, 0, 0], C=0), block]), a,
                       edit=lambda b: b.__setitem__((0, 1, 0), stored.ravel()[:480].reshape(24, 20)))
        def finer(pixels, c):
            block = vf.czi_block(pixels, C=c, stored=pixels.shape)
            block["axes"].update(X=(0, 20), Y=(0, 24))
            return block
        for value in (0, 500):                                   # one value everywhere: no row can be cut wrongly
            b = a.copy()
            b[0, 1] = value
            self.not_compared("1 of the 2 planes", self.write([vf.czi_block(b[0, 0, 0], C=0), finer(np.full((48, 40), value, "uint16"), 1)]), b)
        two = np.stack([fine, fine[::-1]])[None, :, None]        # both planes of an image as they are stored: nothing is cut
        path = self.write([finer(two[0, c, 0], c) for c in range(2)])
        self.not_compared("Z 0 C 0 T 0 has 20 x 24 pixels in the image and is stored as 40 x 48", path, two)

    def test_a_second_axis_in_z_c_and_t(self):
        a = self.a[:1, :1, :2]
        for axis, inner in (("R", "Z"), ("I", "C"), ("H", "T")):
            two = a.reshape(1, 1, 2, 24, 20) if axis == "R" else a.reshape(1, 2, 1, 24, 20) if axis == "I" else a.reshape(2, 1, 1, 24, 20)
            with self.subTest(axis):
                self.same(self.write([vf.czi_block(a[0, 0, k], **{axis: k}) for k in range(2)]), two)
                path = self.write([vf.czi_block(a[0, 0, 0], **{axis: 1})])
                self.same(path, a[:, :, :1])                     # Bio-Formats 9.0.0 counts from the lowest number of the file
                first = np.zeros_like(two)                       # Bio-Formats 8.0.0 from 0: the first plane is empty
                place = {"Z": (0, 0, 1), "C": (0, 1, 0), "T": (1, 0, 0)}[inner]
                first[place] = a[0, 0, 0]
                self.same(path, first, warning="1 of the 2 planes are not in the file")

    def test_raw_images_of_an_apotome(self):
        a = self.a[0, 0, :3]                                     # three images in one block, of which Bio-Formats gives the first
        xml = b"<METADATA><AttachmentSchema/><DecoderId>ApoTomeRaw</DecoderId></METADATA>"
        path = self.write([vf.czi_block(a.tobytes(), size=(24, 20), compression=121, xml=xml, Z=0, C=0, T=0)])
        self.not_compared("cannot decode the compression 121 (ApoTomeRaw)", path, a[None, None, :1],
                          warning="each block holds 3 images of the size of a plane, and Bio-Formats gives one of them (raw images of a Zeiss ApoTome")

    def test_a_compression_that_only_bio_formats_knows(self):
        path = self.write([vf.czi_block(b"\1" * 720, size=(24, 20), compression=504)])
        rec = self.not_compared("cannot decode the compression 504", path, self.a[:1, :1, :1], warning="Bio-Formats unpacks them, czifile does not")
        self.assertNotIn("look at", rec["warning"])
        self.write([vf.czi_block(b"\1" * 720, size=(24, 20), compression=99)])
        self.not_compared("cannot decode the compression 99", path, self.a[:1, :1, :1], warning="Bio-Formats does not know the compression 99 either")

    def test_a_block_that_cannot_be_decoded(self):
        blocks = self.blocks()
        blocks[4] = vf.czi_block(b"\1" * 300, size=(24, 20), compression=5, Z=2, C=0, T=0)
        rec = self.not_compared("1 of the 12 planes cannot be decoded by czifile", self.write(blocks), self.a)
        self.assertEqual((rec["planes"], rec["compression"]), (11, ["Zstandard", "none"]))
        self.not_compared("Bio-Formats gives an empty plane for 1 of them", self.path("a.czi"), self.a,
                          edit=lambda a: a.__setitem__((0, 0, 2), 0))

    def test_a_lost_part_of_compressed_data(self):
        """Known issue 365: a decoder can give pixels for it, and both readers use the same decoder for JPEG and JPEG XR."""
        for code, n in ((1, 512), (2, 512), (4, 4096), (6, 4096)):
            blocks = self.blocks()
            blocks[4] = vf.czi_block(b"\1" * 100 + b"\0" * n + b"\1", size=(24, 20), compression=code, Z=2, C=0, T=0)
            rec = self.not_compared("1 of the 12 planes cannot be decoded by czifile", self.write(blocks), self.a, warning="look at the image")
            self.assertIn(f"{n:,} or more zeros in a row from byte 100", rec["reason"])

    def test_files_that_bio_formats_puts_together(self):
        a = self.a[:1, :1, :1]
        four = self.tiles(a[0, 0, 0])
        paths = [self.write([b], n) for b, n in zip(four, ("s.czi", "s(1).czi", "s(2).czi", "s(10).czi"))]
        self.assertEqual(sd.czi_file_order(sorted(paths)), paths)
        named = ["a/Image_1 (2) b.czi", "a/Image_1(3).czi", "a/Image_1 (10).czi"]
        self.assertEqual(sd.czi_file_order(["a/Image_1 (10).czi", "a/Image_1.czi", "a/Image_1(3).czi", "a/Image_1 (2) b.czi"]),
                         ["a/Image_1.czi", *named])
        signs = ["s (-5).czi", "s (0).czi", "s (+1).czi", "s (2).czi"]                # Bio-Formats reads these numbers too
        self.assertEqual(sd.czi_file_order(["s (+1).czi", "s (2).czi", "s.czi", "s (0).czi", "s (-5).czi"]), ["s.czi", *signs])
        self.same(paths[1], a, facts={"used_files": sorted(paths)}, warning="Bio-Formats puts 4 files together into one image")

    def test_a_copy_and_another_recording_with_a_number_in_brackets(self):
        text = "Bio-Formats puts 2 files together into one image, because of their names: s.czi, s (1).czi. They hold "
        for make in (self.blocks, lambda a: self.tiles(a[0, 0, 0])):
            a = self.a if make == self.blocks else self.a[:1, :1, :1]
            path, other = self.write(make(a), "s.czi"), self.path("s (1).czi")
            shutil.copy(path, other)
            files = {"used_files": [other, path]}
            for p in (path, other):
                self.same(p, a, facts=files, warning=text + "the same planes with the same pixels: one is a copy")
            foreign = vf.image(a.shape, seed=8)
            self.write(make(foreign), "s (1).czi")
            differ = "different pixels of the same planes. Convert each from a folder of its own"
            self.same(path, a, facts=files, warning=text + differ)                         # the output is the image of the file itself
            self.fails(text + differ, path, foreign, facts=files)                          # here it is the image of the other one
            self.fails(text + differ, other, a, facts=files)
        self.write(self.blocks(vf.image((2, 2, 4, 24, 20), seed=8)), "s (1).czi")          # it has more planes
        path = self.write(self.blocks(), "s.czi")
        mixed = np.concatenate([self.a, vf.image((2, 2, 1, 24, 20), seed=9)], axis=2)
        self.fails("This file holds 3 planes along Z, 2 channels, 20 x 24 pixels, and Bio-Formats gives 4, 2, 20 x 24", path, mixed, facts=files)

    def test_a_name_for_which_bio_formats_opens_another_file(self):
        """For "name (anything).czi" Bio-Formats opens "name.czi", when there is one, and may leave out the file that was asked for."""
        a, other = self.a, vf.image(self.a.shape, seed=8)
        for names, mine in ((("Exp.czi",), "Exp (control).czi"), (("s.czi", "s (01).czi"), "s (1).czi")):
            used = [self.write(self.blocks(other), n) for n in names]
            path, facts = self.write(self.blocks(a), mine), {"used_files": used}
            text = f"Bio-Formats opened {', '.join(names)} instead of {mine}, because of the name: the output is made from that"
            self.fails(text, path, other, facts=facts, warning=text)
            self.same(path, a, facts=facts, warning=text)                                  # a copy: the pixels are right
            # the other file has another number of time points, scenes, or another type of the pixels
            self.fails(text, path, vf.image((3, *a.shape[1:])), facts=facts)
            self.fails(text, path, other, facts={**facts, "n_series": 2})
            self.fails("pixels for 12 plane(s) that the file does not hold", path, other, series=1, facts={**facts, "n_series": 2})
            self.fails("This file holds uint16, and Bio-Formats gives uint8", path, vf.image(a.shape, "uint8"), facts=facts)
            for more in ((0, 0), (0, 0), (0, 2), (0, 0), (0, 0)), ((0, 0), (0, 0), (0, 0), (0, 0), (0, 9)):        # with nothing in it
                self.fails("This file holds 3 planes along Z, 2 channels, 20 x 24 pixels, and Bio-Formats gives", path, np.pad(a, more), facts=facts)
        self.same(path, a, facts={"used_files": [os.path.join(self.tmp, ".", mine)]})      # the same file by another name
        # it has fewer scenes than this one, or other samples; four samples in both cannot be compared
        self.write([vf.czi_block(a[0, 0, 0], S=s, X=100 * s) for s in range(2)], mine)
        self.fails("The numbers of the scenes, views and acquisition blocks in the file make 2 series, and Bio-Formats gives 1", path, other,
                   facts={**facts, "n_series": 1})
        self.write(self.blocks(a), mine)
        four = vf.image((1, 1, 1, 24, 20, 4), "uint8")
        self.fails("The pixels have 1 samples in the file, and Bio-Formats gives 4", path, four, facts=facts)
        self.write([vf.czi_block(four[0, 0, 0], "BGRA32")], mine)
        self.not_compared("czifile replaces the fourth sample (alpha) of the pixels", path, four, facts=facts, warning=text)

    def test_a_copy_that_bio_formats_opens_instead(self):
        """"s (copy).czi" beside "s.czi", and a second copy of one part of a recording: the output is the image of this file too."""
        path, other = self.write(self.blocks(), "s.czi"), self.path("s (copy).czi")
        shutil.copy(path, other)
        text = "Bio-Formats opened s.czi instead of s (copy).czi, because of the name: one is a copy of the other"
        self.same(other, self.a, facts={"used_files": [path]}, warning=text)
        self.fails("1 of 12 plane(s)", other, self.a, facts={"used_files": [path]}, warning=text, edit=lambda a: a.__setitem__((0, 0, 2, 3, 3), 7))
        four, whole = self.tiles(self.a[0, 0, 0]), self.a[:1, :1, :1]
        names = "s.czi", "s(1) (1).czi", "s(2).czi", "s(3).czi"
        used = [self.write([b], n, stated={"CreationDate": "1"}) for b, n in zip(four, names)]
        for asked, warning in ((self.path("s(1).czi"), "Bio-Formats opened s.czi, s(1) (1).czi, s(2).czi, s(3).czi instead of s(1).czi"), (used[1], "4 files together")):
            shutil.copy(used[1], self.path("s(1).czi"))
            self.same(asked, whole, facts={"used_files": used}, warning=warning.replace("s.czi, s(1) (1).czi, s(2).czi, s(3).czi", "s(1) (1).czi"))

    def test_a_drive_that_gives_every_file_the_same_number(self):
        path = self.write(self.blocks(), "Exp (control).czi")
        other = vf.image(self.a.shape, seed=8)
        used, real = [self.write(self.blocks(other), "Exp.czi")], os.stat

        def stat(*args, **kw):
            got = real(*args, **kw)
            return os.stat_result((got.st_mode, 0, 0, *got[3:]), {"st_mtime_ns": got.st_mtime_ns})
        with mock.patch("os.stat", stat):
            self.assertTrue(os.path.samefile(path, used[0]))
            self.fails("Bio-Formats opened Exp.czi instead of Exp (control).czi", path, other, facts={"used_files": used})

    def test_another_recording_with_more_scenes(self):
        """The scenes of the file itself keep their numbers; the further ones are of the other file."""
        mine, others = vf.image((2, 24, 20)), vf.image((3, 24, 20), seed=8)
        path = self.write([vf.czi_block(p, S=s, X=100 * s) for s, p in enumerate(mine)], "s.czi", stated={"CreationDate": "1"})
        other = self.write([vf.czi_block(p, S=s, X=100 * s) for s, p in enumerate(others)], "s (1).czi", stated={"CreationDate": "2"})
        facts, differ = {"used_files": [path, other], "n_series": 3}, "are different recordings by their metadata"
        for s in range(2):
            self.same(path, mine[None, None, s:s + 1], series=s, facts=facts, warning=differ)
            self.fails(differ, path, others[None, None, s:s + 1], series=s, facts=facts)
        self.fails("pixels for 1 plane(s) that the file does not hold", path, others[None, None, 2:], series=2, facts=facts)

    def test_files_that_belong_together_or_do_not(self):
        """By the metadata, by the numbers of the tiles, and by their places."""
        four, foreign = self.tiles(self.a[0, 0, 0]), self.tiles(vf.image((24, 20), seed=8))
        whole, half = self.a[:1, :1, :1], self.a[:1, :1, :1, :12]
        for b in four[2:]:                                         # each file counts its tiles from 0; convert refuses these two: czi_names.py
            b["axes"]["M"] = (b["axes"]["M"][0] - 2, 1)
        paths = [self.path("s.czi"), self.path("s (1).czi")]
        for name, a, b, together, same in (
                ("the time is the same", dict(CreationDate="1", SizeM=4), dict(CreationDate="1", SizeM=4), True, True),
                ("the better time counts", dict(CreationDate="1", AcquisitionDateAndTime="3"), dict(CreationDate="2", AcquisitionDateAndTime="3"), True, True),
                ("one identifier, two numbers", {}, dict(part=1), True, True),
                ("each states its own tiles", dict(CreationDate="1", SizeM=2), dict(CreationDate="1", SizeM=3), True, True),
                ("nothing is known, and a number stands twice", {}, {}, True, False),
                ("another time", dict(CreationDate="1"), dict(CreationDate="2"), True, False),
                ("another size", dict(CreationDate="1", SizeX=20), dict(CreationDate="1", SizeX=30), True, False)):
            with self.subTest(name):
                part = b.pop("part", 0)
                self.write(four[:2], "s.czi", stated=a)
                self.write(four[2:], "s (1).czi", stated=b, part=part)
                if same:
                    self.same(paths[0], whole, facts={"used_files": paths}, warning="They hold different tiles or planes")
                else:
                    differ = "are different recordings by their metadata" if a else "They hold different pixels of the same planes"
                    self.fails(differ, paths[0], whole, facts={"used_files": paths}, warning=differ)
                    self.same(paths[0], half, facts={"used_files": paths}, warning=differ)
        # other recordings, of which only one has numbers of tiles, or another size of the frame, or another place of the stage
        one = self.a[0, 0, 0]
        for name, block in (("a number", vf.czi_block(foreign[0]["data"], size=(12, 10), M=0)), ("smaller", vf.czi_block(foreign[0]["data"], size=(12, 10))),
                            ("moved", vf.czi_block(vf.image((24, 20), seed=8), X=3, Y=-2))):
            with self.subTest(name):
                self.write([vf.czi_block(one)], "s.czi")
                self.write([block], "s (1).czi")
                self.same(paths[0], whole, facts={"used_files": paths}, warning="They hold different pixels of the same planes")
                self.fails("They hold different pixels", paths[0], whole, facts={"used_files": paths}, edit=lambda a: a.__setitem__((..., 2, 3), 7))

    def test_a_copy_of_a_file_that_holds_a_tile_twice(self):
        four, again = self.tiles(self.a[0, 0, 0]), self.tiles(vf.image((24, 20), seed=8))[1]
        shown = self.a[:1, :1, :1].copy()
        shown[..., :12, 10:] = vf.image((24, 20), seed=8)[:12, 10:]
        path, other = self.write(four + [again], "s.czi"), self.path("s (1).czi")
        shutil.copy(path, other)
        self.same(path, shown, facts={"used_files": [path, other]}, warning="They hold the same planes with the same pixels: one is a copy; "
                                                                           "1 tile(s) stand at the same place as another one")

    def test_the_files_are_compared_once_for_all_series(self):
        path, other = self.write([vf.czi_block(self.a[0, 0, 0], S=s, X=100 * s) for s in range(5)], "s.czi"), self.path("s (1).czi")
        shutil.copy(path, other)
        sd._czi_together.cache_clear()
        for s in range(5):
            self.same(path, self.a[:1, :1, :1], series=s, facts={"used_files": [path, other], "n_series": 5}, warning="one is a copy")
        self.assertEqual(sd._czi_together.cache_info().misses, 1)

    def test_a_neighbour_that_is_no_czi_file(self):
        path = self.write(self.blocks(), "s.czi")
        with open(self.path("s(1).tif"), "wb") as fh:
            fh.write(b"II*\0" + bytes(300))
        self.same(path, self.a, facts={"used_files": [path, self.path("s(1).tif")]}, warning="Bio-Formats also opened s(1).tif, because of the name")

    def test_channels_of_two_data_types_are_two_series(self):
        a, b = self.a[:1, :1, :1], vf.image((1, 1, 1, 24, 20), "uint8")
        path = self.write([vf.czi_block(a[0, 0, 0], C=0), vf.czi_block(b[0, 0, 0], "GRAY8", C=1)])
        self.same(path, a, facts={"n_series": 2})
        self.same(path, b, series=1, facts={"n_series": 2})
        self.not_compared("2 data types", path, a, facts={"n_series": 1}, warning="look at the image")

    def test_a_package_that_is_too_old(self):
        import czifile
        path = self.write(self.blocks())
        sd._czi_layout.cache_clear()
        with mock.patch.object(czifile, "CziSegment", None):
            del czifile.CziSegment
            try:
                self.not_compared("is too old: pip install czifile", path, self.a)
            finally:
                czifile.CziSegment = None

    def test_a_file_that_was_cut_short_never_passes(self):
        with open(self.write(self.blocks()), "rb") as fh:
            data = fh.read()
        for n in list(range(0, len(data) - 1000, 997)) + [700]:
            with open(self.path("cut.czi"), "wb") as fh:
                fh.write(data[:n])
            self.assertEqual(self.decode(self.path("cut.czi"), self.a)["status"], "not compared", n)


# --- the same with the packages themselves -------------------------------------------------------------------
@unittest.skipUnless(installed("oirfile"), "oirfile is not installed")
class OirAndOirfile(Case):
    def test_both_give_the_same_planes(self):
        import oirfile
        for dtype in ("uint8", "uint16"):
            a = vf.image((2, 2, 3, 24, 20), dtype)
            path = self.path(f"{dtype}.oir")
            vf.write_oir(path, vf.oir_blocks([(f"z{k + 1:03d}t{h + 1:03d}", j, a[h, j, k]) for h in range(2) for k in range(3) for j in range(2)], 10),
                         (24, 20), channels=(0, 1), axes=(("ZSTACK", 3), ("TIMELAPSE", 2)), dtype=dtype)
            self.same(path, a, facts={"channel_ids": [vf.guid(0), vf.guid(1)]})
            with oirfile.OirFile(path) as f:
                other = f.asarray()
            self.assertEqual(sorted(sha(p) for p in other.reshape(-1, 24, 20)), sorted(sha(p) for p in a.reshape(-1, 24, 20)))


@unittest.skipUnless(installed("oiffile"), "oiffile is not installed")
class OifWithOiffile(OifWithStandIn):
    REPLACED = {}


@unittest.skipUnless(installed("czifile"), "czifile is not installed")
class CziWithCzifile(CziWithStandIn):
    REPLACED = {}


# --- the comparison itself -----------------------------------------------------------------------------------
class Engine(Case):
    CHANNELS_FIRST = True

    def setUp(self):
        super().setUp()
        self.a = vf.image((1, 1, 4, 6, 5))
        vf.write_lsm(self.path("a.lsm"), self.a[0, 0][:, None], z=4)

    def test_without_the_library_nothing_is_compared(self):
        names = {".czi": "czifile", ".oib": "oiffile", ".oif": "oiffile"}
        for ext, lib in names.items():
            with open(self.path("x" + ext), "wb") as fh:
                fh.write(b"\1" * 200)
            with replaced({lib: None}):
                rec = self.decode(self.path("x" + ext), self.a)
            self.assertEqual((rec["status"], rec["decoder"]), ("not compared", f"{lib} not installed"))
            self.assertIn(f"pip install {lib}", rec["reason"])

    def test_a_library_that_cannot_be_loaded(self):
        """Built for another version of a package that it needs, for example."""
        with open(self.path("broken_reader.py"), "w", encoding="utf-8") as fh:
            fh.write("raise ValueError('numpy.dtype size changed')\n")
        sys.path.insert(0, self.tmp)
        self.addCleanup(sys.path.remove, self.tmp)
        with mock.patch.object(sd.LsmReader, "library", "broken_reader"):
            rec = self.not_compared("broken_reader is not installed or cannot be loaded", self.path("a.lsm"), self.a)
            self.assertEqual((rec["decoder"], "exception" in rec), ("broken_reader cannot be loaded (ValueError)", False))
            self.assertIn("numpy.dtype size changed", rec["reason"])

    def test_how_to_install_what_is_missing(self):
        self.assertEqual(sd.how_to_install("tifffile"), "")
        with replaced({"czifile": None, "oiffile": None}):
            self.assertEqual(sd.how_to_install("oiffile"), "pip install oiffile")
            self.assertIn("needs Python 3.12 or later", sd.how_to_install("czifile"))
        with replaced({"czifile": si._module("czifile", CziFile=si.CziFile)}):             # an old version has no CziSegment
            self.assertIn("pip install czifile", sd.how_to_install("czifile"))
        with replaced({"czifile": si.MODULES["czifile"], "oiffile": si.MODULES["oiffile"]}):
            self.assertEqual((sd.how_to_install("czifile"), sd.how_to_install("oiffile")), ("", ""))

    def test_planes_of_another_type_or_size_among_the_others(self):
        for odd, text in ((np.zeros((6, 5), "uint8"), "the file holds Z 2 C 0 T 0 as uint8"),
                          (np.zeros((3, 5), "uint16"), "Z 2 C 0 T 0 has another size in the file")):
            def rows(reader, i, real=sd.LsmReader.rows):
                return [odd] if i == 2 else real(reader, i)
            with mock.patch.object(sd.LsmReader, "rows", rows):
                self.not_compared("1 of the 4 planes cannot be compared", self.path("a.lsm"), self.a, warning="look at the image: " + text)

    def test_what_was_found_before_another_image_is_kept(self):
        def rows(reader, i, real=sd.LsmReader.rows):
            if i == 3:
                raise sd.Disagrees("this plane has another size")
            return real(reader, i)
        with mock.patch.object(sd.LsmReader, "rows", rows):
            rec = self.fails("the output is not the recorded image: this plane has another size; 1 of 3 plane(s) decode differently",
                             self.path("a.lsm"), self.a, edit=lambda a: a.__setitem__((0, 0, 1), 9))
        self.assertEqual((rec["planes"], rec["n_mismatched"], len(rec["mismatched_planes"])), (3, 1, 1))

    def test_every_format_is_named_where_the_others_are(self):
        self.assertEqual({e: V.SECOND_DECODERS[e] for e in sd.READERS},
                         {".czi": "czifile", ".lsm": "tifffile", ".oib": "oiffile", ".oif": "oiffile", ".oir": "lmproc", ".vsi": "imagecodecs"})
        rec = V.second_decoder_check(self.path("a.lsm"), None, {}, [], [], enabled=False)
        self.assertEqual((rec["decoder"], rec["passed"], rec["reason"][:12]), ("tifffile", None, "switched off"))

    def test_another_data_type_or_number_of_planes_is_not_compared(self):
        rec = V.second_decoder_check(self.path("a.lsm"), ".lsm", dict(series=0, size_z=4, size_c=1, size_t=1, size_y=6, size_x=5,
                                     rgb_channel_count=1, pixel_type="int16"), [(z, 0, 0) for z in range(4)], ["0" * 64] * 4)
        self.assertEqual((rec["status"], "give other data types" in rec["reason"]), ("not compared", True))
        self.assertIn("the file holds uint16 as tifffile reads it, and Bio-Formats gives int16", rec["warning"])
        rec = sd.second_decode(self.path("a.lsm"), ".lsm", dict(series=0, size_z=4, size_c=1, size_t=1, size_y=6, size_x=5, rgb_channel_count=1,
                               pixel_type="uint16"), [(z, 0, 0) for z in range(4)], ["0" * 64] * 3)
        self.assertEqual((rec["passed"], rec["reason"]), (None, "4 plane(s) named but 3 Bio-Formats digest(s) given"))

    def test_an_error_does_not_hide_a_disagreement_found_before_it(self):
        def rows(reader, i, real=sd.LsmReader.rows):
            if i == 2:
                raise OSError("the disk is gone")
            return real(reader, i)
        with mock.patch.object(sd.LsmReader, "rows", rows):
            rec = self.not_compared("tifffile cannot decode this series: OSError: the disk is gone", self.path("a.lsm"), self.a)
            self.assertEqual((rec["planes"], rec["exception"]), (2, "OSError: the disk is gone"))
            self.fails("then: tifffile cannot decode this series", self.path("a.lsm"), self.a, edit=lambda a: a.__setitem__((0, 0, 1), 0))

    def test_the_search_for_the_cause_does_not_hide_the_disagreement(self):
        wrong = dict(edit=lambda a: a.__setitem__((0, 0, 1), 9))
        for error in (ValueError("a fault of the reader"), sd.Unreadable("damaged")):
            with mock.patch.object(sd.LsmReader, "explain", side_effect=error):
                self.fails("1 of 4 plane(s) decode differently", self.path("a.lsm"), self.a, **wrong)
        with mock.patch.object(sd.LsmReader, "explain", side_effect=sd.NotCompared("both can be right")):
            rec = self.not_compared("both can be right", self.path("a.lsm"), self.a, **wrong)
            self.assertEqual(rec["planes"], 3)

    def test_a_plane_that_cannot_be_compared_does_not_end_the_comparison(self):
        def rows(reader, i, real=sd.LsmReader.rows):
            if i in (0, 2):
                raise sd.NotCompared("this one is not known")
            return real(reader, i)
        with mock.patch.object(sd.LsmReader, "rows", rows):
            rec = self.not_compared("2 of the 4 planes cannot be compared: Z 0 C 0 T 0, Z 2 C 0 T 0 (counted from 0): this one is not known",
                                    self.path("a.lsm"), self.a)
            self.assertEqual(rec["planes"], 2)
            self.fails("1 of 2 plane(s) decode differently", self.path("a.lsm"), self.a, edit=lambda a: a.__setitem__((0, 0, 3), 9))

    def test_warnings_are_kept_when_the_reader_stops(self):
        def rows(reader, i):
            reader.warnings.append("look at this")
            raise RuntimeError("a fault")
        with mock.patch.object(sd.LsmReader, "rows", rows):
            self.not_compared("tifffile cannot decode this series: RuntimeError: a fault", self.path("a.lsm"), self.a, warning="look at this")

    def test_only_the_first_planes_that_differ_are_listed(self):
        rec = sd.second_decode(self.path("a.lsm"), ".lsm", dict(series=0, size_z=4, size_c=1, size_t=1, size_y=6, size_x=5,
                               rgb_channel_count=1, pixel_type="uint16"), [(z, 0, 0) for z in range(4)], ["0" * 64] * 4, max_listed=2)
        self.assertEqual((rec["n_mismatched"], len(rec["mismatched_planes"])), (4, 2))

    def test_numbers_in_words(self):
        self.assertEqual(sd._ranges([4, 0, 1, 2, 7]), "0 to 2, 4, 7")
        self.assertEqual(sd._some("abcdefgh"), "a, b, c, d, e, f and 2 more")
        self.assertEqual(sd._plane_sha256(2 ** 20 + 3, 255), hashlib.sha256(b"\xff" * (2 ** 20 + 3)).hexdigest())


# --- the whole conversion, with Bio-Formats ------------------------------------------------------------------
CONVERT = """
import importlib, json, os, sys
repo, tmp, tiles, *paths = sys.argv[1:]
sys.path[:0] = [repo, os.path.join(repo, "tests", "lmproc")]
import yaml
import vendor_stand_ins as si
for name, module in si.MODULES.items():                    # a package that is not installed is replaced
    try:
        importlib.import_module(name)
    except ImportError:
        sys.modules[name] = module
from lmproc import channels as ch
from lmproc.bf import Source, start_jvm
from lmproc.convert import convert_series
if tiles == "not looked at":                               # what lmproc/czi_tiles.py and lmproc/czi_planes.py refuse reaches the second decoder
    import lmproc.czi_planes, lmproc.czi_tiles
    lmproc.czi_tiles.tiles_left_out = lmproc.czi_tiles.numbered_otherwise = lmproc.czi_planes.wrongly_read = lambda *a: ""
start_jvm("512m")
with open(os.path.join(repo, "config", "lmproc", "pipeline.example.yaml"), encoding="utf-8") as fh:
    cfg = yaml.safe_load(fh)
said = {}
for path in paths:
    name = os.path.basename(path)
    with Source(path) as s:
        for k in range(s.series_count):
            out = os.path.join(tmp, "out", f"{name}_{k}")
            row = dict(series=k, channels=json.dumps(ch.classify_generic(s.series_info(k))), enrich="{}", path=path, out_base="x",
                       out_tif=os.path.join(out, "tif", "x.ome.tif"), out_png_dir=os.path.join(out, "png"), out_folder=name, name="x",
                       series_class="raw", action="convert")
            try:
                rep = convert_series(s, row, cfg, {}, {})
                second = (rep.get("verification") or {}).get("second_decoder") or {}
                said[f"{name} {k}"] = [rep.get("status"), second.get("status"), second.get("planes"), second.get("reason"), second.get("warning", "")]
            except Exception as err:
                said[f"{name} {k}"] = ["raised", type(err).__name__, None, str(err), ""]
            said[f"{name} {k}"].append(os.path.exists(row["out_tif"]))
print("RESULT " + json.dumps(said))
"""


class WithBioFormats(Case):
    """The files of vendor_files.py, converted. What Bio-Formats decodes from them is what the second reader decodes."""

    def convert(self, *paths, tiles="looked at"):
        repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        r = subprocess.run([sys.executable, "-c", CONVERT, repo, self.tmp, tiles, *paths], capture_output=True, text=True, cwd=self.tmp)
        self.assertIn("RESULT ", r.stdout, r.stdout[-2000:] + r.stderr[-3000:])
        return json.loads(r.stdout.split("RESULT ", 1)[1].splitlines()[0])

    def test_the_formats_are_converted_and_compared(self):
        why = heavy_deps_missing()
        if why:
            self.skipTest(why)
        a = vf.image((2, 2, 3, 24, 20))                          # T C Z Y X
        t, c, z = a.shape[:3]
        blocks = vf.oir_blocks([(f"z{k + 1:03d}t{h + 1:03d}", j, a[h, j, k]) for h in range(t) for k in range(z) for j in range(c)], 10)
        vf.write_oir(self.path("a.oir"), blocks, (24, 20), channels=(1, 0), axes=[("ZSTACK", z), ("TIMELAPSE", t)])
        planes = {f"C{j + 1:03d}Z{k + 1:03d}T{h + 1:03d}": a[h, j, k] for h in range(t) for k in range(z) for j in range(c)}
        vf.write_oif(self.path("a.oif"), planes, dict(X=20, Y=24, C=c, Z=z, T=t), "XYCZT", references=[a[0, 0, 0]])
        images = np.moveaxis(a, 2, 1).reshape(t * z, c, 24, 20)
        vf.write_lsm(self.path("a.lsm"), images, z=z, t=t)
        vf.write_lsm(self.path("no_position.lsm"), images, z=z, t=t, no_position=[4])
        vf.write_czi(self.path("a.czi"), [vf.czi_block(a[h, j, k], S=s, T=h, Z=k, C=j, X=1000 * s)
                                          for s in range(2) for h in range(t) for k in range(z) for j in range(c)])
        got = self.convert(*(self.path(n) for n in ("a.oir", "a.oif", "a.lsm", "a.czi", "no_position.lsm")))
        for name, n in {"a.oir 0": 12, "a.oif 0": 12, "a.oif 1": 1, "a.lsm 0": 12, "a.czi 0": 12, "a.czi 1": 12}.items():
            self.assertEqual(got.pop(name), ["ok", "identical", n, "", "", True], name)
        status, second, _, reason, _, kept = got.pop("no_position.lsm 0")      # Bio-Formats gives the first bytes of the file
        self.assertEqual((got, second, kept), ({}, "MISMATCH", False), reason)
        self.assertNotEqual(status, "ok")
        self.assertIn("gives pixels for 2 plane(s) that the file does not hold", reason)

    def test_czi_with_several_scenes(self):
        """Four kinds of files with several scenes that Bio-Formats 8.0.0 and 9.0.0 draw wrongly without a message, and one that they draw
        rightly (KNOWN_ISSUES 95, 110). Each scene: (columns, rows of tiles, whether it has a smaller copy), then the size of a tile. The
        scenes are numbered from 0, in one file from 5. The first file is refused by lmproc/czi_tiles.py (tests in test_czi_tiles); here it
        is converted without that check, and the second decoder finds it too. Then a file with one scene whose last tile is lower than the
        one beside it: its image is cut to the height of the last tile. Since 1.4.1 lmproc/czi_planes.py refuses all of them but "right"
        (tests in test_czi_planes); the second decoder finds each of them without that check."""
        why = heavy_deps_missing()
        if why:
            self.skipTest(why)
        files = {"one_tile_kept": (((2, 1, False), (2, 1, False)), ((24, 20), (24, 20))),          # as many scenes as tiles in a scene
                 "narrow_scene": (((4, 1, True), (1, 3, True)), ((24, 20), (24, 20))),
                 "sizes_differ": (((1, 1, False), (1, 1, False)), ((24, 40), (24, 20))),
                 "black_border": (((1, 1, False), (1, 1, False)), ((24, 20), (24, 40))),
                 "from_5": (((4, 1, True), (3, 1, True)), ((24, 20), (24, 20))),
                 "right": (((4, 1, True), (3, 1, True)), ((24, 20), (24, 20)))}
        for name, (scenes, tiles) in files.items():
            blocks = []
            for s, ((across, down, smaller), (h, w)) in enumerate(zip(scenes, tiles), 5 if name == "from_5" else 0):
                a = vf.image((down * h, across * w), seed=s)
                blocks += [vf.czi_block(a[j * h: (j + 1) * h, i * w: (i + 1) * w], S=s, M=j * across + i, X=1000 * s + i * w, Y=j * h)
                           for j in range(down) for i in range(across)]
                if smaller:
                    small = a[::2, ::2]
                    blocks.append(vf.czi_block(small.tobytes(), size=a.shape, stored=small.shape, level=2, S=s, X=1000 * s))
            vf.write_czi(self.path(f"{name}.czi"), blocks)
        a = vf.image((24, 40), seed=9)
        a[20:, 20:] = 0
        small = a[::2, ::2]
        vf.write_czi(self.path("last_tile_lower.czi"), [vf.czi_block(a[:, :20], S=0, M=0), vf.czi_block(a[:20, 20:], S=0, M=1, X=20),
                                                        vf.czi_block(small.tobytes(), size=a.shape, stored=small.shape, level=2, S=0)])
        got = self.convert(*(self.path(f"{name}.czi") for name in (*files, "last_tile_lower")), tiles="not looked at")
        self.assertEqual(self.convert(self.path("right.czi")), {k: v for k, v in got.items() if k.startswith("right.czi")})
        for key, cause in {"one_tile_kept.czi 0": "span 40 x 24 pixels, and Bio-Formats gives an image of 20 x 24",
                           "one_tile_kept.czi 1": "span 40 x 24 pixels, and Bio-Formats gives an image of 20 x 24",
                           "narrow_scene.czi 1": "Bio-Formats gives an empty plane for Z 0 C 0 T 0, and the file holds its pixels",
                           "from_5.czi 0": "series 0 holds the scenes 5, 6 of the file in one image",
                           "from_5.czi 1": "Bio-Formats gives an empty image for scene 6, which the file holds",
                           "sizes_differ.czi 0": "span 40 x 24 pixels, and Bio-Formats gives an image of 20 x 24",
                           "last_tile_lower.czi 0": "span 40 x 24 pixels, and Bio-Formats gives an image of 40 x 20",
                           "black_border.czi 0": "span 20 x 24 pixels, and Bio-Formats gives it 40 x 24, the size of a tile of another scene"}.items():
            status, second, _, reason, _, kept = got.pop(key)
            self.assertEqual((second, kept), ("MISMATCH", False), (key, reason))
            self.assertNotEqual(status, "ok", key)
            self.assertIn(cause, reason, key)
        self.assertEqual(got, {f"{name} {k}": ["ok", "identical", 1, "", "", True]
                               for name, k in (("narrow_scene.czi", 0), ("sizes_differ.czi", 1), ("black_border.czi", 1), ("right.czi", 0), ("right.czi", 1))})


if __name__ == "__main__":
    unittest.main(verbosity=2)
