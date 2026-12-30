# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/vem/test_caifz.py -- round-trip tests of the Dragonfly session reader (emproc.vem.caifz)
against the synthetic container written by tests/emproc/vem/synth.py.

Covered
    header and XML index; the record walk (segments, frames, zero-length records, multi-segment
    and multi-frame records); end-tag record order; geometry; the image channel; every ROI;
    every multi-ROI including FREED nodes of the run tree, an empty object and a single-slice
    object; label names; run helpers; and the errors raised on corrupted files.
The writer shares no code with the reader, so equality here is a real test of the reader. It is
NOT a test against Dragonfly: the writer encodes the layout as this package understands it.

How to run (repository root)
    python -m unittest discover -s tests/emproc/vem -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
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
from emproc.vem import caifz  # noqa: E402
from emproc.vem.steps.versions import read_header  # noqa: E402

SHAPE = (synth.NZ, synth.NY, synth.NX)


class ContainerTests(unittest.TestCase):
    """Round trip of every reader function against the known content of a valid synthetic session."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.scene = synth.write_session(cls.dir / "session.ORSSession")
        cls.path = cls.scene["path"]
        cls.idx, cls.records, cls.objects = caifz.load_session(cls.path)
        cls.by_title = {o["title"]: o for o in cls.objects}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    # ------------------------------------------------------------------ header, index, records
    def test_header_and_index(self):
        self.assertEqual(self.idx["version"], "1619")
        self.assertEqual(self.idx["file_bytes"], Path(self.path).stat().st_size)
        self.assertTrue(self.idx["xml"].endswith("\x00" * 64))          # NUL padding is part of the stored length
        self.assertIn("<XVision_Objects", self.idx["xml"])

    def test_format_version_is_read_not_assumed(self):
        for version in ("1627", "2063", "12473"):                       # known issue 498: five digits were read as "2473"
            scene = synth.write_session(self.dir / f"v{version}.ORSSession", version=version)
            idx, records, objects = caifz.load_session(scene["path"])
            self.assertEqual(idx["version"], version)
            self.assertEqual(read_header(scene["path"]), ("CAIFZ", version))
            self.assertEqual(len(records), scene["n_records"])

    def test_not_a_container(self):
        other = self.dir / "other.ORSSession"
        other.write_bytes(b"ORSY" + b"\x00" * 40)
        with self.assertRaisesRegex(ValueError, "not a CAIFZ container"):
            caifz.read_caifz_index(other)

    def test_record_walk(self):
        recs = self.records
        self.assertEqual(len(recs), self.scene["n_records"])
        self.assertEqual(recs[0]["offset"], 20 + self.idx["xml_length"])
        self.assertEqual(recs[-1]["end"], self.idx["file_bytes"])       # consumed to the last byte
        for a, b in zip(recs[:-1], recs[1:]):
            self.assertEqual(a["end"], b["offset"])                     # back to back
        self.assertEqual(sum(r["raw_len"] == 0 for r in recs), 12)      # the empty multi-ROI: 7 + 3 records and the 2 of its lists
        self.assertTrue(all(not r["segs"] for r in recs if r["raw_len"] == 0))
        self.assertGreater(max(len(r["segs"]) for r in recs), 5)        # one frame flushed in many segments
        self.assertEqual(max(len(r["frames"]) for r in recs), 3)        # the name slot: one frame per label
        for r in recs:
            self.assertEqual(sum(c for _a, _b, c in r["frames"]), r["raw_len"])

    def test_small_segments_do_not_change_the_content(self):
        scene = synth.write_session(self.dir / "tiny_segments.ORSSession", seg_size=97)
        _idx, records, objects = caifz.load_session(scene["path"])
        chan = next(o for o in objects if o["cls"] == caifz.CLASS_CHANNEL)
        self.assertGreater(len(records[chan["rec"][("(self)", 0)]]["segs"]), 100)
        self.assertTrue(np.array_equal(caifz.read_caifz_channel(scene["path"], records, chan), scene["image"]))

    def test_records_follow_end_tag_order(self):
        chan = self.by_title["image 1"]
        child, own = chan["rec"][("Entry:note", 0)], chan["rec"][("(self)", 0)]
        self.assertLess(child, own)                                     # child before parent
        self.assertEqual(caifz.read_caifz_record(self.path, self.records[child]), b"child record")
        self.assertEqual(self.records[own]["raw_len"], int(np.prod(SHAPE)))

    def test_xml_repairs(self):
        root = caifz.parse_caifz_xml(self.idx["xml"])
        self.assertEqual(root.tag, "XVision_Objects")
        tags = {el.tag for el in root.iter()}
        self.assertIn("SegmentationFrame_MultiROI_frameID__0a1b2c", tags)   # ':' in an element name
        slots = caifz.caifz_record_slots(root)
        self.assertEqual(len(slots), len(self.records))

    def test_record_count_mismatch_is_refused(self):
        root = caifz.parse_caifz_xml(self.idx["xml"])
        with self.assertRaisesRegex(ValueError, "XML declares"):
            caifz.caifz_objects(root, self.records[:-1])

    def test_objects_and_geometry(self):
        classes = [o["cls"] for o in self.objects]
        self.assertEqual(classes.count(caifz.CLASS_CHANNEL), 1)
        self.assertEqual(classes.count(caifz.CLASS_ROI), 5)
        self.assertEqual(classes.count(caifz.CLASS_MULTIROI), 4)
        g = self.by_title["labels 1"]["geom"]
        self.assertEqual(g["n"], (synth.NX, synth.NY, synth.NZ))
        np.testing.assert_allclose(g["spacing_nm"], synth.SPACING_NM, rtol=1e-12)
        np.testing.assert_allclose(g["origin_nm"], synth.ORIGIN_NM, rtol=1e-12)
        frame = self.by_title["frame 1"]["geom"]
        self.assertEqual(frame["n"], (synth.NX, synth.NY, 1))
        self.assertAlmostEqual((frame["origin_nm"][2] - g["origin_nm"][2]) / g["spacing_nm"][2], synth.FRAME_SLICE, places=9)
        self.assertIsNone(self.by_title["array 1"]["geom"])
        self.assertEqual(self.by_title["object 1"]["guid"], synth.guid_of("object 1"))
        self.assertTrue(caifz.is_undo_buffer(self.by_title[self.scene["undo_title"]]))
        self.assertFalse(caifz.is_undo_buffer(self.by_title["object 1"]))

    # ------------------------------------------------------------------ decoders
    def test_channel_round_trip(self):
        img = caifz.read_caifz_channel(self.path, self.records, self.by_title["image 1"])
        self.assertEqual(img.shape, SHAPE)
        self.assertEqual(img.dtype, np.uint8)
        self.assertTrue(np.array_equal(img, self.scene["image"]))

    def test_roi_round_trip(self):
        for title, key in [("class_b ROI", "class_b"), ("class_c ROI", "class_c"), ("object 1", "object1"),
                           ("object 2", "object2"), (self.scene["undo_title"], "undo1")]:
            b, e = caifz.read_caifz_roi_runs(self.path, self.records, self.by_title[title])
            self.assertEqual(int((e - b + 1).sum()), int(self.scene[key].sum()), title)
            mask = caifz.runs_to_volume(b, e, 1, SHAPE).astype(bool)
            self.assertTrue(np.array_equal(mask, self.scene[key]), title)

    def test_multiroi_round_trip(self):
        for title, key, shape in [("labels 1", "labels", SHAPE), ("sparse labels", "sparse", SHAPE),
                                  ("frame 1", "frame", (1, synth.NY, synth.NX))]:
            b, e, lab = caifz.read_caifz_multiroi_runs(self.path, self.records, self.by_title[title])
            self.assertTrue(np.all(b[1:] > e[:-1]), title)              # sorted, disjoint
            vol = caifz.runs_to_volume(b, e, lab, shape)
            self.assertTrue(np.array_equal(vol, self.scene[key]), title)
        counts = np.bincount(self.scene["labels"].ravel())
        b, e, lab = caifz.read_caifz_multiroi_runs(self.path, self.records, self.by_title["labels 1"])
        for k in (1, 2, 3):
            self.assertEqual(int((e - b + 1)[lab == k].sum()), int(counts[k]))

    def test_freed_nodes_are_not_read(self):
        """The node pool holds freed slots with stale runs; only nodes reachable from the root count."""
        tree = self.scene["trees"]["labels 1"]
        self.assertGreater(tree["n_free"], 0)
        flat_voxels = int((tree["end"][1:] - tree["begin"][1:] + 1).sum())      # the WRONG reading: whole pool
        b, e, lab = caifz.read_caifz_multiroi_runs(self.path, self.records, self.by_title["labels 1"])
        self.assertEqual(b.size, tree["n_live"])
        self.assertEqual(int((e - b + 1).sum()), int(np.prod(SHAPE)))
        self.assertGreater(flat_voxels, int(np.prod(SHAPE)))                    # more voxels than the grid holds
        entry = self.by_title["labels 1"]
        stored = np.frombuffer(caifz.read_caifz_record(self.path, self.records[entry["rec"][("BeginInt", 0)]]), "<u4")
        self.assertEqual(stored.size, tree["n_live"] + tree["n_free"] + 1)      # the stale nodes ARE in the file

    def test_label_names(self):
        self.assertEqual(caifz.read_caifz_label_names(self.path, self.records, self.by_title["labels 1"]), self.scene["names"])
        self.assertEqual(caifz.read_caifz_label_names(self.path, self.records, self.by_title["sparse labels"]),
                         {1: "class_a", 2: "class_b"})

    def test_empty_multiroi(self):
        entry = self.by_title["empty labels"]
        b, e, lab = caifz.read_caifz_multiroi_runs(self.path, self.records, entry)
        self.assertEqual((b.size, e.size, lab.size), (0, 0, 0))
        self.assertEqual(caifz.read_caifz_label_names(self.path, self.records, entry), {})

    def test_array_object(self):
        entry = self.by_title["array 1"]
        raw = caifz.read_caifz_record(self.path, self.records[entry["rec"][("(self)", 0)]])
        np.testing.assert_array_equal(np.frombuffer(raw, "<f8"), self.scene["array"])


class RunHelperTests(unittest.TestCase):
    """runs_to_volume and merge_touching_runs on hand-written run tables."""

    def test_runs_to_volume(self):
        b, e = np.array([0, 5, 20]), np.array([2, 5, 23])
        vol = caifz.runs_to_volume(b, e, np.array([1, 2, 3]), (2, 3, 4))
        self.assertEqual(vol.dtype, np.uint8)
        self.assertEqual(vol.ravel().tolist(), [1, 1, 1, 0, 0, 2] + [0] * 14 + [3, 3, 3, 3])
        self.assertEqual(vol[1, 2].tolist(), [3, 3, 3, 3])              # linear index = x + nx * (y + ny * z)
        self.assertEqual(caifz.runs_to_volume(b, e, 1, (2, 3, 4)).sum(), 8)
        self.assertEqual(caifz.runs_to_volume(b, e, np.array([1, 300, 2]), (2, 3, 4)).dtype, np.uint16)
        self.assertEqual(caifz.runs_to_volume(np.zeros(0, np.int64), np.zeros(0, np.int64), 1, (2, 3, 4)).sum(), 0)
        for top in (40000, 65535, 70000, 2 ** 31 - 1):                  # refused above 32767 up to 1.4.2 (known issue 373)
            vol = caifz.runs_to_volume(b, e, np.array([1, top, 2]), (2, 3, 4))
            self.assertEqual(vol.ravel().tolist(), [1, 1, 1, 0, 0, top] + [0] * 14 + [2, 2, 2, 2])
        with self.assertRaises(ValueError):                             # more than the 32-bit sums can hold
            caifz.runs_to_volume(b, e, 2 ** 31, (2, 3, 4))

    def test_merge_touching_runs(self):
        b, e = np.array([0, 4, 10, 12]), np.array([3, 6, 11, 15])
        mb, me = caifz.merge_touching_runs(b, e)
        self.assertEqual((mb.tolist(), me.tolist()), ([0, 10], [6, 15]))
        self.assertEqual(int((me - mb + 1).sum()), int((e - b + 1).sum()))      # same voxel set
        empty = np.zeros(0, np.int64)
        self.assertEqual(caifz.merge_touching_runs(empty, empty)[0].size, 0)


class CorruptedFileTests(unittest.TestCase):
    """Each deliberate corruption must be refused by the reader function that meets it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def _load(self, corrupt):
        scene = synth.write_session(self.dir / f"{corrupt}.ORSSession", corrupt=corrupt)
        _idx, records, objects = caifz.load_session(scene["path"])
        return scene["path"], records, {o["title"]: o for o in objects}

    def test_truncated_file(self):
        scene = synth.write_session(self.dir / "cut.ORSSession", corrupt="truncate")
        with self.assertRaises((ValueError, EOFError)):
            caifz.index_caifz_records(scene["path"])

    def test_channel_record_of_wrong_length(self):
        path, records, objs = self._load("channel_length")
        with self.assertRaisesRegex(ValueError, "channel record holds"):
            caifz.read_caifz_channel(path, records, objs["image 1"])

    def test_overlapping_runs(self):
        path, records, objs = self._load("overlap")
        with self.assertRaisesRegex(ValueError, "not a sorted, disjoint run list"):
            caifz.read_caifz_roi_runs(path, records, objs["class_c ROI"])
        caifz.read_caifz_roi_runs(path, records, objs["class_b ROI"])           # the other ROIs still decode

    def test_wrong_total_label_size(self):
        path, records, objs = self._load("total")
        with self.assertRaisesRegex(ValueError, "TotalLabelSize"):
            caifz.read_caifz_multiroi_runs(path, records, objs["labels 1"])

    def test_wrong_interval_count_and_root(self):
        path, records, objs = self._load(None)
        entry = objs["labels 1"]
        tree = entry["obj"].find("LabelData/TreeData")
        good_count, good_root = tree.attrib["IntervalCount"], tree.attrib["Root"]
        tree.attrib["IntervalCount"] = str(int(good_count) + 1)
        with self.assertRaisesRegex(ValueError, "IntervalCount"):
            caifz.read_caifz_multiroi_runs(path, records, entry)
        tree.attrib["IntervalCount"] = good_count
        parent = np.frombuffer(caifz.read_caifz_record(path, records[entry["rec"][("TreeData", 0)]]), "<u4")
        not_root = int(np.flatnonzero(parent != 0)[0])                          # any node that has a parent
        tree.attrib["Root"] = str(not_root)
        with self.assertRaisesRegex(ValueError, "not a node whose parent is 0"):
            caifz.read_caifz_multiroi_runs(path, records, entry)
        tree.attrib["Root"] = good_root
        caifz.read_caifz_multiroi_runs(path, records, entry)                    # restored: decodes again

    def test_unknown_channel_data_type(self):
        path, records, objs = self._load(None)
        objs["image 1"]["obj"].find("DataType").text = "3"
        with self.assertRaises(NotImplementedError):
            caifz.read_caifz_channel(path, records, objs["image 1"])


if __name__ == "__main__":
    unittest.main()
