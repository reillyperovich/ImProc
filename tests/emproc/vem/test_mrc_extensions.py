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

    def test_truncated_map_fails_the_step(self):
        code, hd, _skipped = self.run_steps({"cut.map": mrc_bytes(cut=5)})
        self.assertEqual(code, 1)
        self.assertFalse(bool(hd["cut.map"]["complete"]))


if __name__ == "__main__":
    unittest.main()
