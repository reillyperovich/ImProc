# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""lmproc/czi_pixel_size.py: the pixel size of a .czi, which Bio-Formats gives to some images wrongly.

Run:     python -m unittest tests.lmproc.test_czi_pixel_size     (from the root of the repository)
Needs:   numpy; the tests that say so also Bio-Formats (the lmproc environment), else they are skipped
The files are written here byte by byte (tests/lmproc/test_czi_names.py). Credit: Reilly Perovich,
https://orcid.org/0009-0002-2767-9060
"""
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [ROOT, HERE]
from lmproc.czi_pixel_size import says_palm, scale_of, stated, stored_sizes                      # noqa: E402
from test_czi_names import picture, segment, write_czi                  # noqa: E402


def scaling(**metres):
    return ("<Scaling><Items>" + "".join(f'<Distance Id="{a}"><Value>{v}</Value></Distance>' for a, v in metres.items()) + "</Items></Scaling>")


def scene(s, tiles, smaller=True):
    """A row of tiles of 20 x 24 pixels, 18 apart, and a copy of half the size (image pyramid)."""
    width = 18 * (tiles - 1) + 20
    return ([(picture(100 * s + m), {"S": s, "M": m, "X": 1000 * s + 18 * m}, 0) for m in range(tiles)]
            + [(picture(s, (12, width // 2)), {"S": s, "X": (1000 * s, width), "Y": (0, 24)}, 2)] * smaller)


class PixelSize(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def put(self, name, blocks, **kw):
        write_czi(os.path.join(self.tmp, name), blocks, **kw)
        return os.path.join(self.tmp, name)

    def test_what_the_file_states(self):
        # the pixel size of a camera or of an attached image can stand elsewhere in the metadata
        other = "<Experiment>" + scaling(X="7E-06") + "</Experiment>"
        got = stated(self.put("a.czi", scene(0, 2), before=other + scaling(X="2.5E-07", Y="0", Z="1E-06")))
        self.assertEqual((got["x_um"], got["z_um"]), (0.25, 1.0))
        self.assertEqual(got["not_checked"], {"y": "the file states no size for this axis"})
        self.assertNotIn("y_um", got)                                                                  # a line scan
        self.assertEqual(set(stated(self.put("b.czi", scene(0, 2)))["not_checked"]), set("xyz"))

    def test_metadata_that_cannot_be_read(self):
        whole = self.put("a.czi", scene(0, 2), before=scaling(X="2.5E-07"))
        with open(whole, "rb") as f:
            data = f.read()
        for name, content in (("empty", b""), ("head only", data[:600]), ("cut", data[:-150]), ("a number", data.replace(b"2.5E-07", b"2,5E-07"))):
            with self.subTest(name):
                path = os.path.join(self.tmp, name + ".czi")
                with open(path, "wb") as f:
                    f.write(content)
                got = stated(path)
                self.assertEqual(set(got["not_checked"]), set("xyz"))
                self.assertIn("the metadata of the file could not be read", got["not_checked"]["x"])
                self.assertNotIn("x_um", got)

    def with_bioformats(self, path):
        """[release, [width, sizes in the catalogue, outcome of the check, changes, sizes that `lmproc verify` expects, its outcome, its rows], ...]"""
        try:
            import jpype                                          # noqa: F401
            from lmproc import bf
            bf.find_bioformats_jar()
        except Exception as e:
            self.skipTest(f"no Bio-Formats here: {e}")
        code = """if True:
            import json, os, sys
            sys.path.insert(0, sys.argv[1])
            import pandas as pd
            from lmproc import bf, catalog, render, verify, verify_cli
            row = pd.Series(dict(path=sys.argv[2], name=os.path.basename(sys.argv[2]), ext=".czi"))
            rows, _ = catalog.probe_file(row, {})
            out = [bf.bf_version()["bioformats"]]
            with bf.Source(sys.argv[2]) as src:
                for s, r in enumerate(rows):
                    check = verify.check_pixel_size(r, json.loads(r["enrich"]).get("vendor_pixel_size"), ".czi")
                    sizes, again, said = verify_cli.expected_pixel_sizes(sys.argv[2], src, src.series_info(s))
                    for of_the_scan in (0.25, 0.3):                  # a file with the size of the scan, and one with another size
                        got = {"checks": {"physical_size_um": {"x": {"read_back_um": of_the_scan, "expected_um": sizes["x"]["um"]}, "y": {"read_back_um": None, "expected_um": sizes["y"]["um"]}}}}
                        said = said + verify_cli.rows_of_sizes_not_given(src, src.series_info(s), again, got)
                    written = verify.pixel_sizes_written(src.series_info(s), {}, src.czi_pixel_sizes.changes.get(s, {}))
                    assert written["x"]["source"] in render.PIXEL_SIZE_SOURCE_TEXT
                    assert (written["x"]["source"] == "bioformats_corrected") == ("Pixels.PhysicalSizeX(corrected)" in src.czi_pixel_sizes.changes.get(s, {}))
                    out.append([r["size_x"], [r[f"physical_size_{a}_um"] for a in "xyz"], check["outcome"],
                                src.czi_pixel_sizes.changes.get(s, {}), [sizes[a]["um"] for a in "xyz"], again and again["outcome"], said])
            print("RESULT", json.dumps(out))
            """
        r = subprocess.run([sys.executable, "-c", code, ROOT, path], capture_output=True, text=True)
        said = [x[7:] for x in r.stdout.splitlines() if x.startswith("RESULT ")]
        self.assertTrue(said, r.stdout + r.stderr[-3000:])
        return json.loads(said[0])

    def test_every_scene_has_the_stated_size_and_the_label_has_none(self):
        """With Bio-Formats: the file as `catalog`, `convert` and `lmproc verify` see it."""
        size = scaling(X="2.5E-07", Y="5E-07", Z="1E-06")
        path = self.put("slide.czi", scene(0, 2) + scene(1, 3) + scene(2, 5), before=size)
        with open(self.put("label.czi", [(picture(1, (50, 60)), {}, 0)], before=scaling(X="4E-05", Y="4E-05")), "rb") as f:
            label = f.read()
        with open(path, "ab") as f:
            for name in (b"Label", b"SlidePreview"):
                entry = b"A1".ljust(40, b"\0") + b"CZI".ljust(8, b"\0") + name.ljust(80, b"\0")
                f.write(segment("ZISRAWATTACH", (struct.pack("<i", len(label)).ljust(16, b"\0") + entry).ljust(256, b"\0") + label))
        version, *images = self.with_bioformats(path)
        self.assertEqual([i[0] for i in images], [38, 56, 92, 60, 60])
        for _, sizes, outcome, changes, expected, again, rows in images[:3]:
            self.assertEqual((sizes, outcome, expected, again, rows), ([0.25, 0.5, None], "ok", [0.25, 0.5, None], "ok", []))
        for _, sizes, outcome, changes, expected, again, rows in images[3:]:
            self.assertEqual((sizes, outcome, expected, again), ([None] * 3, "not_checked", [None] * 3, "not_checked"))
            self.assertIn("a picture of the label or of the whole slide", changes["Pixels.PhysicalSize(removed)"])
            self.assertEqual([(r["fact"], r["file_value"]) for r in rows],                             # `lmproc verify` fails for it
                             [("pixel size X (um) of an image for which none is known", "0.25")])
            self.assertTrue(rows[0]["outcome"].startswith("FAIL: a picture of the label or of the whole slide"), rows)
        self.assertEqual(images[0][3], {})
        if version == "9.0.0":                                    # it scales by the width of the first scene: 38 / 56 and 38 / 92
            for k, wrong in ((1, 0.25 * 38 / 56), (2, 0.25 * 38 / 92)):
                self.assertEqual(list(images[k][3]), ["Pixels.PhysicalSizeX(corrected)"])
                was, _, now, *_ = images[k][3]["Pixels.PhysicalSizeX(corrected)"].split()
                self.assertAlmostEqual(float(was), wrong)
                self.assertEqual(now, "0.25")

    def test_scenes_without_smaller_copies(self):
        """Bio-Formats 9.0.0 takes a scene for a smaller copy when it is much narrower than the one before it: 92 and 38 pixels, not 56 and 38."""
        size = scaling(X="2.5E-07", Y="5E-07", Z="1E-06")
        for tiles, wrong in (((5, 2), {1: 0.25 * 92 / 38}), ((3, 2), {}), ((2, 9, 3), {2: 0.25 * 164 / 56})):
            with self.subTest(tiles):
                blocks = [b for s, n in enumerate(tiles) for b in scene(s, n, smaller=False)]
                version, *images = self.with_bioformats(self.put(f"{len(tiles)}{tiles[0]}.czi", blocks, before=size))
                self.assertEqual([(i[1], i[2]) for i in images], [([0.25, 0.5, None], "ok")] * len(tiles))
                was = {k: float(i[3]["Pixels.PhysicalSizeX(corrected)"].split()[0]) for k, i in enumerate(images) if i[3]}
                self.assertEqual(set(was), set(wrong) if version == "9.0.0" else set())
                for k in was:
                    self.assertAlmostEqual(was[k], wrong[k])

    PALM = "<Experiment><ExperimentBlocks><AcquisitionBlock><MultiTrackSetup><TrackSetup><PalmSlider>true</PalmSlider></TrackSetup>" \
           "</MultiTrackSetup></AcquisitionBlock></ExperimentBlocks></Experiment>"
    LSM = '<CustomAttributes><LsmTag Name="Other">1</LsmTag><LsmTag Name="PALMSlider">1</LsmTag></CustomAttributes>'

    def seen(self, name, blocks, xml, **kw):
        """[(width, pixel sizes in the catalogue, those that `lmproc verify` expects, {axis: why not compared}), ...] of a file."""
        size = scaling(X="1E-07", Y="1E-07", Z="1E-06")
        path = self.put(name, blocks, before=xml + size, **kw)
        _, *images = self.with_bioformats(path)
        self.assertEqual([i[2] for i in images], ["ok" if any(i[1]) else "not_checked" for i in images])          # without any size there is nothing to check
        self.assertEqual([i[1] for i in images], [i[4] for i in images])
        return [[i[0], [v if v is None else round(v, 9) for v in i[1]], i[3]] for i in images]

    def test_a_calculated_image_that_is_stored_enlarged(self):
        """PALM: 20 x 24 pixels of the camera, stored as 40 x 72, beside the image of the camera. Bio-Formats gives the first the stored size
        only when the metadata say PALM and there are at most two blocks, and repeats the pixel size of the camera for it."""
        def palm(**at):
            return picture(1, (72, 40)), {**at, "X": (0, 20), "Y": (0, 24)}, 0
        right, camera = [0.05, 0.033333333, None], [0.1, 0.1, None]                  # 20 / 40 and 24 / 72 of the stated size
        for name, xml in (("setting", self.PALM), ("tag", self.LSM)):
            with self.subTest(name):
                (*first, changes), (*second, none) = self.seen("palm.czi", [palm(C=0), (picture(2), {"C": 1}, 0)], xml)
                self.assertEqual((first, second, none), ([40, right], [20, camera], {}))
                self.assertEqual(sorted(changes), ["Pixels.PhysicalSizeX(corrected)", "Pixels.PhysicalSizeY(corrected)"])
                self.assertIn("(the image is stored enlarged: 24 pixels as 72)", changes["Pixels.PhysicalSizeY(corrected)"])
        # without the mark there is one image of the size of the camera, and with a third block Bio-Formats goes by the camera too. It then reads the
        # tile, stored with 40 pixels in a row, as rows of 20, so the picture is displaced: refused (known issue 175)
        scenes = [palm(S=0, M=0), (picture(2, (72, 20)), {"S": 1, "M": 0, "X": 100}, 0), (picture(3, (72, 20)), {"S": 1, "M": 1, "X": 120}, 0)]
        three = [palm(C=0), (picture(2), {"C": 1}, 0), (picture(3), {"C": 2}, 0)]
        for name, tiles, xml in (("no mark.czi", three[:2], self.PALM.replace("true", "false")), ("scenes.czi", scenes, self.PALM), ("scenes 2.czi", scenes, ""),
                                 ("three channels.czi", three, self.PALM)):
            with self.subTest(name), self.assertRaisesRegex(Exception, "covers 20 x 24 pixels is stored with 40 x 72 pixels.*displaced rows"):
                self.seen(name, tiles, xml)

    def test_an_enlarged_image_of_which_the_file_does_not_tell_the_size(self):
        palm, camera = (picture(1, (72, 40)), {"C": 0, "X": (0, 20), "Y": (0, 24)}, 0), (picture(2, (72, 40)), {"C": 1}, 0)
        none = [None, None, None]                                                    # one plane has no distance to another (known issue 617)
        # both are stored with one size, and Bio-Formats makes one image of them
        [[*image, changes]] = self.seen("same.czi", [palm, camera], self.PALM)
        self.assertEqual((image, list(changes)), ([40, none], ["Pixels.PhysicalSize(removed)"]))
        self.assertIn("a localization microscope", changes["Pixels.PhysicalSize(removed)"])
        # the image gets the size of a smaller copy, and holds the first bytes of the whole one: refused (known issue 174)
        with self.assertRaisesRegex(Exception, "stored larger than it is .PALM.*rows are displaced"):
            self.seen("copy.czi", [palm, (picture(3, (36, 20)), {"C": 0, "X": (0, 20), "Y": (0, 24)}, 2)], self.PALM)
        # the list of the blocks cannot be read. Bio-Formats does not need it
        path = self.put("list.czi", [palm, (picture(2), {"C": 1}, 0)], before=self.PALM + scaling(X="1E-07", Y="1E-07", Z="1E-06"))
        with open(path, "r+b") as f:
            f.seek(32 + 52)
            f.write(struct.pack("<q", 0))
        _, *images = self.with_bioformats(path)
        self.assertEqual([i[1] for i in images], [none, none])
        # the same tiles in two files of one recording
        tiles = [{(20, 24, 40, 72)}, {(40, 72, 40, 72)}]
        with mock.patch("lmproc.czi_pixel_size.read_heads", side_effect=[{"blocks": 1, "stored": t} for t in tiles]):
            self.assertIsNone(scale_of(stored_sizes(path, ["a.czi", "a(1).czi"], 1), 40, 72))

    def test_the_mark_that_bio_formats_looks_for(self):
        for xml, want in ((self.PALM, True), (self.LSM, True), (self.LSM.replace("PALMSlider", "x"), False), (self.PALM.replace("true", "false"), False),
                          (self.PALM.replace("Track", "Other"), False), ("<CustomAttributes/>" + self.LSM, False), ("palm", False), ("<palm", True)):
            with self.subTest(xml):
                self.assertEqual(says_palm(f"<ImageDocument><Metadata>{xml}</Metadata></ImageDocument>"), want)


if __name__ == "__main__":
    unittest.main()
