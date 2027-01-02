#!/usr/bin/env python3
"""Tests of lmproc/oir_pixel_size.py: small .oir files that this script writes itself (no Java, no network, no microscope file).

Usage:   PYTHONPATH=<ImProc> python -m unittest test_oir_pixel_size     (in this folder)
The entries are named and ordered as in the public files; the values are made up.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import builtins
import json
import os
import struct
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lmproc import oir_pixel_size as so

XML = '<?xml version="1.0" encoding="ASCII"?>\n'
SPACES = " ".join(f'xmlns:{p}="http://www.olympus.co.jp/hpf/model/{p}"' for p in (
    "lsmimage", "commonimage", "commonphase", "commonparam", "lsmparam", "roi", "marker", "base", "lsmframe", "commonframe"))
UM = ("MICRO_METER",) * 3


def tag(name, inside="", **attributes):
    return f"<{name}{''.join(f' {k}={chr(34)}{v}{chr(34)}' for k, v in attributes.items())}>{inside}</{name}>"


def xyz(prefix, v):
    return "".join(tag(f"{prefix}:{ax}", x) for ax, x in zip("xyz", v) if x is not None)


def channel(k, size, unit):
    return tag("commonphase:channel", tag("commonphase:name", f"CH{k}")
               + (tag("commonphase:length", xyz("commonparam", size)) if size else "")
               + (tag("commonphase:pixelUnit", xyz("commonphase", unit)) if unit else ""), id=f"id-{k}", order=k + 1)


def axis(name, n, step, **attributes):
    outer = "commonparam:axis" if attributes else "commonimage:axis"
    return tag(outer, tag("commonparam:axis", name) + tag("commonparam:startPosition", 100) + tag("commonparam:endPosition", 100 + step * (n - 1))
               + tag("commonparam:step", step) + tag("commonparam:maxSize", n), **attributes)


def settings(image=((0.2, 0.2, 0.5),), scan=None, unit=UM, shape=(64, 48), axes=(("ZSTACK", 3, 0.5),), scan_axes=None, region="", factor=1.0):
    """The text of the settings. image, scan: the sizes (x, y, z) of the channels in imageInfo and acquisition; shape: (width, height) of the
    image; axes, scan_axes: [(name, planes, step)]; region: a <roi:regionInfo>; factor: the calibration of X. The scan has 64 x 48 pixels."""
    scan = image if scan is None else scan

    def phase(prefix, sizes, u):
        return tag(f"{prefix}:phase", tag("commonphase:group", "".join(channel(k, v, u) for k, v in enumerate(sizes))))
    info = tag("commonimage:imageInfo", phase("commonimage", image, unit) + "".join(axis(*a) for a in axes) + tag("commonimage:region", region)
               + tag("commonimage:width", shape[0]) + tag("commonimage:height", shape[1]))
    # the phase of a lambda scan that was not made, with a channel that the image does not have and another size
    other = tag("lsmimage:backupPhase", tag("commonphase:group", channel(9, (7, 7, 7), UM)))
    imaging = "".join(axis(*a, enable="true", paramEnable="true") for a in (axes if scan_axes is None else scan_axes))
    imaging += axis("ZSTACK", 21, 1.0, enable="true", paramEnable="false") + axis("TIMELAPSE", 48, 0, enable="false")               # not in use
    calibration = tag("commonimage:pixelCalibration", xyz("commonparam", (1.0, 1.0, 1.0)))
    calibration += tag("commonimage:userPixelCalibration", xyz("commonparam", (factor, 1.0, 1.0)))
    scanners = "".join(tag("lsmimage:scannerSettings", tag("commonparam:imageSize", tag("commonparam:width", w) + tag("commonparam:height", h)),
                           type=t) for t, (w, h) in (("Resonant", (512, 512)), ("Galvano", (64, 48))))
    acquisition = tag("commonimage:acquisition", other + tag("commonimage:microscopeConfiguration", calibration)
                      + tag("commonimage:imagingParam", imaging) + phase("commonimage", scan, unit)
                      + tag("lsmimage:configuration", tag("lsmimage:scannerType", "Galvano")) + scanners)
    return f"{XML}<lsmimage:imageProperties {SPACES}>{info}{acquisition}</lsmimage:imageProperties>"


def write(path, *texts, pixels=(b"\1\0" * 64 * 48,), closed=True, shape=(64, 48)):
    """An .oir with the text of a frame, blocks of pixels and, behind them, one block of settings for each text."""
    def block(xml):
        xml = xml.encode("ascii")
        return struct.pack("<II", 40 + len(xml), 0) + struct.pack("<10I", 1, 2, 1, 4, 3400, 1, 1, 1, 1, len(xml)) + xml
    numbers = "".join(tag(f"base:{k}", v) for k, v in (("width", shape[0]), ("height", shape[1]), ("depth", 2), ("bitCounts", 16)))
    frame = block(f"{XML}<lsmframe:frameProperties {SPACES}>{tag('commonframe:imageDefinition', numbers)}</lsmframe:frameProperties>")
    parts = [frame[:4] + struct.pack("<I", 1) + frame[8:]]
    for k, data in enumerate(pixels):
        uid = b"z001_0_1_id-0_%d" % k
        parts += [struct.pack("<IIIII", len(uid) + 12, 3, 0, len(data), len(uid)) + uid, struct.pack("<II", len(data), 4) + data]
    parts += [block(t) for t in texts]
    places, at = [], 96
    for p in parts:
        places.append(at)
        at += len(p)
    index = b"\xff" * 4 + struct.pack(f"<{len(places)}Q", *places) if closed else b""
    ends = struct.pack("<QQQ", at + len(index), at, len(places)) if closed else b"\xff" * 24
    with open(path, "wb") as fh:
        fh.write(b"OLYMPUSRAWFORMAT" + struct.pack("<4I", 12, 0, 1, 2) + ends + struct.pack("<QQ", 1, 0) + b"FLUOVIEW" + struct.pack("<II", 3, 2)
                 + b"\xff" * 8 + b"".join(parts) + index)


class StatedOir(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "a.oir")

    def read(self, *texts, size=(64, 48, 3), **kw):
        if texts:
            write(self.path, *texts, **kw)
        got = so.oir(self.path, [dict(zip(("size_x", "size_y", "size_z"), size))])
        self.assertEqual(len(got), 1)
        self.assertEqual(set(got[0]) - {"x_um", "y_um", "z_um"}, {"source", "convention", "not_checked", "no_length"})
        self.assertLessEqual(got[0]["no_length"].items(), got[0]["not_checked"].items())
        self.none = "".join(got[0]["no_length"])
        json.dumps(got)                                                            # the catalogue keeps it as JSON
        for ax in "xyz":                                                           # every axis has a size or a reason, not both
            self.assertNotEqual(f"{ax}_um" in got[0], ax in got[0]["not_checked"])
        return [got[0].get(f"{ax}_um") for ax in "xyz"], got[0]["not_checked"]

    def refused(self, axes, words, got):
        self.assertEqual("".join(ax for ax, v in zip("xyz", got[0]) if v is None), axes)
        for ax in axes:
            self.assertIn(words, got[1][ax])

    def test_scan(self):
        self.assertEqual(self.read(settings(image=((0.2, 0.3, 0.5),) * 2)), ([0.2, 0.3, 0.5], {}))

    def test_region_of_the_scan(self):
        rectangle = tag("roi:regionInfo", tag("marker:coordinates", x=5, y=7, width=20, height=30))
        text = settings(shape=(20, 30), region=rectangle)
        self.assertEqual(self.read(text, size=(20, 30, 3)), ([0.2, 0.2, 0.5], {}))
        self.refused("xy", "20 x 31 pixels", self.read(text, size=(20, 31, 3)))

    def test_image_that_is_not_the_scan(self):
        self.refused("xy", "not those of the scan", self.read(settings(), size=(32, 24, 3)))                # pixels put together, or an XZ scan
        text = settings(image=((0.4, 0.4, 0.5),), scan=((0.2, 0.2, 0.5),))                                   # the image has a size of its own
        self.assertEqual(self.read(text, size=(32, 24, 3))[0], [0.4, 0.4, 0.5])

    def test_line_scan(self):
        line = tag("roi:regionInfo", tag("marker:coordinates", x1=1, y1=2, x2=40, y2=30))
        self.refused("xy", "line scan", self.read(settings(region=line)))
        self.assertEqual(self.none, "y")

    def test_rows_that_can_be_times_or_planes(self):
        for name in ("TIMELAPSE", "ZSTACK"):
            with self.subTest(name):
                got = self.read(settings(axes=((name, 48, 0.5),)), size=(64, 48, 1))
                self.assertEqual(got[0], [0.2, None, None])
                self.assertIn("as the image has rows", got[1]["y"])

    def test_units(self):
        self.assertEqual(self.read(settings(image=((200, 200, 500),), unit=("NANO_METER",) * 3))[0], [200 * 1e-3, 200 * 1e-3, 0.5 * 1e-3])
        self.refused("y", "MILLI_SECOND", self.read(settings(unit=("MICRO_METER", "MILLI_SECOND", "MICRO_METER"))))
        self.assertEqual(self.none, "y")
        self.refused("xyz", "not stated", self.read(settings(unit=())))

    def test_no_size_or_several(self):
        self.refused("xy", "not the same one", self.read(settings(image=((0.2, 0.2, 0.5), (0.4, 0.4, 0.5)))))
        self.refused("xyz", "states no size", self.read(settings(image=(None,))))
        self.refused("xyz", "states no size", self.read(settings(image=())))
        self.refused("x", "states no size", self.read(settings(image=((0, 0.2, 0.5),))))
        self.refused("x", "states no size", self.read(settings(image=(("nan", 0.2, 0.5),))))
        self.assertEqual(self.read(settings(scan=())), ([0.2, 0.2, 0.5], {}))                               # the settings of the scan state none

    def test_z(self):
        self.assertEqual(self.read(settings(axes=(("ZSTACK", 3, -0.5),)))[0][2], 0.5)                       # a stack from top to bottom
        self.assertEqual(self.read(settings(image=((0.2, 0.2, 0.7),)))[0][2], 0.5)                          # the step, not the z of the length
        self.refused("z", "one Z plane", self.read(settings(), size=(64, 48, 1)))
        self.refused("z", "no step", self.read(settings(axes=())))
        self.refused("z", "no step", self.read(settings(axes=(("ZSTACK", 3, 0),))))
        self.refused("z", "more than one", self.read(settings(axes=(("ZSTACK", 3, 0.5), ("ZSTACK", 3, 0.6)))))
        every_second = settings(axes=(("ZSTACK", 3, 1.0),), scan_axes=(("ZSTACK", 6, 0.5),))                 # the image, not the scan, counts
        self.assertEqual(self.read(every_second)[0][2], 1.0)
        self.assertEqual(self.read(settings(axes=(), scan_axes=(("ZSTACK", 3, 0.5),)))[0][2], 0.5)          # as in the first text of a file

    def test_calibration_factor(self):
        self.refused("x", "calibration factor", self.read(settings(factor=1.02)))

    def test_the_last_settings_count(self):
        old = settings(image=((0.9, 0.9, 0.5),))
        self.assertEqual(self.read(old, settings())[0], [0.2, 0.2, 0.5])
        self.assertEqual(self.read(old, settings(), closed=False)[0], [0.2, 0.2, 0.5])                      # a recording that broke off

    def test_the_first_settings_state_another_size(self):
        """Bio-Formats takes the first settings. Where the last ones cannot be compared, two different sizes in the file still give no scale bar."""
        info = dict(size_x=32, size_y=24, size_z=3, physical_size_x_um=0.9, physical_size_y_um=0.2, physical_size_z_um=0.5)
        write(self.path, settings(image=((0.9, 0.2, 0.5),)), settings())
        said = so.oir(self.path, [info])[0]
        self.assertEqual(set(said["no_length"]), {"x"})
        self.assertIn("not those of the scan or of a region of it", said["no_length"]["x"])
        self.assertIn("the first settings in the file state another size (0.9 um) than the last ones (0.2 um)", said["no_length"]["x"])
        self.assertEqual(set(said["not_checked"]), set("xy"))
        self.assertEqual(so.oir(self.path, [{**info, "physical_size_x_um": 0.2}])[0]["no_length"], {})

    def test_a_rest_of_zeros_is_not_walked_through(self):
        write(self.path, settings(), closed=False)
        with open(self.path, "r+b") as fh:
            fh.truncate(os.path.getsize(self.path) + 10 ** 6)                      # a sparse file: only zeros behind the settings
        real, n = struct.unpack, [0]
        with mock.patch.object(so.struct, "unpack", side_effect=lambda *a: (n.__setitem__(0, n[0] + 1), real(*a))[1]):
            self.assertEqual(self.read()[0], [0.2, 0.2, 0.5])
        self.assertLess(n[0], 20)

    def test_a_wrong_length_reads_no_more_than_the_limit(self):
        write(self.path, settings(), closed=False)
        with open(self.path, "r+b") as fh:                                         # the block of the settings says that it is of 4 GB
            whole = fh.read()
            fh.seek(whole.rindex(b"<?xml") - 48)
            fh.write(struct.pack("<I", 0xFFFFFFF0))
            fh.truncate(len(whole) + 10 ** 6)
        with mock.patch.object(so, "LARGEST", len(whole)), mock.patch.object(so.re, "findall", wraps=so.re.findall) as seen:
            self.assertEqual(self.read()[0], [0.2, 0.2, 0.5])
        self.assertLessEqual(max(len(c.args[1]) for c in seen.call_args_list), len(whole))

    def test_damaged_files(self):
        write(self.path, settings())
        with open(self.path, "rb") as fh:
            whole = fh.read()
        index = struct.unpack_from("<Q", whole, 40)[0]
        cases = {"begin": b"", "begin as": b"II*\0" * 100, "no settings": whole[:-(len(whole) - index) - 900],
                 "no imageInfo": whole.replace(b"imageInfo", b"imageInfx"),
                 "ParseError": whole.replace(b"</commonimage:imageInfo>", b"</commonimage:imageInfx>")}
        for words, data in cases.items():
            with self.subTest(words), open(self.path, "wb") as fh:
                fh.write(data)
                fh.flush()
                self.refused("xyz", words, self.read())
        for data in (whole[:40] + struct.pack("<Q", index - 3) + whole[48:], whole[:index + 4] + b"\x7f" * 40, whole[:index]):       # a wrong index
            with open(self.path, "wb") as fh:
                fh.write(data)
            self.assertEqual(self.read()[0], [0.2, 0.2, 0.5])

    def test_it_never_raises(self):
        info = dict(size_x=64, size_y=48, size_z=3)
        self.assertIn("FileNotFoundError", so.oir(self.path, [info])[0]["not_checked"]["x"])
        write(self.path, settings())
        self.assertEqual(so.oir(self.path, []), [])
        self.assertEqual(len(so.oir(self.path, [info, info])), 2)
        self.assertEqual(set(so.oir(self.path, [{}])[0]["not_checked"]), set("xyz"))

    def test_it_reads_no_pixels(self):
        n = [0]
        real = builtins.open

        def counting(*a, **kw):
            f = real(*a, **{**kw, "buffering": 0})
            box = mock.MagicMock(wraps=f)
            box.__enter__.return_value = box
            box.read.side_effect = lambda k=-1: (lambda b: (n.__setitem__(0, n[0] + len(b)), b)[1])(f.read(k))
            self.addCleanup(f.close)
            return box
        for closed in (True, False):
            text = settings()
            write(self.path, text, pixels=[bytes(10 ** 6)] * 5, closed=closed)
            n[0] = 0
            with mock.patch("builtins.open", counting):
                got = so.oir(self.path, [dict(size_x=64, size_y=48, size_z=3)])[0]
            self.assertEqual(got["x_um"], 0.2)
            self.assertLess(n[0], len(text) + 1000)

    def test_with_the_comparison_of_improc(self):
        from lmproc.verify import check_pixel_size
        write(self.path, settings())
        info = dict(size_x=64, size_y=48, size_z=3, physical_size_x_um=0.2, physical_size_y_um=0.2, physical_size_z_um=0.5)
        said = so.oir(self.path, [info])[0]
        self.assertEqual(check_pixel_size(info, said, ".oir", 1e-9)["outcome"], "ok")
        self.assertEqual(check_pixel_size({**info, "physical_size_x_um": 0.4}, said, ".oir", 1e-9)["outcome"], "mismatch")
        said = so.oir(self.path, [{**info, "size_x": 32, "size_z": 1}])[0]
        self.assertEqual(check_pixel_size(info, said, ".oir", 1e-9)["outcome"], "not_checked")


if __name__ == "__main__":
    unittest.main()
