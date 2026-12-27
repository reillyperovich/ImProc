# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""lmproc/czi_photos.py: the photos of the label and of the whole slide in a .czi, of which Bio-Formats can give a part only.

Run:     python -m unittest tests.lmproc.test_czi_photos         (from the root of the repository)
Needs:   numpy; the tests that say so also Bio-Formats (the lmproc environment), else they are skipped
The files are written here byte by byte (tests/lmproc/test_czi_names.py). Credit: Reilly Perovich,
https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import json
import os
import shutil
import struct
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [ROOT, HERE]
from lmproc.czi_photos import Photo, cut_photo, photos, photos_not_given                         # noqa: E402
from test_cli_strict import filled                                       # noqa: E402
from test_czi_names import picture, segment, write_czi                  # noqa: E402
from test_failed_conversions import java_missing                         # noqa: E402

SCAN = [(picture(9), {}, 0)]                                            # 20 x 24 pixels


def tiles(*places, **more):
    """Tiles of 20 x 24 pixels of a mosaic, at these places (X, Y)."""
    return [(picture(k), {"X": x, "Y": y, "M": k, **more}, 0) for k, (x, y) in enumerate(places)]


class Photos(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def put(self, name, *attached, scan=SCAN):
        """A .czi with attachments: (name, the tiles of a small .czi, or bytes), ..."""
        path, small, places = os.path.join(self.tmp, name), os.path.join(self.tmp, "small.czi"), []
        write_czi(path, scan)
        with open(path, "ab") as f:
            for label, content in attached:
                if not isinstance(content, bytes):
                    write_czi(small, content)
                    with open(small, "rb") as s:
                        content = s.read()
                entry = (b"A1".ljust(12, b"\0") + struct.pack("<qi", f.tell(), 0) + b"\3" * 16 + b"CZI".ljust(8, b"\0")
                         + label.encode().ljust(80, b"\0"))
                places.append(entry)
                f.write(segment("ZISRAWATTACH", (struct.pack("<i", len(content)).ljust(16, b"\0") + entry).ljust(256, b"\0") + content))
            at = f.tell()
            f.write(segment("ZISRAWATTDIR", struct.pack("<i", len(places)).ljust(256, b"\0") + b"".join(places)))
        with open(path, "r+b") as f:
            f.seek(32 + 72)
            f.write(struct.pack("<q", at))
        return path

    def test_the_size_of_the_whole_photo(self):
        path = self.put("a.czi", ("Thumbnail", b"\xff\xd8 a JPEG"), ("Label", SCAN), ("SlidePreview", tiles((0, 0), (18, 0), (18, 22))),
                        ("SlidePreview", SCAN))                         # Bio-Formats takes the first one of a name
        self.assertEqual(photos(path), {"label image": Photo(20, 24, 1, 1, ""), "macro image": Photo(38, 46, 3, 1, "")})
        info = dict(name="macro image", size_x=38, size_y=46, image_count=1)
        self.assertEqual(cut_photo(path, info), "")
        self.assertEqual(cut_photo(path, {**info, "size_x": 20}), "Bio-Formats gives a part of the photo of the whole slide only: 20 x 46 pixels. "
                                                                  "The file holds 38 x 46 pixels in 3 tile(s)")
        self.assertIn("20 x 46", cut_photo(path, {k: str(v) for k, v in {**info, "size_x": 20}.items()}))       # a row of the catalogue
        self.assertIn("gives the photo of the whole slide with a border that is not in the file: 48 x 46", cut_photo(path, {**info, "size_x": 48}))
        for other in ({**info, "name": "a scan"}, {**info, "name": None}, {**info, "name": float("nan")}):
            self.assertEqual(cut_photo(path, other), "")
        self.assertEqual(cut_photo("a.vsi", {**info, "size_x": 20}), "")                  # no Zeiss file, and it is not read
        self.assertEqual(photos_not_given(path, {"", "label image", "macro image"}), [])
        self.assertEqual(photos_not_given(path, {"", "label image"}), ["the file holds the photo of the whole slide (38 x 46 pixels), of which "
                                                                       "Bio-Formats gives no image, so there is none in the output"])

    def test_a_photo_of_which_nothing_is_known(self):
        info = dict(name="label image", size_x=20, size_y=24, image_count=1)
        write_czi(os.path.join(self.tmp, "none.czi"), SCAN)
        none, broken = os.path.join(self.tmp, "none.czi"), self.put("broken.czi", ("Label", b"no .czi"))
        self.assertEqual((photos(none), photos_not_given(none, set())), ({}, []))
        self.assertIn("it is not in the list of the attachments", cut_photo(none, info))
        self.assertIn("ValueError: not a whole .czi file", cut_photo(broken, info))
        whole = self.put("whole.czi", ("Label", SCAN))
        with open(whole, "r+b") as f:                                    # the list of the attachments is cut
            f.truncate(os.path.getsize(whole) - 300)
        self.assertIn("the list of its attachments is not whole", cut_photo(whole, info))
        self.assertEqual(photos_not_given(whole, set()), [])

    def whole_run(self):
        """(configuration, run, images) for the source folder src/. Skips the test without Bio-Formats."""
        why = java_missing()
        if why:
            self.skipTest(why)
        from lmproc import bf, cli
        bf.start_jvm("512m")
        folder = os.path.join(self.tmp, "src")
        os.makedirs(folder)
        cfg, config = filled(self.tmp), os.path.join(self.tmp, "pipeline.yaml")
        cfg["sources"], cfg["tiff"]["threads"], cfg["undated"] = [folder], 2, {"action": "convert"}
        with open(config, "w", encoding="utf8") as fh:
            yaml.safe_dump(cfg, fh)

        def run(steps="catalog,convert"):
            """(exit code, {(source, series): (status, reason)}, what was printed)"""
            out, records = io.StringIO(), {}
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = cli.main(["--config", config, "--steps", steps])
            for d, _, names in os.walk(cfg["output_root"]):
                for n in names:
                    if n.endswith(".conversion.json") and "_superseded" not in d:
                        with open(os.path.join(d, n), encoding="utf8") as fh:
                            r = json.load(fh)
                        name = os.path.splitext(os.path.basename(r["source"]))[0]
                        records[name, r["source_series"]] = r["status"], r.get("reason", "")
            return code, records, out.getvalue()

        def images():
            return {n: os.path.join(d, n) for d, _, names in os.walk(cfg["output_root"]) for n in names if n.endswith(".ome.tif") and "_superseded" not in d}

        return cfg, run, images

    def test_the_whole_run(self):
        """With Bio-Formats: `catalog` and `convert` over what an earlier version wrote, another run, and `lmproc verify`."""
        cfg, run, images = self.whole_run()
        import pandas as pd
        import tifffile
        from lmproc import verify_cli
        folder, tile = cfg["sources"][0], [picture(k) for k in range(4)]
        two_scenes = [(t, {"S": k // 2, "M": k % 2, "X": 100 * (k // 2) + 18 * (k % 2)}, 0) for k, t in enumerate(tile)]
        self.put("src/cut.czi", ("Label", tiles((0, 0), (18, 0), (0, 22))), ("SlidePreview", two_scenes))
        self.put("src/colours.czi", ("SlidePreview", [(t, {"C": k}, 0) for k, t in enumerate(tile[:3])]))
        self.put("src/over.czi", ("SlidePreview", [(t, {"S": k}, 0) for k, t in enumerate(tile[:2])]))      # two scenes at one place
        self.put("src/none.czi", ("SlidePreview", [(t, {"T": k}, 0) for k, t in enumerate(tile[:2])]))

        with mock.patch("lmproc.jobs.cut_photo", return_value=""), mock.patch("lmproc.catalog.cut_photo", return_value=""):       # 1.4.0
            code, records, said = run()
        self.assertEqual((code, {s for s, _ in records.values()}, len(records), len(images())), (0, {"ok"}, 8, 8), said)
        old = {n: p for n, p in images().items() if "macro" in n}
        self.assertEqual(len(old), 3)
        for n, path in old.items():
            with tifffile.TiffFile(path) as tf:
                planes = tf.asarray().reshape(-1, 24, 20)
            source, k = ("colours.czi", 1) if "colours" in n else ("over.czi", 1) if "over" in n else ("cut.czi", 2)
            self.assertEqual(len(planes), 3 if "colours" in n else 1)
            self.assertTrue(all((p == planes[0]).all() for p in planes))                      # the first channel, three times
            why = io.StringIO()
            with contextlib.redirect_stdout(why), contextlib.redirect_stderr(why):
                code = verify_cli.main(["--source", os.path.join(folder, source), "--series", str(k), "--ome-tiff", path, "--out", self.tmp])
            self.assertEqual(code, 2, why.getvalue())
            self.assertIn("Nothing was compared with it", why.getvalue())

        parts = {"cut": "Bio-Formats gives a part of the photo of the whole slide only: 20 x 24 pixels. The file holds 138 x 24 pixels in 4 tile(s)",
                 "colours": "the file holds 3 planes of the photo of the whole slide, and Bio-Formats gives the first one only, 3 times",
                 "over": "the file holds 2 planes of the photo of the whole slide, and Bio-Formats gives the first one only"}
        for n, steps in enumerate(("convert", "catalog,convert")):                            # the catalogue of the earlier version; a new one
            with self.subTest(steps):
                code, records, said = run(steps)
                self.assertEqual(code, 1, said)
                refused = {k: v for k, v in records.items() if v[0] != "ok"}
                self.assertEqual(refused, {(k, 2 if k == "cut" else 1): ("REFUSED_CUT_PHOTO", v) for k, v in parts.items()})
                self.assertEqual((len(records), len(images())), (8, 5))                       # the scans and the label are there
                for v in parts.values():
                    self.assertIn(f"{v}. No image is made of this photo", said)
                self.assertEqual(said.count("that an earlier version made is now in _superseded/"), 3 * (n == 0))
        files = pd.read_csv(os.path.join(cfg["work_dir"], "catalog_files.csv"), keep_default_na=False).set_index("name").reason
        self.assertEqual({k: files[k + ".czi"] for k in parts}, {k: v + "; no image is made of it" for k, v in parts.items()})
        missing = "the file holds the photo of the whole slide (20 x 24 pixels), of which Bio-Formats gives no image, so there is none in the output"
        self.assertEqual(files["none.czi"], missing)
        self.assertIn("none.czi: " + missing, said)
        os.rename(os.path.join(folder, "cut.czi"), os.path.join(self.tmp, "cut.czi"))                    # the source file is gone
        code, records, said = run("convert")
        self.assertEqual((code, len(images()), records["cut", 1][0]), (1, 5, "ok"), said)
        self.assertEqual(said.count("whether this photo of a slide is whole could not be checked: "), 1)       # the label; the other is refused already

    def test_another_file_under_the_same_name(self):
        """`convert` with the catalogue of the earlier file makes nothing, and says so; after `catalog`, what counts is the file that is there now."""
        cfg, run, images = self.whole_run()
        whole, cut = [(np.arange(24 * 138, dtype="uint8").reshape(24, 138), {}, 0)], [
            (picture(k), {"S": k // 2, "M": k % 2, "X": 100 * (k // 2) + 18 * (k % 2)}, 0) for k in range(4)]
        for before, now, status in ((whole, cut, "REFUSED_CUT_PHOTO"), (cut, SCAN, "ok"), (SCAN, whole, "ok")):
            with self.subTest(status):
                self.put("src/x.czi", ("SlidePreview", before))
                run()
                self.put("src/x.czi", ("SlidePreview", now))
                code, records, said = run("convert")
                self.assertEqual((code, len(images())), (1, 0), said)
                self.assertIn("run catalog, then this step again", said)
                code, records, said = run("catalog,convert")
                self.assertEqual((code, records["x", 0][0], records["x", 1][0], len(images())),
                                 (0, "ok", "ok", 2) if status == "ok" else (1, "ok", status, 1), said)

    def test_a_small_photo_in_colour(self):
        """`catalog` skips it as a thumbnail, so its row has no name for an image; that stopped the run after `convert` up to 1.4.0."""
        cfg, run, images = self.whole_run()
        self.put("src/x.czi", ("SlidePreview", [(np.arange(60 * 80 * 3, dtype="uint8").reshape(60, 80, 3), {}, 0)]))
        code, records, said = run()
        self.assertEqual((code, {k: v[0] for k, v in records.items()}, len(images())), (0, {("x", 0): "ok"}, 1), said)


if __name__ == "__main__":
    unittest.main()
