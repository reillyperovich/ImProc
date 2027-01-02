# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/vem/test_nothing_left_out.py -- a vEmProc step says what it did not measure, compare or
write, and does not end with "ok" when it compared nothing. All of it since 1.4.1; every case below
ended with exit code 0 and without a word, or with a traceback, up to 1.4.0.

Covered
    session-index   ROIs in the class table, objects of one title, long and escaped titles
    morpho          labels without a name, ROIs of one title, a prefix without a match, a comparison
                    that compared nothing
    mesh            two labels of one name; a surface that is open, turned round, shifted, or of another label
    session-read    controls that cannot be made; a region that fills its slices; titles of
                    export_titles that no object has; exported TIFFs read back with two readers
    export-compare  files that a second run of the macro left as they were; a file cut short
    traced          grids of one and two slices, an empty region
    truez           a margin larger than the valid region
    inventory       a link to a folder
    configuration   a step folder that is a source folder; the tables of two sessions

How to run (repository root)
    python -m unittest discover -s tests/emproc -t .
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import json
import os
import shutil
import struct
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd
import scipy.ndimage as ndi
import tifffile
import yaml

ROOT = Path(__file__).resolve().parents[3]
for _p in (str(ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import synth  # noqa: E402
from emproc.vem import caifz, cli  # noqa: E402
from emproc.vem.config import Config, ConfigError  # noqa: E402
from emproc.vem.steps import NOT_DECIDED, NOT_VERIFIED, load_step, mesh, session_read  # noqa: E402

TRACED = dict(object_roi_prefixes=["obj"], rim_yes=0.5, rim_uncertain=0.2, sparse_below=0.5, filled_from=0.9, round_multiple=5)


def labels(shape=(12, 40, 48)) -> np.ndarray:
    """Label 1: 4 x 10 x 10 voxels; label 2: 4 x 10 x 20 voxels."""
    lab = np.zeros(shape, np.uint8)
    lab[2:6, 5:15, 5:15] = 1
    lab[2:6, 20:30, 20:40] = 2
    return lab


def image_of(mask) -> np.ndarray:
    """An 8-bit image that shows `mask` brighter than the rest, with noise."""
    rng = np.random.default_rng(0)
    return ndi.gaussian_filter(np.where(mask, 170.0, 80.0) + rng.normal(0, 8, mask.shape), 1).astype(np.uint8)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.work = self.dir / "work"

    def session(self, name="s", **objects) -> str:
        return synth.write_objects(self.dir / f"{name}.ORSSession", **objects)

    def step(self, name: str, session: str | None = None, tag="t", undecided=0, **section) -> tuple[int, str]:
        """(return value, everything printed). undecided: what is returned for session_read as NOT_DECIDED. Many of these sessions are too small or too even to show the
        order of x and y, which is the subject of test_a_control_that_cannot_be_made_is_named only."""
        data = {"work_dir": str(self.work), name: section}
        if session:
            data["session"] = {"path": session, "tag": tag}
        cfg = Config(data)
        cfg.check_step(name)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = load_step(name).run(cfg)
        return undecided if code == NOT_DECIDED else code, buf.getvalue()

    def table(self, name: str) -> pd.DataFrame:
        return pd.read_csv(self.work / name, keep_default_na=False)


class ObjectsWithoutData(Base):
    """Known issue 470. In a CAIFZ session an image and a region without a data record were in no table and in no message."""

    def test_both_are_named_and_an_undo_buffer_is_not(self):
        mask = labels() == 1
        node = synth.Node
        def image(title):
            return node("CxvChannel", {"GUID": synth.guid_of(title) + "CxvChannel", "isRepresentable": "true"},
                        children=synth._common("CxvChannel", title) + [node("DataType", text="0"), node("TSize", text="1"), node("ValueSlope", text="1"),
                                                                       node("ValueOffset", text="0"), synth._geometry(mask.shape[::-1])], records=[[image_of(mask).tobytes()]])
        for container in ("CAIFZ", "ORSD"):
            with self.subTest(container):
                nodes = [image("image A"), image("image B"), synth._roi("region A", mask), synth._roi("region B", mask), synth._roi("undoROI1", mask)]
                for n in (nodes[1], nodes[3], nodes[4]):
                    n.records = []
                path = self.dir / f"{container}.ORSSession"
                path.write_bytes(synth.container_bytes(node("XVision_Objects", {"Version": "s"}, children=nodes), container))
                code, text = self.step("session_read", str(path), tag=container)
                self.assertEqual(code, 1, text)                          # the image has no voxels, and its size says that it should
                self.assertIn("image B", text)
                table = self.table(f"session_read/session_objects_{container}.csv").set_index("title")
                self.assertEqual({"image A", "region A", "region B"} - set(table.index), set())
                self.assertEqual("undoROI1" in table.index, container == "ORSD")


class SessionIndex(Base):
    def test_every_object_is_counted(self):
        lab = labels()
        s = self.session(rois=[("A &amp; B", lab == 1), ("roi", lab == 1), ("roi", lab == 2), ("t" * 230, lab == 2)],
                         multis=[("seg", lab, {1: "cell", 2: "n"})])
        code, text = self.step("session_index", s)
        self.assertEqual(code, 0)
        self.assertIn(f"; data records: {len(caifz.load_session(s)[1])}\n", text)       # a number of XML elements up to 1.4.2 (421)
        classes = self.table("session_index/session_index_classes.csv").set_index("object_class").distinct_objects.to_dict()
        self.assertEqual(classes, {"CxvVolume_ROI": 4, "CxvLabeledMultiROI": 1})
        obj = self.table("session_index/session_index_objects.csv").set_index("title").objects.to_dict()
        self.assertEqual(obj, {"A & B": 1, "roi": 2, "t" * 230: 1, "seg": 1})
        self.assertIn("1 object(s) share title and grid with another one", text)
        self.assertNotIn("WARNING", text)

    def test_objects_are_counted_and_not_references_to_them(self):
        """Known issue 421: identifiers in <DeleteSet> are of deleted objects, and an object may have no such element at all."""
        s = self.dir / "s.ORSSession"
        node = synth.Node
        deleted = node("DeleteSet", children=[node("GUID", text=synth.guid_of(f"gone {i}") + "CxvChannel") for i in range(3)])
        short = node("CxvVectorField", {"GUID": "3902195354646693522CxvVectorField"}, children=[deleted])   # 19 digits, as in public files
        synth.write_nodes(s, [short, synth._roi("roi", labels() == 1)])
        self.assertEqual(self.step("session_index", str(s))[0], 0)
        classes = self.table("session_index/session_index_classes.csv").set_index("object_class").distinct_objects.to_dict()
        self.assertEqual(classes, {"CxvVectorField": 1, "CxvVolume_ROI": 1})

    def test_a_file_without_an_object_that_can_be_read_is_named(self):
        """Known issue 422: a file with a vector field alone gave empty tables, "ok" and not a word."""
        node = synth.Node
        field = node("CxvVectorField", {"GUID": synth.guid_of("field") + "CxvVectorField"}, children=[node("title", text="field")],
                     records=[[b"\1\0\0\0" * 6]])
        s = synth.write_nodes(self.dir / "s.ORSObject", [field])
        want = "WARNING: the file holds no image, ROI or multi-ROI, the only objects that are read here; it holds CxvVectorField"
        for name in ("session_index", "session_read"):
            code, text = self.step(name, s)
            self.assertEqual(code, 0)
            self.assertIn(want, text)
        checks = self.table("session_read/reader_validation_t.csv").set_index("check")
        self.assertEqual(checks.loc["the file holds an image, a ROI or a multi-ROI", "kind"], "not applicable")
        s = synth.write_nodes(self.dir / "both.ORSSession", [field, synth._roi("roi", labels() == 1)])     # beside a ROI: no warning
        for name in ("session_index", "session_read"):
            self.assertNotIn("the file holds no image", self.step(name, s)[1])

    def test_a_box_that_is_no_whole_number_of_voxels_is_named(self):
        """nx, ny and nz are rounded: up to 1.4.1 without a word (KNOWN_ISSUES 268)."""
        s = Path(self.session(rois=[("even", labels() == 1), ("odd", labels() == 2)]))
        data = s.read_bytes()
        at = data.index(b"direction0Size=", data.index(b"<title>odd"))         # in the box of the second object
        value = data[at:].split(b'"')[1]
        half = f"{float(value) * 48.5 / 48:.{len(value) - 6}e}".encode()         # half a voxel more, in as many characters: 2.42...e-07
        self.assertEqual(len(half), len(value))
        s.write_bytes(data[:at] + data[at:].replace(value, half, 1))
        code, text = self.step("session_index", str(s))
        self.assertEqual(code, 0)
        self.assertIn("WARNING: the box of 1 object(s) is no whole number of voxels: nx, ny, nz are rounded: 'odd'", text)


class Morpho(Base):
    def morpho(self, session, **section):
        return self.step("morpho", session, **{**dict(multiroi_title="seg", class_roi_titles=[], object_roi_prefixes=[],
                                                      max_objects=10), **section})

    def test_the_objects_of_a_class_without_rows_of_their_own_are_in_the_warnings(self):
        """Known issue 499. Above max_objects a class has no rows for its objects, and the warnings left these objects out: a class of many
        small or cut objects passed without a word."""
        lab = np.zeros((12, 40, 48), np.uint8)
        lab[4:7, 0:36:6, 4:44:8] = 1                                    # 6 x 5 objects of 3 voxels; those of the first row touch the border
        for limit in (30, 29, 1, 0):
            with self.subTest(max_objects=limit):
                code, text = self.morpho(self.session(multis=[("seg", lab, {1: "vesicle"})]), max_objects=limit)
                self.assertEqual(code, 0, text)
                self.assertEqual(len(self.table("morpho/morphometrics.csv")), 31 if limit == 30 else 1)
                self.assertIn("WARNING: 5 of 30 single objects touch the border", text)
                self.assertIn("WARNING: 30 of 30 single objects have fewer than 113 voxels", text)
                self.assertEqual(f"1 class(es) hold more objects than morpho.max_objects ({limit})" in text and "'vesicle' (30)" in text, limit < 30)

    def test_a_region_of_two_pieces_is_one_object_for_the_warnings(self):
        two = np.zeros((12, 40, 48), bool)
        two[4:6, 0:3, 5:8] = two[4:6, 20:23, 5:8] = True
        code, text = self.morpho(self.session(multis=[("seg", labels(), {1: "a", 2: "b"})], rois=[("mito 1", two)]), object_roi_prefixes=["mito"])
        self.assertEqual(code, 0, text)
        self.assertIn("WARNING: 1 of 3 single objects touch the border", text)
        self.assertIn("WARNING: 1 of 3 single objects have fewer than 113 voxels", text)

    def test_flat_voxels_of_a_region_beside_a_label_image_of_cubes_are_named(self):
        """Known issue 499. Only the label image was looked at."""
        nodes = [synth._multiroi("seg", labels(), {1: "a", 2: "b"}, np.random.default_rng(1))[0], synth._roi("nucleus", labels() == 1)]
        def spacing(node, nm):
            box = next(c for c in node.children if c.tag == "orientationBox")
            for i, v in enumerate(nm):
                n = float(box.attrib[f"direction{i}Size"]) / float(box.attrib[f"direction{i}Spacing"])
                box.attrib.update({f"direction{i}Spacing": repr(v * 1e-9), f"direction{i}Size": repr(v * 1e-9 * n)})
        for flat in (False, True):
            with self.subTest(flat=flat):
                spacing(nodes[0], (10, 10, 10))
                spacing(nodes[1], (10, 10, 50 if flat else 10))
                code, text = self.morpho(synth.write_nodes(self.dir / "flat.ORSSession", nodes), class_roi_titles=["nucleus"])
                self.assertEqual(code, 0, text)
                self.assertEqual("WARNING: the voxels are not cubes" in text, flat)

    def test_a_region_on_a_grid_of_its_own_is_named(self):
        """Known issue 500. The slices of a cropped region count from its own first slice, and nothing said so."""
        lab = labels()
        def region(first, last):
            node = synth._roi("cropped", lab[first:last] == 1)
            node.children = [c for c in node.children if c.tag != "orientationBox"]
            o = synth.ORIGIN_NM
            node.children.append(synth._geometry((48, 40, last - first), (o[0], o[1], o[2] + first * synth.SPACING_NM[2])))
            return node
        image = synth.Node("CxvChannel", {"GUID": synth.guid_of("img") + "CxvChannel", "isRepresentable": "true"}, children=synth._common("CxvChannel", "img") + [
            synth.Node("DataType", text="0"), synth.Node("TSize", text="1"), synth.Node("ValueSlope", text="1"), synth.Node("ValueOffset", text="0"),
            synth._geometry((48, 40, 12))], records=[[image_of(lab).tobytes()]])
        multi = synth._multiroi("seg", lab, {1: "a", 2: "b"}, np.random.default_rng(1))[0]
        for first, last, own in ((0, 12, False), (2, 8, True)):
            path = synth.write_nodes(self.dir / f"{first}.ORSSession", [image, multi, region(first, last)])
            for step in (lambda: self.morpho(path, class_roi_titles=["cropped"]), lambda: self.step("session_read", path)):
                with self.subTest(own=own):
                    code, text = step()
                    self.assertEqual(code, 0, text)
                    self.assertEqual("WARNING: 1 object(s) lie on a grid of their own" in text, own, text)
                    self.assertNotIn("'seg'" if own else "grid of their own", "".join(x for x in text.splitlines() if "grid of their own" in x))

    def test_a_label_without_a_name_is_measured(self):
        lab = labels()
        for names in ({1: "cell"}, {}):
            with self.subTest(names=names):
                code, text = self.morpho(self.session(multis=[("seg", lab, names)]))
                self.assertEqual(code, 0)
                t = self.table("morpho/morphometrics.csv")
                self.assertEqual(dict(zip(t.label, t.voxels)), {1: 400, 2: 800})
                self.assertEqual(t.class_name.tolist(), [names.get(1, ""), ""])
                self.assertIn("have no name in the session", text)

    def test_regions_of_one_title_are_all_measured(self):
        lab = labels()
        s = self.session(rois=[("mito 1", lab == 1), ("mito 1", lab == 2), ("mito 2", lab == 2)], multis=[("seg", lab, {1: "a", 2: "b"})])
        code, _text = self.morpho(s, object_roi_prefixes=["mito"])
        self.assertEqual(code, 0)
        t = self.table("morpho/morphometrics.csv")
        t = t[t.source == "object ROI"]
        self.assertEqual(sorted(t.voxels), [400, 800, 800])
        self.assertEqual(t.class_name.nunique(), 3)                          # "mito 1 [identifier]" twice, and "mito 2"
        self.assertIn("mito 2", t.class_name.tolist())

    def test_a_prefix_that_no_title_has_fails(self):
        s = self.session(rois=[("mito 1", labels() == 1)], multis=[("seg", labels(), {1: "a", 2: "b"})])
        code, text = self.morpho(s, object_roi_prefixes=["mitto"])
        self.assertEqual(code, 1)
        self.assertIn("no ROI title begins with 'mitto'", text)
        self.assertIn("no ROI of the session has this prefix", self.table("morpho/morphometrics_comparison.csv").note.tolist())

    def test_a_comparison_that_compared_nothing_is_no_success(self):
        lab = labels()
        s = self.session(multis=[("seg", lab, {1: "cell", 2: "n"})])
        other = self.session("other", rois=[("cell ROI", lab == 1)])
        cases = {"same voxels": ({"cell ROI": "cell"}, 0, "True"), "title": ({"cel ROI": "cell"}, 1, "NOT COMPARED"),
                 "label": ({"cell ROI": "cells"}, 1, "NOT COMPARED"), "no pairs": ({}, 1, "NOT COMPARED")}
        for name, (pairs, expected, agree) in cases.items():
            with self.subTest(case=name):
                code, text = self.morpho(s, compare_session=other, compare_roi_to_label=pairs)
                self.assertEqual(code, expected, text)
                self.assertEqual(self.table("morpho/morphometrics_comparison.csv").agree.astype(str).tolist()[-1], agree)
        code, text = self.morpho(s, compare_roi_to_label={"cell ROI": "cell"})          # pairs named, and no session to compare with
        self.assertEqual(code, 1, text)
        self.assertEqual(self.table("morpho/morphometrics_comparison.csv").note.tolist()[-1], "compare_session not given")
        self.assertEqual(self.morpho(s)[0], 0)                                           # nothing asked for
        # two labels of one name: which one is meant is not known
        twice = self.session("twice", multis=[("seg", lab, {1: "cell", 2: "cell"})])
        self.assertEqual(self.morpho(twice, compare_session=other, compare_roi_to_label={"cell ROI": "cell"})[0], 1)


class Mesh(Base):
    SHAPE = (10, 20, 24)

    def setUp(self):
        super().setUp()
        nz, ny, nx = self.SHAPE
        lo = np.array(synth.ORIGIN_NM) * 1e-6
        self.box = synth.box_triangles(lo, lo + np.array([nx, ny, nz]) * np.array(synth.SPACING_NM) * 1e-6)
        self.full = np.ones(self.SHAPE, np.uint8)

    def mesh(self, triangles, session):
        synth.write_binary_stl(self.dir / "m.stl", triangles)
        code, text = self.step("mesh", session, multiroi_title="seg", label_name="cell", stl=str(self.dir / "m.stl"))
        return code, text, self.table("mesh/mesh_vs_voxels.csv").set_index("measure").value

    def test_the_comparison_is_judged(self):
        s = self.session(multis=[("seg", self.full, {1: "cell"})])
        small = np.zeros_like(self.full)
        small[2:5, 2:5, 2:5] = 1
        other = self.session("other", multis=[("seg", small, {1: "cell"})])
        turned = self.box.copy()
        turned[[0, 5]] = turned[[0, 5], ::-1]                                # still every edge has two triangles
        for name, tri, session, expected, result, word in (
                ("right", self.box, s, 0, "agrees", ""),
                ("inwards", self.box[:, ::-1], s, 0, "agrees", "NOTE: all triangles of the surface face inwards"),
                ("open", self.box[:-1], s, NOT_VERIFIED, "volume not compared", "NOT VERIFIED: the surface has gaps"),
                ("two turned", turned, s, NOT_VERIFIED, "volume not compared", "has triangles turned against their neighbours"),
                ("shifted", self.box + 1e-4, s, 1, "does not agree", "voxels (x, y, z) from that of the voxels of the label"),
                ("another label", self.box, other, 1, "does not agree", "times that of the voxels of label 'cell'")):
            with self.subTest(surface=name):
                code, text, t = self.mesh(tri, session)
                self.assertEqual((code, t["result"]), (expected, result), text)
                self.assertIn(word, text)
                if expected == NOT_VERIFIED:
                    self.assertEqual((t["stl_encloses_a_volume"], t["volume_ratio_stl_over_voxels"]), ("False", ""))
                elif expected == 0:
                    self.assertAlmostEqual(float(t["volume_ratio_stl_over_voxels"]), 1.0, places=5)

    def test_a_label_that_does_not_begin_at_the_grid_origin(self):
        """A surface that fits its label is right wherever the label begins; the corner is not that of the grid."""
        lab = np.zeros((10, 20, 500), np.uint8)
        lab[:, :, 4:] = 1                                                    # the mesh box is 0.8 % shorter than the grid box
        s = self.session(multis=[("seg", lab, {1: "cell"})])
        lo = np.array(synth.ORIGIN_NM) * 1e-6
        step = np.array(synth.SPACING_NM) * 1e-6
        right = synth.box_triangles(lo + [4 * step[0], 0, 0], lo + np.array([500, 20, 10]) * step)
        code, text, t = self.mesh(right, s)
        self.assertEqual((code, t["result"]), (0, "agrees"), text)
        code, text, t = self.mesh(right - [4 * step[0], 0, 0], s)            # moved to the grid origin: wrong
        self.assertEqual((code, t["result"]), (1, "does not agree"), text)
        self.assertIn("[-4.0, ", text)

    def test_a_label_in_the_middle_of_the_grid(self):
        """Up to 1.4.0 the unit was tested against the box of the whole grid, and the step stopped with every such label."""
        lab = np.zeros((36, 40, 48), np.uint8)
        lab[9:19, 11:21, 13:31] = 1                                          # 18 x 10 x 10 voxels
        s = self.session(multis=[("seg", lab, {1: "cell"})])
        step = np.array(synth.SPACING_NM) * 1e-6
        lo = np.array(synth.ORIGIN_NM) * 1e-6 + np.array([13, 11, 9]) * step
        code, text, t = self.mesh(synth.box_triangles(lo, lo + np.array([18, 10, 10]) * step), s)
        self.assertEqual((code, t["result"], t["stl_extent_um"]), (0, "agrees", t["label_box_um"]), text)
        # the same volume and lower corner, but 36 x 5 x 10 voxels: only the sides of the box tell
        code, text, t = self.mesh(synth.box_triangles(lo, lo + np.array([36, 5, 10]) * step), s)
        self.assertEqual((code, t["result"]), (1, "does not agree"), text)
        self.assertIn("the box of the surface is [18.0, -5.0, 0.0] voxels longer (x, y, z)", text)
        for unit, factor in (("micrometres", 1e3), ("nanometres", 1e6), ("metres", 1e-3)):
            with self.subTest(unit=unit), self.assertRaisesRegex(ValueError, f"unit unknown; it fits a surface in {unit}"):
                self.mesh(synth.box_triangles(lo * factor, (lo + np.array([18, 10, 10]) * step) * factor), s)

    def test_a_surface_file_that_holds_no_surface(self):
        s = self.session(multis=[("seg", self.full, {1: "cell"})])
        for name, content, word in (("text", b"solid cell\nendsolid cell\n" * 9, "is a text STL, not a binary STL"),
                                    ("empty", bytes(84), "holds no triangle"), ("cut", bytes(80) + b"\x05\0\0\0" + bytes(60), "is not a binary STL")):
            (self.dir / f"{name}.stl").write_bytes(content)
            with self.subTest(file=name), self.assertRaisesRegex(ValueError, f"{name}.stl {word}"):
                self.step("mesh", s, multiroi_title="seg", label_name="cell", stl=str(self.dir / f"{name}.stl"))

    def test_the_first_voxel_of_runs_that_cross_rows_and_slices(self):
        rng = np.random.default_rng(3)
        for _ in range(20):
            vol = ndi.binary_dilation(rng.random((4, 5, 6)) > 0.97, iterations=1)
            vol[0, 0, 0] = False
            if not vol.any():
                continue
            begin, end, _label = synth.volume_to_runs(vol)                   # runs over the ends of rows and slices
            self.assertEqual([c.tolist() for c in caifz.voxel_box(begin, end, vol.shape[::-1])],
                             [[f(i) for i in np.nonzero(vol)][::-1] for f in (min, max)])

    def test_the_box_of_an_object_holds_the_voxels_of_the_whole_grid(self):
        """traced and morpho paint an object into its own box since 1.5, not into the whole grid."""
        from emproc.vem.steps import traced
        rng = np.random.default_rng(5)
        for k in range(60):
            grid = np.zeros(tuple(int(v) for v in rng.integers(1, 9, 3)), dtype=bool)
            part = tuple(slice(*sorted((int(rng.integers(0, n + 1)), int(rng.integers(0, n + 1))))) for n in grid.shape)
            grid[part] = rng.random(grid[part].shape) > (0.2, 0.7, -1)[k % 3]          # -1: a full box, whose runs go over rows and slices
            begin, end, _label = synth.volume_to_runs(grid)
            box, corner = caifz.runs_in_box(begin, end, grid.shape[::-1])
            again = np.zeros_like(grid)
            again[tuple(slice(c, c + n) for c, n in zip(corner, box.shape))] = box
            self.assertTrue(np.array_equal(again, grid), grid.shape)
            if grid.any():
                slices = traced.shape_measures(begin, end, grid.shape[::-1], 0.5, 0.25)
                self.assertEqual({z: m["labelled_voxels"] for z, m in slices.items()}, {z: int(s.sum()) for z, s in enumerate(grid) if s.any()})

    def with_geometry(self, triangles, session, **geometry):
        """The step on a session whose label image has another place or direction of its grid."""
        real = caifz.load_session

        def load(path):
            idx, records, objs = real(path)
            return idx, records, [dict(o, geom=dict(o["geom"], **geometry)) for o in objs]
        with mock.patch.object(caifz, "load_session", side_effect=load):
            return self.mesh(triangles, session)

    def test_a_grid_that_was_turned_or_mirrored(self):
        s = self.session(multis=[("seg", self.full, {1: "cell"})])
        nz, ny, nx = self.SHAPE
        origin, size = np.array([700.0, -300.0, 50.0]), np.array([nx, ny, nz]) * np.array(synth.SPACING_NM)
        c, i = np.cos(0.4), np.sin(0.4)
        for name, axes in (("columns along +y, rows along -x", [(0, 1, 0), (-1, 0, 0), (0, 0, 1)]), ("rows along -y", [(1, 0, 0), (0, -1, 0), (0, 0, 1)]),
                           ("turned by 0.4 rad", [(c, i, 0), (-i, c, 0), (0, 0, 1)])):
            with self.subTest(grid=name):
                box = synth.box_triangles(np.zeros(3), size)                             # in the coordinates of the grid
                right = (origin + box @ np.array(axes, float)) * 1e-6                    # in the room, in millimetres
                code, text, t = self.with_geometry(right, s, axes=axes, origin_nm=tuple(origin))
                self.assertEqual((code, t["result"]), (0, "agrees"), text)
                code, text, t = self.with_geometry(right + 1e-4, s, axes=axes, origin_nm=tuple(origin))
                self.assertEqual((code, t["result"]), (NOT_VERIFIED, "not compared"), text)
                self.assertIn("was turned or mirrored in Dragonfly", text)

    def test_a_session_without_an_origin(self):
        s = self.session(multis=[("seg", self.full, {1: "cell"})])
        code, text, t = self.with_geometry(self.box, s, origin_nm=None)
        self.assertEqual((code, t["result"]), (NOT_VERIFIED, "not compared"), text)
        self.assertIn("stores no origin of the grid", text)

    def test_the_surface_of_many_small_objects(self):
        """The marching-cubes surface of single voxels holds a sixth of them: it is right, although far from the volume of the voxels."""
        from skimage.measure import marching_cubes

        lab = np.zeros((70, 41, 61), np.uint8)                                          # more slices than two pieces of the computation
        lab[::3, ::2, ::2] = 1
        lab[0, 0, 0] = lab[-1, -1, -1] = lab[10:20, 5:15, 5:15] = 1
        s = self.session(multis=[("seg", lab, {1: "cell"})])
        verts, faces, _n, _v = marching_cubes(np.pad(lab, 1).astype(np.float32), level=0.5)
        room = (np.array(synth.ORIGIN_NM) + (verts[:, ::-1] - 0.5) * np.array(synth.SPACING_NM)) * 1e-6     # voxel k: from k to k + 1
        code, text, t = self.mesh(room[faces], s)
        self.assertEqual((code, t["result"]), (0, "agrees"), text)
        self.assertLess(float(t["volume_ratio_stl_over_voxels"]), 0.5)
        self.assertAlmostEqual(float(t["volume_ratio_stl_over_marching_cubes"]), 1.0, places=5)
        whole = self.session("whole", multis=[("seg", np.ones_like(lab), {1: "cell"})])
        self.assertEqual(self.mesh(room[faces], whole)[2]["result"], "does not agree")

    def test_the_volume_inside_the_marching_cubes_surface(self):
        from skimage.measure import marching_cubes

        rng = np.random.default_rng(5)
        for shape in ((1, 4, 5), (31, 6, 7), (33, 9, 8), (65, 5, 6)):
            vol = ndi.binary_dilation(rng.random(shape) > 0.97, iterations=1)
            vol[0, 0, 0] = True
            verts, faces, _n, _v = marching_cubes(np.pad(vol, 1).astype(np.float32), level=0.5)
            t = verts[faces].astype(float) - verts.mean(0)
            whole = abs(np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6)
            begin, end, _label = synth.volume_to_runs(vol)
            self.assertAlmostEqual(mesh.marching_cubes_volume(begin, end, shape[::-1]) / whole, 1.0, places=4, msg=str(shape))

    def test_a_table_of_an_earlier_run_does_not_stay_beside_a_run_that_stops(self):
        s = self.session(multis=[("seg", self.full, {1: "cell"})])
        self.assertEqual(self.mesh(self.box, s)[0], 0)
        with self.assertRaisesRegex(ValueError, "unit unknown"):
            self.mesh(self.box * 1000, s)
        self.assertFalse((self.work / "mesh/mesh_vs_voxels.csv").exists())
        self.assertEqual(len(list((self.work / "mesh/_superseded").glob("*__mesh_vs_voxels.csv"))), 1)

    def test_a_label_without_voxels(self):
        with self.assertRaisesRegex(ValueError, "the label 'none' of 'seg' holds no voxel"):
            self.step("mesh", self.session(multis=[("seg", self.full, {1: "cell", 2: "none"})]), multiroi_title="seg", label_name="none", stl="none.stl")

    def test_the_tables_of_two_sessions_stay_and_say_whose_they_are(self):
        """docs/emproc/vem/WORKFLOW.md, several sessions with one configuration: up to 1.4.0 the table of the second replaced the first."""
        less = self.full.copy()
        less[5, 5, 5] = 0                                                    # one voxel of 4800, which the comparison allows
        a, b = (self.session(name, multis=[("seg", lab, {1: "cell"})]) for name, lab in (("monday", self.full), ("friday", less)))
        synth.write_binary_stl(self.dir / "m.stl", self.box)
        path = self.dir / "pipeline.yaml"
        path.write_text(yaml.safe_dump({"work_dir": str(self.work), "session": {"path": a, "tag": "monday"},
                                        "mesh": dict(multiroi_title="seg", label_name="cell", stl=str(self.dir / "m.stl"))}))
        for extra in ([], ["--session", b, "--tag", "friday"]):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(["--config", str(path), "--steps", "mesh", *extra]), 0)
        for end, tag, voxels in (("", "monday", 4800), ("_friday", "friday", 4799)):
            t = self.table(f"mesh/mesh_vs_voxels{end}.csv").set_index("measure").value
            self.assertEqual((t["tag"], t["source_session"], int(t["voxel_count"])), (tag, f"{tag}.ORSSession", voxels))

    def test_two_labels_of_one_name_are_refused(self):
        lab = self.full.copy()
        lab[0, 0, 0] = 2
        with self.assertRaisesRegex(ValueError, "2 labels of 'seg' are named 'cell'"):
            self.mesh(self.box, self.session(multis=[("seg", lab, {1: "cell", 2: "cell"})]))


class SessionRead(Base):
    def checks(self) -> pd.DataFrame:
        return self.table("session_read/reader_validation_t.csv")

    def test_images_of_16_bit_and_float_are_read_and_exported(self):
        """Known issue 323: only 8-bit images were read, and a session with another one failed."""
        region = np.zeros((6, 60, 90), bool)
        region[1:5, 8:25, 50:80] = True
        img = image_of(region).astype(np.float64)
        wide = np.round(img * 257).astype("<u2")                              # above 32767: a signed reading would show it
        real = (img * 0.37 - 40.5).astype("<f4")
        holes = real.copy()
        holes[0, 0, 0] = np.nan                                               # a voxel without a value is kept, and is no failure
        self.assertGreater(wide.max(), 32767)
        s = self.session(channels=[("wide", wide), ("real", real), ("holes", holes)], rois=[("r", region)])
        code, text = self.step("session_read", s, export_titles=["wide", "real", "holes"])
        self.assertEqual(code, 0, text)
        folder = self.work / "session_read" / "export_t"
        for row in pd.read_csv(folder / "export_manifest.csv").itertuples():
            want = dict(wide=wide, real=real, holes=holes)[row.title]
            got = tifffile.imread(folder / row.output_file)
            self.assertEqual((got.dtype, got.shape, got.tobytes()), (want.dtype, want.shape, want.tobytes()), row.title)
            self.assertEqual((row.dragonfly_data_type, row.value_slope, row.value_offset), (2 if row.title == "wide" else 6, 1, 0))

    def test_a_float_export_is_compared_value_by_value(self):
        """A voxel without a value (NaN) in both is no difference, and small float values are not equal "within 0.5"."""
        from emproc.vem.steps import export_compare
        stored = (np.random.default_rng(5).random((3, 4, 5)) / 100).astype("<f4")
        entry = dict(obj=ET.fromstring("<CxvChannel><ValueSlope>0.5</ValueSlope><ValueOffset>0</ValueOffset></CxvChannel>"))
        self.assertIn("ValueSlope (0.5)", export_compare.diagnose("channel", stored * np.float32(0.5), stored, entry))
        self.assertEqual(export_compare.diagnose("channel", stored + np.float32(0.01), stored, entry), "unexplained")
        whole = np.arange(60, dtype="<u2").reshape(3, 4, 5)
        self.assertIn("within 0.5", export_compare.diagnose("channel", np.round(whole * 0.5).astype("<u2"), whole, entry))

        region = np.zeros((6, 60, 90), bool)
        region[1:5, 8:25, 50:80] = True
        image = image_of(region).astype("<f4")
        image[0, 0, 0] = np.nan
        s = self.session(channels=[("holes", image)], rois=[("r", region)])
        self.assertEqual(self.step("session_read", s, export_titles=["holes"])[0], 0)
        folder = self.work / "session_read" / "export_t"
        synth.as_dragonfly(folder)
        cfg = Config({"session": {"path": s, "tag": "t"}, "work_dir": str(self.work), "export_compare": {"export_dir": str(folder)}})
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = load_step("export_compare").run(cfg)
        self.assertEqual(code, 0, out.getvalue())

    def test_a_control_that_cannot_be_made_is_named(self):
        square = np.zeros((10, 48, 48), bool)
        square[2:6, 5:15, 8:40] = True
        for name, channels in (("square", [("img", image_of(square))]), ("no image", [])):
            with self.subTest(case=name):
                session = self.session(channels=channels, rois=[("r", square)], multis=[("seg", square.astype("u1"), {1: "cell"})])
                code, text = self.step("session_read", session, controls="report")
                self.assertEqual((code, "NOT DECIDED" in text), (0, False))
                code, text = self.step("session_read", session, undecided=NOT_DECIDED)
                self.assertEqual(code, NOT_DECIDED)                          # nothing is wrong, and nothing shows that it is right; 0 up to 1.4.2
                self.assertIn("NOT DECIDED: compare an object with an export made in Dragonfly", text)
                self.assertGreaterEqual((self.checks().kind == "not applicable").sum(), 2)
                self.assertIn("WARNING: no layout control could be made on this session", text)

    @staticmethod
    def stored_exchanged(a):
        """The same bytes as from a file in which y runs fastest: the shape is kept, the order is wrong."""
        return np.ascontiguousarray(a.transpose(0, 2, 1)).reshape(a.shape)

    def test_what_only_chance_decides_fails_nothing(self):
        """Known issue 187: up to 1.4.1 a right session failed when the swapped order was better by the last digit: with an image nearly
        as high as wide, with a region without contrast, or with plain noise. The seeds are such that it is better in every case."""
        rng, seen = np.random.default_rng(3), {"channel": 0, "ROI": 0, "multi-ROI": 0}
        nz, ny, nx = shape = (6, 60, 90)
        region = np.zeros(shape, bool)
        region[1:5, 8:25, 50:80] = True
        noise = [np.clip(rng.normal(120, 20, shape), 1, 255).astype(np.uint8) for _ in range(8)]
        waves = [np.clip(120 + 50 * np.sin((np.arange(91) + p) / 9.0) + rng.normal(0, 4, (6, 90, 91)), 1, 255).astype(np.uint8) for p in range(4)]
        for i, img in enumerate(noise + waves):
            with self.subTest(i=i, shape=img.shape):
                mask = region if img.shape == shape else np.zeros(img.shape, bool)
                s = self.session(channels=[("img", img)], rois=[("r", mask)] if mask.any() else [],
                                 multis=[("seg", mask.astype("u1") + 1, {1: "out", 2: "in"})])
                code, text = self.step("session_read", s)
                self.assertEqual(code, 0, text)
                for c in self.checks().itertuples():
                    if "by more than chance" in str(c.note):
                        self.assertEqual((c.kind, c.passed), ("not applicable", True))
                        seen[c.check.split(" ")[0]] += 1
        self.assertTrue(all(seen.values()), seen)                             # each control was in this place at least once

    def test_a_wrong_order_is_still_found_in_a_noisy_image(self):
        """The limits of chance must hide no exchanged order: a faint region in strong noise, and an image 90 x 100 pixels."""
        z, y, x = np.ogrid[:12, :90, :100]
        for name, contrast, sd, scale in (("faint", 14, 40, 6.0), ("nearly square", 40, 10, 6.0), ("clear", 60, 10, 6.0)):
            with self.subTest(name):
                region = np.zeros((12, 90, 100), bool)
                region[2:10, 10:35, 20:70] = True
                noise = np.random.default_rng(8).normal(0, sd, region.shape)
                noise[:, 1:] = (noise[:, 1:] + noise[:, :-1]) / 1.4
                noise[..., 1:] = (noise[..., 1:] + noise[..., :-1]) / 1.4          # neighbours are alike, as in every real image
                img = np.clip(120 + contrast * region + noise, 1, 255).astype(np.uint8)
                self.assertEqual(self.step("session_read", self.session(channels=[("img", img)], rois=[("r", region)]))[0], 0)
                code, text = self.step("session_read", self.session(channels=[("img", self.stored_exchanged(img))], rois=[("r", region)]))
                self.assertEqual(code, 1, text)
                failed = [c.check.split(" ")[0] for c in self.checks().itertuples() if not c.passed]
                self.assertIn("channel", failed, text)

    def test_a_bright_region_in_the_middle_decides_nothing_and_fails_nothing(self):
        """A region in the middle of the volume lies partly on itself when x and y are exchanged: up to 1.4.0 right sessions failed."""
        nz, ny, nx = shape = (30, 96, 128)
        z, y, x = np.ogrid[:nz, :ny, :nx]
        cell = ((z - 15) / 10.5) ** 2 + ((y - 48) / 38) ** 2 + ((x - 64) / 51) ** 2 <= 1
        img = np.clip(90 + 60 * cell + np.random.default_rng(5).normal(0, 10, shape), 1, 255).astype(np.uint8)
        s = self.session(channels=[("img", img)], rois=[("cell", cell)])
        code, text = self.step("session_read", s)
        self.assertEqual(code, 0, text)
        row = next(c for c in self.checks().itertuples() if c.check.startswith("ROI 'cell'"))
        inside, swapped = (abs(float(v)) for v in row.value.split(" vs "))
        self.assertEqual((row.kind, inside > swapped > inside / 3), ("not applicable", True), row.value)
        self.assertIn("not decisive", row.note)
        # the control must still find an order that is wrong: the reader takes the runs of the same region with x and y exchanged
        real = caifz.runs_in_box

        def exchanged(b, e, grid):
            box, (z0, y0, x0) = real(b, e, (grid[1], grid[0], grid[2]))
            return box.transpose(0, 2, 1), (z0, x0, y0)
        with mock.patch.object(caifz, "runs_in_box", exchanged):
            code, text = self.step("session_read", s)
        self.assertEqual(code, 1, text)
        self.assertIn("[FAIL] (control) ROI 'cell'", text)
        # and an image that is stored with x and y exchanged fails the control of its neighbours
        wrong = np.ascontiguousarray(img.transpose(0, 2, 1)).reshape(shape)
        code, text = self.step("session_read", self.session("wrong", channels=[("img", wrong)], rois=[("cell", cell)]))
        self.assertEqual(code, 1, text)
        self.assertIn("[FAIL] (control) channel 'img'", text)

    def test_a_region_that_fills_its_slices_does_not_fail_the_session(self):
        lab = np.zeros((10, 40, 48), bool)
        lab[2:6, 5:15, 8:40] = True
        s = self.session(channels=[("img", image_of(lab))], rois=[("cell", lab), ("whole", np.ones_like(lab))])
        code, text = self.step("session_read", s)
        self.assertEqual(code, 0, text)
        kinds = {c.check.split("'")[1]: c.kind for c in self.checks().itertuples() if c.check.startswith("ROI '")}
        self.assertEqual(kinds, {"whole": "not applicable", "cell": "control"})      # the control is made on the next region

    def test_a_title_to_export_that_no_object_has_fails(self):
        s = self.session(rois=[("r", labels() == 1)])
        self.assertEqual(self.step("session_read", s, export_titles=["r"])[0], 0)
        code, _text = self.step("session_read", s, export_titles=["r", "object 2"])
        self.assertEqual(code, 1)
        row = self.checks().set_index("check").loc["export_titles found in the session"]
        self.assertEqual((str(row.passed), row.note), ("False", "not found: 'object 2'"))

    def test_an_exported_file_is_read_back_with_two_readers(self):
        s = self.session(channels=[("img", image_of(labels() == 1))], multis=[("seg", labels(), {1: "a", 2: "b"})])
        code, text = self.step("session_read", s, export_titles=["img", "seg"])
        self.assertEqual(code, 0, text)
        self.assertEqual(text.count("read back with tifffile and Pillow: identical"), 2)
        real = session_read._prov.embed_tiff

        def damage(path, *rest):                                             # one byte changed after the file was written
            done = real(path, *rest)
            with tifffile.TiffFile(path) as tif:
                at = tif.pages[len(tif.pages) // 2].dataoffsets[0] + 7
            raw = bytearray(Path(path).read_bytes())
            raw[at] ^= 1
            Path(path).write_bytes(bytes(raw))
            return done
        with mock.patch.object(session_read._prov, "embed_tiff", side_effect=damage):
            code, text = self.step("session_read", s, export_titles=["img", "seg"])
        self.assertEqual(code, 1, text)
        man = self.table("session_read/export_t/export_manifest.csv")
        self.assertEqual(man.status.tolist(), ["ERROR", "ERROR"])
        self.assertFalse(self.checks().set_index("check").passed["exported TIFFs read back with two readers (tifffile, Pillow)"])

    def test_the_second_reader_alone_finds_a_difference(self):
        a = np.arange(2 * 3 * 4, dtype=np.uint8).reshape(2, 3, 4)
        tifffile.imwrite(self.dir / "a.tif", a, photometric="minisblack")
        self.assertEqual(session_read.readback_error(self.dir / "a.tif", a), "")
        with mock.patch.object(session_read.readback, "second_planes", return_value=iter([a[0], a[1] + 1])):
            self.assertIn("slice 1 read back with Pillow", session_read.readback_error(self.dir / "a.tif", a))


class ExportCompare(Base):
    def export(self, statuses, arrays):
        """An export folder as the macro writes it: objects 'img', 'a' and 'b' with these statuses."""
        mask = labels() == 1
        self.image = image_of(mask)
        s = self.session(channels=[("img", self.image)], rois=[("a", mask), ("b", ~mask)])
        right = [self.image, mask.astype("u1"), (~mask).astype("u1")]
        mac = session_read.load_macro(Config({"work_dir": str(self.work), "session_read": {}}))
        exp = self.dir / "export"
        exp.mkdir()
        rows = []
        nz, ny, nx = mask.shape
        for i, (kind, title, cls) in enumerate([("channel", "img", "CxvChannel"), ("roi", "a", "CxvVolume_ROI"), ("roi", "b", "CxvVolume_ROI")]):
            row = dict.fromkeys(mac.MANIFEST_COLUMNS, "")
            row.update(kind=kind, index=i, title=title, guid=synth.guid_of(title) + cls, nx=nx, ny=ny, nz=nz, nt=1, status=statuses[i],
                       is_representable=True, output_file=f"{i}.tif")
            tifffile.imwrite(exp / f"{i}.tif", arrays.get(title, right[i]), photometric="minisblack")
            rows.append(row)
        mac.write_manifest(str(exp / "export_manifest.csv"), rows)
        return s, exp

    def results(self):
        t = next((self.work / "export_compare").glob("reader_vs_export_*.csv"))
        return pd.read_csv(t, keep_default_na=False).set_index("title")

    def test_files_of_an_earlier_run_of_the_macro_are_compared(self):
        s, exp = self.export(["skipped (file exists)", "skipped (file exists)", "exported"], {"a": np.zeros(labels().shape, "u1")})
        code, text = self.step("export_compare", s, export_dir=str(exp))
        self.assertEqual(code, 1, text)
        self.assertEqual(self.results().result.to_dict(), {"img": "identical", "a": "different", "b": "identical"})

    def test_the_voxel_size_inside_the_tiff_is_compared(self):
        """Known issue 484: only the manifest was compared, which a second run of the macro rewrites while it left the file with the former size."""
        s = self.session(channels=[("img", image_of(labels() == 1))])
        self.assertEqual(self.step("session_read", s, export_titles=["img"])[0], 0)
        exp = synth.as_dragonfly(next((self.work / "session_read").glob("export_*")))
        self.assertEqual(self.step("export_compare", s, export_dir=str(exp))[0], 0)
        path = next(exp.glob("*.tif"))
        with tifffile.TiffFile(path) as tif:
            array, told = tif.asarray(), json.loads(tif.pages.first.description)
        tifffile.imwrite(path, array, photometric="minisblack", metadata=None, description=json.dumps({**told, "spacing_x": 2 * told["spacing_x"]}))
        code, text = self.step("export_compare", s, export_dir=str(exp))
        self.assertEqual((code, self.results().result.tolist()), (1, ["different"]), text)
        self.assertIn("the TIFF says [10.0, 5.0, 6.0] nm and the manifest [5.0, 5.0, 6.0] nm", text)

    def test_the_names_of_the_labels_are_compared(self):
        """Known issue 469: exchanged names were "identical". The export is Dragonfly's own word for them; the place of the names in the file is assumed."""
        s = self.session(multis=[("seg", labels(), {1: "cell", 2: "nucleus"})])
        code, text = self.step("session_read", s, export_titles=["seg"])
        self.assertEqual(code, 0, text)
        exp = synth.as_dragonfly(next((self.work / "session_read").glob("export_*")))
        manifest = pd.read_csv(exp / "export_manifest.csv", dtype=str, keep_default_na=False)
        for names, want, words in (({"1": "cell", "2": "nucleus"}, "identical", ""), ({"1": "cell", "2": ""}, "identical", ""),
                                   ({"1": "nucleus", "2": "cell"}, "different", "label 1 is 'nucleus' in the export and 'cell' in the session")):
            with self.subTest(names):
                manifest.loc[manifest.title == "seg", "label_names"] = json.dumps(names)
                manifest.to_csv(exp / "export_manifest.csv", index=False)
                code, text = self.step("export_compare", s, export_dir=str(exp))
                row = self.results().loc["seg"]
                self.assertEqual((code, row.result), (int(want == "different"), want), text)
                self.assertIn(words, row.diagnosis)
                self.assertEqual("the voxels are identical" in row.diagnosis, want == "different")

    def test_two_sessions_keep_a_table_each(self):
        s, exp = self.export(["exported"] * 3, {})
        other = self.session("friday", channels=[("img", self.image)], rois=[("a", labels() == 2), ("b", labels() != 1)])
        path = self.dir / "pipeline.yaml"
        path.write_text(yaml.safe_dump({"work_dir": str(self.work), "session": {"path": s}, "export_compare": {"export_dir": str(exp)}}))
        for extra, want in (([], 0), (["--session", other, "--tag", "friday"], 1)):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(["--config", str(path), "--steps", "export-compare", *extra]), want)
        for end, tag, result in (("", "s", "identical"), ("_friday", "friday", "different")):
            t = self.table(f"export_compare/reader_vs_export_dragonfly_export{end}.csv").set_index("title")
            self.assertEqual((t.result["a"], set(t.tag)), (result, {tag}))

    def test_a_file_cut_short_is_one_row_and_the_others_are_compared(self):
        s, exp = self.export(["exported"] * 3, {})
        (exp / "0.tif").write_bytes((exp / "0.tif").read_bytes()[:100])
        code, text = self.step("export_compare", s, export_dir=str(exp))
        self.assertEqual(code, 1, text)
        t = self.results()
        self.assertEqual(t.result.to_dict(), {"img": "different", "a": "identical", "b": "identical"})
        self.assertIn("the exported file cannot be read", t.diagnosis["img"])


class TracedTruezInventory(Base):
    def test_two_objects_of_one_title_are_two(self):
        sc = synth.synthetic_scene()
        g1 = synth.guid_of("obj")
        g2 = f"{2:08X}" + g1[8:]                                       # write_objects: the third object, of a title that was used
        u2 = np.zeros_like(sc["object2"])
        for z in synth.OBJECT_2_KEYS:
            u2[z] = sc["object2"][z]
        s = self.session(channels=[("img", sc["image"])], rois=[("obj", sc["object1"]), ("obj", sc["object2"]),
                         (f"undoROI{g1}CxvVolume_ROI", sc["undo1"]), (f"undoROI{g2}CxvVolume_ROI", u2)])
        code, text = self.step("traced", s, **TRACED)
        self.assertEqual(code, 0, text)
        self.assertIn("direct (undo buffer): objects 2", text)
        t = self.table("traced/traced_slices_detector_validation.csv").set_index("measure").value
        self.assertEqual(t["objects with both direct evidence and detector call"], "2")

    def test_an_outline_that_reaches_both_ends_of_a_slice_is_compared_slice_by_slice(self):
        """Known issue 501. Its run goes on into the next slice, and the slice counted as different from its undo buffer."""
        ring = np.ones((20, 24), bool)
        ring[6:-6, 6:-6] = False
        whole, undo = np.zeros((25, 20, 24), bool), np.zeros((25, 20, 24), bool)
        whole[3:19], undo[[3, 8, 13, 18]] = ring, ring
        s = self.session(channels=[("img", image_of(whole))], rois=[("obj", whole), (f"undoROI{synth.guid_of('obj')}CxvVolume_ROI", undo)])
        code, text = self.step("traced", s, **TRACED)
        self.assertEqual(code, 0, text)
        t = self.table("traced/traced_slices_detector_validation.csv").set_index("measure").value
        self.assertEqual(t["final object identical to undo-buffer outline on traced slices"], "4/4")

    def test_files_that_may_not_be_opened(self):
        """Known issue 540: two different sessions of one name and size counted as one version with two copies."""
        def session(folder, fill):
            (self.dir / "src" / folder).mkdir(parents=True)
            path = self.dir / "src" / folder / "a.ORSSession"
            path.write_bytes(b"CAIFZ\0\0\x001619" + fill * 5000)
            return path
        made = [session("mon", b"1"), session("tue", b"2")]
        real_open, real_access = open, os.access

        def refuse(path, *a, **kw):
            if str(path) in map(str, made):
                raise PermissionError(13, "Permission denied", str(path))
            return real_open(path, *a, **kw)
        with mock.patch("builtins.open", refuse), mock.patch.object(os, "access", lambda p, m: str(p) not in map(str, made) and real_access(p, m)):
            _code, text = self.step("versions", roots=[str(self.dir / "src")], name_contains="a")
            code, _text = self.step("inventory", roots=[str(self.dir / "src")])
        self.assertEqual(self.table("versions/session_history.csv").copies.tolist(), [1, 1])
        self.assertEqual(len(self.table("versions/versions_errors.csv")), 2)
        self.assertIn("it is not known whether they are copies", text)
        self.assertNotIn("different versions", text)
        if os.name != "nt":
            self.assertEqual((code, len(self.table("inventory/inventory_errors.csv")), len(self.table("inventory/inventory.csv"))), (1, 2, 0))

    def test_a_link_with_another_name_is_no_further_file(self):
        for folder in ("x", "y"):
            (self.dir / "src" / folder).mkdir(parents=True)
            (self.dir / "src" / folder / "cell.ORSSession").write_bytes(b"CAIFZ\0\0\x001619" + b"1" * 500)
        try:
            os.symlink("x/cell.ORSSession", self.dir / "src" / "a_cell_final.ORSSession")
        except OSError:
            self.skipTest("this system makes no links")
        self.step("versions", roots=[str(self.dir / "src")], name_contains="cell")
        self.assertEqual(self.table("versions/session_history.csv")[["name", "copies"]].values.tolist(), [["cell.ORSSession", 2]])
        (self.dir / "links").mkdir()                                               # two links alone, with names of their own
        for name in ("cell_a", "cell_b"):
            os.symlink(self.dir / "src" / "x" / "cell.ORSSession", self.dir / "links" / f"{name}.ORSSession")
        self.step("versions", roots=[str(self.dir / "links")], name_contains="cell")
        self.assertEqual(len(self.table("versions/session_history.csv")), 1)
        self.step("inventory", roots=[str(self.dir / "src")])
        self.assertEqual(self.table("inventory/inventory_summary.csv").set_index("scope").files["ALL ROOTS, unique by name+size"], 1)

    def test_the_left_edge_of_the_field_of_view_and_a_flipped_image_with_nan(self):
        import xml.etree.ElementTree as ET
        from emproc.vem.steps import export_compare, truez
        vol = np.zeros((40, 40, 200), np.uint8)
        vol[:20, 2:38, 5:190] = vol[20:, 2:38, 65:190] = 100
        with contextlib.redirect_stdout(io.StringIO()) as text:
            truez.common_valid_crop(vol, 4)
        self.assertIn("field of view changes at virtual slices [20]", text.getvalue())
        vol = np.zeros((40, 200, 40), np.uint8)
        vol[:20, 5:190, 2:38] = vol[20:, 5:120, 2:38] = 100                       # and the lower one
        with contextlib.redirect_stdout(io.StringIO()) as text:
            truez.common_valid_crop(vol, 4)
        self.assertIn("field of view changes at virtual slices [20]", text.getvalue())
        a = np.random.default_rng(2).random((3, 6, 7)).astype(np.float32)
        a[0, 0, 0] = np.nan
        self.assertEqual(export_compare.diagnose("channel", np.flip(a, 1), a, {"obj": ET.Element("x")}), "flip y")

    def test_the_files_unique_by_name_and_size_are_no_more_than_all(self):
        """Known issue 501. A second path to one file is no second file."""
        src = self.dir / "src"
        src.mkdir()
        (src / "volume.mrc").write_bytes(b"x" * 5000)
        try:
            os.link(src / "volume.mrc", src / "volume_final.mrc")
        except OSError:
            self.skipTest("this file system makes no links")
        code, text = self.step("inventory", roots=[str(src)])
        self.assertEqual(code, 0, text)
        t = self.table("inventory/inventory_summary.csv").set_index("scope").files
        self.assertEqual((t["ALL ROOTS"], t["ALL ROOTS, unique by name+size"]), (1, 1))

    def test_traced_on_one_and_two_slices(self):
        for n in (1, 2, 3):
            with self.subTest(slices=n):
                mask = np.zeros((n, 20, 24), bool)
                mask[:, 5:] = True
                s = self.session(channels=[("img", mask.astype("u1"))], rois=[("obj 1", mask), ("obj 2", np.zeros_like(mask))])
                code, text = self.step("traced", s, **TRACED)
                self.assertEqual(code, 0, text)
                self.assertIn("obj 1", (self.work / "traced" / "traced_slices_summary.csv").read_text())
                self.assertIn("WARNING: ROI 'obj 2' holds no voxel", text)

    def test_one_annotated_slice_and_every_second_one_are_listed(self):
        """Known issue 485: both were in no table and in no message."""
        def on(slices):
            lab = np.zeros((36, 20, 24), np.uint8)
            lab[list(slices), 5:15, 5:15] = 1
            return lab
        most = [z for z in range(30) if z % 5]                                 # four of five: touching slices, so no choice of slices
        s = self.session(channels=[("img", image_of(on(range(36)) == 1))],
                         multis=[(t, on(z), {1: "a"}) for t, z in (("one", [10]), ("second", range(4, 14, 2)), ("far", [5, 25]), ("most", most), ("two", [7, 8]), ("all", range(36)))])
        code, text = self.step("traced", s, **{**TRACED, "object_roi_prefixes": []})
        self.assertEqual(code, 0, text)
        t = self.table("traced/traced_slices.csv")
        self.assertEqual({o: g.slice.tolist() for o, g in t.groupby("object")}, {"one": [10], "second": [4, 6, 8, 10, 12], "far": [5, 25]})
        self.assertIn("'two' (7 and 8)", text)
        self.assertIn("1 multi-ROI(s) with gaps along z fill 0.5 or more of their slices, and some of these touch", text)
        val = self.table("traced/traced_slices_detector_validation.csv").set_index("measure").value
        self.assertEqual(val["multi-ROIs with gaps along z that fill most slices, not judged (no rows)"], "most")

    def test_a_slice_beside_an_erased_one_is_not_called_traced(self):
        whole = synth.trace_and_interpolate({z: synth.disc(14, 9 + 10 * (i % 2 == 0), 9) for i, z in enumerate((2, 7, 12, 17))}, 20)
        gap, alone = whole.copy(), np.zeros_like(whole)
        gap[10] = False
        alone[[2, 7, 12]] = whole[[2, 7, 12]]                          # traced and never interpolated: every slice stands alone
        code, text = self.step("traced", self.session(rois=[("obj whole", whole), ("obj gap", gap), ("obj alone", alone)]), **TRACED)
        self.assertEqual(code, 0, text)
        t = self.table("traced/traced_slices.csv")
        yes = {o: g.slice.tolist() for o, g in t[t.traced == "yes"].groupby("object")}
        self.assertEqual(yes, {"obj whole": [2, 7, 12, 17], "obj gap": [2, 7, 12, 17], "obj alone": [2, 7, 12]})
        beside = t[t.evidence_type == "not known: beside an empty slice"]
        self.assertEqual((beside.object.unique().tolist(), beside.slice.tolist(), set(beside.traced)), (["obj gap"], [9, 11], {"uncertain"}))

    def test_a_name_that_is_not_utf_8_is_listed(self):
        src = self.dir / "src"
        src.mkdir()
        (src / "a.txt").write_text("x")
        try:
            with open(os.fsencode(str(src)) + b"/K\xf6rper.tif", "wb") as fh:
                fh.write(b"x")
        except (OSError, UnicodeError):
            self.skipTest("this file system takes no such name")
        if sorted(os.listdir(src))[0].isprintable():
            self.skipTest("this file system changed the name")
        code, text = self.step("inventory", roots=[str(src)])
        self.assertEqual(code, 1, text)
        self.assertEqual(self.table("inventory/inventory.csv").name.tolist(), ["a.txt"])
        os.rename(os.fsencode(str(src)) + b"/K\xf6rper.tif", os.fsencode(str(src)) + b"/K\xf6rper.ORSSession")
        code, text = self.step("versions", roots=[str(src)], name_contains="k")
        self.assertIn("WARNING: 1 folder(s) or file(s) below the roots were not read", text)
        self.assertIn("K\\udcf6rper.ORSSession", self.table("versions/versions_errors.csv").path[0])
        self.assertIn("K\\udcf6rper.tif", self.table("inventory/inventory_errors.csv").path[0])

    def test_truez_margin_larger_than_the_valid_region(self):
        mk = synth.write_mrc_with_sidecar(self.dir / "data")                 # valid region 84 x 60 pixels
        cfg = Config({"work_dir": str(self.work), "inventory": {"roots": [str(self.dir / "data")]},
                      "truez": {"mrc": mk["mrc"], "interpolation_xml": mk["xml"], "margin_px": 40}})
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(load_step("inventory").run(cfg), 0)
            with self.assertRaisesRegex(ValueError, "nothing to measure: .* has 84 x 60 pixels.* give a smaller margin_px"):
                load_step("truez").run(cfg)

    def truez(self, mk, **header) -> tuple[int, str, dict]:
        cfg = Config({"work_dir": str(self.work), "inventory": {"roots": [str(self.dir / "data")]},
                      "truez": {"mrc": mk["mrc"], "interpolation_xml": mk["xml"], "margin_px": 4}})
        text = io.StringIO()
        with contextlib.redirect_stdout(text):
            self.assertEqual(load_step("inventory").run(cfg), 0)
            code = load_step("truez").run(cfg)
        return code, text.getvalue(), {n: self.table(f"truez/{n}.csv") for n in ("noise_vs_blend", "z_interpolation_summary")}

    def test_truez_reads_bytes_that_imod_made_signed(self):
        mk = synth.write_mrc_with_sidecar(self.dir / "data")
        code, _text, plain = self.truez(mk)
        raw = bytearray(Path(mk["mrc"]).read_bytes())
        struct.pack_into("<2i", raw, 152, 1146047817, 1)                    # the stamp of IMOD and its flag "bytes are signed"
        raw[1024:] = (np.frombuffer(bytes(raw[1024:]), np.uint8).astype(int) - 128).astype(np.int8).tobytes()
        Path(mk["mrc"]).write_bytes(raw)
        again, _text, signed = self.truez(mk)
        self.assertEqual((code, again), (0, 0))
        self.assertTrue(signed["noise_vs_blend"].equals(plain["noise_vs_blend"]))

    def test_truez_takes_windows_paths_apart_on_every_system(self):
        """Known issue 486: on Linux and macOS source_dir was empty, and src1 and src2 held the whole path with its folders."""
        mk = synth.write_mrc_with_sidecar(self.dir / "data")
        xml = Path(mk["xml"])
        xml.write_text(xml.read_text(encoding="utf-8").replace("slices/slice_", "recordings\\of a person\\slices\\slice_"), encoding="utf-8")
        code, _text, t = self.truez(mk)
        self.assertEqual((code, t["z_interpolation_summary"].source_dir[0]), (0, "recordings\\of a person\\slices"))
        self.assertRegex(t["noise_vs_blend"].src1[0], r"^slice_00001_z=0\.0000um\.tif$")
        self.assertNotIn("person", t["noise_vs_blend"].to_string())

    def test_truez_names_a_spacing_that_is_one_step_short(self):
        """Known issue 486: (nz - 1) / nz is accepted, which in a short stack can hide a wrong size of several per cent."""
        mk = synth.write_mrc_with_sidecar(self.dir / "data")
        raw = bytearray(Path(mk["mrc"]).read_bytes())
        nz = mk["volume"].shape[0]
        cell = struct.unpack_from("<f", raw, 48)[0]
        for factor, code_wanted, said in ((1, 0, False), ((nz - 1) / nz, 0, True), (0.9, 1, False)):
            with self.subTest(factor):
                struct.pack_into("<f", raw, 48, cell * factor)
                Path(mk["mrc"]).write_bytes(raw)
                code, text, _t = self.truez(mk)
                self.assertEqual((code, "a wrong size can look the same" in text), (code_wanted, said), text)

    def test_truez_one_slice_falling_z_and_empty_slices(self):
        mk = synth.write_mrc_with_sidecar(self.dir / "data")
        raw, xml = Path(mk["mrc"]).read_bytes(), Path(mk["xml"]).read_text(encoding="utf-8")
        nz, ny, nx = mk["volume"].shape
        head = xml.index("  <VirtualSlice>")
        blocks = xml[head:xml.index("</Interpolation>")].split("  </VirtualSlice>\n")[:-1]
        Path(mk["xml"]).write_text(xml[:head] + "".join(b + "  </VirtualSlice>\n" for b in blocks[::-1]) + "</Interpolation>\n", encoding="utf-8")
        code, _text, t = self.truez(mk)                                     # Z falls
        self.assertEqual((code, float(t["z_interpolation_summary"].virtual_dz_nm[0])), (0, synth.MRC_VOXEL_NM[2]))
        Path(mk["mrc"]).write_bytes(raw[:-3 * ny * nx] + bytes(3 * ny * nx))
        with self.assertRaisesRegex(ValueError, f"3 of {nz} virtual slices hold only zeros .*slices {nz - 3}, {nz - 2}, {nz - 1},"):
            self.truez(mk)
        stopped = bytearray((np.frombuffer(raw[1024:-3 * ny * nx], np.uint8).astype(int) - 128).astype(np.int8).tobytes() + bytes(3 * ny * nx))
        signed = bytearray(raw[:1024]) + stopped                            # the same copy with the signed bytes of IMOD: its zeros are read as 128
        struct.pack_into("<2i", signed, 152, 1146047817, 1)
        Path(mk["mrc"]).write_bytes(signed)
        with self.assertRaisesRegex(ValueError, f"the last 3 of {nz} virtual slices hold only zeros .slices {nz - 3} to {nz - 1}"):
            self.truez(mk)
        one = bytearray(raw[:1024 + ny * nx])
        struct.pack_into("<i", one, 8, 1)
        struct.pack_into("<i", one, 36, 1)
        Path(mk["mrc"]).write_bytes(one)
        Path(mk["xml"]).write_text(xml[:head] + blocks[0] + "  </VirtualSlice>\n</Interpolation>\n", encoding="utf-8")
        code, text, t = self.truez(mk)
        self.assertEqual((code, len(t["noise_vs_blend"])), (0, 1))
        self.assertIn("the volume has one slice, so there is no spacing to compare", text)

    def test_the_errors_of_a_root_are_not_those_of_another_one(self):
        for name in ("run1", "run10"):
            (self.dir / name).mkdir()
            (self.dir / name / "a.txt").write_text("x")
        os.symlink(self.dir / "nowhere", self.dir / "run10" / "gone")
        self.step("inventory", roots=[str(self.dir / "run1"), str(self.dir / "run10")])
        t = self.table("inventory/inventory_summary.csv")
        self.assertEqual(t.unreadable_folders.tolist(), [0, 1, 1, 1])

    def test_every_root_has_a_row_and_a_search_without_a_hit_is_no_success(self):
        (self.dir / "empty").mkdir()
        code, _text = self.step("inventory", roots=[str(self.dir / "empty"), str(self.dir / "missing")])
        t = self.table("inventory/inventory_summary.csv")
        self.assertEqual((code, t.scope.tolist()[:2]), (1, [str(self.dir / "empty"), str(self.dir / "missing")]))
        self.assertEqual((t.files.tolist()[:2], t.unreadable_folders.tolist()[:2]), ([0, 0], [0, 1]))
        (self.dir / "empty" / "monday.ORSSession").write_bytes(b"CAIFZ\0\0\x001619")
        self.assertEqual(self.step("versions", roots=[str(self.dir / "empty")], name_contains="mon")[0], 0)
        code, text = self.step("versions", roots=[str(self.dir / "empty")], name_contains="zzz")
        self.assertEqual(code, 1)
        self.assertIn("FAILED: no session file (.ORSSession) whose name contains 'zzz'", text)

    def test_a_link_to_a_folder_is_listed(self):
        src, disk = self.dir / "src", self.dir / "disk2"
        src.mkdir()
        disk.mkdir()
        (src / "a.txt").write_text("x")
        (disk / "big.mrc").write_bytes(b"0")
        try:
            os.symlink(disk, src / "linked", target_is_directory=True)
        except OSError:
            self.skipTest("this system does not allow links to folders")
        code, _text = self.step("inventory", roots=[str(src)])
        self.assertEqual(code, 1)
        errors = self.table("inventory/inventory_errors.csv")
        self.assertEqual(len(errors), 1)
        self.assertIn("link to a folder: not followed", errors.to_string())

    def test_a_link_to_a_folder_of_a_root_leaves_nothing_out(self):
        """The folder is walked at its own place; so is one that was named in roots, as the message says."""
        src, disk = self.dir / "src", self.dir / "disk2"
        (src / "run_5").mkdir(parents=True)
        disk.mkdir()
        (src / "run_5" / "a.ORSSession").write_bytes(b"CAIFZ\0\0\x001619")
        (disk / "b.ORSSession").write_bytes(b"CAIFZ\0\0\x001619")
        try:
            os.symlink(src / "run_5", src / "latest", target_is_directory=True)
            os.symlink(disk, src / "linked", target_is_directory=True)
        except OSError:
            self.skipTest("this system does not allow links to folders")
        for name, more in (("inventory", {}), ("versions", {"name_contains": "s"})):
            for roots, left_out in (([src], ["linked"]), ([src, disk], []), ([src, src / "linked"], [])):
                with self.subTest(step=name, roots=len(roots)):
                    code, _text = self.step(name, roots=[str(r) for r in roots], **more)
                    errors = self.table(f"{name}/{name}_errors.csv")
                    self.assertEqual([Path(p).name for p in errors.path], left_out)
                    self.assertEqual(code, 1 if left_out and name == "inventory" else 0)

    def test_versions_names_links_that_it_does_not_follow(self):
        src, disk = self.dir / "src", self.dir / "disk2"
        src.mkdir()
        disk.mkdir()
        for folder in (src, disk):
            (folder / f"{folder.name}.ORSSession").write_bytes(b"CAIFZ\0\0\x001619")
        try:
            os.symlink(disk, src / "linked", target_is_directory=True)
            os.symlink(self.dir / "gone", src / "lost.ORSSession")
        except OSError:
            self.skipTest("this system does not allow links")
        code, text = self.step("versions", roots=[str(src)], name_contains="s")
        self.assertEqual(code, 0)                              # as for a folder below a root that cannot be read
        self.assertEqual(self.table("versions/session_history.csv").name.tolist(), ["src.ORSSession"])
        self.assertEqual(sorted(Path(p).name for p in self.table("versions/versions_errors.csv").path), ["linked", "lost.ORSSession"])
        self.assertIn("WARNING: 2 folder(s) or file(s) below the roots were not read", text)


class ConfigurationAndNames(Base):
    def test_a_step_folder_that_is_a_source_folder_is_refused(self):
        project = self.dir / "project"
        (project / "mrc" / "deeper").mkdir(parents=True)
        for root in (project / "mrc", project):
            with self.subTest(root=root.name), self.assertRaises(ConfigError):
                Config({"work_dir": str(project), "inventory": {"roots": [str(root)]}, "mrc": {}})
        Config({"work_dir": str(project), "inventory": {"roots": [str(project / "mrc" / "deeper")]}, "mrc": {}})
        Config({"work_dir": str(project), "inventory": {"roots": [str(project / "mrc")]}})        # the step mrc is not configured

    def test_a_tag_that_no_file_name_can_hold_is_refused(self):
        path = self.dir / "pipeline.yaml"
        path.write_text(yaml.safe_dump({"work_dir": str(self.work), "session": {"path": self.session()}, "session_index": {}}))
        for tag, expected in (("5/12", 2), ("fr:1", 2), ("a\\b", 2), ("", 2), (" ", 2), ("friday 5.12-a_1", 0)):
            err = io.StringIO()
            with self.subTest(tag=tag), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                self.assertEqual(cli.main(["--config", str(path), "--steps", "session-index", "--tag", tag]), expected)
                self.assertEqual("cannot be a part of a file name" in err.getvalue(), expected == 2)
        self.assertTrue((self.work / "session_index" / "session_index_objects_friday 5.12-a_1.csv").is_file())

    def test_two_sessions_with_one_tag_never_replace_each_other(self):
        lab, more = labels(), labels()
        more[6] = more[5]
        def made(name, volume):
            return self.session(name, multis=[("seg", volume, {1: "cell", 2: "n"})])
        path = self.dir / "pipeline.yaml"
        def run(session, *extra, configured=made("monday", lab)):
            path.write_text(yaml.safe_dump({"work_dir": str(self.work), "session": {"path": configured}, "session_index": {}, "session_read": {"controls": "report"}}))
            err = io.StringIO()
            with contextlib.redirect_stdout(err), contextlib.redirect_stderr(err):
                return cli.main(["--config", str(path), "--steps", "session-index,session-read", *(["--session", session] if session else []),
                                 *extra]), err.getvalue()
        (self.dir / "other").mkdir()
        long = "2026-05-03_leaf_block_03_{}_segmentation_final_reviewed"
        for first, second in (("cell 1+2", "cell 1-2"), (long.format("cell_12"), long.format("cell_15")), ("Zelle_\xe4", "Zelle_\xf6"),
                              ("friday", "other/friday"), ("Case", "other/case")):          # Windows and macOS: Case and case in one folder are one file
            with self.subTest(first=first):
                a = made(first, lab)
                b = made(second, more)
                self.assertEqual(run(a)[0], 0)
                before = {p: p.read_bytes() for p in self.work.rglob("*") if p.is_file()}
                code, text = run(b)
                self.assertEqual(code, 2, text)
                self.assertIn("whose tables would be replaced: give the session", text)
                self.assertEqual({p: p.read_bytes() for p in self.work.rglob("*") if p.is_file()}, before)
                self.assertEqual(run(b, "--tag", "second " + first)[0], 0)
                self.assertEqual(run(a)[0], 0)                                    # the first one again
                os.utime(a)
                made(first, more)                                                 # saved again under its path
                self.assertEqual(run(a)[0], 0)
        for word in ("summary", "Comparison", "detector validation", "summary_x"):
            self.assertIn("the name of another table", run(None, "--tag", word)[1])
        self.assertEqual(run(None)[0], 0)
        code, text = run(None, configured=made("other/monday", more))             # another session.path in the configuration
        self.assertEqual(code, 0)
        self.assertIn("NOTE: session.path names another session than in the last run (monday.ORSSession)", text)
        self.assertEqual(run(None, configured=made("other/friday", lab))[0], 2)   # the tables of session-read are those of --session friday

    def test_a_new_session_path_is_said_whenever_tables_are_replaced(self):
        """The tag is the name of the file when none is given, so two sessions have two tags; the tables of session-index have no tag in their
        names, those of session-read have."""
        path = self.dir / "pipeline.yaml"
        one, two = (self.session(n, multis=[("seg", labels(), {1: "cell", 2: n})]) for n in ("monday", "friday"))
        tables = self.work / "session_index" / "session_index_classes.csv"
        for configured, extra, replaced in ((one, [], None), (one, [], None), (two, [], "monday"), (one, [], "friday"), (one, ["--session", two], None),
                                            (one, [], None), (two, [], "monday")):
            with self.subTest(configured=configured, extra=extra):
                before = tables.read_bytes() if tables.is_file() else b""
                path.write_text(yaml.safe_dump({"work_dir": str(self.work), "session": {"path": str(configured)}, "session_index": {}, "session_read": {"controls": "report"}}))
                text = io.StringIO()
                with contextlib.redirect_stdout(text), contextlib.redirect_stderr(text):
                    self.assertEqual(cli.main(["--config", str(path), "--steps", "session-index,session-read", *map(str, extra)]), 0, text.getvalue())
                notes = [x for x in text.getvalue().splitlines() if x.startswith("NOTE: session.path names another session")]
                self.assertEqual([("in session_index/" in x, f"({replaced}.ORSSession)" in x) for x in notes], [(True, True)] if replaced else [])
                self.assertEqual(before not in (b"", tables.read_bytes()), bool(replaced))

    def test_a_run_from_the_configuration_does_not_free_the_tag_of_a_session_given_by_hand(self):
        """The row of the configuration took the place of the row of --session with the same tag, and the next session.path removed it: another
        session of that name then replaced the tables `..._friday.csv` without a word."""
        path = self.dir / "pipeline.yaml"
        for folder in ("a", "b"):
            (self.dir / folder).mkdir()
        one, two = (self.session(n, multis=[("seg", labels(), {1: "cell", 2: n})]) for n in ("monday", "sunday"))
        first, second = (shutil.move(self.session("friday", multis=[("seg", labels(), {1: "cell", 2: n})]), self.dir / n / "friday.ORSSession") for n in ("a", "b"))
        tables, kept = self.work / "session_index" / "session_index_classes_friday.csv", None
        for configured, extra, code in ((one, [], 0), (one, ["--session", first], 0), (first, [], 0), (two, [], 0), (two, ["--session", second], 2),
                                        (two, ["--session", first], 0)):
            with self.subTest(configured=configured, extra=extra):
                path.write_text(yaml.safe_dump({"work_dir": str(self.work), "session": {"path": str(configured)}, "session_index": {}}))
                text = io.StringIO()
                with contextlib.redirect_stdout(text), contextlib.redirect_stderr(text):
                    self.assertEqual(cli.main(["--config", str(path), "--steps", "session-index", *map(str, extra)]), code, text.getvalue())
                if tables.is_file():
                    kept = kept or tables.read_bytes()
                    self.assertEqual(tables.read_bytes(), kept)
        self.assertTrue(kept)

    def test_the_tables_of_two_sessions_stay_and_say_whose_they_are(self):
        lab, more = labels(), labels()
        more[6] = more[5]
        a = self.session("monday", rois=[("obj 1", lab == 1)], multis=[("seg", lab, {1: "cell", 2: "n"})])
        b = self.session("friday", rois=[("obj 1", more == 1)], multis=[("seg", more, {1: "cell", 2: "n"})])
        path = self.dir / "pipeline.yaml"
        path.write_text(yaml.safe_dump({"work_dir": str(self.work), "session": {"path": a, "tag": "monday"}, "session_index": {}, "traced": TRACED,
                                        "morpho": dict(multiroi_title="seg", class_roi_titles=[], object_roi_prefixes=[], max_objects=10)}))
        for extra in ([], ["--session", b, "--tag", "friday"]):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(["--config", str(path), "--steps", "session-index,traced,morpho", *extra]), 0)
        for end, tag, file, voxels in (("", "monday", "monday.ORSSession", 400), ("_friday", "friday", "friday.ORSSession", 500)):
            t = self.table(f"morpho/morphometrics{end}.csv")
            self.assertEqual((set(t.tag), set(t.source_session)), ({tag}, {file}))
            self.assertEqual(int(t.voxels[0]), voxels)
            self.assertEqual(set(self.table(f"traced/traced_slices{end}.csv").source_session), {file})
            self.assertTrue((self.work / f"traced/traced_slices_detector_validation{end}.csv").is_file())
            for name in (f"morpho/morphometrics_comparison{end}.csv", f"session_index/session_index_classes{end}.csv",
                         f"session_index/session_index_objects{end}.csv", f"traced/traced_slices_summary{end}.csv",
                         f"traced/traced_slices{end}.csv"):
                self.assertEqual(set(self.table(name).tag), {tag}, name)
            t = self.table(f"traced/traced_slices_detector_validation{end}.csv").set_index("measure").value
            self.assertEqual((t["tag"], t["source_session"]), (tag, file))


if __name__ == "__main__":
    unittest.main()
