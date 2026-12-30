# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of the second reading of the voxel size in Dragonfly sessions, and of what depends on it (since 1.4.1).

Purpose
    An object of a session holds its voxel size in <orientationBox> and again in <VoxelIndexToRCSMatrix>. Up to 1.4.0
    only the first was read. These tests hold:
    * equal values are "ok", also on a rotated grid; an object without the matrix is named as not confirmed; two
      different values, a sheared grid and a size of zero, below zero or missing are refused with the object's title,
      and such an object does not stop the steps that do not need it;
    * a voxel size outside 0.01 nm to 0.1 mm is named in a warning;
    * objects that are no voxel object (a visual with an empty box) do not stop a session;
    * morphometrics.csv holds the voxel size that its volumes were computed with;
    * traced gives no slice number to a label frame of a rotated grid, and says when the session holds several grids;
    * export-compare finds an export with swapped axes or another voxel size, which was "identical" before;
    * session-index names the titled objects that it cannot list;
    * a region on a grid of more than 2**32 voxels keeps the runs that Dragonfly stores in a second, 64-bit record;
    * morpho.compare_session needs equal grids, mesh a title that is there once, and traced names the objects whose
      slice numbers count from a grid of their own, and label images of 2 or 3 slices.
Inputs
    XML written here, and the synthetic session of synth.py
How to run
    python -m unittest discover -s tests/emproc -t .
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import math
import shutil
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

try:
    from . import synth
except ImportError:  # run as a script from this folder
    import synth  # type: ignore

from emproc.vem import caifz  # noqa: E402
from emproc.vem.config import Config  # noqa: E402
from emproc.vem.steps import load_step  # noqa: E402

SPACING = (4e-9, 7e-9, 31e-9)       # metres
N = (150, 100, 34)


def obj(cls="CxvChannel", spacing=SPACING, size=None, matrix=SPACING, turn=None, shear=0.0) -> ET.Element:
    """One object of a session index. turn: 3 x 3 directions as columns; matrix: voxel size of the second value."""
    size = [s * n for s, n in zip(spacing, N)] if size is None else size
    turn = np.eye(3) if turn is None else np.asarray(turn, float)
    box = " ".join(f'direction{i}Spacing="{spacing[i]!r}" direction{i}Size="{size[i]!r}"' for i in range(3))
    dirs = "".join(f'<direction{i} x="{turn[0, i]!r}" y="{turn[1, i]!r}" z="{turn[2, i]!r}"/>' for i in range(3))
    text = f'<{cls}><title>thing</title><orientationBox {box}>{dirs}<origin x="0" y="0" z="1e-6"/></orientationBox>'
    if matrix is not None:
        m = turn * np.asarray(matrix, float)
        m[0, 2] += shear * matrix[2]
        text += "<VoxelIndexToRCSMatrix " + " ".join(f'r{i}c{j}="{float(m[i, j])!r}"' for i in range(3) for j in range(3)) + "/>"
    return ET.fromstring((text + f"</{cls}>").replace("np.float64(", "").replace(")\"", "\""))


class SecondReading(unittest.TestCase):
    def test_equal_values(self):
        a = math.radians(30)
        tilted = [[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]]
        flat = [[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]]       # turned about z
        for turn, slices in ((None, True), (tilted, False), ([[0, 0, 1], [0, 1, 0], [-1, 0, 0]], False), (flat, True),
                             ([[-1, 0, 0], [0, -1, 0], [0, 0, 1]], True)):
            with self.subTest(turn=turn):
                g = caifz.caifz_object_geometry(obj(turn=turn))
                self.assertEqual((g["size_check"], g["z_is_slice"], g["n"]), ("ok", slices, N))
                np.testing.assert_allclose(g["spacing_nm"], (4, 7, 31), rtol=1e-12)

    def test_two_different_values_are_refused(self):
        for other in ((4e-6, 7e-6, 31e-6), (4e-9, 7e-9, 30.9e-9), (7e-9, 4e-9, 31e-9)):
            with self.subTest(other=other), self.assertRaisesRegex(ValueError, "'thing'.*two different voxel sizes"):
                caifz.caifz_object_geometry(obj(matrix=other))
        with self.assertRaisesRegex(ValueError, "sheared"):
            caifz.caifz_object_geometry(obj(shear=0.5))

    def test_without_a_size(self):
        for bad in ((0.0, 7e-9, 31e-9), (-4e-9, 7e-9, 31e-9), (math.nan, 7e-9, 31e-9)):
            with self.subTest(spacing=bad), self.assertRaisesRegex(ValueError, "'thing'.*above zero"):
                caifz.caifz_object_geometry(obj(spacing=bad, size=(6e-7, 7e-7, 1e-6)))
        o = obj()
        del o.find("orientationBox").attrib["direction1Spacing"]
        with self.assertRaisesRegex(ValueError, "'thing'.*missing"):
            caifz.caifz_object_geometry(o)

    def test_other_classes_do_not_stop_a_session(self):
        self.assertIsNone(caifz.caifz_object_geometry(obj("CxvVisualBox", spacing=(0.0, 0.0, 0.0), size=(0, 0, 0), matrix=None)))
        flat = caifz.caifz_object_geometry(obj("CxvVisualBox", size=(6e-7, 7e-7, 0.0), matrix=(1e-6, 1e-6, 1e-6)))
        self.assertEqual(flat["n"], (150, 100, 0))

    def test_lines_for_the_screen(self):
        def entry(**kw):
            return dict(title="thing", cls="CxvChannel", geom=caifz._geometry_or_reason(obj(**kw)))
        text = "\n".join(caifz.voxel_size_lines([entry(), entry(matrix=None)]))
        self.assertIn("confirmed by a second value of the file: 1 of 2 object(s)", text)
        self.assertIn("WARNING: the voxel size of 1 object(s) could not be confirmed by a second reading of the file", text)
        metres = "\n".join(caifz.voxel_size_lines([entry(spacing=(1.0, 1.0, 1.0), matrix=(1.0, 1.0, 1.0))]))
        self.assertIn("not between 0.01 nm and 0.1 mm", metres)
        self.assertEqual(len(caifz.voxel_size_lines([entry()])), 1)
        text = "\n".join(caifz.voxel_size_lines([entry(), entry(matrix=(5e-9,) * 3)]))
        self.assertIn("confirmed by a second value of the file: 1 of 1 object(s)", text)
        self.assertIn("WARNING: 1 object(s) have no voxel grid that can be used: CxvChannel 'thing': the file states two", text)


class RegionAbove32Bits(unittest.TestCase):
    N = (2048, 2048, 1100)                          # 1.07 x 2**32 voxels: slices from 1024 on need 64 bits

    def session(self, slices, second="<RecordOffsetLL>0</RecordOffsetLL>", records=2, cut=0):
        """A session with one ROI: 50 runs of 100 voxels in each of the given slices; returns (path, begins)."""
        nx, ny, _nz = self.N
        begin = np.concatenate([z * nx * ny + 500 + nx * np.arange(50) for z in slices]).astype(np.int64)
        pairs = np.stack([begin, begin + 99], axis=1)
        low = pairs[:, 1] < 2 ** 32
        element = obj("CxvVolume_ROI", spacing=(5e-9,) * 3, size=[5e-9 * n for n in self.N], matrix=(5e-9,) * 3)
        element.set("GUID", synth.guid_of("thing") + "CxvVolume_ROI")
        element.set("_dataRecordCount", str(records))
        xml = "<XVision_Objects>" + ET.tostring(element, encoding="unicode").replace("</CxvVolume_ROI>", second + "</CxvVolume_ROI>")
        xml = ('<?xml version="1.0"?>\n' + xml + "</XVision_Objects>\n").encode() + b"\0" * 8
        own = [pairs[low].astype("<u4").tobytes(), pairs[~low].astype("<u8").tobytes()]
        own = [own[0], own[1][:len(own[1]) - cut], b""][:records]
        path = Path(tempfile.mkdtemp(prefix="vemproc_test_")) / "s.ORSSession"
        path.write_bytes(b"CAIFZ\0\0\0" + b"2053" + struct.pack("<Q", len(xml)) + xml
                         + b"".join(synth.encode_record([r] if r else [], 4096) for r in own))
        return path, begin

    def read(self, *args, **kw):
        path, begin = self.session(*args, **kw)
        _idx, records, objs = caifz.load_session(path)
        return begin, *caifz.read_caifz_roi_runs(path, records, objs[0])

    def test_runs_of_both_records(self):
        for slices in ((3, 7), (1020, 1023, 1024, 1030), (1050, 1051)):     # below, across and above the limit
            with self.subTest(slices=slices):
                truth, begin, end = self.read(slices)
                np.testing.assert_array_equal(begin, truth)
                np.testing.assert_array_equal(end, truth + 99)

    def test_unknown_records_are_refused(self):
        with self.assertRaisesRegex(ValueError, r"'thing' has 2 record\(s\) of its own: layout unknown"):
            self.read((3, 1050), second="")
        with self.assertRaisesRegex(ValueError, r"'thing' has 3 record\(s\) of its own: layout unknown"):
            self.read((3, 1050), records=3)
        with self.assertRaisesRegex(ValueError, r"'thing' has 1 record\(s\) of its own: layout unknown"):
            self.read((3, 1050), records=1)                     # the XML names a second record, the file has none
        with self.assertRaisesRegex(ValueError, "not a multiple of 16"):
            self.read((3, 1050), cut=8)


    def test_one_record_is_read_and_named(self):
        path, begin = self.session((3, 7), second="", records=1)
        _idx, records, objs = caifz.load_session(path)
        np.testing.assert_array_equal(caifz.read_caifz_roi_runs(path, records, objs[0])[0], begin)
        self.assertIn("WARNING: 1 region(s) on a grid of more than 2^32 voxels hold no second record", caifz.large_grid_lines(objs)[0])
        path, _begin = self.session((3, 1050))
        self.assertEqual(caifz.large_grid_lines(caifz.load_session(path)[2]), [])


class LabelImageAbove31Bits(unittest.TestCase):
    """Runs that reach voxel 2**31 lie in LLBeginInt and LLEndInt; BeginInt and EndInt hold minus their place there."""
    N = (2048, 2048, 1100)                          # 4.6e9 voxels: slices from 512 on lie above 2**31, from 1024 on above 2**32

    def read(self, slices, change=None, drop=()):
        """Two labels, 50 runs of 100 voxels in each slice. change(long_begin, long_end, begin, end) may spoil the
        tables, drop names records to leave out. Returns (begins, labels, what the reader gives)."""
        nx, ny, _nz = self.N
        begin = np.concatenate([z * nx * ny + 500 + nx * np.arange(50) for z in slices]).astype(np.int64)
        label = np.arange(begin.size) % 2 + 1
        tree = synth.build_run_tree(begin, begin + 99, label, np.random.default_rng(3))
        b, e = tree["begin"].copy(), tree["end"].copy()
        far = np.flatnonzero(e >= 2 ** 31)          # freed nodes too: they keep old references
        place = np.random.default_rng(4).permutation(far.size) + 1
        long_begin, long_end = np.zeros((2, far.size + 5), dtype="<u8")      # place 0 is not used; spare places at the end
        long_begin[place], long_end[place] = b[far], e[far]
        b[far] = e[far] = 2 ** 32 - place
        if change:
            change(long_begin, long_end, b, e)
        node = synth.Node
        records = {"Labels": synth._u32(tree["label"]), "BeginInt": synth._u32(b), "EndInt": synth._u32(e),
                   "LLBeginInt": long_begin.tobytes(), "LLEndInt": long_end.tobytes()}
        tree_records = [[synth._u32(tree[k])] for k in ("parent", "left", "right", "next", "prev")]
        tree_records += [[tree["colour"].tobytes()], [synth._u32(tree["free_stack"])]]
        data = node("LabelData", children=[node("TreeData", {"Root": tree["root"], "IntervalCount": begin.size}, records=tree_records)]
                    + [node(k, records=[] if k in drop else [[v]]) for k, v in records.items()])
        element = node("CxvLabeledMultiROI", {"GUID": synth.guid_of("labels") + "CxvLabeledMultiROI", "isRepresentable": "true",
                                              "TotalLabelSize": begin.size * 100, "LabelCount": 2},
                       children=synth._common("CxvLabeledMultiROI", "labels") + [synth._geometry(self.N), data])
        path = Path(tempfile.mkdtemp(prefix="vemproc_test_")) / "s.ORSSession"
        synth.write_nodes(path, [element])
        _idx, records, objs = caifz.load_session(path)
        return begin, label, caifz.read_caifz_multiroi_runs(path, records, objs[0])

    def test_runs_of_both_tables(self):
        for slices in ((3, 7), (510, 511, 512, 513), (600, 700), (3, 600, 1023, 1024, 1099)):     # below, across, above 2**31 and 2**32
            with self.subTest(slices=slices):
                begin, label, got = self.read(slices)
                for truth, found in zip((begin, begin + 99, label), got):
                    np.testing.assert_array_equal(found, truth)

    def test_tables_that_do_not_fit_are_refused(self):
        def one_number(lb, le, b, e):
            e[e >= 2 ** 31] -= 1                    # begin and end of a node name two places
        def outside(lb, le, b, e):
            b[b >= 2 ** 31] = e[e >= 2 ** 31] = 2 ** 32 - lb.size
        def longer(lb, le, b, e):
            le[1:-4] += 1                           # each run one voxel longer than the file's own voxel count says
        for change, words in ((one_number, "do not name one place"), (outside, "name places that"), (longer, "")):
            with self.subTest(change=change.__name__), self.assertRaisesRegex(ValueError, words):
                self.read((3, 600, 1050), change)
        with self.assertRaisesRegex(ValueError, "which hold no record"):
            self.read((3, 600), drop=("LLBeginInt",))


class Steps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(prefix="vemproc_test_"))
        cls.dataset = synth.write_dataset(cls.base / "source")

    def run_steps(self, name, *steps, export=False):
        cfg = Config(synth.config_dict(self.dataset, self.base / name, export=export))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            for step in steps:
                code = load_step(step).run(cfg)
        return cfg, code, buf.getvalue()

    def test_morphometrics_hold_the_voxel_size(self):
        cfg, _code, text = self.run_steps("morpho", "morpho")
        t = pd.read_csv(cfg.work_dir / "morpho" / "morphometrics.csv")
        sizes = ["voxel_x_nm", "voxel_y_nm", "voxel_z_nm"]
        self.assertEqual(list(t.columns[-5:]), sizes + ["tag", "source_session"])
        self.assertEqual({tuple(r) for r in t[sizes].to_numpy()}, {(5.0, 5.0, 6.0)})
        np.testing.assert_allclose(t.volume_um3, t.voxels * 5 * 5 * 6 * 1e-9, rtol=1e-9)
        self.assertIn("could not be confirmed by a second reading of the file", text)      # synth.py writes no matrix

    def changed(self, name, step, change, calls=(1, 2)):
        """One step with a change of the objects of the session (calls: in which calls of load_session)."""
        real, n = caifz.load_session, []

        def load(path):
            idx, records, objs = real(path)
            n.append(path)
            return idx, records, change(objs) if len(n) in calls else objs
        with mock.patch.object(caifz, "load_session", side_effect=load):
            return self.run_steps(name, step)

    def traced(self, name, change):
        return self.changed(name, "traced", change)

    def test_compare_session_needs_equal_grids(self):
        def coarse(objs):
            return [dict(o, geom=dict(o["geom"], spacing_nm=(50.0, 50.0, 60.0))) if o["geom"] else o for o in objs]
        _cfg, code, text = self.changed("compare", "morpho", coarse, calls=(2,))       # the second session only
        self.assertEqual(code, 1, text)
        self.assertIn("FAILED: 2 comparison(s)", text)
        table = pd.read_csv(self.base / "compare" / "morpho" / "morphometrics_comparison.csv")
        self.assertEqual(int(table.note.str.startswith("another grid: (48, 40, 36) voxels of (5.0, 5.0, 6.0) nm here").sum()), 2)

    def test_compare_session_needs_the_same_place(self):
        for name, change, words in (
                ("moved", dict(origin_nm=(-2.5, -2.5, 100.0 + 12 * 6)), "origins up to 12.0 voxels apart"),
                ("turned", dict(axes=[(-1.0, 0.0, 0.0), (0.0, -1.0, 0.0), (0.0, 0.0, 1.0)]), "point in different directions"),
                ("rounded", dict(origin_nm=(-2.5, -2.5, 100.0001)), None)):
            def other(objs):
                return [dict(o, geom=dict(o["geom"], **change)) if o["cls"] == caifz.CLASS_ROI else o for o in objs]
            with self.subTest(case=name):
                _cfg, code, text = self.changed(f"compare_{name}", "morpho", other, calls=(2,))
                table = pd.read_csv(self.base / f"compare_{name}" / "morpho" / "morphometrics_comparison.csv")
                self.assertEqual(int(table.note.str.contains(words or "another grid", regex=False).sum()), 2 if words else 0, text)

    def test_one_bad_object_does_not_stop_the_others(self):
        def broken(title):
            def change(objs):
                return [dict(o, geom=caifz._NoGeometry(f"{title}: no size")) if o["title"] == title else o for o in objs]
            return change
        _cfg, code, text = self.traced("traced_bad", broken("object 2"))
        self.assertEqual(code, 1, text)
        self.assertIn("FAILED: left out: object 2: no size", text)
        table = set(pd.read_csv(self.base / "traced_bad" / "traced" / "traced_slices.csv").object)
        self.assertTrue("object 1" in table and "object 2" not in table, table)
        undo = next(o["title"] for o in caifz.load_session(self.dataset["data"] / "session.ORSSession")[2] if caifz.is_undo_buffer(o))
        _cfg, code, text = self.traced("traced_undo", broken(undo))
        self.assertEqual(code, 0, text)
        self.assertIn("WARNING: left out: ", text)
        _cfg, code, text = self.changed("morpho_bad", "morpho", broken("empty labels"))
        self.assertIn("WARNING: 1 object(s) have no voxel grid that can be used: empty labels: no size", text)
        self.assertTrue((self.base / "morpho_bad" / "morpho" / "morphometrics.csv").is_file())

    def test_session_read_names_a_bad_object_and_reads_the_others(self):
        real = caifz.caifz_objects
        for which, expected in ((caifz.is_undo_buffer, 0), (lambda o: o["title"] == "object 2", 1)):
            def change(root, records):
                return [dict(o, geom=caifz._NoGeometry("object 2: no size")) if which(o) else o for o in real(root, records)]
            with mock.patch.object(caifz, "caifz_objects", side_effect=change):
                cfg, code, text = self.run_steps(f"read_bad_{expected}", "session_read")
            self.assertEqual(code, expected, text)
            self.assertIn("have no voxel grid that can be used: object 2: no size", text)
        tables = {p.name: p.read_text(encoding="utf-8") for p in (cfg.work_dir / "session_read").glob("*.csv")}
        self.assertTrue(any("objects with a voxel grid that can be used" in t and "object 2: no size" in t for t in tables.values()))
        self.assertTrue(any("object 1" in t for t in tables.values()))

    def test_mesh_needs_a_title_that_is_there_once(self):
        with self.assertRaisesRegex(ValueError, "2 multi-ROIs of the session are titled 'labels 1'"):
            self.changed("mesh", "mesh", lambda objs: objs + [o for o in objs if o["title"] == "labels 1"])

    def test_objects_on_a_grid_of_their_own_are_named(self):
        def cropped(objs):
            return [dict(o, geom=dict(o["geom"], origin_nm=(-2.5, -2.5, 100.0 + 12 * 6))) if o["title"] == "object 2" else o
                    for o in objs]
        _cfg, _code, text = self.traced("traced_own", cropped)
        self.assertIn("WARNING: the slice numbers of 1 object(s) count from the first slice of their own grid, not of the image "
                      "'image 1': 'object 2'", text)
        _cfg, _code, text = self.traced("traced_all", lambda objs: objs)
        self.assertNotIn("WARNING: the slice numbers", text)
        self.assertNotIn("2 or 3 slices", text)

    def test_thin_label_images_are_named(self):
        def thin(objs):
            return [dict(o, geom=dict(o["geom"], n=(48, 40, 3))) if o["title"] == "empty labels" else o for o in objs]
        _cfg, _code, text = self.traced("traced_thin", thin)
        self.assertIn("WARNING: 1 multi-ROI(s) with 2 or 3 slices are in no table of this step: 'empty labels'", text)

    def test_frame_of_a_rotated_grid_gets_no_slice(self):
        for title in ("frame 1", None):                      # the frame, or every image channel
            def turned(objs):
                return [dict(o, geom=dict(o["geom"], z_is_slice=False))
                        if o["title"] == title or (title is None and o["cls"] == caifz.CLASS_CHANNEL) else o for o in objs]
            with self.subTest(turned=title or "image"):
                cfg, _code, text = self.traced(f"traced_{title}".replace(" ", "_"), turned)
                self.assertIn("not placed: 'frame 1': the slices of the frame or of the image are not at right angles to z", text)
                self.assertNotIn("frame 1", set(pd.read_csv(cfg.work_dir / "traced" / "traced_slices.csv").object))

    def test_second_image_with_another_grid_is_named(self):
        def with_second(objs):
            image = next(o for o in objs if o["cls"] == caifz.CLASS_CHANNEL)
            nx, ny, nz = image["geom"]["n"]
            return objs + [dict(image, title="second image", geom=dict(image["geom"], n=(nx, ny, 2 * nz)))]
        _cfg, _code, text = self.traced("traced_two", with_second)
        self.assertIn("WARNING: the session holds 2 images, not all with the same slices", text)
        self.assertIn("'second image', the image with the most slices", text)
        _cfg, _code, text = self.traced("traced_one", lambda objs: objs)
        self.assertNotIn("the same slices", text)

        def rounded(objs):                                       # the same grid, stored with rounding errors
            image = next(o for o in objs if o["cls"] == caifz.CLASS_CHANNEL)
            g = image["geom"]
            shifted = dict(g, spacing_nm=tuple(v * (1 + 1e-12) for v in g["spacing_nm"]), origin_nm=tuple(v + 0.05 for v in g["origin_nm"]))
            return objs + [dict(image, title="second image", geom=shifted)]
        _cfg, _code, text = self.traced("traced_rounded", rounded)
        self.assertNotIn("WARNING: the s", text)

    def test_export_with_swapped_axes_or_another_size(self):
        import tifffile
        cfg, code, text = self.run_steps("export", "session_read", export=True)
        synth.as_dragonfly(cfg.require("export_compare", "export_dir"))
        cfg, code, text = self.run_steps("export", "export_compare", export=True)
        self.assertEqual(code, 0, text)
        folder = Path(cfg.require("export_compare", "export_dir"))
        shutil.copytree(folder, self.base / "export_copy")
        man = pd.read_csv(folder / "export_manifest.csv", dtype=str).fillna("")
        i = man.index[man.kind == "channel"][0]
        tif = folder / man.output_file[i]
        good = tifffile.imread(tif)
        tifffile.imwrite(tif, good.reshape(good.shape[0], good.shape[2], good.shape[1]))     # same bytes, x and y swapped
        cfg, code, text = self.run_steps("export", "export_compare", export=True)
        self.assertEqual(code, 1, text)
        self.assertIn("DIFFERENT: axes in another order", text)
        tifffile.imwrite(tif, good)
        man.loc[i, "spacing_x"] = str(float(man.spacing_x[i]) * 1000)
        man.to_csv(folder / "export_manifest.csv", index=False)
        cfg, code, text = self.run_steps("export", "export_compare", export=True)
        self.assertEqual(code, 1, text)
        self.assertIn("DIFFERENT: voxel size of the export [5000.0, 5.0, 6.0] nm, of the session [5.0, 5.0, 6.0] nm", text)
        for axis in "yz":                                                    # now 1000 times on all three axes: a unit
            man.loc[i, f"spacing_{axis}"] = str(float(man[f"spacing_{axis}"][i]) * 1000)
        man.to_csv(folder / "export_manifest.csv", index=False)
        cfg, code, text = self.run_steps("export", "export_compare", export=True)
        self.assertEqual(code, 0, text)
        self.assertIn("the same factor on every axis: another unit, or another size", text)

    def test_session_index_names_what_it_leaves_out(self):
        from emproc.vem.steps import session_index
        real = session_index.read_caifz_index

        def broken(path):
            idx = real(path)
            return dict(idx, xml=idx["xml"].replace('direction1Spacing="', 'was="', 1))
        with mock.patch.object(session_index, "read_caifz_index", side_effect=broken):
            _cfg, code, text = self.run_steps("index", "session_index")
        self.assertEqual(code, 0)
        self.assertIn("WARNING: 1 titled object(s) without a usable voxel size or box size are not in the table", text)

        def no_title(path):
            idx = real(path)
            return dict(idx, xml=idx["xml"].replace("<title>object 2</title>", "", 1))
        with mock.patch.object(session_index, "read_caifz_index", side_effect=no_title):
            _cfg, code, text = self.run_steps("index", "session_index")
        self.assertIn("WARNING: 1 box(es) of the index belong to an object with no title", text)
        _cfg, code, text = self.run_steps("index", "session_index")
        self.assertNotIn("WARNING", text)


if __name__ == "__main__":
    unittest.main()
