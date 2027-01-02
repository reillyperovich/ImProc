"""Purpose : tests for lines of the second decoders of .oir and .vsi (lmproc/second_decode.py, ImProc's own readers) in which a small fault
            changed no result of the tests before. Each test was seen to pass on the code as it is and to fail with the fault that its
            comment names.
Inputs  : none; every file is made up here with the builders of vendor_files, test_second_decoder_vendors and test_second_decoder_vsi.
Outputs : none outside a temporary folder.
Run     : cd tests/lmproc && PYTHONPATH=../..:.:qc python -m unittest test_second_decoder_small_faults
Credit  : Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import struct
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_second_decoder_vendors as vendors  # noqa: E402
import test_second_decoder_vsi as vsi  # noqa: E402

ROW = 40          # bytes of one row of the made-up .oir: 20 pixels of 2 bytes


class OirSmallFaults(vendors.Oir):
    """2 x 2 x 3 planes (T, C, Z) of 24 rows x 20 columns, uint16, in blocks of 10 rows: rows 0-9, 10-19 and 20-23 of each plane."""

    def data(self):
        with open(self.write(self.blocks(self.a)), "rb") as fh:
            return fh.read()

    def test_reference_images_are_left_out(self):
        # fault: startswith("REF_") -> startswith("REF_X")
        blocks = self.blocks(self.a)
        ref = [("REF_" + name, offset, bytes(len(data))) for name, offset, data in blocks[:2]]      # zeros under the name of plane 1
        rec = self.same(self.write(ref + blocks + ref), self.a, facts=self.facts)
        self.assertEqual((rec["planes"], rec["oir_planes"]), (12, {"T": 2, "L": 1, "Z": 3, "C": 2}))

    def test_blocks_that_do_not_stand_in_the_order_of_their_rows(self):
        # fault: the blocks of a plane are no longer sorted by their offset in the plane
        blocks = self.blocks(self.a)[::-1]                      # rows 20-23 of the last plane first
        rec = self.same(self.write(blocks), self.a, facts=self.facts)
        self.assertEqual(rec["planes"], 12)
        del blocks[1]                                           # rows 10-19 of T 1, Z 2, C 1 are not in the file

        def hole(a):
            a[1, 1, 2, 10:20] = 0
        rec = self.same(self.write(blocks, name="h.oir"), self.a, edit=hole, facts=self.facts, warning="Z 2 C 1 T 1 (rows 10 to 19 missing)")
        self.assertEqual(rec["planes_incomplete"], 1)

    def test_a_block_whose_name_states_more_or_fewer_bytes_than_it_has(self):
        # fault: bytes_ != length -> bytes_ < length. The first block has 10 rows x 40 bytes = 400 bytes.
        data, uid = self.data(), self.blocks(self.a)[0][0].encode("ascii")
        k = data.index(uid)                                     # the name follows: length, type 3, offset, bytes, length of the name
        self.assertEqual(struct.unpack_from("<IIIII", data, k - 20), (len(uid) + 12, 3, 0, 400, len(uid)))
        for stated in (401, 399):
            with open(self.path("b.oir"), "wb") as fh:
                fh.write(data[:k - 8] + struct.pack("<I", stated) + data[k - 4:])
            rec = self.not_compared(f"has 400 bytes and should give {stated}: compressed pixels are not known", self.path("b.oir"), self.a, facts=self.facts)
            self.assertIsNone(rec["passed"])

    def test_a_file_cut_at_and_just_before_the_end_of_the_last_row(self):
        # faults: size - at - 8 -> size - at - 9 (the bytes that the file holds of a block); max(end, stated) -> min(end, stated)
        data = self.data()
        behind = data.rindex(self.a[-1, -1, -1, -1].tobytes()) + ROW          # the byte behind the last row of the last plane
        short = f"is cut short: it should have {len(data):,} bytes and has "
        # (bytes cut off, status, rows named as missing): 1 to 40 bytes take row 23, the 41st takes row 22 too
        for cut, status, rows in ((0, "identical", ""), (1, "MISMATCH", "rows 23 missing"), (ROW, "MISMATCH", "rows 23 missing"),
                                  (ROW + 1, "MISMATCH", "rows 22 to 23 missing")):
            with self.subTest(cut=cut):
                with open(self.path(f"cut{cut}.oir"), "wb") as fh:
                    fh.write(data[:behind - cut])
                rec = self.decode(self.path(f"cut{cut}.oir"), self.a, facts=self.facts)
                self.assertEqual((rec["status"], rec["n_mismatched"], rec.get("planes_incomplete", 0)), (status, int(cut > 0), int(cut > 0)), rec)
                self.assertIn(short + f"{behind - cut:,}", rec["warning"])
                if cut:
                    self.assertIn(f"Z 2 C 1 T 1 ({rows})", rec["warning"])
                else:
                    self.assertNotIn("missing", rec["warning"])


class VsiSmallFaults(vsi.Vsi):
    """Tiles of 16 x 12 pixels, not compressed."""

    def test_fewer_planes_in_the_file_than_bio_formats_gives(self):
        # fault: there != n -> there > n
        a, b = (self.r.integers(0, 200, (12, 16), "uint8") for _ in range(2))
        self.put([vsi.image(1, 16, 12, "Z")], {1: vsi.ets({(0,): a})})
        rec = self.decode([a, b], [(0, 0, 0), (1, 0, 0)], Z=2)
        self.assertEqual((rec["status"], rec["passed"]), ("not compared", None), rec)
        self.assertIn("the file holds 1 plane(s) along Z, and Bio-Formats gives 2", rec["reason"])
        self.assertIn("look at the image", rec["warning"])

    def test_fewer_samples_in_the_file_than_bio_formats_gives(self):
        # fault: samples != its["samples"] -> samples < its["samples"]
        a = self.r.integers(0, 200, (12, 16), "uint8")
        self.put([vsi.image(1, 16, 12)], {1: vsi.ets({(): a})})
        rec = self.decode([np.dstack([a, a, a])])
        self.assertEqual((rec["status"], rec["passed"]), ("not compared", None), rec)
        self.assertIn("the file holds 1 sample(s) per pixel, and Bio-Formats gives 3", rec["reason"])

    def test_a_tile_outside_the_image_does_not_stand_for_a_missing_one(self):
        # fault: k[0] < self.columns -> k[0] <= self.columns. The image is 32 pixels wide (2 columns of tiles); the file holds columns 0 and 2.
        w = self.r.integers(1, 200, (12, 48), "uint8")
        self.put([vsi.image(1, 32, 12)], {1: vsi.ets({(): w}, without={((), 1, 0)})})
        seen = w[:, :32].copy()
        seen[:, 16:] = 0                                        # the background that the file states
        rec = self.decode([seen])
        self.assertEqual((rec["status"], rec["planes_incomplete"], rec["tiles_outside_the_image"]), ("identical", 1, 1), rec)
        self.assertIn("Z 0 C 0 T 0 (1 of 2 tiles missing)", rec["warning"])
        self.put([vsi.image(1, 32, 12)], {1: vsi.ets({(): w})})                # all three columns: nothing is missing
        rec = self.decode([w[:, :32]])
        self.assertEqual((rec["status"], rec["tiles_outside_the_image"]), ("identical", 1), rec)
        self.assertNotIn("warning", rec)


def load_tests(loader, tests, pattern):
    """Only the tests of this file: the classes they build on are collected in their own files."""
    suite = unittest.TestSuite()
    for case in (OirSmallFaults, VsiSmallFaults):
        suite.addTests(loader.loadTestsFromNames([n for n in case.__dict__ if n.startswith("test_")], case))
    return suite


if __name__ == "__main__":
    unittest.main()
