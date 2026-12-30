# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of what vEmProc says about the voxel size of an MRC file (since 1.4.1).

Purpose
    Up to 1.4.0 the step `mrc` listed a voxel size of 0.0, a negative one, and the 1 Angstrom that programs write when
    they do not know the size, without a word, and the step `truez` ended ok when the slice spacing of the MRC header
    and of the interpolation sidecar differed by any factor. These tests hold:
    * a cell or grid sampling of zero, below zero, infinite or not a number gives an empty voxel size and a warning;
    * 1 Angstrom on every axis, an image stack (grid sampling 1 in Z) and permuted axes keep their values and get a
      warning; a sound header gets none; the exit code stays 0;
    * truez ends with exit code 1 when the two slice spacings disagree by more than 1 %, and passes when the header
      counts nz - 1 spacings.
Inputs
    MRC headers written byte by byte here, and the synthetic true-Z volume of synth.py
How to run
    python -m unittest discover -s tests/emproc -t .
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import math
import struct
import tempfile
import unittest
from pathlib import Path

import pandas as pd

try:
    from . import synth
except ImportError:  # run as a script from this folder
    import synth  # type: ignore

from emproc.vem.config import Config  # noqa: E402
from emproc.vem.steps import load_step  # noqa: E402

N = (6, 5, 4)                       # nx, ny, nz
CELL = (300.0, 250.0, 400.0)        # Angstrom: 5 x 5 x 10 nm


def mrc_file(cell=CELL, m=N, axes=(1, 2, 3), n=N, angles=(90.0, 90.0, 90.0), ispg=1, stamp=b"MAP ") -> bytes:
    """A little-endian 8-bit MRC2014 file with the given cell (Angstrom, degrees), grid sampling, axis order, space group."""
    h = bytearray(1024)
    struct.pack_into("<4i", h, 0, *n, 0)
    struct.pack_into("<3i", h, 28, *m)
    struct.pack_into("<3f", h, 40, *cell)
    struct.pack_into("<3f", h, 52, *angles)
    struct.pack_into("<3i", h, 64, *axes)
    struct.pack_into("<i", h, 88, ispg)
    h[208:216] = stamp + b"\x44\x44\x00\x00"
    return bytes(h) + b"\x01" * (n[0] * n[1] * n[2])


def run(steps, cfg) -> tuple[int, str]:
    """Run steps; (code of the last, console text)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        for step in steps:
            code = load_step(step).run(cfg)
    return code, buf.getvalue()


class VoxelSizeOfTheHeader(unittest.TestCase):
    CASES = {  # name: (arguments of mrc_file, voxel size in nm (None: empty), words of the warning)
        "sound": ({}, (5.0, 5.0, 10.0), ""),
        "sub_volume": ({"m": (12, 10, 8), "cell": (600.0, 500.0, 800.0)}, (5.0, 5.0, 10.0), ""),
        "zero": ({"cell": (0.0, 0.0, 0.0)}, (None, None, None), "no voxel size stored for X, Y, Z"),
        "negative": ({"cell": (-300.0, 250.0, 400.0)}, (None, 5.0, 10.0), "no voxel size stored for X"),
        "nan_cell": ({"cell": (300.0, 250.0, math.nan)}, (5.0, 5.0, None), "no voxel size stored for Z"),
        "nan_and_too_large": ({"cell": (2.0 ** 62 * 60, 2.0 ** 62 * 50, math.nan)}, (2.0 ** 62, 2.0 ** 62, None), "no voxel size stored for Z; not between 0.01 nm and 0.1 mm"),
        "infinite": ({"cell": (300.0, math.inf, 400.0)}, (5.0, None, 10.0), "no voxel size stored for Y"),
        "no_sampling": ({"m": (0, 0, 0)}, (None, None, None), "no voxel size stored for X, Y, Z"),
        "placeholder": ({"cell": (6.0, 5.0, 4.0)}, (0.1, 0.1, 0.1), "exactly 0.1 nm (1 Angstrom) on every axis"),
        "grid": ({"n": (18, 17, 16), "m": (18, 17, 16), "cell": (18 * 180.0, 17 * 170.0, 16 * 160.0)}, (18.0, 17.0, 16.0),
                 "the voxel size is the same number as the number of voxels (18 x 17 x 16)"),                                        # known issue 418
        "micrometres": ({"cell": (0.03, 0.025, 0.04)}, (0.0005, 0.0005, 0.001), "probably not in Angstrom"),
        "reciprocal": ({"cell": (6 * 2.0 ** 56, 5 * 2.0 ** 56, 4 * 2.0 ** 56)}, (2 ** 56 / 10,) * 3, "probably not in Angstrom"),
        "one_axis": ({"n": (6, 5, 4), "m": (6, 50, 4), "cell": (184.5, 50.0, 123.0)}, (3.075, 0.1, 3.075),
                     "exactly 0.1 nm (1 Angstrom) on Y only"),      # as in a public tomogram (doi 10.5281/zenodo.11099398)
        "stack": ({"m": (6, 5, 1), "cell": (300.0, 250.0, 50.0)}, (5.0, 5.0, 5.0), "image stack"),
        "one_voxel": ({"m": (1, 1, 1), "cell": (50.0, 50.0, 50.0)}, (5.0, 5.0, 5.0), "the grid sampling is 1 on every axis"),      # known issue 381
        "one_voxel_one_image": ({"n": (6, 5, 1), "m": (1, 1, 1), "cell": (50.0, 50.0, 50.0)}, (5.0, 5.0, 5.0), ""),
        "x_not_y": ({"cell": (300.0, 125.0, 400.0)}, (5.0, 2.5, 10.0), "X and Y differ"),
        "x_not_y_rounding": ({"cell": (300.0, 250.1, 400.0)}, (5.0, 5.002, 10.0), ""),
        "stack_by_group": ({"ispg": 0}, (5.0, 5.0, 10.0), "calls the file an image stack (space group 0)"),
        "group_0_without_stamp": ({"ispg": 0, "stamp": bytes(4)}, (5.0, 5.0, 10.0), ""),       # the field was not filled in
        "group_0_cubic": ({"ispg": 0, "cell": (300.0, 250.0, 200.0), "angles": (0.0, 0.0, 0.0)}, (5.0, 5.0, 5.0), ""),
        "oblique": ({"angles": (90.0, 94.33, 90.0)}, (5.0, 5.0, 10.0), "not at right angles"),
        "axes": ({"axes": (3, 1, 2)}, (5.0, 5.0, 10.0),
                 "columns (nx) have voxel_z_nm, rows (ny) voxel_x_nm, sections (nz) voxel_y_nm"),
        "one_image": ({"n": (6, 5, 1), "m": (6, 5, 1), "cell": (300.0, 250.0, 0.0)}, (5.0, 5.0, None), ""),
    }

    def test_every_case_in_the_step(self):
        base = Path(tempfile.mkdtemp(prefix="vemproc_test_"))
        (base / "source").mkdir()
        for name, (args, _size, _words) in self.CASES.items():
            (base / "source" / f"{name}.mrc").write_bytes(mrc_file(**args))
        cfg = Config({"work_dir": str(base / "work"), "inventory": {"roots": [str(base / "source")]}, "mrc": {}})
        code, console = run(["inventory", "mrc"], cfg)
        self.assertEqual(code, 0, console)
        table = pd.read_csv(base / "work" / "mrc" / "mrc_headers.csv")
        table.index = [Path(p).stem for p in table.path]
        for name, (_args, size, words) in self.CASES.items():
            with self.subTest(case=name):
                row = table.loc[name]
                got = tuple(None if math.isnan(row[f"voxel_{a}_nm"]) else row[f"voxel_{a}_nm"] for a in "xyz")
                self.assertEqual(got, size)
                note = "" if pd.isna(row.voxel_size_note) else row.voxel_size_note
                self.assertIn(words, note)
                self.assertEqual(bool(note), bool(words))
                self.assertEqual(any(f"{name}.mrc" in ln for ln in console.splitlines() if ln.startswith("WARNING")),
                                 bool(words))
        self.assertIn("WARNING: voxel size of 2 file(s): no voxel size stored for X, Y, Z: no_sampling.mrc, zero.mrc", console)
        self.assertIn("are not confirmed: the header holds them once", console)


class SliceSpacingOfTrueZ(unittest.TestCase):
    def run_truez(self, factor: float) -> tuple[int, str]:
        base = Path(tempfile.mkdtemp(prefix="vemproc_test_"))
        d = synth.write_mrc_with_sidecar(base / "source")
        data = bytearray(Path(d["mrc"]).read_bytes())
        z = struct.unpack_from("<f", data, 48)[0]
        struct.pack_into("<f", data, 48, z * factor)
        Path(d["mrc"]).write_bytes(bytes(data))
        cfg = Config({"work_dir": str(base / "work"), "inventory": {"roots": [str(base / "source")]},
                      "truez": {"mrc": d["mrc"], "interpolation_xml": d["xml"], "margin_px": 4}})
        return run(["inventory", "truez"], cfg)

    def test_agreeing_spacing_passes(self):
        nz = synth.MRC_SHAPE[0]
        for factor in (1.0, (nz - 1) / nz):
            code, console = self.run_truez(factor)
            self.assertEqual(code, 0, console)

    def test_rounded_or_descending_sidecar_passes(self):
        # Z written with few decimals: the median step is then 4 or 5 nm where the spacing is 4.25 nm; the mean step is right.
        import numpy as np
        from unittest import mock
        from emproc.vem.steps import truez
        real, header = truez.parse_interpolation_xml, truez.read_mrc_header
        nz = 400
        for name, zs in (("rounded", np.round(np.arange(nz) * 0.00425, 3)), ("descending", np.arange(nz)[::-1] * 0.00425)):
            with self.subTest(sidecar=name):
                xml_dz = abs(zs[-1] - zs[0]) / (nz - 1) * 1000
                self.assertAlmostEqual(xml_dz, 4.25, delta=0.01)
                small = zs[:: nz // synth.MRC_SHAPE[0]][:synth.MRC_SHAPE[0]]
                step = 4.25 * (nz // synth.MRC_SHAPE[0])
                with mock.patch.object(truez, "parse_interpolation_xml", side_effect=lambda p: dict(real(p), virtual_z_um=small)), \
                        mock.patch.object(truez, "read_mrc_header", side_effect=lambda p: dict(header(p), voxel_z_nm=step)):
                    code, console = self.run_truez(1.0)
                self.assertEqual(code, 0, console)

    def test_disagreeing_or_missing_spacing_fails(self):
        for factor in (5.0, 0.5, 1.05, 0.0):
            with self.subTest(factor=factor):
                code, console = self.run_truez(factor)
                self.assertEqual(code, 1, console)
                self.assertIn("FAILED: the slice spacing of the MRC header" if factor else
                              "FAILED: the MRC header holds no slice spacing", console)


if __name__ == "__main__":
    unittest.main()
