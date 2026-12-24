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
    the two readers cut differently, another data type, a missing h5py, a missing compression filter and a file
    h5py cannot open are recorded as "not compared" (never as passed).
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
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lmproc import catalog as cat  # noqa: E402
from lmproc import verify as V  # noqa: E402
import test_everyday_fixes as te  # noqa: E402

try:
    import h5py
except ImportError:            # the tests that need a real HDF5 file skip themselves
    h5py = None


def sha(a):
    return hashlib.sha256(np.ascontiguousarray(a).tobytes()).hexdigest()


def text_attr(value):
    """An attribute as Imaris writes it: the text as an array of single bytes."""
    return np.array(list(str(value)), dtype="S1")


def info_of(z, c, t, y, x, pixel_type="uint16", series=0):
    return dict(series=series, size_z=z, size_c=c, size_t=t, size_y=y, size_x=x, rgb_channel_count=1,
                pixel_type=pixel_type, image_count=z * c * t)


def write_ims(path, data, pad=(2, 3, 5), chunks=(2, 4, 4), dtype=None, compression=None, sizes=None,
              dataset_info=True, stored=None, extra_level=True):
    """Write `data` (T, C, Z, Y, X) as an Imaris 5.5 file. Each data set is padded by `pad` (Z, Y, X) with
    nonzero values that are not part of the image; `sizes` {(t, c): (Z, Y, X)} overrides the stated size of a
    channel; `stored` = a slice (Z, Y, X) of the image that is written (the rest of the data set is never
    stored: its chunks stay unallocated)."""
    T, C, Z, Y, X = data.shape
    dtype = np.dtype(dtype or data.dtype)
    with h5py.File(path, "w") as f:
        f.attrs["ImarisVersion"] = text_attr("5.5.0")
        if dataset_info:
            img = f.create_group("DataSetInfo/Image")
            for k, v in (("X", X), ("Y", Y), ("Z", Z)):
                img.attrs[k] = text_attr(v)
        levels = ["ResolutionLevel 0"] + (["ResolutionLevel 1"] if extra_level else [])
        for level in levels:
            for t in range(T):
                for c in range(C):
                    g = f.create_group(f"DataSet/{level}/TimePoint {t}/Channel {c}")
                    sz, sy, sx = (sizes or {}).get((t, c), (Z, Y, X))
                    for k, v in (("ImageSizeX", sx), ("ImageSizeY", sy), ("ImageSizeZ", sz)):
                        g.attrs[k] = text_attr(v)
                    shape = (Z + pad[0], Y + pad[1], X + pad[2])
                    if level != "ResolutionLevel 0":          # a smaller level, never compared
                        shape = (max(1, shape[0] // 2), max(1, shape[1] // 2), max(1, shape[2] // 2))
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

    def test_another_data_type_is_not_paired(self):
        write_ims(self.path, self.data.astype(np.uint8))
        rec = V.second_decode_ims(self.path, self.info, self.zct, self.bf)
        self.assertEqual(rec["status"], "not compared")
        self.assertIsNone(rec["passed"])
        self.assertIn("other data types", rec["reason"])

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
        for change, words in (({"series": 1}, "series 1 is a smaller resolution level of the image"),
                              ({"rgb_channel_count": 3}, "several samples per pixel")):
            info = dict(self.info, **change)
            rec = V.second_decode_ims(self.path, info, self.zct, self.bf)
            self.assertEqual(rec["status"], "not compared", change)
            self.assertIsNone(rec["passed"])
            self.assertIn(words, rec["reason"])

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
        self.assertIn(".ims: h5py", V.second_decoder_check("a.vsi", ".vsi", self.info, self.zct, self.bf)["reason"])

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

    def test_the_pixel_size_of_a_smaller_resolution_level(self):
        """Bio-Formats 8.0.0 gives every level the pixel size of the full image when the file states the spacing of the
        recording: the catalogue takes that of the level from the extent of the image, and `convert` compares."""
        write_ims(self.path, self.data)
        with h5py.File(self.path, "r+") as f:
            for i, (lo, hi) in enumerate(((-1, 1.8), (0, 2.4), (10, 12.5))):                          # 0.4, 0.4 and 0.5 um
                f["DataSetInfo/Image"].attrs[f"ExtMin{i}"] = text_attr(lo)
                f["DataSetInfo/Image"].attrs[f"ExtMax{i}"] = text_attr(hi)

        def series(s, z, y, x, um):
            return dict(info_of(z, 3, 2, y, x, series=s), name=f"x.ims Resolution Level {s + 1}", is_rgb=False, ome_channel_names=[None] * 3,
                        **{f"physical_size_{ax}_um": v for ax, v in zip("xyz", um)})

        def outcomes(um):
            row = pd.Series(dict(path=self.path, ext=".ims", name="x.ims"))
            with mock.patch.object(cat, "Source", te.fake_source([series(0, 5, 6, 7, (0.4, 0.4, 0.5)), series(1, 2, 3, 3, um)])):
                rows, _ = cat.probe_file(row, {})
            return [V.check_pixel_size(r, json.loads(r["enrich"]).get("vendor_pixel_size"), ".ims") for r in rows]
        first, level = outcomes((0.4, 0.4, 0.5))
        self.assertEqual((first["outcome"], level["outcome"]), ("not_checked", "mismatch"))
        self.assertEqual({ax: (a["outcome"], round(a["vendor_um"], 4)) for ax, a in level["axes"].items()},
                         {"x": ("mismatch", 0.9333), "y": ("mismatch", 0.8), "z": ("mismatch", 1.25)})
        self.assertEqual(outcomes((2.8 / 3, 0.8, 1.25))[1]["outcome"], "ok")
        with h5py.File(self.path, "r+") as f:
            f["DataSetInfo/Image"].attrs["Unit"] = text_attr("mm")
        self.assertEqual(outcomes((0.4, 0.4, 0.5))[1]["outcome"], "not_checked")                   # another unit: not guessed
        self.assertEqual(cat.ims_extent(os.path.join(self.tmp.name, "none.ims")), {})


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
