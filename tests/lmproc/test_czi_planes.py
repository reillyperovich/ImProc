# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""lmproc/czi_planes.py: .czi of which Bio-Formats gives black, cut, moved or exchanged images without a message (KNOWN_ISSUES 110 and 174).

Run:     python -m unittest tests.lmproc.test_czi_planes          (from the root of the repository)
Needs:   numpy and Bio-Formats (the lmproc environment)
Each file is written here byte by byte (tests/lmproc/test_czi_names.py) and read twice: with lmproc.bf.Source, which must refuse it or read it, and with
Bio-Formats alone, whose pixels must show that this is right. Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import csv
import io
import json
import os
import platform
import re
import shutil
import struct
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
import tifffile
import yaml
from PIL import Image
from PIL.PngImagePlugin import PngInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), HERE]
from lmproc import __version__, bf, cli, complete, czi_planes, czi_tiles, report, verify, verify_cli      # noqa: E402
from lmproc.catalog import why_not_opened                               # noqa: E402
from lmproc.czi_names import MOVED                                      # noqa: E402
from test_czi_names import write_czi                                    # noqa: E402
from test_cli_strict import filled                                      # noqa: E402


def tile(value, width=20, height=24):
    return np.full((height, width), value, "uint16")


class Rows:
    """A tile of one row (or of several) that holds several planes, one for each value."""
    ndim = 2

    def __init__(self, *values, height=1):
        self.planes, self.shape = np.stack([tile(v, 20, height) for v in values]), (height, 20)

    def astype(self, kind):
        return self.planes.astype(kind)


class Stored:
    """A tile whose pixels are stored in another way (its compression) than one after the other."""
    def __init__(self, array, way, data):
        self.ndim, self.shape, self.way, self.data = array.ndim, array.shape, way, data

    def astype(self, kind):
        return self

    def tobytes(self):
        return self.data


def scenes(*widths, smaller=False, numbers=range(9)):
    """One scene for each entry, a row of tiles of these widths with the values 100, 101 ..., the next one with 200, 201 ...; smaller: with a copy of
    each scene of half the size; numbers: of the scenes."""
    out = []
    for s, tiles in zip(numbers, widths):
        x, value = 5000 * s, 100 * (len({at["S"] for _, at, _ in out}) + 1)
        for m, w in enumerate(tiles):
            out.append((tile(value + m, w), {"S": s, "M": m, "X": x}, 0))
            x += w
        if smaller:
            out.append((tile(60000, sum(tiles) // 2, 12), {"S": s, "X": (5000 * s, sum(tiles)), "Y": (0, 24)}, 2))
    return out


def square(*places):
    """A mosaic: [(value, width, height, x, y)]"""
    return [(tile(v, w, h), {"M": m, "X": x, "Y": y}, 0) for m, (v, w, h, x, y) in enumerate(places)]


def without_the_earlier_rules():
    """Some of these files are refused before by lmproc.czi_tiles, with another reason (known issues 110 and 195)."""
    return mock.patch.multiple(czi_tiles, numbered_otherwise=lambda *a: "", tiles_left_out=lambda *a: "")


@contextlib.contextmanager
def without_a_second_decoder():
    """As in 1.4.1 and before: the second decoder of .czi finds what those versions converted wrongly, and here they have to convert it."""
    with mock.patch.dict(verify.SECOND_DECODERS):
        del verify.SECOND_DECODERS[".czi"]
        yield


class Planes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bf.start_jvm("2g")

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def bio_formats(self, tiles):
        """(the file, what Bio-Formats alone gives: for each image {value: how many pixels} of each plane)"""
        path = os.path.join(self.tmp, "a.czi")
        write_czi(path, tiles)
        with mock.patch.object(czi_planes, "wrongly_read", return_value=""), without_the_earlier_rules(), bf.Source(path) as src:
            planes = [[src.read_plane(s, p) for p in range(src.series_info(s)["image_count"])] for s in range(src.series_count)]
        return path, [[dict(zip(*(v.tolist() for v in np.unique(a, return_counts=True)))) for a in image] for image in planes]

    def right(self, tiles, shown):
        path, got = self.bio_formats(tiles)
        self.assertEqual(got, shown)
        with bf.Source(path) as src:
            self.assertEqual(src.series_count, len(shown))

    def wrong(self, tiles, shown, why):
        """shown: what Bio-Formats gives, which is not what the file holds"""
        path, got = self.bio_formats(tiles)
        self.assertEqual(got, shown)
        with self.assertRaisesRegex(bf.OtherRecording, "Bio-Formats reads this file wrongly: .*" + why), without_the_earlier_rules():
            bf.Source(path)
        return path

    def test_scenes_with_a_pyramid(self):
        self.right(scenes([20] * 3, [20] * 2, smaller=True), [[{100: 480, 101: 480, 102: 480}], [{200: 480, 201: 480}]])
        self.right(scenes([40] * 6, [30], smaller=True), [[{100 + m: 960 for m in range(6)}], [{200: 720}]])        # one tile: it needs no corner
        self.wrong(scenes([40] * 6, [20] * 2, smaller=True), [[{100 + m: 960 for m in range(6)}], [{0: 960}]],
                   "the corner of another scene for that of the scene of 40 x 24 pixels")
        # the copy before it is 40 pixels wide, less than 1.5 times the 30 of the scene: 8.0.0 takes it for the full size of the scene, 9.0.0 does not
        tiles, first = scenes([20] * 4, [15] * 2, smaller=True), {100 + m: 480 for m in range(4)}
        if bf.bf_version()["bioformats"] == "8.0.0":
            self.wrong(tiles, [[first], [{0: 720}]], "the corner of another scene for that of the scene of 30 x 24 pixels")
        else:
            self.right(tiles, [[first], [{200: 360, 201: 360}]])

    def test_tiles_of_several_sizes(self):
        self.right(square((1, 20, 24, 0, 0), (2, 20, 20, 0, 24), (3, 14, 24, 20, 0), (4, 14, 20, 20, 24)), [[{1: 480, 2: 400, 3: 336, 4: 280}]])
        self.wrong(square((1, 20, 24, 0, 0), (2, 20, 24, 0, 24), (3, 20, 24, 20, 0), (4, 14, 20, 20, 24)), [[{1: 480, 2: 400, 3: 336, 4: 280}]],
                   "an image has 34 x 44 pixels, and its tiles reach to 34 x 48: it is cut")

    def test_a_black_border(self):
        """Without smaller copies the first image can get the size of the tile that is stored last: larger, and its mean value is too small."""
        def one_each(*sizes):
            return [(tile(100 * s + 100, w, h), {"S": s, "M": 0, "X": 5000 * s}, 0) for s, (w, h) in enumerate(sizes)]
        self.right(one_each((30, 24), (30, 24)), [[{100: 720}], [{200: 720}]])
        self.wrong(one_each((30, 24), (30, 24), (40, 36)), [[{0: 720, 100: 720}], [{200: 720}], [{300: 1440}]],
                   "an image has 40 x 36 pixels, and its tiles reach to 30 x 24 only: the rest is black")

    def test_the_list_of_blocks_is_not_whole(self):
        """As in a recording that broke off: Bio-Formats finds the blocks without the list, and nothing is said against its images."""
        path, whole = self.bio_formats(scenes([20], [20], [20]))
        with open(path, "rb") as f:
            data = f.read()
        at, = struct.unpack_from("<q", data, 32 + 52)
        for count in 0, 1, 2:
            with open(path, "wb") as f:
                f.write(data[:at + 32] + struct.pack("<i", count) + data[at + 36:])
            with bf.Source(path) as src:
                self.assertEqual([[int(v) for v in np.unique(src.read_plane(s, 0))] for s in range(src.series_count)], [[100], [200], [300]], count)
        self.assertEqual(whole, [[{100: 480}], [{200: 480}], [{300: 480}]])

    def test_the_list_and_the_blocks_differ(self):
        path, _ = self.bio_formats(scenes([20], [20]))
        with open(path, "rb") as f:
            data = f.read()
        at, = struct.unpack_from("<q", data, 32 + 52)
        k = data.index(b"S\0\0\0" + struct.pack("<i", 0), at) + 4              # scene 0 is scene 2 in the list only
        with open(path, "wb") as f:
            f.write(data[:k] + struct.pack("<i", 2) + data[k + 4:])
        with self.assertRaisesRegex(bf.OtherRecording, "^the file is damaged, or a program changed a part of it only: its list of blocks"):
            bf.Source(path)
        for k in [i for i in range(at) if data[i:i + 2] == b"DV"]:              # the blocks do not repeat their place in the file: Bio-Formats does not need it
            data = data[:k + 6] + bytes(8) + data[k + 14:]
        with open(path, "wb") as f:
            f.write(data)
        with bf.Source(path) as src:
            self.assertEqual(src.series_count, 2)

    def test_a_file_that_was_cut_short_behind_its_list(self):
        """Its list names blocks that are not there any more. `convert` says what is missing: it refuses the file, or converts what is there when the setting asks for it, as up to
        1.4.0. The same for another file of a recording that ZEN divided."""
        cfg, config = filled(self.tmp), os.path.join(self.tmp, "pipeline.yaml")
        source = os.path.join(self.tmp, "src")
        cfg["sources"], cfg["tiff"]["threads"], cfg["undated"] = [source], 2, {"action": "convert"}

        def run(setting):
            cfg["convert"] = dict(cfg.get("convert") or {}, on_incomplete_source=setting)
            with open(config, "w", encoding="utf8") as fh:
                yaml.safe_dump(cfg, fh)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = cli.main(["--config", config, "--steps", "catalog,convert"])
            found = [os.path.join(d, n) for d, _, names in os.walk(cfg["output_root"]) for n in names]
            with open(next(n for n in found if n.endswith(".conversion.json") and "_superseded" not in n), encoding="utf8") as fh:
                return code, json.load(fh)["status"], [n for n in found if n.endswith(".ome.tif")], out.getvalue()
        planes = [[(tile(100 * (t + 1)), {"T": t}, 0) for t in range(k, k + 3)] for k in (0, 3)]
        for parts in ([planes[0]], planes):
            with self.subTest(files=len(parts)):
                shutil.rmtree(cfg["output_root"], ignore_errors=True)
                shutil.rmtree(source, ignore_errors=True)
                os.makedirs(source)
                files = [os.path.join(source, f"Exp ({k}).czi" if k else "Exp.czi") for k in range(len(parts))]
                for k, tiles in enumerate(parts):
                    write_czi(files[k], tiles, info="<Image><AcquisitionDateAndTime>2026-01-02T03:04:05Z</AcquisitionDateAndTime></Image>", part=k, front=1)
                with open(files[-1], "rb") as f:
                    data = f.read()
                first, second = [k for k in range(len(data)) if data.startswith(b"ZISRAWSUBBLOCK", k)][:2]
                os.truncate(files[-1], second - 200)                                                # the first block has lost its end, and the other two are gone
                with bf.Source(files[0]) as src:                                                    # nothing is said here: `convert` does
                    self.assertEqual(src.series_count, 1)
                self.assertEqual({complete.check(p)["outcome"] for p in files}, {"incomplete"})
                code, status, images, log = run("convert")
                self.assertEqual((code, status, len(images)), (0, "ok", 1), log)
                self.assertRegex(log, "WARNING.* incomplete")
                code, status, images, log = run("refuse")
                self.assertEqual((code, status, ["_superseded" in n for n in images]), (1, "REFUSED_INCOMPLETE_SOURCE", [True]), log)

    def test_a_file_that_was_cut_short_and_what_convert_says(self):
        """The images of a second acquisition can all be gone: that is no other fault of the file. But time points in another place are one. Blocks that are
        gone from a later file of a divided recording are named here, too, whatever its number is (known issue 295: up to 1.4.1 the check of the first file did not look for it)."""
        def cut(path, block):
            with open(path, "rb") as fh:
                data = fh.read()
            os.truncate(path, [k for k in range(len(data)) if data.startswith(b"ZISRAWSUBBLOCK", k)][block] + 700)
            return path
        path = os.path.join(self.tmp, "Rec.czi")
        write_czi(path, [(tile(4 * b + 2 * t + m + 1), {"B": b, "T": t, "M": m, "X": 20 * m}, 0) for b in (0, 1) for t in (0, 1) for m in (0, 1)], front=1)
        with bf.Source(path) as src:
            self.assertEqual(src.series_count, 4)                        # one for each acquisition and time point
        cut(path, 4)
        self.assertEqual(complete.check(path)["outcome"], "incomplete")
        with bf.Source(path) as src:
            self.assertEqual(src.series_count, 4)
        path = os.path.join(self.tmp, "Time.czi")
        write_czi(path, [(tile(k + 1), {"T": t}, 0) for k, t in enumerate((0, 1, 3, 2))], front=1)       # the block of time point 2 stands last in the file
        cut(path, 3)
        with bf.Source(path) as src:
            self.assertEqual(src.series_count, 1)                        # its head is there: a black part, and no other place
        os.truncate(path, os.path.getsize(path) - 1200)
        with self.assertRaisesRegex(bf.OtherRecording, "not only because it is incomplete: time points are gone, and it gives other planes their numbers"):
            bf.Source(path)
        for name, outer, axis, whole, gone in (("Phases", "H", "T", 4, "time points"), ("Rotations", "R", "Z", 3, "Z planes"), ("Illuminations", "I", "C", 3, "channels")):
            blocks = [(tile(10 * k + j + 1), {axis: k, outer: j}, 0) for k in range(whole) for j in range(3)]      # Bio-Formats puts those of number 1 of the outer
            for left, moved in ((3 * whole - 1, False), (6, True)):                                               # axis behind ALL time points of number 0
                write_czi(path := os.path.join(self.tmp, f"{name}{left}.czi"), blocks, front=1)
                cut(path, left)
                os.truncate(path, os.path.getsize(path) - 1200)
                with self.subTest(outer=name, left=left), (self.assertRaisesRegex(bf.OtherRecording, f"{gone} are gone, and it gives other") if moved else contextlib.nullcontext()):
                    bf.Source(path).close()
        for name, blocks in (("Five", [{"T": 5, "Z": k} for k in range(4)]), ("Two", [{"T": t, "Z": k} for t in (0, 2) for k in range(4)])):    # no time point is gone
            write_czi(path := os.path.join(self.tmp, name + ".czi"), [(tile(k + 1), at, 0) for k, at in enumerate(blocks)], front=1)
            cut(path, len(blocks) - 1)
            os.truncate(path, os.path.getsize(path) - 1200)
            with self.subTest(name), bf.Source(path) as src:
                self.assertEqual([src.read_plane(0, k)[0, 0] == k + 1 for k in range(3)], [True] * 3)
        path = os.path.join(self.tmp, "Acquisitions.czi")                 # of two acquisitions one time point each is left, and Bio-Formats makes one image of them
        write_czi(path, [(tile(k + 1), {"B": b, "T": t}, 0) for k, (b, t) in enumerate(((0, 0), (1, 1), (0, 1), (1, 0)))], front=1)
        cut(path, 2)
        os.truncate(path, os.path.getsize(path) - 1200)
        with self.assertRaisesRegex(bf.OtherRecording, "several scenes, acquisitions or angles as the planes"):
            bf.Source(path)
        files = [os.path.join(self.tmp, n) for n in ("Exp.czi", "Exp (3).czi", "Exp (4).czi")]
        for f, k in zip(files, (0, 3, 4)):
            write_czi(f, [(tile(10 * k + m + 1), {"M": 3 * k + m, "X": 20 * (3 * k + m)}, 0) for m in range(3)], info="<Image><SizeM>3</SizeM></Image>", part=k, front=1)
        cut(files[2], 1)
        self.assertEqual([complete.check(f)["outcome"] for f in files], ["incomplete"] * 3)
        with mock.patch("lmproc.czi_names._names_with_later_files", return_value=frozenset()), without_the_earlier_rules(), \
                self.assertRaisesRegex(bf.OtherRecording, "the file is damaged"):                 # if that check does not see it, the places of the blocks do
            bf.Source(files[0])

    def test_the_path_of_the_file_is_looked_up_once(self):
        """On a network drive this takes time, and a file can have 100,000 blocks."""
        path, _ = self.bio_formats(square(*[(k + 1, 20, 24, 20 * k, 0) for k in range(9)]))
        with mock.patch.object(czi_planes, "_same", side_effect=czi_planes._same) as asked, bf.Source(path):
            self.assertEqual(asked.call_count, 2)

    def test_numbers_of_the_scenes(self):
        self.wrong(scenes([20], [20], [20], numbers=(1, 2, 3)), [[{300: 480}], [{100: 480}], [{200: 480}]], "each other's names and places")
        self.wrong(scenes([20] * 2, [20] * 2, smaller=True, numbers=(1, 2)), [[{200: 480, 201: 480}], [{100: 480, 101: 480}]], "names and places")
        self.wrong(scenes([20] * 2, [20] * 2, smaller=True, numbers=(0, 2)), [[{100: 480, 101: 480}], [{0: 240}], [{200: 480, 201: 480}]],
                   r"an image for a scene that the file does not hold \(a file of the recording can be missing\)")
        path = os.path.join(self.tmp, "cut.czi")                         # its list stands before the blocks, and the last two are gone: the scenes that are left are exchanged, too
        write_czi(path, scenes([20], [20], [20], [20], numbers=(1, 2, 3, 4)), front=1)
        with open(path, "rb") as fh:
            os.truncate(path, fh.read().rindex(b"ZISRAWSUBBLOCK") - 200)
        self.assertEqual(complete.check(path)["outcome"], "incomplete")
        with self.assertRaisesRegex(bf.OtherRecording, "wrongly, and not only because it is incomplete: .*each other's names and places"), without_the_earlier_rules():
            bf.Source(path)

    def test_time_points(self):
        for numbers in ((0, 1, 2), (0, 1, 3), (3,)):
            self.right([(tile(k + 1), {"T": t}, 0) for k, t in enumerate(numbers)], [[{k + 1: 480} for k in range(len(numbers))]])
        self.wrong([(tile(k + 1), {"T": t}, 0) for k, t in enumerate((2, 3))], [[{0: 480}, {1: 480}]], "one place in its images")

    def test_smaller_copies_only(self):
        copy = {"X": (0, 20), "Y": (0, 24)}
        self.wrong([(tile(9, 10, 12), copy, 2)], [[{0: 480}]], r"only smaller copies of 1 plane\(s\)")
        self.wrong([(tile(5), {"C": 0}, 0), (tile(9, 10, 12), {**copy, "C": 0}, 2), (tile(9, 10, 12), {**copy, "C": 1}, 2)], [[{5: 480}, {0: 480}]],
                   r"only smaller copies of 1 plane\(s\)")
        self.right([(tile(5), {"C": 0}, 2)], [[{5: 480}]])                       # called a smaller copy, and stored in the full size
        self.wrong([(Rows(1, 2), {"C": 0, "T": (0, 2)}, 0)] + [(Rows(8, 9), {"C": c, "T": (0, 2), "Y": (0, 13)}, 2) for c in (0, 1)],
                   [[{1: 20}, {0: 20}, {1: 20}, {0: 20}]], r"only smaller copies of 1 plane\(s\)")

    def test_scenes_with_pixels_of_two_types(self):
        """Bio-Formats reads all images with the type of the first block."""
        colour = np.full((24, 20, 3), 7, "uint8")
        tiles = [(a, {"S": s, "C": 0, "M": m, "X": 5000 * s + 20 * m}, 0) for s, a in enumerate((tile(100), colour)) for m in (0, 1)]
        tiles += [(a, {"S": s, "C": 0, "X": (5000 * s, 40), "Y": (0, 24)}, 2) for s, a in enumerate((tile(100, 20, 12), colour[:12]))]
        path, got = self.bio_formats(tiles)
        self.assertNotEqual([list(plane) for plane in got[1]], [[7]] * len(got[1]))
        with self.assertRaisesRegex(bf.OtherRecording, "pixels of several types"):
            bf.Source(path)

    def test_ways_to_store_the_pixels(self):
        import imagecodecs
        packed = [Stored(tile(k), 5, imagecodecs.zstd_encode(tile(k).tobytes())) for k in (1, 2)]
        self.right([(a, {"C": k}, 0) for k, a in enumerate(packed)], [[{1: 480}, {2: 480}]])
        three = Stored(tile(1), 121, b"".join(tile(k).tobytes() for k in (1, 2, 3)))        # the raw exposures of an ApoTome with the grid at three places
        self.wrong([(three, {"C": 0}, 0)], [[{1: 480}]], r"does not decode \(compression 121; .*the first of the stored bytes as the image")
        a, b = (np.full((24, 20, 3), (10 * k, 20 * k, 30 * k), "uint8") for k in (1, 2))                                  # blue, green, red
        jpeg = [Stored(x, 4, imagecodecs.jpegxr_encode(x[..., ::-1].copy(), level=1.0)) for x in (a, b)]
        no_library = sys.platform == "darwin" and platform.machine() == "arm64"            # Bio-Formats brings none for JPEG XR (KNOWN_ISSUES 235)
        for tiles, good in ((jpeg, True), ([a, b], True), ([jpeg[0], b], False), ([a, jpeg[1]], False)):
            placed = [(x, {"C": 0, "M": m, "X": 20 * m}, 0) for m, x in enumerate(tiles)]
            if no_library and any(isinstance(x, Stored) for x in tiles):
                with self.assertRaisesRegex(Exception, "ome.jxrlib"):                       # an error, and never a wrong picture
                    self.bio_formats(placed)
                continue
            path, got = self.bio_formats(placed)
            with mock.patch.object(czi_planes, "wrongly_read", return_value=""), bf.Source(path) as src:
                shown = src.read_plane(0, 0)
            self.assertEqual([shown[0, k].tolist() for k in (0, 20)] == [[30, 20, 10], [60, 40, 20]], good, shown[0, ::20])
            if good:
                bf.Source(path).close()
            else:
                with self.assertRaisesRegex(bf.OtherRecording, "exchanges red and blue in some of them"):
                    bf.Source(path)

    def test_a_smaller_copy_over_the_image(self):
        """LZW: Bio-Formats does not notice that the last block is a smaller copy. 8.0.0 draws it over the whole image, 9.0.0 over a part of it."""
        import imagecodecs

        def lzw(value, w, h):
            return Stored(tile(value, w, h), 2, imagecodecs.lzw_encode(tile(value, w, h).tobytes()))
        tiles = [(lzw(2 * c + m + 1, 24, 24), {"X": 24 * m, "M": m, "C": c}, 0) for c in (0, 1) for m in (0, 1)]
        self.right(tiles, [[{1: 576, 2: 576}, {3: 576, 4: 576}]])
        path, got = self.bio_formats(tiles + [(lzw(9, 24, 12), {"X": (0, 48), "Y": (0, 24), "C": c}, 2) for c in (0, 1)])
        self.assertIn(9, got[0][0], got)
        with self.assertRaisesRegex(bf.OtherRecording, "draws a smaller copy of the image over the image"):
            bf.Source(path)

    def test_images_that_are_stored_larger(self):
        """The calculated image of a localization microscope (PALM): Bio-Formats gives the first image its stored size, and no other.
        9.0.0 no longer displaces the rows, but it cuts the second image to its size on the slide, and of two tiles the last one hides the first."""
        def large(value, **at):
            y, x = np.mgrid[:72, :40]
            return ((value * 1000 + x).astype("uint16"), {"Y": (0, 24), **at, "X": (at.get("X", 0), 20)}, 0)
        palm = "<Experiment><ExperimentBlocks><AcquisitionBlock><MultiTrackSetup><TrackSetup><PalmSlider>true</PalmSlider></TrackSetup>" \
               "</MultiTrackSetup></AcquisitionBlock></ExperimentBlocks></Experiment>"
        path = os.path.join(self.tmp, "palm.czi")
        for tiles, why in (([large(1, C=0)], ""), ([large(1, C=0), (tile(2), {"C": 1}, 0)], ""),
                           ([large(1, C=0, S=0), large(2, C=0, S=1, X=100)], "rows are displaced"),
                           ([large(1, C=0, M=0), large(2, C=0, M=1, X=20)], "rows are displaced")):
            write_czi(path, tiles, before=palm)
            with mock.patch.object(czi_planes, "wrongly_read", return_value=""), bf.Source(path) as src:
                images = [src.read_plane(s, 0) for s in range(src.series_count)]
            whole = [t[0].shape for t in tiles] == [a.shape for a in images] and all((a == t[0]).all() for a, t in zip(images, tiles))
            self.assertEqual(bool(whole), not why)
            if why:
                with self.assertRaisesRegex(bf.OtherRecording, why):
                    bf.Source(path)
            else:
                bf.Source(path).close()

    def test_planes_of_one_image(self):
        self.wrong([(tile(k + 1), {"S": k, "T": k, "X": 100 * k}, 0) for k in range(3)], [[{1: 480}, {2: 480}, {3: 480}]], "several scenes, acquisitions or angles as the planes")
        self.wrong(square((1, 20, 24, 0, 0), (2, 20, 24, 0, 0)), [[{2: 480}]], "one place in its images")

    def test_planes_that_begin_at_another_corner(self):
        """Bio-Formats draws each plane of a mosaic from its own first corner."""
        def mosaic(*starts):
            return [(tile(10 * c + m + 1), {"C": c, "M": m, "X": x + 20 * m}, 0) for c, x in enumerate(starts) for m in (0, 1)]
        for by in (0, 2):                                                        # two pixels of a tile of 20: lmproc.czi_names.moved_planes warns
            path, _ = self.bio_formats(mosaic(0, by))
            with bf.Source(path) as src:
                planes = [src.read_plane(0, c) for c in (0, 1)]
            self.assertEqual([[int((p == 10 * c + m + 1).argmax(1)[0]) for m in (0, 1)] for c, p in enumerate(planes)], [[0, 20], [0, 20]])
        round_field = [(tile(10 * t + m + 1), {"T": t, "M": m, "X": x, "Y": y}, 0) for t in (0, 1) for m, (x, y) in
                       enumerate(((20, 0), (0, 24), (20, 24), (40, 24))) if t == 0 or m == 0]                   # stopped after one tile of the second time point
        self.wrong(round_field, [[{0: 960, 1: 480, 2: 480, 3: 480, 4: 480}, {0: 2400, 11: 480}]], "begin 20 pixels further to the right or below")

    def test_two_names_of_one_file(self):
        """Symbolic links, as git-annex and DataLad make them: Bio-Formats reads the file twice, block over block, and rightly."""
        path, _ = self.bio_formats(scenes([20, 20], [20, 20], smaller=True))
        os.makedirs(os.path.join(self.tmp, "links"))
        names = [os.path.join(self.tmp, "links", n) for n in ("b.czi", "b (1).czi")]
        try:
            for name in names:
                os.symlink(path, name)
        except (OSError, NotImplementedError) as e:                              # Windows without the right to make links
            self.skipTest(f"no symbolic links here: {e}")
        with bf.Source(names[0]) as src:
            self.assertEqual([sorted(np.unique(src.read_plane(s, 0)).tolist()) for s in range(src.series_count)], [[100, 101], [200, 201]])

    def test_line_scans(self):
        """The rows of a block are the time points or the Z planes."""
        self.right([(Rows(1, 2, 3), {"T": (0, 3)}, 0)], [[{1: 20}, {2: 20}, {3: 20}]])
        self.right([(Rows(1, 2, 3), {"C": 0, "Z": (0, 3)}, 0), (Rows(4, 5, 6), {"C": 1, "Z": (0, 3)}, 0)], [[{k: 20} for k in (1, 4, 2, 5, 3, 6)]])
        two = [{"M": m, "X": 50 + 20 * m, "Y": 9} for m in (0, 1)]                # two tiles side by side
        self.right([(Rows(1, 2, 3), {"T": (0, 3), **two[0]}, 0), (Rows(4, 5, 6), {"T": (0, 3), **two[1]}, 0)], [[{k: 20, k + 3: 20} for k in (1, 2, 3)]])
        why = "blocks of the file hold several planes each"
        self.wrong([(Rows(1, 2), {"T": (0, 2), **two[0]}, 0), (Rows(3, 4), {"T": (0, 2), **two[1]}, 0)], [[{1: 20, 3: 20}, {0: 40}]], why)
        self.wrong([(Rows(1, 2), {"T": (0, 2), "C": 1, **two[0]}, 0), (Rows(3, 4), {"T": (0, 2), "C": 1, **two[1]}, 0)],
                   [[{0: 20}, {3: 20}, {0: 20}, {3: 20}]], why)                                                     # both planes show the second one
        self.right([(Rows(1, 2, 3), {"T": (0, 3), "M": 0}, 0)], [[{1: 20}, {2: 20}, {3: 20}]])
        self.wrong([(Rows(1, 2, 3), {"T": (0, 3), "M": 1}, 0)], [[{1: 20}] * 3], why)
        self.wrong([(Rows(1, 2, 3), {"T": t, "Z": (0, 3)}, 0) for t in (0, 1)], [[{1: 20}, {0: 20}, {0: 20}] * 2], why)       # over both
        self.wrong([(Rows(1, 2, 3), {"Z": (0, 3), "X": 100, "Y": 50}, 0)], [[{0: 20}] * 3], why)
        self.wrong([(Rows(1, 2, 3, height=24), {"Z": (0, 3)}, 0)], [[{0: 420, 1: 60}, {0: 440, 1: 40}, {0: 460, 1: 20}]], why)

    def test_other_axes(self):
        self.right([(tile(k + 1), {"H": k}, 0) for k in range(3)], [[{1: 480}, {2: 480}, {3: 480}]])
        self.right([(tile(k + 1), {"V": k}, 0) for k in range(3)], [[{1: 480}], [{2: 480}], [{3: 480}]])
        self.right([(tile(1), {"C": 0, "Z": 0}, 0), (tile(2), {"C": 0, "Z": 1}, 0), (tile(3), {"C": 1, "Z": 0}, 0)],
                   [[{1: 480}, {3: 480}, {2: 480}, {0: 480}]])                  # a recording that was stopped: a plane that is not in the file

    def test_an_exact_copy_beside_the_file(self):
        """Bio-Formats reads both files, block over block, and the image is right."""
        for tiles in (scenes([20] * 3, [20] * 2, smaller=True), scenes([20] * 2), [(tile(k + 1), {"C": k}, 0) for k in range(3)]):
            path, alone = self.bio_formats(tiles)
            copy = shutil.copy(path, os.path.join(self.tmp, "a (1).czi"))
            with bf.Source(path) as src:
                self.assertEqual(len(src.used_files()), 2)
            self.right(tiles, alone)
            os.remove(copy)

    def test_catalog_and_verify(self):
        path = self.wrong(scenes([20], [20], numbers=(1, 2)), [[{200: 480}], [{100: 480}]], "names and places")
        with self.assertRaises(bf.OtherRecording) as e:
            bf.Source(path)
        self.assertEqual(why_not_opened(path, e.exception, print), str(e.exception))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = verify_cli.main(["--source", path, "--series", "0", "--ome-tiff", path, "--out", os.path.join(self.tmp, "out")])
        self.assertEqual(code, 2, out.getvalue())

    def test_images_of_an_earlier_version(self):
        """`catalog` refuses the file, so the images that 1.4.0 made of it are in no row of the catalogue: they are named, and those of a good file are not."""
        cfg, config, records = filled(self.tmp), os.path.join(self.tmp, "pipeline.yaml"), []
        cfg["sources"], cfg["tiff"]["threads"], cfg["undated"] = [os.path.join(self.tmp, "src")], 2, {"action": "convert"}
        os.makedirs(cfg["sources"][0])
        write_czi(os.path.join(cfg["sources"][0], "good.czi"), scenes([20], [20]))
        write_czi(os.path.join(cfg["sources"][0], "bad.czi"), scenes([20], [20], numbers=(1, 2)))
        with open(config, "w", encoding="utf8") as fh:
            yaml.safe_dump(cfg, fh)

        def run(steps):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = cli.main(["--config", config, "--steps", steps])
            return code, [x for x in out.getvalue().splitlines() if "that an earlier version converted" in x], out.getvalue()
        with mock.patch.object(czi_planes, "wrongly_read", return_value=""), without_a_second_decoder():
            self.assertEqual(run("catalog,convert")[:2], (0, []))
        for folder, _, names in os.walk(cfg["output_root"]):
            for name in names:
                if name.endswith(".conversion.json"):
                    records.append(os.path.join(folder, name))
                    with open(records[-1], encoding="utf8") as fh:
                        record = json.load(fh)
                    record["versions"]["lmproc"] = "1.4.0"
                    with open(records[-1], "w", encoding="utf8") as fh:
                        json.dump(record, fh)
        self.assertEqual(len(records), 4)
        for steps in "catalog,convert", "convert":
            code, said, log = run(steps)
            self.assertEqual((code, len(said)), (int("catalog" in steps), 1), log)
            self.assertIn("2 image(s) that an earlier version converted were not compared with anything: their source file is there, but the catalogue", said[0])
            self.assertEqual((said[0].count("/bad__"), "good" in said[0]), (2, False), said[0])


    def test_an_image_that_was_made_without_a_part_is_made_again(self):
        """Known issues 162 and 240: the file that was missing was copied back, before the first run of this version or after it."""
        times, info = [[(tile(t + 1), {"T": t}, 0) for t in (k, k + 1)] for k in (0, 2, 4)], "<Image><SizeS>{}</SizeS><SizeT>{}</SizeT><SizeM>{}</SizeM></Image>".format
        tiles = [(tile(10 * s + m + 1), {"S": s, "M": m, "X": 5000 * s + 20 * m}, 0) for s in (0, 1) for m in range(3)]
        for order in "before", "after":
            home = os.path.join(self.tmp, order)
            source, config = os.path.join(home, "src"), os.path.join(home, "pipeline.yaml")
            for name, parts, xml in ("times", times, info(1, 6, 1)), ("tiles", [tiles[:4], tiles[4:5], tiles[5:]], info(2, 1, 3)):
                os.makedirs(os.path.join(source, name))
                for k, part in enumerate(parts):
                    write_czi(os.path.join(source, name, f"{name} ({k}).czi" if k else f"{name}.czi"), part, part=k, info=xml)
                os.rename(os.path.join(source, name, f"{name} (1).czi"), os.path.join(home, f"{name} (1).czi"))
            cfg = filled(home)
            cfg["sources"], cfg["tiff"]["threads"], cfg["undated"] = [source], 2, {"action": "convert"}
            with open(config, "w", encoding="utf8") as fh:
                yaml.safe_dump(cfg, fh)

            def run():
                """(exit code, how many images are not accepted, the values in the images: each file of a recording gives the same ones)"""
                out, shown = io.StringIO(), set()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                    code = cli.main(["--config", config, "--steps", "catalog,convert"])
                for folder, _, names in os.walk(cfg["output_root"]):
                    for name in names:
                        if name.endswith(".ome.tif") and "_superseded" not in folder:
                            shown.add(tuple(np.unique(tifffile.imread(os.path.join(folder, name))).tolist()))
                again = [x for x in out.getvalue().splitlines() if "NOT ACCEPTED AS DONE" in x]
                self.assertTrue(all("it was made without a file of its recording that is there now" in x and " (1).czi; converted again" in x for x in again), again)
                return code, len(again), shown
            with mock.patch.object(complete, "missing_parts", return_value=("", "")), without_the_earlier_rules(), mock.patch.object(
                    czi_planes, "wrongly_read", return_value=""), without_a_second_decoder():      # 1.4.0
                self.assertEqual(run(), (0, 0, {(0, 1, 2, 5), (1, 2, 3), (0, 11, 13)}))
            if order == "after":
                self.assertEqual(run(), (1, 0, {(0, 1, 2, 5)}))                              # the tiles are refused; the time points are not in the catalogue
            for name in "times", "tiles":
                os.rename(os.path.join(home, f"{name} (1).czi"), os.path.join(source, name, f"{name} (1).czi"))
            if order == "after":                                                       # the picture shows the fault: it goes also when the new conversion fails
                folder = next(d for d, _, names in os.walk(cfg["output_root"]) if os.path.basename(d) == "tif" and "times.ome.tif" in names)
                png, text = os.path.join(os.path.dirname(folder), "png"), PngInfo()
                text.add_text("OME-TIFF", "times.ome.tif")
                os.makedirs(png)
                Image.new("L", (2, 2)).save(os.path.join(png, "times__ch00_grey.png"), pnginfo=text)
                with mock.patch("lmproc.convert.convert_series", side_effect=ValueError("no conversion")):
                    code, again, shown = run()
                self.assertEqual((code, again, shown, os.listdir(png)), (1, 2, set(), ["_superseded"]))
            self.assertEqual(run(), (0, 6 if order == "before" else 0, {(1, 2, 3, 4, 5, 6), (1, 2, 3), (11, 12, 13)}))
            self.assertEqual(run(), (0, 0, {(1, 2, 3, 4, 5, 6), (1, 2, 3), (11, 12, 13)}))                    # once

    def test_images_of_a_later_file_alone(self):
        """A later file that Bio-Formats opened without the first one gives images with a part of the recording. Nothing takes their place, because the images of the
        whole recording have the name of the first file, so a WARNING names them: when the first file was missing, and when the name of the later file is another
        one than the number behind the name of the first. No image is made again in each run, also when a file was only renamed."""
        at = (0, 0), (0, 1), (1, 0), (0, 2), (1, 1), (1, 2)                                  # scene and tile; the first file holds three of them
        source, config = os.path.join(self.tmp, "src"), os.path.join(self.tmp, "pipeline.yaml")
        for k, names in enumerate((("Exp.czi", "Exp (1) 63x.czi"), ("Two (63x).czi", "Two (63x)(1).czi"), ("New.czi", "New(1).czi"), ("First.czi", "First (1).czi"))):
            os.makedirs(os.path.join(source, str(k)))
            for part, name in enumerate(names):
                write_czi(os.path.join(source, str(k), name), [(tile(10 * k + 3 * s + m + 1), {"S": s, "M": m, "X": 5000 * s + 20 * m}, 0) for s, m in at[3 * part:3 * part + 3]],
                          part=part, info="<Image><SizeS>2</SizeS><SizeM>3</SizeM></Image>", recording=bytes([k + 1]))
        first, held, renamed = os.path.join(source, "3", "First.czi"), os.path.join(self.tmp, "First.czi"), os.path.join(source, "2", "New(1).czi")
        os.rename(first, held)
        cfg = filled(self.tmp)
        cfg["sources"], cfg["tiff"]["threads"], cfg["undated"] = [source], 2, {"action": "convert"}
        with open(config, "w", encoding="utf8") as fh:
            yaml.safe_dump(cfg, fh)

        def run(steps="catalog,convert", *more):
            """(exit code, lines of the log, {name of an image: (its values, when the file was written)})"""
            out, shown = io.StringIO(), {}
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = cli.main(["--config", config, "--steps", steps, *more])
            for folder, folders, names in os.walk(cfg["output_root"]):
                folders.sort(reverse=True)                  # "First_1" is in the folder ..._First_1 of the earlier run and in ..._First: the earlier one is looked at
                for name in names:
                    if name.endswith(".ome.tif") and "_superseded" not in folder and name[:-len(".ome.tif")] not in shown:
                        path = os.path.join(folder, name)
                        shown[name[:-len(".ome.tif")]] = set(np.unique(tifffile.imread(path)).tolist()) - {0}, os.stat(path).st_mtime_ns
            return code, out.getvalue().splitlines(), shown
        names_alone = mock.patch("lmproc.czi_names._read_without_the_first", return_value="")
        with mock.patch.object(complete, "missing_parts", return_value=("", "")), without_the_earlier_rules(), names_alone, mock.patch.object(
                czi_planes, "wrongly_read", return_value=""):                             # 1.4.0
            code, lines, was = run()
        whole = {f"{name}__s{s:02d}_Scene_{s + 1}": {10 * k + 3 * s + m + 1 for m in range(3)} for s in (0, 1)
                 for k, name in ((0, "Exp"), (1, "Two_63x"), (2, "New"), (2, "New_1"), (3, "First"))}
        alone = {name for name in was if name not in whole}
        self.assertEqual((code, len(alone), {k: v for k, (v, _) in was.items() if k in whole}), (0, 6, {k: v for k, v in whole.items() if "First" not in k}), lines)
        for folder, _, names in os.walk(cfg["output_root"]):
            for path in (os.path.join(folder, name) for name in names if name.endswith(".conversion.json")):
                with open(path, encoding="utf8") as fh:
                    record = json.load(fh)
                record["versions"]["lmproc"] = "1.4.0"
                with open(path, "w", encoding="utf8") as fh:
                    json.dump(record, fh)
        self.assertTrue(all(len(was[name][0]) in (1, 2) and name.startswith(("Exp_1_63x__", "Two_63x_1__", "First_1__")) for name in alone), was)
        os.rename(held, first)
        for steps in "catalog,convert", "convert":                                        # by what Bio-Formats reads with a file, not by its name alone
            with names_alone:
                code, lines, now = run(steps, "--match", "Exp|Two")
            self.assertEqual((code, now, [x for x in lines if "NOT ACCEPTED AS DONE" in x]), (0, was, []), lines)
        os.rename(renamed, renamed.replace("(1)", " (1)"))
        lines = run("catalog")[1]                                                          # the image of the whole recording "First" is not made yet: keep those that are there
        for what, those in (("The image of the whole recording is there now, under the name of its first file. Use that one, and delete these", ("Exp_1_63x__", "Two_63x_1__")),
                            ("there is no new image yet (not converted by this run, failed or refused), and it can be another recording whose file has the same name: keep", ("First_1__",))):
            said = [x for x in lines if what in x]
            self.assertTrue(len(said) == 1 and all((f"/{name}" in said[0]) == name.startswith(those) for name in alone), lines)
        for n in range(3):
            code, lines, now = run()
            again = [x for x in lines if "NOT ACCEPTED AS DONE" in x]
            self.assertEqual((code, len(again)), (1, 0 if n else 2))                         # 1: two files are refused
            self.assertTrue(all("/New_1__" in x and "New(1).czi; converted again" in x for x in again), again)        # the image of the file that has another name now
            self.assertEqual({k: v for k, v in now.items() if k in was and "New_1" not in k}, {k: v for k, v in was.items() if "New_1" not in k})
            self.assertEqual({k: v for k, (v, _) in now.items() if k not in alone}, whole)
            said = [x for x in lines if "were made by an earlier run without a file of their recording that is there now" in x]
            self.assertTrue(len(said) == 1 and "6 image(s) of .czi files" in said[0] and "is there now, under the name of its first file" in said[0] and all(f"/{name}" in said[0] for name in alone), lines)
            self.assertFalse([x for x in lines if x not in said and "] OK   " not in x and any(f"/{name}" in x for name in alone)
                              and "Bio-Formats puts 2 files together into one image" not in x           # the second decoder: of every divided recording
                              and "hold exactly the same pixels" not in x])                             # known issue 275: First and First_1 are one recording
            self.assertIn(f"convert: ok {0 if n else 6}, failed 0, already done {12 if n else 6}", "\n".join(lines))
        with open(os.path.join(cfg["work_dir"], "catalog_files.csv"), encoding="utf-8-sig") as fh:
            why = {row["name"]: row["reason"] for row in csv.DictReader(fh) if row["file_class"] == "unreadable"}
        self.assertEqual(sorted(why), ["Exp (1) 63x.czi", "Two (63x)(1).czi"])
        for name, begin in ("Exp (1) 63x.czi", "Exp"), ("Two (63x)(1).czi", "Two (63x)"):
            self.assertIn(f"Bio-Formats reads this file without {begin}.czi, the first file of the same recording. The image of {begin}.czi holds this part, too.", why[name])

    def test_the_tables_say_that_a_channel_is_moved(self):
        """A channel that is drawn two pixels beside the other is no plain "ok": the log, the record, the table and the methods text say so."""
        cfg, config = filled(self.tmp), os.path.join(self.tmp, "pipeline.yaml")
        cfg["sources"], cfg["tiff"]["threads"], cfg["undated"] = [os.path.join(self.tmp, "src")], 2, {"action": "convert"}
        os.makedirs(cfg["sources"][0])
        for name, by in ("good.czi", 0), ("moved.czi", 2):
            write_czi(os.path.join(cfg["sources"][0], name), [(tile(10 * c + m + 1), {"C": c, "M": m, "X": by * c + 20 * m}, 0) for c in (0, 1) for m in (0, 1)])
        with open(config, "w", encoding="utf8") as fh:
            yaml.safe_dump(cfg, fh)
        said = "channel 2 lies 2 pixels too far to the left (counted from 1)"
        for steps in "catalog,convert,report", "convert,report":
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                self.assertEqual(cli.main(["--config", config, "--steps", steps]), 0, out.getvalue())
            lines = [x for x in out.getvalue().splitlines() if said in x]
            self.assertEqual([("WARNING" in x, "moved.czi" in x, "the microscope saved" in x) for x in lines], [(True, True, False)], out.getvalue())
            reports = os.path.join(cfg["work_dir"], "reports")
            with open(os.path.join(reports, "conversion_log.csv"), encoding="utf-8-sig") as fh:
                notes = {row["image"].split("__")[0]: (row["status"], said in row["source_check_note"]) for row in csv.DictReader(fh)}
            self.assertEqual(notes, {"good": ("ok", False), "moved": ("ok", True)})
            with open(os.path.join(reports, "METHODS_batch_conversion.md"), encoding="utf8") as fh:
                self.assertIn("TODO: 1 of the 2 verified OME-TIFFs come from `.czi` files with a mosaic whose tiles do not begin at the same place", fh.read())
            for folder, _, names in os.walk(cfg["output_root"]):
                for name in names:
                    if name.endswith(".conversion.json"):
                        with open(os.path.join(folder, name), encoding="utf8") as fh:
                            record = json.load(fh)
                        self.assertEqual(said in record["source_check"].get("warning", ""), "moved" in name and steps.startswith("catalog"), name)
                        record["source_check"]["warning"] = ""                   # as in the record of an earlier version, which the second run keeps
                        with open(os.path.join(folder, name), "w", encoding="utf8") as fh:
                            json.dump(record, fh)

    def test_what_report_says_of_the_files_of_a_divided_recording(self):
        """1.4.0 looked at one file only: its "complete" is not taken for the image of the whole recording. An image of this version keeps its check when a file is damaged later."""
        source, config = os.path.join(self.tmp, "src"), os.path.join(self.tmp, "pipeline.yaml")
        os.makedirs(source)
        first, later = os.path.join(source, "Exp.czi"), os.path.join(source, "Exp (1).czi")
        for part, path in enumerate((first, later)):
            write_czi(path, [(tile(3 * part + t + 1, 100, 120), {"T": 3 * part + t}, 0) for t in range(3)], part=part, front=1,
                      info="<Image><SizeS>1</SizeS><SizeT>6</SizeT><SizeM>1</SizeM></Image>")
        cfg = filled(self.tmp)
        cfg["sources"], cfg["tiff"]["threads"], cfg["undated"] = [source], 2, {"action": "convert"}
        with open(config, "w", encoding="utf8") as fh:
            yaml.safe_dump(cfg, fh)

        def run(steps):
            """(exit code, status, outcome, note) of the image Exp; Bio-Formats gives the same image for the second file"""
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out):
                code = cli.main(["--config", config, "--steps", steps])
            with open(os.path.join(cfg["work_dir"], "reports", "conversion_log.csv"), encoding="utf-8-sig") as fh:
                row, = (x for x in csv.DictReader(fh) if x["image"] == "Exp")
            with open(os.path.join(cfg["work_dir"], "reports", "summary.json"), encoding="utf8") as fh:
                self.assertTrue(json.load(fh)["source_check_of_series_converted_ok"][row["source_check"].replace(" ", "_")])
            return code, row["status"], row["source_check"], row["source_check_note"]

        def record(version, **check):
            """The records name this version, and what it found in the source file."""
            for path in (os.path.join(d, n) for d, _, names in os.walk(cfg["output_root"]) for n in names if n.endswith(".conversion.json")):
                with open(path, encoding="utf8") as fh:
                    rec = json.load(fh)
                rec["versions"]["lmproc"] = version
                rec["source_check"].update(check)
                with open(path, "w", encoding="utf8") as fh:
                    json.dump(rec, fh)
        new = run("catalog,convert,report")
        self.assertEqual(new, (0, "ok", "complete", ""))
        size = os.path.getsize(later)
        os.truncate(later, size - 9000)                                                  # damaged after the conversion: the image is whole
        self.assertEqual(run("report"), new)
        record("1.4.0")
        for there in True, False:
            got = run("report")
            self.assertEqual(got[:3], (0, "ok", "not checked"))
            self.assertIn("version 1.4.0 or earlier made this image of 2 files and did not look at each of them", got[3])
            if there:
                os.remove(later)
        record("1.4.0", outcome="ends in zeros", warning="the last 9,000 bytes")          # what it found is said
        self.assertEqual(run("report"), (0, "ok", "ends in zeros", "the last 9,000 bytes"))

    def test_the_note_on_moved_channels_is_added(self):
        moved = f"{MOVED}, and more"
        one, two = ({"versions": {"lmproc": "1.4.0"}, "source_used_files_sha256": dict.fromkeys(names, "0"), "source_check": {"outcome": "complete", "warning": ""}}
                    for names in (["Exp.czi"], ["Exp.czi", "Exp (1).czi"]))
        self.assertEqual(report.source_check_of(one, {"outcome": "complete", "warning": moved}), {"outcome": "complete", "warning": moved})
        self.assertEqual(report.source_check_of(one, {"warning": float("nan")}), one["source_check"])
        got = report.source_check_of(two, {"outcome": "complete", "warning": moved})
        self.assertEqual(got["outcome"], "not checked")
        self.assertRegex(got["warning"], f"^version 1.4.0 or earlier made this image of 2 files .*source_checks.csv[.] {re.escape(moved)}$")
        two["source_check"]["warning"] = "one more point"
        self.assertRegex(report.source_check_of(two, {})["warning"], "^version 1.4.0 or earlier .*source_checks.csv[.] one more point$")
        self.assertEqual(report.source_check_of({**two, "versions": {"lmproc": __version__}}, {}), two["source_check"])


class Rules(unittest.TestCase):
    """What the files above do not show, without Bio-Formats."""
    def said(self, *blocks, core=((20, 24, 2, 1),), release="8.0.0", larger=False, way=0):
        """blocks: (type of pixels, {axis: number}, the plane of image 0 that Bio-Formats gives it to, or None); larger: they are stored larger than they are; way: compression"""
        listed = {("a", k): (False, {**{a: (v, 1) for a, v in at.items()}, "X": (0, 20), "Y": (0, 24)}, kind, larger, way, core[0][:2] if larger else (20, 24)) for k, (kind, at, _) in enumerate(blocks)}
        given = [czi_planes.GIVEN("a", k, 0, p, 0, 0, 0, 20, 24) for k, (_, _, p) in enumerate(blocks) if p is not None]
        return czi_planes.compare(listed, given, list(core), False, 0, release)

    def test_compare(self):
        self.assertEqual(self.said((1, {"C": 0}, 0), (1, {"C": 1}, 1)), "")
        self.assertIn("reach to 20 x 24 only", self.said((1, {"C": 0}, 0), core=((40, 48, 1, 1),)))
        self.assertEqual(self.said((1, {"C": 0}, 0), core=((40, 48, 1, 1),), larger=True), "")         # as an image of a PALM microscope
        self.assertIn("several types", self.said((1, {"C": 0}, 0), (12, {"C": 1}, 1)))
        self.assertIn("1 of 2 blocks are not in its images", self.said((1, {"C": 0}, 0), (1, {"C": 1}, None)))
        self.assertIn("1 of 2 blocks are not in its images", self.said((1, {"C": 0}, 0), (1, {"C": 1}, 2)))
        self.assertIn("their rows are mirrored", self.said((1, {"C": 0}, 0), core=((40, 24, 1, 1),), way=czi_planes.CAMERA))
        self.assertEqual(self.said((1, {"C": 0}, 0), way=czi_planes.CAMERA), "")
        self.assertIn("one place", self.said((1, {"C": 0}, 0), (1, {"C": 1}, 0)))

    def test_nothing_is_known(self):
        """Another release of Bio-Formats without these fields, or a file without a list: no file is refused for that."""
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.czi")
            write_czi(path, [(tile(1), {}, 0)])
            with mock.patch.object(czi_planes, "places", side_effect=AttributeError("planes")):
                self.assertEqual(czi_planes.wrongly_read(None, [path]), "")
            with open(path, "wb") as f:
                f.write(b"ZISRAWFILE")
            self.assertEqual(czi_planes.wrongly_read(None, [path]), "")


if __name__ == "__main__":
    unittest.main()
