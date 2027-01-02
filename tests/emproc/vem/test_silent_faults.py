# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/vem/test_silent_faults.py -- vEmProc runs that said nothing, or "ok", although something was wrong.

Purpose
    Each test repeats one fault of 1.4.1 (known issues 305 to 309, 329, 370, 375 to 377, 382, 383) on synthetic files:
    305  `mrc` and `truez` read the inventory of an earlier run after an `inventory` that did not finish;
    306  one export file that is open in another program stopped `session-read`: the manifest and the other files stayed those of
         the run before;
    307  the box of an object that is no whole number of voxels was rounded without a word;
    308  `mrc` ended ok when the inventory lists no MRC file;
    309  nothing in the folder of a step said that the step had failed;
    329  the TIFFs of an earlier choice of objects, or of an earlier state of the session, stayed beside those of this run;
    370  an image and the regions on its grid had different voxel sizes, and every step called each of them confirmed;
    375  tables did not list what was not compared;
    376  the intensity scale of an image was in the manifest of the export only;
    377  `truez` measured the noise of slices with clipped bright pixels without a word;
    383  a run with a wrong label number passed: only the number of labelled voxels was compared;
    382  an index with bytes that are no text, as in a damaged copy, was read with replaced letters;
    429  `python -m improc verify` ended with OK for a folder with a failed step.
How to run
    python -m unittest tests.emproc.vem.test_silent_faults
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import csv
import os
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[3]
for _p in (str(ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import synth  # noqa: E402
from emproc.vem import caifz, cli  # noqa: E402
from improc import cli as improc_cli  # noqa: E402


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.work, self.data = self.dir / "work", self.dir / "data"
        self.data.mkdir()

    def steps(self, steps, *more, **sections):
        """(exit code, everything printed) of one run of the command line."""
        path = self.dir / "config.yaml"
        path.write_text(yaml.safe_dump({"work_dir": str(self.work), **sections}), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main(["--config", str(path), "--steps", steps, *more])
        return code, out.getvalue()

    def refuse(self, name):
        """pandas cannot write the table `name`, as when Excel holds it open."""
        real = pd.DataFrame.to_csv

        def to_csv(frame, path=None, *args, **kw):
            if Path(str(path)).name == name:
                raise PermissionError(13, "Permission denied", str(path))
            return real(frame, path, *args, **kw)
        return mock.patch.object(pd.DataFrame, "to_csv", to_csv)


class UnfinishedInventory(Case):
    def test_mrc_does_not_read_the_table_of_an_earlier_run(self):
        volume = Path(synth.write_mrc_with_sidecar(self.data)["mrc"])
        both = dict(inventory={"roots": [str(self.data)]}, mrc={})
        self.assertEqual(self.steps("inventory,mrc", **both)[0], 0)
        volume.rename(volume.with_name("another.mrc"))
        with self.refuse("inventory.csv"):
            code, text = self.steps("inventory,mrc", **both)
        self.assertEqual(code, 1)
        self.assertIn("the last run of the step inventory did not finish", text)
        self.assertIn("the last run of the step inventory did not finish", self.steps("mrc", **both)[1])      # also when run alone
        self.assertFalse((self.work / "mrc" / "_unfinished").exists())       # it was refused before it wrote anything (known issue 505)
        self.assertEqual(self.steps("inventory,mrc", **both)[0], 0)
        self.assertEqual([Path(p).name for p in pd.read_csv(self.work / "mrc" / "mrc_headers.csv").path], ["another.mrc"])
        self.assertFalse((self.work / "inventory" / "_unfinished").exists())

    def test_an_inventory_with_an_unreadable_folder_has_finished(self):
        synth.write_mrc_with_sidecar(self.data)
        code, text = self.steps("inventory,mrc", inventory={"roots": [str(self.data), str(self.dir / "absent")]}, mrc={})
        self.assertEqual(code, 1)
        self.assertIn("summary: inventory FAILED, mrc ok", text)


class LockedExport(Case):
    def test_the_other_objects_are_exported_and_the_manifest_is_new(self):
        a = np.arange(4 * 5 * 6, dtype=np.uint8).reshape(4, 5, 6)
        session = synth.write_objects(self.data / "s.ORSSession", channels=[("one", a), ("two", a + 1), ("three", a + 2)])
        sections = dict(session={"path": session, "tag": "t"}, session_read={"export_titles": ["one", "two", "three"]})
        self.steps("session-read", **sections)
        folder = self.work / "session_read" / "export_t"
        with open(folder / "export_manifest.csv", encoding="utf-8", newline="") as fh:
            names = [r["output_file"] for r in csv.DictReader(fh)]
        self.assertEqual(len(names), 3)
        old = {n: (folder / n).stat().st_mtime_ns for n in names}
        replace = os.replace

        def locked(source, target):                    # what Windows says when the TIFF is open in another program
            if names[1] in (Path(target).name, Path(source).name):
                raise PermissionError(13, "Permission denied", str(target))
            return replace(source, target)
        with mock.patch.object(os, "replace", locked):
            code, text = self.steps("session-read", **sections)
        self.assertEqual(code, 1)
        self.assertIn("do not use it", text)
        with open(folder / "export_manifest.csv", encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual([r["status"] for r in rows], ["exported", "ERROR", "exported"])
        self.assertIn("PermissionError", rows[1]["error"])
        self.assertEqual((folder / names[1]).stat().st_mtime_ns, old[names[1]])             # the locked one is as it was, and no part stays
        self.assertEqual(list(folder.glob("*.part")), [])
        self.assertNotEqual((folder / names[2]).stat().st_mtime_ns, old[names[2]])          # written again after the locked one
        self.assertTrue((self.work / "session_read" / "reader_validation_t.csv").is_file())


class EarlierExport(Case):
    def test_what_this_run_did_not_export_is_moved_aside(self):
        """Known issue 329. The object "one" is taken out of the session, so "two" has another number, and so another file name."""
        a = np.arange(4 * 5 * 6, dtype=np.uint8).reshape(4, 5, 6)
        path = self.data / "s.ORSSession"
        sections = dict(session={"path": str(path), "tag": "t"}, session_read={"export_titles": ["one", "two"], "label_controls": 0})
        folder = self.work / "session_read" / "export_t"
        synth.write_objects(path, channels=[("one", a), ("two", a + 1)])
        self.steps("session-read", **sections)
        first = sorted(p.name for p in folder.glob("*.tif"))
        self.assertEqual(len(first), 2)
        _code, text = self.steps("session-read", **sections)                  # the same again: nothing is moved, nothing is said
        self.assertFalse((folder / "_superseded").exists())
        self.assertNotIn("earlier run", text)

        synth.write_objects(path, channels=[("two", a + 1)])
        _code, text = self.steps("session-read", **{**sections, "session_read": {"export_titles": ["two"], "label_controls": 0}})
        with open(folder / "export_manifest.csv", encoding="utf-8", newline="") as fh:
            listed = [r["output_file"] for r in csv.DictReader(fh)]
        self.assertEqual([p.name for p in folder.glob("*.tif")], listed)
        self.assertEqual(sorted(p.name.split("__", 1)[1] for p in (folder / "_superseded").iterdir()), sorted(set(first) - set(listed)))
        self.assertIn("WARNING: ", text)
        self.assertIn("are of an earlier run", text)

        text = self.steps("session-read", session=sections["session"], session_read={"label_controls": 0})[1]      # no title any more
        self.assertIn("export_t is of an earlier run", text)
        self.assertEqual([p.name for p in folder.glob("*.tif")], listed)


class RoundedBox(Case):
    def lines(self, factor):
        a = np.zeros((4, 5, 6), np.uint8)
        path = synth.write_objects(self.data / "s.ORSSession", channels=[("image", a)])
        _i, _r, objs = caifz.load_session(path)
        box = objs[0]["obj"].find("orientationBox")
        box.set("direction1Size", repr(float(box.attrib["direction1Size"]) * factor))
        objs[0]["geom"] = caifz.caifz_object_geometry(objs[0]["obj"])
        return "\n".join(caifz.voxel_size_lines(objs))

    def test_a_box_of_part_voxels_is_named(self):
        self.assertRegex(self.lines(5.4 / 5), r"WARNING: the box of 1 object\(s\) is no whole number of voxels.*'image'")
        self.assertNotIn("whole number", self.lines(1))
        self.assertNotIn("whole number", self.lines(1 + 1e-6))


class UnequalSizes(Case):
    """Known issue 370, as in a public session: the scale of the regions was corrected, that of the image was not."""

    def session(self, factor, slope="1", offset="0"):
        a = np.arange(4 * 5 * 6, dtype=np.uint8).reshape(4, 5, 6)
        mask = np.zeros((4, 5, 6), bool)
        mask[1:3, 1:4, 1:4] = True
        path = self.data / f"{factor}.ORSSession"
        x, y, z = synth.SPACING_NM
        image = synth.Node("CxvChannel", {"GUID": synth.guid_of("image") + "CxvChannel", "isRepresentable": "true"},
                           children=synth._common("CxvChannel", "image") + [
                               synth.Node("DataType", text="0"), synth.Node("TSize", text="1"), synth.Node("ValueSlope", text=slope),
                               synth.Node("ValueOffset", text=offset), synth._geometry((6, 5, 4))], records=[[a.tobytes()]])
        with mock.patch.object(synth, "SPACING_NM", (x, y * factor, z)):
            nodes = [image, synth._roi("pores", mask), synth._multiroi("labels", mask.astype(np.uint8), {1: "p"}, np.random.default_rng(1))[0]]
        synth.write_nodes(path, nodes)
        return {"path": str(path), "tag": "t"}

    def test_every_step_names_them(self):
        morpho = {"multiroi_title": "labels", "class_roi_titles": [], "object_roi_prefixes": [], "max_objects": 5}
        for factor, said in ((1.22, True), (1.0, False)):
            session = self.session(factor)
            for step, section in (("session-index", {"session_index": {}}), ("session-read", {"session_read": {"controls": "report", "label_controls": 0}}), ("morpho", {"morpho": morpho})):
                with self.subTest(factor=factor, step=step):
                    code, text = self.steps(step, session=session, **section)
                    self.assertEqual(code, 0, text)
                    self.assertEqual("WARNING: objects of 6 x 5 x 4 voxels have 2 different voxel sizes" in text, said, text)
        table = pd.read_csv(self.work / "session_read" / "reader_validation_t.csv")
        self.assertFalse(table["check"].str.contains("one voxel size").any())     # of the last run, factor 1

    def test_an_intensity_scale_is_named(self):
        """Known issue 376: the values in the TIFF are the stored ones, whatever slope and offset the session gives."""
        for slope, offset, said in (("0.078", "153.1", True), ("1", "-1024", True), ("1.000000000000000e+00", "0.0", False)):
            with self.subTest(slope=slope, offset=offset):
                code, text = self.steps("session-read", session=self.session(1.0, slope, offset), session_read={"controls": "report", "label_controls": 0, "export_titles": ["image"]})
                self.assertEqual(code, 0, text)
                self.assertEqual(f"slope {float(slope):.6g}, offset {float(offset):.6g}): it is not applied" in text, said, text)
                table = pd.read_csv(self.work / "session_read" / "reader_validation_t.csv")
                self.assertEqual(bool(table["note"].astype(str).str.contains("intensity scale").any()), said)

    def test_the_sizes_and_their_titles(self):
        note, = caifz.unequal_size_notes([("a", (5, 4, 3), (10, 10, 20)), ("b", (5, 4, 3), (10, 12.2, 20)), ("c", (5, 4, 3), (10.0001, 10, 20)),
                                          ("d", (5, 4, 2), (1, 1, 1))])
        self.assertIn("10 x 10 x 20: 'a', 'c'; 10 x 12.2 x 20: 'b'.", note)

    def test_the_thickness_of_a_single_image_is_not_compared(self):
        self.assertEqual(caifz.unequal_size_notes([("a", (80, 80, 1), (14, 14, 4)), ("b", (80, 80, 1), (14, 14, 838))]), [])
        self.assertEqual(len(caifz.unequal_size_notes([("a", (80, 80, 1), (14, 14, 4)), ("b", (80, 80, 1), (14, 17, 4))])), 1)

    def test_scans_that_lie_in_other_directions_are_not_compared(self):
        """Time points of a public session: one number of voxels, other sizes and other directions."""
        x, y, z = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)
        t4, t5 = ("t4", (5, 4, 3), (43, 43, 43), (x, y, z)), ("t5", (5, 4, 3), (47, 47, 47), (y, x, z))
        self.assertEqual(caifz.unequal_size_notes([t4, t5]), [])
        self.assertEqual(len(caifz.unequal_size_notes([t4, t5, ("t5 mask", (5, 4, 3), (43, 43, 43), (y, x, (-0.0, 0.0, 1.0)))])), 1)


class WhatWasNotChecked(Case):
    """Known issue 375: the table of a check lists what was not checked."""

    def test_session_read_on_a_cut_file_and_without_label_controls(self):
        for name, damage, section, said in (("cut", "truncate", {}, "all checks after this one"),
                                            ("whole", None, {"label_controls": 0}, "ROIs: grey level inside minus outside, assumed vs swapped")):
            with self.subTest(name):
                path = synth.write_session(self.data / f"{name}.ORSSession", corrupt=damage)["path"]
                self.steps("session-read", session={"path": str(path), "tag": name}, session_read=section)
                table = pd.read_csv(self.work / "session_read" / f"reader_validation_{name}.csv").set_index("check")
                self.assertEqual(table.loc[said, "kind"], "not applicable")
                self.assertEqual(table.loc[said, "value"], "not made")

    def test_traced_lists_label_images_of_two_slices(self):
        labels = np.zeros((8, 40, 48), np.uint8)
        labels[2:6, 5:15, 5:15] = 1
        path = synth.write_objects(self.data / "s.ORSSession", channels=[("image", labels * 100 + 50)], rois=[("object 1", labels == 1)],
                                   multis=[("two slices", np.ones((2, 40, 48), np.uint8), {1: "a"})])
        code, text = self.steps("traced", session={"path": str(path), "tag": "t"}, traced=dict(
            object_roi_prefixes=["object"], rim_yes=0.5, rim_uncertain=0.2, sparse_below=0.5, filled_from=0.9, round_multiple=5))
        self.assertEqual(code, 0, text)
        table = pd.read_csv(self.work / "traced" / "traced_slices_detector_validation.csv").set_index("measure")
        self.assertEqual(table.loc["multi-ROIs of two or three slices, not judged (no rows)", "value"], "two slices")

    def test_one_file_under_several_paths_is_one_copy(self):
        """Known issue 400: roots inside each other, a link and a hard link were counted as copies, also as copies outside the backup folders."""
        live, backup = self.data / "live", self.data / "Backup"
        for folder in (live / "run1", backup):
            folder.mkdir(parents=True)
        first = live / "run1" / "a.ORSSession"
        synth.write_objects(first, multis=[("labels", np.ones((2, 3, 4), np.uint8), {1: "a"})])
        other = live / "b.ORSSession"                                    # another session, with a true copy in the backup
        synth.write_objects(other, multis=[("labels", np.ones((2, 3, 5), np.uint8), {1: "a"})])
        (backup / "b.ORSSession").write_bytes(other.read_bytes())
        os.link(first, live / "a.ORSSession")
        try:
            (backup / "a.ORSSession").symlink_to(first)                      # a link in the backup is no backup
        except OSError:                                                      # Windows, without the right to make links
            pass
        roots = [str(self.data), str(live), str(live / "run1")]

        def run(marker="Backup"):
            code, text = self.steps("inventory,versions", inventory={"roots": roots}, versions={"roots": roots, "name_contains": "ORS", "backup_marker": marker})
            self.assertEqual(code, 0, text)
            sessions = pd.read_csv(self.work / "versions" / "session_history.csv").set_index("name")
            return text, {n: (int(r.copies), int(r.copies_outside_backup), bool(r.only_in_backup)) for n, r in sessions.iterrows()}
        text, found = run()
        self.assertEqual(found, {"a.ORSSession": (1, 1, False), "b.ORSSession": (2, 1, False)})
        self.assertIn("lead to a session file that is counted already", text)
        self.assertNotIn("backup_marker", text)
        files = pd.read_csv(self.work / "inventory" / "inventory.csv")
        self.assertEqual({n: set(g) for n, g in files.groupby("name")["copies_same_name_size"]}, {"a.ORSSession": {1}, "b.ORSSession": {2}})
        total = pd.read_csv(self.work / "inventory" / "inventory_summary.csv").set_index("scope")
        self.assertEqual((int(total.loc["ALL ROOTS", "files"]), int(total.loc[str(self.data), "files"])), (3, 5 if (backup / "a.ORSSession").exists() else 4))
        self.assertIn("versions.backup_marker 'backups'", run("backups")[0])

    def test_tables_of_two_saves_of_one_session_are_named(self):
        """Known issue 404: after a session was saved again and one step was run, the tables of the other steps stayed beside it without a word."""
        path = self.data / "s.ORSSession"

        def save(k):
            vol = np.zeros((4, 10, 12), np.uint8)
            vol[1:3, 2:5, 3:3 + k] = 1
            return synth.write_objects(path, multis=[("labels", vol, {1: "class_a"})])

        def run(steps):
            return self.steps(steps, session={"path": str(path), "tag": "t"}, session_read={}, session_index={},
                              morpho=dict(multiroi_title="labels", class_roi_titles=[], object_roi_prefixes=[], max_objects=5))
        save(4)
        self.assertNotIn("saved again", run("session-read,morpho")[1])
        save(6)
        code, text = run("morpho")
        self.assertEqual(code, 0, text)
        self.assertIn("run --steps session-read again before you compare them", text)
        self.assertNotIn("saved again", run("session-read")[1])
        # saved while a run reads it
        from emproc.vem.steps import morpho
        real = morpho.run

        def slow(cfg):
            code = real(cfg)
            save(8)
            return code
        with mock.patch.object(morpho, "run", slow):
            code, text = run("morpho,session-index")
        self.assertEqual(code, 1, text)
        self.assertIn("was changed while this run read it", text)
        words = {json.loads(m.read_text(encoding="utf-8"))["step_status"]
                 for m in (self.work / step / "improc_manifest.json" for step in ("morpho", "session_index"))}
        self.assertEqual(words, {"FAILED"})                        # known issue 489: it said ok

    def test_two_versions_of_one_name_and_size_have_two_rows(self):
        """Known issue 402: they were counted as two copies of one version."""
        for container in ("CAIFZ", "ORSD"):
            with self.subTest(container):
                base = self.data / container
                contents = []
                for folder, date in (("first", "2020-01-01"), ("second", "2020-01-02"), ("copy", "2020-01-02")):
                    root = synth.Node("XVision_Objects", {"Version": "synthetic", "SaveDate": date}, children=[synth._roi("a", np.ones((2, 3, 4), np.uint8))])
                    contents.append(synth.container_bytes(root, container))
                    (base / folder).mkdir(parents=True)
                    (base / folder / "a.ORSSession").write_bytes(contents[-1])
                self.assertEqual(len(contents[0]), len(contents[1]))
                code, text = self.steps("versions", versions={"roots": [str(base)], "name_contains": "a"})
                self.assertEqual(code, 0, text)
                found = pd.read_csv(self.work / "versions" / "session_history.csv")
                self.assertEqual(sorted(found["copies"]), [1, 2])
                self.assertIn("they are 2 different versions", text)

    def test_files_without_a_number_may_be_one_file(self):
        (self.data / "a.ORSSession").write_bytes(b"CAIFZ" + b"0" * 50)
        real = os.stat

        def stat(path, *args, **kw):
            st = real(path, *args, **kw)
            return os.stat_result((st[0], 0, *st[2:])) if str(path).endswith("a.ORSSession") else st
        with mock.patch.object(os, "stat", stat):
            code, text = self.steps("inventory,versions", inventory={"roots": [str(self.data)]}, versions={"roots": [str(self.data)], "name_contains": "a"})
        self.assertEqual(code, 0, text)
        self.assertEqual(text.count("on a drive that gives files no number"), 2)

    def test_a_named_label_without_voxels_has_a_row(self):
        """Known issue 389."""
        vol = np.zeros((4, 10, 12), np.uint8)
        vol[1:3, 2:5, 3:7] = 2
        path = synth.write_objects(self.data / "s.ORSSession", multis=[("labels", vol, {1: "class_a", 2: "class_b"}), ("nothing yet", vol * 0, {1: "class_c"})])
        code, text = self.steps("session-read", session={"path": str(path), "tag": "t"}, session_read={"controls": "report"})
        self.assertEqual(code, 0, text)
        with open(self.work / "session_read" / "session_objects_t.csv", newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual({(r["title"], r["name"], r["voxels"]) for r in rows},
                         {("labels", "class_a", "0"), ("labels", "class_b", "24"), ("nothing yet", "(empty)", "0"), ("nothing yet", "class_c", "0")})

    def test_traced_does_not_take_thick_pieces_for_annotated_slices(self):
        """Known issue 384: a label image, or the state of an object before its last edit, of two thick pieces with a wide gap between them."""
        whole, pieces, single = (np.zeros((36, 40, 48), np.uint8) for _ in range(3))
        whole[2:34, 5:20, 5:20] = 1
        pieces[[2, 3, 4, 5, 6, 30, 31, 32, 33], 5:20, 5:20] = 1
        single[[2, 9, 16, 17, 25, 33], 5:20, 5:20] = 1
        for name, before, direct in (("pieces", pieces, False), ("single", single, True)):
            with self.subTest(name):
                undo = f"undoROI{synth.guid_of('object 1')}CxvVolume_ROI"
                path = synth.write_objects(self.data / f"{name}.ORSSession", channels=[("image", whole * 100 + 50)],
                                           rois=[("object 1", whole == 1), (undo, before == 1)], multis=[("labels", before, {1: "a"})])
                code, text = self.steps("traced", session={"path": str(path), "tag": "t"}, traced=dict(
                    object_roi_prefixes=["object"], rim_yes=0.5, rim_uncertain=0.2, sparse_below=0.5, filled_from=0.9, round_multiple=5))
                self.assertEqual(code, 0, text)
                table = pd.read_csv(self.work / "traced" / "traced_slices_summary.csv").set_index("object")
                self.assertEqual(table.loc["object 1", "evidence"], "direct (undo buffer)" if direct else "inferred (shape)")
                self.assertEqual("labels" in table.index, direct)
                self.assertEqual("in thick pieces and not in single slices" in text, not direct)
                self.assertEqual("the state before the last edit of 1 ROI(s) has gaps along z" in text, not direct)
                said = pd.read_csv(self.work / "traced" / "traced_slices_detector_validation.csv").set_index("measure")["value"]
                key = "ROIs whose undo buffer has gaps along z but thick pieces, not used as evidence"
                self.assertEqual(said[key] == "object 1", not direct)

    def test_truez_and_morpho(self):
        data = synth.write_dataset(self.data)
        config = synth.config_dict(data, self.work)
        path = Path(config["truez"]["mrc"])
        raw = bytearray(path.read_bytes())
        voxels = np.frombuffer(raw, np.uint8, offset=1024).reshape(40, 72, 96).copy()
        first = voxels[:10]
        voxels[:10] = np.where(first > 0, np.maximum(first // 2, 1), 0)          # half the grey values, so half the noise, in 10 slices
        path.write_bytes(bytes(raw[:1024]) + voxels.tobytes())
        config.pop("work_dir")
        _code, text = self.steps("inventory,truez,morpho", **config)
        table = pd.read_csv(self.work / "truez" / "noise_regimes.csv")
        self.assertEqual(int(table.n.sum()), 40)
        short = table[table.n < 15]
        self.assertTrue(len(short) and short.spearman_rho.isna().all())
        self.assertIn(f"not analysed, because the piece is shorter than 15 slices: {int(short.n.sum())} of 40 slices", text)
        table = pd.read_csv(self.work / "morpho" / "morphometrics_comparison.csv").set_index("quantity")
        self.assertIn("class_a", table.loc["labels that compare_roi_to_label does not name", "note"])


class ClippedSlices(Case):
    def test_slices_with_many_clipped_pixels_are_named(self):
        """Known issue 377: clipping cuts the noise off, so the slices look less noisy than they are."""
        data = synth.write_dataset(self.data)
        config = {k: v for k, v in synth.config_dict(data, self.work).items() if k != "work_dir"}
        path = Path(config["truez"]["mrc"])
        header, voxels = path.read_bytes()[:1024], np.frombuffer(path.read_bytes(), np.uint8, offset=1024).reshape(40, 72, 96)
        code, text = self.steps("inventory,truez", **config)
        self.assertEqual(code, 0, text)
        self.assertNotIn("are 254 or 255", text)
        before = pd.read_csv(self.work / "truez" / "noise_vs_blend.csv")
        self.assertEqual(before.fraction_at_254_255.max(), 0)
        bright = voxels.astype(int)
        bright[4:7] = np.where(bright[4:7] > 0, bright[4:7] + 130, 0)              # mean 250, so many pixels pass 254
        path.write_bytes(header + np.clip(bright, 0, 254).astype(np.uint8).tobytes())
        code, text = self.steps("inventory,truez", **config)
        self.assertEqual(code, 0, text)
        self.assertRegex(text, r"WARNING: more than 1% of the pixels inside the crop are 254 or 255.* in 3 of 40 slices .*slices 4, 5, 6, counted")
        after = pd.read_csv(self.work / "truez" / "noise_vs_blend.csv")
        self.assertTrue((after.sigma[4:7] < 0.8 * before.sigma[4:7]).all())
        self.assertTrue(np.array_equal(after.sigma.drop([4, 5, 6]), before.sigma.drop([4, 5, 6])))


class LabelsStoredTwice(Case):
    """Known issue 383: Dragonfly keeps the runs of each label in lists of their own; the label of each run is compared with them."""
    CHECK = "labels of the runs against the list of runs of each label"

    def run_with(self, change):
        path = Path(synth.write_session(self.data / "s.ORSSession")["path"])
        read = caifz._u32

        def damaged(path, records, entry, slot, k=0):
            return change(slot, read(path, records, entry, slot, k).copy(), entry)
        with mock.patch.object(caifz, "_u32", damaged):
            code, text = self.steps("session-read", session={"path": str(path), "tag": "s"}, session_read={})
        return code, text, pd.read_csv(self.work / "session_read" / "reader_validation_s.csv").set_index("check")

    def test_a_sound_session(self):
        code, text, table = self.run_with(lambda slot, a, entry: a)
        n, total = table.loc[self.CHECK, "value"].split(" runs")[0].split(" of ")
        self.assertEqual((code, table.loc[self.CHECK, "kind"], n), (0, "hard", total), text)
        self.assertGreater(int(n), 500)

    def test_changes_that_no_other_check_sees(self):
        def label(slot, a, entry):                          # one run gets the label of another one: the number of voxels stays
            if slot == "Labels" and entry["title"] == "labels 1":
                root = int(entry["obj"].find("LabelData/TreeData").attrib["Root"])
                a[root] = a[root] % 3 + 1
            return a

        def start(slot, a, entry):
            if slot == "LabelIntervalsStart" and len(a) > 2:
                a[1], a[2] = a[2], a[1]
            return a

        def cells(slot, a, entry):
            if slot == "LabelIntervals" and a.size:
                a[np.flatnonzero(a[1::2])[0] * 2 + 1] = 0
            return a
        for change, words in ((label, "have another label in the lists"), (start, "have another label in the lists"), (cells, "the lists hold")):
            with self.subTest(change.__name__):
                code, text, table = self.run_with(change)
                self.assertEqual((code, bool(table.loc[self.CHECK, "passed"])), (1, False), text)
                self.assertIn(words, table.loc[self.CHECK, "note"])
                others = table[(table.kind == "hard") & (table.index != self.CHECK)]
                self.assertTrue(others.passed.astype(bool).all())


class DamagedIndex(Case):
    def test_every_step_names_an_index_that_is_no_text(self):
        """Known issue 382: one changed byte in the title of a region."""
        path = Path(synth.write_session(self.data / "s.ORSSession")["path"])
        whole = path.read_bytes()
        at = whole.index(b"class_c ROI")
        for name, data, n in (("whole", whole, 0), ("damaged", whole[:at] + b"\xe3" + whole[at + 1:], 1)):
            path.write_bytes(data)
            for step, section in (("session-index", {}), ("session-read", {}), ("traced", {"object_roi_prefixes": ["object "], "rim_yes": 0.5, "rim_uncertain": 0.2, "sparse_below": 0.5, "filled_from": 0.9,
                                                                                             "round_multiple": 5})):
                with self.subTest(name, step=step):
                    _code, text = self.steps(step, session={"path": str(path), "tag": name}, **{step.replace("-", "_"): section})
                    self.assertEqual(text.count("that are no text (UTF-8)"), n, text)
            table = pd.read_csv(self.work / "session_read" / f"reader_validation_{name}.csv")
            self.assertEqual(int((table.check == "the index is whole text").sum()), n)


class VolumeReplacedAfterInventory(unittest.TestCase):
    def test_size_and_date_are_those_of_the_file_that_was_read(self):
        """Known issue 487: the step mrc alone gave GiB and date of the inventory beside the grid of the new file."""
        from emproc.vem.config import Config
        from emproc.vem.steps import load_step
        base = Path(tempfile.mkdtemp(prefix="vemproc_test_"))
        volume = Path(synth.write_mrc_with_sidecar(base / "data")["mrc"])
        cfg = Config({"work_dir": str(base / "work"), "inventory": {"roots": [str(base / "data")]}, "mrc": {}})

        def step(name):
            with contextlib.redirect_stdout(io.StringIO()) as said:
                self.assertEqual(load_step(name).run(cfg), 0)
            return said.getvalue()
        step("inventory")
        self.assertNotIn("another size than when", step("mrc"))
        raw = bytearray(volume.read_bytes())
        nx, ny, nz = np.frombuffer(bytes(raw[:12]), "<i4")
        raw[8:12] = raw[36:40] = np.int32(nz // 2).tobytes()                    # half of the slices, and an older date
        volume.write_bytes(raw[:1024 + int(nx) * int(ny) * int(nz // 2)])
        os.utime(volume, (1_000_000_000, 1_000_000_000))
        text = step("mrc")
        self.assertIn("WARNING: 1 file(s) have another size than when the step inventory ran", text)
        self.assertIn(volume.name, text.split("WARNING: 1 file(s) have another size")[1])
        row = pd.read_csv(base / "work" / "mrc" / "mrc_headers.csv").iloc[0]
        self.assertTrue(row.modified.startswith("2001-09-"), row.modified)


class NoMrcFile(Case):
    def test_nothing_read_is_not_verified(self):
        (self.data / "notes.txt").write_text("x", encoding="utf-8")
        for crosscheck in (False, True):
            with self.subTest(crosscheck=crosscheck):
                code, text = self.steps("inventory,mrc", inventory={"roots": [str(self.data)]}, mrc={"crosscheck": crosscheck})
                self.assertEqual(code, 1, text)
                self.assertIn("summary: inventory ok, mrc NOT VERIFIED", text)


class StatusInTheFolder(Case):
    def test_the_manifest_says_how_the_step_ended(self):
        synth.write_mrc_with_sidecar(self.data)
        ok = dict(inventory={"roots": [str(self.data)]})
        self.assertEqual(self.steps("inventory", **ok)[0], 0)
        manifest = self.work / "inventory" / "improc_manifest.json"
        self.assertEqual(json.loads(manifest.read_text(encoding="utf-8"))["step_status"], "ok")
        with self.refuse("inventory_summary.csv"):
            self.assertEqual(self.steps("inventory", **ok)[0], 1)
        text = manifest.read_text(encoding="utf-8")
        self.assertEqual(json.loads(text)["step_status"], "FAILED")
        self.assertIsNone(re.search("_unfinished", text))
        self.assertTrue((self.work / "inventory" / "_unfinished" / "inventory.txt").is_file())

    def verify(self, *more):
        """(exit code, the lines of steps that did not end well, the last line) of `python -m improc verify`."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = improc_cli.main(["verify", str(self.work), *more])
        lines = out.getvalue().splitlines()
        return code, [line.split()[1:-1] for line in lines if line.startswith("  STEP ")], lines[-1]

    def test_verify_is_no_plain_ok_when_a_step_did_not_end_well(self):
        """Known issue 429: the hashes of a failed step match, and `improc verify` ended with OK and exit code 0."""
        synth.write_mrc_with_sidecar(self.data)
        run = dict(inventory={"roots": [str(self.data)]})
        self.assertEqual(self.steps("inventory", **run)[0], 0)
        self.assertEqual(self.verify()[:2], (0, []))
        with self.refuse("inventory_summary.csv"):
            self.steps("inventory", **run)
        for more in ((), ("--include-superseded",)):
            code, steps, last = self.verify(*more)
            self.assertEqual((code, len(steps), steps[0][:2]), (1, 1, ["FAILED", "inventory"]))
            self.assertIn("1 step(s) did not end well", last)
            self.assertNotRegex(last, r"\bOK\b")
        self.assertEqual(self.steps("inventory", **run)[0], 0)          # the step again, to its end
        code, steps, last = self.verify()
        self.assertEqual((code, steps), (0, []))
        self.assertTrue(last.endswith(": OK"), last)
        manifest = self.work / "inventory" / "improc_manifest.json"
        doc = json.loads(manifest.read_text(encoding="utf-8"))
        for word, expected in (("NOT VERIFIED", 1), (None, 0)):         # None: a manifest of an earlier version
            doc["step_status"] = word
            if word is None:
                del doc["step_status"]
            manifest.write_text(json.dumps(doc), encoding="utf-8")
            code, steps, last = self.verify()
            self.assertEqual((code, len(steps)), (expected, expected), last)

    def test_verify_after_an_export_of_other_objects(self):
        """Known issue 488: the TIFFs that the second run moved to export_<tag>/_superseded/ counted as missing, for good."""
        session = {"path": synth.write_session(self.data / "s.ORSSession")["path"], "tag": "a"}
        for titles in (["object 1", "object 2"], ["object 2"]):
            code, text = self.steps("session-read", session=session, session_read={"export_titles": titles, "label_controls": 0})
            self.assertEqual(code, 0, text)
        moved = list((self.work / "session_read" / "export_a" / "_superseded").iterdir())
        self.assertTrue(moved)
        self.assertEqual(self.verify()[::2], (0, self.verify()[2]), self.verify())
        moved[0].write_bytes(b"damaged")                                   # the copy is not the file any more: missing, as before
        self.assertEqual(self.verify()[0], 1)

    def test_verify_names_a_step_that_failed_before_it_wrote_anything(self):
        """The manifest is then that of the earlier run, which says ok; the mark of the step says that it began again."""
        synth.write_mrc_with_sidecar(self.data)
        run = dict(inventory={"roots": [str(self.data)]})
        self.assertEqual(self.steps("inventory", **run)[0], 0)
        with mock.patch("emproc.vem.steps.inventory.run", side_effect=OSError("no drive")):
            self.assertEqual(self.steps("inventory", **run)[0], 1)
        self.assertEqual(json.loads((self.work / "inventory" / "improc_manifest.json").read_text(encoding="utf-8"))["step_status"], "ok")
        code, steps, _last = self.verify()
        self.assertEqual((code, len(steps), steps[0][:3]), (1, 1, ["NOT", "FINISHED", "inventory"]))

    def test_verify_keeps_the_failure_of_another_session(self):
        """session-read of two sessions in one folder: the later one ended well, and the tables of the first are still there."""
        for tag in ("a", "b"):
            synth.write_session(self.data / f"{tag}.ORSSession")

        def read(tag):
            return self.steps("session-read", session={"path": str(self.data / f"{tag}.ORSSession"), "tag": tag}, session_read={})
        with self.refuse("reader_validation_a.csv"):
            self.assertEqual(read("a")[0], 1)
        shutil.rmtree(self.work / "session_read" / "_unfinished")      # the manifest alone
        self.assertEqual(read("b")[0], 0)
        code, steps, _last = self.verify()
        self.assertEqual((code, len(steps), steps[0][:2]), (1, 1, ["FAILED", "session_read"]))
        self.assertEqual(read("a")[0], 0)
        self.assertEqual(self.verify()[:2], (0, []))


if __name__ == "__main__":
    unittest.main()
