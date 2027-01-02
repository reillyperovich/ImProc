# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/vem/test_macro.py -- tests of the Dragonfly export macro OUTSIDE Dragonfly, and of the
export / compare steps that share its file layout.

What these tests show
    * the plain-Python half of the macro (TIFF writer, manifest) writes arrays that are read
      back voxel-identical, with the voxel size recoverable from the file;
    * the step `session_read` exports in the macro's layout and the step `export_compare`
      finds that export identical, and names a deliberately flipped file as flipped;
    * the macro's own control flow runs against a STAND-IN object model that offers the method
      names the macro calls, including the fallback route, the filters and the exec() entry
      point.
What they do NOT show
    What Dragonfly's real methods return. The stand-in was written from the same method list as
    the macro, so it cannot reveal a wrong method name or a wrong axis order in Dragonfly. (The
    macro has been run inside Dragonfly 2027.1.0.2243 once; see macros/emproc/README.md.)

How to run (repository root)
    python -m unittest discover -s tests/emproc/vem -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import csv
import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import types
import unittest
from unittest import mock
from pathlib import Path

import numpy as np
import pandas as pd
import tifffile

ROOT = Path(__file__).resolve().parents[3]
for _p in (str(ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import synth  # noqa: E402
from emproc.vem import caifz, cli  # noqa: E402

MACRO = ROOT / "macros" / "emproc" / "dragonfly_export_session.py"


def load_macro():
    """Import the macro file as a module (its export does not start on import)."""
    spec = importlib.util.spec_from_file_location("dragonfly_export_session_under_test", MACRO)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_cli(args) -> tuple[int, str]:
    """Run the command line in this process; return (exit code, captured console text)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = cli.main(args)
    return code, buf.getvalue()


# ---------------------------------------------------------------------------- stand-in object model
class _Grid:
    """Methods the macro calls on every object (names as in the macro header)."""

    def __init__(self, title, class_name, array, spacing=(5e-9, 5e-9, 6e-9), representable=True, nt=1):
        self.title, self.class_name, self.array = title, class_name, np.asarray(array)
        self.spacing, self.representable, self.nt = spacing, representable, nt

    def getTitle(self):
        return self.title

    def getGUID(self):
        return synth.guid_of(self.title) + self.class_name

    def getClassName(self):
        return self.class_name

    def getIsRepresentable(self):
        return self.representable

    def getXSize(self):
        return self.array.shape[2]

    def getYSize(self):
        return self.array.shape[1]

    def getZSize(self):
        return self.array.shape[0]

    def getTSize(self):
        return self.nt

    def getXSpacing(self):
        return self.spacing[0]

    def getYSpacing(self):
        return self.spacing[1]

    def getZSpacing(self):
        return self.spacing[2]


class _Channel(_Grid):
    """Stand-in for an image channel (also used as the temporary channel of the fallback route)."""

    deleted = 0

    def getNDArray(self, timestep):
        return self.array

    def getDataType(self):
        return 0

    def getTypeDescription(self):
        return "unsigned 8-bit"

    def getSlope(self):
        return 1.0

    def getOffset(self):
        return 0.0

    def deleteObject(self):
        _Channel.deleted += 1


class _ROI(_Grid):
    """Stand-in for a ROI; with direct=False its getAsNDArray fails, forcing the fallback route."""

    def __init__(self, *args, direct=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.direct = direct                     # False: getAsNDArray fails, forcing the fallback route

    def getAsNDArray(self, timestep):
        if not self.direct:
            raise RuntimeError("stand-in: getAsNDArray not available")
        return self.array

    def getAsChannel(self, grid, progress):
        return _Channel("temporary", "CxvChannel", self.array.astype(np.uint8))

    def getTotalVoxelCount(self):
        return int(np.count_nonzero(self.array))

    def getLabel(self):
        return 1


class _MultiROI(_ROI):
    """Stand-in for a multi-ROI with label names and sizes."""

    def __init__(self, *args, names=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.names = names or {}

    def getLabelCount(self):
        return len(self.names)

    def getLabelName(self, label):
        return self.names.get(label, "")

    def getLabelSize(self, label):
        return int(np.count_nonzero(self.array == label))


def install_stand_in(scene) -> list:
    """Put a stand-in `ORSModel.ors` into sys.modules; return the objects it serves."""
    objects = [
        _Channel("image 1", "CxvChannel", scene["image"]),
        _ROI("class_b ROI", "CxvVolume_ROI", scene["class_b"].astype(np.uint8)),
        _ROI("object 2", "CxvVolume_ROI", scene["object2"].astype(np.uint8), direct=False),
        _ROI(scene["undo_title"], "CxvVolume_ROI", scene["undo1"].astype(np.uint8), representable=False),
        _MultiROI("labels 1", "CxvLabeledMultiROI", scene["labels"], names=scene["names"]),
        _MultiROI("series", "CxvLabeledMultiROI", scene["labels"], names=scene["names"], nt=2),
    ]

    def serving(cls):
        return type(cls.__name__, (), {"getAllInstances": classmethod(
            lambda _c: [o for o in objects if type(o) is cls])})

    ors = types.SimpleNamespace(Channel=serving(_Channel), ROI=serving(_ROI), MultiROI=serving(_MultiROI))
    module = types.ModuleType("ORSModel")
    module.ors = ors
    sys.modules["ORSModel"] = module
    return objects


class MacroStandInTests(unittest.TestCase):
    """Section 3 of the macro against the stand-in object model."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name) / "export"
        self.scene = synth.synthetic_scene()
        self.scene["undo_title"] = "undoROI" + synth.guid_of("object 1") + "CxvVolume_ROI"
        install_stand_in(self.scene)
        _Channel.deleted = 0
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(sys.modules.pop, "ORSModel", None)

    def _run(self, **settings):
        mod = load_macro()
        mod.OUTPUT_DIR = str(self.out)
        for key, value in settings.items():
            setattr(mod, key, value)
        with contextlib.redirect_stdout(io.StringIO()):
            rows = mod.run()
        return mod, {r["title"]: r for r in rows}

    def test_importing_the_macro_does_not_export(self):
        load_macro()
        self.assertFalse(self.out.exists())

    def test_export_all_objects(self):
        mod, rows = self._run()
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows["series"]["status"], "skipped (time series, not handled)")
        exported = {t: r for t, r in rows.items() if r["status"] == "exported"}
        self.assertEqual(len(exported), 5)
        # voxel-count self-check against the (stand-in) object model
        for title in ("class_b ROI", "object 2", self.scene["undo_title"], "labels 1"):
            self.assertIs(rows[title]["counts_match"], True, title)
        # fallback route: taken only where getAsNDArray fails; the temporary channel is deleted
        self.assertEqual(rows["class_b ROI"]["array_route"], "getAsNDArray")
        self.assertEqual(rows["object 2"]["array_route"], "getAsChannel+getNDArray")
        self.assertEqual(_Channel.deleted, 1)
        # files hold exactly the arrays, axis order (z, y, x)
        truth = {"image 1": self.scene["image"], "class_b ROI": self.scene["class_b"].astype(np.uint8),
                 "object 2": self.scene["object2"].astype(np.uint8), "labels 1": self.scene["labels"]}
        for title, array in truth.items():
            back = tifffile.imread(self.out / rows[title]["output_file"])
            self.assertEqual(back.dtype, array.dtype, title)
            self.assertTrue(np.array_equal(back, array), title)
        # geometry is recoverable from the file itself
        with tifffile.TiffFile(self.out / rows["image 1"]["output_file"]) as tif:
            meta = json.loads(tif.pages[0].description)
        self.assertEqual(meta["axes"], "ZYX")
        self.assertEqual((meta["spacing_x"], meta["spacing_y"], meta["spacing_z"]), (5e-9, 5e-9, 6e-9))
        self.assertEqual(meta["shape"], list(self.scene["image"].shape))
        # manifest and log
        manifest = pd.read_csv(self.out / mod.MANIFEST_NAME, dtype=str).fillna("")
        self.assertEqual(list(manifest.columns), mod.MANIFEST_COLUMNS)
        self.assertEqual(len(manifest), 6)
        self.assertEqual(json.loads(manifest.set_index("title").loc["labels 1", "label_names"]),
                         {str(k): v for k, v in self.scene["names"].items()})
        log = (self.out / mod.LOG_NAME).read_text(encoding="utf-8")
        self.assertIn("getAsNDArray(0) failed, trying getAsChannel", log)
        self.assertIn("export finished: 5 exported, 0 error(s), 0 voxel-count mismatch(es)", log)

    def test_filters_and_rerun(self):
        _mod, rows = self._run(SKIP_TITLE_PREFIXES=("undoROI",), EXPORT_CHANNELS=False, TITLE_MUST_CONTAIN=("ROI", "labels"))
        self.assertNotIn("image 1", rows)
        self.assertEqual(rows[self.scene["undo_title"]]["status"], "skipped (title prefix)")
        self.assertEqual(rows["object 2"]["status"], "skipped (title filter)")
        self.assertEqual(rows["class_b ROI"]["status"], "exported")
        _mod, rows = self._run(INCLUDE_NON_REPRESENTABLE=False)
        self.assertEqual(rows[self.scene["undo_title"]]["status"], "skipped (not representable)")
        self.assertEqual(rows["class_b ROI"]["status"], "skipped (file exists)")      # safe to re-run
        self.assertEqual(rows["image 1"]["status"], "exported")

    def test_a_second_run_writes_changed_objects_again_and_keeps_the_counts(self):
        """Known issue 484: every file that was there was left as it was, also with a voxel size that had been corrected in Dragonfly, and the counts were lost."""
        by_title = {o.title: o for o in install_stand_in(self.scene)}
        roi, labelled = by_title["class_b ROI"], by_title["labels 1"]
        roi.getTotalVoxelCount = lambda: 1                                     # Dragonfly's own count disagrees with the array
        mod, one = self._run()
        self.assertIs(one["class_b ROI"]["counts_match"], False)
        kept = (self.out / mod.MANIFEST_NAME).read_text(encoding="utf-8")
        _mod, two = self._run()
        self.assertEqual({r["status"] for r in two.values()}, {"skipped (file exists)", "skipped (time series, not handled)"})
        self.assertIs(two["class_b ROI"]["counts_match"], False)               # the mismatch is still told
        self.assertEqual(two["labels 1"]["label_names"], one["labels 1"]["label_names"])
        log = (self.out / mod.LOG_NAME).read_text(encoding="utf-8")
        self.assertIn("export finished: 0 exported, 0 error(s), 1 voxel-count mismatch(es), 5 file(s) of an earlier run left as they are", log)
        self.assertEqual(kept.count("\n"), (self.out / mod.MANIFEST_NAME).read_text(encoding="utf-8").count("\n"))
        # a corrected voxel size, a new name of a label, a voxel more: these files are written again, the others are left
        labelled.names = {**labelled.names, 1: "another name"}
        by_title["image 1"].spacing = (7e-9, 7e-9, 9e-9)
        by_title["object 2"].array = by_title["object 2"].array.copy()
        by_title["object 2"].array.flat[0] = 1 - by_title["object 2"].array.flat[0]
        mod, three = self._run()
        self.assertEqual({t for t, r in three.items() if r["status"] == "exported"}, {"labels 1", "image 1", "object 2"})
        with tifffile.TiffFile(self.out / three["image 1"]["output_file"]) as tif:
            self.assertEqual(json.loads(tif.pages[0].description)["spacing_z"], 9e-9)
        self.assertEqual(json.loads(three["labels 1"]["label_names"]),
                         {str(k): v for k, v in labelled.names.items()})

    def test_voxels_moved_to_another_label_and_changed_grey_values_are_written_again(self):
        """Known issue 484: both changes keep the total number of labelled voxels, the grid and the names."""
        by_title = {o.title: o for o in install_stand_in(self.scene)}
        self._run()
        labelled, image = by_title["labels 1"], by_title["image 1"]
        labelled.array, image.array = labelled.array.copy(), image.array.copy()
        first, second = sorted(labelled.names)[:2]
        total = labelled.getTotalVoxelCount()
        labelled.array[tuple(np.argwhere(labelled.array == first)[0])] = second
        self.assertEqual(labelled.getTotalVoxelCount(), total)
        image.array[-1, -1, -1] ^= 1
        _mod, two = self._run()
        self.assertEqual({t for t, r in two.items() if r["status"] == "exported"}, {"labels 1", "image 1"})
        for obj in (labelled, image):
            np.testing.assert_array_equal(tifffile.imread(self.out / two[obj.title]["output_file"]), obj.array)

    def test_the_file_of_a_former_name_does_not_stay_beside_the_new_one(self):
        """Known issue 497: the name of a file holds the title and the place of the object in the list."""
        by_title = {o.title: o for o in install_stand_in(self.scene)}
        mod, one = self._run()
        image, former = by_title["image 1"], one["image 1"]["output_file"]
        guid = image.getGUID()
        image.getGUID, image.title, image.spacing = (lambda: guid), "image renamed", (7e-9, 7e-9, 9e-9)
        stray = self.out / "roi_009_of_another_session_0123ABCD.tif"
        for path in (stray, self.out / "mine.tif"):
            path.write_bytes((self.out / former).read_bytes())
        _mod, two = self._run()
        self.assertEqual({p.name for p in self.out.glob("*.tif")}, {r["output_file"] for r in two.values() if r["output_file"]} | {stray.name, "mine.tif"})
        self.assertEqual([p.name.partition("__")[2] for p in (self.out / "_superseded").iterdir()], [former])
        log = (self.out / mod.LOG_NAME).read_text(encoding="utf-8")
        self.assertIn(f"1 file(s) of an earlier run hold objects of this run under another name; they are now in _superseded/: {former}", log)
        self.assertIn(f"WARNING: 1 TIFF(s) in the folder are in no row of export_manifest.csv: this run could not tell that they hold an object as it is now. Look what they are before you use them: {stray.name}", log)
        _mod, three = self._run(TITLE_MUST_CONTAIN="class_b")                          # an export in parts: nothing of the rest is moved
        self.assertEqual(len(list((self.out / "_superseded").iterdir())), 1)
        self.assertEqual(three["class_b ROI"]["status"], "skipped (file exists)")

    def test_an_export_in_parts_keeps_the_rows_of_the_parts_before(self):
        """Known issue 506: each part deleted the counts, the label names and a mismatch that the parts before had found."""
        by_title = {o.title: o for o in install_stand_in(self.scene)}
        labelled = by_title["labels 1"]
        labelled.getTotalVoxelCount = lambda: 1                                          # a mismatch
        _mod, one = self._run(EXPORT_CHANNELS=False, EXPORT_ROIS=False)
        self.assertEqual(str(one["labels 1"]["counts_match"]), "False")
        for part in (dict(TITLE_MUST_CONTAIN="class_b"), dict(EXPORT_MULTIROIS=False, EXPORT_ROIS=False), dict(SKIP_TITLE_PREFIXES=("labels",))):
            with self.subTest(**part):
                mod, _rows = self._run(**part)
                man = pd.read_csv(self.out / mod.MANIFEST_NAME, dtype=str).fillna("").set_index("title").loc["labels 1"]
                self.assertEqual((man.status, man.counts_match, man.output_file), ("skipped (file exists)", "False", one["labels 1"]["output_file"]))
                self.assertEqual(man.label_names, one["labels 1"]["label_names"])
        log = (self.out / mod.LOG_NAME).read_text(encoding="utf-8")
        self.assertNotIn("are in no row", log)
        self.assertIn("1 voxel-count mismatch(es)", log.splitlines()[-1])
        labelled.spacing = (7e-9, 7e-9, 9e-9)                                            # changed since: the file is of no object any more
        mod, _rows = self._run(TITLE_MUST_CONTAIN="class_b")
        man = pd.read_csv(self.out / mod.MANIFEST_NAME, dtype=str).fillna("").set_index("title").loc["labels 1"]
        self.assertEqual((man.status, man.output_file), ("skipped (title filter)", ""))
        self.assertIn(one["labels 1"]["output_file"], (self.out / mod.LOG_NAME).read_text(encoding="utf-8").split("are in no row")[1])

    def test_an_error_of_a_part_before_stays_in_the_manifest(self):
        """Known issue 506."""
        labelled = {o.title: o for o in install_stand_in(self.scene)}["labels 1"]
        real, labelled.getXSize = labelled.getXSize, lambda: 99
        _mod, one = self._run(EXPORT_CHANNELS=False, EXPORT_ROIS=False)
        self.assertEqual(one["labels 1"]["status"], "ERROR")
        for part in (dict(EXPORT_MULTIROIS=False), dict(TITLE_MUST_CONTAIN="class_b")):
            mod, two = self._run(**part)
            self.assertEqual((two["labels 1"]["status"], two["labels 1"]["error"]), ("ERROR", one["labels 1"]["error"]))
            self.assertIn("1 error(s)", (self.out / mod.LOG_NAME).read_text(encoding="utf-8").splitlines()[-1])
        labelled.getXSize = real                                                         # exported at last
        self.assertEqual(self._run()[1]["labels 1"]["status"], "exported")

    def test_the_manifest_of_a_label_image_with_thousands_of_labels_is_read(self):
        """Known issue 506: Python reads cells of up to 131072 characters only, so the manifest counted as missing."""
        labelled = {o.title: o for o in install_stand_in(self.scene)}["labels 1"]
        real = labelled.getLabelName
        labelled.getLabelName = lambda n: f"{real(n)} " + "x" * 150000
        self._run()
        limit = csv.field_size_limit()
        _mod, two = self._run()
        self.assertEqual({r["status"] for r in two.values() if r["output_file"]}, {"skipped (file exists)"})
        self.assertEqual(csv.field_size_limit(), limit)

    def test_a_second_run_that_is_stopped_keeps_the_rows_of_the_first(self):
        """Known issue 484."""
        mod, _rows = self._run()
        before = pd.read_csv(self.out / mod.MANIFEST_NAME, dtype=str).fillna("")

        def stop(*_a):
            raise KeyboardInterrupt
        objects = {o.title: o for o in install_stand_in(self.scene)}
        objects["class_b ROI"].getTitle = stop
        with self.assertRaises(KeyboardInterrupt):
            self._run()
        after = pd.read_csv(self.out / mod.MANIFEST_NAME, dtype=str).fillna("")
        self.assertEqual(sorted(after.guid), sorted(before.guid))

    def test_a_file_that_was_cut_short_is_not_left_for_the_next_run(self):
        """Up to 1.4.1 the part of the file stayed under the final name, and the next run left it as it was: "skipped (file exists)"."""
        real = tifffile.imwrite

        def full(path, array, **options):
            Path(path).write_bytes(b"II*\0 a part of a file")
            raise OSError(28, "No space left on device")
        with mock.patch.object(tifffile, "imwrite", full):
            _mod, rows = self._run()
        self.assertEqual(rows["image 1"]["status"], "ERROR")
        self.assertIn("No space left", rows["image 1"]["error"])
        self.assertEqual(sorted(p.suffix for p in self.out.iterdir()), [".csv", ".txt"])
        self.assertIs(tifffile.imwrite, real)
        _mod, rows = self._run()
        self.assertEqual(rows["image 1"]["status"], "exported")
        np.testing.assert_array_equal(tifffile.imread(self.out / rows["image 1"]["output_file"]), self.scene["image"])
        self.assertEqual({p.suffix for p in self.out.iterdir()}, {".csv", ".txt", ".tif"})

    def test_error_is_recorded_not_fatal(self):
        bad = _ROI("bad shape", "CxvVolume_ROI", np.zeros((2, 3, 4), np.uint8))
        bad.getXSize = lambda: 99                         # the array is then not (nz, ny, nx)
        sys.modules["ORSModel"].ors.ROI = type("ROI", (), {"getAllInstances": classmethod(lambda _c: [bad])})
        _mod, rows = self._run(EXPORT_CHANNELS=False, EXPORT_MULTIROIS=False)
        self.assertEqual(rows["bad shape"]["status"], "ERROR")
        self.assertIn("is not (nz, ny, nx)", rows["bad shape"]["error"])

    def test_exec_entry_point(self):
        """The one-line console command of the README: exec(source, {"__name__": "__main__"})."""
        source = MACRO.read_text(encoding="utf-8")
        self.assertIn('OUTPUT_DIR = r""', source)
        source = source.replace('OUTPUT_DIR = r""', f"OUTPUT_DIR = {str(self.out)!r}", 1)
        with contextlib.redirect_stdout(io.StringIO()):
            exec(compile(source, str(MACRO), "exec"), {"__name__": "__main__"})
        manifest = pd.read_csv(self.out / "export_manifest.csv", dtype=str).fillna("")
        self.assertEqual(int((manifest.status == "exported").sum()), 5)


class ReaderExportTests(unittest.TestCase):
    """The reader's export (macro layout) and the comparison step, on the synthetic session."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.dataset = synth.write_dataset(base)
        cls.work = base / "work"
        cls.export = cls.work / "session_read" / "export_synthetic"      # written by session_read, under work_dir
        cls.config = synth.write_config(cls.dataset, cls.work, base / "config.yaml", export=True)
        cls.own = run_cli(["--config", str(cls.config), "--steps", "session-read,export-compare"])
        cls.own_table = pd.read_csv(cls.work / "export_compare" / "reader_vs_export_dragonfly_export.csv")
        synth.as_dragonfly(cls.export)
        cls.code, cls.console = run_cli(["--config", str(cls.config), "--steps", "export-compare"])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_files_of_the_reader_itself_verify_nothing(self):
        code, console = self.own
        self.assertEqual(code, 1, console)
        self.assertEqual(set(self.own_table.result), {"written by this reader (not compared)", "not in the export (not compared)"})
        self.assertNotIn(True, self.own_table.identical.tolist())
        self.assertIn("summary: session-read ok, export-compare NOT VERIFIED", console)
        self.assertIn("written by this reader itself, not compared: 4", console)

    def test_export_then_compare_is_identical(self):
        self.assertEqual(self.code, 0, self.console)
        table = pd.read_csv(self.work / "export_compare" / "reader_vs_export_dragonfly_export.csv")
        # Every other object of the session has a row that says that it was not compared (since 1.5, known issue 375).
        absent = table[table.result == "not in the export (not compared)"]
        self.assertEqual(len(table), sum(o["cls"] in (caifz.CLASS_CHANNEL, caifz.CLASS_ROI, caifz.CLASS_MULTIROI) for o in caifz.load_session(self.dataset["session"]["path"])[2]))
        self.assertLessEqual({"class_c ROI", "object 1", "object 2", "sparse labels"}, set(absent.title))
        self.assertFalse(absent.identical.any())
        self.assertEqual(set(absent.diagnosis.str.split(";").str[0]), {"no row in the manifest"})
        self.assertRegex(self.console, r"WARNING: \d+ object\(s\) of the session were not compared with an export")
        table = table[table.result != "not in the export (not compared)"]
        self.assertEqual(sorted(table.title), ["class_b ROI", "frame 1", "image 1", "labels 1"])
        self.assertTrue(table.identical.all())
        self.assertTrue((table.result == "identical").all())
        self.assertTrue((table.matched_by == "guid").all())
        self.assertTrue((table.voxels_different == 0).all())

    def test_exported_files_hold_the_known_arrays(self):
        scene = self.dataset["session"]
        manifest = pd.read_csv(self.export / "export_manifest.csv", dtype=str).fillna("").set_index("title")
        truth = {"image 1": scene["image"], "class_b ROI": scene["class_b"].astype(np.uint8), "labels 1": scene["labels"],
                 "frame 1": scene["frame"]}
        for title, array in truth.items():
            back = tifffile.imread(self.export / manifest.loc[title, "output_file"]).reshape(array.shape)
            self.assertTrue(np.array_equal(back, array), title)
        self.assertEqual(json.loads(manifest.loc["labels 1", "label_names"]), {str(k): v for k, v in scene["names"].items()})
        self.assertAlmostEqual(float(manifest.loc["image 1", "spacing_z"]), 6e-9, delta=1e-18)

    def test_flipped_export_is_found_and_named(self):
        base = Path(self.tmp.name)
        flipped = base / "export_flipped"
        flipped.mkdir()
        for f in self.export.iterdir():
            (flipped / f.name).write_bytes(f.read_bytes())
        manifest = pd.read_csv(flipped / "export_manifest.csv", dtype=str).fillna("").set_index("title")
        name = manifest.loc["labels 1", "output_file"]
        tifffile.imwrite(flipped / name, np.flip(tifffile.imread(flipped / name), axis=0))
        work = base / "work_flipped"
        cfg = synth.config_dict(self.dataset, work)
        cfg["export_compare"].update(export_dir=str(flipped), tag="flipped")
        config = base / "config_flipped.yaml"
        config.write_text(synth.yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
        code, console = run_cli(["--config", str(config), "--steps", "export-compare"])
        self.assertEqual(code, 1, console)
        table = pd.read_csv(work / "export_compare" / "reader_vs_export_flipped.csv").set_index("title")
        self.assertEqual(table.loc["labels 1", "diagnosis"], "flip z")
        self.assertEqual(table.loc["labels 1", "result"], "different")
        self.assertFalse(table.loc["labels 1", "identical"])
        self.assertTrue(table.loc["image 1", "identical"])
        # the object that differs is named on the console, not only in the table
        self.assertIn("NOT IDENTICAL  multiroi  'labels 1'", console)
        self.assertIn("summary: export-compare FAILED", console)

    def _export_with_extra_row(self, name: str, **row) -> Path:
        """Copy of the export with one more 'exported' manifest row that matches nothing in the session."""
        base = Path(self.tmp.name)
        folder = base / name
        folder.mkdir()
        for f in self.export.iterdir():
            (folder / f.name).write_bytes(f.read_bytes())
        manifest = pd.read_csv(folder / "export_manifest.csv", dtype=str).fillna("")
        extra = manifest[manifest.title == "image 1"].iloc[0].copy()
        for k, v in dict(dict(title="volume_roi_channel labels 1", guid="F" * 32, index="99"), **row).items():
            extra[k] = v
        manifest = pd.concat([manifest, extra.to_frame().T], ignore_index=True)
        manifest.to_csv(folder / "export_manifest.csv", index=False)
        return folder

    def _compare(self, folder: Path, tag: str):
        base = Path(self.tmp.name)
        work = base / f"work_{tag}"
        cfg = synth.config_dict(self.dataset, work)
        cfg["export_compare"].update(export_dir=str(folder), tag=tag)
        config = base / f"config_{tag}.yaml"
        config.write_text(synth.yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
        code, console = run_cli(["--config", str(config), "--steps", "export-compare"])
        table = pd.read_csv(work / "export_compare" / f"reader_vs_export_{tag}.csv").set_index("title")
        return code, console, table

    def test_runtime_only_object_does_not_fail_a_correct_reader(self):
        """An object Dragonfly creates at load time (not representable, not in the session file) is listed
        as runtime-only and not compared; the stored objects still decide the result."""
        folder = self._export_with_extra_row("export_runtime_only", is_representable="False")
        code, console, table = self._compare(folder, "runtime_only")
        self.assertEqual(code, 0, console)
        self.assertEqual(table.loc["volume_roi_channel labels 1", "result"], "runtime-only (not compared)")
        self.assertIn("not stored in the session file", table.loc["volume_roi_channel labels 1", "diagnosis"])
        self.assertEqual(sorted(table.index[table.result == "identical"]), ["class_b ROI", "frame 1", "image 1", "labels 1"])
        self.assertIn("runtime-only, not compared: 1", console)
        self.assertIn("summary: export-compare ok", console)

    def test_unmatched_representable_object_still_fails(self):
        folder = self._export_with_extra_row("export_unmatched", is_representable="True")
        code, console, table = self._compare(folder, "unmatched")
        self.assertEqual(code, 1, console)
        self.assertEqual(table.loc["volume_roi_channel labels 1", "result"], "not matched")
        self.assertIn("NOT IDENTICAL  channel  'volume_roi_channel labels 1'", console)
        self.assertIn("summary: export-compare FAILED", console)

    def test_only_runtime_objects_means_not_verified(self):
        folder = self._export_with_extra_row("export_only_runtime", is_representable="False")
        manifest = pd.read_csv(folder / "export_manifest.csv", dtype=str).fillna("")
        manifest.loc[manifest.title != "volume_roi_channel labels 1", "status"] = "skipped (title filter)"
        manifest.to_csv(folder / "export_manifest.csv", index=False)
        code, console, table = self._compare(folder, "only_runtime")
        self.assertEqual(code, 1, console)
        self.assertEqual(table.result.tolist(), ["runtime-only (not compared)"] + ["not in the export (not compared)"] * (len(table) - 1))
        self.assertIn("status in the manifest: skipped (title filter)", set(table.diagnosis))
        self.assertIn("summary: export-compare NOT VERIFIED", console)

    def test_no_manifest_means_nothing_compared_and_not_verified(self):
        """A check that compared nothing is never reported as a success (behaviour changed in 1.0.0)."""
        base = Path(self.tmp.name)
        config = synth.write_config(self.dataset, base / "work_none", base / "config_none.yaml")
        code, console = run_cli(["--config", str(config), "--steps", "export-compare"])
        self.assertEqual(code, 1, console)
        self.assertIn("NOTHING COMPARED", console)
        self.assertIn("--- step export-compare: NOT VERIFIED", console)
        self.assertIn("summary: export-compare NOT VERIFIED", console)
        self.assertNotIn("export-compare ok", console)
        self.assertFalse((base / "work_none" / "export_compare").exists())


if __name__ == "__main__":
    unittest.main()
