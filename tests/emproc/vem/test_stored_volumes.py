# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/vem/test_stored_volumes.py -- the volumes of the labels that a session stores are compared with the decoded voxels.

Purpose
    Dragonfly, or a plugin of it, can store measures of the labels in LabelScalars. The volume is an independent test of the voxel size and
    of the decoded labels (since 1.5). Made-up sessions, in all three containers: equal volumes, volumes that all differ by one factor
    (another voxel size), single labels that differ (edited after the measurement), and measures that must not be used.
How to run
    python -m unittest tests.emproc.vem.test_stored_volumes
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import struct
import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd
import tifffile

ROOT = Path(__file__).resolve().parents[3]
for _p in (str(ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import synth  # noqa: E402
from emproc.vem import caifz  # noqa: E402
from emproc.vem.steps import morpho, session_read  # noqa: E402
from test_silent_faults import Case  # noqa: E402

UNIT = "CANONICAL_DIMENSION_METER_VOLUME"


def label_image() -> np.ndarray:
    a = np.zeros((6, 12, 10), np.uint8)
    a[1:3, 1:4, 1:5], a[3:5, 6:11, 2:9], a[0, 0, 0:3] = 1, 2, 3
    return a


def scalars(volumes, name="volume", unit=UNIT, slope=1.0, offset=0.0) -> synth.Node:
    """LabelScalars with two measures, the second of them `name`."""
    def doubles(tag, values):
        return synth.Node(tag, children=[synth.Node("size", text=str(len(values)))], records=[[struct.pack(f"<{len(values)}d", *values)]])
    return synth.Node("LabelScalars", {"ScalarValuesSlotCount": "2"}, children=[
        doubles("ScalarValues_0", [7.0] * len(volumes)), doubles("ScalarValues_1", list(volumes)),
        doubles("SlopeScalarValues", [1.0, slope]), doubles("OffsetScalarValues", [0.0, offset]),
        synth.Node("DescriptionScalarValues", {"Size": "2"}, children=[synth.Node("Entry", {"Value": "area"}), synth.Node("Entry", {"Value": name})]),
        synth.Node("ScalarValuesDimensionUnit_1", {"dimensionConversionFactor": "1"}, children=[synth.Node("registrationKey", text=unit)])])


class StoredVolumes(Case):
    def session(self, factors=(1, 1, 1), container="CAIFZ", **kw):
        """A session whose stored volumes are `factors` times the right ones."""
        a = label_image()
        node = synth._multiroi("labels", a, {1: "a", 2: "b", 3: "c"}, np.random.default_rng(1))[0]
        voxel = float(np.prod(self.spacing(node))) * 1e-27
        volumes = [0.0] + [np.count_nonzero(a == k) * voxel * f for k, f in enumerate(factors, start=1)]
        at = next(i for i, c in enumerate(node.children) if c.tag == "LabelScalars")
        node.children[at] = scalars(volumes, **kw)
        path = self.data / f"{container}.ORSSession"
        root = synth.Node("XVision_Objects", {"Version": "synthetic", "SaveDate": "none"}, children=[node])
        path.write_bytes(synth.container_bytes(root, container))
        return path

    def spacing(self, node):
        path = self.data / "plain.ORSSession"
        synth.write_nodes(path, [node])
        return caifz.load_session(path)[2][0]["geom"]["spacing_nm"]

    def rows(self, path, controls="report"):
        """(exit code, text, the row of session-read) of one run."""
        code, text = self.steps("session-read", session={"path": str(path), "tag": "t"}, session_read={"controls": controls, "label_controls": 1})
        table = pd.read_csv(self.work / "session_read" / "reader_validation_t.csv")
        return code, text, table[table["check"].str.contains("as the session stores them")]

    def test_equal_volumes_pass_in_every_container(self):
        for container in ("CAIFZ", "ORSZ", "ORSD"):
            with self.subTest(container=container):
                code, text, rows = self.rows(self.session(container=container))
                self.assertEqual(code, 0, text)
                self.assertEqual(rows[["kind", "value", "passed"]].values.tolist(), [["control", "3 of 3 labels", True]])

    def test_another_voxel_size_fails(self):
        code, text, rows = self.rows(self.session((8, 8, 8)), controls="enforce")
        self.assertEqual(code, 1, text)
        self.assertIn("step session-read: FAILED", text)
        self.assertEqual(rows["passed"].tolist(), [False])
        self.assertIn("the stored volumes are 8 times those of the decoded voxels", text)

    def test_the_volumes_do_not_decide_the_order_of_x_and_y(self):
        """They are a control, too, and they agree, but nothing shows the order: the session has no image."""
        code, text, rows = self.rows(self.session((1, 1, 1)), controls="enforce")
        self.assertEqual((code, rows["kind"].tolist(), rows["passed"].tolist()), (1, ["control"], [True]), text)
        self.assertIn("step session-read: NOT DECIDED", text)

    def test_single_labels_that_differ_are_named_and_do_not_fail(self):
        for factors, equal in (((1, 1.5, 1), 2), ((2, 3, 4), 0), ((1, 0, 1), 2)):
            with self.subTest(factors=factors):
                code, text, rows = self.rows(self.session(factors))
                self.assertEqual(code, 0, text)
                self.assertEqual(rows["kind"].tolist(), ["not applicable"])
                self.assertIn(f"those of the decoded voxels for {equal} of 3 labels only", text)

    def test_measures_that_are_no_volume_are_not_compared(self):
        for kw in (dict(name="surface_area"), dict(unit="CANONICAL_DIMENSION_METER_SURFACE"), dict(slope=2.0), dict(offset=1.0)):
            with self.subTest(**kw):
                code, text, rows = self.rows(self.session((8, 8, 8), **kw))
                self.assertEqual((code, len(rows)), (0, 0), text)

    def test_morpho_compares_the_image_it_measures(self):
        section = {"multiroi_title": "labels", "class_roi_titles": [], "object_roi_prefixes": [], "max_objects": 5}
        for factors, agree, exit_code in (((1, 1, 1), "True", 0), ((8, 8, 8), "False", 1), ((1, 2, 1), "CHANGED", 0)):
            with self.subTest(factors=factors):
                code, text = self.steps("morpho", session={"path": str(self.session(factors)), "tag": "t"}, morpho=section)
                table = pd.read_csv(next((self.work / "morpho").glob("morphometrics_comparison*.csv")))
                row = table[table["quantity"].str.contains("that the session stores")]
                self.assertEqual((row["agree"].astype(str).tolist(), code), ([agree], exit_code), text)
                self.assertEqual("WARNING: labels of multi-ROI" in text, agree != "True")

    def test_one_label_alone_shows_no_common_factor(self):
        verdict = caifz.compare_label_volumes(np.array([0, 2e-27]), np.array([0, 1.0]), (1, 1, 1))
        self.assertEqual(verdict[0], "changed")                            # an edited label looks the same
        path = self.data / "one.ORSSession"
        node = synth._multiroi("labels", (label_image() == 1).astype(np.uint8), {1: "a"}, np.random.default_rng(1))[0]
        volume = np.count_nonzero(label_image() == 1) * float(np.prod(self.spacing(node))) * 1e-27
        node.children[next(i for i, c in enumerate(node.children) if c.tag == "LabelScalars")] = scalars([0.0, 8 * volume])
        synth.write_nodes(path, [node])
        code, text = self.steps("session-read,morpho", session={"path": str(path), "tag": "t"}, session_read={"controls": "report", "label_controls": 1},
                                morpho={"multiroi_title": "labels", "class_roi_titles": [], "object_roi_prefixes": [], "max_objects": 5})
        self.assertEqual(code, 0, text)                                    # both readings are named, in both steps
        self.assertEqual(text.count("or they are read wrongly, or the voxel size was another one (the stored volumes are 8 times these"), 2, text)


class ManyLabels(Case):
    def test_labels_above_32767_are_exported_and_measured(self):
        """Known issue 373. The label numbers of an image of many small objects pass 32767, the limit up to 1.4.2, and 65535."""
        for top, dtype in ((32767, np.uint16), (32768, np.uint16), (65535, np.uint16), (65536, np.uint32), (90000, np.uint32), (2147483647, np.uint32)):
            with self.subTest(top=top):
                a = label_image().astype(np.uint32)
                a[a == 3], a[5, 11, 9] = top, top - 1               # at the last voxel, too
                path = self.data / f"{top}.ORSSession"
                synth.write_nodes(path, [synth._multiroi("labels", a, {1: "a"}, np.random.default_rng(1))[0]])
                code, text = self.steps("session-read,morpho", session={"path": str(path), "tag": "t"},
                                        session_read={"controls": "report", "label_controls": 1, "export_titles": ["labels"]},
                                        morpho={"multiroi_title": "labels", "class_roi_titles": [], "object_roi_prefixes": [], "max_objects": 5})
                self.assertEqual(code, 0, text)
                tiff, = (self.work / "session_read" / "export_t").glob("*.tif")
                got = tifffile.imread(tiff)
                self.assertEqual(got.dtype, dtype)
                self.assertTrue(np.array_equal(got, a))
                table = pd.read_csv(next((self.work / "morpho").glob("morphometrics.csv")))
                total = table[table.object_id == "class total"].set_index("label").voxels.to_dict()
                self.assertEqual(total, {k: int((a == k).sum()) for k in (1, 2, top - 1, top)})


class RegionsOnly(Case):
    def test_morpho_measures_a_session_without_a_label_image(self):
        """Known issue 374. A public session holds masks and pores as regions, and no multi-ROI."""
        a, path = label_image(), self.data / "regions.ORSSession"
        synth.write_nodes(path, [synth._roi("mask", a > 0), synth._roi("pore 1", a == 1), synth._roi("pore 2", a == 2)])
        section = {"class_roi_titles": ["mask"], "object_roi_prefixes": ["pore"], "max_objects": 5}
        def run(**more):
            return self.steps("morpho", session={"path": str(path), "tag": "t"}, morpho={**section, **more})
        code, text = run()
        self.assertEqual(code, 0, text)
        self.assertIn("no multi-ROI is measured", text)
        table = pd.read_csv(self.work / "morpho" / "morphometrics.csv")
        total = table[table.object_id == "class total"].set_index("class_name").voxels.to_dict()
        self.assertEqual(total, {"mask": int((a > 0).sum()), "pore 1": int((a == 1).sum()), "pore 2": int((a == 2).sum())})
        for more, said in (({"class_roi_titles": [], "object_roi_prefixes": []}, "nothing to measure"),
                           ({"compare_session": str(path), "compare_roi_to_label": {"mask": "a"}}, "multiroi_title is missing"),
                           ({"multiroi_title": "labels"}, "expected exactly one multi-ROI titled 'labels'")):
            with self.subTest(**more):
                code, text = run(**more)
                self.assertEqual(code, 1, text)
                self.assertIn(said, text)


class LabelBoxes(unittest.TestCase):
    def test_the_controls_of_session_read_give_the_values_of_the_whole_image(self):
        """The controls work slice by slice since 1.5; the numbers are those of the whole image in 64 bits, as up to 1.4.2."""
        rng = np.random.default_rng(6)
        nz, ny, nx = shape = (5, 14, 20)
        for dtype, region in ((np.uint8, (slice(1, 4), slice(3, 9), slice(2, 17))), (np.uint16, (slice(0, 5), slice(0, 1), slice(0, 20))),
                              (np.float32, (slice(4, 5), slice(2, 14), slice(11, 20)))):
            image, mask = (rng.normal(90, 20, shape)).astype(dtype), np.zeros(shape, dtype=bool)
            mask[region] = rng.random(mask[region].shape) > 0.2
            begin, end, _label = synth.volume_to_runs(mask)
            for swapped, m in ((False, mask), (True, caifz.runs_to_volume(begin, end, 1, (nz, nx, ny)).astype(bool).transpose(0, 2, 1))):
                zs = np.flatnonzero(m.any(axis=(1, 2)))
                sub, ms = image[zs].astype(np.float64), m[zs]
                difference, spread = session_read.contrast(image, begin, end, swapped)
                self.assertAlmostEqual(difference, sub[ms].mean() - sub[~ms].mean(), places=8)
                self.assertAlmostEqual(spread, sub[len(sub) // 2].std(), places=3)
            labels = rng.integers(1, 5, shape).astype(np.uint8)
            value = image.astype(np.float64)
            between = sum((labels == k).sum() * (value[labels == k].mean() - value.mean()) ** 2 for k in range(1, 5))
            self.assertAlmostEqual(session_read.eta_squared(image, labels), between / ((value - value.mean()) ** 2).sum(), places=10)
        full = np.ones(shape, dtype=bool)
        for mask in (full, ~full):
            begin, end, _label = synth.volume_to_runs(mask)
            self.assertIsNone(session_read.contrast(image, begin, end, False))

    def test_the_table_of_the_labels_is_that_of_a_search_per_label(self):
        """session-read sorts the runs once since 1.5, in place of a search through all runs for each label."""
        rng = np.random.default_rng(4)
        for n, top in ((0, 1), (1, 1), (500, 9), (500, 70000)):
            edges = np.sort(rng.choice(10 ** 11, 2 * n, replace=False)) if n else np.zeros(0, np.int64)      # beyond 32 bits, too
            begin, end, label = edges[::2].astype(np.int64), edges[1::2].astype(np.int64), rng.integers(1, top + 1, n).astype(np.uint32)
            expected = [(int(v), int(m.sum()), int((end[m] - begin[m] + 1).sum()), int(begin[m].min()), int(end[m].max()))
                        for v in np.unique(label) for m in [label == v]]
            self.assertEqual(session_read.label_table(begin, end, label), expected)

    def test_a_large_label_number_needs_no_table_of_its_size(self):
        """Volumes that the session stores are compared with the same result, whether the numbers above the stored ones have gaps or not."""
        stored = np.array([0, 3.0, 0, 5.0]) * 1e-27
        for labels, lengths in (([1, 3, 1], [2, 5, 1]), ([3, 2147483647, 1, 900, 900], [5, 4, 3, 1, 1]), ([], [])):
            labels, lengths = np.array(labels, dtype=np.uint32), np.array(lengths, dtype=np.int64)
            voxels = caifz.voxels_per_label(labels, lengths, stored)
            self.assertLessEqual(len(voxels), len(stored) + 2)
            verdict, equal, n, _factor = caifz.compare_label_volumes(stored, voxels, (1, 1, 1))
            self.assertEqual((equal, n), (2 if len(labels) else 0, 2 + len(set(labels.tolist()) - {1, 3})))
            self.assertEqual(verdict, "equal" if len(labels) == 3 else "changed")

    def test_a_label_measured_in_its_box_gives_the_rows_of_the_whole_image(self):
        """morpho looks for all boxes in one pass since 1.5, in place of the whole image once per label."""
        volume = np.zeros((9, 20, 30), dtype=np.uint16)
        volume[2:4, 3:6, 4:9] = 3
        volume[6:9, 10:20, 25:30] = 3                          # a second object, at the last slice, row and column
        volume[0:3, 0:2, 0:2] = 300                            # at the first ones; labels between them are missing
        volume[5, 9, 9] = 7
        boxes = morpho.label_boxes(volume)
        self.assertEqual(set(boxes), {3, 7, 300})
        for k, box in boxes.items():
            whole = morpho.measure(volume == k, (0.03, 0.01, 0.01), 20, {"label": k})
            self.assertEqual(morpho.measure(volume[box] == k, (0.03, 0.01, 0.01), 20, {"label": k}, first_slice=box[0].start), whole)
        self.assertEqual([(r["z_first"], r["z_last"]) for r in morpho.measure(volume[boxes[3]] == 3, (1, 1, 1), 20, {}, first_slice=2)], [(2, 8), (2, 3), (6, 8)])
        self.assertEqual(morpho.label_boxes(np.zeros((2, 2, 2), dtype=np.uint8)), {})


if __name__ == "__main__":
    unittest.main()
