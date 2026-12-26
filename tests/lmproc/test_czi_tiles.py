"""lmproc/czi_tiles.py: .czi mosaics of which Bio-Formats gives one tile only.

Run:     python -m unittest tests.lmproc.test_czi_tiles          (from the root of the repository)
Needs:   numpy; the last test also Bio-Formats (the lmproc environment), else it is skipped
The files are written here byte by byte (tests/lmproc/test_czi_names.py). Credit: Reilly Perovich,
https://orcid.org/0009-0002-2767-9060
"""
import itertools
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [ROOT, HERE]
from lmproc.convert import czi_of_one_tile                              # noqa: E402
from lmproc.czi_tiles import tiles_left_out                             # noqa: E402
from test_czi_names import picture, segment, write_czi                  # noqa: E402


def mosaic(scenes, tiles, step=18, smaller=False, **first):
    """Scenes of a row of tiles of 20 x 24 pixels, 18 apart; first: {axis: its number}, the same for all tiles."""
    blocks = [(picture(100 * s + m), {"S": s, "M": m, "X": 1000 * s + step * m, **first}, 0) for s, m in itertools.product(range(scenes), range(tiles))]
    width = step * (tiles - 1) + 20
    return blocks + [(picture(s, (12, width // 2)), {"S": s, "X": (1000 * s, width), "Y": (0, 24), **first}, 2) for s in range(scenes) if smaller]


class Tiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def put(self, name, blocks, **kw):
        write_czi(os.path.join(self.tmp, name), blocks, **kw)
        return os.path.join(self.tmp, name)

    def test_one_tile_instead_of_the_mosaic(self):
        p, said = self.put("a.czi", mosaic(2, 2)), "Bio-Formats gives an image of 20 x 24 pixels, which is one tile, and leaves the others out: the "
        said += "file holds up to 2 tiles in a plane, 38 x 24 pixels, and "
        self.assertEqual(tiles_left_out(p, [p], [(20, 24)] * 2), said + 'no image pyramid. In ZEN, run "Split Scenes (Write files)" or '
                         '"Generate Image Pyramid" on it, and convert the new file instead')
        self.assertIn("one tile", tiles_left_out(p, [], [(20, 24)] * 2))                 # Bio-Formats names no file
        self.assertEqual(tiles_left_out(p, [p], [(38, 24)] * 2), "")
        p = self.put("b.czi", mosaic(1, 2, C=1))                                         # one scene cannot be split
        self.assertEqual(tiles_left_out(p, [p], [(20, 24)]), said + 'no image pyramid. In ZEN, run "Generate Image Pyramid" on it, and convert '
                         "the new file instead")
        p = self.put("c.czi", mosaic(1, 2, C=1, smaller=True))
        self.assertEqual(tiles_left_out(p, [p], [(20, 24)]), said + "an image pyramid that Bio-Formats does not use. Export the image from ZEN "
                         "instead")

    def test_a_scene_of_one_tile_before_a_mosaic(self):
        p = self.put("a.czi", mosaic(1, 1) + [(picture(m), {"S": 2, "M": m, "X": 900 + 18 * m}, 0) for m in range(3)])
        self.assertEqual(tiles_left_out(p, [p], [(20, 24), (1, 1), (56, 24)]), "")               # Bio-Formats gives an image for scene 1 too

    def test_each_tile_an_image_of_its_own(self):
        """Bio-Formats does this with several acquisitions (B) or angles (V), but only when all tiles have one size."""
        for axis in "BV":
            for width in (20, 18):
                p = self.put(f"{axis}{width}.czi", [(picture(m, (24, (20, width)[m])), {axis: k, "M": m, "X": 20 * m}, 0) for k in (0, 1) for m in (0, 1)])
                self.assertEqual(bool(tiles_left_out(p, [p], [(20, 24)] * 4)), width == 18, axis)
                self.assertIn("one tile", tiles_left_out(p, [p], [(20, 24)] * 2))

    def test_tiles_that_lie_one_below_the_other(self):
        p = self.put("a.czi", [(picture(k), {"M": k, "Y": 22 * k, "C": 1}) for k in range(3)])
        self.assertIn("20 x 68 pixels", tiles_left_out(p, [p], [(20, 24)]))
        self.assertEqual(tiles_left_out(p, [p], [(20, 68)]), "")

    def test_a_single_tile_that_moves_is_no_mosaic(self):
        p = self.put("a.czi", [(picture(t), {"T": t, "X": 3 * t}) for t in range(5)])
        self.assertEqual(tiles_left_out(p, [p], [(20, 24)]), "")

    def test_a_file_whose_blocks_cannot_be_listed(self):
        p = os.path.join(self.tmp, "a.czi")
        with open(p, "wb") as f:
            f.write(b"ZISRAWFILE" + b"\0" * 90)
        self.assertEqual(tiles_left_out(p, [p], [(20, 24)] * 2), "")

    def test_the_tiles_of_a_recording_in_several_files(self):
        blocks = mosaic(2, 2)
        files = [self.put("a.czi", blocks[::2]), self.put("a (1).czi", blocks[1::2])]
        self.assertIn("one tile", tiles_left_out(files[0], files, [(20, 24)] * 2))
        self.assertEqual(tiles_left_out(files[0], files[:1], [(20, 24)] * 2), "")          # one tile in a scene
        alone = self.put("b.czi", mosaic(1, 2)[:1], elsewhere=mosaic(1, 2)[1:])
        self.assertEqual(tiles_left_out(alone, [alone], [(20, 24)]), "")                   # the other tile is in a file that is not there

    def converted(self, p, sizes, **of_record):
        """Rows of the catalogue for the images of a file, and the records of their conversion."""
        rows = [{"path": p, "series": s, "size_x": w, "size_y": 24, "name": name, "out_base": f"a{s}",
                 "out_tif": os.path.join(self.tmp, "tif", f"a{s}.ome.tif")} for s, (w, name) in enumerate(sizes)]
        os.makedirs(os.path.join(self.tmp, "meta"), exist_ok=True)
        for r in rows:
            with open(os.path.join(self.tmp, "meta", r["out_base"] + ".conversion.json"), "w") as f:
                json.dump({"status": "ok", "source": p, "source_series": r["series"], "source_used_files_sha256": {p: "1"}, **of_record}, f)
        return rows

    def test_the_images_of_an_earlier_version_are_named(self):
        p = self.put("a.czi", mosaic(2, 2))
        rows = self.converted(p, [(20, ""), (20, ""), (700, "label image"), (900, "macro image")])
        self.assertEqual(czi_of_one_tile(rows, rows), rows[:2])                             # not the pictures of the label and of the slide
        self.assertEqual(czi_of_one_tile(rows[1:2], rows), rows[1:2])                       # --match-base, --limit
        os.remove(os.path.join(self.tmp, "meta", "a0.conversion.json"))
        self.assertEqual(czi_of_one_tile(rows[:1], rows), [])                              # not converted
        self.assertEqual(czi_of_one_tile(rows, rows), rows[1:2])
        os.remove(p)
        self.assertEqual(czi_of_one_tile(rows, rows), [])

    def test_right_images_are_not_named(self):
        p = self.put("a.czi", mosaic(1, 1) + [(picture(m), {"S": 1, "M": m, "X": 900 + 18 * m}, 0) for m in range(3)])
        rows = self.converted(p, [(20, ""), (56, "")])
        self.assertEqual(czi_of_one_tile(rows, rows) + czi_of_one_tile(rows[:1], rows), [])       # also when only the image of one tile is selected
        p = self.put("b.czi", mosaic(2, 2, smaller=True))                                   # the file was replaced after `catalog`
        rows = self.converted(p, [(20, ""), (20, "")], series_info={"size_x": 38, "size_y": 24})
        self.assertEqual(czi_of_one_tile(rows, rows), [])

    def test_bio_formats_leaves_tiles_out(self):
        """Source refuses the files of which Bio-Formats is known to give one tile, and reads those beside them."""
        try:
            import jpype                                          # noqa: F401
            from lmproc import bf
            bf.find_bioformats_jar()
        except Exception as e:
            self.skipTest(f"no Bio-Formats here: {e}")
        files = {"2 of 2": mosaic(2, 2), "3 of 3": mosaic(3, 3), "channel 1 only": mosaic(1, 2, C=1), "2 of 3": mosaic(2, 3), "3 of 2": mosaic(3, 2),
                 "2 of 2, pyramid": mosaic(2, 2, smaller=True), "1 of 2": mosaic(1, 2)}
        files = [self.put(n + ".czi", b) for n, b in files.items()]
        with open(self.put("picture.czi", [(picture(1, (50, 60)), {}, 0)]), "rb") as f:
            pictures = [(name, f.seek(0) or f.read()) for name in (b"Label", b"SlidePreview")]
        for n, b in (("2 of 2, label and overview", mosaic(2, 2)), ("channel 1 only, label and overview", mosaic(1, 2, C=1))):
            files.append(self.put(n + ".czi", b))
            with open(files[-1], "ab") as f:
                for name, data in pictures:
                    entry = b"A1".ljust(40, b"\0") + b"CZI".ljust(8, b"\0") + name.ljust(80, b"\0")
                    f.write(segment("ZISRAWATTACH", (struct.pack("<i", len(data)).ljust(16, b"\0") + entry).ljust(256, b"\0") + data))
        code = ("import sys; sys.path.insert(0, sys.argv[1])\nfrom lmproc import bf\nfor p in sys.argv[2:]:\n    try:\n"
                "        with bf.Source(p) as s: print('READ', s.series_count, s.series_info(0)['size_x'])\n"
                "    except bf.OtherRecording as e: print('REFUSED', e)\n")
        r = subprocess.run([sys.executable, "-c", code, ROOT, *files], capture_output=True, text=True)
        said = [x for x in r.stdout.splitlines() if x.startswith(("READ", "REFUSED"))]
        self.assertEqual(len(said), 9, r.stdout + r.stderr[-2000:])
        for line in said[:3] + said[7:]:
            self.assertIn("20 x 24 pixels, which is one tile", line)
        self.assertEqual(said[3:7], ["READ 2 56", "READ 3 38", "READ 2 38", "READ 1 38"])


if __name__ == "__main__":
    unittest.main()
