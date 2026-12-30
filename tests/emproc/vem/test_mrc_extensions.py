# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of which files the vEmProc step `mrc` reads (changed in 1.1.0).

Purpose
    Before 1.1.0 only files named .mrc were read, so MRC-format volumes named .map (the usual name of a deposited map)
    were left out without a word. Since 1.1.0 a .map or .mrcs file is read when its header carries the "MAP "
    stamp of MRC2014. The extension .map is also used by formats that are not MRC; such a file must be listed
    as skipped and must not make the step fail. A truncated .map with the stamp must make it fail, as a
    truncated .mrc does.
Inputs
    MRC files of 4 x 3 x 2 voxels written here byte by byte (no microscope data)
How to run
    python -m unittest discover -s tests/emproc -t .
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import struct
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from emproc.vem.config import Config
from emproc.vem.steps import load_step


def run(step: str, cfg) -> int:
    """Run one step with its printed report kept out of the test output."""
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        return load_step(step).run(cfg)


def mrc_bytes(stamp: bool = True, cut: int = 0) -> bytes:
    """An 8-bit MRC volume of 4 x 3 x 2 voxels with 1.5 nm voxels; cut = bytes removed from the end."""
    h = bytearray(1024)
    struct.pack_into("<4i", h, 0, 4, 3, 2, 0)                    # nx ny nz mode (0 = 8-bit)
    struct.pack_into("<3i", h, 28, 4, 3, 2)                       # grid intervals
    struct.pack_into("<3f", h, 40, 60.0, 45.0, 30.0)              # cell edges in angstrom: 15 A = 1.5 nm per voxel
    if stamp:
        h[208:212] = b"MAP "
    data = bytes(h) + bytes(range(24))
    return data[: len(data) - cut] if cut else data


class MrcExtensions(unittest.TestCase):
    def run_steps(self, files: dict):
        base = Path(tempfile.mkdtemp(prefix="vemproc_test_"))          # rule: nothing is deleted
        src, work = base / "source", base / "work"
        src.mkdir()
        for name, data in files.items():
            (src / name).write_bytes(data)
        cfg = Config({"work_dir": str(work), "inventory": {"roots": [str(src)]}, "mrc": {}})
        self.assertEqual(run("inventory", cfg), 0)
        code = run("mrc", cfg)
        hd = pd.read_csv(work / "mrc" / "mrc_headers.csv")
        skipped = pd.read_csv(work / "mrc" / "mrc_skipped_not_mrc.csv")
        return code, {Path(p).name: r for p, r in zip(hd.path, hd.to_dict("records"))}, [Path(p).name for p in skipped.path]

    def test_map_and_mrcs_with_the_stamp_are_read(self):
        code, hd, skipped = self.run_steps({"a.mrc": mrc_bytes(), "b.map": mrc_bytes(), "c.mrcs": mrc_bytes()})
        self.assertEqual(code, 0)
        self.assertEqual(sorted(hd), ["a.mrc", "b.map", "c.mrcs"])
        self.assertEqual(skipped, [])
        for r in hd.values():
            self.assertEqual((r["nx"], r["ny"], r["nz"], r["voxel_x_nm"]), (4, 3, 2, 1.5))
            self.assertTrue(bool(r["complete"]))
        for name, r in hd.items():                                      # known issue 501: only .st, .ali and .preali were named
            self.assertEqual("an image stack by its ending" in str(r["voxel_size_note"]), name == "c.mrcs", name)

    def test_map_of_another_format_is_listed_as_skipped_and_is_no_failure(self):
        code, hd, skipped = self.run_steps({"a.mrc": mrc_bytes(), "other.map": b"not an MRC file at all" * 100,
                                            "short.map": b"tiny", "nostamp.map": mrc_bytes(stamp=False)})
        self.assertEqual(code, 0)
        self.assertEqual(sorted(hd), ["a.mrc"])
        self.assertEqual(sorted(skipped), ["nostamp.map", "other.map", "short.map"])

    def test_mrc_without_the_stamp_is_still_read(self):
        # files named .mrc were always read, with or without the stamp (older writers leave it out)
        code, hd, skipped = self.run_steps({"old.mrc": mrc_bytes(stamp=False)})
        self.assertEqual(code, 0)
        self.assertEqual(sorted(hd), ["old.mrc"])
        self.assertFalse(bool(hd["old.mrc"]["has_map_stamp"]))

    def test_files_of_imod_are_read(self):
        """Known issue 320: .rec, .st, .ali and .preali were not listed at all."""
        def imod(order):
            h = bytearray(mrc_bytes(stamp=False))
            struct.pack_into(order + "i", h, 152, 1146047817)
            return bytes(h)
        code, hd, skipped = self.run_steps({"a.rec": mrc_bytes(), "b.st": imod("<"), "c.ali": mrc_bytes(), "d.preali": imod(">"), "e.rec": b"a recording" * 200,
                                            "f.st": mrc_bytes(stamp=False), "g.mrc": mrc_bytes()})
        self.assertEqual(code, 0)
        self.assertEqual((sorted(hd), sorted(skipped)), (["a.rec", "b.st", "c.ali", "d.preali", "g.mrc"], ["e.rec", "f.st"]))
        for name, r in hd.items():
            self.assertEqual("a tilt series by its ending" in str(r["voxel_size_note"]), name not in ("a.rec", "g.mrc"), name)

    def test_the_second_pixel_size_of_the_extended_header(self):
        """Known issue 321. It confirms or contradicts, and never replaces the size of the header."""
        def with_record(kind, metres, size=768):
            h = bytearray(mrc_bytes())
            struct.pack_into("<i", h, 92, size)
            h[104:108] = kind
            record = bytearray(size)
            if metres:
                struct.pack_into("<2d", record, 156, *metres)
            return bytes(h[:1024]) + bytes(record) + bytes(h[1024:])
        code, hd, _skipped = self.run_steps({
            "same.mrc": with_record(b"FEI1", (1.5e-9, 1.5e-9)), "other.mrc": with_record(b"FEI2", (3e-9, 3e-9)),
            "y.mrc": with_record(b"FEI2", (1.5e-9, 1.6e-9)), "empty.mrc": with_record(b"FEI2", None),
            "short.mrc": with_record(b"FEI2", None, size=100), "another.mrc": with_record(b"SERI", (3e-9, 3e-9)), "none.mrc": mrc_bytes()})
        self.assertEqual(code, 0)
        self.assertEqual({r["voxel_x_nm"] for r in hd.values()}, {1.5})
        second = {n: r["second_pixel_size_nm"] for n, r in hd.items() if r["second_pixel_size_nm"] == r["second_pixel_size_nm"]}
        self.assertEqual(second, {"same.mrc": 1.5, "other.mrc": 3.0, "y.mrc": 1.5})
        self.assertEqual({n for n, r in hd.items() if "holds another pixel size" in str(r["voxel_size_note"])}, {"other.mrc", "y.mrc"})

    def test_truncated_map_fails_the_step(self):
        code, hd, _skipped = self.run_steps({"cut.map": mrc_bytes(cut=5)})
        self.assertEqual(code, 1)
        self.assertFalse(bool(hd["cut.map"]["complete"]))


if __name__ == "__main__":
    unittest.main()
