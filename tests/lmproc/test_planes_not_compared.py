"""A plane that no second reader compared is never counted as confirmed, whatever a file holds (lmproc.verify.second_decoder_check).

A stand-in reader gives, by chance, for each plane: the right pixels, wrong ones, nothing, damaged data, a plane that cannot be compared, a plane at
another place, or it stops. The verdict is compared with what the stand-in did. No Java is needed.
Run: python -m unittest discover -s tests/lmproc -p test_planes_not_compared.py
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import hashlib
import os
import random
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from lmproc import second_decode as S                                      # noqa: E402
from lmproc import verify as V                                             # noqa: E402

SHAPE = 4, 5


def plane(i, wrong=False):
    a = np.arange(20, dtype="uint16").reshape(SHAPE) + 100 * (i + 1)
    a[2, 3] += wrong
    return a


def reader(fates, visited=None):
    """A SecondReader whose plane i has the fate fates[i]; visited: the indices that it goes through, all by default."""
    class StandIn(S.SecondReader):
        library, dtype = "json", np.dtype("uint16")

        def open(self, **_):
            pass

        def close(self):
            pass

        def order(self):
            return range(len(self.zct)) if visited is None else visited

        def rows(self, i):
            fate = fates[i]
            if fate == "stops":
                raise RuntimeError("the reader stopped")
            if fate == "damaged":
                raise S.Unreadable(f"plane {i} is damaged")
            if fate == "undecided":
                raise S.NotCompared(f"plane {i} cannot be compared")
            return None if fate in ("absent", "made up") else [plane(i, wrong=fate in ("wrong", "displaced"))]

        def displaced(self, i, sha):
            return "2 pixels" if fates[i] == "displaced" else ""
    return StandIn


def check(fates, visited=None):
    zct = [(0, 0, i) for i in range(len(fates))]
    given = [np.zeros(SHAPE, "uint16") if f == "absent" else plane(i) for i, f in enumerate(fates)]        # what Bio-Formats gives
    info = {"pixel_type": "uint16", "size_x": 5, "size_y": 4, "size_z": 1, "size_c": 1, "size_t": len(fates), "rgb_channel_count": 1}
    with mock.patch.dict(S.READERS, {".oib": reader(fates, visited)}):
        return V.second_decoder_check("a.oib", ".oib", info, zct, [hashlib.sha256(a.tobytes()).hexdigest() for a in given])


class PlanesNotCompared(unittest.TestCase):
    def test_the_verdict_on_random_series(self):
        r = random.Random(20261230)
        seen = {"identical": 0, "MISMATCH": 0, "not compared": 0}
        for k in range(1500):
            few = r.sample(["wrong", "absent", "made up", "damaged", "undecided", "displaced", "stops"], r.choice([0, 1, 1, 2, 3]))
            fates = [r.choice([*few, "right", "right"]) for _ in range(r.randrange(1, 9))]
            rec = check(fates)
            seen[rec["status"]] += 1
            upto = fates[: fates.index("stops")] if "stops" in fates else fates               # nothing is known of the planes behind it
            with self.subTest(k, fates=fates):
                if {"wrong", "made up"} & set(upto):
                    self.assertIs(rec["passed"], False)
                elif {"damaged", "undecided", "stops"} & set(fates):
                    self.assertIsNone(rec["passed"])                                           # never "ok" with a plane that nobody compared
                    self.assertTrue(rec["reason"])
                elif set(fates) == {"absent"}:
                    self.assertIsNone(rec["passed"])
                else:
                    self.assertIs(rec["passed"], True)
                self.assertEqual(rec.get("planes_not_recorded", 0), upto.count("absent") + upto.count("made up"))
                self.assertEqual(rec.get("planes_unreadable", 0), upto.count("damaged"))
                self.assertEqual(rec.get("planes_displaced", 0), upto.count("displaced"))
                if {"absent", "displaced"} & set(upto):
                    self.assertIn("planes", rec["warning"])
        self.assertGreater(min(seen.values()), 150, seen)

    def test_a_reader_that_leaves_planes_out_without_a_word(self):
        self.assertIs(check(["right"] * 4)["passed"], True)
        rec = check(["right"] * 4, visited=[0, 1, 3])
        self.assertEqual((rec["passed"], rec["status"]), (None, "not compared"))
        self.assertIn("compared or counted 3 of the 4 planes", rec["reason"])
        self.assertIs(check(["right", "wrong", "right"], visited=[0, 1])["passed"], False)      # a disagreement stands
        for ext, name in ((".lif", "second_decode_lif"), (".nd2", "second_decode_nd2"), (".ims", "second_decode_ims")):
            for planes, passed in ((3, True), (2, None)):
                rec = {"decoder": "x 1", "status": "identical", "passed": True, "reason": "", "planes": planes, "chunks_not_stored": 0}
                with self.subTest(ext, planes=planes), mock.patch.object(V, name, return_value=rec):
                    self.assertIs(V.second_decoder_check("a" + ext, ext, {}, [(0, 0, k) for k in range(3)], ["1"] * 3)["passed"], passed)


if __name__ == "__main__":
    unittest.main()
