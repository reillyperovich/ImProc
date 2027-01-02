# SPDX-License-Identifier: Apache-2.0
"""Since 1.5: the date and the colour camera of an .nd2 (known issues 203 and 456), the display colour that a file states for a channel whose name says
nothing, the names TD and Alx, and the times of an .ims series (known issue 457). No microscope file: made-up ones and stand-ins for the library nd2.
Run: python -m unittest discover -s tests/lmproc -p test_what_the_file_states.py
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060"""
import datetime as dt
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from lmproc import catalog as cat  # noqa: E402
from lmproc import channels as ch  # noqa: E402
from lmproc import convert as cv  # noqa: E402
from lmproc import nd2_facts as nf  # noqa: E402
from lmproc import plane_times as pt  # noqa: E402
from lmproc import render  # noqa: E402

UTC = dt.timezone.utc


def julian(t):
    return nf.UNIX_EPOCH + (t - dt.datetime(1970, 1, 1, tzinfo=UTC)).total_seconds() / 86400


def library(day, text, after_ms=0.0, rgb=False, legacy=False):
    """A stand-in for the module nd2: one file, whose first frame is after_ms later than the beginning `day` (nd2 adds the two)."""
    time = types.SimpleNamespace(absoluteJulianDayNumber=day + after_ms / 86_400_000, relativeTimeMs=after_ms)

    class ND2File:
        is_rgb, is_legacy, text_info = rgb, legacy, {"date": text} if text else None

        def __init__(self, path):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def frame_metadata(self, i):
            return types.SimpleNamespace(channels=[types.SimpleNamespace(time=time)])
    return types.SimpleNamespace(ND2File=ND2File)


class DateOfAnNd2(unittest.TestCase):
    def facts(self, *a, **k):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "a.nd2")
            with open(p, "wb") as fh:
                fh.write(b"\xda\xce\xbe\x0a" + bytes(100))
            with mock.patch.dict(sys.modules, nd2=library(*a, **k)):
                return nf.nd2_facts(p)

    def test_the_beginning_in_utc_and_the_text_as_its_check(self):
        """The numbers of six public files: day and month in both orders, zones of +2, +5:30, -7 hours ..., frames up to 1.5 h after the beginning."""
        for utc, text, later in (("2026-04-13T16:49:36", "4/13/2026  6:49:36 PM", 15.2), ("2025-12-27T06:28:53.164", "27-12-2025  11:58:53", 2770657.9),
                                 ("2025-02-04T08:53:09.389", "04/02/2025  09:53:09", 5551910.8), ("2026-06-22T10:47:33.960", "2026-06-22  12:47:33", 94.5),
                                 ("2025-12-02T23:09:24.700", "12/2/2025  5:09:24 PM", 4283878.3), ("2026-01-01T00:30:00", "31.12.2025  19:30:00", 0.0)):
            t = dt.datetime.fromisoformat(utc).replace(tzinfo=UTC)
            got = self.facts(julian(t), text, later)
            self.assertEqual(got["acquisition_check"], nf.AGREES, text)
            self.assertLessEqual(abs(dt.datetime.fromisoformat(got["acquisition_utc"]).replace(tzinfo=UTC) - t), dt.timedelta(milliseconds=1), text)

    def test_a_text_that_is_another_time_is_told(self):
        t = julian(dt.datetime(2026, 4, 13, 16, 49, 36, tzinfo=UTC))
        self.assertEqual(self.facts(t, "4/13/2026  6:53:10 PM")["acquisition_check"], f"{nf.DIFFERS}: 4/13/2026  6:53:10 PM")
        for text in (None, "gestern"):
            self.assertEqual(self.facts(t, text)["acquisition_check"], nf.NO_TEXT)

    def test_milliseconds_that_were_added_as_days(self):
        """Files of version 2 of NIS-Elements 3 and 4: the milliseconds of the first picture stand in the Julian day as days (known issue 589)."""
        t = dt.datetime(2012, 5, 14, 16, 30, tzinfo=UTC)
        for ms in (0.4, 212.5, 450.0):
            got = self.facts(julian(t) + ms, "5/14/2012  9:30:00 AM", ms)
            self.assertEqual((got["acquisition_utc"], got["acquisition_local"], got["acquisition_check"]), ("2012-05-14T16:30:00.000", "", nf.AGREES), ms)

    def test_a_julian_day_that_no_time_zone_explains_is_not_used(self):
        t = julian(dt.datetime(2026, 4, 13, 16, 49, 36, tzinfo=UTC))
        for text, day in (("4/15/2026  6:49:36 PM", "2026-04-15T18:49:36"), ("2025-04-03  10:00:00", "2025-04-03T10:00:00"), ("03/04/2025  10:00:00", ""), ("05/05/2025  10:00:00", "2025-05-05T10:00:00")):
            got = self.facts(t, text, 15.2)
            self.assertEqual((got["acquisition_utc"], got["acquisition_local"]), ("", day), text)
            self.assertIn("is not used", got["acquisition_check"])

    def test_the_text_alone(self):
        """An older .nd2, and a file that has lost the times of its frames (Zenodo 8161776): the day of the text, when it can be one day only."""
        for day, text, want in ((0.0, "7/13/2023  3:04:05 PM", "2023-07-13T15:04:05"), (0.0, "7/3/2023  3:04:05 PM", "")):
            for legacy in (False, True):
                got = self.facts(day, text, legacy=legacy)
                self.assertEqual((got["acquisition_utc"], got["acquisition_local"]), ("", want))
                self.assertIn("text only", got["acquisition_check"])
        lost = library(1.0, "7/13/2023  3:04:05 PM")
        lost.ND2File.frame_metadata = lambda self, i: [][i]
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(sys.modules, nd2=lost):
            p = os.path.join(td, "a.nd2")
            with open(p, "wb") as fh:
                fh.write(b"\xda\xce\xbe\x0a" + bytes(100))
            got = nf.nd2_facts(p)
        self.assertEqual((got["acquisition_utc"], got["acquisition_local"]), ("", "2023-07-13T15:04:05"))
        self.assertIn("IndexError", got["acquisition_check"])

    def test_no_date_is_invented(self):
        for day in (0.0, float("nan"), -1.0, 2415018.5, nf.UNIX_EPOCH):            # the last two: 30 December 1899 and 1 January 1970, the zero of other clocks
            got = self.facts(day, "4/13/2026  6:49:36 PM")
            self.assertEqual((got["acquisition_utc"], got["acquisition_local"]), ("", "2026-04-13T18:49:36"), day)       # the text only (known issue 589)
        self.assertEqual(self.facts(2461144.2, "x", legacy=True)["acquisition_utc"], "")
        with mock.patch.dict(sys.modules, nd2=None):
            self.assertIn("could not be read", nf.nd2_facts(__file__)["acquisition_check"])

    def test_the_catalogue_files_the_image_under_its_local_day(self):
        import pandas as pd
        from test_catalog_rules import base_cfg, series_row
        with tempfile.TemporaryDirectory() as td:
            os.makedirs(os.path.join(td, "work"))
            cfg = dict(base_cfg(td), work_dir=os.path.join(td, "work"), timezone="America/Vancouver", undated={"action": "convert"})
            rows = [series_row(path=f"R/s/{n}.nd2", rel=f"s/{n}.nd2", stem=n, ext=".nd2", session="s", series=0, acquisition_date=None,
                               enrich=json.dumps({"acquisition_utc": "2025-12-03T02:09:24.700", "acquisition_check": why} if why else {}))
                    for n, why in (("a", nf.AGREES), ("b", f"{nf.DIFFERS}: x"), ("c", ""))]
            s = cat.assign_dates_and_names(pd.DataFrame(rows), cfg, all_sessions=["s"])
        self.assertEqual([str(d) for d in s.acq_local_date[:2]], ["2025-12-02"] * 2)
        self.assertEqual(s.date_source[:2].tolist(), ["metadata(NIS-Elements, UTC)", f"metadata(NIS-Elements, UTC); {nf.DIFFERS}: x"])
        self.assertTrue(s.out_folder[2].startswith("NODATE_"))


class ChannelsOfAFile(unittest.TestCase):
    def test_td_and_alx(self):
        for name, want in (("TD", ("TL", "grey")), ("td1", ("TL", "grey")), ("Alx568", ("FL", "red")), ("Alx 488", ("FL", "green")), ("ALX-647", ("FL", "magenta")), ("alx405", ("FL", "blue")),
                           ("TD x", ("UNKNOWN", None)), ("STD", ("UNKNOWN", None)), ("Galx568", ("UNKNOWN", None))):
            self.assertEqual(ch.classify_name(name)[:2], want, name)
        record = [dict(index=0, name="TD", role="UNKNOWN", colour=None, rule="no-rule-matched")]
        self.assertEqual(ch.classified_again(record)[0]["role"], "TL")

    def test_colour_names(self):
        for rgb, want in (((255, 0, 0), "red"), ((255, 128, 0), "red"), ((255, 255, 0), "yellow"), ((0, 255, 0), "green"), ((0, 255, 255), "cyan"), ((0, 0, 255), "blue"), ((96, 0, 255), "blue"),
                          ((255, 0, 255), "magenta"), ((255, 0, 64), "red"), ((255, 255, 255), None), ((128, 128, 128), None), ((0, 0, 0), None), ((200, 180, 190), None)):
            self.assertEqual(ch.colour_name(*rgb), want, rgb)

    def test_the_display_colour_is_taken_only_when_the_name_says_nothing(self):
        names = ["Ch1-T1", None, "GFP", "GFP trans-Golgi", "T-PMT", "Brightfield1", "TD", "CH2", "CH3"]
        chans = ch.classify_generic({"is_rgb": False, "size_c": len(names), "ome_channel_names": names})
        got = ch.with_file_colours(chans, [(0, 255, 0), (255, 0, 0), (255, 0, 0), (0, 255, 0), (0, 255, 0), (0, 255, 0), (255, 0, 0), (255, 255, 255)])
        self.assertEqual([(c["role"], c["colour"]) for c in got], [("FL", "green"), ("FL", "red"), ("FL", "green"), ("UNKNOWN", None), ("UNKNOWN", None), ("UNKNOWN", None), ("TL", "grey"),
                                                                  ("UNKNOWN", None), ("UNKNOWN", None)])
        self.assertEqual(got[0]["rule"], "no-rule-matched;display colour of the file #00FF00")
        # an image that was converted before gets it from the catalogue, when the channel has the same name there
        self.assertEqual([c["role"] for c in ch.classified_again(chans[:2], json.dumps(got[:2]))], ["FL", "FL"])
        other = [dict(got[0], name="Ch2"), got[1]]
        self.assertEqual([c["role"] for c in ch.classified_again(chans[:2], other)], ["UNKNOWN", "FL"])
        for none in (None, "", "[]", got[:1], float("nan")):
            self.assertEqual([c["role"] for c in ch.classified_again(chans[:2], none)], ["UNKNOWN", "UNKNOWN"])

    def test_the_three_channels_of_a_colour_camera_are_one_picture(self):
        names = ["Blue", "Green", "Red"]
        chans = ch.classify_generic({"is_rgb": False, "size_c": 3, "ome_channel_names": names})
        rgb = ch.of_a_colour_camera(chans)
        self.assertEqual(([c["role"] for c in rgb], ch.colour_samples(rgb), ch.colour_samples(chans)), (["RGB"] * 3, [2, 1, 0], None))
        self.assertEqual(ch.of_a_colour_camera(chans[:2]), chans[:2])
        with tempfile.TemporaryDirectory() as td:
            os.makedirs(os.path.join(td, "meta"))
            os.makedirs(os.path.join(td, "tif"))
            planes = np.stack([np.full((4, 5), v, np.float32) for v in (10, 20, 30)])           # blue, green, red
            np.savez(os.path.join(td, "meta", "a.proj.npz"), t0=planes, bin=1, meta=np.frombuffer(json.dumps({"channels": chans, "values": 1}).encode(), np.uint8))
            row = dict(out_tif=os.path.join(td, "tif", "a.ome.tif"), out_base="a", channels=json.dumps(rgb))
            with mock.patch.object(cv, "projection_of_an_earlier_version", return_value=""):
                d, meta = render._projection(row)
        self.assertEqual((d["t0"].shape, d["t0"][0, 0, 0].tolist(), d.files), ((1, 4, 5, 3), [30, 20, 10], ["t0", "bin", "meta"]))
        self.assertEqual([(c["index"], c["role"]) for c in meta["channels"]], [(0, "RGB")])


class TimesOfAnIms(unittest.TestCase):
    def file(self, td, *dates):
        from test_second_decoder_ims import ConvertAnIms, text_attr
        import h5py
        p = os.path.join(td, "a.ims")
        ConvertAnIms.whole_ims(p, "um", 0.5, np.arange(len(dates) * 2 * 3 * 32 * 40, dtype=np.uint16).reshape(len(dates), 2, 3, 32, 40))
        with h5py.File(p, "r+") as f:
            g = f["DataSetInfo/TimeInfo"].attrs
            f.create_group("DataSetInfo/Channel 1").attrs["Name"] = text_attr("DAPI")
            for k in ("FileTimePoints", "DatasetTimePoints"):
                g[k] = text_attr(len(dates))
            del g["TimePoint1"]
            for i, d in enumerate(dates):
                if d:
                    g[f"TimePoint{i + 1}"] = text_attr(d)
        return p

    def test_which_times_are_taken(self):
        with tempfile.TemporaryDirectory() as td:
            for dates, want in ((("2026-02-24 17:00:18.000", "2026-02-24 17:01:18.500"), [0.0, 60.5]), (("2026-02-24 23:59:59.000000000", "2026-02-25 00:00:01.000000000"), [0.0, 2.0]),
                                (("2000-01-01 00:00:00.000", "2000-01-01 00:01:00.000"), []), (("2026-02-24 17:00:18.000", ""), []),
                                (("2026-02-24 17:00:18.000", "2026-02-24 17:00:18.000"), []), (("2026-02-24 17:00:18.000", "no date"), [])):
                times, why = pt.ims_times(self.file(td, *dates), 2)
                self.assertEqual((times, bool(why)), (want, not want), dates)
            self.assertTrue(pt.ims_times(self.file(td, "2026-02-24 17:00:18.000", "2026-02-24 17:01:18.000", "2026-02-24 17:02:18.000"), 2)[1])

    def test_every_plane_gets_the_time_of_its_time_point(self):
        import test_core_failure_reporting as core
        if core.java_missing():
            self.skipTest(core.java_missing())
        from lmproc.bf import Source
        with tempfile.TemporaryDirectory() as td:
            for dates, step, said in ((("2026-02-24 17:00:18.000", "2026-02-24 17:01:18.000"), 60.0, False), (("2026-02-24 17:00:18.000", "2026-02-24 17:00:19.000"), 1.0, True),
                                      (("2000-01-01 00:00:00.000", "2000-01-01 00:01:00.000"), None, False)):
                with Source(self.file(td, *dates)) as src:
                    at = [tuple(int(v) for v in src.reader.getZCTCoords(p)) for p in range(12)]
                    held = [pt.seconds(src.meta.getPlaneDeltaT(0, p)) for p in range(12)] if int(src.meta.getPlaneCount(0)) else []
                    filled = str(src.times_corrected.get(0, ""))
                self.assertEqual(held, [] if step is None else [t * step for _, _, t in at], dates)
                self.assertEqual((pt.IMS_ONE_SECOND in filled, bool(filled)), (said, step is not None))

    def test_a_step_of_one_second_is_named(self):
        rows = [dict(out_folder="F", out_base=b) for b in "ab"]
        records = {"a": {"enriched": {pt.IMS_FILLED: f"0 s to 3 s; {pt.IMS_ONE_SECOND}"}}, "b": {"enriched": {pt.IMS_FILLED: "0 s to 60 s"}}}
        with mock.patch.object(cv, "recorded_conversion", side_effect=lambda r: ("ok", records[r["out_base"]])):
            line, = cv.one_second_lines(rows)
            self.assertEqual(cv.one_second_lines(rows[1:]), [])
        self.assertIn("1 .ims series are exactly 1 s apart", line)
        self.assertIn(": F/a.", line)


class VersionOfTheProgram(unittest.TestCase):
    def test_version_is_printed_and_nothing_is_done(self):
        """Issue 120: the other two programs had the option, lmproc had not."""
        import contextlib
        import io
        import lmproc
        from lmproc import cli
        with tempfile.TemporaryDirectory() as td:
            here, out = os.getcwd(), io.StringIO()
            os.chdir(td)
            try:
                with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as end:
                    cli.main(["--version"])
                self.assertEqual((end.exception.code, out.getvalue(), os.listdir(td)), (0, f"lmproc {lmproc.__version__}\n", []))
            finally:
                os.chdir(here)


if __name__ == "__main__":
    unittest.main()
