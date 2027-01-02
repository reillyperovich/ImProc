# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/vem/test_session_read.py -- the validation checks of the step `session_read` must PASS
on a good synthetic session and FAIL on deliberately corrupted ones.

Covered
    good file          every hard check and every control passes; the object catalogue equals
                       the known content (voxel counts, runs, z ranges, label names)
    truncated file     the record walk fails -> hard check failed, step returns 1
    wrong record length (array object; image channel) -> hard check failed, step returns 1
    overlapping runs   (one ROI) -> hard check failed, step returns 1, other objects still listed
    wrong TotalLabelSize (one multi-ROI) -> hard check failed, step returns 1
    In every failing case both tables are still written.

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
from unittest import mock

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
for _p in (str(ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import synth  # noqa: E402
from emproc.vem.config import Config  # noqa: E402
from emproc.vem.steps import session_read  # noqa: E402


def run_step(session_path, work_dir, tag="t", **section):
    """Run the step on one session; return (return value, validation table, object table)."""
    cfg = Config({"work_dir": str(work_dir), "session": {"path": str(session_path), "tag": tag},
                  "session_read": {"label_controls": 2, **section}})
    cfg.check_step("session_read")
    with contextlib.redirect_stdout(io.StringIO()) as said:
        code = session_read.run(cfg)
    run_step.said = said.getvalue() if said else ""                          # None where a test reads what is printed itself
    out = Path(work_dir) / "session_read"
    return code, pd.read_csv(out / f"reader_validation_{tag}.csv"), pd.read_csv(out / f"session_objects_{tag}.csv")


class PaddingAndOutlines(unittest.TestCase):
    """Known issue 675: black padding raised the limit of chance above what a membrane gives, and outlines that show the order did not count."""

    def session(self, image, region):
        with tempfile.TemporaryDirectory() as d:
            synth.write_objects(d + "/s.ORSSession", [("image 1", image)], [("membrane", region)])
            code, checks, _ = run_step(d + "/s.ORSSession", d + "/w")
            return code, checks

    def test_a_padded_stack_with_a_membrane(self):
        rng = np.random.default_rng(3)
        nz, ny, nx = sh = (4, 240, 120)
        _, y, x = np.mgrid[:nz, :ny, :nx]
        layer = np.abs(y - ny / 2 - 0.5 * (x - nx / 2)) < 8
        image = np.clip(125 + 45 * layer + 12 * rng.normal(size=sh), 1, 255).round().astype(np.uint8)
        image[:, :, :20], image[:, :30], layer[:, :, :20], layer[:, :30] = 0, 0, False, False
        code, checks = self.session(image, layer)
        row = checks[checks["check"].str.startswith("ROI 'membrane'")].iloc[0]
        self.assertEqual((code, row["kind"], bool(row["passed"])), (0, "control", True), checks.to_string())
        plane = session_read.Unpadded(image)[0]
        self.assertAlmostEqual(plane[0, 0], image[0, 30:, 20:].mean())
        self.assertTrue((plane[30:, 20:] == image[0, 30:, 20:]).all())
        image[:, 100:110] = 255                                              # a flat region over the whole width in the middle is no padding
        self.assertEqual(set(np.unique(session_read.Unpadded(image)[0][100:110, 20:])), {255})

    def test_a_flat_layer_that_is_the_region_is_no_padding(self):
        """Platinum or vacuum over the whole width at the top, and one region: the layer, or the sample below it. Right sessions ended NOT DECIDED."""
        rng = np.random.default_rng(2)
        nz, ny, nx = sh = (4, 150, 240)
        _, y, x = np.mgrid[:nz, :ny, :nx]
        for level, waves in ((0, 0), (255, 0), (0, 8)):
            layer = y < 30 + waves * np.sin(x / 15)
            image = np.where(layer, level, rng.normal(130, 25, sh)).clip(0, 255).round().astype(np.uint8)
            for region in (layer, ~layer):
                with self.subTest(level=level, waves=waves, sample=bool(region[0, -1, 0])):
                    code, checks = self.session(image, region)
                    row = checks[checks["check"].str.startswith("ROI 'membrane'")].iloc[0]
                    self.assertEqual((code, row["kind"]), (0, "control"), checks.to_string())
                    self.assertAlmostEqual(float(row["value"].split()[0]), image[region].mean() - image[~region].mean(), delta=0.02)
                    self.assertNotIn("padding", row["note"])

    def test_an_image_that_shows_no_order_is_named(self):
        """Regions that fit their image say nothing of both being exchanged together."""
        rng = np.random.default_rng(2)
        nz, ny, nx = sh = (4, 100, 200)
        _, y, x = np.mgrid[:nz, :ny, :nx]
        region = np.abs(y - 50) < 12                                          # a level layer: its outline fits both orders
        blocks = rng.normal(size=(nz, 34, 67)).repeat(3, 1).repeat(3, 2)[:, :ny, :nx]      # a texture of 3 x 3 pixels shows the order
        for noise, named in ((45, True), (0, False)):
            image = np.clip(120 + 60 * region + noise * rng.normal(size=sh) + 30 * blocks * (not noise), 1, 254).round().astype(np.uint8)
            code, checks = self.session(image, region)
            self.assertEqual(code, 0, checks.to_string())
            self.assertEqual("no control of an image by itself was decisive" in run_step.said, named, checks.to_string())

    def test_outlines_decide_where_grey_values_do_not(self):
        rng = np.random.default_rng(5)
        nz, ny, nx = sh = (4, 90, 160)
        _, y, x = np.mgrid[:nz, :ny, :nx]
        discs = np.zeros(sh, bool)
        for cy in range(12, 90, 22):
            for cx in range(12, 160, 22):
                discs |= (y - cy) ** 2 + (x - cx) ** 2 < 64
        code, checks = self.session(rng.integers(100, 140, sh).astype(np.uint8), discs)      # the grey values know nothing of the discs
        self.assertIn("outlines of the regions", checks.to_string())
        kinds = checks[checks["check"].str.contains("vs swapped")].set_index("check")["kind"].to_dict()
        self.assertEqual(code, 0, checks.to_string())
        self.assertEqual(kinds.pop("outlines of the regions and labels, borders assumed vs swapped"), "control")
        self.assertEqual(set(kinds.values()), {"not applicable"})
        self.assertIn("tested on the outlines of the regions only, not on the image", run_step.said)

    def test_white_padding_decides_nothing(self):
        """Fibres along the long side: white padding failed the right session in an upright image, and passed exchanged regions in a wide one."""
        rng = np.random.default_rng(1)
        for upright in (True, False):
            nz, ny, nx = sh = (4, 200, 100) if upright else (4, 100, 200)
            _, y, x = np.mgrid[:nz, :ny, :nx]
            fibres = np.any([np.abs((x if upright else y) - at + 3 * np.sin((y if upright else x) / 15)) < 5 for at in (30, 50, 68, 85)], axis=0)
            image = np.clip(125 + 30 * fibres + 8 * rng.normal(size=sh), 1, 254).round().astype(np.uint8)
            p, q = ny * 12 // 100, nx * 12 // 100
            image[:, :p], image[:, :, :q], fibres[:, :p], fibres[:, :, :q] = 255, 255, False, False
            exchanged = np.ascontiguousarray(fibres.transpose(0, 2, 1)).reshape(sh)
            with self.subTest(upright=upright):
                self.assertEqual((self.session(image, fibres)[0], self.session(image, exchanged)[0]), (0, 1))


class GoodSessionTests(unittest.TestCase):
    """A valid synthetic session: every check passes and the catalogue equals the known content."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.scene = synth.write_session(base / "session.ORSSession")
        cls.code, cls.checks, cls.objects = run_step(cls.scene["path"], base / "work")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_step_succeeds_and_every_check_passes(self):
        self.assertEqual(self.code, 0)
        hard = self.checks[self.checks.kind == "hard"]
        control = self.checks[self.checks.kind == "control"]
        self.assertEqual(len(hard), 7)
        self.assertTrue(hard.passed.all(), hard[~hard.passed].to_string())
        # channel layout, two ROI grey-level controls, one multi-ROI variance control
        self.assertEqual(len(control), 4)
        self.assertTrue(control.passed.all(), control[~control.passed].to_string())

    def test_check_values(self):
        value = self.checks.set_index("check")["value"].astype(str)
        self.assertEqual(value["record walk ends at end of file"], str(Path(self.scene["path"]).stat().st_size))
        self.assertEqual(value["records == sum of _dataRecordCount"], str(self.scene["n_records"]))
        self.assertEqual(value["array objects with record length == size * item size"], "1")
        self.assertEqual(value["ROIs passing the run-table checks"], "5")
        self.assertEqual(value["multi-ROIs passing the tree / TotalLabelSize checks"], "4")
        note = self.checks.set_index("check")["note"]
        self.assertIn("1 empty", note["multi-ROIs passing the tree / TotalLabelSize checks"])

    def test_catalogue_matches_known_content(self):
        obj, scene = self.objects, self.scene
        self.assertEqual(list(obj.columns), session_read.OBJECT_COLUMNS + ["tag", "source_session"])          # the last two since 1.4.1
        chan = obj[obj.cls == "CxvChannel"].iloc[0]
        self.assertEqual((chan.title, chan.nx, chan.ny, chan.nz, chan.voxels), ("image 1", synth.NX, synth.NY, synth.NZ, scene["image"].size))
        # metres in the XML times 1e9: equal to the nanometre values up to floating-point rounding
        np.testing.assert_allclose([chan.spacing_x_nm, chan.spacing_y_nm, chan.spacing_z_nm], synth.SPACING_NM, rtol=1e-12)
        rois = obj[obj.cls == "CxvVolume_ROI"].set_index("title")
        for title, key in [("class_b ROI", "class_b"), ("class_c ROI", "class_c"), ("object 1", "object1"),
                           ("object 2", "object2"), (scene["undo_title"], "undo1")]:
            zs = np.flatnonzero(scene[key].any(axis=(1, 2)))
            self.assertEqual(int(rois.loc[title, "voxels"]), int(scene[key].sum()), title)
            self.assertEqual((int(rois.loc[title, "z_first"]), int(rois.loc[title, "z_last"])), (int(zs[0]), int(zs[-1])), title)
        self.assertEqual(int(rois.loc["object 1", "runs"]), len(synth.volume_to_runs(scene["object1"])[0]))
        self.assertEqual(str(rois.loc[scene["undo_title"], "representable"]).lower(), "false")
        multi = obj[(obj.cls == "CxvLabeledMultiROI") & (obj.title == "labels 1")].set_index("label")
        counts = np.bincount(scene["labels"].ravel())
        for k, name in scene["names"].items():
            self.assertEqual(int(multi.loc[k, "voxels"]), int(counts[k]))
            self.assertEqual(multi.loc[k, "name"], name)
        self.assertEqual(int(multi.voxels.sum()), scene["labels"].size)         # full coverage
        empty = obj[obj.title == "empty labels"].iloc[0]
        self.assertEqual((empty["name"], int(empty.voxels)), ("(empty)", 0))
        frame = obj[obj.title == "frame 1"].iloc[0]
        self.assertEqual((int(frame.nz), int(frame.voxels)), (1, int(scene["frame"].astype(bool).sum())))


class OrderOfXAndY(unittest.TestCase):
    """Made-up sessions: "exchanged" objects are stored with y fastest, as the reader would see them if x and y were in the other order."""

    SHAPE = (12, 96, 128)

    @staticmethod
    def texture(shape, seed, sd=20, blur=1.5):
        from scipy import ndimage as ndi
        a = ndi.gaussian_filter(np.random.default_rng(seed).normal(size=shape), blur)
        return a / a.std() * sd + 120

    @staticmethod
    def exchanged(v):
        return np.ascontiguousarray(v.transpose(0, 2, 1)).reshape(v.shape)

    @classmethod
    def ball(cls, at, r):
        z, y, x = np.ogrid[:cls.SHAPE[0], :cls.SHAPE[1], :cls.SHAPE[2]]
        return ((z - at[0]) / r[0]) ** 2 + ((y - at[1]) / r[1]) ** 2 + ((x - at[2]) / r[2]) ** 2 <= 1

    def read(self, channels, rois=(), multis=()):
        """(exit code, text, controls of the order that failed)"""
        with tempfile.TemporaryDirectory() as d:
            synth.write_objects(Path(d) / "s.ORSSession", channels=channels, rois=rois, multis=multis)
            said = io.StringIO()
            with contextlib.redirect_stdout(said), mock.patch.object(contextlib, "redirect_stdout", lambda _to: contextlib.nullcontext()):
                code, table, _objects = run_step(Path(d) / "s.ORSSession", Path(d) / "w")
            text = said.getvalue()
        order = table[table.check.str.contains("vs swapped") & (table.kind == "control")]
        return code, text, order[~order.passed.astype(bool)].check.tolist()

    def test_a_control_that_passes_by_luck_hides_nothing(self):
        """Known issue 661: 3 times a value near zero was enough, and the outlines were not looked at."""
        for seed in range(4):
            g = np.random.default_rng(seed)
            cell = self.ball((6, g.uniform(.3, .7) * 96, g.uniform(.3, .7) * 128), (4, 19, 19))
            image = [("i", np.clip(np.rint(self.texture(self.SHAPE, seed)), 0, 255).astype("u1"))]
            for kind, objects in (("region", dict(rois=[("r", self.exchanged(cell))])), ("labels", dict(multis=[("m", self.exchanged((1 + cell).astype("u1")), {1: "a", 2: "b"})]))):
                with self.subTest(kind, seed=seed):
                    code, text, failed = self.read(image, **objects)
                    self.assertEqual((code, len(failed)), (1, 1), text)

    def test_padding_on_two_sides_is_no_failure(self):
        """Known issue 662: a right session of an aligned stack was refused."""
        nz, ny, nx = shape = (8, 150, 200)
        image, film = self.texture(shape, 1, blur=2), np.zeros(shape, bool)
        film[:, -ny // 7:] = True
        image[film] -= 25
        for z in range(nz):
            a, b = int(ny * .15 * (1 - z / nz)) + 2, int(nx * .15 * (1 - z / nz)) + 2
            image[z, :a] = image[z, :, nx - b:] = 0
            film[z, :, nx - b:] = False
        code, text, failed = self.read([("i", np.clip(np.rint(image), 0, 255).astype("u1"))], rois=[("film", film)])
        self.assertEqual((code, failed), (0, []), text)

    def test_regions_that_no_control_could_test_are_named(self):
        """Known issue 661: a label image with an unlabelled background ended `ok` without a word."""
        image = [("i", np.clip(np.rint(self.texture(self.SHAPE, 1)), 0, 255).astype("u1"))]
        labels = self.ball((6, 48, 40), (4, 19, 19)).astype("u1")
        for objects, named in ((dict(multis=[("m", labels, {1: "a"})]), True), ({}, False)):
            code, text, _ = self.read(image, **objects)
            self.assertEqual((code, "was tested on the image only" in text), (0, named), text)


class CorruptedSessionTests(unittest.TestCase):
    """Deliberately corrupted sessions: the matching hard check fails and the step returns 1."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def _run(self, corrupt):
        scene = synth.write_session(self.base / f"{corrupt}.ORSSession", corrupt=corrupt)
        code, checks, objects = run_step(scene["path"], self.base / f"work_{corrupt}")
        return code, checks.set_index("check"), objects

    def test_truncated_file_fails(self):
        code, checks, objects = self._run("truncate")
        self.assertEqual(code, 1)
        row = checks.loc["record walk ends at end of file"]
        self.assertEqual((row.kind, bool(row.passed)), ("hard", False))
        self.assertEqual(len(objects), 0)                   # nothing could be decoded; the table still exists

    def test_wrong_array_record_length_fails(self):
        code, checks, objects = self._run("array_length")
        self.assertEqual(code, 1)
        row = checks.loc["array objects with record length == size * item size"]
        self.assertEqual((str(row.value), str(row.expected), bool(row.passed)), ("0", "1", False))
        self.assertGreater(len(objects), 0)

    def test_wrong_channel_record_length_fails(self):
        code, checks, _objects = self._run("channel_length")
        self.assertEqual(code, 1)
        row = checks.loc["channel 'image 1' decodes"]
        self.assertEqual((row.kind, bool(row.passed)), ("hard", False))
        self.assertIn("channel record holds", row.note)

    def test_overlapping_runs_fail(self):
        code, checks, objects = self._run("overlap")
        self.assertEqual(code, 1)
        row = checks.loc["ROIs passing the run-table checks"]
        self.assertEqual((str(row.value), str(row.expected), bool(row.passed)), ("4", "5", False))
        self.assertIn("class_c ROI", row.note)
        self.assertNotIn("class_c ROI", set(objects.title))                 # the bad object is not catalogued
        self.assertIn("class_b ROI", set(objects.title))                    # the good ones are
        self.assertTrue(bool(checks.loc["multi-ROIs passing the tree / TotalLabelSize checks"].passed))

    def test_wrong_total_label_size_fails(self):
        code, checks, _objects = self._run("total")
        self.assertEqual(code, 1)
        row = checks.loc["multi-ROIs passing the tree / TotalLabelSize checks"]
        self.assertEqual((str(row.value), str(row.expected), bool(row.passed)), ("3", "4", False))
        self.assertIn("TotalLabelSize", row.note)

    def test_good_file_passes_next_to_the_corrupted_ones(self):
        code, checks, _objects = self._run(None)
        self.assertEqual(code, 0)
        self.assertTrue(checks[checks.kind == "hard"].passed.all())


if __name__ == "__main__":
    unittest.main()
