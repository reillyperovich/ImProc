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

ROOT = Path(__file__).resolve().parents[3]
for _p in (str(ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import synth  # noqa: E402
from emproc.vem import caifz  # noqa: E402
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

    def rows(self, path):
        """(exit code, text, the row of session-read) of one run."""
        code, text = self.steps("session-read", session={"path": str(path), "tag": "t"}, session_read={"label_controls": 1})
        table = pd.read_csv(self.work / "session_read" / "reader_validation_t.csv")
        return code, text, table[table["check"].str.contains("as the session stores them")]

    def test_equal_volumes_pass_in_every_container(self):
        for container in ("CAIFZ", "ORSZ", "ORSD"):
            with self.subTest(container=container):
                code, text, rows = self.rows(self.session(container=container))
                self.assertEqual(code, 0, text)
                self.assertEqual(rows[["kind", "value", "passed"]].values.tolist(), [["control", "3 of 3 labels", True]])

    def test_another_voxel_size_fails(self):
        code, text, rows = self.rows(self.session((8, 8, 8)))
        self.assertEqual(code, 1, text)
        self.assertEqual(rows["passed"].tolist(), [False])
        self.assertIn("the stored volumes are 8 times those of the decoded voxels", text)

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


if __name__ == "__main__":
    unittest.main()
