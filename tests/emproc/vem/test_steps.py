# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/vem/test_steps.py -- tests of the processing steps on synthetic inputs of known content:
inventory, MRC headers, true-Z / noise, session index, morphometrics, traced-slice detection,
version history and mesh against voxels.

Tolerances stated here
    truez      per-slice noise within 6 % of the predicted value (sd 12 x sqrt(w^2 + (1-w)^2)),
               group means within 2 %; Spearman correlation with the prediction above 0.9
    morpho     voxel counts and object counts exact; volumes to 1e-12 relative; marching-cubes
               area of a digitised sphere of radius 20 voxels between +7 % and +10 % of
               4 pi r^2 and its voxel volume within 1 %; slab size changes an area by < 1e-6
    traced     exact calls on the synthetic traced-and-interpolated objects
    mesh       volumes to 1e-6 relative

How to run (repository root)
    python -m unittest discover -s tests/emproc/vem -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
for _p in (str(ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import synth  # noqa: E402
from emproc.vem.config import Config  # noqa: E402
from emproc.vem.steps import load_step, morpho, traced  # noqa: E402


def run(step: str, cfg) -> int:
    """Run one step in this process with its console output captured."""
    cfg.check_step(step)
    with contextlib.redirect_stdout(io.StringIO()):
        return load_step(step).run(cfg)


class StepTestCase(unittest.TestCase):
    """Shared synthetic data folder; every test class gets its own work_dir."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.tmp.name)
        cls.dataset = synth.write_dataset(cls.base)
        cls.scene = cls.dataset["session"]
        cls.work = cls.base / "work"
        cls.cfg_dict = synth.config_dict(cls.dataset, cls.work)
        cls.cfg = Config(cls.cfg_dict)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def table(self, relative: str, **kwargs) -> pd.DataFrame:
        return pd.read_csv(self.work / relative, **kwargs)


class SurveyStepTests(StepTestCase):
    """inventory, mrc, truez, versions and session_index on the synthetic data folder."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.codes = {s: run(s, cls.cfg) for s in ("inventory", "mrc", "truez", "versions", "session_index")}

    def test_return_codes(self):
        # the synthetic data folder holds truncated.mrc on purpose: mrc fails on it (B18), the others pass
        self.assertEqual(self.codes, {"inventory": 0, "mrc": 1, "truez": 0, "versions": 0, "session_index": 0})

    def test_inventory(self):
        inv = self.table("inventory/inventory.csv")
        self.assertEqual(list(inv.columns), ["root", "reldir", "name", "ext", "bytes", "modified", "copies_same_name_size"])
        on_disk = sorted(p.name for p in self.dataset["data"].rglob("*") if p.is_file())
        self.assertEqual(sorted(inv["name"]), on_disk)
        self.assertEqual(len(inv), 8)
        copies = inv.set_index(["reldir", "name"])["copies_same_name_size"]
        self.assertEqual(int(copies[(".", "session.ORSSession")]), 2)           # same name and size in two folders
        self.assertEqual(int(copies[(".", "grid_box.stl")]), 1)
        sizes = inv.set_index(["reldir", "name"])["bytes"]
        self.assertEqual(int(sizes[(".", "session.ORSSession")]), Path(self.scene["path"]).stat().st_size)
        summ = self.table("inventory/inventory_summary.csv").set_index("scope")
        self.assertEqual(int(summ.loc["ALL ROOTS", "files"]), 8)
        self.assertEqual(int(summ.loc["ALL ROOTS, unique by name+size", "files"]), 6)
        self.assertEqual(len(self.table("inventory/inventory_errors.csv")), 0)

    def test_inventory_records_unreadable_root(self):
        work = self.base / "work_missing_root"
        cfg = Config({"work_dir": str(work), "inventory": {"roots": [str(self.dataset["data"]), str(self.base / "absent")]}})
        self.assertEqual(run("inventory", cfg), 1)                 # an unreadable root leaves the inventory incomplete
        err = pd.read_csv(work / "inventory" / "inventory_errors.csv")
        self.assertEqual(err.error.tolist(), ["root is not a readable directory"])
        self.assertEqual(len(pd.read_csv(work / "inventory" / "inventory.csv")), 8)

    def test_inventory_of_an_empty_folder(self):
        empty = self.base / "empty_root"
        empty.mkdir()
        work = self.base / "work_empty"
        self.assertEqual(run("inventory", Config({"work_dir": str(work), "inventory": {"roots": [str(empty)]}})), 0)
        self.assertEqual(len(pd.read_csv(work / "inventory" / "inventory.csv")), 0)

    def test_mrc_headers(self):
        hd = self.table("mrc/mrc_headers.csv")
        hd["file"] = hd.path.map(lambda p: Path(p).name)
        hd = hd.set_index("file")
        self.assertEqual(sorted(hd.index), ["truncated.mrc", "volume_trueZ.mrc"])
        nz, ny, nx = synth.MRC_SHAPE
        good = hd.loc["volume_trueZ.mrc"]
        self.assertEqual((good.nx, good.ny, good.nz, good["mode"]), (nx, ny, nz, 0))
        self.assertEqual((good.voxel_x_nm, good.voxel_y_nm, good.voxel_z_nm), synth.MRC_VOXEL_NM)
        self.assertTrue(bool(good.complete))
        cut = hd.loc["truncated.mrc"]
        self.assertFalse(bool(cut.complete))
        self.assertEqual(int(cut.expected_bytes - cut.actual_bytes), 1000)

    def test_mrc_needs_the_inventory(self):
        cfg = Config({"work_dir": str(self.base / "work_no_inventory"), "mrc": {}})
        with self.assertRaisesRegex(FileNotFoundError, "run the step 'inventory' first"):
            run("mrc", cfg)

    def test_truez_summary(self):
        summ = self.table("truez/z_interpolation_summary.csv")
        self.assertEqual(len(summ), 1)                      # the identical copy of the sidecar is counted once
        row = summ.iloc[0]
        self.assertEqual(row.xml, "volume_trueZ.mrc_interpolation.xml")
        self.assertEqual(int(row.n_virtual_slices), synth.MRC_SHAPE[0])
        self.assertEqual(int(row.n_physical_files), self.dataset["mrc"]["n_physical_used"])
        self.assertEqual((row.virtual_dz_nm, row.physical_dz_nm_median, row.physical_dz_nm_max), (6.0, 7.5, 7.5))
        self.assertAlmostEqual(row.z_span_um, (synth.MRC_SHAPE[0] - 1) * 0.006, places=6)
        self.assertEqual(row.source_dir, "slices")

    def test_truez_noise_follows_the_blend(self):
        nb = self.table("truez/noise_vs_blend.csv")
        truth = self.dataset["mrc"]
        np.testing.assert_allclose(nb.w, truth["w"], atol=1e-6)
        predicted_sigma = synth.PHYSICAL_SD * np.sqrt(truth["w"] ** 2 + (1 - truth["w"]) ** 2)
        np.testing.assert_allclose(nb.predicted_factor, predicted_sigma / synth.PHYSICAL_SD, atol=1e-6)
        np.testing.assert_allclose(nb.sigma, predicted_sigma, rtol=0.06)        # every slice within 6 %
        for _w, g in nb.groupby(nb.w.round(2)):
            expect = float(predicted_sigma[g.index].mean())
            self.assertAlmostEqual(g.sigma.mean() / expect, 1.0, delta=0.02)    # group means within 2 %
        reg = self.table("truez/noise_regimes.csv")
        self.assertEqual(len(reg), 1)                       # one acquisition regime in the synthetic volume
        row = reg.iloc[0]
        self.assertEqual((int(row.first_slice), int(row.last_slice), int(row.n)), (0, 39, 40))
        self.assertGreater(row.spearman_rho, 0.9)
        self.assertEqual((int(row.n_half), int(row.n_pure)), (16, 8))
        self.assertAlmostEqual(row.ratio_half_to_pure, np.sqrt(0.4 ** 2 + 0.6 ** 2), delta=0.03)
        self.assertAlmostEqual(row.ratio_half_to_pure, row.ratio_predicted, delta=0.03)      # since 1.5 the table holds what is expected

    def test_truez_summarises_the_configured_sidecar_without_inventory(self):
        """The configured sidecar is summarised even when inventory did not see its folder, so the summary
        table is never silently empty."""
        empty = self.base / "empty_for_truez"
        empty.mkdir()
        work = self.base / "work_truez_no_sidecar"
        d = dict(self.cfg_dict, work_dir=str(work), inventory={"roots": [str(empty)]})
        self.assertEqual(run("inventory", Config(d)), 0)
        self.assertEqual(run("truez", Config(d)), 0)
        summ = pd.read_csv(work / "truez" / "z_interpolation_summary.csv")
        self.assertEqual(summ.xml.tolist(), [Path(self.dataset["mrc"]["xml"]).name])
        self.assertEqual(int(summ.n_virtual_slices.iloc[0]), synth.MRC_SHAPE[0])

    def test_truez_refuses_mismatched_sidecar(self):
        short = self.base / "short_interpolation.xml"
        text = Path(self.dataset["mrc"]["xml"]).read_text(encoding="utf-8")
        short.write_text(text.replace("<VirtualSlice>", "<Dropped>", 1).replace("</VirtualSlice>", "</Dropped>", 1), encoding="utf-8")
        # own work_dir: truez writes its summary table before it compares the sidecar with the MRC,
        # and that table must not replace the one of the shared run that test_truez_summary reads
        work = self.base / "work_truez_mismatch"
        d = dict(self.cfg_dict, work_dir=str(work), truez=dict(self.cfg_dict["truez"], interpolation_xml=str(short)))
        self.assertEqual(run("inventory", Config(d)), 0)
        with self.assertRaisesRegex(ValueError, "disagree on the number of virtual slices"):
            run("truez", Config(d))

    def test_versions(self):
        hist = self.table("versions/session_history.csv").set_index("name")
        self.assertEqual(sorted(hist.index), ["session.ORSSession", "session_other_format.ORSSession"])
        main = hist.loc["session.ORSSession"]
        self.assertEqual((int(main.copies), int(main.copies_outside_backup), bool(main.only_in_backup)), (2, 1, False))
        self.assertEqual((main.magic, str(main.format)), ("CAIFZ", "1619"))
        self.assertNotIn("backup_copies", main.read_from)   # header read from the copy outside the backup folder
        self.assertFalse(bool(main.in_corrupt_folder))
        other = hist.loc["session_other_format.ORSSession"]
        self.assertEqual((other.magic, str(other.format)), ("ORSZ", "0x01020304"))

    def test_versions_magic_of_orsz_and_unknown_headers(self):
        """ORSZ is a 4-byte magic: the fifth byte is data and is not shown; other starts show bytes as \\xNN."""
        from emproc.vem.steps.versions import read_header
        for fifth in (b"F", b"%", b"\x8c"):
            p = self.base / f"orsz_{fifth.hex()}.ORSSession"
            p.write_bytes(b"ORSZ" + fifth + b"\x00\x00\x00" + b"\x01\x02\x03\x04" + b"\x00" * 8)
            self.assertEqual(read_header(str(p)), ("ORSZ", "0x01020304"))
        p = self.base / "unknown.ORSSession"
        p.write_bytes(b"AB\x01CD\x00\x00\x001619" + b"\x00" * 8)
        self.assertEqual(read_header(str(p)), ("AB\\x01CD", "1619"))

    def test_versions_name_filter_and_markers(self):
        work = self.base / "work_versions"
        cfg = Config({"work_dir": str(work), "versions": {"roots": [str(self.dataset["data"])], "name_contains": "OTHER_format",
                                                         "damaged_marker": "data"}})
        self.assertEqual(run("versions", cfg), 0)
        hist = pd.read_csv(work / "versions" / "session_history.csv")
        self.assertEqual(hist.name.tolist(), ["session_other_format.ORSSession"])       # case-insensitive substring
        self.assertTrue(bool(hist.in_corrupt_folder.iloc[0]))
        self.assertFalse(bool(hist.only_in_backup.iloc[0]))                             # no backup marker given

    def test_session_index(self):
        cls = self.table("session_index/session_index_classes.csv")
        # sorted by count, then name; the ROIs are counted since 1.4.1
        self.assertEqual(cls.iloc[:, :2].values.tolist(),
                         [["CxvVolume_ROI", 5], ["CxvLabeledMultiROI", 4], ["CxvArrayDouble", 1], ["CxvChannel", 1]])
        obj = self.table("session_index/session_index_objects.csv").set_index("title")
        self.assertEqual(len(obj), 10)                      # 1 channel + 5 ROIs + 4 multi-ROIs carry a grid
        self.assertNotIn("array 1", obj.index)
        row = obj.loc["labels 1"]
        self.assertEqual((row.spacing_x_nm, row.spacing_y_nm, row.spacing_z_nm), synth.SPACING_NM)
        self.assertEqual((int(row.nx), int(row.ny), int(row.nz)), (synth.NX, synth.NY, synth.NZ))
        self.assertEqual(int(obj.loc["frame 1", "nz"]), 1)


class MorphoTests(StepTestCase):
    """Voxel counts, volumes, object counts, areas and the comparison table of the step morpho."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.code = run("morpho", cls.cfg)
        cls.table_ = pd.read_csv(cls.work / "morpho" / "morphometrics.csv")
        cls.comp = pd.read_csv(cls.work / "morpho" / "morphometrics_comparison.csv")

    def test_voxel_counts_volumes_and_objects(self):
        self.assertEqual(self.code, 0)
        t = self.table_
        voxel_um3 = np.prod(np.array(synth.SPACING_NM) / 1000.0)
        counts = np.bincount(self.scene["labels"].ravel())
        totals = t[(t.source == "multi-ROI: labels 1") & (t.object_id == "class total")].set_index("class_name")
        for k, name in self.scene["names"].items():
            self.assertEqual(int(totals.loc[name, "voxels"]), int(counts[k]))
            self.assertAlmostEqual(totals.loc[name, "volume_um3"], counts[k] * voxel_um3, delta=1e-12 * counts[k] * voxel_um3)
            self.assertEqual(int(totals.loc[name, "label"]), k)
        self.assertEqual(int(totals.voxels.sum()), self.scene["labels"].size)
        self.assertAlmostEqual(totals.volume_um3.sum(), 0.24 * 0.2 * 0.216, places=12)      # the whole grid box
        self.assertEqual(totals.n_objects.astype(int).to_dict(), {"class_a": 1, "class_b": 1, "class_c": 2})
        self.assertEqual((int(totals.loc["class_b", "z_first"]), int(totals.loc["class_b", "z_last"])), (4, 24))
        self.assertTrue((t.connectivity == 26).all())

    def test_per_object_rows(self):
        t = self.table_
        per = t[(t.source == "multi-ROI: labels 1") & (t.class_name == "class_c") & (t.object_id != "class total")]
        self.assertEqual(sorted(per.voxels.astype(int)), [192, 216])                # the two boxes
        self.assertEqual(int(per.voxels.sum()), int(self.scene["class_c"].sum()))   # objects sum to the class
        self.assertEqual(sorted(zip(per.z_first.astype(int), per.z_last.astype(int))), [(2, 7), (20, 25)])
        # a class with one object gets no per-object row
        self.assertEqual(len(t[(t.source == "multi-ROI: labels 1") & (t.class_name == "class_b")]), 1)

    def test_roi_rows(self):
        t = self.table_
        cls = t[(t.source == "class ROI") & (t.object_id == "class total")].set_index("class_name")
        self.assertEqual(int(cls.loc["class_b ROI", "voxels"]), int(self.scene["class_b"].sum()))
        self.assertEqual(int(cls.loc["class_c ROI", "n_objects"]), 2)
        self.assertEqual(len(t[(t.source == "class ROI") & (t.class_name == "class_c ROI")]), 3)
        objects = t[t.source == "object ROI"].set_index("class_name")
        self.assertEqual(sorted(objects.index), ["object 1", "object 2"])           # by prefix; the undo buffer is left out
        self.assertEqual(int(objects.loc["object 2", "voxels"]), int(self.scene["object2"].sum()))
        self.assertTrue((objects.object_id == "class total").all())                 # class total only
        # the same voxel set measured through two encodings gives the same area
        multi_b = t[(t.source == "multi-ROI: labels 1") & (t.class_name == "class_b")].iloc[0]
        self.assertEqual(multi_b.surface_area_um2, cls.loc["class_b ROI", "surface_area_um2"])

    def test_comparison_table(self):
        c = self.comp.set_index("quantity")
        row = c.loc["labelled voxels of multi-ROI 'labels 1'"]
        self.assertEqual((int(float(row.this_code)), int(row.dragonfly), str(row.agree)), (69120, 69120, "True"))
        self.assertEqual(row.dragonfly_source, "XML attribute TotalLabelSize (synthetic session)")
        self.assertEqual(c.loc["multi-ROIs with stored per-label measurements (LabelScalars slots > 0)", "dragonfly"], "0 of 4")
        for name in ("class_b", "class_c"):
            row = c.loc[f"voxel set of label '{name}' vs ROI '{name} ROI'"]
            self.assertEqual(str(row.agree), "True")
            self.assertEqual(int(float(row.this_code)), int(self.scene[name].sum()))

    def test_comparison_names_what_was_not_found_or_not_given(self):
        d = dict(self.cfg_dict, work_dir=str(self.base / "work_other"),
                 morpho=dict(self.cfg_dict["morpho"], compare_roi_to_label={"class_b ROI": "no such label"}))
        self.assertEqual(run("morpho", Config(d)), 1)                                   # nothing compared is no success (1.4.1)
        comp = pd.read_csv(self.base / "work_other" / "morpho" / "morphometrics_comparison.csv")
        row = comp[comp.agree.astype(str) == "NOT COMPARED"].iloc[0]
        self.assertEqual(row.note, "1 ROI(s) with this title in the other session, 0 label(s) with this name here; one of each is needed")
        m = {k: v for k, v in self.cfg_dict["morpho"].items() if not k.startswith("compare_")}
        d = dict(self.cfg_dict, work_dir=str(self.base / "work_none"), morpho=m)
        self.assertEqual(run("morpho", Config(d)), 0)
        comp = pd.read_csv(self.base / "work_none" / "morpho" / "morphometrics_comparison.csv")
        self.assertEqual(comp.agree.astype(str).tolist()[-1], "NOT COMPARED")

    def test_unknown_title_is_an_error(self):
        d = dict(self.cfg_dict, morpho=dict(self.cfg_dict["morpho"], multiroi_title="absent"))
        with self.assertRaisesRegex(ValueError, "expected exactly one multi-ROI titled 'absent'"):
            run("morpho", Config(d))

    def test_measure_function(self):
        mask = np.zeros((6, 6, 6), dtype=bool)
        rows = morpho.measure(mask, (1.0, 1.0, 1.0), 10, dict(source="s", class_name="c", label=1))
        self.assertEqual((rows[0]["voxels"], rows[0]["n_objects"], rows[0]["surface_area_um2"]), (0, 0, 0.0))
        mask[1, 1, 1] = mask[2, 2, 2] = True                # two voxels touching by a corner: ONE object (26-connectivity)
        mask[4, 4, 4] = True                                # a separate voxel
        rows = morpho.measure(mask, (2.0, 1.0, 0.5), 10, dict(source="s", class_name="c", label=1))
        self.assertEqual((rows[0]["voxels"], rows[0]["n_objects"]), (3, 2))
        self.assertEqual(rows[0]["volume_um3"], 3.0)
        self.assertEqual(sorted(r["voxels"] for r in rows[1:]), [1, 2])
        self.assertEqual(len(morpho.measure(mask, (1.0, 1.0, 1.0), 1, dict())), 1)   # above the cap: class total only

    def test_objects_at_the_border_are_marked(self):
        """Known issue 409: an object that the border of the image cuts had a row like any other."""
        volume = np.zeros((20, 30, 40), dtype=bool)
        whole, others = (slice(5, 9), slice(5, 9), slice(5, 9)), []
        for axis, n in enumerate(volume.shape):
            for edge in (slice(0, 3), slice(n - 3, n)):
                others.append(tuple(edge if a == axis else slice(12, 15) for a in range(3)))
        for box in [whole] + others:
            v = volume.copy()
            v[box] = True
            for lead in (0, 1):                             # the mask can be a part of the grid
                part = v[tuple(slice(max(s.start - lead, 0), None) for s in box)]
                corner = [max(s.start - lead, 0) for s in box]
                row = morpho.measure(part, (1.0, 1.0, 1.0), 10, {}, first_slice=corner[0], place=(corner, v.shape))[0]
                self.assertEqual(row["touches_border"], box != whole, box)
        v = volume.copy()
        v[whole] = v[others[3]] = True
        rows = morpho.measure(v, (1.0, 1.0, 1.0), 10, {}, place=((0, 0, 0), v.shape))
        self.assertEqual([(r["object_id"], r["touches_border"]) for r in rows], [("class total", True), (1, False), (2, True)])
        self.assertNotIn("touches_border", morpho.measure(v, (1.0, 1.0, 1.0), 10, {})[0])

    def test_the_table_and_the_screen_name_cut_and_small_objects(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            load_step("morpho").run(Config(self.cfg_dict))
        t = pd.read_csv(Path(self.cfg_dict["work_dir"]) / "morpho" / "morphometrics.csv")
        c = t[(t.source == "multi-ROI: labels 1") & (t.class_name == "class_c") & (t.object_id != "class total")]
        n = self.scene["class_c"].shape
        want = []
        for z0, z1 in zip(c.z_first.astype(int), c.z_last.astype(int)):
            z, y, x = np.nonzero(self.scene["class_c"][z0:z1 + 1])
            want.append(bool(z0 == 0 or z1 == n[0] - 1 or y.min() == 0 or y.max() == n[1] - 1 or x.min() == 0 or x.max() == n[2] - 1))
        self.assertEqual(c.touches_border.astype(bool).tolist(), want)
        single = t[(t.object_id != "class total") | (t.n_objects == 1)]
        cut, small = int((single.touches_border == True).sum()), int((single.voxels < 113).sum())     # noqa: E712
        self.assertEqual("touch the border of the image" in out.getvalue(), cut > 0)
        self.assertEqual("have fewer than 113 voxels" in out.getvalue(), small > 0)
        self.assertGreater(cut, 0)

    def test_areas_of_small_spheres(self):
        """Known issue 410: the areas of small objects are too small, not too large. The numbers of WORKFLOW.md."""
        rng = np.random.default_rng(1)
        for r, bias, d in ((1, -0.22, 0.03), (1.5, -0.04, 0.02), (2, 0.01, 0.01), (3, 0.05, 0.01), (5, 0.08, 0.01), (10, 0.09, 0.01)):
            got = []
            for _ in range(300 if r < 5 else 20):
                g = np.ogrid[(slice(-int(r) - 2, int(r) + 3),) * 3]
                got.append(morpho.surface_area_um2(sum((a - c) ** 2 for a, c in zip(g, rng.random(3))) <= r * r, (1.0, 1.0, 1.0)))
            self.assertAlmostEqual(np.mean(got) / (4 * np.pi * r * r) - 1, bias, delta=d, msg=r)
        for k, bias in ((1, -0.71), (5, -0.12), (20, -0.03)):
            self.assertAlmostEqual(morpho.surface_area_um2(np.ones((k,) * 3, bool), (1.0, 1.0, 1.0)) / (6 * k * k) - 1, bias, delta=0.01)

    def test_marching_cubes_area_bias_and_slab_invariance(self):
        r = 20
        z, y, x = np.mgrid[-24:25, -24:25, -24:25]
        sphere = (x * x + y * y + z * z) <= r * r
        area = morpho.surface_area_um2(sphere, (1.0, 1.0, 1.0))
        ratio = area / (4 * np.pi * r * r)
        self.assertGreater(ratio, 1.07)                     # marching cubes on a binary mask overestimates
        self.assertLess(ratio, 1.10)
        self.assertAlmostEqual(sphere.sum() / (4 / 3 * np.pi * r ** 3), 1.0, delta=0.01)
        for slab in (7, 32, 1000):
            self.assertAlmostEqual(morpho.surface_area_um2(sphere, (1.0, 1.0, 1.0), slab=slab) / area, 1.0, delta=1e-6)
        # anisotropic spacing scales the area of a face-on slab as expected: a 10 x 10 x 1 plate
        plate = np.zeros((3, 12, 12), dtype=bool)
        plate[1, 1:11, 1:11] = True
        a1 = morpho.surface_area_um2(plate, (1.0, 1.0, 1.0))
        a2 = morpho.surface_area_um2(plate, (1.0, 2.0, 2.0))
        self.assertGreater(a2, 3.0 * a1)                    # the two large faces grow four-fold


class TracedTests(StepTestCase):
    """Traced-slice detection on objects built by tracing sparse slices and interpolating."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.code = run("traced", cls.cfg)
        cls.rows = pd.read_csv(cls.work / "traced" / "traced_slices.csv", keep_default_na=False)
        cls.summary = pd.read_csv(cls.work / "traced" / "traced_slices_summary.csv").set_index("object")
        cls.validation = pd.read_csv(cls.work / "traced" / "traced_slices_detector_validation.csv").set_index("measure")["value"]

    def test_object_with_undo_buffer_direct_evidence(self):
        self.assertEqual(self.code, 0)
        rows = self.rows[self.rows.object == "object 1"]
        self.assertEqual(rows.slice.tolist(), list(range(4, 25)))               # every labelled slice is listed
        self.assertTrue((rows.evidence_type == "direct: pre-interpolation state in the undo buffer").all())
        self.assertEqual(rows[rows.traced == "yes"].slice.tolist(), list(synth.OBJECT_1_KEYS))
        self.assertEqual(set(rows[rows.traced != "yes"].traced), {"no"})
        self.assertEqual((rows.slice_dragonfly - rows.slice).unique().tolist(), [1])        # 1-based numbering
        areas = self.scene["object1"].reshape(synth.NZ, -1).sum(axis=1)
        self.assertEqual(rows.labelled_voxels.astype(int).tolist(), areas[4:25].tolist())
        # the shape detector, blind to the undo buffer, finds exactly the traced slices
        self.assertEqual(rows[rows.detector_call == "yes"].slice.tolist(), list(synth.OBJECT_1_KEYS))
        self.assertEqual(set(rows[~rows.slice.isin(synth.OBJECT_1_KEYS)].detector_call), {"no"})

    def test_object_without_undo_buffer_inferred(self):
        rows = self.rows[self.rows.object == "object 2"].set_index("slice")
        self.assertEqual(rows.index.tolist(), list(range(4, 29)))
        ends = rows.loc[[4, 28]]
        self.assertEqual(set(ends.traced), {"yes"})
        self.assertEqual(set(ends.evidence_type), {"inferred: end of labelled z-range"})
        inner_keys = rows.loc[list(synth.OBJECT_2_KEYS[1:-1])]
        self.assertEqual(set(inner_keys.traced), {"uncertain"})                 # rim index between the two thresholds
        self.assertTrue((inner_keys.rim_index.astype(float) >= 0.2).all() and (inner_keys.rim_index.astype(float) < 0.5).all())
        self.assertTrue((inner_keys.odd_pixels.astype(float) > 0).all())
        others = rows.drop(index=list(synth.OBJECT_2_KEYS))
        self.assertEqual(set(others.traced), {"no"})
        self.assertTrue((others.odd_pixels.astype(float) == 0).all())           # interpolated slices have no odd pixels

    def test_thresholds_come_from_the_configuration(self):
        work = self.base / "work_low_threshold"
        d = dict(self.cfg_dict, work_dir=str(work), traced=dict(self.cfg_dict["traced"], rim_yes=0.25))
        self.assertEqual(run("traced", Config(d)), 0)
        rows = pd.read_csv(work / "traced" / "traced_slices.csv", keep_default_na=False)
        rows = rows[rows.object == "object 2"]
        self.assertEqual(rows[rows.traced == "yes"].slice.tolist(), list(synth.OBJECT_2_KEYS))
        val = pd.read_csv(work / "traced" / "traced_slices_detector_validation.csv").set_index("measure")["value"]
        self.assertEqual(float(val["RIM_YES"]), 0.25)

    def test_sparse_and_single_slice_multirois(self):
        sparse = self.rows[self.rows.object == "sparse labels"]
        self.assertEqual(sparse.slice.tolist(), list(synth.SPARSE_SLICES))
        self.assertEqual(sparse.labelled_voxels.astype(int).tolist(), [synth.NX * synth.NY] * 3)
        self.assertTrue(sparse.evidence_type.str.startswith("direct: sparse whole-slice labels").all())
        frame = self.rows[self.rows.object == "frame 1"]
        self.assertEqual(frame.slice.tolist(), [synth.FRAME_SLICE])             # placed by its own z origin
        self.assertEqual(int(frame.labelled_voxels.iloc[0]), int(self.scene["frame"].astype(bool).sum()))
        self.assertNotIn("labels 1", set(self.rows.object))                     # a filled multi-ROI is not "sparse"
        self.assertNotIn("class_b ROI", set(self.rows.object))                  # class-level ROI: no evidence derived

    def test_summary(self):
        s = self.summary
        self.assertEqual(sorted(s.index), ["frame 1", "object 1", "object 2", "sparse labels"])
        self.assertEqual(s.loc["object 1", "evidence"], "direct (undo buffer)")
        self.assertEqual((int(s.loc["object 1", "labelled_slices"]), int(s.loc["object 1", "traced_yes"])), (21, 5))
        self.assertEqual(s.loc["object 1", "median_spacing"], 5.0)
        self.assertEqual(s.loc["object 1", "fraction_traced"], round(5 / 21, 4))
        self.assertEqual(s.loc["object 2", "evidence"], "inferred (shape)")
        self.assertEqual((int(s.loc["object 2", "traced_yes"]), int(s.loc["object 2", "uncertain"])), (2, 3))
        self.assertEqual(s.loc["sparse labels", "median_spacing"], 10.0)

    def test_detector_validation_table(self):
        v = self.validation
        self.assertEqual(int(v["objects with both direct evidence and detector call"]), 1)
        self.assertEqual(int(v["traced (direct) & detector yes"]), 5)
        self.assertEqual(int(v["traced (direct) & detector no"]), 0)
        self.assertEqual(int(v["not traced (direct) & detector yes"]), 0)
        self.assertEqual(int(v["not traced (direct) & detector no"]), 16)
        self.assertEqual(float(v["detector 'yes' sensitivity"]), 1.0)
        self.assertEqual(float(v["detector 'yes' precision"]), 1.0)
        self.assertEqual(v["final object identical to undo-buffer outline on traced slices"], "5/5")
        # 42 interior slices of the two objects, 7 of them on a 1-based multiple of 5
        self.assertEqual(float(v["interior slices: fraction on a 1-based multiple of 5 (base rate)"]), round(7 / 42, 4))
        self.assertEqual(float(v["interior slices with rim >= RIM_YES: fraction on a multiple of 5"]), 1.0)
        self.assertEqual((float(v["RIM_YES"]), float(v["RIM_UNCERTAIN"])), (0.5, 0.2))

    def test_run_helpers(self):
        sl = 12                                             # voxels per slice
        begin, end = np.array([2, 20, 40]), np.array([5, 30, 41])               # the second run crosses slices 1 -> 2
        self.assertEqual(traced.occupied_slices(begin, end, sl, 5).tolist(), [True, True, True, True, False])
        self.assertEqual(traced.voxels_per_slice(begin, end, sl, 5).tolist(), [4, 4, 7, 2, 0])
        self.assertEqual(traced.occupancy(np.array([2, 4, 6])), 0.6)
        self.assertEqual(traced.occupancy(np.array([], dtype=int)), 0.0)
        b, e = traced.runs_in_slice(begin, end, 3, sl)
        self.assertEqual((b.tolist(), e.tolist()), ([40], [41]))


class MeshTests(StepTestCase):
    """A closed STL box with the extents of the grid and a hollow of the volume of the other classes, against the decoded voxels."""

    def test_mesh_against_voxels(self):
        self.assertEqual(run("mesh", self.cfg), 0)
        t = self.table("mesh/mesh_vs_voxels.csv").set_index("measure")["value"]
        n_a = int((self.scene["labels"] == 1).sum())
        box_um3 = n_a * 0.005 * 0.005 * 0.006
        self.assertEqual(int(t["stl_triangles"]), 24)
        self.assertEqual(t["stl_closed_surface"], "True")
        self.assertEqual(t["stl_encloses_a_volume"], "True")
        self.assertEqual(t["result"], "agrees")
        self.assertEqual(int(t["stl_euler_characteristic"]), 4)                 # two closed boxes
        self.assertEqual(t["stl_unit"], "mm")
        self.assertAlmostEqual(float(t["stl_volume_um3"]), box_um3, delta=1e-6)
        from emproc.vem.steps.mesh import _digits
        for v in (0.005651234567, 3.469e-5, 12345.678912):  # known issue 408: with 3 decimals the first was 0.006
            self.assertAlmostEqual(_digits(v) / v, 1, delta=1e-8)
        self.assertEqual((_digits(None), str(_digits(float("nan")))), (None, "nan"))
        self.assertAlmostEqual(float(t["stl_area_um2"]), self.dataset["stl"]["area"] * 1e6, delta=1e-3)
        self.assertEqual(int(t["voxel_count"]), n_a)
        voxel_um3 = n_a * 0.005 * 0.005 * 0.006
        self.assertAlmostEqual(float(t["voxel_volume_um3"]), voxel_um3, delta=1e-6)
        self.assertAlmostEqual(float(t["volume_ratio_stl_over_voxels"]), box_um3 / voxel_um3, delta=1e-5)
        self.assertEqual(t["stl_bbox_min_um"], t["grid_origin_um"])             # the mesh sits at the grid origin
        self.assertEqual(t["stl_extent_um"], t["grid_box_um"])

    def test_unknown_unit_stops_the_step(self):
        lo = np.array(synth.ORIGIN_NM) * 1e-9               # the same box written in metres
        hi = lo + np.array([synth.NX, synth.NY, synth.NZ]) * np.array(synth.SPACING_NM) * 1e-9
        synth.write_stl_box(self.base / "metres.stl", lo, hi)
        d = dict(self.cfg_dict, mesh=dict(self.cfg_dict["mesh"], stl=str(self.base / "metres.stl")))
        with self.assertRaisesRegex(ValueError, "unit unknown"):
            run("mesh", Config(d))

    def test_unknown_label_or_title_is_an_error(self):
        d = dict(self.cfg_dict, mesh=dict(self.cfg_dict["mesh"], label_name="absent"))
        with self.assertRaisesRegex(ValueError, "no label named 'absent'"):
            run("mesh", Config(d))
        d = dict(self.cfg_dict, mesh=dict(self.cfg_dict["mesh"], multiroi_title="absent"))
        with self.assertRaisesRegex(ValueError, "no multi-ROI titled 'absent'"):
            run("mesh", Config(d))


if __name__ == "__main__":
    unittest.main()
