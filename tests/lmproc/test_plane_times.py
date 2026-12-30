# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""lmproc/plane_times.py: the times of the planes of an .oir, the time between two time points, and the exposure times of a .czi. For .oif and .oib see also the tests with
Bio-Formats in test_oif_pixel_size.py.

Run:     PYTHONPATH=<ImProc> python -m unittest test_plane_times     (in this folder, lmproc environment)
Credit:  Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import datetime as dt
import io
import json
import os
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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lmproc import bf, cli, plane_times, verify_cli                                # noqa: E402
from lmproc import convert as cv                                                   # noqa: E402
from lmproc.convert import other_times_in_file                                     # noqa: E402
from lmproc.czi_names import phases, read_heads                                    # noqa: E402
from lmproc.plane_times import another_interval, czi_exposures, interval, oir_times, seconds, times_in  # noqa: E402
from test_cli_strict import filled                                                 # noqa: E402
from test_czi_names import picture, write_czi                                      # noqa: E402
from test_lsm_pixel_size import settings, write_lsm                                # noqa: E402


def given_by(release_8, release_9):
    """What the Bio-Formats of these tests gives as the exposure time of a .czi that is stated in milliseconds: 8.0.0 gives the number as seconds, 9.0.0 the right unit.
    What ImProc writes is the same with both, because it takes the time from another place of the file."""
    return release_8 if bf.bf_version()["bioformats"].startswith("8.") else release_9


class Interval(unittest.TestCase):
    def test_equal_intervals(self):
        self.assertEqual(interval([0.0, 0.13024, 0.26048, 0.39072])[0], 0.13024)
        self.assertEqual(interval([5.0, 7.0])[0], 2.0)
        self.assertEqual(interval([0.0, 10.0, 20.5, 30.0])[0], 10.0)                              # within a tenth

    def test_none(self):
        for times, why in (([], "one time point"), ([0.0], "one time point"), ([None, 1.0], "no times"), ([0.0, 0.0, 0.0], "not at equal"),
                           ([0.0, 1.0, 5.0], "not at equal"), ([0.0, 1.2, 2.0], "not at equal"), ([3.0, 2.0, 1.0], "not at equal")):
            got = interval(times)
            self.assertIsNone(got[0])
            self.assertIn(why, got[1])


class Lif(unittest.TestCase):
    """What Bio-Formats gives for a .lif: a time that was set (known issue 567), and for every tile of a tile scan the date and the times of the first (566)."""
    @classmethod
    def setUpClass(cls):
        bf.start_jvm("2g")

    def source(self, dates, times, z=1, c=1, t=1, step=None):
        """The OME metadata of len(dates) images of one name, each with the date and the times of the planes that were given."""
        from java.lang import Double
        from loci.formats import MetadataTools
        from ome.units import UNITS
        from ome.units.quantity import Time
        from ome.xml.model.primitives import Timestamp
        m = MetadataTools.createOMEXMLMetadata()
        for s, date in enumerate(dates):
            m.setImageID(f"Image:{s}", s)
            m.setImageName("Scan", s)
            m.setImageAcquisitionDate(Timestamp(date), s)
            m.setPixelsID(f"Pixels:{s}", s)
            if step:
                m.setPixelsTimeIncrement(Time(Double(step), UNITS.SECOND), s)
            for p, at in enumerate(times):
                m.setPlaneDeltaT(Time(Double(at), UNITS.SECOND), s, p)
        reader = mock.Mock(getSizeT=lambda: t, getIndex=lambda k, i, j: k + z * (i + c * j))
        return mock.Mock(path="a.lif", series_count=len(dates), meta=m, reader=reader, times_corrected={}, _lif_series_name_keys=None,
                         series_info=lambda s: {"name": "Scan"})

    def correct(self, src, *images):
        lif = mock.MagicMock(images=images)
        lif.__enter__.return_value = lif
        with mock.patch("lmproc.verify._open_lif", return_value=lif):
            out = plane_times.correct_times(src)
        n = src.series_count
        return out, [str(src.meta.getImageAcquisitionDate(s)) for s in range(n)], [plane_times._plane_times(src.meta, s) for s in range(n)]

    def scan(self, stamps, dims="MCZYX", shape=(2, 2, 3, 8, 8)):
        return mock.Mock(path="Scan", dims=tuple(dims), shape=shape, timestamps=stamps, uuid="")

    def stamps(self, *seconds_):
        return np.array([np.datetime64("2030-01-01T23:59:50.200") + np.timedelta64(round(1000 * x), "ms") for x in seconds_])

    def test_the_time_between_time_points(self):
        for times, step in (([0.0, 5.181, 10.377], 5.1885), ([0.0, 5.0, 60.0], None), ([0.0, 5.0, 10.0], 5.0)):
            with self.subTest(times=times):
                src = self.source(["2030-01-01T12:00:00"], times, t=3, step=5.0)
                out = self.correct(src)[0]
                self.assertEqual((seconds(src.meta.getPixelsTimeIncrement(0)), bool(out)), (step, step != 5.0))

    def test_each_tile_has_its_own_times(self):
        first = "2030-01-01T23:59:50"
        stamps = self.stamps(0, 1, 2, 3, 4, 5, 10, 11, 12.5, 13, 14, 15)
        given = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]
        out, dates, times = self.correct(self.source([first] * 2, given, z=3, c=2), self.scan(stamps))
        self.assertEqual((dates, times), ([first, "2030-01-02T00:00:00"], [given, [0.0, 1.0, 2.5, 3.0, 4.0, 5.0]]))
        self.assertEqual(list(out), [1])
        self.assertIn(f"{first} -> 2030-01-02T00:00:00", out[1]["Image.AcquisitionDate(corrected)"])
        swapped = stamps.reshape(2, 2, 3).transpose(0, 2, 1).ravel()                                   # the channel is the fastest axis of the file
        self.assertEqual(self.correct(self.source([first] * 2, given, z=3, c=2), self.scan(swapped, "MZCYX", (2, 3, 2, 8, 8)))[1:], (dates, times))

    def test_what_does_not_fit_stays_and_is_said(self):
        first = "2030-01-01T23:59:50"
        stamps = self.stamps(0, 1, 10, 11)
        for why, given, scan in (("another time of the first tile", [0.0, 3.0], self.scan(stamps, "MCYX", (2, 2, 8, 8))),
                                 ("one time stamp too few", [0.0, 1.0], self.scan(stamps[:3], "MCYX", (2, 2, 8, 8))),
                                 ("no time stamps", [0.0, 1.0], self.scan(None, "MCYX", (2, 2, 8, 8))),
                                 ("another date", [0.0, 1.0], self.scan(stamps + np.timedelta64(1, "h"), "MCYX", (2, 2, 8, 8)))):
            with self.subTest(why):
                out, dates, times = self.correct(self.source([first] * 2, given, c=2), scan)
                self.assertEqual((dates, times, list(out), list(out[1])), ([first] * 2, [given] * 2, [1], ["Image.AcquisitionDate(of the first tile)"]))


class Same(unittest.TestCase):
    def test_no_number(self):
        nan, inf = float("nan"), float("inf")
        for a, b, last, right in ((nan, nan, 0.0, True), (nan, 1.0, 0.0, False), (1.0, nan, 5.0, False), (inf, inf, 0.0, True), (inf, 5.0, 0.0, False),
                                  (0.0, 0.0, 0.0, True), (0.2, 0.2000009, 1.0, True), (0.2, 0.2000009, 0.0, False), (-1.0, -1.0, -1.0, True)):
            self.assertEqual(plane_times.same(a, b, last), right, (a, b, last))


class Lsm(unittest.TestCase):
    """Small .lsm files whose settings hold a time between two stacks, read with Bio-Formats."""
    @classmethod
    def setUpClass(cls):
        bf.start_jvm("2g")

    def read(self, setting, **kw):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        track = (struct.pack("<III", 0x20000000, 0, 0) + struct.pack("<III", 0x40000000, 0, 0) + struct.pack("<IIIi", 0x40000006, 4, 4, 1)
                 + struct.pack("<IIId", 0x4000000B, 5, 8, setting) + struct.pack("<III", 0xFFFFFFFF, 0, 0) * 2)
        with bf.Source(write_lsm(os.path.join(tmp, "a.lsm"), info=settings((0.1, 0.1, 1.0), more=track), **kw)) as src:
            self.assertEqual(src.series_info(0)["size_t"], kw.get("t", 1))
            return (src.pixel_facts(0)["time_increment_s"], src.times_corrected.get(0, {}),
                    [seconds(src.meta.getPlaneDeltaT(0, p)) for p in range(src.meta.getPlaneCount(0))])

    def test_the_time_that_passed_and_not_the_one_that_was_set(self):
        got = self.read(20.0, t=4, scan=3, stamps=[100.0, 120.8, 141.7, 162.4])
        self.assertEqual(got[0], 20.8)
        self.assertIn("20 s -> 20.8 s", got[1]["Pixels.TimeIncrement(corrected)"])
        self.assertEqual(self.read(0.0, t=3, scan=3, stamps=[0.0, 2.0, 4.0])[0], 2.0)               # set: as fast as possible
        self.assertEqual(self.read(2.0, t=3, scan=3, stamps=[0.0, 2.0, 4.0])[:2], (2.0, {}))        # the same: nothing is changed

    def test_none(self):
        got = self.read(1.0)
        self.assertIsNone(got[0])
        self.assertIn("1 s: the image has one time point", got[1]["Pixels.TimeIncrement(removed)"])
        for stamps, why in ((None, "the planes have no times"), ([0.0, 2.0], "the planes have no times"), ([0.0, 2.0, 60.0], "not at equal intervals")):
            got = self.read(2.0, t=3, scan=3, stamps=stamps)                       # no times, one too few, and a pause
            self.assertIsNone(got[0])
            self.assertIn(why, got[1]["Pixels.TimeIncrement(removed)"])

    def test_the_date_is_that_of_the_file(self):
        """Bio-Formats 8.0.0 gives a date 5 hours later (known issue 164): an evening then belongs to the next day."""
        from unittest import mock

        from lmproc import lsm_pixel_size
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        when = dt.datetime(2030, 1, 5, 20, 30)
        days = struct.pack("<IIId", 0x10000036, 5, 8, (when - dt.datetime(1899, 12, 30)) / dt.timedelta(days=1))
        path = write_lsm(os.path.join(tmp, "a.lsm"), info=settings((0.1, 0.1, 1.0), more=days))
        with bf.Source(path) as src:
            now = src.series_info(0)["acquisition_date"]
            self.assertEqual(now, "2030-01-05T20:30:00")
            self.assertIn("2030-01-06T01:30:00 -> 2030-01-05T20:30:00", src.times_corrected[0]["Image.AcquisitionDate(corrected)"])
        for start in (None, 47488.0):                                         # no time in the file, or another one
            with mock.patch.object(lsm_pixel_size, "read_head", return_value={"start": start}), bf.Source(path) as src:
                self.assertEqual(src.series_info(0)["acquisition_date"], "2030-01-06T01:30:00")
                self.assertNotIn("Image.AcquisitionDate(corrected)", src.times_corrected.get(0, {}))

        def date(number):
            with open(path, "rb") as fh:
                held = fh.read()
            at = held.index(days[:12]) + 12
            with open(path, "wb") as fh:
                fh.write(held[:at] + struct.pack("<d", number) + held[at + 8:])
            with bf.Source(path) as src:
                return src.series_info(0)["acquisition_date"], "".join(src.times_corrected.get(0, {}))
        day = 47488.0
        for seconds, text in ((15 - 1e-6, "00:00:15"), (15 + 1e-6, "00:00:15"), (2.752, "00:00:02.752"), (86399.9999, "2030-01-06T00:00:00"), (0, "00:00:00")):
            with self.subTest(seconds):                                       # Bio-Formats cuts off the fraction: 14 s, and the day before
                self.assertEqual(date(day + seconds / 86400), (text if "T" in text else "2030-01-05T" + text, "Image.AcquisitionDate(corrected)"))
        for number in (float("inf"), 1e10, 1.4e9, 3e6):                       # no date: Bio-Formats gives 292278924-08-15T12:12:55 for the first
            with self.subTest(number):
                self.assertEqual(date(number), (None, "Image.AcquisitionDate(left out)"))
        self.assertEqual(date(float("nan"))[0], None)

        def late(was, ext=".lsm", now=now):
            return cv.lsm_date_was_late({"series_info": {"acquisition_date": was}}, {"path": "a" + ext, "acquisition_date": now})
        self.assertTrue(late("2030-01-06T01:30:00"))
        self.assertTrue(late("2030-01-06T01:30:00", ".LSM"))
        self.assertTrue(late("2030-01-06T01:30:00", ".lsm", float("nan")))      # the .lsm has no time of acquisition: any date is a wrong one
        for args in ("2030-01-05T20:30:00",), ("2030-01-06T02:30:00",), (None,), ("2030-01-06T01:30:00", ".czi"):
            self.assertFalse(late(*args), args)


START, GUID = dt.datetime(2030, 1, 1, 12, 0, 0, 211000, dt.timezone(dt.timedelta(hours=8))), "00000001-0000-4000-8000-000000000000"


def write_oir(path, times, scan=2000.0, z=1, dates=None, given=None, whole=None, step=0):
    """A time series of 24 x 20 pixels as small as Bio-Formats accepts it. times: when each time point began, in ms (None: the frame does not say
    it); each Z plane begins 0.5 s after the one before. scan: the time of one scan that the settings state (ms). dates: the times that the
    dates of the frames give; given: the numbers of the time points that have frames (all).
    step: the time between two time points that was set (s; 0: none), which Bio-Formats 9.0.0 takes in place of the time of one scan.
    whole: how many time points the image has (all); of the others half of each plane is there, as when the recording was stopped."""
    def text(xml, kind):
        xml = ('<?xml version="1.0" encoding="ASCII"?>\n' + xml).encode("ascii")
        return struct.pack("<II", 40 + len(xml), kind) + struct.pack("<10I", 1, 2, 1, 4, 3400, 1, 1, 1, 1, len(xml)) + xml

    def frame(name, at, date):
        return text(f'<lsmframe:frameProperties xmlns:lsmframe="a" xmlns:commonframe="b" xmlns:base="c" id="{name}_0_1"><commonframe:general>'
                    f'<base:name>{name}</base:name><base:creationDateTime>{(START + dt.timedelta(milliseconds=date)).isoformat("T", "milliseconds")}'
                    '</base:creationDateTime></commonframe:general><commonframe:imageDefinition><base:width>20</base:width><base:height>24'
                    '</base:height><base:depth>2</base:depth><base:bitCounts>16</base:bitCounts></commonframe:imageDefinition>'
                    f'<commonframe:channelImageDefinition channelId="{GUID}"/>'
                    + "".join(f"<commonframe:axisValue>\n  <commonframe:axisType>{a}</commonframe:axisType>\n  <commonframe:position>{v}"
                              "</commonframe:position>\n</commonframe:axisValue>" for a, v in (("ZSTACK", 4876.4), ("TIMELAPSE", at)) if v is not None)
                    + "</lsmframe:frameProperties>", 1)
    axes = "".join(f'<commonparam:axis enable="true" paramEnable="true"><commonparam:axis>{a}</commonparam:axis><commonparam:maxSize>{n}'
                   "</commonparam:maxSize><commonparam:startPosition>0</commonparam:startPosition><commonparam:endPosition>1</commonparam:endPosition>"
                   f"<commonparam:step>{step}</commonparam:step></commonparam:axis>" for a, n in (("ZSTACK", z), ("TIMELAPSE", whole or len(times))))
    parts = []
    for t, at in enumerate(times):
        for k in range(z):
            name, data = f"z{k + 1:03d}t{t + 1:03d}", np.full((12, 20), 100 * t + k + 1, "<u2").tobytes()          # two blocks for each plane
            if given is None or t in given:
                parts.append(frame(name, None if at is None else at + 500.0 * k, (at if dates is None else dates[t]) + 500.0 * k))
            for half in range(2 if t < (whole or len(times)) else 1):
                uid = f"{name}_0_1_{GUID}_{half}".encode("ascii")
                parts += [struct.pack("<IIIII", len(uid) + 12, 3, half * len(data), len(data), len(uid)) + uid, struct.pack("<II", len(data), 4) + data]
            if t < (whole or len(times)):
                parts.append(text("<end/>", 5))
    parts.append(text(
        '<lsmimage:imageProperties xmlns:lsmimage="a" xmlns:commonimage="b" xmlns:commonphase="c" xmlns:commonparam="d" xmlns:lsmparam="e">'
        "<commonimage:imageInfo><commonimage:width>20</commonimage:width><commonimage:height>24</commonimage:height><commonimage:phase>"
        f'<commonphase:channel id="{GUID}" order="1"><commonphase:name>CH1</commonphase:name></commonphase:channel></commonimage:phase>'
        f"</commonimage:imageInfo><lsmimage:acquisition><lsmimage:imagingParam>{axes}</lsmimage:imagingParam>"
        "<commonimage:configuration><lsmimage:scannerType>Galvano</lsmimage:scannerType></commonimage:configuration>"
        '<lsmimage:scannerSettings type="Galvano"><lsmimage:param><lsmparam:speed><commonparam:speedInformation><commonparam:seriesInterval>'
        f"{scan}</commonparam:seriesInterval></commonparam:speedInformation></lsmparam:speed></lsmimage:param></lsmimage:scannerSettings>"
        "</lsmimage:acquisition></lsmimage:imageProperties>", 0))
    at, places = 96, []
    for p in parts:
        places.append(at)
        at += len(p)
    index = b"\xff" * 4 + struct.pack(f"<{len(places)}Q", *places)
    with open(path, "wb") as fh:
        fh.write(b"OLYMPUSRAWFORMAT" + struct.pack("<4I", 12, 0, 1, 2) + struct.pack("<QQQ", at + len(index), at, len(places))
                 + struct.pack("<QQ", 1, 0) + b"FLUOVIEW" + struct.pack("<II", 3, 2) + b"\xff" * 8 + b"".join(parts) + index)
    return path


class Conversions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bf.start_jvm("2g")

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.source = os.path.join(self.tmp, "src")
        os.makedirs(self.source)

    def run_all(self, field, *more):
        """({name: its OME-TIFF}, {name: times}, the messages) after `catalog` and `convert` over self.source"""
        cfg, config, out = filled(self.tmp), os.path.join(self.tmp, "pipeline.yaml"), io.StringIO()
        cfg["sources"], cfg["tiff"]["threads"], cfg["undated"] = [self.source], 2, {"action": "convert"}
        with open(config, "w", encoding="utf8") as fh:
            yaml.safe_dump(cfg, fh)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main(["--config", config, "--steps", "catalog,convert", *more])
        self.assertEqual(code, 0, out.getvalue())
        files = {n[:-len(".ome.tif")]: os.path.join(d, n) for d, _, names in os.walk(cfg["output_root"]) for n in names
                 if n.endswith(".ome.tif") and "_superseded" not in d}
        times = {}
        for name, path in files.items():
            with tifffile.TiffFile(path) as tf:
                times[name] = list(times_in(tf.ome_metadata, field).values())
        return files, times, out.getvalue()

    def verify(self, name, path):
        """(exit code, messages) of `verify`; name: a file in self.source"""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return verify_cli.main(["--source", os.path.join(self.source, name), "--series", "0", "--ome-tiff", path, "--out",
                                    os.path.join(self.tmp, "verified")]), out.getvalue()

    def earlier_version(self, field, correction, wrong, right, *said, **row):
        """Whole runs over self.source. `convert` names the images of an earlier version, `verify` fails for them, and `convert --force` writes the right
        times. wrong: {name: times} of 1.4.0; right: those that change; said: parts of the warning; row: {name: the line of `verify`}"""
        ext = os.path.splitext(os.listdir(self.source)[0])[1]
        with mock.patch("lmproc.plane_times." + correction, return_value={}):
            self.assertEqual(self.run_all(field)[1], wrong)
        for more, corrected in (((), False), (("--force",), True), ((), True)):
            files, times, text = self.run_all(field, *more)
            self.assertEqual(times, {**wrong, **(right if corrected else {})})
            for part in said:
                self.assertEqual(part in text, not corrected, text)
            for name in wrong:
                code, text = self.verify(name + ext, files[name])
                self.assertEqual((code, row.get(name, "-- no such line") in text), (0, False) if corrected or name not in right else (1, True), text)


class OifAndOib(unittest.TestCase):
    """The time between two time points of an .oif or .oib of 1.4.0 or earlier (known issue 152) stayed in the OME-TIFF without a word."""
    def xml(self, step, times, unit="s"):
        planes = "".join(f'<Plane TheZ="0" TheC="0" TheT="{t}"' + (f' DeltaT="{x}"' if x is not None else "") + "/>" for t, x in enumerate(times))
        given = "" if step is None else f' TimeIncrement="{step}" TimeIncrementUnit="{unit}"'
        return f'<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06"><Image ID="Image:0"><Pixels ID="Pixels:0"{given}>{planes}</Pixels></Image></OME>'

    def test_the_time_that_an_earlier_version_wrote(self):
        for wrong, step, times, *unit in ((True, 2.5, [0.0, 2.0, 4.0, 6.0, 8.0]), (False, 2.0, [0.0, 2.0, 4.0, 6.0, 8.0]), (False, None, [0.0, 2.0]),
                                          (True, 1.0, [0.0]), (False, None, [0.0]), (True, 2.0, [0.0, 2.0, 9.0]), (True, 2.0, [None, None]),
                                          (False, 2000.0, [0.0, 2.0, 4.0], "ms"), (False, 3, [0.0, 1.0], "frames")):
            with self.subTest(step=step, times=times):
                self.assertEqual(another_interval(self.xml(step, times, *unit), len(times)), wrong)

    def test_verify_names_the_numbers_of_the_planes(self):
        """The planes of a reference scan had 0 s, 1 s, 2 s (known issue 152). They are taken out of the source, so a file that has them is named."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        path = os.path.join(folder, "a.ome.tif")
        tifffile.imwrite(path, np.zeros((2, 8, 8), "uint8"), description=self.xml(None, [0.0, 1.0]), metadata=None)
        src = mock.MagicMock(path="a.oib", times_corrected={0: {"Plane.DeltaT(removed)": "0 s, 1 s ..."}})
        src.reader.getZCTCoords, src.meta.getPlaneCount.return_value = lambda p: (0, 0, p), 2
        src.meta.getPlaneDeltaT.return_value = src.meta.getPlaneExposureTime.return_value = None
        row = ("DeltaT", "plane Z 0, C 0, T 0", None, 0.0, "not compared: ImProc has no time of the source for it")
        self.assertEqual(plane_times.other_times(path, src, 0), [row])
        src.times_corrected = {}                                                # no version took anything out: the file has more than the source
        self.assertEqual(plane_times.other_times(path, src, 0), [])

    def test_the_images_that_convert_names(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        path = os.path.join(folder, "a.ome.tif")
        for name, status, wrong in (("a.oib", "ok", True), ("a.OIF", "ok", True), ("a.lif", "ok", True), ("a.oib", "FAILED", False), ("a.lsm", "ok", False)):
            for step in (2.5, 2.0):
                tifffile.imwrite(path, np.zeros((5, 8, 8), "uint8"), description=self.xml(step, [0.0, 2.0, 4.0, 6.0, 8.0]), metadata=None)
                with mock.patch("lmproc.convert.recorded_conversion", return_value=(status, {"series_info": {"size_t": 5}})):
                    self.assertEqual(other_times_in_file(dict(path=os.path.join(folder, name), out_tif=path)), wrong and step == 2.5, name)

    def test_images_whose_source_file_is_gone_are_named_after_catalog_too(self):
        """The new catalogue does not hold them, so they were named after `--steps convert` alone, and after `--steps catalog,convert` no line had them."""
        out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, out, ignore_errors=True)
        tif, meta = os.path.join(out, "2030_01_01_Xx_a", "tif"), os.path.join(out, "2030_01_01_Xx_a", "meta")
        os.makedirs(tif), os.makedirs(meta)
        for base, source, step, times, more in (
                ("wrong", "/gone/w.oib", 2.5, [0.0, 2.0, 4.0], {}), ("one_point", "/gone/o.OIF", 1.0, [0.0], {cv.COMPARED_LATER: {}}), ("right", "/gone/r.oib", 2.0, [0.0, 2.0], {}),
                ("held", "/src/h.oib", 2.5, [0.0, 2.0], {}), ("earlier_name", "/src/n.oib", 2.5, [0.0, 2.0], {}),
                ("name_now", "/src/n.oib", 2.0, [0.0, 2.0], {}), ("failed", "/gone/f.oib", 2.5, [0.0, 2.0], {"status": "FAILED"}),
                ("other_format", "/gone/x.lsm", 2.5, [0.0, 2.0], {}), ("of_now", "/gone/y.oib", 2.5, [0.0, 2.0], {"versions": {"lmproc": "1.4.1"}})):
            tifffile.imwrite(os.path.join(tif, base + ".ome.tif"), np.zeros((len(times), 8, 8), "uint8"), description=self.xml(step, times), metadata=None)
            with open(os.path.join(meta, base + ".conversion.json"), "w", encoding="utf8") as fh:
                json.dump({"status": "ok", "source": source, "source_series": 0, "series_info": {"size_t": len(times)}, "plane_sha256": ["a" * 64],
                           "versions": {"lmproc": "1.4.0"}, **more}, fh)
        rows = [dict(action="convert", path=path, series=0, out_folder="2030_01_01_Xx_a", out_base=base, out_tif=os.path.join(tif, base + ".ome.tif"))
                for base, path in (("held", "/src/h.oib"), ("name_now", "/src/n.oib"))]
        said = [x for x in cv.outside_the_catalogue_lines(out, rows)[0] if "TimeIncrement" in x]
        self.assertEqual(len(said), 1)                                                            # "held" is named by the line at the end of `convert`
        self.assertIn("in 2 .oif or .oib image(s) of an earlier version", said[0])
        self.assertTrue(said[0].endswith(": 2030_01_01_Xx_a/one_point, 2030_01_01_Xx_a/wrong"), said[0])
        shutil.copytree(os.path.join(out, "2030_01_01_Xx_a"), os.path.join(out, "b"))                # the source files are back, and were converted into another folder
        back = [dict(rows[0], path=p, out_folder="b", out_base=b, out_tif=os.path.join(out, "b", "tif", b + ".ome.tif")) for b, p in (("wrong", "/gone/w.oib"), ("one_point", "/gone/o.OIF"))]
        self.assertFalse([x for x in cv.outside_the_catalogue_lines(out, rows + back)[0] if "TimeIncrement" in x])
        shutil.rmtree(os.path.join(out, "b"))
        with open(os.path.join(meta, "name_now.conversion.json"), encoding="utf8") as fh:         # another recording has the name, or the new image was refused
            rec = json.load(fh)
        for more in ({"plane_sha256": ["b" * 64]}, {"status": cv.STATUS_REFUSED_SOURCE}):
            with open(os.path.join(meta, "name_now.conversion.json"), "w", encoding="utf8") as fh:
                json.dump({**rec, **more}, fh)
            said = [x for x in cv.outside_the_catalogue_lines(out, rows)[0] if "TimeIncrement" in x]
            self.assertTrue(said[0].endswith(": 2030_01_01_Xx_a/earlier_name, 2030_01_01_Xx_a/one_point, 2030_01_01_Xx_a/wrong"), said[0])
        for i in range(25):                                                                       # each one is named: there are right ones in the same folder
            shutil.copy(os.path.join(tif, "wrong.ome.tif"), os.path.join(tif, f"i{i:02d}.ome.tif"))
            shutil.copy(os.path.join(meta, "wrong.conversion.json"), os.path.join(meta, f"i{i:02d}.conversion.json"))
        said = [x for x in cv.outside_the_catalogue_lines(out, rows)[0] if "TimeIncrement" in x]
        self.assertTrue(said[0].endswith(": " + ", ".join(f"2030_01_01_Xx_a/{b}" for b in ["earlier_name", *(f"i{i:02d}" for i in range(25)), "one_point", "wrong"])), said[0])


class Oir(Conversions):
    """Small .oir time series whose settings state the time of one scan, and whose frames hold the time when they began, read with Bio-Formats."""
    def read(self, times, **kw):
        """({(z, t): time}, what was changed)"""
        with bf.Source(write_oir(os.path.join(self.tmp, "a.oir"), times, **kw)) as src:
            self.assertEqual((src.series_info(0)["size_z"], src.series_info(0)["size_t"]), (kw.get("z", 1), kw.get("whole") or len(times)))
            return ({src.zct(0, p)[::2]: seconds(src.meta.getPlaneDeltaT(0, p)) for p in range(src.meta.getPlaneCount(0))},
                    src.times_corrected.get(0, {}))

    def test_the_pause_between_two_scans(self):
        got = self.read([0.0, 10000.0, 20000.0])
        self.assertEqual(got[0], {(0, 0): 0.0, (0, 1): 10.0, (0, 2): 20.0})
        self.assertEqual(got[1], {"Plane.DeltaT(corrected)": "0, 2, 4 s -> 0, 10, 20 s: the time that the microscope wrote into the first "
                                                               "frame of each time point"})
        if given_by(False, True):                                               # 9.0.0 knows the time that was set, and not the one that it took
            got = self.read([0.0, 10000.0, 20800.0], step=10)
            self.assertEqual(got[0], {(0, 0): 0.0, (0, 1): 10.0, (0, 2): 20.8})
            self.assertTrue(got[1]["Plane.DeltaT(corrected)"].startswith("0, 10, 20 s -> 0, 10, 20.8 s: "), got[1])
            self.assertEqual(self.read([0.0, 10000.0, 20000.0], step=10), ({(0, t): 10.0 * t for t in range(3)}, {}))
        got = self.read([500.0, 30500.0], z=3)                                  # from the first time point; all planes of a stack have one time
        self.assertEqual(got[0], {(z, t): 30.0 * t for z in range(3) for t in range(2)})

    def test_no_pause(self):
        self.assertEqual(self.read([0.0, 2166.912, 4333.824], scan=2166.912), ({(0, 0): 0.0, (0, 1): 2.166912, (0, 2): 4.333824}, {}))
        self.assertEqual(self.read([0.0]), ({(0, 0): 0.0}, {}))                 # no time series

    def test_the_recording_was_stopped(self):
        self.assertEqual(self.read([0.0, 10000.0, 20000.0], whole=2)[0], {(0, 0): 0.0, (0, 1): 10.0})
        self.assertEqual(self.read([0.0, 2000.0, 4000.0], whole=2), ({(0, 0): 0.0, (0, 1): 2.0}, {}))
        self.assertIn("frames of 4 time points", self.read([0.0, 10000.0, 20000.0, 30000.0], whole=2)[1]["Plane.DeltaT(removed)"])

    def test_the_file_does_not_prove_its_times(self):
        for kw, why in ((dict(times=[0.0, None, 20000.0], dates=[0, 10000, 20000]), "a frame in the file has no time"),
                        (dict(times=[0.0, 10000.0, 20000.0], dates=[0, 10000, 25000]), "do not fit their dates"),
                        (dict(times=[0.0, 10000.0, 10000.0]), "do not increase")):
            with self.subTest(why):
                got = self.read(**kw)
                self.assertEqual(set(got[0].values()), {None})
                self.assertIn("0, 2, 4 s: ", got[1]["Plane.DeltaT(removed)"])
                self.assertIn(why, got[1]["Plane.DeltaT(removed)"])

    def test_damaged_files(self):
        path = write_oir(os.path.join(self.tmp, "a.oir"), [0.0, 10000.0])
        self.assertEqual(oir_times([path], 2), [0.0, 10.0])
        with open(path, "rb") as f:
            whole = f.read()
        for given, n in (((0, 2), 2), ((0, 2), 3), ((0, 1), 3), ((0, 3), 1)):                 # frames of some time points only
            some = write_oir(os.path.join(self.tmp, "some.oir"), [0.0, 10000.0, 20000.0, 30000.0], given=given)
            self.assertRaisesRegex(ValueError, f"frames of 2 time points, and the image has {n}", oir_times, [some], n)
        for data, why in ((b"no .oir" + whole[7:], "does not begin as an .oir"), (whole[:3000], "damaged|frames of 1 time"),
                          (whole[:100] + b"\x09" + whole[101:], "damaged")):
            with open(path, "wb") as f:
                f.write(data)
            self.assertRaisesRegex(ValueError, why, oir_times, [path], 2)

    def test_images_of_an_earlier_version(self):
        write_oir(os.path.join(self.source, "pause.oir"), [0.0, 10000.0, 20000.0])
        write_oir(os.path.join(self.source, "free.oir"), [0.0, 200.0, 400.001, 600.001, 800.002], scan=200.0004)     # the settings hold more decimals
        free = [t * 200.0004 / 1000 for t in range(5)]
        self.earlier_version("DeltaT", "correct_oir", dict(free=free, pause=[0.0, 2.0, 4.0]), dict(pause=[0.0, 10.0, 20.0]),
                             "in 1 .oir time series of an earlier version", "t_profile): NODATE_Xx_pause/pause. Run --steps catalog,convert",
                             pause="DeltaT (s) of plane Z 0, C 0, T 1: source 10.0 file 2.0")

    def test_verify(self):
        write_oir(os.path.join(self.source, "pause.oir"), [0.0, 10000.0])
        with mock.patch("lmproc.plane_times.correct_oir", return_value={}):
            earlier = self.run_all("DeltaT")[0]["pause"]
        real = plane_times.correct_oir
        with mock.patch("lmproc.plane_times.correct_oir", side_effect=lambda src: real(src) and {}):        # as a release of Bio-Formats that is right
            code, text = self.verify("pause.oir", earlier)
        self.assertEqual((code, "DeltaT (s) of plane Z 0, C 0, T 1: source 10.0 file 2.0" in text), (1, True), text)
        with open(self.run_all("DeltaT", "--force")[0]["pause"], "rb") as f:
            data = f.read()
        self.assertIn(b'DeltaT="10.0"', data)
        for good, bad in ((b"</Pixels>", b"</Pixelz>"), (b" TheZ=", b" TheX="), (b'DeltaT="10.0"', b'DeltaT="1x.0"')):       # damaged metadata
            with open(os.path.join(self.tmp, "bad.ome.tif"), "wb") as f:
                f.write(data.replace(good, bad))
            code, text = self.verify("pause.oir", f.name)
            self.assertEqual((code, "NOT VERIFIED" in text), (1, True), text)


class Czi(Conversions):
    """Small .czi whose settings list tracks with exposure times, and which record the exposure times of their channels, read with Bio-Formats."""
    def write(self, name, settings, recorded, planes=None, own=None):
        """settings, recorded: ms, or None; own: {(c, t): the exposure time in the metadata of that tile, in ms}"""
        tracks = "".join("<Track><Channels><Channel>" + ("" if v is None else f"<ExposureTime>{v}</ExposureTime>") + "</Channel></Channels></Track>"
                         for v in settings)
        channels = "".join(f'<Channel Id="Channel:{c}">' + ("" if v is None else f"<ExposureTime>{v * 1000000:.0f}</ExposureTime>") + "</Channel>"
                           for c, v in enumerate(recorded))
        c, t = planes or (len(recorded), 1)
        tiles = [(picture(k), dict(C=k % c, T=k // c)) for k in range(c * t)]
        own = {k: f"<METADATA><Tags><ExposureTime>{v}</ExposureTime></Tags></METADATA>" for k, v in (own or {}).items()}
        path = os.path.join(self.source, name + ".czi")
        write_czi(path, tiles, f"<Image><Dimensions><Channels>{channels}</Channels></Dimensions></Image>",
                  before=f"<Experiment><ExperimentBlocks><AcquisitionBlock><MultiTrackSetup>{tracks}</MultiTrackSetup></AcquisitionBlock></ExperimentBlocks>"
                         "</Experiment>", notes=[own.get((at["C"], at["T"]), "") for _, at in tiles])
        return path

    def read(self, *args, **kw):
        """({(c, t): the exposure time in s}, what was changed)"""
        with bf.Source(self.write("a", *args, **kw)) as src:
            return ({src.zct(0, p)[1:]: seconds(src.meta.getPlaneExposureTime(0, p)) for p in range(src.meta.getPlaneCount(0))},
                    src.times_corrected.get(0, {}))

    def test_the_time_that_the_file_records_for_the_channel(self):
        why = ": the exposure time that the file records for this channel"
        self.assertEqual(self.read([100], [100]), ({(0, 0): 0.1}, given_by({"Plane.ExposureTime[C0](corrected)": "100 s -> 0.1 s" + why}, {})))
        got = self.read([320, 15, 40, 7], [40, 50, 40], planes=(3, 2))          # the settings begin with a track that was switched off
        self.assertEqual(got[0], {(c, t): v for c, v in enumerate((0.04, 0.05, 0.04)) for t in (0, 1)})
        self.assertEqual(got[1], {f"Plane.ExposureTime[C{c}](corrected)": v + why for c, v in
                                  enumerate(given_by(("320 s -> 0.04 s", "15 s -> 0.05 s", "40 s -> 0.04 s"), ("0.32 s -> 0.04 s", "0.015 s -> 0.05 s")))})
        self.assertEqual(self.read([None, None], [15, 20], own={(1, 0): 20})[0], {(0, 0): None, (1, 0): 0.02})      # in the metadata of the tile

    def test_no_time_where_the_file_does_not_prove_it(self):
        for args, kw, right, c, why in (
                (([100, 50], [100, None]), {}, {(0, 0): 0.1, (1, 0): None}, 1, given_by("50", "0.05") + " s: the file records no exposure time for this channel"),
                (([100, 50], [100, 0]), {}, {(0, 0): 0.1, (1, 0): None}, 1, given_by("50", "0.05") + " s: the file records no exposure time for this channel"),
                (([100, 50], [100, 50, 50]), dict(planes=(2, 1)), {(0, 0): None, (1, 0): None}, 1,
                 given_by("50", "0.05") + " s: the file records exposure times of 3 channels, and the image has 2"),
                (([100], [100]), dict(planes=(1, 2), own={(0, 1): 30}), {(0, 0): None, (0, 1): None}, 0,
                 given_by("30, 100", "0.1, 30") + " s: the planes of the channel have different exposure times")):
            with self.subTest(why):
                got = self.read(*args, **kw)
                self.assertEqual((got[0], got[1][f"Plane.ExposureTime[C{c}](removed)"]), (right, why))

    def test_nothing_to_correct(self):
        self.assertEqual(self.read([None], [100]), ({(0, 0): None}, {}))        # Bio-Formats gives no time: none is added
        self.assertEqual(self.read([given_by(0.1, 100)], [100]), ({(0, 0): 0.1}, {}))          # as a release of Bio-Formats that gives seconds

    def test_the_file_cannot_be_read(self):
        path = self.write("a", [100, 50], [100, None])
        self.assertEqual(czi_exposures(path), [0.1, None])
        with open(path, "rb") as f:
            whole = f.read()
        for data, why in ((b"no czi" + whole[6:], "not a whole .czi"), (whole[:100], "not a whole .czi"), (whole.replace(b"</ImageDocument>", b""), "no XML"),
                          (whole.replace(b">100000000<", b">a while.<"), "float")):
            with open(path, "wb") as f:
                f.write(data)
            self.assertRaisesRegex(ValueError, why, czi_exposures, path)
        with bf.Source(path) as src:                                             # the last one
            self.assertEqual(src.times_corrected[0]["Plane.ExposureTime[C0](removed)"],
                             given_by("100", "0.1") + " s: the exposure times in the file cannot be read (could not convert string to float: 'a while.')")

    def test_images_of_an_earlier_version(self):
        self.write("camera", [320, 15, 40], [40, 50])
        self.write("points", [None], [None])
        wrong = given_by([320.0, 15.0], [0.32, 0.015])
        self.earlier_version("ExposureTime", "correct_czi", dict(points=[], camera=wrong), dict(camera=[0.04, 0.05]),
                             "exposure times in 1 .czi image(s) of an earlier version", "tables of analyse: NODATE_Xx_camera/camera. Run --steps catalog,convert",
                             camera="ExposureTime (s) of plane Z 0, C 0, T 0: source 0.04 file " + str(wrong[0]))

    def timed(self, name, times, axis="T", start="2030-01-01T12:00:00Z"):
        """A .czi of two channels. times: the text for the time in the blocks of each time point, or phase; None: there is none"""
        n = len(times)
        tiles = [(picture(1000 * sum(map(ord, name)) + k), {"C": k % 2, axis: k // 2}) for k in range(2 * n)]      # equal pixels are taken for a copy
        path = os.path.join(self.source, name + ".czi")
        write_czi(path, tiles, f"<Image><SizeC>2</SizeC><Size{axis}>{n}</Size{axis}><AcquisitionDateAndTime>{start}</AcquisitionDateAndTime></Image>",
                  notes=[f"<METADATA><Tags><AcquisitionTime>{t}</AcquisitionTime></Tags></METADATA>" if t else "" for t in times for _ in range(2)])
        return path

    def test_times_of_the_planes_that_are_no_times(self):
        """A placeholder in the blocks gave every plane -63,891,976,353 s or no number (known issue 241)."""
        def read(*args, **kw):
            with bf.Source(self.timed("a", *args, **kw)) as src:
                return ({src.zct(0, p)[1:]: seconds(src.meta.getPlaneDeltaT(0, p)) for p in range(src.meta.getPlaneCount(0))}, src.times_corrected.get(0, {}))
        year_1, noon = "0001-01-01T00:00:00Z", "2030-01-01T12:00:"
        none = {(c, t): None for c in (0, 1) for t in (0, 1, 2)}
        for times, why in (([year_1] * 3, "more than two days before"), ([noon + "01Z", noon + "02Z", year_1], "more than two days before"),
                           (["2029-12-30T11:00:00Z", noon + "01Z", noon + "02Z"], "more than two days before"), ([noon + "05Z"] * 3, "one time for all time points")):
            with self.subTest(times):
                got = read(times)
                self.assertEqual(got[0], none)
                self.assertIn(why, got[1]["Plane.DeltaT(removed)"])
        for times, kw, right in (([noon + "01Z", noon + "03Z", noon + "06Z"], {}, (1, 3, 6)), ([noon + "05Z"] * 3, dict(axis="H"), (5, 5, 5)),      # phases
                                 ([noon + "05Z", None, None], {}, (5, None, None)), ([noon + "05Z"], {}, (5,)),                              # one time only
                                 (["2029-12-31T11:00:00Z", noon + "01Z", noon + "02Z"], {}, (-90000, 1, 2))):                  # another clock or time zone
            with self.subTest(times, **kw):
                self.assertEqual(read(times, **kw), ({(c, t): v for c in (0, 1) for t, v in enumerate(right)}, {}))
        got = read([noon + "01Z", noon + "03Z", noon + "06Z"], start=year_1)                # the placeholder is the start of the recording
        self.assertEqual(got[0], none)
        self.assertIn("more than ten years after it", got[1]["Plane.DeltaT(removed)"])
        no_number = {(0, 0, t): float("nan") for t in range(3)}
        self.assertIn("no number", plane_times.no_czi_times(no_number, "not needed", 3))
        self.assertIn("no number", plane_times.no_czi_times({(0, 0, 0): 1.0, (0, 0, 1): float("inf")}, "not needed", 2))
        self.assertEqual(plane_times.no_czi_times({(0, 0, 0): 1.0, (0, 0, 1): 1.0}, "a file that is not there", 2), "")

    def test_phases_that_are_in_another_file_or_none(self):
        """Bio-Formats counts the phases (axis H) up to the largest one in all files of a recording, and not those that the metadata of a calculated image state."""
        def read(tiles, info, name="a.czi", **kw):
            write_czi(os.path.join(self.source, name), [(picture(v), at) for v, at in tiles], f"<Image>{info}</Image>",
                      notes=["<METADATA><Tags><AcquisitionTime>2030-01-01T12:00:05Z</AcquisitionTime></Tags></METADATA>"] * len(tiles), **kw)
            with bf.Source(os.path.join(self.source, "a.czi")) as src:
                return src.series_info(0)["size_t"], [seconds(src.meta.getPlaneDeltaT(0, p)) for p in range(src.meta.getPlaneCount(0))]
        start = "<AcquisitionDateAndTime>2030-01-01T12:00:00Z</AcquisitionDateAndTime>"
        self.assertEqual(read([(1, dict(T=0)), (2, dict(T=1))], "<SizeT>2</SizeT><SizeH>4</SizeH>" + start), (2, [None, None]))       # a calculated image
        self.assertEqual(read([(3, dict(H=2, T=0)), (4, dict(H=2, T=1))], "<SizeT>2</SizeT>" + start), given_by((6, [None] * 4 + [5.0] * 2), (2, [None] * 2)))        # 9.0.0 counts from the lowest phase: it is one, and one time is none
        head = read_heads(os.path.join(self.source, "a.czi"))
        self.assertEqual([phases(head, points) for points in (6, 2)], [3, 1])
        read([(5, dict(H=0))], "<SizeH>2</SizeH>" + start)
        self.assertEqual(read([(6, dict(H=1))], "<SizeH>2</SizeH>" + start, "a (1).czi", part=1), (2, [5.0, 5.0]))
        os.remove(os.path.join(self.source, "a (1).czi"))
        for k, time in enumerate(("05Z", "05Z", None)):                          # the last of three phases, each in a file of its own, states no time
            write_czi(os.path.join(self.source, f"a ({k}).czi" if k else "a.czi"), [(picture(7 + k), dict(H=k))], f"<Image><SizeH>3</SizeH>{start}</Image>", part=k,
                      notes=[f"<METADATA><Tags><AcquisitionTime>2030-01-01T12:00:{time}</AcquisitionTime></Tags></METADATA>" if time else ""])
        with mock.patch("lmproc.plane_times.correct_czi", return_value={}):
            self.run_all("DeltaT")
        text = self.run_all("DeltaT")[2]
        self.assertIn("convert: ok 0, failed 0, already done 1", text)

    def test_times_that_an_earlier_version_wrote_are_taken_out_once(self):
        noon = "2030-01-01T12:00:"
        self.timed("placeholder", ["0001-01-01T00:00:00Z"] * 2)
        self.timed("phases", [noon + "05Z"] * 2, axis="H")
        self.timed("good", [noon + "01Z", noon + "03Z"])
        self.timed("clock", ["2030-01-01T11:00:00Z", "2030-01-01T11:00:11Z"])
        with mock.patch("lmproc.plane_times.correct_czi", return_value={}):
            files, times, _ = self.run_all("DeltaT")
        self.assertLess(max(times["placeholder"]), -1e9)
        self.assertEqual((times["good"], times["phases"], times["clock"]), ([1.0, 1.0, 3.0, 3.0], [5.0] * 4, [-3600.0, -3600.0, -3589.0, -3589.0]))
        earlier = shutil.copy(files["placeholder"], os.path.join(self.tmp, "earlier.ome.tif"))
        code, text = self.verify("placeholder.czi", earlier)
        self.assertEqual((code, "FAIL source: DeltaT (s) of plane Z 0, C 0, T 0: source none file -" in text), (1, True), text)
        for again in (True, False):
            _, now, text = self.run_all("DeltaT")
            self.assertEqual(now, {**times, "placeholder": []})
            self.assertEqual("convert: ok 1, failed 0, already done 3" in text, again, text)
            self.assertEqual(re.findall(r"NOT ACCEPTED AS DONE \S+/(\w+): .*\(known issue 241\)", text), ["placeholder"] * again, text)
        self.assertIn("already done 4", text)
        for name, path in files.items():
            self.assertEqual(self.verify(name + ".czi", path)[0], 0, name)
        for false in ("NaN", "7.0"):                                             # a file that lost the times that its source states
            shutil.copy(files["good"], earlier)
            tifffile.tiffcomment(earlier, re.sub(r'(?<= DeltaT=")[^"]*', false, tifffile.tiffcomment(earlier)).encode("utf-8"))
            code, text = self.verify("good.czi", earlier)
            self.assertEqual((code, f"FAIL source: DeltaT (s) of plane Z 0, C 0, T 0: source 1.0 file {false}" in text), (1, True), text)
        given = re.sub(r'TheT="(\d)"', r'\g<0> DeltaT="1\1"', tifffile.tiffcomment(files["placeholder"]))         # 10 s and 11 s, from another program
        tifffile.tiffcomment(files["placeholder"], given.encode("utf-8"))
        code, text = self.verify("placeholder.czi", files["placeholder"])
        self.assertEqual((code, "DeltaT (s) of plane Z 0, C 0, T 0: not compared: ImProc has no time of the source for it; source none file 10.0" in text), (0, True), text)

    def test_a_copy_that_is_gone(self):
        """Bio-Formats read an exact copy beside the file, too: it is not needed for the times."""
        shutil.copy(self.write("a", given_by([100], [320]), [100]), os.path.join(self.source, "a (1).czi"))
        with mock.patch("lmproc.plane_times.correct_czi", return_value={}):
            self.assertEqual(self.run_all("ExposureTime")[1], {"a": given_by([100.0], [0.32])})
        os.remove(os.path.join(self.source, "a (1).czi"))
        self.assertIn("in 1 .czi image(s) of an earlier version", self.run_all("ExposureTime")[2])


class Nd2(unittest.TestCase):
    """The exposure times of an .nd2 (known issue 451). No program here writes an .nd2, so the metadata that nd2 gives are made up, in the form of public files."""
    CAMERA = "\r\nBinning: 1x1\r\nExposure: {}\r\nReadout Mode: Global"

    def recorded(self, index, *settings):
        """nd2_exposures of a file whose channels have these numbers of settings; settings: (text, ExposureTime in ms)"""
        planes = dict(Plane={f"a{k}": dict(SampleIndex=i) for k, i in enumerate(index)},
                      SampleSetting={f"a{k}": dict(SpecSettings=text, ExposureTime=ms) for k, (text, ms) in enumerate(settings)})
        file = mock.MagicMock()
        file.__enter__.return_value.unstructured_metadata.return_value = {"other": 1, "ImageMetadataSeqLV|0": dict(SLxPictureMetadata=dict(PicturePlanes=planes))}
        with mock.patch("nd2.ND2File", return_value=file):
            return plane_times.nd2_exposures("a.nd2")

    def test_what_the_file_records(self):
        scan = "{Scan Speed}: 0.5\r\n"
        self.assertEqual(self.recorded([0, 0, 0], (scan, 5795.5)), [(0, 5.7955, None)] * 3)
        self.assertEqual(self.recorded([0, 0], (scan, -1.0)), [(0, None, None)] * 2)
        # a camera: the ExposureTime of the first setting was that of the last channel in a public file
        self.assertEqual(self.recorded([0, 1, 2], (self.CAMERA.format("200 ms"), 40.0), (self.CAMERA.format("1.5 s"), 1500.0), (self.CAMERA.format("50 \u00b5s"), 40.0)),
                         [(0, 0.2, 0.2), (1, 1.5, 1.5), (2, 5e-5, 5e-5)])
        # the text of a camera is rounded or cut off: the number of the file is the exact one
        rounded = self.recorded([0, 1, 2], (self.CAMERA.format("24 ms"), 24.3), (self.CAMERA.format("2.1 ms"), 2.09619), (self.CAMERA.format("625 ms"), 625.451))
        self.assertEqual([k for k, *_ in rounded], [0, 1, 2])
        np.testing.assert_allclose([v for _, *v in rounded], [(0.0243, 0.024), (0.00209619, 0.0021), (0.625451, 0.625)], rtol=1e-12)
        # ... but not when it can be the time of another channel
        for a, b, times in (("1 s", "2 s", (2000.0, 2000.0)), ("24 ms", "25 ms", (25.0, 25.0)), ("1 s", "1.4 s", (1400.0, 1400.0))):
            got = self.recorded([0, 1], (self.CAMERA.format(a), times[0]), (self.CAMERA.format(b), times[1]))
            self.assertEqual([v for _, v, _ in got], [shown for _, _, shown in got], (a, b))
        self.assertEqual(self.recorded([0], (self.CAMERA.format("Multi"), 40.0)), [(0, None, None)])
        with self.assertRaisesRegex(ValueError, "cannot be read"):
            self.recorded([1], (scan, 5.0))                             # a setting that is not there
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "a.nd2")
            open(path, "wb").write(b"no nd2")
            self.assertRaisesRegex(ValueError, "cannot be read", plane_times.nd2_exposures, path)

    def test_the_channels_that_change(self):
        def right(given, recorded):
            return {c: v for c, (v, _) in plane_times.nd2_right(dict(enumerate(given)), [(*r, None)[:3] for r in recorded]).items()}
        self.assertEqual(right([6.0, 5.8, None], [(0, 5.8)] * 3), {0: 5.8, 2: 5.8})
        self.assertEqual(right([0.2, 0.1], [(0, 0.2), (1, 0.1)]), {})
        self.assertEqual(right([0.2, 0.1], [(0, 0.1), (1, 0.2)]), {0: 0.1, 1: 0.2})
        self.assertEqual(right([6.0, 5.8, None], [(0, None)] * 3), {0: None, 1: None})        # one scan, and not known which is right
        self.assertEqual(right([0.07], [(0, None)]), {})
        self.assertEqual(right([None, None], [(0, 5.8)] * 2), {})
        self.assertEqual(right([0.0243, 0.625, 0.03], [(0, 0.0243, 0.024), (1, 0.625451, 0.625), (2, 0.0243, 0.024)]), {2: 0.0243})     # exact, as the text, wrong
        self.assertEqual(right([6.0, 5.8], [(0, 5.8)] * 3), {})                                # the image has other channels than the file

    def test_the_times_in_the_metadata(self):
        bf.start_jvm("2g")
        from java.lang import Double
        from ome.units import UNITS
        from ome.units.quantity import Time
        place = [(z, c, 0) for z in range(2) for c in range(3)]
        times = {p: Time(Double(v), UNITS.SECOND) if v else None for p, v in enumerate([6.0, 5.8, None] * 2)}

        class Meta:
            def getPlaneCount(self, s): return len(place)
            def getPlaneExposureTime(self, s, p): return times[p]
            def setPlaneExposureTime(self, v, s, p): times[p] = v
        src = mock.Mock(path="a.nd2", series_count=1, meta=Meta())
        src.reader.getZCTCoords = lambda p: place[p]
        with mock.patch.object(plane_times, "nd2_exposures", return_value=[(0, 5.8, None)] * 3):
            changes = plane_times.correct_times(src)
        self.assertEqual([seconds(times[p]) for p in range(6)], [5.8] * 6)
        self.assertEqual(changes, {0: {"Plane.ExposureTime[C0](corrected)": "6 s -> 5.8 s: the exposure time in the setting of this channel",
                                       "Plane.ExposureTime[C2](corrected)": "none s -> 5.8 s: the exposure time in the setting of this channel"}})
        with mock.patch.object(plane_times, "nd2_exposures", side_effect=ValueError):
            self.assertEqual(plane_times.correct_times(src), {})


if __name__ == "__main__":
    unittest.main()
