# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of the second, independent decode of an Imaris .ims source with h5py (lmproc.verify.second_decode_ims,
ims_layout, ims_chunks_not_stored).

Purpose
    For an .ims source, h5py (the HDF5 C library, with the filters of hdf5plugin when it is installed) decodes
    every full-resolution plane a second time and each plane must give the SHA-256 that Bio-Formats gave. These
    tests show that agreement passes and is recorded with the versions of the decoder; that the padding Imaris
    adds beyond the image does not enter a plane; that the byte order of the file does not matter; that a
    disagreement fails and names the plane with both digests, also when it is found before a decode error; that
    each compressed chunk is read once whatever order the planes are listed in; that chunks the file never
    stored are counted (HDF5 gives them as zeros without an error, so two readers agree there); and that a file
    the two readers cut differently, a missing h5py, a missing compression filter and a file
    h5py cannot open are recorded as "not compared" (never as passed). Since after 1.4.2 also: a smaller resolution level
    that Bio-Formats gives as a series of its own is compared; planes of zeros that no second reader confirmed fail; and with
    the pinned Bio-Formats, whose cache gives such planes, a file in blocks one plane deep is converted right, because ImProc
    switches the cache off (lmproc.bf.imaris_cache_off; needs Java).
Inputs
    no Imaris file and no Java: small files of the Imaris 5.5 layout are written here with h5py into a temporary
    folder (attributes stored as arrays of single bytes, as Imaris stores them; data sets padded beyond the
    image size); the Bio-Formats digests are those of the same numpy array. The test that a real file and
    Bio-Formats agree is not here: it needs public .ims files and Java (see the report beside the patch).
How to run
    python -m unittest discover -s tests/lmproc -p test_second_decoder_ims.py -v    (repository root,
    environment lmproc; skips itself when h5py is not installed: pip install h5py hdf5plugin)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

import numpy as np
import pandas as pd
import tifffile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lmproc import bf  # noqa: E402
from lmproc import catalog as cat  # noqa: E402
from lmproc import convert as cv  # noqa: E402
from lmproc import verify as V  # noqa: E402
import test_everyday_fixes as te  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    import h5py
except ImportError:            # the tests that need a real HDF5 file skip themselves
    h5py = None
try:
    import hdf5plugin
except ImportError:
    hdf5plugin = None


def sha(a):
    return hashlib.sha256(np.ascontiguousarray(a).tobytes()).hexdigest()


def text_attr(value):
    """An attribute as Imaris writes it: the text as an array of single bytes."""
    return np.array(list(str(value)), dtype="S1")


def info_of(z, c, t, y, x, pixel_type="uint16", series=0):
    return dict(series=series, size_z=z, size_c=c, size_t=t, size_y=y, size_x=x, rgb_channel_count=1,
                pixel_type=pixel_type, image_count=z * c * t)


def write_ims(path, data, pad=(2, 3, 5), chunks=(2, 4, 4), dtype=None, compression=None, sizes=None,
              dataset_info=True, stored=None, extra_level=True, smaller=()):
    """Write `data` (T, C, Z, Y, X) as an Imaris 5.5 file. Each data set is padded by `pad` (Z, Y, X) with
    nonzero values that are not part of the image; `sizes` {(t, c): (Z, Y, X)} overrides the stated size of a
    channel; `stored` = a slice (Z, Y, X) of the image that is written (the rest of the data set is never
    stored: its chunks stay unallocated). `smaller`: arrays (T, C, Z, Y, X), written as resolution levels 1, 2, ... of their
    own size; without them, `extra_level` writes one level of sevens that states half the size."""
    T, C, Z, Y, X = data.shape
    dtype = np.dtype(dtype or data.dtype)
    with h5py.File(path, "w") as f:
        f.attrs["ImarisVersion"] = text_attr("5.5.0")
        if dataset_info:
            img = f.create_group("DataSetInfo/Image")
            for k, v in (("X", X), ("Y", Y), ("Z", Z)):
                img.attrs[k] = text_attr(v)
        for n, small in enumerate(smaller, 1):
            for t, c in np.ndindex(small.shape[:2]):
                g = f.create_group(f"DataSet/ResolutionLevel {n}/TimePoint {t}/Channel {c}")
                for ax, size in zip("ZYX", small.shape[2:]):
                    g.attrs[f"ImageSize{ax}"] = text_attr(size)
                g.create_dataset("Data", data=np.pad(small[t, c], ((0, 1), (0, 2), (0, 3)), constant_values=9), chunks=True)
        levels = ["ResolutionLevel 0"] + (["ResolutionLevel 1"] if extra_level and not len(smaller) else [])
        for level in levels:
            for t in range(T):
                for c in range(C):
                    g = f.create_group(f"DataSet/{level}/TimePoint {t}/Channel {c}")
                    sz, sy, sx = (sizes or {}).get((t, c), (Z, Y, X))
                    for k, v in (("ImageSizeX", sx), ("ImageSizeY", sy), ("ImageSizeZ", sz)):
                        g.attrs[k] = text_attr(v)
                    shape = (Z + pad[0], Y + pad[1], X + pad[2])
                    if level != "ResolutionLevel 0":          # a smaller level
                        shape = (max(1, shape[0] // 2), max(1, shape[1] // 2), max(1, shape[2] // 2))
                        for k, v in zip(("ImageSizeZ", "ImageSizeY", "ImageSizeX"), shape):
                            g.attrs[k] = text_attr(v)
                        g.create_dataset("Data", data=np.full(shape, 7, dtype), chunks=True)
                        continue
                    d = g.create_dataset("Data", shape=shape, dtype=dtype, chunks=chunks, compression=compression,
                                         fillvalue=0)
                    if stored is None:
                        full = np.full(shape, 9, dtype)        # the padding: nonzero, outside the image
                        full[:Z, :Y, :X] = data[t, c]
                        d[...] = full
                    else:
                        sl = tuple(slice(*s.indices(n)) for s, n in zip(stored, (Z, Y, X)))
                        d[sl] = data[t, c][sl]


class StandInDataset:
    """An h5py.Dataset stand-in that serves a numpy array and fails after `fail_after` reads."""

    def __init__(self, a, fail_after=None):
        self._a, self.shape, self.dtype, self.chunks = a, a.shape, a.dtype, None
        self._fail_after, self.reads = fail_after, 0

    def __getitem__(self, key):
        if self._fail_after is not None and self.reads >= self._fail_after:
            raise OSError("Can't synchronously read data (filter returned failure)")
        self.reads += 1
        return self._a[key]


class StandInGroup(dict):
    def __init__(self, members=(), attrs=None):
        super().__init__(members)
        self.attrs = attrs or {}


def stand_in_file(data, fail_channel=None):
    """A stand-in h5py.File of the Imaris layout; the data set of channel `fail_channel` cannot be read."""
    T, C, Z, Y, X = data.shape
    tps = {}
    for t in range(T):
        chans = {}
        for c in range(C):
            attrs = {"ImageSizeX": text_attr(X), "ImageSizeY": text_attr(Y), "ImageSizeZ": text_attr(Z)}
            fail = 0 if c == fail_channel else None
            chans[f"Channel {c}"] = StandInGroup({"Data": StandInDataset(data[t, c], fail)}, attrs)
        tps[f"TimePoint {t}"] = StandInGroup(chans)
    return StandInGroup({V.IMS_LEVEL0: StandInGroup(tps)})


@unittest.skipIf(h5py is None, "h5py is not installed (pip install h5py hdf5plugin)")
class SecondDecodeIms(unittest.TestCase):
    """second_decode_ims, ims_layout and ims_chunks_not_stored on small files of the Imaris layout."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "x.ims")
        rng = np.random.default_rng(27)
        self.data = rng.integers(1, 4095, size=(2, 3, 5, 6, 7), dtype=np.uint16)     # T C Z Y X
        self.info = info_of(5, 3, 2, 6, 7)
        # Bio-Formats lists the planes of an .ims in the order XYZCT
        self.zct = [(z, c, t) for t in range(2) for c in range(3) for z in range(5)]
        self.bf = [sha(self.data[t, c, z]) for z, c, t in self.zct]

    def tearDown(self):
        self.tmp.cleanup()

    @unittest.skipIf(hdf5plugin is None, "hdf5plugin is not installed")
    def test_a_lost_block_of_lz4_is_damage(self):
        """Known issue 611: LZ4 has no checksum, and both readers give the same wrong pixels for it."""
        rng = np.random.default_rng(5)
        smooth = (np.hypot(*np.mgrid[-256:256, -256:256]) * 9 + rng.integers(0, 60, (3, 512, 512))).astype(np.uint16)          # noise in the low byte: about 400 KiB a plane
        info, zct = info_of(3, 1, 1, 512, 512), [(z, 0, 0) for z in range(3)]

        def write(data, hole=None, **how):
            write_ims(self.path, data[None, None], pad=(0, 0, 0), chunks=(1, *data.shape[1:]), extra_level=False)
            with h5py.File(self.path, "r+") as f:
                group = f["DataSet/ResolutionLevel 0/TimePoint 0/Channel 0"]
                del group["Data"]
                at = group.create_dataset("Data", data=data, chunks=(1, *data.shape[1:]), **how).id.get_chunk_info(1).byte_offset
            if hole:
                with open(self.path, "r+b") as fh:
                    fh.seek(at + hole)
                    fh.write(bytes(4096))
        lz4 = dict(hdf5plugin.LZ4(), shuffle=True)
        for name, hole, damaged in (("whole", None, 0), ("in the literals", 40_000, 1)):
            with self.subTest(name):
                write(smooth, hole, **lz4)
                with h5py.File(self.path) as f:
                    try:
                        now = f["DataSet/ResolutionLevel 0/TimePoint 0/Channel 0/Data"][:]
                    except OSError:
                        self.skipTest("this hole stops the decoder, so nothing wrong passes")
                self.assertEqual(bool((now != smooth).any()), bool(damaged))
                rec = V.second_decode_ims(self.path, info, zct, [sha(x) for x in now])
                self.assertEqual((rec["status"], rec.get("planes_unreadable", 0)), ("not compared" if damaged else "identical", damaged), rec)
                if damaged:
                    self.assertIn("their data are damaged: Z 1 C 0 T 0", rec["reason"])
                    self.assertIsNone(V.ims_not_confirmed(rec, info, [sha(x) for x in now], None, True)["passed"])
        # noise beside black, which LZ4 cannot make smaller and stores as it is, and black planes: thousands of zeros, and no damage
        noise = rng.integers(0, 256, (3, 1024, 1024), dtype=np.uint8)
        noise[1, 500, :] = 0
        for data in (noise, np.zeros_like(noise), np.where(np.mgrid[:3, :1024, :1024][1] < 500, noise, 0).astype(np.uint8)):
            write(data, **hdf5plugin.LZ4())
            self.assertEqual(V.second_decode_ims(self.path, info_of(3, 1, 1, 1024, 1024, "uint8"), zct, [sha(x) for x in data])["status"], "identical")

    def test_zeros_in_a_block_of_lz4(self):
        def chunk(*blocks, size=100_000, block=50_000):
            return size.to_bytes(8, "big") + block.to_bytes(4, "big") + b"".join(len(b).to_bytes(4, "big") + b for b in blocks)
        good, hole = b"\1" * 9000, b"\1" * 99 + bytes(4096) + b"\1" * 99
        self.assertEqual(V.zeros_in_lz4(chunk(good, good)), "")
        self.assertIn("from byte 9,119 ", V.zeros_in_lz4(chunk(good, hole)))
        self.assertEqual(V.zeros_in_lz4(chunk(good, hole + b"\1" * (50_000 - len(hole)))), "")                  # stored as it is
        for odd in (b"", bytes(5000), chunk(good)[:20] + bytes(5000), chunk(block=0) + bytes(5000)):
            V.zeros_in_lz4(odd)

    def test_agreement_passes_and_is_recorded_with_the_decoder_versions(self):
        write_ims(self.path, self.data)
        rec = V.second_decode_ims(self.path, self.info, self.zct, self.bf)
        self.assertEqual(rec["status"], "identical", rec["reason"])
        self.assertTrue(rec["passed"])
        self.assertEqual(rec["planes"], 30)
        self.assertEqual(rec["match"], "position")
        self.assertEqual(rec["ims_sizes"], {"Z": 5, "Y": 6, "X": 7, "C": 3, "T": 2})
        self.assertTrue(rec["decoder"].startswith(f"h5py {h5py.__version__} (HDF5 {h5py.version.hdf5_version})"))
        self.assertEqual(rec["chunks_not_stored"], 0)
        # chunks (2, 4, 4) over the image (5, 6, 7): 3 x 2 x 2 per data set, 6 data sets
        self.assertEqual(rec["chunks_in_planes"], 3 * 2 * 2 * 6)
        for key in ("reason", "n_mismatched", "mismatched_planes", "seconds"):
            self.assertIn(key, rec)

    def test_one_pixel_disagreeing_fails_and_names_the_plane_with_both_digests(self):
        other = self.data.copy()
        other[1, 2, 3, 4, 5] += 1
        write_ims(self.path, other)
        rec = V.second_decode_ims(self.path, self.info, self.zct, self.bf)
        self.assertEqual(rec["status"], "MISMATCH")
        self.assertFalse(rec["passed"])
        self.assertEqual(rec["n_mismatched"], 1)
        bad = rec["mismatched_planes"][0]
        self.assertEqual(bad["zct"], [3, 2, 1])
        self.assertEqual(bad["plane"], self.zct.index((3, 2, 1)))
        self.assertEqual(bad["bioformats_sha256"], self.bf[bad["plane"]])
        self.assertEqual(bad["h5py_sha256"], sha(other[1, 2, 3]))

    def test_all_zero_planes_from_bioformats_fail(self):
        # what bfconvert 8.1.0 to 9.0.0 write for a public .ims (planes of zeros, exit 0) must not pass
        write_ims(self.path, self.data)
        zeros = sha(np.zeros((6, 7), np.uint16))
        rec = V.second_decode_ims(self.path, self.info, self.zct, [zeros] * 30)
        self.assertEqual(rec["status"], "MISMATCH")
        self.assertEqual(rec["n_mismatched"], 30)
        self.assertEqual(len(rec["mismatched_planes"]), 20)                   # at most max_listed

    def test_the_padding_beyond_the_image_is_not_part_of_a_plane(self):
        write_ims(self.path, self.data, pad=(3, 10, 1))
        rec = V.second_decode_ims(self.path, self.info, self.zct, self.bf)
        self.assertEqual(rec["status"], "identical", rec["reason"])

    def test_byte_order_of_the_file_does_not_matter(self):
        write_ims(self.path, self.data, dtype=">u2")
        rec = V.second_decode_ims(self.path, self.info, self.zct, self.bf)
        self.assertEqual(rec["status"], "identical", rec["reason"])

    def test_compressed_chunks_are_each_read_once_in_any_plane_order(self):
        write_ims(self.path, self.data, compression="gzip")
        reads = []
        real = h5py.Dataset.__getitem__

        def counting(ds, key):
            reads.append(ds.name)
            return real(ds, key)
        shuffled = list(range(30))
        np.random.default_rng(3).shuffle(shuffled)
        zct = [self.zct[i] for i in shuffled]
        bf = [self.bf[i] for i in shuffled]
        with mock.patch.object(h5py.Dataset, "__getitem__", counting):
            rec = V.second_decode_ims(self.path, self.info, zct, bf)
        self.assertEqual(rec["status"], "identical", rec["reason"])
        self.assertEqual(len(reads), 6)                  # one slab per channel and time point (5 planes fit)
        self.assertIn("Deflate (1)", rec["filters"])
        # with the smallest slabs, one row of chunks (2 planes, 4 rows): 3 x 2 reads per data set, still each chunk once
        reads.clear()
        with mock.patch.object(V, "IMS_SLAB_BYTES", 1), mock.patch.object(h5py.Dataset, "__getitem__", counting):
            rec = V.second_decode_ims(self.path, self.info, zct, bf)
        self.assertEqual(rec["status"], "identical", rec["reason"])
        self.assertEqual(len(reads), 36)

    def test_chunks_never_stored_are_counted(self):
        # only Z 0-1 of every channel is stored: the chunks of Z 2-4 read as zeros and agree with zero planes
        write_ims(self.path, self.data, stored=np.s_[0:2, :, :])
        expect = self.data.copy()
        expect[:, :, 2:] = 0
        bf = [sha(expect[t, c, z]) for z, c, t in self.zct]
        rec = V.second_decode_ims(self.path, self.info, self.zct, bf)
        self.assertEqual(rec["status"], "identical", rec["reason"])
        # chunk rows along Z: [0, 2) stored, [2, 4) and [4, 6) not: 2 x 2 x 2 chunks per data set, 6 data sets
        self.assertEqual(rec["chunks_not_stored"], 2 * 2 * 2 * 6)
        self.assertEqual(rec["chunks_in_planes"], 3 * 2 * 2 * 6)

    def test_chunk_count_of_one_data_set(self):
        write_ims(self.path, self.data[:1, :1], stored=np.s_[0:1, 0:4, 0:4])
        with h5py.File(self.path, "r") as f:
            d = f["DataSet/ResolutionLevel 0/TimePoint 0/Channel 0/Data"]
            self.assertEqual(V.ims_chunks_not_stored(d, (5, 6, 7)), (3 * 2 * 2 - 1, 3 * 2 * 2))
            self.assertEqual(V.ims_chunks_not_stored(d, (1, 4, 4)), (0, 1))

    def test_another_data_type_is_compared_by_its_values(self):
        """Known issue 196: passed as "not compared" up to 1.4.0, also when -500 came out as 65036."""
        write_ims(self.path, self.data.astype(np.int32))
        rec = V.second_decode_ims(self.path, self.info, self.zct, self.bf)
        self.assertEqual((rec["status"], rec["data_types"]), ("identical", "h5py int32, Bio-Formats uint16: the values are compared"))
        low = self.data.astype(np.int16)
        low[0, 0, 0, 0, :2] = -500, -1
        write_ims(self.path, low)
        same_bytes = [hashlib.sha256(low[t, c, z].tobytes()).hexdigest() for z, c, t in self.zct]
        rec = V.second_decode_ims(self.path, self.info, self.zct, same_bytes)
        self.assertEqual((rec["status"], rec["passed"]), ("MISMATCH", False))
        self.assertIn("2 value(s) of the file are others in the output: it holds int16 by h5py, and Bio-Formats gives uint16", rec["reason"])
        self.assertNotIn("not compared", rec["reason"])

    def test_an_image_of_another_size_than_the_file_states_fails(self):
        # Bio-Formats 8.0.0 takes X and Y from the last attribute of the file with these names: a second, smaller data
        # set crops the first, without an error
        write_ims(self.path, self.data)
        for change, words in (({"size_x": 4, "size_y": 3}, "a part of the image is not in the output (axis Y, X)"),
                              ({"size_z": 4}, "a part of the image is not in the output (axis Z)"),
                              ({"size_c": 2}, "a part of the image is not in the output (axis C)"),
                              ({"size_t": 1}, "a part of the image is not in the output (axis T)"),
                              ({"size_t": 3, "size_x": 6}, "a part of the image is not in the output (axis X)"),
                              ({"size_x": 9}, "pixels that the file does not hold (axis X)")):
            rec = V.second_decode_ims(self.path, dict(self.info, **change), self.zct, self.bf)
            self.assertEqual((rec["status"], rec["passed"]), ("MISMATCH", False), change)
            self.assertIn(words, rec["reason"])
            self.assertIn("do not cut the file alike", rec["reason"])
            self.assertEqual((rec["n_mismatched"], rec["mismatched_planes"]), (0, []))

    def bio_formats(self, t, gone=()):
        """(info, zct, digests) of Bio-Formats for `t` time points: planes that the file does not hold are zeros."""
        Z, Y, X = self.data.shape[2:]
        info = dict(self.info, size_t=t, image_count=Z * self.data.shape[1] * t)
        zct = [(z, c, k) for k in range(t) for c in range(self.data.shape[1]) for z in range(Z)]
        zero = np.zeros((Y, X), self.data.dtype)
        return info, zct, [sha(self.data[k, c, z] if k < len(self.data) and (k, c) not in gone else zero) for z, c, k in zct]

    def test_an_acquisition_that_was_stopped_is_compared_as_far_as_it_goes(self):
        """Bio-Formats gives every planned time point; those that were never recorded are zeros, with a WARNING. The stop
        can fall between two time points, inside one (a channel is not there), or leave a gap."""
        Z, C = self.data.shape[2], self.data.shape[1]
        self.assertEqual((len(self.data), C), (2, 3))
        for name, planned, gone in (("between two time points", 5, ()), ("inside a time point", 5, [(1, 2)]),
                                    ("inside the last one that was planned", 2, [(1, 1), (1, 2)]),
                                    ("a channel without a data set", 2, [(1, 2)]),
                                    ("a gap", 2, [(0, 0), (0, 1), (0, 2)])):
            with self.subTest(name):
                write_ims(self.path, self.data)
                with h5py.File(self.path, "r+") as f:
                    for t, c in gone:
                        group = f"DataSet/ResolutionLevel 0/TimePoint {t}/Channel {c}"
                        del f[group + "/Data" if name == "a channel without a data set" else group]
                    if name == "a gap":
                        del f["DataSet/ResolutionLevel 0/TimePoint 0"]
                info, zct, bf = self.bio_formats(planned, gone)
                n = Z * (C * (planned - 2) + len(gone))
                rec = V.second_decode_ims(self.path, info, zct, bf)
                self.assertEqual((rec["status"], rec["passed"], rec["planes"]), ("identical", True, len(zct) - n), rec["reason"])
                self.assertEqual(rec["planes_not_recorded"], n)
                self.assertIn(f"{n} of the {len(zct)} planes were never recorded: the .ims has no data for T ", rec["warning"])
                bad = zct.index((1, 0, 1))                                    # a recorded plane that differs still fails
                rec = V.second_decode_ims(self.path, info, zct, bf[:bad] + ["0" * 64] + bf[bad + 1:])
                self.assertEqual((rec["status"], rec["passed"], rec["n_mismatched"]), ("MISMATCH", False, 1))

    def test_pixels_that_the_file_does_not_hold_fail(self):
        write_ims(self.path, self.data)
        info, zct, bf = self.bio_formats(3)
        bf[-1] = sha(self.data[0, 0, 0])
        rec = V.second_decode_ims(self.path, info, zct, bf)
        self.assertEqual((rec["status"], rec["passed"], rec["n_mismatched"]), ("MISMATCH", False, 1))
        self.assertEqual(rec["mismatched_planes"][0]["zct"], [zct[-1][0], 2, 2])
        self.assertIn("gives pixels for 1 plane(s) that the file does not hold", rec["reason"])

    def test_a_cropped_image_of_a_stopped_acquisition_fails(self):
        """The missing channel ended the check before the sizes were looked at."""
        write_ims(self.path, self.data)
        with h5py.File(self.path, "r+") as f:
            del f["DataSet/ResolutionLevel 0/TimePoint 1/Channel 2"]
        rec = V.second_decode_ims(self.path, dict(self.info, size_x=4, size_y=3), self.zct, self.bf)
        self.assertEqual((rec["status"], rec["passed"]), ("MISMATCH", False))
        self.assertIn("a part of the image is not in the output (axis Y, X)", rec["reason"])

    def test_a_layer_of_chunks_larger_than_the_limit_is_read_in_bands(self):
        write_ims(self.path, self.data, compression="gzip")                 # chunks (2, 4, 4), image (5, 6, 7)
        reads, orig = [], h5py.Dataset.__getitem__

        def counting(ds, key):
            if isinstance(key, tuple):
                reads.append(tuple(k.stop - k.start if k.start is not None else k.stop for k in key))
            return orig(ds, key)
        for limit, want in ((100, {(2, 4, 7), (2, 2, 7), (1, 4, 7), (1, 2, 7)}), (2 ** 20, {(5, 6, 7)})):
            reads.clear()
            with mock.patch.object(h5py.Dataset, "__getitem__", counting), mock.patch.object(V, "IMS_SLAB_BYTES", limit):
                rec = V.second_decode_ims(self.path, self.info, self.zct, self.bf)
            self.assertEqual(rec["status"], "identical", rec["reason"])
            self.assertEqual(set(reads), want)                              # whole chunks, each read once
            self.assertEqual(len(reads), 6 * (6 if limit == 100 else 1))

    def test_a_series_that_cannot_be_paired_is_not_compared(self):
        write_ims(self.path, self.data)
        for change, words in (({"series": 1}, "series 1 is a smaller resolution level of the image, but no level of the file have"),
                              ({"rgb_channel_count": 3}, "several samples per pixel")):
            info = dict(self.info, **change)
            rec = V.second_decode_ims(self.path, info, self.zct, self.bf)
            self.assertEqual(rec["status"], "not compared", change)
            self.assertIsNone(rec["passed"])
            self.assertIn(words, rec["reason"])

    def test_a_smaller_resolution_level_is_compared_too(self):
        """Bio-Formats gives a level with fewer Z planes as a series of its own; the level with its size is found in the file."""
        rng = np.random.default_rng(5)
        one, two = (rng.integers(1, 4095, size=(2, 3, *size), dtype=np.uint16) for size in ((3, 3, 4), (2, 2, 3)))
        write_ims(self.path, self.data, smaller=(one, two))
        for series, level, a in ((1, 1, one), (2, 2, two), (1, 2, two)):       # level 1 can be a resolution of series 0
            _, _, z, y, x = a.shape
            zct = [(k, c, t) for t in range(2) for c in range(3) for k in range(z)]
            bf = [sha(a[t, c, k]) for k, c, t in zct]
            rec = V.second_decode_ims(self.path, info_of(z, 3, 2, y, x, series=series), zct, bf)
            self.assertEqual((rec["status"], rec["planes"], rec["ims_resolution_level"]), ("identical", len(zct), level), rec)
            bf[-1] = sha(np.zeros((y, x), np.uint16))
            rec = V.second_decode_ims(self.path, info_of(z, 3, 2, y, x, series=series), zct, bf)
            self.assertEqual((rec["status"], rec["passed"], rec["n_mismatched"]), ("MISMATCH", False, 1), rec)
        write_ims(self.path, self.data, smaller=(one, one))
        rec = V.second_decode_ims(self.path, info_of(3, 3, 2, 3, 4, series=1), [(0, 0, 0)], [sha(one[0, 0, 0])])
        self.assertEqual((rec["status"], rec["passed"]), ("not compared", None))
        self.assertIn("2 levels of the file have its size (Z, Y, X) (3, 3, 4)", rec["reason"])

    def test_channels_of_different_sizes_are_not_compared(self):
        write_ims(self.path, self.data, sizes={(0, 1): (5, 6, 6)})
        rec = V.second_decode_ims(self.path, self.info, self.zct, self.bf)
        self.assertEqual(rec["status"], "not compared")
        self.assertIn("different sizes", rec["reason"])
        self.assertIn("A part of a channel can be missing in the output", rec["warning"])

    def test_dataset_info_that_disagrees_with_the_channels_is_not_compared(self):
        write_ims(self.path, self.data)
        with h5py.File(self.path, "r+") as f:
            f["DataSetInfo/Image"].attrs["X"] = text_attr(8)
        rec = V.second_decode_ims(self.path, self.info, self.zct, self.bf)
        self.assertEqual((rec["status"], rec.get("warning")), ("not compared", None))        # Bio-Formats: the data sets
        self.assertIn("DataSetInfo/Image", rec["reason"])
        rec = V.second_decode_ims(self.path, dict(self.info, size_x=8), self.zct, self.bf)
        self.assertEqual((rec["status"], rec["passed"]), ("not compared", None))
        self.assertIn("A part of the image can be missing in the output", rec["warning"])

    def test_a_file_without_dataset_info_or_lower_levels_is_still_compared(self):
        write_ims(self.path, self.data, dataset_info=False, extra_level=False)
        rec = V.second_decode_ims(self.path, self.info, self.zct, self.bf)
        self.assertEqual(rec["status"], "identical", rec["reason"])

    def test_an_hdf5_file_that_is_not_imaris_is_not_compared(self):
        with h5py.File(self.path, "w") as f:
            f.create_dataset("data", data=np.zeros((2, 2)))
        rec = V.second_decode_ims(self.path, self.info, self.zct, self.bf)
        self.assertEqual(rec["status"], "not compared")
        self.assertIn("ResolutionLevel 0", rec["reason"])

    def test_a_missing_compression_filter_is_not_compared(self):
        write_ims(self.path, self.data, compression="gzip")
        with mock.patch.object(h5py.h5z, "filter_avail", lambda fid: fid != 1):
            rec = V.second_decode_ims(self.path, self.info, self.zct, self.bf)
        self.assertEqual(rec["status"], "not compared")
        self.assertIsNone(rec["passed"])
        self.assertIn("Deflate (1)", rec["reason"])
        self.assertEqual(rec["chunks_not_stored"], 0)          # the layout is known, so the count is given

    def test_a_file_h5py_cannot_open_is_not_compared(self):
        write_ims(self.path, self.data)
        with open(self.path, "r+b") as fh:
            fh.truncate(os.path.getsize(self.path) // 3)
        rec = V.second_decode_ims(self.path, self.info, self.zct, self.bf)
        self.assertEqual(rec["status"], "not compared")
        self.assertIsNone(rec["passed"])
        self.assertIn("exception", rec)

    def test_named_planes_and_digests_must_be_as_many(self):
        write_ims(self.path, self.data)
        rec = V.second_decode_ims(self.path, self.info, self.zct, self.bf[:-1])
        self.assertEqual(rec["status"], "not compared")
        self.assertIn("29 Bio-Formats digest(s)", rec["reason"])


    def test_the_check_of_convert_uses_it_and_can_be_switched_off(self):
        write_ims(self.path, self.data)
        for ext in (".ims", ".IMS", None):                       # the column ext of the catalogue, or the file name
            rec = V.second_decoder_check(self.path, ext, self.info, self.zct, self.bf)
            self.assertEqual((rec["status"], rec["passed"]), ("identical", True), rec)
            self.assertNotIn("warning", rec)
        rec = V.second_decoder_check(self.path, ".ims", self.info, self.zct, self.bf, enabled=False)
        self.assertEqual((rec["status"], rec["passed"], rec["decoder"]), ("not compared", None, "h5py"))
        self.assertIn(".ims: h5py", V.second_decoder_check("a.scn", ".scn", self.info, self.zct, self.bf)["reason"])

    def test_blocks_that_were_never_stored_give_a_warning(self):
        """Both readers give zeros for them, so the comparison passes: the record must say that the data are not there."""
        part = self.data.copy()
        part[:, :, 2:] = 0
        write_ims(self.path, part, stored=(slice(0, 2), slice(None), slice(None)))
        bf = [sha(part[t, c, z]) for z, c, t in self.zct]
        rec = V.second_decoder_check(self.path, ".ims", self.info, self.zct, bf)
        self.assertEqual((rec["status"], rec["passed"]), ("identical", True), rec)
        self.assertGreater(rec["chunks_not_stored"], 0)
        self.assertIn(f"{rec['chunks_not_stored']} of the {rec['chunks_in_planes']} blocks of the image are not stored",
                      rec["warning"])
        info, zct = dict(self.info, size_t=3), self.zct + [(z, c, 2) for c in range(3) for z in range(5)]
        rec = V.second_decoder_check(self.path, ".ims", info, zct, bf + [sha(np.zeros((6, 7), np.uint16))] * 15)
        self.assertEqual((rec["status"], rec["planes_not_recorded"]), ("identical", 15), rec)            # both warnings
        self.assertRegex(rec["warning"], "^15 of the 45 planes were never recorded.*Also, .* blocks of the image are not stored")


class PlanesOfZerosThatNobodyConfirmed(unittest.TestCase):
    """ims_not_confirmed through second_decoder_check: what happens to an .ims that the second decoder did not compare."""

    def setUp(self):
        self.info = info_of(3, 1, 1, 4, 5)
        self.zct = [(z, 0, 0) for z in range(3)]
        self.good = [sha(np.full((4, 5), z + 1, np.uint16)) for z in range(3)]
        self.zero = sha(np.zeros((4, 5), np.uint16))

    def check(self, hashes, ext=".ims", **kw):
        with mock.patch.dict(sys.modules, {"h5py": None, "hdf5plugin": None}):               # nothing can be compared
            return V.second_decoder_check("x" + ext, ext, self.info, self.zct, hashes, **kw)

    def test_a_plane_of_zeros_fails(self):
        rec = self.check([self.good[0], self.zero, self.zero], imaris_cache=bf.IMARIS_CACHE_OFF)
        self.assertEqual((rec["status"], rec["passed"], rec["zero_planes_not_confirmed"]), ("not compared", False, 2))
        for words in ("h5py is not installed", "2 of the 3 planes are all zeros"):
            self.assertIn(words, rec["reason"])
        self.assertIn("2 of the 3 planes are all zeros", cv.failure_reason({"second_decoder": rec}))
        self.assertEqual(self.check([self.zero] * 3)["passed"], False)                        # also without word of the cache

    def test_other_planes_are_as_before(self):
        rec = self.check(self.good, imaris_cache=bf.IMARIS_CACHE_OFF)
        self.assertEqual((rec["status"], rec["passed"]), ("not compared", None))
        self.assertEqual(rec["bioformats_imaris_cache"], bf.IMARIS_CACHE_OFF)
        self.assertNotIn("zero_planes_not_confirmed", rec)
        self.assertEqual(self.check([self.zero] * 3, ext=".scn")["passed"], None)             # another format: no rule

    def test_switched_off_on_purpose_is_a_warning(self):
        rec = self.check([self.zero, *self.good[:2]], enabled=False, imaris_cache=bf.IMARIS_CACHE_OFF)
        self.assertEqual((rec["status"], rec["passed"]), ("not compared", None))
        self.assertIn("1 of the 3 planes are all zeros", rec["warning"])
        self.assertNotIn("warning", self.check(self.good, enabled=False))

    def test_nothing_but_zeros_fails_also_when_switched_off(self):
        for release, warned in ((V.TESTED_BIOFORMATS, False), ("8.5.0", True)):
            rec = self.check([self.zero] * 3, enabled=False, imaris_cache=bf.IMARIS_CACHE_OFF, bioformats=release)
            self.assertEqual((rec["status"], rec["passed"], rec["zero_planes_not_confirmed"]), ("not compared", False, 3))
            for words in ("switched off by the configuration", "3 of the 3 planes are all zeros", "Set second_decoder.enabled to true",
                          "needs h5py, and hdf5plugin for LZ4"):
                self.assertIn(words, rec["reason"])
            self.assertEqual("warning" in rec, warned)                                        # the other release is still named
            self.assertNotIn("all zeros", rec.get("warning", ""))
        self.assertNotIn("second_decoder.enabled", self.check([self.zero] * 3)["reason"])     # it is on: no advice to switch it on
        self.assertEqual(self.check([self.zero] * 3, ext=".scn", enabled=False)["passed"], None)    # another format: no rule

    def test_a_cache_that_could_not_be_switched_off_fails(self):
        for enabled in (True, False):
            rec = self.check(self.good, enabled=enabled, imaris_cache=f"{bf.IMARIS_CACHE_NOT_OFF}: a reason")
            self.assertEqual((rec["status"], rec["passed"]), ("not compared", False))
            self.assertIn("could not be switched off: a reason", rec["reason"])

    @unittest.skipIf(h5py is None, "h5py is not installed")
    def test_zeros_that_the_file_holds_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.ims")
            black = np.zeros((1, 1, 3, 4, 5), np.uint16)
            write_ims(path, black)
            rec = V.second_decoder_check(path, ".ims", self.info, self.zct, [self.zero] * 3, imaris_cache="could not be switched off")
        self.assertEqual((rec["status"], rec["passed"]), ("identical", True), rec)

    @unittest.skipIf(h5py is None or hdf5plugin is None, "h5py or hdf5plugin is not installed")
    def test_lz4_that_was_not_compared(self):
        """Bio-Formats can give zeros in a part of such an image (KNOWN_ISSUES 91): it fails, or is a warning when the second
        decoder is switched off on purpose. A file that is compressed with what HDF5 has itself is as before."""
        with tempfile.TemporaryDirectory() as tmp:
            for name, how, doubt in (("lz4", hdf5plugin.LZ4(), True), ("gzip", "gzip", False)):
                path = os.path.join(tmp, name + ".ims")
                write_ims(path, np.stack([np.full((4, 5), z + 1, np.uint16) for z in range(3)])[None, None], compression=how)
                rec = V.second_decoder_check(path, ".ims", self.info, self.zct, self.good)
                self.assertEqual((rec["status"], rec["passed"]), ("identical", True), rec)
                off = V.second_decoder_check(path, ".ims", self.info, self.zct, self.good, enabled=False)
                self.assertEqual((off["passed"], "warning" in off, off["filters"]), (None, doubt, rec["filters"]), off)
                with mock.patch.object(h5py.h5z, "filter_avail", lambda x: x < 256):                  # as without hdf5plugin
                    rec = V.second_decoder_check(path, ".ims", self.info, self.zct, self.good)
                self.assertEqual((rec["status"], rec["passed"]), ("not compared", False) if doubt else ("identical", True), rec)
                if doubt:
                    for text in (rec["reason"], off["warning"]):
                        self.assertIn("compressed with LZ4 (32004), for which Bio-Formats can give zeros", text)
                    self.assertIn("pip install hdf5plugin", rec["reason"])
        self.assertIsNone(V.ims_filters(os.path.join(tmp, "gone.ims")))

    @unittest.skipIf(h5py is None or hdf5plugin is None, "h5py or hdf5plugin is not installed")
    def test_lz4_in_a_file_that_cannot_be_paired(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.ims")
            write_ims(path, np.ones((1, 1, 3, 4, 5), np.uint16), compression=hdf5plugin.LZ4())
            with h5py.File(path, "r+") as f:
                del f["DataSet/ResolutionLevel 0/TimePoint 0/Channel 0"].attrs["ImageSizeZ"]
            rec = V.second_decoder_check(path, ".ims", self.info, self.zct, self.good)
        self.assertEqual((rec["status"], rec["passed"], rec["filters"]), ("not compared", False, ["LZ4 (32004)"]), rec)

    def test_a_missing_filter_is_named_at_the_end_of_the_step(self):
        size = dict(vendor_source="Imaris", axes={})
        for reason, says in (("the data sets need the compression filter(s) LZ4 (32004), which this HDF5 cannot use (pip install "
                              "hdf5plugin)", True), ("the two readers do not cut the file alike", False)):
            rec = dict(verification=dict(second_decoder=dict(reason=reason), pixel_size_check=size))
            with mock.patch.object(cv, "recorded_conversion", return_value=("ok", rec)):
                self.assertEqual(cv.ims_not_compared({}), says, reason)


class SwitchTheCacheOff(unittest.TestCase):
    """lmproc.bf.imaris_cache_off with stand-ins for the Java objects: each state it can report."""

    class Field:
        def __init__(self, name, value=2 ** 30, stuck=False):
            self.name, self.value, self.stuck, self.open = name, value, stuck, False

        def getName(self):
            return self.name

        def setAccessible(self, yes):
            self.open = yes

        def setLong(self, obj, value):
            if not self.open:
                raise RuntimeError("IllegalAccessException")
            self.value = self.value if self.stuck else value

        def getLong(self, obj):
            return self.value

    def state(self, name, *fields):
        cls = types.SimpleNamespace(getName=lambda: name, getDeclaredFields=lambda: list(fields))
        inner = types.SimpleNamespace(getClass=lambda: cls)
        return bf.imaris_cache_off(types.SimpleNamespace(getReader=lambda: inner))

    def test_states(self):
        ims, limit = "loci.formats.in.ImarisHDFReader", self.Field("maxBufferSize")
        self.assertEqual(self.state(ims, self.Field("buffer"), limit), bf.IMARIS_CACHE_OFF)
        self.assertEqual(limit.value, 0)
        self.assertEqual(self.state(ims, self.Field("netcdf")), bf.IMARIS_CACHE_NONE)                       # 8.0.0 and 8.0.1
        self.assertEqual(self.state("loci.formats.in.ImarisReader", self.Field("buffer")), bf.IMARIS_CACHE_NONE)
        for fields, words in (((self.Field("buffer"),), "not the limit"),
                              ((self.Field("buffer"), self.Field("maxBufferSize", stuck=True)), "still 1073741824 bytes")):
            got = self.state(ims, *fields)
            self.assertTrue(got.startswith(bf.IMARIS_CACHE_NOT_OFF), got)
            self.assertIn(words, got)
        self.assertTrue(bf.imaris_cache_off(types.SimpleNamespace(getReader=lambda: None)).startswith(bf.IMARIS_CACHE_NOT_OFF))


@unittest.skipIf(h5py is None, "h5py is not installed")
class PixelSizeOfAnIms(unittest.TestCase):
    """The pixel size of every series of an .ims against the length of the image that the file states. Bio-Formats 8.0.0
    can give it the size of another level or another image of the file, and does not look at the unit."""

    FULL = (0.4, 0.4, 0.5)                                         # of an image of 7 x 6 x 5 pixels (X, Y, Z)
    LEVEL = (0.8, 0.8, 1.0)                                        # and of its smaller level of 3 x 3 x 2: each half the pixels

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "x.ims")
        write_ims(self.path, np.ones((2, 3, 5, 6, 7), dtype=np.uint16))
        self.state(((-1, 1.8), (0, 2.4), (10, 12.5)))

    def state(self, corners=(), unit=None, planes=None):
        with h5py.File(self.path, "r+") as f:
            a = f["DataSetInfo/Image"].attrs
            if planes is not None:
                a["Z"] = text_attr(planes)
            for i, (lo, hi) in enumerate(corners):
                a[f"ExtMin{i}"], a[f"ExtMax{i}"] = text_attr(lo), text_attr(hi)
            if unit is not None:
                a["Unit"] = np.frombuffer(unit, "S1") if unit else np.array([b""], "S1")

    def checks(self, full=FULL, level=LEVEL, planes=(5, 2)):
        """The outcome of the check of both series, when Bio-Formats gives them these sizes (X, Y, Z in um)."""
        infos = [dict(info_of(z, 3, 2, y, x, series=s), name=f"x.ims Resolution Level {s + 1}", is_rgb=False,
                      ome_channel_names=[None] * 3, **{f"physical_size_{ax}_um": v for ax, v in zip("xyz", um)})
                 for s, (z, y, x, um) in enumerate(((planes[0], 6, 7, full), (planes[1], 3, 3, level)))]
        row = pd.Series(dict(path=self.path, ext=".ims", name="x.ims"))
        with mock.patch.object(cat, "Source", te.fake_source(infos)):
            rows, _ = cat.probe_file(row, {})
        return [V.check_pixel_size(r, json.loads(r["enrich"]).get("vendor_pixel_size"), ".ims") for r in rows]

    def outcomes(self, *a, **k):
        return tuple(c["outcome"] for c in self.checks(*a, **k))

    def test_a_smaller_level_with_the_size_of_the_full_image(self):
        self.assertEqual(self.outcomes(), ("ok", "ok"))
        full, level = self.checks(level=self.FULL)
        self.assertEqual((full["outcome"], level["outcome"]), ("ok", "mismatch"))
        self.assertEqual({ax: (a["outcome"], round(a["vendor_um"], 4)) for ax, a in level["axes"].items()},
                         {"x": ("mismatch", 0.8), "y": ("mismatch", 0.8), "z": ("mismatch", 1.0)})

    def test_the_image_itself_with_the_size_of_another_image(self):
        self.assertEqual(self.outcomes(full=(0.8, 0.8, 0.5)), ("mismatch", "ok"))
        self.assertEqual(self.outcomes(full=(0.402, 0.4, 0.5)), ("mismatch", "ok"))                    # 0.5 % too large; 1.4.0 accepted 5 %
        self.assertEqual(self.outcomes(level=(0.804, 0.8, 1.0)), ("ok", "mismatch"))
        self.assertEqual(self.outcomes(full=(0.4 * (1 + 1e-9), 0.4, 0.5)), ("ok", "ok"))

    def test_a_mirrored_axis_is_compared_too(self):
        self.state(((1.8, -1), (0, 2.4), (10, 12.5)))
        self.assertEqual(self.outcomes(), ("ok", "ok"))
        self.assertEqual(self.outcomes(level=self.FULL), ("ok", "mismatch"))

    def test_the_unit_is_read(self):
        for unit in (b"", b"um", "\u00b5m".encode("utf8"), "\u00b5m".encode("latin-1"), "\u03bcm".encode("utf8"),
                     b"Micrometers"):
            self.state(unit=unit)
            self.assertEqual(self.outcomes(), ("ok", "ok"), unit)
            self.assertEqual(self.outcomes(level=self.FULL), ("ok", "mismatch"), unit)
        for unit, um in ((b"nm", 1e-3), (b"mm", 1e3), (b"m", 1e6), (b"nanometers", 1e-3), (b"Millimetres", 1e3),
                         (b"cm", 1e4), (b"meters", 1e6)):
            self.state(unit=unit)
            full, _ = self.checks()                                # Bio-Formats takes the numbers for um
            self.assertEqual(full["outcome"], "mismatch", unit)
            self.assertAlmostEqual(full["axes"]["x"]["vendor_um"] / um, 0.4)
            sizes = [tuple(v * um for v in size) for size in (self.FULL, self.LEVEL)]
            self.assertEqual(self.outcomes(*sizes), ("ok", "ok"), unit)

    def test_the_thickness_of_a_single_plane(self):
        """In um it is what Bio-Formats gives and is not compared; in another unit it is wrong by that unit."""
        self.state(planes=1)
        self.assertEqual(self.checks(planes=(1, 1))[0]["axes"]["z"]["reason"], "a single plane")
        self.state(unit=b"nm")
        z = self.checks(planes=(1, 1))[0]["axes"]["z"]
        self.assertEqual((z["outcome"], round(z["vendor_um"], 9)), ("mismatch", 0.0025))

    def test_a_unit_that_is_no_length(self):
        """The file says that its image is not calibrated: no size is compared, and lmproc.bf takes out the number that
        Bio-Formats gives as micrometres."""
        from lmproc.bf import Source
        for unit in (b"Pixel", b"voxels", b"?"):
            self.state(unit=unit)
            full, level = self.checks(full=(None,) * 3, level=(None,) * 3)
            self.assertEqual((full["outcome"], level["outcome"]), ("not_checked", "not_checked"), unit)
            self.assertIn("no unit of length that ImProc knows", full["axes"]["x"]["reason"])
            src = Source.__new__(Source)
            src.path, src.meta, src.pixel_sizes_removed = self.path, mock.Mock(**{"getImageCount.return_value": 2}), {}
            src.meta.getPixelsPhysicalSizeX.return_value = src.meta.getPixelsPhysicalSizeY.return_value = "1.002 um"
            src.meta.getPixelsPhysicalSizeZ.return_value = None
            with mock.patch("lmproc.bf.length_um", side_effect=lambda size: float(size.split()[0])):
                self.assertIn(unit.decode(), src._remove_pixel_size())
            self.assertEqual(src.pixel_sizes_removed, {0: {"x": 1.002, "y": 1.002}, 1: {"x": 1.002, "y": 1.002}})       # for `verify`
            self.assertEqual([c for c in src.meta.mock_calls if not c[0].startswith("get")],
                             [getattr(mock.call, f"setPixelsPhysicalSize{ax}")(None, s) for s in range(2) for ax in "XYZ"])
        self.state(unit=b"nm")
        src.meta = mock.Mock(**{"getImageCount.return_value": 2})
        self.assertEqual((src._remove_pixel_size(), src.meta.mock_calls), ("", []))

    def test_without_a_length_in_the_file_the_full_image_is_the_measure(self):
        with mock.patch.object(V, "_open_ims", side_effect=ImportError("h5py is not installed")):
            self.assertIn("h5py is not installed", V.ims_extent(self.path)["reason"])
            full, level = self.checks(level=self.FULL)
            self.assertEqual((full["outcome"], level["outcome"]), ("not_checked", "mismatch"))
            self.assertIn("h5py is not installed", full["axes"]["x"]["reason"])
            self.assertIn("series 0", level["vendor_source"])
            self.assertEqual(self.outcomes(), ("not_checked", "not_checked"))                # both are values of Bio-Formats: nothing is confirmed
        self.state((("", ""), (0, 2.4), (0, "nan")))                                       # one axis is stated
        full, level = self.checks(level=self.FULL)
        self.assertEqual([full["axes"][ax]["outcome"] for ax in "xyz"], ["not_checked", "ok", "not_checked"])
        self.assertEqual([level["axes"][ax]["outcome"] for ax in "xyz"], ["mismatch"] * 3)
        self.assertIn("reason", V.ims_extent(os.path.join(self.tmp.name, "none.ims")))

    def test_a_length_between_the_centres_of_the_first_and_last_pixel(self):
        """Two planes with a stated length of 1 um: 1 um apart only where the file says so in another place too (Andor Fusion). A size of n / (n - 1)
        times the length / the pixels was accepted by 1.4.0, also in X and Y, and can be that of another image in the file."""
        self.state(((0, 2.8), (0, 2.4), (0, 1)), planes=2)
        self.assertEqual(self.outcomes(full=(0.4, 0.4, 0.5), level=(0.8, 0.8, 0.5), planes=(2, 2)), ("ok", "ok"))
        self.assertEqual(self.outcomes(full=(0.4, 0.4, 1.0), planes=(2, 2))[0], "mismatch")
        self.assertEqual(self.outcomes(full=(2.8 / 6, 2.4 / 5, 0.5), planes=(2, 2))[0], "mismatch")
        with h5py.File(self.path, "r+") as f:
            f.create_group("DataSetInfo/CustomData").attrs["PSF Settings Configuration V2"] = text_attr('{"ResolutionZ": 1.0}')
        self.assertEqual(self.outcomes(full=(0.4, 0.4, 1.0), level=(0.8, 0.8, 1.0), planes=(2, 2)), ("ok", "ok"))

    def test_the_axis_that_fails_is_named(self):
        """A level of which only the distance of the planes is wrong: the reason in the record and the columns say so."""
        from lmproc.convert import failure_reason
        from lmproc.report import _pixel_size_check_columns
        check = self.checks(level=(*self.LEVEL[:2], 0.5))[1]
        self.assertEqual([check["axes"][ax]["outcome"] for ax in "xyz"], ["ok", "ok", "mismatch"])
        said = failure_reason({"pixel_size_check": dict(check, refused=True)})
        self.assertRegex(said, r"^pixel size Z: Bio-Formats 0\.5 um, vendor metadata 1 um \(Imaris")
        self.assertNotIn("X:", said)
        self.assertNotIn("catalogue", said)
        self.assertIn("run --steps catalog,convert", failure_reason({"pixel_size_check": dict(check, refused=True)}, True))      # the size in a catalogue of 1.4.0
        row = _pixel_size_check_columns(check)
        self.assertEqual((row["pixel_size_z_bioformats_um"], row["pixel_size_z_vendor_um"]), (0.5, 1.0))
        self.assertEqual(row["pixel_size_z_relative_difference"], check["axes"]["z"]["relative_difference"])
        self.assertEqual(list(_pixel_size_check_columns(None)), list(row))

    def test_a_replaced_size_is_expected_in_the_unit_in_which_it_is_written(self):
        """convert.on_pixel_size_mismatch: vendor writes um. Bio-Formats gives a length in metres, taken for um, in nm, and
        this unit was expected: no setting converted such a file with its right size."""
        from lmproc.convert import failure_reason
        facts = {"dimension_order": "XYZCT", "significant_bits": 16, "time_increment_s": None,
                 "units": {"x": "nm", "y": "nm", "z": "\u00b5m", "t": None}}
        written = {"x": {"um": 0.065, "source": "vendor_on_mismatch"}, "y": {"um": 0.065, "source": "vendor"},
                   "z": {"um": 1.0, "source": "bioformats"}}
        want = V.expected_pixel_facts(facts, written)
        self.assertEqual(want["units"], {"x": "\u00b5m", "y": "\u00b5m", "z": "\u00b5m", "t": None})
        self.assertEqual(V.expected_pixel_facts(facts, {"x": {"um": 0.065, "source": "bioformats"}})["units"]["x"], "nm")
        rec, ok = V.compare_pixel_facts(want, facts)                         # a unit that differs is named in the reason
        self.assertFalse(ok)
        said = failure_reason({"checks": {"pixel_facts": rec}})
        self.assertIn("unit of the pixel size X: \u00b5m expected, tifffile reads nm", said)
        self.assertNotIn("size Z", said)

    def test_the_command_verify_expects_the_size_that_the_file_states(self):
        """`lmproc verify` called an OME-TIFF with the wrong size of Bio-Formats verified, and the right one not."""
        from lmproc import verify_cli as VC
        first = dict(info_of(5, 3, 2, 6, 7), **{f"physical_size_{ax}_um": v for ax, v in zip("xyz", self.FULL)})
        level = dict(info_of(2, 3, 2, 3, 3, series=1), **{f"physical_size_{ax}_um": v for ax, v in zip("xyz", self.FULL)})
        from lmproc import catalog as cat
        stated = [cat.ims_pixel_size(info, V.ims_extent(self.path), first) for info in (first, level)] + [None]
        src, reader = mock.Mock(), mock.patch.object(cat, "stated_pixel_size", side_effect=stated)
        reader.start()
        self.addCleanup(reader.stop)
        sizes, check, rows = VC.expected_pixel_sizes(self.path, src, first)
        self.assertEqual((check["outcome"], rows, {v["source"] for v in sizes.values()}), ("ok", [], {"bioformats"}))
        sizes, check, rows = VC.expected_pixel_sizes(self.path, src, level)
        self.assertEqual({ax: round(v["um"], 4) for ax, v in sizes.items()}, {"x": 0.8, "y": 0.8, "z": 1.0})
        self.assertEqual((check["outcome"], len(rows)), ("mismatch", 3))
        self.assertTrue(all(r["outcome"].startswith("not compared: Bio-Formats gives 0.") for r in rows), rows)
        # the number that Bio-Formats makes of an image without a calibration is no size, also when another converter wrote it
        axis = dict(vendor_um=None, bioformats_um=None, outcome="not_checked", reason="unit Pixel")
        src.czi_pixel_sizes, src.pixel_size_removed, src.pixel_sizes_removed = None, "the unit is Pixel", {0: {"x": 1.002}}
        for um, said in ((1.002, 1), (0.5, 0)):
            rows = VC.rows_of_sizes_not_given(src, first, {"axes": {"x": axis}, "tolerance_relative": 1e-6},
                                              {"checks": {"physical_size_um": {"x": {"read_back_um": um, "expected_um": None}}}})
            self.assertEqual([r["outcome"] for r in rows], ["FAIL: the unit is Pixel"] * said)
        src.pixel_size_removed, axis = "", dict(axis, vendor_um=0.2)       # stated in the source, and only there
        for um, said in ((0.2, "pass"), (0.4, "FAIL"), (None, "not compared: Bio-Formats gives none, and the file has none")):
            rows = VC.rows_of_sizes_not_given(src, first, {"axes": {"x": axis}, "tolerance_relative": 1e-6},
                                              {"checks": {"physical_size_um": {"x": {"read_back_um": um, "expected_um": None}}}})
            self.assertEqual([(r["outcome"], r["source_value"]) for r in rows], [(said, "0.2")])
        sizes, check, rows = VC.expected_pixel_sizes("x.tif", src, level)              # no second reading: Bio-Formats
        self.assertEqual(([v["um"] for v in sizes.values()], check["outcome"], rows), (list(self.FULL), "not_checked", []))


@unittest.skipIf(h5py is None, "h5py is not installed")
class ConvertAnIms(unittest.TestCase):
    """The steps catalog, convert, render and report on small .ims files, with Bio-Formats: a pixel size of 0.1 um in the
    unit nm, which Bio-Formats 8.0.0 takes for 100 um, and an image without a calibration (unit Pixel)."""

    @classmethod
    def setUpClass(cls):
        import test_core_failure_reporting as core
        why = core.java_missing()
        if why:
            raise unittest.SkipTest(why)
        from lmproc.bf import start_jvm
        start_jvm()

    @staticmethod
    def whole_ims(path, unit, per_px, data=np.arange(3 * 32 * 40, dtype=np.uint16).reshape(1, 1, 3, 32, 40), **layout):
        """An .ims of 40 x 32 pixels and 3 planes that Bio-Formats reads: one channel, a date, per_px of the unit for each pixel."""
        write_ims(path, data, **{"extra_level": False, **layout})
        with h5py.File(path, "r+") as f:
            for k, v in dict(ImarisDataSet="ImarisDataSet", DataSetDirectoryName="DataSet", DataSetInfoDirectoryName="DataSetInfo").items():
                f.attrs[k] = text_attr(v)
            f.attrs["NumberOfDataSets"] = np.uint32([1])
            img = f["DataSetInfo/Image"].attrs
            img["Unit"] = text_attr(unit)
            for i, n in enumerate((40, 32, 3)):
                img[f"ExtMin{i}"], img[f"ExtMax{i}"] = text_attr("0"), text_attr(f"{n * per_px:g}")
            ch = f.create_group("DataSetInfo/Channel 0").attrs
            ch["Name"], ch["Color"] = text_attr("GFP"), text_attr("0.000 1.000 0.000")
            times = f.create_group("DataSetInfo/TimeInfo").attrs
            for k, v in dict(FileTimePoints=1, DatasetTimePoints=1, TimePoint1="2030-01-01 10:00:00.000").items():
                times[k] = text_attr(v)

    def run_steps(self, units, policy="refuse", without=(), release=V.TESTED_BIOFORMATS, second_on=True):
        """Convert one file per unit, as with the given release of Bio-Formats; returns (failed, lines of the log, conversion records, conversion_log.csv, OME-XML)."""
        import test_analysis as ta
        import test_core_failure_reporting as core
        from lmproc import cli
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        tmp = os.path.realpath(d.name)
        src, out = os.path.join(tmp, "src", "2030_01_01_test"), os.path.join(tmp, "out")
        os.makedirs(src)
        os.makedirs(os.path.join(tmp, "cfg"))
        for unit, per_px in units.items():
            self.whole_ims(os.path.join(src, unit + ".ims"), unit, per_px)
        cfg = ta.base_cfg(out)
        cfg.update(sources=[os.path.join(tmp, "src")], config_dir=os.path.join(tmp, "cfg"))
        cfg["convert"]["on_pixel_size_mismatch"], cfg["undated"]["action"] = policy, "convert"
        cfg["second_decoder"] = dict(enabled=second_on)

        def again(*steps, without=(), **opts):
            logs = []
            with mock.patch.dict(sys.modules, dict.fromkeys(without)):       # these cannot be imported
                failed = cli.run_steps(core.ns(**opts), cfg, cfg["work_dir"], list(steps), dict(core.VERSIONS, bioformats=release),
                                       lambda *x, at=None: logs.append(" ".join(map(str, x))))
            return failed, logs
        self.again, self.src, self.work_dir = again, src, cfg["work_dir"]
        failed, logs = again("catalog", "convert", "render", "report", without=without)
        records, xml = {}, {}
        for unit in units:
            # sorted: the order of a folder listing differs between computers, and the first level is the one meant
            hit = sorted(os.path.join(r, f) for r, _, fs in os.walk(out) for f in fs if f.startswith(unit) and "_superseded" not in r)
            with open(next(f for f in hit if f.endswith(".conversion.json")), encoding="utf8") as fh:
                records[unit] = json.load(fh)
            with tifffile.TiffFile(next(f for f in hit if f.endswith(".ome.tif"))) as tf:
                xml[unit] = tf.ome_metadata
        t = pd.read_csv(os.path.join(cfg["work_dir"], "reports", "conversion_log.csv"))
        try:
            self.bars = pd.read_csv(os.path.join(cfg["work_dir"], "scale_bars.csv"))
        except pd.errors.EmptyDataError:             # nothing was rendered
            self.bars = pd.DataFrame()
        return failed, logs, records, t.set_index("image"), xml

    def test_what_a_run_writes_and_says(self):
        failed, logs, rec, table, xml = self.run_steps({"nm": 100, "Pixel": 1, "um": 0.1})
        self.assertEqual(failed["convert"], 1, logs)
        self.assertEqual({u: r["status"] for u, r in rec.items()}, {"nm": "FAILED_VERIFICATION", "Pixel": "ok", "um": "ok"})
        why = "pixel size X: Bio-Formats 100"                                # in the log, the record and the table
        self.assertTrue([x for x in logs if x.startswith("FAIL") and why in x], logs)
        self.assertIn(why, rec["nm"]["reason"])
        self.assertIn(why, table.status_reason["nm"])
        self.assertNotIn("PhysicalSizeX", xml["Pixel"])                      # no size and no scale bar
        self.assertIn("Pixels.PhysicalSize(removed)", json.dumps(rec["Pixel"]))
        self.assertIn('PhysicalSizeX="0.1"', xml["um"])
        self.assertEqual(set(self.bars.base), {"um"})

    def one_file(self, layout, cache_on=False, without=(), data=None, second_on=True):
        """The conversion record and the planes of one .ims that is stored as `layout` says; `cache_on`: with the cache of
        Bio-Formats' reader as it is; `second_on`: second_decoder.enabled."""
        made = self.whole_ims
        data = (np.random.default_rng(4).random((1, 1, 5, 32, 40)) * 200 + 1).astype(np.uint16) if data is None else data
        off = (lambda reader: bf.IMARIS_CACHE_OFF) if cache_on else bf.imaris_cache_off         # it says so and does nothing
        with mock.patch.object(self, "whole_ims", lambda path, unit, px: made(path, unit, px, data=data, **layout)), \
                mock.patch.object(bf, "imaris_cache_off", off):
            failed, logs, records, _, _ = self.run_steps({"um": 0.1}, without=without, second_on=second_on)
        with tifffile.TiffFile(records["um"]["output"]) as tf:
            return records["um"], np.array_equal(tf.asarray().reshape(data.shape), data), logs

    def test_blocks_that_the_cache_of_bioformats_gets_wrong(self):
        """The pinned Bio-Formats gives zeros, an error or other planes for these files as it is (KNOWN_ISSUES 90); with its
        cache switched off every plane is right, and the second decoder says so."""
        pad = dict(pad=(0, 0, 0))
        for name, layout, dtype in (("one plane deep", dict(chunks=(1, 16, 16), **pad), np.uint16),
                                    ("one plane deep, compressed", dict(chunks=(1, 16, 16), compression="gzip", **pad), np.uint8),
                                    ("the last block is not filled", dict(chunks=(4, 16, 16), **pad), np.uint16),
                                    ("numbers of 64 bits", dict(chunks=(4, 16, 16), pad=(3, 0, 0)), np.float64)):
            data = (np.random.default_rng(4).random((1, 1, 5, 32, 40)) * 200 + 1).astype(dtype)
            with self.subTest(name):
                rec, right, logs = self.one_file(layout, data=data)
                second = rec["verification"]["second_decoder"]
                self.assertEqual((rec["status"], right, second["status"], second["planes"]), ("ok", True, "identical", 5), logs)
                self.assertEqual(second["bioformats_imaris_cache"], bf.IMARIS_CACHE_OFF)

    def test_with_the_cache_the_planes_of_zeros_are_refused_with_and_without_h5py(self):
        """Also with second_decoder.enabled: false, because every plane is zeros. When this test finds the planes right, the pinned
        Bio-Formats no longer has the fault (KNOWN_ISSUES 90)."""
        layout = dict(chunks=(1, 16, 16), pad=(0, 0, 0))
        for without, on, words in (((), True, "5 of 5 plane(s) decode differently"), (["h5py"], True, "5 of the 5 planes are all zeros"),
                                   ((), False, "5 of the 5 planes are all zeros")):
            rec, right, logs = self.one_file(layout, cache_on=True, without=without, second_on=on)
            self.assertEqual((rec["status"], right), ("FAILED_VERIFICATION", False), logs)
            self.assertIn(words, rec["reason"])

    @unittest.skipIf(hdf5plugin is None, "hdf5plugin is not installed")
    def test_lz4_in_several_pieces(self):
        """The pinned Bio-Formats decodes the first piece of each block and gives zeros for the rest, without an error
        (KNOWN_ISSUES 91). `convert` refuses the file, and `lmproc verify` does not take the wrong image for the right one.
        When this test finds the planes right, that fault is gone."""
        from lmproc import verify_cli
        pad = dict(chunks=(1, 16, 16), pad=(0, 0, 0))
        data = np.tile(np.arange(1, 5 * 32 + 1, dtype=np.uint16).reshape(1, 1, 5, 32, 1), 40)       # LZ4 makes every piece smaller
        rec, right, logs = self.one_file(dict(compression=hdf5plugin.LZ4(), **pad), data=data)
        self.assertEqual((rec["status"], right), ("ok", True), logs)
        done = verify_cli.verify_file(rec["source"], 0, rec["output"])
        self.assertEqual((done["status"], done["source_second_decoder"]["status"]), ("verified", "identical"))
        rec, right, logs = self.one_file(dict(compression=hdf5plugin.LZ4(nbytes=256), **pad), data=data)     # a block has 512 bytes
        self.assertEqual((rec["status"], right), ("FAILED_VERIFICATION", False), logs)
        self.assertIn("5 of 5 plane(s) decode differently", rec["reason"])
        with self.assertRaisesRegex(verify_cli.Refused, "not confirmed.*decode differently"):
            verify_cli.verify_file(rec["source"], 0, rec["output"])

    def test_an_image_without_calibration_that_an_earlier_version_converted(self):
        """1.3.1 took the numbers of an .ims in the unit "Pixel" for micrometres. 1.4.1 kept that at first, and drew a scale bar again."""
        from lmproc import bf, catalog
        with mock.patch.object(bf.Source, "_remove_pixel_size", return_value=""), \
                mock.patch.object(catalog, "ims_pixel_size", return_value={"source": "", "convention": "", "not_checked": dict.fromkeys("xyz", "as in 1.3.1")}):
            _, logs, rec, _, xml = self.run_steps({"Pixel": 1.25})
        self.assertEqual((rec["Pixel"]["status"], 'PhysicalSizeX="1.25"' in xml["Pixel"], set(self.bars.base)), ("ok", True, {"Pixel"}), logs)
        failed, logs = self.again("catalog", "convert", "render")
        self.assertEqual(sum(failed.values()), 0, logs)
        self.assertTrue([x for x in logs if "NOT ACCEPTED AS DONE" in x and "is no unit of length" in x], logs)
        self.assertEqual(len(pd.read_csv(os.path.join(self.work_dir, "scale_bars.csv"))), 0)               # no PNG has a bar
        self.assertTrue([x for x in logs if x.startswith("convert: ok 1")], logs)
        failed, logs = self.again("catalog", "convert", "render")                                       # and the new one stays
        self.assertTrue([x for x in logs if x.startswith("convert: ok 0, failed 0, already done 1")], logs)

    def test_a_new_file_in_a_finished_folder(self):
        """`convert` adds the SHA-256 of the new file to source_hashes.csv. The steps after it in the same run must take this row as their own:
        1.4.1 said at first that a run was stopped, threw the row away and read the new file a second time."""
        from improc import provenance as pv
        self.run_steps({"um": 0.1})
        table = os.path.join(self.work_dir, "source_hashes.csv")
        for new in ((), ("nm",)):                                            # the first of the two runs writes the manifest
            for name in new:
                self.whole_ims(os.path.join(self.src, name + ".ims"), "nm", 100)
                self.whole_ims(os.path.join(self.src, name + "2.ims"), "um", 0.2)
            before = pv.snapshot_roots([self.work_dir])
            failed, logs = self.again("catalog", "convert", "render")
            self.assertEqual([x for x in logs if "was stopped" in x or "are read once" in x], [])
            self.assertEqual(pv.write_run_manifests([self.work_dir], before, "lmproc", "all").failed, [])
            self.assertEqual(len(pd.read_csv(table)), 3 if new else 1, logs)
        self.assertFalse(os.path.isdir(os.path.join(self.work_dir, "_superseded")) and
                         [f for f in os.listdir(os.path.join(self.work_dir, "_superseded")) if "source_hashes" in f])

    def test_a_stack_of_andor_fusion_with_a_smaller_level(self):
        """41 x 32 pixels of 0.1 um and 5 planes 0.2 um apart, first and last focus position 0.8 um apart, and a level of 20 x 16 x 2: Bio-Formats
        divides 0.8 um by 5 planes, and 4.1 um by the 20 pixels of the level. The right sizes are written, and are confirmed (KNOWN_ISSUES 155, 156)."""
        whole = ConvertAnIms.whole_ims

        def stack(path, _, __):
            whole(path, "um", 0.1)
            with h5py.File(path, "r+") as f:
                del f["DataSet"]
                for level, (z, y, x) in enumerate(((5, 32, 41), (2, 16, 20))):
                    g = f.create_group(f"DataSet/ResolutionLevel {level}/TimePoint 0/Channel 0")
                    g.create_dataset("Data", data=np.arange(z * y * x, dtype=np.uint16).reshape(z, y, x), chunks=True)
                    g.attrs["ImageSizeX"], g.attrs["ImageSizeY"], g.attrs["ImageSizeZ"] = text_attr(x), text_attr(y), text_attr(z)
                img = f["DataSetInfo/Image"].attrs
                img["X"], img["Z"], img["ExtMax0"], img["ExtMin2"], img["ExtMax2"] = map(text_attr, ("41", "5", "4.1", "100.2", "101"))
                f.create_group("DataSetInfo/CustomData").attrs["PSF Settings Configuration V2"] = text_attr('{"ResolutionZ": 0.2}')
        with mock.patch.object(ConvertAnIms, "whole_ims", staticmethod(stack)):
            failed, logs, rec, table, xml = self.run_steps({"fusion": 0})
        self.assertEqual(failed["convert"], 0, logs)
        written = [[round(v, 9) for v in row] for row in table[[f"pixel_size_{ax}_bioformats_um" for ax in "xyz"]].values.tolist()]
        self.assertEqual(written, [[0.1, 0.1, 0.2], [0.2, 0.2, 0.4]])
        self.assertEqual(set(table.pixel_size_x_check), {V.SIZE_CONFIRMED})
        self.assertIn("Pixels.PhysicalSizeZ(corrected)", json.dumps(rec["fusion"]))
        self.assertIn('PhysicalSizeZ="0.2"', xml["fusion"])

    def test_the_commands_of_the_documents(self):
        """One folder of vendor files from a settings file: a copy of the template with its placeholders filled in, then the command
        of README.md and the four of RUNNING.md as they stand there, each in a process of its own."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp).replace(os.sep, "/")
            settings, out = f"{tmp}/pipeline.yaml", f"{tmp}/out"
            os.makedirs(f"{tmp}/data/2030_01_01_test")
            self.whole_ims(f"{tmp}/data/2030_01_01_test/one.ims", "um", 0.1)
            with open(os.path.join(REPO, "config", "lmproc", "pipeline.example.yaml"), encoding="utf8") as fh:
                text = fh.read()
            for a, b in (("'<data-root>'", f"'{tmp}/data'"), ("'<output-root>", f"'{out}"), ("'<folder for sessions.csv>'", f"'{tmp}/sessions'"),
                         ("'<iana-time-zone>'", "'Etc/UTC'"), ("action: 'hold'", "action: 'convert'")):     # Bio-Formats gives no
                self.assertIn(a, text)                                                                   # date for an .ims
                text = text.replace(a, b)
            with open(settings, "w", encoding="utf8") as fh:
                fh.write(text)
            for document, command in (("README.md", "python -m lmproc     --config <your pipeline.yaml> --steps catalog,convert,render,analyse,report"),
                                      ("RUNNING.md", "python -m lmproc --config <your pipeline.yaml> --steps catalog"),
                                      ("RUNNING.md", "python -m lmproc --config <your pipeline.yaml> --steps convert,render,analyse,report"),
                                      ("RUNNING.md", "python -m lmproc.tools.qa_full_run --config <your pipeline.yaml>"),
                                      ("RUNNING.md", "python -m improc verify <output_root>")):
                with self.subTest(command=command):
                    with open(os.path.join(REPO, document), encoding="utf8") as fh:
                        self.assertIn(command + "\n", fh.read())
                    words = [{"python": sys.executable, "<settings>": settings, "<output_root>": out}.get(w, w)
                             for w in command.replace("<your pipeline.yaml>", "<settings>").split()]
                    r = subprocess.run(words, cwd=REPO, capture_output=True, text=True, encoding="utf8", errors="replace", timeout=600,
                                       check=False)
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            made = [os.path.relpath(os.path.join(d, f), out).replace(os.sep, "/") for d, _, fs in os.walk(out) for f in fs]
        for end in (".ome.tif", ".conversion.json", ".png", ".pdf", "METHODS_batch_conversion.md", "conversion_log.csv", "improc_manifest.json"):
            self.assertTrue([f for f in made if f.endswith(end)], (end, made))

    def test_the_size_of_the_file_is_written_when_it_is_asked_for(self):
        failed, logs, rec, _, xml = self.run_steps({"nm": 100}, policy="vendor")
        self.assertEqual((failed["convert"], rec["nm"]["status"]), (0, "ok"), logs)
        self.assertIn('PhysicalSizeX="0.1"', xml["nm"])
        self.assertEqual(set(self.bars.physical_size_x_um), {0.1})

    def test_without_h5py_a_warning_says_what_is_not_checked(self):
        """It goes by the records: what it says to do helps, and no part of it does not help without a word."""
        def warned(logs):
            hits = [x for x in logs if x.startswith("WARNING convert: ") and "hold exactly the same pixels" not in x]       # both files hold one picture
            for x in hits:
                self.assertIn("2 .ims file(s) are ok without the second decode or the check of the pixel size", x)
                self.assertIn('--steps catalog,convert --match "[.]ims$" --force', x)
            return len(hits)
        _, logs, rec, _, _ = self.run_steps({"nm": 100, "um": 0.1}, without=["h5py"])
        self.assertEqual((warned(logs), rec["nm"]["status"]), (1, "ok"), logs)
        self.assertEqual(warned(self.again("convert")[1]), 1)                # done, and still not checked
        failed, logs = self.again("convert", force=True)                     # the catalogue holds no length
        self.assertEqual((failed["convert"], warned(logs)), (0, 1), logs)
        failed, logs = self.again("catalog", "convert", force=True)
        self.assertEqual((failed["convert"], warned(logs)), (1, 0), logs)    # nm is refused, um is right
        self.assertEqual(warned(self.again("convert", without=["h5py"], match_base="^um$")[1]), 0)

    def test_with_another_release_of_bioformats_a_file_that_no_second_reader_compared_is_refused(self):
        """Some releases of Bio-Formats give planes of zeros for an .ims without an error. These planes are not zeros."""
        failed, logs, rec, table, _ = self.run_steps({"um": 0.1}, without=["h5py"], release="8.5.0")
        self.assertEqual((failed["convert"], rec["um"]["status"]), (1, "FAILED_VERIFICATION"), logs)
        reason = rec["um"]["verification"]["second_decoder"]["reason"]
        self.assertIn(f"Bio-Formats 8.5.0 is not the release that this version of ImProc is tested with ({V.TESTED_BIOFORMATS})", reason)
        self.assertNotIn("all zeros", reason)
        self.assertTrue(any("second decoder: not compared" in x and "give zeros for a part" in x for x in logs), logs)
        self.assertEqual(set(table["second_decoder_reason"]), {reason})
        failed, logs = self.again("catalog", "convert", force=True)          # h5py is there: the planes are compared
        self.assertEqual(failed["convert"], 0, logs)

    def test_verify_with_another_release_refuses_a_source_that_no_second_reader_compared(self):
        """Without the refusal, a file of zeros is VERIFIED when Bio-Formats gives zeros for the source too."""
        from lmproc import bf, verify_cli
        with tempfile.TemporaryDirectory() as tmp:
            source, checked = os.path.join(tmp, "a.ims"), os.path.join(tmp, "a.ome.tif")
            self.whole_ims(source, "um", 0.1)
            tifffile.imwrite(checked, np.arange(3 * 32 * 40, dtype=np.uint16).reshape(3, 32, 40), ome=True, metadata={"axes": "ZYX"})
            real = bf.bf_version()
            for release, h5, refused in (("8.5.0", None, True), ("8.5.0", h5py, False), (V.TESTED_BIOFORMATS, None, False)):
                with self.subTest(release=release, h5py=bool(h5)), mock.patch.dict(sys.modules, {"h5py": h5}), \
                        mock.patch.object(bf, "bf_version", return_value=dict(real, bioformats=release)):
                    try:
                        verify_cli.verify_file(source, 0, checked)
                        why = ""
                    except verify_cli.Refused as e:
                        why = str(e)
                    self.assertEqual("not confirmed by a second reader" in why, refused, why)
                    self.assertTrue(refused or not why, why)

    def test_a_record_of_1_3_1_was_not_checked(self):
        rec = dict(status="ok", source="a.ims", source_series=0, verification=dict(
            second_decoder=dict(status="not compared", reason="no second decoder for .ims"),
            pixel_size_check=dict(vendor_source=None, axes=dict(x=dict(outcome="not_checked", reason="no vendor value")))))
        with tempfile.TemporaryDirectory() as tmp:
            row = dict(path="a.ims", series=0, out_base="a", out_tif=os.path.join(tmp, "tif", "a.ome.tif"))
            os.makedirs(os.path.dirname(cv.record_path(row)))
            checked = dict(vendor_source="Imaris", axes={"z": dict(outcome="not_checked", reason="a single plane")})
            off = dict(status="not compared", passed=None, reason="switched off by the configuration (second_decoder.enabled: false)")
            for change, says in (({}, True), (dict(status="FAILED_VERIFICATION"), False),
                                 (dict(verification=dict(pixel_size_check=checked)), False),
                                 *((dict(versions=dict(bioformats=release), verification=dict(pixel_size_check=checked, second_decoder=second)), says)
                                   for release, second, says in (                       # 1.4.0, with the size checked:
                                       ("8.0.0", off, False), ("9.0.0", off, True), ("9.0.0", dict(status="identical", passed=True), False),
                                       ("9.0.0", dict(off, bioformats_imaris_cache=bf.IMARIS_CACHE_OFF), False)))):       # and a later one
                with open(cv.record_path(row), "w", encoding="utf8") as fh:
                    json.dump({**rec, **change}, fh)
                self.assertEqual(cv.ims_not_compared(row), says, change)


class AnotherReleaseOfBioFormats(unittest.TestCase):
    """verify.ims_not_confirmed: which records another release changes, and how. The planes are not zeros."""

    def test_only_a_series_that_was_not_compared_changes_and_only_with_another_release(self):
        info, planes, tested = info_of(1, 1, 1, 4, 5), [sha(np.ones((4, 5), np.uint16))], V.TESTED_BIOFORMATS
        for version, passed, enabled, now in ((tested, None, True, None), (tested, False, True, False), ("8.5.0", True, True, True),
                                              ("8.5.0", False, True, False), ("8.5.0", None, True, False),
                                              ("8.5.0", None, False, None), (None, None, True, False)):
            with self.subTest(version=version, passed=passed, enabled=enabled):
                rec = V.ims_not_confirmed(dict(passed=passed, reason="why"), info, planes, None, enabled, version)
                self.assertEqual(rec["passed"], now)
                self.assertEqual("warning" in rec, version == "8.5.0" and not enabled)
                self.assertEqual(rec["reason"] == "why", not (passed is None and now is False))

    def test_the_tested_release_is_the_one_that_is_installed(self):
        self.assertEqual(V.TESTED_BIOFORMATS, bf.BIOFORMATS["version"])


class SecondDecodeImsWithoutAFile(unittest.TestCase):
    """The parts that need no HDF5 file: h5py missing, and a decode error after a disagreement."""

    def setUp(self):
        self.data = np.random.default_rng(28).integers(1, 4095, size=(1, 2, 3, 4, 5), dtype=np.uint16)
        self.info = info_of(3, 2, 1, 4, 5)
        self.zct = [(z, c, 0) for c in range(2) for z in range(3)]
        self.bf = [sha(self.data[0, c, z]) for z, c, _ in self.zct]

    def test_without_h5py_nothing_is_compared_and_the_reason_says_so(self):
        with mock.patch.dict(sys.modules, {"h5py": None, "hdf5plugin": None}):
            rec = V.second_decode_ims("x.ims", self.info, self.zct, self.bf)
        self.assertEqual(rec["status"], "not compared")
        self.assertIsNone(rec["passed"])
        self.assertIn("h5py is not installed", rec["reason"])
        self.assertEqual(rec["decoder"], "h5py not installed, without hdf5plugin")

    def test_stand_in_agreement(self):
        rec = V.second_decode_ims("x.ims", self.info, self.zct, self.bf, h5=stand_in_file(self.data))
        self.assertEqual(rec["status"], "identical", rec["reason"])
        self.assertIsNone(rec["chunks_not_stored"])              # a stand-in cannot list its chunks

    def test_a_decode_error_is_not_compared_but_a_disagreement_found_before_it_stands(self):
        other = self.data.copy()
        other[0, 0, 1, 2, 3] += 1                               # channel 0, read first
        rec = V.second_decode_ims("x.ims", self.info, self.zct, self.bf, h5=stand_in_file(other, fail_channel=1))
        self.assertEqual(rec["status"], "MISMATCH")
        self.assertFalse(rec["passed"])
        self.assertIn("exception", rec)
        self.assertEqual(rec["planes"], 3)
        rec = V.second_decode_ims("x.ims", self.info, self.zct, self.bf, h5=stand_in_file(self.data, fail_channel=1))
        self.assertEqual(rec["status"], "not compared")
        self.assertIsNone(rec["passed"])
        self.assertIn("cannot decode", rec["reason"])


if __name__ == "__main__":
    unittest.main()
