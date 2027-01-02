# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of the second, independent decode of the source (lmproc.verify.second_decode_lif, second_decode_nd2,
nd2_layout, second_decoder_check; used by `convert` for every Leica .lif and Nikon .nd2 series, and by
lmproc.tools.crosscheck_lif).

Purpose
    For a .lif source, liffile decodes every plane a second time and each plane must give the SHA-256 that
    Bio-Formats gave. These tests show that agreement passes and is recorded; that a disagreement fails the
    conversion (FAILED file name, status FAILED_VERIFICATION, exit code 1 of `python -m lmproc`) and names the
    plane with both digests; that a non-LIF source, an image that liffile cannot give as the same planes, and a
    switched-off second decode are recorded as "not compared" (never as passed); and that the image is paired
    with its series by UniqueID, else by path and occurrence, where a tile scan takes one occurrence per tile, so
    that a tile is not compared with a later image of the same name (KNOWN_ISSUES 32 of 1.2.0). For a .nd2
    source (since 1.2.0), the nd2 package does the same: series k is position k; an RGB channel that Bio-Formats gives as three channels is compared
    sample by sample; a file that the two readers cut into other series or sizes is "not compared"; and the
    misreading of KNOWN_ISSUES 25 (rows read with one byte of padding where the file pads to 4 bytes) fails.
Inputs
    no Leica or Nikon file: liffile and nd2 are replaced by stand-ins that serve planes from a numpy array (the
    same array as the synthetic source, or one with a changed pixel, to simulate a disagreement). The
    Bio-Formats side is real where Java is available: a synthetic OME-TIFF source written here with tifffile,
    catalogued as ".lif" or ".nd2".
How to run
    python -m unittest discover -s tests/lmproc -p test_second_decoder.py -v    (repository root, environment
    lmproc; the classes that need Java skip themselves without it)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import hashlib
import importlib.util
import io
import itertools
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock
from xml.etree import ElementTree

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import test_core_failure_reporting as core  # noqa: E402
from test_failed_conversions import RENDER_CFG, java_missing, series_row  # noqa: E402

from lmproc import verify as V  # noqa: E402


def sha(a):
    return hashlib.sha256(np.ascontiguousarray(a).tobytes()).hexdigest()


class StandInImage:
    """liffile.LifImage stand-in: planes of `data` with the axes `dims`. frame() returns one plane: as in liffile,
    the innermost two axes (and S for RGB), whatever their names."""

    def __init__(self, data, dims, path="Series001", uuid=None, flim=False, fail_at=None):
        self._data, self.dims, self.path, self.uuid, self.is_flim = data, tuple(dims), path, uuid, flim
        self.shape, self.dtype, self.name, self._fail_at = data.shape, data.dtype, path.split("/")[-1], fail_at
        self.frames_read = 0

    def frame(self, **idx):
        if self._fail_at is not None and self.frames_read == self._fail_at:
            raise ValueError("compressed memory block")
        self.frames_read += 1
        frame_axes = [d for d in self.dims if d != "S"][-2:] + ["S"]
        sel = tuple(slice(None) if d in frame_axes else idx.get(d, 0) for d in self.dims)
        return self._data[sel]


class StandInLif:
    def __init__(self, images):
        self.images = images
        self.closed = False

    def close(self):
        self.closed = True


def info_of(size_z=1, size_c=2, size_t=1, y=6, x=7, rgb=1, pixel_type="uint16", name="Series001"):
    n = size_z * (size_c // rgb) * size_t
    return dict(name=name, size_z=size_z, size_c=size_c, size_t=size_t, size_y=y, size_x=x, rgb_channel_count=rgb,
                pixel_type=pixel_type, image_count=n)


class SecondDecodeLif(unittest.TestCase):
    """The shared function on stand-ins (no Java, no Leica file)."""

    def setUp(self):
        self.data = np.random.default_rng(5).integers(0, 4095, size=(3, 2, 6, 7), dtype=np.uint16)   # Z C Y X
        self.info = info_of(size_z=3, size_c=2)
        self.zct = [(z, c, 0) for z in range(3) for c in range(2)]
        self.bf = [sha(self.data[z, c]) for z, c, _ in self.zct]

    def run_on(self, image, uid="u-1", occurrence=0, info=None, bf=None):
        return V.second_decode_lif("x.lif", info or self.info, self.zct, bf or self.bf, uid, occurrence,
                                   lif=StandInLif([image]))

    def test_agreement_passes_and_is_recorded(self):
        rec = self.run_on(StandInImage(self.data, "ZCYX", uuid="u-1"))
        self.assertEqual((rec["status"], rec["passed"], rec["planes"], rec["match"]), ("identical", True, 6, "uuid"))
        self.assertEqual(rec["liffile_dims"], "ZCYX")
        self.assertTrue(rec["decoder"].startswith("liffile"))
        self.assertIn("seconds", rec)

    def test_one_pixel_disagreeing_fails_and_names_the_plane_with_both_digests(self):
        other = self.data.copy()
        other[2, 1, 3, 4] ^= 1                                   # plane (z 2, c 1, t 0): index 5
        rec = self.run_on(StandInImage(other, "ZCYX", uuid="u-1"))
        self.assertEqual((rec["status"], rec["passed"], rec["n_mismatched"]), ("MISMATCH", False, 1))
        bad = rec["mismatched_planes"][0]
        self.assertEqual((bad["plane"], bad["zct"]), (5, [2, 1, 0]))
        self.assertEqual(bad["bioformats_sha256"], self.bf[5])
        self.assertEqual(bad["liffile_sha256"], sha(other[2, 1]))

    def test_byte_order_of_the_second_decoder_does_not_matter(self):
        big = self.data.astype(">u2")
        self.assertEqual(self.run_on(StandInImage(big, "ZCYX", uuid="u-1"))["status"], "identical")

    def test_rgb_planes_compare_with_interleaved_samples(self):
        rgb = np.random.default_rng(6).integers(0, 255, size=(6, 7, 3), dtype=np.uint8)
        info = info_of(size_c=3, rgb=3, pixel_type="uint8")
        rec = V.second_decode_lif("x.lif", info, [(0, 0, 0)], [sha(rgb)], "u-1", 0,
                                  lif=StandInLif([StandInImage(rgb, "YXS", uuid="u-1")]))
        self.assertEqual(rec["status"], "identical", rec)

    @unittest.skipUnless(importlib.util.find_spec("liffile"), "liffile is not installed")
    def test_colour_pictures_of_every_width_with_liffile_itself(self):
        """Known issue 355: with 3 bytes between the rows (a width of 23, 27 ...) liffile takes them for a pixel, and a right image was refused."""
        import lif_files
        from test_published_promises import colour_snapshot
        r, named = np.random.default_rng(8), {}
        for x in range(16, 32):
            named[f"photo {x}"] = r.integers(0, 256, (9, x, 3), np.uint8)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "photos.lif")
            lif_files.write_lif(path, [colour_snapshot(n, a) for n, a in named.items()])
            for name, a in named.items():
                info = dict(info_of(size_c=3, rgb=3, pixel_type="uint8"), name=name, size_x=a.shape[1], size_y=9)
                with self.subTest(name):
                    rec = V.second_decode_lif(path, info, [(0, 0, 0)], [sha(a)])
                    self.assertEqual((rec["status"], rec["planes"]), ("identical", 1), rec)
                    wrong = a.copy()
                    wrong[4, 3, 1] ^= 1
                    self.assertEqual(V.second_decode_lif(path, info, [(0, 0, 0)], [sha(wrong)])["status"], "MISMATCH")

    @unittest.skipUnless(importlib.util.find_spec("liffile"), "liffile is not installed")
    def test_colour_stacks_with_bytes_between_their_rows(self):
        """Known issue 359: Bio-Formats 9.0.0 reads such a stack wrongly when another image follows in the file, and nothing compared it."""
        import lif_files
        r = np.random.default_rng(9)
        with tempfile.TemporaryDirectory() as tmp:
            for x, over in itertools.product(range(20, 24), ([(3, 3)], [(4, 3)], [(3, 2), (4, 3)], [(4, 2), (3, 3)])):       # (DimID, size), the fastest first
                row, step = -(-3 * x // 4) * 4, 0
                a = r.integers(0, 256, (*(n for _, n in reversed(over)), 9, x, 3), np.uint8)
                stored = np.full((*a.shape[:-2], row), 77, np.uint8)
                stored[..., :3 * x] = a[..., ::-1].reshape(*a.shape[:-2], 3 * x)
                dims, step = [(1, x, 3), (2, 9, row)], 9 * row
                for d, n in over:
                    dims, step = [*dims, (d, n, step)], step * n
                xml = ('<Data><Image TextDescription=""><ImageDescription><Channels>' + "".join(
                    f'<ChannelDescription DataType="0" ChannelTag="{t}" Resolution="8" NameOfMeasuredQuantity="" Min="0" Max="255" Unit="" LUTName="{n}" '
                    f'IsLUTInverted="0" BytesInc="{b}" BitInc="0"/>' for b, (t, n) in enumerate(((3, "Blue"), (2, "Green"), (1, "Red")))) + "</Channels><Dimensions>" + "".join(
                    f'<DimensionDescription DimID="{d}" NumberOfElements="{n}" Origin="0" Length="1e-5" Unit="{"s" if d == 4 else "m"}" BitInc="0" BytesInc="{b}"/>'
                    for d, n, b in dims) + "</Dimensions></ImageDescription></Image></Data>")
                path = os.path.join(tmp, "stack.lif")
                lif_files.write_lif(path, [("stack", xml, stored.tobytes()), ("next", xml, stored.tobytes())])
                sizes = {d: n for d, n in over}
                info = dict(info_of(size_c=3, rgb=3, pixel_type="uint8", size_z=sizes.get(3, 1), size_t=sizes.get(4, 1)), name="stack", size_x=x, size_y=9)
                zct = [(z, 0, t) for t in range(sizes.get(4, 1)) for z in range(sizes.get(3, 1))]
                order = [d for d, _ in reversed(over)]
                right = [sha(a[tuple({3: z, 4: t}[d] for d in order)]) for z, _, t in zct]
                with self.subTest(width=x, over=over):
                    rec = V.second_decode_lif(path, info, zct, right)
                    self.assertEqual((rec["status"], rec["planes"]), ("identical", len(zct)), rec)
                    rec = V.second_decode_lif(path, info, zct, [*right[:-1], right[0]])
                    self.assertEqual((rec["status"], rec["n_mismatched"]), ("MISMATCH", 1), rec)

    @unittest.skipUnless(importlib.util.find_spec("liffile"), "liffile is not installed")
    def test_grey_images_with_bytes_between_their_rows(self):
        """Known issue 359: the same for grey images of one or more channels; and a right plane is not refused, because liffile moves its rows (355)."""
        import lif_files
        r = np.random.default_rng(10)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "grey.lif")
            for bits, x, nc, nz in itertools.product((8, 12, 16), range(20, 24), (1, 2), (1, 3)):
                wide = 1 if bits == 8 else 2
                a, row = r.integers(0, 2 ** bits, (nz, nc, 9, x), f"<u{wide}"), -(-x * wide // 4) * 4
                stored = np.full((nz, nc, 9, row), 77, np.uint8)
                stored[..., :x * wide] = a.view(np.uint8).reshape(nz, nc, 9, x * wide)
                xml = ('<Data><Image TextDescription=""><ImageDescription><Channels>' + "".join(
                    f'<ChannelDescription DataType="0" ChannelTag="0" Resolution="{bits}" NameOfMeasuredQuantity="" Min="0" Max="255" Unit="" LUTName="Gray" '
                    f'IsLUTInverted="0" BytesInc="{c * 9 * row}" BitInc="0"/>' for c in range(nc)) + "</Channels><Dimensions>" + "".join(
                    f'<DimensionDescription DimID="{d}" NumberOfElements="{n}" Origin="0" Length="1e-5" Unit="m" BitInc="0" BytesInc="{b}"/>'
                    for d, n, b in ((1, x, wide), (2, 9, row), (3, nz, 9 * row * nc)) if n > 1) + "</Dimensions></ImageDescription></Image></Data>")
                lif_files.write_lif(path, [("grey", xml, stored.tobytes())])
                info = dict(info_of(size_c=nc, pixel_type="uint8" if bits == 8 else "uint16", size_z=nz), name="grey", size_x=x, size_y=9)
                zct = [(z, c, 0) for z in range(nz) for c in range(nc)]
                right = [sha(a[z, c]) for z, c, _ in zct]
                with self.subTest(bits=bits, width=x, channels=nc, planes=nz):
                    rec = V.second_decode_lif(path, info, zct, right)
                    self.assertEqual((rec["status"], rec["planes"]), ("identical", len(zct)), rec)
                    self.assertEqual("the places of the rows in its XML" in rec["decoder"], row != x * wide)
                    self.assertEqual(V.second_decode_lif(path, info, zct, [*right[:-1], "0"])["status"], "MISMATCH")

    def test_a_colour_picture_with_bytes_between_its_rows(self):
        """Known issue 297: LAS X fills the rows of a snapshot up to a multiple of 4 bytes, and liffile refuses its sizes ("stride=... % dim.bytes_inc=...")."""
        rgb = np.random.default_rng(6).integers(0, 255, size=(6, 7, 3), dtype=np.uint8)
        rows = np.full((6, 24), 99, np.uint8)
        rows[:, :21] = rgb[:, :, ::-1].reshape(6, 21)                       # blue, green, red in the file

        def image(rows=rows, tags=(3, 2, 1), bits=8, planes=1, cut=0):
            data = rows.tobytes()[:rows.size - cut]
            xml = "<Element><Data><Image><ImageDescription><Channels>" + "".join(
                f'<ChannelDescription DataType="0" ChannelTag="{t}" Resolution="{bits}" BytesInc="{k}"/>' for k, t in enumerate(tags)) + "</Channels><Dimensions>" + "".join(
                f'<DimensionDescription DimID="{d}" NumberOfElements="{n}" BytesInc="{s}"/>' for d, n, s in ((1, 7, 3), (2, 6, 24), (3, planes, 144))) + (
                "</Dimensions></ImageDescription></Image></Data></Element>")

            class Refused(StandInImage):
                dims = property(lambda self: (_ for _ in ()).throw(ValueError("stride=21 % dim.bytes_inc=24 != 0")), lambda self, value: None)
            its = Refused(rgb, "YXS", uuid="u-1")
            its.xml_element = ElementTree.fromstring(xml)
            its.memory_block = types.SimpleNamespace(size=len(data), read=lambda: data)
            return its

        def compared(its):
            return V.second_decode_lif("x.lif", info_of(size_c=3, rgb=3, pixel_type="uint8"), [(0, 0, 0)], [sha(rgb)], "u-1", 0, lif=StandInLif([its]))
        for its in image(), image(cut=3), image(np.pad(rgb.reshape(6, 21), ((0, 0), (0, 3))), tags=(1, 2, 3)):
            rec = compared(its)
            self.assertEqual((rec["status"], rec["planes"]), ("identical", 1), rec)
            self.assertIn("the places of the rows in its XML", rec["decoder"])
        other = rows.copy()
        other[5, 20] ^= 1
        self.assertEqual(compared(image(other))["status"], "MISMATCH")
        for its in image(planes=2), image(cut=4):                             # the block ends before the last pixel (known issue 450)
            rec = compared(its)
            self.assertEqual((rec["status"], rec["passed"]), ("MISMATCH", False))
            self.assertIn("of this image are not in the file", rec["reason"])
        for its in image(bits=16), image(tags=(1, 1, 2)), image(tags=(0, 0, 0)):          # all else stays with liffile
            rec = compared(its)
            self.assertEqual(rec["status"], "not compared")
            self.assertIn("liffile cannot decode this image: ValueError: stride=21", rec["reason"])

    def test_an_image_with_too_few_bytes_fails(self):
        """The block of an image was shorter than its sizes need. Both readers went on into the next image of the file and agreed (known issue 450)."""
        if importlib.util.find_spec("liffile") is None:
            self.skipTest("liffile is not installed")
        from tests.lmproc import lif_files
        r = np.random.default_rng(450)
        pixels = [r.integers(a, a + 1000, (3, 16, 24)).astype("<u2") for a in (1000, 50000)]
        with tempfile.TemporaryDirectory() as td:
            for held in (2304, 2303, 768):
                a, b = (lif_files.sequential(name, pixels=p) for name, p in zip("AB", pixels))
                path = os.path.join(td, f"{held}.lif")
                lif_files.write_lif(path, [(a[0], a[1], a[2][:held]), b])
                with open(path, "rb") as f:
                    raw = f.read() + bytes(2304)
                at = raw.index(a[2][:held][:64])                 # what follows in the file, as Bio-Formats and older releases of liffile read on (2026.12.12 refuses it)
                given = [np.frombuffer(raw, "<u2", 384, at + 768 * c).reshape(16, 24) for c in range(3)]
                rec = V.second_decode_lif(path, {**info_of(size_c=3), "name": "A", "size_z": 1, "size_t": 1, "size_y": 16, "size_x": 24, "pixel_type": "uint16"},
                                          [(0, c, 0) for c in range(3)], [sha(p) for p in given])
                with self.subTest(held):
                    self.assertEqual(rec["status"], "identical" if held == 2304 else "MISMATCH", rec)
                    if held < 2304:
                        self.assertIn(f"{2304 - held:,} bytes of this image are not in the file", rec["reason"])

    def test_other_sizes_fail_for_the_same_uniqueid_and_are_not_compared_for_a_name_match(self):
        wrong = self.data[:2]                                    # two Z planes instead of three
        rec = self.run_on(StandInImage(wrong, "ZCYX", uuid="u-1"))
        self.assertEqual((rec["status"], rec["passed"]), ("MISMATCH", False))
        self.assertIn("disagree", rec["reason"])
        rec = self.run_on(StandInImage(wrong, "ZCYX", uuid=None), uid=None)
        self.assertEqual((rec["status"], rec["passed"], rec["match"]), ("not compared", None, "name+occurrence"))
        self.assertIn("pairing may be wrong", rec["reason"])

    def test_another_data_type_with_equal_bytes_is_a_disagreement(self):
        rec = self.run_on(StandInImage(self.data.view(np.int16), "ZCYX", uuid="u-1"))
        self.assertEqual(rec["status"], "MISMATCH")

    def test_las_x_xz_scans_compare_with_the_axes_named_as_bioformats_names_them(self):
        """liffile gives an XZ scan as frames of Z by X (no Y, or Y as the slower step of an XZY scan); Bio-Formats
        gives the same frames as planes of Y by X, with liffile's Y as its Z (KNOWN_ISSUES 24 of 1.2.0)."""
        rng = np.random.default_rng(7)
        cases = {"CZX": (dict(size_z=1, size_c=2, size_t=1), (2, 5, 7), lambda a, z, c, t: a[c]),
                 "TCZX": (dict(size_z=1, size_c=2, size_t=3), (3, 2, 5, 7), lambda a, z, c, t: a[t, c]),
                 "YCZX": (dict(size_z=4, size_c=2, size_t=1), (4, 2, 5, 7), lambda a, z, c, t: a[z, c])}
        for dims, (sizes, shape, plane) in cases.items():
            with self.subTest(dims=dims):
                data = rng.integers(0, 255, size=shape, dtype=np.uint8)
                info = info_of(y=5, x=7, pixel_type="uint8", **sizes)
                zct = [(z, c, t) for t in range(sizes["size_t"]) for z in range(sizes["size_z"]) for c in range(2)]
                bf = [sha(plane(data, z, c, t)) for z, c, t in zct]
                rec = V.second_decode_lif("x.lif", info, zct, bf, "u-1", 0,
                                          lif=StandInLif([StandInImage(data, dims, uuid="u-1")]))
                self.assertEqual((rec["status"], rec["passed"], rec["planes"]), ("identical", True, len(zct)), rec)
                self.assertEqual(rec["axes_renamed"]["Z"], "Y")
                other = data.copy()
                other.reshape(-1)[-1] ^= 1                       # the last pixel of the last frame
                rec = V.second_decode_lif("x.lif", info, zct, bf, "u-1", 0,
                                          lif=StandInLif([StandInImage(other, dims, uuid="u-1")]))
                self.assertEqual((rec["status"], rec["n_mismatched"]), ("MISMATCH", 1), rec)
                self.assertEqual(rec["mismatched_planes"][0]["liffile_sha256"], sha(plane(other, *zct[-1])))
        self.assertEqual(V.lif_axes_as_bioformats("ZCYX"), {})
        self.assertEqual(V.lif_axes_as_bioformats("TZCYXS"), {})

    def test_a_line_scan_over_time_compares_with_the_time_as_bioformats_y(self):
        """Known issue 159: 1.4.0 compared the sizes as they are named and refused every line scan (XT, XTY)."""
        for dims, shape in (("CTX", (2, 6, 7)), ("YCTX", (3, 2, 6, 7))):
            data = np.random.default_rng(8).integers(0, 4095, size=shape, dtype=np.uint16)
            nt = 1 if dims == "CTX" else 3
            zct = [(0, c, t) for t in range(nt) for c in range(2)]
            bf = [sha(data[c] if nt == 1 else data[t, c]) for _, c, t in zct]
            rec = V.second_decode_lif("x.lif", info_of(size_t=nt, size_c=2), zct, bf, "u-1", 0,
                                      lif=StandInLif([StandInImage(data, dims, uuid="u-1")]))
            self.assertEqual((rec["status"], rec["planes"]), ("identical", len(zct)), rec)

    def test_a_wavelength_scan_is_compared_and_a_wrong_order_of_z_and_wavelength_is_found(self):
        """Known issue 160: Bio-Formats 8.0.0 takes Z for the faster axis, whatever the order in the file."""
        data = np.random.default_rng(9).integers(0, 4095, size=(3, 5, 6, 7), dtype=np.uint16)     # Z, wavelength, Y, X
        info, zct = info_of(size_z=3, size_c=1, size_t=5), [(z, 0, t) for t in range(5) for z in range(3)]
        for letter in "λΛ":
            image = StandInImage(data, "Z" + letter + "YX", uuid="u-1")
            right = V.second_decode_lif("x.lif", info, zct, [sha(data[z, t]) for z, _, t in zct], "u-1", 0, lif=StandInLif([image]))
            self.assertEqual((right["status"], right["planes"], right["axes_renamed"]), ("identical", 15, {letter: "T"}), right)
            flat = data.reshape(15, 6, 7)                        # as the file stores them; read as if Z were the faster axis
            wrong = V.second_decode_lif("x.lif", info, zct, [sha(flat[z + 3 * t]) for z, _, t in zct], "u-1", 0, lif=StandInLif([image]))
            self.assertEqual((wrong["status"], wrong["passed"], wrong["n_mismatched"]), ("MISMATCH", False, 12), wrong)
        # time points and wavelengths together, and two kinds of wavelength: counted in one row as they are stored
        for dims in ("TλZYX", "λTZYX", "ΛλZYX"):
            both = np.random.default_rng(10).integers(0, 4095, size=(2, 5, 3, 6, 7), dtype=np.uint16)
            order = [(z, 0, t) for t in range(10) for z in range(3)]
            rec = V.second_decode_lif("x.lif", info_of(size_z=3, size_c=1, size_t=10), order, [sha(both[t // 5, t % 5, z]) for z, _, t in order],
                                      "u-1", 0, lif=StandInLif([StandInImage(both, dims, uuid="u-1")]))
            self.assertEqual((rec["status"], rec["planes"]), ("identical", 30), rec)

    def test_earlier_conversions_whose_pixels_can_be_wrong_are_known_from_their_record(self):
        """Known issues 159 and 160: the words are those that 1.2.0 to 1.4.0 wrote into conversion.json."""
        def doubt(dims, status="not compared", words=" (for example M, the tiles of a tile scan) have no counterpart", **info):
            return V.lif_not_compared_and_in_doubt({"series_info": dict(size_x=512, size_z=1, rgb_channel_count=1) | info, "verification": {
                "second_decoder": {"status": status, "liffile_dims": dims, "reason": "liffile dimension(s) ['M']" + words}}})
        self.assertIn("510 pixels wide", doubt("MZCYX", size_x=510))
        self.assertIn("colour", doubt("MYXS", rgb_channel_count=3))
        self.assertIn("one after the other", doubt("ZMYX", size_z=3))
        self.assertIn("wavelength", doubt("ZλYX", size_z=3))
        self.assertIn("wavelength", doubt("λZTYX", size_z=3))                          # a time series at each Z position
        self.assertEqual([doubt("MZCYX"), doubt("λZYX", size_z=3), doubt("λCYX"), doubt("MCYX", "identical", size_x=510),
                          doubt("MCYX", words=" have no counterpart", size_x=510), V.lif_not_compared_and_in_doubt({})], [""] * 6)

    def test_images_liffile_cannot_give_as_the_same_planes_are_not_compared(self):
        flim = self.run_on(StandInImage(self.data, "ZCYX", uuid="u-1", flim=True))
        angle = self.run_on(StandInImage(self.data[None], "AZCYX", uuid="u-1"), info=info_of(size_z=3, size_c=2, size_t=2))
        nothing = self.run_on(StandInImage(self.data, "ZCYX", path="Other", uuid="u-9"), uid="u-1")
        for rec, word in ((flim, "FLIM"), (angle, "other sizes"), (nothing, "no liffile image")):
            self.assertEqual((rec["status"], rec["passed"]), ("not compared", None))
            self.assertIn(word, rec["reason"])
        self.assertEqual(nothing["match"], "none")

    def test_a_decode_error_is_not_compared_but_a_disagreement_found_before_it_stands(self):
        rec = self.run_on(StandInImage(self.data, "ZCYX", uuid="u-1", fail_at=2))
        self.assertEqual((rec["status"], rec["passed"]), ("not compared", None))
        self.assertIn("compressed memory block", rec["exception"])
        other = self.data.copy()
        other[0, 0, 0, 0] ^= 1
        rec = self.run_on(StandInImage(other, "ZCYX", uuid="u-1", fail_at=2))
        self.assertEqual((rec["status"], rec["passed"], rec["n_mismatched"]), ("MISMATCH", False, 1))

    def test_a_file_liffile_cannot_open_is_not_compared(self):
        with mock.patch.object(V, "_open_lif", side_effect=OSError("truncated")):
            rec = V.second_decode_lif("x.lif", self.info, self.zct, self.bf, "u-1", 0)
        self.assertEqual((rec["status"], rec["passed"]), ("not compared", None))
        self.assertIn("cannot open", rec["reason"])

    def test_pairing_by_uniqueid_else_by_path_and_occurrence(self):
        a = StandInImage(self.data, "ZCYX", path="Series001", uuid="u-a")
        b = StandInImage(self.data, "ZCYX", path="Series001", uuid="u-b")
        c = StandInImage(self.data, "ZCYX", path="Series002", uuid="u-c")
        info = {"name": "Series001"}
        self.assertEqual(V.lif_image_for_series([a, b, c], info, "u-b", 0)[:2], (b, "uuid"))
        self.assertEqual(V.lif_image_for_series([a, b, c], info, None, 1)[:2], (b, "name+occurrence"))
        self.assertEqual(V.lif_image_for_series([a, b, c], info, "u-x", 0)[:2], (a, "name+occurrence"))
        self.assertEqual(V.lif_image_for_series([a, b, c], info, None, 2)[:2], (None, "none"))

    def tile_scan_then_image(self):
        """A tile scan "A" of 3 tiles, then another image "A" with the same sizes and data type and other pixels:
        Bio-Formats gives four series named "A" (occurrences 0 to 2 the tiles, 3 the later image)."""
        tiles = np.random.default_rng(6).integers(0, 4095, size=(3, 3, 2, 6, 7), dtype=np.uint16)    # M Z C Y X
        later = np.random.default_rng(7).integers(0, 4095, size=(3, 2, 6, 7), dtype=np.uint16)
        scan = StandInImage(tiles, "MZCYX", path="A")
        image = StandInImage(later, "ZCYX", path="A")
        return tiles, later, scan, image

    def test_a_tile_is_not_paired_with_a_later_image_of_the_same_name(self):
        """KNOWN_ISSUES 32 of 1.2.0: the second tile (occurrence 1) was compared with the later image "A" and
        reported MISMATCH, although its pixels are those of the tile scan."""
        tiles, later, scan, image = self.tile_scan_then_image()
        info = info_of(size_z=3, size_c=2, name="A")
        for tile in (1, 2):
            bf = [sha(tiles[tile, z, c]) for z, c, _ in self.zct]
            rec = V.second_decode_lif("x.lif", info, self.zct, bf, None, tile, lif=StandInLif([scan, image]),
                                      n_series=4)
            self.assertEqual((rec["status"], rec["passed"], rec["planes"], rec["tile"]), ("identical", True, 6, tile + 1), rec)
            self.assertEqual((rec["match"], rec["liffile_dims"]), ("name+occurrence", "MZCYX"))
        self.assertEqual(image.frames_read, 0)                   # the later image was never decoded for a tile

    def test_a_tile_with_other_pixels_and_an_image_of_unknown_pairing(self):
        """Known issue 159: 1.4.0 did not look at tile scans, so wrong tiles passed. Where the two decoders count another number of
        images of a name, one of two images of the same path is not in liffile, and a comparison could refuse the right one."""
        tiles, later, scan, image = self.tile_scan_then_image()
        info = info_of(size_z=3, size_c=2, name="A")
        bf = [sha(tiles[1, z, c]) for z, c, _ in self.zct]
        rec = V.second_decode_lif("x.lif", info, self.zct, bf, None, 2, lif=StandInLif([scan, image]), n_series=4)
        self.assertEqual((rec["status"], rec["passed"], rec["n_mismatched"], rec["tile"]), ("MISMATCH", False, 6, 3), rec)
        first = V.second_decode_lif("x.lif", info, self.zct, [sha(tiles[0, z, c]) for z, c, _ in self.zct], "u-s", 0,
                                    lif=StandInLif([StandInImage(tiles, "MZCYX", path="A", uuid="u-s"), image]))
        self.assertEqual((first["status"], first["match"], first["tile"]), ("identical", "uuid", 1), first)
        rec = V.second_decode_lif("x.lif", info, self.zct, bf, None, 0, lif=StandInLif([image]), n_series=2)
        self.assertEqual((rec["status"], rec["passed"]), ("not compared", None), rec)
        self.assertIn("gives 2 image(s) or tile(s) of the name 'A' and liffile 1", rec["reason"])

    def test_the_image_after_a_tile_scan_of_the_same_name_is_compared_with_itself(self):
        tiles, later, scan, image = self.tile_scan_then_image()
        info = info_of(size_z=3, size_c=2, name="A")
        bf = [sha(later[z, c]) for z, c, _ in self.zct]
        rec = V.second_decode_lif("x.lif", info, self.zct, bf, None, 3, lif=StandInLif([scan, image]), n_series=4)
        self.assertEqual((rec["status"], rec["passed"], rec["planes"]), ("identical", True, 6), rec)
        self.assertEqual(V.lif_image_for_series([scan, image], info, None, 3, 4)[:2], (image, "name+occurrence"))
        self.assertEqual(V.lif_image_for_series([scan, image], info, None, 4, 4)[:2], (None, "none"))
        # the name is compared as the catalogue compares it (lmproc.naming.name_key)
        self.assertEqual(V.lif_image_for_series([scan, image], {"name": "A "}, None, 3, 4)[0], image)

    def test_tiles_are_counted_only_when_the_counts_add_up_to_the_series_of_that_name(self):
        """As lmproc.naming.resolve_image: when Bio-Formats does not give one series per tile (here 2 series named
        "A" for a scan of 3 tiles and an image), every image counts as one series."""
        tiles, later, scan, image = self.tile_scan_then_image()
        info = {"name": "A"}
        self.assertEqual(V.lif_image_for_series([scan, image], info, None, 1, 2)[0], image)
        self.assertEqual(V.lif_image_for_series([scan, image], info, None, 1)[0], scan)       # count not given

    def test_occurrence_and_count_of_a_series_name(self):
        class Src:
            series_count = 5
            asked = 0

            def series_info(self, s):
                self.asked += 1
                return {"name": ["A", "B", "A ", "A", None][s]}
        src = Src()
        self.assertEqual([V.lif_series_occurrence(src, s) for s in range(5)],
                         [(0, 3), (0, 1), (1, 3), (2, 3), (0, 1)])
        self.assertEqual(src.asked, 5)                           # the names are read once per source

    def test_other_formats_and_a_switched_off_decode_are_recorded_as_not_compared(self):
        rec = V.second_decoder_check("a.scn", ".scn", self.info, self.zct, self.bf)
        self.assertEqual((rec["status"], rec["passed"], rec["decoder"]), ("not compared", None, None))
        self.assertIn(".scn", rec["reason"])
        rec = V.second_decoder_check("a.lif", ".lif", self.info, self.zct, self.bf, enabled=False)
        self.assertEqual((rec["status"], rec["passed"]), ("not compared", None))
        self.assertIn("second_decoder.enabled: false", rec["reason"])

    def test_the_template_switches_it_on(self):
        import yaml
        with open(os.path.join(REPO, "config", "lmproc", "pipeline.example.yaml"), encoding="utf8") as fh:
            self.assertIs(yaml.safe_load(fh)["second_decoder"]["enabled"], True)


class StandInNd2Attributes:
    """The attributes of nd2.ND2File that lmproc reads."""

    def __init__(self, n_ch, comps, y, x):
        self.channelCount, self.componentCount, self.heightPx, self.widthPx = n_ch, n_ch * comps, y, x
        self.sequenceCount = None                                # as in the files without it; a test of a stopped recording sets it


class StandInNd2:
    """nd2.ND2File stand-in. `frames`: an array (frame, channel, Y, X, component) in the file's frame order;
    `loops`: loop_indices, one dict per frame. read_frame() gives a frame as nd2 0.12 does: (channel, Y, X,
    component) with the axes of size 1 dropped. sizes are built as nd2 builds them (loops and channels of size 1
    left out; S for three components)."""

    def __init__(self, frames, loops, sizes=None, fail_at=None):
        self._frames, self.loop_indices = frames, tuple(loops)
        _, n_ch, y, x, comps = frames.shape
        self.attributes = StandInNd2Attributes(n_ch, comps, y, x)
        self.dtype = frames.dtype
        if sizes is None:
            counts = {}
            for d in loops:
                for k, v in d.items():
                    counts[k] = max(counts.get(k, 0), v + 1)
            sizes = {k: v for k, v in counts.items() if v > 1}
            sizes.update({"C": n_ch, "Y": y, "X": x, "S": comps})
            sizes = {k: v for k, v in sizes.items() if v > 1 or k in ("Y", "X")}
        self.sizes = sizes
        self._fail_at, self.frames_read, self.closed = fail_at, 0, False

    def read_frame(self, i):
        if self._fail_at is not None and self.frames_read == self._fail_at:
            raise ValueError("chunk map damaged")
        self.frames_read += 1
        return self._frames[i].squeeze()

    def close(self):
        self.closed = True


def nd2_frames(planes_zc, n_z, n_c):
    """(frames, loops) of a Z stack of n_c channels: planes_zc[z][c] is a (Y, X) plane."""
    frames = np.stack([np.stack([planes_zc[z][c] for c in range(n_c)])[..., None] for z in range(n_z)])
    return frames, [{"Z": z} for z in range(n_z)]


class SecondDecodeNd2(unittest.TestCase):
    """second_decode_nd2 and nd2_layout on stand-ins (no Java, no Nikon file)."""

    def setUp(self):
        self.data = np.random.default_rng(15).integers(0, 4095, size=(3, 2, 6, 7), dtype=np.uint16)   # Z C Y X
        self.info = dict(info_of(size_z=3, size_c=2), series=0)
        self.zct = [(z, c, 0) for z in range(3) for c in range(2)]
        self.bf = [sha(self.data[z, c]) for z, c, _ in self.zct]

    def nd(self, data=None, **kw):
        frames, loops = nd2_frames(self.data if data is None else data, 3, 2)
        return StandInNd2(frames, loops, **kw)

    def test_agreement_passes_and_reads_each_frame_once(self):
        nd = self.nd()
        rec = V.second_decode_nd2("x.nd2", self.info, self.zct, self.bf, nd=nd)
        self.assertEqual((rec["status"], rec["passed"], rec["planes"], rec["match"]),
                         ("identical", True, 6, "position"), rec)
        self.assertEqual((rec["channel_pairing"], rec["nd2_sizes"]), ("planes", {"Z": 3, "C": 2, "Y": 6, "X": 7}))
        self.assertTrue(rec["decoder"].startswith("nd2"))
        self.assertEqual(nd.frames_read, 3)                      # one frame holds both channels of a Z
        self.assertIn("seconds", rec)

    def test_one_pixel_disagreeing_fails_and_names_the_plane_with_both_digests(self):
        other = self.data.copy()
        other[1, 1, 2, 3] ^= 1                                   # plane (z 1, c 1, t 0): index 3
        rec = V.second_decode_nd2("x.nd2", self.info, self.zct, self.bf, nd=self.nd(other))
        self.assertEqual((rec["status"], rec["passed"], rec["n_mismatched"]), ("MISMATCH", False, 1))
        bad = rec["mismatched_planes"][0]
        self.assertEqual((bad["plane"], bad["zct"]), (3, [1, 1, 0]))
        self.assertEqual((bad["bioformats_sha256"], bad["nd2_sha256"]), (self.bf[3], sha(other[1, 1])))

    def test_byte_order_does_not_matter_and_another_data_type_is_compared_by_its_values(self):
        rec = V.second_decode_nd2("x.nd2", self.info, self.zct, self.bf, nd=self.nd(self.data.astype(">u2")))
        self.assertEqual(rec["status"], "identical")
        rec = V.second_decode_nd2("x.nd2", self.info, self.zct, self.bf, nd=self.nd(self.data.astype(np.int32)))
        self.assertEqual((rec["status"], rec["data_types"]), ("identical", "nd2 int32, Bio-Formats uint16: the values are compared"))
        low = self.data.astype(np.int16)
        low[0, 0, 0, :2] = -500, -1                              # Bio-Formats: the same bytes, taken for 65036 and 65535
        rec = V.second_decode_nd2("x.nd2", self.info, self.zct, [sha(low[z, c].astype("u2")) for z, c, t in self.zct], nd=self.nd(low))
        self.assertEqual((rec["status"], rec["passed"]), ("MISMATCH", False))
        self.assertIn("2 value(s) of the file are others in the output: it holds int16 by nd2, and Bio-Formats gives uint16", rec["reason"])
        rec = V.second_decode_nd2("x.nd2", self.info, self.zct, self.bf[:-1], nd=self.nd())
        self.assertEqual((rec["status"], rec["passed"]), ("not compared", None))
        self.assertIn("5 Bio-Formats digest(s)", rec["reason"])

    def rgb_file(self, y=5, x=7):
        rgb = np.random.default_rng(16).integers(0, 255, size=(y, x, 3), dtype=np.uint8)
        return rgb, StandInNd2(rgb[None, None], [{}])

    def test_rgb_planes_compare_with_interleaved_samples(self):
        rgb, nd = self.rgb_file()
        info = dict(info_of(size_c=3, rgb=3, y=5, x=7, pixel_type="uint8"), series=0)
        rec = V.second_decode_nd2("x.nd2", info, [(0, 0, 0)], [sha(rgb)], nd=nd)
        self.assertEqual((rec["status"], rec["channel_pairing"], rec["nd2_sizes"]["S"]), ("identical", "planes", 3))

    def test_rgb_samples_that_bioformats_gives_as_channels_are_compared_one_by_one(self):
        rgb, nd = self.rgb_file()
        info = dict(info_of(size_c=3, rgb=1, y=5, x=7, pixel_type="uint8"), series=0)
        zct = [(0, c, 0) for c in range(3)]
        rec = V.second_decode_nd2("x.nd2", info, zct, [sha(rgb[..., c]) for c in range(3)], nd=nd)
        self.assertEqual((rec["status"], rec["planes"], rec["channel_pairing"]),
                         ("identical", 3, "samples_as_channels"), rec)

    def test_rows_read_with_one_sample_of_padding_where_the_file_pads_to_four_bytes_fail(self):
        """KNOWN_ISSUES 25. 8-bit rows of 7 pixels: RGB is 21 bytes and a single channel 7, each stored padded to
        a multiple of 4 bytes (24 and 8). A reader that adds one sample of padding when the width and the channel
        count are both odd steps 22 and 7 bytes per row: the first row is right, the samples of every later row
        are moved, and the second decode finds it in every plane. 16-bit rows of an odd width (14 bytes, stored
        16) are read alike by both rules, which the stand-in of the agreement test covers."""
        rgb, _ = self.rgb_file(y=5, x=7)
        mono = rgb[..., 0].copy()
        for comps, plane, step in ((3, rgb, 22), (1, mono, 7)):
            with self.subTest(components=comps):
                row = 7 * comps
                stored = np.zeros((5, -(-row // 4) * 4), np.uint8)
                stored[:, :row] = plane.reshape(5, row)
                flat = stored.reshape(-1)
                misread = np.stack([flat[r * step:r * step + row] for r in range(5)]).reshape(plane.shape)
                self.assertTrue(np.array_equal(misread[0], plane[0]))
                self.assertFalse(np.array_equal(misread[1], plane[1]))
                if comps == 3:
                    nd = StandInNd2(rgb[None, None], [{}])
                    info = dict(info_of(size_c=3, rgb=1, y=5, x=7, pixel_type="uint8"), series=0)
                    zct = [(0, c, 0) for c in range(3)]
                    good = [sha(rgb[..., c]) for c in range(3)]
                    bad = [sha(misread[..., c]) for c in range(3)]
                else:
                    nd = StandInNd2(mono[None, None, :, :, None], [{}])
                    info = dict(info_of(size_c=1, y=5, x=7, pixel_type="uint8"), series=0)
                    zct, good, bad = [(0, 0, 0)], [sha(mono)], [sha(misread)]
                rec = V.second_decode_nd2("x.nd2", info, zct, bad, nd=nd)
                self.assertEqual((rec["status"], rec["passed"], rec["n_mismatched"]),
                                 ("MISMATCH", False, len(zct)), rec)
                rec = V.second_decode_nd2("x.nd2", info, zct, good, nd=nd)
                self.assertEqual(rec["status"], "identical", rec)

    def test_series_k_is_position_k(self):
        rng = np.random.default_rng(17)
        data = rng.integers(0, 4095, size=(3, 2, 2, 6, 7), dtype=np.uint16)          # P Z C Y X
        loops = [{"P": p, "Z": z} for p in range(3) for z in range(2)]
        frames = np.stack([data[p, z][..., None] for p in range(3) for z in range(2)])
        zct = [(z, c, 0) for z in range(2) for c in range(2)]
        for series in range(3):
            with self.subTest(series=series):
                info = dict(info_of(size_z=2, size_c=2), series=series)
                bf = [sha(data[series, z, c]) for z, c, _ in zct]
                rec = V.second_decode_nd2("x.nd2", info, zct, bf, nd=StandInNd2(frames, loops))
                self.assertEqual((rec["status"], rec["planes"]), ("identical", 4), rec)
        info = dict(info_of(size_z=2, size_c=2), series=3)
        rec = V.second_decode_nd2("x.nd2", info, zct, bf, nd=StandInNd2(frames, loops))
        self.assertEqual((rec["status"], rec["passed"]), ("MISMATCH", False))
        self.assertIn("the file holds 3 position(s), and Bio-Formats gives 4", rec["reason"])

    def test_another_number_of_planes_or_samples_than_the_file_holds_fails(self):
        """Known issue 176: a public file of 11 time points and 7 planes that Bio-Formats 8.0.0 gives as 7 series of 11 planes, and one of 4
        colour channels of which it gives 4 planes of stripes. 1.4.0 wrote both with the status "ok"."""
        rng = np.random.default_rng(18)
        frames = rng.integers(0, 4095, size=(77, 1, 4, 5, 1), dtype=np.uint16)
        loops = [{"T": t, "P": 0, "Z": z} for t in range(11) for z in range(7)]
        zct = [(z, 0, 0) for z in range(11)]
        for series in (0, 1):
            with self.subTest(series=series):
                info = dict(info_of(size_z=11, size_c=1, y=4, x=5), series=series)
                rec = V.second_decode_nd2("x.nd2", info, zct, ["0"] * 11, nd=StandInNd2(frames, loops))
                self.assertEqual((rec["status"], rec["passed"], rec["nd2_sizes"]["T"]), ("MISMATCH", False, 11))
                self.assertIn("the file holds 11 time point(s), 7 plane(s) in a stack", rec["reason"])
                self.assertIn("mix planes that do not belong together", rec["reason"])
        # positions that are missing altogether show only in the number of series
        frames, loops = nd2_frames(self.data, 3, 2)
        five = StandInNd2(np.concatenate([frames] * 5), [dict(d, P=p) for p in range(5) for d in loops])
        got = [V.second_decode_nd2("x.nd2", self.info, self.zct, self.bf, nd=five, n_series=n) for n in (None, 5, 1)]
        self.assertEqual([r["status"] for r in got], ["identical", "identical", "MISMATCH"])
        self.assertIn("the file holds 5 position(s), and Bio-Formats gives 1", got[2]["reason"])
        colours = np.zeros((1, 4, 5, 7, 3), np.uint8)
        info = dict(info_of(size_c=4, y=5, x=7, pixel_type="uint8"), series=0)
        rec = V.second_decode_nd2("x.nd2", info, [(0, c, 0) for c in range(4)], ["0"] * 4, nd=StandInNd2(colours, [{}]), n_series=1)
        self.assertEqual((rec["status"], rec["passed"]), ("MISMATCH", False))
        self.assertIn("12 sample(s) per pixel (4 channel(s) of 3), and Bio-Formats gives 4", rec["reason"])

    def test_the_loops_inside_a_recording_that_was_stopped_are_compared(self):
        """Known issue 176: a public file of 92 time points, 2 positions and 5 planes that was stopped after 810 of 920 frames. Bio-Formats 8.0.0
        gives 2 series of 405 time points of one plane, which are frames 0, 2, 4 ... and 1, 3, 5 ...: planes of all Z and of both positions."""
        frames = np.random.default_rng(19).integers(0, 4095, size=(16, 1, 4, 5, 1), dtype=np.uint16)
        loops = [{"T": t, "P": p, "Z": z} for t in range(3) for p in range(2) for z in range(4)][:16]

        def stopped():
            nd = StandInNd2(frames, loops, sizes={"T": 3, "P": 2, "Z": 4, "C": 1, "Y": 4, "X": 5})
            nd.attributes.sequenceCount = 16
            return nd
        info = dict(info_of(size_z=1, size_c=1, size_t=8, y=4, x=5), series=1)
        bf = [sha(frames[1 + 2 * t, 0, ..., 0]) for t in range(8)]
        rec = V.second_decode_nd2("x.nd2", info, [(0, 0, t) for t in range(8)], bf, nd=stopped(), n_series=2)
        self.assertEqual((rec["status"], rec["passed"]), ("MISMATCH", False), rec)
        self.assertIn("the file holds 4 plane(s) in a stack, and Bio-Formats gives 1", rec["reason"])
        # the numbers of planes and positions are those of the file, and only fewer time points: as before, not a fault
        info = dict(info_of(size_z=4, size_c=1, size_t=2, y=4, x=5), series=0)
        rec = V.second_decode_nd2("x.nd2", info, [(z, 0, t) for t in range(2) for z in range(4)], ["0"] * 8, nd=stopped(), n_series=2)
        self.assertEqual((rec["status"], rec["passed"]), ("not compared", None), rec)

    def test_time_points_that_bioformats_gives_as_images_are_compared_and_named(self):
        """A public file of 30 time points and 21 planes comes as 30 series of 21 planes. Each is one whole time point, so none is refused."""
        data = np.random.default_rng(20).integers(0, 4095, size=(4, 3, 2, 6, 7), dtype=np.uint16)              # T Z C Y X
        frames = np.stack([data[t, z][..., None] for t in range(4) for z in range(3)])
        loops = [{"T": t, "P": 0, "Z": z} for t in range(4) for z in range(3)]
        for series in range(4):
            with self.subTest(series=series):
                info, right = dict(self.info, series=series), [sha(data[series, z, c]) for z, c, _ in self.zct]
                rec = V.second_decode_nd2("x.nd2", info, self.zct, right, nd=StandInNd2(frames, loops), n_series=4)
                self.assertEqual((rec["status"], rec["planes"]), ("identical", 6), rec)
                self.assertIn(f"each of the 4 time points as an image of its own: this one is time point {series + 1}", rec["reason"])
                other = [sha(data[(series + 1) % 4, z, c]) for z, c, _ in self.zct]                              # the pixels decide, not the numbers
                rec = V.second_decode_nd2("x.nd2", info, self.zct, other, nd=StandInNd2(frames, loops), n_series=4)
                self.assertEqual((rec["status"], rec["n_mismatched"]), ("MISMATCH", 6), rec)
        rec = V.second_decode_nd2("x.nd2", dict(self.info, series=0), self.zct, right, nd=StandInNd2(frames, loops), n_series=3)
        self.assertEqual((rec["status"], rec["passed"]), ("MISMATCH", False))                                    # one time point is missing
        self.assertIn("the file holds 4 time point(s), 1 position(s), and Bio-Formats gives 1, 3", rec["reason"])

    def test_earlier_conversions_of_such_files_are_known_from_their_record(self):
        """The words are those that 1.2.0 to 1.4.0 wrote into conversion.json, and this version writes neither of them."""
        def doubt(reason, status="not compared", decoder="nd2 0.12.1"):
            return bool(V.nd2_not_compared_and_in_doubt({"verification": {"second_decoder": {"status": status, "decoder": decoder, "reason": reason}}}))
        cut = ("the two readers do not cut the file alike: Bio-Formats series 0 has sizes {'Z': 11, 'T': 1, 'Y': 3198, 'X': 3198}, 1 channel(s) with "
               "1 sample(s) each; nd2 gives sizes {'T': 11, 'Z': 7, 'Y': 3198, 'X': 3198}, 1 channel(s) with 1 component(s) each and 77 frame(s)")
        beyond = "Bio-Formats series 1, but nd2 gives 1 position(s): the two readers do not cut the file alike"
        colours = "nd2 gives 4 channels of 3 components each; Bio-Formats may order their samples otherwise, so they are not paired"
        self.assertEqual([doubt(cut), doubt(beyond), doubt(colours)], [True] * 3)
        self.assertEqual([doubt(cut, "identical"), doubt(cut, decoder="h5py 3.12"), doubt("nd2 cannot open the file: OSError"),
                          bool(V.nd2_not_compared_and_in_doubt({}))], [False] * 4)
        with open(V.__file__, encoding="utf8") as fh:             # else every run would convert such an image again
            layout = fh.read().split("def nd2_layout(")[1].split("def nd2_plane(")[0]
        self.assertNotIn("do not cut the file alike", " ".join(layout.split()))
        self.assertNotIn("may order their samples", layout)

    def test_earlier_conversions_with_another_data_type_are_known_from_their_record(self):
        """Known issue 196. The words are those of 1.2.0 to 1.4.0, and this version compares the values instead."""
        def doubt(reason, status="not compared", decoder="h5py 3.12"):
            return bool(V.values_not_compared_and_in_doubt({"verification": {"second_decoder": {"status": status, "reason": reason, "decoder": decoder}}}))
        said = "the two readers give other data types (Bio-Formats uint16, {}), so the planes are not paired"
        self.assertEqual([doubt(said.format("h5py int16")), doubt(said.format("nd2 float32"), decoder="nd2 0.12.1")], [True] * 2)
        self.assertFalse(doubt(said.format("tifffile int16"), decoder="tifffile 2026.12.12"))     # words of this version, too: else converted again at every run
        self.assertEqual([doubt(said.format("h5py int16"), "identical"), doubt("h5py is not installed"), bool(V.values_not_compared_and_in_doubt({}))], [False] * 3)
        with open(V.__file__, encoding="utf8") as fh:
            now = fh.read().split("def second_decode_nd2(")[1]
        self.assertNotIn("the two readers give other data types", " ".join(now.split()))

    def test_loops_and_axes_without_a_counterpart_are_not_compared(self):
        odd = self.nd(sizes={"U": 2, "Z": 3, "C": 2, "Y": 6, "X": 7})
        rec = V.second_decode_nd2("x.nd2", self.info, self.zct, self.bf, nd=odd)
        self.assertIn("'U'", rec["reason"])
        frames, loops = nd2_frames(self.data, 3, 2)
        rec = V.second_decode_nd2("x.nd2", self.info, self.zct, self.bf,
                                  nd=StandInNd2(frames, [dict(d, U=1) for d in loops],
                                                sizes={"Z": 3, "C": 2, "Y": 6, "X": 7}))
        self.assertEqual(rec["status"], "not compared")
        self.assertIn("loop", rec["reason"])
        two_rgb = np.zeros((1, 2, 5, 7, 3), np.uint8)              # two channels of 3 components each
        info = dict(info_of(size_c=6, rgb=3, y=5, x=7, pixel_type="uint8"), series=0)
        rec = V.second_decode_nd2("x.nd2", info, [(0, 0, 0), (0, 1, 0)], ["0", "0"],
                                  nd=StandInNd2(two_rgb, [{}]))
        self.assertEqual((rec["status"], rec["passed"]), ("not compared", None))
        self.assertIn("2 channels of 3 components", rec["reason"])

    def test_a_decode_error_is_not_compared_but_a_disagreement_found_before_it_stands(self):
        rec = V.second_decode_nd2("x.nd2", self.info, self.zct, self.bf, nd=self.nd(fail_at=1))
        self.assertEqual((rec["status"], rec["passed"]), ("not compared", None))
        self.assertIn("chunk map damaged", rec["exception"])
        other = self.data.copy()
        other[0, 1, 0, 0] ^= 1
        rec = V.second_decode_nd2("x.nd2", self.info, self.zct, self.bf, nd=self.nd(other, fail_at=1))
        self.assertEqual((rec["status"], rec["passed"], rec["n_mismatched"]), ("MISMATCH", False, 1))

    def test_a_file_nd2_cannot_open_is_not_compared_and_the_file_is_closed_after_use(self):
        with mock.patch.object(V, "_open_nd2", side_effect=OSError("not an nd2 file")):
            rec = V.second_decode_nd2("x.nd2", self.info, self.zct, self.bf)
        self.assertEqual((rec["status"], rec["passed"]), ("not compared", None))
        self.assertIn("cannot open", rec["reason"])
        with mock.patch.dict(sys.modules, {"nd2": None}):        # import nd2 raises ImportError
            rec = V.second_decode_nd2("x.nd2", self.info, self.zct, self.bf)
        self.assertEqual((rec["status"], rec["passed"], rec["decoder"]), ("not compared", None, "nd2 not installed"))
        self.assertIn("not installed", rec["reason"])
        nd = self.nd()
        with mock.patch.object(V, "_open_nd2", return_value=nd):
            rec = V.second_decoder_check("x.nd2", ".nd2", self.info, self.zct, self.bf)
        self.assertEqual(rec["status"], "identical")
        self.assertTrue(nd.closed)

    def test_second_decoder_check_sends_nd2_to_nd2_and_can_be_switched_off(self):
        self.assertEqual(V.SECOND_DECODERS[".nd2"], "nd2")
        rec = V.second_decoder_check("x.nd2", ".nd2", self.info, self.zct, self.bf, enabled=False)
        self.assertEqual((rec["status"], rec["passed"], rec["decoder"]), ("not compared", None, "nd2"))
        rec = V.second_decoder_check("a.scn", ".scn", self.info, self.zct, self.bf)
        self.assertIn(".nd2: nd2", rec["reason"])


class ConvertHandsOverTheNumberOfSeries(unittest.TestCase):
    """An image or a position that one of the two readers does not give shows only when convert_series tells the second decoder how many
    series Bio-Formats gives. No Java: convert_series on the stand-in source of test_core_failure_reporting, whose series all have the
    name "img" and the same pixels."""

    def convert(self, ext, n_series, opened):
        class Source(core.FakeVendorSource):
            series_count = n_series
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        row = dict(core.two_channel_row(d.name), path="source" + ext, ext=ext)
        with core.bioformats_replaced() as cv, mock.patch.object(V, "_open_" + ext[1:], return_value=opened):
            rep = cv.convert_series(Source(), row, core.CONVERT_CFG, {}, core.VERSIONS)
        return rep, rep["verification"]["second_decoder"]

    def test_the_positions_of_an_nd2(self):
        """Known issue 176: up to 1.4.0 an .nd2 of which Bio-Formats gives one of five positions was converted with the status "ok"."""
        frames, _ = nd2_frames([core.FakeVendorSource.DATA], 1, 2)
        for n, status, second in ((5, "ok", "identical"), (1, "FAILED_VERIFICATION", "MISMATCH")):
            with self.subTest(series=n):
                rep, rec = self.convert(".nd2", n, StandInNd2(np.concatenate([frames] * 5), [{"P": p} for p in range(5)]))
                self.assertEqual((rep["status"], rec["status"]), (status, second), rec)
        self.assertIn("the file holds 5 position(s), and Bio-Formats gives 1", str(rep.get("reason")))

    def test_the_images_of_one_name_in_a_lif(self):
        """liffile gives only the last of two images of one name: up to 1.4.0 the first was compared with that one and refused."""
        right = StandInImage(core.FakeVendorSource.DATA, "CYX", path="img")
        other = StandInImage(255 - core.FakeVendorSource.DATA, "CYX", path="img")
        rep, rec = self.convert(".lif", 2, StandInLif([right, other]))
        self.assertEqual((rep["status"], rec["status"]), ("ok", "identical"), rec)
        rep, rec = self.convert(".lif", 2, StandInLif([other]))                          # the first of the two is not in liffile
        self.assertEqual((rep["status"], rec["status"]), ("ok", "not compared"), rec)
        self.assertIn("gives 2 image(s) or tile(s) of the name 'img' and liffile 1", rec["reason"])
        rep, rec = self.convert(".lif", 1, StandInLif([other]))
        self.assertEqual((rep["status"], rec["status"]), ("FAILED_VERIFICATION", "MISMATCH"), rec)


class ConvertRunsTheSecondDecoder(unittest.TestCase):
    """convert_series and `python -m lmproc --steps convert` through Bio-Formats, with liffile replaced by a
    stand-in that serves the source's own planes (agreement) or the same planes with one pixel changed (a
    simulated disagreement). The source is a synthetic OME-TIFF that the catalogue row calls ".lif"."""

    @classmethod
    def setUpClass(cls):
        why = java_missing()
        if why:
            raise unittest.SkipTest(why)
        import tifffile
        from lmproc.bf import start_jvm
        start_jvm("512m")
        cls.tmp = tempfile.mkdtemp(prefix="lmproc_test_")                    # rule: nothing is deleted
        cls.data = np.random.default_rng(8).integers(0, 4095, size=(2, 2, 20, 24), dtype=np.uint16)   # Z C Y X
        cls.src_path = os.path.join(cls.tmp, "src", "stack.ome.tif")
        os.makedirs(os.path.dirname(cls.src_path))
        tifffile.imwrite(cls.src_path, cls.data, metadata={"axes": "ZCYX", "PhysicalSizeX": 0.5,
                                                           "PhysicalSizeY": 0.5, "Channel": {"Name": ["A", "B"]}})
        cls.cfg = {"tiff": {"compression": "zlib", "zlib_level": 6, "threads": 2, "tile": 512, "tile_above": 2048,
                            "bigtiff_above_gb": 3.5}, "render": RENDER_CFG}

    def lif(self, data):
        return lambda path: StandInLif([StandInImage(data, "ZCYX", path="other name", uuid="u-1")])

    def nd2(self, data):
        frames, loops = nd2_frames(data, data.shape[0], data.shape[1])
        return lambda path: StandInNd2(frames, loops)

    def convert(self, base, data, ext=".lif", cfg=None, uid="u-1"):
        from lmproc import channels as ch
        from lmproc.bf import Source
        from lmproc.convert import convert_series
        with Source(self.src_path) as src, mock.patch.object(V, "_open_lif", self.lif(data)), \
                mock.patch.object(V, "_open_nd2", self.nd2(data)), mock.patch.object(V, "is_tiff", return_value=False):       # it is one here
            info = src.series_info(0)
            row = series_row(os.path.join(self.tmp, "out", base), base=base)
            row.update(channels=json.dumps(ch.classify_generic(info)), enrich=json.dumps({}), path=self.src_path,
                       ext=ext, lif_uuid=uid)
            return convert_series(src, row, cfg or self.cfg, {}, {"lmproc": "test"})

    def test_agreement_converts_and_is_recorded(self):
        rep = self.convert("agree", self.data)
        self.assertEqual(rep["status"], "ok", json.dumps(rep["verification"], indent=1)[:3000])
        sd = rep["verification"]["second_decoder"]
        self.assertEqual((sd["status"], sd["passed"], sd["planes"], sd["match"]), ("identical", True, 4, "uuid"))
        with open(os.path.join(os.path.dirname(os.path.dirname(rep["output"])), "meta",
                               "agree.conversion.json"), encoding="utf8") as fh:
            self.assertEqual(json.load(fh)["verification"]["second_decoder"]["status"], "identical")

    def test_a_disagreement_fails_the_conversion_and_names_the_plane(self):
        other = self.data.copy()
        other[1, 0, 5, 6] += 1                                    # plane (z 1, c 0, t 0)
        rep = self.convert("disagree", other)
        self.assertEqual(rep["status"], "FAILED_VERIFICATION")
        self.assertTrue(rep["output"].endswith(os.path.join("_failed", "disagree.ome.tif")))
        sd = rep["verification"]["second_decoder"]
        self.assertEqual((sd["status"], sd["passed"], sd["n_mismatched"]), ("MISMATCH", False, 1))
        bad = sd["mismatched_planes"][0]
        self.assertEqual(bad["zct"], [1, 0, 0])
        self.assertEqual(bad["bioformats_sha256"], rep["plane_sha256"][bad["plane"]])
        self.assertNotEqual(bad["liffile_sha256"], bad["bioformats_sha256"])
        # both read-backs of the written file passed: only the second decode found the difference
        self.assertTrue(rep["verification"]["bioformats_readback"]["passed"])

    def test_an_nd2_source_is_decoded_again_by_nd2(self):
        rep = self.convert("nd2_agree", self.data, ext=".nd2")
        self.assertEqual(rep["status"], "ok", json.dumps(rep["verification"], indent=1)[:3000])
        sd = rep["verification"]["second_decoder"]
        self.assertEqual((sd["status"], sd["planes"], sd["match"]), ("identical", 4, "position"))
        other = self.data.copy()
        other[0, 1, 7, 8] += 1                                    # plane (z 0, c 1, t 0)
        rep = self.convert("nd2_disagree", other, ext=".nd2")
        self.assertEqual(rep["status"], "FAILED_VERIFICATION")
        sd = rep["verification"]["second_decoder"]
        self.assertEqual((sd["status"], sd["n_mismatched"], sd["mismatched_planes"][0]["zct"]),
                         ("MISMATCH", 1, [0, 1, 0]))
        rep = self.convert("nd2_cut_otherwise", self.data[:1], ext=".nd2")                 # the file holds one plane, Bio-Formats gives two
        self.assertEqual((rep["status"], os.path.basename(os.path.dirname(rep["output"]))), ("FAILED_VERIFICATION", "_failed"))
        self.assertIn("the file holds 1 plane(s) in a stack, and Bio-Formats gives 2", rep["reason"])
        self.assertTrue(rep["verification"]["bioformats_readback"]["passed"])

    def test_a_non_lif_source_is_not_compared_and_converts_as_before(self):
        rep = self.convert("other_format", self.data, ext=".ome.tif")
        self.assertEqual(rep["status"], "ok")
        sd = rep["verification"]["second_decoder"]
        self.assertEqual((sd["status"], sd["passed"], sd["decoder"]), ("not compared", None, None))

    def test_switched_off_converts_and_the_record_says_so(self):
        other = self.data.copy()
        other[0, 0, 0, 0] += 1                                    # would disagree if it ran
        rep = self.convert("off", other, cfg=dict(self.cfg, second_decoder={"enabled": False}))
        self.assertEqual(rep["status"], "ok")
        self.assertIn("switched off", rep["verification"]["second_decoder"]["reason"])

    def test_switched_off_the_names_of_the_other_series_are_not_read(self):
        """KNOWN_ISSUES 51: a name that cannot be read failed a series without LAS X id, although nothing was compared."""
        off = dict(self.cfg, second_decoder={"enabled": False})
        with mock.patch("lmproc.convert.lif_series_occurrence", side_effect=OSError("name of series 7")) as names:
            self.assertEqual(self.convert("off_no_id", self.data, cfg=off, uid=None)["status"], "ok")
            names.assert_not_called()
            with self.assertRaises(OSError):                      # switched on, the image is found by these names
                self.convert("on_no_id", self.data, uid=None)

    def test_images_that_were_not_compared_are_named(self):
        """KNOWN_ISSUES 184: only their number was said; an image that rests on Bio-Formats alone could not be told from the others."""
        from lmproc import jobs
        rows = []
        for base, kw in (("n_equal", {}), ("n_not", {"uid": None}), ("n_off", {"cfg": dict(self.cfg, second_decoder={"enabled": False})}),
                         ("n_other", {"ext": ".tif"}), ("n_old", {})):
            with mock.patch("lmproc.convert.lif_series_occurrence", return_value=(0, 2)):
                rep = self.convert(base, self.data, **kw)
            self.assertEqual(rep["status"], "ok", rep)
            row = series_row(os.path.join(self.tmp, "out", base), base=base)
            row.update(path=self.src_path, ext=kw.get("ext", ".lif"))
            rows.append(row)
        old = os.path.join(os.path.dirname(os.path.dirname(rows[-1]["out_tif"])), "meta", "n_old.conversion.json")
        with open(old, encoding="utf8") as fh:
            rec = json.load(fh)
        del rec["verification"]["second_decoder"]                 # a record of a release without the second decode
        with open(old, "w", encoding="utf8") as fh:
            json.dump(rec, fh)
        found = jobs.not_decoded_twice(rows)
        self.assertEqual([[n.split("/")[-1] for n in names] for names in found.values()], [["n_not"], ["n_old"]], found)
        self.assertTrue(list(found)[0].startswith("liffile"), found)
        # a scan that 1.2.0 to 1.4.0 left out, and that this version compares: the command that does it, not "could not compare"
        rec["verification"]["second_decoder"] = dict(decoder="liffile 2026.2.16", status="not compared", reason="liffile dimension(s) ['λ'] "
                                                     "(for example M, the tiles of a tile scan) have no counterpart in the planes of one Bio-Formats series")
        with open(old, "w", encoding="utf8") as fh:
            json.dump(rec, fh)
        said = [why for why, names in jobs.not_decoded_twice(rows).items() if names[0].endswith("/n_old")]
        self.assertEqual((len(said), '--steps catalog,convert --match "[.]lif$" --force' in said[0], "λ" in said[0]), (1, True, False), said)
        # damaged data of the source file: a list of its own, and not the sentence "nothing shows that they are wrong"
        rec["verification"]["second_decoder"] = dict(decoder="oiffile 2026.10.15", status="not compared", planes_unreadable=2, reason="2 of the 12 planes")
        rec["plane_sha256"] = ["0"] * 12
        with open(old, "w", encoding="utf8") as fh:
            json.dump(rec, fh)
        self.assertFalse([names for names in jobs.not_decoded_twice(rows).values() if names[0].endswith("/n_old")])
        self.assertEqual([n.split("/")[-1] for n in jobs.damaged_planes(rows)], ["n_old (2 of 12 planes)"])

    def test_an_image_with_damaged_planes_is_not_ok(self):
        """The reader meets damaged data in one of the planes: up to now the image was `ok` with a WARNING (known issue 598)."""
        from lmproc import convert as cv
        from lmproc import jobs
        for setting, status, second_status in ((None, "FAILED_VERIFICATION", "DAMAGED"), ("refuse", "FAILED_VERIFICATION", "DAMAGED"), ("convert", "ok", "not compared")):
            with self.subTest(setting=setting):
                cfg = dict(self.cfg, **({"convert": {"on_incomplete_source": setting}} if setting else {}))
                found = dict(decoder="liffile x", status="not compared", passed=None, planes_unreadable=1, reason="1 of the 4 planes cannot be decoded by liffile, their data are damaged: Z 0")
                with mock.patch.object(cv, "second_decoder_check", return_value=found):
                    rep = self.convert(f"damaged_{setting}", self.data, cfg=cfg)
                row = dict(series_row(os.path.join(self.tmp, "out", f"damaged_{setting}"), base=f"damaged_{setting}"), path=self.src_path, ext=".lif")
                second = rep["verification"]["second_decoder"]
                self.assertEqual((rep["status"], second["status"], second["passed"]), (status, second_status, False if status != "ok" else None))
                self.assertEqual(os.path.exists(row["out_tif"]), status == "ok")
                self.assertEqual(len(jobs.damaged_planes([row])), status == "ok")
                if status != "ok":
                    self.assertIn("1 of the 4 planes cannot be decoded by liffile, their data are damaged: Z 0. Bio-Formats gives pixels", rep["reason"])
                    self.assertIn("Copy the file again", rep["reason"])

    def test_a_disagreement_ends_the_run_with_exit_code_1(self):
        import yaml
        from lmproc import channels as ch
        from lmproc import cli
        from lmproc.bf import Source
        sys.path.insert(0, HERE)
        from test_cli_strict import filled
        run = os.path.join(self.tmp, "run")
        os.makedirs(run)
        cfg = filled(run)
        cfg["tiff"]["threads"] = 2
        os.makedirs(cfg["work_dir"])
        with Source(self.src_path) as src:
            info = src.series_info(0)
        row = series_row(cfg["output_root"], base="run_disagree")
        row.update(channels=json.dumps(ch.classify_generic(info)), enrich=json.dumps({}), path=self.src_path,
                   ext=".lif", lif_uuid="u-1", action="convert", series_class="raw", derived_rule="",
                   parent_acquisition="", name=info["name"])
        pd.DataFrame([row]).to_csv(os.path.join(cfg["work_dir"], "catalog_series.csv"), index=False)
        cfg_path = os.path.join(run, "pipeline.yaml")
        with open(cfg_path, "w", encoding="utf8") as fh:
            yaml.safe_dump(cfg, fh)
        other = self.data.copy()
        other[0, 1, 2, 3] += 1
        with mock.patch.object(V, "_open_lif", self.lif(other)), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--config", cfg_path, "--steps", "convert"])
        self.assertEqual(code, 1)
        with open(os.path.join(cfg["work_dir"], "run.log"), encoding="utf8") as fh:
            self.assertIn("FAIL", fh.read())
        # the run failed because of the second decode, not for another reason
        meta = os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "meta", "run_disagree.conversion.json")
        with open(meta, encoding="utf8") as fh:
            rec = json.load(fh)
        self.assertEqual(rec["status"], "FAILED_VERIFICATION")
        self.assertEqual(rec["verification"]["second_decoder"]["status"], "MISMATCH")
        self.assertTrue(rec["verification"]["checks"]["planes_identical"][0] == 4)
        self.assertEqual(rec["verification"]["second_decoder"]["mismatched_planes"][0]["zct"], [0, 1, 0])


if __name__ == "__main__":
    unittest.main()
