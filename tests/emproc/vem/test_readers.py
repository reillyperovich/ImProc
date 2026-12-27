# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/vem/test_readers.py -- round-trip tests of the MRC reader, the true-Z sidecar parser,
the noise estimate and the binary STL measurement, on synthetic inputs of known content.

Tolerances stated here
    noise_sigma on independent Gaussian noise (512 x 512 pixels): within 2 % of the true
    standard deviation, also after rounding to 8 bits; a 50/50 blend of two independent noise
    images gives sqrt(0.5) of it within 2 %.
    STL volume and area of a box and of a regular octahedron: within 1e-6 relative (float32
    vertices).

How to run (repository root)
    python -m unittest discover -s tests/emproc/vem -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import struct
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
for _p in (str(ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import synth  # noqa: E402
from emproc.vem.fibics import parse_interpolation_xml  # noqa: E402
from emproc.vem.mrc import open_mrc_uint8, read_mrc_header  # noqa: E402
from emproc.vem.noise import noise_sigma  # noqa: E402
from emproc.vem.stl import measure_stl  # noqa: E402


class MrcAndSidecarTests(unittest.TestCase):
    """MRC header / volume and interpolation sidecar against the synthetic true-Z volume."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.truth = synth.write_mrc_with_sidecar(cls.dir)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_header_round_trip(self):
        nz, ny, nx = self.truth["shape"]
        hd = read_mrc_header(self.truth["mrc"])
        self.assertEqual((hd["nx"], hd["ny"], hd["nz"], hd["mode"]), (nx, ny, nz, 0))
        self.assertEqual((hd["voxel_x_nm"], hd["voxel_y_nm"], hd["voxel_z_nm"]), self.truth["voxel_nm"])
        self.assertEqual(hd["ext_header_bytes"], 0)
        self.assertFalse(hd["has_map_stamp"])               # the acquisition software leaves it blank
        self.assertEqual(hd["expected_bytes"], 1024 + nx * ny * nz)
        self.assertEqual(hd["actual_bytes"], hd["expected_bytes"])
        self.assertTrue(hd["complete"])

    def test_volume_round_trip(self):
        vol = open_mrc_uint8(self.truth["mrc"])
        self.assertEqual(vol.dtype, np.uint8)
        self.assertEqual(vol.shape, self.truth["shape"])    # (z, y, x)
        self.assertTrue(np.array_equal(np.asarray(vol), self.truth["volume"]))
        self.assertGreater(int(vol.max()), 127)             # mode 0 is read as UNSIGNED bytes
        del vol

    def test_extended_header_is_skipped(self):
        raw = bytearray(Path(self.truth["mrc"]).read_bytes())
        struct.pack_into("<i", raw, 92, 64)
        path = self.dir / "extended.mrc"
        path.write_bytes(bytes(raw[:1024]) + b"\x00" * 64 + bytes(raw[1024:]))
        self.assertEqual(read_mrc_header(path)["ext_header_bytes"], 64)
        vol = open_mrc_uint8(path)
        self.assertTrue(np.array_equal(np.asarray(vol), self.truth["volume"]))
        del vol

    def test_truncated_volume_is_detected(self):
        path = self.dir / "cut.mrc"
        path.write_bytes(Path(self.truth["mrc"]).read_bytes()[:-1])
        hd = read_mrc_header(path)
        self.assertFalse(hd["complete"])
        self.assertEqual(hd["expected_bytes"] - hd["actual_bytes"], 1)
        with self.assertRaisesRegex(ValueError, "truncated"):
            open_mrc_uint8(path)

    def test_other_mode_and_short_file_are_refused(self):
        raw = bytearray(Path(self.truth["mrc"]).read_bytes())
        struct.pack_into("<i", raw, 12, 2)                  # mode 2 = 32-bit float
        path = self.dir / "float.mrc"
        path.write_bytes(bytes(raw))
        with self.assertRaisesRegex(ValueError, "mode 2"):
            open_mrc_uint8(path)
        short = self.dir / "short.mrc"
        short.write_bytes(b"\x00" * 100)
        with self.assertRaisesRegex(ValueError, "shorter than the 1024-byte"):
            read_mrc_header(short)

    def test_sidecar_round_trip(self):
        t = self.truth
        ip = parse_interpolation_xml(t["xml"])
        nz = t["shape"][0]
        self.assertEqual(len(ip["w"]), nz)
        np.testing.assert_allclose(ip["w"], t["w"], atol=1e-6)
        np.testing.assert_allclose(ip["virtual_z_um"], np.arange(nz) * 0.006, atol=1e-9)
        used = sorted(set(t["p_index"]) | set(t["p_index"] + 1))
        np.testing.assert_allclose(ip["physical_z_um"], t["phys_z_um"][used], atol=1e-9)
        self.assertEqual(ip["n_physical_files"], t["n_physical_used"])
        self.assertEqual(ip["source_dir"], "slices")
        self.assertEqual(ip["src1"][0], "slice_00001_z=0.0000um.tif")
        self.assertEqual(ip["src2"][0], "slice_00002_z=0.0075um.tif")
        # the blend recorded in the sidecar reproduces the weights cycle 1, 0.2, 0.4, 0.6, 0.8
        np.testing.assert_allclose(ip["w"][:5], [1.0, 0.2, 0.4, 0.6, 0.8], atol=1e-6)

    def test_milled_spacing_when_the_sidecar_names_only_some_slices(self):
        # Slices milled every 5 nm, with one gap of 48 nm between slices 30 and 31 (as in a public Atlas series). Virtual
        # slices every 25 nm name two neighbours each time; the 15 nm between two such pairs is no milling step.
        z = np.arange(1, 101) * 0.005
        z[30:] += 0.043
        names = [f"D:\\run\\slice_{i + 1:05d}_z={v:.4f}um.tif" for i, v in enumerate(z)]
        for spacing, left_out in ((0.005, 0), (0.025, True)):
            blocks = []
            for v in np.arange(z[0], z[-1], spacing):
                i = min(int(np.searchsorted(z, v + 1e-9, side="right")) - 1, len(z) - 2)
                w = 1 - (v - z[i]) / (z[i + 1] - z[i])
                blocks.append(f"<VirtualSlice><Z>{v:.6f}</Z><File1Fraction>{w:.6f}</File1Fraction><SourceFile1>{names[i]}"
                              f"</SourceFile1><SourceFile2>{names[i + 1]}</SourceFile2></VirtualSlice>")
            path = self.dir / f"coarse_{spacing}_interpolation.xml"
            path.write_text("<I>" + "\n".join(blocks) + "</I>", encoding="utf-8")
            ip = parse_interpolation_xml(path)
            self.assertEqual(sorted(set(np.round(ip["physical_dz_um"] * 1000, 6))), [5.0, 48.0])
            self.assertEqual(ip["n_dz_left_out"] > 0, bool(left_out))
            self.assertEqual(len(ip["physical_dz_um"]) + ip["n_dz_left_out"], len(ip["physical_z_um"]) - 1)

    def test_which_distances_are_single_milling_steps(self):
        def steps(pairs):
            path = self.dir / "pairs_interpolation.xml"
            path.write_text("".join(f"<VirtualSlice><Z>0</Z><File1Fraction>1</File1Fraction><SourceFile1>{a}</SourceFile1>"
                                    f"<SourceFile2>{b}</SourceFile2></VirtualSlice>" for a, b in pairs), encoding="utf-8")
            ip = parse_interpolation_xml(path)
            return [round(v * 1000, 6) for v in ip["physical_dz_um"]], ip["n_dz_left_out"]

        def name(number, z_nm, stem="slice"):
            return f"{stem}_{number:05d}_z={z_nm / 1000:.4f}um.tif"
        # names without a number: only the blended pairs are known to be neighbours
        self.assertEqual(steps([("z=0.0000um.tif", "z=0.0050um.tif"), ("z=0.0200um.tif", "z=0.0250um.tif")]), ([5.0, 5.0], 1))
        # pure slices (no second file): only the numbers show it; number 3 is not named
        self.assertEqual(steps([(name(1, 0), ""), (name(2, 5), ""), (name(4, 15), "")]), ([5.0], 1))
        # a slice that was never saved: the two beside it are blended, so this is one step of the data
        self.assertEqual(steps([(name(1, 0), name(2, 5)), (name(2, 5), name(4, 15))]), ([5.0, 10.0], 0))
        # a number that belongs to several slices is no slice number
        self.assertEqual(steps([(name(1, 0, "run"), name(1, 5, "run")), (name(2, 20, "run"), name(2, 25, "run"))]), ([5.0, 5.0], 1))
        # a slice taken twice at one position keeps both numbers
        self.assertEqual(steps([(name(1, 0), ""), (name(2, 5), ""), (name(3, 5), ""), (name(4, 10), "")]), ([5.0, 5.0], 0))
        self.assertEqual(steps([("img0.tif", "img1.tif")]), ([], 0))

    def test_sidecar_without_slices(self):
        path = self.dir / "empty_interpolation.xml"
        path.write_text("<Interpolation></Interpolation>", encoding="utf-8")
        ip = parse_interpolation_xml(path)
        self.assertEqual(len(ip["w"]), 0)
        self.assertEqual(ip["source_dir"], "")


class NoiseTests(unittest.TestCase):
    """noise_sigma on synthetic Gaussian noise (tolerances: module header)."""

    def test_gaussian_noise_within_two_percent(self):
        rng = np.random.default_rng(11)
        for sigma in (3.0, 10.0, 25.0):
            img = rng.normal(100.0, sigma, size=(512, 512))
            self.assertAlmostEqual(noise_sigma(img) / sigma, 1.0, delta=0.02, msg=f"sigma {sigma}")

    def test_eight_bit_rounding_within_two_percent(self):
        rng = np.random.default_rng(12)
        img = np.clip(np.rint(rng.normal(120.0, 10.0, size=(512, 512))), 0, 255).astype(np.uint8)
        self.assertAlmostEqual(noise_sigma(img) / 10.0, 1.0, delta=0.02)

    def test_blend_scales_noise_as_predicted(self):
        rng = np.random.default_rng(13)
        a, b = rng.normal(0.0, 10.0, size=(2, 512, 512))
        for w in (0.5, 0.25):
            predicted = np.sqrt(w ** 2 + (1 - w) ** 2)
            self.assertAlmostEqual(noise_sigma(w * a + (1 - w) * b) / (10.0 * predicted), 1.0, delta=0.02)

    def test_constant_and_linear_images_give_zero(self):
        self.assertEqual(noise_sigma(np.full((16, 16), 7.0)), 0.0)
        ramp = np.tile(np.arange(32, dtype=float), (8, 1))    # a linear ramp along x has no second difference
        self.assertAlmostEqual(noise_sigma(ramp), 0.0, places=6)


class StlTests(unittest.TestCase):
    """measure_stl on closed solids of known volume and area, and on an open surface."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def test_box(self):
        lo, hi = (1.0, -2.0, 0.5), (4.0, 3.0, 2.5)
        truth = synth.write_stl_box(self.dir / "box.stl", lo, hi)
        m = measure_stl(self.dir / "box.stl")
        self.assertEqual((m["triangles"], m["vertices"], m["edges"], m["euler"]), (12, 8, 18, 2))
        self.assertEqual((m["edges_shared_by_1"], m["edges_shared_by_more_than_2"]), (0, 0))      # closed
        self.assertAlmostEqual(m["volume"], truth["volume"], delta=1e-6 * truth["volume"])
        self.assertAlmostEqual(m["area"], truth["area"], delta=1e-6 * truth["area"])
        self.assertEqual(truth["volume"], 30.0)
        self.assertEqual(truth["area"], 62.0)
        np.testing.assert_allclose(m["lo"], lo)
        np.testing.assert_allclose(m["hi"], hi)

    def test_octahedron_away_from_the_origin(self):
        truth = synth.write_stl_octahedron(self.dir / "octa.stl", 2.0, centre=(100.0, -50.0, 25.0))
        m = measure_stl(self.dir / "octa.stl")
        self.assertEqual((m["triangles"], m["vertices"], m["edges"], m["euler"]), (8, 6, 12, 2))
        self.assertEqual((m["edges_shared_by_1"], m["edges_shared_by_more_than_2"]), (0, 0))
        self.assertAlmostEqual(m["volume"], 4.0 / 3.0 * 8.0, delta=1e-5)       # outward normals: positive volume
        self.assertAlmostEqual(m["area"], 4.0 * np.sqrt(3.0) * 4.0, delta=1e-5)
        self.assertAlmostEqual(truth["volume"], m["volume"], delta=1e-5)

    def test_open_surface_is_reported(self):
        synth.write_stl_box(self.dir / "open.stl", (0, 0, 0), (1, 1, 1), open_surface=True)
        m = measure_stl(self.dir / "open.stl")
        self.assertEqual(m["triangles"], 11)
        self.assertEqual(m["edges_shared_by_1"], 3)         # the three edges of the missing triangle

    def test_not_a_binary_stl(self):
        path = self.dir / "text.stl"
        path.write_text("solid x\nendsolid x\n" + " " * 100, encoding="ascii")
        with self.assertRaisesRegex(ValueError, "not a binary STL"):
            measure_stl(path)


if __name__ == "__main__":
    unittest.main()
