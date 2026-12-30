# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/test_known_answers.py -- measures of SEmProc and vEmProc on small inputs whose answer can be found with pencil and paper.

Purpose
    test_fixed_numbers.py holds the numbers of whole runs still, but in its data some measures have no choice: no pixel of value 0, equal distances
    between the slices, a detector that is never wrong. Here the inputs are made so that these cases occur, and the expected value stands
    beside each with its calculation.
How to run (repository root, environment-emproc.yml)
    python -m unittest discover -s tests/emproc -t . -p test_known_answers.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import importlib.util
import io
import sys
import tempfile
import unittest
import warnings
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from emproc.sem import quality  # noqa: E402


def load_synth():
    """tests/emproc/vem/synth.py by its file (tests/emproc would hide the package emproc on the path)."""
    name = "emproc_promises_vem_synth"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ROOT / "tests" / "emproc" / "vem" / "synth.py")
        sys.modules[name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules[name])
    return sys.modules[name]


class TestQuality(unittest.TestCase):
    def test_shares_of_the_darkest_and_the_brightest_value(self):
        a = np.full((20, 50), 90, np.uint8)
        a[0, :30] = 0
        a[5, :10] = 255
        q = quality.measures(a)
        self.assertEqual((q["zero_count"], q["saturated_count"]), (30, 10))
        self.assertAlmostEqual(q["zero_fraction"], 30 / 1000)
        self.assertAlmostEqual(q["saturated_fraction"], 10 / 1000)
        self.assertAlmostEqual(q["mean"], (960 * 90 + 10 * 255) / 1000)

    def test_noise_leaves_out_pixels_at_either_end_of_the_range(self):
        """Noise of 5. Each of 1,200 pixels at an end of the range spoils the nine windows that hold it."""
        for value in (0, 255):
            a = np.random.default_rng(1).normal(120, 5, (200, 200)).round().astype(np.uint8)
            whole = quality.noise_sigma(a)
            self.assertAlmostEqual(whole, 5, delta=.15)
            k = np.random.default_rng(2).permutation(a.size)[:1200]
            a.flat[k] = value
            self.assertAlmostEqual(quality.noise_sigma(a), 5, delta=.15, msg=value)
            a.flat[k] = np.random.default_rng(3).integers(20, 80, len(k))       # as many odd pixels of many values: nothing says that they are clipped
            self.assertGreater(quality.noise_sigma(a), 6)

    def test_noise_on_a_saddle(self):
        """z = 10 x^2 y^2 has the same second difference in both directions, 10 * 2 * 2 = 40, at every pixel: a middle that is not 0 is no noise."""
        y, x = np.mgrid[-30:31, -30:31].astype(float)
        self.assertAlmostEqual(quality.noise_sigma(10 * x ** 2 * y ** 2), 0, places=6)
        noisy = 10 * x ** 2 * y ** 2 + np.random.default_rng(3).normal(0, 2, x.shape)
        self.assertAlmostEqual(quality.noise_sigma(noisy), 2, delta=.12)

    def test_sharpness_of_a_picture_of_one_value(self):
        with warnings.catch_warnings():
            warnings.simplefilter("error")                    # no division by 0
            self.assertEqual(quality.sharpness(np.full((20, 20), 7, np.uint8)), (0.0, None))

    def test_sharpness_of_a_chessboard(self):
        """Values 0 and 2: every Laplacian is +8 or -8, its variance 64; the variance of the picture is 1."""
        a = (np.indices((22, 22)).sum(0) % 2 * 2).astype(np.uint8)
        v, rel = quality.sharpness(a)
        self.assertAlmostEqual(v, 64)
        self.assertAlmostEqual(rel, 64)


class TestSliceDistances(unittest.TestCase):
    def test_milled_slices_at_unequal_distances(self):
        """Milled slices at 0, 7, 15, 21 and 40 nm: distances 7, 8, 6 and 19. Sorted 6, 7, 8, 19: median 7.5, 5 % at 6 + 0.15, 95 % at 8 + 0.85 * 11."""
        from emproc.vem.steps import truez
        z, virtual = (0, 7, 15, 21, 40), (2, 10, 17, 30)
        name = [f"slices/slice_{k + 1:05d}_z={v / 1000:.4f}um.tif" for k, v in enumerate(z)]
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "v.mrc_interpolation.xml"
            p.write_text("<I>" + "".join(f"<VirtualSlice><Z>{v / 1000:.6f}</Z><File1Fraction>0.5</File1Fraction><SourceFile1>{name[k]}</SourceFile1>"
                                         f"<SourceFile2>{name[k + 1]}</SourceFile2></VirtualSlice>" for k, v in enumerate(virtual)) + "</I>")
            import pandas as pd
            r = truez.summarise_xmls(pd.DataFrame(columns=["root", "reldir", "name"]), extra=[p]).iloc[0]
        self.assertEqual((r.n_virtual_slices, r.n_physical_files), (4, 5))
        self.assertAlmostEqual(r.virtual_dz_nm, 8, places=3)            # 8, 7 and 13
        for column, want in (("median", 7.5), ("p05", 6.15), ("p95", 17.35), ("max", 19)):
            self.assertAlmostEqual(r[f"physical_dz_nm_{column}"], want, places=2, msg=column)
        self.assertAlmostEqual(r.z_span_um, .028, places=3)

    def test_region_that_is_valid_in_every_slice(self):
        from emproc.vem.steps import truez
        vol = np.zeros((3, 30, 40), np.uint8)
        for z, (x0, x1, y0, y1) in enumerate(((4, 35, 3, 26), (6, 38, 1, 28), (2, 33, 5, 24))):       # first and last pixel
            vol[z, y0:y1 + 1, x0:x1 + 1] = 9
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(truez.common_valid_crop(vol, 3), (slice(5 + 3, 24 - 3), slice(6 + 3, 33 - 3)))

    def test_slice_with_another_field_of_view(self):
        """Last valid pixel in x: 160, 160, 100, 100 and 155. It moves by more than 50 pixels at the slices 2 and 4, counted from 0; not at the third step."""
        from emproc.vem.steps import truez
        vol = np.zeros((6, 20, 180), np.uint8)
        for z, last in enumerate((160, 160, 100, 100, 155, 105)):
            vol[z, 2:18, 4:last + 1] = 9
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            truez.common_valid_crop(vol, 3)
        self.assertIn("field of view changes at virtual slices [2, 4]", said.getvalue())


class TestTracedSlices(unittest.TestCase):
    """Rectangles. The rim index is (area - mean area of the two neighbours) / pixels of the outline; limits 0.5 and 0.2.

    slice of the object   0  1  2  3  4  5  6  7  8  9 10 11 12 13 14
    shape                 B  B  B  W  B  B  A  A  X  C  C  H  C  C  C
    found by the shape    y  -  -  y  -  -  y  -  ?  -  -  ?  -  -  y
    drawn by hand         d        d        d        d     d  d
    B 10 x 10; W 10 x 12: (120 - 100) / 40 = 0.5, at the limit; A 10 x 16: (160 - 130) / 48 = 0.625; X 10 x 17 between A and C, which is A moved by one column:
    (170 - 160) / 50 = 0.2, at the limit; H is C with a hole of one pixel, which neither neighbour has; the first and the last slice of an object are ends."""
    @classmethod
    def setUpClass(cls):
        from emproc.vem import cli
        import pandas as pd
        import yaml
        synth = load_synth()
        nz, first = 17, 2
        def rect(x0, x1):
            m = np.zeros((20, 24), bool)
            m[4:14, x0:x1] = True
            return m
        B, W, A, X, C = rect(3, 13), rect(3, 15), rect(1, 17), rect(1, 18), rect(2, 18)
        H = C.copy()
        H[8, 8] = False
        one = np.zeros((nz, 20, 24), bool)
        one[first:first + 15] = [B, B, B, W, B, B, A, A, X, C, C, H, C, C, C]
        drawn = np.zeros_like(one)
        for k in (0, 3, 6, 9, 11, 12):
            drawn[first + k] = one[first + k]
        drawn[first + 9, 5, 5] = False                        # this outline was changed afterwards
        full = np.repeat(B[None], nz, 0)                      # an object from the first to the last slice of the grid
        torn = full.copy()
        torn[[0, 1, 2, 6] + list(range(10, nz))] = False      # slices 3 to 5 and 7 to 9
        labels = np.zeros((nz, 20, 24), np.uint8)
        labels[[1, 3, 9, 10]] = B
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp).resolve()
            s = synth.write_objects(tmp / "s.ORSSession", channels=[("image", np.full((nz, 20, 24), 90, np.uint8))],
                                    rois=[("object 1", one), (f"undoROI{synth.guid_of('object 1')}CxvVolume_ROI", drawn), ("object 2", one), ("object 3", full), ("object 4", torn)],
                                    multis=[("training", labels, {1: "a"}), *((f"frame {k}", labels[1:2], {1: "a"}) for k in (1, 2))])
            c = tmp / "c.yaml"
            c.write_text(yaml.safe_dump({"work_dir": str(tmp / "w"), "session": {"path": str(s)}, "traced": {
                "object_roi_prefixes": ["object "], "rim_yes": .5, "rim_uncertain": .2, "sparse_below": .5, "filled_from": .9, "round_multiple": 5}}))
            said = io.StringIO()
            with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
                code = cli.main(["--config", str(c), "--steps", "traced"])
            assert code == 0, said.getvalue()
            cls.said = said.getvalue()
            read = lambda n: pd.read_csv(tmp / "w" / "traced" / f"traced_slices{n}.csv")
            cls.rows, cls.summary, cls.check = read(""), read("_summary").set_index("object"), read("_detector_validation").set_index("measure").value

    def calls(self, title):
        r = self.rows[self.rows.object == title].sort_values("slice")
        return "".join({"yes": "y", "no": "-", "uncertain": "?"}[c] for c in r.detector_call)

    def test_what_the_shape_says(self):
        self.assertEqual(self.calls("object 1"), "y--y--y-?--?--y")
        self.assertEqual(self.calls("object 3"), "y" + 15 * "-" + "y")
        self.assertEqual(self.calls("object 4"), "y-??-y")       # beside the empty slice nothing is known
        r = self.rows[self.rows.object == "object 1"].set_index("slice")
        for k, want in ((3, .5), (6, .625), (8, .2)):
            self.assertAlmostEqual(r.rim_index[2 + k], want, places=4)
        self.assertEqual((r.odd_pixels[2 + 11], r.odd_pixels[2 + 8], r.labelled_voxels[2 + 11]), (1, 0, 159))

    def test_the_detector_against_the_drawn_slices(self):
        """Drawn 0, 3, 6 found; 11 uncertain; 9 and 12 missed. Not drawn: 14 found, 8 uncertain, the other seven not found."""
        v = self.check
        got = [int(v[f"{a} (direct) & detector {b}"]) for a in ("traced", "not traced") for b in ("yes", "uncertain", "no")]
        self.assertEqual(got, [3, 1, 2, 1, 1, 7])
        self.assertAlmostEqual(float(v["detector 'yes' sensitivity"]), 3 / 6)
        self.assertAlmostEqual(float(v["detector 'yes' precision"]), 3 / 4)
        self.assertEqual(v["final object identical to undo-buffer outline on traced slices"], "5/6")

    def test_spacing_and_share(self):
        s = self.summary
        self.assertEqual((s.traced_yes["object 1"], s.uncertain["object 1"], s.median_spacing["object 1"]), (6, 0, 3))      # distances 3, 3, 3, 2, 1
        self.assertEqual((s.traced_yes["object 2"], s.uncertain["object 2"], s.median_spacing["object 2"]), (4, 2, 3))      # 3, 3, 8
        self.assertEqual((s.labelled_slices["training"], s.median_spacing["training"]), (4, 2))                             # 2, 6, 1
        self.assertAlmostEqual(s.fraction_traced["object 1"], .4)
        self.assertAlmostEqual(s.fraction_traced["object 2"], .2667)

    def test_label_images_of_one_slice(self):
        self.assertIn("single-slice multi-ROIs placed on the full grid: 2; not placed: 0", self.said)
        r = self.rows[self.rows.object.str.startswith("frame")]
        self.assertEqual((r.object.tolist(), r.slice.tolist(), r.labelled_voxels.tolist()), (["frame 1", "frame 2"], [0, 0], [100, 100]))

    def test_slices_on_round_numbers(self):
        """Slices with two labelled neighbours, counted from 1: 4 to 16 (objects 1 and 2), 2 to 16 (object 3), 5 and 9 (object 4): 3 + 3 + 3 + 1 of 13 + 13 + 15 + 2."""
        v = {k: float(x) for k, x in self.check.items() if "multiple of 5" in k}
        self.assertAlmostEqual(v["interior slices: fraction on a 1-based multiple of 5 (base rate)"], round(10 / 43, 4))
        self.assertAlmostEqual(v["interior slices with rim >= RIM_YES: fraction on a multiple of 5"], 0)


if __name__ == "__main__":
    unittest.main()
