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
import os
import sys
import tempfile
import unittest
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
from emproc.vem import cli  # noqa: E402
from emproc.vem.config import Config, ConfigError  # noqa: E402
from emproc.vem.steps import NOT_VERIFIED, load_step, mesh, session_read  # noqa: E402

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

    def step(self, name: str, session: str | None = None, tag="t", **section) -> tuple[int, str]:
        data = {"work_dir": str(self.work), name: section}
        if session:
            data["session"] = {"path": session, "tag": tag}
        cfg = Config(data)
        cfg.check_step(name)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = load_step(name).run(cfg)
        return code, buf.getvalue()

    def table(self, name: str) -> pd.DataFrame:
        return pd.read_csv(self.work / name, keep_default_na=False)


class SessionIndex(Base):
    def test_every_object_is_counted(self):
        lab = labels()
        s = self.session(rois=[("A &amp; B", lab == 1), ("roi", lab == 1), ("roi", lab == 2), ("t" * 230, lab == 2)],
                         multis=[("seg", lab, {1: "cell", 2: "n"})])
        code, text = self.step("session_index", s)
        self.assertEqual(code, 0)
        classes = self.table("session_index/session_index_classes.csv").set_index("object_class").distinct_objects.to_dict()
        self.assertEqual(classes, {"CxvVolume_ROI": 4, "CxvLabeledMultiROI": 1})
        obj = self.table("session_index/session_index_objects.csv").set_index("title").objects.to_dict()
        self.assertEqual(obj, {"A & B": 1, "roi": 2, "t" * 230: 1, "seg": 1})
        self.assertIn("1 object(s) share title and grid with another one", text)
        self.assertNotIn("WARNING", text)


class Morpho(Base):
    def morpho(self, session, **section):
        return self.step("morpho", session, **{**dict(multiroi_title="seg", class_roi_titles=[], object_roi_prefixes=[],
                                                      max_objects=10), **section})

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

    def test_the_first_voxel_of_runs_that_cross_rows_and_slices(self):
        rng = np.random.default_rng(3)
        for _ in range(20):
            vol = ndi.binary_dilation(rng.random((4, 5, 6)) > 0.97, iterations=1)
            vol[0, 0, 0] = False
            if not vol.any():
                continue
            begin, end, _label = synth.volume_to_runs(vol)                   # runs over the ends of rows and slices
            self.assertEqual(mesh.first_voxel(begin, end, vol.shape[::-1]).tolist(), [i.min() for i in np.nonzero(vol)][::-1])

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

    def test_a_control_that_cannot_be_made_is_named(self):
        square = np.zeros((10, 48, 48), bool)
        square[2:6, 5:15, 8:40] = True
        for name, channels in (("square", [("img", image_of(square))]), ("no image", [])):
            with self.subTest(case=name):
                code, text = self.step("session_read", self.session(channels=channels, rois=[("r", square)],
                                                                    multis=[("seg", square.astype("u1"), {1: "cell"})]))
                self.assertEqual(code, 0)                                    # nothing is wrong, and that is said to be untested
                self.assertGreaterEqual((self.checks().kind == "not applicable").sum(), 2)
                self.assertIn("WARNING: no layout control could be made on this session", text)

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
            with self.assertRaisesRegex(ValueError, "nothing to measure: .* give a smaller margin_px"):
                load_step("truez").run(cfg)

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
                         f"session_index/session_index_objects{end}.csv", f"traced/traced_slices_summary{end}.csv"):
                self.assertEqual(set(self.table(name).tag), {tag}, name)


if __name__ == "__main__":
    unittest.main()
