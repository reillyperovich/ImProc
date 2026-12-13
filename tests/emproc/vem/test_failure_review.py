# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/vem/test_failure_review.py -- vEmProc findings of the failure-path review (package 14, changed after 1.1.0,
planned as 1.2.0; docs/FAILURE_REVIEW.md rows C1, T1 and T2).

Covered
    C1  caifz.read_caifz_label_names: a label-name frame that decodes to another length than declared, that is shorter
        than its 8-byte label number, or that repeats a label number raises ValueError. Before the change a repeated
        number silently replaced the earlier name and a short frame gave a label number from fewer than 8 bytes.
    T1  traced: an entry of traced.object_roi_prefixes that matches no named ROI gives exit code 1 and a FAILED line
        naming the prefix, after the tables are written (1.1.0: empty per-object result, exit code 0).
    T2  traced: a single-slice multi-ROI that cannot be placed on the full grid (z origin off the grid, or no z origin)
        is counted and named on the console and in traced_slices_detector_validation.csv (1.1.0: left out without a
        word; an absent z origin stopped the step with a TypeError).
How to run (repository root)
    python -m unittest discover -s tests/emproc -t .
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd
import zstandard

ROOT = Path(__file__).resolve().parents[3]
for _p in (str(ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import synth  # noqa: E402
from emproc.vem import caifz  # noqa: E402
from emproc.vem.config import Config  # noqa: E402
from emproc.vem.steps import load_step  # noqa: E402


def run_step(step: str, cfg) -> tuple[int, str]:
    cfg.check_step(step)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = load_step(step).run(cfg)
    return code, buf.getvalue()


def label_frame(number: int, name: str) -> bytes:
    return struct.pack("<Q", number) + name.encode("utf-16-be") + b"\x00\x00"


class LabelNameFrames(unittest.TestCase):
    """A label-name slot written as one Zstandard frame per label, read through read_caifz_label_names."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "names.bin"

    def tearDown(self):
        self.tmp.cleanup()

    def read(self, frames, declared=None):
        cctx = zstandard.ZstdCompressor(write_content_size=True)
        blob, segs, recs = b"", [], []
        for k, raw in enumerate(frames):
            comp = cctx.compress(raw)
            segs.append((len(blob), len(comp)))
            blob += comp
            recs.append((k, k + 1, len(raw) if declared is None else declared[k]))
        self.path.write_bytes(blob)
        records = [{"frames": recs, "segs": segs}]
        return caifz.read_caifz_label_names(self.path, records, {"rec": {("ScalarValues_2", 0): 0}})

    def test_valid_slot(self):
        self.assertEqual(self.read([label_frame(1, "class_a"), label_frame(2, "class_b")]), {1: "class_a", 2: "class_b"})

    def test_repeated_label_number_is_refused(self):
        with self.assertRaisesRegex(ValueError, "label number 2 occurs twice"):
            self.read([label_frame(2, "class_a"), label_frame(2, "class_b")])

    def test_short_frame_is_refused(self):
        with self.assertRaisesRegex(ValueError, "shorter than its 8-byte label number"):
            self.read([label_frame(1, "class_a"), b"\x03\x00"])

    def test_length_differing_from_the_declared_one_is_refused(self):
        raw = [label_frame(1, "class_a"), label_frame(2, "class_b")]
        with self.assertRaisesRegex(ValueError, f"decoded to {len(raw[1])} bytes, declared 30"):
            self.read(raw, declared=[len(raw[0]), 30])


class TracedReporting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.tmp.name)
        cls.dataset = synth.write_dataset(cls.base)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def cfg(self, name, **traced):
        d = synth.config_dict(self.dataset, self.base / f"work_{name}")
        d["traced"] = dict(d["traced"], **traced)
        return Config(d)

    def validation(self, cfg):
        return pd.read_csv(cfg.work_dir / "traced" / "traced_slices_detector_validation.csv",
                           keep_default_na=False).set_index("measure")["value"]

    def test_unchanged_configuration_passes(self):
        cfg = self.cfg("ok")
        code, console = run_step("traced", cfg)
        self.assertEqual(code, 0, console)
        val = self.validation(cfg)
        self.assertEqual(str(val["single-slice multi-ROIs not placed on the full grid (no rows)"]), "0")
        self.assertEqual(val["object_roi_prefixes that match no named ROI"], "")
        self.assertIn("not placed: 0", console)

    def test_prefix_matching_no_roi_fails(self):
        cfg = self.cfg("typo", object_roi_prefixes=["object ", "objet "])
        code, console = run_step("traced", cfg)
        self.assertEqual(code, 1, console)
        self.assertIn("FAILED: 1 entry of traced.object_roi_prefixes match no named ROI", console)
        self.assertIn("'objet '", console)
        rows = pd.read_csv(cfg.work_dir / "traced" / "traced_slices.csv")       # tables are still written
        self.assertIn("object 1", set(rows.object))
        self.assertEqual(self.validation(cfg)["object_roi_prefixes that match no named ROI"], "'objet '")

    def shifted_frame(self, origin):
        """caifz.load_session with the z origin of the single-slice multi-ROI 'frame 1' replaced."""
        real = caifz.load_session

        def load(path):
            idx, records, objs = real(path)
            for o in objs:
                if o["title"] == "frame 1":
                    o["geom"] = dict(o["geom"], origin_nm=origin(o["geom"]))
            return idx, records, objs
        return mock.patch.object(caifz, "load_session", side_effect=load)

    def test_frame_off_the_grid_is_counted_and_named(self):
        cfg = self.cfg("off_grid")
        half = synth.SPACING_NM[2] / 2
        with self.shifted_frame(lambda g: (g["origin_nm"][0], g["origin_nm"][1], g["origin_nm"][2] + half)):
            code, console = run_step("traced", cfg)
        self.assertEqual(code, 0, console)
        self.assertIn("not placed: 1", console)
        self.assertIn("not placed: 'frame 1': z origin at slice position", console)
        val = self.validation(cfg)
        self.assertEqual(str(val["single-slice multi-ROIs not placed on the full grid (no rows)"]), "1")
        self.assertIn("frame 1: z origin at slice position", val["single-slice multi-ROIs not placed: titles and reasons"])
        rows = pd.read_csv(cfg.work_dir / "traced" / "traced_slices.csv")
        self.assertNotIn("frame 1", set(rows.object))

    def test_frame_without_origin_is_counted(self):
        cfg = self.cfg("no_origin")
        with self.shifted_frame(lambda g: None):
            code, console = run_step("traced", cfg)
        self.assertEqual(code, 0, console)
        self.assertIn("not placed: 'frame 1': no z origin", console)


if __name__ == "__main__":
    unittest.main()
