# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_missing_planes_and_disks.py -- what is not there must not pass for something else (known issues 671 to 681).

What is tested (offline, no Java, no microscope file)
    * planes that are missing in a file, as a whole or in part: which they are, and that no number counts them;
    * a disk that is away for a night: an empty source folder, and an image that gives way to one of the same name from another disk;
    * images of another configuration in a shared output_root;
    * years in two digits or of the Buddhist calendar; scanned images are no pictures of a camera; PNGs with the colours of an earlier version.
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc -p test_missing_planes_and_disks.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import datetime as dt
import hashlib
import json
import os
import sys
import tempfile
import unicodedata
import unittest

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)

from lmproc import analysis as an  # noqa: E402
from lmproc import catalog as cat  # noqa: E402
from lmproc import convert as cv  # noqa: E402
from lmproc import naming as nm  # noqa: E402
from lmproc import nd2_facts  # noqa: E402
from lmproc import report as rp  # noqa: E402
from lmproc.czi_names import NEVER_RECORDED  # noqa: E402


def record(black=(), n=6, warning=None, **second):
    """A conversion record of n planes (Z) of 4 x 4 pixels, those of `black` zeros."""
    sha = [hashlib.sha256(bytes(16) if k in black else bytes([k + 1] * 16)).hexdigest() for k in range(n)]
    return dict(series_info=dict(pixel_type="uint8", size_x=4, size_y=4), plane_sha256=sha, plane_zct=[[z, 0, 0] for z in range(n)],
                verification=dict(second_decoder=second), source_check=dict(warning=warning))


class PlanesThatAreNotInTheFile(unittest.TestCase):
    def gone(self, rec):
        gone, text = an.planes_not_recorded(rec)
        return sorted(z for z, _, _ in gone), text

    def test_which_planes_they_are(self):
        self.assertEqual(self.gone(record()), ([], ""))
        self.assertEqual(self.gone(record((1, 2), planes=4, planes_not_recorded=2, planes_not_recorded_list=[1, 2]))[0], [1, 2])
        # a record of 1.4.2 has the number only: the planes of zeros, when there are as many
        self.assertEqual(self.gone(record((1, 2), planes=4, planes_not_recorded=2))[0], [1, 2])
        for black in ((1,), (1, 2, 3)):
            gone, text = self.gone(record(black, planes=4, planes_not_recorded=2))
            self.assertEqual(gone, [])
            self.assertIn("count them as measured", text)
            self.assertIn("--steps catalog,convert,render --force", text)

    def test_planes_that_are_there_in_part(self):
        gone, text = self.gone(record((4,), planes=5, planes_not_recorded=1, planes_not_recorded_list=[4], planes_incomplete=1, planes_incomplete_list=[2]))
        self.assertEqual(gone, [2, 4])
        self.assertIn("2 of the 6 planes are not in the source file, 1 of them in part", text)
        gone, text = self.gone(record(planes=6, planes_incomplete=1))
        self.assertEqual(gone, [])
        self.assertIn("1 planes are only partly in the source file", text)

    def test_without_the_second_decoder(self):
        said = "the file holds {} of the {} planes that its channels, Z positions and time points make: " + NEVER_RECORDED + " 2. The recording was stopped"
        self.assertEqual(self.gone(record((0, 5), warning=said.format(4, 6), status="not compared"))[0], [0, 5])
        # two scenes: the planes that are missing can all be in the other one, and these recorded black
        for black in ((0, 5), (0,)):
            gone, text = self.gone(record(black, warning=said.format(10, 12), status="not compared"))
            self.assertEqual(gone, [])
            self.assertIn("they count as measured", text)
        self.assertEqual(self.gone(record((), warning=said.format(10, 12), status="not compared")), ([], ""))
        gone, text = self.gone(record((0, 5), status="not compared"))                                      # nothing says that they were not recorded
        self.assertEqual(gone, [])
        self.assertIn("they count as measured", text)

    def test_a_channel_with_parts_of_planes_only(self):
        """One tile of 20 that was missing took the whole channel out of the tables."""
        gone, text = self.gone(record((), n=1, planes=1, planes_incomplete=1, planes_incomplete_list=[0]))
        self.assertEqual(gone, [])
        self.assertIn("they stay in the statistics, and these places count as measured", text)
        gone, text = self.gone(record((0,), n=3, planes=2, planes_not_recorded=1, planes_not_recorded_list=[0], planes_incomplete=2, planes_incomplete_list=[1, 2]))
        self.assertEqual(gone, [0])                                          # what is not there at all is left out
        self.assertIn("1 of the 3 planes are not in the source file", text)
        self.assertEqual(self.gone(record((), planes=6, planes_incomplete=1, planes_incomplete_list=[5]))[0], [5])

    def test_colour_pictures(self):
        """The planes of zeros of a colour picture stayed in every number."""
        class Stack:
            dtype, spp, st, sz = np.dtype("uint8"), 3, 1, 3

            def parts(self, z, c, t):
                yield np.full((4, 4, 3), 200 if z else 0, np.uint8)
        for gone, least in ((frozenset(), 0), (frozenset({(0, 0, 0)}), 200), (frozenset((z, 0, 0) for z in range(3)), 0)):
            hists = an._rgb_pass(Stack(), 0, gone)["rgb_hists"]
            self.assertEqual([(h.n, int(h.values_counts()[0].min())) for h in hists], [((3 - (len(gone) % 3)) * 16, least)] * 3)


class NotACamera(unittest.TestCase):
    """Known issue 671: 100 grey levels were taken off as the offset of a camera in scanned images."""

    def test_what_the_file_states(self):
        ch = dict(name="Ch1", role="FL")
        for path, enrich, stated, camera in (
                ("a.czi", {}, [{}], True), ("a.czi", {}, [{}, {"detector_type": "PMT"}], False),
                ("a.czi", {}, [{"acquisition_mode": "LaserScanningConfocalMicroscopy"}], False), ("a.czi", {}, [{"pinhole": True}], False),
                ("a.czi", {}, [{"pinhole": True, "acquisition_mode": "SpinningDiskConfocal"}], True), ("a.vsi", {}, [{}], True),
                ("a.nd2", {"modality": [["fluorescence", "camera"]]}, [{}], True), ("a.nd2", {"modality": [["laserScanConfocal"]]}, [{}], False), ("a.nd2", {"modality": []}, [{}], False),
                ("a.nd2", {}, [{}], True)):                                  # a catalogue of 1.4.2: as before, and analyse_series says so
            with self.subTest(path=path, stated=stated, enrich=enrich):
                row = dict(path=path, enrich=json.dumps(enrich))
                self.assertEqual(an.detector_class(row, ch, stated) == "camera", camera)
                self.assertEqual(an.modality_not_noted(row), path == "a.nd2" and not enrich)


class Years(unittest.TestCase):
    def test_years_of_windows(self):
        self.assertEqual([nd2_facts.year_of(y) for y in (2024, 24, 2567, 1901, 2099)], [2024, 2024, 2024, 0, 0])
        days = {d.date() for text in ("13.04.24  18:49:36", "13/04/2567  18:49:36", "2024-04-13  18:49:36") for d in nd2_facts.text_dates(text)}
        self.assertIn(dt.date(2024, 4, 13), days)
        self.assertEqual([nd2_facts.year_as_written(t) for t in ("13.04.24  18:49:36", "13/04/2567  18:49:36", "13/04/2024  18:49:36")], [False, False, True])

    def test_the_buddhist_calendar_in_other_files(self):
        self.assertEqual(nm.common_year(dt.datetime(2569, 2, 28)).year, 2026)
        self.assertEqual(str(nm.parse_utc("2567-02-29T10:00:00")), "2024-02-29 10:00:00+00:00")
        self.assertEqual(nm.parse_local_date("2569-04-13 10:00:00"), dt.date(2026, 4, 13))


class DisksThatAreAway(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = os.path.realpath(t.name)

    def put(self, *path, data=b"x"):
        p = os.path.join(self.tmp, *path)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(data)
        return p

    def test_an_empty_source_folder_is_named(self):
        """Known issue 676: exit code 0 and "every requested step ran"."""
        self.put("full", "day", "a.czi")
        self.put("excluded", "bad", "a.czi")
        os.makedirs(os.path.join(self.tmp, "empty", "day"))
        denied = []
        cat.walk_sources([os.path.join(self.tmp, d) for d in ("full", "excluded", "empty")], [os.path.join(self.tmp, "excluded", "bad")], denied=denied)
        self.assertEqual([(d["path"], d["error"]) for d in denied], [(os.path.join(self.tmp, "empty"), cat.NO_FILE)])

    def test_containers_with_accents_of_macos(self):
        """Known issue 680: two samples shared one folder, because the pattern did not fit."""
        rel = os.sep.join((unicodedata.normalize("NFD", "Boîte 1"), "2024_05_06_leaf", "a.czi"))
        self.assertEqual(cat.split_session(rel, [unicodedata.normalize("NFC", "^Boîte")])[0], "2024_05_06_leaf")

    def test_an_image_of_a_disk_that_is_away_gives_way(self):
        """Known issue 674."""
        b = self.put("B", "a.czi", data=b"second")
        row = dict(path=b, out_tif=os.path.join(self.tmp, "out", "d", "tif", "a.ome.tif"), out_base="a")
        a = os.path.join(self.tmp, "A", "a.czi")
        self.put("out", "d", "meta", "a.conversion.json", data=json.dumps(dict(source=a, source_used_files_sha256={a: "0" * 64})).encode())
        digest = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
        state, why = cv.source_state(row, lambda *_: None, digest)
        self.assertEqual((state, why.endswith(f"{cv.SOURCE_AWAY}: {a}")), ("changed", True), why)
        self.put("A", "a.czi", data=b"first")
        self.assertIn(f"{cv.TWO_SOURCES}: {a}", cv.source_state(row, lambda *_: None, digest)[1])

    def test_images_of_another_configuration(self):
        """Known issue 608: they were said to be without a source, with when to delete them."""
        a = self.put("A", "a.czi")
        for source, sources, want in ((a, [os.path.join(self.tmp, "B")], True), (a, [self.tmp], False), (a, [], False), (a + "x", [os.path.join(self.tmp, "B")], False)):
            self.assertEqual(cv._of_another_configuration(source, sources), want)
        # listed, and both reasons named: a folder that was taken out of `sources` looks the same
        given = cv.outside_the_catalogue
        def found(*a):
            a[5].append("d/a")
            return [], [], [], [], [], []
        cv.outside_the_catalogue = found
        try:
            lines, _, rows = cv.outside_the_catalogue_lines(self.tmp, [], True, ["x"])
        finally:
            cv.outside_the_catalogue = given
        self.assertIn("or their folder was taken out of 'sources' since", lines[0])
        self.assertEqual([(r["earlier_image"], r["image_now_status"], r["earlier_folder_can_be_deleted"]) for r in rows], [("d/a", cv.OUTSIDE_SOURCES, False)])


class PicturesOfAnEarlierVersion(unittest.TestCase):
    def test_other_roles_and_colours_are_counted(self):
        """Known issue 678: the methods text named red, green and blue beside grey pictures."""
        now = [dict(out_folder="d", image="a", index=0, role="FL", colour="green"), dict(out_folder="d", image="a", index=1, role="UNKNOWN", colour=None)]
        def drawn(*rows):
            return rp._drawn_otherwise(pd.DataFrame([dict(out_folder="d", base="a", png=f"{i}.png", channel=c, role=r, colour=k) for i, (c, r, k) in enumerate(rows)]), now)
        self.assertEqual(drawn((0, "FL", "green"), (0, "FL", "grey"), (1, "UNKNOWN", "grey")), 0)
        self.assertEqual(drawn((0, "UNKNOWN", "grey"), (0, "FL", "red"), (1, "FL", "blue")), 3)
        self.assertEqual(rp._drawn_otherwise(None, now), 0)
        now[0]["role"], now[0]["colour"] = "RGB", None                       # a colour picture: no TODO that stays for ever
        self.assertEqual(drawn((0, "", "native"), (0, float("nan"), "native")), 0)


if __name__ == "__main__":
    unittest.main()
